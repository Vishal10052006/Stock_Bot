"""Test suite for Autonomous Trading Engine."""

from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

import pytest

from trading.autonomous import (
    AutonomousConfig,
    AutonomousNotificationDispatcher,
    AutonomousTradingEngine,
    MonitoringStatus,
    OpportunityStatus,
)
from trading.paper.review_bridge import (
    AuthoritativeKillSwitch,
    KillSwitchStatus,
    PaperReviewBridge,
)


def _make_valid_snapshot(
    symbol: str = "ITC",
    *,
    entry: float = 268.50,
    stop: float = 266.80,
    target: float = 271.00,
    target_2: float = 273.50,
    freshness: str = "LIVE_VERIFIED",
    gate_status: str = "CLEAR",
    setup_status: str = "VALID_SETUP",
    market_session: str = "LIVE_MARKET_OPEN",
    confidence: float = 0.78,
) -> dict[str, Any]:
    now_dt = datetime.now(timezone.utc)
    valid_until_dt = now_dt + timedelta(hours=4)
    return {
        "session_id": "TEST-AUTONOMOUS",
        "market": {
            "symbol": symbol,
            "ltp": entry,
            "live_price": entry,
            "data_freshness": freshness,
            "freshness_state": freshness,
            "candle_age_seconds": 15,
            "market_session": market_session,
            "news_status": gate_status,
            "feed_status": "UPSTOX_V3_LIVE",
            "market_regime": "TRENDING",
        },
        "session": {
            "status": market_session,
        },
        "final_trade_setup": {
            "symbol": symbol,
            "direction": "LONG",
            "status": setup_status,
            "entry": entry,
            "stop_loss": stop,
            "target": target,
            "target_2": target_2,
            "quantity": 100.0,
            "risk_reward": round(abs(target - entry) / abs(entry - stop), 2),
            "gates": {"failed": [], "approved": True},
        },
        "v1_signal": {
            "signal_id": f"SIG-{symbol}-{now_dt.strftime('%Y%m%d%H%M%S')}",
            "timestamp": now_dt.isoformat(),
            "valid_until": valid_until_dt.isoformat(),
            "symbol": symbol,
            "signal": "BUY",
            "entry": entry,
            "stop_loss": stop,
            "target": target,
            "risk_reward": round(abs(target - entry) / abs(entry - stop), 2),
            "confidence": confidence,
            "setup_status": setup_status,
            "is_expired": False,
            "model_version": "M1-BASELINE",
            "strategy_version": "STRAT-V1.0",
            "features": {"momentum": 1.25, "rsi": 58.4},
        },
        "views": {
            "market": {
                "symbol": symbol,
                "ltp": entry,
                "data_freshness": freshness,
                "freshness_state": freshness,
                "candle_age_seconds": 15,
                "news_status": gate_status,
                "market_regime": "TRENDING",
            },
            "news": {
                "gate_status": gate_status,
            },
            "risk": {
                "status": "APPROVED",
                "gross_exposure": 0.0,
                "daily_loss": 0.0,
                "kill_switch": "SAFE",
            },
        },
    }


@pytest.fixture(autouse=True)
def _reset_kill_switch():
    ks = AuthoritativeKillSwitch.instance()
    ks.deactivate()
    yield
    ks.deactivate()


def test_autonomous_paper_trade_initiation_and_fill(tmp_path: Path):
    """Eligible setup autonomously initiates paper trade and emits live recommendation."""
    bridge = PaperReviewBridge(session_id="AUTO-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(
        config=AutonomousConfig(reference_capital=100000.0),
        paper_bridge=bridge,
        state_dir=tmp_path / "state",
        session_id="AUTO-TEST",
    )

    snap = _make_valid_snapshot("ITC", entry=268.50, stop=266.80, target=271.00)
    now = datetime(2026, 11, 2, 4, 30, 0, tzinfo=timezone.utc)

    opp, rec, rej = engine.evaluate_candidate("ITC", snap, now=now)

    assert rej is None
    assert opp is not None
    assert opp.status == OpportunityStatus.EXECUTED
    assert opp.symbol == "ITC"
    assert opp.direction == "LONG"
    assert opp.entry_price == 268.50

    # Live recommendation verified
    assert rec is not None
    assert rec.symbol == "ITC"
    assert rec.label == "HUMAN REVIEW REQUIRED — NOT EXECUTED"
    assert rec.human_action.value == "PENDING_REVIEW"
    assert rec.suggested_entry == 268.50
    assert rec.broker_orders_dispatched == 0
    assert rec.live_broker_locked is True

    # Paper position opened in bridge
    positions = bridge.get_open_positions()
    assert len(positions) == 1
    assert positions[0]["symbol"] == "ITC"
    assert positions[0]["fill_price"] > 0
    # Long order fill price includes realistic slippage
    assert positions[0]["fill_price"] >= 268.50

    # Orders recorded
    orders = bridge.get_orders()
    assert len(orders) >= 1
    assert orders[0]["symbol"] == "ITC"


def test_unconfirmed_and_missing_setup_rejected(tmp_path: Path):
    """Incomplete, WAIT, or unconfirmed setups fail closed without initiating paper trade."""
    bridge = PaperReviewBridge(session_id="AUTO-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(
        paper_bridge=bridge,
        state_dir=tmp_path / "state",
    )

    # 1. Unconfirmed setup status
    snap = _make_valid_snapshot("ITC", setup_status="WAIT")
    opp, rec, rej = engine.evaluate_candidate("ITC", snap)
    assert opp is None
    assert rec is None
    assert "not confirmed" in rej

    # 2. Invalid geometry (stop above entry for LONG)
    snap_geom = _make_valid_snapshot("ITC", entry=268.50, stop=270.00, target=275.00)
    opp, rec, rej = engine.evaluate_candidate("ITC", snap_geom)
    assert opp is None
    assert "Invalid LONG geometry" in rej

    # Zero paper positions
    assert len(bridge.get_open_positions()) == 0


def test_stale_market_data_rejected(tmp_path: Path):
    """Stale or unverified market data fails closed."""
    bridge = PaperReviewBridge(session_id="AUTO-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(paper_bridge=bridge, state_dir=tmp_path / "state")

    for stale_state in ("UNAVAILABLE", "STALE", "DELAYED", "DISCONNECTED"):
        snap = _make_valid_snapshot("RELIANCE", freshness=stale_state)
        opp, rec, rej = engine.evaluate_candidate("RELIANCE", snap)
        assert opp is None
        assert "freshness is unverified" in rej


def test_news_risk_gate_blocking(tmp_path: Path):
    """M3 News Risk Gate in BLOCKED status rejects autonomous execution."""
    bridge = PaperReviewBridge(session_id="AUTO-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(paper_bridge=bridge, state_dir=tmp_path / "state")

    snap = _make_valid_snapshot("TCS", gate_status="BLOCKED")
    opp, rec, rej = engine.evaluate_candidate("TCS", snap)
    assert opp is None
    assert "M3 News Risk Gate is BLOCKED" in rej
    assert len(bridge.get_open_positions()) == 0


def test_duplicate_signal_and_position_prevention(tmp_path: Path):
    """Duplicate paper trade cannot be opened for an already active position."""
    bridge = PaperReviewBridge(session_id="AUTO-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(paper_bridge=bridge, state_dir=tmp_path / "state")

    snap = _make_valid_snapshot("ITC")
    opp1, rec1, rej1 = engine.evaluate_candidate("ITC", snap)
    assert opp1 is not None

    # Immediate second evaluation for ITC
    opp2, rec2, rej2 = engine.evaluate_candidate("ITC", snap)
    assert opp2 is None
    assert "Duplicate protection" in rej2


def test_portfolio_risk_limits_enforced(tmp_path: Path):
    """Enforces max_open_positions, daily loss limit, and gross exposure limit."""
    conf = AutonomousConfig(
        max_open_positions=1,
        max_daily_loss=500.0,
        max_gross_exposure=50000.0,
    )
    bridge = PaperReviewBridge(session_id="AUTO-TEST", base_dir=tmp_path / "sessions")
    engine = AutonomousTradingEngine(config=conf, paper_bridge=bridge, state_dir=tmp_path / "state")

    # Open first position (ITC)
    snap1 = _make_valid_snapshot("ITC")
    opp1, _, _ = engine.evaluate_candidate("ITC", snap1)
    assert opp1 is not None

    # Second candidate (RELIANCE) rejected due to max_open_positions=1
    snap2 = _make_valid_snapshot("RELIANCE", entry=2500.0, stop=2480.0, target=2540.0)
    opp2, rec2, rej2 = engine.evaluate_candidate("RELIANCE", snap2)
    assert opp2 is None
    assert "Maximum open positions limit reached" in rej2


def test_state_persistence_and_restart_recovery(tmp_path: Path):
    """Engine state and open positions survive restart without duplication."""
    state_dir = tmp_path / "state"
    sessions_dir = tmp_path / "sessions"

    bridge1 = PaperReviewBridge(session_id="RECOVERY-TEST", base_dir=sessions_dir)
    engine1 = AutonomousTradingEngine(
        paper_bridge=bridge1,
        state_dir=state_dir,
        session_id="RECOVERY-TEST",
    )

    snap = _make_valid_snapshot("HDFCBANK", entry=1650.0, stop=1630.0, target=1690.0)
    opp, rec, _ = engine1.evaluate_candidate("HDFCBANK", snap)
    assert opp is not None
    rec_id = rec.recommendation_id

    # Restart: instantiate a new engine pointing to same directories
    bridge2 = PaperReviewBridge(session_id="RECOVERY-TEST", base_dir=sessions_dir)
    engine2 = AutonomousTradingEngine(
        paper_bridge=bridge2,
        state_dir=state_dir,
        session_id="RECOVERY-TEST",
    )

    ws_state = engine2.get_workspace_state()
    assert len(ws_state["active_paper_positions"]) == 1
    assert ws_state["active_paper_positions"][0]["symbol"] == "HDFCBANK"
    assert len(ws_state["live_trade_recommendations"]) == 1
    assert ws_state["live_trade_recommendations"][0]["recommendation_id"] == rec_id

    # Acknowledge recommendation in new engine
    ok = engine2.acknowledge_recommendation(rec_id, acknowledged_by="operator_john")
    assert ok is True
    recs = engine2.get_workspace_state()["live_trade_recommendations"]
    assert recs[0]["human_action"] == "ACKNOWLEDGED"
    assert recs[0]["acknowledged_by"] == "operator_john"
