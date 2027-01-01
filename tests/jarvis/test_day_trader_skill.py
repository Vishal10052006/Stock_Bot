"""Unit and integration tests for JARVIS Day-Trader Skill Adapter."""

from __future__ import annotations

import math
from pathlib import Path
import pytest

from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.audit import AuditLog
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.tools import ToolRegistry, ToolStatus
from jarvis.skills.day_trader import (
    DEFAULT_WATCHLIST,
    DayTraderSkillAdapter,
    _clean_symbol,
    _resolve_watchlist,
    register_day_trader_tools,
)


@pytest.fixture
def registry() -> ToolRegistry:
    """Create a clean ToolRegistry with read-only permission manager."""
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
    reg = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_day_trader_tools(reg)
    return reg


def test_tool_registration(registry: ToolRegistry):
    """Verify all 6 Day-Trader tools are properly registered with read-only tiers."""
    expected_tools = {
        "day_trader_preflight_diagnostics",
        "day_trader_scan_watchlist",
        "day_trader_session_status",
        "day_trader_risk_limits",
        "day_trader_monte_carlo_simulation",
        "day_trader_provenance_query",
    }
    registered = {t.name for t in registry.list_tools()}
    assert expected_tools.issubset(registered), f"Missing tools: {expected_tools - registered}"

    for name in expected_tools:
        tool_def = registry.get(name)
        assert tool_def.tier == PermissionTier.READ_ONLY_OBSERVATION
        assert tool_def.is_idempotent is True
        assert tool_def.description != ""


def test_register_all_roadmap_tools_includes_day_trader():
    """Verify register_all_roadmap_tools includes the Day-Trader tools."""
    reg = ToolRegistry()
    register_all_roadmap_tools(reg)
    assert reg.has("day_trader_preflight_diagnostics")
    assert reg.has("day_trader_scan_watchlist")
    assert reg.has("day_trader_session_status")
    assert reg.has("day_trader_risk_limits")
    assert reg.has("day_trader_monte_carlo_simulation")
    assert reg.has("day_trader_provenance_query")


def test_symbol_cleaning_and_resolution():
    """Test symbol normalization and watchlist resolution."""
    assert _clean_symbol("reliance") == "RELIANCE"
    assert _clean_symbol(" TCS ") == "TCS"
    with pytest.raises(ValueError, match="Symbol must not be empty"):
        _clean_symbol("   ")
    with pytest.raises(ValueError, match="Symbol must be a string"):
        _clean_symbol(123)

    # Resolution from tuple/list
    assert _resolve_watchlist(["tcs", "infy"]) == ("TCS", "INFY")
    # Resolution from comma-separated string
    assert _resolve_watchlist("infy, hdfcbank ") == ("INFY", "HDFCBANK")


def test_preflight_diagnostics_execution(registry: ToolRegistry):
    """Test execution of day_trader_preflight_diagnostics."""
    res = registry.execute("day_trader_preflight_diagnostics", {})
    assert res.status == ToolStatus.SUCCESS
    data = res.data
    assert "verdict" in data
    assert "safety_invariants" in data
    assert "exchange_calendar" in data
    assert data["authority"] == "OBSERVATION_ONLY"
    assert data["runtime_mode"] == "RESEARCH_AND_PAPER"

    invariants = data["safety_invariants"]
    assert invariants.get("live_broker_locked", {}).get("status") == "PASS"
    assert invariants.get("risk_sizing_frozen", {}).get("status") == "PASS"


def test_scan_watchlist_execution(registry: ToolRegistry):
    """Test execution of day_trader_scan_watchlist with defaults and custom parameters."""
    res = registry.execute("day_trader_scan_watchlist", {})
    assert res.status == ToolStatus.SUCCESS
    data = res.data
    assert data["timeframe"] == "5m"
    assert data["symbols_count"] > 0
    assert data["authority"] == "OBSERVATION_ONLY"
    assert len(data["candidates"]) == data["symbols_count"]
    for c in data["candidates"]:
        assert c["status"] in {"SCANNED", "ERROR"}
        assert c["authority"] == "OBSERVATION_ONLY"

    # Custom symbols and timeframe
    res_custom = registry.execute(
        "day_trader_scan_watchlist",
        {"symbols": ["TCS", "INFY"], "timeframe": "15m"},
    )
    assert res_custom.status == ToolStatus.SUCCESS
    assert res_custom.data["timeframe"] == "15m"
    assert res_custom.data["symbols_count"] == 2
    assert [c["symbol"] for c in res_custom.data["candidates"]] == ["TCS", "INFY"]


def test_session_status_execution(registry: ToolRegistry):
    """Test execution of day_trader_session_status for NSE schedule in Asia/Kolkata."""
    res = registry.execute("day_trader_session_status", {"symbol": "NIFTY 50"})
    assert res.status == ToolStatus.SUCCESS
    data = res.data
    assert data["symbol"] == "NIFTY 50"
    assert data["timezone"] == "Asia/Kolkata"
    assert "session_phase" in data
    assert data["regular_hours"] == {"open": "09:15:00", "close": "15:30:00"}
    assert data["live_broker_enabled"] is False
    assert data["authority"] == "OBSERVATION_ONLY"
    assert "circuit_breakers" in data
    assert data["circuit_breakers"]["index_circuit_breaker_tiers_pct"] == [10.0, 15.0, 20.0]


def test_risk_limits_execution(registry: ToolRegistry):
    """Test execution of day_trader_risk_limits verifying frozen baseline settings."""
    res = registry.execute("day_trader_risk_limits", {})
    assert res.status == ToolStatus.SUCCESS
    data = res.data
    assert data["baseline_status"] == "FROZEN_BASELINE_H25"
    assert data["live_broker_locked"] is True
    assert data["live_broker_enabled"] is False

    limits = data["risk_limits"]
    assert limits["allow_resize"] is False
    assert limits["risk_per_trade_fraction"] == 0.005
    assert limits["risk_per_trade_pct"] == 0.5
    assert limits["max_daily_loss_fraction"] == 0.015
    assert limits["max_daily_loss_pct"] == 1.5
    assert limits["max_gross_exposure_fraction"] == 0.75
    assert limits["max_open_positions"] == 3
    assert limits["max_trades_per_day"] == 5
    assert limits["target_multiple_r"] == 1.5


def test_monte_carlo_simulation_execution(registry: ToolRegistry):
    """Test execution of deterministic Monte Carlo trade sequence simulation."""
    sample_returns = [0.015, -0.008, 0.021, -0.012, 0.005, -0.003, 0.018, -0.009]
    res = registry.execute(
        "day_trader_monte_carlo_simulation",
        {
            "returns": sample_returns,
            "num_simulations": 500,
            "random_seed": 12345,
            "initial_equity": 100_000.0,
            "ruin_threshold": 0.5,
        },
    )
    assert res.status == ToolStatus.SUCCESS
    data = res.data
    assert data["status"] == "COMPLETED"
    assert data["sample_size"] == len(sample_returns)
    assert data["num_simulations"] == 500
    assert 0.0 <= data["ruin_probability"] <= 1.0
    assert "terminal_equity" in data
    assert "max_drawdown" in data
    assert data["authority"] == "ADVISORY_ANALYTICS"

    # Determinism check with same seed
    res2 = registry.execute(
        "day_trader_monte_carlo_simulation",
        {
            "returns": sample_returns,
            "num_simulations": 500,
            "random_seed": 12345,
            "initial_equity": 100_000.0,
            "ruin_threshold": 0.5,
        },
    )
    assert res2.data["ruin_probability"] == data["ruin_probability"]
    assert res2.data["terminal_equity"]["median"] == data["terminal_equity"]["median"]


def test_monte_carlo_validation_errors(registry: ToolRegistry):
    """Test error handling and validation for invalid Monte Carlo inputs."""
    # Empty returns
    res1 = registry.execute("day_trader_monte_carlo_simulation", {"returns": []})
    assert res1.status == ToolStatus.ERROR
    assert "At least 2 trade returns" in str(res1.error)

    # Returns with NaN
    res2 = registry.execute("day_trader_monte_carlo_simulation", {"returns": [0.01, float("nan")]})
    assert res2.status == ToolStatus.ERROR
    assert "finite" in str(res2.error)

    # Returns with non-numeric entry
    res3 = registry.execute("day_trader_monte_carlo_simulation", {"returns": [0.01, "invalid_number"]})
    assert res3.status == ToolStatus.ERROR
    assert "numeric" in str(res3.error)

    # Out of bounds simulation count
    res4 = registry.execute(
        "day_trader_monte_carlo_simulation",
        {"returns": [0.01, -0.01], "num_simulations": 5},
    )
    assert res4.status == ToolStatus.ERROR
    assert "num_simulations must be between" in str(res4.error)

    # Non-positive initial equity
    res5 = registry.execute(
        "day_trader_monte_carlo_simulation",
        {"returns": [0.01, -0.01], "initial_equity": -100.0},
    )
    assert res5.status == ToolStatus.ERROR
    assert "initial_equity must be positive" in str(res5.error)


def test_provenance_query_execution(registry: ToolRegistry):
    """Test execution of day_trader_provenance_query against canonical H25 governance artifacts."""
    res = registry.execute("day_trader_provenance_query", {})
    assert res.status == ToolStatus.SUCCESS
    data = res.data
    assert data["status"] == "AVAILABLE"
    assert data["milestone"] == "H25"
    assert data["governance_decision"] == "BASELINE_FROZEN_UNCHANGED"
    assert data["partition_4_sealed"] is True
    assert data["holdout_leakage_events"] == 0
    assert "hypotheses_reviewed" in data
    assert any(h.get("milestone") == "H21" for h in data["hypotheses_reviewed"])
    assert any(h.get("milestone") == "H22" for h in data["hypotheses_reviewed"])
    assert any(h.get("milestone") == "H23" for h in data["hypotheses_reviewed"])
    assert any(h.get("milestone") == "H24" for h in data["hypotheses_reviewed"])
    assert len(data["prerequisites_for_future_unfreeze"]) > 0

    # Filtered by specific hypothesis
    res_h21 = registry.execute("day_trader_provenance_query", {"hypothesis_id": "H21"})
    assert res_h21.status == ToolStatus.SUCCESS
    assert len(res_h21.data["hypotheses_reviewed"]) == 1
    assert res_h21.data["hypotheses_reviewed"][0]["milestone"] == "H21"


def test_provenance_query_missing_directory(registry: ToolRegistry, tmp_path: Path):
    """Test graceful handling when governance directory does not exist."""
    res = registry.execute(
        "day_trader_provenance_query",
        {"governance_dir": str(tmp_path / "nonexistent")},
    )
    assert res.status == ToolStatus.SUCCESS
    assert res.data["status"] == "NOT_FOUND"
