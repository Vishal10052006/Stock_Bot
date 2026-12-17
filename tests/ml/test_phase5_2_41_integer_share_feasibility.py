"""
Unit and regression tests for Phase 5.2.41: Integer-Share Execution Feasibility Audit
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

def test_whole_share_quantities():
    """Verify that all executable share quantities are strictly integers (no fractional shares)."""
    csv_path = DOCS_DIR / "PHASE5_2_41_INTEGER_SHARE_SIMULATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    assert len(df) == 8  # 4 tranches * 2 positions
    for _, row in df.iterrows():
        int_q_str = row["integer_shares_executable"]
        assert int_q_str.isdigit(), f"Non-integer shares found: {int_q_str}"
        int_q = int(int_q_str)
        assert int_q > 0, "Share quantity must be positive"
        assert "." not in int_q_str, "Share quantity must not contain decimal points"

def test_capital_constraints_and_residual_cash():
    """Verify allocation capital constraints and uninvested residual cash non-negativity."""
    csv_path = DOCS_DIR / "PHASE5_2_41_INTEGER_SHARE_SIMULATION.csv"
    df = pd.read_csv(csv_path, dtype=str)

    for _, row in df.iterrows():
        alloc = Decimal(row["allocated_capital_inr"])
        entry_p = Decimal(row["entry_reference_price_inr"])
        q = Decimal(row["integer_shares_executable"])
        invested = Decimal(row["entry_turnover_invested_inr"])
        uninv = Decimal(row["uninvested_residual_cash_inr"])

        # Invested turnover must match Q * entry_price
        assert invested == q * entry_p
        # Invested capital must not exceed allocated capital
        assert invested <= alloc
        # Residual cash must be strictly non-negative
        assert uninv >= Decimal("0.00")
        # Conservation: invested + uninvested == allocated
        assert invested + uninv == alloc
        # Uninvested cash must be strictly less than 1 whole share price
        assert uninv < entry_p

def test_integer_share_pnl_and_turnover_fees():
    """Verify that fees and slippage are correctly computed on actual integer turnover with no double counting."""
    csv_path = DOCS_DIR / "PHASE5_2_41_INTEGER_SHARE_SIMULATION.csv"
    df = pd.read_csv(csv_path, dtype=str)

    for _, row in df.iterrows():
        entry_p = Decimal(row["entry_reference_price_inr"])
        exit_p = Decimal(row["exit_reference_price_inr"])
        q = Decimal(row["integer_shares_executable"])
        t_entry = Decimal(row["entry_turnover_invested_inr"])
        t_exit = Decimal(row["exit_turnover_inr"])

        assert t_entry == q * entry_p
        assert t_exit == q * exit_p

        # Gross P&L
        exp_gross = t_exit - t_entry
        assert Decimal(row["gross_realized_pnl_inr"]) == exp_gross

        # Fees on turnover
        exp_stt = round_half_up((t_entry + t_exit) * Decimal("0.0010"))
        exp_stamp = round_half_up(t_entry * Decimal("0.00015"))
        exp_exch = round_half_up((t_entry + t_exit) * Decimal("307.0") / Decimal("10000000.0"))
        exp_sebi = round_half_up((t_entry + t_exit) * Decimal("10.0") / Decimal("10000000.0"))
        exp_dp = Decimal("15.93")
        exp_gst = round_half_up((exp_exch + exp_sebi) * Decimal("0.18"))

        assert Decimal(row["stt_inr"]) == exp_stt
        assert Decimal(row["stamp_duty_inr"]) == exp_stamp
        assert Decimal(row["dp_charges_inr"]) == exp_dp
        assert Decimal(row["brokerage_inr"]) == Decimal("0.00")

        # Slippage calculations
        exp_slip_fixed = round_half_up(t_entry * Decimal("0.00097"))
        exp_slip_turn = round_half_up((t_entry + t_exit) * Decimal("0.000485"))
        assert Decimal(row["fixed_notional_slippage_inr"]) == exp_slip_fixed
        assert Decimal(row["turnover_based_slippage_inr"]) == exp_slip_turn

        # Non-duplication in Net P&L
        tot_cash_f = Decimal(row["total_cash_charges_inr"])
        net_a = Decimal(row["basis_a_net_pnl_inr"])
        net_b = Decimal(row["basis_b_net_pnl_inr"])

        # Basis A uses fixed slippage only
        assert abs(net_a - (exp_gross - tot_cash_f - exp_slip_fixed)) <= Decimal("0.02")
        # Basis B uses turnover slippage only
        assert abs(net_b - (exp_gross - tot_cash_f - exp_slip_turn)) <= Decimal("0.02")

def test_theoretical_vs_integer_comparison_preservation():
    """Verify that theoretical fractional benchmark is preserved and integer results reflect high capital utilization."""
    csv_path = DOCS_DIR / "PHASE5_2_41_THEORETICAL_VS_INTEGER_COMPARISON.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    tot_row = df[df["comparison_level"] == "PORTFOLIO_CONSOLIDATED"].iloc[0]

    # Theoretical fractional benchmark preservation
    assert tot_row["fractional_gross_pnl_inr"] == "25842.30"
    assert tot_row["fractional_cash_charges_inr"] == "17925.92"
    assert tot_row["fractional_basis_a_net_pnl_inr"] == "156.36"
    assert tot_row["fractional_basis_a_closing_cash_inr"] == "8000156.36"

    # Integer simulation results
    assert tot_row["allocated_capital_inr"] == "8000000.00"
    assert tot_row["integer_invested_capital_inr"] == "7996357.95"
    assert tot_row["uninvested_residual_cash_inr"] == "3642.05"
    assert tot_row["capital_utilization_pct"] == "99.9545"

    # 100% position feasibility
    assert "ALL_POSITIONS_ENTERED_100_PCT" in tot_row["position_entry_feasibility"]
    assert "EXACT_ZERO_RESIDUAL_CONSERVATION" in tot_row["uninvested_cash_conservation"]

def test_block_4_premature_settlement_prevention():
    """Verify Block 4 is IN_PROGRESS and cannot be settled prematurely."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path, "r") as f:
        sched = json.load(f)
    s18 = sched["sessions"].get("SESSION-20261118-STAGE-B")
    assert s18 is not None
    assert s18["lifecycle_state"] != "SETTLED"
    assert s18["lifecycle_state"] in ("ACTIVE_OBSERVATION", "RUNNING", "INCOMPLETE", "BLOCKED")

def test_final_decision_token():
    """Verify PHASE5_2_41_FINAL_DECISION.md declares PHASE5_2_41_INTEGER_SHARE_FEASIBILITY_VERIFIED."""
    decision_path = DOCS_DIR / "PHASE5_2_41_FINAL_DECISION.md"
    assert decision_path.exists()
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_41_INTEGER_SHARE_FEASIBILITY_VERIFIED" in content
    assert "99.9545%" in content
    assert "3,642.05" in content
