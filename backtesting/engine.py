"""Deterministic historical backtesting engine.

Replay boundary:
    Strategy -> Candidate -> Risk Engine -> Authorization -> Broker Simulator

All decisions are causal. Existing positions are managed before the current
bar can create a new position, and the final available observation cannot
open a new trade.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
import math

import pandas as pd

from backtesting.broker_simulator import BrokerSimulator
from backtesting.fills import FillConfig, FillModel
from backtesting.costs import CostConfig, TransactionCostModel
from execution.trading_execution import (
    ExecutionAuthorization,
    ExecutionAuthorizationStatus,
    authorize_risk_decision,
)
from paper.runtime import PaperOrder, PaperTradingRuntime
from trading.paper.lifecycle import PaperTradeLifecycle, TradeOutcome
from trading.risk.engine import RiskConfig, RiskEngine
from trading.risk.gate import RiskDecision
from trading.risk.pipeline import evaluate_strategy_candidate_risk
from trading.signals.models import CandidateConfig
from trading.strategy.engine import StrategyEngine
from trading.strategy.models import (
    BaselineStrategyConfig,
    StrategyDecision,
    StrategyDirection,
    StrategyInput,
)
from utils.fingerprint import artifact_fingerprint


@dataclass(frozen=True, slots=True)
class BacktestConfig:
    """Deterministic historical replay and exit policy."""

    price_column: str = "close"
    quantity: float = 1.0
    max_holding_minutes: float = 60.0
    risk_enabled: bool = True
    starting_equity: float = 100_000.0
    target_reward_risk: float = 1.50
    partial_exit_fraction: float = 0.50
    quantity_step: float = 1.0
    candidate_config: CandidateConfig = CandidateConfig()

    def __post_init__(self) -> None:
        if not self.price_column:
            raise ValueError("price_column must not be empty")
        values = (
            self.quantity,
            self.max_holding_minutes,
            self.starting_equity,
            self.target_reward_risk,
            self.partial_exit_fraction,
            self.quantity_step,
        )
        if any(not math.isfinite(float(value)) for value in values):
            raise ValueError("backtest configuration values must be finite")
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.max_holding_minutes <= 0:
            raise ValueError("max_holding_minutes must be positive")
        if self.starting_equity <= 0:
            raise ValueError("starting_equity must be positive")
        if self.target_reward_risk <= 0:
            raise ValueError("target_reward_risk must be positive")
        if not 0 < self.partial_exit_fraction <= 1:
            raise ValueError("partial_exit_fraction must be in (0, 1]")
        if self.quantity_step <= 0:
            raise ValueError("quantity_step must be positive")


@dataclass(frozen=True, slots=True)
class BacktestStep:
    """Auditable result of one historical decision-time row."""

    timestamp: pd.Timestamp
    symbol: str
    price: float
    strategy: StrategyDecision
    risk: RiskDecision
    authorization: ExecutionAuthorization
    order: PaperOrder | None
    target_price: float | None = None
    stop_price: float | None = None
    open_positions: int = 0
    gross_exposure: float = 0.0
    equity: float | None = None


@dataclass(frozen=True, slots=True)
class BacktestResult:
    """Immutable result of one historical backtest run."""

    steps: tuple[BacktestStep, ...]
    outcomes: tuple[TradeOutcome, ...]
    cancellations: tuple[dict[str, object], ...] = ()

    @property
    def fingerprint(self) -> str:
        return artifact_fingerprint(self)

    @property
    def orders(self) -> tuple[PaperOrder, ...]:
        return tuple(step.order for step in self.steps if step.order is not None)

    @property
    def completed_trades(self) -> int:
        return len(self.outcomes)

    @property
    def net_pnl(self) -> float:
        return sum(outcome.net_pnl for outcome in self.outcomes)


@dataclass(frozen=True, slots=True)
class _QueuedOrder:
    authorization: ExecutionAuthorization
    stop_price: float | None
    target_price: float | None
    signal_timestamp: pd.Timestamp
    signal_day: object


class HistoricalBacktestEngine:
    """Replay historical rows through the existing trading authorities."""

    def __init__(
        self,
        *,
        config: BacktestConfig | None = None,
        strategy_config: BaselineStrategyConfig | None = None,
        runtime: PaperTradingRuntime | None = None,
        broker: BrokerSimulator | None = None,
        lifecycle: PaperTradeLifecycle | None = None,
        risk_engine: RiskEngine | None = None,
    ) -> None:
        self.config = config or BacktestConfig()
        self.strategy_engine = StrategyEngine(
            StrategyEngine.coerce_config(strategy_config)
        )
        if broker is not None and runtime is not None:
            raise ValueError("provide either broker or runtime, not both")
        self.broker = broker or BrokerSimulator(runtime=runtime)
        self.runtime = self.broker.runtime
        self.lifecycle = lifecycle or PaperTradeLifecycle()
        self.risk_engine = risk_engine or RiskEngine(
            config=RiskConfig(
                target_multiple_r=self.config.target_reward_risk,
                quantity_step=self.config.quantity_step,
            )
        )
        self._trade_levels: dict[str, dict[str, float]] = {}
        self._last_marks: dict[str, float] = {}
        self._day_start_equity = self.config.starting_equity
        self._active_day: object | None = None
        self._pending_orders: dict[str, _QueuedOrder] = {}
        self._cancellations: list[dict[str, object]] = []

    def run(self, rows: pd.DataFrame) -> BacktestResult:
        working = self._prepare_rows(rows)
        if working.empty:
            return BacktestResult(steps=(), outcomes=())

        steps: list[BacktestStep] = []
        session_end_rows = self._session_end_rows(working)
        final_timestamp = working["timestamp"].max()
        if not self._pending_orders:
            self._pending_orders = {}
        if not self._cancellations:
            self._cancellations = []

        last_timestamp: pd.Timestamp | None = None
        timestamp_start_equity: float = self.config.starting_equity

        for _, row in working.iterrows():
            timestamp = pd.Timestamp(row["timestamp"])
            symbol = str(row["symbol"]).upper()
            open_price = float(row["open"])
            close_price = float(row["close"])
            current_day = timestamp.tz_convert("Asia/Kolkata").date()
            session_end = (symbol, timestamp) in session_end_rows

            if last_timestamp != timestamp:
                last_timestamp = timestamp
                realized_total = sum(outcome.net_pnl for outcome in self.lifecycle.outcomes)
                _, unrealized = self._calculate_open_gross_and_unrealized()
                timestamp_start_equity = max(1e-9, self.config.starting_equity + realized_total + unrealized)

            # 1. Fill any pending order queued from preceding candle at current candle open
            executed_order: PaperOrder | None = None
            queued = self._pending_orders.pop(symbol, None)
            if queued is not None:
                # Causal execution constraints & pre-fill capacity revalidation
                if queued.signal_day != current_day:
                    self._record_cancellation(
                        timestamp=timestamp,
                        symbol=symbol,
                        reason="EXPIRED_OVERNIGHT",
                        detail=f"Signal day {queued.signal_day} does not match current day {current_day}",
                        queued=queued,
                    )
                elif session_end:
                    self._record_cancellation(
                        timestamp=timestamp,
                        symbol=symbol,
                        reason="SESSION_END_PROHIBITED",
                        detail="Cannot execute pending entry on final session candle",
                        queued=queued,
                    )
                elif self._open_trade(symbol) is not None:
                    self._record_cancellation(
                        timestamp=timestamp,
                        symbol=symbol,
                        reason="SYMBOL_ALREADY_OPEN",
                        detail=f"Position already open for {symbol}",
                        queued=queued,
                    )
                else:
                    direction_sign = (
                        1.0
                        if queued.authorization.direction is StrategyDirection.LONG
                        else -1.0
                    )
                    slippage_rate = self.runtime.config.slippage_bps / 10_000.0
                    fill_price = open_price * (1.0 + direction_sign * slippage_rate)
                    proposed_notional = fill_price * queued.authorization.approved_quantity

                    gross_open, unrealized = self._calculate_open_gross_and_unrealized()
                    gross_other_pending = sum(
                        float(q.authorization.approved_notional)
                        for q in self._pending_orders.values()
                    )
                    projected_gross = gross_open + gross_other_pending + proposed_notional

                    realized_total = sum(outcome.net_pnl for outcome in self.lifecycle.outcomes)
                    equity = max(1e-9, self.config.starting_equity + realized_total + unrealized)
                    exposure_limit = equity * self.risk_engine.config.max_gross_exposure

                    projected_positions = len(self.lifecycle._open) + len(self._pending_orders) + 1
                    max_positions = self.risk_engine.config.max_open_positions

                    filled_today = sum(
                        1
                        for o in self.broker.journal
                        if o.status.value == "FILLED"
                        and o.timestamp.tz_convert("Asia/Kolkata").date() == current_day
                    )
                    pending_today = sum(
                        1
                        for q in self._pending_orders.values()
                        if q.signal_day == current_day
                    )
                    projected_trades = filled_today + pending_today + 1
                    max_trades = self.risk_engine.config.max_trades_per_day

                    # Pre-fill stop risk check
                    per_trade_risk_limit = timestamp_start_equity * self.risk_engine.config.risk_per_trade
                    stop_risk_breached = False
                    stop_risk_reason = "STOP_RISK_CAPACITY_EXCEEDED"
                    stop_risk_detail = ""

                    if queued.stop_price is None or queued.stop_price <= 0:
                        stop_risk_breached = True
                        stop_risk_reason = "MISSING_STOP_PRICE"
                        stop_risk_detail = "Pending order has no valid stop price"
                    else:
                        is_long = queued.authorization.direction is StrategyDirection.LONG
                        if is_long and fill_price <= queued.stop_price:
                            stop_risk_breached = True
                            stop_risk_detail = (
                                f"Proposed LONG fill price {fill_price:.2f} <= stop price {queued.stop_price:.2f}"
                            )
                        elif not is_long and fill_price >= queued.stop_price:
                            stop_risk_breached = True
                            stop_risk_detail = (
                                f"Proposed SHORT fill price {fill_price:.2f} >= stop price {queued.stop_price:.2f}"
                            )
                        else:
                            stop_distance = abs(fill_price - queued.stop_price)
                            effective_stop_risk = queued.authorization.approved_quantity * stop_distance
                            expected_slippage_allowance = queued.authorization.approved_quantity * open_price * slippage_rate
                            allowed_stop_risk = per_trade_risk_limit + expected_slippage_allowance
                            if effective_stop_risk > allowed_stop_risk + 1e-4:
                                stop_risk_breached = True
                                stop_risk_detail = (
                                    f"Effective stop risk {effective_stop_risk:.2f} exceeds limit {allowed_stop_risk:.2f} "
                                    f"(fill={fill_price:.2f}, stop={queued.stop_price:.2f})"
                                )

                    expected_slippage_allowance = queued.authorization.approved_quantity * open_price * slippage_rate
                    allowed_gross_limit = exposure_limit + expected_slippage_allowance
                    if projected_gross > allowed_gross_limit + 1e-4:
                        self._record_cancellation(
                            timestamp=timestamp,
                            symbol=symbol,
                            reason="GROSS_EXPOSURE_CAPACITY_EXCEEDED",
                            detail=f"Projected gross {projected_gross:.2f} exceeds limit {allowed_gross_limit:.2f}",
                            queued=queued,
                        )
                    elif projected_positions > max_positions:
                        self._record_cancellation(
                            timestamp=timestamp,
                            symbol=symbol,
                            reason="MAX_OPEN_POSITIONS_EXCEEDED",
                            detail=f"Projected open positions {projected_positions} exceeds limit {max_positions}",
                            queued=queued,
                        )
                    elif projected_trades > max_trades:
                        self._record_cancellation(
                            timestamp=timestamp,
                            symbol=symbol,
                            reason="MAX_DAILY_TRADES_EXCEEDED",
                            detail=f"Projected trades today {projected_trades} exceeds limit {max_trades}",
                            queued=queued,
                        )
                    elif stop_risk_breached:
                        self._record_cancellation(
                            timestamp=timestamp,
                            symbol=symbol,
                            reason=stop_risk_reason,
                            detail=stop_risk_detail,
                            queued=queued,
                        )
                    else:
                        execution_auth = replace(
                            queued.authorization,
                            timestamp=timestamp,
                            approved_notional=open_price * queued.authorization.approved_quantity,
                        )
                        executed_order = self._handle_authorized_decision(
                            authorization=execution_auth,
                            price=open_price,
                            stop_price=queued.stop_price,
                            target_price=queued.target_price,
                        )

            # 2. Manage open trade during current candle using real intrabar high and low
            self._manage_open_trade(row, timestamp)
            self._last_marks[symbol] = close_price
            self._close_expired_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=close_price,
            )

            # 3. Session end square-off
            if session_end and self._open_trade(symbol) is not None:
                self._close_trade(
                    symbol=symbol,
                    timestamp=timestamp,
                    price=close_price,
                )
                self._trade_levels.pop(symbol, None)

            # 4. Strategy decision on completed candle
            strategy_input = self._strategy_input_from_row(
                row,
                timestamp=timestamp,
                symbol=symbol,
            )
            strategy, _trace = self.strategy_engine.decide(strategy_input)

            # 5. Risk authorization on completed candle
            state = self._portfolio_state(
                timestamp=timestamp,
                symbol=symbol,
            )
            assessment = evaluate_strategy_candidate_risk(
                strategy,
                row,
                self.risk_engine,
                available_equity=float(state["equity"]),
                day_start_equity=float(state["day_start_equity"]),
                realized_pnl=float(state["realized_pnl"]),
                unrealized_pnl=float(state["unrealized_pnl"]),
                open_positions=int(state["open_positions"]),
                trades_today=int(state["trades_today"]),
                gross_exposure=float(state["gross_exposure"]),
                symbol_already_open=bool(state["symbol_already_open"]),
                liquidity_available=bool(state["liquidity_available"]),
                risk_enabled=self.config.risk_enabled,
                candidate_config=self.config.candidate_config,
            )
            risk = assessment.decision

            authorization = authorize_risk_decision(
                risk,
                approved_quantity=(
                    float(assessment.position_size)
                    if assessment.position_size is not None
                    else 0.0
                ),
                approved_notional=(
                    float(assessment.entry_price)
                    * float(assessment.position_size)
                    if assessment.entry_price is not None
                    and assessment.position_size is not None
                    else 0.0
                ),
                risk_decision_id=(
                    f"{risk.timestamp.isoformat()}:{risk.symbol}:"
                    f"{risk.risk_version}"
                ),
            )

            # 6. Queue authorized order for NEXT eligible candle
            # Signal derived from completed candle must NOT execute at current candle open or close.
            # Queues order only if:
            # - Authorization is approved
            # - Not session_end (final candle cannot open/queue a trade)
            # - timestamp < final_timestamp (cannot queue if no next candle exists in dataset)
            # - Symbol has no open trade
            if (
                not session_end
                and timestamp < final_timestamp
                and authorization.status is ExecutionAuthorizationStatus.AUTHORIZED
                and self._open_trade(symbol) is None
                and symbol not in self._pending_orders
            ):
                self._pending_orders[symbol] = _QueuedOrder(
                    authorization=authorization,
                    stop_price=assessment.stop_price,
                    target_price=assessment.target_price,
                    signal_timestamp=timestamp,
                    signal_day=current_day,
                )

            # 7. Record BacktestStep with executed_order (if filled at this step)
            current_open_gross, _ = self._calculate_open_gross_and_unrealized()
            steps.append(
                BacktestStep(
                    timestamp=timestamp,
                    symbol=symbol,
                    price=close_price,
                    strategy=strategy,
                    risk=risk,
                    authorization=authorization,
                    order=executed_order,
                    target_price=assessment.target_price,
                    stop_price=assessment.stop_price,
                    open_positions=len(self.lifecycle._open),
                    gross_exposure=current_open_gross,
                    equity=timestamp_start_equity,
                )
            )

        self._close_remaining_trades(working)
        return BacktestResult(
            steps=tuple(steps),
            outcomes=self.lifecycle.outcomes,
            cancellations=tuple(self._cancellations),
        )

    @staticmethod
    def _strategy_input_from_row(
        row: pd.Series,
        *,
        timestamp: pd.Timestamp,
        symbol: str,
    ) -> StrategyInput:
        required = (
            "vwap_distance_pct",
            "rvol_20",
            "higher_high",
            "higher_low",
            "lower_low",
            "lower_high",
        )
        return StrategyInput(
            timestamp=timestamp,
            symbol=symbol,
            decision_features={column: row[column] for column in required},
            regime=str(row["regime"]),
            regime_probability=float(row["regime_probability"]),
        )

    def _calculate_open_gross_and_unrealized(self) -> tuple[float, float]:
        open_records = self.lifecycle._open
        gross = 0.0
        unrealized = 0.0

        for open_symbol, record in open_records.items():
            order = record.get("order")
            if not isinstance(order, PaperOrder):
                continue
            quantity = float(record.get("quantity", order.quantity))
            mark = float(self._last_marks.get(open_symbol, order.fill_price))
            gross += quantity * mark
            move = (
                mark - order.fill_price
                if order.direction is StrategyDirection.LONG
                else order.fill_price - mark
            )
            unrealized += move * quantity
            unrealized -= float(record.get("entry_fees", 0.0))
        return gross, unrealized

    def _record_cancellation(
        self,
        *,
        timestamp: pd.Timestamp,
        symbol: str,
        reason: str,
        detail: str,
        queued: _QueuedOrder,
    ) -> None:
        self._cancellations.append({
            "timestamp": timestamp,
            "symbol": symbol,
            "reason": reason,
            "detail": detail,
            "approved_quantity": queued.authorization.approved_quantity,
            "approved_notional": queued.authorization.approved_notional,
            "signal_timestamp": queued.signal_timestamp,
            "signal_day": queued.signal_day,
        })

    def _portfolio_state(
        self,
        *,
        timestamp: pd.Timestamp,
        symbol: str,
    ) -> dict[str, object]:
        day = timestamp.tz_convert("Asia/Kolkata").date()
        if self._active_day != day:
            self._active_day = day
            self._day_start_equity = self._current_equity()

        open_records = self.lifecycle._open
        gross_open, unrealized = self._calculate_open_gross_and_unrealized()

        gross_pending = sum(
            float(q.authorization.approved_notional)
            for q in self._pending_orders.values()
        )
        gross = gross_open + gross_pending

        realized_total = sum(
            outcome.net_pnl for outcome in self.lifecycle.outcomes
        )
        equity = max(
            1e-9,
            self.config.starting_equity + realized_total + unrealized,
        )

        realized_today = sum(
            outcome.net_pnl
            for outcome in self.lifecycle.outcomes
            if outcome.exit_time.tz_convert("Asia/Kolkata").date() == day
        )
        filled_trades_today = sum(
            1
            for order in self.broker.journal
            if order.status.value == "FILLED"
            and order.timestamp.tz_convert("Asia/Kolkata").date() == day
        )
        pending_trades_today = sum(
            1
            for q in self._pending_orders.values()
            if q.signal_day == day
        )
        trades_today = filled_trades_today + pending_trades_today

        open_positions = len(open_records) + len(self._pending_orders)
        symbol_already_open = (
            symbol.upper() in {str(item).upper() for item in open_records}
            or symbol.upper() in self._pending_orders
        )

        return {
            "equity": equity,
            "day_start_equity": self._day_start_equity,
            "realized_pnl": realized_today,
            "unrealized_pnl": unrealized,
            "open_positions": open_positions,
            "trades_today": trades_today,
            "gross_exposure": gross,
            "symbol_already_open": symbol_already_open,
            "liquidity_available": True,
        }

    def _current_equity(self) -> float:
        return max(
            1e-9,
            self.config.starting_equity
            + sum(outcome.net_pnl for outcome in self.lifecycle.outcomes),
        )

    def _handle_authorized_decision(
        self,
        *,
        authorization: ExecutionAuthorization,
        price: float,
        stop_price: float | None,
        target_price: float | None,
    ) -> PaperOrder | None:
        symbol = authorization.symbol.upper()
        existing = self._open_trade(symbol)

        if existing is not None:
            if existing.direction is authorization.direction:
                return None
            self._close_trade(
                symbol=symbol,
                timestamp=authorization.timestamp,
                price=price,
            )

        if authorization.approved_quantity <= 0:
            raise ValueError("authorized quantity must be positive")

        order = self.broker.submit(
            authorization,
            price=price,
            quantity=authorization.approved_quantity,
            stop_price=stop_price,
        )

        if order.status.value == "FILLED":
            self.lifecycle.open(order)
            if stop_price is not None and target_price is not None:
                self._trade_levels[symbol] = {
                    "stop": float(stop_price),
                    "target": float(target_price),
                }

        return order

    def _manage_open_trade(
        self,
        row: pd.Series,
        timestamp: pd.Timestamp,
    ) -> None:
        symbol = str(row["symbol"]).upper()
        order = self._open_trade(symbol)
        if order is None:
            return

        close_price = float(row["close"])
        self.lifecycle.mark(symbol, timestamp=timestamp, price=close_price)
        levels = self._trade_levels.get(symbol)
        if levels is None:
            return

        high = float(row["high"])
        low = float(row["low"])
        if high <= 0 or low <= 0 or low > high:
            raise ValueError(
                "historical high/low prices must be positive and ordered"
            )

        stop = levels["stop"]
        target = levels["target"]

        if order.direction is StrategyDirection.LONG:
            stop_hit = low <= stop
            target_hit = high >= target
        else:
            stop_hit = high >= stop
            target_hit = low <= target

        # Conservative OHLC ambiguity rule: stop takes precedence.
        if stop_hit:
            self._close_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=stop,
            )
            self._trade_levels.pop(symbol, None)
            return

        if target_hit:
            quantity = (
                int(
                    order.quantity
                    * self.config.partial_exit_fraction
                    / self.config.quantity_step
                )
                * self.config.quantity_step
            )
            if quantity <= 0 or quantity >= order.quantity:
                self._close_trade(
                    symbol=symbol,
                    timestamp=timestamp,
                    price=target,
                )
                self._trade_levels.pop(symbol, None)
                return

            self._close_partial_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=target,
                quantity=quantity,
            )
            levels["stop"] = order.fill_price
            levels["target"] = (
                float("inf")
                if order.direction is StrategyDirection.LONG
                else -float("inf")
            )

    def _close_partial_trade(
        self,
        *,
        symbol: str,
        timestamp: pd.Timestamp,
        price: float,
        quantity: float,
    ) -> TradeOutcome:
        order = self._open_trade(symbol)
        if order is None:
            raise RuntimeError(f"no open trade exists for {symbol}")

        direction = (
            StrategyDirection.SHORT
            if order.direction is StrategyDirection.LONG
            else StrategyDirection.LONG
        )
        fill = FillModel(
            FillConfig(
                slippage_bps=self.runtime.config.slippage_bps,
            )
        ).fill(
            price=price,
            quantity=quantity,
            direction=direction,
        )
        exit_fees = TransactionCostModel(
            CostConfig(
                brokerage_bps=self.runtime.config.fee_bps,
            )
        ).calculate(
            price=fill.fill_price,
            quantity=quantity,
        ).total

        return self.lifecycle.close_partial(
            symbol,
            timestamp=timestamp,
            price=fill.fill_price,
            quantity=quantity,
            exit_fees=exit_fees,
            exit_slippage_cost=fill.slippage_cost,
            reference_price=price,
        )

    def _close_expired_trade(
        self,
        *,
        symbol: str,
        timestamp: pd.Timestamp,
        price: float,
    ) -> None:
        order = self._open_trade(symbol)
        if order is None:
            return
        if timestamp - order.timestamp >= timedelta(
            minutes=self.config.max_holding_minutes
        ):
            self._close_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=price,
            )
            self._trade_levels.pop(symbol, None)

    @staticmethod
    def _session_end_rows(rows: pd.DataFrame) -> set[tuple[str, pd.Timestamp]]:
        indexed = rows.assign(
            _ist_day=rows["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date,
            _symbol=rows["symbol"].astype(str).str.upper(),
        )
        return {
            (str(symbol).upper(), pd.Timestamp(timestamp))
            for (symbol, _day), timestamp in indexed.groupby(
                ["_symbol", "_ist_day"],
                sort=False,
            )["timestamp"].max().items()
        }

    def _close_remaining_trades(self, rows: pd.DataFrame) -> None:
        for symbol, group in rows.groupby("symbol", sort=False):
            symbol = str(symbol).upper()
            if self._open_trade(symbol) is None:
                continue
            final_row = group.iloc[-1]
            self._close_trade(
                symbol=symbol,
                timestamp=pd.Timestamp(final_row["timestamp"]),
                price=float(final_row[self.config.price_column]),
            )
            self._trade_levels.pop(symbol, None)

    def _close_trade(
        self,
        *,
        symbol: str,
        timestamp: pd.Timestamp,
        price: float,
    ) -> TradeOutcome:
        order = self._open_trade(symbol)
        if order is None:
            raise RuntimeError(f"no open trade exists for {symbol}")

        direction = (
            StrategyDirection.SHORT
            if order.direction is StrategyDirection.LONG
            else StrategyDirection.LONG
        )
        fill = FillModel(
            FillConfig(
                slippage_bps=self.runtime.config.slippage_bps,
            )
        ).fill(
            price=price,
            quantity=order.quantity,
            direction=direction,
        )
        exit_fees = TransactionCostModel(
            CostConfig(
                brokerage_bps=self.runtime.config.fee_bps,
            )
        ).calculate(
            price=fill.fill_price,
            quantity=order.quantity,
        ).total

        return self.lifecycle.close(
            symbol,
            timestamp=timestamp,
            price=fill.fill_price,
            exit_fees=exit_fees,
            exit_slippage_cost=fill.slippage_cost,
            reference_price=price,
        )

    def _open_trade(self, symbol: str) -> PaperOrder | None:
        record = self.lifecycle._open.get(symbol)
        if record is None:
            return None
        order = record.get("order")
        if not isinstance(order, PaperOrder):
            return None

        quantity = float(record.get("quantity", order.quantity))
        if quantity == order.quantity:
            return order

        return PaperOrder(
            timestamp=order.timestamp,
            symbol=order.symbol,
            direction=order.direction,
            requested_price=order.requested_price,
            fill_price=order.fill_price,
            quantity=quantity,
            status=order.status,
            fees=float(record.get("entry_fees", order.fees)),
            slippage_cost=float(
                record.get("entry_slippage_cost", order.slippage_cost)
            ),
            reason=order.reason,
            stop_price=getattr(order, "stop_price", None),
        )

    @staticmethod
    def _prepare_rows(rows: pd.DataFrame) -> pd.DataFrame:
        if not isinstance(rows, pd.DataFrame):
            raise TypeError("rows must be a pandas DataFrame")
        if rows.empty:
            return rows.copy()

        required = {
            "timestamp",
            "symbol",
            "open",
            "high",
            "low",
            "close",
            "regime",
            "regime_probability",
            "vwap_distance_pct",
            "rvol_20",
            "higher_high",
            "higher_low",
            "lower_low",
            "lower_high",
        }
        missing = required.difference(rows.columns)
        if missing:
            raise ValueError(
                "backtest rows are missing required columns: "
                f"{sorted(missing)}"
            )

        working = rows.copy(deep=True)
        working["timestamp"] = pd.to_datetime(
            working["timestamp"],
            utc=True,
            errors="raise",
        )
        if working["timestamp"].isna().any():
            raise ValueError("backtest timestamps must not be missing")
        if working["symbol"].isna().any():
            raise ValueError("backtest symbols must not be missing")

        symbols = working["symbol"].astype(str).str.strip().str.upper()
        if symbols.eq("").any():
            raise ValueError("backtest symbols must not be empty")
        working["symbol"] = symbols

        for column in ("open", "high", "low", "close"):
            values = pd.to_numeric(working[column], errors="coerce")
            if values.isna().any() or (values <= 0).any():
                raise ValueError(
                    f"backtest {column} prices must be positive and numeric"
                )

        high = pd.to_numeric(working["high"], errors="coerce")
        low = pd.to_numeric(working["low"], errors="coerce")
        open_price = pd.to_numeric(working["open"], errors="coerce")
        close_price = pd.to_numeric(working["close"], errors="coerce")

        if (high < low).any():
            raise ValueError("backtest high prices must be >= low prices")
        if (high < open_price).any() or (high < close_price).any():
            raise ValueError("backtest high prices must be >= max(open, close)")
        if (low > open_price).any() or (low > close_price).any():
            raise ValueError("backtest low prices must be <= min(open, close)")

        if "volume" in working.columns:
            volume = pd.to_numeric(working["volume"], errors="coerce")
            if volume.isna().any() or (volume <= 0).any():
                raise ValueError(
                    "backtest volume must be positive when provided"
                )

        if working.duplicated(
            subset=["symbol", "timestamp"],
            keep=False,
        ).any():
            raise ValueError(
                "backtest rows contain duplicate symbol/timestamp decisions"
            )

        return working.sort_values(
            ["timestamp", "symbol"],
            kind="stable",
        ).reset_index(drop=True)
