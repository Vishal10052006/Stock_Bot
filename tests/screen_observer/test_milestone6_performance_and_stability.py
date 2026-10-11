"""Deterministic tests for Screen Observer Milestone 6: Performance, Caching & Runtime Stability (S14)."""

import threading
import time
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from screen_observer.contracts import (
    CandleObservation,
    ChartObservation,
    ScreenConfidence,
    ScreenObservation,
    WindowObservation,
)
from screen_observer.ocr import OCRConfig, OCRResult
from screen_observer.observer import ScreenObserver
from screen_observer.parsers import clean_ocr_numeric_text, parse_currency_amount
from screen_observer.runtime import ScreenObserverRuntime


class SyntheticBackend:
    """Deterministic synthetic capture backend with call count tracking."""

    def __init__(self, color: int = 0) -> None:
        self.call_count = 0
        self.color = color
        self.image = np.full((600, 800, 3), fill_value=color, dtype=np.uint8)

    def capture(self, region=None):
        self.call_count += 1
        return self.image


def test_fast_path_reuses_cached_observation():
    """Identical frame, window geometry, and OCR config reuse cached results."""
    backend = SyntheticBackend(color=10)
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True)
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)
    ts1 = pd.Timestamp("2026-10-10 10:00:00+05:30")
    ts2 = pd.Timestamp("2026-10-10 10:00:01+05:30")

    obs1 = observer.observe(observed_at=ts1, windows=[win])
    assert backend.call_count == 1
    assert observer.cache_size == 1
    timings1 = observer.last_stage_timings
    assert "ocr" in timings1
    assert "fast_path_reused" not in timings1

    # Second observe: same frame, same window, same config
    obs2 = observer.observe(observed_at=ts2, windows=[win])
    assert backend.call_count == 2
    assert observer.cache_size == 1
    # Fresh timestamp is preserved, observation fields are truthfully reused
    assert obs2.observed_at == ts2
    assert obs2.symbol == obs1.symbol
    assert obs2.status == "OBSERVED"
    timings2 = observer.last_stage_timings
    assert timings2.get("fast_path_reused") == 1.0


def test_changed_frame_invalidates_cache_key():
    """A changed image pixel array results in a different frame hash and cache miss."""
    backend = SyntheticBackend(color=10)
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True)
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)
    ts1 = pd.Timestamp("2026-10-10 10:00:00+05:30")
    ts2 = pd.Timestamp("2026-10-10 10:00:01+05:30")

    obs1 = observer.observe(observed_at=ts1, windows=[win])
    assert observer.cache_size == 1

    # Mutate image pixels
    backend.image = np.full((600, 800, 3), fill_value=50, dtype=np.uint8)
    obs2 = observer.observe(observed_at=ts2, windows=[win])
    assert observer.cache_size == 2
    timings = observer.last_stage_timings
    assert "ocr" in timings
    assert "fast_path_reused" not in timings


def test_changed_window_geometry_invalidates_fast_path():
    """Changing window geometry (e.g. resize) invalidates fast path even if frame matches."""
    backend = SyntheticBackend(color=10)
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True)
    win1 = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)
    win2 = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=1024, height=768)
    ts1 = pd.Timestamp("2026-10-10 10:00:00+05:30")
    ts2 = pd.Timestamp("2026-10-10 10:00:01+05:30")

    obs1 = observer.observe(observed_at=ts1, windows=[win1])
    assert observer.cache_size == 1

    obs2 = observer.observe(observed_at=ts2, windows=[win2])
    assert observer.cache_size == 2
    timings = observer.last_stage_timings
    assert "fast_path_reused" not in timings


def test_changed_ocr_config_invalidates_fast_path():
    """Changing OCR parameters invalidates cached results for the same frame."""
    backend = SyntheticBackend(color=10)
    cfg1 = OCRConfig(scale=2.0)
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True, ocr_config=cfg1)
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)
    ts1 = pd.Timestamp("2026-10-10 10:00:00+05:30")
    ts2 = pd.Timestamp("2026-10-10 10:00:01+05:30")

    observer.observe(observed_at=ts1, windows=[win])
    assert observer.cache_size == 1

    # Update ocr_config on observer
    observer.ocr_config = OCRConfig(scale=3.0)
    observer.observe(observed_at=ts2, windows=[win])
    assert observer.cache_size == 2
    timings = observer.last_stage_timings
    assert "fast_path_reused" not in timings


def test_cache_is_strictly_bounded_lru():
    """LRU observation cache strictly respects max_cache_entries boundary."""
    backend = SyntheticBackend(color=0)
    max_entries = 3
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True, max_cache_entries=max_entries)
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)

    for i in range(10):
        backend.image = np.full((600, 800, 3), fill_value=i, dtype=np.uint8)
        ts = pd.Timestamp("2026-10-10 10:00:00+05:30") + pd.Timedelta(seconds=i)
        observer.observe(observed_at=ts, windows=[win])
        assert observer.cache_size <= max_entries

    assert observer.cache_size == max_entries


def test_failed_capture_does_not_poison_cache_and_clears_safely():
    """A capture exception fails closed, does not poison cache, and recovers on next call."""
    backend = SyntheticBackend(color=10)
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True)
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)
    ts1 = pd.Timestamp("2026-10-10 10:00:00+05:30")
    ts2 = pd.Timestamp("2026-10-10 10:00:01+05:30")
    ts3 = pd.Timestamp("2026-10-10 10:00:02+05:30")

    obs1 = observer.observe(observed_at=ts1, windows=[win])
    assert obs1.status == "OBSERVED"
    assert observer.cache_size == 1

    # Inject failure
    with patch.object(backend, "capture", side_effect=RuntimeError("X11 device disconnect")):
        obs2 = observer.observe(observed_at=ts2, windows=[win])
        assert obs2.status == "CAPTURE_FAILED"
        assert obs2.image is None
        assert "Screen capture failed" in obs2.error
        # Cache size remained 1, failure did not store a bogus entry
        assert observer.cache_size == 1

    # Recovery
    obs3 = observer.observe(observed_at=ts3, windows=[win])
    assert obs3.status == "OBSERVED"
    assert observer.cache_size == 1


def test_runtime_monotonic_timestamp_ordering():
    """An older observation completion cannot overwrite a newer observation in runtime state."""
    runtime = ScreenObserverRuntime()
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)

    t_newer = pd.Timestamp("2026-10-10 10:05:00+05:30")
    t_older = pd.Timestamp("2026-10-10 10:00:00+05:30")

    obs_newer = ScreenObservation(observed_at=t_newer, status="OBSERVED", symbol="TCS")
    obs_older = ScreenObservation(observed_at=t_older, status="OBSERVED", symbol="INFY")

    # Mock observer to return newer first, then older
    runtime.observer.observe = MagicMock(side_effect=[obs_newer, obs_older])
    runtime.window_provider = MagicMock(return_value=[win])

    res1 = runtime.observe_once()
    assert res1.symbol == "TCS"
    assert runtime.latest_observation.symbol == "TCS"
    assert runtime.latest_observation.observed_at == t_newer

    # Second observe returns older completion (e.g. out of order completion)
    res2 = runtime.observe_once()
    assert res2.symbol == "INFY"
    # Runtime latest_observation rejects overwrite from older timestamp
    assert runtime.latest_observation.symbol == "TCS"
    assert runtime.latest_observation.observed_at == t_newer


def test_parser_numeric_cleaner_lru_cache():
    """Verify clean_ocr_numeric_text LRU cache accelerates repeated parsing."""
    clean_ocr_numeric_text.cache_clear()
    s = "₹ 2,500.5O"

    t0 = time.monotonic()
    for _ in range(500):
        res = clean_ocr_numeric_text(s)
    dur = time.monotonic() - t0

    assert res == "₹ 2500.50"
    info = clean_ocr_numeric_text.cache_info()
    assert info.hits >= 499
    assert info.misses == 1


def test_concurrent_observations_are_thread_safe():
    """Multiple concurrent observe calls do not corrupt observer cache or state."""
    backend = SyntheticBackend(color=10)
    observer = ScreenObserver(capture_backend=backend, enable_frame_cache=True, max_cache_entries=10)
    win = WindowObservation(title="TradingView — Chart", application="TradingView", left=0, top=0, width=800, height=600)

    errors = []

    def worker(worker_id: int):
        try:
            for i in range(10):
                ts = pd.Timestamp("2026-10-10 10:00:00+05:30") + pd.Timedelta(seconds=i)
                obs = observer.observe(observed_at=ts, windows=[win])
                assert obs.status == "OBSERVED"
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(errors) == 0
    assert observer.cache_size == 1

