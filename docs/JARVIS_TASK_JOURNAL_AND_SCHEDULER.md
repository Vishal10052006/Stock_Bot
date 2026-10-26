# JARVIS-B06: Task Journal, Scheduler & Production Worker Subsystem

## 1. Overview
The Jarvis Task Journal, Scheduler & Production Worker subsystem provides a durable, thread-safe, bounded, priority-ordered orchestration engine integrated across the entire STOCK_BOT architecture. It transforms the initial prototype into an auditable background orchestration system governed strictly by observation authority with zero live-broker leakages.

---

## 2. Architecture & Subsystem Boundary

```
+---------------------------------------------------------------------------------------+
|                                    OPERATOR UI                                        |
|  Tasks & Scheduler Dashboard: Metrics | Creation Modals | Active Tasks | Schedules    |
+---------------------------------------------------------------------------------------+
                                           |
                               REST API (/api/tasks/*)
                                           v
+---------------------------------------------------------------------------------------+
|                                  TASK SERVICE                                         |
|  Lifecycle Transitions | Idempotency Fencing | Event Audit Trail | Priority Mapping   |
+---------------------------------------------------------------------------------------+
         |                                 |                                 |
         v                                 v                                 v
+------------------+             +-------------------+             +--------------------+
|  TASK JOURNAL    |             |  BOUNDED WORKER   |             | SCHEDULER ADAPTER  |
|  SQLite (WAL)    |             |  DAEMON RUNTIME   |             | Recurring & Market |
|  - task_journal  |             |  - Priority Queue |             | - IST / UTC Zones  |
|  - task_runs     | <=========> |  - Lease Heartbeat| <=========> | - Missed-Run Policy|
|  - task_events   |             |  - Fenced Commit  |             | - Duplicate Shield |
|  - task_schedules|             |  - Timeouts/Cancel|             | - Pause/Resume/Edit|
+------------------+             +-------------------+             +--------------------+
                                           |
                                           v
                         +-----------------------------------+
                         |       TYPED TASK REGISTRY         |
                         |  - MARKET_SCAN                    |
                         |  - PAPER_PORTFOLIO_REVIEW         |
                         |  - SYSTEM_HEALTH_CHECK            |
                         |  - RESEARCH_INGESTION             |
                         |  - STRATEGY_EXPERIMENT            |
                         |  - SCREEN_OBSERVER_CHECK          |
                         |  - SCHEDULED_REMINDER             |
                         |  * LIVE BROKER STRICTLY LOCKED *  |
                         +-----------------------------------+
```

---

## 3. Task Lifecycle & Deterministic State Machine

Tasks follow an explicit deterministic finite state machine defined in [`jarvis/tasks/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/jarvis/tasks/models.py):

```mermaid
stateDiagram-v2
    [*] --> PENDING: Created
    PENDING --> SCHEDULED: Registered with Scheduler
    PENDING --> RUNNING: Claimed by Worker Lease
    PENDING --> CANCELLED: User Dismissal
    SCHEDULED --> RUNNING: Schedule Interval Fired
    SCHEDULED --> CANCELLED: Cancellation
    SCHEDULED --> SKIPPED: Precondition / Dependency Missed
    RUNNING --> COMPLETED: Execution Success
    RUNNING --> FAILED: Execution Error / Timeout
    RUNNING --> CANCELLED: Cooperative Manual Abort
    RUNNING --> PENDING: Lease Expiry / Interruption Retry
    FAILED --> PENDING: Manual Retry
    CANCELLED --> PENDING: Manual Retry
    SKIPPED --> PENDING: Manual Retry
    COMPLETED --> [*]
```

- **Enforced Transitions**: Any transition outside the defined matrix raises `InvalidTaskStateTransitionError`.
- **Terminal Success State**: `COMPLETED` is permanent and locked against further mutations.

---

## 4. Multi-Table Durable Storage (`TaskJournal`)

- **Backend**: Embedded SQLite (`sqlite3`) in WAL journal mode with synchronous=NORMAL and 5000ms busy timeout.
- **Location**: `.stock_bot_runtime/jarvis_tasks.db` or in-memory `:memory:`.
- **Relational Tables**:
  1. `task_journal`: Task definitions, state, priority, timeout, retry policy, active lease token, lease expiry.
  2. `task_runs`: Execution attempts, run IDs, start/completion timestamps, duration_ms, worker ID, lease token, result summary, error traces.
  3. `task_events`: Chronological audit trail of lifecycle events (`TASK_CLAIMED`, `LEASE_EXPIRED`, `RUN_COMPLETED`, etc.).
  4. `task_schedules`: Persistent schedule records with cron/interval/market session expressions, timezone, enabled/paused flags, and missed-run policies.
- **Crash Recovery & Lease Reclaim**:
  - `reclaim_expired_leases()`: Auto-detects abandoned running tasks whose worker heartbeats expired, re-queuing them for bounded retry.
  - `recover_interrupted_tasks()`: Recovers interrupted running tasks upon process startup.

---

## 5. Bounded Worker Runtime & Concurrency Leases

- **Bounded Worker Pool**: `ThreadPoolExecutor` capped at `max_concurrent_tasks` (default 2, configurable).
- **Priority Queueing**: Tasks claimed ordered by `priority DESC (CRITICAL=40 > HIGH=30 > NORMAL=20 > LOW=10), due_at ASC, created_at ASC`.
- **Execution Leases & Fencing**: Tasks are claimed with an exclusive lease token and expiry (e.g. 30s). Worker background threads send periodic heartbeats every 5s (`renew_lease`). Final completion requires a matching lease token, preventing stale workers from overwriting subsequent runs.
- **Cooperative Cancellation**: `request_cancellation(task_id)` sets cooperative cancellation flags checked before and during task execution.
- **Timeout Monitoring**: Enforces task-specific and daemon timeouts.

---

## 6. Durable Scheduling & Timezones (`SchedulerAdapter`)

- **Supported Patterns**:
  - `INTERVAL`: Seconds (e.g., `300` for 5m).
  - `MARKET_SESSION`: Milestones in Indian Standard Time (`PRE_MARKET` 09:00, `MARKET_OPEN` 09:15, `MID_DAY` 12:30, `MARKET_CLOSE` 15:30, `POST_MARKET` 16:00 IST), automatically advancing across weekends.
  - `CRON`: Standard expressions (e.g., `*/15 * * * *`).
- **Timezone Safety**: Python `zoneinfo` (`Asia/Kolkata`, `UTC`) with daylight-saving handling.
- **Missed-Run Policies**:
  - `RUN_IMMEDIATELY`: Dispatches overdue tasks upon daemon recovery.
  - `SKIP`: Skips past intervals and aligns to next boundary.
  - `FAIL_CLOSED`: Pauses the schedule and issues a notification alert.
- **Duplicate Dispatch Prevention**: Atomic calculation of `next_run_at` and SHA-256 idempotency keying prevents duplicate firings.

---

## 7. Typed Engine Registry & Safety Boundaries

- **Allowlisted Task Types**:
  - `MARKET_SCAN`: Market dashboard & candle freshness validation.
  - `PAPER_PORTFOLIO_REVIEW`: Virtual paper trading portfolio equity & position inspection.
  - `SYSTEM_HEALTH_CHECK`: Multi-component status check (feeds, DBs, observer, journal).
  - `RESEARCH_INGESTION`: Research lineage, catalog integrity, holdout verification.
  - `STRATEGY_EXPERIMENT`: Observation-only candidate experiment replay.
  - `SCREEN_OBSERVER_CHECK`: Observer capture, OCR status, and reconciliation check.
  - `SCHEDULED_REMINDER`: User-facing notification dispatch.
- **Strict Trading Boundary Invariant**:
  - Live broker execution is locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).
  - If `STOCK_BOT_LIVE_BROKER_ENABLED=true` or any order placement instruction is detected, the registry raises `SafetyViolationError` and fails closed immediately.

---

## 8. Versioned REST APIs

| Method | Route | Description |
|---|---|---|
| `GET` | `/api/tasks` | Query tasks (filters: `state`, `task_type`, `priority`, pagination) |
| `POST` | `/api/tasks` | Create background task (validates input & rejects live broker orders) |
| `GET` | `/api/tasks/<id>` | Inspect task detail, execution runs, and audit events |
| `POST` | `/api/tasks/<id>/execute` | Execute task immediately through Orchestrator |
| `POST` | `/api/tasks/<id>/cancel` | Cooperatively cancel active or pending task |
| `POST` | `/api/tasks/<id>/retry` | Manually re-queue failed or cancelled task |
| `GET` | `/api/tasks/<id>/runs` | List execution attempts and durations |
| `GET` | `/api/tasks/<id>/events` | List chronological lifecycle events |
| `GET` | `/api/tasks/schedules` | List all durable schedules |
| `POST` | `/api/tasks/schedules` | Register a new durable schedule |
| `GET` | `/api/tasks/schedules/<id>` | Get schedule detail |
| `POST` | `/api/tasks/schedules/<id>/pause` | Pause schedule execution |
| `POST` | `/api/tasks/schedules/<id>/resume` | Resume paused schedule |
| `POST` | `/api/tasks/schedules/<id>/edit` | Edit expression or parameters |
| `POST` | `/api/tasks/schedules/<id>/delete` | Delete schedule definition |
| `POST` | `/api/tasks/schedules/<id>/trigger` | Immediately dispatch scheduled job |
| `GET` | `/api/tasks/metrics` | Real-time queue depth, counts, and worker health |
| `GET` | `/api/tasks/daemon/status` | Worker daemon state, active worker counts, processed counts |

---

## 9. Verification & Acceptance

- **Jarvis & Desktop Suite**: 424 / 424 tests passed in 61.4s.
- **Targeted Test Suites**:
  - `tests/jarvis/test_task_contracts_and_lifecycle.py`: 6/6 passed.
  - `tests/jarvis/test_task_journal_durable_storage.py`: 4/4 passed.
  - `tests/jarvis/test_task_worker_runtime_and_leases.py`: 4/4 passed.
  - `tests/jarvis/test_task_schedules_and_timezones.py`: 4/4 passed.
  - `tests/jarvis/test_task_registry_and_adapters.py`: 2/2 passed.
  - `tests/jarvis/test_task_management_api.py`: 4/4 passed.
  - `tests/jarvis/test_task_daemon_and_persistence.py`: 12/12 passed.
  - `tests/desktop/test_unified_desktop_shell.py`: 22/22 passed.
