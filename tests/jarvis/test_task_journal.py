"""Unit tests for Jarvis durable TaskJournal (SQLite persistence and queries)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import pytest

from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskRecord, TaskState, TaskType


def create_sample_task(task_id: str, state: TaskState = TaskState.PENDING, key: str | None = None) -> TaskRecord:
    now = datetime.now(timezone.utc)
    return TaskRecord(
        task_id=task_id,
        task_type=TaskType.MARKET_SCAN,
        description=f"Task {task_id}",
        state=state,
        created_at=now,
        updated_at=now,
        idempotency_key=key,
    )


def test_in_memory_task_journal_crud():
    journal = TaskJournal(":memory:")
    assert journal.count() == 0

    task = create_sample_task("t_1", key="idemp_1")
    journal.save(task)
    assert journal.count() == 1

    # Get by ID
    fetched = journal.get("t_1")
    assert fetched is not None
    assert fetched.description == "Task t_1"

    # Get by idempotency key
    by_key = journal.get_by_idempotency_key("idemp_1")
    assert by_key is not None
    assert by_key.task_id == "t_1"


def test_task_journal_persistence_across_restarts():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "tasks.db"

        # 1. Initialize and save
        journal1 = TaskJournal(db_path)
        task = create_sample_task("persist_t1", state=TaskState.SCHEDULED)
        journal1.save(task)

        # 2. Reinitialize from same DB file
        journal2 = TaskJournal(db_path)
        assert journal2.count() == 1
        fetched = journal2.get("persist_t1")
        assert fetched is not None
        assert fetched.state == TaskState.SCHEDULED


def test_task_journal_list_and_count_filters():
    journal = TaskJournal(":memory:")
    journal.save(create_sample_task("t_pending", state=TaskState.PENDING))
    journal.save(create_sample_task("t_running", state=TaskState.RUNNING))
    journal.save(create_sample_task("t_completed", state=TaskState.COMPLETED))

    assert journal.count() == 3
    assert journal.count(TaskState.PENDING) == 1
    assert journal.count(TaskState.RUNNING) == 1
    assert journal.count(TaskState.COMPLETED) == 1

    pending_list = journal.list_tasks(state=TaskState.PENDING)
    assert len(pending_list) == 1
    assert pending_list[0].task_id == "t_pending"

