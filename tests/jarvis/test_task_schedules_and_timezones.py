"""Unit and integration tests for TS-04: Schedules, timezones, missed-run policies, and duplicate dispatch prevention."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import zoneinfo
import pytest

from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import MissedRunPolicy, ScheduleRecord, ScheduleType, TaskType
from jarvis.tasks.scheduler_adapter import SchedulerAdapter, compute_next_run


def test_compute_next_run_interval():
    now = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)
    next_run = compute_next_run("300", ScheduleType.INTERVAL, "UTC", now)
    assert next_run == datetime(2026, 10, 26, 10, 5, 0, tzinfo=timezone.utc)


def test_compute_next_run_market_session_ist():
    # Pre-market in IST (09:00 IST = 03:30 UTC)
    # Suppose current time is Monday 2026-10-26 08:00 IST (02:30 UTC)
    ist_tz = zoneinfo.ZoneInfo("Asia/Kolkata")
    now_ist = datetime(2026, 10, 26, 8, 0, 0, tzinfo=ist_tz)
    now_utc = now_ist.astimezone(timezone.utc)

    next_run_utc = compute_next_run("MARKET_OPEN", ScheduleType.MARKET_SESSION, "Asia/Kolkata", now_utc)
    next_run_ist = next_run_utc.astimezone(ist_tz)
    # Should be today at 09:15 IST
    assert next_run_ist.hour == 9
    assert next_run_ist.minute == 15
    assert next_run_ist.day == 26

    # If current time is past 15:30 IST on Friday, next MARKET_OPEN should be next Monday!
    friday_evening = datetime(2026, 10, 30, 18, 0, 0, tzinfo=ist_tz).astimezone(timezone.utc)
    monday_open_utc = compute_next_run("MARKET_OPEN", ScheduleType.MARKET_SESSION, "Asia/Kolkata", friday_evening)
    monday_open_ist = monday_open_utc.astimezone(ist_tz)
    assert monday_open_ist.weekday() == 0  # Monday!
    assert monday_open_ist.hour == 9
    assert monday_open_ist.minute == 15


def test_schedule_lifecycle_and_pause_resume():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "sched.db")
        adapter = SchedulerAdapter(journal=journal)

        # 1. Create schedule
        sched = adapter.create_schedule(
            name="Intraday Scanner",
            task_type=TaskType.MARKET_SCAN,
            expression="300",
            schedule_type=ScheduleType.INTERVAL,
            timezone_str="Asia/Kolkata",
        )
        assert sched.name == "Intraday Scanner"
        assert sched.is_paused is False
        assert sched.next_run_at is not None

        # 2. Pause schedule
        paused = adapter.pause_schedule(sched.schedule_id)
        assert paused.is_paused is True
        assert paused.next_run_at is None

        # 3. Resume schedule
        resumed = adapter.resume_schedule(sched.schedule_id)
        assert resumed.is_paused is False
        assert resumed.next_run_at is not None

        # 4. Edit schedule
        edited = adapter.edit_schedule(
            schedule_id=sched.schedule_id,
            expression="600",
            instruction="scan watchlist with 10m timeframe",
        )
        assert edited.expression == "600"
        assert edited.instruction == "scan watchlist with 10m timeframe"

        # 5. Delete schedule
        deleted = adapter.delete_schedule(sched.schedule_id)
        assert deleted is True
        assert adapter.list_schedules() == ()


def test_duplicate_dispatch_prevention():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "sched_disp.db")
        adapter = SchedulerAdapter(journal=journal)
        now = datetime.now(timezone.utc)

        # Create schedule that is due now
        sched = adapter.create_schedule(
            name="Periodic Watchlist Review",
            task_type=TaskType.PAPER_PORTFOLIO_REVIEW,
            expression="60",
            schedule_type=ScheduleType.INTERVAL,
        )
        # Force next_run_at to now
        adapter._journal.save_schedule(
            ScheduleRecord(
                schedule_id=sched.schedule_id,
                name=sched.name,
                task_type=sched.task_type,
                schedule_type=sched.schedule_type,
                expression=sched.expression,
                created_at=now,
                updated_at=now,
                next_run_at=now,
            )
        )

        # First dispatch should produce 1 task
        tasks1 = adapter.dispatch_due_schedules(now=now)
        assert len(tasks1) == 1

        # Immediate second dispatch at the exact same time should produce 0 tasks (next_run_at was advanced)
        tasks2 = adapter.dispatch_due_schedules(now=now)
        assert len(tasks2) == 0
