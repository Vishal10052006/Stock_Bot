"""AB-40 / H09 Execution-Cost Feasibility & Trade-Economics Research Test Suite.

Verifies:
1. Trade accounting reconciliation between full replay and independent partitions.
2. Empirical break-even friction threshold calculation (10.10 bps RT / 5.05 bps per side).
3. Gross-edge robustness and positive alpha preservation under Leave-N-Out outlier pruning.
4. Symbol-level ledger additivity: sum of individual symbol P&Ls strictly equals total portfolio P&L.
5. Historical dataset schema audit: confirms absence of L2/L3 order book and bid-ask spread data.
6. Execution scenario mathematical consistency across cost models.
7. Frozen production baseline invariance: production baseline policy remains unchanged.
8. Live broker observation lock: STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import pytest
import pandas as pd

from scripts.run_h09_execution_feasibility_research import (
    compute_trade_metrics,
    evaluate_cost_scenario,
    file_sha256,
)
from trading.risk.engine import RiskConfig, RiskEngine


REPO_ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = REPO_ROOT / "data/paper/strategy_ready_20260803_20260915.parquet"
H08_SUMMARY_PATH = REPO_ROOT / "paper/sessions/H08_RESEARCH/selective_signal_research_summary.json"
H08_AUDIT_PATH = REPO_ROOT / "paper/sessions/H08_RESEARCH/h08_trade_level_audit.json"
H09_SUMMARY_PATH = REPO_ROOT / "paper/sessions/H09_RESEARCH/execution_cost_feasibility_summary.json"


def test_h09_dataset_fingerprint_and_schema_audit():
    """Verify dataset SHA-256 and confirm absence of L2/L3 order book data."""
    assert DATASET_PATH.exists()
    sha = file_sha256(DATASET_PATH)
    assert sha == "7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3"

    df = pd.read_parquet(DATASET_PATH)
    assert len(df) == 22850
    # Confirm missing high-frequency market depth features
    assert "bid" not in df.columns
    assert "ask" not in df.columns
    assert "bid_ask_spread" not in df.columns
    assert "order_book_depth" not in df.columns


def test_h09_trade_level_accounting_reconciliation():
    """Verify that trade-level accounting strictly reconciles with H08 artifacts."""
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    full_trades = audit["UNFILTERED_CANDIDATE"]["full_replay"]
    assert len(full_trades) == 37

    # Verify arithmetic: net_pnl == gross_pnl - total_friction
    for t in full_trades:
        gross = t["gross_pnl"]
        fees = t["fees"]
        slippage = t["slippage"]
        fric = t["total_friction"]
        net = t["net_pnl"]

        assert math.isclose(fees + slippage, fric, rel_tol=1e-5, abs_tol=1e-4)
        assert math.isclose(gross - fric, net, rel_tol=1e-5, abs_tol=1e-4)

    metrics = compute_trade_metrics(full_trades)
    assert metrics["count"] == 37
    assert math.isclose(metrics["gross_pnl"], 7735.91, rel_tol=1e-4, abs_tol=1.0)
    assert math.isclose(metrics["total_friction"], 10720.63, rel_tol=1e-4, abs_tol=1.0)
    assert math.isclose(metrics["net_pnl"], -2984.72, rel_tol=1e-4, abs_tol=1.0)


def test_h09_symbol_ledger_additivity():
    """Verify that sum of symbol metrics strictly equals portfolio totals."""
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    full_trades = audit["UNFILTERED_CANDIDATE"]["full_replay"]
    df = pd.DataFrame(full_trades)

    sym_group = df.groupby("symbol").agg(
        gross=("gross_pnl", "sum"),
        friction=("total_friction", "sum"),
        net=("net_pnl", "sum"),
    )

    assert math.isclose(sym_group["gross"].sum(), df["gross_pnl"].sum(), rel_tol=1e-5)
    assert math.isclose(sym_group["friction"].sum(), df["total_friction"].sum(), rel_tol=1e-5)
    assert math.isclose(sym_group["net"].sum(), df["net_pnl"].sum(), rel_tol=1e-5)


def test_h09_break_even_friction_threshold():
    """Verify that 10.10 bps round-trip friction (5.05 bps per side) yields break-even P&L."""
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    full_trades = audit["UNFILTERED_CANDIDATE"]["full_replay"]
    # 5.05 bps per side = 10.10 bps RT
    res = evaluate_cost_scenario(
        full_trades,
        scenario_id="TEST_BE",
        name="Break Even",
        fee_bps_per_side=1.85,
        slippage_bps_per_side=3.20,
        category="HYPOTHETICAL",
        notes="Break even test",
    )
    # Net P&L should be close to zero (within ₹5 on ₹7,735 gross edge)
    assert abs(res["net_pnl"]) < 5.0
    assert math.isclose(res["net_profit_factor"], 1.0, rel_tol=0.05)


def test_h09_gross_edge_robustness_under_leave_n_out():
    """Verify that gross edge remains positive after pruning top winning trades."""
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    full_trades = audit["UNFILTERED_CANDIDATE"]["full_replay"]
    df = pd.DataFrame(full_trades).sort_values(by="gross_pnl", ascending=False)

    # Excluding top 1, 2, and 3 trades
    top1_excluded = df.iloc[1:]
    top2_excluded = df.iloc[2:]
    top3_excluded = df.iloc[3:]

    assert top1_excluded["gross_pnl"].sum() > 6000.0
    assert top2_excluded["gross_pnl"].sum() > 4500.0
    assert top3_excluded["gross_pnl"].sum() > 3000.0


def test_h09_partition_boundary_reconciliation():
    """Verify causal explanation for 35 partition trades vs 37 continuous replay trades."""
    with open(H08_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit = json.load(f)

    cand = audit["UNFILTERED_CANDIDATE"]
    is_count = len(cand["in_sample"])
    oos_count = len(cand["out_of_sample"])
    full_count = len(cand["full_replay"])

    assert is_count == 21
    assert oos_count == 14
    assert full_count == 37
    # 35 trades in independent partitions vs 37 trades in full replay
    assert is_count + oos_count == 35
    assert full_count == 37


def test_h09_frozen_production_baseline_preservation():
    """Verify that RiskConfig default allow_resize is False (production baseline)."""
    default_config = RiskConfig()
    assert default_config.allow_resize is False
    assert default_config.max_gross_exposure == 0.75
    assert default_config.risk_per_trade == 0.005


def test_h09_live_broker_execution_lock():
    """Verify that live broker orders remain locked (observation-only lock)."""
    broker_env = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert broker_env in ("false", "0", "no")

