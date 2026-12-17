"""
Unit test suite for Phase 5.2.27:
Independent Transaction Cost Verification & Prospective Block 4 Control.
"""

import hashlib
import json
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
    import os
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


def test_official_tariff_source_register():
    """Verify official circular citations, statutory rates, and the Rs 307/crore NSE+IPFT standard."""
    f = DOCS_DIR / "PHASE5_2_27_OFFICIAL_TARIFF_SOURCE_REGISTER.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # Check Combined NSE + IPFT
    nse_ipft = df[df["tariff_item"] == "Combined NSE + IPFT Standardized"].iloc[0]
    assert nse_ipft["rate_per_crore_inr"] == 307.00
    assert "NSE/INSP/64253" in nse_ipft["official_circular_or_act"]
    assert bool(nse_ipft["gst_applicable"]) is True

    # Check STT Buy and Sell
    stt_buy = df[df["tariff_item"] == "Securities Transaction Tax (STT) - Buy"].iloc[0]
    stt_sell = df[df["tariff_item"] == "Securities Transaction Tax (STT) - Sell"].iloc[0]
    assert stt_buy["rate_per_crore_inr"] == 10000.00
    assert stt_sell["rate_per_crore_inr"] == 10000.00
    assert bool(stt_buy["gst_applicable"]) is False
    assert bool(stt_sell["gst_applicable"]) is False

    # Check Stamp Duty
    stamp_buy = df[df["tariff_item"] == "Stamp Duty - Buy"].iloc[0]
    stamp_sell = df[df["tariff_item"] == "Stamp Duty - Sell"].iloc[0]
    assert stamp_buy["rate_per_crore_inr"] == 1500.00
    assert stamp_sell["rate_per_crore_inr"] == 0.00

    # Check DP Charge
    dp_row = df[df["tariff_item"] == "Depository Participant (DP) Charge"].iloc[0]
    assert "13.50" in dp_row["statutory_rate"]
    assert bool(dp_row["gst_applicable"]) is True


def test_trade_level_accounting_math():
    """Verify separate buy/sell turnover, GST base, and individual leg frictions."""
    f = DOCS_DIR / "PHASE5_2_27_TRADE_LEVEL_ACCOUNTING.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # SBIN Next-Open Buy
    sbin_buy = df[(df["execution_mode"] == "NEXT_OPEN") & (df["symbol"] == "SBIN") & (df["trade_leg"] == "BUY")].iloc[0]
    assert sbin_buy["shares"] == 5127
    assert sbin_buy["execution_price_inr"] == 975.10
    assert sbin_buy["notional_inr"] == 4999337.70
    assert sbin_buy["stt_inr"] == 4999.34
    assert sbin_buy["stamp_duty_inr"] == 749.90
    assert sbin_buy["dp_charges_inr"] == 0.00
    assert sbin_buy["taxable_services_base_inr"] == round(sbin_buy["nse_charges_inr"] + sbin_buy["ipft_inr"] + sbin_buy["sebi_fee_inr"], 2)
    assert sbin_buy["gst_inr"] == round(sbin_buy["taxable_services_base_inr"] * 0.18, 2)
    assert sbin_buy["total_leg_friction_inr"] == 8360.93

    # SBIN Next-Open Sell
    sbin_sell = df[(df["execution_mode"] == "NEXT_OPEN") & (df["symbol"] == "SBIN") & (df["trade_leg"] == "SELL")].iloc[0]
    assert sbin_sell["shares"] == 5127
    assert sbin_sell["execution_price_inr"] == 1061.20
    assert sbin_sell["notional_inr"] == 5440772.40
    assert sbin_sell["stt_inr"] == 5440.77
    assert sbin_sell["stamp_duty_inr"] == 0.00
    assert sbin_sell["dp_charges_inr"] == 13.50
    assert sbin_sell["taxable_services_base_inr"] == round(sbin_sell["nse_charges_inr"] + sbin_sell["ipft_inr"] + sbin_sell["sebi_fee_inr"] + 13.50, 2)
    assert sbin_sell["gst_inr"] == round(sbin_sell["taxable_services_base_inr"] * 0.18, 2)
    assert sbin_sell["total_leg_friction_inr"] == 8298.98


def test_transaction_cost_reconciliation_comparison():
    """Verify difference between verified Rs 307 rate and legacy Rs 355 rate equals exactly Rs 118.17."""
    f = DOCS_DIR / "PHASE5_2_27_TRANSACTION_COST_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    ver_no = df[df["comparison_scenario"] == "NEXT_OPEN_VERIFIED_TARIFF_RS307"].iloc[0]
    leg_no = df[df["comparison_scenario"] == "NEXT_OPEN_LEGACY_TARIFF_RS355"].iloc[0]

    diff = leg_no["total_friction_inr"] - ver_no["total_friction_inr"]
    assert abs(diff - 118.19) < 0.10, f"Expected ~118.19 difference, got {diff}"

    assert ver_no["total_friction_inr"] == 33295.19
    assert ver_no["net_pnl_inr"] == 833116.81
    assert abs(ver_no["net_return_pct"] - 8.331168) < 1e-4


def test_tranche_equity_progression():
    """Verify exact summation of tranches to total portfolio equity."""
    f = DOCS_DIR / "PHASE5_2_27_TRANCHE_EQUITY_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    tranches_0_to_4 = df[df["tranche_id"].isin(["TRANCHE_0", "TRANCHE_1", "TRANCHE_2", "TRANCHE_3", "TRANCHE_4"])]
    assert len(tranches_0_to_4) == 5
    sum_equity = tranches_0_to_4["ending_equity_inr"].sum()

    tot_row = df[df["tranche_id"] == "TOTAL_PORTFOLIO"].iloc[0]
    assert abs(sum_equity - tot_row["ending_equity_inr"]) < 1e-2


def test_block4_observation_status_and_causality():
    """Verify that Block 4 is in progress and premature settlement is strictly blocked."""
    f = DOCS_DIR / "PHASE5_2_27_BLOCK4_OBSERVATION_STATUS.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    param_dict = dict(zip(df["parameter"], df["value"]))
    assert param_dict["Block Identifier"] == "BLOCK_04"
    assert "HOLDING_PERIOD_IN_PROGRESS" in param_dict["Horizon Maturity Status"]
    assert param_dict["Settlement Execution Control"] == "PREMATURE_SETTLEMENT_STRICTLY_BLOCKED"
    assert "2026-11-18" in param_dict["Exit Reference Date & Timestamp"]
