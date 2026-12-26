"""Phase 1 tests for D5 market-hours compute isolation on the autonomous learning daemon."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from market.data.historical.nse_calendar import NSETradingCalendar
import scripts.run_autonomous_learning_daemon as daemon

_IST = ZoneInfo("Asia/Kolkata")


@pytest.mark.parametrize(
    ("dt", "expected_active"),
    [
        # Thursday 2026-12-24 (regular NSE trading day)
        (datetime(2026, 12, 24, 8, 54, 59, tzinfo=_IST), False),
        (datetime(2026, 12, 24, 8, 55, 0, tzinfo=_IST), True),
        (datetime(2026, 12, 24, 9, 15, 0, tzinfo=_IST), True),
        (datetime(2026, 12, 24, 12, 30, 0, tzinfo=_IST), True),
        (datetime(2026, 12, 24, 15, 39, 59, tzinfo=_IST), True),
        (datetime(2026, 12, 24, 15, 40, 0, tzinfo=_IST), False),
        (datetime(2026, 12, 24, 18, 0, 0, tzinfo=_IST), False),
        # UTC datetime converted to IST (05:00 UTC == 10:30 IST -> blocked)
        (datetime(2026, 12, 24, 5, 0, 0, tzinfo=timezone.utc), True),
        # Weekend (Saturday 2026-12-26 at 11:00 IST -> permitted)
        (datetime(2026, 12, 26, 11, 0, 0, tzinfo=_IST), False),
        # Weekend (Sunday 2026-12-27 at 11:00 IST -> permitted)
        (datetime(2026, 12, 27, 11, 0, 0, tzinfo=_IST), False),
        # NSE Holiday: Christmas 2026-12-25 (Friday) at 11:00 IST -> permitted
        (datetime(2026, 12, 25, 11, 0, 0, tzinfo=_IST), False),
    ],
)
def test_is_nse_market_guard_active_boundaries(dt: datetime, expected_active: bool) -> None:
    cal = NSETradingCalendar()
    active, reason = daemon.is_nse_market_guard_active(dt, calendar=cal)
    assert active is expected_active
    if expected_active:
        assert reason.startswith("NSE_MARKET_HOURS_GUARD_")
    else:
        assert reason in {"NON_TRADING_DAY", "OUTSIDE_MARKET_HOURS"}


def test_daemon_once_skips_during_market_hours_and_runs_after_close(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[bool] = []

    class _DummyLearner:
        def run_cycle(self):
            calls.append(True)
            return {"cycle_count": 1, "best_strategy": {"name": "stub", "composite_score": 1.0}}

    monkeypatch.setattr(daemon, "AutonomousBackgroundLearner", lambda: _DummyLearner())
    monkeypatch.setenv("STOCK_BOT_RUNTIME_DIR", str(tmp_path / "rt"))
    lock_file = tmp_path / "daemon.lock"

    # Inside 08:55-15:40 IST -> skips learning cycle cleanly and records PAUSED_MARKET_HOURS heartbeat
    monkeypatch.setattr(
        daemon,
        "is_nse_market_guard_active",
        lambda *a, **kw: (True, "NSE_MARKET_HOURS_GUARD_2026-12-24"),
    )
    rc_paused = daemon.main(["--once", "--no-notify", "--lock-file", str(lock_file)])
    assert rc_paused == 0
    assert calls == []
    hb = json.loads((tmp_path / "rt" / "heartbeats" / "research_bot.json").read_text(encoding="utf-8"))
    assert hb["claimed_status"] == "PAUSED_MARKET_HOURS"

    # --ignore-market-guard permits execution even if guard reports active
    rc_forced = daemon.main(
        ["--once", "--no-notify", "--ignore-market-guard", "--lock-file", str(lock_file)]
    )
    assert rc_forced == 0
    assert len(calls) == 1

    # Outside market hours -> executes cycle normally
    monkeypatch.setattr(
        daemon,
        "is_nse_market_guard_active",
        lambda *a, **kw: (False, "OUTSIDE_MARKET_HOURS"),
    )
    rc_after = daemon.main(["--once", "--no-notify", "--lock-file", str(lock_file)])
    assert rc_after == 0
    assert len(calls) == 2
