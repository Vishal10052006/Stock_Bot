"""Unit tests for Jarvis TaskService lifecycle, execution, and cancellation."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import Orchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskRecord, TaskState, TaskType
from jarvis.tasks.notifications import MemoryNotificationSink, NotificationManager, NotificationType
from jarvis.tasks.service import DuplicateTaskError, TaskNotFoundError, TaskService


@pytest.fixture
def service_fixture():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_standard_tools(registry)
    orchestrator = Orchestrator(tool_registry=registry, permission_manager=pm, audit_log=audit)

    sink = MemoryNotificationSink()
    notif_manager = NotificationManager(sinks=[sink])
    journal = TaskJournal(":memory:")

    service = TaskService(
        journal=journal,
        orchestrator=orchestrator,
        notification_manager=notif_manager,
        audit_log=audit,
    )
    return service, journal, orchestrator, sink, audit


def test_service_create_and_idempotency(service_fixture):
    service, journal, _, _, _ = service_fixture

    task = service.create_task(
        task_type=TaskType.MARKET_SCAN,
        description="Scan NIFTY",
        idempotency_key="scan_nifty_once",
    )
    assert task.state == TaskState.PENDING
    assert journal.count() == 1

    # Duplicate active task creation fails
    with pytest.raises(DuplicateTaskError, match="already active"):
        service.create_task(
            task_type=TaskType.MARKET_SCAN,
            description="Scan NIFTY again",
            idempotency_key="scan_nifty_once",
        )


def test_service_cancellation(service_fixture):
    service, _, _, _, _ = service_fixture

    task = service.create_task(
        task_type=TaskType.SCHEDULED_REMINDER,
        description="Daily reminder",
    )
    assert task.state == TaskState.PENDING

    cancelled = service.cancel_task(task.task_id, reason="User dismissed reminder")
    assert cancelled.state == TaskState.CANCELLED
    assert cancelled.error_message == "User dismissed reminder"


def test_service_execution_through_orchestrator(service_fixture):
    service, _, _, sink, _ = service_fixture

    task = service.create_task(
        task_type=TaskType.PAPER_PORTFOLIO_REVIEW,
        description="Inspect paper portfolio",
    )

    completed = service.execute_task(task.task_id, "show my paper portfolio")
    assert completed.state == TaskState.COMPLETED
    assert "Completed in" in (completed.result_summary or "")

    # Notification delivered
    notifs = sink.get_notifications(notification_type=NotificationType.TASK_COMPLETED)
    assert len(notifs) == 1
    assert "PAPER_PORTFOLIO_REVIEW" in notifs[0].title


def test_service_handles_missing_task_id(service_fixture):
    service, _, _, _, _ = service_fixture

    with pytest.raises(TaskNotFoundError):
        service.transition_state("non_existent_task", TaskState.RUNNING)

