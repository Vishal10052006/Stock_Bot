"""Test suite for Autonomous Notification Integration and Delivery Verification."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import pytest

from jarvis.tasks.notifications import (
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
)
from trading.autonomous.models import (
    LiveTradeRecommendation,
    MonitoringStatus,
    OpportunitySetup,
    OpportunityStatus,
    PositionMonitoringAssessment,
)
from trading.autonomous.notifications import (
    AutonomousNotificationDispatcher,
    NotificationDeliveryError,
)


def _setup_store(tmp_path: Path) -> PersistentNotificationStore:
    db_path = tmp_path / "test_notifications.db"
    return PersistentNotificationStore(db_path)


def test_notify_paper_trade_initiated_formatting_and_delivery(tmp_path: Path):
    """Notification body matches specified format and is durably persisted."""
    store = _setup_store(tmp_path)
    dispatcher = AutonomousNotificationDispatcher(store=store)

    setup = OpportunitySetup(
        opportunity_id="OPP-ITC-999",
        symbol="ITC",
        exchange="NSE",
        direction="LONG",
        entry_price=268.50,
        stop_loss=266.80,
        target_1=271.00,
        target_2=273.50,
        risk_reward=1.47,
        quantity=100.0,
        max_capital_exposure=26850.0,
        max_permissible_loss=170.0,
        model_version="M1-BASELINE",
        strategy_version="STRAT-V1.0",
        signal_confidence=0.78,
        status=OpportunityStatus.EXECUTED,
        created_at="2026-11-02T10:00:00+00:00",
    )
    pos_data = {
        "trade_id": "PT-ITC-001",
        "fill_price": 268.50,
        "stop_loss": 266.80,
        "target": 271.00,
        "quantity": 100.0,
        "regime": "TRENDING",
    }
    now = datetime(2026, 11, 2, 10, 0, 0, tzinfo=timezone.utc)

    notif = dispatcher.notify_paper_trade_initiated(setup, pos_data, now=now)

    assert notif is not None
    assert "PAPER TRADE INITIATED" in notif.message
    assert "Symbol: ITC" in notif.message
    assert "Paper Entry: ₹268.50" in notif.message
    assert "Stop Loss: ₹266.80" in notif.message
    assert "Target 1: ₹271.00" in notif.message
    assert "Target 2: ₹273.50" in notif.message
    assert "Quantity: 100" in notif.message
    assert "Maximum Risk: ₹170.00" in notif.message
    assert "Risk/Reward: 1:1.47" in notif.message
    assert "Signal Confidence: 78%" in notif.message
    assert "Status: PAPER POSITION OPEN" in notif.message

    # Verify persisted in store
    retrieved = store.get_notifications(limit=10)
    assert len(retrieved) == 1
    assert retrieved[0].notification_id == notif.notification_id


def test_notify_live_trade_recommendation_formatting(tmp_path: Path):
    """Live trade recommendation notification matches specification with safety disclaimer."""
    store = _setup_store(tmp_path)
    dispatcher = AutonomousNotificationDispatcher(store=store)

    rec = LiveTradeRecommendation(
        recommendation_id="REC-ITC-001",
        opportunity_id="OPP-ITC-001",
        symbol="ITC",
        direction="LONG",
        suggested_entry=268.50,
        entry_range_low=268.20,
        entry_range_high=268.80,
        stop_loss=266.80,
        target_1=271.00,
        target_2=273.50,
        risk_reward=1.47,
        suggested_quantity=100.0,
        reference_capital=100000.0,
        estimated_capital_required=26850.0,
        estimated_max_loss=170.0,
        estimated_charges=18.50,
        estimated_slippage_bps=2.0,
        signal_confidence=0.78,
        news_risk_status="CLEAR",
        market_regime="TRENDING",
        data_freshness="LIVE_VERIFIED",
        feed_provenance="UPSTOX_V3",
        created_at="2026-11-02T10:00:00+00:00",
        valid_until="2026-11-02T15:15:00+05:30",
    )
    now = datetime(2026, 11, 2, 10, 0, 0, tzinfo=timezone.utc)

    notif = dispatcher.notify_live_recommendation(rec, now=now)

    assert "LIVE TRADE SUGGESTION — HUMAN REVIEW REQUIRED" in notif.message
    assert "Symbol: ITC" in notif.message
    assert "Suggested Entry: ₹268.50" in notif.message
    assert "Stop Loss: ₹266.80" in notif.message
    assert "Targets: ₹271.00 / ₹273.50" in notif.message
    assert "Estimated Capital: ₹26850.00" in notif.message
    assert "Estimated Maximum Risk: ₹170.00" in notif.message
    assert "No real-money order has been placed." in notif.message


def test_notification_deduplication_prevents_duplicate_dispatches(tmp_path: Path):
    """Subsequent identical notifications are suppressed via stable fingerprints."""
    store = _setup_store(tmp_path)
    dispatcher = AutonomousNotificationDispatcher(store=store)

    setup = OpportunitySetup(
        opportunity_id="OPP-DEDUP",
        symbol="TCS",
        exchange="NSE",
        direction="LONG",
        entry_price=3850.0,
        stop_loss=3820.0,
        target_1=3900.0,
        target_2=3950.0,
        risk_reward=1.67,
        quantity=20.0,
        max_capital_exposure=77000.0,
        max_permissible_loss=600.0,
        model_version="M1-BASELINE",
        strategy_version="STRAT-V1.0",
        signal_confidence=0.82,
        status=OpportunityStatus.EXECUTED,
        created_at="2026-11-02T10:00:00+00:00",
    )
    pos_data = {"trade_id": "PT-TCS-001", "fill_price": 3850.0, "quantity": 20.0}
    now = datetime(2026, 11, 2, 10, 0, 0, tzinfo=timezone.utc)

    notif1 = dispatcher.notify_paper_trade_initiated(setup, pos_data, now=now)
    notif2 = dispatcher.notify_paper_trade_initiated(setup, pos_data, now=now)

    # Identical content yields identical fingerprint
    assert notif1.fingerprint == notif2.fingerprint
    # Store only contains one durable notification
    all_notifs = store.get_notifications(limit=10)
    assert len(all_notifs) == 1


def test_notify_paper_trade_closed_and_reconciliation(tmp_path: Path):
    """Paper trade closure persists reconciled net P&L and statutory costs."""
    store = _setup_store(tmp_path)
    dispatcher = AutonomousNotificationDispatcher(store=store)

    now = datetime(2026, 11, 2, 11, 30, 0, tzinfo=timezone.utc)
    notif = dispatcher.notify_paper_trade_closed(
        trade_id="PT-ITC-001",
        symbol="ITC",
        exit_price=271.00,
        net_pnl=231.50,
        fees=18.50,
        holding_minutes=45.0,
        reason="TARGET",
        now=now,
    )

    assert "PAPER TRADE CLOSED — FINAL RECONCILIATION" in notif.message
    assert "Net P&L: ₹231.50 (PROFIT)" in notif.message
    assert "Statutory Costs & Fees: ₹18.50" in notif.message
    assert "Duration: 45.0 mins" in notif.message
