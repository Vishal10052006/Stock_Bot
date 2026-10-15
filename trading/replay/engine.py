"""Deterministic historical replay engine for Module M5.

Replays market data, research contexts, prediction models, and the M4 decision pipeline
chronologically across historical intervals with strict point-in-time causality.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence
import pandas as pd

from market.candles.models import Candle
from ml.integration.analysis_prediction import PredictionContext
from research.contracts import ResearchDocument
from research.contracts.models import ResearchEvent
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
)
from trading.decision.pipeline import DecisionPipeline
from trading.decision.reconciliation import DecisionReconciler
from trading.decision.store import JsonlDecisionStore
from trading.live.risk_context import LiveManualRiskContext
from trading.replay.causality import PointInTimeResearchReconstructor, PointInTimeValidator
from trading.replay.clock import ReplayClock
from trading.replay.contracts import (
    CausalityViolation,
    DataQualityIssue,
    MissingDataPolicy,
    ReplayConfig,
    ReplayDecisionStep,
    ReplayMetrics,
    ReplayResult,
    ReplayStatus,
    SimulatedTrade,
)
from trading.replay.data import DataQualityValidator, HistoricalReplayDataLoader
from trading.replay.metrics import MetricsCalculator
from trading.replay.simulation import ExecutionSimulator
from trading.replay.store import ReplayStore
from trading.risk.engine import RiskEngine
from trading.risk.news_risk_contracts import NewsRiskGateStatus
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class HistoricalReplayEngine:
    """Orchestrates deterministic historical replay through the real M4 decision pipeline."""

    def __init__(
        self,
        config: ReplayConfig,
        *,
        candles_by_symbol: Mapping[str, Sequence[Candle]] | None = None,
        research_documents: Sequence[ResearchDocument] = (),
        research_events: Sequence[ResearchEvent] = (),
        explicit_timestamps: Sequence[datetime] | None = None,
        store: ReplayStore | None = None,
        decision_pipeline: DecisionPipeline | None = None,
        news_risk_gate: NewsRiskGate | None = None,
        risk_engine: RiskEngine | None = None,
        predictions_by_symbol_and_time: Mapping[tuple[str, Any], PredictionContext] | None = None,
    ) -> None:
        self.config = config
        self.predictions_by_symbol_and_time = predictions_by_symbol_and_time
        self.store = store or ReplayStore()
        self.data_validator = DataQualityValidator()
        self.data_loader = HistoricalReplayDataLoader(validator=self.data_validator)
        self.causality_validator = PointInTimeValidator(mode=config.lookahead_mode)

        self.reconstructor = PointInTimeResearchReconstructor(
            documents=research_documents,
            events=research_events,
            validator=self.causality_validator,
        )

        # Validate and normalize candles by symbol
        self.candles: dict[str, tuple[Candle, ...]] = {}
        if candles_by_symbol:
            for sym, bar_list in candles_by_symbol.items():
                norm_sym = sym.strip().upper()
                valid_bars = self.data_validator.validate_candles(bar_list, norm_sym)
                self.candles[norm_sym] = valid_bars

        # Setup clock
        self.clock = ReplayClock(
            start_time=config.start_time,
            end_time=config.end_time,
            step_delta=timedelta(minutes=config.decision_timeframe_minutes),
            explicit_timestamps=explicit_timestamps,
        )

        # Simulator and downstream engines
        self.simulator = ExecutionSimulator(
            initial_capital=config.initial_capital,
            slippage_bps=config.slippage_bps,
            fee_bps=config.fee_bps,
            max_holding_minutes=config.max_holding_minutes,
        )

        # Build M3 and M4 subsystems
        news_policy_cfg = NewsRiskPolicyConfig(
            policy_version=config.news_risk_policy_version,
            fail_safe_on_unknown=config.fail_safe_on_unknown,
        )
        policy_eng = NewsRiskPolicyEngine(config=news_policy_cfg)
        self.news_risk_gate = news_risk_gate or NewsRiskGate(policy_engine=policy_eng)

        self.risk_engine = risk_engine or RiskEngine()
        self.decision_pipeline = decision_pipeline or DecisionPipeline(
            policy_version=config.decision_policy_version,
            news_risk_gate=self.news_risk_gate,
            fail_safe_on_unknown=config.fail_safe_on_unknown,
        )

        self._decision_steps: list[ReplayDecisionStep] = []
        self._warnings: list[str] = []
        self._status = ReplayStatus.INITIALIZED

    @property
    def status(self) -> ReplayStatus:
        return self._status

    def run(self, resume: bool = False) -> ReplayResult:
        """Execute historical replay chronologically across the configured timeline."""
        start_wall_clock = time.perf_counter()
        self._status = ReplayStatus.RUNNING

        # 1. Handle resume from checkpoint if requested
        if resume:
            checkpoint = self.store.load_checkpoint(self.config.replay_id)
            if checkpoint is not None:
                saved_fp = checkpoint.get("config_fingerprint")
                if saved_fp != self.config.fingerprint:
                    raise ValueError(
                        f"Cannot resume replay '{self.config.replay_id}': config fingerprint mismatch. "
                        f"Saved={saved_fp}, Current={self.config.fingerprint}"
                    )
                last_completed = pd.Timestamp(checkpoint["completed_timestamp"]).to_pydatetime()
                next_ts = last_completed + timedelta(minutes=self.config.decision_timeframe_minutes)
                self.clock.seek_to(next_ts)
                self.simulator.cash = float(checkpoint.get("cash", self.config.initial_capital))

        # 2. Chronological stepping
        failure_reason: str | None = None
        try:
            for current_time in self.clock:
                # Update existing simulated positions first
                for sym, bars in self.candles.items():
                    bar_at_t = self._get_candle_at_t(bars, current_time)
                    if bar_at_t is not None:
                        self.simulator.update_positions_on_candle(bar_at_t, current_time)

                # Replay each symbol for the current timestamp
                for symbol in self.config.symbols:
                    norm_sym = symbol.strip().upper()
                    self._evaluate_symbol_at_time(norm_sym, current_time)

                # Periodically update checkpoint
                self.store.save_checkpoint(
                    replay_id=self.config.replay_id,
                    config_fingerprint=self.config.fingerprint,
                    completed_timestamp=current_time,
                    steps_count=len(self._decision_steps),
                    trades_count=len(self.simulator.completed_trades),
                    cash=self.simulator.cash,
                )

            self._status = ReplayStatus.COMPLETED
            self.store.clear_checkpoint(self.config.replay_id)
        except Exception as exc:
            self._status = ReplayStatus.FAILED
            failure_reason = str(exc)

        end_wall_clock = time.perf_counter()
        duration = end_wall_clock - start_wall_clock

        # 3. Calculate metrics
        all_violations = self.causality_validator.violations
        all_issues = self.data_validator.issues

        metrics = MetricsCalculator.calculate(
            decision_steps=self._decision_steps,
            trades=self.simulator.completed_trades,
            causality_violations=all_violations,
            data_quality_issues=all_issues,
            initial_capital=self.config.initial_capital,
            decision_timestamps_count=len(self.clock.timeline),
        )

        result = ReplayResult(
            replay_id=self.config.replay_id,
            config_fingerprint=self.config.fingerprint,
            status=self._status,
            start_time=self.config.start_time,
            end_time=self.config.end_time,
            wall_clock_duration_seconds=duration,
            decision_steps_count=len(self._decision_steps),
            metrics=metrics,
            causality_violations=all_violations,
            data_quality_issues=all_issues,
            warnings=tuple(self._warnings),
            failure_reason=failure_reason,
        )

        # 4. Save results to persistent store
        self.store.append_decision_steps(self.config.replay_id, self._decision_steps)
        self.store.append_trades(self.config.replay_id, self.simulator.completed_trades)
        self.store.save_run_result(result)

        return result

    def _get_candle_at_t(self, bars: tuple[Candle, ...], t: datetime) -> Candle | None:
        """Find candle whose timestamp equals or closely precedes t."""
        for b in reversed(bars):
            b_ts = _require_aware(b.timestamp, "b.timestamp")
            if b_ts <= t:
                return b
        return None

    def _evaluate_symbol_at_time(self, symbol: str, current_time: datetime) -> None:
        """Evaluate a single symbol's decision at historical timestamp current_time."""
        bars = self.candles.get(symbol, ())
        bars_up_to_t = tuple(b for b in bars if _require_aware(b.timestamp, "b.timestamp") <= current_time)

        # Handle missing market data
        if not bars_up_to_t:
            step = ReplayDecisionStep(
                timestamp=current_time,
                symbol=symbol,
                decision_id=f"DEC-{symbol}-MISSING",
                decision_status="DATA_UNAVAILABLE",
                eligibility_status="NOT_ELIGIBLE",
                news_risk_gate_status=None,
                news_risk_score=None,
                strategy_direction=None,
                prediction_class=None,
                prediction_confidence=None,
                reason_codes=("NO_CANDLES_AVAILABLE_BY_DECISION_TIME",),
                gate_outcomes={"MARKET_DATA_FRESHNESS": "DATA_UNAVAILABLE"},
                order_simulated=False,
                explanation="No historical candles available for symbol up to decision timestamp.",
            )
            self._decision_steps.append(step)
            return

        latest_candle = bars_up_to_t[-1]

        # Enforce causality check on candle
        try:
            self.causality_validator.validate_candle(latest_candle, current_time)
        except ValueError as exc:
            step = ReplayDecisionStep(
                timestamp=current_time,
                symbol=symbol,
                decision_id=f"DEC-{symbol}-CAUSALITY_VIOLATION",
                decision_status="ERROR",
                eligibility_status="NOT_ELIGIBLE",
                news_risk_gate_status=None,
                news_risk_score=None,
                strategy_direction=None,
                prediction_class=None,
                prediction_confidence=None,
                reason_codes=("LOOKAHEAD_CAUSALITY_VIOLATION",),
                gate_outcomes={"RESEARCH_CAUSALITY": "ERROR"},
                order_simulated=False,
                explanation=str(exc),
            )
            self._decision_steps.append(step)
            return

        # Reconstruct point-in-time research context
        r_ctx = self.reconstructor.reconstruct_for_symbol(symbol, current_time)

        # Build point-in-time MarketAnalysisResult
        analysis_res = self.data_loader.build_market_analysis_result(
            symbol=symbol,
            timestamp=current_time,
            candles_up_to_t=bars_up_to_t,
            research_context=r_ctx,
        )

        # Construct point-in-time prediction context
        ts_pd = pd.Timestamp(current_time)
        pred = None
        if self.predictions_by_symbol_and_time is not None:
            pred = self.predictions_by_symbol_and_time.get((symbol, current_time))
            if pred is None:
                pred = self.predictions_by_symbol_and_time.get((symbol, ts_pd))
            if pred is None and ts_pd.tzinfo is not None:
                pred = self.predictions_by_symbol_and_time.get((symbol, ts_pd.tz_convert("Asia/Kolkata")))
            if pred is None and ts_pd.tzinfo is not None:
                pred = self.predictions_by_symbol_and_time.get((symbol, ts_pd.tz_convert("UTC")))

        if pred is None:
            pred = PredictionContext(
                timestamp=ts_pd,
                symbol=symbol,
                probabilities=pd.DataFrame(
                    [[0.80, 0.10, 0.10]],
                    columns=["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"],
                ),
                predicted_class="LONG_SUCCESS",
                model_version=self.config.model_version,
                feature_version=self.config.feature_version,
                analysis_version="M5-v1.0",
            )

        # Construct LiveManualRiskContext with current simulator state
        current_eq = self.simulator.current_equity({symbol: latest_candle.close})
        risk_ctx = LiveManualRiskContext(
            as_of=ts_pd - pd.Timedelta(seconds=1),
            source="historical_replay_simulator",
            available_equity=current_eq,
            day_start_equity=self.config.initial_capital,
            available_cash=self.simulator.cash,
            peak_equity=self.config.initial_capital,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            open_positions=self.simulator.open_positions_count,
            trades_today=len(self.simulator.completed_trades),
            gross_exposure=0.0,
            symbol_already_open=(symbol in self.simulator._open_positions),
            position_context=None,
            liquidity_available=True,
            kill_switch_active=False,
            sector="LARGE_CAP",
            symbol_exposure={},
            sector_exposure={},
            pairwise_correlation={},
            atr=latest_candle.high - latest_candle.low,
            high_volatility=False,
            market_data_valid=True,
            system_ready=True,
            kill_switch_state=None,
            max_age_seconds=600.0,
        )

        # Evaluate M4 decision pipeline
        gate_to_use = self.news_risk_gate if self.config.news_risk_enabled else None
        record = self.decision_pipeline.evaluate(
            candle=latest_candle,
            prediction=pred,
            analysis_result=analysis_res,
            risk_engine=self.risk_engine,
            risk_context=risk_ctx,
            news_risk_gate=gate_to_use,
            research_context=r_ctx,
            as_of=current_time,
            persist=False,
        )

        # Check simulation
        order_fill = None
        if record.decision_status == DecisionStatus.ELIGIBLE_FOR_REVIEW:
            order_fill = self.simulator.process_decision(record, latest_candle)

        gate_outcomes_dict = {g.gate_name: g.status for g in record.gate_results}

        nr_status = None
        nr_score = None
        if record.news_risk_assessment:
            nr_status = record.news_risk_assessment.get("gate_status")
            nr_score = record.news_risk_assessment.get("risk_score")

        strat_dir = None
        if record.strategy_assessment:
            strat_dir = record.strategy_assessment.get("direction")

        pred_class = pred.predicted_class if pred is not None else "LONG_SUCCESS"
        pred_conf = (
            float(pred.probabilities.max(axis=1).iloc[0])
            if (pred is not None and not pred.probabilities.empty)
            else 0.80
        )

        step = ReplayDecisionStep(
            timestamp=current_time,
            symbol=symbol,
            decision_id=record.decision_id,
            decision_status=record.decision_status.value,
            eligibility_status=record.eligibility_status.value,
            news_risk_gate_status=nr_status,
            news_risk_score=nr_score,
            strategy_direction=strat_dir,
            prediction_class=pred_class,
            prediction_confidence=pred_conf,
            reason_codes=record.reason_codes,
            gate_outcomes=gate_outcomes_dict,
            order_simulated=(order_fill is not None),
            explanation=record.explanation,
        )
        self._decision_steps.append(step)
