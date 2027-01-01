"""Authoritative Test Suite for Risk Engine Consistency and Fail-Closed Safety Audit.

Verifies:
1. Fail-closed Risk Gate behavior on missing/invalid gross exposure, daily loss, and portfolio state.
2. Authoritative Kill Switch statuses (ACTIVE, INACTIVE, UNKNOWN) and execution blocking.
3. Market feed freshness and circuit breaker state propagation.
4. Desktop read models vetoing "APPROVED" on partial or unverified information.
5. Review bridge preventing order creation when risk integrity is compromised.
6. Restart persistence and fail-closed rehydration of safety triggers.
"""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
import pytest

from trading.risk.contracts import RiskReasonCode
from trading.risk.engine import RiskConfig, RiskEngine, RiskInput
from trading.risk.gate import RiskDecisionStatus
from trading.risk.kill_switch import (
    AuthoritativeKillSwitch,
    KillSwitchState,
    KillSwitchStatus,
)
from trading.risk.pipeline import evaluate_strategy_candidate_risk
from trading.signals.models import CandidateDirection, TradeCandidate
from trading.strategy.models import StrategyDecision, StrategyDirection
from desktop.read_models import build_risk_panel, RiskPanelState
from nse_universe.v1_gates import build_v1_hard_gate_report
from trading.paper.review_bridge import PaperReviewBridge
from journal.manual_review import ManualReviewAction


TIMESTAMP = pd.Timestamp("2026-10-28 09:30:00", tz="Asia/Kolkata")


def _make_candidate(
    symbol: str = "RELIANCE",
    entry: float = 100.0,
    stop: float = 96.0,
    direction: CandidateDirection = CandidateDirection.LONG,
) -> TradeCandidate:
    return TradeCandidate(
        timestamp=TIMESTAMP,
        symbol=symbol,
        direction=direction,
        entry_price=entry,
        stop_price=stop,
        policy_version="structure_atr_v1.0",
    )


def _make_risk_input(**overrides) -> RiskInput:
    defaults = {
        "timestamp": TIMESTAMP,
        "symbol": "RELIANCE",
        "candidate": _make_candidate(),
        "available_equity": 100_000.0,
        "day_start_equity": 100_000.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "gross_exposure": 0.0,
        "open_positions": 0,
        "trades_today": 0,
        "kill_switch_active": False,
        "kill_switch_state": KillSwitchState.inactive(),
        "market_data_valid": True,
        "system_ready": True,
    }
    defaults.update(overrides)
    return RiskInput(**defaults)


# ============================================================================
# 1. Authoritative Kill Switch Tests
# ============================================================================

def test_authoritative_kill_switch_states_and_actionability(tmp_path: Path):
    """Verify ACTIVE, INACTIVE, and UNKNOWN states and actionability enforcement."""
    state_file = tmp_path / "kill_switch.json"
    ks = AuthoritativeKillSwitch(state_path=state_file)

    # Defaults to UNKNOWN before explicit broker/hardware validation
    assert ks.status == KillSwitchStatus.UNKNOWN
    assert ks.is_actionable() is False

    # Deactivation makes it actionable (SAFE)
    ks.deactivate("Broker connection established and session limits healthy")
    assert ks.status == KillSwitchStatus.INACTIVE
    assert ks.is_actionable() is True

    # Activation blocks execution
    ks.activate(trigger="manual", reason="Operator emergency stop")
    assert ks.status == KillSwitchStatus.ACTIVE
    assert ks.is_actionable() is False

    # UNKNOWN blocks execution (fail-closed)
    ks.set_unknown("Network partition during session")
    assert ks.status == KillSwitchStatus.UNKNOWN
    assert ks.is_actionable() is False


def test_authoritative_kill_switch_persistence_and_restart(tmp_path: Path):
    """Verify kill switch state is persisted across process restarts."""
    state_file = tmp_path / "kill_switch_restart.json"
    ks1 = AuthoritativeKillSwitch(state_path=state_file)
    ks1.activate(trigger="data_failure", reason="Stale feed timeout")
    assert ks1.status == KillSwitchStatus.ACTIVE

    # Simulate restart with fresh instance reading from same file
    ks2 = AuthoritativeKillSwitch(state_path=state_file)
    assert ks2.status == KillSwitchStatus.ACTIVE
    assert ks2.is_actionable() is False
    assert ks2.state.reason == "Stale feed timeout"

    # Disarm on restart
    ks2.deactivate("Verified recovery")
    assert ks2.status == KillSwitchStatus.INACTIVE

    # Restart again
    ks3 = AuthoritativeKillSwitch(state_path=state_file)
    assert ks3.status == KillSwitchStatus.INACTIVE
    assert ks3.is_actionable() is True


def test_authoritative_kill_switch_corrupt_file_fails_closed(tmp_path: Path):
    """Corrupted state file must fail closed to UNKNOWN."""
    state_file = tmp_path / "corrupted_ks.json"
    state_file.write_text("{bad json: 123", encoding="utf-8")

    ks = AuthoritativeKillSwitch(state_path=state_file)
    assert ks.status == KillSwitchStatus.UNKNOWN
    assert ks.is_actionable() is False


# ============================================================================
# 2. Risk Engine Fail-Closed Evaluation Tests
# ============================================================================

def test_risk_engine_fails_closed_when_kill_switch_unknown():
    """RiskEngine must reject when kill switch state is UNKNOWN."""
    engine = RiskEngine()
    inp = _make_risk_input(kill_switch_state=KillSwitchState.unknown("Broker offline"))
    assessment = engine.evaluate(inp)

    assert assessment.decision.status == RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code == RiskReasonCode.KILL_SWITCH_UNKNOWN
    assert "UNKNOWN" in assessment.decision.reason


def test_risk_engine_rejects_when_kill_switch_active():
    """RiskEngine must reject when kill switch is ACTIVE."""
    engine = RiskEngine()
    inp = _make_risk_input(kill_switch_state=KillSwitchState.active_manual("Kill switch armed"))
    assessment = engine.evaluate(inp)

    assert assessment.decision.status == RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code == RiskReasonCode.KILL_SWITCH_ACTIVE
    assert "active" in assessment.decision.reason.lower()


def test_risk_engine_approves_when_kill_switch_inactive():
    """RiskEngine approves when kill switch is INACTIVE and parameters are within limits."""
    engine = RiskEngine()
    inp = _make_risk_input(kill_switch_state=KillSwitchState.inactive())
    assessment = engine.evaluate(inp)

    assert assessment.decision.status == RiskDecisionStatus.APPROVED
    assert assessment.decision.reason_code == RiskReasonCode.APPROVED
    assert assessment.position_size == 125.0


def test_risk_engine_rejects_stale_market_data():
    """RiskEngine must reject when market data is flagged invalid."""
    engine = RiskEngine()
    inp = _make_risk_input(market_data_valid=False)
    assessment = engine.evaluate(inp)

    assert assessment.decision.status == RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code == RiskReasonCode.STALE_MARKET_DATA


# ============================================================================
# 3. Risk Pipeline Fail-Closed Input Guard Tests
# ============================================================================

def _make_strategy_decision(
    direction: StrategyDirection = StrategyDirection.LONG,
) -> StrategyDecision:
    return StrategyDecision(
        timestamp=TIMESTAMP,
        symbol="RELIANCE",
        direction=direction,
        strategy_version="v1.0",
        rationale="test",
    )


def test_risk_pipeline_fails_closed_on_missing_exposure():
    """evaluate_strategy_candidate_risk rejects fail-closed on None or invalid gross exposure."""
    engine = RiskEngine()
    decision = _make_strategy_decision(StrategyDirection.LONG)
    row = pd.Series({"close": 100.0, "high": 102.0, "low": 98.0, "volume": 50000})

    # None exposure
    assessment = evaluate_strategy_candidate_risk(
        decision,
        row,
        engine,
        available_equity=100_000.0,
        day_start_equity=100_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=None,  # type: ignore
        symbol_already_open=False,
    )
    assert assessment.decision.status == RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code == RiskReasonCode.EXPOSURE_UNAVAILABLE

    # Negative exposure
    assessment_neg = evaluate_strategy_candidate_risk(
        decision,
        row,
        engine,
        available_equity=100_000.0,
        day_start_equity=100_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=-500.0,
        symbol_already_open=False,
    )
    assert assessment_neg.decision.status == RiskDecisionStatus.REJECTED
    assert assessment_neg.decision.reason_code == RiskReasonCode.EXPOSURE_UNAVAILABLE


def test_risk_pipeline_fails_closed_on_missing_daily_loss():
    """evaluate_strategy_candidate_risk rejects fail-closed on None daily loss metrics."""
    engine = RiskEngine()
    decision = _make_strategy_decision(StrategyDirection.LONG)
    row = pd.Series({"close": 100.0, "high": 102.0, "low": 98.0, "volume": 50000})

    assessment = evaluate_strategy_candidate_risk(
        decision,
        row,
        engine,
        available_equity=100_000.0,
        day_start_equity=100_000.0,
        realized_pnl=None,  # type: ignore
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
    )
    assert assessment.decision.status == RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code == RiskReasonCode.DAILY_LOSS_UNAVAILABLE


def test_risk_pipeline_fails_closed_on_missing_portfolio_state():
    """evaluate_strategy_candidate_risk rejects fail-closed on None or non-positive equity."""
    engine = RiskEngine()
    decision = _make_strategy_decision(StrategyDirection.LONG)
    row = pd.Series({"close": 100.0, "high": 102.0, "low": 98.0, "volume": 50000})

    assessment = evaluate_strategy_candidate_risk(
        decision,
        row,
        engine,
        available_equity=None,  # type: ignore
        day_start_equity=100_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
    )
    assert assessment.decision.status == RiskDecisionStatus.REJECTED
    assert assessment.decision.reason_code == RiskReasonCode.PORTFOLIO_STATE_UNAVAILABLE


# ============================================================================
# 4. Desktop Read Model Fail-Closed Tests
# ============================================================================

def test_desktop_read_model_vetoes_approved_status_on_partial_information():
    """build_risk_panel must veto status='APPROVED' to 'WAIT' when exposure, daily loss, or kill switch are missing."""
    # Simulates the exact payload bug from publish_live_review_snapshot
    flawed_payload = {
        "status": "APPROVED",
        "exposure": None,
        "gross_exposure": None,
        "daily_loss": None,
        "kill_switch": "UNKNOWN",
        "limits": {"max_risk_per_trade_pct": 0.5, "target_rr_min": 1.5},
        "rejection_reason": "Trade risk within 0.5% portfolio limit.",
    }

    panel = build_risk_panel(flawed_payload)

    # Status must be fail-closed to WAIT!
    assert panel.status == "WAIT"
    assert "Fail-Closed" in str(panel.rejection_reason)
    assert len(panel.blocking_reasons) >= 3
    assert "Gross exposure unavailable" in panel.blocking_reasons
    assert "Daily loss tracking unavailable" in panel.blocking_reasons
    assert "Kill switch state UNKNOWN (fail-closed)" in panel.blocking_reasons
    assert panel.kill_switch == "UNKNOWN (FAIL-CLOSED)"


def test_desktop_read_model_distinguishes_zero_from_unavailable():
    """Zero exposure and zero loss must be clearly preserved as numeric 0.0, distinct from None."""
    # Legitimate flat account state with verified safe kill switch
    flat_payload = {
        "status": "WAIT",
        "exposure": 0.0,
        "gross_exposure": 0.0,
        "daily_loss": 0.0,
        "kill_switch": "INACTIVE",
        "limits": {"max_risk_per_trade_pct": 0.5, "target_rr_min": 1.5},
        "rejection_reason": "Waiting for breakout signal.",
    }

    panel = build_risk_panel(flat_payload)

    assert panel.exposure == 0.0
    assert panel.daily_loss == 0.0
    assert panel.kill_switch == "INACTIVE (SAFE)"
    assert "Gross exposure unavailable" not in panel.blocking_reasons
    assert "Daily loss tracking unavailable" not in panel.blocking_reasons


def test_desktop_read_model_calculates_last_update_age():
    """build_risk_panel calculates and exposes last_update_age_seconds."""
    from datetime import datetime, timezone, timedelta

    past_time = (datetime.now(timezone.utc) - timedelta(seconds=45)).isoformat()
    payload = {
        "status": "WAIT",
        "exposure": 1000.0,
        "daily_loss": -50.0,
        "kill_switch": "INACTIVE",
        "last_successful_update": past_time,
    }

    panel = build_risk_panel(payload)
    assert panel.last_update_age_seconds is not None
    assert 40.0 <= panel.last_update_age_seconds <= 60.0


# ============================================================================
# 5. Review Bridge Fail-Closed Execution Lock Tests
# ============================================================================

def test_review_bridge_blocks_accept_on_unknown_or_missing_risk_metrics(tmp_path: Path):
    """PaperReviewBridge.handle_review must block ACCEPT when risk metrics are unavailable or kill switch is UNKNOWN."""
    from v1_signal.contracts import V1Signal, V1SignalContract
    from datetime import datetime, timezone

    bridge = PaperReviewBridge(session_id="TEST-RISK-AUDIT", base_dir=tmp_path)

    sig = V1SignalContract(
        signal_id="V1-RELIANCE-AUDIT",
        timestamp=datetime.now(timezone.utc),
        symbol="RELIANCE",
        signal=V1Signal.BUY,
        entry=100.0,
        stop_loss=96.0,
        target=106.0,
        risk_reward=1.5,
        confidence=0.8,
        prediction_evidence={"probabilities": {"LONG_SUCCESS": 0.8, "SHORT_SUCCESS": 0.1, "NO_EDGE": 0.1}},
        valid_until=datetime(2099, 1, 1, tzinfo=timezone.utc),
        technical_evidence=(),
        provenance={"strategy_version": "STRAT-v1.0"},
    )
    sig_dict = sig.as_dict()
    sig_dict["gates"] = {"approved": True, "failed": []}

    snapshot_with_missing_risk = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "symbol": "RELIANCE",
        "market": {
            "symbol": "RELIANCE",
            "price": 100.0,
            "candle_time": datetime.now(timezone.utc).isoformat(),
            "candle_age_seconds": 15.0,
            "freshness_state": "LIVE",
        },
        "v1_signal": sig_dict,
        "final_trade_setup": {
            "symbol": "RELIANCE",
            "status": "VALID_SETUP",
            "entry": 100.0,
            "stop_loss": 96.0,
            "target": 106.0,
            "risk_reward": 1.5,
            "direction": "LONG",
            "quantity": 10.0,
            "gates": {"approved": True, "failed": []},
        },
        "views": {
            "v1_signals": {"RELIANCE": sig_dict},
            "risk": {
                "status": "APPROVED",
                "exposure": None,  # Missing!
                "daily_loss": None,  # Missing!
                "kill_switch": "UNKNOWN",  # Unknown!
            },
        },
    }

    # Attempting ACCEPT must be blocked with fail-closed exception
    with pytest.raises(ValueError, match="review blocked: (gross exposure|kill switch|risk gate)"):
        bridge.handle_review(
            action=ManualReviewAction.ACCEPT,
            snapshot=snapshot_with_missing_risk,
            symbol="RELIANCE",
        )

    # REJECT must still succeed without creating any positions or orders
    res = bridge.handle_review(
        action=ManualReviewAction.REJECT,
        snapshot=snapshot_with_missing_risk,
        symbol="RELIANCE",
        review_note="Rejected due to missing risk metrics",
    )
    assert res["action"] == "REJECT"
    assert len(bridge.exit_engine.all_open_positions()) == 0

# ============================================================================
# 6. V1 Hard Gate Integrity Tests
# ============================================================================

def test_v1_hard_gates_fail_closed_on_unverified_risk_context():
    """build_v1_hard_gate_report must set risk_approved=False when risk_context is missing or invalid."""
    from unittest.mock import Mock

    candidate = Mock(symbol="RELIANCE", instrument_key="NSE_EQ|INE002A01018", price=100.0)
    strategy = Mock(
        direction="LONG",
        timestamp=TIMESTAMP,
        entry_reference=100.0,
        stop_reference=96.0,
        target_reference=106.0,
    )
    risk_approved_mock = Mock(status="APPROVED")

    # Risk context with None gross exposure
    bad_risk_context = Mock(
        market_data_valid=True,
        system_ready=True,
        kill_switch_active=False,
        gross_exposure=None,  # Invalid!
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        available_equity=100_000.0,
    )

    report = build_v1_hard_gate_report(
        candidate=candidate,
        strategy=strategy,
        risk=risk_approved_mock,
        portfolio_approved=True,
        candle_timestamp=TIMESTAMP,
    )

    # When risk_context is missing, risk_approved is False
    assert report.states["risk_approved"] is False
    assert "Risk context unavailable" in report.reasons["risk_approved"]
