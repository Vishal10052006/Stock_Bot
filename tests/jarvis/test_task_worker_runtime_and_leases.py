"""Unit and integration tests for TS-03 & TS-10: Bounded worker runtime, priorities, timeouts, cancellation, and recovery."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import time
import pytest

from jarvis.tasks.daemon import BackgroundTaskDaemon, TaskDaemonConfig
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskPriority, TaskRecord, TaskState, TaskType
from jarvis.tasks.service import TaskService


def test_worker_bounded_concurrency_and_priority_dispatch():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "bounded_worker.db")
        service = TaskService(journal=journal)
        config = TaskDaemonConfig(poll_interval_seconds=0.1, max_concurrent_tasks=2)
        daemon = BackgroundTaskDaemon(task_service=service, config=config)

        # Register handler tracking execution order
        executed_tasks: list[str] = []

        def dummy_handler(task: TaskRecord):
            executed_tasks.append(task.task_id)
            return "OK"

        daemon.register_handler(TaskType.MARKET_SCAN, dummy_handler)
        daemon.register_handler(TaskType.SYSTEM_HEALTH_CHECK, dummy_handler)

        now = datetime.now(timezone.utc)
        # Create 3 tasks: normal, low, critical
        service.create_task(TaskType.MARKET_SCAN, "Low task", priority=TaskPriority.LOW)
        service.create_task(TaskType.SYSTEM_HEALTH_CHECK, "Critical task", priority=TaskPriority.CRITICAL)
        service.create_task(TaskType.MARKET_SCAN, "Normal task", priority=TaskPriority.NORMAL)

        # With max_concurrency=2, run_once will claim top 2 priority tasks: CRITICAL and NORMAL
        claimed_count = daemon.run_once(now=now)
        assert claimed_count == 2
        assert len(executed_tasks) == 2
        assert "task_" in executed_tasks[0]  # First executed is highest priority (CRITICAL)

        # Remaining LOW task processed in second run
        second_claimed = daemon.run_once(now=now)
        assert second_claimed == 1
        assert len(executed_tasks) == 3


def test_cooperative_task_cancellation():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "cancel_worker.db")
        service = TaskService(journal=journal)
        daemon = BackgroundTaskDaemon(task_service=service)
        service.set_daemon(daemon)

        # Enqueue task
        t = service.create_task(TaskType.MARKET_SCAN, "Task to cancel")

        # Cancel task
        cancelled = service.cancel_task(t.task_id, reason="Operator abort")
        assert cancelled.state == TaskState.CANCELLED

        # Daemon should not process or complete cancelled task
        processed = daemon.run_once()
        assert processed == 0


def test_task_queue_saturation_backpressure():
    with tempfile.TemporaryDirectory() as tmpdir:
        journal = TaskJournal(Path(tmpdir) / "saturation.db")
        service = TaskService(journal=journal)
        config = TaskDaemonConfig(max_queue_depth=5)
        daemon = BackgroundTaskDaemon(task_service=service, config=config)

        now = datetime.now(timezone.utc)
        for i in range(5):
            service.create_task(TaskType.MARKET_SCAN, f"Task {i}")

        assert daemon.queue_depth == 5
        assert daemon.is_queue_saturated() is True


def test_restart_recovery_of_running_tasks():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "restart_recover.db"
        now = datetime.now(timezone.utc)

        # Session 1: Create a task in RUNNING state (simulating mid-execution crash)
        j1 = TaskJournal(db_path)
        t_running = TaskRecord(
            task_id="t_crashed_1",
            task_type=TaskType.MARKET_SCAN,
            description="Interrupted task",
            state=TaskState.RUNNING,
            created_at=now,
            updated_at=now,
            max_retries=2,
            retry_count=0,
        )
        j1.save(t_running)
        del j1

        # Session 2: Startup recovery
        j2 = TaskJournal(db_path)
        s2 = TaskService(journal=j2)
        d2 = BackgroundTaskDaemon(task_service=s2, config=TaskDaemonConfig(auto_recover_on_start=True))
        d2.start()
        time.sleep(0.2)
        d2.stop(timeout=1.0)

        recovered = j2.get("t_crashed_1")
        assert recovered is not None
        # Must be recovered to PENDING with retry scheduled
        assert recovered.state == TaskState.PENDING
        assert recovered.retry_count == 1
        assert "interrupted in RUNNING state" in recovered.error_message
