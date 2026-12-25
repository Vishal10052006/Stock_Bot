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
from enum import Enum
import math

import pandas as pd

from backtesting.broker_simulator import BrokerSimulator
from backtesting.fills import FillConfig, FillModel
from backtesting.costs import CostConfig, TransactionCostModel
from core.fills import ExitReason, IntrabarOrder, resolve_intrabar_exit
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


class FillTimingMode(str, Enum):
    """When an authorized signal is filled relative to the decision bar."""

    SAME_BAR_CLOSE = "SAME_BAR_CLOSE"
    NEXT_BAR_OPEN = "NEXT_BAR_OPEN"
    DELAY_N_BARS = "DELAY_N_BARS"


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
    cost_mode: str = "zerodha_discount"
    slippage_mode: str = "nse_intraday"
    fill_timing_mode: FillTimingMode = FillTimingMode.NEXT_BAR_OPEN
    fill_delay_bars: int = 0
    intrabar_order: IntrabarOrder = IntrabarOrder.STOP_FIRST
    sizing_policy: str | None = None
    advisory_position_cap_fraction: float = 0.75
    advisory_max_concurrent_positions: int = 1

    @classmethod
    def realistic(cls, **kwargs: object) -> "BacktestConfig":
        """Construct a BacktestConfig with realistic NSE intraday costs and slippage."""
        kwargs.setdefault("cost_mode", "nse_intraday")
        kwargs.setdefault("slippage_mode", "nse_intraday")
        return cls(**kwargs)  # type: ignore[arg-type]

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
        if self.cost_mode not in {
            "legacy_bps",
            "nse_intraday",
            "zerodha_discount",
            "navia_zero",
            "upstox_standard",
        }:
            raise ValueError(f"unsupported cost_mode: {self.cost_mode!r}")
        if self.slippage_mode not in {"legacy_fixed", "nse_intraday"}:
            raise ValueError(f"unsupported slippage_mode: {self.slippage_mode!r}")
        if not isinstance(self.fill_timing_mode, FillTimingMode):
            raise ValueError(f"unsupported fill_timing_mode: {self.fill_timing_mode!r}")
        if not isinstance(self.intrabar_order, IntrabarOrder):
            object.__setattr__(self, "intrabar_order", IntrabarOrder(str(self.intrabar_order)))
        if self.fill_delay_bars < 0:
            raise ValueError("fill_delay_bars must be non-negative")
        if (
            self.fill_timing_mode is FillTimingMode.DELAY_N_BARS
            and self.fill_delay_bars < 1
        ):
            raise ValueError("fill_delay_bars must be >= 1 for DELAY_N_BARS")
        if self.sizing_policy not in (None, "advisory_clamped_v1"):
            raise ValueError(f"unsupported sizing_policy: {self.sizing_policy!r}")
        if not 0 < float(self.advisory_position_cap_fraction) <= 0.75:
            raise ValueError("advisory_position_cap_fraction must be in (0, 0.75]")
        if self.advisory_max_concurrent_positions < 1:
            raise ValueError("advisory_max_concurrent_positions must be >= 1")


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


@dataclass(frozen=True, slots=True)
class BacktestResult:
    """Immutable result of one historical backtest run."""

    steps: tuple[BacktestStep, ...]
    outcomes: tuple[TradeOutcome, ...]
    ambiguous_bar_count: int = 0
    managed_bar_count: int = 0

    @property
    def ambiguous_bar_rate(self) -> float:
        return (
            float(self.ambiguous_bar_count) / float(self.managed_bar_count)
            if self.managed_bar_count > 0
            else 0.0
        )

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


class _DictSeriesRow(dict):
    """Lightweight dict-backed row providing `.index` lookup without pd.Series overhead."""

    __slots__ = ()

    @property
    def index(self) -> "_DictSeriesRow":
        return self


class HistoricalBacktestEngine:
    """Replay historical rows through the existing trading authorities."""

    def __init__(
        self,
        *,
        config: BacktestConfig | None = None,
        strategy_config: BaselineStrategyConfig | StrategyConfig | None = None,
        runtime: PaperTradingRuntime | None = None,
        broker: BrokerSimulator | None = None,
        lifecycle: PaperTradeLifecycle | None = None,
        risk_engine: RiskEngine | None = None,
        strategy_engine: StrategyEngine | None = None,
        cost_model: TransactionCostModel | None = None,
        fill_model: FillModel | None = None,
    ) -> None:
        self.config = config or BacktestConfig()
        if strategy_engine is not None:
            self.strategy_engine = strategy_engine
        else:
            self.strategy_engine = StrategyEngine(
                StrategyEngine.coerce_config(strategy_config)
            )
        if broker is not None and runtime is not None:
            raise ValueError("provide either broker or runtime, not both")
        self.broker = broker or BrokerSimulator(runtime=runtime)
        self.runtime = self.broker.runtime
        if cost_model is not None:
            self.cost_model = cost_model
        elif (
            self.config.cost_mode in {"zerodha_discount", "navia_zero", "upstox_standard"}
            and runtime is None
            and broker is None
        ):
            self.cost_model = TransactionCostModel(
                CostConfig.from_2026_preset(self.config.cost_mode)
            )
        elif self.config.cost_mode == "nse_intraday" and runtime is None and broker is None:
            self.cost_model = TransactionCostModel(
                CostConfig.nse_intraday_upstox()
            )
        else:
            self.cost_model = TransactionCostModel(
                CostConfig.legacy(brokerage_bps=self.runtime.config.fee_bps)
            )
        if fill_model is not None:
            self.fill_model = fill_model
        elif self.config.slippage_mode == "nse_intraday" and runtime is None and broker is None:
            self.fill_model = FillModel(FillConfig.nse_intraday())
        else:
            self.fill_model = FillModel(
                FillConfig.legacy(slippage_bps=self.runtime.config.slippage_bps)
            )
        self.lifecycle = lifecycle or PaperTradeLifecycle()
        self.risk_engine = risk_engine or RiskEngine(
            config=RiskConfig(
                target_multiple_r=self.config.target_reward_risk,
                quantity_step=self.config.quantity_step,
            )
        )
        self._trade_levels: dict[str, dict[str, float]] = {}
        self._last_marks: dict[str, float] = {}
        self._prev_bar_vol_bps: dict[str, float] = {}
        self._day_start_equity = self.config.starting_equity
        self._active_day: object | None = None
        self._ambiguous_bar_count = 0
        self._managed_bar_count = 0

    def run(self, rows: pd.DataFrame) -> BacktestResult:
        self._ambiguous_bar_count = 0
        self._managed_bar_count = 0
        working = self._prepare_rows(
            rows,
            require_positive_volume=(self.fill_model.config.mode == "legacy_fixed"),
        )
        if working.empty:
            return BacktestResult(steps=(), outcomes=())

        steps: list[BacktestStep] = []
        session_end_rows = self._session_end_rows(working)
        final_timestamp = working["timestamp"].max()
        pending_entries: dict[str, dict[str, object]] = {}

        cols = tuple(working.columns)
        col_lists = [working[c].tolist() for c in cols]
        empty_series = pd.Series(dtype="float64")

        for vals in zip(*col_lists):
            row = _DictSeriesRow(zip(cols, vals))
            raw_ts = row["timestamp"]
            timestamp = raw_ts if isinstance(raw_ts, pd.Timestamp) else pd.Timestamp(raw_ts)
            symbol = str(row["symbol"]).upper()
            price = float(row[self.config.price_column])
            open_price = (
                float(row["open"])
                if "open" in row.index and pd.notna(row["open"])
                else price
            )
            bar_volume = (
                float(row["volume"])
                if "volume" in row.index and pd.notna(row["volume"])
                else None
            )
            prev_vol_bps = self._prev_bar_vol_bps.get(symbol, 0.0)
            session_end = (symbol, timestamp) in session_end_rows

            delayed_order: PaperOrder | None = None
            if symbol in pending_entries:
                pending = pending_entries[symbol]
                remaining = int(pending["remaining_bars"]) - 1
                if remaining <= 0:
                    pending_entries.pop(symbol)
                    if not session_end and timestamp < final_timestamp:
                        auth = pending["authorization"]
                        assert isinstance(auth, ExecutionAuthorization)
                        delayed_auth = replace(auth, timestamp=timestamp)
                        pb_sl_bps = pending.get("stop_bps")
                        pb_tp_bps = pending.get("target_bps")
                        stop_use = pending["stop_price"]
                        target_use = pending["target_price"]
                        if pb_sl_bps is not None and pb_tp_bps is not None and open_price > 0.0:
                            sl_b = float(pb_sl_bps) / 10_000.0  # type: ignore[arg-type]
                            tp_b = float(pb_tp_bps) / 10_000.0  # type: ignore[arg-type]
                            if delayed_auth.direction is StrategyDirection.LONG:
                                stop_use = open_price * (1.0 - sl_b)
                                target_use = open_price * (1.0 + tp_b)
                            else:
                                stop_use = open_price * (1.0 + sl_b)
                                target_use = open_price * (1.0 - tp_b)
                        delayed_order = self._handle_authorized_decision(
                            authorization=delayed_auth,
                            price=open_price,
                            stop_price=stop_use,  # type: ignore[arg-type]
                            target_price=target_use,  # type: ignore[arg-type]
                            trail_atr_mult=pending.get("trail_atr_mult"),  # type: ignore[arg-type]
                            eod_cutoff_minute=pending.get("eod_cutoff_minute"),  # type: ignore[arg-type]
                            volatility_bps=prev_vol_bps,
                            bar_volume=bar_volume,
                        )
                else:
                    pending["remaining_bars"] = remaining

            self._manage_open_trade(
                row,
                timestamp,
                volatility_bps=prev_vol_bps,
                bar_volume=bar_volume,
            )
            self._last_marks[symbol] = price
            self._close_expired_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=price,
                volatility_bps=prev_vol_bps,
                bar_volume=bar_volume,
            )

            if session_end:
                pending_entries.pop(symbol, None)
            if session_end and self._open_trade(symbol) is not None:
                self._close_trade(
                    symbol=symbol,
                    timestamp=timestamp,
                    price=price,
                    volatility_bps=prev_vol_bps,
                    bar_volume=bar_volume,
                )
                self._trade_levels.pop(symbol, None)

            strategy_input = self._strategy_input_from_row(
                row,
                timestamp=timestamp,
                symbol=symbol,
            )
            strategy, _trace = self.strategy_engine.decide(strategy_input)

            state = self._portfolio_state(
                timestamp=timestamp,
                symbol=symbol,
            )
            assessment = evaluate_strategy_candidate_risk(
                strategy,
                empty_series if strategy.direction is StrategyDirection.NO_TRADE else pd.Series(row),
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
                candidate_config=replace(
                    self.config.candidate_config,
                    entry_method="DECISION_CLOSE",
                ),
            )
            risk = assessment.decision

            approved_qty = (
                float(assessment.position_size)
                if assessment.position_size is not None
                else 0.0
            )
            approved_notional = (
                float(assessment.entry_price) * approved_qty
                if assessment.entry_price is not None
                else 0.0
            )
            eff_risk = risk
            if (
                self.config.sizing_policy == "advisory_clamped_v1"
                and strategy.direction is not StrategyDirection.NO_TRADE
                and assessment.entry_price is not None
                and float(assessment.entry_price) > 0
                and assessment.stop_price is not None
            ):
                reason_str = str(getattr(risk.reason, "value", risk.reason) or "")
                reason_code_str = str(getattr(getattr(risk, "reason_code", None), "value", getattr(risk, "reason_code", "")) or "")
                cap_tokens = (
                    "MAX_GROSS_EXPOSURE",
                    "SYMBOL_EXPOSURE_LIMIT",
                    "POSITION_SIZE_EXCEEDS_MAX_NOTIONAL",
                    "GROSS_EXPOSURE_LIMIT",
                    "INVALID_QUANTITY",
                    "MAX_GROSS_EXPOSURE_EXCEEDED",
                    "POSITION_NOTIONAL_EXCEEDED",
                )
                non_cap_block = (
                    str(getattr(risk.status, "value", risk.status)) != "APPROVED"
                    and reason_str not in cap_tokens
                    and reason_code_str not in cap_tokens
                )
                equity_now = float(state["equity"])
                entry_p = float(assessment.entry_price)
                stop_dist = abs(entry_p - float(assessment.stop_price))
                risk_budget = equity_now * float(
                    getattr(self.risk_engine.config, "risk_per_trade_fraction", 0.005)
                )
                risk_qty = (
                    float(assessment.position_size)
                    if (assessment.position_size is not None and float(assessment.position_size) > 0)
                    else (float(math.floor(risk_budget / stop_dist)) if stop_dist > 0 else 0.0)
                )
                cap_qty = float(
                    math.floor(
                        float(self.config.advisory_position_cap_fraction)
                        * equity_now
                        / entry_p
                    )
                )
                clamped_qty = float(min(risk_qty, cap_qty))
                clamped_notional = clamped_qty * entry_p
                can_open = (
                    not non_cap_block
                    and not bool(state["symbol_already_open"])
                    and int(state["open_positions"]) < int(self.config.advisory_max_concurrent_positions)
                    and (float(state["gross_exposure"]) + clamped_notional) <= (0.75 * equity_now + 1e-6)
                    and clamped_qty >= 1.0
                )
                if can_open:
                    approved_qty = clamped_qty
                    approved_notional = clamped_notional
                    from dataclasses import replace as _dc_replace
                    eff_risk = _dc_replace(
                        risk,
                        status=type(risk.status)("APPROVED"),
                        approved_quantity=clamped_qty,
                        approved_notional=clamped_notional,
                    )

            authorization = authorize_risk_decision(
                eff_risk,
                approved_quantity=approved_qty,
                approved_notional=approved_notional,
                risk_decision_id=(
                    f"{eff_risk.timestamp.isoformat()}:{eff_risk.symbol}:"
                    f"{eff_risk.risk_version}"
                ),
            )

            order: PaperOrder | None = delayed_order
            if (
                not session_end
                and timestamp < final_timestamp
                and authorization.status is ExecutionAuthorizationStatus.AUTHORIZED
            ):
                if self.config.fill_timing_mode is FillTimingMode.SAME_BAR_CLOSE:
                    order = self._handle_authorized_decision(
                        authorization=authorization,
                        price=price,
                        stop_price=assessment.stop_price,
                        target_price=assessment.target_price,
                        trail_atr_mult=strategy.trail_atr_mult,
                        eod_cutoff_minute=strategy.eod_cutoff_minute,
                        volatility_bps=prev_vol_bps,
                        bar_volume=bar_volume,
                    )
                else:
                    delay = (
                        1
                        if self.config.fill_timing_mode is FillTimingMode.NEXT_BAR_OPEN
                        else self.config.fill_delay_bars
                    )
                    if self._open_trade(symbol) is None and symbol not in pending_entries:
                        pending_entries[symbol] = {
                            "authorization": authorization,
                            "stop_price": assessment.stop_price,
                            "target_price": assessment.target_price,
                            "stop_bps": strategy.stop_bps,
                            "target_bps": strategy.target_bps,
                            "trail_atr_mult": strategy.trail_atr_mult,
                            "eod_cutoff_minute": strategy.eod_cutoff_minute,
                            "remaining_bars": delay,
                        }

            # Update strictly causal prior-bar volatility after all bar t decisions/fills.
            high_val = float(row["high"]) if "high" in row.index and pd.notna(row["high"]) else price
            low_val = float(row["low"]) if "low" in row.index and pd.notna(row["low"]) else price
            if price > 0 and high_val >= low_val:
                self._prev_bar_vol_bps[symbol] = (high_val - low_val) / price * 10_000.0

            steps.append(
                BacktestStep(
                    timestamp=timestamp,
                    symbol=symbol,
                    price=price,
                    strategy=strategy,
                    risk=risk,
                    authorization=authorization,
                    order=order,
                    target_price=assessment.target_price,
                    stop_price=assessment.stop_price,
                )
            )

        self._close_remaining_trades(working)
        return BacktestResult(
            steps=tuple(steps),
            outcomes=self.lifecycle.outcomes,
            ambiguous_bar_count=int(self._ambiguous_bar_count),
            managed_bar_count=int(self._managed_bar_count),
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
        optional_playbook = (
            "playbook_dir",
            "playbook_name",
            "playbook_stop_bps",
            "playbook_target_bps",
            "playbook_eod_minute",
            "playbook_trail_atr_mult",
            "m1_orb_wide_dir",
            "m1_orb_wide_sl_bps",
            "m1_orb_wide_tp_bps",
            "m1_vwap_mr_dir",
            "m1_vwap_mr_sl_bps",
            "m1_vwap_mr_tp_bps",
            "m1_gap_and_go_dir",
            "m1_gap_and_go_sl_bps",
            "m1_gap_and_go_tp_bps",
            "m1_pdh_pdl_sweep_dir",
            "m1_pdh_pdl_sweep_sl_bps",
            "m1_pdh_pdl_sweep_tp_bps",
        )
        feats = {column: row[column] for column in required}
        for opt_col in optional_playbook:
            if opt_col in row.index:
                feats[opt_col] = row[opt_col]
        pred = row.get("prediction", None) if hasattr(row, "get") else None
        if pred is not None and pd.isna(pred):
            pred = None
        return StrategyInput(
            timestamp=timestamp,
            symbol=symbol,
            decision_features=feats,
            prediction=pred,
            regime=str(row["regime"]),
            regime_probability=float(row["regime_probability"]),
        )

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

        outcomes = self.lifecycle.outcomes
        n_out = len(outcomes)
        cached_out_idx = getattr(self, "_ps_out_idx", -1)
        if cached_out_idx < 0 or n_out < cached_out_idx:
            self._ps_out_idx = 0
            self._ps_realized_total = 0.0
            self._ps_realized_by_day: dict[object, float] = {}
        while self._ps_out_idx < n_out:
            outcome = outcomes[self._ps_out_idx]
            pnl = float(outcome.net_pnl)
            self._ps_realized_total += pnl
            o_day = outcome.exit_time.tz_convert("Asia/Kolkata").date()
            self._ps_realized_by_day[o_day] = self._ps_realized_by_day.get(o_day, 0.0) + pnl
            self._ps_out_idx += 1

        realized_total = self._ps_realized_total
        equity = max(
            1e-9,
            self.config.starting_equity + realized_total + unrealized,
        )

        realized_today = self._ps_realized_by_day.get(day, 0.0)

        journal = self.broker.journal
        n_jnl = len(journal)
        cached_jnl_idx = getattr(self, "_ps_jnl_idx", -1)
        if cached_jnl_idx < 0 or n_jnl < cached_jnl_idx:
            self._ps_jnl_idx = 0
            self._ps_trades_by_day: dict[object, int] = {}
        while self._ps_jnl_idx < n_jnl:
            order = journal[self._ps_jnl_idx]
            if order.status.value == "FILLED":
                j_day = order.timestamp.tz_convert("Asia/Kolkata").date()
                self._ps_trades_by_day[j_day] = self._ps_trades_by_day.get(j_day, 0) + 1
            self._ps_jnl_idx += 1

        trades_today = self._ps_trades_by_day.get(day, 0)

        return {
            "equity": equity,
            "day_start_equity": self._day_start_equity,
            "realized_pnl": realized_today,
            "unrealized_pnl": unrealized,
            "open_positions": len(open_records),
            "trades_today": trades_today,
            "gross_exposure": gross,
            "symbol_already_open": (
                symbol.upper()
                in {str(item).upper() for item in open_records}
            ),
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
        trail_atr_mult: float | None = None,
        eod_cutoff_minute: int | None = None,
        volatility_bps: float | None = None,
        bar_volume: float | None = None,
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
                volatility_bps=volatility_bps,
                bar_volume=bar_volume,
            )

        if authorization.approved_quantity <= 0:
            raise ValueError("authorized quantity must be positive")

        order = self.broker.submit(
            authorization,
            price=price,
            quantity=authorization.approved_quantity,
            cost_model=self.cost_model,
            fill_model=self.fill_model,
            volatility_bps=volatility_bps,
            bar_volume=bar_volume,
        )

        if order.status.value == "FILLED":
            self.lifecycle.open(order, stop_price=stop_price)
            if stop_price is not None and target_price is not None:
                lvl_rec: dict[str, float] = {
                    "stop": float(stop_price),
                    "target": float(target_price),
                    "initial_stop": float(stop_price),
                }
                if trail_atr_mult is not None and math.isfinite(float(trail_atr_mult)) and float(trail_atr_mult) > 0:
                    lvl_rec["trail_atr_mult"] = float(trail_atr_mult)
                if eod_cutoff_minute is not None:
                    lvl_rec["eod_cutoff_minute"] = float(eod_cutoff_minute)
                self._trade_levels[symbol] = lvl_rec

        return order

    def _apply_runner_eod_and_trailing_stop(
        self,
        *,
        symbol: str,
        order: PaperOrder,
        levels: dict[str, float],
        row: pd.Series,
        timestamp: pd.Timestamp,
        close_price: float,
        volatility_bps: float | None,
        bar_volume: float | None,
    ) -> None:
        """Enforce EOD cutoff and ATR trailing-stop ratcheting on an open leg/runner."""
        eod_cut = levels.get("eod_cutoff_minute")
        if eod_cut is not None:
            t_ist = timestamp.tz_convert("Asia/Kolkata") if timestamp.tzinfo is not None else timestamp
            if (t_ist.hour * 60 + t_ist.minute) >= int(eod_cut):
                self._close_trade(
                    symbol=symbol,
                    timestamp=timestamp,
                    price=close_price,
                    volatility_bps=volatility_bps,
                    bar_volume=bar_volume,
                )
                self._trade_levels.pop(symbol, None)
                return

        trail_mult = levels.get("trail_atr_mult")
        atr_val = row.get("atr_14_causal") if "atr_14_causal" in row.index else row.get("atr_14")
        if trail_mult is not None and atr_val is not None and pd.notna(atr_val) and float(atr_val) > 0:
            trail_dist = float(trail_mult) * float(atr_val)
            cur_stop = float(levels["stop"])
            if order.direction is StrategyDirection.LONG:
                levels["stop"] = max(cur_stop, close_price - trail_dist)
            else:
                levels["stop"] = min(cur_stop, close_price + trail_dist)

    def _manage_open_trade(
        self,
        row: pd.Series,
        timestamp: pd.Timestamp,
        *,
        volatility_bps: float | None = None,
        bar_volume: float | None = None,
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

        bar_open = (
            float(row["open"])
            if "open" in row.index and pd.notna(row["open"]) and float(row["open"]) > 0
            else close_price
        )
        high = float(row.get("high", close_price))
        low = float(row.get("low", close_price))
        if high <= 0 or low <= 0 or low > high:
            raise ValueError(
                "historical high/low prices must be positive and ordered"
            )

        stop = levels["stop"]
        target = levels["target"]

        # Post-partial-target runner state uses non-finite target sentinel; still runs EOD + trail ratchets.
        if not math.isfinite(target):
            self._managed_bar_count += 1
            stop_hit = (
                low <= stop
                if order.direction is StrategyDirection.LONG
                else high >= stop
            )
            if stop_hit:
                gapped_stop = (
                    bar_open <= stop
                    if order.direction is StrategyDirection.LONG
                    else bar_open >= stop
                )
                self._close_trade(
                    symbol=symbol,
                    timestamp=timestamp,
                    price=bar_open if gapped_stop else stop,
                    volatility_bps=volatility_bps,
                    bar_volume=bar_volume,
                )
                self._trade_levels.pop(symbol, None)
                return
            self._apply_runner_eod_and_trailing_stop(
                symbol=symbol,
                order=order,
                levels=levels,
                row=row,
                timestamp=timestamp,
                close_price=close_price,
                volatility_bps=volatility_bps,
                bar_volume=bar_volume,
            )
            return

        self._managed_bar_count += 1
        exit_res = resolve_intrabar_exit(
            direction=order.direction.value,
            bar_open=bar_open,
            bar_high=high,
            bar_low=low,
            stop_price=stop,
            target_price=target,
            mode=self.config.intrabar_order,
        )
        if exit_res.ambiguous_bar:
            self._ambiguous_bar_count += 1
        if not exit_res.triggered:
            self._apply_runner_eod_and_trailing_stop(
                symbol=symbol,
                order=order,
                levels=levels,
                row=row,
                timestamp=timestamp,
                close_price=close_price,
                volatility_bps=volatility_bps,
                bar_volume=bar_volume,
            )
            return

        if exit_res.reason is ExitReason.STOP_LOSS:
            self._close_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=exit_res.exit_price,
                volatility_bps=volatility_bps,
                bar_volume=bar_volume,
            )
            self._trade_levels.pop(symbol, None)
            return

        if exit_res.reason is ExitReason.TARGET_PROFIT:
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
                    price=exit_res.exit_price,
                    volatility_bps=volatility_bps,
                    bar_volume=bar_volume,
                )
                self._trade_levels.pop(symbol, None)
                return

            self._close_partial_trade(
                symbol=symbol,
                timestamp=timestamp,
                price=exit_res.exit_price,
                quantity=quantity,
                volatility_bps=volatility_bps,
                bar_volume=bar_volume,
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
        volatility_bps: float | None = None,
        bar_volume: float | None = None,
    ) -> TradeOutcome:
        order = self._open_trade(symbol)
        if order is None:
            raise RuntimeError(f"no open trade exists for {symbol}")

        direction = (
            StrategyDirection.SHORT
            if order.direction is StrategyDirection.LONG
            else StrategyDirection.LONG
        )
        fill = self.fill_model.fill(
            price=price,
            quantity=quantity,
            direction=direction,
            volatility_bps=volatility_bps,
            bar_volume=bar_volume,
            timestamp=timestamp,
        )
        if fill.rejected:
            # Forced exit fallback if bar volume is unavailable/zero on an open position.
            fallback_bps = self.fill_model.config.min_bps if self.fill_model.config.mode == "nse_intraday" else self.runtime.config.slippage_bps
            fill = FillModel(FillConfig.legacy(slippage_bps=fallback_bps)).fill(
                price=price,
                quantity=quantity,
                direction=direction,
            )
        exit_qty = float(fill.quantity)
        exit_breakdown = self.cost_model.calculate(
            price=fill.fill_price,
            quantity=exit_qty,
            side=direction,
        )

        return self.lifecycle.close_partial(
            symbol,
            timestamp=timestamp,
            price=fill.fill_price,
            quantity=exit_qty,
            exit_fees=exit_breakdown.total,
            exit_slippage_cost=fill.slippage_cost,
            reference_price=price,
            exit_cost_breakdown=exit_breakdown.to_dict(),
        )

    def _close_expired_trade(
        self,
        *,
        symbol: str,
        timestamp: pd.Timestamp,
        price: float,
        volatility_bps: float | None = None,
        bar_volume: float | None = None,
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
                volatility_bps=volatility_bps,
                bar_volume=bar_volume,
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
        volatility_bps: float | None = None,
        bar_volume: float | None = None,
    ) -> TradeOutcome:
        order = self._open_trade(symbol)
        if order is None:
            raise RuntimeError(f"no open trade exists for {symbol}")

        direction = (
            StrategyDirection.SHORT
            if order.direction is StrategyDirection.LONG
            else StrategyDirection.LONG
        )
        fill = self.fill_model.fill(
            price=price,
            quantity=order.quantity,
            direction=direction,
            volatility_bps=volatility_bps,
            bar_volume=bar_volume,
            timestamp=timestamp,
        )
        if fill.rejected or fill.quantity < order.quantity:
            # Forced close must liquidate the full open position; use applied_bps if non-rejected else min_bps.
            applied_bps = (
                fill.slippage_bps_applied
                if not fill.rejected and fill.slippage_bps_applied > 0
                else (self.fill_model.config.min_bps if self.fill_model.config.mode == "nse_intraday" else self.runtime.config.slippage_bps)
            )
            fill = FillModel(FillConfig.legacy(slippage_bps=applied_bps)).fill(
                price=price,
                quantity=order.quantity,
                direction=direction,
            )
        exit_breakdown = self.cost_model.calculate(
            price=fill.fill_price,
            quantity=order.quantity,
            side=direction,
        )

        return self.lifecycle.close(
            symbol,
            timestamp=timestamp,
            price=fill.fill_price,
            exit_fees=exit_breakdown.total,
            exit_slippage_cost=fill.slippage_cost,
            reference_price=price,
            exit_cost_breakdown=exit_breakdown.to_dict(),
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
        )

    @staticmethod
    def _prepare_rows(
        rows: pd.DataFrame,
        *,
        require_positive_volume: bool = True,
    ) -> pd.DataFrame:
        if not isinstance(rows, pd.DataFrame):
            raise TypeError("rows must be a pandas DataFrame")
        if rows.empty:
            return rows.copy()

        required = {
            "timestamp",
            "symbol",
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

        # Prefer corporate-action-adjusted OHLCV columns when present and valid
        for raw_col, adj_col in (
            ("open", "adj_open"),
            ("high", "adj_high"),
            ("low", "adj_low"),
            ("close", "adj_close"),
            ("volume", "adj_volume"),
        ):
            if adj_col in working.columns:
                adj_vals = pd.to_numeric(working[adj_col], errors="coerce")
                if not adj_vals.isna().any() and (adj_vals > 0).all():
                    working[raw_col] = adj_vals

        for column in ("close",):
            values = pd.to_numeric(working[column], errors="coerce")
            if values.isna().any() or (values <= 0).any():
                raise ValueError(
                    f"backtest {column} prices must be positive and numeric"
                )

        if "high" in working.columns and "low" in working.columns:
            high = pd.to_numeric(working["high"], errors="coerce")
            low = pd.to_numeric(working["low"], errors="coerce")
            if high.isna().any() or low.isna().any():
                raise ValueError("backtest high/low prices must be numeric")
            if (high <= 0).any() or (low <= 0).any():
                raise ValueError("backtest high/low prices must be positive")
            if (high < low).any():
                raise ValueError("backtest high prices must be >= low prices")

        if "volume" in working.columns and require_positive_volume:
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
