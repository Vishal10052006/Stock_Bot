"""
Unit and regression tests for Phase 5.2.40: Final Basis A/B Rounding Reconciliation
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

def test_unrounded_source_ledger_reconstruction():
    """Verify reconstruction of Basis A and Basis B from exact unrounded order-level source records."""
    csv_path = DOCS_DIR / "PHASE5_2_40_BASIS_A_B_UNROUNDED_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    expected_basis_a_nets = {
        "TRANCHE_1": Decimal("-4595.24"),
        "TRANCHE_2": Decimal("6263.35"),
        "TRANCHE_3": Decimal("-3441.80"),
        "TRANCHE_4": Decimal("1930.05")
    }

    expected_basis_b_nets = {
        "TRANCHE_1": Decimal("-4596.12"),
        "TRANCHE_2": Decimal("6257.20"),
        "TRANCHE_3": Decimal("-3443.25"),
        "TRANCHE_4": Decimal("1926.00")
    }

    for t_id in ["TRANCHE_1", "TRANCHE_2", "TRANCHE_3", "TRANCHE_4"]:
        row = df[df["tranche_id"] == t_id].iloc[0]

        # Verify unrounded source values are present and not zero
        raw_gross = Decimal(row["unrounded_raw_gross_pnl_inr"])
        cash_f = Decimal(row["unrounded_cash_charges_inr"])
        fixed_slip = Decimal(row["fixed_notional_slippage_inr"])
        turnover_slip = Decimal(row["unrounded_turnover_slippage_inr"])
        net_a_unrounded = Decimal(row["unrounded_basis_a_net_pnl_inr"])
        net_b_unrounded = Decimal(row["unrounded_basis_b_net_pnl_inr"])

        # Check Basis A exact unrounded arithmetic
        assert abs(net_a_unrounded - (raw_gross - cash_f - fixed_slip)) < Decimal("0.00001")
        assert round_half_up(net_a_unrounded) == expected_basis_a_nets[t_id]
        assert Decimal(row["rounded_basis_a_net_pnl_inr"]) == expected_basis_a_nets[t_id]

        # Check Basis B exact unrounded arithmetic
        exec_gross = Decimal(row["unrounded_exec_gross_pnl_inr"])
        assert abs(exec_gross - (raw_gross - turnover_slip)) < Decimal("0.00001")
        assert abs(net_b_unrounded - (exec_gross - cash_f)) < Decimal("0.00001")
        assert round_half_up(net_b_unrounded) == expected_basis_b_nets[t_id]
        assert Decimal(row["rounded_basis_b_net_pnl_inr"]) == expected_basis_b_nets[t_id]

        # Check simulated closing cash conservation
        assert Decimal(row["basis_a_simulated_closing_cash_inr"]) == Decimal("2000000.00") + expected_basis_a_nets[t_id]
        assert Decimal(row["basis_b_simulated_closing_cash_inr"]) == Decimal("2000000.00") + expected_basis_b_nets[t_id]

def test_basis_b_two_paise_resolution():
    """Verify that under Basis B, sum of per-tranche rounded net P&L is +Rs 143.83 and closing cash is Rs 8,000,143.83."""
    csv_path = DOCS_DIR / "PHASE5_2_40_BASIS_B_DISCREPANCY_RESOLUTION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    ledger_path = DOCS_DIR / "PHASE5_2_40_BASIS_A_B_UNROUNDED_LEDGER.csv"
    df_ledger = pd.read_csv(ledger_path, dtype=str)

    # Sum of per-tranche rounded Basis B net P&L
    tranches = df_ledger[df_ledger["tranche_id"] != "TOTAL_FOUR_IDLE_TRANCHES"]
    sum_net_b = sum(Decimal(row["rounded_basis_b_net_pnl_inr"]) for _, row in tranches.iterrows())
    sum_cash_b = sum(Decimal(row["basis_b_simulated_closing_cash_inr"]) for _, row in tranches.iterrows())

    # In Basis B, sum of rounded nets is EXACTLY 143.83
    assert sum_net_b == Decimal("143.83")
    assert sum_cash_b == Decimal("8000143.83")

    # Consolidated row in ledger must match
    tot_row = df_ledger[df_ledger["tranche_id"] == "TOTAL_FOUR_IDLE_TRANCHES"].iloc[0]
    assert Decimal(tot_row["rounded_basis_b_net_pnl_inr"]) == Decimal("143.83")
    assert Decimal(tot_row["basis_b_simulated_closing_cash_inr"]) == Decimal("8000143.83")

    # Step 1: Execution gross display was 18069.77 vs true rounded 18069.76 (+0.01)
    step1 = df[df["step_id"] == "STEP_1_EXECUTION_GROSS_AUDIT"].iloc[0]
    assert step1["discrepancy_contribution_inr"] == "+0.01"

    # Step 3: Tranche 3 continuous net rounding gives -3443.25 vs component diff -3443.24 (+0.01)
    step3 = df[df["step_id"] == "STEP_3_TRANCHE3_ROUNDING_AUDIT"].iloc[0]
    assert step3["discrepancy_contribution_inr"] == "+0.01"

    # Combined delta is exactly +0.02 (143.85 - 143.83)
    assert Decimal(step1["discrepancy_contribution_inr"]) + Decimal(step3["discrepancy_contribution_inr"]) == Decimal("0.02")

def test_basis_a_consolidation_audit():
    """Verify Basis A consolidation: authoritative cash ledger (+Rs 156.36) vs component arithmetic (+Rs 156.38)."""
    csv_path = DOCS_DIR / "PHASE5_2_40_BASIS_A_CONSOLIDATION_AUDIT.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path, dtype=str)

    layer1 = df[df["consolidation_layer"] == "LAYER_1_UNROUNDED_CONSOLIDATED"].iloc[0]
    layer2 = df[df["consolidation_layer"] == "LAYER_2_SUM_OF_ROUNDED_TRANCHES"].iloc[0]
    layer3 = df[df["consolidation_layer"] == "LAYER_3_ROUNDED_AGGREGATE_COMPONENTS"].iloc[0]

    # Layer 1: True unrounded net P&L rounds to 156.36
    assert Decimal(layer1["rounded_net_pnl_inr"]) == Decimal("156.36")
    assert Decimal(layer1["simulated_cash_balance_inr"]) == Decimal("8000156.36")

    # Layer 2: Authoritative sum of rounded tranche balances is 156.36
    assert Decimal(layer2["rounded_net_pnl_inr"]) == Decimal("156.36")
    assert Decimal(layer2["simulated_cash_balance_inr"]) == Decimal("8000156.36")

    # Layer 3: Display-only aggregate component subtraction produces 156.38
    assert Decimal(layer3["net_pnl_result_inr"]) == Decimal("156.38")
    assert Decimal(layer3["rounded_net_pnl_inr"]) == Decimal("156.38")

    # Delta between display component arithmetic and cash ledger is exactly Rs 0.02
    assert Decimal(layer3["net_pnl_result_inr"]) - Decimal(layer2["rounded_net_pnl_inr"]) == Decimal("0.02")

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
    """Verify PHASE5_2_40_FINAL_DECISION.md declares PHASE5_2_40_ROUNDING_RECONCILIATION_VERIFIED."""
    decision_path = DOCS_DIR / "PHASE5_2_40_FINAL_DECISION.md"
    assert decision_path.exists()
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_40_ROUNDING_RECONCILIATION_VERIFIED" in content
    assert "Basis B discrepancy resolution" in content
    assert "143.83" in content
    assert "156.36" in content
