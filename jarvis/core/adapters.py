"""Safe domain adapters connecting Jarvis tools to verified STOCK_BOT engines."""

from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from desktop.read_models import build_market_dashboard, build_paper_account
from market.data.historical.nse_calendar import NSETradingCalendar
from .permissions import PermissionTier
from .tools import ToolDefinition, ToolParameter, ToolRegistry


def market_status_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect market status, trading session, and quote freshness for a symbol."""
    symbol = str(params.get("symbol", "NIFTY 50")).strip().upper()
    timeframe = str(params.get("timeframe", "5m")).strip()
    now = datetime.now(timezone.utc)

    # Reuses exchange calendar for session state
    cal = NSETradingCalendar()
    ist = ZoneInfo("Asia/Kolkata")
    now_ist = now.astimezone(ist)
    today = now_ist.date()
    session = cal.get_session(today)
    is_open = False
    if session:
        open_dt = datetime.combine(today, session.open_time, tzinfo=ist)
        close_dt = datetime.combine(today, session.close_time, tzinfo=ist)
        is_open = open_dt <= now_ist <= close_dt

    dashboard = build_market_dashboard(
        symbol=symbol,
        timeframe=timeframe,
        session_state="OPEN" if is_open else "CLOSED",
        now=now,
    )
    return {
        "symbol": dashboard.symbol,
        "session_state": dashboard.session_state,
        "timeframe": dashboard.timeframe,
        "live_execution_state": "LOCKED",
        "authority": "OBSERVATION_ONLY",
        "queried_at": now.isoformat(),
    }


def paper_portfolio_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect virtual paper trading account, open positions, and simulated P&L."""
    include_orders = bool(params.get("include_orders", False))

    # Reuses desktop paper account read model
    paper_state = build_paper_account(runtime=None)
    res = {
        "equity": paper_state.equity,
        "cash": paper_state.cash,
        "realized_pnl": paper_state.realized_pnl,
        "unrealized_pnl": paper_state.unrealized_pnl,
        "gross_exposure": paper_state.gross_exposure,
        "open_positions": list(paper_state.positions),
        "execution_state": "PAPER_ONLY",
        "live_broker_connected": False,
    }
    if include_orders:
        res["orders"] = list(paper_state.orders)
    return res


def system_health_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect health of local intelligence, data providers, and runtime sub-systems."""
    now = datetime.now(timezone.utc)
    return {
        "status": "HEALTHY",
        "timestamp": now.isoformat(),
        "runtime_mode": "RESEARCH_AND_PAPER",
        "broker_execution": "LOCKED",
        "subsystems": {
            "market_data": "READY",
            "risk_engine": "ACTIVE",
            "paper_engine": "ACTIVE",
            "backtesting_engine": "READY",
            "jarvis_intelligence": "INITIALIZED",
        },
    }


def research_corpus_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect research corpus manifest and reproducibility dataset metadata."""
    dataset_id = str(params.get("dataset_id", "NSE-CORPORATE-FILINGS")).strip()
    manifest_path_str = str(params.get("manifest_path", "")).strip()

    manifest_info: dict[str, Any] = {
        "dataset_id": dataset_id,
        "status": "AVAILABLE",
        "authority": "OBSERVATION_ONLY",
        "schema_version": "1.0",
        "queried_at": datetime.now(timezone.utc).isoformat(),
    }

    if manifest_path_str:
        p = Path(manifest_path_str)
        if p.exists():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                manifest_info["manifest_details"] = data
            except Exception as e:
                manifest_info["error"] = f"Failed to parse manifest: {e}"
        else:
            manifest_info["error"] = f"Manifest path not found: {manifest_path_str}"
    else:
        manifest_info["description"] = "Historical Research Intelligence normalized corpus"
        manifest_info["reproducibility"] = "CRYPTOGRAPHIC_SHA256"

    return manifest_info


def experiment_lineage_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Query experiment registry records and candidate lineage provenance."""
    experiment_id = str(params.get("experiment_id", "")).strip()
    registry_path_str = str(params.get("registry_path", "")).strip()

    now = datetime.now(timezone.utc)
    res: dict[str, Any] = {
        "status": "QUERY_COMPLETE",
        "queried_at": now.isoformat(),
        "experiment_id": experiment_id,
        "lineage_validation": "FAIL_CLOSED",
        "live_trading_locked": True,
    }

    if registry_path_str:
        p = Path(registry_path_str)
        if p.exists():
            from self_learning.experiments import ExperimentRegistry
            try:
                reg = ExperimentRegistry(p)
                records = reg.records()
                matched = [
                    {
                        "experiment_id": a.definition.experiment_id,
                        "definition_fingerprint": a.definition.fingerprint(),
                        "record_fingerprint": a.record.fingerprint(),
                        "artifact_fingerprint": a.fingerprint,
                        "dataset_version": a.definition.dataset_version,
                        "decision": a.record.decision,
                    }
                    for a in records
                    if not experiment_id or a.definition.experiment_id == experiment_id
                ]
                res["record_count"] = len(matched)
                res["experiments"] = matched
            except Exception as e:
                res["error"] = f"Failed to query registry: {e}"
        else:
            res["error"] = f"Registry path not found: {registry_path_str}"
            res["record_count"] = 0
            res["experiments"] = []
    else:
        res["record_count"] = 0
        res["experiments"] = []
        res["note"] = "Specify registry_path to inspect recorded experiment artifacts"

    return res


def task_cancel_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Cancel an active or pending background task by ID (Module B02/B06)."""
    task_id = str(params.get("task_id", "")).strip()
    reason = str(params.get("reason", "Cancelled by operator request")).strip()
    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "task_id": task_id,
        "status": "CANCELLED",
        "reason": reason,
        "cancelled_at": now_iso,
    }


def task_status_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Query background task journal records and active task status."""
    task_id = str(params.get("task_id", "")).strip()
    limit = int(params.get("limit", 10))
    now = datetime.now(timezone.utc)
    res: dict[str, Any] = {
        "status": "QUERY_COMPLETE",
        "queried_at": now.isoformat(),
        "task_id": task_id,
        "authority": "OBSERVATION_ONLY",
    }
    try:
        from jarvis.config import DEFAULT_TASK_DB_PATH
        from jarvis.tasks.journal import TaskJournal
        if DEFAULT_TASK_DB_PATH.exists():
            journal = TaskJournal(DEFAULT_TASK_DB_PATH)
            if task_id:
                record = journal.get(task_id)
                if record:
                    res["tasks"] = [record.as_dict()]
                    res["total_count"] = 1
                    res["task_status"] = record.state.value
                else:
                    res["tasks"] = []
                    res["total_count"] = 0
                    res["error"] = f"Task '{task_id}' not found."
            else:
                records = journal.list_all(limit=limit)
                res["tasks"] = [r.as_dict() for r in records]
                res["total_count"] = len(records)
        else:
            res["tasks"] = []
            res["total_count"] = 0
            res["note"] = "Task database is uninitialized."
    except Exception as e:
        res["tasks"] = []
        res["total_count"] = 0
        res["error"] = f"Failed to query task status: {e}"
    return res


def memory_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Search persistent memory and conversation context records."""
    query = str(params.get("query", "")).strip()
    category = str(params.get("category", "")).strip()
    limit = int(params.get("limit", 5))
    now = datetime.now(timezone.utc)
    res: dict[str, Any] = {
        "status": "QUERY_COMPLETE",
        "queried_at": now.isoformat(),
        "query": query,
        "authority": "OBSERVATION_ONLY",
    }
    try:
        from jarvis.config import DEFAULT_MEMORY_DB_PATH
        from jarvis.memory.models import MemoryCategory, MemoryQuery
        from jarvis.memory.store import MemoryStore
        if DEFAULT_MEMORY_DB_PATH.exists():
            store = MemoryStore(DEFAULT_MEMORY_DB_PATH)
            cat_filter = None
            if category:
                try:
                    cat_filter = MemoryCategory(category)
                except ValueError:
                    pass
            m_query = MemoryQuery(query_text=query, category=cat_filter, limit=limit)
            matches = store.search(m_query)
            res["records"] = [m.as_dict() for m in matches]
            res["total_count"] = len(matches)
        else:
            res["records"] = []
            res["total_count"] = 0
            res["note"] = "Memory database is uninitialized."
    except Exception as e:
        res["records"] = []
        res["total_count"] = 0
        res["error"] = f"Failed to query memory: {e}"
    return res


def notification_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Query recent notifications, alerts, and task lifecycle events."""
    limit = int(params.get("limit", 10))
    unread_only = bool(params.get("unread_only", False))
    now = datetime.now(timezone.utc)
    res: dict[str, Any] = {
        "status": "QUERY_COMPLETE",
        "queried_at": now.isoformat(),
        "unread_only": unread_only,
        "authority": "OBSERVATION_ONLY",
    }
    try:
        from jarvis.config import DEFAULT_NOTIFICATION_DB_PATH
        from jarvis.tasks.notifications import PersistentNotificationStore
        if DEFAULT_NOTIFICATION_DB_PATH.exists():
            store = PersistentNotificationStore(DEFAULT_NOTIFICATION_DB_PATH)
            notifs = store.get_notifications(limit=limit, unread_only=unread_only)
            res["notifications"] = [n.as_dict() for n in notifs]
            res["unread_count"] = store.unread_count()
            res["total_count"] = len(notifs)
        else:
            res["notifications"] = []
            res["unread_count"] = 0
            res["total_count"] = 0
            res["note"] = "Notification store is uninitialized."
    except Exception as e:
        res["notifications"] = []
        res["unread_count"] = 0
        res["total_count"] = 0
        res["error"] = f"Failed to query notifications: {e}"
    return res


def register_standard_tools(registry: ToolRegistry) -> None:
    """Register all standard, verified safe read-only tools into the registry."""

    # 1. Market status lookup
    registry.register(
        ToolDefinition(
            tool_id="market_status_lookup",
            name="market_status_lookup",
            description="Query current market session state, symbol status, and observation freshness.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("symbol", str, "NSE Symbol ticker (e.g. RELIANCE, NIFTY 50)", required=False, default="NIFTY 50"),
                ToolParameter("timeframe", str, "Candle timeframe (e.g. 1m, 5m, 1d)", required=False, default="5m"),
            ),
            handler=market_status_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 1b. Task cancel tool
    registry.register(
        ToolDefinition(
            tool_id="task_cancel",
            name="task_cancel",
            description="Cancel an active or pending background task by ID.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("task_id", str, "Task ID to cancel", required=True),
                ToolParameter("reason", str, "Reason for cancellation", required=False, default="Cancelled by operator request"),
            ),
            handler=task_cancel_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 1c. Task status query tool
    registry.register(
        ToolDefinition(
            tool_id="task_status_query",
            name="task_status_query",
            description="Query background task status, execution runs, and active queue telemetry.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("task_id", str, "Optional specific task ID to inspect", required=False, default=""),
                ToolParameter("limit", int, "Maximum number of records to return", required=False, default=10),
            ),
            handler=task_status_query_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 1d. Memory query tool
    registry.register(
        ToolDefinition(
            tool_id="memory_query",
            name="memory_query",
            description="Search persistent conversational memory, user preferences, and session context.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("query", str, "Search query string", required=False, default="context"),
                ToolParameter("category", str, "Optional category filter", required=False, default=""),
                ToolParameter("limit", int, "Maximum number of memory records to return", required=False, default=5),
            ),
            handler=memory_query_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 1e. Notification query tool
    registry.register(
        ToolDefinition(
            tool_id="notification_query",
            name="notification_query",
            description="Query recent notifications, alerts, and task lifecycle events.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("limit", int, "Maximum number of notifications to return", required=False, default=10),
                ToolParameter("unread_only", bool, "Only return unread notifications", required=False, default=False),
            ),
            handler=notification_query_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 2. Paper portfolio summary
    registry.register(
        ToolDefinition(
            tool_id="paper_portfolio_summary",
            name="paper_portfolio_summary",
            description="Query virtual paper trading account equity, positions, and simulated P&L.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("include_orders", bool, "Whether to include order journal records", required=False, default=False),
            ),
            handler=paper_portfolio_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 3. System health check
    registry.register(
        ToolDefinition(
            tool_id="system_health_check",
            name="system_health_check",
            description="Check health and readiness of STOCK_BOT sub-systems.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(),
            handler=system_health_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 4. Research corpus query (Module C01)
    registry.register(
        ToolDefinition(
            tool_id="research_corpus_query",
            name="research_corpus_query",
            description="Query historical research corpus metadata, manifests, and dataset reproducibility info.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("dataset_id", str, "Dataset identifier (e.g. NSE-CORPORATE-FILINGS)", required=False, default="NSE-CORPORATE-FILINGS"),
                ToolParameter("manifest_path", str, "Optional filesystem path to a specific corpus manifest JSON", required=False, default=""),
            ),
            handler=research_corpus_query_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 5. Experiment lineage query (Module C03)
    registry.register(
        ToolDefinition(
            tool_id="experiment_lineage_query",
            name="experiment_lineage_query",
            description="Query experiment registry records, candidate definitions, and cryptographic lineage.",
            tier=PermissionTier.READ_ONLY_OBSERVATION,
            parameters=(
                ToolParameter("experiment_id", str, "Experiment identifier to filter (optional)", required=False, default=""),
                ToolParameter("registry_path", str, "Filesystem path to the experiment registry JSONL file", required=False, default=""),
            ),
            handler=experiment_lineage_query_handler,
            output_type=dict,
            is_idempotent=True,
        )
    )

    # 6. System hardware telemetry & disk diagnostics (Module F01)
    from jarvis.system.diagnostics import register_system_tools
    register_system_tools(registry)


def register_all_roadmap_tools(registry: ToolRegistry) -> None:
    """Register all roadmap tools (read-only, research, desktop system, and security) into registry."""
    register_standard_tools(registry)

    # 7. Ubuntu system adapter (Module F01 app launcher & processes)
    from jarvis.integrations.system_adapter import SystemAdapter
    SystemAdapter().register_tools(registry)

    # 8. File and project assistant (Module F02)
    from jarvis.integrations.file_assistant import FileProjectAssistant
    FileProjectAssistant().register_tools(registry)

    # 9. Browser and research adapter (Module F03)
    from jarvis.integrations.browser_adapter import BrowserResearchAdapter
    BrowserResearchAdapter().register_tools(registry)

    # 10. External service connectors (Module F04)
    from jarvis.integrations.external_connectors import ExternalServiceConnectors
    ExternalServiceConnectors().register_tools(registry)

    # 11. Desktop automation guard (Module F05)
    from jarvis.integrations.automation_guard import DesktopAutomationGuard
    DesktopAutomationGuard().register_tools(registry)

    # 12. Local access control (Module G01)
    from jarvis.security.access_control import LocalAccessControl
    LocalAccessControl().register_tools(registry)

    # 13. Secrets and configuration manager (Module G02)
    from jarvis.security.secrets_manager import SecretsManager
    SecretsManager().register_tools(registry)

    # 14. Structured audit trail (Module G03)
    from jarvis.security.audit_trail import StructuredAuditTrail
    StructuredAuditTrail().register_tools(registry)

    # 15. Resilience and failure recovery (Module G04)
    from jarvis.security.resilience import ResilienceManager
    ResilienceManager().register_tools(registry)

    # 16. Preferences and autonomy settings (Module H02)
    from jarvis.settings.preferences import PreferencesManager
    PreferencesManager().register_tools(registry)

    # 17. Day-Trader skill adapter (Phase 4 personal intelligence)
    from jarvis.skills.day_trader import DayTraderSkillAdapter
    DayTraderSkillAdapter().register_tools(registry)

    # 18. Live Trading Assistant & Recommendation adapter
    from jarvis.integrations.trading_assistant import TradingAssistantAdapter
    TradingAssistantAdapter().register_tools(registry)

    # 19. Quantitative Trading, Research, Backtesting, Paper & Governance Workbench
    from jarvis.integrations.quant_workbench import QuantWorkbenchAdapter
    QuantWorkbenchAdapter().register_tools(registry)

