"""Immutable data models for inspectable execution plans and task dependencies."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping

from .intents import ParsedIntent
from .permissions import PermissionTier
from .tools import ToolResult


class TaskStatus(str, Enum):
    """Lifecycle states of an individual execution task."""

    PENDING = "PENDING"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    SKIPPED = "SKIPPED"
    PERMISSION_DENIED = "PERMISSION_DENIED"


class PlanStatus(str, Enum):
    """Lifecycle states of an end-to-end task plan."""

    CREATED = "CREATED"
    VALIDATED = "VALIDATED"
    EXECUTING = "EXECUTING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True, slots=True)
class TaskSpec:
    """Immutable specification for a single tool call within a plan."""

    task_id: str
    tool_name: str
    parameters: Mapping[str, Any]
    required_tier: PermissionTier
    dependencies: tuple[str, ...] = ()
    is_idempotent: bool = True
    timeout_seconds: float = 30.0
    max_retries: int = 0

    def __post_init__(self) -> None:
        if not self.task_id.strip():
            raise ValueError("task_id must not be empty")
        if not self.tool_name.strip():
            raise ValueError("tool_name must not be empty")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.max_retries < 0:
            raise ValueError("max_retries cannot be negative")

    def as_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "tool_name": self.tool_name,
            "parameters": dict(self.parameters),
            "required_tier": self.required_tier.value,
            "dependencies": list(self.dependencies),
            "is_idempotent": self.is_idempotent,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
        }


@dataclass(frozen=True, slots=True)
class TaskExecution:
    """Execution outcome for a specific task."""

    task: TaskSpec
    status: TaskStatus
    result: ToolResult | None = None
    error: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    duration_ms: float = 0.0
    retry_count: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "task": self.task.as_dict(),
            "status": self.status.value,
            "result": self.result.as_dict() if self.result else None,
            "error": self.error,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_ms": self.duration_ms,
            "retry_count": self.retry_count,
        }


@dataclass(frozen=True, slots=True)
class PlanSpec:
    """Immutable execution plan containing dependency-ordered tasks."""

    plan_id: str
    intent: ParsedIntent
    tasks: tuple[TaskSpec, ...]
    status: PlanStatus = PlanStatus.CREATED
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    rejection_reason: str | None = None

    def __post_init__(self) -> None:
        if not self.plan_id.strip():
            raise ValueError("plan_id must not be empty")

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "intent": self.intent.as_dict(),
            "tasks": [t.as_dict() for t in self.tasks],
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "rejection_reason": self.rejection_reason,
        }


@dataclass(frozen=True, slots=True)
class PlanExecutionResult:
    """Auditable final result bundle of a plan execution."""

    plan_id: str
    status: PlanStatus
    task_executions: tuple[TaskExecution, ...]
    total_duration_ms: float = 0.0
    error: str | None = None
    completed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "status": self.status.value,
            "task_executions": [t.as_dict() for t in self.task_executions],
            "total_duration_ms": self.total_duration_ms,
            "error": self.error,
            "completed_at": self.completed_at.isoformat(),
        }

