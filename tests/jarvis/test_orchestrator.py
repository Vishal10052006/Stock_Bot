"""Unit tests for Jarvis task execution orchestrator."""

from __future__ import annotations

import pytest

from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.intent_parser import IntentParser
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
    assert task_executions[0].status == TaskStatus.FAILED if False else res.task_executions[0].status == TaskStatus.FAILED
    assert res.task_executions[1].status == TaskStatus.SKIPPED
    assert "Dependency unsatisfied" in (res.task_executions[1].error or "")


def test_orchestrator_multi_turn_context_preservation(orchestrator_setup):
    orchestrator, _, _, _ = orchestrator_setup

    # Turn 1: user mentions ITC in research query
    turn1 = orchestrator.handle_user_turn(
        "research ITC",
        conversation_id="conv_research_multi",
        request_id="req_turn_1",
    )
    assert turn1.status == "SUCCESS"
    ctx = orchestrator.get_conversation_context("conv_research_multi")
    assert ctx.get("symbol") == "ITC"

    # Turn 2: user asks follow-up market status without mentioning symbol
    turn2 = orchestrator.handle_user_turn(
        "what is the market status?",
        conversation_id="conv_research_multi",
        request_id="req_turn_2",
    )
    assert turn2.status == "SUCCESS"
    assert "ITC" in turn2.response_text
    assert turn2.task_executions[0]["tool_name"] == "market_status_lookup"


def test_orchestrator_idempotent_duplicate_request_deduplication(orchestrator_setup):
    orchestrator, _, _, _ = orchestrator_setup

    turn1 = orchestrator.handle_user_turn(
        "check system health",
        conversation_id="conv_idempotent",
        request_id="req_fixed_idempotent_123",
    )
    assert turn1.status == "SUCCESS"

    # Second turn with identical request_id returns cached turn without re-running
    turn2 = orchestrator.handle_user_turn(
        "check system health",
        conversation_id="conv_idempotent",
        request_id="req_fixed_idempotent_123",
    )
    assert turn2.request_id == turn1.request_id
    assert turn2.created_at == turn1.created_at
    assert turn2.total_duration_ms == turn1.total_duration_ms


def test_orchestrator_cooperative_cancellation(orchestrator_setup):
    import threading
    orchestrator, _, _, _ = orchestrator_setup

    intent = IntentParser.parse("what is the market status for RELIANCE 5m")
    plan = orchestrator.planner.create_plan(intent)

    cancel_evt = threading.Event()
    cancel_evt.set()  # Pre-cancel

    res = orchestrator.execute_plan(plan, cancel_token=cancel_evt)
    assert res.status == PlanStatus.CANCELLED
    assert len(res.task_executions) == 1
    assert res.task_executions[0].status == TaskStatus.CANCELLED


def test_orchestrator_idempotent_task_bounded_retries(orchestrator_setup):
    orchestrator, registry, _, audit = orchestrator_setup

    attempt_count = 0

    def flaky_market_feed(params):
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count < 2:
            raise ConnectionError("Transient feed disconnect")
        return {"symbol": "INFY", "price": 1850.0, "session_state": "OPEN"}

    registry.register(
        ToolDefinition(
            tool_id="flaky_feed",
            name="flaky_feed",
            description="Flaky feed tool",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=flaky_market_feed,
            is_idempotent=True,
        )
    )

    from jarvis.core import IntentParser
    intent = IntentParser.parse("check system health")
    task = TaskSpec(
        task_id="task_flaky",
        tool_name="flaky_feed",
        parameters={},
        required_tier=PermissionTier.READ_ONLY_OBSERVATION,
        is_idempotent=True,
        max_retries=2,
    )
    plan = PlanSpec(
        plan_id="plan_retry",
        intent=intent,
        tasks=(task,),
        status=PlanStatus.VALIDATED,
    )

    res = orchestrator.execute_plan(plan)
    assert res.status == PlanStatus.COMPLETED
    assert len(res.task_executions) == 1
    assert res.task_executions[0].status == TaskStatus.COMPLETED
    assert res.task_executions[0].retry_count == 1

    # Verify audit trail contains RETRY_ATTEMPT
    retries = [e for e in audit.get_entries() if e.outcome == "RETRY_ATTEMPT"]
    assert len(retries) >= 1


def test_orchestrator_human_confirmation_gate_enforcement(orchestrator_setup):
    orchestrator, registry, pm, _ = orchestrator_setup

    registry.register(
        ToolDefinition(
            tool_id="privileged_action",
            name="privileged_action",
            description="Requires human approval",
            tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
            parameters=(),
            handler=lambda p: {"action": "executed"},
        )
    )

    from jarvis.core import IntentParser
    intent = IntentParser.parse("check system health")
    task = TaskSpec(
        task_id="task_priv",
        tool_name="privileged_action",
        parameters={},
        required_tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
    )
    plan = PlanSpec(
        plan_id="plan_priv",
        intent=intent,
        tasks=(task,),
        status=PlanStatus.VALIDATED,
    )

    # 1. Execution without approval token fails closed
    res_no_token = orchestrator.execute_plan(plan)
    assert res_no_token.status == PlanStatus.FAILED
    assert res_no_token.task_executions[0].status == TaskStatus.PERMISSION_DENIED

    # 2. Execution with valid approval token succeeds
    pm.register_approval_token("valid_token_xyz")
    res_with_token = orchestrator.execute_plan(plan, approval_token="valid_token_xyz")
    assert res_with_token.status == PlanStatus.COMPLETED
    assert res_with_token.task_executions[0].status == TaskStatus.COMPLETED


def test_orchestrator_correlated_task_journal_and_memory_persistence(orchestrator_setup, tmp_path):
    from jarvis.memory.service import MemoryService
    from jarvis.tasks.service import TaskService

    tasks_db = tmp_path / "tasks.db"
    memory_db = tmp_path / "memory.db"

    task_svc = TaskService(db_path=tasks_db)
    memory_svc = MemoryService(db_path=memory_db)

    _, registry, pm, audit = orchestrator_setup
    orchestrator = Orchestrator(
        tool_registry=registry,
        permission_manager=pm,
        audit_log=audit,
        task_service=task_svc,
        memory_service=memory_svc,
    )

    turn = orchestrator.handle_user_turn(
        "what is the market status for RELIANCE 5m",
        conversation_id="conv_persistence_test",
        request_id="req_persist_101",
    )
    assert turn.status == "SUCCESS"

    # Verify task was journaled in SQLite
    tasks = task_svc.journal.list_tasks()
    matching_tasks = [t for t in tasks if t.idempotency_key == "turn_req_persist_101"]
    assert len(matching_tasks) == 1
    assert matching_tasks[0].state.value == "COMPLETED"

    # Verify memory was recorded in SQLite
    records = memory_svc.list_records(category="SESSION_CONTEXT")
    matching_mem = [m for m in records if m.memory_id == "mem_req_persist_101"]
    assert len(matching_mem) == 1
    assert "RELIANCE" in matching_mem[0].summary

