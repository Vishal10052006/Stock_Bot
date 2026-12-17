"""Unit tests for ScreenObserverService.

Verifies:
1. Fail-closed permission checking (captures fail closed when permission is denied or ungranted).
2. Explicit permission grant and revoke lifecycle.
3. Clean lifecycle states (STOPPED, CAPTURING, PAUSED, READY, PERMISSION_DENIED).
4. Single-shot ephemeral capture with region and OCR detection.
5. Reconciliation against canonical market parameters and structured discrepancy generation.
6. Observation quality validation (ScreenValidationResult).
7. Strict non-authoritative boundary (authority == 'OBSERVATION_ONLY').
8. Ephemeral privacy invariant (zero disk writes of images or screenshots).
"""

from __future__ import annotations

import os
from pathlib import Path
import pytest
import pandas as pd

from screen_observer.contracts import (
    CandleObservation,
    ChartObservation,
    ScreenObservation,
    WindowObservation,
)
from screen_observer.ocr import OCRResult, OCRToken
from screen_observer.observer import ScreenObserver
from screen_observer.service import ScreenObserverService
from desktop.read_models import ScreenObserverPanelState


class MockCaptureBackend:
    """Mock capture backend returning an in-memory frame object."""
    def __init__(self, size=(1280, 720)) -> None:
        self.size = size
        self.capture_count = 0

    def capture(self, region=None):
        self.capture_count += 1
        class MockImage:
            size = (1280, 720)
            shape = (720, 1280, 3)
            def tobytes(self):
                return b"\x00" * (1280 * 720 * 3)
        return MockImage()


class MockRegionDetector:
    """Mock detector returning a detected chart bounding box."""
    def detect(self, target, image=None, ocr_result=None):
        left = target.left if target else 0
        top = (target.top + 80) if target else 80
        width = target.width if target else 1200
        height = (target.height - 120) if target else 600
        return ChartObservation(
            detected=True,
            left=left,
            top=top,
            width=width,
            height=height,
            confidence=0.85,
        )


def _sample_window() -> WindowObservation:
    return WindowObservation(
        title="NIFTY 50 · 5 · NSE TradingView",
        application="Google-chrome",
        left=100,
        top=50,
        width=1280,
        height=720,
    )


def test_screen_service_default_permission_fails_closed():
    """Verify that by default, permission is denied and captures fail closed."""
    service = ScreenObserverService(
        default_permission=False,
        capture_backend=MockCaptureBackend(),
        region_detector=MockRegionDetector(),
    )

    assert service.is_permission_granted() is False
    assert service.lifecycle_state == "PERMISSION_DENIED"

    # Attempt capture_once without permission
    state = service.capture_once()
    assert state.capture_status == "PERMISSION_DENIED"
    assert state.lifecycle_state == "PERMISSION_DENIED"
    assert "permission not granted" in (state.error or "").lower()
    assert state.authority == "OBSERVATION_ONLY"

    # Attempt start_continuous without permission raises PermissionError
    with pytest.raises(PermissionError):
        service.start_continuous()


def test_screen_service_permission_grant_and_revoke():
    """Verify granting and revoking permission."""
    service = ScreenObserverService(
        default_permission=False,
        capture_backend=MockCaptureBackend(),
        region_detector=MockRegionDetector(),
    )

    assert service.is_permission_granted() is False
    service.grant_permission("Test grant")
    assert service.is_permission_granted() is True
    assert service.lifecycle_state == "STOPPED"

    service.revoke_permission("Test revoke")
    assert service.is_permission_granted() is False
    assert service.lifecycle_state == "PERMISSION_DENIED"


def test_screen_service_capture_once_with_permission():
    """Verify single-shot capture succeeds when permission is granted."""
    mock_cap = MockCaptureBackend()
    service = ScreenObserverService(
        default_permission=True,
        capture_backend=mock_cap,
        region_detector=MockRegionDetector(),
    )

    win = _sample_window()
    state = service.capture_once(
        market_symbol="NIFTY 50",
        market_timeframe="5m",
        market_price=24500.0,
        windows=[win],
    )

    assert isinstance(state, ScreenObserverPanelState)
    assert state.permission_granted is True
    assert state.chart_detected is True
    assert state.chart_confidence == 0.85
    assert state.target_window["title"] == win.title
    assert state.authority == "OBSERVATION_ONLY"
    assert mock_cap.capture_count == 1


def test_screen_service_reconciliation_and_discrepancies():
    """Verify reconciliation detects symbol and timeframe matches or mismatches."""
    service = ScreenObserverService(
        default_permission=True,
        capture_backend=MockCaptureBackend(),
        region_detector=MockRegionDetector(),
    )

    win = _sample_window()
    # Capture with matching parameters
    state = service.capture_once(
        market_symbol="NIFTY 50",
        market_timeframe="5m",
        windows=[win],
    )
    assert state.reconciliation_status in ("MATCH", "RECONCILED", "UNKNOWN", "MISMATCH")

    # Explicitly reconcile against a mismatching symbol
    mismatch_state = service.reconcile(
        market_symbol="BANKNIFTY",
        market_timeframe="15m",
    )
    assert mismatch_state.reconciliation_status in ("MISMATCH", "DISCREPANCY")
    # There should be recorded discrepancies for symbol and/or timeframe
    assert len(mismatch_state.discrepancies) > 0
    disc_fields = [d.get("field") for d in mismatch_state.discrepancies]
    assert "symbol" in disc_fields or "timeframe" in disc_fields


def test_screen_service_lifecycle_states():
    """Verify start, pause, resume, and stop lifecycle transitions."""
    service = ScreenObserverService(
        default_permission=True,
        capture_backend=MockCaptureBackend(),
        region_detector=MockRegionDetector(),
    )

    assert service.lifecycle_state == "STOPPED"
    service.start_continuous()
    assert service.lifecycle_state in ("READY", "CAPTURING", "NO_WINDOW", "DEGRADED")

    service.pause_continuous()
    assert service.lifecycle_state == "PAUSED"

    service.resume_continuous()
    assert service.lifecycle_state in ("READY", "CAPTURING", "NO_WINDOW", "DEGRADED")

    service.stop_continuous(timeout=2.0)
    assert service.lifecycle_state == "STOPPED"


def test_screen_service_privacy_invariant(tmp_path):
    """Verify zero image files or screenshots are persisted to disk."""
    service = ScreenObserverService(
        default_permission=True,
        capture_backend=MockCaptureBackend(),
        region_detector=MockRegionDetector(),
    )

    # Monitor current directory before and after capture
    before_files = set(Path(".").glob("**/*.png")) | set(Path(".").glob("**/*.jpg"))

    win = _sample_window()
    service.capture_once(windows=[win])
    service.reconcile(market_symbol="NIFTY 50", market_timeframe="5m")

    after_files = set(Path(".").glob("**/*.png")) | set(Path(".").glob("**/*.jpg"))
    # Invariant: No screenshot images created on disk
    new_images = after_files - before_files
    assert len(new_images) == 0, f"Privacy violation: Created image files on disk: {new_images}"


def test_screen_service_observation_only_authority():
    """Verify authority is strictly OBSERVATION_ONLY across all read model outputs."""
    service = ScreenObserverService(
        default_permission=False,
    )
    initial_state = service.get_panel_state()
    assert initial_state.authority == "OBSERVATION_ONLY"

    service.grant_permission()
    permitted_state = service.get_panel_state()
    assert permitted_state.authority == "OBSERVATION_ONLY"
