"""Integration tests for TS-06: Task & Scheduler REST APIs on Desktop Server."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import urllib.request
import urllib.error
import pytest

from desktop.server import create_desktop_server
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskPriority, TaskState, TaskType
from jarvis.tasks.scheduler_adapter import SchedulerAdapter
from jarvis.tasks.service import TaskService


@pytest.fixture
def desktop_server_fixture():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "api_test.db"
        journal = TaskJournal(db_path)
        task_svc = TaskService(journal=journal)
        scheduler_adapter = SchedulerAdapter(journal=journal)

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            task_service=task_svc,
            scheduler_adapter=scheduler_adapter,
        )
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        yield f"http://127.0.0.1:{port}", task_svc, scheduler_adapter
        server.shutdown()
        server.server_close()


def http_get(url: str) -> tuple[int, dict]:
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def http_post(url: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_api_task_crud_lifecycle(desktop_server_fixture):
    base_url, task_svc, _ = desktop_server_fixture

    # 1. Create a task via POST /api/tasks
    status, body = http_post(
        f"{base_url}/api/tasks",
        {
            "task_type": "MARKET_SCAN",
            "description": "Scan NIFTY watchlist",
            "priority": "HIGH",
            "timeout_seconds": 30.0,
            "instruction": "what is the market status for INFY 5m",
        },
    )
    assert status == 201
    task = body["task"]
    task_id = task["task_id"]
    assert task["task_type"] == "MARKET_SCAN"
    assert task["priority"] == TaskPriority.HIGH.value
    assert task["state"] == "PENDING"

    # 2. Query tasks via GET /api/tasks
    status, body = http_get(f"{base_url}/api/tasks")
    assert status == 200
    assert body["total"] == 1
    assert len(body["tasks"]) == 1

    # 3. Inspect task via GET /api/tasks/<task_id>
    status, body = http_get(f"{base_url}/api/tasks/{task_id}")
    assert status == 200
    assert body["task"]["task_id"] == task_id
    assert "runs" in body
    assert "events" in body

    # 4. Cancel task via POST /api/tasks/<task_id>/cancel
    status, body = http_post(f"{base_url}/api/tasks/{task_id}/cancel", {"reason": "Testing cancellation"})
    assert status == 200
    assert body["task"]["state"] == "CANCELLED"

    # 5. Retry task via POST /api/tasks/<task_id>/retry
    status, body = http_post(f"{base_url}/api/tasks/{task_id}/retry")
    assert status == 200
    assert body["task"]["state"] == "PENDING"


def test_api_prohibits_live_broker_commands(desktop_server_fixture):
    base_url, _, _ = desktop_server_fixture

    status, body = http_post(
        f"{base_url}/api/tasks",
        {
            "task_type": "MARKET_SCAN",
            "description": "Prohibited order task",
            "instruction": "place live buy order for 100 shares of RELIANCE at live broker",
        },
    )
    # Must be rejected with 403 Forbidden!
    assert status == 403
    assert "locked and prohibited" in body["error"]


def test_api_schedules_lifecycle(desktop_server_fixture):
    base_url, _, _ = desktop_server_fixture

    # 1. Register schedule via POST /api/tasks/schedules
    status, body = http_post(
        f"{base_url}/api/tasks/schedules",
        {
            "name": "Hourly Health Check",
            "task_type": "SYSTEM_HEALTH_CHECK",
            "schedule_type": "INTERVAL",
            "expression": "3600",
            "timezone_str": "Asia/Kolkata",
        },
    )
    assert status == 201
    sched = body["schedule"]
    sched_id = sched["schedule_id"]
    assert sched["name"] == "Hourly Health Check"
    assert sched["is_paused"] is False

    # 2. List schedules via GET /api/tasks/schedules
    status, body = http_get(f"{base_url}/api/tasks/schedules")
    assert status == 200
    assert len(body["schedules"]) == 1

    # 3. Pause schedule via POST /api/tasks/schedules/<id>/pause
    status, body = http_post(f"{base_url}/api/tasks/schedules/{sched_id}/pause")
    assert status == 200
    assert body["schedule"]["is_paused"] is True

    # 4. Resume schedule via POST /api/tasks/schedules/<id>/resume
    status, body = http_post(f"{base_url}/api/tasks/schedules/{sched_id}/resume")
    assert status == 200
    assert body["schedule"]["is_paused"] is False

    # 5. Trigger schedule via POST /api/tasks/schedules/<id>/trigger
    status, body = http_post(f"{base_url}/api/tasks/schedules/{sched_id}/trigger")
    assert status == 201
    assert body["task"]["metadata"]["schedule_id"] == sched_id

    # 6. Delete schedule via POST /api/tasks/schedules/<id>/delete
    status, body = http_post(f"{base_url}/api/tasks/schedules/{sched_id}/delete")
    assert status == 200
    assert body["deleted"] is True


def test_api_metrics_endpoint(desktop_server_fixture):
    base_url, _, _ = desktop_server_fixture
    status, body = http_get(f"{base_url}/api/tasks/metrics")
    assert status == 200
    assert "metrics" in body
    assert body["authority"] == "OBSERVATION_ONLY"
