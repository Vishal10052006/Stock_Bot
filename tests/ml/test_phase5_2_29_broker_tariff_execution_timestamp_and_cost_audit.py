"""
Unit test suite for Phase 5.2.29:
Broker Tariff, Execution Timestamp & Trade-Level Cost Final Audit.

Tests cover:
1. Governance locks and frozen candidate model SHA-256 hashes.
2. Percentage and bps conversions (1 bps = 0.01% = 0.0001).
3. NSE/IPFT tariff split under NSE/FA/73061 (Rs 306.99 + Rs 0.01 = Rs 307.00/Cr).
4. Broker DP charge conflict resolution (Register Rs 18.50 vs Ledger Rs 13.50 vs Published Rs 20.00).
5. Brokerage per order audit (Zero promotional tier vs Rs 20.00 published standard).
6. GST taxable base composition (18% on Services, exempt from STT and Stamp Duty).
7. Buy and sell turnover notional separation and gross P&L calculation.
8. Modelled slippage per execution leg (4.85 bps historical vs 5.00 bps standard, 10 & 15 bps stress).
9. Contract-note rounding policy audit (Rs 118.17 unrounded vs Rs 118.19 leg-rounded).
10. Raw candle timestamp and price lineage (Nov 3 Close, Nov 4 Open, Nov 11 Close, chunk hashes).
11. Bottom-up multi-tranche portfolio equity summation with zero residual.
"""

import hashlib
import json
import os
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot")
DOCS_DIR = REPO_ROOT / "docs"
CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"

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


def test_upstox_official_tariff_register_and_conversions():
    """Verify statutory and broker tariff schedules, including bps/percentage identities."""
    f = DOCS_DIR / "PHASE5_2_29_UPSTOX_OFFICIAL_TARIFF_REGISTER.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # 1. NSE Cash Transaction Charge
    nse_row = df[df["tariff_id"] == "NSE_TXN_CHARGE_CASH_2026"].iloc[0]
    assert nse_row["rate_rupees_per_crore"] == 306.99
    assert abs(nse_row["rate_basis_points"] - 0.30699) < 1e-5
    assert abs(nse_row["rate_percentage"] - 0.0030699) < 1e-7
    assert "NSE/FA/73061" in nse_row["official_reference_or_circular"]
    assert bool(nse_row["gst_applicable"]) is True

    # 2. IPFT Contribution
    ipft_row = df[df["tariff_id"] == "NSE_IPFT_CONTRIBUTION_2026"].iloc[0]
    assert ipft_row["rate_rupees_per_crore"] == 0.01
    assert abs(ipft_row["rate_basis_points"] - 0.00001) < 1e-6
    assert bool(ipft_row["gst_applicable"]) is True

    # 3. Combined NSE + IPFT
    comb_row = df[df["tariff_id"] == "COMBINED_NSE_IPFT_2026"].iloc[0]
    assert comb_row["rate_rupees_per_crore"] == 307.00
    assert abs(comb_row["rate_basis_points"] - 0.30700) < 1e-5

    # 4. Standard Published Upstox Brokerage & DP Charges
    brok_std = df[df["tariff_id"] == "UPSTOX_BROKERAGE_DELIVERY_STANDARD"].iloc[0]
    assert "Rs 20 per executed order" in brok_std["rate_expression"]
    assert bool(brok_std["gst_applicable"]) is True

    dp_std = df[df["tariff_id"] == "UPSTOX_DP_CHARGE_STANDARD_PUBLISHED"].iloc[0]
    assert "Rs 20.00" in dp_std["rate_expression"]
    assert bool(dp_std["gst_applicable"]) is True

    # 5. STT & Stamp Duty
    stt_buy = df[df["tariff_id"] == "STT_DELIVERY_BUY"].iloc[0]
    assert stt_buy["rate_percentage"] == 0.10
    assert stt_buy["rate_basis_points"] == 10.00
    assert bool(stt_buy["gst_applicable"]) is False

    stamp_buy = df[df["tariff_id"] == "STAMP_DUTY_BUY"].iloc[0]
    assert stamp_buy["rate_percentage"] == 0.015
    assert stamp_buy["rate_basis_points"] == 1.50
    assert bool(stamp_buy["gst_applicable"]) is False


def test_brokerage_and_dp_conflict_reconciliation():
    """Verify resolution of DP conflicts (Rs 18.50 vs 13.50 vs 20.00) and Brokerage (Zero vs Rs 20)."""
    f = DOCS_DIR / "PHASE5_2_29_BROKERAGE_AND_DP_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # Conflict A/B (DP)
    dp_conflict = df[df["reconciliation_item"] == "CONFLICT_A_B_DP_REGISTER_VS_LEDGER"].iloc[0]
    assert dp_conflict["register_stated_value"] == 18.50
    assert dp_conflict["ledger_executed_value"] == 13.50
    assert dp_conflict["published_upstox_value"] == 20.00
    assert dp_conflict["delta_register_vs_ledger"] == 5.00
    assert dp_conflict["pre_tax_cost_impact_2_sells_inr"] == 13.00

    # Conflict D/E (Brokerage)
    brok_conflict = df[df["reconciliation_item"] == "CONFLICT_D_E_BROKERAGE_ZERO_VS_PUBLISHED"].iloc[0]
    assert brok_conflict["ledger_executed_value"] == 0.00
    assert brok_conflict["published_upstox_value"] == 20.00
    assert brok_conflict["delta_published_vs_ledger"] == 20.00
    assert brok_conflict["pre_tax_cost_impact_4_trades_inr"] == 80.00

    # Scenarios 1 & 3
    scen_1 = df[df["reconciliation_item"] == "SCENARIO_1_PHASE5_2_28_LEDGER_BASELINE"].iloc[0]
    scen_3 = df[df["reconciliation_item"] == "SCENARIO_3_UPSTOX_PUBLISHED_STANDARD_5BPS"].iloc[0]

    assert abs(scen_1["published_upstox_value"] - 33295.19) < 0.02
    assert abs(scen_3["published_upstox_value"] - 33717.89) < 0.02
    # Difference is Rs 422.70
    assert abs((scen_3["published_upstox_value"] - scen_1["published_upstox_value"]) - 422.70) < 0.02


def test_slippage_sensitivity_and_derivation():
    """Verify slippage calculations across 4.85, 5.0, 10.0, and 15.0 bps per side."""
    f = DOCS_DIR / "PHASE5_2_29_SLIPPAGE_SENSITIVITY.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    assert len(df) == 4

    # 4.85 bps row
    s_485 = df[df["scenario_id"] == "SLIPPAGE_4_85_BPS"].iloc[0]
    assert s_485["slippage_bps_per_side"] == 4.85
    assert s_485["slippage_bps_roundtrip"] == 9.70
    assert abs(s_485["total_slippage_inr"] - 10119.05) < 0.02
    assert abs(s_485["total_friction_inr"] - 33404.93) < 0.02
    assert abs(s_485["net_return_pct"] - 8.33007) < 1e-4

    # 5.00 bps row
    s_500 = df[df["scenario_id"] == "SLIPPAGE_5_00_BPS"].iloc[0]
    assert s_500["slippage_bps_per_side"] == 5.00
    assert s_500["slippage_bps_roundtrip"] == 10.00
    assert abs(s_500["total_slippage_inr"] - 10432.01) < 0.02
    assert abs(s_500["total_friction_inr"] - 33717.89) < 0.02
    assert abs(s_500["net_return_pct"] - 8.32694) < 1e-4

    # Stressed scenarios
    s_1000 = df[df["scenario_id"] == "SLIPPAGE_10_00_BPS"].iloc[0]
    s_1500 = df[df["scenario_id"] == "SLIPPAGE_15_00_BPS"].iloc[0]
    assert s_1000["net_return_pct"] > 8.20
    assert s_1500["net_return_pct"] > 8.10


def test_trade_level_cost_ledger_notionals_and_statutory_rules():
    """Verify trade-level cost ledger under Baseline and Upstox Standard."""
    f = DOCS_DIR / "PHASE5_2_29_TRADE_LEVEL_COST_LEDGER.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    assert len(df) == 4

    buy_trades = df[df["trade_side"] == "BUY"]
    sell_trades = df[df["trade_side"] == "SELL"]

    buy_notional = buy_trades["notional_inr"].sum()
    sell_notional = sell_trades["notional_inr"].sum()
    assert abs(buy_notional - 9998808.00) < 1e-2
    assert abs(sell_notional - 10865220.00) < 1e-2
    assert abs((buy_notional + sell_notional) - 20864028.00) < 1e-2

    # Statutory rules per leg
    for _, leg in df.iterrows():
        # STT = 0.1% of notional
        expected_stt = round(float(leg["notional_inr"]) * 0.001, 2)
        assert abs(float(leg["stt_inr"]) - expected_stt) <= 0.01

        if leg["trade_side"] == "BUY":
            # Stamp duty = 0.015% of notional
            expected_stamp = round(float(leg["notional_inr"]) * 0.00015, 2)
            assert abs(float(leg["stamp_duty_inr"]) - expected_stamp) <= 0.01
            assert float(leg["upstox_std_dp_charges_inr"]) == 0.00
            assert float(leg["baseline_dp_charges_inr"]) == 0.00
        else:
            assert float(leg["stamp_duty_inr"]) == 0.00
            assert float(leg["upstox_std_dp_charges_inr"]) == 20.00
            assert float(leg["baseline_dp_charges_inr"]) == 13.50

        # Brokerage per leg
        assert float(leg["upstox_std_brokerage_inr"]) == 20.00
        assert float(leg["baseline_brokerage_inr"]) == 0.00

        # GST = 18% of taxable services
        assert abs(float(leg["upstox_std_gst_inr"]) - round(float(leg["upstox_std_taxable_services_inr"]) * 0.18, 2)) <= 0.02
        assert abs(float(leg["baseline_gst_inr"]) - round(float(leg["baseline_taxable_services_inr"]) * 0.18, 2)) <= 0.02

    # Total leg frictions
    assert abs(df["baseline_total_leg_friction_rounded_inr"].sum() - 33295.19) <= 0.05
    assert abs(df["upstox_std_total_leg_friction_rounded_inr"].sum() - 33717.89) <= 0.05


def test_block3_timestamp_and_price_lineage():
    """Verify raw candle timestamps, authentic prices, chunk hashes, and convention returns."""
    f = DOCS_DIR / "PHASE5_2_29_BLOCK3_TIMESTAMP_LINEAGE.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    axis_row = df[df["symbol"] == "AXISBANK"].iloc[0]
    sbin_row = df[df["symbol"] == "SBIN"].iloc[0]

    # Verify Authentic Next-Open Entry (Nov 4 Open)
    assert axis_row["signal_close_price"] == 1232.70
    assert axis_row["authentic_entry_price"] == 1231.70
    assert "2026-11-04" in axis_row["authentic_entry_timestamp"]
    assert axis_row["authentic_exit_close_price"] == 1336.40
    assert "2026-11-11" in axis_row["authentic_exit_close_timestamp"]

    assert sbin_row["signal_close_price"] == 970.25
    assert sbin_row["authentic_entry_price"] == 975.10
    assert "2026-11-04" in sbin_row["authentic_entry_timestamp"]
    assert sbin_row["authentic_exit_close_price"] == 1061.20
    assert "2026-11-11" in sbin_row["authentic_exit_close_timestamp"]

    # Verify Convention B returns (math used)
    assert abs(axis_row["convention_b_return_pct"] - 8.5004) < 1e-3
    assert abs(sbin_row["convention_b_return_pct"] - 8.8299) < 1e-3
    avg_conv_b = (axis_row["convention_b_return_pct"] + sbin_row["convention_b_return_pct"]) / 2.0
    assert abs(avg_conv_b - 8.6652) < 1e-3

    # Verify raw chunk file hashes exist and match disk files
    for row in [axis_row, sbin_row]:
        c16_path = CHUNKS_DIR / row["chunk_16_file"]
        c17_path = CHUNKS_DIR / row["chunk_17_file"]
        assert c16_path.exists()
        assert c17_path.exists()
        assert hashlib.sha256(c16_path.read_bytes()).hexdigest() == row["chunk_16_sha256"]
        assert hashlib.sha256(c17_path.read_bytes()).hexdigest() == row["chunk_17_sha256"]


def test_contract_note_rounding_policy():
    """Verify Rs 118.17 (unrounded turnover) vs Rs 118.19 (sum of 4 rounded legs)."""
    f = DOCS_DIR / "PHASE5_2_29_ROUNDING_POLICY_AUDIT.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    unrounded = df[df["rounding_policy_tier"] == "TIER_1_UNROUNDED_AGGREGATE"].iloc[0]
    leg_rounded = df[df["rounding_policy_tier"] == "TIER_2_PER_LEG_CONTRACT_NOTE"].iloc[0]

    assert abs(unrounded["rounded_display_value_inr"] - 118.17) < 1e-4
    assert abs(leg_rounded["rounded_display_value_inr"] - 118.19) < 1e-4
    assert abs(unrounded["variance_vs_leg_sum_inr"] - (-0.02)) < 1e-4


def test_portfolio_equity_bottom_up_summation():
    """Verify bottom-up tranche equity summation with zero residual under both models."""
    f = DOCS_DIR / "PHASE5_2_29_PORTFOLIO_EQUITY_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # 1. Baseline Scenario
    base_rows = df[df["reconciliation_scenario"].str.contains("BASELINE_LEDGER_TARIFF")]
    assert len(base_rows) == 3
    t0_base = base_rows[base_rows["tranche_id"] == "TRANCHE_0"].iloc[0]
    t14_base = base_rows[base_rows["tranche_id"] == "TRANCHES_1_TO_4_IDLE_CASH"].iloc[0]
    tot_base = base_rows[base_rows["tranche_id"] == "TOTAL_PORTFOLIO_COMBINED"].iloc[0]

    sum_base = t0_base["ending_equity_inr"] + t14_base["ending_equity_inr"]
    assert abs(sum_base - tot_base["ending_equity_inr"]) < 1e-4
    assert abs(tot_base["ending_equity_inr"] - 10293383.46) < 1e-2

    # 2. Upstox Standard Scenario
    std_rows = df[df["reconciliation_scenario"].str.contains("UPSTOX_PUBLISHED_STANDARD")]
    assert len(std_rows) == 3
    t0_std = std_rows[std_rows["tranche_id"] == "TRANCHE_0"].iloc[0]
    t14_std = std_rows[std_rows["tranche_id"] == "TRANCHES_1_TO_4_IDLE_CASH"].iloc[0]
    tot_std = std_rows[std_rows["tranche_id"] == "TOTAL_PORTFOLIO_COMBINED"].iloc[0]

    sum_std = t0_std["ending_equity_inr"] + t14_std["ending_equity_inr"]
    assert abs(sum_std - tot_std["ending_equity_inr"]) < 1e-4
    assert abs(tot_std["ending_equity_inr"] - 10293306.34) < 1e-2
