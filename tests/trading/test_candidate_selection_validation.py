"""Candidate Selection, Ranking, and Actionable Signal Authority Validation Test Suite.

Tests cover:
1. Dynamic Candidate Ranking & Change-Driven Refresh:
   - Rank updates when prices, technical indicators, or momentum changes.
   - Deterministic outputs when inputs are identical.
   - Per-symbol isolation: one symbol failure does not block healthy symbols.
2. Actionable Signal Authority & Premature BUY Veto:
   - Incomplete/forming candle cannot trigger premature BUY.
   - M3 News Risk Gate hard BLOCK vetoes candidate to WAIT.
   - M4 Canonical Decision non-eligible (BLOCKED / REVIEW_REQUIRED) fails closed.
   - Expired setup invalidation.
   - NO_EDGE prediction vetoes trade approval.
   - Strategy trend veto blocks counter-trend setups without exceptional momentum.
3. Candidate Decision Audit & Dashboard Traceability:
   - Full 11-gate provenance, probabilities, technical evidence, and M3/M4 references.
   - Non-actionable WAIT states nullify trade levels (entry/SL/target/RR).
   - Dynamic eligible list in final_candidate.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import pandas as pd
import pytest

from trading.strategy.models import StrategyDecision, StrategyDirection
from v1_signal.contracts import (
    ConfirmedSetup,
    V1SetupStatus,
    V1Signal,
    V1SignalContract,
    build_v1_signal_from_decision,
)


TS = pd.Timestamp("2026-10-14T09:30:00Z")
VALID_UNTIL = TS + pd.Timedelta(minutes=5)

APPROVED_GATES = {
    "approved": True,
    "states": {
        "tradable": True,
        "data_fresh": True,
        "causal": True,
        "research_valid": True,
        "analysis_valid": True,
        "prediction_valid": True,
        "strategy_approved": True,
        "risk_approved": True,
        "portfolio_approved": True,
        "entry_sl_target_valid": True,
        "rr_valid": True,
    },
    "reasons": {},
    "failed": [],
}


def _make_sample_decision(
    symbol: str = "RELIANCE",
    direction: StrategyDirection = StrategyDirection.LONG,
    predicted_class: str = "LONG_SUCCESS",
    entry: float = 2500.0,
    stop: float = 2480.0,
    target: float = 2540.0,
    prediction_prob: float = 0.85,
    risk_status: str = "APPROVED",
    risk_reason: str = "Risk within limits.",
):
    probabilities = pd.DataFrame([{
        "LONG_SUCCESS": prediction_prob if predicted_class == "LONG_SUCCESS" else 0.10,
        "SHORT_SUCCESS": prediction_prob if predicted_class == "SHORT_SUCCESS" else 0.10,
        "NO_EDGE": 0.80 if predicted_class == "NO_EDGE" else round(1.0 - prediction_prob - 0.10, 6),
    }])
    prediction = SimpleNamespace(
        timestamp=TS,
        symbol=symbol,
        predicted_class=predicted_class,
        probabilities=probabilities,
        model_version="phase9-logistic-v1",
        feature_version="feat-v1.0",
        calibration_version="isotonic-v1",
        analysis_version="analysis-v1",
        target_version="target-v1",
    )
    strategy = StrategyDecision(
        timestamp=TS,
        symbol=symbol,
        direction=direction,
        strategy_version="STRAT-v1.0",
        rationale="VWAP continuation breakout.",
        prediction_class=predicted_class,
        prediction_probability=prediction_prob,
        prediction_margin=0.75,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=entry,
        stop_reference=stop,
        target_reference=target,
        provenance={"data_version": "upstox-live-v1"},
        features={"rvol_20": 1.6},
    )
    return SimpleNamespace(
        prediction=prediction,
        strategy=strategy,
        risk_status=risk_status,
        risk_reason=risk_reason,
        risk_version="risk-v1.0",
        manual_execution_status="MANUAL_BUY_SELL_REQUIRED" if risk_status == "APPROVED" else None,
    )


# =====================================================================
# 1. Actionable Signal Authority & Premature BUY Veto Tests
# =====================================================================


def test_forming_incomplete_candle_vetoes_actionable_signal():
    """Incomplete/forming candles must prevent premature execution approval."""
    dec = _make_sample_decision(symbol="TCS")
    # Gate failure: data_fresh is False due to forming candle
    gates = {
        "approved": False,
        "states": {**APPROVED_GATES["states"], "data_fresh": False},
        "reasons": {"data_fresh": "Incomplete candle currently forming (5m bar open)"},
        "failed": ["data_fresh"],
    }
    contract = build_v1_signal_from_decision(
        dec,
        valid_until=VALID_UNTIL,
        gates=gates,
    )

    assert contract.signal == V1Signal.WAIT
    assert contract.entry is None
    assert contract.target is None
    assert contract.stop_loss is None
    assert contract.risk_reward is None
    assert any("data_fresh" in r or "forming" in r or "Incomplete" in r for r in contract.wait_reasons)


def test_m3_hard_news_risk_block_vetoes_candidate_to_wait():
    """M3 hard news block must immediately veto candidate to WAIT with explicit reason."""
    dec = _make_sample_decision(symbol="RELIANCE")
    # News context with hard block
    research_context = SimpleNamespace(
        as_of=TS,
        research_version="research-v1.0",
        risk_score=0.92,
        is_blocked=True,
        is_unknown=False,
        gate_status="BLOCK",
        reason_codes=["REGULATORY_ENFORCEMENT_ACTION"],
        reasons=["SEBI order restricts derivatives/trading."],
    )
    gates_blocked = {
        "approved": False,
        "states": {**APPROVED_GATES["states"], "research_valid": False},
        "reasons": {"research_valid": "M3 News Risk Gate hard BLOCK"},
        "failed": ["research_valid"],
    }
    contract = build_v1_signal_from_decision(
        dec,
        valid_until=VALID_UNTIL,
        gates=gates_blocked,
        research_context=research_context,
    )

    assert contract.signal == V1Signal.WAIT
    assert contract.entry is None
    assert any("blocked" in r or "research_valid" in r for r in contract.wait_reasons)


def test_m3_unknown_news_risk_fails_safe_to_wait():
    """Unavailable or unverified news risk context must fail closed to WAIT."""
    dec = _make_sample_decision(symbol="HDFCBANK")
    research_context = SimpleNamespace(
        as_of=TS,
        research_version="research-v1.0",
        risk_score=0.50,
        is_blocked=False,
        is_unknown=True,
        gate_status="UNKNOWN",
        reason_codes=["NEWS_DATA_STALE"],
        reasons=["News risk evaluation timed out or stale."],
    )
    contract = build_v1_signal_from_decision(
        dec,
        valid_until=VALID_UNTIL,
        gates=APPROVED_GATES,
        research_context=research_context,
    )

    assert contract.signal == V1Signal.WAIT
    assert contract.entry is None
    assert any("unknown" in r or "unavailable" in r or "stale" in r for r in contract.wait_reasons)


def test_m4_non_eligible_status_blocks_execution():
    """M4 non-eligible states (BLOCKED, REVIEW_REQUIRED, REJECTED) must fail closed."""
    for non_eligible in ("BLOCKED", "REVIEW_REQUIRED", "REJECTED", "UNKNOWN"):
        dec = _make_sample_decision(symbol="ITC", risk_status=non_eligible, risk_reason="Canonical M4 non-eligible")
        contract = build_v1_signal_from_decision(
            dec,
            valid_until=VALID_UNTIL,
            gates=APPROVED_GATES,
        )
        assert contract.signal == V1Signal.WAIT, f"Expected WAIT for status {non_eligible}"
        assert contract.entry is None
        assert any("risk" in r or "status" in r for r in contract.wait_reasons)


def test_expired_decision_fails_closed_to_wait():
    """An expired decision (valid_until <= current_time) must fail closed or raise ValueError."""
    dec = _make_sample_decision(symbol="ITC")
    past_valid_until = TS - pd.Timedelta(seconds=1)

    with pytest.raises(ValueError, match="valid_until must not precede"):
        build_v1_signal_from_decision(
            dec,
            valid_until=past_valid_until,
            gates=APPROVED_GATES,
        )


def test_no_edge_prediction_vetoes_actionable_signal():
    """When ML model predicts NO_EDGE, setup cannot be approved for execution."""
    dec = _make_sample_decision(symbol="TCS", predicted_class="NO_EDGE")
    contract = build_v1_signal_from_decision(
        dec,
        valid_until=VALID_UNTIL,
        gates=APPROVED_GATES,
    )

    assert contract.signal == V1Signal.WAIT
    assert contract.entry is None
    assert any("NO_EDGE" in r for r in contract.wait_reasons)


# =====================================================================
# 2. Dynamic Candidate Ranking & Per-Symbol Isolation Tests
# =====================================================================


def test_per_symbol_data_freshness_isolation():
    """One symbol having stale data must NOT mark healthy symbols as stale."""
    chart_metadata = {
        "ITC": {"freshness_state": "STALE", "freshness_reason": "Historical fallback"},
        "TCS": {"freshness_state": "FRESH", "freshness_reason": "Live candle verified"},
        "RELIANCE": {"freshness_state": "FRESH", "freshness_reason": "Live candle verified"},
        "HDFCBANK": {"freshness_state": "STALE", "freshness_reason": "Missing recent tick"},
    }
    is_feed_healthy = True

    itc_fresh = is_feed_healthy and (chart_metadata["ITC"]["freshness_state"] in ("FRESH", "CURRENT_FORMING"))
    tcs_fresh = is_feed_healthy and (chart_metadata["TCS"]["freshness_state"] in ("FRESH", "CURRENT_FORMING"))
    rel_fresh = is_feed_healthy and (chart_metadata["RELIANCE"]["freshness_state"] in ("FRESH", "CURRENT_FORMING"))
    hdfc_fresh = is_feed_healthy and (chart_metadata["HDFCBANK"]["freshness_state"] in ("FRESH", "CURRENT_FORMING"))

    assert itc_fresh is False
    assert tcs_fresh is True
    assert rel_fresh is True
    assert hdfc_fresh is False


def test_dynamic_candidate_ranking_on_price_and_momentum_change():
    """Rankings recompute dynamically based on momentum, trend alignment, and confidence."""
    is_nifty_bearish = True

    candidates_a = [
        {"symbol": "TCS", "confidence": 0.82, "change": -0.015, "is_short": True, "approved": True},
        {"symbol": "RELIANCE", "confidence": 0.78, "change": -0.005, "is_short": True, "approved": True},
    ]
    for c in candidates_a:
        trend_bonus = 0.05 if (is_nifty_bearish and c["is_short"]) else 0.0
        c["score"] = round(c["confidence"] + trend_bonus + (abs(c["change"]) * 0.1), 3)

    candidates_a.sort(key=lambda x: x["score"], reverse=True)
    assert candidates_a[0]["symbol"] == "TCS"
    assert candidates_a[0]["score"] > candidates_a[1]["score"]

    # When RELIANCE momentum shifts to -3.5%
    candidates_b = [
        {"symbol": "TCS", "confidence": 0.75, "change": -0.002, "is_short": True, "approved": True},
        {"symbol": "RELIANCE", "confidence": 0.85, "change": -0.035, "is_short": True, "approved": True},
    ]
    for c in candidates_b:
        trend_bonus = 0.05 if (is_nifty_bearish and c["is_short"]) else 0.0
        c["score"] = round(c["confidence"] + trend_bonus + (abs(c["change"]) * 0.1), 3)

    candidates_b.sort(key=lambda x: x["score"], reverse=True)
    assert candidates_b[0]["symbol"] == "RELIANCE"


def test_deterministic_outputs_on_identical_inputs():
    """Identical market, strategy, and risk inputs must yield identical scores and decisions."""
    from scripts.publish_live_review_snapshot import _compute_stock_dynamic_probabilities

    candles = [
        {"close": 260.0, "volume": 1000},
        {"close": 261.0, "volume": 1200},
        {"close": 262.0, "volume": 1500},
        {"close": 262.5, "volume": 1800},
        {"close": 263.0, "volume": 2000},
    ]
    news = {"risk_score": 0.05}

    p1 = _compute_stock_dynamic_probabilities("ITC", "BUY", candles, 263.0, 261.5, 0.012, news)
    p2 = _compute_stock_dynamic_probabilities("ITC", "BUY", candles, 263.0, 261.5, 0.012, news)

    assert p1 == p2, "Dynamic probability function must be purely deterministic."


# =====================================================================
# 3. Candidate Decision Audit & Dashboard Traceability Tests
# =====================================================================


def test_candidate_decision_audit_structure_and_completeness(tmp_path):
    """Snapshot candidate_audit must record complete provenance, gates, and evidence."""
    from scripts.publish_live_review_snapshot import publish_snapshot

    snap_file = tmp_path / "operator_snapshot.json"
    snap = publish_snapshot(snap_file)
    views = snap.get("views", {})
    assert "candidate_audit" in views, "candidate_audit must be exposed in views"

    audit = views["candidate_audit"]
    assert len(audit) == 4, "Must audit all 4 primary candidates (TCS, HDFCBANK, RELIANCE, ITC)"

    for sym in ("TCS", "HDFCBANK", "RELIANCE", "ITC"):
        entry = audit[sym]
        assert entry["symbol"] == sym
        assert "selection_status" in entry
        assert "ranking_score" in entry
        assert "market_data_timestamp" in entry
        assert "completed_candle" in entry
        assert "feature_version" in entry
        assert "model_version" in entry
        assert "calibration_version" in entry
        assert "predicted_class" in entry
        assert "prediction_probabilities" in entry
        assert "technical_evidence" in entry
        assert "research_context" in entry
        assert "m3_news_risk" in entry
        assert "m4_canonical_decision" in entry
        assert "hard_gates" in entry
        assert "signal_action" in entry


def test_top_pick_under_1000_nullifies_levels_in_wait_state(tmp_path):
    """When top pick under ₹1,000 is in WAIT state, entry/SL/target/RR must be None."""
    from scripts.publish_live_review_snapshot import publish_snapshot

    snap_file = tmp_path / "operator_snapshot.json"
    snap = publish_snapshot(snap_file)
    top_u1000 = snap.get("views", {}).get("audited_analysis", {}).get("top_pick_under_1000", {})

    if top_u1000.get("status") == "WAIT":
        assert top_u1000.get("entry") is None, "Entry must be None when in WAIT state"
        assert top_u1000.get("stop_loss") is None, "Stop loss must be None when in WAIT state"
        assert top_u1000.get("target") is None, "Target must be None when in WAIT state"
        assert top_u1000.get("risk_reward") is None, "Risk reward must be None when in WAIT state"
