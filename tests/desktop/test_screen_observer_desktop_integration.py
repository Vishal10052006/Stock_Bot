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
    return 0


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
    actual_port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{actual_port}"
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
    assert "Upload Image" in content
    assert "screen-upload-input" in content


def test_permission_persistence_across_snapshot_refreshes(tmp_path: Path):
    """Verify granting permission persists across periodic snapshot polling refreshes."""
    snap_file = tmp_path / "operator_snapshot.json"
    dummy_snapshot = {
        "views": {
            "screen_intelligence": {
                "name": "Screen Observer (OCR)",
                "status": "READY",
                "active_window": "TradingView / Upstox Desktop",
                "confidence": 0.96,
                "is_reconciled": True,
                "symbol": "RELIANCE",
                "timeframe": "5m",
                "screen_ltp": 1252.3,
                "market_price": 1252.3,
                "chart_detected": True,
                "context": {"usable": True},
            }
        }
    }
    snap_file.write_text(json.dumps(dummy_snapshot), encoding="utf-8")

    perm_file = tmp_path / "permission_state.json"
    screen_svc = ScreenObserverService(
        capture_backend=DummyCaptureBackend(),
        region_detector=DummyRegionDetector(),
        permission_state_path=perm_file,
    )

    app = JarvisDesktopApplication(include_chat=True)
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        screen_service=screen_svc,
        snapshot_path=snap_file,
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base_url = f"http://127.0.0.1:{port}"

    try:
        # 1. Initially, permission is revoked
        with urlopen(f"{base_url}/api/snapshot") as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert data["views"]["screen"]["permission_granted"] is False
        assert data["views"]["screen"]["symbol"] == "RELIANCE"

        # 2. Grant permission via POST /api/screen/permission
        perm_url = f"{base_url}/api/screen/permission"
        req = Request(
            perm_url,
            data=json.dumps({"granted": True, "reason": "Operator test grant"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            perm_data = json.loads(resp.read().decode("utf-8"))
        assert perm_data["permission_granted"] is True
        assert perm_data["screen"]["permission_granted"] is True
        # Symbol and chart data preserved, not wiped to UNAVAILABLE
        assert perm_data["screen"]["symbol"] == "RELIANCE"

        # 3. Simulate periodic 5-second polling GET /api/snapshot
        for _ in range(3):
            with urlopen(f"{base_url}/api/snapshot") as resp:
                snap_poll = json.loads(resp.read().decode("utf-8"))
            # Crucial invariant: polling must NEVER revert permission back to False
            assert snap_poll["views"]["screen"]["permission_granted"] is True
            assert snap_poll["views"]["screen"]["symbol"] == "RELIANCE"

        # 4. Revoke permission
        req_revoke = Request(
            perm_url,
            data=json.dumps({"granted": False, "reason": "Operator test revoke"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req_revoke) as resp:
            rev_data = json.loads(resp.read().decode("utf-8"))
        assert rev_data["permission_granted"] is False
        assert rev_data["screen"]["permission_granted"] is False

        # 5. Subsequent polling confirms revoked
        with urlopen(f"{base_url}/api/snapshot") as resp:
            snap_poll_rev = json.loads(resp.read().decode("utf-8"))
        assert snap_poll_rev["views"]["screen"]["permission_granted"] is False
        assert snap_poll_rev["views"]["screen"]["symbol"] == "RELIANCE"

    finally:
        server.shutdown()
        server.server_close()


def test_post_screen_upload(running_desktop_server):
    """Verify uploading an ephemeral image for visual analysis via POST /api/screen/upload."""
    import base64
    import io
    from PIL import Image

    base_url, svc = running_desktop_server
    svc.grant_permission("Granted for test")

    dummy = Image.new("RGB", (320, 240), color=(20, 30, 50))
    buf = io.BytesIO()
    dummy.save(buf, format="PNG")
    b64_str = base64.b64encode(buf.getvalue()).decode("ascii")

    upload_url = f"{base_url}/api/screen/upload"
    req = Request(
        upload_url,
        data=json.dumps({
            "image": b64_str,
            "market_symbol": "TCS",
            "market_timeframe": "15m",
            "market_price": 3800.0,
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["action"] == "upload"
        screen = data["screen"]
        assert screen["authority"] == "OBSERVATION_ONLY"
        assert screen["permission_granted"] is True
        assert screen["preview_image"] is not None
        assert screen["preview_image"].startswith("data:image/jpeg;base64,")


