# Phase 04: Persistent State & Background Task Daemon
## Engineering Completion & Verification Report

**Document ID:** `PHASE_04_PERSISTENCE_AND_TASK_DAEMON_REPORT`  
**Date:** 2026-10-25  
**Branch:** `feat/module1-paper-evidence-integrity`  
**System Baseline:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`, `RiskConfig(allow_resize=False)`  
**Test Pass Rate:** 12/12 Phase 04 tests, 189/189 Jarvis tests, 92/92 Desktop tests, 13/13 Dashboard tests, 7/7 E2E Acceptance tests (100% passing)

---

## 1. Executive Summary

Phase 04 replaces ephemeral in-memory storage (`:memory:`) across the Jarvis subsystem with durable, restart-safe SQLite databases located in `.stock_bot_runtime/`, and introduces an autonomous, safely-bounded background worker daemon (`BackgroundTaskDaemon`).

All background and scheduled operations run strictly under `OBSERVATION_ONLY` authority. Any instruction attempting direct broker order execution, position resizing, or safety override is rejected deterministically by the orchestrator and permission manager with an explicit audit trail.

---

## 2. Durable State Persistence

### 2.1 Storage Layout & Configuration
Centralized runtime storage configuration was introduced in `jarvis/config.py`:
- `DEFAULT_RUNTIME_DIR`: `.stock_bot_runtime`
- `DEFAULT_TASK_DB_PATH`: `.stock_bot_runtime/tasks.db`
- `DEFAULT_MEMORY_DB_PATH`: `.stock_bot_runtime/memory.db`
- `DEFAULT_AUDIT_LOG_PATH`: `.stock_bot_runtime/audit.jsonl`

Existing manual review journals at `.stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review_journal.jsonl` were left completely untouched and preserve full compatibility.

### 2.2 SQLite Concurrency Pragmas & Transaction Boundaries
All database connections in `TaskJournal` and `MemoryStore` configure SQLite for high concurrency and crash resilience:
```sql
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA busy_timeout = 5000;
PRAGMA foreign_keys = ON;
```
All state mutations are enclosed in `with self._lock:` and Python SQLite transaction context managers (`with conn:`). Any unhandled exception during write execution triggers automatic rollback, ensuring zero database corruption.

### 2.3 Schema Versioning & Migrations
Both databases implement explicit schema versioning tracked via `PRAGMA user_version`:
- Initial schema version: `1`
- Schema migration method: `migrate_schema(target_version: int) -> int`
- Storage health metrics exposed via `health_check()` reporting active records, tombstoned records, database backend, path, and schema version.

---

## 3. Background Task Daemon Lifecycle

### 3.1 Worker Daemon Architecture
The `BackgroundTaskDaemon` (`jarvis/tasks/daemon.py`) manages discovery, dispatch, bounded retries, and error containment for due tasks:
- **Polling interval:** Configurable via `TaskDaemonConfig` (default: 0.5s).
- **Concurrency control:** `max_concurrent_tasks` (default: 2) bounds simultaneous worker execution.
- **Graceful shutdown:** `stop(timeout)` signals worker loop termination via `threading.Event`, joins active worker threads, and releases resources cleanly.

### 3.2 Atomic Task Claiming
To eliminate race conditions when multiple worker instances or threads query the database, `TaskJournal.claim_due_tasks(limit, now)` performs atomic claiming inside an isolated transaction:
```sql
SELECT task_id FROM task_journal
WHERE state IN ('PENDING', 'SCHEDULED')
  AND (due_at IS NULL OR due_at <= :now)
ORDER BY due_at ASC, created_at ASC
LIMIT :limit;
```
Selected IDs are immediately transitioned to `RUNNING` within the same transaction. If another process claims the row first (`rowcount == 0`), the row is skipped, guaranteeing zero duplicate task executions.

### 3.3 Bounded Retries & Exponential Backoff
When a background task encounters an execution failure:
- If `task.retry_count < task.max_retries`:
  - `new_retries = task.retry_count + 1`
  - Backoff interval: `min(max_backoff, base_backoff * 2**(new_retries - 1))`
  - Next due timestamp: `now + timedelta(seconds=backoff)`
  - Task transitions: `RUNNING -> PENDING` with status and failure reason logged.
- If retries are exhausted (`task.retry_count >= task.max_retries`):
  - Task transitions: `RUNNING -> FAILED` permanently with full audit logging and failure notification.

### 3.4 Crash Recovery of Interrupted Tasks
Abnormal process termination leaves tasks in `RUNNING` state. Upon initialization or daemon startup (`auto_recover_on_start=True`):
- `TaskJournal.recover_interrupted_tasks(now)` identifies all orphaned `RUNNING` tasks.
- Tasks with remaining retries transition to `PENDING` with retry count incremented and exponential backoff applied.
- Tasks with exhausted retries transition to `FAILED` with an explicit crash-recovery error message.

### 3.5 Idempotency & Deduplication
Tasks created with an `idempotency_key` enforce single active execution. Submitting a new task with an existing key while a previous task is `PENDING`, `SCHEDULED`, or `RUNNING` raises `DuplicateTaskError`, preventing redundant overlapping executions.

---

## 4. Desktop Server Integration

1. **Status Endpoint:** `GET /api/tasks/daemon/status` exposes daemon running state, active task count, and processed/succeeded/failed/retried metrics.
2. **Snapshot Read Model:** `GET /api/snapshot` reflects real persistent tasks and memory entries under `views.tasks` and `views.memory`.
3. **Application Server Lifecycle:** The desktop server (`desktop/server.py`) instantiates persistent stores, starts the daemon background thread on boot, and gracefully shuts down the worker before closing HTTP server sockets.

---

## 5. Safety Invariants & Execution Boundaries

| Safety Invariant | Enforced Mechanism | Status |
| :--- | :--- | :---: |
| `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Global environment lock & PermissionManager | **STRICTLY ENFORCED** |
| Observation Authority | All desktop read models & tasks bound to `OBSERVATION_ONLY` | **STRICTLY ENFORCED** |
| Frozen Risk Baseline | `RiskConfig(allow_resize=False)` | **FROZEN** |
| Partition 4 Pristine | Zero access to sealed holdout dataset | **SEALED** |
| No Broker Orders via Tasks | Direct broker execution commands rejected with `PlanStatus.REJECTED` | **VERIFIED** |
| Tamper-Evident Audit Trail | Cryptographic SHA-256 audit events emitted on every transition | **VERIFIED** |

---

## 6. Empirical Test Verification

### 6.1 Phase 04 Dedicated Integration Suite
File: `tests/jarvis/test_task_daemon_and_persistence.py` (12 tests, 100% pass rate):

| Test Case | Description | Result |
| :--- | :--- | :---: |
| `test_01_task_persistence_across_restart` | Tasks survive simulated restart across separate SQLite connections | **PASSED** |
| `test_02_memory_persistence_across_restart` | Memory records survive restart with user approvals preserved | **PASSED** |
| `test_03_schema_initialization_and_migration` | `PRAGMA user_version` tracking and `migrate_schema` mechanism | **PASSED** |
| `test_04_transaction_rollback_on_write_failure` | SQLite transaction rollbacks prevent corrupt or partial writes | **PASSED** |
| `test_05_concurrent_task_claiming_no_duplicates` | 5 concurrent threads claim 10 tasks with 0 duplicates | **PASSED** |
| `test_06_bounded_retries_and_exponential_backoff` | Exponential backoff (1s -> 2s) and terminal `FAILED` state | **PASSED** |
| `test_07_recovery_of_interrupted_running_tasks` | Interrupted `RUNNING` tasks safely recovered on restart | **PASSED** |
| `test_08_task_cancellation_and_graceful_shutdown` | Task cancellation and clean daemon thread stop within timeout | **PASSED** |
| `test_09_idempotency_key_prevents_duplicate_active_tasks` | `DuplicateTaskError` raised on redundant active idempotency keys | **PASSED** |
| `test_10_storage_failure_visibility_and_error_handling` | Non-writable paths raise `TaskStorageError` and `MemoryStorageError` | **PASSED** |
| `test_11_scheduled_tasks_cannot_execute_broker_orders` | Scheduled broker instructions fail closed under observation lock | **PASSED** |
| `test_12_desktop_server_daemon_endpoint_and_read_models` | `/api/tasks/daemon/status` and snapshot task panel reflection | **PASSED** |

### 6.2 Full Subsystem Regression Results
- `tests/jarvis/`: **189 passed** in 8.64s
- `tests/desktop/`: **92 passed** in 12.61s
- `tests/dashboard/`: **13 passed** in 0.36s
- `tests/integration/test_roadmap_e2e_acceptance.py`: **7 passed** in 1.25s

---

## 7. Phase Completion Sign-Off

Phase 04 is fully complete, self-contained, and verified.
As instructed by safety boundaries, execution stops here. Phase 05 has not been started.

