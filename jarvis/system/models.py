"""Typed data models and contracts for Module F01: System Hardware Telemetry.

Provides structured, immutable models for CPU, Memory, GPU, Disk, and Process
metrics with explicit status contracts, stale-data detection, and zero broker authority.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence


class MetricStatus(str, Enum):
    """Explicit collection status for individual telemetry domains."""
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    DEGRADED = "DEGRADED"
    ERROR = "ERROR"
    STALE = "STALE"


@dataclass(frozen=True, slots=True)
class TelemetryConfig:
    """Configuration for hardware telemetry collection and background sampler."""
    sample_interval_sec: float = 2.0
    max_stale_sec: float = 6.0
    disk_path: str = "."
    enable_gpu: bool = True
    gpu_query_timeout_sec: float = 2.0
    include_process_stats: bool = True

    def __post_init__(self) -> None:
        if self.sample_interval_sec <= 0.05:
            raise ValueError("sample_interval_sec must be > 0.05 seconds")
        if self.max_stale_sec <= self.sample_interval_sec:
            raise ValueError("max_stale_sec must be strictly greater than sample_interval_sec")
        if self.gpu_query_timeout_sec <= 0.1:
            raise ValueError("gpu_query_timeout_sec must be > 0.1 seconds")


@dataclass(frozen=True, slots=True)
class CPUStats:
    """CPU load, utilization, core count, and frequency."""
    utilization_pct: float | None
    core_count: int | None
    physical_core_count: int | None
    load_averages: tuple[float, float, float] | None = None
    frequency_mhz: float | None = None
    status: MetricStatus = MetricStatus.AVAILABLE
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "utilization_pct": self.utilization_pct,
            "core_count": self.core_count,
            "physical_core_count": self.physical_core_count,
            "load_averages": list(self.load_averages) if self.load_averages else None,
            "frequency_mhz": self.frequency_mhz,
            "status": self.status.value,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class MemoryStats:
    """Host RAM and swap capacity and utilization."""
    total_bytes: int | None
    used_bytes: int | None
    available_bytes: int | None
    utilization_pct: float | None
    swap_total_bytes: int | None = None
    swap_used_bytes: int | None = None
    swap_utilization_pct: float | None = None
    status: MetricStatus = MetricStatus.AVAILABLE
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "total_bytes": self.total_bytes,
            "used_bytes": self.used_bytes,
            "available_bytes": self.available_bytes,
            "utilization_pct": self.utilization_pct,
            "swap_total_bytes": self.swap_total_bytes,
            "swap_used_bytes": self.swap_used_bytes,
            "swap_utilization_pct": self.swap_utilization_pct,
            "status": self.status.value,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class GPUDeviceStats:
    """Individual GPU device hardware telemetry."""
    index: int
    name: str
    utilization_pct: float | None = None
    memory_used_mb: float | None = None
    memory_total_mb: float | None = None
    memory_utilization_pct: float | None = None
    temperature_c: float | None = None
    driver_version: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "name": self.name,
            "utilization_pct": self.utilization_pct,
            "memory_used_mb": self.memory_used_mb,
            "memory_total_mb": self.memory_total_mb,
            "memory_utilization_pct": self.memory_utilization_pct,
            "temperature_c": self.temperature_c,
            "driver_version": self.driver_version,
        }


@dataclass(frozen=True, slots=True)
class GPUStats:
    """Overall GPU subsystem telemetry and device inventory."""
    is_available: bool
    device_count: int = 0
    primary_device: GPUDeviceStats | None = None
    devices: tuple[GPUDeviceStats, ...] = ()
    status: MetricStatus = MetricStatus.AVAILABLE
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "is_available": self.is_available,
            "device_count": self.device_count,
            "primary_device": self.primary_device.as_dict() if self.primary_device else None,
            "devices": [d.as_dict() for d in self.devices],
            "status": self.status.value,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class DiskStats:
    """Filesystem capacity, utilization, and read/write I/O transfer rates."""
    path: str
    total_bytes: int | None
    used_bytes: int | None
    free_bytes: int | None
    utilization_pct: float | None
    read_bytes_per_sec: float | None = None
    write_bytes_per_sec: float | None = None
    total_read_bytes: int | None = None
    total_write_bytes: int | None = None
    status: MetricStatus = MetricStatus.AVAILABLE
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "total_bytes": self.total_bytes,
            "used_bytes": self.used_bytes,
            "free_bytes": self.free_bytes,
            "utilization_pct": self.utilization_pct,
            "read_bytes_per_sec": self.read_bytes_per_sec,
            "write_bytes_per_sec": self.write_bytes_per_sec,
            "total_read_bytes": self.total_read_bytes,
            "total_write_bytes": self.total_write_bytes,
            "status": self.status.value,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class ProcessStats:
    """Current application process runtime health and consumption."""
    pid: int
    status: str
    cpu_pct: float | None = None
    memory_rss_bytes: int | None = None
    memory_vms_bytes: int | None = None
    thread_count: int | None = None
    open_files_count: int | None = None
    uptime_seconds: float | None = None
    status_metric: MetricStatus = MetricStatus.AVAILABLE
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "status": self.status,
            "cpu_pct": self.cpu_pct,
            "memory_rss_bytes": self.memory_rss_bytes,
            "memory_vms_bytes": self.memory_vms_bytes,
            "thread_count": self.thread_count,
            "open_files_count": self.open_files_count,
            "uptime_seconds": self.uptime_seconds,
            "status_metric": self.status_metric.value,
            "error": self.error,
        }


@dataclass(frozen=True, slots=True)
class SystemTelemetrySnapshot:
    """Comprehensive snapshot of host hardware and runtime telemetry.

    Observational only: Never creates or authorizes trading orders.
    """
    sampled_at: str
    age_seconds: float
    freshness_state: str  # "LIVE", "STALE", "ERROR", "UNAVAILABLE"
    collection_duration_ms: float
    cpu: CPUStats
    memory: MemoryStats
    gpu: GPUStats
    disk: DiskStats
    process: ProcessStats
    metric_status: Mapping[str, str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    source: str = "local_linux"
    authority: str = "OBSERVATION_ONLY"
    live_broker_locked: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "sampled_at": self.sampled_at,
            "age_seconds": self.age_seconds,
            "freshness_state": self.freshness_state,
            "collection_duration_ms": self.collection_duration_ms,
            "cpu": self.cpu.as_dict(),
            "memory": self.memory.as_dict(),
            "gpu": self.gpu.as_dict(),
            "disk": self.disk.as_dict(),
            "process": self.process.as_dict(),
            "metric_status": dict(self.metric_status),
            "warnings": list(self.warnings),
            "source": self.source,
            "authority": self.authority,
            "live_broker_locked": self.live_broker_locked,
        }

