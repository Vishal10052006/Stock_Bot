"""Unit and safety tests for TS-05 & TS-09: Task registry, engine adapters, and fail-closed safety."""

from __future__ import annotations

from datetime import datetime, timezone
import os
import pytest

from jarvis.tasks.models import TaskRecord, TaskState, TaskType
from jarvis.tasks.registry import SafetyViolationError, TaskHandlerError, TaskRegistry


def test_registry_executes_allowlisted_operations():
    registry = TaskRegistry()
    now = datetime.now(timezone.utc)

    # 1. MARKET_SCAN
    t_market = TaskRecord("t_reg_1", TaskType.MARKET_SCAN, "Scan ITC", TaskState.RUNNING, now, now, metadata={"symbol": "ITC", "timeframe": "5m"})
    res_market = registry.execute_task(t_market)
    assert res_market.status == "COMPLETED"
    assert res_market.provenance["authority"] == "OBSERVATION_ONLY"

    # 2. PAPER_PORTFOLIO_REVIEW
    t_paper = TaskRecord("t_reg_2", TaskType.PAPER_PORTFOLIO_REVIEW, "Review portfolio", TaskState.RUNNING, now, now)
    res_paper = registry.execute_task(t_paper)
    assert res_paper.status == "COMPLETED"
    assert "positions_count" in res_paper.data

    # 3. SYSTEM_HEALTH_CHECK
    t_health = TaskRecord("t_reg_3", TaskType.SYSTEM_HEALTH_CHECK, "Health check", TaskState.RUNNING, now, now)
    res_health = registry.execute_task(t_health)
    assert res_health.status == "COMPLETED"
    assert "status" in res_health.data

    # 4. RESEARCH_INGESTION
    t_res = TaskRecord("t_reg_4", TaskType.RESEARCH_INGESTION, "Check research", TaskState.RUNNING, now, now)
    res_res = registry.execute_task(t_res)
    assert res_res.status == "COMPLETED"
    assert res_res.data["lineage_valid"] is True

    # 5. STRATEGY_EXPERIMENT
    t_strat = TaskRecord("t_reg_5", TaskType.STRATEGY_EXPERIMENT, "Strategy test", TaskState.RUNNING, now, now)
    res_strat = registry.execute_task(t_strat)
    assert res_strat.status == "COMPLETED"
    assert res_strat.data["live_broker"] == "LOCKED"

    # 6. SCREEN_OBSERVER_CHECK
    t_screen = TaskRecord("t_reg_6", TaskType.SCREEN_OBSERVER_CHECK, "Observer test", TaskState.RUNNING, now, now)
    res_screen = registry.execute_task(t_screen)
    assert res_screen.status == "COMPLETED"


def test_fail_closed_live_broker_protection(monkeypatch):
    registry = TaskRegistry()
    now = datetime.now(timezone.utc)
    t = TaskRecord("t_safe_1", TaskType.MARKET_SCAN, "Scan", TaskState.RUNNING, now, now)

    # When live broker is asserted to be enabled, any background task execution must FAIL-CLOSED immediately!
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(SafetyViolationError, match="strictly prohibited"):
        registry.execute_task(t)
