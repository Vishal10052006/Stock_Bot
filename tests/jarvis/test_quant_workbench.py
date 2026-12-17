"""Tests for Maahi Quantitative Trading, Research, Backtesting, Paper & Governance Workbench."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jarvis.core.adapters import register_all_roadmap_tools
from jarvis.core.permissions import PermissionManager, SecurityViolationError
from jarvis.core.tools import ToolRegistry, ToolStatus
from jarvis.integrations.quant_workbench import QuantWorkbenchAdapter


EXPECTED_WORKBENCH_TOOLS = [
    "stock_bot.market_data",
    "stock_bot.features",
    "stock_bot.predictions",
    "stock_bot.strategy_signals",
    "stock_bot.risk_telemetry",
    "research.create_hypothesis",
    "research.register_experiment",
    "research.query_experiments",
    "research.create_report",
    "backtest.run",
    "backtest.get_result",
    "evaluation.run_robustness",
    "evaluation.get_report",
    "paper.submit_order",
    "paper.cancel_order",
    "paper.get_positions",
    "paper.get_portfolio",
    "release.validate_candidate",
    "release.deploy_paper",
    "release.rollback_paper",
    "strategy.register",
    "strategy.compare",
    "strategy.promote",
    "decision.submit_review",
    "journal.query_trace",
    "learning.record_observation",
    "learning.generate_proposals",
]


def test_all_quant_workbench_tools_registered():
    reg = ToolRegistry()
    register_all_roadmap_tools(reg)
    for name in EXPECTED_WORKBENCH_TOOLS:
        assert reg.get(name) is not None, f"Missing tool: {name}"


def test_non_paper_order_tools_remain_forbidden():
    pm = PermissionManager()
    reg = ToolRegistry()
    with pytest.raises(SecurityViolationError):
        from jarvis.core.tools import ToolDefinition
        from jarvis.core.permissions import PermissionTier

        reg.register(
            ToolDefinition(
                tool_id="submit_order",
                name="submit_order",
                description="Must fail",
                tier=PermissionTier.STRATEGY_SIMULATION,
                parameters=(),
                handler=lambda _: {},
            )
        )
    assert pm is not None


def test_quant_workbench_end_to_end(tmp_path: Path):
    snap_path = tmp_path / "operator_snapshot.json"
    snap_path.write_text(
        json.dumps(
            {
                "authority": "OBSERVATION_ONLY",
                "generated_at": "2026-12-04T09:30:00Z",
                "views": {
                    "market": {"symbol": "HDFCBANK", "price": 865.85},
                    "scanner": {"rows": [{"symbol": "HDFCBANK", "ltp": 865.85}]},
                    "prediction": {"symbol": "HDFCBANK", "long_success": 0.64},
                    "risk": {"gross_exposure": 0.0},
                    "health": {"circuit_breaker": "CLOSED"},
                },
            }
        ),
        encoding="utf-8",
    )
    journal_path = tmp_path / "manual_review_journal.jsonl"

    adapter = QuantWorkbenchAdapter(
        runtime_dir=tmp_path,
        snapshot_path=snap_path,
        journal_path=journal_path,
    )
    pm = PermissionManager()
    reg = ToolRegistry(permission_manager=pm)
    adapter.register_tools(reg)

    # 1. Read-only STOCK_BOT integration
    for tool_name in (
        "stock_bot.market_data",
        "stock_bot.features",
        "stock_bot.predictions",
        "stock_bot.strategy_signals",
        "stock_bot.risk_telemetry",
    ):
        res = reg.execute(tool_name, {})
        assert res.status == ToolStatus.SUCCESS, (tool_name, res.error)
        assert res.data["live_broker_enabled"] is False

    # 2. Research workbench
    hyp = reg.execute(
        "research.create_hypothesis",
        {"title": "VWAP Momentum Filter", "rationale": "Improve intraday precision"},
    )
    assert hyp.status == ToolStatus.SUCCESS
    hyp_id = hyp.data["hypothesis_id"]

    exp = reg.execute(
        "research.register_experiment",
        {"name": "vwap_exp_1", "hypothesis_id": hyp_id},
    )
    assert exp.status == ToolStatus.SUCCESS
    q_exp = reg.execute("research.query_experiments", {})
    assert q_exp.data["count"] == 1
    rep = reg.execute("research.create_report", {"title": "VWAP Report"})
    assert rep.status == ToolStatus.SUCCESS

    # 3. Backtest & robustness evaluation
    bt = reg.execute("backtest.run", {"strategy_id": "vwap_v1", "symbol": "HDFCBANK"})
    assert bt.status == ToolStatus.SUCCESS
    bt_get = reg.execute("backtest.get_result", {"backtest_id": bt.data["backtest_id"]})
    assert bt_get.data["strategy_id"] == "vwap_v1"

    ev = reg.execute("evaluation.run_robustness", {"strategy_id": "vwap_v1"})
    assert ev.status == ToolStatus.SUCCESS, ev.error
    ev_get = reg.execute("evaluation.get_report", {"report_id": ev.data["report_id"]})
    assert ev_get.data["strategy_id"] == "vwap_v1"

    # 4. Paper trading & release management
    ord_res = reg.execute(
        "paper.submit_order",
        {"symbol": "HDFCBANK", "side": "BUY", "quantity": 10, "price": 865.0},
    )
    assert ord_res.status == ToolStatus.SUCCESS, ord_res.error
    pos = reg.execute("paper.get_positions", {})
    assert len(pos.data["positions"]) == 1
    port = reg.execute("paper.get_portfolio", {})
    assert port.data["open_positions"] == 1
    cancel_res = reg.execute("paper.cancel_order", {"order_id": ord_res.data["order_id"]})
    assert cancel_res.data["status"] == "CANCELLED_SIMULATED"

    # 5. Strategy governance, decisions & learning
    strat = reg.execute("strategy.register", {"name": "vwap_candidate"})
    cid = strat.data["candidate_id"]
    val = reg.execute("release.validate_candidate", {"candidate_id": cid})
    assert val.data["eligible_for_paper"] is True
    assert val.data["eligible_for_live_broker"] is False
    dep = reg.execute("release.deploy_paper", {"candidate_id": cid})
    assert dep.data["environment"] == "PAPER_OBSERVATION_ONLY"
    rb = reg.execute("release.rollback_paper", {})
    assert rb.status == ToolStatus.SUCCESS

    cmp_res = reg.execute("strategy.compare", {})
    assert cmp_res.data["count"] == 1
    prom = reg.execute("strategy.promote", {"candidate_id": cid})
    assert prom.data["stage"] == "PAPER_CHAMPION"

    dec = reg.execute(
        "decision.submit_review",
        {"decision": "ACCEPTED", "symbol": "HDFCBANK", "rationale": "Strong OOS Sharpe"},
    )
    assert dec.status == ToolStatus.SUCCESS
    trace = reg.execute("journal.query_trace", {"symbol": "HDFCBANK"})
    assert trace.data["count"] == 1

    obs = reg.execute(
        "learning.record_observation",
        {"summary": "Slippage below 2 bps on HDFCBANK"},
    )
    assert obs.status == ToolStatus.SUCCESS
    props = reg.execute("learning.generate_proposals", {})
    assert props.data["count"] >= 1
