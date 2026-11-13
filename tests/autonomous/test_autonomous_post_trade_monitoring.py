"""Test suite for Autonomous Post-Trade Intelligence and Position Monitoring."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from trading.autonomous.models import MonitoringStatus
from trading.autonomous.monitoring import AutonomousPositionMonitor
from trading.paper.review_bridge import PaperPosition, StrategyDirection


def _make_long_position(
    symbol: str = "ITC",
    entry: float = 268.50,
    stop: float = 266.80,
    target: float = 271.00,
    qty: float = 100.0,
) -> PaperPosition:
    now = datetime(2026, 11, 2, 9, 30, 0, tzinfo=timezone.utc)
    return PaperPosition(
        trade_id=f"PT-{symbol}-001",
        symbol=symbol,
        direction=StrategyDirection.LONG,
        entry_time=now,
        fill_price=entry,
        requested_price=entry,
        quantity=qty,
        stop_price=stop,
        target_price=target,
        regime="TRENDING",
    )


def test_monitoring_normal_progression_hold():
    """Position within normal bounds emits HOLD with target progress."""
    monitor = AutonomousPositionMonitor()
    pos = _make_long_position("ITC", entry=268.50, stop=266.80, target=271.00)

    # Price moves favorably towards target (₹269.75)
    asm = monitor.evaluate_position(
        pos,
        current_price=269.75,
        market_regime="TRENDING",
        news_status="CLEAR",
    )

    assert asm.status == MonitoringStatus.HOLD
    assert asm.recommended_action == "HOLD"
    assert asm.unrealized_pnl == 125.00  # (269.75 - 268.50) * 100
    assert asm.target_progress_pct == 50.0  # (1.25 / 2.50) * 100
    assert asm.stop_distance == 2.95  # 269.75 - 266.80


def test_monitoring_target_reached_exit():
    """Reaching target level triggers EXIT recommendation."""
    monitor = AutonomousPositionMonitor()
    pos = _make_long_position("ITC", entry=268.50, stop=266.80, target=271.00)

    asm = monitor.evaluate_position(pos, current_price=271.10)

    assert asm.status == MonitoringStatus.EXIT
    assert asm.recommended_action == "TRIGGER_TARGET_PROFIT_EXIT"
    assert any("reached target" in r for r in asm.reasons)


def test_monitoring_stop_loss_breach_exit():
    """Breaching stop price triggers EXIT recommendation."""
    monitor = AutonomousPositionMonitor()
    pos = _make_long_position("ITC", entry=268.50, stop=266.80, target=271.00)

    asm = monitor.evaluate_position(pos, current_price=266.50)

    assert asm.status == MonitoringStatus.EXIT
    assert asm.recommended_action == "TRIGGER_STOP_LOSS_EXIT"
    assert asm.unrealized_pnl < 0
    assert any("breached stop-loss" in r for r in asm.reasons)


def test_monitoring_news_risk_warning():
    """Adverse news escalation emits RISK_WARNING."""
    monitor = AutonomousPositionMonitor()
    pos = _make_long_position("RELIANCE", entry=2500.0, stop=2480.0, target=2540.0)

    asm = monitor.evaluate_position(
        pos,
        current_price=2505.0,
        news_status="COMMODITY_PRICE_SHOCK_WARN",
    )

    assert asm.status == MonitoringStatus.RISK_WARNING
    assert "Active news risk warning" in asm.reasons[0]


def test_monitoring_regime_transition():
    """Shift from TRENDING to HIGH_VOLATILITY triggers surveillance warning."""
    monitor = AutonomousPositionMonitor()
    pos = _make_long_position("TCS", entry=3800.0, stop=3770.0, target=3860.0)

    asm = monitor.evaluate_position(
        pos,
        current_price=3810.0,
        market_regime="HIGH_VOLATILITY",
    )

    assert asm.status == MonitoringStatus.RISK_WARNING
    assert any("Regime transitioned" in r for r in asm.reasons)


def test_monitoring_market_close_session_cutoff():
    """Closed session triggers square-off exit recommendation."""
    monitor = AutonomousPositionMonitor()
    pos = _make_long_position("INFY", entry=1800.0, stop=1780.0, target=1840.0)

    asm = monitor.evaluate_position(
        pos,
        current_price=1810.0,
        market_session="POST_MARKET_CLOSED",
    )

    assert asm.status == MonitoringStatus.EXIT
    assert asm.recommended_action == "SQUARE_OFF_SESSION_CLOSE"
