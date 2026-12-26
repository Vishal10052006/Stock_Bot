"""
Phase 5.2.33 Verification Test Suite:
Final Cost Ledger Reconciliation & Prospective Block Lineage Audit.
"""

import os
import hashlib
from decimal import Decimal, ROUND_HALF_UP
import pandas as pd
import pytest

REPO_ROOT = "/home/vishal-rajbans/STOCK_MODEL/Stock_Bot"
DOCS_DIR = os.path.join(REPO_ROOT, "docs")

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
    models_dir = os.path.join(REPO_ROOT, "data/models/phase5_frozen")
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = os.path.join(models_dir, fname)
        assert os.path.exists(p), f"Missing frozen model: {p}"
        with open(p, "rb") as f:
            h = hashlib.sha256(f.read()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}"


def test_gst_rounding_at_all_billing_units():
    """Verify GST calculations across per-charge, continuous aggregate, and per-leg presentations."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_GST_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Check that aggregate taxable base is 781.39 (not 781.46)
    agg_row = df[df["billing_convention"] == "CONTINUOUS_AGGREGATE_BASE"].iloc[0]
    assert Decimal(str(agg_row["taxable_services_base_inr"])) == Decimal("781.39")
    assert Decimal(str(agg_row["calculated_gst_inr"])) == Decimal("140.65")

    # Check per-leg sum is 140.66
    leg_row = df[df["billing_convention"] == "PER_LEG_CONTRACT_NOTE_DISPLAY"].iloc[0]
    assert Decimal(str(leg_row["calculated_gst_inr"])) == Decimal("140.66")

    # Check variance bridge is exactly 0.01
    bridge_row = df[df["billing_convention"] == "VARIANCE_BRIDGE_PER_LEG_VS_AGGREGATE"].iloc[0]
    assert Decimal(str(bridge_row["calculated_gst_inr"])) == Decimal("0.01")

    # Check that erroneous 781.46 base yields 140.6628 (which rounds to 140.66, proving narrative error in 5.2.32)
    err_row = df[df["billing_convention"] == "PHASE_5_2_32_ERRONEOUS_TEXT_ENTRY"].iloc[0]
    assert Decimal(str(err_row["exact_gst_18pct_inr"])) == Decimal("140.6628")


def test_regulatory_cost_schedule_arithmetic():
    """Verify market infrastructure charge sum: NSE (640.51) + IPFT (0.02) + SEBI (20.86) = 661.39."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_REGULATORY_CHARGES_RECONCILIATION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    nse = Decimal(str(df[df["charge_id"] == "NSE_TRANSACTION_CHARGES"]["displayed_component_inr"].iloc[0]))
    ipft = Decimal(str(df[df["charge_id"] == "IPFT_CONTRIBUTION"]["displayed_component_inr"].iloc[0]))
    sebi = Decimal(str(df[df["charge_id"] == "SEBI_TURNOVER_FEES"]["displayed_component_inr"].iloc[0]))

    true_sum = nse + ipft + sebi
    assert true_sum == Decimal("661.39")

    # Verify that the plug 661.12 is flagged with discrepancy +0.27
    subtotal_row = df[df["charge_id"] == "SUBTOTAL_EXCHANGE_REGULATORY"].iloc[0]
    assert Decimal(str(subtotal_row["displayed_component_inr"])) == Decimal("661.39")
    assert Decimal(str(subtotal_row["phase_5_2_32_reported_inr"])) == Decimal("661.12")
    assert Decimal(str(subtotal_row["discrepancy_vs_true_sum_inr"])) == Decimal("-0.27")


def test_stt_rule_4_rounding_and_billing_units():
    """Verify STT Rule 4 rounding at individual leg vs contract-note aggregate level."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_STT_BILLING_UNIT_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    buy_subtotal = df[df["billing_unit"] == "BUY_SIDE_AGGREGATE_CONTRACT_NOTE"].iloc[0]
    assert Decimal(str(buy_subtotal["statutory_settlement_level_inr"])) == Decimal("9999.00")

    sell_subtotal = df[df["billing_unit"] == "SELL_SIDE_AGGREGATE_CONTRACT_NOTE"].iloc[0]
    assert Decimal(str(sell_subtotal["statutory_settlement_level_inr"])) == Decimal("10865.00")

    contract_total = df[df["billing_unit"] == "COMBINED_PORTFOLIO_CONTRACT_NOTE"].iloc[0]
    assert Decimal(str(contract_total["statutory_settlement_level_inr"])) == Decimal("20864.00")
    assert Decimal(str(contract_total["rule_4_rounded_leg_inr"])) == Decimal("20863.00")


def test_method_a_integer_share_reconstruction():
    """Verify Method A integer-share positions (1,030 SBIN + 811 AXIS), gross P&L, and friction."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_METHOD_A_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    tot_row = df[df["position_id"] == "METHOD_A_TRANCHE_3_TOTAL"].iloc[0]
    assert Decimal(str(tot_row["notional_inr"])) == Decimal("4180118.10")
    assert Decimal(str(tot_row["gross_pnl_inr"])) == Decimal("173594.70")
    assert Decimal(str(tot_row["total_leg_friction_inr"])) == Decimal("6868.62")

    # Net P&L = 173594.70 - 6868.62 = 166726.08
    net_pnl = Decimal(str(tot_row["gross_pnl_inr"])) - Decimal(str(tot_row["total_leg_friction_inr"]))
    assert net_pnl == Decimal("166726.08")


def test_method_b_pro_rata_scaling():
    """Verify Method B continuous 20% pro-rata scaling."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_METHOD_B_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    friction_b = Decimal(str(df[df["component_name"] == "Total Modeled Friction"]["method_b_20pct_tranche_inr"].iloc[0]))
    gross_b = Decimal(str(df[df["component_name"] == "Gross Modeled P&L"]["method_b_20pct_tranche_inr"].iloc[0]))
    net_b = Decimal(str(df[df["component_name"] == "Net Modeled P&L"]["method_b_20pct_tranche_inr"].iloc[0]))

    assert friction_b == Decimal("6743.58")
    assert gross_b == Decimal("173282.40")
    assert net_b == Decimal("166538.82")
    assert gross_b - friction_b == net_b


def test_method_variance_bridge_zero_residual():
    """Verify exact line-item variance bridge between Method A and Method B."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_METHOD_VARIANCE_BRIDGE.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    fixed_delta = Decimal(str(df[df["component_name"] == "Subtotal Fixed Retail Fee Overhead"]["variance_inr"].iloc[0]))
    var_delta = Decimal(str(df[df["component_name"] == "Subtotal Variable Turnover Charges"]["variance_inr"].iloc[0]))
    friction_delta = Decimal(str(df[df["component_name"] == "Total Portfolio Friction Delta"]["variance_inr"].iloc[0]))
    gross_delta = Decimal(str(df[df["component_name"] == "Gross Modeled P&L"]["variance_inr"].iloc[0]))
    net_delta = Decimal(str(df[df["component_name"] == "Net Modeled P&L Variance"]["variance_inr"].iloc[0]))

    assert fixed_delta == Decimal("113.28")
    assert var_delta == Decimal("11.76")
    assert friction_delta == Decimal("125.04")
    assert fixed_delta + var_delta == friction_delta

    assert gross_delta == Decimal("312.30")
    assert net_delta == Decimal("187.26")
    assert gross_delta - friction_delta == net_delta


def test_block_lineage_and_horizon_invariance():
    """Verify Block 3 corrected dates (Nov 04-11) and Block 4 active in-progress status."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_BLOCK_LINEAGE_AUDIT.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    # Block 3 checks
    b3 = df[df["block_id"] == "BLOCK_03"].iloc[0]
    assert b3["signal_date"] == "2026-11-03"
    assert "2026-11-04" in b3["entry_timestamp"]
    assert "2026-11-11" in b3["exit_timestamp"]
    assert b3["block_status"] == "SETTLED"
    assert b3["candidate_1_return_pct"] == "+8.3269%"

    # Block 4 checks
    b4 = df[df["block_id"] == "BLOCK_04"].iloc[0]
    assert b4["signal_date"] == "2026-11-11"
    assert b4["block_status"] == "IN_PROGRESS"
    assert b4["candidate_1_return_pct"] == "PENDING_MATURITY"

    # Verify no premature settlement for Block 4
    assert b4["block_status"] != "SETTLED"

    # Check total settled count is exactly 3/40
    settled_count = (df["block_status"] == "SETTLED").sum()
    assert settled_count == 3
    in_prog_count = (df["block_status"] == "IN_PROGRESS").sum()
    assert in_prog_count == 1
    future_count = (df["block_status"] == "AWAITING_FUTURE_SESSIONS").sum()
    assert future_count == 36


def test_duplicate_and_missing_transaction_detection():
    """Verify raw chunks and trade records contain exactly 2 unique buy legs and 2 unique sell legs."""
    csv_path = os.path.join(DOCS_DIR, "PHASE5_2_33_METHOD_A_RECONSTRUCTION.csv")
    assert os.path.exists(csv_path)
    df = pd.read_csv(csv_path)

    legs = df[df["side"].isin(["BUY", "SELL"])]
    assert len(legs) == 4
    assert len(legs["position_id"].unique()) == 4

    buy_legs = legs[legs["side"] == "BUY"]
    sell_legs = legs[legs["side"] == "SELL"]
    assert set(buy_legs["symbol"]) == {"SBIN", "AXISBANK"}
    assert set(sell_legs["symbol"]) == {"SBIN", "AXISBANK"}

    # Quantity matching: bought shares == sold shares
    for sym in ["SBIN", "AXISBANK"]:
        b_qty = buy_legs[buy_legs["symbol"] == sym]["shares"].iloc[0]
        s_qty = sell_legs[sell_legs["symbol"] == sym]["shares"].iloc[0]
        assert b_qty == s_qty, f"Mismatched share quantity for {sym}"
