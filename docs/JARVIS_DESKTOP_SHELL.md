# JARVIS-A01 — Desktop Shell Integration & Operator Read Models

## 1. Overview

**JARVIS-A01** establishes the desktop shell and operator interface for Jarvis. It integrates with existing Stock_Bot D01–D10 read models, adds read models for the Jarvis task journal and persistent memory subsystems, and provides a stable observation-only composition layer without moving trading authority into the desktop presentation tier.

---

## 2. Safety & Authority Contracts

- **Authority Level**: Strictly `OBSERVATION_ONLY`.
- **Live Broker Execution**: Enforced `LOCKED` fail-closed state (`live_execution_state = "LOCKED"`, `broker_orders = 0`).
- **No Direct Mutation**: The desktop shell composes immutable snapshots of runtime subsystems and never directly places, modifies, or cancels broker orders.
- **Data Scrubbing & XSS Prevention**: All views are sanitized with `esc()` in the presentation layer to prevent HTML/XSS injection.

---

## 3. Architecture & Subsystems

```mermaid
flowchart TD
    subgraph Desktop Shell Tier
        App["JarvisDesktopApplication / DesktopApplication"]
        Shell["DesktopShell (Navigation & Active View)"]
        Snap["DesktopSnapshot (views, navigation, authority)"]
    end

    subgraph Jarvis Read Models
        TRM["build_task_dashboard() -> TaskDashboardState"]
        MRM["build_memory_dashboard() -> MemoryDashboardState"]
        BRM["D01-D10 Canonical Read Models (Market, Scanner, Replay...)"]
    end

    subgraph Jarvis Subsystems
        TJ["jarvis.tasks (TaskJournal, TaskService, SchedulerAdapter)"]
        MS["jarvis.memory (MemoryService, MemoryStore, Policy)"]
        CORE["jarvis.core (ToolRegistry, PermissionManager, AuditLog)"]
    end

    App --> Shell
    App --> Snap
    Snap --> TRM
    Snap --> MRM
    Snap --> BRM
    TRM -.-> TJ
    MRM -.-> MS
```

### 3.1 Views & Navigation Order

1. `scanner`: Stock Scanner (operator overview)
2. `market`: Market Dashboard
3. `prediction`: Directional Predictions & Model Version
4. `explanation`: Decision Chain & Upstream Evidence
5. `research`: Research & Ingested News
6. `screen`: Screen Observer & Reconciled OCR
7. `timeline`: Decision Timeline Events
8. `telemetry`: Model Telemetry & Drift Alerts
9. `risk`: Risk Engine Limits & Exposure
10. `paper`: Paper Account P&L & Positions
11. `replay`: Historical Session Replay
12. `tasks`: **Task Journal & Scheduler Dashboard** (active, recent, scheduled jobs)
13. `memory`: **Memory & Context Store Health** (record counts, category distribution, backend status)

---

## 4. Key Read Models

### 4.1 Task Dashboard (`TaskDashboardState`)
- `status`: `READY`, `EMPTY`, or `UNAVAILABLE`
- `active_tasks`: List of `PENDING` and `RUNNING` tasks with id, type, description.
- `recent_tasks`: Historical list of completed, failed, or cancelled tasks.
- `scheduled_jobs`: Recurring cron and interval jobs from `SchedulerAdapter`.
- `task_counts`: Mapping of task states to counts.

### 4.2 Memory Dashboard (`MemoryDashboardState`)
- `status`: `READY`, `DEGRADED`, `UNAVAILABLE`, or `ERROR`
- `record_count`: Active non-tombstoned and non-expired records.
- `category_counts`: Distribution across `USER_PREFERENCE`, `PROJECT_CONTEXT`, `TASK_HISTORY`, `SESSION_CONTEXT`, and `KNOWLEDGE_REFERENCE`.
- `health`: SQLite backend status, in-memory indicator, and tombstone count.

---

## 5. Verification & Test Evidence

All 32 tests in `tests/desktop/` and full 235-test regression suite pass:

- `test_jarvis_application_view_order`: Confirms 13 views, proper ordering, and `OBSERVATION_ONLY` authority.
- `test_desktop_application_backward_compatibility`: Preserves exact 11 views for legacy callers.
- `test_navigation_state_activation`: Confirms clean navigation switching.
- `test_build_task_dashboard_unavailable_fallback`: Fallback for absent services.
- `test_build_task_dashboard_with_service`: Accurate state partitioning and task counts.
- `test_build_memory_dashboard_with_service`: Accurate category counts and health reporting.
- `test_html_contains_jarvis_views_and_escaping`: XSS sanitization and UI hook verification.
