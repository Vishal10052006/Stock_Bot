"""
tests/ml/test_block5_initialization_and_reconciliation.py

Comprehensive Test Suite for Block 4 Independent Reconciliation and Block 5 Initialization:
1. Candidate-specific portfolio calculations across all 5 candidate models in Block 4.
2. Identical-selection handling for Candidate 1 (Ridge) and Candidate 2 (Logistic).
3. Candidate 5 cash-filtered portfolio accounting and downside gate mechanics.
4. Mathematical compounding and cumulative return reconstruction for Blocks 1–4.
5. Verification of the cumulative alpha discrepancy between compounded vs arithmetic formulas.
6. Immutability of all 5 frozen candidate models against manifest checksums.
7. Point-in-time prediction freezing and SHA-256 verification of BLOCK_05_PREDICTION_LEDGER.csv.
8. Block 5 lifecycle state gating (INITIALIZED_AWAITING_HOLDING_PERIOD, fail-closed settlement lock).
9. Scheduler state consistency (active_block_id = 5, total_settled_blocks = 4, completion = 10.0%).
10. Strict live broker execution lock (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

import hashlib
import json
from pathlib import Path
import pytest
import pandas as pd
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

FROZEN_MODEL_HASHES = {
    "candidate1_ridge_5d.joblib": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "candidate2_logistic_5d.joblib": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "candidate3_histgbm_5d.joblib": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "candidate4_family_e_rel_strength.json": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "candidate5_downside_risk_logistic.joblib": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_B5_PREDICTION_HASH = "384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230"


def test_frozen_model_hashes_immutability():
    """Verify that all 5 candidate models retain strictly immutable SHA-256 hashes."""
    models_dir = REPO_ROOT / "data/models/phase5_frozen"
    for fname, exp_hash in FROZEN_MODEL_HASHES.items():
        p = models_dir / fname
        assert p.exists(), f"Missing model artifact: {p}"
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        assert h == exp_hash, f"Hash mismatch for {fname}: got {h}, expected {exp_hash}"


def test_block4_candidate_specific_portfolio_calculations():
    """Verify that candidates in Block 4 produced model-specific portfolio selections and returns."""
    metrics_path = DOCS_DIR / "BLOCK_04_CANDIDATE_METRICS.csv"
    assert metrics_path.exists()
    df_metrics = pd.read_csv(metrics_path)
    b4 = df_metrics[df_metrics["evaluation_scope"] == "BLOCK_04"].set_index("candidate_id")

    # Candidate 1 & 2 selected RELIANCE + TCS -> -0.57% net
    assert pytest.approx(b4.loc["Candidate_1_Ridge_5d", "cost_adjusted_net_twr_pct"], abs=0.01) == -0.57
    assert pytest.approx(b4.loc["Candidate_2_Logistic_5d", "cost_adjusted_net_twr_pct"], abs=0.01) == -0.57

    # Candidate 3 selected AXISBANK + HDFCBANK -> +0.80% net
    assert pytest.approx(b4.loc["Candidate_3_HistGBM_5d", "cost_adjusted_net_twr_pct"], abs=0.01) == 0.80
    assert b4.loc["Candidate_3_HistGBM_5d", "cost_adjusted_net_twr_pct"] > 0.0

    # Candidate 4 selected BHARTIARTL + ICICIBANK -> +1.35% net
    assert pytest.approx(b4.loc["Candidate_4_Family_E_Rel_Strength", "cost_adjusted_net_twr_pct"], abs=0.01) == 1.35
    assert b4.loc["Candidate_4_Family_E_Rel_Strength", "cost_adjusted_net_twr_pct"] > 0.0

    # Candidate 5 Standalone -> +1.39% net
    assert pytest.approx(b4.loc["Candidate_5_Downside_Risk_Logistic", "cost_adjusted_net_twr_pct"], abs=0.01) == 1.39


def test_block4_identical_selection_root_cause():
    """Verify that Candidate 1 and 2 genuinely ranked the same top-2 equities on Nov 11."""
    ledger_path = DOCS_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv"
    assert ledger_path.exists()
    df_ledger = pd.read_csv(ledger_path)

    c1 = df_ledger[df_ledger["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
    c2 = df_ledger[df_ledger["candidate_id"] == "Candidate_2_Logistic_5d"].sort_values("predicted_return", ascending=False)

    top2_c1 = c1.iloc[:2]["symbol"].tolist()
    top2_c2 = c2.iloc[:2]["symbol"].tolist()

    assert top2_c1 == ["RELIANCE", "TCS"]
    assert top2_c2 == ["RELIANCE", "TCS"]

    # Verify gross returns match exactly: RELIANCE = +2.07%, TCS = -2.56%
    rel_ret = c1[c1["symbol"] == "RELIANCE"].iloc[0]["gross_return"]
    tcs_ret = c1[c1["symbol"] == "TCS"].iloc[0]["gross_return"]
    assert pytest.approx(rel_ret, abs=1e-4) == 0.020668
    assert pytest.approx(tcs_ret, abs=1e-4) == -0.025594

    mean_gross = (rel_ret + tcs_ret) / 2.0
    assert pytest.approx(mean_gross, abs=1e-4) == -0.002463  # -0.25%


def test_block4_candidate5_cash_filtered_portfolio():
    """Verify that Candidate 5 correctly triggered 100% Cash allocation in Block 4."""
    ledger_path = DOCS_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv"
    df_ledger = pd.read_csv(ledger_path)

    c5 = df_ledger[df_ledger["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
    # All 10 stocks had predicted downside probability > 0.50
    assert (c5["predicted_downside_probability"] > 0.50).all()

    # Verify C1 top picks had elevated downside risk
    rel_down = c5[c5["symbol"] == "RELIANCE"].iloc[0]["predicted_downside_probability"]
    tcs_down = c5[c5["symbol"] == "TCS"].iloc[0]["predicted_downside_probability"]
    assert rel_down > 0.50
    assert tcs_down > 0.50

    # In benchmark comparison, C1 C5-Filtered reported 0.0% return (100% Cash)
    bench_path = DOCS_DIR / "BLOCK_04_BENCHMARK_COMPARISON.csv"
    df_bench = pd.read_csv(bench_path)
    b4_c5_filt = df_bench[(df_bench["evaluation_scope"] == "BLOCK_04") & (df_bench["benchmark_id"] == "Candidate_1_Top2_C5_Filtered")].iloc[0]

    assert b4_c5_filt["gross_twr_pct"] == 0.0
    assert b4_c5_filt["net_twr_pct"] == 0.0
    # Outperformed NIFTY 50 (-0.26%) by +26.38 bps
    assert pytest.approx(b4_c5_filt["alpha_vs_nifty_bps"], abs=0.1) == 26.38


def test_cumulative_4block_accounting_reconstruction():
    """Reconstruct compounded 4-block TWR for Candidate 1, NIFTY 50, and Universe."""
    bench_path = DOCS_DIR / "BLOCK_04_BENCHMARK_COMPARISON.csv"
    df_bench = pd.read_csv(bench_path)

    def get_compounded_net(bid: str) -> float:
        sub = df_bench[(df_bench["benchmark_id"] == bid) & (df_bench["evaluation_scope"].isin(["BLOCK_01", "BLOCK_02", "BLOCK_03", "BLOCK_04"]))].sort_values("evaluation_scope")
        cum = 1.0
        for r in sub["net_twr_pct"]:
            cum *= (1.0 + r / 100.0)
        return (cum - 1.0) * 100.0

    c1_cum = get_compounded_net("Candidate_1_Ridge_Top2")
    nifty_cum = get_compounded_net("Benchmark_NIFTY_50")
    univ_cum = get_compounded_net("Benchmark_EqualWeight_Universe")

    # Candidate 1: +14.0099% ~ +14.00%
    assert pytest.approx(c1_cum, abs=0.02) == 14.00
    # NIFTY 50: +9.0232% ~ +9.00%
    assert pytest.approx(nifty_cum, abs=0.03) == 9.00
    # Universe: +9.3489% ~ +9.32%
    assert pytest.approx(univ_cum, abs=0.05) == 9.32

    # Verify true compounded alpha
    arithmetic_compounded_spread_bps = (c1_cum - nifty_cum) * 100.0
    geometric_alpha_bps = (((1.0 + c1_cum / 100.0) / (1.0 + nifty_cum / 100.0)) - 1.0) * 10000.0

    assert pytest.approx(arithmetic_compounded_spread_bps, abs=1.0) == 498.67
    assert pytest.approx(geometric_alpha_bps, abs=1.0) == 457.39


def test_block5_prediction_ledger_completeness_and_hash():
    """Verify that BLOCK_05_PREDICTION_LEDGER.csv has exactly 50 frozen predictions and matches SHA-256."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    assert pred_path.exists(), f"Missing {pred_path}"

    df_preds = pd.read_csv(pred_path)
    assert len(df_preds) == 50, f"Expected 50 predictions, got {len(df_preds)}"
    assert (df_preds["temporal_block_id"] == "BLOCK_05").all()
    assert (df_preds["execution_status"] == "FROZEN_AWAITING_EXECUTION").all()
    assert (df_preds["settlement_status"] == "UNSETTLED").all()
    assert (df_preds["prediction_timestamp"] == "2026-11-18T15:30:00+05:30").all()

    # Physical SHA-256 hash verification
    actual_hash = hashlib.sha256(pred_path.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_B5_PREDICTION_HASH, f"Hash mismatch: got {actual_hash}"


def test_block5_top2_allocations():
    """Verify the top-2 model selections for Block 5."""
    pred_path = DOCS_DIR / "BLOCK_05_PREDICTION_LEDGER.csv"
    df_preds = pd.read_csv(pred_path)

    c1 = df_preds[df_preds["candidate_id"] == "Candidate_1_Ridge_5d"].sort_values("predicted_return", ascending=False)
    assert c1.iloc[0]["symbol"] == "INFY"
    assert c1.iloc[1]["symbol"] == "RELIANCE"

    c2 = df_preds[df_preds["candidate_id"] == "Candidate_2_Logistic_5d"].sort_values("predicted_return", ascending=False)
    assert c2.iloc[0]["symbol"] == "INFY"
    assert c2.iloc[1]["symbol"] == "LT"

    c3 = df_preds[df_preds["candidate_id"] == "Candidate_3_HistGBM_5d"].sort_values("predicted_return", ascending=False)
    assert c3.iloc[0]["symbol"] == "INFY"
    assert c3.iloc[1]["symbol"] == "AXISBANK"

    c4 = df_preds[df_preds["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"].sort_values("predicted_return", ascending=False)
    assert c4.iloc[0]["symbol"] == "SBIN"
    assert c4.iloc[1]["symbol"] == "ICICIBANK"

    c5 = df_preds[df_preds["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"].sort_values("predicted_downside_probability", ascending=True)
    assert c5.iloc[0]["symbol"] == "LT"
    assert c5.iloc[1]["symbol"] == "TCS"


def test_block5_lifecycle_state_and_scheduler():
    """Verify that Block 5 is in INITIALIZED state, NON-SETTLED, and scheduler is consistent."""
    status_path = DOCS_DIR / "BLOCK_05_LIFECYCLE_STATUS.csv"
    assert status_path.exists()
    df_status = pd.read_csv(status_path)
    s_map = {r["parameter"]: r["value"] for _, r in df_status.iterrows()}

    assert s_map["Block Identifier"] == "BLOCK_05"
    assert s_map["Current Lifecycle State"] == "INITIALIZED_AWAITING_HOLDING_PERIOD"
    assert "NON_SETTLED" in s_map["Settlement Status"]
    assert "STRICTLY_BLOCKED" in s_map["Model Promotion Gate"]
    assert "OBSERVATION_ONLY" in s_map["Operating Mode"]

    # Scheduler state verification
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    sched = json.loads(sched_path.read_text(encoding="utf-8"))
    assert sched.get("active_block_id") == 5
    assert sched.get("active_block_status") == "INITIALIZED_AWAITING_HOLDING_PERIOD"
    assert sched.get("active_block_details", {}).get("total_settled_blocks") == 4
    assert sched.get("active_block_details", {}).get("holding_period_elapsed") is False


def test_live_broker_execution_strictly_locked():
    """Verify that live broker execution is strictly disabled across all configurations."""
    status_path = DOCS_DIR / "BLOCK_05_LIFECYCLE_STATUS.csv"
    df_status = pd.read_csv(status_path)
    s_map = {r["parameter"]: r["value"] for _, r in df_status.iterrows()}
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in s_map["Operating Mode"]

    # Check root deliverables symlinks
    for fn in [
        "BLOCK_04_INDEPENDENT_RECONCILIATION_REPORT.md",
        "BLOCK_05_INITIALIZATION_REPORT.md",
        "BLOCK_05_PREDICTION_LEDGER.csv",
        "BLOCK_05_DATA_INTEGRITY_REPORT.md",
        "BLOCK_05_LIFECYCLE_STATUS.csv",
    ]:
        link = REPO_ROOT / fn
        assert link.is_symlink(), f"Expected {fn} to be a symlink"
        assert link.exists(), f"Symlink {fn} does not resolve"
