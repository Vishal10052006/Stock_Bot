"""Task management service handling lifecycle transitions, persistence, and execution."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence
import uuid

from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import Orchestrator
from jarvis.core.permissions import SecurityViolationError, _scan_for_prohibited_content
from .journal import TaskJournal
from .models import (
    InvalidTaskStateTransitionError,
    RetryPolicy,
    TaskEvent,
    TaskPriority,
    TaskRecord,
    TaskRunRecord,
    TaskState,
    TaskType,
)
from .notifications import Notification, NotificationManager, NotificationSeverity, NotificationType
from .registry import TaskRegistry


class TaskNotFoundError(KeyError):
    """Raised when an operation references an unknown task ID."""


class DuplicateTaskError(ValueError):
    """Raised when creating an active task with an already existing idempotency key."""


class TaskService:
    """Service facade for managing background task lifecycles, execution, and history."""

    def __init__(
        self,
        journal: TaskJournal | None = None,
        orchestrator: Orchestrator | None = None,
        notification_manager: NotificationManager | None = None,
        audit_log: AuditLog | None = None,
        db_path: Path | str | None = None,
        registry: TaskRegistry | None = None,
    ) -> None:
        if journal is not None:
            self._journal = journal
        else:
            self._journal = TaskJournal(db_path=db_path)
        self._orchestrator = orchestrator
        self._notification_manager = notification_manager or NotificationManager()
        self._audit_log = audit_log or AuditLog()
        self._registry = registry or TaskRegistry()
        self._daemon: Any | None = None

    @property
    def journal(self) -> TaskJournal:
        return self._journal

    @property
    def registry(self) -> TaskRegistry:
        return self._registry

    def set_daemon(self, daemon: Any) -> None:
        """Attach background worker daemon for cooperative cancellation."""
        self._daemon = daemon

    def set_orchestrator(self, orchestrator: Orchestrator) -> None:
        """Attach or update the orchestrator used for plan/instruction execution."""
        self._orchestrator = orchestrator

    def create_task(
        self,
        task_type: TaskType,
        description: str,
        due_at: datetime | None = None,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
        is_idempotent: bool = True,
        max_retries: int = 0,
        metadata: Mapping[str, Any] | None = None,
        command: str | None = None,
        instruction: str | None = None,
        priority: TaskPriority = TaskPriority.NORMAL,
        timeout_seconds: float = 60.0,
    ) -> TaskRecord:
        """Create and journal a new background task."""
        # 1. Idempotency check: prevent duplicate active execution
        if idempotency_key:
            existing = self._journal.get_by_idempotency_key(idempotency_key)
            if existing and existing.state in (TaskState.PENDING, TaskState.SCHEDULED, TaskState.RUNNING):
                raise DuplicateTaskError(
                    f"Task with idempotency key '{idempotency_key}' is already active in state '{existing.state.value}'."
                )

        meta = dict(metadata or {})
        if instruction is not None:
            meta["instruction"] = instruction
        elif command is not None:
            meta["instruction"] = command

        # 2. Security scan: prevent tasks from defining broker orders or safety overrides
        violation = (
            _scan_for_prohibited_content(description)
            or _scan_for_prohibited_content(meta)
        )
        if violation:
            raise SecurityViolationError(
                f"Cannot create task '{description}': Definition contains prohibited broker or override term '{violation}'."
            )

        now = datetime.now(timezone.utc)
        task_id = f"task_{uuid.uuid4().hex[:12]}"

        record = TaskRecord(
            task_id=task_id,
            task_type=task_type,
            description=description,
            state=TaskState.PENDING,
            created_at=now,
            updated_at=now,
            due_at=due_at,
            idempotency_key=idempotency_key,
            correlation_id=correlation_id,
            is_idempotent=is_idempotent,
            max_retries=max_retries,
            metadata=meta,
            priority=priority,
            timeout_seconds=timeout_seconds,
        )

        self._journal.save(record)

        # Audit event
        self._journal.record_event(
            TaskEvent(
                event_id=f"ev_create_{task_id}",
                task_id=task_id,
                event_type="TASK_CREATED",
                timestamp=now,
                message=f"Created task '{description}' of type {task_type.value}",
                payload={"priority": priority.value, "idempotency_key": idempotency_key},
            )
        )

        self._audit_log.record(
            event_id=f"task_create_{task_id}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"task:{task_type.value}",
            outcome="CREATED",
            details={"task_id": task_id, "idempotency_key": idempotency_key, "priority": priority.value},
        )

        if due_at is not None:
            self._notification_manager.notify(
                Notification(
                    notification_id=f"notif_sched_{task_id}_{int(now.timestamp() * 1000)}",
                    notification_type=NotificationType.TASK_SCHEDULED,
                    severity=NotificationSeverity.INFO,
                    title=f"Task Scheduled: {task_type.value}",
                    message=f"Task '{description}' scheduled for {due_at.isoformat()}.",
                    timestamp=now,
                    correlation_id=correlation_id,
                    metadata={"task_id": task_id, "due_at": due_at.isoformat()},
                )
            )

        return record

    def transition_state(
        self,
        task_id: str,
        new_state: TaskState,
        result_summary: str | None = None,
        error_message: str | None = None,
    ) -> TaskRecord:
        """Transition task to a new valid state."""
        task = self._journal.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"Task '{task_id}' not found.")

        updated = task.transition_to(
            new_state=new_state,
            result_summary=result_summary,
            error_message=error_message,
        )
        self._journal.save(updated)

        self._journal.record_event(
            TaskEvent(
                event_id=f"ev_trans_{task_id}_{new_state.value}_{int(time_now().timestamp())}",
                task_id=task_id,
                event_type=f"STATE_TRANSITION_{new_state.value}",
                timestamp=datetime.now(timezone.utc),
                message=f"Transitioned from {task.state.value} to {new_state.value}",
                payload={"from": task.state.value, "to": new_state.value},
            )
        )

        self._audit_log.record(
            event_id=f"task_trans_{task_id}_{new_state.value}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"task:{task_id}",
            outcome=f"TRANSITIONED_TO_{new_state.value}",
            details={"task_id": task_id, "from": task.state.value, "to": new_state.value},
        )
        return updated

    def cancel_task(self, task_id: str, reason: str = "") -> TaskRecord:
        """Cancel a pending, scheduled, or running task."""
        if self._daemon and hasattr(self._daemon, "request_cancellation"):
            self._daemon.request_cancellation(task_id, reason=reason)

        updated = self.transition_state(
            task_id=task_id,
            new_state=TaskState.CANCELLED,
            error_message=reason or "Task cancelled by operator request.",
        )
        now_dt = datetime.now(timezone.utc)
        self._notification_manager.notify(
            Notification(
                notification_id=f"notif_cancel_{task_id}_{int(now_dt.timestamp() * 1000)}",
                notification_type=NotificationType.TASK_CANCELLED,
                severity=NotificationSeverity.WARNING,
                title="Task Cancelled",
                message=f"Task '{task_id}' was cancelled: {reason or 'Operator cancellation request.'}",
                timestamp=now_dt,
                correlation_id=getattr(updated, "correlation_id", None),
                metadata={"task_id": task_id, "state": "CANCELLED", "reason": reason},
            )
        )
        return updated

    def retry_task(self, task_id: str) -> TaskRecord:
        """Manually re-queue a FAILED or CANCELLED task for retry."""
        task = self._journal.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"Task '{task_id}' not found.")

        now = datetime.now(timezone.utc)
        retried = task.transition_to(
            new_state=TaskState.PENDING,
            error_message=None,
            now=now,
            due_at=now,
        )
        self._journal.save(retried)

        self._notification_manager.notify(
            Notification(
                notification_id=f"notif_retry_{task_id}_{int(now.timestamp() * 1000)}",
                notification_type=NotificationType.TASK_RETRYING,
                severity=NotificationSeverity.INFO,
                title="Task Retrying",
                message=f"Task '{task_id}' was manually re-queued for execution.",
                timestamp=now,
                correlation_id=task.correlation_id,
                metadata={"task_id": task_id, "state": "PENDING"},
            )
        )

        self._journal.record_event(
            TaskEvent(
                event_id=f"ev_retry_{task_id}_{int(now.timestamp())}",
                task_id=task_id,
                event_type="MANUAL_RETRY",
                timestamp=now,
                message=f"Task {task_id} manually re-queued for execution.",
            )
        )
        return retried

    def execute_task(
        self,
        task_id: str,
        instruction_text: str,
    ) -> TaskRecord:
        """Execute a task through Orchestrator or typed adapter, updating journal and notifications."""
        task = self._journal.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"Task '{task_id}' not found.")

        # Transition to RUNNING
        running_task = self.transition_state(task_id, TaskState.RUNNING)

        now = datetime.now(timezone.utc)
        if self._orchestrator is None:
            failed_task = self.transition_state(
                task_id,
                TaskState.FAILED,
                error_message="No Orchestrator configured on TaskService.",
            )
            self._notification_manager.notify(
                Notification(
                    notification_id=f"notif_no_orch_{task_id}",
                    notification_type=NotificationType.SCHEDULER_UNAVAILABLE,
                    severity=NotificationSeverity.ERROR,
                    title="Task Execution Failed",
                    message="No Orchestrator configured.",
                    timestamp=now,
                    correlation_id=task.correlation_id,
                )
            )
            return failed_task

        # Execute through Orchestrator
        res = self._orchestrator.execute_text(instruction_text)

        if res.status.value == "COMPLETED":
            completed_task = self.transition_state(
                task_id,
                TaskState.COMPLETED,
                result_summary=f"Completed in {res.total_duration_ms}ms.",
            )
            self._notification_manager.notify(
                Notification(
                    notification_id=f"notif_done_{task_id}",
                    notification_type=NotificationType.TASK_COMPLETED,
                    severity=NotificationSeverity.INFO,
                    title=f"Task Completed: {task.task_type.value}",
                    message=f"{task.description} completed successfully.",
                    timestamp=now,
                    correlation_id=task.correlation_id,
                )
            )
            return completed_task
        else:
            failed_task = self.transition_state(
                task_id,
                TaskState.FAILED,
                error_message=res.error or "Plan execution failed.",
            )
            self._notification_manager.notify(
                Notification(
                    notification_id=f"notif_fail_{task_id}",
                    notification_type=NotificationType.TASK_FAILED,
                    severity=NotificationSeverity.WARNING,
                    title=f"Task Failed: {task.task_type.value}",
                    message=f"{task.description} failed: {res.error}",
                    timestamp=now,
                    correlation_id=task.correlation_id,
                )
            )
            return failed_task

    def get_task(self, task_id: str) -> TaskRecord | None:
        """Retrieve task record by ID."""
        return self._journal.get(task_id)

    def list_tasks(
        self,
        state: TaskState | None = None,
        task_type: TaskType | None = None,
        priority: TaskPriority | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[TaskRecord]:
        """List tasks matching query filters."""
        return self._journal.list_tasks(
            state=state,
            task_type=task_type,
            priority=priority,
            limit=limit,
            offset=offset,
        )

    def get_task_runs(self, task_id: str, limit: int = 50) -> Sequence[TaskRunRecord]:
        """List execution runs for a task."""
        return self._journal.list_runs(task_id=task_id, limit=limit)

    def get_task_events(self, task_id: str, limit: int = 50) -> Sequence[TaskEvent]:
        """List audit events for a task."""
        return self._journal.list_events(task_id=task_id, limit=limit)

    def get_metrics(self) -> dict[str, Any]:
        """Aggregated metrics across tasks, worker queue, and schedules."""
        counts = {
            s.value: self._journal.count(s)
            for s in TaskState
        }
        total_tasks = sum(counts.values())
        queue_depth = counts.get(TaskState.PENDING.value, 0) + counts.get(TaskState.SCHEDULED.value, 0)
        schedules_count = len(self._journal.list_schedules())
        return {
            "total_tasks": total_tasks,
            "counts": counts,
            "queue_depth": queue_depth,
            "total_schedules": schedules_count,
            "authority": "OBSERVATION_ONLY",
        }

    def health_check(self) -> dict[str, Any]:
        """Verify task journal readiness without exposing sensitive task details."""
        return self._journal.health_check()


def time_now() -> datetime:
    return datetime.now(timezone.utc)
