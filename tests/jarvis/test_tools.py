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


def test_tool_execution_timeout_enforcement():
    import time
    audit = AuditLog()
    pm = PermissionManager(audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)

    def slow_handler(params):
        time.sleep(0.3)
        return {"done": True}

    tool = ToolDefinition(
        tool_id="slow",
        name="slow_tool",
        description="Simulates hanging execution",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=slow_handler,
        timeout_seconds=0.1,
    )
    registry.register(tool)

    res = registry.execute("slow_tool")
    assert res.status == ToolStatus.TIMEOUT
    assert "timed out after 0.1s" in (res.error or "")
    assert res.data is None

    # Verify audit log recorded timeout event
    timeout_entries = [e for e in audit.get_entries() if e.outcome == "TIMEOUT"]
    assert len(timeout_entries) >= 1
    assert timeout_entries[0].subject == "slow_tool"


def test_tool_strict_type_validation_rejects_bool_for_int_and_float():
    registry = ToolRegistry()
    tool = ToolDefinition(
        tool_id="math",
        name="calculate_ratio",
        description="Calculates ratio",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(
            ToolParameter("count", int, "integer count"),
            ToolParameter("ratio", float, "float ratio"),
        ),
        handler=lambda p: {"result": p["count"] * p["ratio"]},
    )
    registry.register(tool)

    # Boolean True passed for int parameter must be rejected
    with pytest.raises(ToolValidationError, match="expected int, got bool"):
        registry.validate_parameters(tool, {"count": True, "ratio": 1.5})

    # Boolean False passed for float parameter must be rejected
    with pytest.raises(ToolValidationError, match="expected float, got bool"):
        registry.validate_parameters(tool, {"count": 10, "ratio": False})

    # Valid int passed for float parameter is allowed
    clean = registry.validate_parameters(tool, {"count": 10, "ratio": 2} )
    assert clean == {"count": 10, "ratio": 2}


def test_tool_identifier_and_timeout_bounds_validation():
    # Invalid tool_id with spaces or punctuation
    with pytest.raises(ValueError, match="Invalid tool_id"):
        ToolDefinition(
            tool_id="bad id with spaces",
            name="valid_name",
            description="desc",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=lambda p: None,
        )

    # Invalid tool name
    with pytest.raises(ValueError, match="Invalid tool name"):
        ToolDefinition(
            tool_id="valid_id",
            name="bad name!",
            description="desc",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=lambda p: None,
        )

    # Invalid parameter name
    with pytest.raises(ValueError, match="Invalid parameter name"):
        ToolParameter(name="param with space", expected_type=str, description="desc")

    # Excessive timeout exceeding 300s bound
    with pytest.raises(ValueError, match="exceeds maximum bound of 300.0s"):
        ToolDefinition(
            tool_id="valid_id",
            name="valid_name",
            description="desc",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=lambda p: None,
            timeout_seconds=500.0,
        )

    # Non-positive timeout
    with pytest.raises(ValueError, match="timeout_seconds must be positive"):
        ToolDefinition(
            tool_id="valid_id",
            name="valid_name",
            description="desc",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=lambda p: None,
            timeout_seconds=0.0,
        )


def test_tool_output_contract_validation():
    audit = AuditLog()
    registry = ToolRegistry(audit_log=audit)

    # Tool expecting a dict return type
    tool_dict = ToolDefinition(
        tool_id="dict_output_tool",
        name="dict_output_tool",
        description="Expects dict output",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=lambda p: "invalid_string_return",
        output_type=dict,
    )
    registry.register(tool_dict)

    # Executing tool that returns string instead of dict fails closed with ToolStatus.ERROR
    res = registry.execute("dict_output_tool")
    assert res.status == ToolStatus.ERROR
    assert "returned invalid output type: expected dict, got str" in (res.error or "")

    # Audit records OUTPUT_VALIDATION_FAILED
    entries = [e for e in audit.get_entries() if e.outcome == "OUTPUT_VALIDATION_FAILED"]
    assert len(entries) == 1
    assert entries[0].subject == "dict_output_tool"

    # Tool returning valid output
    tool_valid = ToolDefinition(
        tool_id="valid_output_tool",
        name="valid_output_tool",
        description="Expects dict output",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=lambda p: {"status": "ok"},
        output_type=dict,
    )
    registry.register(tool_valid)
    res_valid = registry.execute("valid_output_tool")
    assert res_valid.status == ToolStatus.SUCCESS
    assert res_valid.data == {"status": "ok"}


def test_tool_rejects_malformed_non_mapping_parameters():
    registry = ToolRegistry()
    tool = ToolDefinition(
        tool_id="sample_tool",
        name="sample_tool",
        description="desc",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=lambda p: {"ok": True},
    )
    registry.register(tool)

    # Passing a string or list instead of mapping to execute() fails closed
    res_str = registry.execute("sample_tool", params="not_a_mapping")  # type: ignore
    assert res_str.status == ToolStatus.ERROR
    assert "expected mapping, got str" in (res_str.error or "")

    res_list = registry.execute("sample_tool", params=["item1", "item2"])  # type: ignore
    assert res_list.status == ToolStatus.ERROR
    assert "expected mapping, got list" in (res_list.error or "")


def test_tool_cancellation_token():
    from jarvis.core.tools import CancellationToken

    registry = ToolRegistry()
    tool = ToolDefinition(
        tool_id="cancellable_tool",
        name="cancellable_tool",
        description="desc",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=lambda p: {"done": True},
    )
    registry.register(tool)

    # Cancelled before start
    token = CancellationToken()
    token.cancel()
    assert token.is_cancelled is True

    res = registry.execute("cancellable_tool", cancellation_token=token)
    assert res.status == ToolStatus.CANCELLED
    assert "was cancelled prior to start" in (res.error or "")


def test_tool_bounded_retries_and_exponential_backoff():
    registry = ToolRegistry()
    attempts = 0

    def flaky_handler(params):
        nonlocal attempts
        attempts += 1
        if attempts < 2:
            raise ConnectionError("Temporary network blip")
        return {"attempts": attempts}

    tool = ToolDefinition(
        tool_id="flaky_tool",
        name="flaky_tool",
        description="Flaky handler with retry",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=flaky_handler,
        is_idempotent=True,
        max_retries=2,
        retry_backoff_seconds=0.01,
    )
    registry.register(tool)

    res = registry.execute("flaky_tool")
    assert res.status == ToolStatus.SUCCESS
    assert res.data == {"attempts": 2}
    assert attempts == 2


def test_tool_structured_output_schema_validation():
    registry = ToolRegistry()

    tool = ToolDefinition(
        tool_id="schema_tool",
        name="schema_tool",
        description="Schema-enforced tool",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=lambda p: {"count": 42, "status": "OK"},
        output_schema={"count": int, "status": str},
    )
    registry.register(tool)

    # Valid schema succeeds
    res_ok = registry.execute("schema_tool")
    assert res_ok.status == ToolStatus.SUCCESS
    assert res_ok.data == {"count": 42, "status": "OK"}

    # Missing field fails
    bad_tool = ToolDefinition(
        tool_id="bad_schema_tool",
        name="bad_schema_tool",
        description="Missing field in output",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(),
        handler=lambda p: {"count": 42},
        output_schema={"count": int, "status": str},
    )
    registry.register(bad_tool)
    res_bad = registry.execute("bad_schema_tool")
    assert res_bad.status == ToolStatus.ERROR
    assert "missing schema field 'status'" in (res_bad.error or "")


def test_tool_unsafe_parameter_rejection():
    registry = ToolRegistry()
    tool = ToolDefinition(
        tool_id="path_tool",
        name="path_tool",
        description="File path tool",
        tier=PermissionTier.READ_ONLY_OBSERVATION,
        parameters=(ToolParameter("filepath", str, "Path to file"),),
        handler=lambda p: {"path": p["filepath"]},
    )
    registry.register(tool)

    # Path traversal rejected
    with pytest.raises(ToolValidationError, match="contains potentially unsafe characters"):
        registry.validate_parameters(tool, {"filepath": "../../etc/passwd"})

    # Command injection rejected
    with pytest.raises(ToolValidationError, match="contains potentially unsafe characters"):
        registry.validate_parameters(tool, {"filepath": "file.txt; rm -rf /"})




