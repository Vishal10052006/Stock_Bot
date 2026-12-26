"""Comprehensive tests for Screen Observer Permission Lifecycle and State Synchronization.

Covers:
1. Successful permission grant.
2. Permission denial.
3. Permission revocation.
4. User cancellation.
5. Unsupported browser API.
6. Browser capture failure.
7. Track termination.
8. Repeated grant attempts.
9. Capture after permission grant.
10. Continuous capture and pause.
11. Frontend/backend state synchronization.
12. Strict non-authoritative boundary (OBSERVATION_ONLY).
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen
import pytest

from desktop.application import JarvisDesktopApplication
from desktop.read_models import ScreenObserverPanelState, build_screen_panel
from desktop.server import create_desktop_server
from desktop.snapshot_bridge import RuntimeSnapshotBridge
from screen_observer.contracts import ChartObservation
from screen_observer.service import ScreenObserverService


class MockCaptureBackend:
    def __init__(self, succeed: bool = True):
        self.succeed = succeed

    def capture(self, region=None):
        if not self.succeed:
            raise RuntimeError("Cannot connect to display: connection lost")

        class MockImage:
            size = (1280, 720)
            shape = (720, 1280, 3)

            def tobytes(self):
                return b"\x00" * (1280 * 720 * 3)

        return MockImage()


class MockRegionDetector:
    def detect(self, target, image=None, ocr_result=None):
        return ChartObservation(
            detected=True,
            left=100,
            top=50,
            width=1000,
            height=600,
            confidence=0.95,
        )


@pytest.fixture
def screen_test_env(tmp_path: Path):
    perm_file = tmp_path / "permission_state.json"
    svc = ScreenObserverService(
        default_permission=False,
        capture_backend=MockCaptureBackend(succeed=True),
        region_detector=MockRegionDetector(),
        permission_state_path=perm_file,
    )
    app = JarvisDesktopApplication(include_chat=True)
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        screen_service=svc,
        index_html_path=Path(__file__).resolve().parents[2] / "desktop" / "index.html",
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base_url = f"http://127.0.0.1:{port}"

    yield base_url, svc, perm_file

    server.shutdown()
    server.server_close()


def test_successful_permission_grant(screen_test_env):
    """Test 1: Successful permission grant transitions state to GRANTED, READY."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    req = Request(
        perm_url,
        data=json.dumps({"granted": True, "status": "GRANTED", "reason": "Operator grant"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["status"] == "SUCCESS"
    assert data["permission_granted"] is True
    assert data["permission_state"] == "GRANTED"
    assert svc.is_permission_granted() is True

    # Check /api/screen reflects granted state
    with urlopen(f"{base_url}/api/screen") as resp:
        screen_data = json.loads(resp.read().decode("utf-8"))
    assert screen_data["permission_granted"] is True
    assert screen_data["permission_state"] == "GRANTED"
    assert screen_data["authority"] == "OBSERVATION_ONLY"


def test_permission_denial(screen_test_env):
    """Test 2: Permission denial fails closed to DENIED, STOPPED."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    req = Request(
        perm_url,
        data=json.dumps({"granted": False, "denied": True, "status": "DENIED", "reason": "User denied permission dialog"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["status"] == "SUCCESS"
    assert data["permission_granted"] is False
    assert data["permission_state"] == "DENIED"
    assert svc.is_permission_granted() is False
    assert data["screen"]["lifecycle_state"] == "STOPPED"
    assert data["screen"]["capture_status"] in ("IDLE", "PERMISSION_DENIED")


def test_permission_revocation(screen_test_env):
    """Test 3: Permission revocation transitions from GRANTED to REVOKED, STOPPED."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    # Grant first
    req1 = Request(
        perm_url,
        data=json.dumps({"granted": True, "reason": "Initial grant"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req1) as resp:
        assert json.loads(resp.read().decode("utf-8"))["permission_granted"] is True

    # Revoke
    req2 = Request(
        perm_url,
        data=json.dumps({"granted": False, "status": "REVOKED", "reason": "Operator revoke via UI"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req2) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["permission_granted"] is False
    assert data["permission_state"] == "REVOKED"
    assert svc.is_permission_granted() is False
    assert data["screen"]["lifecycle_state"] == "STOPPED"
    assert data["screen"]["capture_status"] in ("IDLE", "PERMISSION_DENIED")


def test_user_cancellation(screen_test_env):
    """Test 4: User cancellation in browser dialog fails closed without corrupted state."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    req = Request(
        perm_url,
        data=json.dumps({
            "granted": False,
            "denied": True,
            "status": "DENIED",
            "reason": "Screen capture permission was cancelled or denied by operator."
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["permission_granted"] is False
    assert data["permission_state"] == "DENIED"
    assert data["screen"]["lifecycle_state"] == "STOPPED"
    assert data["screen"]["chart_detected"] is False


def test_unsupported_browser_api_fallback(screen_test_env):
    """Test 5: Unsupported browser API triggers fallback; if backend capture fails, fails closed."""
    base_url, svc, _ = screen_test_env
    # Swap backend to failing backend (simulating OS display failure)
    svc._observer.capture_backend = MockCaptureBackend(succeed=False)

    # 1. Fallback grants permission to attempt test capture
    perm_url = f"{base_url}/api/screen/permission"
    req_grant = Request(
        perm_url,
        data=json.dumps({"granted": True, "reason": "Native backend authorization attempt"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_grant) as resp:
        assert json.loads(resp.read().decode("utf-8"))["permission_granted"] is True

    # 2. Test capture fails
    ctrl_url = f"{base_url}/api/screen/control"
    req_cap = Request(
        ctrl_url,
        data=json.dumps({"action": "capture_now"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_cap) as resp:
        cap_data = json.loads(resp.read().decode("utf-8"))
    assert cap_data["screen"]["capture_status"] == "CAPTURE_FAILED"

    # 3. Client revokes permission because capture failed: never report GRANTED if capture fails
    req_revoke = Request(
        perm_url,
        data=json.dumps({"granted": False, "denied": True, "status": "DENIED", "reason": "Native capture test failed"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_revoke) as resp:
        rev_data = json.loads(resp.read().decode("utf-8"))
    assert rev_data["permission_granted"] is False
    assert rev_data["permission_state"] == "DENIED"
    assert rev_data["screen"]["lifecycle_state"] == "STOPPED"


def test_browser_capture_failure_fails_closed(screen_test_env):
    """Test 6: Invariant: Never report permission as GRANTED unless capture actually succeeds."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    # If capture fails after dialog, client informs permission endpoint of failure
    req = Request(
        perm_url,
        data=json.dumps({
            "granted": False,
            "denied": True,
            "status": "DENIED",
            "reason": "Capture failed: Unable to read pixel frame from selected window."
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["permission_granted"] is False
    assert data["permission_state"] == "DENIED"
    assert svc.is_permission_granted() is False


def test_track_termination_stops_sharing(screen_test_env):
    """Test 7: When user stops sharing through browser controls, session stops cleanly."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    # Start active
    svc.grant_permission("Granted")
    svc.start_continuous()
    assert svc.get_panel_state().lifecycle_state == "RUNNING"

    # Track termination event arrives
    req = Request(
        perm_url,
        data=json.dumps({
            "granted": False,
            "status": "REVOKED",
            "reason": "Operator stopped sharing via browser controls"
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["permission_granted"] is False
    assert data["permission_state"] == "REVOKED"
    assert svc.is_permission_granted() is False
    # Runtime was paused/stopped
    assert svc.lifecycle_state in ("STOPPED", "PAUSED", "PERMISSION_DENIED")


def test_repeated_grant_attempts(screen_test_env):
    """Test 8: Idempotent repeated grant and revoke calls."""
    base_url, svc, _ = screen_test_env
    perm_url = f"{base_url}/api/screen/permission"

    for _ in range(3):
        req = Request(
            perm_url,
            data=json.dumps({"granted": True, "reason": "Repeated grant"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert data["permission_granted"] is True

    for _ in range(3):
        req = Request(
            perm_url,
            data=json.dumps({"granted": False, "reason": "Repeated revoke"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        assert data["permission_granted"] is False


def test_capture_after_permission_grant(screen_test_env):
    """Test 9: Capturing a frame after authorization populates observation evidence."""
    base_url, svc, _ = screen_test_env
    svc.grant_permission("Granted for test")

    ctrl_url = f"{base_url}/api/screen/control"
    req = Request(
        ctrl_url,
        data=json.dumps({
            "action": "capture_now",
            "market_symbol": "RELIANCE",
            "market_timeframe": "5m",
            "market_price": 1339.7,
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    assert data["status"] == "SUCCESS"
    screen = data["screen"]
    assert screen["permission_granted"] is True
    assert screen["capture_status"] == "CAPTURED"
    assert screen["chart_detected"] is True
    assert screen["authority"] == "OBSERVATION_ONLY"


def test_continuous_capture_and_pause(screen_test_env):
    """Test 10: Continuous capture start, pause, resume, and stop."""
    base_url, svc, _ = screen_test_env
    svc.grant_permission("Granted")
    ctrl_url = f"{base_url}/api/screen/control"

    # Start
    req_start = Request(
        ctrl_url,
        data=json.dumps({"action": "start"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_start) as resp:
        d = json.loads(resp.read().decode("utf-8"))
        assert d["status"] == "SUCCESS"
        assert d["screen"]["lifecycle_state"] == "RUNNING"

    # Pause
    req_pause = Request(
        ctrl_url,
        data=json.dumps({"action": "pause"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_pause) as resp:
        d = json.loads(resp.read().decode("utf-8"))
        assert d["status"] == "SUCCESS"
        assert d["screen"]["lifecycle_state"] == "PAUSED"

    # Resume
    req_resume = Request(
        ctrl_url,
        data=json.dumps({"action": "resume"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_resume) as resp:
        d = json.loads(resp.read().decode("utf-8"))
        assert d["status"] == "SUCCESS"
        assert d["screen"]["lifecycle_state"] == "RUNNING"

    # Stop
    req_stop = Request(
        ctrl_url,
        data=json.dumps({"action": "stop"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req_stop) as resp:
        d = json.loads(resp.read().decode("utf-8"))
        assert d["status"] == "SUCCESS"
        assert d["screen"]["lifecycle_state"] == "STOPPED"


def test_frontend_backend_state_synchronization(screen_test_env):
    """Test 11: Invariant: State is never inconsistent (e.g. CAPTURED while REVOKED)."""
    base_url, svc, _ = screen_test_env

    # 1. State when REVOKED
    svc.revoke_permission("Revoked")
    with urlopen(f"{base_url}/api/screen") as resp:
        data = json.loads(resp.read().decode("utf-8"))
    assert data["permission_granted"] is False
    assert data["permission_state"] == "REVOKED"
    assert data["capture_status"] != "CAPTURED"
    assert data["lifecycle_state"] == "STOPPED"
    assert data["chart_detected"] is False

    # 2. State when GRANTED and captured
    svc.grant_permission("Granted")
    svc.capture_once()
    with urlopen(f"{base_url}/api/screen") as resp:
        data = json.loads(resp.read().decode("utf-8"))
    assert data["permission_granted"] is True
    assert data["permission_state"] == "GRANTED"
    assert data["capture_status"] == "CAPTURED"
    assert data["lifecycle_state"] == "READY"
    assert data["chart_detected"] is True

    # 3. Snapshot endpoint also synchronized
    with urlopen(f"{base_url}/api/snapshot") as resp:
        snap = json.loads(resp.read().decode("utf-8"))
    assert snap["views"]["screen"]["permission_granted"] is True
    assert snap["views"]["screen"]["capture_status"] == "CAPTURED"


def test_desktop_html_contract_and_user_activation():
    """Test 12: Verify index.html contains direct user click handler and mediaDevices integration."""
    html = Path("desktop/index.html").read_text(encoding="utf-8")

    # Invariants for direct user interaction and MediaDevices
    assert "grantScreenPermission" in html
    assert "revokeScreenPermission" in html
    assert "navigator.mediaDevices.getDisplayMedia" in html
    assert "releaseScreenCaptureStream" in html
    assert "handleScreenTrackEnded" in html
    assert "handleScreenPermissionDenied" in html
    assert "track.onended" in html
    assert "captureFrameFromStream" in html

    # Authority preserved
    assert "OBSERVATION_ONLY" in html
    assert "Privacy &amp; Safety Policy" in html
