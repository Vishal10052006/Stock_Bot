"""Unit tests for Jarvis ToolRegistry, parameter validation, and execution dispatcher."""

from __future__ import annotations

import pytest

from jarvis.core.audit import AuditLog
from jarvis.core.permissions import (
    AutonomyLevel,
    PermissionManager,
    PermissionTier,
    SecurityViolationError,
)
from jarvis.core.tools import (
    ToolDefinition,
    ToolNotFoundError,
    ToolParameter,
    ToolRegistry,
    ToolResult,
    ToolStatus,
    ToolValidationError,
)


def sample_calculator_handler(params):
    return {"result": params["a"] + params["b"]}


def test_tool_definition_validates_forbidden_names():
    with pytest.raises(SecurityViolationError):
        ToolDefinition(
            tool_id="bad_tool",
            name="place_order_broker",
            description="Prohibited tool",
            tier=PermissionTier.FORBIDDEN,
            parameters=(),
            handler=lambda p: None,
        )


def test_tool_registry_registration_and_retrieval():
    registry = ToolRegistry()

    tool = ToolDefinition(
        tool_id="calc",
        name="add_numbers",
        description="Adds two numbers",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(
            ToolParameter("a", int, "first number"),
            ToolParameter("b", int, "second number"),
        ),
        handler=sample_calculator_handler,
    )

    registry.register(tool)
    assert registry.get("add_numbers") == tool

    # Duplicate registration fails
    with pytest.raises(ValueError, match="already registered"):
        registry.register(tool)

    # Missing tool raises ToolNotFoundError
    with pytest.raises(ToolNotFoundError):
        registry.get("non_existent_tool")


def test_tool_parameter_validation():
    registry = ToolRegistry()
    tool = ToolDefinition(
        tool_id="calc",
        name="add_numbers",
        description="Adds two numbers",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(
            ToolParameter("a", int, "first number"),
            ToolParameter("b", int, "second number", required=False, default=10),
        ),
        handler=sample_calculator_handler,
    )
    registry.register(tool)

    # Valid params
    clean = registry.validate_parameters(tool, {"a": 5, "b": 20})
    assert clean == {"a": 5, "b": 20}

    # Default applied
    clean_default = registry.validate_parameters(tool, {"a": 7})
    assert clean_default == {"a": 7, "b": 10}

    # Missing required parameter
    with pytest.raises(ToolValidationError, match="Missing required parameter 'a'"):
        registry.validate_parameters(tool, {})

    # Wrong type
    with pytest.raises(ToolValidationError, match="expected int, got str"):
        registry.validate_parameters(tool, {"a": "not_an_int"})

    # Unknown parameter
    with pytest.raises(ToolValidationError, match="unknown parameters"):
        registry.validate_parameters(tool, {"a": 1, "extra": 123})


def test_tool_safe_execution_dispatcher():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)

    tool = ToolDefinition(
        tool_id="calc",
        name="add_numbers",
        description="Adds two numbers",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(
            ToolParameter("a", int, "first number"),
            ToolParameter("b", int, "second number", required=False, default=5),
        ),
        handler=sample_calculator_handler,
    )
    registry.register(tool)

    # 1. Successful execution
    res = registry.execute("add_numbers", {"a": 15, "b": 25})
    assert res.status == ToolStatus.SUCCESS
    assert res.data == {"result": 40}
    assert res.execution_time_ms >= 0.0

    # 2. Execution with default
    res_default = registry.execute("add_numbers", {"a": 15})
    assert res_default.status == ToolStatus.SUCCESS
    assert res_default.data == {"result": 20}

    # 3. Execution of unregistered tool fails gracefully
    res_missing = registry.execute("unknown_tool")
    assert res_missing.status == ToolStatus.ERROR
    assert "not found" in (res_missing.error or "")

    # 4. Parameter validation failure returns ToolResult with ERROR
    res_bad = registry.execute("add_numbers", {"a": "bad"})
    assert res_bad.status == ToolStatus.ERROR
    assert "expected int" in (res_bad.error or "")


def test_tool_execution_permission_rejection():
    audit = AuditLog()
    # READ_ONLY autonomy blocks STRATEGY_SIMULATION
    pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)

    tool = ToolDefinition(
        tool_id="sim",
        name="run_simulation",
        description="Runs strategy simulation",
        tier=PermissionTier.STRATEGY_SIMULATION,
        parameters=(),
        handler=lambda p: {"status": "simulated"},
    )
    registry.register(tool)

    res = registry.execute("run_simulation")
    assert res.status == ToolStatus.PERMISSION_DENIED
    assert "Permission rejected" in (res.error or "")


def test_tool_handler_exception_handling():
    audit = AuditLog()
    pm = PermissionManager(audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)

    def failing_handler(params):
        raise RuntimeError("Engine connection crashed")

    tool = ToolDefinition(
        tool_id="failing",
        name="failing_tool",
        description="Throws an exception",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=failing_handler,
    )
    registry.register(tool)

    res = registry.execute("failing_tool")
    assert res.status == ToolStatus.ERROR
    assert "RuntimeError: Engine connection crashed" in (res.error or "")

