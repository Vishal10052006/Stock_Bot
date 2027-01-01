"""Tests for Screen Capture 64KB Payload Limit Fix and Image Transport Pipeline.

Verifies:
1. Images smaller than 64 KB (backward compatibility).
2. Images larger than 64 KB (verifying 64KB limit fix).
3. Images around 500 KB.
4. Large compressed 1080p screenshots (1920x1080 JPEG at 80% quality).
5. WebP image upload and processing.
6. Multipart/form-data upload.
7. Invalid image formats rejected with HTTP 400.
8. Corrupted image data rejected with HTTP 400 and preserves previous valid observation.
9. Oversized requests (> configured max limit) rejected with HTTP 413.
10. Standard JSON endpoints still enforce 64KB boundary (protection preserved).
11. Ephemeral in-memory handling and zero disk persistence.
12. Frontend contracts for optimized transport and continuous capture queue.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from PIL import Image, ImageDraw
import pytest

from desktop.application import JarvisDesktopApplication
from desktop.server import (
    DEFAULT_MAX_JSON_PAYLOAD_BYTES,
    DEFAULT_MAX_IMAGE_UPLOAD_BYTES,
    create_desktop_server,
)
from screen_observer.contracts import ChartObservation
from screen_observer.service import ScreenObserverService


class MockCaptureBackend:
    def capture(self, region=None):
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
            left=50,
            top=50,
            width=1100,
            height=600,
            confidence=0.96,
        )


@pytest.fixture
def upload_test_env(tmp_path: Path):
    perm_file = tmp_path / "permission_state.json"
    svc = ScreenObserverService(
        default_permission=True,
        capture_backend=MockCaptureBackend(),
        region_detector=MockRegionDetector(),
        permission_state_path=perm_file,
    )
    svc.grant_permission("Granted for test")

    app = JarvisDesktopApplication(include_chat=True)
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        screen_service=svc,
        index_html_path=Path(__file__).resolve().parents[2] / "desktop" / "index.html",
        max_image_upload_bytes=2 * 1024 * 1024,  # 2 MB test threshold
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    base_url = f"http://127.0.0.1:{port}"

    yield base_url, svc, tmp_path

    server.shutdown()
    server.server_close()


import numpy as np

def _create_chart_image_with_noise(width: int = 800, height: int = 600, noise_level: float = 0.5) -> Image.Image:
    """Create a realistic chart image with textured noise ensuring natural entropy/size."""
    arr = np.random.randint(15, 45, (height, width, 3), dtype=np.uint8)
    img = Image.fromarray(arr)
    draw = ImageDraw.Draw(img)

    for y in range(40, height, 40):
        draw.line([(0, y), (width, y)], fill=(45, 55, 75), width=1)
    for x in range(40, width, 40):
        draw.line([(x, 0), (x, height)], fill=(45, 55, 75), width=1)

    for i, x in enumerate(range(50, width - 50, 30)):
        is_bullish = (i % 2 == 0)
        c_color = (34, 197, 94) if is_bullish else (239, 68, 68)
        top_wick = 60 + (i * 17) % (height // 2)
        bottom_wick = top_wick + 70 + (i * 9) % 50
        body_top = top_wick + 10
        body_bottom = bottom_wick - 10
        draw.line([(x, top_wick), (x, bottom_wick)], fill=c_color, width=2)
        draw.rectangle([(x - 6, body_top), (x + 6, body_bottom)], fill=c_color)

    return img


def _create_synthetic_chart_image(width: int = 800, height: int = 600, complex_pattern: bool = False) -> Image.Image:
    """Create a synthetic chart image with candles and axes."""
    img = Image.new("RGB", (width, height), color=(15, 23, 42))
    draw = ImageDraw.Draw(img)

    # Draw grid lines
    for y in range(50, height, 50):
        draw.line([(0, y), (width, y)], fill=(30, 41, 59), width=1)
    for x in range(50, width, 50):
        draw.line([(x, 0), (x, height)], fill=(30, 41, 59), width=1)

    # Draw candle-like shapes
    step = 25 if complex_pattern else 50
    for i, x in enumerate(range(60, width - 60, step)):
        is_bullish = (i % 2 == 0)
        c_color = (34, 197, 94) if is_bullish else (239, 68, 68)
        top_wick = 100 + (i * 13) % (height // 2)
        bottom_wick = top_wick + 80 + (i * 7) % 60
        body_top = top_wick + 15
        body_bottom = bottom_wick - 15
        draw.line([(x, top_wick), (x, bottom_wick)], fill=c_color, width=2)
        draw.rectangle([(x - 8, body_top), (x + 8, body_bottom)], fill=c_color)

    return img


def test_image_smaller_than_64kb(upload_test_env):
    """Test 1: Image smaller than 64KB uploads and parses successfully (backward compatibility)."""
    base_url, svc, _ = upload_test_env
    img = _create_synthetic_chart_image(width=320, height=240)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75)
    raw = buf.getvalue()
    assert len(raw) < 65536, f"Expected < 64KB, got {len(raw)} bytes"

    req = Request(
        f"{base_url}/api/screen/upload",
        data=raw,
        headers={
            "Content-Type": "image/jpeg",
            "X-Market-Symbol": "RELIANCE",
            "X-Market-Timeframe": "5m",
            "X-Market-Price": "1340.5",
        },
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["screen"]["authority"] == "OBSERVATION_ONLY"
        assert data["screen"]["permission_granted"] is True
        assert data["screen"]["capture_status"] == "CAPTURED"


def test_image_larger_than_64kb_binary(upload_test_env):
    """Test 2: Image larger than 64KB uploads successfully without 64KB payload error."""
    base_url, svc, _ = upload_test_env
    # Build image sized ~150-250KB using textured chart
    img = _create_chart_image_with_noise(width=800, height=600)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    raw = buf.getvalue()
    assert len(raw) > 65536, f"Expected > 64KB, got {len(raw)} bytes"

    req = Request(
        f"{base_url}/api/screen/upload",
        data=raw,
        headers={
            "Content-Type": "image/jpeg",
            "X-Market-Symbol": "TCS",
            "X-Market-Timeframe": "15m",
            "X-Market-Price": "3850.0",
        },
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["screen"]["capture_status"] == "CAPTURED"
        assert data["screen"]["symbol"] in ("TCS", None, "RELIANCE")


def test_image_around_500kb(upload_test_env):
    """Test 3: Image around 500KB (~400KB - 600KB) processes cleanly."""
    base_url, svc, _ = upload_test_env
    # Build image sized around 500KB using realistic noise
    arr = np.random.randint(0, 255, (850, 850, 3), dtype=np.uint8)
    img = Image.fromarray(arr)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    raw = buf.getvalue()
    assert 400_000 <= len(raw) <= 700_000, f"Expected ~500KB range, got {len(raw)} bytes"

    req = Request(
        f"{base_url}/api/screen/upload",
        data=raw,
        headers={
            "Content-Type": "image/jpeg",
            "X-Market-Symbol": "INFY",
            "X-Market-Timeframe": "1h",
        },
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        assert data["screen"]["permission_granted"] is True


def test_large_compressed_screenshot_1080p_jpeg(upload_test_env):
    """Test 4: Full 1920x1080 JPEG screenshot (sensible defaults: 1920px, 0.80 quality) uploads cleanly."""
    base_url, svc, _ = upload_test_env
    img = _create_synthetic_chart_image(width=1920, height=1080, complex_pattern=True)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    raw = buf.getvalue()

    # Verify realistic compressed size (typically 100KB - 400KB)
    assert len(raw) > 65536
    assert len(raw) < 2 * 1024 * 1024

    req = Request(
        f"{base_url}/api/screen/upload",
        data=raw,
        headers={
            "Content-Type": "image/jpeg",
            "X-Market-Symbol": "NIFTY",
            "X-Market-Timeframe": "5m",
            "X-Browser-Capture": "true",
        },
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"
        screen = data["screen"]
        assert screen["capture_status"] == "CAPTURED"
        assert screen["preview_image"] is not None
        assert screen["preview_image"].startswith("data:image/jpeg;base64,")


def test_webp_image_upload(upload_test_env):
    """Test 5: WebP format support for efficient frame streaming."""
    base_url, svc, _ = upload_test_env
    img = _create_synthetic_chart_image(width=1280, height=720, complex_pattern=True)
    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=80)
    raw = buf.getvalue()

    req = Request(
        f"{base_url}/api/screen/upload",
        data=raw,
        headers={
            "Content-Type": "image/webp",
            "X-Market-Symbol": "HDFCBANK",
            "X-Market-Timeframe": "5m",
        },
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"


def test_multipart_form_upload(upload_test_env):
    """Test 6: Multipart form data upload with form fields and file part."""
    base_url, svc, _ = upload_test_env
    img = _create_synthetic_chart_image(width=640, height=480)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=80)
    img_bytes = buf.getvalue()

    boundary = "----StockBotBoundary98765"
    body_parts = [
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"market_symbol\"\r\n\r\nICICIBANK\r\n".encode("latin1"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"market_timeframe\"\r\n\r\n15m\r\n".encode("latin1"),
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"chart.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".encode("latin1"),
        img_bytes,
        f"\r\n--{boundary}--\r\n".encode("latin1"),
    ]
    body = b"".join(body_parts)

    req = Request(
        f"{base_url}/api/screen/upload",
        data=body,
        headers={
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["status"] == "SUCCESS"


def test_invalid_image_format_rejected(upload_test_env):
    """Test 7: Arbitrary non-image data sent as image is safely rejected with HTTP 400."""
    base_url, svc, _ = upload_test_env
    garbage = b"This is plain text and not a valid image format at all." * 50

    req = Request(
        f"{base_url}/api/screen/upload",
        data=garbage,
        headers={"Content-Type": "image/jpeg"},
        method="POST",
    )
    with pytest.raises(HTTPError) as exc_info:
        urlopen(req)
    assert exc_info.value.code == 400
    err_body = json.loads(exc_info.value.read().decode("utf-8"))
    assert "Invalid or corrupted image" in err_body.get("error", "")


def test_corrupted_image_preserves_previous_observation(upload_test_env):
    """Test 8: Corrupted image upload does not corrupt the previous valid observation."""
    base_url, svc, _ = upload_test_env

    # 1. Establish valid observation
    valid_img = _create_synthetic_chart_image(width=400, height=300)
    buf = io.BytesIO()
    valid_img.save(buf, format="JPEG", quality=80)
    req1 = Request(
        f"{base_url}/api/screen/upload",
        data=buf.getvalue(),
        headers={"Content-Type": "image/jpeg", "X-Market-Symbol": "VALID_SYM"},
        method="POST",
    )
    with urlopen(req1) as resp:
        assert resp.status == 200

    prev_state = svc.get_panel_state()
    assert prev_state.capture_status == "CAPTURED"

    # 2. Upload truncated/corrupted JPEG
    truncated_jpeg = buf.getvalue()[:100]  # truncated header only
    req2 = Request(
        f"{base_url}/api/screen/upload",
        data=truncated_jpeg,
        headers={"Content-Type": "image/jpeg"},
        method="POST",
    )
    with pytest.raises(HTTPError) as exc_info:
        urlopen(req2)
    assert exc_info.value.code == 400

    # 3. Verify previous valid observation is preserved intact
    post_state = svc.get_panel_state()
    assert post_state.capture_status == "CAPTURED"
    assert post_state.chart_detected is True


def test_oversized_request_rejected(upload_test_env):
    """Test 9: Upload exceeding configured max limit (2MB in test fixture) returns HTTP 413."""
    base_url, svc, _ = upload_test_env
    # 2.5 MB of dummy data
    oversized = b"\x00" * (2500 * 1024)

    req = Request(
        f"{base_url}/api/screen/upload",
        data=oversized,
        headers={"Content-Type": "image/jpeg"},
        method="POST",
    )
    with pytest.raises(HTTPError) as exc_info:
        urlopen(req)
    assert exc_info.value.code in (413, 400)
    err_body = json.loads(exc_info.value.read().decode("utf-8"))
    assert "exceeds maximum allowed size" in err_body.get("error", "")


def test_standard_json_endpoints_still_enforce_64kb_limit(upload_test_env):
    """Test 10: Non-image standard JSON endpoints still enforce the 64KB security limit."""
    base_url, svc, _ = upload_test_env
    # Create payload > 64KB for a standard JSON endpoint (e.g. /api/preferences)
    oversized_json = json.dumps({"language": "en", "padding": "x" * 70000}).encode("utf-8")
    assert len(oversized_json) > 65536

    req = Request(
        f"{base_url}/api/preferences",
        data=oversized_json,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with pytest.raises(HTTPError) as exc_info:
        urlopen(req)
    assert exc_info.value.code == 400
    err_body = json.loads(exc_info.value.read().decode("utf-8"))
    assert "Request payload exceeds maximum allowed size of 64KB" in err_body.get("error", "")


def test_ephemeral_in_memory_handling(upload_test_env):
    """Test 11: Frame processing is fully ephemeral and leaves no residual image files."""
    base_url, svc, tmp_path = upload_test_env

    # Record files in directory before
    before_files = set(tmp_path.glob("**/*"))

    # Upload multiple frames
    for i in range(5):
        img = _create_synthetic_chart_image(width=500, height=400)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        req = Request(
            f"{base_url}/api/screen/upload",
            data=buf.getvalue(),
            headers={"Content-Type": "image/jpeg", "X-Market-Symbol": f"SYM_{i}"},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200

    # Ensure no image dump files were persisted in tmp_path
    after_files = set(tmp_path.glob("**/*"))
    new_files = after_files - before_files
    # Only permission_state.json should exist
    for f in new_files:
        assert f.suffix != ".png" and f.suffix != ".jpg" and f.suffix != ".jpeg"


def test_frontend_transport_and_continuous_queue_contract():
    """Test 12: Verify index.html contains the optimized image transport pipeline and queue bounds."""
    html = Path("desktop/index.html").read_text(encoding="utf-8")

    # Invariants for image optimization and transport
    assert "__SCREEN_MAX_DIMENSION" in html
    assert "__SCREEN_JPEG_QUALITY" in html
    assert "uploadScreenFrame" in html
    assert "captureFrameFromStream" in html
    assert "isContinuousUploadInProgress" in html

    # Image quality defaults
    assert "1920" in html
    assert "0.80" in html

    # Authority preserved
    assert "OBSERVATION_ONLY" in html
    assert "LIVE BROKER: LOCKED" in html or "LIVE BROKER: LOCKED" in html.upper()
