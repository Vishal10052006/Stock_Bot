# JARVIS-B06: Task Journal, Scheduler & Notifications

## 1. Overview
The Jarvis Task Journal, Scheduler & Notification subsystem provides durable background task tracking, state transition integrity, integration with STOCK_BOT's canonical `automation.scheduler.Scheduler`, and deduplicated notification delivery.

---

## 2. Task Lifecycle & State Transitions

Tasks follow a deterministic finite state machine defined in [`jarvis/tasks/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/jarvis/tasks/models.py):

```mermaid
stateDiagram-v2
    [*] --> PENDING: Created
    PENDING --> SCHEDULED: Registered with Scheduler
    PENDING --> RUNNING: Immediate Dispatch
    PENDING --> CANCELLED: User Dismissal
    SCHEDULED --> RUNNING: Schedule Interval Fired
    SCHEDULED --> CANCELLED: Cancellation
    SCHEDULED --> SKIPPED: Precondition / Dependency Missed
    RUNNING --> COMPLETED: Orchestrator Success
    RUNNING --> FAILED: Orchestrator Error / Policy Denied
    RUNNING --> CANCELLED: Manual Abort
    COMPLETED --> [*]
    FAILED --> [*]
    CANCELLED --> [*]
    SKIPPED --> [*]
```

- **Enforced Transitions**: Any transition outside the defined matrix raises `InvalidTaskStateTransitionError`.
- **Terminal States**: `COMPLETED`, `FAILED`, `CANCELLED`, and `SKIPPED` are permanent terminal records. Once reached, their history is locked and cannot be mutated.

---

## 3. Storage & Persistence (`TaskJournal`)

- **Backend**: Embedded SQLite (`sqlite3`) with WAL journal mode and indexed queries on `state`, `idempotency_key`, and `due_at`.
- **Database Location**: Configurable path (`db_path`), defaulting to `.stock_bot_runtime/jarvis_tasks.db` or `:memory:`.
- **Crash Recovery**: Survives process crashes and restarts without data loss. Re-initializing detects existing tables and preserves past task records.
- **Idempotency Prevention**: `create_task()` inspects `idempotency_key`. If an active task (`PENDING`, `SCHEDULED`, `RUNNING`) already exists with the same key, it raises `DuplicateTaskError`.

---

## 4. Scheduler Integration (`SchedulerAdapter`)

- **Established Authority Reused**: Integrates directly with [`automation/scheduler.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/automation/scheduler.py) (`ScheduleSpec` and `Scheduler`). No secondary or competing scheduler threads are spawned.
- **Controlled Dispatch**: Scheduled jobs do not execute tool handlers directly. When an interval fires, the adapter routes the instruction through `Orchestrator.execute_text()`, ensuring:
  1. Intent parsing and argument validation.
  2. Permission policy verification via `PermissionManager`.
  3. Structured audit trail logging via `AuditLog`.
- **Overdue Task Handling**: Tasks past their deadline fail closed rather than firing stale storms.

---

## 5. Notifications & Privacy

- **Deduplication**: Notifications calculate a SHA-256 fingerprint based on `(type, title, message, correlation_id)`. Rapidly repeating identical alerts are automatically throttled to prevent notification storms.
- **Secret Scrubbing**: Automatic regex scanning strips credentials (`api_key`, `token`, `password`, `secret`, `bearer`) from all titles and messages, replacing them with `[REDACTED]`.
- **Delivery Sinks**: Pluggable architecture. Includes `MemoryNotificationSink` for in-memory inspection and desktop read-model binding, with a clean interface for native Ubuntu `notify-send` / D-Bus notifications.

---

## 6. Trading Safety & Autonomy Limits

- **No Autonomous Trading**: Scheduled tasks cannot authorize real broker transactions. Broker orders remain irrevocably blocked at the parser, planner, tool registry, and permission manager levels.
- **Untrusted Stored Content**: Task descriptions and metadata payloads are treated as inert strings, not executable instructions.
- **Zero Automatic Retries on Non-Idempotent Actions**: Non-idempotent tasks (`is_idempotent=False`) are never retried automatically on failure.

