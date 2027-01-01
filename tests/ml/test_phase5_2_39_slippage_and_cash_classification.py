"""
Unit and regression tests for Phase 5.2.39: Slippage Equivalence and Simulated Cash Classification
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

BPS_ONE_WAY = Decimal("0.000485")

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

def test_per_symbol_and_tranche_slippage_arithmetic():
    """Verify per-symbol and per-tranche slippage calculations using the turnover formula."""
    csv_path = DOCS_DIR / "PHASE5_2_39_SLIPPAGE_TURNOVER_EQUIVALENCE.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    trades = df[df["record_type"] == "SYMBOL_TRADE"]
    assert len(trades) == 8  # 4 tranches * 2 symbols each

    for _, row in trades.iterrows():
        q = Decimal(row["shares_quantity"])
        p_entry = Decimal(row["entry_reference_price_inr"])
        p_exit = Decimal(row["exit_reference_price_inr"])

        entry_exec = Decimal(row["entry_execution_price_inr"])
        exit_exec = Decimal(row["exit_execution_price_inr"])

        # Check execution prices with 4.85 bps adjustment
        exp_entry_exec = p_entry * (Decimal("1") + BPS_ONE_WAY)
        exp_exit_exec = p_exit * (Decimal("1") - BPS_ONE_WAY)
        assert abs(entry_exec - exp_entry_exec) < Decimal("0.00001")
        assert abs(exit_exec - exp_exit_exec) < Decimal("0.00001")

        # Check actual entry and exit slippage
        exp_entry_slip = q * p_entry * BPS_ONE_WAY
        exp_exit_slip = q * p_exit * BPS_ONE_WAY
        exp_actual_slip = exp_entry_slip + exp_exit_slip

        actual_entry_slip = Decimal(row["actual_entry_slippage_inr"])
        actual_exit_slip = Decimal(row["actual_exit_slippage_inr"])
        actual_total_slip = Decimal(row["total_actual_slippage_inr"])

        assert abs(actual_entry_slip - exp_entry_slip) < Decimal("0.00001")
        assert abs(actual_exit_slip - exp_exit_slip) < Decimal("0.00001")
        assert abs(actual_total_slip - exp_actual_slip) < Decimal("0.00001")

        # Entry notional is 1,000,000 -> entry slippage is always 485.00
        assert round_half_up(actual_entry_slip) == Decimal("485.00")

def test_fixed_notional_vs_turnover_based_differences():
    """Verify that the difference between turnover-based and fixed-notional slippage is Gross P&L * 0.000485."""
    csv_path = DOCS_DIR / "PHASE5_2_39_SLIPPAGE_TURNOVER_EQUIVALENCE.csv"
    df = pd.read_csv(csv_path, dtype=str)

    expected_tranche_deltas = {
        "TRANCHE_1": Decimal("0.89"),
        "TRANCHE_2": Decimal("6.15"),
        "TRANCHE_3": Decimal("1.45"),
        "TRANCHE_4": Decimal("4.05"),
    }

    subtotals = df[df["record_type"] == "TRANCHE_SUBTOTAL"]
    for _, row in subtotals.iterrows():
        t_id = row["tranche_id"]
        exp_delta = expected_tranche_deltas[t_id]
        rep_delta = Decimal(row["rounded_slippage_difference_inr"])
        assert rep_delta == exp_delta

        # Check formula: delta = Gross_P&L * 0.000485
        gross_pnl = Decimal(row["gross_realized_pnl_inr"])
        unrounded_delta = Decimal(row["slippage_difference_inr"])
        assert abs(unrounded_delta - (gross_pnl * BPS_ONE_WAY)) < Decimal("0.0001")

    # Consolidated row
    total_row = df[df["record_type"] == "CONSOLIDATED_TOTAL"].iloc[0]
    tot_actual = Decimal(total_row["rounded_actual_slippage_inr"])
    tot_fixed = Decimal(total_row["fixed_notional_slippage_inr"])
    tot_delta = Decimal(total_row["rounded_slippage_difference_inr"])

    assert tot_fixed == Decimal("7760.00")
    assert tot_actual == Decimal("7772.53")
    assert tot_delta == Decimal("12.53")
    assert tot_actual - tot_fixed == tot_delta

def test_no_double_counting_in_accounting_bases():
    """Verify Basis A vs Basis B non-duplication invariants in PHASE5_2_39_ACCOUNTING_BASIS_COMPARISON.csv."""
    csv_path = DOCS_DIR / "PHASE5_2_39_ACCOUNTING_BASIS_COMPARISON.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    basis_a = df[df["accounting_basis"] == "Basis_A_Authoritative_Reference_Price_Method"].iloc[0]
    basis_b = df[df["accounting_basis"] == "Basis_B_Alternative_Turnover_Adjusted_Scenario"].iloc[0]

    # Basis A: Slippage deducted explicitly once from raw gross
    gross_a = Decimal(basis_a["gross_realized_pnl_inr"])
    slip_a = Decimal(basis_a["modeled_slippage_inr"])
    charges_a = Decimal(basis_a["cash_statutory_charges_inr"])
    net_a = Decimal(basis_a["net_realized_pnl_inr"])
    assert gross_a == Decimal("25842.30")
    assert slip_a == Decimal("7760.00")
    assert charges_a == Decimal("17925.92")
    assert net_a == Decimal("156.36")

    # Basis B: Slippage embedded in execution gross; no second slippage deduction
    gross_b = Decimal(basis_b["gross_realized_pnl_inr"])
    charges_b = Decimal(basis_b["cash_statutory_charges_inr"])
    net_b = Decimal(basis_b["net_realized_pnl_inr"])
    assert gross_b == Decimal("18069.77")  # 25842.30 - 7772.53 = 18069.77
    assert charges_b == Decimal("17925.92")
    assert net_b == Decimal("143.83")      # 18069.77 - 17925.92 - 0.02 (half-up rounding) = 143.83

    # Delta between Basis A and Basis B net P&L is exactly the turnover slippage delta
    assert net_a - net_b == Decimal("12.53")

def test_preservation_of_policy_a_simulated_cash_balances():
    """Verify that authoritative Basis A simulated portfolio cash balances are strictly preserved."""
    csv_path = DOCS_DIR / "PHASE5_2_39_SIMULATED_CASH_CLASSIFICATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    expected_simulated_balances = {
        "TRANCHE_1": Decimal("1995404.76"),
        "TRANCHE_2": Decimal("2006263.35"),
        "TRANCHE_3": Decimal("1996558.20"),
        "TRANCHE_4": Decimal("2001930.05")
    }

    for t_id, exp_bal in expected_simulated_balances.items():
        row = df[df["tranche_id"] == t_id].iloc[0]
        assert Decimal(row["simulated_portfolio_cash_balance_inr"]) == exp_bal
        assert Decimal(row["modeled_liquidation_proceeds_inr"]) == exp_bal
        assert Decimal(row["reference_price_closing_equity_inr"]) == exp_bal
        assert row["execution_classification"] == "PRICE_REFERENCE_ONLY"
        assert row["regulatory_cash_classification"] == "SIMULATED_PORTFOLIO_CASH_BALANCE"

    tot_row = df[df["tranche_id"] == "TOTAL_FOUR_IDLE_TRANCHES"].iloc[0]
    assert Decimal(tot_row["simulated_portfolio_cash_balance_inr"]) == Decimal("8000156.36")
    assert Decimal(tot_row["modeled_liquidation_proceeds_inr"]) == Decimal("8000156.36")
    assert Decimal(tot_row["reference_price_closing_equity_inr"]) == Decimal("8000156.36")

def test_simulated_execution_terminology_audit():
    """Verify that reports and tables use strict simulated execution terminology."""
    csv_path = DOCS_DIR / "PHASE5_2_39_SIMULATED_CASH_CLASSIFICATION.csv"
    with open(csv_path, "r") as f:
        content = f.read()

    assert "SIMULATED_PORTFOLIO_CASH_BALANCE" in content
    assert "PRICE_REFERENCE_ONLY" in content
    assert "Physical Demat Cash" not in content.replace("REPLACED: Physical Demat Cash / Real Broker Cash -> Simulated Portfolio Cash", "")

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
    """Verify PHASE5_2_39_FINAL_DECISION.md declares PHASE5_2_39_SLIPPAGE_AND_CASH_CLASSIFICATION_VERIFIED."""
    decision_path = DOCS_DIR / "PHASE5_2_39_FINAL_DECISION.md"
    assert decision_path.exists()
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_39_SLIPPAGE_AND_CASH_CLASSIFICATION_VERIFIED" in content
    assert "turnover-based slippage sensitivity" in content.lower()
    assert "12.53" in content
