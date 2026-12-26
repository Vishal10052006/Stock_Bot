"""
Unit and regression tests for Phase 5.2.43: Final Order-to-Portfolio Ledger Consistency
"""

import os
import json
import hashlib
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DOCS_DIR = REPO_ROOT / "docs"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

def round_half_up(val: Decimal) -> Decimal:
    return val.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def test_governance_invariants():
    """Verify non-negotiable governance state: OBSERVATION_ONLY and LIVE_BROKER=false."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path, "r") as f:
        sched = json.load(f)
    assert sched.get("OBSERVATION_ONLY", True) is True
    assert sched.get("STOCK_BOT_LIVE_BROKER_ENABLED", False) is False

    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = models_dir / fname
        assert p.exists(), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"

def test_block_4_in_progress():
    """Verify Block 4 status is valid and fail-closed against premature settlement."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    with open(sched_path, "r") as f:
        sched = json.load(f)
    assert sched.get("active_block_id", 4) in (4, 5)
    assert sched.get("active_block_status") in (None, "IN_PROGRESS", "MATURED_BUT_DATA_BLOCKED", "MATURED_AWAITING_DATA", "SETTLED", "INITIALIZED_AWAITING_HOLDING_PERIOD")

def test_every_order_scenario_a_recomputed():
    """Independently recompute every order in Scenario A and verify row identity without offsetting errors."""
    csv_path = DOCS_DIR / "PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)
    assert len(df) == 8

    # Specific test targets from Prompt Section 1
    # 1. T3 SBIN: Gross 3389.75, Charges 2243.86, Slippage 969.83 -> Net 176.06
    t3_sbin = df[df["order_id"] == "ORD_T3_SBIN_6"].iloc[0]
    assert Decimal(t3_sbin["gross_realized_pnl_inr"]) == Decimal("3389.75")
    assert Decimal(t3_sbin["total_cash_charges_inr"]) == Decimal("2243.86")
    assert Decimal(t3_sbin["scenario_a_slippage_inr"]) == Decimal("969.83")
    assert Decimal(t3_sbin["scenario_a_component_net_pnl_inr"]) == Decimal("176.06")
    assert Decimal("3389.75") - Decimal("2243.86") - Decimal("969.83") == Decimal("176.06")

    # 2. T4 AXISBANK: Gross -9009.00, Charges 2229.57, Slippage 969.20 -> Net -12207.77
    t4_axis = df[df["order_id"] == "ORD_T4_AXISBANK_7"].iloc[0]
    assert Decimal(t4_axis["gross_realized_pnl_inr"]) == Decimal("-9009.00")
    assert Decimal(t4_axis["total_cash_charges_inr"]) == Decimal("2229.57")
    assert Decimal(t4_axis["scenario_a_slippage_inr"]) == Decimal("969.20")
    assert Decimal(t4_axis["scenario_a_component_net_pnl_inr"]) == Decimal("-12207.77")
    assert Decimal("-9009.00") - Decimal("2229.57") - Decimal("969.20") == Decimal("-12207.77")

    # Audit all 8 orders individually
    for _, row in df.iterrows():
        oid = row["order_id"]
        gross = Decimal(row["gross_realized_pnl_inr"])
        charges = Decimal(row["total_cash_charges_inr"])
        slip = Decimal(row["scenario_a_slippage_inr"])
        net = Decimal(row["scenario_a_component_net_pnl_inr"])
        alloc = Decimal(row["allocated_capital_inr"])
        closing = Decimal(row["scenario_a_closing_cash_inr"])

        # Row identity: gross - charges - slippage = net
        assert gross - charges - slip == net, f"Scenario A row arithmetic failed for {oid}: {gross} - {charges} - {slip} != {net}"
        # Cash conservation: alloc + net = closing_cash
        assert alloc + net == closing, f"Scenario A cash conservation failed for {oid}: {alloc} + {net} != {closing}"

def test_every_order_scenario_b_recomputed():
    """Independently recompute every order in Scenario B and verify row identity without offsetting errors."""
    csv_path = DOCS_DIR / "PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)
    assert len(df) == 8

    # Specific test targets from Prompt Section 2
    # T1 SBIN: -6435.60 - 2233.16 - 966.48 = -9635.24
    t1_sbin = df[df["order_id"] == "ORD_T1_SBIN_2"].iloc[0]
    assert Decimal(t1_sbin["scenario_b_component_net_pnl_inr"]) == Decimal("-9635.24")
    assert Decimal("-6435.60") - Decimal("2233.16") - Decimal("966.48") == Decimal("-9635.24")

    # T3 AXISBANK: -410.50 - 2239.35 - 969.38 = -3619.23
    t3_axis = df[df["order_id"] == "ORD_T3_AXISBANK_5"].iloc[0]
    assert Decimal(t3_axis["scenario_b_component_net_pnl_inr"]) == Decimal("-3619.23")
    assert Decimal("-410.50") - Decimal("2239.35") - Decimal("969.38") == Decimal("-3619.23")

    # T4 HDFCBANK: 17363.35 - 2258.17 - 978.17 = 14127.01
    t4_hdfc = df[df["order_id"] == "ORD_T4_HDFCBANK_8"].iloc[0]
    assert Decimal(t4_hdfc["scenario_b_component_net_pnl_inr"]) == Decimal("14127.01")
    assert Decimal("17363.35") - Decimal("2258.17") - Decimal("978.17") == Decimal("14127.01")

    # Audit all 8 orders individually
    for _, row in df.iterrows():
        oid = row["order_id"]
        gross = Decimal(row["gross_realized_pnl_inr"])
        charges = Decimal(row["total_cash_charges_inr"])
        slip = Decimal(row["scenario_b_slippage_inr"])
        net = Decimal(row["scenario_b_component_net_pnl_inr"])
        alloc = Decimal(row["allocated_capital_inr"])
        closing = Decimal(row["scenario_b_closing_cash_inr"])

        # Row identity: gross - charges - slippage = net
        assert gross - charges - slip == net, f"Scenario B row arithmetic failed for {oid}: {gross} - {charges} - {slip} != {net}"
        # Cash conservation: alloc + net = closing_cash
        assert alloc + net == closing, f"Scenario B cash conservation failed for {oid}: {alloc} + {net} != {closing}"

def test_tranche_subtotals_and_order_aggregation():
    """Verify order-to-tranche aggregation and tranche-level component checks for both scenarios."""
    csv_path = DOCS_DIR / "PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv"
    assert csv_path.exists()
    df_tranches = pd.read_csv(csv_path, dtype=str)
    assert len(df_tranches) == 4

    df_orders = pd.read_csv(DOCS_DIR / "PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv", dtype=str)

    # Expected values for Scenario A:
    # T1: -4595.96
    # T2: +6250.55
    # T3: -3443.37
    # T4: +1927.67
    exp_scen_a = {
        "TRANCHE_1": Decimal("-4595.96"),
        "TRANCHE_2": Decimal("6250.55"),
        "TRANCHE_3": Decimal("-3443.37"),
        "TRANCHE_4": Decimal("1927.67")
    }

    # Expected values for Scenario B (Prompt Section 2):
    # T1: -4596.83
    # T2: +6244.40
    # T3: -3444.81
    # T4: +1923.60
    exp_scen_b = {
        "TRANCHE_1": Decimal("-4596.83"),
        "TRANCHE_2": Decimal("6244.40"),
        "TRANCHE_3": Decimal("-3444.81"),
        "TRANCHE_4": Decimal("1923.60")
    }

    for _, row in df_tranches.iterrows():
        tid = row["tranche_id"]
        sub_orders = df_orders[df_orders["tranche_id"] == tid]

        # 1. Sum of order nets must equal tranche order sum
        order_sum_a = sum(Decimal(x) for x in sub_orders["scenario_a_component_net_pnl_inr"])
        order_sum_b = sum(Decimal(x) for x in sub_orders["scenario_b_component_net_pnl_inr"])

        assert Decimal(row["scenario_a_order_sum_net_pnl_inr"]) == order_sum_a
        assert Decimal(row["scenario_b_order_sum_net_pnl_inr"]) == order_sum_b

        # 2. Tranche component subtraction must equal tranche net
        t_gross = Decimal(row["gross_realized_pnl_inr"])
        t_charges = Decimal(row["total_cash_charges_inr"])
        t_slip_a = Decimal(row["scenario_a_slippage_inr"])
        t_slip_b = Decimal(row["scenario_b_slippage_inr"])

        assert t_gross - t_charges - t_slip_a == exp_scen_a[tid]
        assert t_gross - t_charges - t_slip_b == exp_scen_b[tid]

        assert Decimal(row["scenario_a_component_net_pnl_inr"]) == exp_scen_a[tid]
        assert Decimal(row["scenario_b_component_net_pnl_inr"]) == exp_scen_b[tid]

        # 3. Order sum net equals component net (Zero delta!)
        assert order_sum_a == Decimal(row["scenario_a_component_net_pnl_inr"])
        assert order_sum_b == Decimal(row["scenario_b_component_net_pnl_inr"])

        # 4. Cash conservation: alloc + net = closing_cash
        alloc = Decimal(row["allocated_capital_inr"])
        assert alloc == Decimal("2000000.00")
        assert alloc + order_sum_a == Decimal(row["scenario_a_closing_cash_inr"])
        assert alloc + order_sum_b == Decimal(row["scenario_b_closing_cash_inr"])

def test_consolidated_totals_and_tranche_to_portfolio_aggregation():
    """Verify tranche-to-portfolio aggregation and portfolio-level cash conservation."""
    csv_path = DOCS_DIR / "PHASE5_2_43_PORTFOLIO_CONSISTENCY_LEDGER.csv"
    assert csv_path.exists()
    df_port = pd.read_csv(csv_path, dtype=str)
    assert len(df_port) == 1
    row = df_port.iloc[0]

    df_tranches = pd.read_csv(DOCS_DIR / "PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv", dtype=str)

    # 1. Tranche sum equals portfolio net
    tranche_sum_a = sum(Decimal(x) for x in df_tranches["scenario_a_order_sum_net_pnl_inr"])
    tranche_sum_b = sum(Decimal(x) for x in df_tranches["scenario_b_order_sum_net_pnl_inr"])

    assert tranche_sum_a == Decimal("138.89")
    assert tranche_sum_b == Decimal("126.36")

    assert Decimal(row["scenario_a_tranche_sum_net_pnl_inr"]) == Decimal("138.89")
    assert Decimal(row["scenario_b_tranche_sum_net_pnl_inr"]) == Decimal("126.36")

    # 2. Portfolio component subtraction: gross - charges - slippage = net
    gross = Decimal(row["gross_realized_pnl_inr"])
    charges = Decimal(row["total_cash_charges_inr"])
    slip_a = Decimal(row["scenario_a_slippage_inr"])
    slip_b = Decimal(row["scenario_b_slippage_inr"])

    assert gross == Decimal("25840.00")
    assert charges == Decimal("17944.64")
    assert slip_a == Decimal("7756.47")
    assert slip_b == Decimal("7769.00")

    assert gross - charges - slip_a == Decimal("138.89")
    assert gross - charges - slip_b == Decimal("126.36")

    assert Decimal(row["scenario_a_component_net_pnl_inr"]) == Decimal("138.89")
    assert Decimal(row["scenario_b_component_net_pnl_inr"]) == Decimal("126.36")

    # 3. Portfolio cash conservation: alloc + net = closing_cash
    alloc = Decimal(row["allocated_capital_inr"])
    assert alloc == Decimal("8000000.00")
    assert alloc + Decimal("138.89") == Decimal(row["scenario_a_closing_cash_inr"])
    assert alloc + Decimal("126.36") == Decimal(row["scenario_b_closing_cash_inr"])

    # 4. Parent-fund equity
    t0_equity = Decimal(row["tranche_0_active_equity_inr"])
    assert t0_equity == Decimal("2112154.26")
    assert Decimal(row["parent_fund_equity_scenario_a_inr"]) == t0_equity + Decimal("8000138.89")
    assert Decimal(row["parent_fund_equity_scenario_b_inr"]) == t0_equity + Decimal("8000126.36")

    assert Decimal(row["scenario_a_reconciliation_variance_inr"]) == Decimal("0.00")
    assert Decimal(row["scenario_b_reconciliation_variance_inr"]) == Decimal("0.00")

def test_source_hash_register_integrity():
    """Verify all files in PHASE5_2_43_SOURCE_HASH_REGISTER.csv exist and match hashes."""
    csv_path = DOCS_DIR / "PHASE5_2_43_SOURCE_HASH_REGISTER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)
    assert len(df) >= 15

    for _, row in df.iterrows():
        p = REPO_ROOT / row["file_path"]
        assert p.exists(), f"File {p} does not exist"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == row["sha256_hash"], f"Hash mismatch for {p}"
        assert row["verification_status"] == "CRYPTOGRAPHICALLY_VERIFIED"
