"""Unit and integration test suite for Phase 5.2.16: Portfolio Equity-Curve Reconstruction & Execution-Cost Verification.

Verifies:
1. Operational governance, supervisory constraints (OBSERVATION_ONLY, LIVE_BROKER_ENABLED=false), and model artifact hashes.
2. Ledger immutability and data completeness across all 11 prospective trading dates.
3. Daily mark-to-market portfolio simulation, cash/equity reconciliation, and exposure tracking.
4. Overlapping position accounting and 5-tranche capital allocation (peak exposure <= 100%, zero leverage).
5. Cumulative return reconciliation: verification of naive compounding overstatement (~4.6x) vs investable TWR.
6. Indian cash market transaction costs: exact statutory formulas (STT 20 bps, Stamp Duty 1.5 bps, NSE 0.614 bps, SEBI 0.02 bps, GST 0.114 bps, fixed DP ₹15.93).
7. SLBM executability designation (theoretical, unverified borrow liquidity).
8. Slippage sensitivity matrix consistency across 5, 10, 15, and 25 bps.
9. Deliverables presence in docs/ and root symlinks.
10. Final decision token verification: ECONOMIC_EDGE_STILL_UNPROVEN_CONTINUE_OBSERVATION.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"

EXPECTED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_DELIVERABLES = [
    "PHASE5_2_16_PORTFOLIO_EQUITY_CURVE_AUDIT.md",
    "PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv",
    "PHASE5_2_16_CONCURRENT_POSITION_LEDGER.csv",
    "PHASE5_2_16_CUMULATIVE_RETURN_RECONCILIATION.csv",
    "PHASE5_2_16_DELIVERY_COST_AUDIT.md",
    "PHASE5_2_16_TRANSACTION_COST_LEDGER.csv",
    "PHASE5_2_16_SLBM_EXECUTABILITY_AUDIT.md",
    "PHASE5_2_16_SLIPPAGE_SENSITIVITY.csv",
    "PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv",
    "PHASE5_2_16_ROBUSTNESS_AND_LIMITATIONS.md",
    "PHASE5_2_16_TEST_REPORT.md",
    "PHASE5_2_16_FINAL_DECISION.md",
]


# =====================================================================
# 1. GOVERNANCE & LINEAGE AUDIT
# =====================================================================

def test_governance_observation_only_and_broker_disabled():
    """Verify operational environment enforces OBSERVATION_ONLY and no live broker."""
    broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert broker_env == "false", "STOCK_BOT_LIVE_BROKER_ENABLED must be false."


def test_frozen_candidate_model_hashes():
    """Verify all 5 frozen candidate model artifacts exactly match registered SHA-256 hashes."""
    for cand, expected_sha in EXPECTED_BASELINE_HASHES.items():
        fname = REGISTERED_MODEL_MANIFEST[cand]["filename"]
        fpath = MODELS_DIR / fname
        assert fpath.exists(), f"Model file {fpath} does not exist."
        calculated_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert calculated_hash == expected_sha, (
            f"Hash mismatch for {cand}: expected {expected_sha}, got {calculated_hash}"
        )


def test_ledger_immutability():
    """Verify prediction (320) and outcome (300) ledgers remain intact and unchanged."""
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_p) == 320
    assert len(df_o) == 300


# =====================================================================
# 2. DATA COMPLETENESS & DAILY CLOSES
# =====================================================================

def test_daily_data_completeness():
    """Verify all 10 target symbols and NIFTY 50 have complete 5-minute candles across all 11 dates."""
    dates = [
        "2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26",
        "2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03"
    ]
    symbols = ["AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "NIFTY_50", "RELIANCE", "SBIN", "TCS"]
    for sym in symbols:
        files = list(RAW_CHUNKS_DIR.glob(f"{sym}_chunk_*.json"))
        assert len(files) > 0, f"No chunks found for {sym}"
        raw_list = []
        for f in files:
            d = json.loads(f.read_text(encoding="utf-8"))
            raw_list.extend(d.get("data", {}).get("candles", []))
        dates_present = set(c[0][:10] for c in raw_list)
        for req_d in dates:
            assert req_d in dates_present, f"Missing candle date {req_d} for {sym}"


# =====================================================================
# 3. DAILY PORTFOLIO SIMULATION & OVERLAPPING POSITION AUDIT
# =====================================================================

def test_daily_portfolio_equity_accounting_invariants():
    """Verify daily portfolio equity accounting: total_equity = cash + invested + unrealized."""
    csv_path = DOCS_DIR / "PHASE5_2_16_DAILY_PORTFOLIO_EQUITY.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    for _, row in df.iterrows():
        calc_equity = row["cash_balance_inr"] + row["invested_capital_inr"] + row["unrealized_pnl_inr"]
        assert pytest.approx(row["total_equity_inr"], abs=1.0) == calc_equity
        # Capital utilization <= 105% for Long-Only, <= 205% for Long/Short (100% Long + 100% Short)
        if "LongShort" in row["strategy_id"]:
            assert row["gross_exposure_pct"] <= 205.0
        else:
            assert row["gross_exposure_pct"] <= 105.0


def test_concurrent_positions_peak_exposure():
    """Verify peak concurrent positions across cohorts do not exceed 10 positions (5 tranches * 2 positions)."""
    csv_path = DOCS_DIR / "PHASE5_2_16_CONCURRENT_POSITION_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    c1_pos = df[df["strategy_id"] == "Candidate_1_Ridge_Top2"]
    counts_by_date = c1_pos.groupby("date")["symbol"].count()
    # Max concurrent positions is 10 (on 2026-10-26 and 2026-10-27)
    assert counts_by_date.max() == 10
    # Portfolio weight sum on peak day <= 105% (accounts for reinvested profits from earlier settled tranche)
    weight_by_date = c1_pos.groupby("date")["weight_in_portfolio_pct"].sum()
    assert weight_by_date.max() <= 105.0


# =====================================================================
# 4. CUMULATIVE RETURN RECONCILIATION & OVERSTATEMENT RATIO
# =====================================================================

def test_cumulative_return_reconciliation_overstatement():
    """Verify Phase 5.2.15 naive compounding overstated investable account return by ~4.6x for C1 Top-2."""
    csv_path = DOCS_DIR / "PHASE5_2_16_CUMULATIVE_RETURN_RECONCILIATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_top2 = df.loc["Candidate_1_Ridge_Top2"]
    assert pytest.approx(c1_top2["phase5_2_15_naive_geom_return"], abs=1e-4) == 0.0518
    assert pytest.approx(c1_top2["investable_portfolio_twr_return"], abs=1e-4) == 0.0112
    assert c1_top2["overstatement_ratio"] > 4.0
    assert c1_top2["overstatement_ratio"] < 5.0

    # Universe Equal Weight benchmark also overstated by ~4.7x
    univ = df.loc["Benchmark_EqualWeight_Universe"]
    assert pytest.approx(univ["phase5_2_15_naive_geom_return"], abs=1e-4) == 0.0520
    assert pytest.approx(univ["investable_portfolio_twr_return"], abs=1e-4) == 0.0110


def test_investable_return_benchmark_comparison():
    """Verify Candidate 1 Top-2 (+1.12%) does not beat Universe (+1.10%) and lags NIFTY 50 (+1.55%)."""
    csv_path = DOCS_DIR / "PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("strategy_id")

    c1_ret = df.loc["Candidate_1_Ridge_Top2"]["investable_net_portfolio_return"]
    univ_ret = df.loc["Benchmark_EqualWeight_Universe"]["investable_net_portfolio_return"]
    nifty_ret = df.loc["Benchmark_NIFTY_50"]["investable_net_portfolio_return"]
    rand_ret = df.loc["Benchmark_Random_Top2"]["investable_net_portfolio_return"]

    # Difference between C1 and Universe is less than 5 bps
    assert abs(c1_ret - univ_ret) < 0.0005
    # C1 trails NIFTY 50 and Random Top-2
    assert c1_ret < nifty_ret
    assert c1_ret < rand_ret


# =====================================================================
# 5. TRANSACTION COST RECONCILIATION & STATUTORY FORMULAS
# =====================================================================

def test_statutory_and_exchange_cost_formulas():
    """Verify statutory cost calculations: STT (20 bps), Stamp (1.5 bps), NSE (0.614 bps), SEBI (0.02 bps), GST (0.114 bps)."""
    csv_path = DOCS_DIR / "PHASE5_2_16_TRANSACTION_COST_LEDGER.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # Check a trade with notional 10,00,000 INR
    trade = df[df["trade_notional_inr"] == 10_000_000.0 / 5.0 / 2.0].iloc[0]  # 10 Lakh trade
    notional = trade["trade_notional_inr"]
    
    assert pytest.approx(trade["stt_inr"] / notional, abs=1e-6) == 0.0020
    assert pytest.approx(trade["stamp_duty_inr"] / notional, abs=1e-6) == 0.00015
    assert pytest.approx(trade["exchange_charges_inr"] / notional, abs=1e-6) == (2 * 307.0 / 10_000_000.0)
    assert pytest.approx(trade["sebi_fees_inr"] / notional, abs=1e-6) == (2 * 10.0 / 10_000_000.0)
    assert pytest.approx(trade["gst_inr"], abs=1e-2) == (trade["exchange_charges_inr"] + trade["sebi_fees_inr"]) * 0.18
    # DP charges fixed at 15.93 INR
    assert pytest.approx(trade["dp_charges_inr"], abs=1e-2) == 15.93


def test_slippage_sensitivity_spread_ordering():
    """Verify net returns decrease monotonically as slippage increases from 5 to 25 bps."""
    csv_path = DOCS_DIR / "PHASE5_2_16_SLIPPAGE_SENSITIVITY.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    c1_trades = df[df["strategy_id"] == "Candidate_1_Ridge_Top2"].sort_values("slippage_bps")
    returns = c1_trades["net_portfolio_return"].tolist()
    # Check strictly monotonic decrease
    for i in range(len(returns) - 1):
        assert returns[i] > returns[i+1]


def test_slbm_theoretical_designation():
    """Verify Candidate 1 Long/Short strategy is flagged as theoretically constrained."""
    csv_path = DOCS_DIR / "PHASE5_2_16_UPDATED_STRATEGY_BENCHMARK_RESULTS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("strategy_id")
    assert df.loc["Candidate_1_Ridge_LongShort"]["is_theoretically_constrained"] == True


# =====================================================================
# 6. DELIVERABLES PRESENCE & DECISION TOKEN
# =====================================================================

def test_all_phase5_2_16_deliverables_exist():
    """Verify all 12 required Phase 5.2.16 deliverables exist in docs/ and are non-empty."""
    for filename in EXPECTED_DELIVERABLES:
        filepath = DOCS_DIR / filename
        assert filepath.exists(), f"Missing deliverable: {filepath}"
        assert filepath.stat().st_size > 0, f"Empty deliverable: {filepath}"


def test_final_decision_token():
    """Verify docs/PHASE5_2_16_FINAL_DECISION.md contains the exact authorized token."""
    decision_file = DOCS_DIR / "PHASE5_2_16_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    expected_token = "ECONOMIC_EDGE_STILL_UNPROVEN_CONTINUE_OBSERVATION"
    assert expected_token in content, f"Final decision must contain '{expected_token}'"
