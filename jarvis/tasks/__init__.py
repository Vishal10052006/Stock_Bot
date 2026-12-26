"""Jarvis task journal, scheduler adapter, registry, and notifications subsystem."""

from .daemon import BackgroundTaskDaemon, TaskDaemonConfig
from .journal import TaskJournal, TaskJournalError
from .models import (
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
from .notifications import (
    MemoryNotificationSink,
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationSink,
    NotificationStore,
    NotificationType,
    PersistentNotificationStore,
)
from .registry import SafetyViolationError, TaskHandlerError, TaskRegistry
from .scheduler_adapter import SchedulerAdapter, SchedulerAdapterError, compute_next_run
from .service import DuplicateTaskError, TaskNotFoundError, TaskService

__all__ = [
    "BackoffStrategy",
    "BackgroundTaskDaemon",
    "DuplicateTaskError",
    "InvalidTaskStateTransitionError",
    "MemoryNotificationSink",
    "MissedRunPolicy",
    "Notification",
    "NotificationManager",
    "NotificationSeverity",
    "NotificationSink",
    "NotificationStore",
    "NotificationType",
    "PersistentNotificationStore",
    "RetryPolicy",
    "SafetyViolationError",
    "ScheduleRecord",
    "ScheduleType",
    "SchedulerAdapter",
    "SchedulerAdapterError",
    "TaskDaemonConfig",
    "TaskErrorContract",
    "TaskEvent",
    "TaskHandlerError",
    "TaskJournal",
    "TaskJournalError",
    "TaskNotFoundError",
    "TaskPriority",
    "TaskRecord",
    "TaskRegistry",
    "TaskResultContract",
    "TaskRunRecord",
    "TaskService",
    "TaskState",
    "TaskType",
    "compute_next_run",
]
