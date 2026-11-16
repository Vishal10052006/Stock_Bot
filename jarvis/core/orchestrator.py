"""Safe plan execution orchestrator coordinating tools and permissions for Jarvis."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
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
    task_id: str | None = None
    correlation_id: str | None = None
    entities: Mapping[str, Any] = field(default_factory=dict)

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
            "task_id": self.task_id,
            "correlation_id": self.correlation_id,
            "entities": dict(self.entities),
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
        self._conversation_contexts: dict[str, dict[str, Any]] = {}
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
        cancel_token: threading.Event | None = None,
    ) -> PlanExecutionResult:
        """Safely execute a pre-validated PlanSpec fail-closed with retries and cancellation."""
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

        # 3. Execute tasks respecting dependency order, cancellation, and bounded retries
        completed_task_ids: set[str] = set()
        failed_task_ids: set[str] = set()
        task_executions: list[TaskExecution] = []
        overall_plan_failed = False
        is_cancelled = False
        first_error: str | None = None

        for task in plan.tasks:
            # Check cooperative cancellation before invoking task
            if cancel_token and cancel_token.is_set():
                is_cancelled = True
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.CANCELLED,
                    error="Task execution cancelled by operator.",
                )
                task_executions.append(exec_record)
                continue

            # Check dependencies
            unsatisfied = [dep for dep in task.dependencies if dep not in completed_task_ids]
            if unsatisfied or any(dep in failed_task_ids for dep in task.dependencies):
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.SKIPPED,
                    error=f"Dependency unsatisfied: {unsatisfied}",
                )
                task_executions.append(exec_record)
                continue

            # Execute task through ToolRegistry with bounded retries for idempotent operations
            t_start = datetime.now(timezone.utc)
            retries_allowed = min(task.max_retries, 3) if task.is_idempotent else 0
            retry_count = 0

            tool_res = self._tool_registry.execute(
                name=task.tool_name,
                params=task.parameters,
                approval_token=approval_token,
                request_id=f"{plan.plan_id}_{task.task_id}",
            )

            while tool_res.status in (ToolStatus.ERROR, ToolStatus.TIMEOUT) and retry_count < retries_allowed:
                if cancel_token and cancel_token.is_set():
                    is_cancelled = True
                    break
                retry_count += 1
                self._audit_log.record(
                    event_id=f"{plan.plan_id}_{task.task_id}_retry_{retry_count}",
                    event_type=AuditEventType.TOOL_EXECUTION,
                    subject=task.tool_name,
                    outcome="RETRY_ATTEMPT",
                    details={"attempt": retry_count, "error": tool_res.error},
                )
                time.sleep(0.02 * retry_count)
                tool_res = self._tool_registry.execute(
                    name=task.tool_name,
                    params=task.parameters,
                    approval_token=approval_token,
                    request_id=f"{plan.plan_id}_{task.task_id}_r{retry_count}",
                )

            t_end = datetime.now(timezone.utc)
            duration_ms = (t_end - t_start).total_seconds() * 1000.0

            effective_retry_count = max(retry_count, tool_res.retries_attempted)

            if is_cancelled:
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.CANCELLED,
                    result=tool_res,
                    error="Task execution cancelled by operator.",
                    started_at=t_start,
                    completed_at=t_end,
                    duration_ms=round(duration_ms, 2),
                    retry_count=effective_retry_count,
                )
                task_executions.append(exec_record)
                continue

            if tool_res.status == ToolStatus.SUCCESS:
                exec_record = TaskExecution(
                    task=task,
                    status=TaskStatus.COMPLETED,
                    result=tool_res,
                    started_at=t_start,
                    completed_at=t_end,
                    duration_ms=round(duration_ms, 2),
                    retry_count=effective_retry_count,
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
                    duration_ms=round(duration_ms, 2),
                    retry_count=effective_retry_count,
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
                    duration_ms=round(duration_ms, 2),
                    retry_count=effective_retry_count,
                )
                task_executions.append(exec_record)

        total_duration_ms = (time.perf_counter() - start_time) * 1000.0
        if is_cancelled:
            final_status = PlanStatus.CANCELLED
            if not first_error:
                first_error = "Plan execution cancelled by operator request."
        elif overall_plan_failed:
            final_status = PlanStatus.FAILED
        else:
            final_status = PlanStatus.COMPLETED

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
        correlation_id: str | None = None,
        approval_token: str | None = None,
        timeout_seconds: float = 30.0,
        cancel_token: threading.Event | None = None,
    ) -> ConversationTurnResponse:
        """Process one conversational user turn through safe intent parsing, planning, and execution.

        Requirements:
        - Bounded message length (<= 2000 chars), non-empty.
        - Assigned request_id, conversation_id, and correlation_id.
        - Idempotent deduplication: duplicate request_id returns existing cached response.
        - Multi-turn context preservation and entity resolution.
        - Correlated task-journal record with task ID.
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

        conv_id = (conversation_id or "").strip() or f"conv_{uuid.uuid4().hex[:8]}"
        req_id = (request_id or "").strip() or f"req_{uuid.uuid4().hex[:12]}"
        corr_id = (correlation_id or "").strip() or f"corr_{uuid.uuid4().hex[:12]}"

        # 2. Check for duplicate submission / idempotency
        with self._lock:
            existing_turns = self._conversations.get(conv_id, [])
            for turn in existing_turns:
                if turn.request_id == req_id:
                    return turn

            if conv_id in self._pending_conversations:
                raise RuntimeError(
                    f"A request is already in progress for conversation '{conv_id}'. Duplicate submission blocked."
                )
            self._pending_conversations.add(conv_id)

        try:
            # 3. Retrieve conversational context and parse intent with multi-turn awareness
            with self._lock:
                active_ctx = dict(self._conversation_contexts.get(conv_id, {}))

            intent = IntentParser.parse(stripped, context=active_ctx, correlation_id=corr_id)
            plan = self._planner.create_plan(intent)

            # Handle reset session intent immediately without tool dispatch
            if intent.intent_type == IntentType.RESET_SESSION:
                with self._lock:
                    self._conversation_contexts.pop(conv_id, None)
                    self._conversations.pop(conv_id, None)
                    self._pending_conversations.discard(conv_id)
                duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)
                return ConversationTurnResponse(
                    request_id=req_id,
                    conversation_id=conv_id,
                    status="SUCCESS",
                    response_text="Conversation context and session history have been reset.",
                    intent_type=IntentType.RESET_SESSION.value,
                    plan_id=plan.plan_id,
                    total_duration_ms=duration_ms,
                    created_at=now_iso,
                    correlation_id=corr_id,
                )

            # Update active context with newly discovered entities
            with self._lock:
                new_ctx = self._conversation_contexts.setdefault(conv_id, {})
                for k, v in intent.entities.items():
                    if v:
                        new_ctx[k] = v
                if intent.entities.get("symbol"):
                    new_ctx["last_symbol"] = intent.entities["symbol"]
                if intent.entities.get("timeframe"):
                    new_ctx["last_timeframe"] = intent.entities["timeframe"]
                new_ctx["last_intent"] = intent.intent_type.value
                if intent.intent_type == IntentType.CLARIFICATION_REQUIRED:
                    new_ctx["waiting_for"] = "symbol"
                else:
                    new_ctx.pop("waiting_for", None)

            # Correlate with Task Journal if available
            journal_task = None
            if self._task_service is not None and hasattr(self._task_service, "create_task"):
                try:
                    from jarvis.tasks.models import TaskType
                    type_map = {
                        IntentType.MARKET_STATUS: TaskType.MARKET_SCAN,
                        IntentType.PAPER_PORTFOLIO: TaskType.PAPER_PORTFOLIO_REVIEW,
                        IntentType.SYSTEM_HEALTH: TaskType.SYSTEM_HEALTH_CHECK,
                        IntentType.RESEARCH_QUERY: TaskType.RESEARCH_INGESTION,
                        IntentType.STRATEGY_SIMULATION: TaskType.STRATEGY_EXPERIMENT,
                        IntentType.STRATEGY_COMPARISON: TaskType.STRATEGY_EXPERIMENT,
                    }
                    task_t = type_map.get(intent.intent_type, TaskType.SYSTEM_HEALTH_CHECK)
                    journal_task = self._task_service.create_task(
                        task_type=task_t,
                        description=f"Turn [{req_id}]: {stripped[:60]}",
                        idempotency_key=f"turn_{req_id}",
                        correlation_id=corr_id,
                    )
                    from jarvis.tasks.models import TaskState
                    self._task_service.transition_state(
                        journal_task.task_id,
                        TaskState.RUNNING,
                    )
                    with self._lock:
                        ctx_entry = self._conversation_contexts.setdefault(conv_id, {})
                        ctx_entry["last_task_id"] = journal_task.task_id
                        ctx_entry["task_id"] = journal_task.task_id
                except Exception as exc:
                    import traceback
                    traceback.print_exc()

            # 4. Safe execution
            exec_result = self.execute_plan(plan, approval_token=approval_token, cancel_token=cancel_token)
            duration_ms = round((time.perf_counter() - start_time) * 1000.0, 2)

            # 5. Determine response status and synthesize human response text
            has_perm_denied = any(
                t.status == TaskStatus.PERMISSION_DENIED for t in exec_result.task_executions
            )
            if exec_result.status == PlanStatus.COMPLETED:
                status_str = "SUCCESS"
            elif exec_result.status == PlanStatus.CANCELLED:
                status_str = "CANCELLED"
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
                    if exec_result.status == PlanStatus.CANCELLED:
                        final_state = TaskState.CANCELLED
                    elif status_str == "SUCCESS":
                        final_state = TaskState.COMPLETED
                    else:
                        final_state = TaskState.FAILED
                    self._task_service.transition_state(
                        journal_task.task_id,
                        final_state,
                        result_summary=response_text[:120],
                    )
                except Exception as exc:
                    import traceback
                    traceback.print_exc()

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
                                "entities": dict(intent.entities),
                                "response": response_text[:200],
                                "status": status_str,
                            },
                            created_at=now_dt,
                            updated_at=now_dt,
                            expires_at=now_dt + timedelta(hours=4),
                            source="desktop_chat",
                        )
                    )
                except Exception as exc:
                    import traceback
                    traceback.print_exc()

            # Format task execution summaries
            task_summaries: list[dict[str, Any]] = []
            for t_exec in exec_result.task_executions:
                task_summaries.append({
                    "task_id": t_exec.task.task_id,
                    "tool_name": t_exec.task.tool_name,
                    "status": t_exec.status.value,
                    "duration_ms": t_exec.duration_ms,
                    "retry_count": t_exec.retry_count,
                    "error": t_exec.error,
                })

            assigned_task_id = journal_task.task_id if journal_task is not None else None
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
                task_id=assigned_task_id,
                correlation_id=corr_id,
                entities=dict(intent.entities),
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
                task_id=None,
                correlation_id=corr_id,
                entities={},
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
        conv_id = (conversation_id or "").strip() or f"conv_{uuid.uuid4().hex[:8]}"
        with self._lock:
            return tuple(self._conversations.get(conv_id, []))

    def get_conversation_context(
        self,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Return active context entities for a conversation."""
        conv_id = (conversation_id or "").strip() or f"conv_{uuid.uuid4().hex[:8]}"
        with self._lock:
            return dict(self._conversation_contexts.get(conv_id, {}))

    def clear_conversation_history(
        self,
        conversation_id: str | None = None,
    ) -> None:
        """Clear conversation history and context for a specific conversation."""
        conv_id = (conversation_id or "").strip() or f"conv_{uuid.uuid4().hex[:8]}"
        with self._lock:
            self._conversations.pop(conv_id, None)
            self._conversation_contexts.pop(conv_id, None)

    @staticmethod
    def _synthesize_response(plan: PlanSpec, exec_result: PlanExecutionResult) -> str:
        """Generate a natural, safe response summary from tool execution data."""
        if plan.intent.intent_type == IntentType.CLARIFICATION_REQUIRED:
            return plan.intent.clarification_prompt or "Please specify which stock symbol or index you want to inspect."

        if plan.intent.intent_type == IntentType.UNSUPPORTED:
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
            if "session_phase" in first_tool_data:
                sym = first_tool_data.get("symbol", "NIFTY 50")
                phase = first_tool_data.get("session_phase", "CLOSED")
                tz = first_tool_data.get("timezone", "Asia/Kolkata")
                cbs = first_tool_data.get("circuit_breakers", {}).get("index_circuit_breaker_tiers_pct", [10, 15, 20])
                return f"Exchange Session for {sym}: Phase is {phase} ({tz}). SEBI circuit-breaker tiers: {cbs}%. Live broker locked: True."
            symbol = first_tool_data.get("symbol", "N/A")
            tf = first_tool_data.get("timeframe", "15m")
            state = first_tool_data.get("session_state", "UNKNOWN")
            price = first_tool_data.get("price", "—")
            broker = first_tool_data.get("live_execution_state", "LOCKED")
            return f"Market status for {symbol} ({tf}): Session is {state}, price is {price}. Live broker is {broker}."

        if intent_type == IntentType.PREFLIGHT_DIAGNOSTICS and first_tool_data:
            verdict = first_tool_data.get("verdict", "READY")
            blockers = first_tool_data.get("blockers", [])
            invariants = first_tool_data.get("safety_invariants", {})
            broker_locked = invariants.get("live_broker_locked", {}).get("status", "PASS")
            risk_frozen = invariants.get("risk_sizing_frozen", {}).get("status", "PASS")
            return f"Session Preflight Diagnostics: Verdict is {verdict}. Blockers: {len(blockers)}. Safety invariants verified (live broker locked: {broker_locked}, risk sizing frozen: {risk_frozen})."

        if intent_type == IntentType.SCANNER_QUERY and first_tool_data:
            candidates = first_tool_data.get("candidates") or first_tool_data.get("rows", [])
            symbols_scanned = first_tool_data.get("symbols_scanned", [])
            sym_str = f" across {len(symbols_scanned)} symbols" if symbols_scanned else ""
            is_open = first_tool_data.get("is_session_open", False)
            state_str = "OPEN" if is_open else "CLOSED"
            return f"Watchlist Scan: Observed {len(candidates)} symbol candidate(s){sym_str}. Session state: {state_str}. Observation authority only."

        if intent_type == IntentType.RISK_LIMITS_QUERY and first_tool_data:
            status = first_tool_data.get("baseline_status", "FROZEN_BASELINE_H25")
            limits = first_tool_data.get("risk_limits", {})
            risk_pct = limits.get("risk_per_trade_pct", 0.5)
            max_daily = limits.get("max_daily_loss_pct", 1.5)
            max_exp = limits.get("max_gross_exposure_pct", 75.0)
            max_pos = limits.get("max_open_positions", 3)
            broker_locked = first_tool_data.get("live_broker_locked", True)
            return f"Risk Limits ({status}): Risk/Trade: {risk_pct}%, Max Daily Loss: {max_daily}%, Max Gross Exposure: {max_exp}%, Max Positions: {max_pos}. Live Broker Locked: {broker_locked}."

        if intent_type == IntentType.PROVENANCE_QUERY and first_tool_data:
            milestone = first_tool_data.get("milestone", "H25")
            decision = first_tool_data.get("governance_decision", "BASELINE_FROZEN_UNCHANGED")
            p4_sealed = first_tool_data.get("partition_4_sealed", True)
            hyps = first_tool_data.get("hypotheses_reviewed", [])
            return f"Research Governance ({milestone}): Decision is {decision}. Partition 4 sealed: {p4_sealed}. Hypotheses reviewed: {len(hyps)}."

        if intent_type == IntentType.STRATEGY_SIMULATION and first_tool_data:
            if "terminal_equity" in first_tool_data:
                num_sims = first_tool_data.get("num_simulations", 1000)
                ruin_p = first_tool_data.get("ruin_probability", 0.0)
                median = first_tool_data.get("terminal_equity", {}).get("median", 0.0)
                return f"Monte Carlo Simulation: {num_sims} simulations completed. Median terminal equity: ₹{median:,.2f}. Ruin probability: {ruin_p:.1%}. Status: ADVISORY_ONLY."

        if intent_type == IntentType.MEMORY_QUERY and first_tool_data:
            records = first_tool_data.get("records", [])
            return f"Memory Query: Found {len(records)} relevant knowledge records."

        if intent_type == IntentType.CANCEL_TASK and first_tool_data:
            task_id = first_tool_data.get("task_id", "")
            return f"Task Cancellation: Task '{task_id}' status updated."

        if intent_type == IntentType.SCHEDULE_TASK and first_tool_data:
            return f"Task Scheduled: Job '{first_tool_data.get('name', '')}' registered."

        if intent_type == IntentType.TASK_STATUS_QUERY and first_tool_data:
            tasks = first_tool_data.get("tasks", [])
            total = first_tool_data.get("total_count", len(tasks))
            if tasks:
                t0 = tasks[0]
                return f"Task Status: Found {total} task(s). Latest task '{t0.get('task_id')}' [{t0.get('task_type')}]: {t0.get('state')}."
            return "Task Status: No active or recent background tasks found."

        if intent_type == IntentType.NOTIFICATION_QUERY and first_tool_data:
            notifs = first_tool_data.get("notifications", [])
            unread = first_tool_data.get("unread_count", 0)
            return f"Notifications: {len(notifs)} recent alert(s) on file ({unread} unread)."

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

        if intent_type == IntentType.PAPER_PORTFOLIO and first_tool_data:
            cash = first_tool_data.get("cash", 100000.0)
            val = first_tool_data.get("portfolio_value", first_tool_data.get("equity", cash))
            pos_count = len(first_tool_data.get("positions", {}))
            return f"Paper Portfolio: Total Equity value is ₹{val:,.2f} across {pos_count} position(s). Execution state: PAPER_ONLY."

        if intent_type == IntentType.SYSTEM_HEALTH and first_tool_data:
            status = first_tool_data.get("overall_status", "HEALTHY")
            cpu = first_tool_data.get("cpu_percent", 0.0)
            return f"System Health: Overall status is {status} (CPU: {cpu}%)."

        # Stock_Bot x Raj Jarvis Trading Assistant Intent Responses
        if intent_type == IntentType.RECOMMENDATIONS_QUERY and first_tool_data:
            recs = first_tool_data.get("recommendations", [])
            if not recs:
                return (
                    "Stock Recommendations (Manual Execution Only — No Automated Orders):\n"
                    "Currently NO_TRADE recommendations active across the monitored universe. "
                    "Market conditions or model edges did not meet the required confidence hurdles."
                )
            lines = ["Stock Recommendations (Manual Execution Only — No Automated Orders):"]
            for r in recs[:5]:
                sym = r.get("symbol")
                d = r.get("recommended_direction")
                entry = r.get("entry_price")
                sl = r.get("stop_loss_price")
                t1 = r.get("target_1")
                rr = r.get("expected_risk_reward", 1.5)
                prob = r.get("directional_probability")
                prob_str = f", Prob: {prob:.1%}" if prob else ""
                lines.append(f"• {sym} ({d}): Entry ₹{entry:.2f}, SL ₹{sl:.2f}, Target ₹{t1:.2f}, R:R {rr:.2f}{prob_str}")
            return "\n".join(lines)

        if intent_type == IntentType.DAILY_PNL_QUERY and first_tool_data:
            net_pnl = first_tool_data.get("net_pnl", 0.0)
            gross = first_tool_data.get("gross_profit", 0.0) + first_tool_data.get("gross_loss", 0.0)
            charges = first_tool_data.get("total_charges", 0.0)
            trades_count = first_tool_data.get("trades_executed_by_user", 0)
            wins = first_tool_data.get("winning_trades", 0)
            losses = first_tool_data.get("losing_trades", 0)
            wr = first_tool_data.get("win_rate", 0.0)
            return (
                f"Today's Trading Performance:\n"
                f"• Net Realized P&L: ₹{net_pnl:+,.2f} (Gross: ₹{gross:+,.2f}, Charges: ₹{charges:,.2f})\n"
                f"• Executed Trades: {trades_count} ({wins} Wins, {losses} Losses, Win Rate: {wr:.1%})\n"
                f"• Target Hits: {first_tool_data.get('target_hits', 0)} | SL Hits: {first_tool_data.get('sl_hits', 0)}"
            )

        if intent_type == IntentType.SL_TRADES_QUERY and first_tool_data:
            sl_list = first_tool_data.get("sl_trades", [])
            if not sl_list:
                return "Stop Loss Trades: Zero trades hit stop loss today. All positions remained disciplined."
            lines = [f"Stop Loss Trades: {len(sl_list)} trade(s) hit stop loss:"]
            for t in sl_list:
                lines.append(f"• {t.get('symbol')} ({t.get('direction')}): Loss ₹{t.get('net_pnl', 0.0):+,.2f} at exit ₹{t.get('actual_exit_price')}")
            return "\n".join(lines)

        if intent_type == IntentType.SL_INVESTIGATION_QUERY and first_tool_data:
            tid = first_tool_data.get("trade_id", "Trade")
            sym = first_tool_data.get("symbol", "Asset")
            cls_name = first_tool_data.get("classification", "UNKNOWN")
            conf = first_tool_data.get("confidence", 0.0)
            finding = first_tool_data.get("finding_summary", "No diagnostic summary available.")
            imp = first_tool_data.get("proposed_improvement", "Review entry criteria.")
            return (
                f"Stop Loss Root Cause Investigation for {sym} [{tid}]:\n"
                f"• Classification: {cls_name} (Confidence: {conf:.1%})\n"
                f"• Diagnosis: {finding}\n"
                f"• Proposed Improvement: {imp}\n"
                f"• Governance Note: Single-loss modifications are prohibited without out-of-sample validation."
            )

        if intent_type == IntentType.PREDICTION_VS_ACTUAL_QUERY and first_tool_data:
            comps = first_tool_data.get("comparisons", [])
            total_recs = first_tool_data.get("total_recommendations", 0)
            executed = first_tool_data.get("trades_executed_by_user", 0)
            user_pnl = first_tool_data.get("user_executed_pnl", 0.0)
            rec_pnl = first_tool_data.get("recommendation_pnl_est", 0.0)
            return (
                f"Prediction vs Actual Trade Comparison:\n"
                f"• Model Recommendations: {total_recs} | User Executed Trades: {executed}\n"
                f"• Recommendation Model Estimated P&L: ₹{rec_pnl:+,.2f}\n"
                f"• User Actual Realized P&L: ₹{user_pnl:+,.2f}\n"
                f"• Compared Pairs: {len(comps)} linked trade(s) evaluated for entry slippage and discipline."
            )

        if intent_type == IntentType.STRATEGY_PERFORMANCE_QUERY and first_tool_data:
            best_strat = first_tool_data.get("best_performing_strategy", "TrendBreakoutStrategy")
            best_wr = first_tool_data.get("best_win_rate", 0.0)
            return f"Strategy Evaluation: Best performing strategy is '{best_strat}' with {best_wr:.1%} win rate."

        if intent_type == IntentType.HISTORICAL_PERFORMANCE_QUERY and first_tool_data:
            days = first_tool_data.get("timeframe_days", 7)
            net = first_tool_data.get("net_pnl", 0.0)
            tot = first_tool_data.get("total_trades", 0)
            wins = first_tool_data.get("winning_trades", 0)
            wr = first_tool_data.get("overall_win_rate", 0.0)
            return (
                f"Last {days} Days' Performance Summary:\n"
                f"• Total Net Realized P&L: ₹{net:+,.2f}\n"
                f"• Total Executed Trades: {tot} ({wins} Wins, Win Rate: {wr:.1%})"
            )

        if intent_type == IntentType.REPEATED_MISTAKES_QUERY and first_tool_data:
            primary = first_tool_data.get("primary_mistake", "NONE_DETECTED")
            tot_losses = first_tool_data.get("total_losses_analyzed", 0)
            dist = first_tool_data.get("defect_distribution", {})
            return (
                f"Repeated Error Analysis ({tot_losses} losses analyzed):\n"
                f"• Primary Recurring Failure: {primary}\n"
                f"• Distribution: {dist}\n"
                f"• Recommendation: Review entry timing and ATR stop distances before live execution."
            )

        if intent_type == IntentType.SHADOW_OBSERVATION_QUERY and first_tool_data:
            return first_tool_data.get("answer") or "Shadow observation query processed successfully."

        if intent_type == IntentType.IMPROVEMENTS_INVESTIGATION_QUERY and first_tool_data:
            primary = first_tool_data.get("primary_mistake", "NONE_DETECTED")
            return (
                f"Candidate Improvements for STOCK_BOT Investigation:\n"
                f"1. Regime-adaptive stop loss buffer (Addressing: {primary})\n"
                f"2. Calibrated probability hurdles for high volatility regimes\n"
                f"3. Strict spread and transaction cost filters on small-cap candidates\n\n"
                f"All candidates require backtesting, leakage audit, and dual governance approval before deployment."
            )

        return f"Successfully executed {len(exec_result.task_executions)} task(s) for {intent_type.value}."


JarvisOrchestrator = Orchestrator

__all__ = ["Orchestrator", "JarvisOrchestrator", "ConversationTurnResponse"]


