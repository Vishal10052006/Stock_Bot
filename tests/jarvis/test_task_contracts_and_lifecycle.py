"""Unit and contract tests for TS-01: Typed task contracts, lifecycle state machine, and retry policies."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import pytest

from jarvis.tasks.models import (
    BackoffStrategy,
    InvalidTaskStateTransitionError,
    MissedRunPolicy,
    RetryPolicy,
    ScheduleRecord,
    ScheduleType,
    TaskErrorContract,
    TaskEvent,
    TaskPriority,
    TaskRecord,
    TaskResultContract,
    TaskRunRecord,
    TaskState,
    TaskType,
)


def test_retry_policy_computations():
    # Exponential backoff
    p_exp = RetryPolicy(
        max_retries=3,
        backoff_strategy=BackoffStrategy.EXPONENTIAL,
        base_delay_seconds=2.0,
        max_delay_seconds=30.0,
    )
    assert p_exp.compute_delay(0) == 0.0
    assert p_exp.compute_delay(1) == 2.0
    assert p_exp.compute_delay(2) == 4.0
    assert p_exp.compute_delay(3) == 8.0
    assert p_exp.compute_delay(5) == 30.0  # Capped at max_delay_seconds

    # Constant backoff
    p_const = RetryPolicy(
        max_retries=2,
        backoff_strategy=BackoffStrategy.CONSTANT,
        base_delay_seconds=5.0,
    )
    assert p_const.compute_delay(1) == 5.0
    assert p_const.compute_delay(2) == 5.0

    # Linear backoff
    p_lin = RetryPolicy(
        max_retries=3,
        backoff_strategy=BackoffStrategy.LINEAR,
        base_delay_seconds=3.0,
    )
    assert p_lin.compute_delay(1) == 3.0
    assert p_lin.compute_delay(2) == 6.0
    assert p_lin.compute_delay(3) == 9.0

    # Serialization roundtrip
    d = p_exp.as_dict()
    roundtrip = RetryPolicy.from_dict(d)
    assert roundtrip.max_retries == 3
    assert roundtrip.backoff_strategy == BackoffStrategy.EXPONENTIAL


def test_task_result_contract_validation():
    now = datetime.now(timezone.utc)
    res = TaskResultContract(
        run_id="run_01",
        task_id="task_01",
        status="COMPLETED",
        completed_at=now,
        duration_ms=45.2,
        summary="Scan finished successfully",
        data={"candles_scanned": 100},
        provenance={"engine": "scanner", "authority": "OBSERVATION_ONLY"},
    )
    d = res.as_dict()
    assert d["run_id"] == "run_01"
    assert d["duration_ms"] == 45.2
    assert d["provenance"]["authority"] == "OBSERVATION_ONLY"

    # Empty run_id or naive timestamp fails
    with pytest.raises(ValueError, match="run_id"):
        TaskResultContract(
            run_id="",
            task_id="t1",
            status="OK",
            completed_at=now,
            duration_ms=1.0,
            summary="ok",
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        TaskResultContract(
            run_id="r1",
            task_id="t1",
            status="OK",
            completed_at=datetime.now(),
            duration_ms=1.0,
            summary="ok",
        )


def test_task_error_contract_validation():
    now = datetime.now(timezone.utc)
    err = TaskErrorContract(
        run_id="run_02",
        task_id="task_02",
        error_type="NetworkTimeout",
        error_message="Gateway connection timed out after 5000ms",
        occurred_at=now,
        is_retryable=True,
    )
    d = err.as_dict()
    assert d["error_type"] == "NetworkTimeout"
    assert d["is_retryable"] is True


def test_task_run_record_lifecycle():
    now = datetime.now(timezone.utc)
    run = TaskRunRecord(
        run_id="run_03",
        task_id="task_03",
        attempt_number=1,
        state=TaskState.RUNNING,
        started_at=now,
        worker_id="worker_alpha",
        lease_token="lease_xyz",
        lease_expires_at=now + timedelta(seconds=30),
    )
    d = run.as_dict()
    assert d["worker_id"] == "worker_alpha"
    assert d["attempt_number"] == 1

    roundtrip = TaskRunRecord.from_dict(d)
    assert roundtrip.run_id == "run_03"
    assert roundtrip.state == TaskState.RUNNING


def test_task_event_contract():
    now = datetime.now(timezone.utc)
    ev = TaskEvent(
        event_id="ev_01",
        task_id="task_01",
        run_id="run_01",
        event_type="TASK_LEASE_RENEWED",
        timestamp=now,
        message="Heartbeat renewed lease for 30s",
        severity="INFO",
    )
    d = ev.as_dict()
    roundtrip = TaskEvent.from_dict(d)
    assert roundtrip.event_type == "TASK_LEASE_RENEWED"
    assert roundtrip.severity == "INFO"


def test_task_state_transition_matrix():
    now = datetime.now(timezone.utc)
    t = TaskRecord(
        task_id="t_state_test",
        task_type=TaskType.MARKET_SCAN,
        description="State machine test",
        state=TaskState.PENDING,
        created_at=now,
        updated_at=now,
        priority=TaskPriority.HIGH,
    )

    # Valid transitions
    scheduled = t.transition_to(TaskState.SCHEDULED)
    assert scheduled.state == TaskState.SCHEDULED

    running = scheduled.transition_to(TaskState.RUNNING)
    assert running.state == TaskState.RUNNING

    # RUNNING -> CANCELLED
    cancelled = running.transition_to(TaskState.CANCELLED, error_message="User aborted")
    assert cancelled.state == TaskState.CANCELLED

    # CANCELLED is terminal: CANCELLED -> RUNNING must fail
    with pytest.raises(InvalidTaskStateTransitionError):
        cancelled.transition_to(TaskState.RUNNING)

    # PENDING -> COMPLETED directly must fail
    with pytest.raises(InvalidTaskStateTransitionError):
        t.transition_to(TaskState.COMPLETED)
