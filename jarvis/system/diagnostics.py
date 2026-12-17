"""Narrowly scoped, read-only system diagnostic tools for Module F01.

Enforces strict safety invariants:
- Zero arbitrary shell execution or mutating OS commands.
- Read-only observation of host telemetry and disk space.
- Fail-closed permission checking and path normalization.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
from typing import Any, Mapping

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry
from .service import TelemetryService


def create_system_telemetry_handler(telemetry_service: TelemetryService | None = None) -> Any:
    """Factory creating a read-only handler returning current hardware telemetry."""
    service = telemetry_service or TelemetryService()

    def handler(params: Mapping[str, Any]) -> dict[str, Any]:
        include_devices = bool(params.get("include_devices", True))
        snap = service.get_snapshot()
        res = snap.as_dict()
        if not include_devices:
            res["gpu"]["devices"] = []
        return res

    return handler


def system_disk_usage_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Read-only inspection of filesystem capacity and free space for a normalized path."""
    import shutil

    raw_path = str(params.get("path", ".")).strip()
    try:
        resolved = Path(raw_path).expanduser().resolve()
        if not resolved.exists():
            return {
                "path": str(resolved),
                "exists": False,
                "error": "Specified filesystem path does not exist",
                "authority": "OBSERVATION_ONLY",
            }

        usage = shutil.disk_usage(str(resolved))
        pct = round((usage.used / max(usage.total, 1)) * 100.0, 1)

        return {
            "path": str(resolved),
            "exists": True,
            "total_bytes": usage.total,
            "total_gb": round(usage.total / (1024**3), 2),
            "used_bytes": usage.used,
            "used_gb": round(usage.used / (1024**3), 2),
            "free_bytes": usage.free,
            "free_gb": round(usage.free / (1024**3), 2),
            "utilization_pct": pct,
            "authority": "OBSERVATION_ONLY",
            "queried_at": datetime.now(timezone.utc).isoformat(),
        }
    except Exception as exc:
        return {
            "path": raw_path,
            "exists": False,
            "error": f"Failed to inspect disk usage: {exc}",
            "authority": "OBSERVATION_ONLY",
        }


def register_system_tools(
    registry: ToolRegistry,
    telemetry_service: TelemetryService | None = None,
) -> None:
    """Register verified read-only system diagnostic tools with the ToolRegistry."""
    # 1. System telemetry inspection
    registry.register(
        ToolDefinition(
            tool_id="system_telemetry_query",
            name="system_telemetry_query",
            description="Query real-time host hardware telemetry (CPU, RAM, GPU, Disk, Process usage).",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter(
                    "include_devices",
                    bool,
                    "Whether to include detailed per-GPU device telemetry",
                    required=False,
                    default=True,
                ),
            ),
            handler=create_system_telemetry_handler(telemetry_service),
            is_idempotent=True,
        )
    )

    # 2. Filesystem capacity inspection
    registry.register(
        ToolDefinition(
            tool_id="system_disk_usage_query",
            name="system_disk_usage_query",
            description="Inspect disk capacity, used space, and free space for a local directory.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter(
                    "path",
                    str,
                    "Directory or mount path to inspect (defaults to current workspace)",
                    required=False,
                    default=".",
                ),
            ),
            handler=system_disk_usage_handler,
            is_idempotent=True,
        )
    )

