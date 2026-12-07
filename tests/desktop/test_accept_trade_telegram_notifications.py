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
