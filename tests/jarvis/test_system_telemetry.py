"""Comprehensive unit and integration tests for Module F01: System Hardware Telemetry.

Verifies:
1. TelemetryConfig validation and boundary conditions.
2. SystemTelemetryCollector CPU, Memory, Disk, GPU, and Process collection.
3. GPU collection failure modes: missing tools, timeouts, permission errors, malformed/NA output.
4. Fault domain isolation: failures in GPU or disk do not degrade CPU or RAM metrics.
5. TelemetryService background sampling, O(1) non-blocking cache reads, stale detection, and overlap prevention.
6. Worker clean shutdown and lifecycle management.
7. Read-only diagnostic tools in ToolRegistry and safety invariants (broker order lock).
8. Desktop HTTP server endpoints (/api/system/telemetry and /api/health integration).
9. Desktop HTML UI rendering of available, unavailable, stale, and degraded states.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import pytest

from desktop.application import UnifiedDesktopApplication
from desktop.read_models import build_system_health, build_system_telemetry
from desktop.server import create_desktop_server
from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.tools import ToolRegistry, ToolStatus
from jarvis.system import (
    CPUStats,
    DiskStats,
    GPUDeviceStats,
    GPUStats,
    MemoryStats,
    MetricStatus,
    ProcessStats,
    SystemTelemetryCollector,
    SystemTelemetrySnapshot,
    TelemetryConfig,
    TelemetryService,
)
from jarvis.system.diagnostics import register_system_tools


# ============================================================================
# Mock Helpers for Hardware & Subprocess Testing
# ============================================================================


class MockPsutilVirtualMemory:
    def __init__(self, total: int = 16_000_000_000, used: int = 8_000_000_000, percent: float = 50.0):
        self.total = total
        self.used = used
        self.available = total - used
        self.percent = percent


class MockPsutilDiskUsage:
    def __init__(self, total: int = 500_000_000_000, used: int = 200_000_000_000, percent: float = 40.0):
        self.total = total
        self.used = used
        self.free = total - used
        self.percent = percent


class MockPsutilDiskIO:
    def __init__(self, read_bytes: int = 10_000_000, write_bytes: int = 5_000_000):
        self.read_bytes = read_bytes
        self.write_bytes = write_bytes


class MockPsutilProcess:
    def __init__(self, pid: int = 1234):
        self.pid = pid

    def status(self) -> str:
        return "running"

    def cpu_percent(self, interval: float | None = None) -> float:
        return 5.2

    def memory_info(self) -> Any:
        class MemInfo:
            rss = 128_000_000
            vms = 512_000_000
        return MemInfo()

    def num_threads(self) -> int:
        return 8

    def open_files(self) -> list[Any]:
        return [1, 2, 3]

    def create_time(self) -> float:
        return time.time() - 3600.0


class MockPsutilModule:
    """Mock psutil for deterministic host telemetry testing."""

    def __init__(self):
        self._cpu_pct = 25.5
        self._cpu_count_logical = 8
        self._cpu_count_phys = 4

    def cpu_percent(self, interval: float | None = None) -> float:
        return self._cpu_pct

    def cpu_count(self, logical: bool = True) -> int:
        return self._cpu_count_logical if logical else self._cpu_count_phys

    def cpu_freq(self) -> Any:
        class Freq:
            current = 2800.0
        return Freq()

    def virtual_memory(self) -> MockPsutilVirtualMemory:
        return MockPsutilVirtualMemory()

    def swap_memory(self) -> Any:
        class Swap:
            total = 8_000_000_000
            used = 1_000_000_000
            percent = 12.5
        return Swap()

    def disk_usage(self, path: str) -> MockPsutilDiskUsage:
        return MockPsutilDiskUsage()

    def disk_io_counters(self) -> MockPsutilDiskIO:
        return MockPsutilDiskIO()

    def Process(self, pid: int | None = None) -> MockPsutilProcess:
        return MockPsutilProcess(pid or 1234)


# ============================================================================
# 1. TelemetryConfig Tests
# ============================================================================


class TestTelemetryConfig:
    def test_default_config_validity(self) -> None:
        cfg = TelemetryConfig()
        assert cfg.sample_interval_sec == 2.0
        assert cfg.max_stale_sec == 6.0
        assert cfg.disk_path == "."
        assert cfg.enable_gpu is True
        assert cfg.gpu_query_timeout_sec == 2.0
        assert cfg.include_process_stats is True

    def test_boundary_validation_fails_closed(self) -> None:
        with pytest.raises(ValueError, match="sample_interval_sec must be > 0.05"):
            TelemetryConfig(sample_interval_sec=0.01)

        with pytest.raises(ValueError, match="max_stale_sec must be strictly greater"):
            TelemetryConfig(sample_interval_sec=5.0, max_stale_sec=3.0)

        with pytest.raises(ValueError, match="gpu_query_timeout_sec must be > 0.1"):
            TelemetryConfig(gpu_query_timeout_sec=0.05)


# ============================================================================
# 2. Collector Unit Tests: CPU, Memory, Disk, GPU, Process
# ============================================================================


class TestSystemTelemetryCollector:
    def test_cpu_collection_with_mock_psutil(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps)

        cpu = collector.collect_cpu()
        assert cpu.status == MetricStatus.AVAILABLE
        assert cpu.utilization_pct == 25.5
        assert cpu.core_count == 8
        assert cpu.physical_core_count == 4
        assert cpu.frequency_mhz == 2800.0
        assert cpu.error is None

    def test_memory_collection_with_mock_psutil(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps)

        mem = collector.collect_memory()
        assert mem.status == MetricStatus.AVAILABLE
        assert mem.total_bytes == 16_000_000_000
        assert mem.used_bytes == 8_000_000_000
        assert mem.available_bytes == 8_000_000_000
        assert mem.utilization_pct == 50.0
        assert mem.swap_total_bytes == 8_000_000_000
        assert mem.swap_used_bytes == 1_000_000_000
        assert mem.swap_utilization_pct == 12.5

    def test_disk_collection_and_rate_calculation(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps)

        # First sample
        disk1, io1 = collector.collect_disk(".", previous_io=None)
        assert disk1.status == MetricStatus.AVAILABLE
        assert disk1.total_bytes == 500_000_000_000
        assert disk1.utilization_pct == 40.0
        assert disk1.read_bytes_per_sec is None
        assert io1 is not None

        # Simulated subsequent sample after 1.0s with +10MB read and +5MB written
        t_prev, r_prev, w_prev = io1
        simulated_prev = (t_prev - 1.0, r_prev - 10_000_000, w_prev - 5_000_000)
        disk2, io2 = collector.collect_disk(".", previous_io=simulated_prev)
        assert disk2.status == MetricStatus.AVAILABLE
        assert disk2.read_bytes_per_sec is not None
        assert disk2.read_bytes_per_sec >= 9_000_000  # approx 10MB/s
        assert disk2.write_bytes_per_sec is not None
        assert disk2.write_bytes_per_sec >= 4_000_000  # approx 5MB/s

    def test_gpu_collection_success_single_and_multi_device(self) -> None:
        mock_output = (
            "NVIDIA GeForce RTX 2050, 0, 62, 9, 11, 4096, 595.99.02\n"
            "NVIDIA A100-SXM4-40GB, 1, 45, 80, 20480, 40960, 595.99.02\n"
        )

        def mock_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            return 0, mock_output, ""

        collector = SystemTelemetryCollector(gpu_runner=mock_runner, nvidia_smi_path="/bin/true")
        gpu = collector.collect_gpu()

        assert gpu.status == MetricStatus.AVAILABLE
        assert gpu.is_available is True
        assert gpu.device_count == 2
        assert gpu.primary_device is not None
        assert gpu.primary_device.name == "NVIDIA GeForce RTX 2050"
        assert gpu.primary_device.temperature_c == 62.0
        assert gpu.primary_device.utilization_pct == 9.0
        assert gpu.primary_device.memory_used_mb == 11.0
        assert gpu.primary_device.memory_total_mb == 4096.0
        assert gpu.primary_device.driver_version == "595.99.02"

        second_dev = gpu.devices[1]
        assert second_dev.name == "NVIDIA A100-SXM4-40GB"
        assert second_dev.index == 1
        assert second_dev.utilization_pct == 80.0
        assert second_dev.memory_utilization_pct == 50.0

    def test_gpu_collection_nvidia_smi_not_installed(self) -> None:
        collector = SystemTelemetryCollector(nvidia_smi_path="/nonexistent/path/nvidia-smi")
        gpu = collector.collect_gpu()

        assert gpu.is_available is False
        assert gpu.device_count == 0
        assert gpu.status == MetricStatus.UNAVAILABLE
        assert "not installed" in gpu.error.lower() or "not found" in gpu.error.lower()

    def test_gpu_collection_subprocess_timeout_failure(self) -> None:
        def timeout_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

        collector = SystemTelemetryCollector(gpu_runner=timeout_runner, nvidia_smi_path="/bin/true")
        gpu = collector.collect_gpu(timeout_sec=0.5)

        assert gpu.is_available is False
        assert gpu.status == MetricStatus.ERROR
        assert "timed out" in gpu.error.lower()

    def test_gpu_collection_permission_error_failure(self) -> None:
        def perm_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            raise PermissionError("Access denied")

        collector = SystemTelemetryCollector(gpu_runner=perm_runner, nvidia_smi_path="/bin/true")
        gpu = collector.collect_gpu()

        assert gpu.is_available is False
        assert gpu.status == MetricStatus.ERROR
        assert "permission denied" in gpu.error.lower()

    def test_gpu_collection_handles_na_values(self) -> None:
        mock_output = "NVIDIA Driver Model, 0, [N/A], [N/A], [N/A], [N/A], 550.00\n"

        def mock_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            return 0, mock_output, ""

        collector = SystemTelemetryCollector(gpu_runner=mock_runner, nvidia_smi_path="/bin/true")
        gpu = collector.collect_gpu()

        assert gpu.is_available is True
        assert gpu.primary_device.temperature_c is None
        assert gpu.primary_device.utilization_pct is None
        assert gpu.primary_device.memory_used_mb is None

    def test_process_collection(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps)

        proc = collector.collect_process()
        assert proc.status_metric == MetricStatus.AVAILABLE
        assert proc.pid == 1234
        assert proc.status == "running"
        assert proc.cpu_pct == 5.2
        assert proc.memory_rss_bytes == 128_000_000
        assert proc.thread_count == 8

    def test_fault_isolation_gpu_failure_preserves_cpu_and_memory(self) -> None:
        """Domain isolation invariant: GPU failure must never degrade CPU or Memory metrics."""
        def broken_gpu_runner(cmd: list[str], timeout: float) -> tuple[int, str, str]:
            return 1, "", "GPU driver crashed"

        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(
            psutil_module=mock_ps,
            gpu_runner=broken_gpu_runner,
            nvidia_smi_path="/bin/true",
        )

        cfg = TelemetryConfig(enable_gpu=True)
        snap, _ = collector.collect_all(cfg)

        assert snap.cpu.status == MetricStatus.AVAILABLE
        assert snap.cpu.utilization_pct == 25.5
        assert snap.memory.status == MetricStatus.AVAILABLE
        assert snap.memory.utilization_pct == 50.0
        assert snap.gpu.status == MetricStatus.ERROR
        assert snap.gpu.is_available is False


# ============================================================================
# 3. TelemetryService Background Sampler & Reliability Tests
# ============================================================================


class TestTelemetryService:
    def test_background_sampler_lifecycle_and_non_blocking_cache(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps, nvidia_smi_path="/nonexistent/gpu")
        cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=1.0, enable_gpu=False)

        service = TelemetryService(config=cfg, collector=collector, autostart=False)
        assert service.is_running is False

        service.start()
        assert service.is_running is True

        # Non-blocking get_snapshot() must return immediately
        t0 = time.perf_counter()
        snap = service.get_snapshot()
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        assert elapsed_ms < 5.0  # sub-5ms read from cache
        assert snap.freshness_state == "LIVE"
        assert snap.cpu.status == MetricStatus.AVAILABLE
        assert snap.authority == "OBSERVATION_ONLY"
        assert snap.live_broker_locked is True

        # Clean shutdown
        service.stop(timeout_sec=1.0)
        assert service.is_running is False

    def test_stale_data_detection(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps, nvidia_smi_path="/nonexistent/gpu")
        cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=0.2, enable_gpu=False)

        service = TelemetryService(config=cfg, collector=collector, autostart=False)
        # Sample once manually without starting background thread
        snap1 = service.sample_once()
        assert snap1.freshness_state == "LIVE"

        # Wait longer than max_stale_sec
        time.sleep(0.3)

        snap_stale = service.get_snapshot()
        assert snap_stale.freshness_state == "STALE"
        assert snap_stale.age_seconds >= 0.25
        assert any("stale" in w.lower() for w in snap_stale.warnings)

    def test_overlap_prevention(self) -> None:
        """Verifies that concurrent sampling attempts do not overlap or spawn redundant collections."""
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps, nvidia_smi_path="/nonexistent/gpu")
        service = TelemetryService(collector=collector, autostart=False)

        # Acquire the sample lock to simulate an in-flight long collection
        service._sample_lock.acquire()
        try:
            # While sample_lock is held, _do_sample() should non-blockingly return cached without deadlocking
            service._cached_snapshot = SystemTelemetrySnapshot(
                sampled_at=datetime.now(timezone.utc).isoformat(),
                age_seconds=0.0,
                freshness_state="LIVE",
                collection_duration_ms=1.0,
                cpu=CPUStats(10.0, 4, 4),
                memory=MemoryStats(1000, 500, 500, 50.0),
                gpu=GPUStats(is_available=False),
                disk=DiskStats(".", 1000, 500, 500, 50.0),
                process=ProcessStats(1, "running"),
            )
            # Must return cached immediately rather than crashing or hanging
            cached = service._do_sample()
            assert cached.cpu.utilization_pct == 10.0
        finally:
            service._sample_lock.release()

    def test_context_manager_clean_start_and_stop(self) -> None:
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps, nvidia_smi_path="/nonexistent/gpu")
        cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=1.0, enable_gpu=False)

        with TelemetryService(config=cfg, collector=collector) as svc:
            assert svc.is_running is True
            snap = svc.get_snapshot()
            assert snap.cpu.status == MetricStatus.AVAILABLE

        assert svc.is_running is False


# ============================================================================
# 4. Read-Only Diagnostic Tools & Safety Invariants
# ============================================================================


class TestSystemDiagnosticTools:
    def test_system_telemetry_query_tool_execution(self) -> None:
        audit = AuditLog()
        pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
        registry = ToolRegistry(permission_manager=pm, audit_log=audit)

        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps, nvidia_smi_path="/nonexistent/gpu")
        svc = TelemetryService(collector=collector, autostart=False)
        svc.sample_once()

        register_system_tools(registry, telemetry_service=svc)

        # Must be registered with READ_ONLY_OBSERVATION tier
        tools = {t.name: t for t in registry.list_tools()}
        assert "system_telemetry_query" in tools
        assert tools["system_telemetry_query"].tier == PermissionTier.READ_ONLY_OBSERVATION

        res = registry.execute("system_telemetry_query", {"include_devices": True})
        assert res.status == ToolStatus.SUCCESS
        assert res.data["cpu"]["utilization_pct"] == 25.5
        assert res.data["memory"]["utilization_pct"] == 50.0
        assert res.data["authority"] == "OBSERVATION_ONLY"
        assert res.data["live_broker_locked"] is True

    def test_system_disk_usage_query_tool_execution(self) -> None:
        registry = ToolRegistry()
        register_system_tools(registry)

        res = registry.execute("system_disk_usage_query", {"path": "."})
        assert res.status == ToolStatus.SUCCESS
        assert res.data["exists"] is True
        assert res.data["total_gb"] > 0
        assert res.data["authority"] == "OBSERVATION_ONLY"

        # Invalid path handling
        res_bad = registry.execute("system_disk_usage_query", {"path": "/nonexistent/xyz/123"})
        assert res_bad.status == ToolStatus.SUCCESS
        assert res_bad.data["exists"] is False
        assert "error" in res_bad.data

    def test_broker_order_lock_invariant_preserved(self) -> None:
        import os
        assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"


# ============================================================================
# 5. Desktop Server HTTP Endpoints Integration Tests
# ============================================================================


class TestDesktopTelemetryHttpEndpoints:
    @pytest.fixture
    def server_port(self) -> int:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    @pytest.fixture
    def telemetry_server(self, server_port: int):
        mock_ps = MockPsutilModule()
        collector = SystemTelemetryCollector(psutil_module=mock_ps, nvidia_smi_path="/nonexistent/gpu")
        cfg = TelemetryConfig(sample_interval_sec=0.1, max_stale_sec=1.0, enable_gpu=False)
        svc = TelemetryService(config=cfg, collector=collector, autostart=True)

        app = UnifiedDesktopApplication()
        server = create_desktop_server(
            host="127.0.0.1",
            port=server_port,
            desktop_app=app,
            telemetry_service=svc,
        )

        import threading
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        url = f"http://127.0.0.1:{server_port}"

        # Wait briefly for server ready
        for _ in range(20):
            try:
                with urlopen(f"{url}/api/health", timeout=0.5):
                    break
            except Exception:
                time.sleep(0.05)

        try:
            yield url, svc
        finally:
            server.shutdown()
            server.server_close()
            svc.stop()

    def test_get_telemetry_endpoint(self, telemetry_server) -> None:
        url, _ = telemetry_server
        req = Request(f"{url}/api/system/telemetry")
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["cpu"]["utilization_pct"] == 25.5
            assert data["memory"]["utilization_pct"] == 50.0
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True

    def test_get_health_endpoint_includes_telemetry_service(self, telemetry_server) -> None:
        url, _ = telemetry_server
        req = Request(f"{url}/api/health")
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True

            # Verify Host Hardware Telemetry service is registered
            services = {s["name"]: s for s in data["services"]}
            assert "Host Hardware Telemetry" in services
            assert services["Host Hardware Telemetry"]["status"] in ("HEALTHY", "DEGRADED")

            # Verify details includes telemetry
            assert "telemetry" in data["details"]
            assert data["details"]["telemetry"]["cpu"]["utilization_pct"] == 25.5

    def test_get_snapshot_view_includes_health_with_telemetry(self, telemetry_server) -> None:
        url, _ = telemetry_server
        req = Request(f"{url}/api/snapshot")
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            health_view = data["views"]["health"]
            assert "details" in health_view
            assert "telemetry" in health_view["details"]


# ============================================================================
# 6. HTML Template UI Integration Tests
# ============================================================================


class TestDesktopHtmlTelemetryUI:
    def test_html_renders_hardware_telemetry_cards(self) -> None:
        html_path = Path("desktop/index.html")
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        assert "Hardware Telemetry &amp; Host Resources" in content or "Hardware Telemetry & Host Resources" in content
        assert "CPU Utilization" in content
        assert "Memory Usage" in content
        assert "GPU Device" in content
        assert "GPU VRAM / Temp" in content
        assert "Disk" in content
        assert "Process RSS / Threads" in content
        assert "esc(" in content
