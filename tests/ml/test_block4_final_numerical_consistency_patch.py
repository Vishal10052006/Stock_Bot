"""
tests/ml/test_block4_final_numerical_consistency_patch.py

Focused unit and regression tests for Block 4 Final Numerical Consistency Patch:
1. GST taxable-base arithmetic & Scenario A component totals & residual
2. Candidate 5 classification, selection rule reproducibility, and portfolio-policy separation
3. Exact multi-block cumulative TWR compounding and alpha calculations
4. Cost-scenario separation and slippage classification
5. Preservation of frozen model hashes and historical outcome ledgers
6. Deliverables and root symlinks validity
"""

import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"

FROZEN_MODEL_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_patch_deliverables_and_symlinks_exist():
    """Verify all 6 patch deliverables exist in docs/ and have valid root symlinks."""
    deliverables = [
        "BLOCK_04_FINAL_NUMERICAL_CORRECTION.md",
        "BLOCK_04_CANDIDATE5_PORTFOLIO_SEMANTICS.csv",
        "BLOCK_04_SCENARIO_A_GST_RECONCILIATION.csv",
        "BLOCK_04_CUMULATIVE_TWR_EXACT_REPRODUCTION.csv",
        "BLOCK_04_FINAL_COST_SENSITIVITY.csv",
        "BLOCK_04_FINAL_CORRECTED_DECISION.md",
    ]
    for fn in deliverables:
        doc_path = DOCS_DIR / fn
        root_symlink = REPO_ROOT / fn
        assert doc_path.exists(), f"Missing doc deliverable: {doc_path}"
        assert root_symlink.is_symlink(), f"Missing root symlink: {root_symlink}"
        assert root_symlink.resolve() == doc_path.resolve(), f"Symlink mismatch for {fn}"


def test_gst_taxable_base_and_scenario_a_residual():
    """Verify GST taxable base, mathematically reconciled sum, and unexplained residual."""
    csv_path = DOCS_DIR / "BLOCK_04_SCENARIO_A_GST_RECONCILIATION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("component_id")

    # Statutory rates
    stt = df.loc["STT_DELIVERY", "rate_bps"]
    stamp = df.loc["STAMP_DUTY", "rate_bps"]
    nse = df.loc["NSE_TXN_CHARGE", "rate_bps"]
    sebi = df.loc["SEBI_FEE", "rate_bps"]
    gst_reconciled = df.loc["GST_STATUTORY_SERVICES_CALCULATED", "rate_bps"]
    slippage = df.loc["MODELED_SLIPPAGE", "rate_bps"]
    residual = df.loc["HISTORICAL_SIMULATION_RESIDUAL", "rate_bps"]
    baseline = df.loc["TOTAL_HISTORICAL_PROXY_PRESERVED", "rate_bps"]

    assert stt == 20.0000
    assert stamp == 1.5000
    assert nse == 0.7100
    assert sebi == 0.0200
    assert slippage == 9.7000
    assert baseline == 32.1100

    # Taxable base: NSE (0.71) + SEBI (0.02) = 0.73 bps
    taxable_base = nse + sebi
    assert abs(taxable_base - 0.7300) < 1e-6

    # Reconciled GST = 0.73 * 18% = 0.1314 bps
    expected_gst = taxable_base * 0.18
    assert abs(gst_reconciled - expected_gst) < 1e-6
    assert abs(gst_reconciled - 0.1314) < 1e-6

    # Reconciled component sum = 32.0614 bps
    reconciled_sum = stt + stamp + nse + sebi + gst_reconciled + slippage
    assert abs(reconciled_sum - 32.0614) < 1e-6

    # Residual = 32.1100 - 32.0614 = 0.0486 bps
    assert abs(residual - 0.0486) < 1e-6
    assert abs((reconciled_sum + residual) - baseline) < 1e-6


def test_candidate5_selection_rule_and_portfolio_policy_separation():
    """Verify Candidate 5 selection rule (safest two), hypothetical vs production policy separation."""
    csv_path = DOCS_DIR / "BLOCK_04_CANDIDATE5_PORTFOLIO_SEMANTICS.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 10

    # Verify rank order by lowest downside probability
    rank1 = df[df["within_universe_least_risk_rank"] == 1].iloc[0]
    rank2 = df[df["within_universe_least_risk_rank"] == 2].iloc[0]

    assert rank1["symbol"] == "TCS"
    assert abs(rank1["predicted_downside_probability"] - 0.526527) < 1e-4
    assert rank2["symbol"] == "AXISBANK"
    assert abs(rank2["predicted_downside_probability"] - 0.557472) < 1e-4

    # Hypothetical Top-2 gross return
    hypo_top2 = df[df["is_hypothetical_safest_top2"] == True]
    assert len(hypo_top2) == 2
    hypo_gross = hypo_top2["realized_forward_return_pct"].mean()
    assert abs(hypo_gross - (-0.47655)) < 1e-4

    # Actual production strategy allocation: 100% Cash due to veto
    assert (df["actual_operational_strategy_allocation"] == "100_PCT_CASH_VETO").all()
    assert (df["actual_operational_equity_weight"] == 0.0).all()
    assert (df["actual_operational_net_return_pct"] == 0.0).all()

    # Downside classification metrics at threshold 0.50
    tp = (df["downside_confusion_category"] == "TP").sum()
    fp = (df["downside_confusion_category"] == "FP").sum()
    tn = (df["downside_confusion_category"] == "TN").sum()
    fn = (df["downside_confusion_category"] == "FN").sum()

    assert tp == 4
    assert fp == 6
    assert tn == 0
    assert fn == 0
    assert (tp + tn) / len(df) == 0.40
    assert tp / (tp + fn) == 1.00


def test_exact_cumulative_twr_compounding():
    """Verify full-precision multi-block cumulative compounding from physical source ledgers."""
    csv_path = DOCS_DIR / "BLOCK_04_CUMULATIVE_TWR_EXACT_REPRODUCTION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    # Candidate 1 Unfiltered
    c1_unfilt = df[df["series_id"] == "Candidate_1_Ridge_Top2_Unfiltered"].set_index("temporal_block_id")
    assert abs(c1_unfilt.loc["BLOCK_01", "exact_block_net_return"] - 0.01215544) < 1e-7
    assert abs(c1_unfilt.loc["BLOCK_02", "exact_block_net_return"] - 0.04339350) < 1e-7
    assert abs(c1_unfilt.loc["BLOCK_03", "exact_block_net_return"] - 0.08572050) < 1e-7
    assert abs(c1_unfilt.loc["BLOCK_04", "exact_block_net_return"] - (-0.00567400)) < 1e-7

    final_c1_twr = c1_unfilt.loc["BLOCK_04", "exact_cumulative_twr"]
    assert abs(final_c1_twr - 0.14009797) < 1e-6
    assert abs(c1_unfilt.loc["BLOCK_04", "exact_closing_equity_inr"] - 11400979.74) < 0.10

    # NIFTY 50 Benchmark
    nifty = df[df["series_id"] == "Benchmark_NIFTY_50_Index"].set_index("temporal_block_id")
    assert abs(nifty.loc["BLOCK_01", "exact_block_net_return"] - (-0.00929200)) < 1e-7
    assert abs(nifty.loc["BLOCK_02", "exact_block_net_return"] - 0.04343100) < 1e-7
    assert abs(nifty.loc["BLOCK_03", "exact_block_net_return"] - 0.05744200) < 1e-7
    assert abs(nifty.loc["BLOCK_04", "exact_block_net_return"] - (-0.00263800)) < 1e-7

    final_nifty_twr = nifty.loc["BLOCK_04", "exact_cumulative_twr"]
    assert abs(final_nifty_twr - 0.09023163) < 1e-6
    assert abs(nifty.loc["BLOCK_04", "exact_closing_equity_inr"] - 10902316.29) < 0.10

    # Universe Equal-Weight
    univ = df[df["series_id"] == "Benchmark_EqualWeight_Universe"].set_index("temporal_block_id")
    final_univ_twr = univ.loc["BLOCK_04", "exact_cumulative_twr"]
    assert abs(final_univ_twr - 0.09348721) < 1e-6
    assert abs(univ.loc["BLOCK_04", "exact_closing_equity_inr"] - 10934872.10) < 0.10

    # Alpha vs NIFTY 50
    alpha_nifty_bps = (final_c1_twr - final_nifty_twr) * 10000.0
    assert abs(alpha_nifty_bps - 498.66) < 0.5


def test_cost_scenario_separation_and_slippage_classification():
    """Verify separate cost scenarios and slippage classification as modeled assumption."""
    csv_path = DOCS_DIR / "BLOCK_04_FINAL_COST_SENSITIVITY.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path).set_index("scenario_id")

    # All scenarios must classify slippage as modeled assumption
    assert (df["slippage_classification"] == "MODELED_ASSUMPTION_NOT_OBSERVED_FILL").all()

    # Scenario A Baseline
    scen_a = df.loc["SCENARIO_A_HISTORICAL_BASELINE"]
    assert abs(scen_a["total_friction_bps"] - 32.1100) < 1e-6
    assert abs(scen_a["net_return_pct"] - (-0.567400)) < 1e-6

    # Scenario A Reconciled
    scen_a_rec = df.loc["SCENARIO_A_MATHEMATICALLY_RECONCILED"]
    assert abs(scen_a_rec["total_friction_bps"] - 32.0614) < 1e-6
    assert abs(scen_a_rec["variance_vs_original_reported_bps"] - 0.0486) < 1e-6

    # Scenario B (Upstox Standard 4.85 bps slippage)
    scen_b_485 = df.loc["SCENARIO_B_UPSTOX_STANDARD_4_85_SLIPPAGE"]
    assert abs(scen_b_485["total_friction_bps"] - 32.0524) < 1e-4
    assert abs(scen_b_485["variance_vs_original_reported_bps"] - 0.0576) < 1e-4

    # Scenario B (Upstox Standard 5.00 bps slippage)
    scen_b_500 = df.loc["SCENARIO_B_UPSTOX_STANDARD_5_00_SLIPPAGE"]
    assert abs(scen_b_500["total_friction_bps"] - 32.3521) < 1e-4
    assert abs(scen_b_500["variance_vs_original_reported_bps"] - (-0.2421)) < 1e-4


def test_frozen_candidate_model_hashes_unmodified():
    """Verify all five frozen candidate model artifacts exist in data/models/phase5_frozen and match hashes."""
    model_files = {
        "Candidate_1_Ridge_5d": "candidate1_ridge_5d.joblib",
        "Candidate_2_Logistic_5d": "candidate2_logistic_5d.joblib",
        "Candidate_3_HistGBM_5d": "candidate3_histgbm_5d.joblib",
        "Candidate_4_Family_E_Rel_Strength": "candidate4_family_e_rel_strength.json",
        "Candidate_5_Downside_Risk_Logistic": "candidate5_downside_risk_logistic.joblib",
    }
    for cid, fn in model_files.items():
        fp = FROZEN_MODELS_DIR / fn
        assert fp.exists(), f"Model file missing: {fp}"
        sha = hashlib.sha256(fp.read_bytes()).hexdigest()
        assert sha == FROZEN_MODEL_HASHES[cid], f"Model hash changed for {cid}"


def test_historical_ledgers_intact():
    """Verify historical outcome ledgers for Blocks 1, 2, 3, and 4 exist and are populated."""
    b12_path = DOCS_DIR / "PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv"
    b3_path = DOCS_DIR / "PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv"
    b4_path = DOCS_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv"

    assert b12_path.exists()
    assert b3_path.exists()
    assert b4_path.exists()

    df_b12 = pd.read_csv(b12_path)
    df_b3 = pd.read_csv(b3_path)
    df_b4 = pd.read_csv(b4_path)

    assert len(df_b12) >= 100
    assert len(df_b3) == 50
    assert len(df_b4) == 50
