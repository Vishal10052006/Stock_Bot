"""Tests for Controlled Observation Session Lifecycle & Scheduler Subsystem."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
import pytest

from trading.observation.contracts import SessionQualificationStatus
from trading.observation.session_scheduler import (
    IST,
    MarketWindowStatus,
    ObservationSessionScheduler,
    ScheduledSessionRecord,
    SessionLifecycleState,
)


class TestSessionScheduler:
    def test_idempotent_session_scheduling(self, tmp_path: Path) -> None:
        """Scheduling a session for the same date returns the existing record."""
        store = tmp_path / "scheduler_state.json"
        scheduler = ObservationSessionScheduler(storage_path=store)

        s_date = date(2026, 11, 2)
        rec1 = scheduler.schedule_session(s_date)
        assert rec1.session_id == "SESSION-20261102-STAGE-B"
        assert rec1.lifecycle_state == SessionLifecycleState.PENDING

        rec2 = scheduler.schedule_session(s_date)
        assert rec1 == rec2

    def test_preflight_udapi1221_blocks_session(self, tmp_path: Path) -> None:
        """Preflight failing with UDAPI1221 transitions cleanly to BLOCKED with operator guidance."""
        store = tmp_path / "scheduler_state.json"
        scheduler = ObservationSessionScheduler(storage_path=store)

        s_date = date(2026, 11, 2)
        rec = scheduler.schedule_session(s_date)
        scheduler.transition_to_preflight(rec.session_id)

        blocked_rec = scheduler.record_preflight_result(
            rec.session_id,
            passed=False,
            blockers=["UDAPI1221: Static IP allowlist restriction"],
            is_udapi1221=True,
        )
        assert blocked_rec.lifecycle_state == SessionLifecycleState.BLOCKED
        assert blocked_rec.qualification_status == SessionQualificationStatus.BLOCKED
        assert "Developer Console" in str(blocked_rec.operator_action_required)

    def test_session_completion_idempotency(self, tmp_path: Path) -> None:
        """Session completion records terminal state and end timestamp."""
        store = tmp_path / "scheduler_state.json"
        scheduler = ObservationSessionScheduler(storage_path=store)

        s_date = date(2026, 10, 28)
        rec = scheduler.schedule_session(s_date)
        scheduler.transition_to_preflight(rec.session_id)
        scheduler.record_preflight_result(rec.session_id, passed=True)

        comp = scheduler.complete_session(
            rec.session_id,
            received_bars=375,
            qualification_status=SessionQualificationStatus.QUALIFIED,
            qualification_reason="Full 375 bars collected; qualified",
        )
        assert comp.lifecycle_state == SessionLifecycleState.COMPLETED
        assert comp.qualification_status == SessionQualificationStatus.QUALIFIED
        assert comp.end_time is not None

    def test_market_window_detection(self, tmp_path: Path) -> None:
        """Calendar checks distinguish open hours, pre/post-market, weekends, and holidays."""
        scheduler = ObservationSessionScheduler(storage_path=tmp_path / "sched.json")

        # Wednesday, Oct 28, 2026 at 10:30 IST (Open)
        t_open = datetime(2026, 10, 28, 10, 30, tzinfo=IST)
        st_open, _ = scheduler.inspect_market_window(t_open)
        assert st_open == MarketWindowStatus.OPEN

        # Wednesday, Oct 28, 2026 at 08:30 IST (Pre-Market)
        t_pre = datetime(2026, 10, 28, 8, 30, tzinfo=IST)
        st_pre, _ = scheduler.inspect_market_window(t_pre)
        assert st_pre == MarketWindowStatus.PRE_MARKET

        # Wednesday, Oct 28, 2026 at 16:30 IST (Post-Market)
        t_post = datetime(2026, 10, 28, 16, 30, tzinfo=IST)
        st_post, _ = scheduler.inspect_market_window(t_post)
        assert st_post == MarketWindowStatus.POST_MARKET

        # Saturday, Oct 31, 2026 (Weekend)
        t_sat = datetime(2026, 10, 31, 10, 30, tzinfo=IST)
        st_sat, _ = scheduler.inspect_market_window(t_sat)
        assert st_sat == MarketWindowStatus.WEEKEND

        # Holiday: Republic Day (Jan 26, 2026)
        t_hol = datetime(2026, 1, 26, 10, 30, tzinfo=IST)
        st_hol, _ = scheduler.inspect_market_window(t_hol)
        assert st_hol == MarketWindowStatus.HOLIDAY

    def test_state_persistence_and_reload(self, tmp_path: Path) -> None:
        """Scheduler recovers exact session records from disk upon restart."""
        store = tmp_path / "scheduler_state.json"
        sched1 = ObservationSessionScheduler(storage_path=store)
        sched1.schedule_session(date(2026, 11, 2))

        # Re-instantiate
        sched2 = ObservationSessionScheduler(storage_path=store)
        assert "SESSION-20261102-STAGE-B" in sched2._sessions
        assert sched2._sessions["SESSION-20261102-STAGE-B"].lifecycle_state == SessionLifecycleState.PENDING

