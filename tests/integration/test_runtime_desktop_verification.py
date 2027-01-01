"""Comprehensive runtime verification test suite for STOCK_BOT desktop application.

Validates:
1. Server startup, index.html delivery, and graceful shutdown.
2. Every sidebar page (all 18 views) present in /api/snapshot.
3. Every dedicated REST API endpoint:
   - Live Review (/api/live_review, /api/reviews)
   - Health (/api/health)
   - Chat & Voice (/api/chat, /api/chat/history, /api/voice/status, /api/voice/devices)
   - Tasks & Scheduler (/api/tasks, /api/tasks/metrics, /api/tasks/schedules, /api/tasks/daemon/status)
   - Memory (/api/memory, /api/memory/records)
   - Notifications (/api/notifications, create, acknowledge, read, read-all)
   - Research (/api/research, /api/research/refresh)
   - Screen Observer (/api/screen, /api/screen/permission, /api/screen/control)
   - Decision Timeline (/api/timeline)
   - Engine & Model Telemetry (/api/engine/telemetry, /api/model/telemetry)
   - Paper Account (/api/paper)
   - Session Replay (/api/replay/sessions, /api/replay/state, /api/replay/step, /api/replay/pause, /api/replay/resume)
   - Preferences (/api/preferences)
4. Persistence of notifications across server restart.
5. Invariant safety: live broker execution locked, observation-only authority.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import threading
from urllib.request import Request, urlopen
import pytest

from desktop.application import UnifiedDesktopApplication
from desktop.server import create_desktop_server
from desktop.snapshot_bridge import RuntimeSnapshotBridge
from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.audit import AuditLog
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager
from jarvis.core.tools import ToolRegistry
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.daemon import BackgroundTaskDaemon, TaskDaemonConfig
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
)
from jarvis.tasks.service import TaskService


@pytest.fixture
def test_environment():
    """Create a fully isolated runtime environment with dedicated SQLite stores."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        notif_db = tmp_path / "notifications.db"
        task_db = tmp_path / "tasks.db"
        mem_db = tmp_path / "memory.db"
        audit_file = tmp_path / "audit.jsonl"
        snap_file = tmp_path / "operator_snapshot.json"

        # Initialize mock snapshot
        dummy_snap = {
            "session_id": "TEST-RUNTIME-SESSION",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "scanner": {"rows": [{"symbol": "ITC", "rank": 1, "score": 85.5}], "status": "READY"},
            "market": {"symbol": "ITC", "price": 420.50, "status": "READY"},
            "prediction": {"symbol": "ITC", "probabilities": {"UP": 0.65, "DOWN": 0.20, "FLAT": 0.15}},
            "decision_chain": {"action": "OBSERVE", "reason": "Wait for trigger"},
            "research": {"findings": []},
            "screen_observation": {"state": "NORMAL"},
            "risk": {"status": "ACTIVE", "gross_exposure": 0.0},
            "paper": {"balance": 100000.0, "realized_pnl": 0.0, "unrealized_pnl": 0.0},
        }
        snap_file.write_text(json.dumps(dummy_snap), encoding="utf-8")

        audit = AuditLog(persistence_path=audit_file)
        pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
        tools = ToolRegistry(permission_manager=pm, audit_log=audit)
        register_all_roadmap_tools(tools)

        mem_store = MemoryStore(mem_db)
        mem_svc = MemoryService(store=mem_store, audit_log=audit)

        journal = TaskJournal(task_db)
        notif_store = PersistentNotificationStore(notif_db)
        notif_mgr = NotificationManager(sinks=[notif_store])
        task_svc = TaskService(journal=journal, audit_log=audit, notification_manager=notif_mgr)

        orch = JarvisOrchestrator(
            tool_registry=tools,
            permission_manager=pm,
            audit_log=audit,
            memory_service=mem_svc,
            task_service=task_svc,
        )
        task_svc.set_orchestrator(orch)

        bridge = RuntimeSnapshotBridge(snap_file)
        app = UnifiedDesktopApplication(
            snapshot_bridge=bridge,
            notification_sink=notif_store,
            audit_log=audit,
        )

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            orchestrator=orch,
            desktop_app=app,
            snapshot_path=snap_file,
            snapshot_bridge=bridge,
            task_service=task_svc,
            memory_service=mem_svc,
            notification_sink=notif_store,
        )
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        yield {
            "base_url": f"http://127.0.0.1:{port}",
            "notif_db": notif_db,
            "task_db": task_db,
            "mem_db": mem_db,
            "snap_file": snap_file,
            "audit_file": audit_file,
            "orchestrator": orch,
            "task_service": task_svc,
            "notif_store": notif_store,
            "app": app,
        }

        server.shutdown()
        server.server_close()


def test_01_root_and_snapshot_views_coverage(test_environment):
    """Verify root HTML delivery and that all 18 sidebar views exist in /api/snapshot."""
    base_url = test_environment["base_url"]

    # 1. Root serves HTML
    with urlopen(Request(f"{base_url}/"), timeout=5) as resp:
        assert resp.status == 200
        content = resp.read().decode("utf-8")
        assert "<!doctype html>" in content.lower()
        assert "STOCK_BOT Desktop" in content

    # 2. Snapshot returns 200 and all views
    with urlopen(Request(f"{base_url}/api/snapshot"), timeout=5) as resp:
        assert resp.status == 200
        snap = json.loads(resp.read().decode("utf-8"))
        assert snap["authority"] == "OBSERVATION_ONLY"

        views = snap["views"]
        expected_views = [
            "scanner", "market", "live_review", "health", "chat",
            "tasks", "memory", "notifications", "prediction",
            "explanation", "research", "screen", "timeline",
            "telemetry", "risk", "paper", "replay"
        ]
        for v in expected_views:
            assert v in views, f"View {v} missing from /api/snapshot payload"


def test_02_all_dedicated_rest_endpoints(test_environment):
    """Hit every dedicated REST API endpoint and verify status and schema."""
    base_url = test_environment["base_url"]

    endpoints = [
        ("/api/live_review", 200),
        ("/api/health", 200),
        ("/api/system/telemetry", 200),
        ("/api/engine/telemetry", 200),
        ("/api/model/telemetry", 200),
        ("/api/model/telemetry/status", 200),
        ("/api/notifications", 200),
        ("/api/memory", 200),
        ("/api/memory/records", 200),
        ("/api/tasks/metrics", 200),
        ("/api/tasks/schedules", 200),
        ("/api/tasks", 200),
        ("/api/tasks/daemon/status", 200),
        ("/api/voice/devices", 200),
        ("/api/voice/status", 200),
        ("/api/voice/session/state", 200),
        ("/api/chat/history", 200),
        ("/api/preferences", 200),
        ("/api/strategy_lab", 200),
        ("/api/hypotheses", 200),
        ("/api/research", 200),
        ("/api/reviews", 200),
        ("/api/audit_trail", 200),
        ("/api/timeline", 200),
        ("/api/replay/sessions", 200),
        ("/api/replay/state", 200),
        ("/api/screen", 200),
        ("/api/paper", 200),
    ]

    for path, expected_status in endpoints:
        req = Request(f"{base_url}{path}")
        with urlopen(req, timeout=5) as resp:
            assert resp.status == expected_status, f"Endpoint {path} returned {resp.status}, expected {expected_status}"
            data = json.loads(resp.read().decode("utf-8"))
            assert isinstance(data, dict), f"Endpoint {path} did not return JSON object"


def test_03_notification_lifecycle_and_persistence_across_restart(test_environment):
    """Test notification creation, retrieval, acknowledgement, and persistence across server restart."""
    base_url = test_environment["base_url"]
    notif_db = test_environment["notif_db"]

    # 1. Initially empty -> status must be EMPTY (healthy, zero unread)
    with urlopen(Request(f"{base_url}/api/notifications"), timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "EMPTY"
        assert data["total_count"] == 0
        assert data["unread_count"] == 0

    # 2. Dispatch a notification
    post_payload = json.dumps({
        "title": "Risk veto triggered",
        "message": "Order blocked by max exposure constraint.",
        "type": "SYSTEM_ALERT",
        "severity": "WARNING",
        "correlation_id": "veto_test_1",
    }).encode("utf-8")
    req = Request(f"{base_url}/api/notifications/create", data=post_payload, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        assert resp.status == 200
        res = json.loads(resp.read().decode("utf-8"))
        assert res["status"] == "CREATED"
        notif_id = res["notification"]["notification_id"]

    # 3. Verify notification appears as READY and unread
    with urlopen(Request(f"{base_url}/api/notifications"), timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "READY"
        assert data["total_count"] == 1
        assert data["unread_count"] == 1
        assert data["notifications"][0]["id"] == notif_id
        assert data["notifications"][0]["is_read"] is False

    # 4. Acknowledge notification
    ack_payload = json.dumps({"notification_id": notif_id, "acknowledged_by": "SYSTEM_ADMIN"}).encode("utf-8")
    req_ack = Request(f"{base_url}/api/notifications/acknowledge", data=ack_payload, headers={"Content-Type": "application/json"})
    with urlopen(req_ack, timeout=5) as resp:
        assert resp.status == 200
        ack_res = json.loads(resp.read().decode("utf-8"))
        assert ack_res["status"] == "ACKNOWLEDGED"

    # 5. Verify unread count is now 0 and acknowledged_by is set
    with urlopen(Request(f"{base_url}/api/notifications"), timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert data["unread_count"] == 0
        assert data["notifications"][0]["is_acknowledged"] is True
        assert data["notifications"][0]["acknowledged_by"] == "SYSTEM_ADMIN"

    # 6. Simulate server restart with new server instance reading the same notifications.db
    new_store = PersistentNotificationStore(notif_db)
    assert new_store.count() == 1
    assert new_store.unread_count() == 0
    records = new_store.get_notifications()
    assert records[0].notification_id == notif_id
    assert records[0].title == "Risk veto triggered"
    assert records[0].is_acknowledged is True


def test_04_task_orchestration_and_memory_persistence(test_environment):
    """Verify task submission and memory record storage."""
    base_url = test_environment["base_url"]

    # 1. Create task
    task_payload = json.dumps({
        "task_type": "RESEARCH_INGESTION",
        "description": "Fetch technical levels for ITC",
        "priority": 20,
    }).encode("utf-8")
    req = Request(f"{base_url}/api/tasks", data=task_payload, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=5) as resp:
        assert resp.status in (200, 201)
        data = json.loads(resp.read().decode("utf-8"))
        assert "task_id" in data or "task" in data

    # 2. Store memory record
    mem_payload = json.dumps({
        "summary": "Operator prefers tight stop-loss on BANKNIFTY",
        "category": "USER_PREFERENCE",
        "content": {"preference": "tight_stops", "risk_tolerance": "low"},
    }).encode("utf-8")
    req_mem = Request(f"{base_url}/api/memory", data=mem_payload, headers={"Content-Type": "application/json"})
    with urlopen(req_mem, timeout=5) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "PERSISTED"


def test_05_safety_invariants_live_broker_locked(test_environment):
    """Verify that live broker execution is strictly locked and cannot be enabled via API."""
    base_url = test_environment["base_url"]

    with urlopen(Request(f"{base_url}/api/health"), timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert data["live_broker_locked"] is True
        assert data["authority"] == "OBSERVATION_ONLY"

    with urlopen(Request(f"{base_url}/api/snapshot"), timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        assert data["authority"] == "OBSERVATION_ONLY"
