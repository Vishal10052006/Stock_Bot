"""AB-35 deterministic paper decision loop.

Connects the existing Strategy -> Risk -> ExecutionAuthorization ->
PaperTradingRuntime boundaries for a chronological sequence of decision-time
rows. Prediction remains an upstream model output because the current
Phase 8 baseline strategy contract does not consume prediction probabilities.
"""
from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from enum import Enum
import hashlib
import json
from typing import Mapping

import pandas as pd

from experiments.paper_journal import PaperEvidenceJournal, PaperEvidenceRecord, persist_paper_decision_run
from execution.trading_execution import (
    ExecutionAuthorization,
    authorize_risk_decision,
)
from paper.runtime import PaperOrder, PaperTradingRuntime
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.paper.lifecycle import TradeOutcome
from trading.risk.engine import RiskAssessment, RiskConfig, RiskEngine
from trading.risk.gate import RiskDecision, RiskDecisionStatus
from trading.risk.pipeline import evaluate_strategy_candidate_risk
from trading.strategy.engine import StrategyEngine
from trading.strategy.models import BaselineStrategyConfig, StrategyConfig, StrategyDecision, StrategyInput
from monitoring import (
    ExecutionMonitoringSnapshot,
    MonitoringRuntime,
    RiskMonitoringSnapshot,
    StrategyMonitoringSnapshot,
)


@dataclass(frozen=True, slots=True)
class PaperDecisionStep:
    """One auditable strategy -> risk -> authorization -> paper step."""

    strategy: StrategyDecision
    risk: RiskDecision
    authorization: ExecutionAuthorization
    order: PaperOrder | None
    risk_assessment: RiskAssessment
    equity: float


@dataclass(frozen=True, slots=True)
class PaperDecisionRun:
    """Immutable result of a chronological paper decision run."""

    steps: tuple[PaperDecisionStep, ...]
    outcomes: tuple[TradeOutcome, ...] = ()

    @property
    def run_id(self) -> str:
        """Return a deterministic identity for this completed paper run."""
        payload = [_canonical_value(step) for step in self.steps]
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @property
    def orders(self) -> tuple[PaperOrder, ...]:
        """Return only paper orders generated during the run."""
        return tuple(step.order for step in self.steps if step.order is not None)

    @property
    def equity_observations(self) -> tuple[float, ...]:
        """Return one authoritative paper-account equity observation per step."""
        return tuple(step.equity for step in self.steps)


class PaperDecisionLoop:
    """Run the existing downstream trading boundaries without broker I/O."""

    def __init__(
        self,
        *,
        runtime: PaperTradingRuntime | None = None,
        strategy_config: StrategyConfig | BaselineStrategyConfig | None = None,
        risk_config: RiskConfig | None = None,
        risk_engine: RiskEngine | None = None,
        risk_enabled: bool = True,
        monitoring: MonitoringRuntime | None = None,
        exit_engine: PaperExitEngine | None = None,
        candle_exits: bool | None = None,
        session_cutoff_time: str | None = None,
        market_timezone: str = "Asia/Kolkata",
        max_holding_bars: int = 75,
        auto_finalize: bool = True,
    ) -> None:
        self.runtime = runtime or PaperTradingRuntime()
        self.strategy_engine = StrategyEngine(
            self._coerce_strategy_config(strategy_config)
        )
        if risk_engine is not None:
            self.risk_engine = risk_engine
        elif risk_config is not None:
            self.risk_engine = RiskEngine(config=risk_config)
        else:
            self.risk_engine = RiskEngine()
        self.risk_enabled = risk_enabled
        self.monitoring = monitoring or MonitoringRuntime()
        self.candle_exits = candle_exits
        self.session_cutoff_time = session_cutoff_time
        self.market_timezone = market_timezone
        self.max_holding_bars = max_holding_bars
        self.auto_finalize = auto_finalize
        self.exit_engine = exit_engine or PaperExitEngine(
            fee_bps=self.runtime.config.fee_bps,
            slippage_bps=self.runtime.config.slippage_bps,
            max_holding_bars=self.max_holding_bars,
            session_cutoff_time=self.session_cutoff_time,
            market_timezone=self.market_timezone,
        )
        self._last_timestamp: pd.Timestamp | None = None
        self._last_prices: dict[str, float] = {}

    @staticmethod
    def _coerce_strategy_config(
        config: StrategyConfig | BaselineStrategyConfig | None,
    ) -> StrategyConfig:
        """Normalize legacy baseline configuration callers."""
        if config is None:
            return StrategyConfig()
        if isinstance(config, StrategyConfig):
            return config
        if isinstance(config, BaselineStrategyConfig):
            return StrategyConfig(baseline=config)
        raise TypeError(
            "strategy_config must be StrategyConfig, BaselineStrategyConfig, or None"
        )

    def finalize(
        self,
        *,
        timestamp: pd.Timestamp | None = None,
        price_lookup: Mapping[str, float] | None = None,
    ) -> list[TradeOutcome]:
        """Close any remaining open positions at final prices. Idempotent."""
        if not self.exit_engine.all_open_positions():
            return []
        ts = timestamp or self._last_timestamp or pd.Timestamp.now(tz="UTC")
        prices = price_lookup or self._last_prices
        outcomes = self.exit_engine.close_all(
            timestamp=ts,
            price_lookup=prices,
            reason=ExitReason.SESSION_CLOSE,
            require_prices=True,
        )
        for outcome in outcomes:
            self.runtime.apply_exit(outcome)
        return outcomes

    def run(
        self,
        rows: pd.DataFrame,
        *,
        price_column: str = "close",
        quantity: float = 1.0,
    ) -> PaperDecisionRun:
        """Process decision-time rows strictly in timestamp order.

        Rows are validated before execution. Every row produces exactly one
        strategy/risk/authorization step; only AUTHORIZED decisions create
        paper orders.
        """
        if not isinstance(rows, pd.DataFrame):
            raise TypeError("rows must be a pandas DataFrame")
        if rows.empty:
            return PaperDecisionRun(steps=(), outcomes=())
        if price_column not in rows.columns:
            raise ValueError(f"rows must contain {price_column!r}")
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        if "timestamp" not in rows.columns:
            raise ValueError("rows must contain 'timestamp'")

        ohlc_cols = {"open", "high", "low", "close"}
        has_ohlc = ohlc_cols.issubset(rows.columns)
        if self.candle_exits is True and not has_ohlc:
            missing_cols = sorted(ohlc_cols - set(rows.columns))
            raise ValueError(
                f"candle_exits=True requires valid OHLC columns; missing: {missing_cols}"
            )
        active_candle_exits = (
            self.candle_exits if self.candle_exits is not None else has_ohlc
        )

        working = rows.copy()
        working["timestamp"] = pd.to_datetime(working["timestamp"], utc=True)
        if working["timestamp"].isna().any():
            raise ValueError("rows contain invalid timestamps")

        if active_candle_exits:
            for col in ("open", "high", "low", "close"):
                vals = pd.to_numeric(working[col], errors="coerce")
                if vals.isna().any():
                    raise ValueError(f"OHLC column {col!r} contains invalid non-numeric values")
                if (vals <= 0).any():
                    raise ValueError(f"OHLC column {col!r} must contain positive finite values")
            high_s = working["high"].astype(float)
            low_s = working["low"].astype(float)
            open_s = working["open"].astype(float)
            close_s = working["close"].astype(float)
            if (high_s < open_s).any() or (high_s < close_s).any():
                raise ValueError("high price must be greater than or equal to open and close")
            if (low_s > open_s).any() or (low_s > close_s).any():
                raise ValueError("low price must be less than or equal to open and close")
            if (low_s > high_s).any():
                raise ValueError("low price must be less than or equal to high price")

        working = working.sort_values(
            ["timestamp", "symbol"] if "symbol" in working.columns else ["timestamp"],
            kind="stable",
        ).reset_index(drop=True)

        cutoff_hour: int | None = None
        cutoff_minute: int | None = None
        if self.session_cutoff_time is not None:
            cutoff_hour = int(self.session_cutoff_time.split(":")[0])
            cutoff_minute = int(self.session_cutoff_time.split(":")[1])

        steps: list[PaperDecisionStep] = []
        last_prices: dict[str, float] = {}
        session_date: object | None = None
        day_start_equity = self.runtime.config.initial_equity
        day_start_realized = self.runtime.realized_pnl
        trades_today = 0
        monitoring_decisions = 0
        monitoring_trades = 0
        monitoring_long_trades = 0
        monitoring_short_trades = 0
        monitoring_no_trade = 0
        monitoring_orders = 0
        monitoring_filled = 0
        monitoring_rejected = 0
        monitoring_slippage = 0.0

        for _, row in working.iterrows():
            price = float(row[price_column])
            symbol = str(row["symbol"]).upper()
            timestamp = pd.Timestamp(row["timestamp"])
            self._last_timestamp = timestamp

            # -----------------------------------------------------------------
            # 1. Causal Exit Processing: evaluate existing position before new entry
            # -----------------------------------------------------------------
            if active_candle_exits and self.exit_engine.has_open_position(symbol):
                pos = self.exit_engine.get_open_position(symbol)
                if pos is not None and timestamp > pos.entry_time:
                    candle_dict = {
                        "symbol": symbol,
                        "timestamp": timestamp,
                        "open": float(row["open"]),
                        "high": float(row["high"]),
                        "low": float(row["low"]),
                        "close": float(row["close"]),
                    }
                    closed_outcomes = self.exit_engine.process_candle(candle_dict)
                    for outcome in closed_outcomes:
                        self.runtime.apply_exit(outcome)

            last_prices[symbol] = price
            self._last_prices[symbol] = price

            equity, realized_total, unrealized_pnl, gross_exposure = (
                self.runtime.account_snapshot(last_prices)
            )

            current_date = timestamp.date()
            if session_date != current_date:
                session_date = current_date
                day_start_equity = equity
                day_start_realized = realized_total
                trades_today = 0

            daily_realized = realized_total - day_start_realized
            open_positions = len(self.runtime.positions)
            symbol_already_open = self.runtime.has_open_position(symbol)

            # Check intraday session cutoff for entries
            is_after_cutoff = False
            if active_candle_exits and cutoff_hour is not None and cutoff_minute is not None:
                ts_local = timestamp.tz_convert(self.market_timezone) if timestamp.tzinfo else timestamp
                is_after_cutoff = (
                    ts_local.hour > cutoff_hour
                    or (ts_local.hour == cutoff_hour and ts_local.minute >= cutoff_minute)
                )

            strategy_input = self._strategy_input_from_row(row)
            strategy, _trace = self.strategy_engine.decide(strategy_input)

            monitoring_decisions += 1
            if strategy.direction.value == "NO_TRADE":
                monitoring_no_trade += 1
            elif strategy.direction.value == "LONG":
                monitoring_long_trades += 1
            elif strategy.direction.value == "SHORT":
                monitoring_short_trades += 1

            self.monitoring.observe_strategy(
                StrategyMonitoringSnapshot(
                    decisions=monitoring_decisions,
                    trades=monitoring_trades,
                    long_trades=monitoring_long_trades,
                    short_trades=monitoring_short_trades,
                    no_trade=monitoring_no_trade,
                    net_pnl=float(self.runtime.realized_pnl),
                )
            )

            liquidity_available = bool(
                row["liquidity_available"]
            ) if "liquidity_available" in row.index else True

            if is_after_cutoff and strategy.direction.value != "NO_TRADE":
                risk_decision = RiskDecision(
                    timestamp=timestamp,
                    symbol=symbol,
                    status=RiskDecisionStatus.REJECTED,
                    strategy_direction=strategy.direction,
                    reason="New entries suppressed after session cutoff.",
                )
                assessment = RiskAssessment(
                    decision=risk_decision,
                    entry_price=price,
                    gross_exposure_before=gross_exposure,
                    gross_exposure_after=gross_exposure,
                    daily_pnl=float(equity - day_start_equity),
                )
            else:
                assessment = evaluate_strategy_candidate_risk(
                    strategy,
                    row,
                    self.risk_engine,
                    available_equity=equity,
                    day_start_equity=day_start_equity,
                    realized_pnl=daily_realized,
                    unrealized_pnl=unrealized_pnl,
                    open_positions=open_positions,
                    trades_today=trades_today,
                    gross_exposure=gross_exposure,
                    symbol_already_open=symbol_already_open,
                    liquidity_available=liquidity_available,
                    risk_enabled=self.risk_enabled,
                )
            risk = assessment.decision
            daily_monitoring_pnl = float(equity - day_start_equity)
            self.monitoring.observe_risk(
                RiskMonitoringSnapshot(
                    equity=float(equity),
                    daily_pnl=daily_monitoring_pnl,
                    open_positions=open_positions,
                    gross_exposure=float(gross_exposure),
                    daily_loss_limit=float(
                        day_start_equity * self.risk_engine.config.max_daily_loss
                    ),
                    max_open_positions=self.risk_engine.config.max_open_positions,
                    max_gross_exposure=self.risk_engine.config.max_gross_exposure,
                    risk_per_trade=self.risk_engine.config.risk_per_trade,
                    realized_pnl=float(realized_total - day_start_realized),
                    unrealized_pnl=float(unrealized_pnl),
                )
            )
            authorization = authorize_risk_decision(
                risk,
                risk_decision_id=(
                    f"{risk.timestamp.isoformat()}:{risk.symbol}:{risk.risk_version}"
                ),
            )

            order = None
            monitoring_orders += 1
            if authorization.status.value == "AUTHORIZED":
                order = self.runtime.submit(
                    authorization,
                    price=price,
                    stop_price=assessment.stop_price,
                    target_price=assessment.target_price,
                )
                if order.status.value == "FILLED":
                    trades_today += 1
                    if (
                        active_candle_exits
                        and assessment.stop_price is not None
                        and assessment.target_price is not None
                    ):
                        trade_idx = (
                            len(self.exit_engine.completed_outcomes)
                            + len(self.exit_engine.all_open_positions())
                            + 1
                        )
                        trade_id = (
                            f"{symbol}:{timestamp.strftime('%Y%m%d%H%M%S')}:{trade_idx:03d}"
                        )
                        self.exit_engine.open_position(
                            order,
                            stop_price=assessment.stop_price,
                            target_price=assessment.target_price,
                            trade_id=trade_id,
                            strategy_version=(
                                getattr(strategy, "strategy_version", "STRAT-v1.0")
                                or "STRAT-v1.0"
                            ),
                            risk_version=getattr(risk, "risk_version", "v1.0") or "v1.0",
                            regime=getattr(strategy, "regime", None),
                        )

            if order is not None:
                if order.status.value == "FILLED":
                    monitoring_filled += 1
                    monitoring_trades += 1
                    monitoring_slippage += float(order.slippage_cost)
                else:
                    monitoring_rejected += 1
                self.monitoring.observe_execution(
                    ExecutionMonitoringSnapshot(
                        order_count=monitoring_orders,
                        filled_count=monitoring_filled,
                        rejected_count=monitoring_rejected,
                        total_slippage=monitoring_slippage,
                    )
                )
                self.monitoring.observe_strategy(
                    StrategyMonitoringSnapshot(
                        decisions=monitoring_decisions,
                        trades=monitoring_trades,
                        long_trades=monitoring_long_trades,
                        short_trades=monitoring_short_trades,
                        no_trade=monitoring_no_trade,
                        net_pnl=float(self.runtime.realized_pnl),
                    )
                )

            equity_after, _, _, _ = self.runtime.account_snapshot(last_prices)

            steps.append(
                PaperDecisionStep(
                    strategy=strategy,
                    risk=risk,
                    authorization=authorization,
                    order=order,
                    risk_assessment=assessment,
                    equity=float(equity_after),
                )
            )

        # -----------------------------------------------------------------
        # Finalization: close any remaining open positions
        # -----------------------------------------------------------------
        if (
            active_candle_exits
            and self.auto_finalize
            and self.exit_engine.all_open_positions()
        ):
            last_ts = working["timestamp"].iloc[-1]
            final_outcomes = self.exit_engine.close_all(
                timestamp=last_ts,
                price_lookup=last_prices,
                reason=ExitReason.SESSION_CLOSE,
            )
            for outcome in final_outcomes:
                self.runtime.apply_exit(outcome)

        return PaperDecisionRun(
            steps=tuple(steps),
            outcomes=tuple(self.exit_engine.completed_outcomes),
        )

    def run_and_persist_evidence(
        self,
        rows: pd.DataFrame,
        *,
        journal: PaperEvidenceJournal,
        price_column: str = "close",
        quantity: float = 1.0,
        fill_timestamps: dict[int, object] | None = None,
        false_signals: dict[int, bool] | None = None,
        equity_observations: dict[int, float] | None = None,
        calibration_outcomes: dict[int, float] | None = None,
        operational_events: int = 0,
        operational_errors: int = 0,
        stale_events: int = 0,
        evidence_version: str,
        dataset_version: str,
        code_version: str,
    ) -> tuple[PaperDecisionRun, PaperEvidenceRecord]:
        """Run paper decisions and persist evidence under the run's stable identity.

        Evidence that cannot be inferred safely remains explicit at the API
        boundary; this method does not synthesize latency, calibration,
        equity, false-signal, or operational observations.
        """
        run = self.run(rows, price_column=price_column, quantity=quantity)
        record = persist_paper_decision_run(
            run,
            journal=journal,
            source_run_id=run.run_id,
            fill_timestamps=fill_timestamps,
            false_signals=false_signals,
            equity_observations=equity_observations,
            calibration_outcomes=calibration_outcomes,
            operational_events=operational_events,
            operational_errors=operational_errors,
            stale_events=stale_events,
            evidence_version=evidence_version,
            dataset_version=dataset_version,
            code_version=code_version,
        )
        return run, record


    @staticmethod
    def _strategy_input_from_row(row: pd.Series) -> StrategyInput:
        """Build the centralized StrategyInput from one causal row."""
        required = {
            "timestamp",
            "symbol",
            "regime",
            "regime_probability",
            "vwap_distance_pct",
            "rvol_20",
            "higher_high",
            "higher_low",
            "lower_low",
            "lower_high",
        }
        missing = required.difference(row.index)
        if missing:
            raise ValueError(
                "paper strategy row is missing required columns: "
                f"{sorted(missing)}"
            )

        feature_names = (
            "vwap_distance_pct",
            "rvol_20",
            "higher_high",
            "higher_low",
            "lower_low",
            "lower_high",
        )
        features = {name: row[name] for name in feature_names}

        return StrategyInput(
            timestamp=pd.Timestamp(row["timestamp"]),
            symbol=str(row["symbol"]),
            decision_features=features,
            regime=str(row["regime"]),
            regime_probability=float(row["regime_probability"]),
        )


def _canonical_value(value: object) -> object:
    """Convert run output objects into deterministic JSON-compatible values."""
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return {
            field.name: _canonical_value(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, dict):
        return {
            str(key): _canonical_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, (list, tuple)):
        return [_canonical_value(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)
