"""Tests for TelegramBotSink and ACCEPT TRADE activation notifier."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json

from desktop.accept_trade_notifier import (
    AcceptTradeNotifier,
    extract_qualified_scanner_symbols,
    extract_scanner_source,
    is_accept_active,
)
from desktop.chart_snapshot import render_trade_setup_chart_png
from desktop.telegram_bot_listener import (
    SUBSCRIPTION_PLANS,
    TelegramBotResponder,
    TelegramSubscriberStore,
)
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
    notifier = AcceptTradeNotifier(mgr, strict_quality_gate=False)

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


def test_multi_user_responder_and_subscriber_broadcast(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs.db")
    replies: list[tuple[str, str, dict | None]] = []
    api_calls: list[tuple[str, dict]] = []
    now_holder = [datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)]
    sample_state = {
        "market_session": "LIVE_MARKET_OPEN",
        "data_freshness": "LIVE",
        "feed_status": "CONNECTED",
        "multi_trade_setups": {
            "ITC": {
                "direction": "SHORT",
                "setup_status": "CONFIRMED SETUP",
                "price": 298.50,
                "entry": 298.50,
                "entry_zone": "₹298.10 – ₹299.00",
                "stop_loss": 300.34,
                "target_1": 296.76,
                "target_2": 294.97,
                "rvol": 1.25,
            }
        },
    }
    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        state_provider=lambda: sample_state,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda method, body: (api_calls.append((method, dict(body))), True)[1],
        admin_chat_ids={"5064954706"},
        payment_provider_token="TEST_PROVIDER_TOKEN",
        clock=lambda: now_holder[0],
    )

    # 1. New user sends /start -> gets 4-plan subscription menu, NOT yet active
    assert responder.handle_update(
        {
            "update_id": 1,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "from": {"id": 999888777, "username": "rahul_trader", "first_name": "Rahul"},
                "text": "/start",
            },
        }
    )
    assert "999888777" not in store.list_active_chat_ids(now=now_holder[0])
    assert replies[-1][2] is not None
    assert len(replies[-1][2]["inline_keyboard"]) == len(SUBSCRIPTION_PLANS)

    # 2. User selects 7-day plan -> invoice sent, pre-checkout approved, payment activates 7 days
    assert responder.handle_update(
        {
            "update_id": 2,
            "callback_query": {
                "id": "cq_1",
                "data": "buy:plan_7d",
                "message": {"chat": {"id": 999888777, "type": "private"}},
            },
        }
    )
    assert any(m == "sendInvoice" and b["payload"] == "sub:plan_7d:999888777" for m, b in api_calls)

    assert responder.handle_update(
        {
            "update_id": 3,
            "pre_checkout_query": {"id": "pcq_1", "invoice_payload": "sub:plan_7d:999888777"},
        }
    )
    assert any(m == "answerPreCheckoutQuery" and b["ok"] is True for m, b in api_calls)

    assert responder.handle_update(
        {
            "update_id": 4,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "from": {"id": 999888777, "username": "rahul_trader", "first_name": "Rahul"},
                "successful_payment": {
                    "invoice_payload": "sub:plan_7d:999888777",
                    "provider_payment_charge_id": "chg_123",
                },
            },
        }
    )
    assert "999888777" in store.list_active_chat_ids(now=now_holder[0])
    assert "Payment Confirmed" in replies[-1][1]

    # 3. Existing active user sends /start -> NO subscription menu, welcomed back
    assert responder.handle_update(
        {
            "update_id": 5,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "text": "/start",
            },
        }
    )
    assert not any(
        btn.get("callback_data", "").startswith("buy:")
        for row in (replies[-1][2] or {}).get("inline_keyboard", [])
        for btn in row
    )
    assert "Welcome back" in replies[-1][1]

    # 4. Existing active user queries ITC -> gets live levels
    assert responder.handle_update(
        {
            "update_id": 6,
            "message": {
                "chat": {"id": 999888777, "type": "private"},
                "text": "ITC",
            },
        }
    )
    assert "ITC" in replies[-1][1]
    assert "296.76" in replies[-1][1]

    # 5. Automated trade broadcast reaches owner + active subscriber
    sent_chat_ids: list[str] = []
    sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="5064954706",
        transport=lambda _u, p, _t: (sent_chat_ids.append(json.loads(p.decode())["chat_id"]), 200)[1],
        extra_chat_ids_provider=lambda: store.list_active_chat_ids(now=now_holder[0]),
    )
    notif = Notification(
        notification_id="n_bcast_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: ITC",
        message="Direction: SHORT",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706", "999888777"]

    # 6. After 7 days + 1 minute -> subscription expires automatically, alerts stop, /start prompts renewal
    now_holder[0] += timedelta(days=7, minutes=1)
    assert store.list_active_chat_ids(now=now_holder[0]) == []
    sent_chat_ids.clear()
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706"]


def test_pre_expiry_reminders_5d_1d_and_2h_countdown_timer(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_rem.db")
    replies: list[tuple[str, str, dict | None]] = []
    now_holder = [datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        clock=lambda: now_holder[0],
    )

    # Activate 1-month (30-day) plan -> expires Dec 31 10:00 UTC
    store.activate_subscription("888777666", "plan_1m", now=now_holder[0])
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 4.5 days left -> sends 5-day reminder once
    now_holder[0] = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "5d")]
    assert "4 Days Left" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 20 hours left -> sends 1-day reminder once
    now_holder[0] = datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "1d")]
    assert "1 Day" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 1h 45m left -> sends 2-hour live countdown timer
    now_holder[0] = datetime(2026, 12, 31, 8, 15, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "2h")]
    assert "Live Timer" in replies[-1][1]
    assert "01h 45m 00s" in replies[-1][1]
    assert "IST" in replies[-1][1]


def test_force_join_channel_verification_and_skip_if_already_joined(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_fj.db")
    replies: list[tuple[str, str, dict | None]] = []
    joined_users: set[str] = {"111222333"}

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        force_join_channel="@trade_withai",
        channel_url="https://t.me/trade_withai",
        channel_member_fn=lambda _ch, uid: uid in joined_users,
    )

    # 1. User who ALREADY joined -> skips Force Join and sees subscription menu immediately
    assert responder.handle_update(
        {
            "update_id": 300,
            "message": {"chat": {"id": 111222333, "type": "private", "first_name": "JoinedUser"}, "text": "/start"},
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]

    # 2. User who has NOT joined -> sees Force Join screen with Join Channel + I Have Joined
    assert responder.handle_update(
        {
            "update_id": 301,
            "message": {"chat": {"id": 444555666, "type": "private", "first_name": "NewUser"}, "text": "/start"},
        }
    )
    assert "Channel Access Required" in replies[-1][1]
    kb = replies[-1][2]["inline_keyboard"]
    assert kb[0][0]["url"] == "https://t.me/trade_withai"
    assert kb[1][0]["callback_data"] == "verify_channel_join"

    # Clicking "I Have Joined" before actually joining -> stays blocked
    assert responder.handle_update(
        {
            "update_id": 302,
            "callback_query": {
                "id": "cq_fj_1",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Channel Access Required" in replies[-1][1]

    # User joins channel -> clicks "I Have Joined" -> subscription menu unlocked
    joined_users.add("444555666")
    assert responder.handle_update(
        {
            "update_id": 303,
            "callback_query": {
                "id": "cq_fj_2",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]



    assert responder.handle_update(
        {
            "update_id": 7,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "text": "/start",
            },
        }
    )
    assert "renew" in replies[-1][1].lower()
    assert replies[-1][2] is not None


def test_upi_qr_and_utr_manual_verification_approve_and_decline(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_utr.db")
    replies: list[tuple[str, str]] = []
    photos: list[tuple[str, bytes, str]] = []
    fake_qr = tmp_path / "qr.png"
    fake_qr.write_bytes(b"\x89PNG\r\n\x1a\nfake_qr")
    now = datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc)

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt)), True)[1],
        send_photo_fn=lambda cid, img, cap: (photos.append((cid, img, cap)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        payment_provider_token="",
        qr_image_path=fake_qr,
        clock=lambda: now,
    )

    # 1. User taps 7-day plan -> bot sends QR image with instructions
    assert responder.handle_update(
        {
            "update_id": 10,
            "callback_query": {
                "id": "cq_qr",
                "data": "buy:plan_7d",
                "message": {"chat": {"id": 1488040116, "type": "private"}},
            },
        }
    )
    assert len(photos) == 1
    assert photos[0][0] == "1488040116"
    assert "UTR" in photos[0][2]

    # 2. User submits UTR -> pending payment created, admin notified
    assert responder.handle_update(
        {
            "update_id": 11,
            "message": {
                "chat": {"id": 1488040116, "type": "private", "first_name": "Aman"},
                "from": {"id": 1488040116, "username": "aman_fx", "first_name": "Aman"},
                "text": "434012345678",
            },
        }
    )
    pending = store.list_payment_requests(status="PENDING")
    assert len(pending) == 1
    assert pending[0].utr == "434012345678"
    assert pending[0].amount_paise == 19900
    assert any(cid == "5064954706" and "434012345678" in txt for cid, txt in replies)

    # 3. Admin approves -> user activated for 7 days
    updated_req, sub = store.approve_payment_request(pending[0].request_id, now=now)
    assert updated_req.status == "APPROVED"
    assert sub.is_valid_at(now)
    assert "1488040116" in store.list_active_chat_ids(now=now)

    # 4. Another user submits invalid UTR -> Admin declines
    req2 = store.submit_payment_request("777666555", "plan_1m", "999900001111", first_name="Test", now=now)
    declined = store.decline_payment_request(req2.request_id, reason="UTR not found", now=now)
    assert declined.status == "DECLINED"
    assert "777666555" not in store.list_active_chat_ids(now=now)


def test_early_bird_offer_one_time_and_admin_inline_approval(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_eb.db")
    replies: list[tuple[str, str, dict | None]] = []
    photos: list[tuple[str, bytes, str]] = []
    fake_qr = tmp_path / "qr.png"
    fake_qr.write_bytes(b"\x89PNG\r\n\x1a\nfake_qr")
    now_holder = [datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        send_photo_fn=lambda cid, img, cap: (photos.append((cid, img, cap)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        payment_provider_token="",
        qr_image_path=fake_qr,
        clock=lambda: now_holder[0],
    )

    # 1. New user /start -> Normal menu includes Early Bird Offer (30 Days) — ₹5
    assert responder.handle_update(
        {
            "update_id": 100,
            "message": {"chat": {"id": 222333444, "type": "private", "first_name": "Neha"}, "text": "/start"},
        }
    )
    menu_rows = replies[-1][2]["inline_keyboard"]
    assert any(btn.get("callback_data") == "buy:plan_early_bird" and "₹5" in btn["text"] for row in menu_rows for btn in row)

    # 2. User selects Early Bird Offer (₹5) -> QR sent, submits UTR, NOT auto-activated; Admin gets inline Accept button
    assert responder.handle_update(
        {
            "update_id": 101,
            "callback_query": {
                "id": "cq_eb",
                "data": "buy:plan_early_bird",
                "from": {"id": 222333444, "first_name": "Neha"},
                "message": {"chat": {"id": 222333444, "type": "private"}},
            },
        }
    )
    assert len(photos) == 1
    assert "₹5" in photos[-1][2]
    # Alphanumeric invalid UTR like "64786yth7656" is rejected with clear error (never "Welcome back")
    assert responder.handle_update(
        {
            "update_id": 1020,
            "message": {
                "chat": {"id": 222333444, "type": "private", "first_name": "Neha"},
                "text": "64786yth7656",
            },
        }
    )
    assert "Invalid UTR Number" in replies[-1][1]
    assert "Welcome back" not in replies[-1][1]

    assert responder.handle_update(
        {
            "update_id": 102,
            "message": {
                "chat": {"id": 222333444, "type": "private", "first_name": "Neha"},
                "text": "434012345678",
            },
        }
    )
    assert "222333444" not in store.list_active_chat_ids(now=now_holder[0])
    admin_msgs = [(c, t, rm) for c, t, rm in replies if c == "5064954706" and rm is not None]
    assert len(admin_msgs) == 1
    accept_cb = admin_msgs[0][2]["inline_keyboard"][0][0]["callback_data"]
    assert accept_cb.startswith("admin_approve:REQ-")

    # 3. Admin clicks Accept -> 1-month (30-day) subscription begins now
    now_holder[0] += timedelta(minutes=5)
    assert responder.handle_update(
        {
            "update_id": 103,
            "callback_query": {
                "id": "cq_adm",
                "data": accept_cb,
                "from": {"id": 5064954706},
                "message": {"chat": {"id": 5064954706, "type": "private"}},
            },
        }
    )
    assert "222333444" in store.list_active_chat_ids(now=now_holder[0])
    sub = store.get_user("222333444")
    assert sub is not None and sub.early_bird_claimed is True
    assert sub.subscription_expires_at == now_holder[0] + timedelta(days=30)

    # 4. After 30 days -> expired user sees Renew menu WITHOUT Early Bird Offer, and cannot re-claim it
    now_holder[0] += timedelta(days=30, minutes=1)
    assert responder.handle_update(
        {
            "update_id": 104,
            "message": {"chat": {"id": 222333444, "type": "private", "first_name": "Neha"}, "text": "/start"},
        }
    )
    renew_rows = replies[-1][2]["inline_keyboard"]
    assert len(renew_rows) == 4
    assert all(
        btn.get("callback_data") not in ("buy:plan_early_bird", "buy:plan_free_trial_30d")
        for row in renew_rows
        for btn in row
    )

    # Even replaying old buy:plan_early_bird callback is blocked
    assert responder.handle_update(
        {
            "update_id": 105,
            "callback_query": {
                "id": "cq_eb_retry",
                "data": "buy:plan_early_bird",
                "message": {"chat": {"id": 222333444, "type": "private"}},
            },
        }
    )
    assert any("one-time offer" in txt.lower() for cid, txt, _ in replies if cid == "222333444")

    # 5. Persistent bottom 4-button menu has My Plan, Renew Plan, Transaction History, Help — no Live Signals / Market Status
    store.activate_subscription("555444333", "plan_1m", provider_charge_id="UTR998877", now=now_holder[0])
    assert responder.handle_update(
        {
            "update_id": 106,
            "message": {"chat": {"id": 555444333, "type": "private", "first_name": "Kiran"}, "text": "/start"},
        }
    )
    bottom_kb = (replies[-1][2] or {}).get("keyboard", [])
    flat_btns = [btn for row in bottom_kb for btn in row]
    btn_texts = [b["text"] for b in flat_btns]
    assert btn_texts == ["💳 My Plan", "🔄 Renew Plan", "📜 Transaction History", "❓ Help"]

    # Tapping "📜 Transaction History" returns past payment logs
    assert responder.handle_update(
        {
            "update_id": 107,
            "message": {"chat": {"id": 555444333, "type": "private"}, "text": "📜 Transaction History"},
        }
    )
    assert "Transaction History" in replies[-1][1]
    assert "UTR998877" in replies[-1][1]
    assert "1 Month Pro" in replies[-1][1]

    # Tapping "❓ Help" sends direct chat link to @vishal
    assert responder.handle_update(
        {
            "update_id": 108,
            "message": {"chat": {"id": 555444333, "type": "private"}, "text": "❓ Help"},
        }
    )
    help_inline = (replies[-1][2] or {}).get("inline_keyboard", [])
    assert help_inline[0][0]["url"] == "https://t.me/vishal"

    # Tapping "💳 My Plan" returns active plan details
    assert responder.handle_update(
        {
            "update_id": 109,
            "message": {"chat": {"id": 555444333, "type": "private"}, "text": "💳 My Plan"},
        }
    )
    assert "Active Plan" in replies[-1][1]


def test_7_day_plan_expires_and_sends_ist_expiry_notice(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_exp.db")
    replies: list[tuple[str, str, dict | None]] = []
    now_holder = [datetime(2026, 12, 5, 17, 10, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        clock=lambda: now_holder[0],
    )

    # 1. Verify Free Trial 30 Days is first in Normal menu (no 10 Min Test Pass)
    assert responder.handle_update(
        {
            "update_id": 200,
            "message": {"chat": {"id": 333222111, "type": "private", "first_name": "Tester"}, "text": "/start"},
        }
    )
    rows = replies[-1][2]["inline_keyboard"]
    assert rows[0][0]["callback_data"] == "buy:plan_early_bird"
    assert all(btn.get("callback_data") != "buy:plan_test_10m" for row in rows for btn in row)

    # 2. Activate 7-day plan -> expires at now + 7 days
    sub = store.activate_subscription("333222111", "plan_7d", provider_charge_id="UTR7DAY", now=now_holder[0])
    assert sub.subscription_expires_at == now_holder[0] + timedelta(days=7)

    sent_chat_ids: list[str] = []
    sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="5064954706",
        transport=lambda _u, p, _t: (sent_chat_ids.append(json.loads(p.decode())["chat_id"]), 200)[1],
        extra_chat_ids_provider=lambda: store.list_active_chat_ids(now=now_holder[0]),
    )
    notif = Notification(
        notification_id="n_7d_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: ITC",
        message="Direction: SHORT",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )

    # 3. At +6 days -> still active, message IS pushed
    now_holder[0] += timedelta(days=6)
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706", "333222111"]

    # 4. At +7 days 5 seconds -> expired, message is NOT pushed, and auto-expiry notice sends with IST details
    now_holder[0] += timedelta(days=1, seconds=5)
    notified_expired = responder.notify_expired_subscriptions()
    assert notified_expired == ["333222111"]
    assert "Your Subscription Has Expired" in replies[-1][1]
    assert "7 Days Trial Pass" in replies[-1][1]
    assert "IST" in replies[-1][1]
    assert "UTC" not in replies[-1][1]
    assert len(replies[-1][2]["inline_keyboard"]) == 4

    # Calling notify_expired_subscriptions() again does NOT duplicate the expiry message
    assert responder.notify_expired_subscriptions() == []

    sent_chat_ids.clear()
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706"]


def test_pre_expiry_reminders_5d_1d_and_2h_countdown_timer(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_rem.db")
    replies: list[tuple[str, str, dict | None]] = []
    now_holder = [datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        clock=lambda: now_holder[0],
    )

    # Activate 1-month (30-day) plan -> expires Dec 31 10:00 UTC
    store.activate_subscription("888777666", "plan_1m", now=now_holder[0])
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 4.5 days left -> sends 5-day reminder once
    now_holder[0] = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "5d")]
    assert "4 Days Left" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 20 hours left -> sends 1-day reminder once
    now_holder[0] = datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "1d")]
    assert "1 Day" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 1h 45m left -> sends 2-hour live countdown timer
    now_holder[0] = datetime(2026, 12, 31, 8, 15, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "2h")]
    assert "Live Timer" in replies[-1][1]
    assert "01h 45m 00s" in replies[-1][1]
    assert "IST" in replies[-1][1]


def test_force_join_channel_verification_and_skip_if_already_joined(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_fj.db")
    replies: list[tuple[str, str, dict | None]] = []
    joined_users: set[str] = {"111222333"}

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        force_join_channel="@trade_withai",
        channel_url="https://t.me/trade_withai",
        channel_member_fn=lambda _ch, uid: uid in joined_users,
    )

    # 1. User who ALREADY joined -> skips Force Join and sees subscription menu immediately
    assert responder.handle_update(
        {
            "update_id": 300,
            "message": {"chat": {"id": 111222333, "type": "private", "first_name": "JoinedUser"}, "text": "/start"},
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]

    # 2. User who has NOT joined -> sees Force Join screen with Join Channel + I Have Joined
    assert responder.handle_update(
        {
            "update_id": 301,
            "message": {"chat": {"id": 444555666, "type": "private", "first_name": "NewUser"}, "text": "/start"},
        }
    )
    assert "Channel Access Required" in replies[-1][1]
    kb = replies[-1][2]["inline_keyboard"]
    assert kb[0][0]["url"] == "https://t.me/trade_withai"
    assert kb[1][0]["callback_data"] == "verify_channel_join"

    # Clicking "I Have Joined" before actually joining -> stays blocked
    assert responder.handle_update(
        {
            "update_id": 302,
            "callback_query": {
                "id": "cq_fj_1",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Channel Access Required" in replies[-1][1]

    # User joins channel -> clicks "I Have Joined" -> subscription menu unlocked
    joined_users.add("444555666")
    assert responder.handle_update(
        {
            "update_id": 303,
            "callback_query": {
                "id": "cq_fj_2",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]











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
    notifier = AcceptTradeNotifier(mgr, strict_quality_gate=False)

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


def test_multi_user_responder_and_subscriber_broadcast(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs.db")
    replies: list[tuple[str, str, dict | None]] = []
    api_calls: list[tuple[str, dict]] = []
    now_holder = [datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)]
    sample_state = {
        "market_session": "LIVE_MARKET_OPEN",
        "data_freshness": "LIVE",
        "feed_status": "CONNECTED",
        "multi_trade_setups": {
            "ITC": {
                "direction": "SHORT",
                "setup_status": "CONFIRMED SETUP",
                "price": 298.50,
                "entry": 298.50,
                "entry_zone": "₹298.10 – ₹299.00",
                "stop_loss": 300.34,
                "target_1": 296.76,
                "target_2": 294.97,
                "rvol": 1.25,
            }
        },
    }
    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        state_provider=lambda: sample_state,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda method, body: (api_calls.append((method, dict(body))), True)[1],
        admin_chat_ids={"5064954706"},
        payment_provider_token="TEST_PROVIDER_TOKEN",
        clock=lambda: now_holder[0],
    )

    # 1. New user sends /start -> gets 4-plan subscription menu, NOT yet active
    assert responder.handle_update(
        {
            "update_id": 1,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "from": {"id": 999888777, "username": "rahul_trader", "first_name": "Rahul"},
                "text": "/start",
            },
        }
    )
    assert "999888777" not in store.list_active_chat_ids(now=now_holder[0])
    assert replies[-1][2] is not None
    assert len(replies[-1][2]["inline_keyboard"]) == len(SUBSCRIPTION_PLANS)

    # 2. User selects 7-day plan -> invoice sent, pre-checkout approved, payment activates 7 days
    assert responder.handle_update(
        {
            "update_id": 2,
            "callback_query": {
                "id": "cq_1",
                "data": "buy:plan_7d",
                "message": {"chat": {"id": 999888777, "type": "private"}},
            },
        }
    )
    assert any(m == "sendInvoice" and b["payload"] == "sub:plan_7d:999888777" for m, b in api_calls)

    assert responder.handle_update(
        {
            "update_id": 3,
            "pre_checkout_query": {"id": "pcq_1", "invoice_payload": "sub:plan_7d:999888777"},
        }
    )
    assert any(m == "answerPreCheckoutQuery" and b["ok"] is True for m, b in api_calls)

    assert responder.handle_update(
        {
            "update_id": 4,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "from": {"id": 999888777, "username": "rahul_trader", "first_name": "Rahul"},
                "successful_payment": {
                    "invoice_payload": "sub:plan_7d:999888777",
                    "provider_payment_charge_id": "chg_123",
                },
            },
        }
    )
    assert "999888777" in store.list_active_chat_ids(now=now_holder[0])
    assert "Payment Confirmed" in replies[-1][1]

    # 3. Existing active user sends /start -> NO subscription menu, welcomed back
    assert responder.handle_update(
        {
            "update_id": 5,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "text": "/start",
            },
        }
    )
    assert not any(
        btn.get("callback_data", "").startswith("buy:")
        for row in (replies[-1][2] or {}).get("inline_keyboard", [])
        for btn in row
    )
    assert "Welcome back" in replies[-1][1]

    # 4. Existing active user queries ITC -> gets live levels
    assert responder.handle_update(
        {
            "update_id": 6,
            "message": {
                "chat": {"id": 999888777, "type": "private"},
                "text": "ITC",
            },
        }
    )
    assert "ITC" in replies[-1][1]
    assert "296.76" in replies[-1][1]

    # 5. Automated trade broadcast reaches owner + active subscriber
    sent_chat_ids: list[str] = []
    sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="5064954706",
        transport=lambda _u, p, _t: (sent_chat_ids.append(json.loads(p.decode())["chat_id"]), 200)[1],
        extra_chat_ids_provider=lambda: store.list_active_chat_ids(now=now_holder[0]),
    )
    notif = Notification(
        notification_id="n_bcast_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: ITC",
        message="Direction: SHORT",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706", "999888777"]

    # 6. After 7 days + 1 minute -> subscription expires automatically, alerts stop, /start prompts renewal
    now_holder[0] += timedelta(days=7, minutes=1)
    assert store.list_active_chat_ids(now=now_holder[0]) == []
    sent_chat_ids.clear()
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706"]


def test_pre_expiry_reminders_5d_1d_and_2h_countdown_timer(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_rem.db")
    replies: list[tuple[str, str, dict | None]] = []
    now_holder = [datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        clock=lambda: now_holder[0],
    )

    # Activate 1-month (30-day) plan -> expires Dec 31 10:00 UTC
    store.activate_subscription("888777666", "plan_1m", now=now_holder[0])
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 4.5 days left -> sends 5-day reminder once
    now_holder[0] = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "5d")]
    assert "4 Days Left" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 20 hours left -> sends 1-day reminder once
    now_holder[0] = datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "1d")]
    assert "1 Day" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 1h 45m left -> sends 2-hour live countdown timer
    now_holder[0] = datetime(2026, 12, 31, 8, 15, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "2h")]
    assert "Live Timer" in replies[-1][1]
    assert "01h 45m 00s" in replies[-1][1]
    assert "IST" in replies[-1][1]


def test_force_join_channel_verification_and_skip_if_already_joined(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_fj.db")
    replies: list[tuple[str, str, dict | None]] = []
    joined_users: set[str] = {"111222333"}

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        force_join_channel="@trade_withai",
        channel_url="https://t.me/trade_withai",
        channel_member_fn=lambda _ch, uid: uid in joined_users,
    )

    # 1. User who ALREADY joined -> skips Force Join and sees subscription menu immediately
    assert responder.handle_update(
        {
            "update_id": 300,
            "message": {"chat": {"id": 111222333, "type": "private", "first_name": "JoinedUser"}, "text": "/start"},
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]

    # 2. User who has NOT joined -> sees Force Join screen with Join Channel + I Have Joined
    assert responder.handle_update(
        {
            "update_id": 301,
            "message": {"chat": {"id": 444555666, "type": "private", "first_name": "NewUser"}, "text": "/start"},
        }
    )
    assert "Channel Access Required" in replies[-1][1]
    kb = replies[-1][2]["inline_keyboard"]
    assert kb[0][0]["url"] == "https://t.me/trade_withai"
    assert kb[1][0]["callback_data"] == "verify_channel_join"

    # Clicking "I Have Joined" before actually joining -> stays blocked
    assert responder.handle_update(
        {
            "update_id": 302,
            "callback_query": {
                "id": "cq_fj_1",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Channel Access Required" in replies[-1][1]

    # User joins channel -> clicks "I Have Joined" -> subscription menu unlocked
    joined_users.add("444555666")
    assert responder.handle_update(
        {
            "update_id": 303,
            "callback_query": {
                "id": "cq_fj_2",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]



    assert responder.handle_update(
        {
            "update_id": 7,
            "message": {
                "chat": {"id": 999888777, "type": "private", "first_name": "Rahul"},
                "text": "/start",
            },
        }
    )
    assert "renew" in replies[-1][1].lower()
    assert replies[-1][2] is not None


def test_upi_qr_and_utr_manual_verification_approve_and_decline(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_utr.db")
    replies: list[tuple[str, str]] = []
    photos: list[tuple[str, bytes, str]] = []
    fake_qr = tmp_path / "qr.png"
    fake_qr.write_bytes(b"\x89PNG\r\n\x1a\nfake_qr")
    now = datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc)

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt)), True)[1],
        send_photo_fn=lambda cid, img, cap: (photos.append((cid, img, cap)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        payment_provider_token="",
        qr_image_path=fake_qr,
        clock=lambda: now,
    )

    # 1. User taps 7-day plan -> bot sends QR image with instructions
    assert responder.handle_update(
        {
            "update_id": 10,
            "callback_query": {
                "id": "cq_qr",
                "data": "buy:plan_7d",
                "message": {"chat": {"id": 1488040116, "type": "private"}},
            },
        }
    )
    assert len(photos) == 1
    assert photos[0][0] == "1488040116"
    assert "UTR" in photos[0][2]

    # 2. User submits UTR -> pending payment created, admin notified
    assert responder.handle_update(
        {
            "update_id": 11,
            "message": {
                "chat": {"id": 1488040116, "type": "private", "first_name": "Aman"},
                "from": {"id": 1488040116, "username": "aman_fx", "first_name": "Aman"},
                "text": "434012345678",
            },
        }
    )
    pending = store.list_payment_requests(status="PENDING")
    assert len(pending) == 1
    assert pending[0].utr == "434012345678"
    assert pending[0].amount_paise == 19900
    assert any(cid == "5064954706" and "434012345678" in txt for cid, txt in replies)

    # 3. Admin approves -> user activated for 7 days
    updated_req, sub = store.approve_payment_request(pending[0].request_id, now=now)
    assert updated_req.status == "APPROVED"
    assert sub.is_valid_at(now)
    assert "1488040116" in store.list_active_chat_ids(now=now)

    # 4. Another user submits invalid UTR -> Admin declines
    req2 = store.submit_payment_request("777666555", "plan_1m", "999900001111", first_name="Test", now=now)
    declined = store.decline_payment_request(req2.request_id, reason="UTR not found", now=now)
    assert declined.status == "DECLINED"
    assert "777666555" not in store.list_active_chat_ids(now=now)


def test_early_bird_offer_one_time_and_admin_inline_approval(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_eb.db")
    replies: list[tuple[str, str, dict | None]] = []
    photos: list[tuple[str, bytes, str]] = []
    fake_qr = tmp_path / "qr.png"
    fake_qr.write_bytes(b"\x89PNG\r\n\x1a\nfake_qr")
    now_holder = [datetime(2026, 12, 5, 16, 0, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        send_photo_fn=lambda cid, img, cap: (photos.append((cid, img, cap)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        payment_provider_token="",
        qr_image_path=fake_qr,
        clock=lambda: now_holder[0],
    )

    # 1. New user /start -> Normal menu includes Early Bird Offer (30 Days) — ₹5
    assert responder.handle_update(
        {
            "update_id": 100,
            "message": {"chat": {"id": 222333444, "type": "private", "first_name": "Neha"}, "text": "/start"},
        }
    )
    menu_rows = replies[-1][2]["inline_keyboard"]
    assert any(btn.get("callback_data") == "buy:plan_early_bird" and "₹5" in btn["text"] for row in menu_rows for btn in row)

    # 2. User selects Early Bird Offer (₹5) -> QR sent, submits UTR, NOT auto-activated; Admin gets inline Accept button
    assert responder.handle_update(
        {
            "update_id": 101,
            "callback_query": {
                "id": "cq_eb",
                "data": "buy:plan_early_bird",
                "from": {"id": 222333444, "first_name": "Neha"},
                "message": {"chat": {"id": 222333444, "type": "private"}},
            },
        }
    )
    assert len(photos) == 1
    assert "₹5" in photos[-1][2]
    # Alphanumeric invalid UTR like "64786yth7656" is rejected with clear error (never "Welcome back")
    assert responder.handle_update(
        {
            "update_id": 1020,
            "message": {
                "chat": {"id": 222333444, "type": "private", "first_name": "Neha"},
                "text": "64786yth7656",
            },
        }
    )
    assert "Invalid UTR Number" in replies[-1][1]
    assert "Welcome back" not in replies[-1][1]

    assert responder.handle_update(
        {
            "update_id": 102,
            "message": {
                "chat": {"id": 222333444, "type": "private", "first_name": "Neha"},
                "text": "434012345678",
            },
        }
    )
    assert "222333444" not in store.list_active_chat_ids(now=now_holder[0])
    admin_msgs = [(c, t, rm) for c, t, rm in replies if c == "5064954706" and rm is not None]
    assert len(admin_msgs) == 1
    accept_cb = admin_msgs[0][2]["inline_keyboard"][0][0]["callback_data"]
    assert accept_cb.startswith("admin_approve:REQ-")

    # 3. Admin clicks Accept -> 1-month (30-day) subscription begins now
    now_holder[0] += timedelta(minutes=5)
    assert responder.handle_update(
        {
            "update_id": 103,
            "callback_query": {
                "id": "cq_adm",
                "data": accept_cb,
                "from": {"id": 5064954706},
                "message": {"chat": {"id": 5064954706, "type": "private"}},
            },
        }
    )
    assert "222333444" in store.list_active_chat_ids(now=now_holder[0])
    sub = store.get_user("222333444")
    assert sub is not None and sub.early_bird_claimed is True
    assert sub.subscription_expires_at == now_holder[0] + timedelta(days=30)

    # 4. After 30 days -> expired user sees Renew menu WITHOUT Early Bird Offer, and cannot re-claim it
    now_holder[0] += timedelta(days=30, minutes=1)
    assert responder.handle_update(
        {
            "update_id": 104,
            "message": {"chat": {"id": 222333444, "type": "private", "first_name": "Neha"}, "text": "/start"},
        }
    )
    renew_rows = replies[-1][2]["inline_keyboard"]
    assert len(renew_rows) == 4
    assert all(
        btn.get("callback_data") not in ("buy:plan_early_bird", "buy:plan_free_trial_30d")
        for row in renew_rows
        for btn in row
    )

    # Even replaying old buy:plan_early_bird callback is blocked
    assert responder.handle_update(
        {
            "update_id": 105,
            "callback_query": {
                "id": "cq_eb_retry",
                "data": "buy:plan_early_bird",
                "message": {"chat": {"id": 222333444, "type": "private"}},
            },
        }
    )
    assert any("one-time offer" in txt.lower() for cid, txt, _ in replies if cid == "222333444")

    # 5. Persistent bottom 4-button menu has My Plan, Renew Plan, Transaction History, Help — no Live Signals / Market Status
    store.activate_subscription("555444333", "plan_1m", provider_charge_id="UTR998877", now=now_holder[0])
    assert responder.handle_update(
        {
            "update_id": 106,
            "message": {"chat": {"id": 555444333, "type": "private", "first_name": "Kiran"}, "text": "/start"},
        }
    )
    bottom_kb = (replies[-1][2] or {}).get("keyboard", [])
    flat_btns = [btn for row in bottom_kb for btn in row]
    btn_texts = [b["text"] for b in flat_btns]
    assert btn_texts == ["💳 My Plan", "🔄 Renew Plan", "📜 Transaction History", "❓ Help"]

    # Tapping "📜 Transaction History" returns past payment logs
    assert responder.handle_update(
        {
            "update_id": 107,
            "message": {"chat": {"id": 555444333, "type": "private"}, "text": "📜 Transaction History"},
        }
    )
    assert "Transaction History" in replies[-1][1]
    assert "UTR998877" in replies[-1][1]
    assert "1 Month Pro" in replies[-1][1]

    # Tapping "❓ Help" sends direct chat link to @vishal
    assert responder.handle_update(
        {
            "update_id": 108,
            "message": {"chat": {"id": 555444333, "type": "private"}, "text": "❓ Help"},
        }
    )
    help_inline = (replies[-1][2] or {}).get("inline_keyboard", [])
    assert help_inline[0][0]["url"] == "https://t.me/vishal"

    # Tapping "💳 My Plan" returns active plan details
    assert responder.handle_update(
        {
            "update_id": 109,
            "message": {"chat": {"id": 555444333, "type": "private"}, "text": "💳 My Plan"},
        }
    )
    assert "Active Plan" in replies[-1][1]


def test_7_day_plan_expires_and_sends_ist_expiry_notice(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_exp.db")
    replies: list[tuple[str, str, dict | None]] = []
    now_holder = [datetime(2026, 12, 5, 17, 10, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        clock=lambda: now_holder[0],
    )

    # 1. Verify Free Trial 30 Days is first in Normal menu (no 10 Min Test Pass)
    assert responder.handle_update(
        {
            "update_id": 200,
            "message": {"chat": {"id": 333222111, "type": "private", "first_name": "Tester"}, "text": "/start"},
        }
    )
    rows = replies[-1][2]["inline_keyboard"]
    assert rows[0][0]["callback_data"] == "buy:plan_early_bird"
    assert all(btn.get("callback_data") != "buy:plan_test_10m" for row in rows for btn in row)

    # 2. Activate 7-day plan -> expires at now + 7 days
    sub = store.activate_subscription("333222111", "plan_7d", provider_charge_id="UTR7DAY", now=now_holder[0])
    assert sub.subscription_expires_at == now_holder[0] + timedelta(days=7)

    sent_chat_ids: list[str] = []
    sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="5064954706",
        transport=lambda _u, p, _t: (sent_chat_ids.append(json.loads(p.decode())["chat_id"]), 200)[1],
        extra_chat_ids_provider=lambda: store.list_active_chat_ids(now=now_holder[0]),
    )
    notif = Notification(
        notification_id="n_7d_1",
        notification_type=NotificationType.DECISION_ALERT,
        severity=NotificationSeverity.INFO,
        title="ACCEPT TRADE ACTIVE: ITC",
        message="Direction: SHORT",
        timestamp=datetime.now(timezone.utc),
        metadata={"telegram": True},
    )

    # 3. At +6 days -> still active, message IS pushed
    now_holder[0] += timedelta(days=6)
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706", "333222111"]

    # 4. At +7 days 5 seconds -> expired, message is NOT pushed, and auto-expiry notice sends with IST details
    now_holder[0] += timedelta(days=1, seconds=5)
    notified_expired = responder.notify_expired_subscriptions()
    assert notified_expired == ["333222111"]
    assert "Your Subscription Has Expired" in replies[-1][1]
    assert "7 Days Trial Pass" in replies[-1][1]
    assert "IST" in replies[-1][1]
    assert "UTC" not in replies[-1][1]
    assert len(replies[-1][2]["inline_keyboard"]) == 4

    # Calling notify_expired_subscriptions() again does NOT duplicate the expiry message
    assert responder.notify_expired_subscriptions() == []

    sent_chat_ids.clear()
    assert sink.deliver(notif) is True
    assert sent_chat_ids == ["5064954706"]


def test_pre_expiry_reminders_5d_1d_and_2h_countdown_timer(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_rem.db")
    replies: list[tuple[str, str, dict | None]] = []
    now_holder = [datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)]

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        clock=lambda: now_holder[0],
    )

    # Activate 1-month (30-day) plan -> expires Dec 31 10:00 UTC
    store.activate_subscription("888777666", "plan_1m", now=now_holder[0])
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 4.5 days left -> sends 5-day reminder once
    now_holder[0] = datetime(2026, 12, 27, 0, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "5d")]
    assert "4 Days Left" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 20 hours left -> sends 1-day reminder once
    now_holder[0] = datetime(2026, 12, 30, 14, 0, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "1d")]
    assert "1 Day" in replies[-1][1]
    assert responder.check_and_send_expiry_reminders() == []

    # Jump to 1h 45m left -> sends 2-hour live countdown timer
    now_holder[0] = datetime(2026, 12, 31, 8, 15, tzinfo=timezone.utc)
    assert responder.check_and_send_expiry_reminders() == [("888777666", "2h")]
    assert "Live Timer" in replies[-1][1]
    assert "01h 45m 00s" in replies[-1][1]
    assert "IST" in replies[-1][1]


def test_force_join_channel_verification_and_skip_if_already_joined(tmp_path) -> None:
    store = TelegramSubscriberStore(db_path=tmp_path / "subs_fj.db")
    replies: list[tuple[str, str, dict | None]] = []
    joined_users: set[str] = {"111222333"}

    responder = TelegramBotResponder(
        bot_token="123456:ABC",
        subscriber_store=store,
        send_fn=lambda cid, txt, rm=None: (replies.append((cid, txt, dict(rm) if rm else None)), True)[1],
        api_fn=lambda _m, _b: True,
        admin_chat_ids={"5064954706"},
        force_join_channel="@trade_withai",
        channel_url="https://t.me/trade_withai",
        channel_member_fn=lambda _ch, uid: uid in joined_users,
    )

    # 1. User who ALREADY joined -> skips Force Join and sees subscription menu immediately
    assert responder.handle_update(
        {
            "update_id": 300,
            "message": {"chat": {"id": 111222333, "type": "private", "first_name": "JoinedUser"}, "text": "/start"},
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]

    # 2. User who has NOT joined -> sees Force Join screen with Join Channel + I Have Joined
    assert responder.handle_update(
        {
            "update_id": 301,
            "message": {"chat": {"id": 444555666, "type": "private", "first_name": "NewUser"}, "text": "/start"},
        }
    )
    assert "Channel Access Required" in replies[-1][1]
    kb = replies[-1][2]["inline_keyboard"]
    assert kb[0][0]["url"] == "https://t.me/trade_withai"
    assert kb[1][0]["callback_data"] == "verify_channel_join"

    # Clicking "I Have Joined" before actually joining -> stays blocked
    assert responder.handle_update(
        {
            "update_id": 302,
            "callback_query": {
                "id": "cq_fj_1",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Channel Access Required" in replies[-1][1]

    # User joins channel -> clicks "I Have Joined" -> subscription menu unlocked
    joined_users.add("444555666")
    assert responder.handle_update(
        {
            "update_id": 303,
            "callback_query": {
                "id": "cq_fj_2",
                "data": "verify_channel_join",
                "from": {"id": 444555666},
                "message": {"chat": {"id": 444555666, "type": "private"}},
            },
        }
    )
    assert "Choose a subscription plan" in replies[-1][1]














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


def test_anti_chase_and_nifty_resistance_guard_blocks_overextended_entries(tmp_path) -> None:
    from desktop.accept_trade_notifier import (
        AcceptTradeNotifier,
        evaluate_entry_quality_guard,
        is_best_trade_quality,
    )
    from jarvis.tasks.journal import TaskJournal
    from jarvis.tasks.notifications import NotificationManager

    # 1. Vertical 5-bar rally +1.5% above VWAP (like 10:20 EICHERMOT chase) must be blocked
    extended_candles = [
        {"open": 8050, "high": 8070, "low": 8045, "close": 8065, "volume": 1000},
        {"open": 8065, "high": 8095, "low": 8060, "close": 8090, "volume": 1200},
        {"open": 8090, "high": 8125, "low": 8088, "close": 8120, "volume": 1500},
        {"open": 8120, "high": 8155, "low": 8118, "close": 8150, "volume": 1700},
        {"open": 8150, "high": 8192, "low": 8148, "close": 8188, "volume": 2200},
    ]
    ext_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 8187.90,
        "stop_loss": 8138.75,
        "target_1": 8237.05,
        "target_2": 8286.20,
        "price": 8187.90,
        "rvol": 1.62,
    }
    ok_vwap, reason_vwap = evaluate_entry_quality_guard(ext_setup, sym_candles=extended_candles)
    assert ok_vwap is False
    assert reason_vwap is not None
    assert is_best_trade_quality(ext_setup, sym_candles=extended_candles) is False

    # 2. Normal pullback-retest candle near VWAP should PASS when NIFTY is not blocked
    pullback_candles = [
        {"open": 8140, "high": 8175, "low": 8135, "close": 8170, "volume": 1500},
        {"open": 8170, "high": 8176, "low": 8152, "close": 8156, "volume": 900},
        {"open": 8156, "high": 8168, "low": 8153, "close": 8164, "volume": 1300},
        {"open": 8164, "high": 8174, "low": 8160, "close": 8172, "volume": 1700},
    ]
    pullback_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 8172.00,
        "stop_loss": 8148.00,
        "target_1": 8196.00,
        "target_2": 8220.00,
        "price": 8172.00,
        "rvol": 1.50,
    }
    assert is_best_trade_quality(pullback_setup, sym_candles=pullback_candles) is True

    # 3. Same pullback setup suppressed by AcceptTradeNotifier when NIFTY 50 presses into ceiling resistance
    nifty_at_res = [
        {"open": 25680, "high": 25700, "low": 25675, "close": 25695},
        {"open": 25695, "high": 25725, "low": 25690, "close": 25720},
        {"open": 25720, "high": 25750, "low": 25715, "close": 25745},
        {"open": 25745, "high": 25770, "low": 25740, "close": 25768},
        {"open": 25768, "high": 25800, "low": 25765, "close": 25792},
        {"open": 25792, "high": 25798, "low": 25780, "close": 25788},
        {"open": 25788, "high": 25796, "low": 25782, "close": 25790},
        {"open": 25790, "high": 25799, "low": 25785, "close": 25795},
    ]
    mgr = NotificationManager()
    notifier = AcceptTradeNotifier(mgr, strict_quality_gate=True)
    emitted = notifier.process_market_state(
        {
            "multi_trade_setups": {"EICHERMOT": pullback_setup},
        },
        charts={"EICHERMOT": pullback_candles, "NIFTY 50": nifty_at_res},
    )
    assert emitted == []

    # 4. Verify TaskJournal does not leak SQLite file descriptors across repeated claim polling
    j = TaskJournal(tmp_path / "tasks.db")
    for _ in range(40):
        j.claim_due_tasks_with_lease(limit=2)


def test_dec07_eichermot_spike_and_tcs_chop_are_blocked() -> None:
    from desktop.accept_trade_notifier import (
        evaluate_entry_quality_guard,
        is_best_trade_quality,
    )

    # Actual Dec 7 10:05-10:20 EICHERMOT 4-bar +0.725% vertical chase must be blocked
    eicher_dec07 = [
        {"open": 8131.5, "high": 8149.0, "low": 8123.0, "close": 8142.5, "volume": 3274},
        {"open": 8142.5, "high": 8149.5, "low": 8142.5, "close": 8145.5, "volume": 4683},
        {"open": 8149.0, "high": 8160.0, "low": 8147.5, "close": 8155.0, "volume": 4321},
        {"open": 8156.0, "high": 8199.0, "low": 8151.5, "close": 8190.5, "volume": 12384},
    ]
    eicher_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED",
        "entry": 8187.90,
        "stop_loss": 8138.75,
        "target_1": 8237.05,
        "target_2": 8286.20,
        "price": 8187.90,
        "rvol": 1.62,
    }
    ok_eicher, _ = evaluate_entry_quality_guard(eicher_setup, sym_candles=eicher_dec07)
    assert ok_eicher is False
    assert is_best_trade_quality(eicher_setup, sym_candles=eicher_dec07) is False

    # 2-bar >= 0.80% vertical spike must also be blocked
    two_bar_spike = [
        {"open": 8120.0, "high": 8125.0, "low": 8115.0, "close": 8118.0, "volume": 2000},
        {"open": 8118.0, "high": 8160.0, "low": 8118.0, "close": 8155.0, "volume": 6000},
        {"open": 8155.0, "high": 8195.0, "low": 8153.0, "close": 8190.0, "volume": 9000},
    ]
    ok_2bar, _ = evaluate_entry_quality_guard(eicher_setup, sym_candles=two_bar_spike)
    assert ok_2bar is False

    # Adverse NIFTY / sector regime metadata must block LONG
    adverse_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED",
        "entry": 8172.0,
        "stop_loss": 8148.0,
        "target_1": 8196.0,
        "target_2": 8220.0,
        "price": 8172.0,
        "rvol": 1.50,
        "nifty_trend": "BEARISH_PULLBACK",
    }
    ok_regime, _ = evaluate_entry_quality_guard(adverse_setup)
    assert ok_regime is False

    # RANGE_BOUND + low RVOL (like Dec 7 TCS 1.16x) must not qualify as BEST TRADE
    tcs_chop_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED",
        "entry": 2645.68,
        "stop_loss": 2629.80,
        "target_1": 2661.56,
        "target_2": 2677.44,
        "price": 2645.68,
        "rvol": 1.16,
        "market_regime": "RANGE_BOUND",
    }
    assert is_best_trade_quality(tcs_chop_setup) is False

    # NIFTY 50 two consecutive red bars rejecting intraday high (11:15-11:25 pattern) blocks LONG
    nifty_two_red = [
        {"open": 25700, "high": 25720, "low": 25695, "close": 25715},
        {"open": 25715, "high": 25740, "low": 25710, "close": 25735},
        {"open": 25735, "high": 25760, "low": 25730, "close": 25755},
        {"open": 25755, "high": 25780, "low": 25750, "close": 25775},
        {"open": 25775, "high": 25794.55, "low": 25770, "close": 25786.75},
        {"open": 25786.55, "high": 25788.75, "low": 25768.0, "close": 25768.80},
        {"open": 25768.80, "high": 25771.00, "low": 25752.75, "close": 25754.45},
        {"open": 25754.45, "high": 25756.00, "low": 25740.00, "close": 25745.00},
    ]
    ok_nifty, _ = evaluate_entry_quality_guard(
        {
            "direction": "LONG",
            "setup_status": "CONFIRMED",
            "entry": 2645.0,
            "stop_loss": 2630.0,
            "target_1": 2660.0,
            "target_2": 2675.0,
            "price": 2645.0,
            "rvol": 1.5,
        },
        nifty_candles=nifty_two_red,
    )
    assert ok_nifty is False


def test_channel_engagement_sarcasm_gif_poll_and_closing_wrap(tmp_path) -> None:
    calls: list[tuple[str, dict]] = []
    photo_calls: list[tuple[str, bytes, str]] = []

    def fake_transport(url: str, payload: bytes, _t: float) -> int:
        calls.append((url.rsplit("/", 1)[-1], json.loads(payload.decode("utf-8"))))
        return 200

    def fake_photo_transport(url: str, body: bytes, content_type: str, _t: float) -> int:
        photo_calls.append((url.rsplit("/", 1)[-1], body, content_type))
        return 200

    def fake_http_get(url: str) -> bytes:
        if "reddit.com" in url:
            return json.dumps(
                {
                    "data": {
                        "children": [
                            {
                                "data": {
                                    "title": "Trader brought a ladder to reach the resistance level!",
                                    "url": "https://example.com/ladder_post",
                                }
                            },
                            {
                                "data": {
                                    "title": "Waiting for volume like...",
                                    "url": "https://example.com/wait.gif",
                                }
                            },
                        ]
                    }
                }
            ).encode()
        return b"{}"

    tg_sink = TelegramBotSink(
        bot_token="123456:ABC",
        chat_id="@trade_withai",
        transport=fake_transport,
        photo_transport=fake_photo_transport,
    )
    mgr = NotificationManager(sinks=[tg_sink])
    mono_now = [1000.0]
    hist_path = tmp_path / "engage.json"
    notifier = AcceptTradeNotifier(
        mgr,
        engagement_interval_seconds=2100.0,
        engagement_history_path=hist_path,
        http_get=fake_http_get,
        clock=lambda: mono_now[0],
    )
    market_state = {
        "market_session": "LIVE_MARKET_OPEN",
        "multi_trade_setups": {
            "HDFCBANK": {"setup_status": "DIRECTIONAL_BIAS_ONLY", "rvol": 0.24},
            "EICHERMOT": {"setup_status": "ENTRY_BLOCKED_BY_SUPPORT", "rvol": 0.34, "direction": "LONG", "last_price": 8256.5},
        },
    }
    sample_charts = {
        "EICHERMOT": [
            {"timestamp": "2026-12-15T09:15:00+05:30", "open": 8240.0, "high": 8255.0, "low": 8235.0, "close": 8250.0, "volume": 12000},
            {"timestamp": "2026-12-15T09:20:00+05:30", "open": 8250.0, "high": 8262.0, "low": 8248.0, "close": 8256.5, "volume": 15000},
            {"timestamp": "2026-12-15T09:25:00+05:30", "open": 8256.5, "high": 8265.0, "low": 8252.0, "close": 8260.0, "volume": 18000},
        ]
    }
    ist_10am = datetime(2026, 12, 15, 10, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    # Morning update sent once, and persisted across server restart
    m1 = notifier.emit_morning_update_if_due(market_state, charts=sample_charts, now_ist=ist_10am)
    assert m1 is not None
    assert len(photo_calls) == 1 and photo_calls[-1][0] == "sendPhoto"
    assert b"\x89PNG" in photo_calls[-1][1]
    notifier_restarted = AcceptTradeNotifier(
        mgr,
        engagement_interval_seconds=2100.0,
        engagement_history_path=hist_path,
        http_get=fake_http_get,
        clock=lambda: mono_now[0],
    )
    assert notifier_restarted.emit_morning_update_if_due(market_state, charts=sample_charts, now_ist=ist_10am) is None

    # First engagement call initializes activity baseline without spamming immediately
    assert notifier.emit_channel_engagement_if_due(market_state, now_ist=ist_10am, charts=sample_charts) is None

    sample_today_trades = [
        {"symbol": "GRASIM", "direction": "LONG", "outcome": "OPEN", "accepted_at": "2026-12-15T09:40:00+05:30"},
    ]

    # After 35 mins -> Slot 0: Live internet trading joke + radar + live chart PNG proof + today's actual trades
    mono_now[0] += 2105.0
    n0 = notifier.emit_channel_engagement_if_due(
        market_state,
        now_ist=ist_10am + timedelta(minutes=35),
        charts=sample_charts,
        today_trades=sample_today_trades,
    )
    assert n0 is not None and photo_calls[-1][0] == "sendPhoto"
    assert b"\x89PNG" in photo_calls[-1][1]
    assert "resistance level" in n0.message
    assert "EICHERMOT" in n0.message
    assert "Today's Actual Trades (1): GRASIM (LONG · OPEN)" in n0.message

    # After another 35 mins -> Slot 1: Live internet trading meme GIF (sendAnimation)
    mono_now[0] += 2105.0
    n1 = notifier.emit_channel_engagement_if_due(market_state, now_ist=ist_10am + timedelta(minutes=70), charts=sample_charts)
    assert n1 is not None and calls[-1][0] == "sendAnimation"
    assert calls[-1][1]["animation"] == "https://example.com/wait.gif"

    # After another 35 mins -> Slot 2: Interactive Telegram Poll (sendPoll)
    mono_now[0] += 2105.0
    n2 = notifier.emit_channel_engagement_if_due(market_state, now_ist=ist_10am + timedelta(minutes=105), charts=sample_charts)
    assert n2 is not None and calls[-1][0] == "sendPoll"
    assert len(calls[-1][1]["options"]) == 4

    # Closing bell wrap-up (15:25 IST)
    ist_close = datetime(2026, 12, 15, 15, 25, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    n_close = notifier.emit_channel_engagement_if_due(
        market_state,
        now_ist=ist_close,
        charts=sample_charts,
        today_trades=sample_today_trades,
    )
    assert n_close is not None and "CLOSING BELL" in n_close.title
    assert "Today's Actual Trades (1): GRASIM (LONG · OPEN)" in n_close.message
    notifier_after_close = AcceptTradeNotifier(
        mgr,
        engagement_interval_seconds=2100.0,
        engagement_history_path=hist_path,
        http_get=fake_http_get,
        clock=lambda: mono_now[0],
    )
    assert notifier_after_close.emit_channel_engagement_if_due(market_state, now_ist=ist_close, charts=sample_charts) is None



def test_dec08_tcs_vwap_extended_alert_blocked_by_default_strict_gate() -> None:
    from desktop.accept_trade_notifier import AcceptTradeNotifier, evaluate_entry_quality_guard
    from jarvis.tasks.notifications import NotificationManager

    # Multi-day candles where yesterday's close was ~2600 and today's intraday VWAP is ~2661
    multi_day_tcs = [
        {"timestamp": "2026-12-07T15:20:00+05:30", "open": 2595, "high": 2605, "low": 2590, "close": 2600, "volume": 500000},
        {"timestamp": "2026-12-08T09:15:00+05:30", "open": 2630, "high": 2645, "low": 2628, "close": 2642, "volume": 100000},
        {"timestamp": "2026-12-08T10:00:00+05:30", "open": 2665, "high": 2668, "low": 2655, "close": 2660, "volume": 100000},
        {"timestamp": "2026-12-08T11:25:00+05:30", "open": 2697, "high": 2702.8, "low": 2695.5, "close": 2701.0, "volume": 103106},
    ]
    tcs_dec08_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 2694.35,
        "stop_loss": 2678.18,
        "target_1": 2710.52,
        "target_2": 2726.69,
        "price": 2701.0,
        "rvol": 1.37,
    }
    ok_vwap, reason = evaluate_entry_quality_guard(tcs_dec08_setup, sym_candles=multi_day_tcs)
    assert ok_vwap is False
    assert "VWAP" in (reason or "")

    # Default AcceptTradeNotifier (strict_quality_gate=True) must NOT emit this alert
    notifier = AcceptTradeNotifier(NotificationManager())
    emitted = notifier.process_market_state(
        {"multi_trade_setups": {"TCS": tcs_dec08_setup}},
        charts={"TCS": multi_day_tcs},
    )
    assert emitted == []


def test_scalp_1_to_1_setup_emits_with_caution_warning() -> None:
    from desktop.accept_trade_notifier import AcceptTradeNotifier
    from jarvis.tasks.notifications import NotificationManager

    scalp_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 2700.0,
        "stop_loss": 2685.0,
        "target_1": 2716.0,
        "target_2": 2716.0,
        "risk_reward": 1.07,
        "price": 2700.0,
        "rvol": 1.15,
    }
    notifier = AcceptTradeNotifier(NotificationManager())
    emitted = notifier.process_market_state({"multi_trade_setups": {"TCS": scalp_setup}})
    assert len(emitted) == 1
    assert "SCALPING / SMALL MOVE — BE CAREFUL" in emitted[0].message
    assert "⚡ SCALP" in emitted[0].message
    assert "BEST TRADE" not in emitted[0].message


def test_order_flow_absorption_blocks_adverse_long_and_scores_tick_delta() -> None:
    from desktop.accept_trade_notifier import evaluate_entry_quality_guard
    from trading.market_structure.order_flow import compute_tick_order_flow, evaluate_order_flow_alignment

    # Selling absorption on trigger bar (high upper wick, close near low -> CLV <= -0.35)
    absorption_candles = [
        {"open": 2700, "high": 2705, "low": 2698, "close": 2703, "volume": 1000},
        {"open": 2703, "high": 2720, "low": 2700, "close": 2702, "volume": 5000},
    ]
    setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 2702.0,
        "stop_loss": 2688.0,
        "target_1": 2716.0,
        "target_2": 2730.0,
        "price": 2702.0,
        "rvol": 1.30,
    }
    ok_of, reason_of = evaluate_entry_quality_guard(setup, sym_candles=absorption_candles)
    assert ok_of is False
    assert "Order-flow" in (reason_of or "")

    # Tick-rule order flow detects net buying vs net selling ticks
    buy_ticks = [
        {"price": 100.0, "volume": 10},
        {"price": 100.2, "volume": 50},
        {"price": 100.5, "volume": 80},
        {"price": 100.4, "volume": 10},
        {"price": 100.8, "volume": 60},
    ]
    tick_snap = compute_tick_order_flow(buy_ticks)
    assert tick_snap is not None
    assert tick_snap.source == "TICK_RULE"
    assert tick_snap.bias == "BUY_PRESSURE"
    ok_tick, _, _ = evaluate_order_flow_alignment("LONG", ticks=buy_ticks)
    assert ok_tick is True


def test_dec17_grasim_and_bajaj_auto_bottom_shorts_are_blocked() -> None:
    from desktop.accept_trade_notifier import evaluate_entry_quality_guard

    # NIFTY 50 rallying from 25,460 low to 25,630 uptrend -> SHORT must be blocked
    nifty_uptrend = [
        {"open": 25465, "high": 25480, "low": 25460, "close": 25475},
        {"open": 25475, "high": 25510, "low": 25470, "close": 25505},
        {"open": 25505, "high": 25540, "low": 25500, "close": 25535},
        {"open": 25535, "high": 25565, "low": 25530, "close": 25560},
        {"open": 25560, "high": 25590, "low": 25555, "close": 25585},
        {"open": 25585, "high": 25610, "low": 25580, "close": 25605},
        {"open": 25605, "high": 25625, "low": 25600, "close": 25620},
        {"open": 25620, "high": 25635, "low": 25615, "close": 25630},
    ]
    grasim_setup = {
        "direction": "SHORT",
        "setup_status": "CONFIRMED",
        "entry": 3082.24,
        "stop_loss": 3100.72,
        "target_1": 3063.76,
        "target_2": 3045.28,
        "price": 3082.24,
        "rvol": 1.46,
    }
    ok_nifty, reason_nifty = evaluate_entry_quality_guard(grasim_setup, nifty_candles=nifty_uptrend)
    assert ok_nifty is False
    assert "uptrend" in (reason_nifty or "").lower()

    # Even without NIFTY candles, GRASIM exhausted at day-low (3150 -> 3080) must be blocked
    grasim_bars = [
        {"timestamp": f"2026-12-17T09:{15 + i * 5:02d}:00+05:30", "open": 3150 - i * 7, "high": 3152 - i * 7, "low": 3142 - i * 7, "close": 3144 - i * 7, "volume": 10000}
        for i in range(7)
    ] + [
        {"timestamp": "2026-12-17T11:15:00+05:30", "open": 3095, "high": 3102, "low": 3094, "close": 3100, "volume": 8000},
        {"timestamp": "2026-12-17T11:20:00+05:30", "open": 3100, "high": 3101, "low": 3088, "close": 3090, "volume": 11000},
        {"timestamp": "2026-12-17T11:25:00+05:30", "open": 3090, "high": 3091, "low": 3078, "close": 3082, "volume": 14600},
    ]
    ok_exh, reason_exh = evaluate_entry_quality_guard(grasim_setup, sym_candles=grasim_bars)
    assert ok_exh is False
    assert "intraday low" in (reason_exh or "").lower() or "vwap" in (reason_exh or "").lower()


def test_flexible_0_5r_scalp_target_is_accepted_with_warning() -> None:
    from desktop.accept_trade_notifier import AcceptTradeNotifier
    from jarvis.tasks.notifications import NotificationManager

    flex_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED SETUP",
        "entry": 1000.0,
        "stop_loss": 985.0,
        "target_1": 1009.0,  # 0.60R quick scalp target
        "target_2": 1009.0,
        "risk_reward": 0.60,
        "price": 1000.0,
        "rvol": 1.10,
    }
    emitted = AcceptTradeNotifier(NotificationManager()).process_market_state({"multi_trade_setups": {"INFY": flex_setup}})
    assert len(emitted) == 1
    assert "⚡ SCALP" in emitted[0].message
    assert "SCALPING / SMALL MOVE — BE CAREFUL" in emitted[0].message


def test_dec18_opening_bell_wipro_and_tight_sl_are_blocked() -> None:
    from desktop.accept_trade_notifier import evaluate_entry_quality_guard

    # 1. 09:15 IST opening-bell candle (WIPRO / AXISBANK trap) must be blocked before 09:30 IST
    wipro_open = {
        "direction": "SHORT",
        "setup_status": "CONFIRMED",
        "entry": 186.49,
        "stop_loss": 187.31,
        "target_1": 185.54,
        "target_2": 185.23,
        "price": 186.49,
        "rvol": 5.21,
        "candle_timestamp": "2026-12-18T09:15:00+05:30",
    }
    ok_open, reason_open = evaluate_entry_quality_guard(wipro_open)
    assert ok_open is False
    assert "09:30" in (reason_open or "")

    # 2. Tight SL (< 0.20%) or giant whip candle (> 2.2x risk) must be blocked even after 09:30 IST
    tight_sl = {
        "direction": "SHORT",
        "setup_status": "CONFIRMED",
        "entry": 1420.0,
        "stop_loss": 1422.0,  # 0.14% < 0.20%
        "target_1": 1414.0,
        "price": 1420.0,
        "candle_timestamp": "2026-12-18T09:35:00+05:30",
    }
    ok_tight, _ = evaluate_entry_quality_guard(tight_sl)
    assert ok_tight is False


def test_liquidity_sweep_context_blocks_traps_and_protects_sl() -> None:
    from desktop.accept_trade_notifier import evaluate_entry_quality_guard

    # 1. Bearish liquidity sweep above 1020.0 (bull trap) must block LONG
    bear_sweep_bars = [
        {"open": 1005.0, "high": 1012.0, "low": 1002.0, "close": 1010.0, "volume": 1000},
        {"open": 1010.0, "high": 1016.0, "low": 1008.0, "close": 1014.0, "volume": 1050},
        {"open": 1014.0, "high": 1020.0, "low": 1012.0, "close": 1018.0, "volume": 1100},
        {"open": 1018.0, "high": 1019.0, "low": 1013.0, "close": 1015.0, "volume": 950},
        {"open": 1015.0, "high": 1018.0, "low": 1012.0, "close": 1016.0, "volume": 900},
        # Sweep above 1020.0 to 1028.0 then reject back to 1017.0 (long upper wick)
        {"open": 1016.0, "high": 1028.0, "low": 1015.0, "close": 1017.0, "volume": 2400},
    ]
    long_setup = {
        "direction": "LONG",
        "setup_status": "CONFIRMED",
        "entry": 1017.0,
        "stop_loss": 1010.0,
        "target_1": 1031.0,
        "price": 1017.0,
        "vwap": 1015.0,
        "candle_timestamp": "2026-12-18T10:15:00+05:30",
    }
    ok_trap, reason_trap = evaluate_entry_quality_guard(long_setup, sym_candles=bear_sweep_bars)
    assert ok_trap is False
    assert "sweep" in (reason_trap or "").lower()

    # 2. Bullish liquidity sweep below 990.0 and reclaim -> LONG allowed if SL below 990.0, blocked if SL above 990.0
    bull_sweep_bars = [
        {"open": 1000.0, "high": 1004.0, "low": 994.0, "close": 996.0, "volume": 1000},
        {"open": 996.0, "high": 999.0, "low": 991.0, "close": 993.0, "volume": 1000},
        {"open": 993.0, "high": 996.0, "low": 990.0, "close": 992.0, "volume": 1100},
        {"open": 992.0, "high": 995.0, "low": 990.5, "close": 994.0, "volume": 950},
        {"open": 994.0, "high": 996.0, "low": 991.0, "close": 993.0, "volume": 900},
        # Sweep below 990.0 to 983.0 and reclaim back to 994.0 (long lower wick + buying pressure)
        {"open": 993.0, "high": 995.0, "low": 983.0, "close": 994.0, "volume": 2500},
    ]
    safe_long = {
        "direction": "LONG",
        "setup_status": "CONFIRMED",
        "entry": 994.0,
        "stop_loss": 982.0,
        "target_1": 1012.0,
        "price": 994.0,
        "vwap": 993.0,
        "candle_timestamp": "2026-12-18T10:20:00+05:30",
    }
    ok_safe, reason_safe = evaluate_entry_quality_guard(safe_long, sym_candles=bull_sweep_bars)
    assert ok_safe is True, reason_safe

    tight_sweep_sl = dict(safe_long, entry=1000.0, price=1000.0, stop_loss=992.0)
    ok_tight_sweep, reason_tight_sweep = evaluate_entry_quality_guard(tight_sweep_sl, sym_candles=bull_sweep_bars)
    assert ok_tight_sweep is False
    assert "swept liquidity" in (reason_tight_sweep or "").lower()


def test_channel_engagement_and_morning_silent_on_holiday_weekend_and_stale(tmp_path) -> None:
    calls: list[tuple[str, dict]] = []

    def fake_transport(url: str, payload: bytes, _t: float) -> int:
        calls.append((url.rsplit("/", 1)[-1], json.loads(payload.decode("utf-8"))))
        return 200

    tg_sink = TelegramBotSink(bot_token="123456:ABC", chat_id="@trade_withai", transport=fake_transport)
    mgr = NotificationManager(sinks=[tg_sink])
    mono_now = [1000.0]
    notifier = AcceptTradeNotifier(
        mgr,
        engagement_interval_seconds=2100.0,
        engagement_history_path=tmp_path / "engage.json",
        clock=lambda: mono_now[0],
    )
    # Even if market_state falsely says LIVE_MARKET_OPEN, Christmas (2026-12-25) & Saturday (2026-12-26) stay silent
    stale_open = {"market_session": "LIVE_MARKET_OPEN", "multi_trade_setups": {"ADANIPORTS": {"setup_status": "ENTRY_BLOCKED_BY_SUPPORT", "rvol": 1.77}}}
    ist_xmas = datetime(2026, 12, 25, 10, 8, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    ist_sat = datetime(2026, 12, 26, 10, 8, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    ist_xmas_close = datetime(2026, 12, 25, 15, 25, tzinfo=timezone(timedelta(hours=5, minutes=30)))

    assert notifier.emit_morning_update_if_due(stale_open, now_ist=ist_xmas) is None
    assert notifier.emit_channel_engagement_if_due(stale_open, now_ist=ist_xmas) is None
    mono_now[0] += 3000.0
    assert notifier.emit_channel_engagement_if_due(stale_open, now_ist=ist_xmas) is None
    assert notifier.emit_channel_engagement_if_due(stale_open, now_ist=ist_xmas_close) is None
    assert notifier.emit_morning_update_if_due(stale_open, now_ist=ist_sat) is None
    assert notifier.emit_channel_engagement_if_due(stale_open, now_ist=ist_sat) is None

    # Normal trading day (2026-12-15 Tue) with STALE freshness must also stay silent
    ist_tue = datetime(2026, 12, 15, 10, 8, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert notifier.emit_morning_update_if_due({"market_session": "LIVE_MARKET_OPEN", "freshness_state": "STALE"}, now_ist=ist_tue) is None
    assert notifier.emit_channel_engagement_if_due({"market_session": "LIVE_MARKET_OPEN", "freshness_state": "STALE"}, now_ist=ist_tue) is None
    assert calls == []
