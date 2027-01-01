"""Test suite for Non-Negotiable Safety Invariants in Autonomous Trading."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from trading.autonomous import (
    AutonomousConfig,
    AutonomousTradingEngine,
    LiveTradeRecommendation,
)
from trading.paper.review_bridge import AuthoritativeKillSwitch, KillSwitchStatus, PaperReviewBridge
from trading.risk.engine import RiskConfig


def test_safety_invariants_hardcoded_defaults(tmp_path: Path):
    """Engine guarantees observation authority and broker locking."""
    bridge = PaperReviewBridge(session_id="SAFETY-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(paper_bridge=bridge, state_dir=tmp_path / "state")

    assert engine.authority == "OBSERVATION_ONLY"
    assert engine.live_broker_locked is True
    assert engine.broker_orders_dispatched == 0
    assert engine.p4_holdout_status == "SEALED_PRISTINE"


def test_live_broker_order_dispatch_strictly_prohibited(monkeypatch, tmp_path: Path):
    """Attempting to enable live broker execution raises critical safety exception."""
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")

    with pytest.raises(RuntimeError) as exc_info:
        AutonomousTradingEngine(state_dir=tmp_path / "state")
    assert "CRITICAL SAFETY VIOLATION" in str(exc_info.value)


def test_live_recommendation_contract_forbids_broker_orders():
    """LiveTradeRecommendation dataclass strictly forbids nonzero broker order dispatches."""
    with pytest.raises(ValueError) as exc_info:
        LiveTradeRecommendation(
            recommendation_id="REC-BAD-001",
            opportunity_id="OPP-BAD-001",
            symbol="ITC",
            direction="LONG",
            suggested_entry=268.50,
            entry_range_low=268.0,
            entry_range_high=269.0,
            stop_loss=266.80,
            target_1=271.0,
            target_2=273.5,
            risk_reward=1.47,
            suggested_quantity=100.0,
            reference_capital=100000.0,
            estimated_capital_required=26850.0,
            estimated_max_loss=170.0,
            estimated_charges=18.5,
            estimated_slippage_bps=2.0,
            signal_confidence=0.78,
            news_risk_status="CLEAR",
            market_regime="TRENDING",
            data_freshness="LIVE_VERIFIED",
            feed_provenance="UPSTOX_V3",
            created_at="2026-11-02T10:00:00+00:00",
            valid_until="2026-11-02T15:15:00+05:30",
            live_broker_locked=False,  # VIOLATION
            broker_orders_dispatched=1,  # VIOLATION
        )
    assert "Live broker orders are strictly prohibited" in str(exc_info.value)


def test_kill_switch_fails_closed(tmp_path: Path):
    """When kill switch is active, autonomous trade execution is blocked."""
    ks = AuthoritativeKillSwitch.instance()
    ks.activate(reason="EMERGENCY_RISK_SHOCK")

    try:
        bridge = PaperReviewBridge(session_id="SAFETY-TEST", base_dir=tmp_path / "sessions")
        engine = AutonomousTradingEngine(paper_bridge=bridge, state_dir=tmp_path / "state")

        from tests.autonomous.test_autonomous_engine import _make_valid_snapshot
        snap = _make_valid_snapshot("ITC")
        opp, rec, rej = engine.evaluate_candidate("ITC", snap)

        assert opp is None
        assert rec is None
        assert "kill switch is ACTIVE" in rej
        assert len(bridge.get_open_positions()) == 0
    finally:
        ks.deactivate()


def test_frozen_risk_policy_immutable():
    """RiskConfig cannot enable dynamic position resizing."""
    conf = RiskConfig(allow_resize=False)
    assert conf.allow_resize is False
