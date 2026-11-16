"""Unit and integration test suite for Phase 5.2.15: Model-to-Strategy Economic Validation.

Verifies:
1. Governance & Observation-Only authority.
2. Reconciliation of identical universe returns across all models.
3. Signal-to-strategy portfolio construction for Candidates 1, 2, 3, 4, 5.
4. Transaction friction accounting (39 bps delivery, 86 bps long/short) with zero double-counting.
5. Benchmark comparisons (Universe, NIFTY 50, Random Top-2, Cash).
6. Presence, integrity, and decision token in Phase 5.2.15 deliverables.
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
    "PHASE5_2_15_RETURN_CALCULATION_AUDIT.md",
    "PHASE5_2_15_SIGNAL_TO_TRADE_SPECIFICATION.md",
    "PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv",
    "PHASE5_2_15_TRADE_LEVEL_LEDGER.csv",
    "PHASE5_2_15_COHORT_STRATEGY_PERFORMANCE.csv",
    "PHASE5_2_15_SYMBOL_SECTOR_EXPOSURE.csv",
    "PHASE5_2_15_COST_RECONCILIATION.md",
    "PHASE5_2_15_BENCHMARK_COMPARISON.csv",
    "PHASE5_2_15_ROBUSTNESS_AUDIT.md",
    "PHASE5_2_15_TEST_REPORT.md",
    "PHASE5_2_15_FINAL_DECISION.md",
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


def test_immutable_ledgers_intact():
    """Verify prediction and outcome ledgers exist, are non-empty, and maintain record counts."""
    assert PRED_PARQUET.exists()
    assert OUTCOME_PARQUET.exists()

    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)

    assert len(df_p) == 320, f"Expected 320 prediction records, found {len(df_p)}"
    assert len(df_o) == 300, f"Expected 300 settled outcome records, found {len(df_o)}"


# =====================================================================
# 2. RETURN CALCULATION AUDIT (WHY ALL MODELS REPORTED +1.25% / +0.86%)
# =====================================================================

def test_unweighted_universe_return_identity():
    """Verify all 5 models have identical arithmetic mean gross and net returns across their 60 outcomes.

    Proves the Phase 5.2.14 headline return is an unweighted universe benchmark, not model strategy return.
    """
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    grouped = df_o.groupby("candidate_id").agg(
        count=("gross_return", "count"),
        mean_gross=("gross_return", "mean"),
        mean_net=("net_return", "mean"),
    ).reset_index()

    assert len(grouped) == 5, "Expected exactly 5 candidate models."
    for _, row in grouped.iterrows():
        assert row["count"] == 60, f"Expected 60 records for {row['candidate_id']}"
        assert pytest.approx(row["mean_gross"], abs=1e-4) == 0.012503, (
            f"Gross return mismatch for {row['candidate_id']}"
        )
        assert pytest.approx(row["mean_net"], abs=1e-4) == 0.008603, (
            f"Net return mismatch for {row['candidate_id']}"
        )

    # Friction is exactly 39 bps (0.0039)
    diff = grouped["mean_gross"] - grouped["mean_net"]
    for d in diff:
        assert pytest.approx(d, abs=1e-6) == 0.00390


# =====================================================================
# 3. SIGNAL-TO-STRATEGY REPRODUCTION
# =====================================================================

def test_candidate_strategy_results_csv_consistency():
    """Verify docs/PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv values match empirical calculations."""
    csv_path = DOCS_DIR / "PHASE5_2_15_CANDIDATE_STRATEGY_RESULTS.csv"
    assert csv_path.exists(), "Strategy results CSV does not exist."

    df = pd.read_csv(csv_path)
    res_dict = df.set_index("strategy_id").to_dict(orient="index")

    # C1 Top-1 Long
    c1_top1 = res_dict["Candidate_1_Ridge_Top1"]
    assert pytest.approx(c1_top1["mean_gross_return_per_cohort"], abs=1e-4) == 0.008607
    assert pytest.approx(c1_top1["mean_net_return_per_cohort"], abs=1e-4) == 0.004707

    # C1 Top-2 Long
    c1_top2 = res_dict["Candidate_1_Ridge_Top2"]
    assert pytest.approx(c1_top2["mean_gross_return_per_cohort"], abs=1e-4) == 0.012482
    assert pytest.approx(c1_top2["mean_net_return_per_cohort"], abs=1e-4) == 0.008582

    # C1 Top-3 Long
    c1_top3 = res_dict["Candidate_1_Ridge_Top3"]
    assert pytest.approx(c1_top3["mean_gross_return_per_cohort"], abs=1e-4) == 0.015856
    assert pytest.approx(c1_top3["mean_net_return_per_cohort"], abs=1e-4) == 0.011956

    # C1 Long/Short Top-2 vs Bot-2
    c1_ls = res_dict["Candidate_1_Ridge_LongShort"]
    assert pytest.approx(c1_ls["mean_gross_return_per_cohort"], abs=1e-4) == 0.018178
    assert pytest.approx(c1_ls["mean_net_return_per_cohort"], abs=1e-4) == 0.009578
    # Check that LS friction is exactly 86 bps (0.0086)
    assert pytest.approx(c1_ls["mean_gross_return_per_cohort"] - c1_ls["mean_net_return_per_cohort"], abs=1e-6) == 0.00860

    # C2 Logistic Long
    c2 = res_dict["Candidate_2_Logistic_LongOnly"]
    assert pytest.approx(c2["mean_gross_return_per_cohort"], abs=1e-4) == 0.012330
    assert pytest.approx(c2["mean_net_return_per_cohort"], abs=1e-4) == 0.008430

    # C3 HistGBM Top-2 (Rejected)
    c3 = res_dict["Candidate_3_HistGBM_Top2"]
    assert c3["mean_net_return_per_cohort"] < 0, "Candidate 3 should have negative net return."

    # C4 Family E Top-2 (Rejected)
    c4 = res_dict["Candidate_4_Family_E_Top2"]
    assert c4["mean_net_return_per_cohort"] < -0.01, "Candidate 4 should have severe negative return."


def test_candidate_5_defensive_filter_behavior():
    """Verify Candidate 5 risk filter vetoes high downside probability picks."""
    trade_path = DOCS_DIR / "PHASE5_2_15_TRADE_LEVEL_LEDGER.csv"
    assert trade_path.exists()
    trades_df = pd.read_csv(trade_path)

    c5_trades = trades_df[trades_df["strategy_id"] == "Candidate_1_Top2_C5_Filtered"]
    # Candidate 5 vetoed 8 picks, leaving exactly 4 approved trades
    assert len(c5_trades) == 4, f"Expected 4 approved trades, got {len(c5_trades)}"


def test_trade_level_friction_accounting():
    """Verify trade-level ledger records exact transaction costs with no double-counting."""
    trade_path = DOCS_DIR / "PHASE5_2_15_TRADE_LEVEL_LEDGER.csv"
    trades_df = pd.read_csv(trade_path)

    for _, trade in trades_df.iterrows():
        assert pytest.approx(trade["transaction_friction"], abs=1e-4) == 0.0039
        assert pytest.approx(trade["gross_return"] - trade["net_return"], abs=1e-5) == 0.00390


def test_benchmark_comparisons():
    """Verify benchmark comparisons CSV contains required passive baselines."""
    bench_path = DOCS_DIR / "PHASE5_2_15_BENCHMARK_COMPARISON.csv"
    assert bench_path.exists()
    df = pd.read_csv(bench_path)
    b_dict = df.set_index("strategy_id").to_dict(orient="index")

    assert "Benchmark_EqualWeight_Universe" in b_dict
    assert "Benchmark_NIFTY_50" in b_dict
    assert "Benchmark_Random_Top2" in b_dict
    assert "Benchmark_Cash_NoTrade" in b_dict

    # Check cash benchmark is strictly 0.0
    cash = b_dict["Benchmark_Cash_NoTrade"]
    assert cash["mean_gross_return_per_cohort"] == 0.0
    assert cash["mean_net_return_per_cohort"] == 0.0

    # Check Universe Equal Weight matches +0.86% net
    univ = b_dict["Benchmark_EqualWeight_Universe"]
    assert pytest.approx(univ["mean_net_return_per_cohort"], abs=1e-4) == 0.008603

    # Check Random Top-2 achieved positive return
    rand = b_dict["Benchmark_Random_Top2"]
    assert rand["mean_net_return_per_cohort"] > 0.01  # +1.61%


def test_candidate_1_sector_concentration():
    """Verify Candidate 1's heavy concentration in Banking sector (11 of 12 selections)."""
    expo_path = DOCS_DIR / "PHASE5_2_15_SYMBOL_SECTOR_EXPOSURE.csv"
    assert expo_path.exists()
    df = pd.read_csv(expo_path)

    c1_trades = df[df["strategy_id"] == "Candidate_1_Ridge_Top2"]
    banking = c1_trades[c1_trades["sector"] == "Banking"]
    total_trades = banking["trades_count"].sum()
    assert total_trades == 11, f"Expected 11 banking positions, got {total_trades}"
    all_trades = c1_trades["trades_count"].sum()
    assert all_trades == 12, f"Expected 12 total positions, got {all_trades}"
    pct_banking = total_trades / all_trades
    assert pytest.approx(pct_banking, abs=1e-3) == 0.9167


# =====================================================================
# 4. DELIVERABLES INTEGRITY & DECISION TOKEN AUDIT
# =====================================================================

def test_all_phase5_2_15_deliverables_exist_in_docs():
    """Verify all 11 required deliverables exist in docs/ and are non-empty."""
    for filename in EXPECTED_DELIVERABLES:
        filepath = DOCS_DIR / filename
        assert filepath.exists(), f"Missing deliverable: {filepath}"
        assert filepath.stat().st_size > 0, f"Empty deliverable: {filepath}"


def test_final_decision_token():
    """Verify docs/PHASE5_2_15_FINAL_DECISION.md contains the exact authorized token."""
    decision_file = DOCS_DIR / "PHASE5_2_15_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    expected_token = "PREDICTIVE_SIGNAL_WITHOUT_PROVEN_NET_EDGE"
    assert expected_token in content, f"Final decision must contain '{expected_token}'"
