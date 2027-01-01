"""Deterministic task planner and dependency validator for Jarvis."""

from __future__ import annotations

import hashlib
import time
from typing import Sequence

from .intents import IntentType, ParsedIntent
from .plan_models import PlanSpec, PlanStatus, TaskSpec
from .tools import ToolNotFoundError, ToolRegistry, ToolValidationError


class PlanValidationError(ValueError):
    """Raised when an execution plan violates dependency, task count, or validation rules."""


class Planner:
    """Creates inspectable, bounded task execution plans from parsed intents."""

    MAX_TASKS = 10

    def __init__(self, tool_registry: ToolRegistry) -> None:
        self._tool_registry = tool_registry

    def create_plan(self, intent: ParsedIntent, plan_id: str | None = None) -> PlanSpec:
        """Create a validated execution plan from a parsed intent."""
        pid = plan_id or f"plan_{int(time.time() * 1000)}"

        # 1. Prohibited intents fail closed immediately
        if intent.is_prohibited or intent.intent_type == IntentType.PROHIBITED_ACTION:
            return PlanSpec(
                plan_id=pid,
                intent=intent,
                tasks=(),
                status=PlanStatus.REJECTED,
                rejection_reason=intent.prohibition_reason or "Prohibited action rejected by policy.",
            )

        # 2. Non-actionable or ambiguous intents produce rejected plan
        if not intent.is_actionable or intent.intent_type in (
            IntentType.CLARIFICATION_REQUIRED,
            IntentType.UNSUPPORTED,
        ):
            return PlanSpec(
                plan_id=pid,
                intent=intent,
                tasks=(),
                status=PlanStatus.REJECTED,
                rejection_reason=intent.clarification_prompt or "Clarification required or unsupported intent.",
            )

        # 3. Build tasks corresponding to supported intents
        tasks: list[TaskSpec] = []
        if intent.intent_type == IntentType.GREETING:
            # Greetings do not require tool invocation
            pass

        elif intent.intent_type == IntentType.MARKET_STATUS:
            use_session_tool = bool(intent.entities.get("session_status_query")) and self._tool_registry.has("day_trader_session_status")
            tool_name = "day_trader_session_status" if use_session_tool else "market_status_lookup"
            tool = self._get_tool_or_reject(tool_name)
            if tool_name == "day_trader_session_status":
                params = {"symbol": intent.entities.get("symbol", "NIFTY 50")}
            else:
                params = {
                    "symbol": intent.entities.get("symbol", "NIFTY 50"),
                    "timeframe": intent.entities.get("timeframe", "5m"),
                }
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_market_status",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.PAPER_PORTFOLIO:
            tool = self._get_tool_or_reject("paper_portfolio_summary")
            params = {
                "include_orders": intent.entities.get("include_orders", False),
            }
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_paper_portfolio",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.SYSTEM_HEALTH:
            tool = self._get_tool_or_reject("system_health_check")
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_system_health",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.RESEARCH_QUERY:
            tool_name = "browser_research_query" if self._tool_registry.has("browser_research_query") else "research_corpus_query"
            tool = self._get_tool_or_reject(tool_name)
            if tool_name == "browser_research_query":
                params = {
                    "topic": f"Research {intent.entities.get('symbol', 'NIFTY 50')}",
                    "symbol": intent.entities.get("symbol", "NIFTY 50"),
                    "max_results": 5,
                }
            else:
                params = {
                    "dataset_id": f"RESEARCH-{intent.entities.get('symbol', 'NIFTY 50')}",
                    "manifest_path": "",
                }
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_research_query",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.STRATEGY_COMPARISON:
            tool = self._get_tool_or_reject("experiment_lineage_query")
            clean_params = self._tool_registry.validate_parameters(tool, {"experiment_id": "", "registry_path": ""})
            tasks.append(
                TaskSpec(
                    task_id="task_strategy_comparison",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.FILE_QUERY:
            tool = self._get_tool_or_reject("project_file_search")
            clean_params = self._tool_registry.validate_parameters(tool, {"pattern": "*", "max_results": 20})
            tasks.append(
                TaskSpec(
                    task_id="task_file_search",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.APP_LAUNCH:
            tool = self._get_tool_or_reject("system_app_launch")
            clean_params = self._tool_registry.validate_parameters(
                tool,
                {"app_name": intent.entities.get("app_name", "code"), "args": []},
            )
            tasks.append(
                TaskSpec(
                    task_id="task_app_launch",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.SETTINGS_QUERY:
            tool = self._get_tool_or_reject("preferences_query")
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_preferences_query",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.CANCEL_TASK:
            target_task_id = intent.entities.get("task_id")
            if not target_task_id:
                return PlanSpec(
                    plan_id=pid,
                    intent=intent,
                    tasks=(),
                    status=PlanStatus.REJECTED,
                    rejection_reason="Please specify the task ID to cancel (e.g. 'cancel task task_123').",
                )
            tool = self._get_tool_or_reject("task_cancel")
            clean_params = self._tool_registry.validate_parameters(
                tool,
                {"task_id": target_task_id, "reason": "Operator requested cancellation via chat"},
            )
            tasks.append(
                TaskSpec(
                    task_id=f"task_cancel_{target_task_id}",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=0,
                )
            )

        elif intent.intent_type == IntentType.TASK_STATUS_QUERY:
            tool = self._get_tool_or_reject("task_status_query")
            clean_params = self._tool_registry.validate_parameters(
                tool,
                {"task_id": intent.entities.get("task_id", ""), "limit": 10},
            )
            tasks.append(
                TaskSpec(
                    task_id="task_query_status",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.MEMORY_QUERY:
            tool = self._get_tool_or_reject("memory_query")
            clean_params = self._tool_registry.validate_parameters(
                tool,
                {"query": intent.entities.get("query", "context"), "category": "", "limit": 5},
            )
            tasks.append(
                TaskSpec(
                    task_id="task_query_memory",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.RECOMMENDATIONS_QUERY:
            tool = self._get_tool_or_reject("trading_get_recommendations")
            params = {}
            if intent.entities.get("symbol"):
                params["symbol"] = intent.entities["symbol"]
            if intent.entities.get("direction"):
                params["direction"] = intent.entities["direction"]
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_trading_recommendations",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.DAILY_PNL_QUERY:
            tool = self._get_tool_or_reject("trading_get_daily_pnl")
            params = {}
            if intent.entities.get("date"):
                params["date"] = intent.entities["date"]
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_trading_daily_pnl",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.SL_TRADES_QUERY:
            tool = self._get_tool_or_reject("trading_get_sl_trades")
            params = {}
            if intent.entities.get("date"):
                params["date"] = intent.entities["date"]
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_trading_sl_trades",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.SL_INVESTIGATION_QUERY:
            tool = self._get_tool_or_reject("trading_investigate_sl")
            trade_id = intent.entities.get("trade_id") or "TRD-001"
            clean_params = self._tool_registry.validate_parameters(tool, {"trade_id": trade_id})
            tasks.append(
                TaskSpec(
                    task_id="task_trading_investigate_sl",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.PREDICTION_VS_ACTUAL_QUERY:
            tool = self._get_tool_or_reject("trading_compare_predictions")
            params = {}
            if intent.entities.get("date"):
                params["date"] = intent.entities["date"]
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_trading_compare_predictions",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.STRATEGY_PERFORMANCE_QUERY:
            tool = self._get_tool_or_reject("trading_get_strategy_performance")
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_trading_strategy_performance",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.HISTORICAL_PERFORMANCE_QUERY:
            tool = self._get_tool_or_reject("trading_get_historical_performance")
            days = intent.entities.get("days", 7)
            clean_params = self._tool_registry.validate_parameters(tool, {"days": days})
            tasks.append(
                TaskSpec(
                    task_id="task_trading_historical_performance",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.REPEATED_MISTAKES_QUERY:
            tool = self._get_tool_or_reject("trading_get_repeated_mistakes")
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_trading_repeated_mistakes",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.IMPROVEMENTS_INVESTIGATION_QUERY:
            tool = self._get_tool_or_reject("trading_get_repeated_mistakes")
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_trading_improvements_investigation",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.SHADOW_OBSERVATION_QUERY:
            tool = self._get_tool_or_reject("trading_answer_shadow_query")
            params = {"query": intent.entities.get("query", intent.raw_text)}
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_trading_shadow_query",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=2 if tool.is_idempotent else 0,
                )
            )

        elif intent.intent_type == IntentType.NOTIFICATION_QUERY:
            tool = self._get_tool_or_reject("notification_query")
            clean_params = self._tool_registry.validate_parameters(
                tool,
                {"limit": intent.entities.get("limit", 10), "unread_only": intent.entities.get("unread_only", False)},
            )
            tasks.append(
                TaskSpec(
                    task_id="task_query_notifications",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.PREFLIGHT_DIAGNOSTICS:
            tool_name = "day_trader_preflight_diagnostics" if self._tool_registry.has("day_trader_preflight_diagnostics") else "system_health_check"
            tool = self._get_tool_or_reject(tool_name)
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_preflight_diagnostics",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.SCANNER_QUERY:
            tool_name = "day_trader_scan_watchlist" if self._tool_registry.has("day_trader_scan_watchlist") else "market_status_lookup"
            tool = self._get_tool_or_reject(tool_name)
            sym = intent.entities.get("symbol")
            symbols_list = [sym] if sym else None
            tf = intent.entities.get("timeframe", "5m")
            if tool_name == "day_trader_scan_watchlist":
                params = {"symbols": symbols_list, "timeframe": tf}
            else:
                params = {"symbol": sym or "NIFTY 50", "timeframe": tf}
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_scan_watchlist",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.RISK_LIMITS_QUERY:
            tool = self._get_tool_or_reject("day_trader_risk_limits")
            clean_params = self._tool_registry.validate_parameters(tool, {})
            tasks.append(
                TaskSpec(
                    task_id="task_risk_limits",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.PROVENANCE_QUERY:
            tool = self._get_tool_or_reject("day_trader_provenance_query")
            hyp_id = intent.entities.get("hypothesis_id", "")
            clean_params = self._tool_registry.validate_parameters(tool, {"hypothesis_id": hyp_id, "governance_dir": ""})
            tasks.append(
                TaskSpec(
                    task_id="task_provenance_query",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.STRATEGY_SIMULATION:
            if self._tool_registry.has("day_trader_monte_carlo_simulation"):
                tool = self._get_tool_or_reject("day_trader_monte_carlo_simulation")
                sample_returns = intent.entities.get(
                    "returns", [0.015, -0.008, 0.021, -0.012, 0.005, -0.003, 0.018, -0.009]
                )
                params = {
                    "returns": sample_returns,
                    "num_simulations": intent.entities.get("num_simulations", 1000),
                    "random_seed": intent.entities.get("random_seed", 42),
                    "initial_equity": intent.entities.get("initial_equity", 100_000.0),
                    "ruin_threshold": intent.entities.get("ruin_threshold", 0.5),
                }
            else:
                tool = self._get_tool_or_reject("experiment_lineage_query")
                params = {"experiment_id": "", "registry_path": ""}
            clean_params = self._tool_registry.validate_parameters(tool, params)
            tasks.append(
                TaskSpec(
                    task_id="task_strategy_simulation",
                    tool_name=tool.name,
                    parameters=clean_params,
                    required_tier=tool.tier,
                    is_idempotent=tool.is_idempotent,
                    timeout_seconds=tool.timeout_seconds,
                    max_retries=1,
                )
            )

        elif intent.intent_type == IntentType.RESET_SESSION:
            # Session reset is handled directly in orchestrator, no tool task required
            pass

        else:
            return PlanSpec(
                plan_id=pid,
                intent=intent,
                tasks=(),
                status=PlanStatus.REJECTED,
                rejection_reason=f"No execution mapping exists for intent {intent.intent_type.value}.",
            )

        # 4. Construct and validate plan
        plan = PlanSpec(
            plan_id=pid,
            intent=intent,
            tasks=tuple(tasks),
            status=PlanStatus.VALIDATED,
        )
        self.validate_plan(plan)
        return plan

    def validate_plan(self, plan: PlanSpec) -> None:
        """Validate structural integrity, task bounds, dependencies, and arguments."""
        if plan.status == PlanStatus.REJECTED:
            return

        # Check task bounds
        if len(plan.tasks) > self.MAX_TASKS:
            raise PlanValidationError(
                f"Plan exceeds maximum allowed tasks: {len(plan.tasks)} > {self.MAX_TASKS}"
            )

        task_ids = set()
        for task in plan.tasks:
            # Check duplicate task IDs
            if task.task_id in task_ids:
                raise PlanValidationError(f"Duplicate task_id '{task.task_id}' in plan.")
            task_ids.add(task.task_id)

            # Check tool exists
            try:
                tool = self._tool_registry.get(task.tool_name)
            except ToolNotFoundError:
                raise PlanValidationError(f"Task '{task.task_id}' references unknown tool '{task.tool_name}'.")

            # Check tier matches
            if task.required_tier != tool.tier:
                raise PlanValidationError(
                    f"Task '{task.task_id}' required_tier '{task.required_tier.value}' does not match registered tool tier '{tool.tier.value}'."
                )

            # Validate parameters
            try:
                self._tool_registry.validate_parameters(tool, task.parameters)
            except ToolValidationError as e:
                raise PlanValidationError(f"Task '{task.task_id}' parameter error: {str(e)}")

        # Check dependencies and cycles
        self._validate_dependencies(plan.tasks)

    @staticmethod
    def _validate_dependencies(tasks: Sequence[TaskSpec]) -> None:
        """Ensure all dependencies exist and graph has no cycles."""
        task_map = {t.task_id: t for t in tasks}

        for task in tasks:
            for dep_id in task.dependencies:
                if dep_id not in task_map:
                    raise PlanValidationError(
                        f"Task '{task.task_id}' has missing dependency '{dep_id}'."
                    )
                if dep_id == task.task_id:
                    raise PlanValidationError(
                        f"Task '{task.task_id}' depends on itself."
                    )

        # Topological sort cycle check (Kahn's algorithm)
        in_degree = {t.task_id: 0 for t in tasks}
        adj: dict[str, list[str]] = {t.task_id: [] for t in tasks}

        for task in tasks:
            for dep_id in task.dependencies:
                adj[dep_id].append(task.task_id)
                in_degree[task.task_id] += 1

        queue = [tid for tid, deg in in_degree.items() if deg == 0]
        visited_count = 0

        while queue:
            curr = queue.pop(0)
            visited_count += 1
            for neighbor in adj[curr]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if visited_count != len(tasks):
            raise PlanValidationError("Cycle detected in task dependencies.")

    def _get_tool_or_reject(self, name: str):
        try:
            return self._tool_registry.get(name)
        except ToolNotFoundError:
            raise PlanValidationError(f"Required tool '{name}' is not registered.")

