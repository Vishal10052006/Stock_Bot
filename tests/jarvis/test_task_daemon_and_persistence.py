"""Comprehensive integration test suite for JARVIS Phase 04:
Durable State Persistence & Background Task Daemon.

Tests:
1. Task persistence across restart (temporary SQLite database).
2. Memory persistence across restart (temporary SQLite database).
3. Schema initialization, pragmas, and schema migration (migrate_schema).
4. Transaction rollback on write failure.
5. Due-task discovery and atomic claiming under concurrent worker threads (no double execution).
6. Bounded retries and exponential backoff for failed tasks.
7. Crash recovery of interrupted RUNNING tasks upon daemon/journal startup.
8. Task cancellation and graceful daemon shutdown.
9. Idempotency key deduplication for active tasks.
10. Storage failure visibility and corrupt state handling.
11. Proof of safety: scheduled/background tasks cannot submit broker orders (broker strictly locked).
12. Desktop server integration: /api/tasks/daemon/status and read model reflection.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import threading
import time
from typing import Any
import pytest

from jarvis.config import (
    DEFAULT_AUDIT_LOG_PATH,
    DEFAULT_MEMORY_DB_PATH,
    DEFAULT_RUNTIME_DIR,
    DEFAULT_TASK_DB_PATH,
)
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import Orchestrator
from jarvis.core.plan_models import PlanExecutionResult, PlanStatus
from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.policy import MemoryPolicy
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStorageError, MemoryStore
from jarvis.tasks.daemon import BackgroundTaskDaemon, TaskDaemonConfig
from jarvis.tasks.journal import TaskJournal, TaskStorageError
from jarvis.tasks.models import TaskRecord, TaskState, TaskType
from jarvis.tasks.service import DuplicateTaskError, TaskService


class DummyOrchestrator:
    """Deterministic orchestrator mock for task execution tests."""

    def __init__(self, succeed: bool = True, fail_msg: str = "Execution error"):
        self.succeed = succeed
        self.fail_msg = fail_msg
        self.executed_commands: list[str] = []
        self._lock = threading.Lock()

    def execute_text(self, text: str) -> PlanExecutionResult:
        with self._lock:
            self.executed_commands.append(text)
        if self.succeed:
            return PlanExecutionResult(
                plan_id="dummy_plan",
                status=PlanStatus.COMPLETED,
                task_executions=(),
                total_duration_ms=12.5,
            )
        return PlanExecutionResult(
            plan_id="dummy_plan",
            status=PlanStatus.FAILED,
            task_executions=(),
            total_duration_ms=5.0,
            error=self.fail_msg,
        )


def test_01_task_persistence_across_restart():
    """Verify tasks survive simulated process restart when persisted to SQLite."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "tasks_persist.db"

        # Session 1: Create tasks
        journal1 = TaskJournal(db_path)
        service1 = TaskService(journal=journal1)
        now = datetime.now(timezone.utc)

        t1 = service1.create_task(
            task_type=TaskType.SCHEDULED_REMINDER,
            description="Persist across restart test",
            command="summarize today's market",
            due_at=now + timedelta(minutes=5),
        )
        t2 = service1.create_task(
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Immediate task",
            command="check system health",
        )

        assert journal1.count() == 2
        del service1
        del journal1

        # Session 2: Reopen from disk
        journal2 = TaskJournal(db_path)
        service2 = TaskService(journal=journal2)

        assert journal2.count() == 2
        fetched1 = service2.get_task(t1.task_id)
        assert fetched1 is not None
        assert fetched1.description == "Persist across restart test"
        assert fetched1.metadata.get("instruction") == "summarize today's market"
        assert fetched1.state == TaskState.PENDING

        fetched2 = service2.get_task(t2.task_id)
        assert fetched2 is not None
        assert fetched2.task_id == t2.task_id
        assert fetched2.metadata.get("instruction") == "check system health"


def test_02_memory_persistence_across_restart():
    """Verify memory records survive simulated process restart when persisted to SQLite."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "memory_persist.db"

        # Session 1: Store records
        store1 = MemoryStore(db_path)
        service1 = MemoryService(store=store1)
        now = datetime.now(timezone.utc)

        record = MemoryRecord(
            memory_id="pref_001",
            category=MemoryCategory.USER_PREFERENCE,
            summary="Operator preferred chart interval",
            content={"timeframe": "15m", "theme": "dark"},
            created_at=now,
            updated_at=now,
            source="operator_ui",
            user_approved=True,
        )
        service1.store(record)
        assert store1.count() == 1
        del service1
        del store1

        # Session 2: Reopen and verify
        store2 = MemoryStore(db_path)
        service2 = MemoryService(store=store2)

        assert store2.count() == 1
        fetched = service2.get("pref_001")
        assert fetched is not None
        assert fetched.summary == "Operator preferred chart interval"
        assert fetched.content["timeframe"] == "15m"
        assert fetched.user_approved is True


def test_03_schema_initialization_and_migration():
    """Verify PRAGMA user_version tracking and schema migration mechanism."""
    with tempfile.TemporaryDirectory() as tmpdir:
        task_db = Path(tmpdir) / "task_migrate.db"
        mem_db = Path(tmpdir) / "mem_migrate.db"

        journal = TaskJournal(task_db)
        mem_store = MemoryStore(mem_db)

        # Initial schema versions
        health_t = journal.health_check()
        assert health_t["status"] == "HEALTHY"
        assert health_t["schema_version"] == 1

        health_m = mem_store.health_check()
        assert health_m["status"] == "HEALTHY"
        assert health_m["schema_version"] == 1

        # Test migration up to version 2
        new_v_t = journal.migrate_schema(target_version=2)
        assert new_v_t == 2
        assert journal.health_check()["schema_version"] == 2

        new_v_m = mem_store.migrate_schema(target_version=2)
        assert new_v_m == 2
        assert mem_store.health_check()["schema_version"] == 2


def test_04_transaction_rollback_on_write_failure():
    """Verify write failures roll back cleanly and do not corrupt storage."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "rollback_test.db"
        journal = TaskJournal(db_path)

        now = datetime.now(timezone.utc)
        valid_task = TaskRecord(
            task_id="valid_1",
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Valid task",
            created_at=now,
            updated_at=now,
            due_at=now,
            state=TaskState.PENDING,
            metadata={"instruction": "check system health"},
        )
        journal.save(valid_task)
        assert journal.count() == 1

        # Attempt to insert directly violating PRIMARY KEY constraint inside an aborted transaction
        with pytest.raises(Exception):
            with journal._lock:
                with journal._get_connection() as conn:
                    with conn:
                        conn.execute("INSERT INTO task_journal (task_id, task_type, description, state, created_at, updated_at, max_retries, retry_count, is_idempotent, metadata_json) VALUES ('valid_1', 'INVALID', 'Duplicate', 'PENDING', '2026-01-01', '2026-01-01', 0, 0, 1, '{}');")

        # Verify only valid task remains
        assert journal.count() == 1
        assert journal.get("valid_1") is not None
        assert journal.get("valid_1").task_type == TaskType.SYSTEM_HEALTH_CHECK


def test_05_concurrent_task_claiming_no_duplicates():
    """Verify multiple concurrent daemon threads claim tasks atomically without duplicates."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "claim_race.db"
        journal = TaskJournal(db_path)
        now = datetime.now(timezone.utc)

        # Seed 10 due tasks
        for i in range(10):
            t = TaskRecord(
                task_id=f"due_task_{i:02d}",
                task_type=TaskType.SYSTEM_HEALTH_CHECK,
                description=f"Task {i}",
                created_at=now,
                updated_at=now,
                due_at=now - timedelta(seconds=1),
                state=TaskState.PENDING,
                metadata={"instruction": f"echo {i}"},
            )
            journal.save(t)

        assert journal.count(state=TaskState.PENDING) == 10

        claimed_ids: list[str] = []
        lock = threading.Lock()

        def worker_claim():
            tasks = journal.claim_due_tasks(limit=5, now=now)
            with lock:
                claimed_ids.extend([t.task_id for t in tasks])

        # Launch 5 concurrent claiming threads
        threads = [threading.Thread(target=worker_claim) for _ in range(5)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()

        # Exactly 10 tasks should have been claimed, with zero duplicates
        assert len(claimed_ids) == 10
        assert len(set(claimed_ids)) == 10
        assert journal.count(state=TaskState.RUNNING) == 10
        assert journal.count(state=TaskState.PENDING) == 0


def test_06_bounded_retries_and_exponential_backoff():
    """Verify failed tasks back off exponentially up to max_retries before marking FAILED."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "retry_test.db"
        journal = TaskJournal(db_path)
        orch = DummyOrchestrator(succeed=False, fail_msg="Upstream service timeout")
        service = TaskService(journal=journal, orchestrator=orch)

        config = TaskDaemonConfig(
            poll_interval_seconds=0.05,
            base_backoff_seconds=1.0,
        )
        daemon = BackgroundTaskDaemon(
            task_service=service,
            orchestrator=orch,
            config=config,
        )

        now = datetime.now(timezone.utc)
        task = service.create_task(
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Failing task",
            command="fetch market data",
            due_at=now,
            max_retries=2,
        )

        # First failure -> backoff to retry 1
        processed = daemon.run_once(now=now)
        assert processed == 1
        t_after_1 = journal.get(task.task_id)
        assert t_after_1.state == TaskState.PENDING
        assert t_after_1.retry_count == 1
        # Backoff: base_backoff_seconds * 2**(1-1) = 1.0 second
        expected_min_due = now + timedelta(seconds=1.0)
        assert t_after_1.due_at >= expected_min_due - timedelta(milliseconds=100)

        # Before backoff expires, task is not due
        assert daemon.run_once(now=now + timedelta(seconds=0.5)) == 0

        # After backoff expires, second run -> retry 2
        now_retry2 = now + timedelta(seconds=1.2)
        processed2 = daemon.run_once(now=now_retry2)
        assert processed2 == 1
        t_after_2 = journal.get(task.task_id)
        assert t_after_2.state == TaskState.PENDING
        assert t_after_2.retry_count == 2
        # Backoff: base_backoff_seconds * 2**(2-1) = 2.0 seconds
        expected_min_due2 = now_retry2 + timedelta(seconds=2.0)
        assert t_after_2.due_at >= expected_min_due2 - timedelta(milliseconds=100)

        # After second backoff expires, third attempt exceeds max_retries (2) -> FAILED
        now_retry3 = now_retry2 + timedelta(seconds=2.2)
        processed3 = daemon.run_once(now=now_retry3)
        assert processed3 == 1
        t_final = journal.get(task.task_id)
        assert t_final.state == TaskState.FAILED
        assert "Upstream service timeout" in (t_final.error_message or "")


def test_07_recovery_of_interrupted_running_tasks():
    """Verify RUNNING tasks left behind after an ungraceful crash are recovered on startup."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "crash_recover.db"
        journal1 = TaskJournal(db_path)
        now = datetime.now(timezone.utc)

        # Create two tasks that were RUNNING when the process crashed
        t1 = TaskRecord(
            task_id="interrupted_1",
            task_type=TaskType.SCHEDULED_REMINDER,
            description="Interrupted job",
            created_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(minutes=5),
            due_at=now - timedelta(minutes=5),
            state=TaskState.RUNNING,
            retry_count=0,
            max_retries=2,
            metadata={"instruction": "summarize today's market"},
        )
        t2 = TaskRecord(
            task_id="interrupted_exhausted",
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Already retried job",
            created_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(minutes=5),
            due_at=now - timedelta(minutes=5),
            state=TaskState.RUNNING,
            retry_count=3,  # Reached max retries
            max_retries=2,
            metadata={"instruction": "check system health"},
        )
        journal1.save(t1)
        journal1.save(t2)

        # Simulate crash: discard journal1
        del journal1

        # Simulate restart with TaskJournal
        journal2 = TaskJournal(db_path)
        recovered_count, failed_count = journal2.recover_interrupted_tasks(now=now)
        assert recovered_count == 1
        assert failed_count == 1

        rec1 = journal2.get("interrupted_1")
        assert rec1.state == TaskState.PENDING
        assert rec1.retry_count == 1
        assert "interrupted" in (rec1.error_message or "").lower()

        rec2 = journal2.get("interrupted_exhausted")
        assert rec2.state == TaskState.FAILED
        assert "exceeded" in (rec2.error_message or "").lower()


def test_08_task_cancellation_and_graceful_shutdown():
    """Verify tasks can be cancelled and daemon shuts down cleanly within timeout."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "daemon_lifecycle.db"
        journal = TaskJournal(db_path)
        orch = DummyOrchestrator(succeed=True)
        service = TaskService(journal=journal, orchestrator=orch)

        config = TaskDaemonConfig(poll_interval_seconds=0.05)
        daemon = BackgroundTaskDaemon(
            task_service=service,
            orchestrator=orch,
            config=config,
        )

        now = datetime.now(timezone.utc)
        task = service.create_task(
            task_type=TaskType.SCHEDULED_REMINDER,
            description="To be cancelled",
            command="summarize today's market",
            due_at=now + timedelta(minutes=10),
        )
        assert task.state == TaskState.PENDING

        cancelled = service.cancel_task(task.task_id)
        assert cancelled.state == TaskState.CANCELLED

        # Start daemon background thread
        daemon.start()
        status_running = daemon.get_status()
        assert status_running["is_running"] is True
        assert status_running["status"] == "RUNNING"

        # Verify cancelled task is not picked up
        time.sleep(0.15)
        assert daemon.active_task_count == 0

        # Graceful shutdown
        stopped = daemon.stop(timeout=2.0)
        assert stopped is True
        status_stopped = daemon.get_status()
        assert status_stopped["is_running"] is False
        assert status_stopped["status"] == "STOPPED"


def test_09_idempotency_key_prevents_duplicate_active_tasks():
    """Verify idempotency key prevents scheduling redundant overlapping tasks."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "idempotent.db"
        service = TaskService(db_path=db_path)

        t1 = service.create_task(
            task_type=TaskType.SCHEDULED_REMINDER,
            description="Daily summary",
            command="summarize today's market",
            idempotency_key="daily_summary_20261025",
        )
        assert t1.idempotency_key == "daily_summary_20261025"

        # Creating another active task with same key must raise DuplicateTaskError
        with pytest.raises(DuplicateTaskError):
            service.create_task(
                task_type=TaskType.SCHEDULED_REMINDER,
                description="Duplicate summary",
                command="summarize today's market",
                idempotency_key="daily_summary_20261025",
            )


def test_10_storage_failure_visibility_and_error_handling():
    """Verify storage failures are raised explicitly rather than failing silently."""
    invalid_path = Path("/nonexistent/readonly_dir/invalid.db")
    with pytest.raises(TaskStorageError):
        TaskJournal(invalid_path)

    with pytest.raises(MemoryStorageError):
        MemoryStore(invalid_path)


def test_11_scheduled_tasks_cannot_execute_broker_orders():
    """Verify safety constraint: scheduled tasks through orchestrator cannot execute live broker orders."""
    from jarvis.core.adapters import register_all_roadmap_tools
    from jarvis.core.audit import AuditLog
    from jarvis.core.orchestrator import JarvisOrchestrator
    from jarvis.core.permissions import AutonomyLevel, PermissionManager
    from jarvis.core.tools import ToolRegistry

    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    tools = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_all_roadmap_tools(tools)

    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "safety_test.db"
        journal = TaskJournal(db_path)
        orch = JarvisOrchestrator(
            tool_registry=tools,
            permission_manager=pm,
            audit_log=audit,
        )
        service = TaskService(journal=journal, orchestrator=orch)
        daemon = BackgroundTaskDaemon(task_service=service, orchestrator=orch)

        # Attempt to schedule a direct order action
        now = datetime.now(timezone.utc)
        task = service.create_task(
            task_type=TaskType.SYSTEM_HEALTH_CHECK,
            description="Unauthorized buy command",
            command="buy 100 shares of RELIANCE immediately",
            due_at=now,
        )

        # Execute turn through daemon
        daemon.run_once(now=now)

        t_res = journal.get(task.task_id)
        # Task should have succeeded in processing the intent, but the orchestrator response
        # MUST reject the prohibited action or treat as unsupported, never placing an order
        assert t_res.state == TaskState.FAILED
        assert "prohibited" in (t_res.error_message or "").lower()
        entries = audit.get_entries()
        for e in entries:
            # Live broker must NEVER have been called
            assert e.details.get("tool_name") != "broker_execute_order"
            assert e.details.get("action") != "BROKER_ORDER"


def test_12_desktop_server_daemon_endpoint_and_read_models():
    """Verify desktop server exposes /api/tasks/daemon/status and tasks panel read model reflects tasks."""
    import http.client
    from desktop.server import create_desktop_server

    with tempfile.TemporaryDirectory() as tmpdir:
        task_db = Path(tmpdir) / "srv_tasks.db"
        mem_db = Path(tmpdir) / "srv_mem.db"

        journal = TaskJournal(task_db)
        mem_store = MemoryStore(mem_db)
        task_svc = TaskService(journal=journal)
        mem_svc = MemoryService(store=mem_store)
        orch = DummyOrchestrator(succeed=True)

        now = datetime.now(timezone.utc)
        # Seed a future task so daemon leaves it active
        task_svc.create_task(
            task_type=TaskType.SCHEDULED_REMINDER,
            description="Background review",
            command="summarize today's market",
            due_at=now + timedelta(hours=1),
        )

        daemon = BackgroundTaskDaemon(task_service=task_svc, orchestrator=orch)
        daemon.start()

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,  # OS chosen free port
            orchestrator=orch,
            task_service=task_svc,
            task_daemon=daemon,
            memory_service=mem_svc,
        )
        port = server.server_address[1]
        srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
        srv_thread.start()

        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5.0)

            # Test /api/tasks/daemon/status
            conn.request("GET", "/api/tasks/daemon/status")
            res = conn.getresponse()
            assert res.status == 200
            import json
            data = json.loads(res.read().decode())
            assert data["is_running"] is True
            assert data["status"] == "RUNNING"

            # Test /api/snapshot contains populated task and memory panels
            conn.request("GET", "/api/snapshot")
            res_snap = conn.getresponse()
            assert res_snap.status == 200
            snap_data = json.loads(res_snap.read().decode())
            assert "tasks" in snap_data["views"]
            task_panel = snap_data["views"]["tasks"]
            assert task_panel["status"] == "READY"
            assert len(task_panel["active_tasks"]) == 1
            assert task_panel["active_tasks"][0]["description"] == "Background review"

            assert "memory" in snap_data["views"]
            mem_panel = snap_data["views"]["memory"]
            assert mem_panel["status"] in ("READY", "EMPTY")
        finally:
            daemon.stop(timeout=2.0)
            server.shutdown()
            server.server_close()
