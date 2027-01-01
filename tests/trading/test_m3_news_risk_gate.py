"""Tests for Module M3 — NEWS_RISK_GATE subsystem.

Covers:
- Canonical contracts and serialization round-trip.
- Hard block policies (regulatory, auditor, insolvency, operational, earnings collapse).
- Non-cancellation rule (positive sentiment cannot override a hard block).
- Syndication deduplication (reprints do not artificially inflate risk scores).
- Strict point-in-time causality enforcement (no lookahead leakage).
- Persistent JSONL storage with append-only semantics and deduplication.
- Live pipeline integration (manual_decision, v1_gates, and snapshot publisher).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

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
from trading.live.manual_decision import build_live_money_decision
from trading.live.risk_context import LiveManualRiskContext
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
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _make_sample_doc(
    *,
    source_id: str = "src-1",
    external_id: str = "doc-1",
    title: str = "Test Title",
    content: str = "Test Content",
    symbols: tuple[str, ...] = ("ITC",),
    published_at: datetime,
    observed_at: datetime,
    available_at: datetime,
) -> ResearchDocument:
    return ResearchDocument(
        document_id=f"doc-hash-{external_id}",
        source_id=source_id,
        external_id=external_id,
        title=title,
        content=content,
        published_at=published_at,
        observed_at=observed_at,
        processed_at=observed_at,
        available_at=available_at,
        symbols=symbols,
        entities=symbols,
        content_hash=f"hash-{external_id}",
    )


def _make_sample_event(
    *,
    event_id: str = "ev-1",
    symbol: str = "ITC",
    event_type: EventType = EventType.REGULATORY,
    category: str = EventCategory.REGULATORY_POLICY.value,
    subtype: str = EventSubtype.REGULATORY_BAN.value,
    importance: float = 0.9,
    confidence: float = 0.9,
    sentiment_score: float = -0.85,
    available_at: datetime,
    doc_id: str = "doc-1",
    extra_attributes: dict | None = None,
) -> ResearchEvent:
    attrs = {
        "category": category,
        "subtype": subtype,
        "sentiment_score": sentiment_score,
        "is_rumor": False,
    }
    if extra_attributes:
        attrs.update(extra_attributes)
    return ResearchEvent(
        event_id=event_id,
        document_id=doc_id,
        event_type=event_type,
        symbol=symbol,
        event_time=available_at,
        available_at=available_at,
        importance=importance,
        confidence=confidence,
        evidence=f"Sample evidence for {subtype}",
        attributes=attrs,
    )


# ==============================================================================
# 1. CONTRACTS & SERIALIZATION
# ==============================================================================


def test_news_risk_assessment_contracts_and_serialization():
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    aid = compute_assessment_id("ITC", now, "NEWS-RISK-v1.0", ("ev-1",))
    assert aid.startswith("NRA-ITC-")

    assessment = NewsRiskAssessment(
        assessment_id=aid,
        symbol="ITC",
        decision_time=now,
        assessment_available_at=now,
        gate_status=NewsRiskGateStatus.BLOCK,
        risk_level=NewsRiskLevel.CRITICAL,
        risk_score=0.95,
        reason_codes=(NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value,),
        event_ids=("ev-1",),
        source_document_ids=("doc-1",),
        data_freshness=DataFreshnessStatus.FRESH.value,
        coverage_status=CoverageStatus.FULL.value,
        uncertainty_flags=(),
        evaluated_at=now,
        policy_version="NEWS-RISK-v1.0",
        explanation="Critical regulatory action detected",
    )

    assert assessment.is_blocked is True
    assert assessment.is_actionable is False
    assert assessment.is_unknown is False

    d = assessment.to_dict()
    assert d["assessment_id"] == aid
    assert d["gate_status"] == "BLOCK"
    assert d["risk_level"] == "CRITICAL"
    assert d["risk_score"] == 0.95
    assert NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value in d["reason_codes"]

    restored = NewsRiskAssessment.from_dict(d)
    assert restored == assessment


# ==============================================================================
# 2. HARD BLOCK POLICIES & NON-CANCELLATION
# ==============================================================================


def test_regulatory_ban_triggers_hard_block():
    gate = NewsRiskGate()
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    ev = _make_sample_event(
        event_type=EventType.REGULATORY,
        category=EventCategory.REGULATORY_POLICY.value,
        subtype=EventSubtype.REGULATORY_BAN.value,
        importance=0.95,
        confidence=0.9,
        sentiment_score=-0.9,
        available_at=now - timedelta(minutes=10),
    )

    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(ev,),
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.BLOCK
    assert assessment.risk_level == NewsRiskLevel.CRITICAL
    assert assessment.risk_score >= 0.80
    assert NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value in assessment.reason_codes


def test_auditor_resignation_triggers_hard_block():
    gate = NewsRiskGate()
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    ev = _make_sample_event(
        event_type=EventType.MANAGEMENT,
        category=EventCategory.MANAGEMENT_GOVERNANCE.value,
        subtype=EventSubtype.AUDITOR_RESIGNATION.value,
        importance=0.85,
        confidence=0.85,
        sentiment_score=-0.8,
        available_at=now - timedelta(minutes=15),
    )

    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(ev,),
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.BLOCK
    assert assessment.risk_level in (NewsRiskLevel.CRITICAL, NewsRiskLevel.HIGH)
    assert NewsRiskReasonCode.AUDITOR_RESIGNATION_BLOCK.value in assessment.reason_codes


def test_insolvency_nclt_triggers_hard_block():
    gate = NewsRiskGate()
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    ev = _make_sample_event(
        event_type=EventType.LITIGATION,
        category=EventCategory.LITIGATION_DISPUTES.value,
        subtype=EventSubtype.NCLT_INSOLVENCY.value,
        importance=0.95,
        confidence=0.9,
        sentiment_score=-0.95,
        available_at=now - timedelta(minutes=5),
    )

    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(ev,),
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.BLOCK
    assert assessment.risk_level == NewsRiskLevel.CRITICAL
    assert NewsRiskReasonCode.INSOLVENCY_NCLT_BLOCK.value in assessment.reason_codes


def test_positive_sentiment_cannot_cancel_hard_block():
    """Non-cancellation rule: High positive sentiment or bullish event must NOT cancel a hard block."""
    gate = NewsRiskGate()
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    # Catastrophic event: Regulatory ban
    bad_ev = _make_sample_event(
        event_id="bad-ev",
        event_type=EventType.REGULATORY,
        category=EventCategory.REGULATORY_POLICY.value,
        subtype=EventSubtype.REGULATORY_BAN.value,
        importance=0.95,
        confidence=0.95,
        sentiment_score=-0.9,
        available_at=now - timedelta(minutes=10),
    )
    # Euphoric positive event: Massive earnings beat
    good_ev = _make_sample_event(
        event_id="good-ev",
        event_type=EventType.EARNINGS,
        category=EventCategory.EARNINGS.value,
        subtype=EventSubtype.EARNINGS_BEAT.value,
        importance=0.99,
        confidence=0.99,
        sentiment_score=+0.99,
        available_at=now - timedelta(minutes=5),
    )

    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(bad_ev, good_ev),
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.BLOCK
    assert assessment.risk_level == NewsRiskLevel.CRITICAL
    assert NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value in assessment.reason_codes
    assert assessment.is_blocked is True


# ==============================================================================
# 3. SYNDICATION DEDUPLICATION
# ==============================================================================


def test_syndicated_duplicates_do_not_inflate_risk_score():
    """Identical syndicated copies of an analyst rating cut must not escalate to a hard block."""
    gate = NewsRiskGate()
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    # Multiple duplicate events of a mild negative event
    events = tuple(
        _make_sample_event(
            event_id=f"syndicated-ev-{i}",
            event_type=EventType.ANALYST_RATING,
            category=EventCategory.ANALYST_RATINGS.value,
            subtype="DOWNGRADE",
            importance=0.4,
            confidence=0.7,
            sentiment_score=-0.4,
            available_at=now - timedelta(minutes=20),
        )
        for i in range(5)
    )

    single_assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=events[:1],
        persist=False,
    )

    multi_assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=events,
        persist=False,
    )

    # Risk score should remain bounded, not multiplied by 5
    assert multi_assessment.risk_score <= 0.60
    assert abs(multi_assessment.risk_score - single_assessment.risk_score) < 0.20
    assert multi_assessment.gate_status != NewsRiskGateStatus.BLOCK


# ==============================================================================
# 4. STRICT POINT-IN-TIME CAUSALITY
# ==============================================================================


def test_point_in_time_causality_excludes_future_evidence():
    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    future = now + timedelta(minutes=30)
    past = now - timedelta(minutes=15)

    ev_past = _make_sample_event(
        event_id="ev-past",
        event_type=EventType.NEWS,
        category=EventCategory.DIVIDENDS_CORPORATE_ACTIONS.value,
        subtype=EventSubtype.DIVIDEND_INTERIM.value,
        importance=0.3,
        confidence=0.8,
        sentiment_score=0.1,
        available_at=past,
    )
    ev_future = _make_sample_event(
        event_id="ev-future",
        event_type=EventType.REGULATORY,
        category=EventCategory.REGULATORY_POLICY.value,
        subtype=EventSubtype.REGULATORY_BAN.value,
        importance=0.99,
        confidence=0.99,
        sentiment_score=-0.99,
        available_at=future,
    )

    gate = NewsRiskGate()

    # At decision_time = now, future event must NOT be visible
    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(ev_past, ev_future),
        persist=False,
    )

    assert "ev-future" not in assessment.event_ids
    assert assessment.gate_status != NewsRiskGateStatus.BLOCK
    assert NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value not in assessment.reason_codes

    # At decision_time = future + 5 min, the event IS causal and blocks
    future_decision = future + timedelta(minutes=5)
    future_assessment = gate.evaluate(
        symbol="ITC",
        decision_time=future_decision,
        events=(ev_past, ev_future),
        persist=False,
    )
    assert "ev-future" in future_assessment.event_ids
    assert future_assessment.gate_status == NewsRiskGateStatus.BLOCK


# ==============================================================================
# 5. PERSISTENT JSONL STORAGE
# ==============================================================================


def test_jsonl_news_risk_store_persistence_and_deduplication():
    with TemporaryDirectory() as tmpdir:
        store_path = Path(tmpdir) / "news_risk.jsonl"
        store = JsonlNewsRiskStore(path=store_path)

        t1 = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
        t2 = datetime(2026, 10, 12, 10, 15, tzinfo=timezone.utc)

        a1 = NewsRiskAssessment(
            assessment_id=compute_assessment_id("ITC", t1, "v1", ()),
            symbol="ITC",
            decision_time=t1,
            assessment_available_at=t1,
            gate_status=NewsRiskGateStatus.CLEAR,
            risk_level=NewsRiskLevel.LOW,
            risk_score=0.15,
            reason_codes=(NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value,),
            event_ids=(),
            source_document_ids=(),
            data_freshness=DataFreshnessStatus.FRESH.value,
            coverage_status=CoverageStatus.FULL.value,
            uncertainty_flags=(),
            evaluated_at=t1,
            policy_version="v1",
            explanation="Clear",
        )

        a2 = NewsRiskAssessment(
            assessment_id=compute_assessment_id("ITC", t2, "v1", ("ev-rumor",)),
            symbol="ITC",
            decision_time=t2,
            assessment_available_at=t2,
            gate_status=NewsRiskGateStatus.WARN,
            risk_level=NewsRiskLevel.MEDIUM,
            risk_score=0.45,
            reason_codes=(NewsRiskReasonCode.UNCONFIRMED_RUMOR_WARN.value,),
            event_ids=("ev-rumor",),
            source_document_ids=(),
            data_freshness=DataFreshnessStatus.FRESH.value,
            coverage_status=CoverageStatus.PARTIAL.value,
            uncertainty_flags=("RUMOR_PRESENT",),
            evaluated_at=t2,
            policy_version="v1",
            explanation="Rumor warning",
        )

        # Append assessments
        assert store.append_unique(a1) is True
        # Appending duplicate a1 returns False (idempotent deduplication)
        assert store.append_unique(a1) is False
        assert store.append_unique(a2) is True

        # Point-in-time querying
        latest_at_t1 = store.get_latest("ITC", as_of=t1)
        assert latest_at_t1 is not None
        assert latest_at_t1.assessment_id == a1.assessment_id
        assert latest_at_t1.gate_status == NewsRiskGateStatus.CLEAR

        latest_at_t2 = store.get_latest("ITC", as_of=t2)
        assert latest_at_t2 is not None
        assert latest_at_t2.assessment_id == a2.assessment_id
        assert latest_at_t2.gate_status == NewsRiskGateStatus.WARN

        # As of before t1: returns None
        before = t1 - timedelta(minutes=5)
        assert store.get_latest("ITC", as_of=before) is None

        # Rehydrate store from disk
        new_store = JsonlNewsRiskStore(path=store_path)
        assert len(new_store.query(symbol="ITC")) == 2


# ==============================================================================
# 6. PIPELINE INTEGRATION
# ==============================================================================


def _setup_manual_decision_inputs(
    symbol: str = "RELIANCE",
    ts: pd.Timestamp | None = None,
    events: tuple[ResearchEvent, ...] = (),
):
    now_utc = pd.Timestamp.now(tz="UTC")
    timestamp = ts or (now_utc - pd.Timedelta(seconds=5))
    
    # 1. Prediction context
    prediction = PredictionContext(
        timestamp=timestamp,
        symbol=symbol,
        probabilities=pd.DataFrame(
            [[0.80, 0.10, 0.10]],
            columns=["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"],
        ),
        predicted_class="LONG_SUCCESS",
        model_version="test-model-v1",
        feature_version="v1.0",
        analysis_version="v1.0",
    )

    # 2. Candle
    candle = Candle(
        symbol=symbol,
        exchange="NSE",
        timeframe_minutes=5,
        timestamp=timestamp,
        open=2500.0,
        high=2510.0,
        low=2495.0,
        close=2505.0,
        volume=50000.0,
    )

    # 3. MarketAnalysisResult
    from types import SimpleNamespace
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

    feature_data = {
        "timestamp": [timestamp],
        "vwap_distance_pct": [0.5],
        "rvol_20": [1.5],
        "higher_high": [True],
        "higher_low": [True],
        "lower_low": [False],
        "lower_high": [False],
    }
    features_df = pd.DataFrame(feature_data)

    regime_df = pd.DataFrame({
        "timestamp": [timestamp],
        "regime": ["TREND_UP"],
        "regime_probability": [0.90],
    })

    indicators_df = pd.DataFrame({
        "timestamp": [timestamp],
        "close": [2500.0],
        "atr_14": [10.0],
        "swing_low": [2450.0],
    })

    analysis_result = MarketAnalysisResult(
        indicators=indicators_df,
        features=features_df,
        regime=regime_df,
        analysis=analysis,
    )

    # 4. Risk context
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
        sector="ENERGY",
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


def test_build_live_money_decision_blocks_on_news_risk():
    """Manual decision authority must fail closed if news_risk_gate returns BLOCK."""
    now_utc = pd.Timestamp.now(tz="UTC")
    timestamp = now_utc - pd.Timedelta(seconds=5)
    bad_ev = _make_sample_event(
        symbol="RELIANCE",
        event_type=EventType.REGULATORY,
        category=EventCategory.REGULATORY_POLICY.value,
        subtype=EventSubtype.REGULATORY_BAN.value,
        importance=0.95,
        confidence=0.95,
        sentiment_score=-0.95,
        available_at=timestamp.to_pydatetime() - timedelta(minutes=10),
    )

    pred, analysis_res, candle, risk_engine, risk_ctx = _setup_manual_decision_inputs(
        symbol="RELIANCE",
        ts=timestamp,
        events=(bad_ev,),
    )

    # Configure a news risk gate that evaluates the research context
    gate = NewsRiskGate()

    decision_blocked = build_live_money_decision(
        pred,
        analysis_res,
        candle,
        risk_engine,
        risk_context=risk_ctx,
        news_risk_gate=gate,
    )

    assert decision_blocked.risk_status == "NEWS_RISK_BLOCKED"
    assert decision_blocked.news_risk_assessment is not None
    assert decision_blocked.news_risk_assessment.is_blocked is True
    assert NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value in decision_blocked.news_risk_assessment.reason_codes


def test_v1_gates_research_valid_reflects_news_risk():
    """Universe v1_gates research_valid becomes False when news risk is blocked."""
    from types import SimpleNamespace
    from nse_universe.v1_gates import build_v1_hard_gate_report

    now = pd.Timestamp.now(tz="UTC")
    blocked_assessment = NewsRiskAssessment(
        assessment_id="test-block",
        symbol="ITC",
        decision_time=now.to_pydatetime(),
        assessment_available_at=now.to_pydatetime(),
        gate_status=NewsRiskGateStatus.BLOCK,
        risk_level=NewsRiskLevel.CRITICAL,
        risk_score=0.9,
        reason_codes=(NewsRiskReasonCode.REGULATORY_ENFORCEMENT_BLOCK.value,),
        event_ids=(),
        source_document_ids=(),
        data_freshness=DataFreshnessStatus.FRESH.value,
        coverage_status=CoverageStatus.FULL.value,
        uncertainty_flags=(),
        evaluated_at=now.to_pydatetime(),
        policy_version="v1",
        explanation="Blocked by SEBI regulatory ban",
    )

    candidate = SimpleNamespace(symbol="ITC", instrument_key="NSE_EQ|INE154A01025", price=450.0)
    strategy = SimpleNamespace(timestamp=now)
    risk = SimpleNamespace(approved=True)
    decision = SimpleNamespace(
        prediction=SimpleNamespace(timestamp=now, analysis_version="v1.0", feature_version="v1.0"),
        risk_context=None,
        research_context=SimpleNamespace(as_of=now.to_pydatetime()),
        news_risk_assessment=blocked_assessment,
    )

    report = build_v1_hard_gate_report(
        candidate=candidate,
        strategy=strategy,
        risk=risk,
        portfolio_approved=True,
        decision=decision,
        candle_timestamp=now,
    )

    assert report.states["research_valid"] is False
    assert "News risk gate BLOCKED" in report.reasons["research_valid"]


def test_publish_live_review_snapshot_news_risk_helper():
    """Verify _get_live_news_risk generates valid payload for dashboard."""
    from scripts.publish_live_review_snapshot import _get_live_news_risk

    now = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    res = _get_live_news_risk("ITC", now)
    assert isinstance(res, dict)
    assert "gate_status" in res
    assert "risk_level" in res
    assert "risk_score" in res
    assert "reason_codes" in res
    assert res["gate_status"] in {"CLEAR", "WARN", "BLOCK", "UNKNOWN", "ERROR"}

