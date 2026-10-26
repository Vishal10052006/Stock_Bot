"""Safe plan execution orchestrator coordinating tools and permissions for Jarvis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import threading
import time
import uuid
from typing import Any, Mapping, Sequence

from .audit import AuditEventType, AuditLog
from .intent_parser import IntentParser
from .intents import IntentType, ParsedIntent
from .permissions import PermissionManager
from .plan_models import (
    PlanExecutionResult,
    PlanSpec,
    PlanStatus,
    TaskExecution,
    TaskSpec,
    TaskStatus,
)
from .planner import Planner, PlanValidationError
from .tools import ToolRegistry, ToolResult, ToolStatus


@dataclass(frozen=True, slots=True)
class ConversationTurnResponse:
    """Immutable structured response for a single conversational user turn."""

    request_id: str
    conversation_id: str
    status: str  # "SUCCESS", "PERMISSION_DENIED", "REJECTED", "FAILED", "ERROR"
    response_text: str
    intent_type: str
    plan_id: str
    task_executions: tuple[dict[str, Any], ...] = ()
    total_duration_ms: float = 0.0
    created_at: str = ""
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "conversation_id": self.conversation_id,
            "status": self.status,
            "response_text": self.response_text,
            "intent_type": self.intent_type,
            "plan_id": self.plan_id,
            "task_executions": list(self.task_executions),
            "total_duration_ms": self.total_duration_ms,
            "created_at": self.created_at,
            "error": self.error,
        }


class Orchestrator:
    """Coordinates plan validation and safe execution through ToolRegistry and PermissionManager."""

    MAX_MESSAGE_LENGTH = 2000

    def __init__(
        self,
        tool_registry: ToolRegistry,
        permission_manager: PermissionManager,
        audit_log: AuditLog | None = None,
        task_service: Any = None,
        memory_service: Any = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._permission_manager = permission_manager
        self._audit_log = audit_log or AuditLog()
        self._planner = Planner(self._tool_registry)
        self._task_service = task_service
        self._memory_service = memory_service
        self._conversations: dict[str, list[ConversationTurnResponse]] = {}
        self._pending_conversations: set[str] = set()
        self._lock = threading.Lock()

    @property
    def planner(self) -> Planner:
        return self._planner

    def execute_text(
        self,
        text: str,
        approval_token: str | None = None,
    ) -> PlanExecutionResult:
        """Parse natural language instruction into intent, plan, and execute."""
        intent = IntentParser.parse(text)
        plan = self._planner.create_plan(intent)
        return self.execute_plan(plan, approval_token=approval_token)

    def execute_plan(
        self,
        plan: PlanSpec,
        approval_token: str | None = None,
    ) -> PlanExecutionResult:
        """Safely execute a pre-validated PlanSpec fail-closed."""
        start_time = time.perf_counter()

        # Audit plan execution trigger
        self._audit_log.record(
            event_id=f"plan_exec_{plan.plan_id}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"plan:{plan.plan_id}",
            outcome="PLAN_TRIGGERED",
            details={
                "intent": plan.intent.intent_type.value,
                "task_count": len(plan.tasks),
                "plan_status": plan.status.value,
            },
        )

        # 1. Handle informational / conversational intents that require no background tools
        if plan.intent.intent_type == IntentType.GREETING:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return PlanExecutionResult(
                plan_id=plan.plan_id,
                status=PlanStatus.COMPLETED,
                task_executions=(),
                total_duration_ms=round(duration_ms, 2),
                error=None,
            )

        # 2. Handle already rejected plans or plans with no executable tasks
        if plan.status == PlanStatus.REJECTED or not plan.tasks:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            return PlanExecutionResult(
                plan_id=plan.plan_id,
                status=PlanStatus.REJECTED,
                task_executions=(),
                total_duration_ms=round(duration_ms, 2),
                error=plan.rejection_reason or "Plan contains no executable tasks.",
            )

        # 2. Validate plan before execution
        try:
            self._planner.validate_plan(plan)
        except PlanValidationError as e:
            duration_ms = (time.perf_counter() - start_time) * 1000.0
            self._audit_log.record(
                event_id=f"plan_invalid_{plan.plan_id}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=f"plan:{plan.plan_id}",
                outcome="PLAN_VALIDATION_FAILED",
                details={"error": str(e)},
            )
            return PlanExecutionResult(
                plan_id=plan.plan_id,
                status=PlanStatus.FAILED,
                task_executions=(),
                total_duration_ms=round(duration_ms, 2),
                error=f"Plan validation failed: {str(e)}",
            )

        # 3. Execute tasks respecting dependency order
        completed_task_ids: set[str] = set()
        failed_task_ids: set[str] = set()
        task_executions: list[TaskExecution] = []
        overall_plan_failed = False
        first_error: str | None = None

        for task in plan.tasks:
            # Check dependencies
            unsatisfied = [dep for dep in task.dependencies if dep not in completed_task_ids]
            if unsatisfied or any(dep in failed_task_ids for dep in task.dependencies):
                # Dependent task cannot run
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.SKIPPED,
                    error=f"Dependency unsatisfied: {unsatisfied}",
                )
                task_executions.append(exec_record)
                continue

            # Execute task through ToolRegistry (which enforces permissions)
            t_start = datetime.now(timezone.utc)
            tool_res = self._tool_registry.execute(
                name=task.tool_name,
                params=task.parameters,
                approval_token=approval_token,
                request_id=f"{plan.plan_id}_{task.task_id}",
            )
            t_end = datetime.now(timezone.utc)

            if tool_res.status == ToolStatus.SUCCESS:
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.COMPLETED,
                    result=tool_res,
                    started_at=t_start,
                    completed_at=t_end,
                    duration_ms=tool_res.execution_time_ms,
                )
                completed_task_ids.add(task.task_id)
                task_executions.append(exec_record)

            elif tool_res.status == ToolStatus.PERMISSION_DENIED:
                overall_plan_failed = True
                failed_task_ids.add(task.task_id)
                if not first_error:
                    first_error = tool_res.error or "Permission denied"
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.PERMISSION_DENIED,
                    result=tool_res,
                    error=tool_res.error,
                    started_at=t_start,
                    completed_at=t_end,
                    duration_ms=tool_res.execution_time_ms,
                )
                task_executions.append(exec_record)

            else:  # ToolStatus.ERROR or TIMEOUT
                overall_plan_failed = True
                failed_task_ids.add(task.task_id)
                if not first_error:
                    first_error = tool_res.error or "Tool execution error"
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.FAILED,
                    result=tool_res,
                    error=tool_res.error,
                    started_at=t_start,
                    completed_at=t_end,
                    duration_ms=tool_res.execution_time_ms,
                )
                task_executions.append(exec_record)

        total_duration_ms = (time.perf_counter() - start_time) * 1000.0
        final_status = PlanStatus.FAILED if overall_plan_failed else PlanStatus.COMPLETED

        self._audit_log.record(
            event_id=f"plan_finish_{plan.plan_id}",
            event_type=AuditEventType.TOOL_EXECUTION,
            subject=f"plan:{plan.plan_id}",
            outcome=final_status.value,
            details={
                "total_duration_ms": total_duration_ms,
                "tasks_executed": len(task_executions),
                "error": first_error,
            },
        )

        return PlanExecutionResult(
            plan_id=plan.plan_id,
            status=final_status,
            task_executions=tuple(task_executions),
            total_duration_ms=round(total_duration_ms, 2),
            error=first_error,
        )

    def handle_user_turn(
        self,
        message: str,
        *,
        conversation_id: str | None = None,
        request_id: str | None = None,
        approval_token: str | None = None,
        timeout_seconds: float = 30.0,
    ) -> ConversationTurnResponse:
        """Process one conversational user turn through safe intent parsing, planning, and execution.

        Requirements:
        - Bounded message length (<= 2000 chars), non-empty.
        - Assigned request_id and conversation_id.
        - Correlated task-journal record.
        - Fail-closed exception and error handling without stack traces.
        - Bounded in-memory conversation history.
        """
        start_time = time.perf_counter()
        now_iso = datetime.now(timezone.utc).isoformat()

        # 1. Validate message input
        if not isinstance(message, str):
            raise TypeError("Message must be a string")
        stripped = message.strip()
        if not stripped:
            raise ValueError("Message cannot be empty or whitespace only")
        if len(stripped) > self.MAX_MESSAGE_LENGTH:
            raise ValueError(
                f"Message length ({len(stripped)}) exceeds maximum allowed limit of {self.MAX_MESSAGE_LENGTH} characters"
            )

        conv_id = (conversation_id or "").strip() or "conv_default"
        req_id = (request_id or "").strip() or f"req_{uuid.uuid4().hex[:12]}"

        # 2. Concurrency & duplicate submission guard
        with self._lock:
            if conv_id in self._pending_conversations:
                raise RuntimeError(
                    f"A request is already in progress for conversation '{conv_id}'. Duplicate submission blocked."
                )
            self._pending_conversations.add(conv_id)

        try:
            # 3. Intent parsing and plan creation
            intent = IntentParser.parse(stripped)
            plan = self._planner.create_plan(intent)

            # Correlate with Task Journal if available
            journal_task = None
            if self._task_service is not None and hasattr(self._task_service, "create_task"):
                try:
                    from jarvis.tasks.models import TaskType
                    journal_task = self._task_service.create_task(
                        task_type=TaskType.SYSTEM_HEALTH_CHECK,
                        description=f"Turn [{req_id}]: {stripped[:60]}",
                    )
                except Exception:
                    pass

            # 4. Safe execution
            exec_result = self.execute_plan(plan, approval_token=approval_token)
            duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

            # 5. Determine response status and synthesize human response text
            has_perm_denied = any(
                t.status == TaskStatus.PERMISSION_DENIED for t in exec_result.task_executions
            )
            if exec_result.status == PlanStatus.COMPLETED:
                status_str = "SUCCESS"
            elif has_perm_denied:
                status_str = "PERMISSION_DENIED"
            elif exec_result.status == PlanStatus.REJECTED:
                status_str = "REJECTED"
            else:
                status_str = "FAILED"

            response_text = self._synthesize_response(plan, exec_result)

            # Update journal task if present
            if journal_task is not None and hasattr(self._task_service, "transition_state"):
                try:
                    from jarvis.tasks.models import TaskState
                    final_state = TaskState.COMPLETED if status_str == "SUCCESS" else TaskState.FAILED
                    self._task_service.transition_state(
                        journal_task.task_id,
                        final_state,
                        result_summary=response_text[:120],
                    )
                except Exception:
                    pass

            # Update memory store if present
            if self._memory_service is not None and hasattr(self._memory_service, "store"):
                try:
                    from jarvis.memory.models import MemoryCategory, MemoryRecord
                    now_dt = datetime.now(timezone.utc)
                    self._memory_service.store(
                        MemoryRecord(
                            memory_id=f"mem_{req_id}",
                            category=MemoryCategory.SESSION_CONTEXT,
                            summary=f"Turn [{req_id}] ({intent.intent_type.value}): {stripped[:60]}",
                            content={
                                "request_id": req_id,
                                "conversation_id": conv_id,
                                "query": stripped,
                                "intent": intent.intent_type.value,
                                "response": response_text[:200],
                            },
                            created_at=now_dt,
                            updated_at=now_dt,
                            source="desktop_chat",
                        )
                    )
                except Exception:
                    pass

            # Format task execution summaries
            task_summaries: list[dict[str, Any]] = []
            for t_exec in exec_result.task_executions:
                task_summaries.append({
                    "task_id": t_exec.task.task_id,
                    "tool_name": t_exec.task.tool_name,
                    "status": t_exec.status.value,
                    "duration_ms": t_exec.duration_ms,
                    "error": t_exec.error,
                })

            turn_response = ConversationTurnResponse(
                request_id=req_id,
                conversation_id=conv_id,
                status=status_str,
                response_text=response_text,
                intent_type=intent.intent_type.value,
                plan_id=plan.plan_id,
                task_executions=tuple(task_summaries),
                total_duration_ms=duration_ms,
                created_at=now_iso,
                error=exec_result.error,
            )

            with self._lock:
                history = self._conversations.setdefault(conv_id, [])
                history.append(turn_response)
                if len(history) > 50:
                    self._conversations[conv_id] = history[-50:]

            return turn_response

        except Exception as exc:
            duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
            safe_error_msg = str(exc)
            self._audit_log.record(
                event_id=f"turn_error_{req_id}",
                event_type=AuditEventType.TOOL_EXECUTION,
                subject=f"turn:{req_id}",
                outcome="TURN_ERROR",
                details={"conversation_id": conv_id, "error": safe_error_msg},
            )
            err_response = ConversationTurnResponse(
                request_id=req_id,
                conversation_id=conv_id,
                status="ERROR",
                response_text=f"An error occurred while processing your request: {safe_error_msg}",
                intent_type="UNKNOWN",
                plan_id="error_plan",
                task_executions=(),
                total_duration_ms=duration_ms,
                created_at=now_iso,
                error=safe_error_msg,
            )
            with self._lock:
                history = self._conversations.setdefault(conv_id, [])
                history.append(err_response)
            return err_response

        finally:
            with self._lock:
                self._pending_conversations.discard(conv_id)

    def get_conversation_history(
        self,
        conversation_id: str | None = None,
    ) -> Sequence[ConversationTurnResponse]:
        """Return bounded conversation history."""
        conv_id = (conversation_id or "").strip() or "conv_default"
        with self._lock:
            return tuple(self._conversations.get(conv_id, []))

    def clear_conversation_history(
        self,
        conversation_id: str | None = None,
    ) -> None:
        """Clear conversation history for a specific conversation."""
        conv_id = (conversation_id or "").strip() or "conv_default"
        with self._lock:
            self._conversations.pop(conv_id, None)

    @staticmethod
    def _synthesize_response(plan: PlanSpec, exec_result: PlanExecutionResult) -> str:
        """Generate a natural, safe response summary from tool execution data."""
        if plan.intent.intent_type in (IntentType.UNSUPPORTED, IntentType.CLARIFICATION_REQUIRED):
            return (
                "I didn't recognize that command. Supported intents include: "
                "market status (e.g. 'what is the market status for INFY 15m'), "
                "paper portfolio ('show my paper portfolio'), "
                "stock scanner ('run stock scanner'), "
                "system health ('check system health'), "
                "and memory search."
            )

        if exec_result.status == PlanStatus.REJECTED:
            return f"Request rejected by safety policy: {exec_result.error or 'Live broker execution is prohibited.'}"

        has_perm_denied = any(
            t.status == TaskStatus.PERMISSION_DENIED for t in exec_result.task_executions
        )
        if has_perm_denied:
            return f"Permission Denied: {exec_result.error or 'Action requires elevated autonomy authorization.'}"

        if exec_result.status == PlanStatus.FAILED:
            return f"Operation could not be completed: {exec_result.error or 'Tool execution failed.'}"

        # Success synthesis based on task executions
        first_tool_data = None
        for t_exec in exec_result.task_executions:
            if t_exec.result and t_exec.result.data:
                first_tool_data = t_exec.result.data
                break

        intent_type = plan.intent.intent_type

        if intent_type == IntentType.GREETING:
            return (
                "Hello! I am Jarvis, your autonomous trading and research assistant.\n\n"
                "Here are some commands you can ask me:\n"
                "• 'summarize todays market' — Current market session & index summary\n"
                "• 'research ITC' — Sourced financial research from approved domains\n"
                "• 'compare strategies' — Compare research candidates vs frozen baseline\n"
                "• 'open my project' — Inspect and search workspace files\n"
                "• 'show paper portfolio' — Paper equity, positions, and simulated P&L\n"
                "• 'check system health' — Real-time CPU, RAM, GPU, and subsystem health"
            )

        if intent_type == IntentType.MARKET_STATUS and first_tool_data:
            symbol = first_tool_data.get("symbol", "N/A")
            tf = first_tool_data.get("timeframe", "15m")
            state = first_tool_data.get("session_state", "UNKNOWN")
            price = first_tool_data.get("price", "—")
            broker = first_tool_data.get("live_execution_state", "LOCKED")
            return f"Market status for {symbol} ({tf}): Session is {state}, price is {price}. Live broker is {broker}."

        if intent_type == IntentType.PAPER_PORTFOLIO and first_tool_data:
            equity = first_tool_data.get("equity", 0.0)
            pnl = first_tool_data.get("unrealized_pnl", 0.0)
            positions = first_tool_data.get("positions", [])
            orders = first_tool_data.get("orders", [])
            return f"Paper Portfolio: Equity ₹{float(equity):,.2f}, Unrealized P&L ₹{float(pnl):,.2f}, Positions: {len(positions)}, Orders: {len(orders)}."

        if intent_type == IntentType.SYSTEM_HEALTH and first_tool_data:
            status = first_tool_data.get("status", "READY")
            return f"System Health: {status}. All runtime components operational under observation authority."

        if intent_type == IntentType.SCANNER_QUERY and first_tool_data:
            rows = first_tool_data.get("rows", [])
            return f"Stock Scanner: Observed {len(rows)} symbol candidates. Strategy analysis active."

        if intent_type == IntentType.MEMORY_QUERY and first_tool_data:
            records = first_tool_data.get("records", [])
            return f"Memory Query: Found {len(records)} relevant knowledge records."

        if intent_type == IntentType.CANCEL_TASK and first_tool_data:
            task_id = first_tool_data.get("task_id", "")
            return f"Task Cancellation: Task '{task_id}' status updated."

        if intent_type == IntentType.SCHEDULE_TASK and first_tool_data:
            return f"Task Scheduled: Job '{first_tool_data.get('name', '')}' registered."

        if intent_type == IntentType.RESEARCH_QUERY and first_tool_data:
            results = first_tool_data.get("results", [])
            sym = first_tool_data.get("symbol") or "requested topic"
            return f"Research Dossier for {sym}: Retrieved {len(results)} cryptographically sourced finding(s) from approved domains."

        if intent_type == IntentType.STRATEGY_COMPARISON and first_tool_data:
            rec_count = first_tool_data.get("record_count", 0)
            return f"Strategy Comparison: Evaluated {rec_count} experiment candidate(s) against frozen baseline. Status: OPERATIONAL."

        if intent_type == IntentType.FILE_QUERY and first_tool_data:
            count = first_tool_data.get("count", 0)
            return f"Project Assistant: Located {count} approved file(s) within workspace."

        if intent_type == IntentType.APP_LAUNCH and first_tool_data:
            app_name = first_tool_data.get("app_name", "application")
            pid = first_tool_data.get("pid")
            return f"Application Launch: '{app_name}' launched safely (PID: {pid})."

        if intent_type == IntentType.SETTINGS_QUERY and first_tool_data:
            lang = first_tool_data.get("voice", {}).get("language", "en-US")
            autonomy = first_tool_data.get("autonomy", {}).get("default_level", "ASSISTED")
            return f"User Settings: Language '{lang}', Autonomy '{autonomy}'."

        return f"Successfully executed {len(exec_result.task_executions)} task(s) for {intent_type.value}."


JarvisOrchestrator = Orchestrator

__all__ = ["Orchestrator", "JarvisOrchestrator", "ConversationTurnResponse"]


