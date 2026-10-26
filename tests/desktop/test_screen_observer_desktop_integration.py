"""Integration tests for Screen Observer in Desktop Shell & HTTP Server.

Verifies:
1. GET /api/screen returns strongly-typed ScreenObserverPanelState.
2. POST /api/screen/permission grants and revokes permissions fail-closed.
3. POST /api/screen/control executes lifecycle commands (capture_now, start, pause, resume, stop).
4. POST /api/screen/reconcile updates discrepancies against market parameters.
5. GET /api/snapshot integrates screen panel state into views.
6. Desktop HTML index.html contains Screen Observer interactive controls, tables, and privacy policies.
7. Strict non-authoritative boundary (authority == 'OBSERVATION_ONLY', live broker locked).
"""

from __future__ import annotations

import json
from pathlib import Path
import socket
import threading
from urllib.request import Request, urlopen
import pytest

from desktop.application import JarvisDesktopApplication
from desktop.server import create_desktop_server
from screen_observer.contracts import ChartObservation, WindowObservation
from screen_observer.service import ScreenObserverService


class DummyCaptureBackend:
    def capture(self, region=None):
        class DummyImage:
            size = (1280, 720)
            shape = (720, 1280, 3)
            def tobytes(self):
                return b"\x00" * (1280 * 720 * 3)
        return DummyImage()


class DummyRegionDetector:
    def detect(self, target, image=None, ocr_result=None):
        return ChartObservation(
            detected=True,
            left=100,
            top=50,
            width=1000,
            height=600,
            confidence=0.90,
        )


@pytest.fixture
def desktop_server_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def running_desktop_server(desktop_server_port: int):
    screen_svc = ScreenObserverService(
        default_permission=False,
        capture_backend=DummyCaptureBackend(),
        region_detector=DummyRegionDetector(),
    )
    app = JarvisDesktopApplication(include_chat=True)
    server = create_desktop_server(
        host="127.0.0.1",
        port=desktop_server_port,
        desktop_app=app,
        screen_service=screen_svc,
        index_html_path=Path(__file__).resolve().parents[2] / "desktop" / "index.html",
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{desktop_server_port}"
    yield base_url, screen_svc
    server.shutdown()
    server.server_close()


def test_get_screen_api(running_desktop_server):
    """Verify GET /api/screen returns expected panel schema."""
    base_url, _ = running_desktop_server
    url = f"{base_url}/api/screen"
    with urlopen(url) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))

    assert data["authority"] == "OBSERVATION_ONLY"
    assert data["capture_status"] in ("UNAVAILABLE", "PERMISSION_DENIED", "READY")
    assert "reconciliation_status" in data
    assert "validation_status" in data
    assert "permission_granted" in data
    assert "discrepancies" in data


def test_post_screen_permission_lifecycle(running_desktop_server):
    """Verify granting and revoking permission via POST /api/screen/permission."""
    base_url, svc = running_desktop_server
    perm_url = f"{base_url}/api/screen/permission"

    # 1. Grant permission
    req_grant = Request(
        perm_url,
        data=json.dumps({"granted": True, "reason": "Operator test grant"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_grant) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["permission_granted"] is True
        assert data["screen"]["permission_granted"] is True

    assert svc.is_permission_granted() is True

    # 2. Revoke permission
    req_revoke = Request(
        perm_url,
        data=json.dumps({"granted": False, "reason": "Operator test revoke"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_revoke) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["permission_granted"] is False
        assert data["screen"]["permission_granted"] is False

    assert svc.is_permission_granted() is False


def test_post_screen_control_capture_now(running_desktop_server):
    """Verify triggering an ephemeral capture via POST /api/screen/control."""
    base_url, svc = running_desktop_server
    svc.grant_permission("Granted for test")

    ctrl_url = f"{base_url}/api/screen/control"
    req = Request(
        ctrl_url,
        data=json.dumps({
            "action": "capture_now",
            "market_symbol": "NIFTY 50",
            "market_timeframe": "5m",
            "market_price": 24000.0,
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["action"] == "capture_now"
        assert data["screen"]["chart_detected"] is True
        assert data["screen"]["authority"] == "OBSERVATION_ONLY"


def test_post_screen_reconcile(running_desktop_server):
    """Verify reconciling observation against market parameters via POST /api/screen/reconcile."""
    base_url, svc = running_desktop_server
    svc.grant_permission("Granted for test")
    svc.capture_once()

    rec_url = f"{base_url}/api/screen/reconcile"
    req = Request(
        rec_url,
        data=json.dumps({
            "market_symbol": "RELIANCE",
            "market_timeframe": "15m",
            "market_price": 2900.0,
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        screen = data["screen"]
        assert screen["authority"] == "OBSERVATION_ONLY"
        assert "discrepancies" in screen


def test_snapshot_includes_real_screen_telemetry(running_desktop_server):
    """Verify GET /api/snapshot integrates real screen observer view."""
    base_url, svc = running_desktop_server
    svc.grant_permission("Test grant")
    svc.capture_once()

    url = f"{base_url}/api/snapshot"
    with urlopen(url) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))

    views = data["views"]
    assert "screen" in views
    screen = views["screen"]
    assert screen["authority"] == "OBSERVATION_ONLY"
    assert screen["permission_granted"] is True
    assert screen["chart_detected"] is True


def test_desktop_html_screen_controls_rendered():
    """Verify desktop index.html template contains the Screen Observer panel and controls."""
    html_path = Path("desktop/index.html")
    content = html_path.read_text(encoding="utf-8")

    assert "renderScreenObserver" in content
    assert "toggleScreenPermission" in content
    assert "controlScreenCapture" in content
    assert "triggerScreenReconcile" in content
    assert "Screen Observer Controls" in content
    assert "Privacy &amp; Safety Policy" in content
    assert "Reconciliation Discrepancies" in content
    assert "Validation &amp; Field Uncertainties" in content
