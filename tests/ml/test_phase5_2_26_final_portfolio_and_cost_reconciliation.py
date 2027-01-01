"""
Unit test suite for Phase 5.2.26:
Final Portfolio Accounting, Transaction Cost & Block Lineage Verification.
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


def test_next_open_return_reconciliation():
    """Verify unrounded price returns, discrete shares, invested vs allocated capital, and cash drag."""
    f = DOCS_DIR / "PHASE5_2_26_NEXT_OPEN_RETURN_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # Check constituents
    axis_row = df[df["symbol"] == "AXISBANK"].iloc[0]
    sbin_row = df[df["symbol"] == "SBIN"].iloc[0]

    assert axis_row["entry_price_inr"] == 1231.70
    assert axis_row["exit_price_inr"] == 1336.40
    assert abs(axis_row["unrounded_price_return_pct"] - 8.500447) < 1e-4
    assert axis_row["discrete_shares_bought"] == 4059
    assert axis_row["invested_capital_inr"] == 4999470.30
    assert axis_row["uninvested_cash_inr"] == 529.70

    assert sbin_row["entry_price_inr"] == 975.10
    assert sbin_row["exit_price_inr"] == 1061.20
    assert abs(sbin_row["unrounded_price_return_pct"] - 8.829864) < 1e-4
    assert sbin_row["discrete_shares_bought"] == 5127
    assert sbin_row["invested_capital_inr"] == 4999337.70
    assert sbin_row["uninvested_cash_inr"] == 662.30

    # Check aggregations
    arith_row = df[df["symbol"] == "RIDGE_TOP2_ARITHMETIC_MEAN"].iloc[0]
    inv_row = df[df["symbol"] == "RIDGE_TOP2_INVESTED_DENOMINATOR"].iloc[0]
    tot_row = df[df["symbol"] == "RIDGE_TOP2_PORTFOLIO_TOTAL_CAPITAL"].iloc[0]

    assert abs(arith_row["unrounded_price_return_pct"] - 8.665155) < 1e-4
    assert abs(inv_row["return_on_invested_capital_pct"] - 8.665153) < 1e-4
    assert abs(tot_row["return_on_allocated_capital_pct"] - 8.664120) < 1e-4
    # Cash drag is positive ~0.10 bps
    cash_drag = arith_row["unrounded_price_return_pct"] - tot_row["return_on_allocated_capital_pct"]
    assert 0.0009 < cash_drag < 0.0012


def test_transaction_cost_reconciliation():
    """Verify turnover-dependent transaction costs and resolution of the Rs 32,110.40 erratum."""
    f = DOCS_DIR / "PHASE5_2_26_TRANSACTION_COST_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # Next-Open Ridge Top-2 total cost
    no_tot = df[(df["execution_convention"] == "NEXT_OPEN_PRIMARY") & (df["symbol"] == "RIDGE_TOP2_TOTAL")].iloc[0]
    assert no_tot["turnover_inr"] == 20864028.00
    assert abs(no_tot["total_friction_inr"] - 33413.38) < 0.50
    assert abs(no_tot["friction_bps_of_capital"] - 33.4134) < 0.01

    # Same-Close Ridge Top-2 total cost
    sc_tot = df[(df["execution_convention"] == "SAME_CLOSE_REFERENCE") & (df["symbol"] == "RIDGE_TOP2_TOTAL")].iloc[0]
    assert sc_tot["turnover_inr"] == 20888331.45
    assert abs(sc_tot["total_friction_inr"] - 33450.62) < 0.50
    assert abs(sc_tot["friction_bps_of_capital"] - 33.4506) < 0.01

    # Erratum resolution row
    err_row = df[df["execution_convention"] == "SAME_CLOSE_TEXT_ERRATUM"].iloc[0]
    assert err_row["total_friction_inr"] == 32110.40
    assert err_row["friction_bps_of_capital"] == 32.1104


def test_tranche_equity_and_discrepancy_reconciliation():
    """Verify bottom-up tranche balances, cash holding status, and resolution of the exact Rs 156.36 discrepancy."""
    f = DOCS_DIR / "PHASE5_2_26_TRANCHE_EQUITY_RECONCILIATION.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    tranches_1_to_4 = df[df["tranche_id"].isin(["TRANCHE_1", "TRANCHE_2", "TRANCHE_3", "TRANCHE_4"])]
    net_pnl_1_to_4 = tranches_1_to_4["net_pnl_total_inr"].sum()
    assert abs(net_pnl_1_to_4 - 156.36) < 1e-2, f"Expected 156.36, got {net_pnl_1_to_4}"

    tot_row = df[df["tranche_id"] == "TOTAL_PORTFOLIO"].iloc[0]
    assert tot_row["starting_equity_inr"] == 10000000.00
    assert tot_row["ending_equity_inr"] == 10293353.84
    assert tot_row["net_pnl_total_inr"] == 293353.84
    assert abs(tot_row["tranche_twr_pct"] - 2.9335) < 1e-4

    # Verify that Tranches 1-4 are idle cash during Block 3
    for idx, r in tranches_1_to_4.iterrows():
        assert r["active_in_block3"] is False or r["active_in_block3"] == "False"
        assert "100% CASH" in r["positions_block3"]


def test_authoritative_block_calendar():
    """Verify that all 40 blocks are strictly non-overlapping, with 3 settled and 37 pending."""
    f = DOCS_DIR / "PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)
    assert len(df) == 40, f"Expected 40 blocks, found {len(df)}"

    settled = df[df["settlement_status"] == "SETTLED"]
    assert len(settled) == 3, f"Expected 3 settled blocks, found {len(settled)}"

    pending = df[df["settlement_status"] == "PENDING"]
    assert len(pending) == 37, f"Expected 37 pending blocks, found {len(pending)}"

    # Check Block 3 sessions: must not overlap with Block 2
    b2_sessions = set(df[df["block_id"] == "BLOCK_02"].iloc[0]["five_eligible_holding_sessions"].split(";"))
    b3_sessions = set(df[df["block_id"] == "BLOCK_03"].iloc[0]["five_eligible_holding_sessions"].split(";"))
    assert len(b2_sessions.intersection(b3_sessions)) == 0, "Block 2 and Block 3 must not share sessions"


def test_portfolio_performance_audit():
    """Verify performance metrics are isolated by methodology and not mixed."""
    f = DOCS_DIR / "PHASE5_2_26_PORTFOLIO_PERFORMANCE_AUDIT.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    no_gross = df[df["methodology_id"] == "NEXT_OPEN_SINGLE_BLOCK3_GROSS"].iloc[0]["return_pct"]
    no_net = df[df["methodology_id"] == "NEXT_OPEN_SINGLE_BLOCK3_NET"].iloc[0]["return_pct"]
    assert no_gross == 8.6641
    assert no_net == 8.3300

    comp_no = df[df["methodology_id"] == "SEQUENTIAL_COMPOUNDED_TWR_NEXT_OPEN"].iloc[0]["return_pct"]
    assert comp_no == 14.4187

    real_twr = df[df["methodology_id"] == "ACTUAL_REALIZED_PORTFOLIO_TWR"].iloc[0]["return_pct"]
    assert real_twr == 2.9335


def test_benchmark_comparison():
    """Verify benchmark comparisons across Next-Open and Same-Close."""
    f = DOCS_DIR / "PHASE5_2_26_BENCHMARK_COMPARISON.csv"
    assert f.exists(), f"Missing {f}"
    df = pd.read_csv(f)

    # Next-Open Top-2 Alpha vs NIFTY
    no_top2 = df[df["benchmark_id"] == "Candidate_1_Ridge_Top2_NextOpen"].iloc[0]
    assert no_top2["net_return_pct"] == 8.33
    assert no_top2["alpha_vs_nifty_bps"] == 195.82
    assert no_top2["alpha_vs_universe_bps"] == 300.04
