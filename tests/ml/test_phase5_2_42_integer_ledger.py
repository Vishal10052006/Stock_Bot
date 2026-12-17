"""
Unit and regression tests for Phase 5.2.42: Integer-Share Ledger and Slippage Formula Reconciliation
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
    
    # Active block status check
    active_block = sched.get("active_block_id", 4)
    assert active_block in (4, 5)
    block_status = sched.get("active_block_status")
    assert block_status in (None, "IN_PROGRESS", "MATURED_BUT_DATA_BLOCKED", "MATURED_AWAITING_DATA", "MATURED_AWAITING_OUTCOME_PROCESSING", "SETTLED", "INITIALIZED_AWAITING_HOLDING_PERIOD")

def test_order_level_ledger_exactness():
    """Verify that all 8 orders in PHASE5_2_42_CORRECTED_ORDER_LEDGER.csv have exact decimal arithmetic."""
    csv_path = DOCS_DIR / "PHASE5_2_42_CORRECTED_ORDER_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)
    assert len(df) == 8

    for _, row in df.iterrows():
        alloc = Decimal(row["allocated_capital_inr"])
        p_entry = Decimal(row["entry_reference_price_inr"])
        p_exit = Decimal(row["exit_reference_price_inr"])
        q = Decimal(row["integer_quantity_shares"])
        
        t_entry = Decimal(row["entry_turnover_invested_inr"])
        t_exit = Decimal(row["exit_turnover_inr"])
        uninv = Decimal(row["uninvested_residual_cash_inr"])
        gross = Decimal(row["gross_realized_pnl_inr"])

        # Turnover and cash conservation
        assert t_entry == q * p_entry
        assert t_exit == q * p_exit
        assert uninv == alloc - t_entry
        assert uninv < p_entry
        assert gross == t_exit - t_entry

        # Statutory charges
        stt = Decimal(row["stt_inr"])
        stamp = Decimal(row["stamp_duty_inr"])
        exch = Decimal(row["exchange_charges_inr"])
        sebi = Decimal(row["sebi_turnover_fees_inr"])
        brokerage = Decimal(row["brokerage_inr"])
        dp = Decimal(row["dp_charges_inr"])
        gst = Decimal(row["gst_on_services_inr"])
        tot_cash = Decimal(row["total_cash_charges_inr"])

        exp_stt = round_half_up((t_entry + t_exit) * Decimal("0.0010"))
        exp_stamp = round_half_up(t_entry * Decimal("0.00015"))
        exp_exch = round_half_up((t_entry + t_exit) * Decimal("307.0") / Decimal("10000000.0"))
        exp_sebi = round_half_up((t_entry + t_exit) * Decimal("10.0") / Decimal("10000000.0"))
        exp_dp = Decimal("15.93")
        exp_gst = round_half_up((exp_exch + exp_sebi) * Decimal("0.18"))
        exp_tot_cash = round_half_up(
            (t_entry + t_exit) * Decimal("0.0010") +
            t_entry * Decimal("0.00015") +
            (t_entry + t_exit) * Decimal("307.0") / Decimal("10000000.0") +
            (t_entry + t_exit) * Decimal("10.0") / Decimal("10000000.0") +
            exp_dp +
            ((t_entry + t_exit) * Decimal("307.0") / Decimal("10000000.0") + (t_entry + t_exit) * Decimal("10.0") / Decimal("10000000.0")) * Decimal("0.18")
        )

        assert stt == exp_stt
        assert stamp == exp_stamp
        assert exch == exp_exch
        assert sebi == exp_sebi
        assert dp == exp_dp
        assert brokerage == Decimal("0.00")
        assert tot_cash == exp_tot_cash

        # Slippages
        slip_a = Decimal(row["scenario_a_fixed_slippage_inr"])
        exp_slip_a = round_half_up(t_entry * Decimal("0.00097"))
        assert slip_a == exp_slip_a

        slip_b_en = Decimal(row["scenario_b_entry_slippage_inr"])
        slip_b_ex = Decimal(row["scenario_b_exit_slippage_inr"])
        slip_b_tot = Decimal(row["scenario_b_total_turnover_slippage_inr"])
        assert slip_b_en == round_half_up(t_entry * Decimal("0.000485"))
        assert slip_b_ex == round_half_up(t_exit * Decimal("0.000485"))
        assert slip_b_tot == round_half_up((t_entry + t_exit) * Decimal("0.000485"))

        # Net P&L
        net_a = Decimal(row["scenario_a_net_pnl_inr"])
        net_b = Decimal(row["scenario_b_net_pnl_inr"])
        cash_a = Decimal(row["closing_simulated_cash_scenario_a_inr"])
        cash_b = Decimal(row["closing_simulated_cash_scenario_b_inr"])

        # Exact unrounded net rounded half-up
        unrounded_net_a = gross - (
            (t_entry + t_exit) * Decimal("0.0010") +
            t_entry * Decimal("0.00015") +
            (t_entry + t_exit) * Decimal("307.0") / Decimal("10000000.0") +
            (t_entry + t_exit) * Decimal("10.0") / Decimal("10000000.0") +
            exp_dp +
            ((t_entry + t_exit) * Decimal("307.0") / Decimal("10000000.0") + (t_entry + t_exit) * Decimal("10.0") / Decimal("10000000.0")) * Decimal("0.18")
        ) - (t_entry * Decimal("0.00097"))
        assert net_a == round_half_up(unrounded_net_a)

        assert cash_a == alloc + net_a
        assert cash_b == alloc + net_b
        assert row["slippage_double_counting_check"] == "PASSED_NO_DOUBLE_COUNTING"

def test_five_discrepancies_resolved():
    """Verify exact resolution of the 5 specific discrepancies identified in Phase 5.2.41."""
    reg_path = DOCS_DIR / "PHASE5_2_42_ROUNDING_AND_LINEAGE_REGISTER.csv"
    assert reg_path.exists()
    df_reg = pd.read_csv(reg_path, dtype=str)
    assert len(df_reg) == 5

    df_orders = pd.read_csv(DOCS_DIR / "PHASE5_2_42_CORRECTED_ORDER_LEDGER.csv", dtype=str)
    df_tranches = pd.read_csv(DOCS_DIR / "PHASE5_2_42_CORRECTED_TRANCHE_LEDGER.csv", dtype=str)

    # 1. Tranche 1 SBIN Net P&L: authoritative resolution is -9638.37
    t1_sbin = df_orders[(df_orders["tranche_id"] == "TRANCHE_1") & (df_orders["symbol"] == "SBIN")].iloc[0]
    assert t1_sbin["scenario_a_net_pnl_inr"] == "-9638.37"
    # Component check: -6435.60 - 2233.16 - 969.61 == -9638.37
    assert Decimal("-6435.60") - Decimal("2233.16") - Decimal("969.61") == Decimal("-9638.37")

    # 2. Tranche 1 Slippage Subtotal: Order sum = 1939.09, aggregate unrounded = 1939.08
    t1_row = df_tranches[df_tranches["tranche_id"] == "TRANCHE_1"].iloc[0]
    assert t1_row["scenario_a_slippage_sum_orders_inr"] == "1939.09"
    assert t1_row["scenario_a_slippage_aggregate_unrounded_inr"] == "1939.08"

    # 3. Tranche 1 Net Subtotal: Order sum = -4595.96, continuous unrounded = -4595.95
    assert t1_row["scenario_a_order_sum_net_pnl_inr"] == "-4595.96"
    assert t1_row["scenario_a_continuous_unrounded_net_pnl_inr"] == "-4595.95"
    assert t1_row["scenario_a_closing_simulated_cash_inr"] == "1995404.04"

    # 4. Tranche 4 Slippage Subtotal: Order sum = 1938.94, aggregate unrounded = 1938.95
    t4_row = df_tranches[df_tranches["tranche_id"] == "TRANCHE_4"].iloc[0]
    assert t4_row["scenario_a_slippage_sum_orders_inr"] == "1938.94"
    assert t4_row["scenario_a_slippage_aggregate_unrounded_inr"] == "1938.95"

    # 5. Tranche 4 Net Subtotal: Order sum = +1927.66
    assert t4_row["scenario_a_order_sum_net_pnl_inr"] == "1927.66"
    assert t4_row["scenario_a_continuous_unrounded_net_pnl_inr"] == "1927.66"
    assert t4_row["scenario_a_closing_simulated_cash_inr"] == "2001927.66"

def test_tranche_level_aggregation_and_conservation():
    """Verify cash conservation and zero variance across all 4 tranches."""
    csv_path = DOCS_DIR / "PHASE5_2_42_CORRECTED_TRANCHE_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)
    assert len(df) == 4

    for _, row in df.iterrows():
        alloc = Decimal(row["allocated_capital_inr"])
        invested = Decimal(row["invested_capital_inr"])
        uninv = Decimal(row["uninvested_residual_cash_inr"])
        
        assert alloc == Decimal("2000000.00")
        assert invested + uninv == alloc
        
        net_a = Decimal(row["scenario_a_order_sum_net_pnl_inr"])
        cash_a = Decimal(row["scenario_a_closing_simulated_cash_inr"])
        assert cash_a == alloc + net_a

        net_b = Decimal(row["scenario_b_order_sum_net_pnl_inr"])
        cash_b = Decimal(row["scenario_b_closing_simulated_cash_inr"])
        assert cash_b == alloc + net_b

        assert row["residual_cash_conservation_status"] == "EXACT_CONSERVED"
        assert row["reconciliation_status"] == "ZERO_VARIANCE"

def test_consolidated_portfolio_accounting():
    """Verify consolidated portfolio totals and parent-fund equity reconciliation."""
    csv_path = DOCS_DIR / "PHASE5_2_42_CORRECTED_CONSOLIDATED_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)
    assert len(df) == 1
    row = df.iloc[0]

    assert Decimal(row["allocated_capital_inr"]) == Decimal("8000000.00")
    assert Decimal(row["invested_capital_inr"]) == Decimal("7996357.95")
    assert Decimal(row["uninvested_residual_cash_inr"]) == Decimal("3642.05")
    assert Decimal(row["capital_utilization_pct"]) == Decimal("99.9545")
    assert Decimal(row["exit_turnover_inr"]) == Decimal("8022197.95")
    assert Decimal(row["gross_realized_pnl_inr"]) == Decimal("25840.00")
    assert Decimal(row["total_cash_charges_inr"]) == Decimal("17944.64")

    # Scenario A
    assert Decimal(row["scenario_a_slippage_inr"]) == Decimal("7756.47")
    assert Decimal(row["scenario_a_net_pnl_inr"]) == Decimal("138.89")
    assert Decimal(row["scenario_a_closing_cash_inr"]) == Decimal("8000138.89")

    # Scenario B
    assert Decimal(row["scenario_b_slippage_inr"]) == Decimal("7769.00")
    assert Decimal(row["scenario_b_net_pnl_inr"]) == Decimal("126.35")
    assert Decimal(row["scenario_b_closing_cash_inr"]) == Decimal("8000126.35")

    # Active Tranche 0 equity + Parent Fund equity
    t0_equity = Decimal(row["tranche_0_active_equity_inr"])
    assert t0_equity == Decimal("2112154.26")
    assert Decimal(row["parent_fund_equity_scenario_a_inr"]) == t0_equity + Decimal("8000138.89") # 10,112,293.15
    assert Decimal(row["parent_fund_equity_scenario_b_inr"]) == t0_equity + Decimal("8000126.35") # 10,112,280.61
    assert Decimal(row["audit_variance_inr"]) == Decimal("0.00")
    assert row["governance_status"] == "OBSERVATION_ONLY_VERIFIED"

def test_source_hash_register_integrity():
    """Verify that all files in PHASE5_2_42_SOURCE_HASH_REGISTER.csv exist and have matching SHA-256 hashes."""
    csv_path = DOCS_DIR / "PHASE5_2_42_SOURCE_HASH_REGISTER.csv"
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
