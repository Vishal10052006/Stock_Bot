"""Unit tests for Jarvis task models and state transition invariants."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from jarvis.tasks.models import (
    InvalidTaskStateTransitionError,
    TaskRecord,
    TaskState,
    TaskType,
)


def test_task_record_validation():
    now = datetime.now(timezone.utc)

    # Valid creation
    record = TaskRecord(
        task_id="task_1",
        task_type=TaskType.MARKET_SCAN,
        description="Daily pre-market scan",
        state=TaskState.PENDING,
        created_at=now,
        updated_at=now,
    )
    assert record.task_id == "task_1"
    assert record.task_type == TaskType.MARKET_SCAN
    assert record.state == TaskState.PENDING

    # Empty task_id fails
    with pytest.raises(ValueError, match="task_id"):
        TaskRecord(
            task_id="",
            task_type=TaskType.MARKET_SCAN,
            description="desc",
            state=TaskState.PENDING,
            created_at=now,
            updated_at=now,
        )

    # Naive timestamp fails
    with pytest.raises(ValueError, match="timezone-aware"):
        TaskRecord(
            task_id="task_2",
            task_type=TaskType.MARKET_SCAN,
            description="desc",
            state=TaskState.PENDING,
            created_at=datetime.now(),
            updated_at=now,
        )


def test_task_state_transitions():
    now = datetime.now(timezone.utc)
    task = TaskRecord(
        task_id="task_state_1",
        task_type=TaskType.SYSTEM_HEALTH_CHECK,
        description="Health check",
        state=TaskState.PENDING,
        created_at=now,
        updated_at=now,
    )

    # Valid transition PENDING -> RUNNING
    running = task.transition_to(TaskState.RUNNING)
    assert running.state == TaskState.RUNNING

    # Valid transition RUNNING -> COMPLETED
    completed = running.transition_to(TaskState.COMPLETED, result_summary="All systems nominal")
    assert completed.state == TaskState.COMPLETED
    assert completed.result_summary == "All systems nominal"

    # Invalid transition COMPLETED -> RUNNING (terminal state)
    with pytest.raises(InvalidTaskStateTransitionError, match="Cannot transition task"):
        completed.transition_to(TaskState.RUNNING)

    # Invalid transition PENDING -> COMPLETED directly
    with pytest.raises(InvalidTaskStateTransitionError):
        task.transition_to(TaskState.COMPLETED)


def test_task_serialization_roundtrip():
    now = datetime.now(timezone.utc)
    task = TaskRecord(
        task_id="task_roundtrip",
        task_type=TaskType.PAPER_PORTFOLIO_REVIEW,
        description="Paper check",
        state=TaskState.SCHEDULED,
        created_at=now,
        updated_at=now,
        due_at=now,
        idempotency_key="idemp_key_1",
        plan_id="plan_77",
        correlation_id="corr_99",
        metadata={"symbol": "NIFTY 50"},
    )

    data = task.as_dict()
    reconstructed = TaskRecord.from_dict(data)
    assert reconstructed == task

