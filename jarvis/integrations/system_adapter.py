"""Ubuntu System Adapter for Module F01.

Provides approved application launching, safe process status inspection,
and unified system hardware telemetry.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Callable, Mapping, Sequence

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry
from jarvis.system.service import TelemetryService


# Pre-approved application allowlist
APPROVED_APPLICATIONS: frozenset[str] = frozenset({
    "code",
    "vscode",
    "firefox",
    "google-chrome",
    "chromium",
    "gnome-terminal",
    "gnome-calculator",
    "htop",
    "top",
    "nautilus",
    "gedit",
    "stock_bot",
})

# Forbidden characters in arguments that could permit shell escapes or subshells
_FORBIDDEN_ARG_PATTERNS = re.compile(r"[;&|`$<>\n\r\x00]")


class SystemAdapterError(RuntimeError):
    """Raised when an operation against the system adapter fails."""


class UnapprovedApplicationError(SystemAdapterError):
    """Raised when attempting to launch an application outside the approved allowlist."""


class CommandInjectionError(SystemAdapterError):
    """Raised when application arguments contain forbidden shell metacharacters."""


@dataclass(frozen=True, slots=True)
class AppLaunchRequest:
    """Request to launch a pre-approved desktop application."""

    app_name: str
    args: tuple[str, ...] = ()
    working_directory: str | None = None

    def __post_init__(self) -> None:
        normalized = self.app_name.strip().lower()
        if not normalized:
            raise ValueError("app_name must not be empty")
        if normalized not in APPROVED_APPLICATIONS:
            raise UnapprovedApplicationError(
                f"Application '{self.app_name}' is not in the approved allowlist: "
                f"{sorted(APPROVED_APPLICATIONS)}"
            )
        for arg in self.args:
            if _FORBIDDEN_ARG_PATTERNS.search(arg):
                raise CommandInjectionError(
                    f"Argument contains forbidden metacharacter: {arg!r}"
                )


@dataclass(frozen=True, slots=True)
class AppLaunchResult:
    """Outcome of an application launch attempt."""

    app_name: str
    launched: bool
    pid: int | None = None
    error: str | None = None
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "app_name": self.app_name,
            "launched": self.launched,
            "pid": self.pid,
            "error": self.error,
            "timestamp": self.timestamp.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class ProcessInfo:
    """Summary of a running host process."""

    pid: int
    name: str
    status: str
    cpu_percent: float
    memory_percent: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "pid": self.pid,
            "name": self.name,
            "status": self.status,
            "cpu_percent": self.cpu_percent,
            "memory_percent": self.memory_percent,
        }


class SystemAdapter:
    """Ubuntu system operations adapter with strict allowlisting and safe process introspection."""

    def __init__(
        self,
        *,
        telemetry_service: TelemetryService | None = None,
        launch_runner: Callable[[list[str], str | None], int] | None = None,
        psutil_module: Any | None = None,
    ) -> None:
        self._telemetry_service = telemetry_service or TelemetryService()
        self._launch_runner = launch_runner or self._default_launch_runner
        if psutil_module is not None:
            self._psutil = psutil_module
        else:
            try:
                import psutil
                self._psutil = psutil
            except ImportError:
                self._psutil = None

    @staticmethod
    def _default_launch_runner(cmd: list[str], cwd: str | None = None) -> int:
        proc = subprocess.Popen(
            cmd,
            cwd=cwd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
            start_new_session=True,
        )
        return proc.pid

    def get_approved_applications(self) -> list[str]:
        """Return the sorted list of pre-approved applications."""
        return sorted(APPROVED_APPLICATIONS)

    def launch_app(self, request: AppLaunchRequest) -> AppLaunchResult:
        """Launch an approved application with validated arguments."""
        app_name = request.app_name.strip().lower()
        cmd = [app_name, *request.args]

        try:
            pid = self._launch_runner(cmd, request.working_directory)
            return AppLaunchResult(app_name=app_name, launched=True, pid=pid)
        except Exception as exc:
            return AppLaunchResult(
                app_name=app_name,
                launched=False,
                pid=None,
                error=f"Failed to launch '{app_name}': {exc}",
            )

    def query_process_status(
        self,
        *,
        name_filter: str | None = None,
        max_results: int = 50,
    ) -> list[ProcessInfo]:
        """Safely inspect running processes without permitting process termination."""
        if self._psutil is None:
            return []

        results: list[ProcessInfo] = []
        filter_lower = name_filter.strip().lower() if name_filter else None

        for proc in self._psutil.process_iter(["pid", "name", "status", "cpu_percent", "memory_percent"]):
            try:
                info = proc.info
                p_name = info.get("name") or ""
                if filter_lower and filter_lower not in p_name.lower():
                    continue

                results.append(
                    ProcessInfo(
                        pid=int(info.get("pid") or 0),
                        name=str(p_name),
                        status=str(info.get("status") or "unknown"),
                        cpu_percent=float(info.get("cpu_percent") or 0.0),
                        memory_percent=float(info.get("memory_percent") or 0.0),
                    )
                )
                if len(results) >= max_results:
                    break
            except (self._psutil.NoSuchProcess, self._psutil.AccessDenied):
                continue

        return results

    def get_system_telemetry(self) -> dict[str, Any]:
        """Retrieve real-time hardware telemetry by delegating to TelemetryService."""
        return self._telemetry_service.get_snapshot().as_dict()

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module F01 tools with the Jarvis ToolRegistry."""

        def launch_app_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            app_name = str(params.get("app_name", "")).strip()
            args_list = list(params.get("args") or ())
            req = AppLaunchRequest(app_name=app_name, args=tuple(str(a) for a in args_list))
            res = self.launch_app(req)
            return res.as_dict()

        def process_status_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            name_filter = params.get("name_filter")
            max_res = int(params.get("max_results", 20))
            procs = self.query_process_status(
                name_filter=str(name_filter) if name_filter else None,
                max_results=max_res,
            )
            return {
                "count": len(procs),
                "processes": [p.as_dict() for p in procs],
                "queried_at": datetime.now(timezone.utc).isoformat(),
            }

        registry.register(
            ToolDefinition(
                tool_id="system_app_launch",
                name="system_app_launch",
                description="Launch a pre-approved Ubuntu application safely (e.g. code, firefox, gnome-terminal).",
                tier=PermissionTier.DESKTOP_SYSTEM,
                parameters=(
                    ToolParameter("app_name", str, "Name of the approved application to launch", required=True),
                    ToolParameter("args", list, "List of command line arguments", required=False, default=[]),
                ),
                handler=launch_app_handler,
                is_idempotent=False,
            )
        )

        registry.register(
            ToolDefinition(
                tool_id="system_process_status_query",
                name="system_process_status_query",
                description="Inspect running host processes filtered by name (read-only).",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("name_filter", str, "Optional process name filter substring", required=False, default=""),
                    ToolParameter("max_results", int, "Maximum number of process records to return", required=False, default=20),
                ),
                handler=process_status_handler,
                is_idempotent=True,
            )
        )

