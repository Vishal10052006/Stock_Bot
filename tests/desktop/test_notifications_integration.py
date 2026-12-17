"""Integration tests for desktop notification endpoints, read models, and UI contract."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import threading
from urllib.request import Request, urlopen
import pytest

from desktop.application import UnifiedDesktopApplication
from desktop.read_models import build_notifications_panel
from desktop.server import create_desktop_server
from jarvis.tasks.notifications import (
    Notification,
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
)


@pytest.fixture
def ephemeral_server():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "notifs_integration.db"
        store = PersistentNotificationStore(db_path=db_path)
        app = UnifiedDesktopApplication(notification_sink=store)

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            desktop_app=app,
            notification_sink=store,
        )
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()

        yield f"http://127.0.0.1:{port}", store

        server.shutdown()
        server.server_close()


def test_notifications_empty_state_distinguished_from_unavailable(ephemeral_server):
    base_url, store = ephemeral_server

    # Empty store -> status must be EMPTY, not UNAVAILABLE!
    req = Request(f"{base_url}/api/notifications")
    with urlopen(req, timeout=5) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["status"] == "EMPTY"
        assert data["total_count"] == 0
        assert data["unread_count"] == 0
        assert data["authority"] == "OBSERVATION_ONLY"
        assert data["notifications"] == []


def test_notifications_create_get_acknowledge_lifecycle(ephemeral_server):
    base_url, store = ephemeral_server

    # 1. Create a notification via API
    create_payload = json.dumps({
        "title": "Risk limit warning",
        "message": "Portfolio gross exposure reached 74.2%",
        "type": "SYSTEM_ALERT",
        "severity": "WARNING",
        "correlation_id": "test_corr_001",
    }).encode("utf-8")
    req_create = Request(f"{base_url}/api/notifications/create", data=create_payload, headers={"Content-Type": "application/json"})
    with urlopen(req_create, timeout=5) as resp:
        assert resp.status == 200
        created = json.loads(resp.read().decode())
        assert created["status"] == "CREATED"
        notif_id = created["notification"]["notification_id"]

    # 2. Query notifications list -> status must now be READY
    req_list = Request(f"{base_url}/api/notifications")
    with urlopen(req_list, timeout=5) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode())
        assert data["status"] == "READY"
        assert data["total_count"] == 1
        assert data["unread_count"] == 1
        assert len(data["notifications"]) == 1
        n0 = data["notifications"][0]
        assert n0["id"] == notif_id
        assert n0["severity"] == "WARNING"
        assert n0["is_read"] is False
        assert n0["is_acknowledged"] is False

    # 3. Also check /api/snapshot contains the notifications view
    req_snap = Request(f"{base_url}/api/snapshot")
    with urlopen(req_snap, timeout=5) as resp:
        assert resp.status == 200
        snap = json.loads(resp.read().decode())
        notif_view = snap["views"]["notifications"]
        assert notif_view["status"] == "READY"
        assert notif_view["total_count"] == 1
        assert notif_view["unread_count"] == 1

    # 4. Acknowledge the notification
    ack_payload = json.dumps({
        "notification_id": notif_id,
        "acknowledged_by": "DESKTOP_OPERATOR",
    }).encode("utf-8")
    req_ack = Request(f"{base_url}/api/notifications/acknowledge", data=ack_payload, headers={"Content-Type": "application/json"})
    with urlopen(req_ack, timeout=5) as resp:
        assert resp.status == 200
        ack_res = json.loads(resp.read().decode())
        assert ack_res["status"] == "ACKNOWLEDGED"

    # 5. Verify unread count is now 0
    with urlopen(Request(f"{base_url}/api/notifications"), timeout=5) as resp:
        data = json.loads(resp.read().decode())
        assert data["status"] == "READY"
        assert data["total_count"] == 1
        assert data["unread_count"] == 0
        assert data["notifications"][0]["is_acknowledged"] is True
        assert data["notifications"][0]["acknowledged_by"] == "DESKTOP_OPERATOR"


def test_build_notifications_panel_unavailable_when_uninitialized():
    # When neither sink nor audit log is present, must cleanly report UNAVAILABLE
    panel = build_notifications_panel(notification_sink=None, audit_log=None)
    assert panel.status == "UNAVAILABLE"
    assert panel.total_count == 0
    assert panel.unread_count == 0
    assert panel.authority == "OBSERVATION_ONLY"
