"""Unit and integration tests for TS-02: Durable storage, multi-table schema, and lease management."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import pytest

from jarvis.tasks.journal import TaskJournal, TaskJournalError
from jarvis.tasks.models import (
    ScheduleRecord,
    ScheduleType,
    TaskEvent,
    TaskPriority,
    TaskRecord,
    TaskRunRecord,
    TaskState,
    TaskType,
)


def test_durable_multi_table_operations():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "durable_tasks.db"
        journal = TaskJournal(db_path)
        now = datetime.now(timezone.utc)

        # 1. Save and get task
        t = TaskRecord(
            task_id="t_dur_1",
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Durable test task",
            state=TaskState.PENDING,
            created_at=now,
            updated_at=now,
            priority=TaskPriority.HIGH,
        )
        journal.save(t)
        retrieved = journal.get("t_dur_1")
        assert retrieved is not None
        assert retrieved.task_id == "t_dur_1"
        assert retrieved.priority == TaskPriority.HIGH

        # 2. Record and list runs
        run = TaskRunRecord(
            run_id="run_dur_1",
            task_id="t_dur_1",
            attempt_number=1,
            state=TaskState.RUNNING,
            started_at=now,
            worker_id="worker_test",
        )
        journal.record_run(run)
        runs = journal.list_runs(task_id="t_dur_1")
        assert len(runs) == 1
        assert runs[0].run_id == "run_dur_1"

        # 3. Record and list events
        ev = TaskEvent(
            event_id="ev_dur_1",
            task_id="t_dur_1",
            run_id="run_dur_1",
            event_type="DISPATCHED",
            timestamp=now,
            message="Task dispatched to worker",
        )
        journal.record_event(ev)
        events = journal.list_events(task_id="t_dur_1")
        assert len(events) == 1
        assert events[0].event_type == "DISPATCHED"

        # 4. Save and list schedules
        sched = ScheduleRecord(
            schedule_id="sched_dur_1",
            name="Daily Market Review",
            task_type=TaskType.PAPER_PORTFOLIO_REVIEW,
            schedule_type=ScheduleType.INTERVAL,
            expression="3600",
            created_at=now,
            updated_at=now,
        )
        journal.save_schedule(sched)
        schedules = journal.list_schedules()
        assert len(schedules) == 1
        assert schedules[0].schedule_id == "sched_dur_1"


def test_priority_ordered_claiming():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "priority.db")
        now = datetime.now(timezone.utc)

        # Enqueue low, critical, normal tasks
        t_low = TaskRecord("t_low", TaskType.SCHEDULED_REMINDER, "Low", TaskState.PENDING, now, now, priority=TaskPriority.LOW)
        t_crit = TaskRecord("t_crit", TaskType.SYSTEM_HEALTH_CHECK, "Crit", TaskState.PENDING, now, now, priority=TaskPriority.CRITICAL)
        t_norm = TaskRecord("t_norm", TaskType.MARKET_SCAN, "Norm", TaskState.PENDING, now, now, priority=TaskPriority.NORMAL)

        journal.save(t_low)
        journal.save(t_crit)
        journal.save(t_norm)

        # Claim tasks with lease
        claimed = journal.claim_due_tasks_with_lease(limit=3, worker_id="w1", lease_seconds=30.0, now=now)
        assert len(claimed) == 3
        # Must be ordered by priority: CRITICAL, then NORMAL, then LOW
        claimed_ids = [item[0].task_id for item in claimed]
        assert claimed_ids == ["t_crit", "t_norm", "t_low"]


def test_lease_fencing_and_heartbeat_renewal():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "lease_fencing.db")
        now = datetime.now(timezone.utc)

        t = TaskRecord("t_lease_1", TaskType.MARKET_SCAN, "Lease test", TaskState.PENDING, now, now)
        journal.save(t)

        claimed = journal.claim_due_tasks_with_lease(limit=1, worker_id="worker_A", lease_seconds=10.0, now=now)
        task_rec, run_rec = claimed[0]

        # 1. Heartbeat renewal succeeds with valid token
        renewed = journal.renew_lease(
            task_id=task_rec.task_id,
            run_id=run_rec.run_id,
            lease_token=run_rec.lease_token,
            extension_seconds=20.0,
            now=now,
        )
        assert renewed is True

        # Heartbeat fails with forged / wrong token
        wrong = journal.renew_lease(
            task_id=task_rec.task_id,
            run_id=run_rec.run_id,
            lease_token="forged_token",
            now=now,
        )
        assert wrong is False

        # 2. Completion succeeds with valid lease token
        ok = journal.complete_task_run(
            run_id=run_rec.run_id,
            task_id=task_rec.task_id,
            lease_token=run_rec.lease_token,
            final_state=TaskState.COMPLETED,
            result_summary="All done",
            now=now,
        )
        assert ok is True

        # Stale completion with wrong token rejected
        stale_ok = journal.complete_task_run(
            run_id=run_rec.run_id,
            task_id=task_rec.task_id,
            lease_token="expired_or_stolen",
            final_state=TaskState.FAILED,
            now=now,
        )
        assert stale_ok is False


def test_expired_lease_reclaim():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "expired_lease.db")
        now = datetime.now(timezone.utc)

        # Task with 1 max retry
        t = TaskRecord("t_exp_1", TaskType.MARKET_SCAN, "Expire test", TaskState.PENDING, now, now, max_retries=1)
        journal.save(t)

        # Claim with short 5s lease
        claimed = journal.claim_due_tasks_with_lease(limit=1, worker_id="crashed_worker", lease_seconds=5.0, now=now)
        assert len(claimed) == 1

        # Advance time by 10s past lease
        future = now + timedelta(seconds=10)
        reclaimed_count = journal.reclaim_expired_leases(now=future)
        assert reclaimed_count == 1

        # Task should be returned to PENDING for retry
        reclaimed_task = journal.get("t_exp_1")
        assert reclaimed_task.state == TaskState.PENDING
        assert reclaimed_task.retry_count == 1
        assert "Lease expired" in reclaimed_task.error_message
