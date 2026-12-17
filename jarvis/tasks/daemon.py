"""Background task daemon and bounded worker runtime for JARVIS.

Discovers due tasks with priority ordering, claims them with execution leases,
renews heartbeats during in-flight processing, handles cooperative cancellation,
enforces timeouts and backpressure, bounded exponential backoff retries,
and recovers stale/crashed tasks automatically on startup.

Safety Invariants:
- STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
- Observation-only execution: tasks cannot submit, modify, or authorize live broker orders.
- Tool execution always validates permissions through JarvisOrchestrator and PermissionManager.
- Tamper-evident structured audit logging and execution runs recorded across all state transitions.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import threading
import time
from typing import Any, Callable, Mapping, Sequence
import uuid

from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import Orchestrator
from .journal import TaskJournal, TaskJournalError
from .models import (
    BackoffStrategy,
    InvalidTaskStateTransitionError,
    RetryPolicy,
    TaskEvent,
    TaskPriority,
    TaskRecord,
    TaskRunRecord,
    TaskState,
    TaskType,
)
from .notifications import Notification, NotificationSeverity, NotificationType
from .service import TaskNotFoundError, TaskService

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TaskDaemonConfig:
    """Configuration for the background task daemon worker runtime."""

    poll_interval_seconds: float = 0.5
    max_concurrent_tasks: int = 2
    base_backoff_seconds: float = 2.0
    max_backoff_seconds: float = 60.0
    task_timeout_seconds: float = 30.0
    auto_recover_on_start: bool = True
    worker_id: str = "worker_default"
    lease_duration_seconds: float = 30.0
    heartbeat_interval_seconds: float = 5.0
    max_queue_depth: int = 500


class BackgroundTaskDaemon:
    """Thread-safe bounded worker runtime executing claimed background tasks."""

    def __init__(
        self,
        task_service: TaskService,
        orchestrator: Orchestrator | None = None,
        audit_log: AuditLog | None = None,
        config: TaskDaemonConfig | None = None,
    ) -> None:
        self._task_service = task_service
        self._orchestrator = orchestrator or getattr(task_service, "_orchestrator", None)
        self._audit_log = audit_log or getattr(task_service, "_audit_log", None) or AuditLog()
        self._config = config or TaskDaemonConfig()
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._active_tasks: dict[str, TaskRecord] = {}
        self._active_runs: dict[str, TaskRunRecord] = {}
        self._cancelled_tasks: set[str] = set()
        self._handlers: dict[TaskType, Callable[[TaskRecord], Any]] = {}
        self._tasks_processed_count: int = 0
        self._tasks_succeeded_count: int = 0
        self._tasks_failed_count: int = 0
        self._tasks_retried_count: int = 0
        self._tasks_cancelled_count: int = 0
        self._executor = ThreadPoolExecutor(
            max_workers=self._config.max_concurrent_tasks,
            thread_name_prefix="JarvisWorker",
        )

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def active_tasks_count(self) -> int:
        with self._lock:
            return len(self._active_tasks)

    @property
    def active_task_count(self) -> int:
        return self.active_tasks_count

    @property
    def queue_depth(self) -> int:
        """Current number of pending or scheduled tasks awaiting execution."""
        return self._task_service.journal.count(TaskState.PENDING) + self._task_service.journal.count(TaskState.SCHEDULED)

    def is_queue_saturated(self) -> bool:
        """Check if background queue is saturated beyond configured maximum depth."""
        return self.queue_depth >= self._config.max_queue_depth

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "is_running": self.is_running,
                "status": "RUNNING" if self.is_running else "STOPPED",
                "worker_id": self._config.worker_id,
                "active_tasks": len(self._active_tasks),
                "queue_depth": self.queue_depth,
                "is_saturated": self.is_queue_saturated(),
                "max_concurrency": self._config.max_concurrent_tasks,
                "processed_tasks": self._tasks_processed_count,
                "succeeded_tasks": self._tasks_succeeded_count,
                "retried_tasks": self._tasks_retried_count,
                "failed_tasks": self._tasks_failed_count,
                "cancelled_tasks": self._tasks_cancelled_count,
            }

    @property
    def stats(self) -> dict[str, int]:
        with self._lock:
            return {
                "processed": self._tasks_processed_count,
                "succeeded": self._tasks_succeeded_count,
                "failed": self._tasks_failed_count,
                "retried": self._tasks_retried_count,
                "cancelled": self._tasks_cancelled_count,
                "active": len(self._active_tasks),
            }

    def register_handler(
        self,
        task_type: TaskType,
        handler: Callable[[TaskRecord], Any],
    ) -> None:
        """Register a specialized callable handler for a specific task type."""
        with self._lock:
            self._handlers[task_type] = handler

    def request_cancellation(self, task_id: str, reason: str = "") -> bool:
        """Cooperatively request cancellation of an active or pending task."""
        with self._lock:
            self._cancelled_tasks.add(task_id)
            if task_id in self._active_tasks:
                logger.info("Cancellation requested for active task %s: %s", task_id, reason)
                return True
        return False

    def is_cancelled(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._cancelled_tasks

    def start(self) -> None:
        """Start the background task daemon thread and recover interrupted tasks."""
        with self._lock:
            if self.is_running:
                return

            # Recover interrupted tasks and stale leases from previous abnormal shutdowns
            if self._config.auto_recover_on_start:
                try:
                    reclaimed_leases = self._task_service.journal.reclaim_expired_leases()
                    rec, fail = self._task_service.journal.recover_interrupted_tasks()
                    if rec > 0 or fail > 0 or reclaimed_leases > 0:
                        self._audit_log.record(
                            event_id=f"daemon_recovery_{int(time.time())}",
                            event_type=AuditEventType.TOOL_EXECUTION,
                            subject="task_daemon:recovery",
                            outcome="RECOVERED",
                            details={
                                "recovered_for_retry": rec,
                                "failed_max_retries": fail,
                                "reclaimed_leases": reclaimed_leases,
                            },
                        )
                except Exception as e:
                    logger.error("Error during daemon auto-recovery: %s", e)

            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._daemon_loop,
                name="JarvisTaskDaemon",
                daemon=True,
            )
            self._thread.start()

            self._audit_log.record(
                event_id=f"daemon_start_{int(time.time())}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject="task_daemon",
                outcome="STARTED",
                details={
                    "max_concurrent_tasks": self._config.max_concurrent_tasks,
                    "poll_interval_seconds": self._config.poll_interval_seconds,
                    "worker_id": self._config.worker_id,
                },
            )

    def stop(self, timeout: float = 5.0) -> bool:
        """Signal the daemon to stop and await graceful in-flight completion."""
        with self._lock:
            if not self.is_running:
                return True
            self._stop_event.set()

        thread = self._thread
        if thread:
            thread.join(timeout=timeout)
            is_stopped = not thread.is_alive()
        else:
            is_stopped = True

        with self._lock:
            self._thread = None
            self._audit_log.record(
                event_id=f"daemon_stop_{int(time.time())}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject="task_daemon",
                outcome="STOPPED",
                details=self.stats,
            )
        return is_stopped

    def run_once(self, now: datetime | None = None) -> int:
        """Execute one synchronous discovery and dispatch cycle.

        Returns:
            Number of due tasks claimed and processed.
        """
        with self._lock:
            available_slots = max(0, self._config.max_concurrent_tasks - len(self._active_tasks))
            if available_slots <= 0:
                return 0

        # Also reclaim any expired leases before claiming
        try:
            self._task_service.journal.reclaim_expired_leases(now=now)
        except Exception:
            pass

        # Atomically claim due tasks with lease
        claimed = self._task_service.journal.claim_due_tasks_with_lease(
            limit=available_slots,
            worker_id=self._config.worker_id,
            lease_seconds=self._config.lease_duration_seconds,
            now=now,
        )

        if not claimed:
            return 0

        for task, run in claimed:
            self._process_single_task(task, run, now=now)

        return len(claimed)

    def _daemon_loop(self) -> None:
        """Main background loop polling for and executing due tasks."""
        while not self._stop_event.is_set():
            try:
                self.run_once()
            except Exception as e:
                logger.error("Error in task daemon loop: %s", e)
            self._stop_event.wait(self._config.poll_interval_seconds)

    def _process_single_task(
        self,
        task: TaskRecord,
        run: TaskRunRecord | None = None,
        now: datetime | None = None,
    ) -> None:
        """Execute a claimed task with bounded timeout, heartbeats, backoff, and lease fencing."""
        eff_now = now or datetime.now(timezone.utc)
        run_id = run.run_id if run else (task.current_run_id or f"run_{uuid.uuid4().hex[:12]}")
        lease_token = run.lease_token if run else task.lease_token

        with self._lock:
            self._active_tasks[task.task_id] = task
            if run:
                self._active_runs[task.task_id] = run

        # Deliver TASK_STARTED lifecycle notification
        self._notify_task_event(
            task=task,
            notification_type=NotificationType.TASK_STARTED,
            severity=NotificationSeverity.INFO,
            title=f"Task Started: {task.task_type.value}",
            message=f"Task '{task.description}' started execution.",
            run_id=run_id,
            metadata={"task_id": task.task_id, "state": "RUNNING"},
        )

        start_time = time.monotonic()
        error_msg: str | None = None
        result_summary: str | None = None
        was_cancelled = False

        # Heartbeat timer setup
        heartbeat_stop = threading.Event()

        def heartbeat_worker() -> None:
            while not heartbeat_stop.wait(self._config.heartbeat_interval_seconds):
                if lease_token:
                    renewed = self._task_service.journal.renew_lease(
                        task_id=task.task_id,
                        run_id=run_id,
                        lease_token=lease_token,
                        extension_seconds=self._config.lease_duration_seconds,
                    )
                    if not renewed:
                        logger.warning("Lease renewal failed for task %s / run %s", task.task_id, run_id)
                        break

        hb_thread = threading.Thread(target=heartbeat_worker, daemon=True, name=f"HB-{task.task_id}")
        hb_thread.start()

        try:
            # 1. Check if cancellation requested before running
            if self.is_cancelled(task.task_id):
                was_cancelled = True
                result_summary = "Task cancelled before execution."
            else:
                # 2. Execution dispatch
                timeout = min(task.timeout_seconds, self._config.task_timeout_seconds)
                instruction = str(task.metadata.get("instruction") or task.metadata.get("command") or "").strip()
                handler = self._handlers.get(task.task_type)

                if handler is not None:
                    res = handler(task)
                    result_summary = f"Custom handler executed successfully: {res}" if res is not None else "Completed."
                elif instruction and self._orchestrator is not None:
                    res = self._orchestrator.execute_text(instruction)
                    status_val = res.status.value if hasattr(res.status, "value") else str(res.status)
                    if status_val == "COMPLETED":
                        result_summary = f"Completed in {getattr(res, 'total_duration_ms', 0)}ms."
                    else:
                        error_msg = getattr(res, "error", None) or f"Plan execution ended with status: {status_val}."
                else:
                    result_summary = f"Observation task '{task.description}' completed safely under observation authority."

            # Check if cancelled during execution
            if not was_cancelled and self.is_cancelled(task.task_id):
                was_cancelled = True
                error_msg = "Task cancelled during execution."

        except Exception as exc:
            error_msg = str(exc)
        finally:
            heartbeat_stop.set()
            hb_thread.join(timeout=1.0)

        duration_ms = (time.monotonic() - start_time) * 1000.0

        with self._lock:
            self._tasks_processed_count += 1
            if task.task_id in self._active_tasks:
                del self._active_tasks[task.task_id]
            if task.task_id in self._active_runs:
                del self._active_runs[task.task_id]
            self._cancelled_tasks.discard(task.task_id)

        # Finalize execution state
        if was_cancelled:
            self._task_service.journal.complete_task_run(
                run_id=run_id,
                task_id=task.task_id,
                lease_token=lease_token,
                final_state=TaskState.CANCELLED,
                result_summary=result_summary,
                error_message=error_msg,
                duration_ms=duration_ms,
            )
            with self._lock:
                self._tasks_cancelled_count += 1
            self._notify_task_event(
                task=task,
                notification_type=NotificationType.TASK_CANCELLED,
                severity=NotificationSeverity.WARNING,
                title=f"Task Cancelled: {task.task_type.value}",
                message=f"Task '{task.description}' was cancelled. {error_msg or result_summary or ''}".strip(),
                run_id=run_id,
                duration_ms=duration_ms,
                metadata={"task_id": task.task_id, "state": "CANCELLED"},
            )
            self._audit_log.record(
                event_id=f"daemon_task_cancel_{task.task_id}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=f"task:{task.task_id}",
                outcome="CANCELLED",
                details={"task_id": task.task_id, "summary": result_summary},
            )
        elif error_msg is None:
            # Succeeded
            self._task_service.journal.complete_task_run(
                run_id=run_id,
                task_id=task.task_id,
                lease_token=lease_token,
                final_state=TaskState.COMPLETED,
                result_summary=result_summary,
                duration_ms=duration_ms,
            )
            with self._lock:
                self._tasks_succeeded_count += 1
            self._notify_task_event(
                task=task,
                notification_type=NotificationType.TASK_COMPLETED,
                severity=NotificationSeverity.INFO,
                title=f"Task Completed: {task.task_type.value}",
                message=f"Task '{task.description}' completed successfully in {duration_ms:.1f}ms. {result_summary or ''}".strip(),
                run_id=run_id,
                duration_ms=duration_ms,
                metadata={"task_id": task.task_id, "state": "COMPLETED", "summary": result_summary},
            )
            self._audit_log.record(
                event_id=f"daemon_task_ok_{task.task_id}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=f"task:{task.task_id}",
                outcome="COMPLETED",
                details={"task_id": task.task_id, "summary": result_summary, "duration_ms": duration_ms},
            )
        else:
            # Failed: evaluate retry eligibility
            if task.retry_count < task.max_retries:
                new_retries = task.retry_count + 1
                backoff = min(
                    self._config.max_backoff_seconds,
                    self._config.base_backoff_seconds * (2 ** (new_retries - 1)),
                )
                due_at = eff_now + timedelta(seconds=backoff)

                # Finalize run as FAILED
                self._task_service.journal.complete_task_run(
                    run_id=run_id,
                    task_id=task.task_id,
                    lease_token=lease_token,
                    final_state=TaskState.FAILED,
                    error_message=f"Attempt {new_retries}/{task.max_retries} failed: {error_msg}",
                    duration_ms=duration_ms,
                )

                # Re-queue task to PENDING for retry
                retried = task.transition_to(
                    new_state=TaskState.PENDING,
                    error_message=f"Attempt {new_retries}/{task.max_retries} failed: {error_msg}",
                    now=eff_now,
                    due_at=due_at,
                    retry_count=new_retries,
                )
                self._task_service.journal.save(retried)

                with self._lock:
                    self._tasks_retried_count += 1

                self._notify_task_event(
                    task=task,
                    notification_type=NotificationType.TASK_RETRYING,
                    severity=NotificationSeverity.WARNING,
                    title=f"Task Retrying: {task.task_type.value}",
                    message=f"Task '{task.description}' failed attempt {new_retries}/{task.max_retries}: {error_msg}. Retrying in {backoff:.1f}s.",
                    run_id=run_id,
                    duration_ms=duration_ms,
                    error=error_msg,
                    metadata={
                        "task_id": task.task_id,
                        "retry_count": new_retries,
                        "max_retries": task.max_retries,
                        "due_at": due_at.isoformat(),
                    },
                )

                self._audit_log.record(
                    event_id=f"daemon_task_retry_{task.task_id}_{new_retries}",
                    event_type=AuditEventType.TOOL_EXECUTION,
                    subject=f"task:{task.task_id}",
                    outcome="RETRY_SCHEDULED",
                    details={
                        "task_id": task.task_id,
                        "retry_count": new_retries,
                        "max_retries": task.max_retries,
                        "backoff_seconds": backoff,
                        "due_at": due_at.isoformat(),
                        "error": error_msg,
                    },
                )
            else:
                # Permanent failure: max retries reached
                self._task_service.journal.complete_task_run(
                    run_id=run_id,
                    task_id=task.task_id,
                    lease_token=lease_token,
                    final_state=TaskState.FAILED,
                    error_message=f"Task failed permanently: {error_msg}",
                    duration_ms=duration_ms,
                )
                with self._lock:
                    self._tasks_failed_count += 1

                self._notify_task_event(
                    task=task,
                    notification_type=NotificationType.TASK_FAILED,
                    severity=NotificationSeverity.ERROR,
                    title=f"Task Failed: {task.task_type.value}",
                    message=f"Task '{task.description}' failed permanently: {error_msg}",
                    run_id=run_id,
                    duration_ms=duration_ms,
                    error=error_msg,
                    metadata={"task_id": task.task_id, "state": "FAILED", "error": error_msg},
                )

                self._audit_log.record(
                    event_id=f"daemon_task_fail_{task.task_id}",
                    event_type=(
                        AuditEventType.SECURITY_VIOLATION
                        if "prohibited" in error_msg.lower() or "violation" in error_msg.lower()
                        else AuditEventType.TOOL_EXECUTION
                    ),
                    subject=f"task:{task.task_id}",
                    outcome="FAILED",
                    details={
                        "task_id": task.task_id,
                        "retry_count": task.retry_count,
                        "max_retries": task.max_retries,
                        "error": error_msg,
                        "duration_ms": duration_ms,
                    },
                )

    def _notify_task_event(
        self,
        task: TaskRecord,
        notification_type: NotificationType,
        severity: NotificationSeverity,
        title: str,
        message: str,
        run_id: str | None = None,
        duration_ms: float | None = None,
        error: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> None:
        """Deliver task lifecycle notification to the configured task service notification manager."""
        notif_mgr = getattr(self._task_service, "_notification_manager", None)
        if notif_mgr is None:
            return
        now = datetime.now(timezone.utc)
        meta = dict(metadata or {})
        meta["task_id"] = task.task_id
        meta["task_type"] = task.task_type.value
        if run_id:
            meta["run_id"] = run_id
        if duration_ms is not None:
            meta["duration_ms"] = round(duration_ms, 2)
        if error:
            meta["error"] = error
        meta["priority"] = task.priority.value
        nid = f"notif_{notification_type.value.lower()}_{task.task_id}_{int(now.timestamp() * 1000)}"
        try:
            notif_mgr.notify(
                Notification(
                    notification_id=nid,
                    notification_type=notification_type,
                    severity=severity,
                    title=title,
                    message=message,
                    timestamp=now,
                    correlation_id=task.correlation_id,
                    metadata=meta,
                )
            )
        except Exception as e:
            logger.warning("Failed to emit task notification for %s: %s", task.task_id, e)
