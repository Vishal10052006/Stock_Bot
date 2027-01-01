"""Telemetry collector implementation for Module F01.

Collects CPU, Memory, GPU, Disk, and Process metrics with isolated error boundaries,
pluggable GPU runners for testing, and explicit unavailable/error state tracking.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Callable, Mapping

from .models import (
    CPUStats,
    DiskStats,
    GPUDeviceStats,
    GPUStats,
    MemoryStats,
    MetricStatus,
    ProcessStats,
    SystemTelemetrySnapshot,
    TelemetryConfig,
)


def _default_gpu_runner(cmd: list[str], timeout_sec: float) -> tuple[int, str, str]:
    """Execute external GPU command with strict timeout."""
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    return proc.returncode, proc.stdout, proc.stderr


class SystemTelemetryCollector:
    """Collects host hardware and application telemetry with isolated domain boundaries."""

    def __init__(
        self,
        *,
        psutil_module: Any | None = None,
        gpu_runner: Callable[[list[str], float], tuple[int, str, str]] | None = None,
        nvidia_smi_path: str = "/usr/bin/nvidia-smi",
    ) -> None:
        if psutil_module is not None:
            self._psutil = psutil_module
        else:
            try:
                import psutil
                self._psutil = psutil
            except ImportError:
                self._psutil = None

        self._gpu_runner = gpu_runner or _default_gpu_runner
        self._nvidia_smi_path = nvidia_smi_path
        self._process = None

    def _get_process(self) -> Any:
        if self._process is None and self._psutil is not None:
            try:
                self._process = self._psutil.Process()
            except Exception:
                self._process = None
        return self._process

    def collect_cpu(self) -> CPUStats:
        """Collect host CPU utilization, cores, and load averages."""
        if self._psutil is None:
            return CPUStats(
                utilization_pct=None,
                core_count=None,
                physical_core_count=None,
                status=MetricStatus.UNAVAILABLE,
                error="psutil module not available",
            )

        try:
            # Non-blocking CPU percentage since previous call
            util_pct = float(self._psutil.cpu_percent(interval=None))
            logical_cores = self._psutil.cpu_count(logical=True)
            phys_cores = self._psutil.cpu_count(logical=False)

            load_avgs = None
            if hasattr(os, "getloadavg"):
                try:
                    lavg = os.getloadavg()
                    if len(lavg) == 3:
                        load_avgs = (float(lavg[0]), float(lavg[1]), float(lavg[2]))
                except (OSError, AttributeError):
                    pass

            freq_mhz = None
            if hasattr(self._psutil, "cpu_freq"):
                try:
                    cfreq = self._psutil.cpu_freq()
                    if cfreq and cfreq.current:
                        freq_mhz = float(cfreq.current)
                except Exception:
                    pass

            return CPUStats(
                utilization_pct=util_pct,
                core_count=logical_cores,
                physical_core_count=phys_cores,
                load_averages=load_avgs,
                frequency_mhz=freq_mhz,
                status=MetricStatus.AVAILABLE,
            )
        except Exception as exc:
            return CPUStats(
                utilization_pct=None,
                core_count=None,
                physical_core_count=None,
                status=MetricStatus.ERROR,
                error=f"CPU collection error: {exc}",
            )

    def collect_memory(self) -> MemoryStats:
        """Collect host RAM and swap capacity and utilization."""
        if self._psutil is None:
            return MemoryStats(
                total_bytes=None,
                used_bytes=None,
                available_bytes=None,
                utilization_pct=None,
                status=MetricStatus.UNAVAILABLE,
                error="psutil module not available",
            )

        try:
            vm = self._psutil.virtual_memory()
            swap_total = None
            swap_used = None
            swap_pct = None
            if hasattr(self._psutil, "swap_memory"):
                try:
                    sm = self._psutil.swap_memory()
                    swap_total = int(sm.total)
                    swap_used = int(sm.used)
                    swap_pct = float(sm.percent)
                except Exception:
                    pass

            return MemoryStats(
                total_bytes=int(vm.total),
                used_bytes=int(vm.used),
                available_bytes=int(vm.available),
                utilization_pct=float(vm.percent),
                swap_total_bytes=swap_total,
                swap_used_bytes=swap_used,
                swap_utilization_pct=swap_pct,
                status=MetricStatus.AVAILABLE,
            )
        except Exception as exc:
            return MemoryStats(
                total_bytes=None,
                used_bytes=None,
                available_bytes=None,
                utilization_pct=None,
                status=MetricStatus.ERROR,
                error=f"Memory collection error: {exc}",
            )

    def collect_disk(
        self,
        path: str = ".",
        previous_io: tuple[float, int, int] | None = None,
    ) -> tuple[DiskStats, tuple[float, int, int] | None]:
        """Collect disk capacity, utilization, and compute I/O throughput rates."""
        if self._psutil is None:
            return (
                DiskStats(
                    path=path,
                    total_bytes=None,
                    used_bytes=None,
                    free_bytes=None,
                    utilization_pct=None,
                    status=MetricStatus.UNAVAILABLE,
                    error="psutil module not available",
                ),
                None,
            )

        try:
            target_path = path if Path(path).exists() else "."
            du = self._psutil.disk_usage(target_path)

            now_mono = time.monotonic()
            read_rate: float | None = None
            write_rate: float | None = None
            tot_read: int | None = None
            tot_write: int | None = None
            new_io: tuple[float, int, int] | None = None

            if hasattr(self._psutil, "disk_io_counters"):
                try:
                    dio = self._psutil.disk_io_counters()
                    if dio is not None:
                        tot_read = int(dio.read_bytes)
                        tot_write = int(dio.write_bytes)
                        if previous_io is not None:
                            prev_time, prev_read, prev_write = previous_io
                            dt = now_mono - prev_time
                            if dt > 0.001:
                                read_rate = max(0.0, float(tot_read - prev_read) / dt)
                                write_rate = max(0.0, float(tot_write - prev_write) / dt)
                        new_io = (now_mono, tot_read, tot_write)
                except Exception:
                    pass

            return (
                DiskStats(
                    path=str(Path(target_path).resolve()),
                    total_bytes=int(du.total),
                    used_bytes=int(du.used),
                    free_bytes=int(du.free),
                    utilization_pct=float(du.percent),
                    read_bytes_per_sec=read_rate,
                    write_bytes_per_sec=write_rate,
                    total_read_bytes=tot_read,
                    total_write_bytes=tot_write,
                    status=MetricStatus.AVAILABLE,
                ),
                new_io or previous_io,
            )
        except Exception as exc:
            return (
                DiskStats(
                    path=path,
                    total_bytes=None,
                    used_bytes=None,
                    free_bytes=None,
                    utilization_pct=None,
                    status=MetricStatus.ERROR,
                    error=f"Disk collection error: {exc}",
                ),
                previous_io,
            )

    def collect_gpu(self, timeout_sec: float = 2.0) -> GPUStats:
        """Collect GPU utilization, memory, temperature, and driver version via nvidia-smi."""
        # Check if nvidia-smi binary exists or is reachable
        if self._nvidia_smi_path and self._nvidia_smi_path != "nvidia-smi":
            if not Path(self._nvidia_smi_path).exists():
                return GPUStats(
                    is_available=False,
                    device_count=0,
                    status=MetricStatus.UNAVAILABLE,
                    error=f"NVIDIA driver / nvidia-smi utility not found at {self._nvidia_smi_path}",
                )
            smi_bin = self._nvidia_smi_path
        else:
            smi_bin = self._which("nvidia-smi")
            if not smi_bin:
                return GPUStats(
                    is_available=False,
                    device_count=0,
                    status=MetricStatus.UNAVAILABLE,
                    error="NVIDIA driver / nvidia-smi utility not installed on host",
                )

        cmd = [
            smi_bin,
            "--query-gpu=name,index,temperature.gpu,utilization.gpu,memory.used,memory.total,driver_version",
            "--format=csv,noheader,nounits",
        ]

        try:
            rc, stdout, stderr = self._gpu_runner(cmd, timeout_sec)
            if rc != 0:
                err_msg = (stderr or stdout or f"Exit code {rc}").strip()
                return GPUStats(
                    is_available=False,
                    device_count=0,
                    status=MetricStatus.ERROR,
                    error=f"nvidia-smi query failed: {err_msg}",
                )

            devices: list[GPUDeviceStats] = []
            reader = csv.reader(io.StringIO(stdout.strip()))
            for row in reader:
                if not row or len(row) < 6:
                    continue
                # name, index, temperature, utilization, mem_used, mem_total, [driver]
                try:
                    name = row[0].strip()
                    idx = int(row[1].strip())
                    temp = float(row[2].strip()) if row[2].strip() != "[N/A]" else None
                    util = float(row[3].strip()) if row[3].strip() != "[N/A]" else None
                    used_mb = float(row[4].strip()) if row[4].strip() != "[N/A]" else None
                    tot_mb = float(row[5].strip()) if row[5].strip() != "[N/A]" else None
                    driver = row[6].strip() if len(row) > 6 and row[6].strip() != "[N/A]" else None

                    mem_util = None
                    if used_mb is not None and tot_mb is not None and tot_mb > 0:
                        mem_util = round((used_mb / tot_mb) * 100.0, 1)

                    devices.append(
                        GPUDeviceStats(
                            index=idx,
                            name=name,
                            utilization_pct=util,
                            memory_used_mb=used_mb,
                            memory_total_mb=tot_mb,
                            memory_utilization_pct=mem_util,
                            temperature_c=temp,
                            driver_version=driver,
                        )
                    )
                except (ValueError, IndexError):
                    continue

            if not devices:
                return GPUStats(
                    is_available=False,
                    device_count=0,
                    status=MetricStatus.UNAVAILABLE,
                    error="No NVIDIA GPU devices parsed from nvidia-smi output",
                )

            return GPUStats(
                is_available=True,
                device_count=len(devices),
                primary_device=devices[0],
                devices=tuple(devices),
                status=MetricStatus.AVAILABLE,
            )
        except subprocess.TimeoutExpired:
            return GPUStats(
                is_available=False,
                device_count=0,
                status=MetricStatus.ERROR,
                error=f"nvidia-smi timed out after {timeout_sec}s",
            )
        except PermissionError:
            return GPUStats(
                is_available=False,
                device_count=0,
                status=MetricStatus.ERROR,
                error="Permission denied executing nvidia-smi",
            )
        except Exception as exc:
            return GPUStats(
                is_available=False,
                device_count=0,
                status=MetricStatus.ERROR,
                error=f"GPU query error: {exc}",
            )

    def collect_process(self) -> ProcessStats:
        """Collect current application process runtime status and resource usage."""
        pid = os.getpid()
        if self._psutil is None:
            return ProcessStats(
                pid=pid,
                status="running",
                status_metric=MetricStatus.UNAVAILABLE,
                error="psutil module not available",
            )

        try:
            p = self._get_process()
            if p is None:
                p = self._psutil.Process(pid)

            status_str = "running"
            try:
                status_str = str(p.status())
            except Exception:
                pass

            cpu_pct = None
            try:
                cpu_pct = float(p.cpu_percent(interval=None))
            except Exception:
                pass

            rss = None
            vms = None
            try:
                mi = p.memory_info()
                rss = int(mi.rss)
                vms = int(mi.vms)
            except Exception:
                pass

            threads = None
            try:
                threads = int(p.num_threads())
            except Exception:
                pass

            open_files = None
            try:
                open_files = len(p.open_files())
            except Exception:
                pass

            uptime = None
            try:
                ct = p.create_time()
                uptime = max(0.0, time.time() - ct)
            except Exception:
                pass

            p_pid = getattr(p, "pid", pid)

            return ProcessStats(
                pid=p_pid,
                status=status_str,
                cpu_pct=cpu_pct,
                memory_rss_bytes=rss,
                memory_vms_bytes=vms,
                thread_count=threads,
                open_files_count=open_files,
                uptime_seconds=uptime,
                status_metric=MetricStatus.AVAILABLE,
            )
        except Exception as exc:
            return ProcessStats(
                pid=pid,
                status="unknown",
                status_metric=MetricStatus.ERROR,
                error=f"Process collection error: {exc}",
            )

    def collect_all(
        self,
        config: TelemetryConfig,
        previous_disk_io: tuple[float, int, int] | None = None,
    ) -> tuple[SystemTelemetrySnapshot, tuple[float, int, int] | None]:
        """Collect all domains with duration measurement and zero cross-domain failure propagation."""
        t0 = time.perf_counter()
        now_dt = datetime.now(timezone.utc)

        cpu = self.collect_cpu()
        mem = self.collect_memory()
        disk, new_io = self.collect_disk(path=config.disk_path, previous_io=previous_disk_io)

        if config.enable_gpu:
            gpu = self.collect_gpu(timeout_sec=config.gpu_query_timeout_sec)
        else:
            gpu = GPUStats(
                is_available=False,
                device_count=0,
                status=MetricStatus.UNAVAILABLE,
                error="GPU collection disabled by configuration",
            )

        if config.include_process_stats:
            process = self.collect_process()
        else:
            process = ProcessStats(
                pid=os.getpid(),
                status="running",
                status_metric=MetricStatus.UNAVAILABLE,
                error="Process stats disabled by configuration",
            )

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        warnings: list[str] = []
        metric_status = {
            "cpu": cpu.status.value,
            "memory": mem.status.value,
            "gpu": gpu.status.value,
            "disk": disk.status.value,
            "process": process.status_metric.value,
        }

        # Check for degradation or warnings
        if cpu.utilization_pct is not None and cpu.utilization_pct > 90.0:
            warnings.append(f"High CPU utilization: {cpu.utilization_pct:.1f}%")
        if mem.utilization_pct is not None and mem.utilization_pct > 90.0:
            warnings.append(f"High Memory utilization: {mem.utilization_pct:.1f}%")
        if disk.utilization_pct is not None and disk.utilization_pct > 90.0:
            warnings.append(f"High Disk utilization on {disk.path}: {disk.utilization_pct:.1f}%")
        if gpu.is_available and gpu.primary_device:
            if gpu.primary_device.temperature_c is not None and gpu.primary_device.temperature_c > 85.0:
                warnings.append(f"GPU temperature elevated: {gpu.primary_device.temperature_c:.0f}°C")

        # Determine overall freshness and health
        error_count = sum(1 for s in (cpu.status, mem.status, disk.status) if s == MetricStatus.ERROR)
        if error_count >= 2:
            freshness = "ERROR"
        elif error_count == 1:
            freshness = "DEGRADED"
        else:
            freshness = "LIVE"

        snapshot = SystemTelemetrySnapshot(
            sampled_at=now_dt.isoformat(),
            age_seconds=0.0,
            freshness_state=freshness,
            collection_duration_ms=duration_ms,
            cpu=cpu,
            memory=mem,
            gpu=gpu,
            disk=disk,
            process=process,
            metric_status=metric_status,
            warnings=tuple(warnings),
            source="local_linux",
            authority="OBSERVATION_ONLY",
            live_broker_locked=True,
        )

        return snapshot, new_io

    @staticmethod
    def _which(cmd: str) -> str | None:
        """Lightweight which helper."""
        import shutil
        return shutil.which(cmd)
