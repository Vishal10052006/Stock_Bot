"""
Unit test suite for Phase 5.2.28:
Final 2026 Tariff Correction & Accounting Certification.

Tests cover:
1. Governance locks and frozen model cryptographic hashes.
2. Official 2026 NSE cash market tariff schedule (NSE/FA/73061: Rs 306.99 + Rs 0.01 = Rs 307.00/Cr).
3. Basis point conversion audit (elimination of 10x typographical error: 0.00307% = 0.307 bps).
4. Trade-level cost accounting (STT on buy+sell, Stamp Duty on buy, DP on sell, GST on services).
5. Exact reconciliation of Rs 118.17 (unrounded) vs Rs 118.19 (leg-rounded) delta (Rs 0.02 rounding variance).
6. Multi-tranche bottom-up portfolio equity summation to Rs 10,293,383.46 with zero residual.
7. Historical correction register audit trail (CORR-01 through CORR-07).
8. Block 4 prospective horizon controls (Session 4 active, Session 5 pending, premature settlement locked).
"""

import hashlib
import os
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
DOCS_DIR = REPO_ROOT / "docs"

FROZEN_MODEL_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_governance_locks():
    """Verify strictly locked observation mode and zero live trading."""
    live_broker = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert live_broker in ("false", "0", ""), "STOCK_BOT_LIVE_BROKER_ENABLED must not be enabled"


def test_frozen_model_hashes():
    """Verify all five candidate models match frozen cryptographic SHA-256 hashes."""
    registry_file = DOCS_DIR / "PHASE5_2_21_FROZEN_CANDIDATE_REGISTRY.csv"
    assert registry_file.exists(), f"Missing {registry_file}"
    df = pd.read_csv(registry_file)
    for model_id, expected_hash in FROZEN_MODEL_HASHES.items():
        match = df[df["candidate_id"] == model_id]
        assert len(match) == 1, f"Candidate {model_id} not found in registry"
        actual_hash = match.iloc[0]["registered_sha256_hash"]
        assert actual_hash == expected_hash, f"Hash mismatch for {model_id}: {actual_hash} != {expected_hash}"


def test_official_2026_tariff_register():
    """Verify circular NSE/FA/73061, statutory rates, and component allocations."""
    f = DOCS_DIR / "PHASE5_2_28_OFFICIAL_TARIFF_REGISTER.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # 1. NSE Transaction Charge (2026 Split)
    nse_row = df[df["tariff_item"] == "NSE Transaction Charge (2026 Split)"].iloc[0]
    assert nse_row["rate_rupees_per_crore"] == 306.99
    assert abs(nse_row["rate_basis_points"] - 0.30699) < 1e-5
    assert abs(nse_row["rate_percentage"] - 0.0030699) < 1e-7
    assert "NSE/FA/73061" in nse_row["official_circular_or_act"]
    assert bool(nse_row["gst_applicable"]) is True

    # 2. IPFT Contribution (2026 Split)
    ipft_row = df[df["tariff_item"] == "Investor Protection Fund Trust (IPFT) (2026 Split)"].iloc[0]
    assert ipft_row["rate_rupees_per_crore"] == 0.01
    assert abs(ipft_row["rate_basis_points"] - 0.00001) < 1e-6
    assert "NSE/FA/73061" in ipft_row["official_circular_or_act"]
    assert bool(ipft_row["gst_applicable"]) is True

    # 3. Combined NSE + IPFT (2026 Standardized)
    comb_row = df[df["tariff_item"] == "Combined NSE + IPFT (2026 Standardized)"].iloc[0]
    assert comb_row["rate_rupees_per_crore"] == 307.00
    assert abs(comb_row["rate_basis_points"] - 0.30700) < 1e-5
    assert abs(comb_row["rate_percentage"] - 0.0030700) < 1e-7

    # 4. STT Buy and Sell
    stt_buy = df[df["tariff_item"] == "Securities Transaction Tax (STT) - Buy"].iloc[0]
    stt_sell = df[df["tariff_item"] == "Securities Transaction Tax (STT) - Sell"].iloc[0]
    assert stt_buy["rate_rupees_per_crore"] == 10000.00
    assert stt_buy["rate_basis_points"] == 10.00
    assert stt_buy["rate_percentage"] == 0.10
    assert bool(stt_buy["gst_applicable"]) is False
    assert stt_sell["rate_rupees_per_crore"] == 10000.00
    assert stt_sell["rate_basis_points"] == 10.00
    assert stt_sell["rate_percentage"] == 0.10
    assert bool(stt_sell["gst_applicable"]) is False

    # 5. Stamp Duty Buy and Sell
    stamp_buy = df[df["tariff_item"] == "Stamp Duty - Buy"].iloc[0]
    stamp_sell = df[df["tariff_item"] == "Stamp Duty - Sell"].iloc[0]
    assert stamp_buy["rate_rupees_per_crore"] == 1500.00
    assert stamp_buy["rate_basis_points"] == 1.50
    assert bool(stamp_buy["gst_applicable"]) is False
    assert stamp_sell["rate_rupees_per_crore"] == 0.00

    # 6. SEBI Turnover Fee
    sebi_row = df[df["tariff_item"] == "SEBI Turnover Regulatory Fee"].iloc[0]
    assert sebi_row["rate_rupees_per_crore"] == 10.00
    assert abs(sebi_row["rate_basis_points"] - 0.01000) < 1e-5
    assert bool(sebi_row["gst_applicable"]) is True


def test_basis_point_conversion_audit_and_10x_typo_correction():
    """Verify mathematical definitions: 1 bps = 0.01% = 0.0001, eliminating the 10x typo."""
    f = DOCS_DIR / "PHASE5_2_28_BASIS_POINT_CONVERSION_AUDIT.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    for _, row in df.iterrows():
        dec = float(row["decimal_fraction"])
        pct = float(row["percentage"])
        bps = float(row["basis_points"])

        # Check percentage = decimal * 100
        assert abs(pct - dec * 100.0) < 1e-6
        # Check basis points = decimal * 10,000 = pct * 100
        assert abs(bps - dec * 10000.0) < 1e-4
        assert abs(bps - pct * 100.0) < 1e-4

    # Check specific 10x typo correction for combined Rs 307
    comb_audit = df[df["parameter_name"] == "Combined NSE + IPFT (2026 Standardized)"].iloc[0]
    assert abs(float(comb_audit["basis_points"]) - 0.307) < 1e-5
    assert float(comb_audit["phase5_2_27_reported_bps"]) == 3.07
    assert comb_audit["conversion_status"] == "CORRECTED_IN_PHASE_5_2_28"


def test_trade_level_accounting_notionals_and_statutory_allocations():
    """Verify buy and sell trade legs, turnover notionals, and exact cost allocations."""
    f = DOCS_DIR / "PHASE5_2_28_TRADE_LEVEL_ACCOUNTING.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    no_trades = df[df["execution_mode"] == "NEXT_OPEN"]
    assert len(no_trades) == 4

    # Verify Notionals
    buy_notional = no_trades[no_trades["trade_leg"] == "BUY"]["notional_inr"].sum()
    sell_notional = no_trades[no_trades["trade_leg"] == "SELL"]["notional_inr"].sum()
    assert abs(buy_notional - 9998808.00) < 1e-2
    assert abs(sell_notional - 10865220.00) < 1e-2
    assert abs((buy_notional + sell_notional) - 20864028.00) < 1e-2

    # Verify Statutory Rules per Leg
    for _, leg in no_trades.iterrows():
        # STT = 0.1% on buy and sell
        expected_stt = round(float(leg["notional_inr"]) * 0.001, 2)
        assert abs(float(leg["stt_inr"]) - expected_stt) <= 0.01

        if leg["trade_leg"] == "BUY":
            # Stamp duty = 0.015% on buy only
            expected_stamp = round(float(leg["notional_inr"]) * 0.00015, 2)
            assert abs(float(leg["stamp_duty_inr"]) - expected_stamp) <= 0.01
            # DP charge = 0 on buy
            assert float(leg["dp_charges_inr"]) == 0.00
        else:
            # Stamp duty = 0 on sell
            assert float(leg["stamp_duty_inr"]) == 0.00
            # DP charge = 13.50 on sell per ISIN
            assert float(leg["dp_charges_inr"]) == 13.50

        # Taxable services base = NSE + IPFT + SEBI + Brokerage + DP
        calc_base = float(leg["nse_charges_inr"]) + float(leg["ipft_inr"]) + float(leg["sebi_fee_inr"]) + float(leg["brokerage_inr"]) + float(leg["dp_charges_inr"])
        assert abs(float(leg["taxable_services_base_inr"]) - round(calc_base, 2)) <= 0.02

        # GST = 18% of taxable services
        expected_gst = round(float(leg["taxable_services_base_inr"]) * 0.18, 2)
        assert abs(float(leg["gst_inr"]) - expected_gst) <= 0.02


def test_transaction_cost_reconciliation_delta_118_17_vs_118_19():
    """Verify exact resolution: Rs 118.17 (unrounded turnover) vs Rs 118.19 (sum of 4 rounded legs)."""
    f = DOCS_DIR / "PHASE5_2_28_TRANSACTION_COST_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    unrounded = df[df["comparison_scenario"] == "NEXT_OPEN_2026_TARIFF_UNROUNDED"].iloc[0]
    leg_rounded = df[df["comparison_scenario"] == "NEXT_OPEN_2026_TARIFF_LEG_ROUNDED"].iloc[0]
    legacy = df[df["comparison_scenario"] == "NEXT_OPEN_PHASE5_2_26_LEGACY_355"].iloc[0]

    # Delta between legacy and unrounded
    delta_unrounded = float(legacy["total_friction_inr"]) - float(unrounded["total_friction_inr"])
    assert abs(delta_unrounded - 118.17) < 0.02, f"Expected 118.17, got {delta_unrounded}"

    # Delta between legacy and leg_rounded
    delta_rounded = float(legacy["total_friction_inr"]) - float(leg_rounded["total_friction_inr"])
    assert abs(delta_rounded - 118.19) < 0.02, f"Expected 118.19, got {delta_rounded}"

    # Leg-rounded vs unrounded variance is exactly 0.02
    variance = float(unrounded["total_friction_inr"]) - float(leg_rounded["total_friction_inr"])
    assert abs(abs(variance) - 0.02) < 0.02

    # Verified friction values
    assert abs(float(unrounded["total_friction_inr"]) - 33295.21) < 0.02
    assert abs(float(leg_rounded["total_friction_inr"]) - 33295.19) < 0.02
    assert abs(float(legacy["total_friction_inr"]) - 33413.38) < 0.02


def test_tranche_equity_bottom_up_summation():
    """Verify that all 5 tranches sum exactly to Rs 10,293,383.46 with zero unexplained residual."""
    f = DOCS_DIR / "PHASE5_2_28_TRANCHE_EQUITY_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    tranches_0_to_4 = df[df["tranche_id"].isin(["TRANCHE_0", "TRANCHE_1", "TRANCHE_2", "TRANCHE_3", "TRANCHE_4"])]
    assert len(tranches_0_to_4) == 5

    # Sum ending equity
    sum_ending_equity = tranches_0_to_4["ending_equity_inr"].sum()
    tot_row = df[df["tranche_id"] == "TOTAL_PORTFOLIO"].iloc[0]
    expected_total = float(tot_row["ending_equity_inr"])

    assert abs(sum_ending_equity - expected_total) < 1e-4, f"Sum mismatch: {sum_ending_equity} vs {expected_total}"
    assert abs(expected_total - 10293383.46) < 1e-2

    # Verify Tranches 1-4 are 100% idle cash during Block 3
    for _, tranche in tranches_0_to_4.iterrows():
        if tranche["tranche_id"] == "TRANCHE_0":
            assert bool(tranche["active_during_block3"]) is True
            assert tranche["operational_status"] == "ACTIVE_MULTI_BLOCK_TRADING"
        else:
            assert bool(tranche["active_during_block3"]) is False
            assert tranche["operational_status"] == "IDLE_CASH_HOLDING"
            assert tranche["block3_gross_pnl_inr"] == 0.0
            assert tranche["block3_net_pnl_inr"] == 0.0


def test_historical_correction_register_completeness():
    """Verify historical correction register tracks CORR-01 through CORR-07."""
    f = DOCS_DIR / "PHASE5_2_28_HISTORICAL_CORRECTION_REGISTER.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    assert len(df) >= 7
    corr_ids = list(df["correction_id"])
    assert any("CORR-01" in cid for cid in corr_ids)
    assert any("CORR-02" in cid for cid in corr_ids)
    assert any("CORR-03" in cid for cid in corr_ids)
    assert any("CORR-04" in cid for cid in corr_ids)
    assert any("CORR-05" in cid for cid in corr_ids)
    assert any("CORR-06" in cid for cid in corr_ids)
    assert any("CORR-07" in cid for cid in corr_ids)

    # Check status
    for _, row in df.iterrows():
        status = str(row["audit_status"])
        assert "VERIFIED" in status or "CERTIFIED" in status


def test_block4_observation_status_and_causality():
    """Verify that Block 4 is actively in progress and premature settlement is strictly blocked."""
    f = DOCS_DIR / "PHASE5_2_28_BLOCK4_OBSERVATION_STATUS.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    param_dict = dict(zip(df["parameter"], df["value"]))
    assert param_dict["Block Identifier"] == "BLOCK_04"
    assert "HOLDING_PERIOD_IN_PROGRESS" in param_dict["Horizon Maturity Status"]
    assert param_dict["Settlement Control"] == "PREMATURE_SETTLEMENT_STRICTLY_BLOCKED"
    assert "2026-11-18" in param_dict["Exit Target Timestamp"]
    assert "STRICTLY_BLOCKED" in param_dict["Model Promotion Gate"]
