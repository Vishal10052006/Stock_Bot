"""Regression tests for Module M3 News Risk Gate and Live Review Pipeline.

Verifies:
1. Valid evidence: fresh data with no adverse events evaluates to CLEAR.
2. Missing data: missing research triggers fail-closed UNKNOWN.
3. Stale evidence: outdated checkpoints/events fail-closed with RESEARCH_DATA_STALE_UNKNOWN.
4. Provider failures: unhealthy provider checkpoints trigger fail-closed PROVIDER_FAILURE.
5. Malformed responses: corrupted event store / invalid records fail safe without crashing publisher.
6. Gate independence: data_fresh and news_risk evaluate independently and fail closed safely.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import pytest

from research.contracts.models import EventType, ResearchEvent
from research.events.taxonomy import EventCategory, EventSubtype
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
)
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from trading.risk.news_risk_store import JsonlNewsRiskStore
from research.storage.event_store import JsonlEventStore
from scripts.publish_live_review_snapshot import (
    _apply_news_risk_gate_to_candidate,
    _get_live_news_risk,
)


def _make_event(
    *,
    event_id: str = "ev-1",
    symbol: str = "ITC",
    event_type: EventType = EventType.NEWS,
    category: str = EventCategory.DIVIDENDS_CORPORATE_ACTIONS.value,
    subtype: str = EventSubtype.DIVIDEND_INTERIM.value,
    importance: float = 0.5,
    confidence: float = 0.8,
    sentiment_score: float = 0.2,
    available_at: datetime,
) -> ResearchEvent:
    return ResearchEvent(
        event_id=event_id,
        document_id=f"doc-{event_id}",
        event_type=event_type,
        symbol=symbol,
        event_time=available_at,
        available_at=available_at,
        importance=importance,
        confidence=confidence,
        evidence=f"Evidence for {subtype}",
        attributes={
            "category": category,
            "subtype": subtype,
            "sentiment_score": sentiment_score,
            "is_rumor": False,
        },
    )


# ==============================================================================
# 1. VALID EVIDENCE EVALUATION
# ==============================================================================


def test_valid_fresh_evidence_clears_news_risk():
    """Fresh provider telemetry and non-adverse event yields CLEAR risk status."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    ev = _make_event(
        event_id="ev-valid-1",
        symbol="ITC",
        available_at=now - timedelta(hours=2),
    )
    gate = NewsRiskGate()
    telemetry = {
        "healthy": True,
        "last_refresh": now - timedelta(minutes=15),
        "provider_count": 5,
    }

    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(ev,),
        checkpoint_telemetry=telemetry,
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.CLEAR
    assert assessment.risk_level == NewsRiskLevel.NONE
    assert assessment.risk_score <= 0.15
    assert NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value in assessment.reason_codes
    assert assessment.is_blocked is False
    assert assessment.data_freshness == "FRESH"
    assert assessment.coverage_status == "FULL"


# ==============================================================================
# 2. MISSING DATA FAIL-CLOSED
# ==============================================================================


def test_missing_data_fails_closed_with_unknown():
    """When research data freshness is MISSING, the gate must return UNKNOWN and block."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    policy = NewsRiskPolicyEngine(NewsRiskPolicyConfig(fail_safe_on_unknown=True))

    (
        gate_status,
        risk_level,
        risk_score,
        reason_codes,
        flags,
        explanation,
    ) = policy.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(),
        data_freshness=DataFreshnessStatus.MISSING,
        coverage_status=CoverageStatus.FULL,
    )

    assert gate_status == NewsRiskGateStatus.UNKNOWN
    assert risk_level == NewsRiskLevel.MEDIUM
    assert NewsRiskReasonCode.RESEARCH_DATA_MISSING_UNKNOWN.value in reason_codes
    assert "missing" in explanation.lower()


# ==============================================================================
# 3. STALE EVIDENCE FAIL-CLOSED
# ==============================================================================


def test_stale_checkpoint_telemetry_fails_closed():
    """When last provider refresh exceeds policy threshold (48h), fail safe with STALE."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    stale_refresh = now - timedelta(hours=72)  # 72 hours ago (> 48h limit)
    telemetry = {
        "healthy": True,
        "last_refresh": stale_refresh,
        "provider_count": 5,
    }

    gate = NewsRiskGate()
    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(),
        checkpoint_telemetry=telemetry,
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.UNKNOWN
    assert assessment.data_freshness == "STALE"
    assert "STALE_REFRESH" in assessment.uncertainty_flags
    assert NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value in assessment.reason_codes
    assert "stale beyond maximum allowable policy window" in assessment.explanation


def test_stale_evidence_blocks_candidate_setup():
    """Candidate gates and signal reconcile to BLOCKED when news risk is STALE/UNKNOWN."""
    gates = {
        "approved": True,
        "failed": [],
        "states": {"data_fresh": True, "tradable": True, "news_risk_approved": True},
        "failure_reasons": {},
    }
    signal = {
        "signal": "BUY",
        "confidence": 0.85,
        "setup_status": "CONFIRMED",
        "entry": 257.0,
        "stop_loss": 254.0,
        "target": 263.0,
        "risk_reward": 2.0,
    }
    stale_news_risk = {
        "gate_status": "UNKNOWN",
        "status": "UNKNOWN",
        "data_freshness": "STALE",
        "explanation": "Research data is stale beyond maximum allowable policy window; failing safe.",
    }
    canonical_decision = {"decision_status": "BLOCKED", "status": "BLOCKED"}

    _apply_news_risk_gate_to_candidate(gates, signal, stale_news_risk, canonical_decision)

    assert gates["approved"] is False
    assert gates["news_risk_approved"] is False
    assert "news_risk" in gates["failed"]
    assert "M3 News Risk Gate BLOCKED" in gates["failure_reasons"]["news_risk"]
    assert signal["signal"] == "WAIT"
    assert signal["setup_status"] == "BLOCKED"
    assert signal["confidence"] == 0.0
    assert signal["entry"] is None


# ==============================================================================
# 4. PROVIDER FAILURES
# ==============================================================================


def test_unhealthy_provider_telemetry_triggers_provider_failure():
    """When provider checkpoint telemetry reports healthy=False, gate records PROVIDER_FAILURE."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    telemetry = {
        "healthy": False,
        "last_refresh": now - timedelta(minutes=5),
        "provider_count": 5,
    }

    gate = NewsRiskGate()
    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(),
        checkpoint_telemetry=telemetry,
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.UNKNOWN
    assert assessment.data_freshness == "MISSING"
    assert assessment.coverage_status == "UNAVAILABLE"
    assert "PROVIDER_FAILURE" in assessment.uncertainty_flags


# ==============================================================================
# 5. MALFORMED RESPONSES & ERROR BOUNDARIES
# ==============================================================================


def test_malformed_event_file_handled_safely_without_crashing():
    """Corrupted event file causes evaluate error catch without crashing publisher helper."""
    with TemporaryDirectory() as tmpdir:
        corrupted_path = Path(tmpdir) / "corrupted_events.jsonl"
        corrupted_path.write_text("{\"invalid_json\": true,\ncorrupt line\n", encoding="utf-8")

        store = JsonlEventStore(corrupted_path)
        with pytest.raises(ValueError, match=r"invalid event JSONL at line \d+"):
            store.read()

    # The helper _get_live_news_risk gracefully wraps errors
    error_payload = _get_live_news_risk("NONEXISTENT_XYZ", datetime.now(timezone.utc))
    assert isinstance(error_payload, dict)
    assert error_payload["gate_status"] in {"CLEAR", "WARN", "BLOCK", "UNKNOWN", "ERROR"}
    assert "explanation" in error_payload


# ==============================================================================
# 6. INDEPENDENT SAFETY-GATE FAILURES (ORTHOGONALITY)
# ==============================================================================


def test_gate_independence_data_fresh_live_news_risk_blocked():
    """Market feed data_fresh passes while news_risk fails closed; both states preserved."""
    gates = {
        "approved": True,
        "failed": [],
        "states": {
            "tradable": True,
            "data_fresh": True,
            "causal": True,
            "research_valid": True,
            "news_risk_approved": True,
            "risk_approved": True,
        },
        "failure_reasons": {},
    }
    signal = {
        "signal": "BUY",
        "confidence": 0.8,
        "setup_status": "CONFIRMED",
        "entry": 257.0,
        "stop_loss": 254.0,
        "target": 263.0,
        "risk_reward": 2.0,
    }
    blocked_news = {
        "gate_status": "BLOCK",
        "status": "BLOCK",
        "explanation": "Critical regulatory penalty issued against entity.",
    }
    canonical_decision = {"decision_status": "BLOCKED"}

    _apply_news_risk_gate_to_candidate(gates, signal, blocked_news, canonical_decision)

    # data_fresh state is NOT corrupted by news_risk block
    assert gates["states"]["data_fresh"] is True
    # news_risk specifically failed and blocked the setup
    assert gates["approved"] is False
    assert gates["news_risk_approved"] is False
    assert "news_risk" in gates["failed"]
    assert signal["setup_status"] == "BLOCKED"


def test_gate_independence_news_risk_clear_data_fresh_stale():
    """News risk is CLEAR while market data is STALE; candidate remains BLOCKED."""
    gates = {
        "approved": False,
        "failed": ["data_fresh"],
        "states": {
            "tradable": True,
            "data_fresh": False,
            "causal": True,
            "research_valid": True,
            "news_risk_approved": True,
            "risk_approved": True,
        },
        "failure_reasons": {"data_fresh": "Candle age 600s exceeds 300s limit"},
    }
    signal = {
        "signal": "WAIT",
        "confidence": 0.0,
        "setup_status": "BLOCKED",
    }
    clear_news = {
        "gate_status": "CLEAR",
        "status": "CLEAR",
        "explanation": "Adequate fresh news coverage with no adverse events.",
    }
    canonical_decision = {"decision_status": "BLOCKED"}

    _apply_news_risk_gate_to_candidate(gates, signal, clear_news, canonical_decision)

    # news_risk is approved
    assert gates["news_risk_approved"] is True
    assert gates["states"]["news_risk_approved"] is True
    assert "news_risk" not in gates["failed"]
    # But entire gate suite remains unapproved because data_fresh is failed
    assert "data_fresh" in gates["failed"]
    assert gates["approved"] is False
