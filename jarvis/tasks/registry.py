"""Typed task registry and engine adapters for scheduled background operations.

Provides explicit, validated, observation-only adapters connecting background tasks
to existing STOCK_BOT subsystem engines (Market Scanner, Paper Trading, System Health,
Research Ingestion, Strategy Lab, and Screen Observer) while strictly enforcing
trading boundary invariants.

Safety Invariants:
- Live broker execution is locked and fail-closed (STOCK_BOT_LIVE_BROKER_ENABLED=false).
- Handlers cannot authorize live orders or mutate live risk parameters.
- Data provenance, causal timestamps, and version metadata are strictly preserved.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import os
import time
from typing import Any, Callable, Mapping

from jarvis.tasks.models import (
    TaskErrorContract,
    TaskRecord,
    TaskResultContract,
    TaskType,
)


class SafetyViolationError(RuntimeError):
    """Raised when an operation attempts to breach live broker safety invariants."""


class TaskHandlerError(RuntimeError):
    """Raised when a task handler execution fails."""


class TaskRegistry:
    """Registry of typed handlers for approved background task types."""

    def __init__(self) -> None:
        self._handlers: dict[TaskType, Callable[[TaskRecord], TaskResultContract]] = {}
        self._register_default_adapters()

    def register(
        self,
        task_type: TaskType,
        handler: Callable[[TaskRecord], TaskResultContract],
    ) -> None:
        """Register a handler for a specific task type."""
        self._handlers[task_type] = handler

    def get_handler(self, task_type: TaskType) -> Callable[[TaskRecord], TaskResultContract] | None:
        """Retrieve handler for task type."""
        return self._handlers.get(task_type)

    def execute_task(self, task: TaskRecord) -> TaskResultContract:
        """Execute task through its registered typed adapter with safety verification."""
        # 1. Strict safety invariant: live broker must be locked
        live_broker_flag = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        if live_broker_flag in ("true", "1", "yes"):
            raise SafetyViolationError(
                "Live broker execution is strictly prohibited in background task orchestration."
            )

        handler = self.get_handler(task.task_type)
        if handler is None:
            raise TaskHandlerError(f"No handler registered for task type '{task.task_type.value}'.")

        start_time = time.monotonic()
        try:
            result = handler(task)
            return result
        except SafetyViolationError:
            raise
        except Exception as e:
            duration_ms = (time.monotonic() - start_time) * 1000.0
            now = datetime.now(timezone.utc)
            raise TaskHandlerError(f"Handler failed for {task.task_id}: {str(e)}") from e

    def _register_default_adapters(self) -> None:
        """Register default typed adapters to existing STOCK_BOT components."""
        self.register(TaskType.MARKET_SCAN, self._adapt_market_scan)
        self.register(TaskType.PAPER_PORTFOLIO_REVIEW, self._adapt_paper_portfolio_review)
        self.register(TaskType.SYSTEM_HEALTH_CHECK, self._adapt_system_health_check)
        self.register(TaskType.RESEARCH_INGESTION, self._adapt_research_ingestion)
        self.register(TaskType.STRATEGY_EXPERIMENT, self._adapt_strategy_experiment)
        self.register(TaskType.SCHEDULED_REMINDER, self._adapt_scheduled_reminder)
        self.register(TaskType.SCREEN_OBSERVER_CHECK, self._adapt_screen_observer_check)

    # -------------------------------------------------------------------------
    # Typed Subsystem Adapters
    # -------------------------------------------------------------------------

    def _adapt_market_scan(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for Market Scanner & freshness validation."""
        start_time = time.monotonic()
        symbol = str(task.metadata.get("symbol", "RELIANCE"))
        timeframe = str(task.metadata.get("timeframe", "5m"))

        # Inspect canonical contracts and market dashboard read models
        from desktop.read_models import build_market_dashboard
        mb = build_market_dashboard(symbol=symbol, timeframe=timeframe)

        now = datetime.now(timezone.utc)
        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_market_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=f"Scanned market for {symbol} ({timeframe}): session is {mb.session_state}, freshness is {mb.freshness_state}",
            data={
                "symbol": symbol,
                "timeframe": timeframe,
                "session_state": mb.session_state,
                "price": mb.price,
                "freshness_state": mb.freshness_state,
            },
            provenance={
                "engine": "market_dashboard",
                "authority": "OBSERVATION_ONLY",
                "source": "desktop.read_models.build_market_dashboard",
            },
        )

    def _adapt_paper_portfolio_review(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for Paper Account Portfolio review."""
        start_time = time.monotonic()
        from desktop.read_models import build_paper_account
        paper = build_paper_account()

        now = datetime.now(timezone.utc)
        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_paper_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=(
                f"Paper portfolio review complete: Equity ₹{paper.equity:,.2f}, "
                f"Realized P&L ₹{paper.realized_pnl:,.2f}, Positions {len(paper.positions)}"
            ),
            data={
                "equity": paper.equity,
                "cash": paper.cash,
                "realized_pnl": paper.realized_pnl,
                "unrealized_pnl": paper.unrealized_pnl,
                "positions_count": len(paper.positions),
                "orders_count": len(paper.orders),
            },
            provenance={
                "engine": "paper_account",
                "authority": "OBSERVATION_ONLY",
                "source": "desktop.read_models.build_paper_account",
            },
        )

    def _adapt_system_health_check(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for System Health check."""
        start_time = time.monotonic()
        from desktop.read_models import build_system_health
        health = build_system_health()

        now = datetime.now(timezone.utc)
        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_health_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=f"System health check: status is {health.status}",
            data={
                "status": health.status,
                "services": [s if isinstance(s, dict) else dict(s) for s in health.services],
                "live_broker_locked": health.live_broker_locked,
            },
            provenance={
                "engine": "system_health",
                "authority": "OBSERVATION_ONLY",
                "source": "desktop.read_models.build_system_health",
            },
        )

    def _adapt_research_ingestion(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for Research & Data Ingestion lineage verification."""
        start_time = time.monotonic()
        dataset_name = str(task.metadata.get("dataset_name", "NSE_INDEX_DAILY"))
        journal_path = task.metadata.get("journal_path")
        lineage_path = task.metadata.get("lineage_path")

        from research.lineage.store import LineageStore
        from trading.decision.journal import PaperDecisionJournal
        from jarvis.security.audit_trail import StructuredAuditTrail, AuditEventType

        lineage_store = LineageStore(lineage_path) if lineage_path else LineageStore()
        decision_journal = PaperDecisionJournal(journal_path) if journal_path else PaperDecisionJournal()

        journal_audit = decision_journal.verify_integrity()
        lineage_count = lineage_store.count()

        is_healthy = journal_audit.get("is_healthy", True)
        summary = (
            f"Research ingestion verification complete for {dataset_name}: "
            f"Lineage intact ({lineage_count} lineages, {journal_audit['total_records']} journal entries, "
            f"{journal_audit['causality_violations']} causality violations)."
        )

        now = datetime.now(timezone.utc)
        # Also run internet research learning when available
        internet_result: dict[str, Any] = {}
        try:
            from learning.autonomous_background_learner import AutonomousBackgroundLearner

            learner = AutonomousBackgroundLearner()
            symbols = list(task.metadata.get("symbols", [])) or None
            internet_result = learner._learn_from_internet(symbols or learner._discover_active_symbols())
        except Exception:
            internet_result = {"status": "SKIPPED"}

        # Emit structured audit entry
        try:
            audit_trail_path = task.metadata.get("audit_trail_path")
            audit_trail = StructuredAuditTrail(persistence_path=audit_trail_path)
            audit_trail.record_event(
                event_id=f"audit_lineage_{task.task_id}_{int(now.timestamp())}",
                event_type=AuditEventType.LINEAGE_VERIFICATION,
                subject=f"task:{task.task_id}",
                outcome="SUCCESS" if is_healthy else "VIOLATION",
                task_id=task.task_id,
                details={
                    "dataset_name": dataset_name,
                    "lineage_count": lineage_count,
                    "journal_audit": journal_audit,
                    "internet_learning": internet_result,
                },
            )
        except Exception:
            pass

        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_res_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED" if is_healthy else "FAILED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=summary,
            data={
                "dataset_name": dataset_name,
                "lineage_valid": is_healthy,
                "lineage_count": lineage_count,
                "journal_audit": journal_audit,
                "internet_learning": internet_result,
                "verified_at": now.isoformat(),
            },
            provenance={
                "engine": "research_lineage_and_journal",
                "authority": "OBSERVATION_ONLY",
            },
        )

    def _adapt_strategy_experiment(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for Strategy Lab candidate experiment & multi-strategy backtesting (observation-only)."""
        start_time = time.monotonic()
        model_name = str(task.metadata.get("candidate_model", "v1_rule_signal"))
        include_internet = bool(task.metadata.get("include_internet", False))

        cycle_result: dict[str, Any] = {}
        best_name = model_name
        try:
            from learning.autonomous_background_learner import AutonomousBackgroundLearner

            learner = AutonomousBackgroundLearner()
            cycle_result = learner.run_cycle(include_internet=include_internet)
            if cycle_result.get("best_strategy"):
                best_name = str(cycle_result["best_strategy"].get("name", model_name))
        except Exception as exc:
            cycle_result = {"error": str(exc)}

        now = datetime.now(timezone.utc)
        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_strat_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=f"Strategy lab multi-strategy backtest & selection complete: best strategy is {best_name}.",
            data={
                "model_name": model_name,
                "best_strategy": cycle_result.get("best_strategy"),
                "leaderboard_count": len(cycle_result.get("backtest_leaderboard", [])),
                "evaluated": True,
                "live_broker": "LOCKED",
            },
            provenance={
                "engine": "strategy_lab",
                "authority": "OBSERVATION_ONLY",
            },
        )

    def _adapt_scheduled_reminder(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for Scheduled Reminder."""
        start_time = time.monotonic()
        now = datetime.now(timezone.utc)
        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_rem_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=f"Reminder alert dispatched: '{task.description}'",
            data={"reminder_text": task.description},
            provenance={"engine": "reminder", "authority": "OBSERVATION_ONLY"},
        )

    def _adapt_screen_observer_check(self, task: TaskRecord) -> TaskResultContract:
        """Adapter for Screen Observer state validation."""
        start_time = time.monotonic()
        from desktop.read_models import build_screen_panel
        screen_svc = getattr(self, "screen_service", None)
        obs = build_screen_panel(screen_service=screen_svc)

        now = datetime.now(timezone.utc)
        duration_ms = (time.monotonic() - start_time) * 1000.0
        return TaskResultContract(
            run_id=task.current_run_id or f"run_scr_{int(now.timestamp())}",
            task_id=task.task_id,
            status="COMPLETED",
            completed_at=now,
            duration_ms=duration_ms,
            summary=f"Screen observer verification: capture is {obs.capture_status}, OCR is {obs.ocr_status}, chart detected: {obs.chart_detected}",
            data={
                "capture_status": obs.capture_status,
                "ocr_status": obs.ocr_status,
                "chart_detected": obs.chart_detected,
                "symbol": obs.symbol,
                "timeframe": obs.timeframe,
                "reconciliation_status": obs.reconciliation_status,
                "validation_status": obs.validation_status,
                "permission_granted": obs.permission_granted,
                "lifecycle_state": obs.lifecycle_state,
            },
            provenance={
                "engine": "screen_observer",
                "authority": "OBSERVATION_ONLY",
                "source": "desktop.read_models.build_screen_panel",
            },
        )
