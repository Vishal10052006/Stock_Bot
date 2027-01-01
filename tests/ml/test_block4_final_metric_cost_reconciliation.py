"""
tests/ml/test_block4_final_metric_cost_reconciliation.py

Focused test suite for Block 4 Final Metric & Cost Reconciliation:
1. Candidate 5 class-label and threshold consistency
2. Confusion-matrix arithmetic (downside risk vs return direction)
3. Cash-filter decision consistency and separation from classifier accuracy
4. Cost-component arithmetic, statutory rates, and rounding
5. Candidate performance reproduction across Scenarios A, B, C
6. Preservation of historical artifacts, snapshots, and model hashes
7. Cumulative return scenario separation
8. Root symlinks validity
"""

import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
SNAPSHOT_DIR = DOCS_DIR / "snapshots/block4_pre_forensic_reconciliation"

FROZEN_MODEL_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_deliverables_and_symlinks_exist():
    """Verify all 6 required deliverables exist in docs/ and have valid root symlinks."""
    deliverables = [
        "BLOCK_04_CANDIDATE5_CLASSIFICATION_RECONCILIATION.md",
        "BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv",
        "BLOCK_04_TRANSACTION_COST_RECONCILIATION.md",
        "BLOCK_04_TRANSACTION_COST_SCENARIOS.csv",
        "BLOCK_04_PERFORMANCE_REPRODUCTION.csv",
        "BLOCK_04_FINAL_AUDIT_DECISION.md",
    ]
    for fn in deliverables:
        doc_file = DOCS_DIR / fn
        root_symlink = REPO_ROOT / fn
        assert doc_file.exists(), f"Missing doc file: {doc_file}"
        assert root_symlink.is_symlink(), f"Expected symlink at root: {root_symlink}"
        assert root_symlink.resolve() == doc_file.resolve(), f"Symlink mismatch for {fn}"


def test_candidate5_row_level_classification_and_labels():
    """Verify Candidate 5 row-level predictions, actual downside labels, and confusion matrix."""
    csv_path = DOCS_DIR / "BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv"
    assert csv_path.exists()
    df = pd.read_csv(csv_path)

    assert len(df) == 10
    assert set(df["symbol"]) == {
        "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
        "ITC", "LT", "RELIANCE", "SBIN", "TCS"
    }

    # All 10 instruments have predicted downside probability > 0.50
    assert (df["predicted_downside_probability"] > 0.50).all()
    assert (df["predicted_downside_class"] == 1).all()

    # Actual downside events: MAE < -1.5%
    downside_symbols = df[df["actual_downside_flag"] == 1]["symbol"].tolist()
    assert set(downside_symbols) == {"INFY", "ITC", "LT", "TCS"}

    # Safe symbols: MAE >= -1.5%
    safe_symbols = df[df["actual_downside_flag"] == 0]["symbol"].tolist()
    assert set(safe_symbols) == {"AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "RELIANCE", "SBIN"}

    # Confusion matrix categories
    tp = (df["downside_confusion_category"] == "TP").sum()
    fp = (df["downside_confusion_category"] == "FP").sum()
    tn = (df["downside_confusion_category"] == "TN").sum()
    fn = (df["downside_confusion_category"] == "FN").sum()

    assert tp == 4, f"Expected TP=4, got {tp}"
    assert fp == 6, f"Expected FP=6, got {fp}"
    assert tn == 0, f"Expected TN=0, got {tn}"
    assert fn == 0, f"Expected FN=0, got {fn}"

    # Downside classification accuracy & recall
    accuracy = (tp + tn) / len(df)
    recall = tp / (tp + fn)
    precision = tp / (tp + fp)

    assert abs(accuracy - 0.40) < 1e-6
    assert abs(recall - 1.00) < 1e-6
    assert abs(precision - 0.40) < 1e-6


def test_candidate5_directional_sign_conflation_explained():
    """Verify the origin of the reported TP=0, FP=0, TN=3, FN=7 directional accuracy."""
    csv_path = DOCS_DIR / "BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv"
    df = pd.read_csv(csv_path)

    # Directional confusion categories
    dir_tp = (df["directional_confusion_category"] == "TP").sum()
    dir_fp = (df["directional_confusion_category"] == "FP").sum()
    dir_tn = (df["directional_confusion_category"] == "TN").sum()
    dir_fn = (df["directional_confusion_category"] == "FN").sum()

    assert dir_tp == 0, f"Expected Directional TP=0, got {dir_tp}"
    assert dir_fp == 0, f"Expected Directional FP=0, got {dir_fp}"
    assert dir_tn == 3, f"Expected Directional TN=3, got {dir_tn}"
    assert dir_fn == 7, f"Expected Directional FN=7, got {dir_fn}"

    dir_accuracy = (dir_tp + dir_tn) / len(df)
    assert abs(dir_accuracy - 0.30) < 1e-6


def test_candidate5_cash_filter_decision_consistency():
    """Verify that Candidate 1 Top-2 trigger Candidate 5 risk overlay resulting in 100% Cash."""
    perf_path = DOCS_DIR / "BLOCK_04_PERFORMANCE_REPRODUCTION.csv"
    df_perf = pd.read_csv(perf_path)

    c1_row = df_perf[df_perf["candidate_id"] == "Candidate_1_Ridge_5d"].iloc[0]
    assert c1_row["top2_selection_1"] == "RELIANCE"
    assert c1_row["top2_selection_2"] == "TCS"
    assert c1_row["cash_filter_status"] == "C5_FILTER_BLOCKED_EQUITY_TOP2_HELD_100_PCT_CASH"
    assert abs(c1_row["filtered_strategy_net_scen_a_pct"] - 0.0) < 1e-6

    c5_row = df_perf[df_perf["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"].iloc[0]
    assert c5_row["cash_filter_status"] == "DEFENSIVE_100_PCT_CASH_ACTIVATED"
    assert abs(c5_row["filtered_strategy_net_scen_a_pct"] - 0.0) < 1e-6
    assert abs(c5_row["net_alpha_vs_nifty_scen_a_bps"] - 26.38) < 1.0


def test_transaction_cost_scenarios_arithmetic():
    """Verify transaction cost schedule arithmetic across Scenarios A, B, and C."""
    cost_path = DOCS_DIR / "BLOCK_04_TRANSACTION_COST_SCENARIOS.csv"
    assert cost_path.exists()
    df = pd.read_csv(cost_path)

    # Candidate 1 Scenario A
    c1_scen_a = df[(df["portfolio_name"] == "Candidate_1_Ridge_5d") & (df["scenario_id"] == "SCENARIO_A_PRESERVED_FROZEN")].iloc[0]
    assert abs(c1_scen_a["friction_bps_of_capital"] - 32.11) < 1e-6
    assert abs(c1_scen_a["net_return_pct"] - (-0.5674)) < 1e-4

    # Candidate 1 Scenario B (Upstox Standard Published Tariff)
    c1_scen_b = df[(df["portfolio_name"] == "Candidate_1_Ridge_5d") & (df["scenario_id"] == "SCENARIO_B_UPSTOX_STANDARD")].iloc[0]
    assert abs(c1_scen_b["brokerage_inr"] - 80.0) < 1e-6  # 4 legs * Rs 20
    assert abs(c1_scen_b["dp_charges_inr"] - 40.0) < 1e-6  # 2 scrips * Rs 20
    assert abs(c1_scen_b["friction_bps_of_capital"] - 32.05) < 0.1
    # Variance vs 32.11 bps is under 0.1 bps
    assert abs(c1_scen_b["friction_bps_of_capital"] - 32.11) < 0.1

    # Candidate 5 Defensive 100% Cash: Zero friction
    c5_scen_b = df[(df["portfolio_name"] == "Candidate_5_Defensive_100_Cash") & (df["scenario_id"] == "SCENARIO_B_UPSTOX_STANDARD")].iloc[0]
    assert abs(c5_scen_b["total_modeled_friction_inr"] - 0.0) < 1e-6
    assert abs(c5_scen_b["net_return_pct"] - 0.0) < 1e-6


def test_performance_reproduction_candidate_metrics():
    """Verify performance metrics across all 5 candidates in BLOCK_04_PERFORMANCE_REPRODUCTION.csv."""
    perf_path = DOCS_DIR / "BLOCK_04_PERFORMANCE_REPRODUCTION.csv"
    df = pd.read_csv(perf_path)
    assert len(df) == 5

    candidates = df.set_index("candidate_id")

    # Candidate 1
    c1 = candidates.loc["Candidate_1_Ridge_5d"]
    assert abs(c1["operational_accuracy_pct"] - 50.0) < 1e-6
    assert c1["operational_confusion_matrix"] == "TP=4_FP=2_TN=1_FN=3"
    assert abs(c1["top2_standalone_gross_return_pct"] - (-0.2463)) < 1e-4
    assert abs(c1["top2_standalone_net_scen_a_pct"] - (-0.5674)) < 1e-4

    # Candidate 2
    c2 = candidates.loc["Candidate_2_Logistic_5d"]
    assert abs(c2["operational_accuracy_pct"] - 40.0) < 1e-6
    assert c2["operational_confusion_matrix"] == "TP=3_FP=2_TN=1_FN=4"
    assert abs(c2["top2_standalone_gross_return_pct"] - (-0.2463)) < 1e-4
    assert abs(c2["top2_standalone_net_scen_a_pct"] - (-0.5674)) < 1e-4

    # Candidate 3
    c3 = candidates.loc["Candidate_3_HistGBM_5d"]
    assert abs(c3["operational_accuracy_pct"] - 70.0) < 1e-6
    assert c3["operational_confusion_matrix"] == "TP=7_FP=3_TN=0_FN=0"
    assert abs(c3["top2_standalone_gross_return_pct"] - 1.1238) < 1e-4
    assert abs(c3["top2_standalone_net_scen_a_pct"] - 0.8027) < 1e-4

    # Candidate 4
    c4 = candidates.loc["Candidate_4_Family_E_Rel_Strength"]
    assert abs(c4["operational_accuracy_pct"] - 40.0) < 1e-6
    assert c4["operational_confusion_matrix"] == "TP=3_FP=2_TN=1_FN=4"
    assert abs(c4["top2_standalone_gross_return_pct"] - 1.6746) < 1e-4
    assert abs(c4["top2_standalone_net_scen_a_pct"] - 1.3535) < 1e-4

    # Candidate 5
    c5 = candidates.loc["Candidate_5_Downside_Risk_Logistic"]
    assert abs(c5["operational_accuracy_pct"] - 40.0) < 1e-6
    assert c5["operational_confusion_matrix"] == "TP=4_FP=6_TN=0_FN=0"
    assert abs(c5["directional_sign_accuracy_pct"] - 30.0) < 1e-6
    assert c5["directional_sign_confusion_matrix"] == "TP=0_FP=0_TN=3_FN=7"
    assert abs(c5["filtered_strategy_net_scen_a_pct"] - 0.0) < 1e-6


def test_frozen_candidate_model_hashes_unmodified():
    """Verify all five frozen candidate model artifacts exist and match immutable hashes."""
    models_dir = REPO_ROOT / "data" / "models" / "phase5_frozen"
    model_files = {
        "Candidate_1_Ridge_5d": "candidate1_ridge_5d.joblib",
        "Candidate_2_Logistic_5d": "candidate2_logistic_5d.joblib",
        "Candidate_3_HistGBM_5d": "candidate3_histgbm_5d.joblib",
        "Candidate_4_Family_E_Rel_Strength": "candidate4_family_e_rel_strength.json",
        "Candidate_5_Downside_Risk_Logistic": "candidate5_downside_risk_logistic.joblib",
    }
    for cid, fn in model_files.items():
        fp = models_dir / fn
        assert fp.exists(), f"Model file missing: {fp}"
        sha = hashlib.sha256(fp.read_bytes()).hexdigest()
        assert sha == FROZEN_MODEL_HASHES[cid], f"Model hash changed for {cid}"


def test_preservation_of_historical_artifacts_and_snapshots():
    """Verify pre-reconciliation snapshot directory and Phase 5.2.43 accounting files remain intact."""
    assert SNAPSHOT_DIR.exists()
    assert (SNAPSHOT_DIR / "BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv").exists()
    assert (SNAPSHOT_DIR / "BLOCK_04_CANDIDATE_METRICS.csv").exists()
    assert (SNAPSHOT_DIR / "BLOCK_04_OUTCOME_PROCESSING_REPORT.md").exists()

    # Historical Phase 5.2.43 ledgers
    phase43_files = list(DOCS_DIR.glob("PHASE5_2_43*"))
    assert len(phase43_files) > 0, "Phase 5.2.43 artifacts missing"


def test_final_audit_decision_certifies_all_six_criteria():
    """Verify that BLOCK_04_FINAL_AUDIT_DECISION.md formally certifies all 6 criteria."""
    decision_path = DOCS_DIR / "BLOCK_04_FINAL_AUDIT_DECISION.md"
    assert decision_path.exists()
    content = decision_path.read_text(encoding="utf-8")

    assert "BLOCK_04_FORMALLY_ACCEPTED_AND_SETTLED" in content
    assert "FULLY CERTIFIED AND ACCEPTED" in content
    for c_num in range(1, 7):
        assert f"**{c_num}**" in content
    assert "OBSERVATION_ONLY=true" in content
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in content
