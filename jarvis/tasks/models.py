"""Typed task lifecycle models, contracts, states, and transition rules for Jarvis."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any, Mapping


class TaskType(str, Enum):
    """Functional categories for background and scheduled Jarvis tasks."""

    MARKET_SCAN = "MARKET_SCAN"
    PAPER_PORTFOLIO_REVIEW = "PAPER_PORTFOLIO_REVIEW"
    SYSTEM_HEALTH_CHECK = "SYSTEM_HEALTH_CHECK"
    RESEARCH_INGESTION = "RESEARCH_INGESTION"
    STRATEGY_EXPERIMENT = "STRATEGY_EXPERIMENT"
    SCHEDULED_REMINDER = "SCHEDULED_REMINDER"
    SCREEN_OBSERVER_CHECK = "SCREEN_OBSERVER_CHECK"


class TaskState(str, Enum):
    """Lifecycle states of a background task."""

    PENDING = "PENDING"
    SCHEDULED = "SCHEDULED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"


class TaskPriority(int, Enum):
    """Execution priority levels for tasks (higher numeric value = higher priority)."""

    LOW = 10
    NORMAL = 20
    HIGH = 30
    CRITICAL = 40


class BackoffStrategy(str, Enum):
    """Backoff strategies for task retries."""

    CONSTANT = "CONSTANT"
    EXPONENTIAL = "EXPONENTIAL"
    LINEAR = "LINEAR"


class MissedRunPolicy(str, Enum):
    """Policy for handling scheduled runs that were missed during downtime."""

    RUN_IMMEDIATELY = "RUN_IMMEDIATELY"
    SKIP = "SKIP"
    FAIL_CLOSED = "FAIL_CLOSED"


class ScheduleType(str, Enum):
    """Types of schedule definitions."""

    INTERVAL = "INTERVAL"
    CRON = "CRON"
    MARKET_SESSION = "MARKET_SESSION"


class InvalidTaskStateTransitionError(ValueError):
    """Raised when an illegal task state transition is attempted."""


# Explicit deterministic state machine
_VALID_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.PENDING: frozenset({TaskState.SCHEDULED, TaskState.RUNNING, TaskState.CANCELLED}),
    TaskState.SCHEDULED: frozenset({TaskState.RUNNING, TaskState.CANCELLED, TaskState.SKIPPED}),
    TaskState.RUNNING: frozenset({
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELLED,
        TaskState.PENDING,
        TaskState.SCHEDULED,
    }),
    TaskState.COMPLETED: frozenset(),
    TaskState.FAILED: frozenset({TaskState.PENDING, TaskState.RUNNING}),
    TaskState.CANCELLED: frozenset({TaskState.PENDING}),
    TaskState.SKIPPED: frozenset({TaskState.PENDING}),
}


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """Configurable retry policy with bounded backoff and error classification."""

    max_retries: int = 0
    backoff_strategy: BackoffStrategy = BackoffStrategy.EXPONENTIAL
    base_delay_seconds: float = 2.0
    max_delay_seconds: float = 60.0
    retryable_error_codes: tuple[str, ...] = ()

    def compute_delay(self, attempt: int) -> float:
        """Compute delay in seconds for the given attempt count (1-indexed)."""
        if attempt <= 0:
            return 0.0
        if self.backoff_strategy == BackoffStrategy.CONSTANT:
            delay = self.base_delay_seconds
        elif self.backoff_strategy == BackoffStrategy.LINEAR:
            delay = self.base_delay_seconds * attempt
        else:  # EXPONENTIAL
            delay = self.base_delay_seconds * (2 ** (attempt - 1))
        return min(self.max_delay_seconds, max(0.0, delay))

    def as_dict(self) -> dict[str, Any]:
        return {
            "max_retries": self.max_retries,
            "backoff_strategy": self.backoff_strategy.value,
            "base_delay_seconds": self.base_delay_seconds,
            "max_delay_seconds": self.max_delay_seconds,
            "retryable_error_codes": list(self.retryable_error_codes),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any] | None) -> RetryPolicy:
        if not data:
            return cls()
        return cls(
            max_retries=int(data.get("max_retries", 0)),
            backoff_strategy=BackoffStrategy(data.get("backoff_strategy", "EXPONENTIAL")),
            base_delay_seconds=float(data.get("base_delay_seconds", 2.0)),
            max_delay_seconds=float(data.get("max_delay_seconds", 60.0)),
            retryable_error_codes=tuple(data.get("retryable_error_codes", ())),
        )


@dataclass(frozen=True, slots=True)
class TaskResultContract:
    """Structured, tamper-evident result contract for a task execution run."""

    run_id: str
    task_id: str
    status: str
    completed_at: datetime
    duration_ms: float
    summary: str
    data: Mapping[str, Any] = field(default_factory=dict)
    provenance: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id must not be empty")
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if self.completed_at.tzinfo is None:
            raise ValueError("completed_at must be timezone-aware (UTC)")

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "status": self.status,
            "completed_at": self.completed_at.isoformat(),
            "duration_ms": self.duration_ms,
            "summary": self.summary,
            "data": dict(self.data),
            "provenance": dict(self.provenance),
        }


@dataclass(frozen=True, slots=True)
class TaskErrorContract:
    """Structured error contract for execution failures."""

    run_id: str
    task_id: str
    error_type: str
    error_message: str
    occurred_at: datetime
    is_retryable: bool = False
    stack_trace: str | None = None

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id must not be empty")
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at must be timezone-aware (UTC)")

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "occurred_at": self.occurred_at.isoformat(),
            "is_retryable": self.is_retryable,
            "stack_trace": self.stack_trace,
        }


@dataclass(frozen=True, slots=True)
class TaskRunRecord:
    """Immutable persistent record tracking a specific execution attempt of a task."""

    run_id: str
    task_id: str
    attempt_number: int
    state: TaskState
    started_at: datetime
    worker_id: str | None = None
    lease_token: str | None = None
    lease_expires_at: datetime | None = None
    completed_at: datetime | None = None
    result_summary: str | None = None
    error_message: str | None = None
    duration_ms: float = 0.0
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.run_id.strip():
            raise ValueError("run_id must not be empty")
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if self.started_at.tzinfo is None:
            raise ValueError("started_at must be timezone-aware (UTC)")
        if self.completed_at is not None and self.completed_at.tzinfo is None:
            raise ValueError("completed_at must be timezone-aware (UTC)")
        if self.lease_expires_at is not None and self.lease_expires_at.tzinfo is None:
            raise ValueError("lease_expires_at must be timezone-aware (UTC)")

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "attempt_number": self.attempt_number,
            "state": self.state.value,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "worker_id": self.worker_id,
            "lease_token": self.lease_token,
            "lease_expires_at": self.lease_expires_at.isoformat() if self.lease_expires_at else None,
            "result_summary": self.result_summary,
            "error_message": self.error_message,
            "duration_ms": self.duration_ms,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TaskRunRecord:
        started_dt = datetime.fromisoformat(data["started_at"])
        if started_dt.tzinfo is None:
            started_dt = started_dt.replace(tzinfo=timezone.utc)
        completed_dt = None
        if data.get("completed_at"):
            completed_dt = datetime.fromisoformat(data["completed_at"])
            if completed_dt.tzinfo is None:
                completed_dt = completed_dt.replace(tzinfo=timezone.utc)
        lease_exp_dt = None
        if data.get("lease_expires_at"):
            lease_exp_dt = datetime.fromisoformat(data["lease_expires_at"])
            if lease_exp_dt.tzinfo is None:
                lease_exp_dt = lease_exp_dt.replace(tzinfo=timezone.utc)

        return cls(
            run_id=str(data["run_id"]),
            task_id=str(data["task_id"]),
            attempt_number=int(data.get("attempt_number", 1)),
            state=TaskState(data["state"]),
            started_at=started_dt,
            completed_at=completed_dt,
            worker_id=data.get("worker_id"),
            lease_token=data.get("lease_token"),
            lease_expires_at=lease_exp_dt,
            result_summary=data.get("result_summary"),
            error_message=data.get("error_message"),
            duration_ms=float(data.get("duration_ms", 0.0)),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True, slots=True)
class TaskEvent:
    """Chronological event emitted during the lifecycle of a task or schedule."""

    event_id: str
    task_id: str
    event_type: str
    timestamp: datetime
    message: str
    run_id: str | None = None
    severity: str = "INFO"
    payload: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.event_id.strip():
            raise ValueError("event_id must not be empty")
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if self.timestamp.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware (UTC)")

    def as_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "task_id": self.task_id,
            "run_id": self.run_id,
            "event_type": self.event_type,
            "timestamp": self.timestamp.isoformat(),
            "message": self.message,
            "severity": self.severity,
            "payload": dict(self.payload),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TaskEvent:
        ts = datetime.fromisoformat(data["timestamp"])
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return cls(
            event_id=str(data["event_id"]),
            task_id=str(data["task_id"]),
            event_type=str(data["event_type"]),
            timestamp=ts,
            message=str(data.get("message", "")),
            run_id=data.get("run_id"),
            severity=str(data.get("severity", "INFO")),
            payload=dict(data.get("payload", {})),
        )


@dataclass(frozen=True, slots=True)
class ScheduleRecord:
    """Persistent, auditable schedule configuration."""

    schedule_id: str
    name: str
    task_type: TaskType
    schedule_type: ScheduleType
    expression: str
    created_at: datetime
    updated_at: datetime
    timezone_str: str = "UTC"
    is_enabled: bool = True
    is_paused: bool = False
    missed_run_policy: MissedRunPolicy = MissedRunPolicy.RUN_IMMEDIATELY
    last_run_at: datetime | None = None
    next_run_at: datetime | None = None
    total_runs: int = 0
    instruction: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.schedule_id.strip():
            raise ValueError("schedule_id must not be empty")
        if not self.name.strip():
            raise ValueError("name must not be empty")
        if self.created_at.tzinfo is None or self.updated_at.tzinfo is None:
            raise ValueError("created_at and updated_at must be timezone-aware")
        if self.last_run_at is not None and self.last_run_at.tzinfo is None:
            raise ValueError("last_run_at must be timezone-aware")
        if self.next_run_at is not None and self.next_run_at.tzinfo is None:
            raise ValueError("next_run_at must be timezone-aware")

    def as_dict(self) -> dict[str, Any]:
        return {
            "schedule_id": self.schedule_id,
            "name": self.name,
            "task_type": self.task_type.value,
            "schedule_type": self.schedule_type.value,
            "expression": self.expression,
            "timezone_str": self.timezone_str,
            "is_enabled": self.is_enabled,
            "is_paused": self.is_paused,
            "missed_run_policy": self.missed_run_policy.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "last_run_at": self.last_run_at.isoformat() if self.last_run_at else None,
            "next_run_at": self.next_run_at.isoformat() if self.next_run_at else None,
            "total_runs": self.total_runs,
            "instruction": self.instruction,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ScheduleRecord:
        c_dt = datetime.fromisoformat(data["created_at"])
        if c_dt.tzinfo is None:
            c_dt = c_dt.replace(tzinfo=timezone.utc)
        u_dt = datetime.fromisoformat(data["updated_at"])
        if u_dt.tzinfo is None:
            u_dt = u_dt.replace(tzinfo=timezone.utc)
        l_dt = None
        if data.get("last_run_at"):
            l_dt = datetime.fromisoformat(data["last_run_at"])
            if l_dt.tzinfo is None:
                l_dt = l_dt.replace(tzinfo=timezone.utc)
        n_dt = None
        if data.get("next_run_at"):
            n_dt = datetime.fromisoformat(data["next_run_at"])
            if n_dt.tzinfo is None:
                n_dt = n_dt.replace(tzinfo=timezone.utc)

        return cls(
            schedule_id=str(data["schedule_id"]),
            name=str(data["name"]),
            task_type=TaskType(data["task_type"]),
            schedule_type=ScheduleType(data["schedule_type"]),
            expression=str(data["expression"]),
            created_at=c_dt,
            updated_at=u_dt,
            timezone_str=str(data.get("timezone_str", "UTC")),
            is_enabled=bool(data.get("is_enabled", True)),
            is_paused=bool(data.get("is_paused", False)),
            missed_run_policy=MissedRunPolicy(data.get("missed_run_policy", "RUN_IMMEDIATELY")),
            last_run_at=l_dt,
            next_run_at=n_dt,
            total_runs=int(data.get("total_runs", 0)),
            instruction=data.get("instruction"),
            metadata=dict(data.get("metadata", {})),
        )


@dataclass(frozen=True, slots=True)
class TaskRecord:
    """Immutable persistent record tracking a background or scheduled task."""

    task_id: str
    task_type: TaskType
    description: str
    state: TaskState
    created_at: datetime
    updated_at: datetime
    due_at: datetime | None = None
    idempotency_key: str | None = None
    plan_id: str | None = None
    correlation_id: str | None = None
    result_summary: str | None = None
    error_message: str | None = None
    max_retries: int = 0
    retry_count: int = 0
    is_idempotent: bool = True
    metadata: Mapping[str, Any] = field(default_factory=dict)
    priority: TaskPriority = TaskPriority.NORMAL
    timeout_seconds: float = 60.0
    current_run_id: str | None = None
    lease_token: str | None = None
    lease_expires_at: datetime | None = None
    worker_id: str | None = None
    schema_version: int = 1

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if not self.description.strip():
            raise ValueError("description must not be empty")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at must be timezone-aware (UTC)")
        if self.updated_at.tzinfo is None:
            raise ValueError("updated_at must be timezone-aware (UTC)")
        if self.due_at is not None and self.due_at.tzinfo is None:
            raise ValueError("due_at must be timezone-aware (UTC)")
        if self.lease_expires_at is not None and self.lease_expires_at.tzinfo is None:
            raise ValueError("lease_expires_at must be timezone-aware (UTC)")
        if self.retry_count < 0:
            raise ValueError("retry_count cannot be negative")
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")

    def transition_to(
        self,
        new_state: TaskState,
        result_summary: str | None = None,
        error_message: str | None = None,
        now: datetime | None = None,
        due_at: datetime | None = None,
        retry_count: int | None = None,
        current_run_id: str | None = None,
        lease_token: str | None = None,
        lease_expires_at: datetime | None = None,
        worker_id: str | None = None,
    ) -> TaskRecord:
        """Create a new TaskRecord with a valid state transition."""
        allowed = _VALID_TRANSITIONS.get(self.state, frozenset())
        if new_state not in allowed:
            raise InvalidTaskStateTransitionError(
                f"Cannot transition task '{self.task_id}' from {self.state.value} to {new_state.value}."
            )

        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        eff_due_at = self.due_at if due_at is None else due_at
        eff_retries = self.retry_count if retry_count is None else retry_count

        return TaskRecord(
            task_id=self.task_id,
            task_type=self.task_type,
            description=self.description,
            state=new_state,
            created_at=self.created_at,
            updated_at=ts,
            due_at=eff_due_at,
            idempotency_key=self.idempotency_key,
            plan_id=self.plan_id,
            correlation_id=self.correlation_id,
            result_summary=result_summary or self.result_summary,
            error_message=error_message or self.error_message,
            max_retries=self.max_retries,
            retry_count=eff_retries,
            is_idempotent=self.is_idempotent,
            metadata=self.metadata,
            priority=self.priority,
            timeout_seconds=self.timeout_seconds,
            current_run_id=current_run_id if current_run_id is not None else self.current_run_id,
            lease_token=lease_token if lease_token is not None else self.lease_token,
            lease_expires_at=lease_expires_at if lease_expires_at is not None else self.lease_expires_at,
            worker_id=worker_id if worker_id is not None else self.worker_id,
            schema_version=self.schema_version,
        )

    def as_dict(self) -> dict[str, Any]:
        """Serialize to dictionary representation."""
        return {
            "task_id": self.task_id,
            "task_type": self.task_type.value,
            "description": self.description,
            "state": self.state.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "due_at": self.due_at.isoformat() if self.due_at else None,
            "idempotency_key": self.idempotency_key,
            "plan_id": self.plan_id,
            "correlation_id": self.correlation_id,
            "result_summary": self.result_summary,
            "error_message": self.error_message,
            "max_retries": self.max_retries,
            "retry_count": self.retry_count,
            "is_idempotent": self.is_idempotent,
            "metadata": dict(self.metadata),
            "priority": self.priority.value,
            "timeout_seconds": self.timeout_seconds,
            "current_run_id": self.current_run_id,
            "lease_token": self.lease_token,
            "lease_expires_at": self.lease_expires_at.isoformat() if self.lease_expires_at else None,
            "worker_id": self.worker_id,
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TaskRecord:
        """Construct TaskRecord from dictionary representation."""
        created_dt = datetime.fromisoformat(data["created_at"])
        if created_dt.tzinfo is None:
            created_dt = created_dt.replace(tzinfo=timezone.utc)

        updated_dt = datetime.fromisoformat(data["updated_at"])
        if updated_dt.tzinfo is None:
            updated_dt = updated_dt.replace(tzinfo=timezone.utc)

        due_dt = None
        if data.get("due_at"):
            due_dt = datetime.fromisoformat(data["due_at"])
            if due_dt.tzinfo is None:
                due_dt = due_dt.replace(tzinfo=timezone.utc)

        lease_exp_dt = None
        if data.get("lease_expires_at"):
            lease_exp_dt = datetime.fromisoformat(data["lease_expires_at"])
            if lease_exp_dt.tzinfo is None:
                lease_exp_dt = lease_exp_dt.replace(tzinfo=timezone.utc)

        raw_priority = data.get("priority", 20)
        try:
            priority = TaskPriority(int(raw_priority))
        except (ValueError, TypeError):
            priority = TaskPriority.NORMAL

        return cls(
            task_id=str(data["task_id"]),
            task_type=TaskType(data["task_type"]),
            description=str(data["description"]),
            state=TaskState(data["state"]),
            created_at=created_dt,
            updated_at=updated_dt,
            due_at=due_dt,
            idempotency_key=data.get("idempotency_key"),
            plan_id=data.get("plan_id"),
            correlation_id=data.get("correlation_id"),
            result_summary=data.get("result_summary"),
            error_message=data.get("error_message"),
            max_retries=int(data.get("max_retries", 0)),
            retry_count=int(data.get("retry_count", 0)),
            is_idempotent=bool(data.get("is_idempotent", True)),
            metadata=dict(data.get("metadata", {})),
            priority=priority,
            timeout_seconds=float(data.get("timeout_seconds", 60.0)),
            current_run_id=data.get("current_run_id"),
            lease_token=data.get("lease_token"),
            lease_expires_at=lease_exp_dt,
            worker_id=data.get("worker_id"),
            schema_version=int(data.get("schema_version", 1)),
        )
