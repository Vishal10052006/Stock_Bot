"""Unit tests for Jarvis domain adapters connecting to STOCK_BOT engines."""

from __future__ import annotations

import pytest

from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditLog
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.tools import ToolRegistry, ToolStatus


def test_standard_tools_registration():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)

    register_standard_tools(registry)

    registered_names = {t.name for t in registry.list_tools()}
    assert "market_status_lookup" in registered_names
    assert "paper_portfolio_summary" in registered_names
    assert "system_health_check" in registered_names

    # All standard tools are read-only
    for tool in registry.list_tools():
        assert tool.tier == PermissionTier.READ_ONLY_OBSERVATION


def test_market_status_lookup_execution():
    registry = ToolRegistry()
    register_standard_tools(registry)

    res = registry.execute("market_status_lookup", {"symbol": "INFY", "timeframe": "15m"})
    assert res.status == ToolStatus.SUCCESS
    assert res.data["symbol"] == "INFY"
    assert res.data["timeframe"] == "15m"
    assert res.data["live_execution_state"] == "LOCKED"
    assert res.data["authority"] == "OBSERVATION_ONLY"


def test_paper_portfolio_summary_execution():
    registry = ToolRegistry()
    register_standard_tools(registry)

    res = registry.execute("paper_portfolio_summary", {"include_orders": True})
    assert res.status == ToolStatus.SUCCESS
    assert res.data["execution_state"] == "PAPER_ONLY"
    assert res.data["live_broker_connected"] is False
    assert "equity" in res.data
    assert "orders" in res.data


def test_system_health_check_execution():
    registry = ToolRegistry()
    register_standard_tools(registry)

    res = registry.execute("system_health_check", {})
    assert res.status == ToolStatus.SUCCESS
    assert res.data["status"] == "HEALTHY"
    assert res.data["broker_execution"] == "LOCKED"
    assert res.data["subsystems"]["jarvis_intelligence"] == "INITIALIZED"


def test_research_and_experiment_queries_execution(tmp_path):
    import json
    registry = ToolRegistry()
    register_standard_tools(registry)

    # 1. Research corpus query
    res = registry.execute("research_corpus_query", {"dataset_id": "NSE-ANNOUNCEMENTS"})
    assert res.status == ToolStatus.SUCCESS
    assert res.data["dataset_id"] == "NSE-ANNOUNCEMENTS"
    assert res.data["status"] == "AVAILABLE"
    assert res.data["authority"] == "OBSERVATION_ONLY"

    # With manifest file
    manifest_file = tmp_path / "manifest.json"
    manifest_file.write_text(json.dumps({"dataset_id": "NSE-ANNOUNCEMENTS", "version": "2026.01"}), encoding="utf-8")
    res_m = registry.execute("research_corpus_query", {"manifest_path": str(manifest_file)})
    assert res_m.status == ToolStatus.SUCCESS
    assert res_m.data["manifest_details"]["version"] == "2026.01"

    # 2. Experiment lineage query
    reg_file = tmp_path / "experiments.jsonl"
    res_e = registry.execute("experiment_lineage_query", {"registry_path": str(reg_file)})
    assert res_e.status == ToolStatus.SUCCESS
    assert res_e.data["status"] == "QUERY_COMPLETE"
    assert res_e.data["lineage_validation"] == "FAIL_CLOSED"
    assert res_e.data["live_trading_locked"] is True


