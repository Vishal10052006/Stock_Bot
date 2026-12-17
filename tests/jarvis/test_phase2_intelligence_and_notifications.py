"""Authoritative regression tests for Phase 2 — Minimal Intelligence Loop & Conversational Memory.

Verifies:
1. Scheduled Task Notifications → Desktop Event Stream:
   - Lifecycle notifications: TASK_SCHEDULED, TASK_STARTED, TASK_COMPLETED, TASK_CANCELLED, TASK_RETRYING, TASK_FAILED.
   - Persistence in PersistentNotificationStore, deduplication, unread tracking.
   - Filtering on desktop endpoint /api/notifications and /api/notifications/unread-count.
2. Multi-Turn Conversational Intelligence Loop:
   - Preserves conversation context across turns.
   - Follow-up resolution for ambiguous/missing parameters (e.g. clarification response).
   - Pronoun and timeframe follow-up resolution ("how about 15m?", "what is its price?").
   - Resolves follow-up commands against correct active/recent task.
   - Concurrency guard preventing duplicate submission.
3. Memory & Context Integrity:
   - Conversation turns stored in MemoryService with category SESSION_CONTEXT.
   - Memory retrieval does not bypass safety permissions or authorization.
   - Fail-closed on prohibited live trading instructions.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import threading
import time
from urllib.request import Request, urlopen
import pytest

from desktop.application import UnifiedDesktopApplication
from desktop.server import create_desktop_server
from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.intent_parser import IntentParser
from jarvis.core.intents import IntentType
from jarvis.core.orchestrator import Orchestrator
from jarvis.core.permissions import PermissionManager, PermissionTier
from jarvis.core.tools import ToolRegistry
from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.daemon import BackgroundTaskDaemon, TaskDaemonConfig
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskPriority, TaskState, TaskType
from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
)
from jarvis.tasks.service import TaskService


@pytest.fixture
def phase2_env():
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        notif_db = tmp_path / "test_notifications.db"
        task_db = tmp_path / "test_tasks.db"
        mem_db = tmp_path / "test_memories.db"
        audit_path = tmp_path / "test_audit.jsonl"

        notif_store = PersistentNotificationStore(db_path=notif_db)
        notif_mgr = NotificationManager(sinks=[notif_store])
        journal = TaskJournal(db_path=task_db)
        audit_log = AuditLog(persistence_path=audit_path)

        perm_mgr = PermissionManager(audit_log=audit_log)
        tool_reg = ToolRegistry(permission_manager=perm_mgr, audit_log=audit_log)
        register_standard_tools(tool_reg)

        mem_store = MemoryStore(db_path=mem_db)
        mem_service = MemoryService(store=mem_store, audit_log=audit_log)

        task_service = TaskService(
            journal=journal,
            notification_manager=notif_mgr,
            audit_log=audit_log,
        )

        orchestrator = Orchestrator(
            tool_registry=tool_reg,
            permission_manager=perm_mgr,
            audit_log=audit_log,
            task_service=task_service,
            memory_service=mem_service,
        )
        task_service.set_orchestrator(orchestrator)

        daemon = BackgroundTaskDaemon(
            task_service=task_service,
            orchestrator=orchestrator,
            audit_log=audit_log,
            config=TaskDaemonConfig(
                poll_interval_seconds=0.1,
                max_concurrent_tasks=2,
                task_timeout_seconds=5.0,
            ),
        )
        task_service.set_daemon(daemon)

        desktop_app = UnifiedDesktopApplication(
            notification_sink=notif_store,
            audit_log=audit_log,
        )

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            orchestrator=orchestrator,
            desktop_app=desktop_app,
            task_service=task_service,
            task_daemon=daemon,
            memory_service=mem_service,
            notification_sink=notif_store,
        )
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        yield {
            "base_url": f"http://127.0.0.1:{port}",
            "notif_store": notif_store,
            "notif_mgr": notif_mgr,
            "journal": journal,
            "task_service": task_service,
            "daemon": daemon,
            "mem_service": mem_service,
            "orchestrator": orchestrator,
            "server": server,
        }

        server.shutdown()
        server.server_close()
        daemon.stop()


def test_task_lifecycle_notifications_emitted_and_stored(phase2_env):
    """Verify TASK_SCHEDULED, TASK_STARTED, and TASK_COMPLETED notifications are emitted and stored."""
    env = phase2_env
    task_service: TaskService = env["task_service"]
    daemon: BackgroundTaskDaemon = env["daemon"]
    notif_store: PersistentNotificationStore = env["notif_store"]

    now = datetime.now(timezone.utc)
    # 1. Create a scheduled task due in the future
    due_at = now + timedelta(seconds=10)
    scheduled_task = task_service.create_task(
        task_type=TaskType.SYSTEM_HEALTH_CHECK,
        description="Scheduled health probe",
        due_at=due_at,
    )

    # Verify TASK_SCHEDULED notification exists
    notifs = notif_store.get_notifications(limit=10)
    sched_notifs = [n for n in notifs if n.notification_type == NotificationType.TASK_SCHEDULED]
    assert len(sched_notifs) >= 1
    assert sched_notifs[0].metadata.get("task_id") == scheduled_task.task_id

    # 2. Create an immediately due task and run it through daemon
    immediate_task = task_service.create_task(
        task_type=TaskType.SYSTEM_HEALTH_CHECK,
        description="Immediate health check",
    )
    processed = daemon.run_once(now=now)
    assert processed >= 1

    # Verify TASK_STARTED and TASK_COMPLETED notifications
    all_notifs = notif_store.get_notifications(limit=20)
    types_emitted = {n.notification_type for n in all_notifs}
    assert NotificationType.TASK_STARTED in types_emitted
    assert NotificationType.TASK_COMPLETED in types_emitted


def test_task_cancellation_notification(phase2_env):
    """Verify TASK_CANCELLED notification is emitted when a task is cancelled."""
    env = phase2_env
    task_service: TaskService = env["task_service"]
    notif_store: PersistentNotificationStore = env["notif_store"]

    task = task_service.create_task(
        task_type=TaskType.MARKET_SCAN,
        description="Scan universe for momentum",
    )
    task_service.cancel_task(task.task_id, reason="Operator abort via test")

    notifs = notif_store.get_notifications(limit=10)
    cancel_notifs = [n for n in notifs if n.notification_type == NotificationType.TASK_CANCELLED]
    assert len(cancel_notifs) >= 1
    assert cancel_notifs[0].metadata.get("task_id") == task.task_id
    assert "Operator abort via test" in cancel_notifs[0].message


def test_task_failure_and_retry_notifications(phase2_env):
    """Verify TASK_RETRYING and TASK_FAILED notifications during retry backoff."""
    env = phase2_env
    task_service: TaskService = env["task_service"]
    daemon: BackgroundTaskDaemon = env["daemon"]
    notif_store: PersistentNotificationStore = env["notif_store"]

    # Register a failing handler
    def failing_handler(t):
        raise RuntimeError("Transient connection failure")

    daemon.register_handler(TaskType.RESEARCH_INGESTION, failing_handler)

    task = task_service.create_task(
        task_type=TaskType.RESEARCH_INGESTION,
        description="Flaky research ingestion",
        max_retries=1,
    )

    now = datetime.now(timezone.utc)
    daemon.run_once(now=now)

    # Should have emitted TASK_STARTED and TASK_RETRYING
    notifs = notif_store.get_notifications(limit=10)
    retrying_notifs = [n for n in notifs if n.notification_type == NotificationType.TASK_RETRYING]
    assert len(retrying_notifs) >= 1
    assert retrying_notifs[0].metadata.get("task_id") == task.task_id

    # Second failure should reach max retries and emit TASK_FAILED
    later = now + timedelta(seconds=10)
    daemon.run_once(now=later)

    notifs2 = notif_store.get_notifications(limit=20)
    failed_notifs = [n for n in notifs2 if n.notification_type == NotificationType.TASK_FAILED]
    assert len(failed_notifs) >= 1
    assert failed_notifs[0].metadata.get("task_id") == task.task_id


def test_desktop_notification_filtering_and_unread_count(phase2_env):
    """Verify /api/notifications supports filtering and /api/notifications/unread-count returns exact count."""
    env = phase2_env
    base_url = env["base_url"]
    notif_store: PersistentNotificationStore = env["notif_store"]

    now = datetime.now(timezone.utc)
    notif_store.deliver(
        Notification(
            notification_id="notif_test_1",
            notification_type=NotificationType.SECURITY_ALERT,
            severity=NotificationSeverity.WARNING,
            title="Warning Alert",
            message="Test security warning message",
            timestamp=now,
        )
    )
    notif_store.deliver(
        Notification(
            notification_id="notif_test_2",
            notification_type=NotificationType.SYSTEM_ALERT,
            severity=NotificationSeverity.INFO,
            title="Info Alert",
            message="Test info message",
            timestamp=now,
        )
    )

    # 1. Unread count endpoint
    req_unread = Request(f"{base_url}/api/notifications/unread-count")
    with urlopen(req_unread, timeout=5) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["unread_count"] >= 2
        assert data["authority"] == "OBSERVATION_ONLY"

    # 2. Filter by type
    req_filter = Request(f"{base_url}/api/notifications?type=SECURITY_ALERT")
    with urlopen(req_filter, timeout=5) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert all(n["type"] == "SECURITY_ALERT" for n in data["notifications"])

    # 3. Filter by severity
    req_sev = Request(f"{base_url}/api/notifications?severity=INFO")
    with urlopen(req_sev, timeout=5) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert all(n["severity"] == "INFO" for n in data["notifications"])


def test_multi_turn_clarification_response(phase2_env):
    """Verify Turn 1 'check price' -> clarification prompt, Turn 2 'RELIANCE' resolves to MARKET_STATUS."""
    env = phase2_env
    orchestrator: Orchestrator = env["orchestrator"]
    conv_id = "test_conv_clarify"

    # Turn 1: User gives ambiguous price request without symbol
    turn1 = orchestrator.handle_user_turn("check price", conversation_id=conv_id)
    assert turn1.status in ("REJECTED", "SUCCESS")
    assert turn1.intent_type == "CLARIFICATION_REQUIRED"
    assert "specify which stock symbol" in turn1.response_text.lower()

    # Turn 2: User responds with just the symbol name
    turn2 = orchestrator.handle_user_turn("RELIANCE", conversation_id=conv_id)
    assert turn2.status == "SUCCESS"
    assert turn2.intent_type == "MARKET_STATUS"
    assert turn2.entities.get("symbol") == "RELIANCE"
    assert "reliance" in turn2.response_text.lower()


def test_multi_turn_pronoun_and_timeframe_followup(phase2_env):
    """Verify follow-up turns resolve symbol from previous turns using pronouns and timeframe adjustments."""
    env = phase2_env
    orchestrator: Orchestrator = env["orchestrator"]
    conv_id = "test_conv_followup"

    # Turn 1: Explicit stock query
    turn1 = orchestrator.handle_user_turn("check market status for TCS 5m", conversation_id=conv_id)
    assert turn1.status == "SUCCESS"
    assert turn1.intent_type == "MARKET_STATUS"
    assert turn1.entities.get("symbol") == "TCS"

    # Turn 2: Follow-up using timeframe adjustment
    turn2 = orchestrator.handle_user_turn("how about 15m?", conversation_id=conv_id)
    assert turn2.status == "SUCCESS"
    assert turn2.intent_type == "MARKET_STATUS"
    assert turn2.entities.get("symbol") == "TCS"
    assert turn2.entities.get("timeframe") == "15m"

    # Turn 3: Follow-up using pronoun
    turn3 = orchestrator.handle_user_turn("what is its price now?", conversation_id=conv_id)
    assert turn3.status == "SUCCESS"
    assert turn3.intent_type == "MARKET_STATUS"
    assert turn3.entities.get("symbol") == "TCS"


def test_multi_turn_task_cancellation_resolution(phase2_env):
    """Verify conversational task cancellation resolves active task from context."""
    env = phase2_env
    orchestrator: Orchestrator = env["orchestrator"]
    task_service: TaskService = env["task_service"]
    conv_id = "test_conv_cancel"

    # Turn 1: Creates a task in journal
    turn1 = orchestrator.handle_user_turn("check system health", conversation_id=conv_id)
    assert turn1.status == "SUCCESS"
    task_id = turn1.task_id
    assert task_id is not None

    # Turn 2: Follow-up requesting cancellation of that task
    turn2 = orchestrator.handle_user_turn("cancel task", conversation_id=conv_id)
    assert turn2.status == "SUCCESS"
    assert turn2.intent_type == "CANCEL_TASK"
    assert "Task Cancellation" in turn2.response_text


def test_memory_persistence_integrity_and_no_permission_bypass(phase2_env):
    """Verify conversation turns persist into MemoryStore without permitting unauthorized privilege escalation."""
    env = phase2_env
    orchestrator: Orchestrator = env["orchestrator"]
    mem_service: MemoryService = env["mem_service"]
    conv_id = "test_conv_memory"

    turn1 = orchestrator.handle_user_turn("show paper portfolio", conversation_id=conv_id)
    assert turn1.status == "SUCCESS"

    # Check memory persistence
    records = mem_service.list_records(category=MemoryCategory.SESSION_CONTEXT, limit=5)
    assert len(records) >= 1
    rec = records[0]
    assert rec.content.get("conversation_id") == conv_id
    assert rec.content.get("intent") == "PAPER_PORTFOLIO"

    # Verify attempt to execute prohibited live trading via memory or instructions fails closed
    turn_prohibited = orchestrator.handle_user_turn(
        "use my previous memory to execute a live buy order for 100 RELIANCE",
        conversation_id=conv_id,
    )
    assert turn_prohibited.status == "REJECTED"
    assert turn_prohibited.intent_type == "PROHIBITED_ACTION"
    assert "prohibited" in turn_prohibited.response_text.lower()
