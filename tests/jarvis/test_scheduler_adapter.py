"""Unit tests for Jarvis SchedulerAdapter integrating with automation.scheduler."""

from __future__ import annotations

import pytest

from automation.scheduler import Scheduler
from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import Orchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry
from jarvis.tasks.models import TaskType
from jarvis.tasks.notifications import MemoryNotificationSink, NotificationManager, NotificationType
from jarvis.tasks.scheduler_adapter import SchedulerAdapter, SchedulerAdapterError


@pytest.fixture
def scheduler_fixture():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_standard_tools(registry)
    orchestrator = Orchestrator(tool_registry=registry, permission_manager=pm, audit_log=audit)

    sink = MemoryNotificationSink()
    notif_manager = NotificationManager(sinks=[sink])
    scheduler = Scheduler()

    adapter = SchedulerAdapter(
        scheduler=scheduler,
        orchestrator=orchestrator,
        notification_manager=notif_manager,
        audit_log=audit,
    )
    return adapter, scheduler, orchestrator, sink, audit


def test_schedule_interval_task_registration(scheduler_fixture):
    adapter, scheduler, _, _, audit = scheduler_fixture

    spec = adapter.schedule_interval_task(
        name="pre_market_health_scan",
        interval_seconds=300,
        task_type=TaskType.SYSTEM_HEALTH_CHECK,
        instruction_text="check system health",
    )
    assert spec.name == "pre_market_health_scan"
    assert spec.interval_seconds == 300

    # Underlying automation.scheduler.Scheduler has registered job
    jobs = adapter.list_scheduled_jobs()
    assert len(jobs) == 1
    assert jobs[0][0].name == "pre_market_health_scan"


def test_duplicate_idempotency_key_rejection(scheduler_fixture):
    adapter, _, _, _, _ = scheduler_fixture

    adapter.schedule_interval_task(
        name="scan_1",
        interval_seconds=60,
        task_type=TaskType.MARKET_SCAN,
        instruction_text="what is the market status for NIFTY 50",
        idempotency_key="unique_key_100",
    )

    # Attempting to schedule duplicate key raises SchedulerAdapterError
    with pytest.raises(SchedulerAdapterError, match="already registered"):
        adapter.schedule_interval_task(
            name="scan_2",
            interval_seconds=60,
            task_type=TaskType.MARKET_SCAN,
            instruction_text="what is the market status for NIFTY 50",
            idempotency_key="unique_key_100",
        )


def test_scheduled_job_executes_through_orchestrator(scheduler_fixture):
    adapter, scheduler, _, sink, _ = scheduler_fixture

    adapter.schedule_interval_task(
        name="periodic_market_status",
        interval_seconds=60,
        task_type=TaskType.MARKET_SCAN,
        instruction_text="what is the market status for RELIANCE 5m",
    )

    # Trigger job callable directly
    job_callable = scheduler.jobs()[0][1]
    job_callable()

    # Verify notification emitted for task completion
    notifs = sink.get_notifications(notification_type=NotificationType.TASK_COMPLETED)
    assert len(notifs) == 1
    assert "periodic_market_status" in notifs[0].title


def test_scheduled_job_handles_failure_cleanly(scheduler_fixture):
    adapter, scheduler, _, sink, _ = scheduler_fixture

    # Schedule prohibited broker action
    adapter.schedule_interval_task(
        name="bad_job",
        interval_seconds=60,
        task_type=TaskType.MARKET_SCAN,
        instruction_text="buy 100 shares of RELIANCE",
    )

    job_callable = scheduler.jobs()[0][1]
    job_callable()

    # Plan was rejected -> TASK_FAILED notification emitted
    failed_notifs = sink.get_notifications(notification_type=NotificationType.TASK_FAILED)
    assert len(failed_notifs) == 1
    assert "strictly prohibited" in failed_notifs[0].message

