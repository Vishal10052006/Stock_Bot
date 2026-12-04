"""Tests for TelegramBotSink and ACCEPT TRADE activation notifier."""

from __future__ import annotations

from datetime import datetime, timezone
import json

from desktop.accept_trade_notifier import (
    AcceptTradeNotifier,
    extract_qualified_scanner_symbols,
    extract_scanner_source,
    is_accept_active,
)
from desktop.chart_snapshot import render_trade_setup_chart_png
from jarvis.tasks.notifications import (
    MemoryNotificationSink,
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
    TelegramBotSink,
)
from market.monitoring_watchlist import MonitoringWatchlistService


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


def test_extract_scanner_source_from_views_scanner() -> None:
    snap = {
        "symbol": "HDFCBANK",
        "views": {
            "scanner": {
                "status": "READY",
                "rows": [{"symbol": "HDFCBANK", "qualified": True}],
            }
        },
    }
    src = extract_scanner_source(snap)
    assert src is not None
    assert src["status"] == "READY"
    assert extract_qualified_scanner_symbols(src) == ["HDFCBANK"]


def test_chart_png_render_and_telegram_send_photo() -> None:
    candles = [
        {"timestamp": "2026-12-02T11:30:00+05:30", "open": 305.0, "high": 305.4, "low": 304.2, "close": 304.4, "volume": 120000, "vwap": 304.9},
        {"timestamp": "2026-12-02T11:35:00+05:30", "open": 304.4, "high": 304.6, "low": 303.5, "close": 303.7, "volume": 180000, "vwap": 304.5},
        {"timestamp": "2026-12-02T11:40:00+05:30", "open": 303.7, "high": 304.0, "low": 303.1, "close": 303.3, "volume": 210000, "vwap": 304.1},
    ]
    png = render_trade_setup_chart_png(
        "ITC",
        candles,
        direction="SHORT",
        entry=303.75,
        stop_loss=305.57,
        target_1=301.93,
        target_2=300.11,
        current_price=303.30,
        status="CONFIRMED SETUP",
    )
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"

    photo_calls: list[tuple[str, bytes, str, float]] = []
    msg_calls: list[tuple[str, bytes, float]] = []

    tg_sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="987654321",
        transport=lambda url, payload, t: (msg_calls.append((url, payload, t)), 200)[1],
        photo_transport=lambda url, body, ct, t: (photo_calls.append((url, body, ct, t)), 200)[1],
    )
    mgr = NotificationManager(sinks=[tg_sink])
    notifier = AcceptTradeNotifier(mgr)

    emitted = notifier.process_market_state(
        {
            "observed_at": "2026-12-02T06:15:00+00:00",
            "multi_trade_setups": {
                "ITC": {
                    "direction": "SHORT",
                    "setup_status": "CONFIRMED SETUP",
                    "entry": 303.75,
                    "entry_zone": "₹303.30 – ₹304.20",
                    "stop_loss": 305.57,
                    "target_1": 301.93,
                    "target_2": 300.11,
                    "risk_reward": 2.0,
                    "rvol": 1.25,
                    "price": 303.30,
                }
            },
        },
        charts={"ITC": candles},
    )
    assert len(emitted) == 1
    assert len(photo_calls) == 1
    assert len(msg_calls) == 0
    assert photo_calls[0][0] == "https://api.telegram.org/bot123456:ABC/sendPhoto"
    assert "📉 Direction: SHORT" in emitted[0].message
    assert "🎯 Target 1:" in emitted[0].message


def test_telegram_sink_delivers_to_multiple_targets_including_channel() -> None:
    sent_chat_ids: list[str] = []

    def fake_transport(url: str, payload: bytes, _t: float) -> int:
        sent_chat_ids.append(json.loads(payload.decode("utf-8"))["chat_id"])
        return 200

    sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="5064954706,@trade_signal_11",
        transport=fake_transport,
    )
    notif = Notification(
        notification_id="n_multi_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: TCS",
        message="Direction: LONG",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706", "@trade_signal_11"]



    assert len(mem_sink.get_notifications()) == 1
    assert "HDFCBANK" in emitted[0].title
    assert "₹868.26 - ₹871.26" in emitted[0].message

    # 3. Subsequent poll while still active -> no duplicate alert
    now_holder[0] += 5.0
    assert notifier.process_market_state(active_state) == []
    assert len(sent_requests) == 1


def test_scanner_qualified_stocks_auto_pin_and_notify_on_accept(tmp_path) -> None:
    sent_requests: list[tuple[str, bytes]] = []
    tg_sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="987654321",
        transport=lambda url, payload, _t: (sent_requests.append((url, payload)), 200)[1],
    )
    mgr = NotificationManager(sinks=[tg_sink])
    watchlist = MonitoringWatchlistService(storage_path=tmp_path / "pinned.json")
    notifier = AcceptTradeNotifier(mgr, watchlist_service=watchlist)

    scanner_state = {
        "top_candidates": [
            {"symbol": "HDFCBANK", "direction": "LONG"},
            {"symbol": "RELIANCE", "direction": "SHORT"},
        ],
        "rows": [],
    }
    assert extract_qualified_scanner_symbols(scanner_state) == ["HDFCBANK", "RELIANCE"]

    newly_pinned = notifier.process_scanner_state(scanner_state)
    assert newly_pinned == ["HDFCBANK", "RELIANCE"]
    assert {r.symbol for r in watchlist.get_pinned_records()} == {"HDFCBANK", "RELIANCE"}

    # If user manually unpins RELIANCE today, auto-pinner should not fight the user
    watchlist.unpin_symbol("RELIANCE")
    assert notifier.process_scanner_state(scanner_state) == []
    assert {r.symbol for r in watchlist.get_pinned_records()} == {"HDFCBANK"}

    # When ACCEPT TRADE activates for HDFCBANK, Telegram alert fires immediately
    emitted = notifier.process_market_state(
        {
            "observed_at": "2026-11-30T09:30:00+00:00",
            "multi_trade_setups": {
                "HDFCBANK": {
                    "direction": "LONG",
                    "setup_status": "CONFIRMED SETUP",
                    "entry": 874.30,
                    "stop_loss": 869.00,
                    "target_1": 880.00,
                }
            },
        }
    )
    assert len(emitted) == 1
    assert len(sent_requests) == 1


def test_extract_scanner_source_from_views_scanner() -> None:
    snap = {
        "symbol": "HDFCBANK",
        "views": {
            "scanner": {
                "status": "READY",
                "rows": [{"symbol": "HDFCBANK", "qualified": True}],
            }
        },
    }
    src = extract_scanner_source(snap)
    assert src is not None
    assert src["status"] == "READY"
    assert extract_qualified_scanner_symbols(src) == ["HDFCBANK"]


def test_chart_png_render_and_telegram_send_photo() -> None:
    candles = [
        {"timestamp": "2026-12-02T11:30:00+05:30", "open": 305.0, "high": 305.4, "low": 304.2, "close": 304.4, "volume": 120000, "vwap": 304.9},
        {"timestamp": "2026-12-02T11:35:00+05:30", "open": 304.4, "high": 304.6, "low": 303.5, "close": 303.7, "volume": 180000, "vwap": 304.5},
        {"timestamp": "2026-12-02T11:40:00+05:30", "open": 303.7, "high": 304.0, "low": 303.1, "close": 303.3, "volume": 210000, "vwap": 304.1},
    ]
    png = render_trade_setup_chart_png(
        "ITC",
        candles,
        direction="SHORT",
        entry=303.75,
        stop_loss=305.57,
        target_1=301.93,
        target_2=300.11,
        current_price=303.30,
        status="CONFIRMED SETUP",
    )
    assert png is not None
    assert png[:8] == b"\x89PNG\r\n\x1a\n"

    photo_calls: list[tuple[str, bytes, str, float]] = []
    msg_calls: list[tuple[str, bytes, float]] = []

    tg_sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="987654321",
        transport=lambda url, payload, t: (msg_calls.append((url, payload, t)), 200)[1],
        photo_transport=lambda url, body, ct, t: (photo_calls.append((url, body, ct, t)), 200)[1],
    )
    mgr = NotificationManager(sinks=[tg_sink])
    notifier = AcceptTradeNotifier(mgr)

    emitted = notifier.process_market_state(
        {
            "observed_at": "2026-12-02T06:15:00+00:00",
            "multi_trade_setups": {
                "ITC": {
                    "direction": "SHORT",
                    "setup_status": "CONFIRMED SETUP",
                    "entry": 303.75,
                    "entry_zone": "₹303.30 – ₹304.20",
                    "stop_loss": 305.57,
                    "target_1": 301.93,
                    "target_2": 300.11,
                    "risk_reward": 2.0,
                    "rvol": 1.25,
                    "price": 303.30,
                }
            },
        },
        charts={"ITC": candles},
    )
    assert len(emitted) == 1
    assert len(photo_calls) == 1
    assert len(msg_calls) == 0
    assert photo_calls[0][0] == "https://api.telegram.org/bot123456:ABC/sendPhoto"
    assert "📉 Direction: SHORT" in emitted[0].message
    assert "🎯 Target 1:" in emitted[0].message


def test_telegram_sink_delivers_to_multiple_targets_including_channel() -> None:
    sent_chat_ids: list[str] = []

    def fake_transport(url: str, payload: bytes, _t: float) -> int:
        sent_chat_ids.append(json.loads(payload.decode("utf-8"))["chat_id"])
        return 200

    sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="5064954706,@trade_signal_11",
        transport=fake_transport,
    )
    notif = Notification(
        notification_id="n_multi_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: TCS",
        message="Direction: LONG",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706", "@trade_signal_11"]






def test_accept_trade_notifier_filters_low_rvol_ranks_best_trade_and_latches_for_ui() -> None:
    sent_requests: list[tuple[str, bytes]] = []
    tg_sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="987654321",
        transport=lambda url, payload, _t: (sent_requests.append((url, payload)), 200)[1],
    )
    mgr = NotificationManager(sinks=[tg_sink])
    notifier = AcceptTradeNotifier(mgr, alert_hold_seconds=600.0)

    emitted = notifier.process_market_state(
        {
            "observed_at": "2026-12-01T06:30:00+00:00",
            "multi_trade_setups": {
                "TCS": {
                    "direction": "SHORT",
                    "setup_status": "CONFIRMED SETUP",
                    "entry": 2575.0,
                    "stop_loss": 2590.0,
                    "target_1": 2560.0,
                    "target_2": 2545.0,
                    "rvol": 0.30,  # Dead volume -> should be filtered out
                },
                "RELIANCE": {
                    "direction": "LONG",
                    "setup_status": "CONFIRMED SETUP",
                    "entry": 2900.0,
                    "stop_loss": 2880.0,
                    "target_1": 2920.0,
                    "target_2": 2945.0,
                    "rvol": 1.85,
                },
            },
        }
    )
    assert len(emitted) == 1
    assert emitted[0].metadata["symbol"] == "RELIANCE"
    assert emitted[0].metadata["best_trade"] is True
    assert "BEST TRADE" in emitted[0].message

    latched = notifier.get_active_alerted_setups()
    assert "RELIANCE" in latched
    assert "TCS" not in latched
    assert latched["RELIANCE"]["entry"] == 2900.0


def test_accept_trade_notifier_reads_market_structure_relative_volume_and_rejects_chased_entry() -> None:
    from desktop.accept_trade_notifier import is_best_trade_quality

    # Low RVOL nested under market_structure.relative_volume must still be filtered out
    low_vol_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 2549.72,
        "stop_loss": 2534.41,
        "target_1": 2565.03,
        "target_2": 2580.34,
        "price": 2550.00,
        "market_structure": {"relative_volume": 0.45},
    }
    assert is_best_trade_quality(low_vol_setup) is False

    # Chased LTP (2559.00 vs entry 2549.72) degrades live R:R from 2.00 to 0.87 (< 1.25)
    chased_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 2549.72,
        "stop_loss": 2534.41,
        "target_1": 2565.03,
        "target_2": 2580.34,
        "price": 2559.00,
        "market_structure": {"relative_volume": 1.40},
    }
    assert is_best_trade_quality(chased_setup) is False
