"""Typed, permission-checked tool registry and execution dispatcher for Jarvis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import time
from typing import Any, Callable, Mapping, Sequence

from .audit import AuditEventType, AuditLog
from .permissions import (
    PermissionDeniedError,
    PermissionManager,
    PermissionRequest,
    PermissionStatus,
    PermissionTier,
    SecurityViolationError,
    _FORBIDDEN_NAME_PATTERNS,
)


class ToolStatus(str, Enum):
    """Execution status of a tool invocation."""

    SUCCESS = "SUCCESS"
    ERROR = "ERROR"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    TIMEOUT = "TIMEOUT"


class ToolNotFoundError(KeyError):
    """Raised when an unregistered tool is requested."""


class ToolValidationError(ValueError):
    """Raised when tool arguments fail schema validation."""


@dataclass(frozen=True, slots=True)
class ToolParameter:
    """Specification of an accepted parameter for a tool."""

    name: str
    expected_type: type
    description: str
    required: bool = True
    default: Any = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Parameter name must not be empty")


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """Specification and execution handler for one registered capability."""

    tool_id: str
    name: str
    description: str
    tier: PermissionTier
    parameters: tuple[ToolParameter, ...]
    handler: Callable[[Mapping[str, Any]], Any]
    timeout_seconds: float = 30.0
    is_idempotent: bool = True

    def __post_init__(self) -> None:
        if not self.tool_id.strip():
            raise ValueError("tool_id must not be empty")
        if not self.name.strip():
            raise ValueError("name must not be empty")
        if not callable(self.handler):
            raise TypeError("handler must be callable")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        # Enforce non-negotiable safety invariant at registration time
        if self.tier == PermissionTier.FORBIDDEN or _FORBIDDEN_NAME_PATTERNS.search(self.name):
            raise SecurityViolationError(
                f"Cannot register tool '{self.name}': Direct broker trading or safety bypass is strictly forbidden."
            )


@dataclass(frozen=True, slots=True)
class ToolResult:
    """Standardized output container for tool executions."""

    tool_id: str
    status: ToolStatus
    data: Any = None
    error: str | None = None
    execution_time_ms: float = 0.0
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "status": self.status.value,
            "data": self.data,
            "error": self.error,
            "execution_time_ms": self.execution_time_ms,
            "timestamp": self.timestamp.isoformat(),
        }


class ToolRegistry:
    """Catalog of registered intelligence tools gated by PermissionManager."""

    def __init__(
        self,
        permission_manager: PermissionManager | None = None,
        audit_log: AuditLog | None = None,
    ) -> None:
        self._tools: dict[str, ToolDefinition] = {}
        self._audit_log = audit_log or AuditLog()
        self._permission_manager = permission_manager or PermissionManager(audit_log=self._audit_log)

    @property
    def permission_manager(self) -> PermissionManager:
        return self._permission_manager

    def register(self, tool: ToolDefinition) -> None:
        """Register a new tool. Fail-closed on duplicate or invalid tools."""
        if tool.name in self._tools:
            raise ValueError(f"Tool with name '{tool.name}' is already registered.")
        self._tools[tool.name] = tool

    def has(self, name: str) -> bool:
        """Check whether a tool is registered by name."""
        return name in self._tools

    def __contains__(self, name: str) -> bool:
        return name in self._tools

    def get(self, name: str) -> ToolDefinition:
        """Retrieve tool by name, raising ToolNotFoundError if absent."""
        if name not in self._tools:
            raise ToolNotFoundError(f"Tool '{name}' not found in registry.")
        return self._tools[name]

    def list_tools(self, tier: PermissionTier | None = None) -> Sequence[ToolDefinition]:
        """List registered tools, optionally filtered by permission tier."""
        tools = list(self._tools.values())
        if tier is not None:
            tools = [t for t in tools if t.tier == tier]
        return tuple(sorted(tools, key=lambda t: t.name))

    def validate_parameters(
        self, tool: ToolDefinition, raw_params: Mapping[str, Any]
    ) -> dict[str, Any]:
        """Validate parameter names and types against the tool schema."""
        validated: dict[str, Any] = {}
        provided_keys = set(raw_params.keys())
        expected_params = {p.name: p for p in tool.parameters}

        # Check for unexpected arguments
        unknown = provided_keys - set(expected_params.keys())
        if unknown:
            raise ToolValidationError(
                f"Tool '{tool.name}' received unknown parameters: {sorted(unknown)}"
            )

        # Validate each expected parameter
        for param in tool.parameters:
            if param.name in raw_params:
                val = raw_params[param.name]
                if val is not None and not isinstance(val, param.expected_type):
                    raise ToolValidationError(
                        f"Parameter '{param.name}' for tool '{tool.name}' expected {param.expected_type.__name__}, got {type(val).__name__}"
                    )
                validated[param.name] = val
            elif param.required:
                raise ToolValidationError(
                    f"Missing required parameter '{param.name}' for tool '{tool.name}'"
                )
            else:
                validated[param.name] = param.default

        return validated

    def execute(
        self,
        name: str,
        params: Mapping[str, Any] | None = None,
        approval_token: str | None = None,
        request_id: str | None = None,
    ) -> ToolResult:
        """Safely execute a tool through permission gating and schema validation."""
        req_id = request_id or f"req_{int(time.time() * 1000)}"
        raw_params = dict(params or {})

        # 1. Lookup tool
        if name not in self._tools:
            self._audit_log.record(
                event_id=req_id,
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=name,
                outcome="TOOL_NOT_FOUND",
                details={"error": f"Tool '{name}' not registered"},
            )
            return ToolResult(
                tool_id=name,
                status=ToolStatus.ERROR,
                error=f"Tool '{name}' not found in registry.",
            )

        tool = self._tools[name]

        # 2. Permission evaluation (Fail-closed)
        perm_request = PermissionRequest(
            request_id=req_id,
            tool_name=tool.name,
            tier=tool.tier,
            parameters=raw_params,
            user_approval_token=approval_token,
            reason=f"Invoking {tool.name}",
        )

        decision = self._permission_manager.evaluate(perm_request)
        if not decision.granted:
            return ToolResult(
                tool_id=tool.tool_id,
                status=ToolStatus.PERMISSION_DENIED,
                error=f"Permission rejected ({decision.status.value}): {decision.reason}",
            )

        # 3. Parameter validation
        try:
            clean_params = self.validate_parameters(tool, raw_params)
        except ToolValidationError as e:
            self._audit_log.record(
                event_id=req_id,
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=tool.name,
                outcome="VALIDATION_FAILED",
                details={"error": str(e)},
            )
            return ToolResult(
                tool_id=tool.tool_id,
                status=ToolStatus.ERROR,
                error=str(e),
            )

        # 4. Invoke handler with telemetry
        start_time = time.perf_counter()
        try:
            result_data = tool.handler(clean_params)
            duration_ms = (time.perf_counter() - start_time) * 1000.0

            tool_result = ToolResult(
                tool_id=tool.tool_id,
                status=ToolStatus.SUCCESS,
                data=result_data,
                execution_time_ms=round(duration_ms, 2),
            )
            self._audit_log.record(
                event_id=req_id,
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=tool.name,
                outcome="SUCCESS",
                details={"duration_ms": duration_ms},
            )
            return tool_result

        except Exception as e:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            error_msg = f"{type(e).__name__}: {str(e)}"
            self._audit_log.record(
                event_id=req_id,
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=tool.name,
                outcome="EXECUTION_ERROR",
                details={"error": error_msg, "duration_ms": duration_ms},
            )
            return ToolResult(
                tool_id=tool.tool_id,
                status=ToolStatus.ERROR,
                error=error_msg,
                execution_time_ms=round(duration_ms, 2),
            )

