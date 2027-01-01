"""Unit tests for ExecutionRiskWatchdog WS_FEED_STALE Telegram spam guards."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from engine.watchdog import ExecutionRiskWatchdog, WatchdogConfig

IST = ZoneInfo("Asia/Kolkata")


def test_ws_feed_stale_suppressed_off_market_and_startup_grace() -> None:
    alerts: list[str] = []
    mono = [0.0]
    wd = ExecutionRiskWatchdog(
        config=WatchdogConfig(
            ws_stale_warn_sec=30.0,
            ws_alert_startup_grace_sec=60.0,
            ws_stale_alert_cooldown_sec=300.0,
        ),
        on_alert=alerts.append,
        monotonic_fn=lambda: mono[0],
    )

    # 1. Off-market pre-open (09:05 IST on Monday 2026-12-28) -> 0 alerts even past boot grace
    mono[0] = 120.0
    pre_open = datetime(2026, 12, 28, 9, 5, 0, tzinfo=IST)
    wd.record_ws_heartbeat(int((pre_open - timedelta(seconds=90)).timestamp() * 1000))
    for i in range(10):
        dt = pre_open + timedelta(seconds=i)
        wd.evaluate_once(now_dt=dt, now_ms=int(dt.timestamp() * 1000))
    assert alerts == []

    # 2. First minute after 09:15 open (09:15:30 IST) -> still suppressed
    open_grace = datetime(2026, 12, 28, 9, 15, 30, tzinfo=IST)
    wd.evaluate_once(now_dt=open_grace, now_ms=int(open_grace.timestamp() * 1000))
    assert alerts == []

    # 3. NSE holiday (2026-12-25 Christmas at 11:00 IST) -> 0 alerts
    holiday = datetime(2026, 12, 25, 11, 0, 0, tzinfo=IST)
    wd.record_ws_heartbeat(int((holiday - timedelta(seconds=90)).timestamp() * 1000))
    wd.evaluate_once(now_dt=holiday, now_ms=int(holiday.timestamp() * 1000))
    assert alerts == []

    # 4. Weekend (Saturday 2026-12-26 at 11:00 IST) -> 0 alerts
    weekend = datetime(2026, 12, 26, 11, 0, 0, tzinfo=IST)
    wd.record_ws_heartbeat(int((weekend - timedelta(seconds=90)).timestamp() * 1000))
    wd.evaluate_once(now_dt=weekend, now_ms=int(weekend.timestamp() * 1000))
    assert alerts == []

    # 5. Inside regular hours (10:00 IST) but within 60s server boot grace -> 0 alerts
    mono[0] = 30.0
    intraday = datetime(2026, 12, 28, 10, 0, 0, tzinfo=IST)
    wd.record_ws_heartbeat(int((intraday - timedelta(seconds=90)).timestamp() * 1000))
    wd.evaluate_once(now_dt=intraday, now_ms=int(intraday.timestamp() * 1000))
    assert alerts == []


def test_ws_feed_stale_cooldown_300s_and_single_recovery_latch() -> None:
    alerts: list[str] = []
    mono = [0.0]
    wd = ExecutionRiskWatchdog(
        config=WatchdogConfig(
            ws_stale_warn_sec=30.0,
            ws_alert_startup_grace_sec=60.0,
            ws_stale_alert_cooldown_sec=300.0,
        ),
        on_alert=alerts.append,
        monotonic_fn=lambda: mono[0],
    )
    mono[0] = 120.0  # past 60s server boot grace

    t0 = datetime(2026, 12, 28, 10, 0, 0, tzinfo=IST)
    wd.record_ws_heartbeat(int(t0.timestamp() * 1000))

    # Repeated stale ticks for 299s after first alert at +35s -> EXACTLY 1 Telegram alert
    for sec in range(35, 334, 10):
        dt = t0 + timedelta(seconds=sec)
        wd.evaluate_once(now_dt=dt, now_ms=int(dt.timestamp() * 1000))
    assert len(alerts) == 1
    assert alerts[0].startswith("WS_FEED_STALE_35.0s")

    # At +335s (300s elapsed since first alert at +35s) -> 2nd aggregated alert fires with suppressed count
    dt_335 = t0 + timedelta(seconds=335)
    wd.evaluate_once(now_dt=dt_335, now_ms=int(dt_335.timestamp() * 1000))
    assert len(alerts) == 2
    assert alerts[1].startswith("WS_FEED_STALE_335.0s")
    assert "suppressed=" in alerts[1]

    # Fresh ticks resume -> EXACTLY 1 WS_FEED_RECOVERED message, subsequent heartbeats emit 0
    wd.record_ws_heartbeat(int((t0 + timedelta(seconds=340)).timestamp() * 1000))
    wd.record_ws_heartbeat(int((t0 + timedelta(seconds=341)).timestamp() * 1000))
    assert len(alerts) == 3
    assert alerts[2].startswith("WS_FEED_RECOVERED")


def test_ws_feed_stale_does_not_spam_when_lagged_tick_timestamps_arrive_every_second() -> None:
    alerts: list[str] = []
    mono = [0.0]
    wd = ExecutionRiskWatchdog(
        config=WatchdogConfig(
            ws_stale_warn_sec=30.0,
            ws_alert_startup_grace_sec=60.0,
            ws_stale_alert_cooldown_sec=300.0,
        ),
        on_alert=alerts.append,
        monotonic_fn=lambda: mono[0],
    )
    mono[0] = 120.0
    t0 = datetime(2026, 12, 28, 9, 25, 0, tzinfo=IST)
    # Simulate illiquid/lagged ticks whose exchange timestamp is 100s behind wall clock every second
    for sec in range(45):
        dt = t0 + timedelta(seconds=sec)
        eval_ms = int(dt.timestamp() * 1000)
        lagged_tick_ms = int((dt - timedelta(seconds=100 + (sec % 3))).timestamp() * 1000)
        wd.record_ws_heartbeat(lagged_tick_ms)
        wd.evaluate_once(now_dt=dt, now_ms=eval_ms)
    assert len(alerts) == 1
    assert alerts[0].startswith("WS_FEED_STALE_100.0s")
