"""Typed, permission-checked tool registry and execution dispatcher for Jarvis."""

from __future__ import annotations

import concurrent.futures
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import re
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

MAX_TOOL_TIMEOUT_SECONDS: float = 300.0
_IDENTIFIER_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]+$")


class ToolStatus(str, Enum):
    """Execution status of a tool invocation."""

    SUCCESS = "SUCCESS"
    ERROR = "ERROR"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"


class CancellationToken:
    """Thread-safe cooperative cancellation token for tool execution."""

    def __init__(self) -> None:
        self._cancelled = False
        self._lock = concurrent.futures.thread.threading.RLock()

    def cancel(self) -> None:
        with self._lock:
            self._cancelled = True

    @property
    def is_cancelled(self) -> bool:
        with self._lock:
            return self._cancelled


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
        if not _IDENTIFIER_PATTERN.match(self.name.strip()):
            raise ValueError(f"Invalid parameter name '{self.name}': must match identifier pattern ^[a-zA-Z0-9_.-]+$")


@dataclass(frozen=True, slots=True)
class ToolDefinition:
    """Specification and execution handler for one registered capability."""

    tool_id: str
    name: str
    description: str
    tier: PermissionTier
    parameters: tuple[ToolParameter, ...]
    handler: Callable[[Mapping[str, Any]], Any]
    output_type: type | tuple[type, ...] | None = None
    output_schema: Mapping[str, type] | None = None
    timeout_seconds: float = 30.0
    is_idempotent: bool = True
    max_retries: int = 0
    retry_backoff_seconds: float = 0.5

    def __post_init__(self) -> None:
        if not self.tool_id.strip():
            raise ValueError("tool_id must not be empty")
        if not _IDENTIFIER_PATTERN.match(self.tool_id.strip()):
            raise ValueError(f"Invalid tool_id '{self.tool_id}': must match identifier pattern ^[a-zA-Z0-9_.-]+$")
        if not self.name.strip():
            raise ValueError("name must not be empty")
        if not _IDENTIFIER_PATTERN.match(self.name.strip()):
            raise ValueError(f"Invalid tool name '{self.name}': must match identifier pattern ^[a-zA-Z0-9_.-]+$")
        if not callable(self.handler):
            raise TypeError("handler must be callable")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if self.timeout_seconds > MAX_TOOL_TIMEOUT_SECONDS:
            raise ValueError(f"timeout_seconds {self.timeout_seconds} exceeds maximum bound of {MAX_TOOL_TIMEOUT_SECONDS}s")
        if self.max_retries < 0:
            raise ValueError("max_retries must be non-negative")
        if self.retry_backoff_seconds < 0.0:
            raise ValueError("retry_backoff_seconds must be non-negative")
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
    retries_attempted: int = 0

    def as_dict(self) -> dict[str, Any]:
        return {
            "tool_id": self.tool_id,
            "status": self.status.value,
            "data": self.data,
            "error": self.error,
            "execution_time_ms": self.execution_time_ms,
            "timestamp": self.timestamp.isoformat(),
            "retries_attempted": self.retries_attempted,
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
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=4, thread_name_prefix="jarvis_tool_worker"
        )

    def shutdown(self, wait: bool = False) -> None:
        """Shutdown the underlying thread pool executor."""
        try:
            self._executor.shutdown(wait=wait, cancel_futures=True)
        except Exception:
            pass

    def __del__(self) -> None:
        self.shutdown(wait=False)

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
        if not isinstance(raw_params, Mapping):
            raise ToolValidationError(
                f"Tool '{tool.name}' parameters must be a key-value mapping, got {type(raw_params).__name__}"
            )
        validated: dict[str, Any] = {}
        provided_keys = set(raw_params.keys())
        expected_params = {p.name: p for p in tool.parameters}

        # Check for unexpected arguments
        unknown = provided_keys - set(expected_params.keys())
        if unknown:
            raise ToolValidationError(
                f"Tool '{tool.name}' received unknown parameters: {sorted(unknown)}"
            )

        _UNSAFE_PATTERNS = re.compile(r"(\.\./|\.\.\\|;\s*rm\s+|\|\s*rm\s+|\$\(|\`|\x00)")
        for k, v in raw_params.items():
            if isinstance(v, str) and _UNSAFE_PATTERNS.search(v):
                raise ToolValidationError(
                    f"Parameter '{k}' for tool '{tool.name}' contains potentially unsafe characters or path traversal sequence."
                )

        # Validate each expected parameter
        for param in tool.parameters:
            if param.name in raw_params:
                val = raw_params[param.name]
                if val is not None:
                    # Strict validation for numeric and boolean types
                    if param.expected_type is int:
                        if isinstance(val, bool) or not isinstance(val, int):
                            raise ToolValidationError(
                                f"Parameter '{param.name}' for tool '{tool.name}' expected int, got {type(val).__name__}"
                            )
                    elif param.expected_type is float:
                        if isinstance(val, bool) or not isinstance(val, (float, int)):
                            raise ToolValidationError(
                                f"Parameter '{param.name}' for tool '{tool.name}' expected float, got {type(val).__name__}"
                            )
                    elif not isinstance(val, param.expected_type):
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
        cancellation_token: CancellationToken | None = None,
    ) -> ToolResult:
        """Safely execute a tool through permission gating, schema validation, and timeouts."""
        req_id = request_id or f"req_{int(time.time() * 1000)}"

        if cancellation_token and cancellation_token.is_cancelled:
            return ToolResult(
                tool_id=name,
                status=ToolStatus.CANCELLED,
                error=f"Execution of tool '{name}' was cancelled prior to start.",
            )

        if params is not None and not isinstance(params, Mapping):
            err_msg = f"Malformed parameters for tool '{name}': expected mapping, got {type(params).__name__}"
            self._audit_log.record(
                event_id=req_id,
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=name,
                outcome="VALIDATION_FAILED",
                details={"error": err_msg},
            )
            return ToolResult(
                tool_id=name,
                status=ToolStatus.ERROR,
                error=err_msg,
            )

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

        # 4. Invoke handler with telemetry, bounded retries, and safe timeout enforcement
        max_attempts = (1 + tool.max_retries) if (tool.is_idempotent and tool.max_retries > 0) else 1
        last_error_res: ToolResult | None = None

        for attempt in range(max_attempts):
            if cancellation_token and cancellation_token.is_cancelled:
                return ToolResult(
                    tool_id=tool.tool_id,
                    status=ToolStatus.CANCELLED,
                    error=f"Execution of tool '{tool.name}' was cancelled during attempt {attempt + 1}.",
                )

            start_time = time.perf_counter()
            try:
                future = self._executor.submit(tool.handler, clean_params)
                try:
                    result_data = future.result(timeout=tool.timeout_seconds)
                except concurrent.futures.TimeoutError:
                    duration_ms = (time.perf_counter() - start_time) * 1000.0
                    error_msg = f"Tool '{tool.name}' timed out after {tool.timeout_seconds}s"
                    self._audit_log.record(
                        event_id=req_id,
                        event_type=AuditEventType.TOOL_EXECUTION,
                        subject=tool.name,
                        outcome="TIMEOUT",
                        details={"error": error_msg, "timeout_seconds": tool.timeout_seconds, "duration_ms": duration_ms, "attempt": attempt + 1},
                    )
                    last_error_res = ToolResult(
                        tool_id=tool.tool_id,
                        status=ToolStatus.TIMEOUT,
                        error=error_msg,
                        execution_time_ms=round(duration_ms, 2),
                        retries_attempted=attempt,
                    )
                    if attempt < max_attempts - 1:
                        backoff = tool.retry_backoff_seconds * (2 ** attempt)
                        time.sleep(backoff)
                        continue
                    return last_error_res

                duration_ms = (time.perf_counter() - start_time) * 1000.0

                # 5. Output type contract validation
                if tool.output_type is not None and not isinstance(result_data, tool.output_type):
                    expected_desc = getattr(tool.output_type, "__name__", str(tool.output_type))
                    err_msg = (
                        f"Tool '{tool.name}' returned invalid output type: "
                        f"expected {expected_desc}, got {type(result_data).__name__}"
                    )
                    self._audit_log.record(
                        event_id=req_id,
                        event_type=AuditEventType.TOOL_EXECUTION,
                        subject=tool.name,
                        outcome="OUTPUT_VALIDATION_FAILED",
                        details={"error": err_msg, "duration_ms": duration_ms},
                    )
                    return ToolResult(
                        tool_id=tool.tool_id,
                        status=ToolStatus.ERROR,
                        error=err_msg,
                        execution_time_ms=round(duration_ms, 2),
                    )

                # 6. Structured output schema contract validation
                if tool.output_schema is not None:
                    if not isinstance(result_data, Mapping):
                        err_msg = (
                            f"Tool '{tool.name}' output schema violation: "
                            f"expected mapping, got {type(result_data).__name__}"
                        )
                        self._audit_log.record(
                            event_id=req_id,
                            event_type=AuditEventType.TOOL_EXECUTION,
                            subject=tool.name,
                            outcome="OUTPUT_SCHEMA_FAILED",
                            details={"error": err_msg, "duration_ms": duration_ms},
                        )
                        return ToolResult(
                            tool_id=tool.tool_id,
                            status=ToolStatus.ERROR,
                            error=err_msg,
                            execution_time_ms=round(duration_ms, 2),
                        )
                    for field_name, expected_type in tool.output_schema.items():
                        if field_name not in result_data:
                            err_msg = f"Tool '{tool.name}' output missing schema field '{field_name}'"
                            self._audit_log.record(
                                event_id=req_id,
                                event_type=AuditEventType.TOOL_EXECUTION,
                                subject=tool.name,
                                outcome="OUTPUT_SCHEMA_FAILED",
                                details={"error": err_msg, "duration_ms": duration_ms},
                            )
                            return ToolResult(
                                tool_id=tool.tool_id,
                                status=ToolStatus.ERROR,
                                error=err_msg,
                                execution_time_ms=round(duration_ms, 2),
                            )
                        val = result_data[field_name]
                        if not isinstance(val, expected_type):
                            err_msg = (
                                f"Tool '{tool.name}' output field '{field_name}' expected {expected_type.__name__}, "
                                f"got {type(val).__name__}"
                            )
                            self._audit_log.record(
                                event_id=req_id,
                                event_type=AuditEventType.TOOL_EXECUTION,
                                subject=tool.name,
                                outcome="OUTPUT_SCHEMA_FAILED",
                                details={"error": err_msg, "duration_ms": duration_ms},
                            )
                            return ToolResult(
                                tool_id=tool.tool_id,
                                status=ToolStatus.ERROR,
                                error=err_msg,
                                execution_time_ms=round(duration_ms, 2),
                            )

                tool_result = ToolResult(
                    tool_id=tool.tool_id,
                    status=ToolStatus.SUCCESS,
                    data=result_data,
                    execution_time_ms=round(duration_ms, 2),
                    retries_attempted=attempt,
                )
                self._audit_log.record(
                    event_id=req_id,
                    event_type=AuditEventType.TOOL_EXECUTION,
                    subject=tool.name,
                    outcome="SUCCESS",
                    details={"duration_ms": duration_ms, "attempt": attempt + 1},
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
                    details={"error": error_msg, "duration_ms": duration_ms, "attempt": attempt + 1},
                )
                last_error_res = ToolResult(
                    tool_id=tool.tool_id,
                    status=ToolStatus.ERROR,
                    error=error_msg,
                    execution_time_ms=round(duration_ms, 2),
                    retries_attempted=attempt,
                )
                if attempt < max_attempts - 1:
                    backoff = tool.retry_backoff_seconds * (2 ** attempt)
                    time.sleep(backoff)
                    continue
                return last_error_res

        return last_error_res or ToolResult(
            tool_id=tool.tool_id,
            status=ToolStatus.ERROR,
            error=f"Tool '{tool.name}' execution failed.",
        )

