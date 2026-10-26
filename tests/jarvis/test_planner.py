"""Unit tests for Jarvis task planner and dependency validation."""

from __future__ import annotations

import pytest

from jarvis.core.adapters import register_standard_tools
from jarvis.core.intent_parser import IntentParser
from jarvis.core.intents import IntentType, ParsedIntent
from jarvis.core.permissions import PermissionTier
from jarvis.core.plan_models import PlanSpec, PlanStatus, TaskSpec
from jarvis.core.planner import Planner, PlanValidationError
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


@pytest.fixture
def configured_planner() -> tuple[Planner, ToolRegistry]:
    registry = ToolRegistry()
    register_standard_tools(registry)
    planner = Planner(registry)
    return planner, registry


def test_planner_creates_plan_for_market_status(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("what is the status of RELIANCE 15m")
    plan = planner.create_plan(intent)

    assert plan.status == PlanStatus.VALIDATED
    assert len(plan.tasks) == 1
    task = plan.tasks[0]
    assert task.task_id == "task_market_status"
    assert task.tool_name == "market_status_lookup"
    assert task.parameters["symbol"] == "RELIANCE"
    assert task.parameters["timeframe"] == "15m"
    assert task.required_tier == PermissionTier.READ_ONLY_OBSERVATION


def test_planner_creates_plan_for_paper_portfolio(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("show my paper portfolio with orders")
    plan = planner.create_plan(intent)

    assert plan.status == PlanStatus.VALIDATED
    assert len(plan.tasks) == 1
    task = plan.tasks[0]
    assert task.task_id == "task_paper_portfolio"
    assert task.tool_name == "paper_portfolio_summary"
    assert task.parameters["include_orders"] is True


def test_planner_creates_plan_for_system_health(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("check system health")
    plan = planner.create_plan(intent)

    assert plan.status == PlanStatus.VALIDATED
    assert len(plan.tasks) == 1
    task = plan.tasks[0]
    assert task.tool_name == "system_health_check"


def test_planner_rejects_prohibited_intent(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("buy 10 shares of RELIANCE")
    plan = planner.create_plan(intent)

    assert plan.status == PlanStatus.REJECTED
    assert len(plan.tasks) == 0
    assert "strictly prohibited" in (plan.rejection_reason or "")


def test_planner_rejects_clarification_and_unsupported_intents(configured_planner):
    planner, _ = configured_planner
    # Clarification
    intent_clarify = IntentParser.parse("check price")
    plan_clarify = planner.create_plan(intent_clarify)
    assert plan_clarify.status == PlanStatus.REJECTED
    assert len(plan_clarify.tasks) == 0

    # Unsupported
    intent_unsupported = IntentParser.parse("sing me a song")
    plan_unsupported = planner.create_plan(intent_unsupported)
    assert plan_unsupported.status == PlanStatus.REJECTED
    assert len(plan_unsupported.tasks) == 0


def test_planner_detects_dependency_cycle(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("check system health")

    # Construct cycle: task_a -> task_b -> task_a
    task_a = TaskSpec(
        task_id="task_a",
        tool_name="system_health_check",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
        dependencies=("task_b",),
    )
    task_b = TaskSpec(
        task_id="task_b",
        tool_name="system_health_check",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
        dependencies=("task_a",),
    )
    plan_cyclic = PlanSpec(
        plan_id="cycle_plan",
        intent=intent,
        tasks=(task_a, task_b),
        status=PlanStatus.CREATED,
    )

    with pytest.raises(PlanValidationError, match="Cycle detected"):
        planner.validate_plan(plan_cyclic)


def test_planner_detects_missing_dependency(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("check system health")

    task = TaskSpec(
        task_id="task_1",
        tool_name="system_health_check",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
        dependencies=("missing_task_id",),
    )
    plan = PlanSpec(
        plan_id="missing_dep_plan",
        intent=intent,
        tasks=(task,),
        status=PlanStatus.CREATED,
    )

    with pytest.raises(PlanValidationError, match="missing dependency"):
        planner.validate_plan(plan)


def test_planner_detects_duplicate_task_id(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("check system health")

    task1 = TaskSpec(
        task_id="task_dup",
        tool_name="system_health_check",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
    )
    task2 = TaskSpec(
        task_id="task_dup",
        tool_name="system_health_check",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
    )
    plan = PlanSpec(
        plan_id="dup_plan",
        intent=intent,
        tasks=(task1, task2),
        status=PlanStatus.CREATED,
    )

    with pytest.raises(PlanValidationError, match="Duplicate task_id"):
        planner.validate_plan(plan)


def test_planner_enforces_bounded_task_limit(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("check system health")

    tasks = tuple(
        TaskSpec(
            task_id=f"task_{i}",
            tool_name="system_health_check",
            parameters={},
            required_tier=PermissionTier.READ_ONLY_OBSERVATION,
        )
        for i in range(Planner.MAX_TASKS + 1)
    )
    plan = PlanSpec(
        plan_id="overflow_plan",
        intent=intent,
        tasks=tasks,
        status=PlanStatus.CREATED,
    )

    with pytest.raises(PlanValidationError, match="Plan exceeds maximum allowed tasks"):
        planner.validate_plan(plan)


def test_planner_configures_max_retries_for_idempotent_tasks(configured_planner):
    planner, _ = configured_planner
    intent = IntentParser.parse("what is the status of TCS 5m")
    plan = planner.create_plan(intent)

    assert plan.status == PlanStatus.VALIDATED
    assert len(plan.tasks) == 1
    task = plan.tasks[0]
    assert task.is_idempotent is True
    assert task.max_retries == 2
    assert task.timeout_seconds > 0


def test_task_spec_validation_rejects_invalid_parameters():
    with pytest.raises(ValueError, match="timeout_seconds must be positive"):
        TaskSpec(
            task_id="t1",
            tool_name="test_tool",
            parameters={},
            required_tier=PermissionTier.READ_ONLY_OBSERVATION,
            timeout_seconds=-5.0,
        )

    with pytest.raises(ValueError, match="max_retries cannot be negative"):
        TaskSpec(
            task_id="t2",
            tool_name="test_tool",
            parameters={},
            required_tier=PermissionTier.READ_ONLY_OBSERVATION,
            max_retries=-1,
        )


