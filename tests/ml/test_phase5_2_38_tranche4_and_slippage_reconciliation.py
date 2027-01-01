"""
Unit and regression tests for Phase 5.2.38: Final Tranche-4 and Slippage Accounting Reconciliation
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
    """Verify OBSERVATION_ONLY, broker disabled, and 5 frozen model SHA-256 hashes."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path, "r") as f:
        sched = json.load(f)
    assert sched.get("OBSERVATION_ONLY", True) is True
    assert sched.get("STOCK_BOT_LIVE_BROKER_ENABLED", False) is False

    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for model_name, expected_hash in FROZEN_MODEL_HASHES.items():
        model_path = models_dir / model_name
        assert model_path.exists(), f"Model {model_name} missing at {model_path}"
        h = hashlib.sha256()
        with open(model_path, "rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        assert h.hexdigest() == expected_hash, f"Model hash mismatch for {model_name}"

def test_tranche_4_exact_arithmetic():
    """Verify Tranche 4 exact unrounded values and that component difference equals 1930.05."""
    df = pd.read_csv(DOCS_DIR / "PHASE5_2_38_TRANCHE4_FORENSIC_RECONCILIATION.csv", dtype=str)
    unrounded_row = df[df["order_id"] == "TRANCHE_4_TOTAL_UNROUNDED"].iloc[0]
    rounded_row = df[df["order_id"] == "TRANCHE_4_TOTAL_ROUNDED"].iloc[0]

    unrounded_gross = Decimal(unrounded_row["gross_realized_pnl_inr"])
    unrounded_cash_f = Decimal(unrounded_row["cash_statutory_charges_inr"])
    unrounded_slip = Decimal(unrounded_row["modeled_slippage_inr"])
    unrounded_tot_f = Decimal(unrounded_row["total_friction_inr"])
    unrounded_net = Decimal(unrounded_row["net_realized_pnl_inr"])

    # Verify unrounded source values
    assert unrounded_gross == Decimal("8351.530400121103")
    assert unrounded_cash_f == Decimal("4481.484")
    assert unrounded_slip == Decimal("1940.00")
    assert unrounded_tot_f == Decimal("6421.484")
    assert unrounded_net == Decimal("1930.046400121103")

    # Verify standard half-up rounding of components
    rounded_gross = round_half_up(unrounded_gross)
    rounded_cash_f = round_half_up(unrounded_cash_f)
    rounded_slip = round_half_up(unrounded_slip)
    rounded_tot_f = round_half_up(unrounded_tot_f)
    policy_a_net = round_half_up(unrounded_net)

    assert rounded_gross == Decimal("8351.53")
    assert rounded_cash_f == Decimal("4481.48")
    assert rounded_slip == Decimal("1940.00")
    assert rounded_tot_f == Decimal("6421.48")
    assert policy_a_net == Decimal("1930.05")

    # Verify component difference arithmetic: 8351.53 - 4481.48 - 1940.00 = 1930.05 EXACTLY
    component_diff = rounded_gross - rounded_cash_f - rounded_slip
    assert component_diff == Decimal("1930.05")
    assert component_diff == policy_a_net

    # Verify matching rounded row in CSV
    assert Decimal(rounded_row["gross_realized_pnl_inr"]) == Decimal("8351.53")
    assert Decimal(rounded_row["cash_statutory_charges_inr"]) == Decimal("4481.48")
    assert Decimal(rounded_row["modeled_slippage_inr"]) == Decimal("1940.00")
    assert Decimal(rounded_row["net_realized_pnl_inr"]) == Decimal("1930.05")

def test_slippage_deducted_exactly_once():
    """Verify Basis A vs Basis B slippage accounting consistency across all tranches."""
    df = pd.read_csv(DOCS_DIR / "PHASE5_2_38_SLIPPAGE_ACCOUNTING_BASIS.csv", dtype=str)
    
    for t_id in ["TRANCHE_1", "TRANCHE_2", "TRANCHE_3", "TRANCHE_4"]:
        sub = df[df["tranche_id"] == t_id]
        basis_a = sub[sub["accounting_basis"] == "Basis_A_Raw_Reference_Prices"].iloc[0]
        basis_b = sub[sub["accounting_basis"] == "Basis_B_Slippage_Adjusted_Execution_Prices"].iloc[0]

        # In Basis A, slippage is explicitly deducted from raw gross (within 1-paise commercial rounding delta)
        raw_gross = Decimal(basis_a["raw_gross_realized_pnl_inr"])
        cash_f = Decimal(basis_a["cash_statutory_friction_inr"])
        slip = Decimal(basis_a["separately_deducted_slippage_inr"])
        net_a = Decimal(basis_a["net_realized_pnl_inr"])
        diff_a = raw_gross - cash_f - slip
        assert abs(net_a - diff_a) <= Decimal("0.01")
        if t_id in ("TRANCHE_3", "TRANCHE_4"):
            assert net_a == diff_a

        # In Basis B, slippage is embedded in execution gross; no second slippage deduction
        exec_gross = Decimal(basis_b["raw_gross_realized_pnl_inr"])
        slip_b = Decimal(basis_b["separately_deducted_slippage_inr"])
        net_b = Decimal(basis_b["net_realized_pnl_inr"])
        assert slip_b == Decimal("0.00")
        diff_b = exec_gross - cash_f
        assert abs(net_b - diff_b) <= Decimal("0.01")
        if t_id in ("TRANCHE_3", "TRANCHE_4"):
            assert net_b == diff_b

        # Both bases yield identical net P&L
        assert net_a == net_b
        # Execution gross equals raw gross minus slippage
        assert exec_gross == raw_gross - slip

def test_authoritative_tranche_ledger_closing_balances():
    """Verify closing balances of all 4 idle tranches and zero residuals."""
    df = pd.read_csv(DOCS_DIR / "PHASE5_2_38_AUTHORITATIVE_TRANCHE_LEDGER.csv", dtype=str)

    expected_balances = {
        "TRANCHE_1": Decimal("1995404.76"),
        "TRANCHE_2": Decimal("2006263.35"),
        "TRANCHE_3": Decimal("1996558.20"),
        "TRANCHE_4": Decimal("2001930.05")
    }

    for t_id, exp_bal in expected_balances.items():
        row = df[df["tranche_id"] == t_id].iloc[0]
        op = Decimal(row["opening_capital_inr"])
        net = Decimal(row["policy_a_rounded_net_pnl_inr"])
        closing = Decimal(row["liquidated_closing_cash_inr"])
        assert op == Decimal("2000000.00")
        assert closing == op + net
        assert closing == exp_bal
        assert row["accounting_status"] == "EXACTLY_RECONCILED_ZERO_RESIDUAL"

def test_consolidated_capital_conservation():
    """Verify consolidated balance of Rs 8,000,156.36 with zero residual."""
    df = pd.read_csv(DOCS_DIR / "PHASE5_2_38_AUTHORITATIVE_TRANCHE_LEDGER.csv", dtype=str)
    tot_row = df[df["tranche_id"] == "TOTAL_FOUR_IDLE_TRANCHES"].iloc[0]

    tot_op = Decimal(tot_row["opening_capital_inr"])
    tot_gross = Decimal(tot_row["raw_reference_gross_pnl_inr"])
    tot_exec_pnl = Decimal(tot_row["slippage_adjusted_execution_pnl_inr"])
    tot_cash_f = Decimal(tot_row["cash_payable_charges_inr"])
    tot_slip = Decimal(tot_row["separately_deducted_slippage_inr"])
    tot_net = Decimal(tot_row["policy_a_rounded_net_pnl_inr"])
    tot_closing = Decimal(tot_row["liquidated_closing_cash_inr"])

    assert tot_op == Decimal("8000000.00")
    assert tot_gross == Decimal("25842.30")
    assert tot_exec_pnl == Decimal("18082.30")
    assert tot_cash_f == Decimal("17925.92")
    assert tot_slip == Decimal("7760.00")
    assert tot_net == Decimal("156.36")
    assert tot_closing == Decimal("8000156.36")
    assert tot_closing == tot_op + tot_net

def test_block_4_premature_settlement_prevention():
    """Verify Block 4 remains IN_PROGRESS and cannot be settled prematurely."""
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists()
    with open(sched_path, "r") as f:
        sched = json.load(f)
    s18 = sched["sessions"].get("SESSION-20261118-STAGE-B")
    assert s18 is not None
    assert s18["lifecycle_state"] != "SETTLED"
    assert s18["lifecycle_state"] in ("ACTIVE_OBSERVATION", "RUNNING", "INCOMPLETE", "BLOCKED")

def test_final_decision_token():
    """Verify PHASE5_2_38_FINAL_DECISION.md declares PHASE5_2_38_ACCOUNTING_AND_SLIPPAGE_VERIFIED."""
    decision_path = DOCS_DIR / "PHASE5_2_38_FINAL_DECISION.md"
    assert decision_path.exists()
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_38_ACCOUNTING_AND_SLIPPAGE_VERIFIED" in content
    assert "Tranche 4 exact arithmetic (8351.53 - 4481.48 - 1940.00 = 1930.05)" in content
