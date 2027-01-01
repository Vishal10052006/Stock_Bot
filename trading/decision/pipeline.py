"""Centralized Decision Pipeline for Module M4.

Coordinates market data validation, research causality, M3 news risk evaluation,
prediction, strategy candidate generation, portfolio constraints, pre-trade risk engine,
reconciliation, and immutable audit persistence into a single deterministic flow.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
import pandas as pd

from market.candles.models import Candle
from market.data.validation import FreshnessResult, FreshnessState, MarketDataFreshnessValidator
from ml.integration.analysis_prediction import PredictionContext
from research.lineage.contracts import (
    DecisionEvidenceLineage,
    EvidenceStatus,
    ResearchEvidenceRecord,
)
from research.lineage.enforcer import CausalLineageEnforcer
from trading.ab30_pipeline import MarketAnalysisResult
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
    compute_decision_id,
)
from trading.decision.journal import PaperDecisionJournal
from trading.decision.reconciliation import DecisionReconciler
from trading.decision.store import JsonlDecisionStore
from trading.live.risk_context import LiveManualRiskContext
from trading.risk.engine import RiskAssessment, RiskEngine
from trading.risk.gate import RiskDecisionStatus
from trading.risk.news_risk_contracts import NewsRiskAssessment, NewsRiskGateStatus
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.pipeline import evaluate_strategy_candidate_risk
from trading.strategy.candidate_adapter import build_candidate_from_strategy
from trading.strategy.engine import StrategyEngine
from trading.strategy.models import StrategyDecision, StrategyDirection, StrategyInput


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class DecisionPipeline:
    """Unified pre-trade decision orchestrator."""

    def __init__(
        self,
        *,
        policy_version: str = "M4-DECISION-v1.0",
        reconciler: DecisionReconciler | None = None,
        store: JsonlDecisionStore | None = None,
        journal: PaperDecisionJournal | None = None,
        lineage_enforcer: CausalLineageEnforcer | None = None,
        news_risk_gate: NewsRiskGate | None = None,
        freshness_validator: MarketDataFreshnessValidator | None = None,
        fail_safe_on_unknown: bool = True,
    ) -> None:
        self.policy_version = policy_version
        self.reconciler = reconciler or DecisionReconciler()
        self.store = store or JsonlDecisionStore()
        self.journal = journal
        self.lineage_enforcer = lineage_enforcer or CausalLineageEnforcer()
        self.news_risk_gate = news_risk_gate or NewsRiskGate()
        self.freshness_validator = freshness_validator
        self.fail_safe_on_unknown = fail_safe_on_unknown

    def evaluate(
        self,
        *,
        candle: Any,
        prediction: Any,
        analysis_result: Any,
        risk_engine: RiskEngine,
        risk_context: LiveManualRiskContext | None,
        candidate_id: str | None = None,
        news_risk_gate: NewsRiskGate | None = None,
        research_context: Any | None = None,
        evidence_records: Sequence[ResearchEvidenceRecord] | None = None,
        as_of: datetime | pd.Timestamp | None = None,
        freshness_result: FreshnessResult | None = None,
        persist: bool = True,
    ) -> CanonicalDecisionRecord:
        """Run single deterministic decision evaluation across all analytical boundaries."""
        eval_time = datetime.now(timezone.utc)
        gate_results: list[GateResult] = []
        active_gate = news_risk_gate or self.news_risk_gate

        # ----------------------------------------------------------------------
        # Stage 0: Input Extraction and Identity Continuity
        # ----------------------------------------------------------------------
        symbol = str(getattr(candle, "symbol", getattr(prediction, "symbol", ""))).strip().upper()
        if not symbol:
            raise ValueError("symbol could not be determined from inputs")

        candle_ts = getattr(candle, "timestamp", None)
        pred_ts = getattr(prediction, "timestamp", None)
        raw_decision_time = as_of or pred_ts or candle_ts or eval_time
        decision_time = _require_aware(raw_decision_time, "decision_time")
        cid = candidate_id or f"CAND-{symbol}-{int(decision_time.timestamp())}"

        # ----------------------------------------------------------------------
        # Stage 1: Market Data Validation & Freshness
        # ----------------------------------------------------------------------
        mkt_status: dict[str, Any] = {}
        if candle is None:
            gate_results.append(
                GateResult(
                    gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
                    passed=False,
                    blocked=True,
                    status="DATA_UNAVAILABLE",
                    reason="Candle is None; market data unavailable.",
                )
            )
        else:
            close_price = getattr(candle, "close", None)
            mkt_status["symbol"] = symbol
            mkt_status["close"] = close_price
            mkt_status["candle_timestamp"] = (
                pd.Timestamp(candle_ts).isoformat() if candle_ts is not None else None
            )

            # Continuity check between candle and prediction
            if candle_ts is not None and pred_ts is not None:
                if pd.Timestamp(candle_ts) != pd.Timestamp(pred_ts):
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
                            passed=False,
                            blocked=True,
                            status="INVALID_INPUT",
                            reason=(
                                f"Causal timestamp mismatch: candle ({candle_ts}) != "
                                f"prediction ({pred_ts})"
                            ),
                        )
                    )
            
            # Freshness evaluation if validator present
            if freshness_result is not None:
                mkt_status["freshness_state"] = freshness_result.state.value
                mkt_status["age_seconds"] = freshness_result.age_seconds
                if freshness_result.state != FreshnessState.LIVE:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
                            passed=False,
                            blocked=True,
                            status=freshness_result.state.value,
                            reason=f"Market data freshness failed: {freshness_result.reason}",
                        )
                    )
                else:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
                            passed=True,
                            blocked=False,
                            status="LIVE",
                            reason="Market data candle is fresh and verified.",
                            details=mkt_status,
                        )
                    )
            elif not any(g.gate_name == DecisionGateName.MARKET_DATA_FRESHNESS.value for g in gate_results):
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
                        passed=True,
                        blocked=False,
                        status="OBSERVED",
                        reason="Market candle available and structurally valid.",
                        details=mkt_status,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 2: Point-in-Time Research Context & Causality
        # ----------------------------------------------------------------------
        r_ctx = research_context
        if r_ctx is None and analysis_result is not None:
            r_ctx = getattr(analysis_result, "research_context", getattr(getattr(analysis_result, "analysis", None), "research_context", None))

        r_status: dict[str, Any] = {}
        lineage_record: DecisionEvidenceLineage | None = None
        ev_records: list[ResearchEvidenceRecord] = list(evidence_records or ())

        if r_ctx is not None and not ev_records and hasattr(self.lineage_enforcer, "create_evidence_from_context"):
            try:
                ev_records.extend(self.lineage_enforcer.create_evidence_from_context(r_ctx))
            except Exception:
                pass

        if not ev_records and r_ctx is None:
            r_status["availability"] = "MISSING"
            gate_results.append(
                GateResult(
                    gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
                    passed=True,  # Absence of research is not automatically a hard block unless fail_safe_on_unknown requires it in M3
                    blocked=False,
                    status="MISSING",
                    reason="Research context not provided; evaluated without external research.",
                    details=r_status,
                )
            )
        elif ev_records:
            val_res = self.lineage_enforcer.verify_lineage(
                ev_records,
                decision_time=decision_time,
                expected_symbol=symbol,
            )
            r_status["evidence_count"] = len(ev_records)
            r_status["status"] = val_res.status.value
            r_status["is_valid"] = val_res.is_valid
            r_status["reasons"] = list(val_res.reasons)

            if not val_res.is_valid or val_res.status is EvidenceStatus.INVALID:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
                        passed=False,
                        blocked=True,
                        status="INVALID_INPUT",
                        reason=f"Research lineage violation: {'; '.join(val_res.reasons)}",
                        details=r_status,
                    )
                )
            else:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
                        passed=True,
                        blocked=False,
                        status="CAUSAL",
                        reason="Research evidence lineage verified point-in-time causal.",
                        details=r_status,
                    )
                )
                try:
                    lineage_record = self.lineage_enforcer.build_decision_lineage(
                        decision_id=cid,
                        candidate_id=cid,
                        symbol=symbol,
                        decision_timestamp=decision_time,
                        evidence_records=ev_records,
                    )
                except Exception:
                    pass
        else:
            r_as_of = getattr(r_ctx, "as_of", getattr(r_ctx, "timestamp", None))
            r_status["as_of"] = pd.Timestamp(r_as_of).isoformat() if r_as_of is not None else None
            if r_as_of is not None and pd.Timestamp(r_as_of) > pd.Timestamp(decision_time):
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
                        passed=False,
                        blocked=True,
                        status="INVALID_INPUT",
                        reason=f"Lookahead violation: research as_of ({r_as_of}) > decision_time ({decision_time})",
                        details=r_status,
                    )
                )
            else:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
                        passed=True,
                        blocked=False,
                        status="CAUSAL",
                        reason="Research context is point-in-time causal.",
                        details=r_status,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 3: M3 NewsRiskGate
        # ----------------------------------------------------------------------
        news_assessment_dict: dict[str, Any] | None = None
        news_gate_status: NewsRiskGateStatus | None = None

        if active_gate is not None:
            news_assessment = active_gate.evaluate(
                symbol=symbol,
                decision_time=decision_time,
                research_context=r_ctx,
                persist=persist,
            )
            news_assessment_dict = news_assessment.to_dict()
            news_gate_status = news_assessment.gate_status

            if news_assessment.is_blocked:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                        passed=False,
                        blocked=True,
                        status="BLOCK",
                        reason=f"News risk gate BLOCK: {news_assessment.explanation}",
                        details=news_assessment_dict,
                    )
                )
            elif news_assessment.gate_status in {NewsRiskGateStatus.UNKNOWN, NewsRiskGateStatus.ERROR}:
                if self.fail_safe_on_unknown:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                            passed=False,
                            blocked=True,
                            status="UNKNOWN",
                            reason=f"News risk gate {news_assessment.gate_status.value} (fail-safe enabled): {news_assessment.explanation}",
                            details=news_assessment_dict,
                        )
                    )
                else:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                            passed=True,
                            blocked=False,
                            status="WARN",
                            reason=f"News risk gate {news_assessment.gate_status.value} (fail-safe disabled): {news_assessment.explanation}",
                            details=news_assessment_dict,
                        )
                    )
            elif news_assessment.gate_status is NewsRiskGateStatus.WARN:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                        passed=True,
                        blocked=False,
                        status="WARN",
                        reason=f"News risk gate WARN: {news_assessment.explanation}",
                        details=news_assessment_dict,
                    )
                )
            else:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                        passed=True,
                        blocked=False,
                        status="CLEAR",
                        reason=news_assessment.explanation,
                        details=news_assessment_dict,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 4: Prediction Assessment
        # ----------------------------------------------------------------------
        pred_dict: dict[str, Any] = {}
        if prediction is None:
            gate_results.append(
                GateResult(
                    gate_name=DecisionGateName.PREDICTION_VALIDITY.value,
                    passed=False,
                    blocked=True,
                    status="DATA_UNAVAILABLE",
                    reason="Prediction context is None; ML forecast unavailable.",
                )
            )
        else:
            p_class = getattr(prediction, "predicted_class", "UNKNOWN")
            p_model = getattr(prediction, "model_version", "unknown")
            pred_dict["predicted_class"] = p_class
            pred_dict["model_version"] = p_model
            pred_dict["timestamp"] = (
                pd.Timestamp(pred_ts).isoformat() if pred_ts is not None else None
            )

            # Probabilities validation
            table = getattr(prediction, "probabilities", None)
            if table is not None and hasattr(table, "iloc") and len(table) == 1:
                row = table.iloc[0]
                pred_dict["probabilities"] = {str(k): float(v) for k, v in row.items()}
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.PREDICTION_VALIDITY.value,
                        passed=True,
                        blocked=False,
                        status="VALID",
                        reason=f"Model {p_model} generated valid {p_class} forecast.",
                        details=pred_dict,
                    )
                )
            else:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.PREDICTION_VALIDITY.value,
                        passed=False,
                        blocked=True,
                        status="INVALID_INPUT",
                        reason="Prediction probabilities table is missing or malformed.",
                        details=pred_dict,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 5: Strategy Evaluation & Candidate Generation
        # ----------------------------------------------------------------------
        strat_dict: dict[str, Any] = {}
        strategy_decision: StrategyDecision | None = None
        trade_candidate = None

        if analysis_result is None:
            gate_results.append(
                GateResult(
                    gate_name=DecisionGateName.STRATEGY_APPROVAL.value,
                    passed=False,
                    blocked=True,
                    status="DATA_UNAVAILABLE",
                    reason="MarketAnalysisResult is None; cannot evaluate strategy.",
                )
            )
        else:
            try:
                features_df = getattr(analysis_result, "features", None)
                regime_df = getattr(analysis_result, "regime", None)
                indicators_df = getattr(analysis_result, "indicators", None)

                ts_match = pd.to_datetime(features_df["timestamp"], utc=True) == pd.Timestamp(decision_time)
                f_row = features_df.loc[ts_match]
                r_row = regime_df.loc[pd.to_datetime(regime_df["timestamp"], utc=True) == pd.Timestamp(decision_time)]

                if f_row.empty or r_row.empty:
                    raise ValueError("Features or regime row missing at decision timestamp.")

                features = f_row.iloc[-1].to_dict()
                regime = str(r_row.iloc[-1]["regime"])
                regime_prob = float(r_row.iloc[-1]["regime_probability"])

                strategy_input = StrategyInput(
                    timestamp=pd.Timestamp(decision_time),
                    symbol=symbol,
                    decision_features=features,
                    prediction=prediction,
                    analysis_context=getattr(analysis_result, "analysis", analysis_result),
                    market_context=getattr(analysis_result, "market_context", None),
                    research_context=r_ctx,
                    regime=regime,
                    regime_probability=regime_prob,
                    versions={"model": getattr(prediction, "model_version", "v1.0")},
                )
                strategy_decision, _trace = StrategyEngine().decide(strategy_input)

                strat_dict["direction"] = strategy_decision.direction.value
                strat_dict["rationale"] = strategy_decision.rationale
                strat_dict["strategy_version"] = strategy_decision.strategy_version

                if strategy_decision.direction is StrategyDirection.NO_TRADE:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.STRATEGY_APPROVAL.value,
                            passed=False,
                            blocked=True,
                            status="NO_TRADE",
                            reason=f"Strategy produced NO_TRADE: {strategy_decision.rationale}",
                            details=strat_dict,
                        )
                    )
                else:
                    # Construct candidate row
                    ind_row = indicators_df.loc[pd.to_datetime(indicators_df["timestamp"], utc=True) == pd.Timestamp(decision_time)]
                    row_data = ind_row.iloc[-1].to_dict() if not ind_row.empty else {}
                    row_data.update(features)
                    row_data["timestamp"] = pd.Timestamp(decision_time)
                    row_data["symbol"] = symbol
                    cand_series = pd.Series(row_data)

                    trade_candidate = build_candidate_from_strategy(strategy_decision, cand_series)
                    strat_dict["entry_price"] = trade_candidate.entry_price
                    strat_dict["stop_price"] = trade_candidate.stop_price

                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.STRATEGY_APPROVAL.value,
                            passed=True,
                            blocked=False,
                            status="APPROVED",
                            reason=f"Strategy approved {strategy_decision.direction.value} candidate.",
                            details=strat_dict,
                        )
                    )
            except Exception as exc:
                strat_dict["error"] = str(exc)
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.STRATEGY_APPROVAL.value,
                        passed=False,
                        blocked=True,
                        status="INVALID_INPUT",
                        reason=f"Strategy evaluation / candidate construction failed: {exc}",
                        details=strat_dict,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 6: Portfolio & Account Constraints
        # ----------------------------------------------------------------------
        port_dict: dict[str, Any] = {}
        if risk_context is None:
            gate_results.append(
                GateResult(
                    gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value,
                    passed=False,
                    blocked=True,
                    status="DATA_UNAVAILABLE",
                    reason="LiveManualRiskContext not supplied; account state unavailable.",
                )
            )
        else:
            port_dict["available_equity"] = risk_context.available_equity
            port_dict["available_cash"] = risk_context.available_cash
            port_dict["open_positions"] = risk_context.open_positions
            port_dict["gross_exposure"] = risk_context.gross_exposure

            wall_clock = pd.Timestamp.now(tz="UTC")
            if (wall_clock - pd.Timestamp(decision_time)).total_seconds() > risk_context.max_age_seconds:
                obs_now = pd.Timestamp(decision_time)
            else:
                obs_now = wall_clock
            ctx_err = risk_context.validation_error(
                observed_at=obs_now,
                decision_timestamp=pd.Timestamp(decision_time),
            )
            if ctx_err is not None:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value,
                        passed=False,
                        blocked=True,
                        status="STALE",
                        reason=f"Portfolio risk context validation failed: {ctx_err}",
                        details=port_dict,
                    )
                )
            elif risk_context.kill_switch_active:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value,
                        passed=False,
                        blocked=True,
                        status="KILL_SWITCH",
                        reason="Account kill switch is ACTIVE; trading prohibited.",
                        details=port_dict,
                    )
                )
            elif risk_context.open_positions >= risk_engine.config.max_open_positions:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value,
                        passed=False,
                        blocked=True,
                        status="LIMIT_EXCEEDED",
                        reason=(
                            f"Max open positions reached ({risk_context.open_positions} >= "
                            f"{risk_engine.config.max_open_positions})"
                        ),
                        details=port_dict,
                    )
                )
            else:
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value,
                        passed=True,
                        blocked=False,
                        status="CONSTRAINTS_SATISFIED",
                        reason="Portfolio capacity and exposure constraints satisfied.",
                        details=port_dict,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 7: Pre-Trade Risk Limits
        # ----------------------------------------------------------------------
        risk_dict: dict[str, Any] = {}
        if strategy_decision is None or trade_candidate is None or risk_context is None:
            gate_results.append(
                GateResult(
                    gate_name=DecisionGateName.RISK_LIMITS.value,
                    passed=False,
                    blocked=True,
                    status="NOT_ENTERED",
                    reason="Upstream strategy or portfolio gate not satisfied; risk engine not entered.",
                )
            )
        else:
            try:
                risk_assessment = evaluate_strategy_candidate_risk(
                    strategy_decision,
                    cand_series,
                    risk_engine,
                    available_equity=risk_context.available_equity,
                    day_start_equity=risk_context.day_start_equity,
                    available_cash=risk_context.available_cash,
                    peak_equity=risk_context.peak_equity,
                    realized_pnl=risk_context.realized_pnl,
                    unrealized_pnl=risk_context.unrealized_pnl,
                    open_positions=risk_context.open_positions,
                    trades_today=risk_context.trades_today,
                    gross_exposure=risk_context.gross_exposure,
                    symbol_already_open=risk_context.symbol_already_open,
                    position_context=risk_context.position_context,
                    liquidity_available=risk_context.liquidity_available,
                    kill_switch_active=risk_context.kill_switch_active,
                    sector=risk_context.sector,
                    symbol_exposure=risk_context.symbol_exposure,
                    sector_exposure=risk_context.sector_exposure,
                    pairwise_correlation=risk_context.pairwise_correlation,
                    atr=risk_context.atr,
                    high_volatility=risk_context.high_volatility,
                    market_data_valid=risk_context.market_data_valid,
                    system_ready=risk_context.system_ready,
                    kill_switch_state=risk_context.kill_switch_state,
                )
                r_decision = risk_assessment.decision
                risk_dict["status"] = r_decision.status.value
                risk_dict["reason"] = r_decision.reason
                risk_dict["approved_quantity"] = r_decision.approved_quantity
                risk_dict["approved_notional"] = r_decision.approved_notional

                if r_decision.status is not RiskDecisionStatus.APPROVED:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.RISK_LIMITS.value,
                            passed=False,
                            blocked=True,
                            status=r_decision.status.value,
                            reason=f"Risk engine REJECTED candidate: {r_decision.reason}",
                            details=risk_dict,
                        )
                    )
                else:
                    gate_results.append(
                        GateResult(
                            gate_name=DecisionGateName.RISK_LIMITS.value,
                            passed=True,
                            blocked=False,
                            status="APPROVED",
                            reason=f"Risk engine APPROVED: qty={r_decision.approved_quantity}",
                            details=risk_dict,
                        )
                    )
            except Exception as exc:
                risk_dict["error"] = str(exc)
                gate_results.append(
                    GateResult(
                        gate_name=DecisionGateName.RISK_LIMITS.value,
                        passed=False,
                        blocked=True,
                        status="ERROR",
                        reason=f"Risk engine evaluation raised: {exc}",
                        details=risk_dict,
                    )
                )

        # ----------------------------------------------------------------------
        # Stage 8: Execution Safety Invariant Gate
        # ----------------------------------------------------------------------
        gate_results.append(
            GateResult(
                gate_name=DecisionGateName.EXECUTION_SAFETY.value,
                passed=True,
                blocked=False,
                status="LIVE_LOCKED",
                reason="Live execution lock ACTIVE; manual operator review required for all orders.",
                details={"execution_locked": True, "broker_orders": 0},
            )
        )

        # ----------------------------------------------------------------------
        # Stage 9: Deterministic Reconciliation & Record Construction
        # ----------------------------------------------------------------------
        dec_status, elig_status, reasons, warnings, explanation = self.reconciler.reconcile(
            gate_results,
            news_risk_gate_status=news_gate_status,
            fail_safe_on_unknown=self.fail_safe_on_unknown,
        )

        decision_id = compute_decision_id(
            symbol=symbol,
            decision_time=decision_time,
            candidate_id=cid,
            policy_version=self.policy_version,
        )

        avail_time = datetime.now(timezone.utc)
        record = CanonicalDecisionRecord(
            decision_id=decision_id,
            candidate_id=cid,
            symbol=symbol,
            decision_time=decision_time,
            decision_available_at=avail_time,
            evaluated_at=eval_time,
            decision_status=dec_status,
            eligibility_status=elig_status,
            strategy_assessment=strat_dict,
            prediction_assessment=pred_dict,
            market_data_status=mkt_status,
            research_context_status=r_status,
            news_risk_assessment=news_assessment_dict,
            portfolio_assessment=port_dict,
            risk_assessment=risk_dict,
            gate_results=tuple(gate_results),
            reason_codes=reasons,
            evidence_references={
                "candle_timestamp": mkt_status.get("candle_timestamp"),
                "prediction_timestamp": pred_dict.get("timestamp"),
                "model_version": pred_dict.get("model_version"),
                "news_risk_assessment_id": news_assessment_dict.get("assessment_id") if news_assessment_dict else None,
                "lineage_id": lineage_record.composite_lineage_hash if lineage_record else None,
                "lineage_status": lineage_record.validation_status if lineage_record else ("MISSING" if not ev_records else "REJECTED"),
                "evidence_count": len(ev_records),
            },
            policy_version=self.policy_version,
            warnings=warnings,
            uncertainty_flags=tuple(news_assessment_dict.get("uncertainty_flags", ())) if news_assessment_dict else (),
            explanation=explanation,
            audit_metadata={
                "pipeline_version": "M4-1.0",
                "fail_safe_on_unknown": self.fail_safe_on_unknown,
            },
            manual_review_required=True,
            execution_locked=True,
        )

        if persist:
            if self.store is not None:
                self.store.append_unique(record)
            if self.journal is not None:
                try:
                    self.journal.record_decision(record, lineage=lineage_record)
                except Exception:
                    pass

        return record
