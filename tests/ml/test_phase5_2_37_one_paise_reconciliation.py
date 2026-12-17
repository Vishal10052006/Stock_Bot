"""
Phase 5.2.37 Verification Test Suite:
Final One-Paise Ledger Reconciliation & Cash Conservation.
"""

import os
import json
import hashlib
from decimal import Decimal, ROUND_HALF_UP
import pandas as pd
import pytest

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")
DATA_DIR = os.path.join(REPO_ROOT, "data")

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_governance_invariants():
    """Verify non-negotiable governance state: OBSERVATION_ONLY and LIVE_BROKER=false."""
    env_live = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert env_live == "false", "Live broker must be strictly disabled"
    models_dir = os.path.join(DATA_DIR, "models/phase5_frozen")
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = os.path.join(models_dir, fname)
        assert os.path.exists(p), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"


def test_tranche_1_one_paise_reconciliation():
    """Verify Tranche 1: unrounded gross - friction = -4595.2351... rounds half-up to -4595.24."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_37_ONE_PAISE_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path, dtype=str)

    t1 = df[df["tranche_id"] == "TRANCHE_1"].iloc[0]
    unrounded_gross = Decimal(str(t1["exact_unrounded_gross_pnl_inr"]))
    unrounded_friction = Decimal(str(t1["exact_unrounded_friction_inr"]))
    unrounded_net = unrounded_gross - unrounded_friction

    assert unrounded_net == Decimal("-4595.2351049321205")

    # Policy A: Continuous Net Rounding
    policy_a_net = unrounded_net.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    assert policy_a_net == Decimal("-4595.24")
    assert Decimal(str(t1["policy_a_continuous_rounded_net_pnl_inr"])) == Decimal("-4595.24")

    # Policy B: Discrete Component Subtraction
    rounded_gross = unrounded_gross.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rounded_friction = unrounded_friction.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    policy_b_net = rounded_gross - rounded_friction
    assert policy_b_net == Decimal("-4595.23")
    assert Decimal(str(t1["policy_b_component_rounded_net_pnl_inr"])) == Decimal("-4595.23")

    # The 1-paise delta
    assert policy_a_net - policy_b_net == Decimal("-0.01")
    assert Decimal(str(t1["one_paise_delta_inr"])) == Decimal("-0.01")

    # Closing cash balance under Policy A matches demat ledger exactly
    closing_cash = Decimal("2000000.00") + policy_a_net
    assert closing_cash == Decimal("1995404.76")
    assert Decimal(str(t1["liquidated_closing_cash_inr"])) == Decimal("1995404.76")


def test_tranche_2_one_paise_reconciliation():
    """Verify Tranche 2: unrounded gross - friction = +6263.3514... rounds half-up to +6263.35."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_37_ONE_PAISE_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path, dtype=str)

    t2 = df[df["tranche_id"] == "TRANCHE_2"].iloc[0]
    unrounded_gross = Decimal(str(t2["exact_unrounded_gross_pnl_inr"]))
    unrounded_friction = Decimal(str(t2["exact_unrounded_friction_inr"]))
    unrounded_net = unrounded_gross - unrounded_friction

    assert unrounded_net == Decimal("6263.3514938586425")

    # Policy A: Continuous Net Rounding
    policy_a_net = unrounded_net.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    assert policy_a_net == Decimal("6263.35")
    assert Decimal(str(t2["policy_a_continuous_rounded_net_pnl_inr"])) == Decimal("6263.35")

    # Policy B: Discrete Component Subtraction
    rounded_gross = unrounded_gross.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    rounded_friction = unrounded_friction.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    policy_b_net = rounded_gross - rounded_friction
    assert policy_b_net == Decimal("6263.36")
    assert Decimal(str(t2["policy_b_component_rounded_net_pnl_inr"])) == Decimal("6263.36")

    # The 1-paise delta
    assert policy_a_net - policy_b_net == Decimal("-0.01")
    assert Decimal(str(t2["one_paise_delta_inr"])) == Decimal("-0.01")

    # Closing cash balance under Policy A matches demat ledger exactly
    closing_cash = Decimal("2000000.00") + policy_a_net
    assert closing_cash == Decimal("2006263.35")
    assert Decimal(str(t2["liquidated_closing_cash_inr"])) == Decimal("2006263.35")


def test_per_tranche_authoritative_ledger():
    """Verify 7-column independent ledger across all 4 idle tranches and consolidated total."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_37_IDLE_TRANCHE_LEDGER.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    for idx, row in df.iterrows():
        if row["tranche_id"] == "TOTAL_FOUR_IDLE_TRANCHES":
            continue
        c_open = Decimal(str(row["opening_capital_inr"]))
        g_pnl = Decimal(str(row["gross_realized_pnl_inr"]))
        cash_f = Decimal(str(row["cash_payable_friction_inr"]))
        slip = Decimal(str(row["modeled_slippage_inr"]))
        tot_f = Decimal(str(row["total_friction_inr"]))
        n_pnl = Decimal(str(row["net_realized_pnl_inr"]))
        c_close = Decimal(str(row["liquidated_closing_cash_inr"]))

        # Check friction composition
        assert cash_f + slip == tot_f
        # Check cash conservation
        assert c_open + n_pnl == c_close
        assert row["accounting_status"] == "EXACTLY_RECONCILED_ZERO_RESIDUAL"


def test_consolidated_capital_conservation():
    """Verify consolidated capital: opening 8M + net 156.36 = liquidated cash 8,000,156.36 (zero residual)."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_37_IDLE_TRANCHE_LEDGER.csv")
    df = pd.read_csv(csv_path)

    tot = df[df["tranche_id"] == "TOTAL_FOUR_IDLE_TRANCHES"].iloc[0]
    c_open = Decimal(str(tot["opening_capital_inr"]))
    g_pnl = Decimal(str(tot["gross_realized_pnl_inr"]))
    cash_f = Decimal(str(tot["cash_payable_friction_inr"]))
    slip = Decimal(str(tot["modeled_slippage_inr"]))
    tot_f = Decimal(str(tot["total_friction_inr"]))
    n_pnl = Decimal(str(tot["net_realized_pnl_inr"]))
    c_close = Decimal(str(tot["liquidated_closing_cash_inr"]))

    assert c_open == Decimal("8000000.00")
    assert g_pnl == Decimal("25842.30")
    assert cash_f == Decimal("17925.94")
    assert slip == Decimal("7760.00")
    assert tot_f == Decimal("25685.94")
    assert n_pnl == Decimal("156.36")
    assert c_close == Decimal("8000156.36")
    assert c_open + n_pnl == c_close


def test_rounding_policy_consistency():
    """Verify that Policy A conserves cash while Policy B artificially inflates cash by 2 paise."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_37_ROUNDING_POLICY_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    pol_a = df[df["accounting_policy_id"] == "POLICY_A_NET_DIFFERENCE_CONTINUOUS_ROUNDING"].iloc[0]
    assert Decimal(str(pol_a["consolidated_net_pnl_inr"])) == Decimal("156.36")
    assert Decimal(str(pol_a["consolidated_closing_cash_inr"])) == Decimal("8000156.36")
    assert "100% CONSERVED" in pol_a["cash_conservation_status"]

    pol_b = df[df["accounting_policy_id"] == "POLICY_B_COMPONENT_LEVEL_ROUNDED_DISPLAY"].iloc[0]
    assert Decimal(str(pol_b["consolidated_net_pnl_inr"])) == Decimal("156.38")
    assert Decimal(str(pol_b["consolidated_closing_cash_inr"])) == Decimal("8000156.38")
    assert "VIOLATED" in pol_b["cash_conservation_status"]


def test_no_synthetic_entries_or_transfers():
    """Verify that no synthetic plugs or inter-tranche transfers exist in any ledger."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_36_IDLE_TRANCHE_PROVENANCE.csv")
    df = pd.read_csv(csv_path)

    for idx, row in df.iterrows():
        assert Decimal(str(row["capital_transfers_or_adjustments_inr"])) == Decimal("0.00")


def test_block_4_premature_settlement_prevention():
    """Verify Block 4 is strictly IN_PROGRESS and premature settlement is prevented."""
    sched_path = os.path.join(REPO_ROOT, "paper/sessions/scheduler_state.json")
    assert os.path.exists(sched_path)
    with open(sched_path, "r") as f:
        sched = json.load(f)
    s18 = sched["sessions"].get("SESSION-20261118-STAGE-B")
    assert s18 is not None
    assert s18["lifecycle_state"] != "SETTLED"
    assert s18["lifecycle_state"] in ("ACTIVE_OBSERVATION", "RUNNING", "INCOMPLETE", "BLOCKED")


def test_final_decision_token():
    """Verify PHASE5_2_37_FINAL_DECISION.md declares PHASE5_2_37_LEDGER_RECONCILIATION_VERIFIED."""
    decision_path = os.path.join(DOCS_DIR, "PHASE5_2_37_FINAL_DECISION.md")
    assert os.path.exists(decision_path)
    with open(decision_path, "r") as f:
        content = f.read()
    assert "PHASE5_2_37_LEDGER_RECONCILIATION_VERIFIED" in content
    assert "Tranche 1 net P&L (-₹4,595.24) and Tranche 2 net P&L (+₹6,263.35)" in content
    assert "Policy A (Net-Difference Continuous Rounding / Cash-Conservation Standard)" in content
