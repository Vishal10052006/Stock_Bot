"""Unit tests for Jarvis task execution orchestrator."""

from __future__ import annotations

import pytest

from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import Orchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.plan_models import PlanSpec, PlanStatus, TaskSpec, TaskStatus
from jarvis.core.planner import Planner
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


@pytest.fixture
def orchestrator_setup():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_standard_tools(registry)
    orchestrator = Orchestrator(tool_registry=registry, permission_manager=pm, audit_log=audit)
    return orchestrator, registry, pm, audit


def test_orchestrator_executes_text_market_status(orchestrator_setup):
    orchestrator, _, _, audit = orchestrator_setup

    res = orchestrator.execute_text("what is the market status for INFY 15m")
    assert res.status == PlanStatus.COMPLETED
    assert len(res.task_executions) == 1
    task_exec = res.task_executions[0]
    assert task_exec.status == TaskStatus.COMPLETED
    assert task_exec.result is not None
    assert task_exec.result.data["symbol"] == "INFY"
    assert task_exec.result.data["timeframe"] == "15m"
    assert task_exec.result.data["live_execution_state"] == "LOCKED"

    # Audit records plan events
    entries = audit.get_entries(event_type=AuditEventType.TOOL_EXECUTION)
    assert any("PLAN_TRIGGERED" in e.outcome for e in entries)
    assert any("COMPLETED" in e.outcome for e in entries)


def test_orchestrator_executes_text_paper_portfolio(orchestrator_setup):
    orchestrator, _, _, _ = orchestrator_setup

    res = orchestrator.execute_text("show my paper portfolio with orders")
    assert res.status == PlanStatus.COMPLETED
    assert len(res.task_executions) == 1
    task_exec = res.task_executions[0]
    assert task_exec.status == TaskStatus.COMPLETED
    assert "equity" in task_exec.result.data
    assert "orders" in task_exec.result.data


def test_orchestrator_blocks_prohibited_broker_action_text(orchestrator_setup):
    orchestrator, _, _, audit = orchestrator_setup

    res = orchestrator.execute_text("buy 100 shares of RELIANCE")
    assert res.status == PlanStatus.REJECTED
    assert len(res.task_executions) == 0
    assert "strictly prohibited" in (res.error or "")

    # Plan was rejected before any task could run
    plan_outcomes = [e.outcome for e in audit.get_entries(event_type=AuditEventType.TOOL_EXECUTION)]
    assert "PLAN_TRIGGERED" in plan_outcomes


def test_orchestrator_handles_permission_denial(orchestrator_setup):
    orchestrator, registry, pm, _ = orchestrator_setup

    # Register a simulation tool
    registry.register(
        ToolDefinition(
            tool_id="sim_tool",
            name="sim_tool",
            description="Simulation tool",
            tier=PermissionTier.STRATEGY_SIMULATION,
            parameters=(),
            handler=lambda p: {"status": "simulated"},
        )
    )

    # Restrict autonomy to READ_ONLY
    pm.set_autonomy_level(AutonomyLevel.READ_ONLY)

    # Build plan manually
    from jarvis.core import IntentParser
    intent = IntentParser.parse("check system health")
    task_sim = TaskSpec(
        task_id="task_sim",
        tool_name="sim_tool",
        parameters={},
        required_tier=PermissionTier.STRATEGY_SIMULATION,
    )
    plan = PlanSpec(
        plan_id="plan_denied",
        intent=intent,
        tasks=(task_sim,),
        status=PlanStatus.VALIDATED,
    )

    res = orchestrator.execute_plan(plan)
    assert res.status == PlanStatus.FAILED
    assert len(res.task_executions) == 1
    assert res.task_executions[0].status == TaskStatus.PERMISSION_DENIED
    assert "Permission rejected" in (res.task_executions[0].error or "")


def test_orchestrator_skips_dependents_on_task_failure(orchestrator_setup):
    orchestrator, registry, _, _ = orchestrator_setup

    def broken_handler(p):
        raise RuntimeError("Fatal connection failure")

    registry.register(
        ToolDefinition(
            tool_id="broken_tool",
            name="broken_tool",
            description="Broken",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=broken_handler,
        )
    )

    from jarvis.core import IntentParser
    intent = IntentParser.parse("check system health")

    task1 = TaskSpec(
        task_id="task_fail",
        tool_name="broken_tool",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
    )
    task2 = TaskSpec(
        task_id="task_dependent",
        tool_name="system_health_check",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
        dependencies=("task_fail",),
    )

    plan = PlanSpec(
        plan_id="plan_cascade",
        intent=intent,
        tasks=(task1, task2),
        status=PlanStatus.VALIDATED,
    )

    res = orchestrator.execute_plan(plan)
    assert res.status == PlanStatus.FAILED
    assert len(res.task_executions) == 2
    assert res.task_executions[0].status == TaskStatus.FAILED
    assert res.task_executions[1].status == TaskStatus.SKIPPED
    assert "Dependency unsatisfied" in (res.task_executions[1].error or "")
