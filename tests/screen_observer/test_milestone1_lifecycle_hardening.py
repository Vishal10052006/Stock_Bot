"""Tests for Milestone 1: Observer Lifecycle, Whitelist & Fail-Closed Capture Hardening.

Covers:
- Fail-closed capture when target window is absent (no full desktop leak).
- WindowDetector whitelist configuration via environment variable.
- Off-screen and minimized window rejection.
- Upstox application detection support.
- Capture backend exception handling and degradation.
- Duplicate frame caching via frame hashing.
- ObserverState enum lifecycle and runtime state transitions.
"""

from __future__ import annotations

import os
from datetime import timedelta
from unittest.mock import MagicMock, patch
import numpy as np
import pandas as pd
import pytest

from screen_observer.contracts import (
    ChartObservation,
    ObserverState,
    ScreenConfidence,
    ScreenObservation,
    WindowObservation,
)
from screen_observer.detection import WindowDetector
from screen_observer.observer import ScreenObserver
from screen_observer.runtime import ScreenEvent, ScreenObserverRuntime


class MockCaptureBackend:
    """Mock capture backend returning a synthetic image frame."""

    def __init__(self, frame: np.ndarray | None = None) -> None:
        if frame is None:
            self.frame = np.full((100, 100, 3), 128, dtype=np.uint8)
        else:
            self.frame = frame
        self.call_count = 0

    def capture(self, region: WindowObservation | None = None) -> np.ndarray:
        self.call_count += 1
        return self.frame.copy()


def test_observer_fails_closed_when_no_whitelisted_window_found() -> None:
    """ScreenObserver must fail-closed when no whitelisted window is detected.

    Crucially, it must NOT fall back to full desktop capture by default.
    """
    mock_backend = MockCaptureBackend()
    observer = ScreenObserver(
        capture_backend=mock_backend,
        allow_fallback_desktop=False,
    )

    windows = [
        WindowObservation(
            title="Google Chrome - Search",
            application="google-chrome",
            left=0,
            top=0,
            width=1920,
            height=1080,
        ),
        WindowObservation(
            title="bash",
            application="gnome-terminal",
            left=100,
            top=100,
            width=800,
            height=600,
        ),
    ]

    obs = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
        windows=windows,
    )

    assert obs.status == "NO_TARGET_WINDOW"
    assert obs.target_window is None
    assert obs.image is None
    assert obs.confidence.overall == 0.0
    # Capture backend must never have been called
    assert mock_backend.call_count == 0

    # Visual context conversion also preserves fail-closed status
    vc = observer.to_visual_context(obs)
    assert vc.status == "NO_TARGET_WINDOW"
    assert vc.chart_detected is False


def test_observer_allow_fallback_desktop_opt_in() -> None:
    """When allow_fallback_desktop=True is explicitly set, desktop fallback is allowed."""
    mock_backend = MockCaptureBackend()
    observer = ScreenObserver(
        capture_backend=mock_backend,
        allow_fallback_desktop=True,
    )

    obs = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
        windows=[],
    )

    assert mock_backend.call_count == 1
    assert obs.status == "OBSERVED"
    assert obs.image is not None


def test_observer_handles_capture_backend_exception() -> None:
    """When capture backend fails (e.g. Wayland disconnect), observe() degrades gracefully."""
    mock_backend = MagicMock()
    mock_backend.capture.side_effect = RuntimeError("PipeWire capture stream lost")

    observer = ScreenObserver(
        capture_backend=mock_backend,
        allow_fallback_desktop=False,
    )

    target_window = WindowObservation(
        title="TradingView - NIFTY 5m",
        application="tradingview",
        left=0,
        top=0,
        width=1920,
        height=1080,
    )

    obs = observer.observe(
        observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
        windows=[target_window],
    )

    assert obs.status == "CAPTURE_FAILED"
    assert obs.error is not None
    assert "PipeWire capture stream lost" in obs.error
    assert obs.image is None
    assert obs.confidence.overall == 0.0

    vc = observer.to_visual_context(obs)
    assert vc.status == "CAPTURE_FAILED"
    assert vc.error == obs.error


def test_duplicate_frame_cache_reuses_previous_extractions() -> None:
    """Consecutive frames with identical hash reuse OCR and visual parsing results."""
    from screen_observer import observer as observer_module

    mock_backend = MockCaptureBackend()
    observer = ScreenObserver(
        capture_backend=mock_backend,
        enable_frame_cache=True,
    )

    target_window = WindowObservation(
        title="TradingView - NIFTY 5m",
        application="tradingview",
        left=0,
        top=0,
        width=1920,
        height=1080,
    )

    with patch.object(observer_module, "ocr_image", wraps=observer_module.ocr_image) as mock_ocr:
        # First observation
        obs1 = observer.observe(
            observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
            windows=[target_window],
        )
        assert mock_ocr.call_count == 1
        assert obs1.frame_hash is not None

        # Second observation with the exact same frame content
        obs2 = observer.observe(
            observed_at=pd.Timestamp("2026-10-11T10:00:01Z"),
            windows=[target_window],
        )
        # OCR parse should not be called again
        assert mock_ocr.call_count == 1
        assert obs2.frame_hash == obs1.frame_hash
        assert obs2.observed_at == pd.Timestamp("2026-10-11T10:00:01Z")
        assert obs2.symbol == obs1.symbol
        assert obs2.timeframe == obs1.timeframe


def test_window_detector_rejects_offscreen_and_minimized_windows() -> None:
    """WindowDetector rejects windows placed at extreme offscreen/minimized coordinates or below min size."""
    detector = WindowDetector()

    minimized_window = WindowObservation(
        title="TradingView - NIFTY 5m",
        application="tradingview",
        left=-32000,
        top=-32000,
        width=1920,
        height=1080,
    )
    undersized_window = WindowObservation(
        title="TradingView - NIFTY 5m",
        application="tradingview",
        left=0,
        top=0,
        width=200,
        height=150,
    )
    valid_window = WindowObservation(
        title="TradingView - NIFTY 5m",
        application="tradingview",
        left=100,
        top=100,
        width=1600,
        height=900,
    )

    assert detector.select([minimized_window]) is None
    assert detector.select([undersized_window]) is None
    assert detector.select([valid_window]) == valid_window
    assert detector.detect_target_window([valid_window]) == valid_window


def test_window_detector_upstox_support() -> None:
    """WindowDetector recognizes Upstox Desktop and web applications."""
    detector = WindowDetector()

    upstox_window = WindowObservation(
        title="Upstox Pro - NIFTY 50",
        application="upstox-pro",
        left=0,
        top=0,
        width=1280,
        height=720,
    )

    detected = detector.select([upstox_window])
    assert detected == upstox_window


def test_window_detector_environment_variable_override() -> None:
    """STOCK_BOT_SCREEN_WHITELIST environment variable customizes target whitelist."""
    with patch.dict(os.environ, {"STOCK_BOT_SCREEN_WHITELIST": "customapp,mychart"}):
        detector = WindowDetector()
        assert detector.whitelist == ("customapp", "mychart")

        tv_window = WindowObservation(
            title="TradingView",
            application="tradingview",
            left=0,
            top=0,
            width=800,
            height=600,
        )
        custom_window = WindowObservation(
            title="My Custom Chart",
            application="customapp",
            left=0,
            top=0,
            width=800,
            height=600,
        )

        assert detector.select([tv_window]) is None
        assert detector.select([custom_window]) == custom_window


def test_runtime_observer_state_machine_transitions() -> None:
    """ScreenObserverRuntime state transitions correctly across lifecycle states."""
    mock_backend = MockCaptureBackend()
    observer = ScreenObserver(capture_backend=mock_backend, allow_fallback_desktop=False)

    target_window = WindowObservation(
        title="TradingView",
        application="tradingview",
        left=0,
        top=0,
        width=800,
        height=600,
    )

    emitted_events: list[ScreenEvent] = []

    def on_event(event: ScreenEvent) -> None:
        emitted_events.append(event)

    runtime = ScreenObserverRuntime(
        observer=observer,
        interval=timedelta(milliseconds=50),
        window_provider=lambda: [target_window],
        on_event=on_event,
    )

    # Initially not started
    assert runtime.state == ObserverState.STOPPED

    # One observation while stopped
    obs = runtime.observe_once()
    assert obs.status == "OBSERVED"
    assert len(emitted_events) > 0
    # Emitted event includes observer_state (STOPPED since thread is not running)
    assert emitted_events[0].observer_state == ObserverState.STOPPED

    # Test state when running with low confidence (blank mock frame produces confidence < 0.40)
    runtime.start()
    try:
        runtime.observe_once()
        assert runtime.state == ObserverState.DEGRADED

        # Mock high confidence to verify ObserverState.READY
        with patch.object(
            observer,
            "observe",
            return_value=ScreenObservation(
                observed_at=pd.Timestamp("2026-10-11T10:00:00Z"),
                image=np.zeros((10, 10, 3)),
                windows=(target_window,),
                target_window=target_window,
                chart=ChartObservation(detected=True, left=10, top=10, width=500, height=400, confidence=0.9),
                ocr_text=("NIFTY",),
                symbol="NIFTY",
                timeframe="5m",
                indicators=(),
                candles=None,
                confidence=ScreenConfidence(overall=0.85, chart=0.9, ocr=0.8),
                status="OBSERVED",
            ),
        ):
            runtime.observe_once()
            assert runtime.state == ObserverState.READY

        # Test pause state
        runtime.pause()
        assert runtime.state == ObserverState.PAUSED
        runtime.resume()

    finally:
        runtime.stop()

    assert runtime.state == ObserverState.STOPPED

    # Test state when no window is found
    runtime_no_window = ScreenObserverRuntime(
        observer=observer,
        interval=timedelta(milliseconds=50),
        window_provider=lambda: [],
    )
    runtime_no_window.start()
    try:
        runtime_no_window.observe_once()
        assert runtime_no_window.state == ObserverState.NO_WINDOW
    finally:
        runtime_no_window.stop()

    assert runtime_no_window.state == ObserverState.STOPPED
