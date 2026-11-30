"""Tests for TelegramBotSink and ACCEPT TRADE activation notifier."""

from __future__ import annotations

from datetime import datetime, timezone
import json

from desktop.accept_trade_notifier import AcceptTradeNotifier, is_accept_active
from jarvis.tasks.notifications import (
    MemoryNotificationSink,
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
    TelegramBotSink,
)


def test_telegram_sink_delivers_decision_alert_and_filters_internal_tasks() -> None:
    calls: list[tuple[str, dict, float]] = []

    def fake_transport(url: str, payload: bytes, timeout: float) -> int:
        calls.append((url, json.loads(payload.decode("utf-8")), timeout))
        return 200

    sink = TelegramBotSink(
        bot_token="123456:ABC-DEF",
        chat_id="987654321",
        transport=fake_transport,
    )

    internal_notif = Notification(
        notification_id="n_task_1",
        notification_type=NotificationType.TASK_COMPLETED,
        severity=NotificationSeverity.INFO,
        title="Task done",
        message="Background task finished",
        timestamp=datetime.now(timezone.utc),
    )
    assert sink.deliver(internal_notif) is False
    assert calls == []

    decision_notif = Notification(
        notification_id="n_dec_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: HDFCBANK",
        message="Direction: LONG\nEntry: ₹868.26",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )
    assert sink.deliver(decision_notif) is True
    assert len(calls) == 1

    url, body, _timeout = calls[0]
    assert url == "https://api.telegram.org/bot123456:ABC-DEF/sendMessage"
    assert body["chat_id"] == "987654321"
    assert body["parse_mode"] == "HTML"
    assert "<b>ACCEPT TRADE ACTIVE: HDFCBANK</b>" in body["text"]
    assert "Entry: ₹868.26" in body["text"]


def test_telegram_sink_from_env(monkeypatch) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.delenv("STOCK_BOT_TELEGRAM_ENABLED", raising=False)
    assert TelegramBotSink.from_env() is None

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "987654321")
    assert TelegramBotSink.from_env() is not None

    monkeypatch.setenv("STOCK_BOT_TELEGRAM_ENABLED", "false")
    assert TelegramBotSink.from_env() is None


def test_is_accept_active_matches_ui_rules() -> None:
    assert is_accept_active(
        {
            "direction": "LONG",
            "setup_status": "CONFIRMED SETUP",
            "entry": 870.55,
            "stop_loss": 866.02,
        }
    )
    assert not is_accept_active(
        {
            "direction": "LONG",
            "setup_status": "ENTRY_BLOCKED_BY_RESISTANCE",
            "entry": 2595.70,
            "stop_loss": 2578.63,
        }
    )
    assert not is_accept_active(
        {
            "direction": "WAIT",
            "setup_status": "CONFIRMED SETUP",
            "entry": 100.0,
            "stop_loss": 95.0,
        }
    )
    assert not is_accept_active(
        {
            "direction": "LONG",
            "setup_status": "CONFIRMED SETUP",
            "entry": 100.0,
            "stop_loss": None,
        }
    )


def test_accept_trade_notifier_emits_once_on_activation_transition() -> None:
    sent_requests: list[tuple[str, bytes]] = []
    mem_sink = MemoryNotificationSink()
    tg_sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="987654321",
        transport=lambda url, payload, _t: (sent_requests.append((url, payload)), 200)[1],
    )
    mgr = NotificationManager(sinks=[mem_sink, tg_sink])
    now_holder = [1000.0]
    notifier = AcceptTradeNotifier(mgr, cooldown_seconds=300.0, clock=lambda: now_holder[0])

    # 1. Blocked setup -> no notification
    blocked_state = {
        "observed_at": "2026-11-30T08:20:00+00:00",
        "multi_trade_setups": {
            "HDFCBANK": {
                "direction": "LONG",
                "setup_status": "ENTRY_BLOCKED_BY_RESISTANCE",
                "entry": 870.0,
                "stop_loss": 866.0,
            }
        },
    }
    assert notifier.process_market_state(blocked_state) == []
    assert len(sent_requests) == 0

    # 2. Transitions to CONFIRMED SETUP -> emits 1 notification to both memory & Telegram
    active_state = {
        "observed_at": "2026-11-30T08:25:00+00:00",
        "multi_trade_setups": {
            "HDFCBANK": {
                "direction": "LONG",
                "setup_status": "CONFIRMED SETUP",
                "entry": 870.55,
                "entry_zone": "₹868.26 - ₹871.26",
                "stop_loss": 866.02,
                "target_1": 873.50,
                "target_2": 877.24,
                "decision_id": "DEC-HDFCBANK-2026-11-30",
            },
            "TCS": {
                "direction": "LONG",
                "setup_status": "ENTRY_BLOCKED_BY_RESISTANCE",
                "entry": 2595.70,
                "stop_loss": 2578.63,
            },
        },
    }
    emitted = notifier.process_market_state(active_state)
    assert len(emitted) == 1
    assert len(sent_requests) == 1
    assert len(mem_sink.get_notifications()) == 1
    assert "HDFCBANK" in emitted[0].title
    assert "₹868.26 - ₹871.26" in emitted[0].message

    # 3. Subsequent poll while still active -> no duplicate alert
    now_holder[0] += 5.0
    assert notifier.process_market_state(active_state) == []
    assert len(sent_requests) == 1
