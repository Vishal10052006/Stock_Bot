"""Non-blocking background telemetry service for Module F01.

Collects system metrics periodically on a daemon background thread, caches
the latest completed sample for instantaneous O(1) reads, prevents overlapping
cycles, detects stale data, and provides clean shutdown semantics.
"""

from __future__ import annotations

from datetime import datetime, timezone
import threading
import time
from typing import Any, Callable

from .collector import SystemTelemetryCollector
from .models import (
    CPUStats,
    DiskStats,
    GPUStats,
    MemoryStats,
    MetricStatus,
    ProcessStats,
    SystemTelemetrySnapshot,
    TelemetryConfig,
)


class TelemetryService:
    """Non-blocking background hardware telemetry service."""

    def __init__(
        self,
        config: TelemetryConfig | None = None,
        *,
        collector: SystemTelemetryCollector | None = None,
        autostart: bool = False,
    ) -> None:
        self.config = config or TelemetryConfig()
        self.collector = collector or SystemTelemetryCollector()

        self._lock = threading.RLock()
        self._sample_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._cached_snapshot: SystemTelemetrySnapshot | None = None
        self._last_sample_mono: float | None = None
        self._previous_disk_io: tuple[float, int, int] | None = None
        self._consecutive_errors: int = 0

        if autostart:
            self.start()

    @property
    def is_running(self) -> bool:
        """Whether the background sampling thread is active."""
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        """Start the background sampling thread."""
        with self._lock:
            if self.is_running:
                return

            self._stop_event.clear()
            # Perform initial sample so cache is populated immediately
            self._do_sample()

            self._thread = threading.Thread(
                target=self._sampler_worker,
                name="JarvisTelemetrySampler",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout_sec: float = 2.0) -> None:
        """Signal worker to stop and wait for clean thread termination."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout_sec)
        self._thread = None

    def sample_once(self) -> SystemTelemetrySnapshot:
        """Trigger an explicit single collection cycle and return the result."""
        return self._do_sample()

    def get_snapshot(self) -> SystemTelemetrySnapshot:
        """Return the latest cached telemetry snapshot in O(1) time without blocking.

        Checks sample age against max_stale_sec and updates freshness state to
        'STALE' if the background thread has delayed or halted.
        """
        with self._lock:
            snap = self._cached_snapshot
            last_mono = self._last_sample_mono

        if snap is None or last_mono is None:
            # Fallback if accessed before any sample completed
            snap = self._do_sample()
            last_mono = time.monotonic()

        now_mono = time.monotonic()
        age_sec = max(0.0, round(now_mono - last_mono, 2))

        # Check for stale condition
        if age_sec > self.config.max_stale_sec:
            freshness = "STALE"
            warnings = list(snap.warnings)
            if "Telemetry sample is stale" not in warnings:
                warnings.append(f"Telemetry sample is stale ({age_sec:.1f}s > {self.config.max_stale_sec:.1f}s)")
            return SystemTelemetrySnapshot(
                sampled_at=snap.sampled_at,
                age_seconds=age_sec,
                freshness_state=freshness,
                collection_duration_ms=snap.collection_duration_ms,
                cpu=snap.cpu,
                memory=snap.memory,
                gpu=snap.gpu,
                disk=snap.disk,
                process=snap.process,
                metric_status=snap.metric_status,
                warnings=tuple(warnings),
                source=snap.source,
                authority=snap.authority,
                live_broker_locked=snap.live_broker_locked,
            )

        # Return live snapshot with refreshed age
        if abs(snap.age_seconds - age_sec) > 0.05:
            return SystemTelemetrySnapshot(
                sampled_at=snap.sampled_at,
                age_seconds=age_sec,
                freshness_state=snap.freshness_state,
                collection_duration_ms=snap.collection_duration_ms,
                cpu=snap.cpu,
                memory=snap.memory,
                gpu=snap.gpu,
                disk=snap.disk,
                process=snap.process,
                metric_status=snap.metric_status,
                warnings=snap.warnings,
                source=snap.source,
                authority=snap.authority,
                live_broker_locked=snap.live_broker_locked,
            )

        return snap

    def _do_sample(self) -> SystemTelemetrySnapshot:
        """Perform one collection cycle protected against concurrent execution."""
        # Non-blocking lock to prevent overlapping sampling cycles
        if not self._sample_lock.acquire(blocking=False):
            # Another sample is already in flight, return latest cached
            with self._lock:
                if self._cached_snapshot is not None:
                    return self._cached_snapshot
            # If no cached exists yet, wait briefly
            if not self._sample_lock.acquire(blocking=True, timeout=1.0):
                with self._lock:
                    if self._cached_snapshot is not None:
                        return self._cached_snapshot

        try:
            snapshot, new_io = self.collector.collect_all(
                config=self.config,
                previous_disk_io=self._previous_disk_io,
            )
            with self._lock:
                self._cached_snapshot = snapshot
                self._last_sample_mono = time.monotonic()
                self._previous_disk_io = new_io
                self._consecutive_errors = 0
            return snapshot
        except Exception as exc:
            with self._lock:
                self._consecutive_errors += 1
                now_dt = datetime.now(timezone.utc)
                fallback = SystemTelemetrySnapshot(
                    sampled_at=now_dt.isoformat(),
                    age_seconds=0.0,
                    freshness_state="ERROR",
                    collection_duration_ms=0.0,
                    cpu=CPUStats(None, None, None, status=MetricStatus.ERROR, error=str(exc)),
                    memory=MemoryStats(None, None, None, None, status=MetricStatus.ERROR, error=str(exc)),
                    gpu=GPUStats(is_available=False, status=MetricStatus.ERROR, error=str(exc)),
                    disk=DiskStats(self.config.disk_path, None, None, None, None, status=MetricStatus.ERROR, error=str(exc)),
                    process=ProcessStats(0, "error", status_metric=MetricStatus.ERROR, error=str(exc)),
                    warnings=(f"Sampler error: {exc}",),
                )
                self._cached_snapshot = fallback
                self._last_sample_mono = time.monotonic()
            return fallback
        finally:
            try:
                self._sample_lock.release()
            except RuntimeError:
                pass

    def _sampler_worker(self) -> None:
        """Background loop executing collections at configured interval."""
        while not self._stop_event.is_set():
            # Wait for next interval or stop signal
            if self._stop_event.wait(timeout=self.config.sample_interval_sec):
                break
            try:
                self._do_sample()
            except Exception:
                pass

    def __enter__(self) -> TelemetryService:
        self.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()
