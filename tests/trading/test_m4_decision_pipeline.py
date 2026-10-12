"""Tests for Module M4 — Decision Pipeline Integration subsystem.

Covers:
- Canonical decision record contracts, immutability, deterministic hashing, round-trip serialization.
- Gate reconciliation engine with strict deterministic precedence.
- Non-cancellation rule: positive ML predictions and strategy approvals NEVER override M3 news risk blocks or risk engine blocks.
- Fail-safe on uncertainty: missing market data, missing research, or M3 UNKNOWN/ERROR safely blocks/requires review.
- Thread-safe, append-only JSONL persistent store with idempotency and point-in-time causal querying.
- Decision pipeline end-to-end stage orchestration (Market Data -> Research -> M3 Gate -> Prediction -> Strategy -> Portfolio -> Risk Engine -> Reconcile -> Persist).
- Integration with manual decision builder, orchestrators, and snapshot publisher.
"""
from __future__ import annotations

import dataclasses
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import pandas as pd
import pytest

from intelligence.analysis.contracts import AnalysisContext, AnalysisInput
from intelligence.analysis.engine import AnalysisEngine
from market.candles.models import Candle
from ml.integration.analysis_prediction import PredictionContext
from research.contracts import ResearchDocument
from research.contracts.models import EventType, ResearchEvent
from research.events.taxonomy import EventCategory, EventSubtype
from trading.ab30_pipeline import MarketAnalysisResult
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
    compute_decision_id,
)
from trading.decision.pipeline import DecisionPipeline
from trading.decision.reconciliation import DecisionReconciler
from trading.decision.store import JsonlDecisionStore
from trading.live.canonical_live_orchestrator import CanonicalLiveReviewOrchestrator
from trading.live.manual_decision import CanonicalLiveDecision, build_live_money_decision
from trading.live.risk_context import LiveManualRiskContext
from trading.paper.canonical_live_orchestrator import CanonicalLivePaperOrchestrator
from trading.risk.contracts import RiskReasonCode
from trading.risk.engine import RiskEngine
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskAssessment,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
    compute_assessment_id,
)
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _setup_pipeline_inputs(
    symbol: str = "ITC",
    ts: pd.Timestamp | None = None,
    events: tuple[ResearchEvent, ...] = (),
    prediction_prob_long: float = 0.80,
    close_price: float = 2505.0,
):
    now_utc = pd.Timestamp.now(tz="UTC")
    timestamp = ts or (now_utc - pd.Timedelta(seconds=5))

    prob_rem = max(0.0, 1.0 - prediction_prob_long)
    prob_short = round(prob_rem * 0.5, 4)
    prob_no_edge = round(1.0 - prediction_prob_long - prob_short, 4)
    prediction = PredictionContext(
        timestamp=timestamp,
        symbol=symbol,
        probabilities=pd.DataFrame(
            [[prediction_prob_long, prob_short, prob_no_edge]],
            columns=["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"],
        ),
        predicted_class="LONG_SUCCESS",
        model_version="test-model-v1",
        feature_version="v1.0",
        analysis_version="v1.0",
    )

    candle = Candle(
        symbol=symbol,
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=timestamp,
        open=close_price - 5.0,
        high=close_price + 5.0,
        low=close_price - 10.0,
        close=close_price,
        volume=50000.0,
    )

    research_ctx = SimpleNamespace(
        symbol=symbol,
        as_of=timestamp.to_pydatetime(),
        events=events,
        documents=(),
    )
    analysis = SimpleNamespace(
        timestamp=timestamp,
        symbol=symbol,
        research_context=research_ctx,
        market_context=None,
        sector_context=None,
        fundamental_context=None,
        analysis_version="v1.0",
        feature_version="v1.0",
        data_version="test-data",
        provenance={},
    )

    features_df = pd.DataFrame({
        "timestamp": [timestamp],
        "vwap_distance_pct": [0.5],
        "rvol_20": [1.5],
        "higher_high": [True],
        "higher_low": [True],
        "lower_low": [False],
        "lower_high": [False],
    })

    regime_df = pd.DataFrame({
        "timestamp": [timestamp],
        "regime": ["TREND_UP"],
        "regime_probability": [0.90],
    })

    indicators_df = pd.DataFrame({
        "timestamp": [timestamp],
        "close": [close_price],
        "atr_14": [10.0],
        "swing_low": [close_price - 50.0],
    })

    analysis_result = MarketAnalysisResult(
        indicators=indicators_df,
        features=features_df,
        regime=regime_df,
        analysis=analysis,
    )

    risk_context = LiveManualRiskContext(
        as_of=now_utc - pd.Timedelta(seconds=2),
        source="manual_test_account",
        available_equity=500_000.0,
        day_start_equity=500_000.0,
        available_cash=250_000.0,
        peak_equity=500_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
        position_context=None,
        liquidity_available=True,
        kill_switch_active=False,
        sector="FMCG",
        symbol_exposure={},
        sector_exposure={},
        pairwise_correlation={},
        atr=2.5,
        high_volatility=False,
        market_data_valid=True,
        system_ready=True,
        kill_switch_state=None,
        max_age_seconds=60.0,
    )

    risk_engine = RiskEngine()
    return prediction, analysis_result, candle, risk_engine, risk_context


def _make_sample_record(
    symbol: str = "ITC",
    as_of: datetime | None = None,
    candidate_id: str = "CAND-123",
    status: DecisionStatus = DecisionStatus.ELIGIBLE_FOR_REVIEW,
    eligibility: EligibilityStatus = EligibilityStatus.ELIGIBLE_FOR_REVIEW,
) -> CanonicalDecisionRecord:
    ts = as_of or _utc_now()
    dec_id = compute_decision_id(symbol, ts, candidate_id, "M4-v1.0")
    gates = (
        GateResult(
            gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
            passed=True,
            blocked=False,
            status="PASS",
            reason="Market data fresh",
        ),
        GateResult(
            gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
            passed=True,
            blocked=False,
            status="PASS",
            reason="Research causal",
        ),
    )
    return CanonicalDecisionRecord(
        decision_id=dec_id,
        candidate_id=candidate_id,
        symbol=symbol,
        decision_time=ts,
        decision_available_at=ts,
        evaluated_at=ts,
        decision_status=status,
        eligibility_status=eligibility,
        strategy_assessment={"direction": "BUY", "entry": 262.0},
        prediction_assessment={"predicted_class": "LONG_SUCCESS", "confidence": 0.85},
        market_data_status={"status": "FRESH"},
        research_context_status={"status": "CAUSAL"},
        news_risk_assessment={"gate_status": "ALLOW"},
        portfolio_assessment={"status": "CONSTRAINTS_SATISFIED"},
        risk_assessment={"status": "APPROVED"},
        gate_results=gates,
        reason_codes=("ALL_GATES_PASSED",),
        evidence_references={"test": "true"},
        policy_version="M4-v1.0",
        warnings=(),
        uncertainty_flags=(),
        explanation="Candidate eligible for review",
        audit_metadata={"source": "test"},
        manual_review_required=True,
        execution_locked=True,
    )


# ---------------------------------------------------------------------------
# 1. CONTRACTS & SERIALIZATION TESTS
# ---------------------------------------------------------------------------
class TestDecisionContracts:
    def test_immutability(self):
        rec = _make_sample_record()
        with pytest.raises(Exception):
            rec.decision_status = DecisionStatus.BLOCKED  # type: ignore[misc]
        with pytest.raises(Exception):
            rec.symbol = "RELIANCE"  # type: ignore[misc]

    def test_compute_decision_id_deterministic(self):
        ts = datetime(2026, 10, 12, 10, 0, 0, tzinfo=timezone.utc)
        id1 = compute_decision_id("ITC", ts, "CAND-1", "M4-v1.0")
        id2 = compute_decision_id("ITC", ts, "CAND-1", "M4-v1.0")
        assert id1 == id2
        assert id1.startswith("DEC-ITC-")

        id3 = compute_decision_id("TCS", ts, "CAND-1", "M4-v1.0")
        assert id1 != id3

    def test_serialization_round_trip(self):
        rec = _make_sample_record()
        d = rec.to_dict()
        assert isinstance(d, dict)
        assert d["decision_id"] == rec.decision_id
        assert d["decision_status"] == rec.decision_status.value
        assert d["eligibility_status"] == rec.eligibility_status.value
        assert d["manual_review_required"] is True
        assert d["execution_locked"] is True

        rebuilt = CanonicalDecisionRecord.from_dict(d)
        assert rebuilt == rec
        assert rebuilt.decision_time == rec.decision_time
        assert rebuilt.gate_results == rec.gate_results

    def test_gate_result_immutability(self):
        gr = GateResult(
            gate_name=DecisionGateName.NEWS_RISK_GATE.value,
            passed=False,
            blocked=True,
            status="BLOCK",
            reason="High risk event detected",
            details={"risk_score": 0.85},
        )
        with pytest.raises(Exception):
            gr.passed = True  # type: ignore[misc]
        assert gr.to_dict()["gate_name"] == "NEWS_RISK_GATE"


# ---------------------------------------------------------------------------
# 2. RECONCILIATION ENGINE TESTS
# ---------------------------------------------------------------------------
class TestDecisionReconciler:
    def setup_method(self):
        self.reconciler = DecisionReconciler()

    def test_clean_pass_eligible_for_review(self):
        gates = [
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=True, blocked=False, status="PASS", reason="Fresh"),
            GateResult(gate_name=DecisionGateName.RESEARCH_CAUSALITY.value, passed=True, blocked=False, status="PASS", reason="Causal"),
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=True, blocked=False, status="PASS", reason="Allow"),
            GateResult(gate_name=DecisionGateName.PREDICTION_VALIDITY.value, passed=True, blocked=False, status="PASS", reason="Valid"),
            GateResult(gate_name=DecisionGateName.STRATEGY_APPROVAL.value, passed=True, blocked=False, status="PASS", reason="Approved"),
            GateResult(gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value, passed=True, blocked=False, status="PASS", reason="Capacity OK"),
            GateResult(gate_name=DecisionGateName.RISK_LIMITS.value, passed=True, blocked=False, status="PASS", reason="Within limits"),
            GateResult(gate_name=DecisionGateName.EXECUTION_SAFETY.value, passed=True, blocked=False, status="PASS", reason="Safe"),
        ]
        status, elig, reasons, warnings, expl = self.reconciler.reconcile(gates)
        assert status == DecisionStatus.ELIGIBLE_FOR_REVIEW
        assert elig == EligibilityStatus.ELIGIBLE_FOR_REVIEW

    def test_non_cancellation_rule_news_risk_blocks_bullish_prediction(self):
        """NON-NEGOTIABLE SAFETY TEST:
        Positive ML predictions (even 0.99 prob) and approved strategy CANNOT override an M3 hard block!
        """
        gates = [
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=True, blocked=False, status="PASS", reason="Fresh"),
            GateResult(gate_name=DecisionGateName.RESEARCH_CAUSALITY.value, passed=True, blocked=False, status="PASS", reason="Causal"),
            GateResult(
                gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                passed=False,
                blocked=True,
                status="BLOCK",
                reason="Severe negative fraud event detected",
                details={"risk_score": 0.95},
            ),
            GateResult(
                gate_name=DecisionGateName.PREDICTION_VALIDITY.value,
                passed=True,
                blocked=False,
                status="PASS",
                reason="Model prediction 0.99 confidence LONG_SUCCESS",
            ),
            GateResult(gate_name=DecisionGateName.STRATEGY_APPROVAL.value, passed=True, blocked=False, status="PASS", reason="Strategy BUY"),
            GateResult(gate_name=DecisionGateName.PORTFOLIO_CONSTRAINTS.value, passed=True, blocked=False, status="PASS", reason="Limits OK"),
            GateResult(gate_name=DecisionGateName.RISK_LIMITS.value, passed=True, blocked=False, status="PASS", reason="Risk OK"),
            GateResult(gate_name=DecisionGateName.EXECUTION_SAFETY.value, passed=True, blocked=False, status="PASS", reason="Safe"),
        ]
        status, elig, reasons, warnings, expl = self.reconciler.reconcile(
            gates,
            news_risk_gate_status=NewsRiskGateStatus.BLOCK,
        )
        assert status == DecisionStatus.BLOCKED
        assert elig == EligibilityStatus.NOT_ELIGIBLE
        assert any("Severe negative fraud event" in r for r in reasons) or any("BLOCKED" in r for r in reasons)

    def test_non_cancellation_rule_risk_engine_blocks(self):
        """Pre-trade risk engine reject cannot be overridden."""
        gates = [
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=True, blocked=False, status="PASS", reason="Fresh"),
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=True, blocked=False, status="PASS", reason="Allow"),
            GateResult(gate_name=DecisionGateName.PREDICTION_VALIDITY.value, passed=True, blocked=False, status="PASS", reason="Valid"),
            GateResult(gate_name=DecisionGateName.STRATEGY_APPROVAL.value, passed=True, blocked=False, status="PASS", reason="Approved"),
            GateResult(
                gate_name=DecisionGateName.RISK_LIMITS.value,
                passed=False,
                blocked=True,
                status="BLOCK",
                reason="Daily max drawdown threshold reached",
            ),
            GateResult(gate_name=DecisionGateName.EXECUTION_SAFETY.value, passed=True, blocked=False, status="PASS", reason="Safe"),
        ]
        status, elig, reasons, warnings, expl = self.reconciler.reconcile(gates)
        assert status == DecisionStatus.BLOCKED
        assert elig == EligibilityStatus.NOT_ELIGIBLE
        assert any("drawdown" in r for r in reasons)

    def test_precedence_hierarchy(self):
        """Test exact precedence: ERROR > INVALID_INPUT > DATA_UNAVAILABLE > EXPIRED > BLOCKED > REVIEW_REQUIRED"""
        # Case 1: Error beats everything
        gates_err = [
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=False, blocked=True, status="BLOCK", reason="Risk block"),
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=False, blocked=False, status="ERROR", reason="Exception raised in feed"),
        ]
        status, elig, reasons, _, _ = self.reconciler.reconcile(gates_err)
        assert status == DecisionStatus.ERROR
        assert elig == EligibilityStatus.NOT_ELIGIBLE

        # Case 2: Data unavailable beats Blocked
        gates_unavail = [
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=False, blocked=True, status="BLOCK", reason="Risk block"),
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=False, blocked=False, status="DATA_UNAVAILABLE", reason="Missing candles"),
        ]
        status, elig, reasons, _, _ = self.reconciler.reconcile(gates_unavail)
        assert status == DecisionStatus.DATA_UNAVAILABLE
        assert elig == EligibilityStatus.NOT_ELIGIBLE

        # Case 3: Blocked beats Review Required
        gates_block_warn = [
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=False, blocked=True, status="BLOCK", reason="Hard block"),
            GateResult(gate_name=DecisionGateName.PREDICTION_VALIDITY.value, passed=True, blocked=False, status="REVIEW_REQUIRED", reason="Warning"),
        ]
        status, elig, reasons, _, _ = self.reconciler.reconcile(gates_block_warn)
        assert status == DecisionStatus.BLOCKED

        # Case 4: Review Required when all non-warning gates pass
        gates_warn = [
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=True, blocked=False, status="PASS", reason="Fresh"),
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=True, blocked=False, status="WARN", reason="Elevated news risk"),
        ]
        status, elig, reasons, warnings, _ = self.reconciler.reconcile(gates_warn)
        assert status == DecisionStatus.REVIEW_REQUIRED
        assert elig == EligibilityStatus.REVIEW_REQUIRED

    def test_fail_safe_on_uncertainty(self):
        """Missing news risk assessment or unknown status triggers fail-safe block when enabled."""
        gates = [
            GateResult(gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value, passed=True, blocked=False, status="PASS", reason="Fresh"),
            GateResult(gate_name=DecisionGateName.NEWS_RISK_GATE.value, passed=False, blocked=False, status="UNKNOWN", reason="Coverage missing"),
        ]
        status, elig, reasons, warnings, expl = self.reconciler.reconcile(
            gates,
            news_risk_gate_status=NewsRiskGateStatus.UNKNOWN,
            fail_safe_on_unknown=True,
        )
        assert status == DecisionStatus.BLOCKED
        assert elig == EligibilityStatus.NOT_ELIGIBLE
        assert any("UNKNOWN" in r for r in reasons)


# ---------------------------------------------------------------------------
# 3. JSONL PERSISTENT STORE TESTS
# ---------------------------------------------------------------------------
class TestJsonlDecisionStore:
    def test_append_and_idempotency(self):
        with TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "decisions.jsonl"
            store = JsonlDecisionStore(path)
            rec = _make_sample_record("ITC")

            assert store.append_unique(rec) is True
            assert store.count() == 1

            assert store.append_unique(rec) is False
            assert store.count() == 1

            loaded = store.get(rec.decision_id)
            assert loaded is not None
            assert loaded.decision_id == rec.decision_id
            assert loaded.symbol == "ITC"

    def test_point_in_time_query(self):
        with TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "decisions.jsonl"
            store = JsonlDecisionStore(path)

            t0 = datetime(2026, 10, 12, 9, 30, 0, tzinfo=timezone.utc)
            t1 = datetime(2026, 10, 12, 10, 0, 0, tzinfo=timezone.utc)
            t2 = datetime(2026, 10, 12, 10, 30, 0, tzinfo=timezone.utc)

            rec0 = _make_sample_record("RELIANCE", as_of=t0, candidate_id="CAND-R0")
            rec1 = _make_sample_record("RELIANCE", as_of=t1, candidate_id="CAND-R1")
            rec2 = _make_sample_record("RELIANCE", as_of=t2, candidate_id="CAND-R2")

            store.append_unique(rec0)
            store.append_unique(rec1)
            store.append_unique(rec2)

            latest_at_t1 = store.get_latest("RELIANCE", as_of=t1)
            assert latest_at_t1 is not None
            assert latest_at_t1.decision_id == rec1.decision_id

            latest_at_t0 = store.get_latest("RELIANCE", as_of=t0)
            assert latest_at_t0 is not None
            assert latest_at_t0.decision_id == rec0.decision_id

            before_t0 = t0 - timedelta(minutes=5)
            assert store.get_latest("RELIANCE", as_of=before_t0) is None

    def test_filter_by_symbol_and_candidate(self):
        with TemporaryDirectory() as tmp_dir:
            path = Path(tmp_dir) / "decisions.jsonl"
            store = JsonlDecisionStore(path)

            store.append_unique(_make_sample_record("ITC", candidate_id="C1"))
            store.append_unique(_make_sample_record("TCS", candidate_id="C2"))
            store.append_unique(_make_sample_record("ITC", candidate_id="C3"))

            itc_recs = store.query(symbol="ITC")
            assert len(itc_recs) == 2

            tcs_recs = store.query(symbol="TCS")
            assert len(tcs_recs) == 1

            c2_recs = store.query(candidate_id="C2")
            assert len(c2_recs) == 1
            assert c2_recs[0].symbol == "TCS"


# ---------------------------------------------------------------------------
# 4. DECISION PIPELINE ORCHESTRATION TESTS
# ---------------------------------------------------------------------------
class TestDecisionPipeline:
    def test_pipeline_e2e_eligible_candidate(self):
        with TemporaryDirectory() as tmp_dir:
            store_path = Path(tmp_dir) / "pipeline_decisions.jsonl"
            store = JsonlDecisionStore(store_path)
            pipeline = DecisionPipeline(store=store)

            pred, analysis_res, candle, risk_engine, risk_ctx = _setup_pipeline_inputs("ITC")

            record = pipeline.evaluate(
                candle=candle,
                prediction=pred,
                analysis_result=analysis_res,
                risk_engine=risk_engine,
                risk_context=risk_ctx,
                candidate_id="CAND-ITC-TEST-1",
                persist=True,
            )

            assert record.symbol == "ITC"
            assert record.decision_status in {DecisionStatus.ELIGIBLE_FOR_REVIEW, DecisionStatus.BLOCKED, DecisionStatus.REVIEW_REQUIRED}
            assert record.manual_review_required is True
            assert record.execution_locked is True
            assert len(record.gate_results) >= 8

            assert store.count() == 1
            stored = store.get(record.decision_id)
            assert stored is not None
            assert stored.decision_id == record.decision_id

    def test_pipeline_blocks_on_news_risk_gate(self):
        with TemporaryDirectory() as tmp_dir:
            risk_store_path = Path(tmp_dir) / "news_risk.jsonl"
            risk_store = JsonlNewsRiskStore(risk_store_path)
            gate = NewsRiskGate(store=risk_store)

            store_path = Path(tmp_dir) / "pipeline_decisions.jsonl"
            store = JsonlDecisionStore(store_path)
            pipeline = DecisionPipeline(news_risk_gate=gate, store=store)

            now_utc = pd.Timestamp.now(tz="UTC")
            ev_time = now_utc.to_pydatetime() - timedelta(minutes=30)
            bad_event = ResearchEvent(
                event_id="ev-fraud-1",
                document_id="doc-fraud-1",
                symbol="RELIANCE",
                event_type=EventType.REGULATORY,
                event_time=ev_time,
                available_at=ev_time,
                confidence=0.98,
                importance=0.95,
                evidence="Regulatory ban announced by authority",
                attributes={
                    "category": EventCategory.REGULATORY_POLICY.value,
                    "subtype": EventSubtype.REGULATORY_BAN.value,
                    "sentiment_score": -0.95,
                    "is_rumor": False,
                },
            )

            pred, analysis_res, candle, risk_engine, risk_ctx = _setup_pipeline_inputs(
                symbol="RELIANCE",
                events=(bad_event,),
                prediction_prob_long=0.95,  # Strong bullish prediction!
            )

            record = pipeline.evaluate(
                candle=candle,
                prediction=pred,
                analysis_result=analysis_res,
                risk_engine=risk_engine,
                risk_context=risk_ctx,
                news_risk_gate=gate,
                candidate_id="CAND-REL-BLOCKED",
                persist=True,
            )

            assert record.decision_status == DecisionStatus.BLOCKED
            assert record.eligibility_status == EligibilityStatus.NOT_ELIGIBLE
            assert record.manual_review_required is True
            assert record.execution_locked is True

    def test_pipeline_missing_candle_fail_safe(self):
        pipeline = DecisionPipeline()
        pred, analysis_res, _, risk_engine, risk_ctx = _setup_pipeline_inputs("HDFCBANK")

        record = pipeline.evaluate(
            candle=None,
            prediction=pred,
            analysis_result=analysis_res,
            risk_engine=risk_engine,
            risk_context=risk_ctx,
            persist=False,
        )

        assert record.decision_status in {DecisionStatus.DATA_UNAVAILABLE, DecisionStatus.INVALID_INPUT}
        assert record.eligibility_status == EligibilityStatus.NOT_ELIGIBLE
        assert record.execution_locked is True


# ---------------------------------------------------------------------------
# 5. INTEGRATION WITH MANUAL DECISION & ORCHESTRATORS
# ---------------------------------------------------------------------------
class TestDecisionLiveIntegration:
    def test_build_live_money_decision_with_pipeline(self):
        with TemporaryDirectory() as tmp_dir:
            store_path = Path(tmp_dir) / "integration_decisions.jsonl"
            store = JsonlDecisionStore(store_path)
            pipeline = DecisionPipeline(store=store)

            pred, analysis_res, candle, risk_engine, risk_ctx = _setup_pipeline_inputs("ITC")

            decision = build_live_money_decision(
                pred,
                analysis_res,
                candle,
                risk_engine,
                risk_context=risk_ctx,
                decision_pipeline=pipeline,
            )

            assert isinstance(decision, CanonicalLiveDecision)
            assert decision.decision_record is not None
            assert decision.decision_record.symbol == "ITC"
            assert decision.decision_record.manual_review_required is True
            assert decision.decision_record.execution_locked is True
            assert store.count() == 1

    def test_orchestrator_decision_pipeline_forwarding(self):
        live_fields = {f.name: f for f in dataclasses.fields(CanonicalLiveReviewOrchestrator)}
        assert "decision_pipeline" in live_fields
        assert live_fields["decision_pipeline"].default is None

        paper_fields = {f.name: f for f in dataclasses.fields(CanonicalLivePaperOrchestrator)}
        assert "decision_pipeline" in paper_fields
        assert paper_fields["decision_pipeline"].default is None

    def test_snapshot_publisher_canonical_decision_helper(self):
        from scripts.publish_live_review_snapshot import _get_live_canonical_decision

        now = _utc_now()
        news_risk_mock = {
            "gate_status": "ALLOW",
            "risk_level": "LOW",
            "risk_score": 0.1,
            "explanation": "No significant adverse news.",
            "reason_codes": [],
        }

        dec_dict = _get_live_canonical_decision(
            symbol="ITC",
            as_of=now,
            news_risk=news_risk_mock,
            signal_type="BUY",
            entry=262.0,
            sl=260.0,
            target=266.0,
        )

        assert isinstance(dec_dict, dict)
        assert dec_dict["symbol"] == "ITC"
        assert dec_dict["decision_status"] == "ELIGIBLE_FOR_REVIEW"
        assert dec_dict["eligibility_status"] == "ELIGIBLE_FOR_REVIEW"
        assert dec_dict["manual_review_required"] is True
        assert dec_dict["execution_locked"] is True

        blocked_risk_mock = {
            "gate_status": "BLOCK",
            "risk_level": "CRITICAL",
            "risk_score": 0.95,
            "explanation": "Critical audit qualification reported.",
            "reason_codes": ["AUDITOR_RESIGNATION_BLOCK"],
        }
        blocked_dict = _get_live_canonical_decision(
            symbol="ITC",
            as_of=now + timedelta(minutes=1),
            news_risk=blocked_risk_mock,
            signal_type="BUY",
        )
        assert blocked_dict["decision_status"] == "BLOCKED"
        assert blocked_dict["eligibility_status"] == "NOT_ELIGIBLE"
