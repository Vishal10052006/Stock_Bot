"""Adapter integrating Jarvis scheduled tasks with the automation scheduler and durable storage.

Supports interval, market session, and cron-like recurring schedules,
timezone-aware execution (e.g. Asia/Kolkata, UTC), missed-run policies,
lifecycle controls (pause/resume/edit), duplicate-dispatch prevention,
and structured notifications.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time as dtime, timedelta, timezone
from threading import RLock
from typing import Any, Callable, Mapping, Sequence
import uuid
import zoneinfo

from automation.scheduler import ScheduleSpec, Scheduler
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import Orchestrator
from .journal import TaskJournal
from .models import (
    MissedRunPolicy,
    ScheduleRecord,
    ScheduleType,
    TaskPriority,
    TaskRecord,
    TaskState,
    TaskType,
)
from .notifications import Notification, NotificationManager, NotificationSeverity, NotificationType


class SchedulerAdapterError(RuntimeError):
    """Raised when scheduling fails or parameters are invalid."""


def compute_next_run(
    expression: str,
    schedule_type: ScheduleType,
    timezone_str: str = "UTC",
    from_time: datetime | None = None,
) -> datetime:
    """Compute the next UTC execution time for a schedule specification."""
    now_utc = from_time or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    try:
        target_tz = zoneinfo.ZoneInfo(timezone_str)
    except Exception:
        target_tz = timezone.utc

    now_local = now_utc.astimezone(target_tz)

    if schedule_type == ScheduleType.INTERVAL:
        raw_val = expression.lower().replace("interval:", "").strip()
        try:
            seconds = int(raw_val)
        except ValueError:
            seconds = 300
        seconds = max(1, seconds)
        next_utc = now_utc + timedelta(seconds=seconds)
        return next_utc

    elif schedule_type == ScheduleType.MARKET_SESSION:
        # Predefined Indian market session milestones in Asia/Kolkata
        milestones = {
            "PRE_MARKET": (9, 0),
            "MARKET_OPEN": (9, 15),
            "MID_DAY": (12, 30),
            "MARKET_CLOSE": (15, 30),
            "POST_MARKET": (16, 0),
        }
        key = expression.upper().strip()
        target_hour, target_min = milestones.get(key, (9, 15))

        target_time = now_local.replace(hour=target_hour, minute=target_min, second=0, microsecond=0)
        if target_time <= now_local:
            target_time += timedelta(days=1)

        # Advance through weekends (Saturday=5, Sunday=6)
        while target_time.weekday() in (5, 6):
            target_time += timedelta(days=1)

        return target_time.astimezone(timezone.utc)

    elif schedule_type == ScheduleType.CRON:
        # Simple robust cron expression evaluator (supports * and */N)
        parts = expression.strip().split()
        if len(parts) >= 2:
            min_part, hour_part = parts[0], parts[1]
            if min_part.startswith("*/"):
                step_mins = int(min_part.split("/")[1])
                curr_min = now_local.minute
                next_min_boundary = ((curr_min // step_mins) + 1) * step_mins
                candidate = now_local.replace(second=0, microsecond=0)
                if next_min_boundary >= 60:
                    candidate = (candidate + timedelta(hours=1)).replace(minute=next_min_boundary % 60)
                else:
                    candidate = candidate.replace(minute=next_min_boundary)
                return candidate.astimezone(timezone.utc)
            elif min_part.isdigit() and hour_part.isdigit():
                h, m = int(hour_part), int(min_part)
                candidate = now_local.replace(hour=h, minute=m, second=0, microsecond=0)
                if candidate <= now_local:
                    candidate += timedelta(days=1)
                return candidate.astimezone(timezone.utc)

        # Default fallback interval: 5 minutes
        return now_utc + timedelta(minutes=5)

    return now_utc + timedelta(minutes=5)


class SchedulerAdapter:
    """Adapts Jarvis recurring and one-off tasks to automation.scheduler and durable storage."""

    def __init__(
        self,
        scheduler: Scheduler | None = None,
        orchestrator: Orchestrator | None = None,
        notification_manager: NotificationManager | None = None,
        audit_log: AuditLog | None = None,
        journal: TaskJournal | None = None,
    ) -> None:
        self._scheduler = scheduler or Scheduler()
        self._orchestrator = orchestrator
        self._notification_manager = notification_manager or NotificationManager()
        self._audit_log = audit_log or AuditLog()
        self._journal = journal
        self._lock = RLock()
        self._registered_keys: dict[str, ScheduleSpec] = {}

    @property
    def scheduler(self) -> Scheduler:
        return self._scheduler

    def set_journal(self, journal: TaskJournal) -> None:
        self._journal = journal

    def set_orchestrator(self, orchestrator: Orchestrator) -> None:
        self._orchestrator = orchestrator

    # -------------------------------------------------------------------------
    # Canonical In-Memory Automation Scheduler Interface (Backwards-Compatible)
    # -------------------------------------------------------------------------

    def schedule_interval_task(
        self,
        name: str,
        interval_seconds: int,
        task_type: TaskType,
        instruction_text: str,
        idempotency_key: str | None = None,
        correlation_id: str | None = None,
    ) -> ScheduleSpec:
        """Register a recurring task through the canonical automation scheduler."""
        if not name.strip():
            raise SchedulerAdapterError("Schedule name must not be empty.")
        if interval_seconds <= 0:
            raise SchedulerAdapterError("interval_seconds must be positive.")

        key = idempotency_key or f"sched_{name}_{interval_seconds}"

        with self._lock:
            # Check duplicate idempotency key
            if key in self._registered_keys:
                raise SchedulerAdapterError(
                    f"A scheduled task with idempotency key '{key}' is already registered."
                )

            spec = ScheduleSpec(name=name, interval_seconds=interval_seconds)

            # Create wrapped execution job that delegates to Jarvis Orchestrator
            def wrapped_job() -> None:
                self._execute_scheduled_job(
                    name=name,
                    task_type=task_type,
                    instruction_text=instruction_text,
                    correlation_id=correlation_id,
                )

            # Register with the canonical automation.scheduler.Scheduler
            self._scheduler.register(spec, wrapped_job)
            self._registered_keys[key] = spec

            # If journal is attached, persist schedule definition
            if self._journal is not None:
                now = datetime.now(timezone.utc)
                next_run = now + timedelta(seconds=interval_seconds)
                sched_rec = ScheduleRecord(
                    schedule_id=f"sched_{uuid.uuid4().hex[:12]}",
                    name=name,
                    task_type=task_type,
                    schedule_type=ScheduleType.INTERVAL,
                    expression=str(interval_seconds),
                    timezone_str="UTC",
                    created_at=now,
                    updated_at=now,
                    next_run_at=next_run,
                    instruction=instruction_text,
                    metadata={"idempotency_key": key, "correlation_id": correlation_id},
                )
                self._journal.save_schedule(sched_rec)

            self._audit_log.record(
                event_id=f"sched_reg_{name}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=f"scheduler:{name}",
                outcome="SCHEDULED",
                details={
                    "name": name,
                    "interval_seconds": interval_seconds,
                    "task_type": task_type.value,
                    "idempotency_key": key,
                },
            )

            return spec

    def list_scheduled_jobs(self) -> Sequence[tuple[ScheduleSpec, Callable[[], None]]]:
        """Return registered in-memory jobs from the underlying scheduler."""
        return self._scheduler.jobs()

    # -------------------------------------------------------------------------
    # Durable Schedule Management Interface
    # -------------------------------------------------------------------------

    def create_schedule(
        self,
        name: str,
        task_type: TaskType,
        expression: str,
        schedule_type: ScheduleType = ScheduleType.INTERVAL,
        timezone_str: str = "UTC",
        missed_run_policy: MissedRunPolicy = MissedRunPolicy.RUN_IMMEDIATELY,
        instruction: str | None = None,
        is_enabled: bool = True,
        metadata: Mapping[str, Any] | None = None,
    ) -> ScheduleRecord:
        """Create and journal a persistent, durable schedule definition."""
        if not name.strip():
            raise SchedulerAdapterError("Schedule name must not be empty.")
        if not expression.strip():
            raise SchedulerAdapterError("Schedule expression must not be empty.")

        now = datetime.now(timezone.utc)
        next_run = compute_next_run(expression, schedule_type, timezone_str, now)
        schedule_id = f"sched_{uuid.uuid4().hex[:12]}"

        record = ScheduleRecord(
            schedule_id=schedule_id,
            name=name,
            task_type=task_type,
            schedule_type=schedule_type,
            expression=expression,
            timezone_str=timezone_str,
            is_enabled=is_enabled,
            is_paused=False,
            missed_run_policy=missed_run_policy,
            created_at=now,
            updated_at=now,
            next_run_at=next_run if is_enabled else None,
            instruction=instruction,
            metadata=dict(metadata or {}),
        )

        if self._journal is not None:
            self._journal.save_schedule(record)

        self._audit_log.record(
            event_id=f"schedule_create_{schedule_id}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"schedule:{schedule_id}",
            outcome="CREATED",
            details={"schedule_id": schedule_id, "name": name, "expression": expression},
        )
        return record

    def pause_schedule(self, schedule_id: str) -> ScheduleRecord:
        """Pause execution of a persistent schedule."""
        if self._journal is None:
            raise SchedulerAdapterError("No journal attached to manage persistent schedules.")
        sched = self._journal.get_schedule(schedule_id)
        if sched is None:
            raise SchedulerAdapterError(f"Schedule '{schedule_id}' not found.")

        now = datetime.now(timezone.utc)
        updated = ScheduleRecord(
            schedule_id=sched.schedule_id,
            name=sched.name,
            task_type=sched.task_type,
            schedule_type=sched.schedule_type,
            expression=sched.expression,
            timezone_str=sched.timezone_str,
            is_enabled=sched.is_enabled,
            is_paused=True,
            missed_run_policy=sched.missed_run_policy,
            created_at=sched.created_at,
            updated_at=now,
            last_run_at=sched.last_run_at,
            next_run_at=None,
            total_runs=sched.total_runs,
            instruction=sched.instruction,
            metadata=sched.metadata,
        )
        self._journal.save_schedule(updated)
        return updated

    def resume_schedule(self, schedule_id: str) -> ScheduleRecord:
        """Resume execution of a paused schedule."""
        if self._journal is None:
            raise SchedulerAdapterError("No journal attached to manage persistent schedules.")
        sched = self._journal.get_schedule(schedule_id)
        if sched is None:
            raise SchedulerAdapterError(f"Schedule '{schedule_id}' not found.")

        now = datetime.now(timezone.utc)
        next_run = compute_next_run(sched.expression, sched.schedule_type, sched.timezone_str, now)
        updated = ScheduleRecord(
            schedule_id=sched.schedule_id,
            name=sched.name,
            task_type=sched.task_type,
            schedule_type=sched.schedule_type,
            expression=sched.expression,
            timezone_str=sched.timezone_str,
            is_enabled=True,
            is_paused=False,
            missed_run_policy=sched.missed_run_policy,
            created_at=sched.created_at,
            updated_at=now,
            last_run_at=sched.last_run_at,
            next_run_at=next_run,
            total_runs=sched.total_runs,
            instruction=sched.instruction,
            metadata=sched.metadata,
        )
        self._journal.save_schedule(updated)
        return updated

    def edit_schedule(
        self,
        schedule_id: str,
        name: str | None = None,
        expression: str | None = None,
        schedule_type: ScheduleType | None = None,
        timezone_str: str | None = None,
        missed_run_policy: MissedRunPolicy | None = None,
        instruction: str | None = None,
    ) -> ScheduleRecord:
        """Edit an existing schedule definition."""
        if self._journal is None:
            raise SchedulerAdapterError("No journal attached to manage persistent schedules.")
        sched = self._journal.get_schedule(schedule_id)
        if sched is None:
            raise SchedulerAdapterError(f"Schedule '{schedule_id}' not found.")

        now = datetime.now(timezone.utc)
        eff_expr = expression or sched.expression
        eff_type = schedule_type or sched.schedule_type
        eff_tz = timezone_str or sched.timezone_str
        next_run = compute_next_run(eff_expr, eff_type, eff_tz, now) if not sched.is_paused else None

        updated = ScheduleRecord(
            schedule_id=sched.schedule_id,
            name=name or sched.name,
            task_type=sched.task_type,
            schedule_type=eff_type,
            expression=eff_expr,
            timezone_str=eff_tz,
            is_enabled=sched.is_enabled,
            is_paused=sched.is_paused,
            missed_run_policy=missed_run_policy or sched.missed_run_policy,
            created_at=sched.created_at,
            updated_at=now,
            last_run_at=sched.last_run_at,
            next_run_at=next_run,
            total_runs=sched.total_runs,
            instruction=instruction if instruction is not None else sched.instruction,
            metadata=sched.metadata,
        )
        self._journal.save_schedule(updated)
        return updated

    def delete_schedule(self, schedule_id: str) -> bool:
        """Delete a schedule definition."""
        if self._journal is None:
            return False
        return self._journal.delete_schedule(schedule_id)

    def list_schedules(self, enabled_only: bool = False) -> Sequence[ScheduleRecord]:
        """List all durable schedules from journal."""
        if self._journal is None:
            return ()
        return self._journal.list_schedules(enabled_only=enabled_only)

    def dispatch_due_schedules(self, now: datetime | None = None) -> Sequence[TaskRecord]:
        """Discover and dispatch tasks for due persistent schedules."""
        if self._journal is None:
            return ()

        eff_now = now or datetime.now(timezone.utc)
        if eff_now.tzinfo is None:
            eff_now = eff_now.replace(tzinfo=timezone.utc)

        due_schedules = self._journal.claim_due_schedules(now=eff_now)
        dispatched_tasks: list[TaskRecord] = []

        for sched in due_schedules:
            # Handle missed run policy
            is_stale = sched.next_run_at is not None and (eff_now - sched.next_run_at).total_seconds() > 3600
            if is_stale and sched.missed_run_policy == MissedRunPolicy.SKIP:
                # Skip execution, advance next_run_at
                next_run = compute_next_run(sched.expression, sched.schedule_type, sched.timezone_str, eff_now)
                self._journal.save_schedule(
                    ScheduleRecord(
                        schedule_id=sched.schedule_id,
                        name=sched.name,
                        task_type=sched.task_type,
                        schedule_type=sched.schedule_type,
                        expression=sched.expression,
                        timezone_str=sched.timezone_str,
                        is_enabled=sched.is_enabled,
                        is_paused=sched.is_paused,
                        missed_run_policy=sched.missed_run_policy,
                        created_at=sched.created_at,
                        updated_at=eff_now,
                        last_run_at=sched.last_run_at,
                        next_run_at=next_run,
                        total_runs=sched.total_runs,
                        instruction=sched.instruction,
                        metadata=sched.metadata,
                    )
                )
                continue
            elif is_stale and sched.missed_run_policy == MissedRunPolicy.FAIL_CLOSED:
                # Pause schedule and alert
                self.pause_schedule(sched.schedule_id)
                self._notification_manager.notify(
                    Notification(
                        notification_id=f"notif_missed_{sched.schedule_id}_{int(eff_now.timestamp())}",
                        notification_type=NotificationType.SCHEDULER_UNAVAILABLE,
                        severity=NotificationSeverity.WARNING,
                        title=f"Schedule Missed: {sched.name}",
                        message=f"Schedule '{sched.name}' was overdue by >1h and paused under FAIL_CLOSED policy.",
                        timestamp=eff_now,
                    )
                )
                continue

            # Create task record with duplicate dispatch protection
            idemp_key = f"sched_{sched.schedule_id}_{int((sched.next_run_at or eff_now).timestamp())}"
            task_id = f"task_{uuid.uuid4().hex[:12]}"
            meta = dict(sched.metadata)
            if sched.instruction:
                meta["instruction"] = sched.instruction
            meta["schedule_id"] = sched.schedule_id

            task_rec = TaskRecord(
                task_id=task_id,
                task_type=sched.task_type,
                description=f"Scheduled execution of '{sched.name}'",
                state=TaskState.PENDING,
                created_at=eff_now,
                updated_at=eff_now,
                due_at=eff_now,
                idempotency_key=idemp_key,
                correlation_id=f"corr_{sched.schedule_id}",
                priority=TaskPriority.NORMAL,
                metadata=meta,
            )

            # Persist task and advance schedule
            try:
                self._journal.save(task_rec)
                dispatched_tasks.append(task_rec)
            except Exception as e:
                logger.error("Failed to enqueue scheduled task for %s: %s", sched.name, e)

            next_run = compute_next_run(sched.expression, sched.schedule_type, sched.timezone_str, eff_now)
            updated_sched = ScheduleRecord(
                schedule_id=sched.schedule_id,
                name=sched.name,
                task_type=sched.task_type,
                schedule_type=sched.schedule_type,
                expression=sched.expression,
                timezone_str=sched.timezone_str,
                is_enabled=sched.is_enabled,
                is_paused=sched.is_paused,
                missed_run_policy=sched.missed_run_policy,
                created_at=sched.created_at,
                updated_at=eff_now,
                last_run_at=eff_now,
                next_run_at=next_run,
                total_runs=sched.total_runs + 1,
                instruction=sched.instruction,
                metadata=sched.metadata,
            )
            self._journal.save_schedule(updated_sched)

        return tuple(dispatched_tasks)

    # -------------------------------------------------------------------------
    # Internal Execution Helper
    # -------------------------------------------------------------------------

    def _execute_scheduled_job(
        self,
        name: str,
        task_type: TaskType,
        instruction_text: str,
        correlation_id: str | None = None,
    ) -> None:
        """Execute scheduled task through Orchestrator and notify outcome."""
        now = datetime.now(timezone.utc)
        if self._orchestrator is None:
            self._notification_manager.notify(
                Notification(
                    notification_id=f"notif_no_orch_{name}_{int(now.timestamp())}",
                    notification_type=NotificationType.SCHEDULER_UNAVAILABLE,
                    severity=NotificationSeverity.ERROR,
                    title=f"Scheduler Error: {name}",
                    message="No active Orchestrator configured to run scheduled task.",
                    timestamp=now,
                    correlation_id=correlation_id,
                )
            )
            return

        try:
            res = self._orchestrator.execute_text(instruction_text)

            if res.status.value == "COMPLETED":
                self._notification_manager.notify(
                    Notification(
                        notification_id=f"notif_comp_{name}_{int(now.timestamp())}",
                        notification_type=NotificationType.TASK_COMPLETED,
                        severity=NotificationSeverity.INFO,
                        title=f"Task Completed: {name}",
                        message=f"Scheduled {task_type.value} completed successfully in {res.total_duration_ms}ms.",
                        timestamp=now,
                        correlation_id=correlation_id,
                    )
                )
            else:
                self._notification_manager.notify(
                    Notification(
                        notification_id=f"notif_fail_{name}_{int(now.timestamp())}",
                        notification_type=NotificationType.TASK_FAILED,
                        severity=NotificationSeverity.WARNING,
                        title=f"Task Failed: {name}",
                        message=f"Scheduled {task_type.value} failed: {res.error or 'Unknown error'}",
                        timestamp=now,
                        correlation_id=correlation_id,
                    )
                )

        except Exception as e:
            self._notification_manager.notify(
                Notification(
                    notification_id=f"notif_exc_{name}_{int(now.timestamp())}",
                    notification_type=NotificationType.TASK_FAILED,
                    severity=NotificationSeverity.ERROR,
                    title=f"Task Error: {name}",
                    message=f"Exception while executing {name}: {str(e)}",
                    timestamp=now,
                    correlation_id=correlation_id,
                )
            )
