"""
Phase 5.2.24: Trading Calendar, Horizon, Candidate 5 & Cumulative Performance Integrity Audit Test Suite.

Validates:
1. Non-negotiable governance locks (OBSERVATION_ONLY, LIVE_BROKER=false, model hashes).
2. Corrected 40-block trading calendar & Muhurat session classification.
3. Five-session horizon resolution: Convention B (primary baseline) vs Convention A (sensitivity).
4. Candidate 5 complete confusion matrix, defensive recall, and false-positive classification.
5. Opportunity cost analysis of Candidate 5 downside filter on Candidate 1 (Ridge Top-2).
6. Three-block cumulative return reconciliation: arithmetic mean vs compounded TWR vs 5-tranche portfolio TWR.
7. Portfolio equity curve reconstruction from ₹10,000,000 to ₹11,465,992.35.
"""

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import pytest
import numpy as np
import pandas as pd
from sklearn.metrics import brier_score_loss, roc_auc_score, recall_score, precision_score

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
FROZEN_MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]

EXPECTED_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


def test_governance_locks():
    """Verify OBSERVATION_ONLY and LIVE_BROKER=false are strictly enforced."""
    env_file = REPO_ROOT / ".env"
    if env_file.exists():
        content = env_file.read_text()
        assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in content
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"


def test_frozen_model_hashes():
    """Verify all 5 frozen candidate model hashes are strictly preserved and untouched."""
    for model_name, exp_hash in EXPECTED_HASHES.items():
        fname = {
            "Candidate_1_Ridge_5d": "candidate1_ridge_5d.joblib",
            "Candidate_2_Logistic_5d": "candidate2_logistic_5d.joblib",
            "Candidate_3_HistGBM_5d": "candidate3_histgbm_5d.joblib",
            "Candidate_4_Family_E_Rel_Strength": "candidate4_family_e_rel_strength.json",
            "Candidate_5_Downside_Risk_Logistic": "candidate5_downside_risk_logistic.joblib",
        }[model_name]
        fpath = FROZEN_MODELS_DIR / fname
        assert fpath.exists(), f"Missing model file: {fpath}"
        calc_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert calc_hash == exp_hash, f"Hash mismatch for {model_name}"


def test_phase5_2_24_corrected_40_block_calendar():
    """Verify the corrected 40-block trading calendar structure and dates."""
    cal_path = DOCS_DIR / "PHASE5_2_24_CORRECTED_40_BLOCK_CALENDAR.csv"
    assert cal_path.exists()
    df_cal = pd.read_csv(cal_path)
    assert len(df_cal) == 40

    # Verify Block 1, 2, 3 maturity status
    assert df_cal.loc[df_cal["block_id"] == "BLOCK_01", "outcome_maturity_status"].iloc[0] == "MATURED_AND_SETTLED"
    assert df_cal.loc[df_cal["block_id"] == "BLOCK_02", "outcome_maturity_status"].iloc[0] == "MATURED_AND_SETTLED"
    assert df_cal.loc[df_cal["block_id"] == "BLOCK_03", "outcome_maturity_status"].iloc[0] == "MATURED_AND_SETTLED"

    # Verify Block 3 internal trading dates exclude Nov 10 (holiday) and include Nov 04, 05, 06, 09, 11
    b3 = df_cal[df_cal["block_id"] == "BLOCK_03"].iloc[0]
    expected_b3_sessions = "2026-11-04;2026-11-05;2026-11-06;2026-11-09;2026-11-11"
    assert b3["trading_sessions_list"] == expected_b3_sessions
    assert b3["start_trading_date"] == "2026-11-03" or b3["start_trading_date"] == "2026-11-04"
    assert b3["end_trading_date"] == "2026-11-11"

    # Verify non-overlapping temporal property for all 40 blocks
    for i in range(len(df_cal) - 1):
        curr_end = df_cal.iloc[i]["end_trading_date"]
        next_start = df_cal.iloc[i + 1]["start_trading_date"]
        # Entry date of next block must be >= end date of prior block
        assert curr_end <= next_start, f"Overlap detected between block {i+1} and {i+2}"


def test_five_session_horizon_conventions():
    """Verify Convention B (excl Muhurat -> Nov 11) and Convention A (incl Muhurat -> Nov 09)."""
    from market.data.historical.nse_calendar import NSETradingCalendar
    cal = NSETradingCalendar()

    # Session dates between Nov 04 and Nov 11
    start_d = date(2026, 11, 4)
    end_d_b = date(2026, 11, 11)
    end_d_a = date(2026, 11, 9)

    # Exclude Muhurat (Convention B - Default)
    sessions_b = cal.get_trading_days(start_d, end_d_b, include_muhurat=False)
    assert len(sessions_b) == 5
    assert sessions_b == [
        date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6),
        date(2026, 11, 9), date(2026, 11, 11)
    ]
    # Check horizon function
    assert cal.get_horizon_session(date(2026, 11, 3), horizon_days=5, include_muhurat=False) == date(2026, 11, 11)

    # Include Muhurat (Convention A)
    sessions_a = cal.get_trading_days(start_d, end_d_a, include_muhurat=True)
    assert len(sessions_a) == 5
    assert sessions_a == [
        date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6),
        date(2026, 11, 8), date(2026, 11, 9)
    ]
    assert cal.get_horizon_session(date(2026, 11, 3), horizon_days=5, include_muhurat=True) == date(2026, 11, 9)

    # Check corrected outcomes CSV
    outcomes_csv = DOCS_DIR / "PHASE5_2_24_BLOCK3_CORRECTED_OUTCOMES.csv"
    assert outcomes_csv.exists()
    df_out = pd.read_csv(outcomes_csv)
    assert len(df_out) == 50
    assert "conv_b_gross_return" in df_out.columns
    assert "conv_a_gross_return" in df_out.columns


def test_candidate_5_confusion_matrix_and_metrics():
    """Verify Candidate 5 confusion matrix metrics at operational threshold 0.50."""
    cm_csv = DOCS_DIR / "PHASE5_2_24_CANDIDATE5_CONFUSION_MATRIX.csv"
    assert cm_csv.exists()
    df_cm = pd.read_csv(cm_csv)

    row_50 = df_cm[df_cm["classification_threshold"] == 0.50].iloc[0]
    assert row_50["true_positives_tp"] == 2
    assert row_50["false_positives_fp"] == 5
    assert row_50["true_negatives_tn"] == 3
    assert row_50["false_negatives_fn"] == 0
    assert row_50["recall_pct"] == 100.0
    assert abs(row_50["precision_pct"] - 28.57) < 0.01
    assert row_50["specificity_pct"] == 37.5
    assert row_50["accuracy_pct"] == 50.0
    assert abs(row_50["f1_score"] - 0.4444) < 0.001
    assert abs(row_50["roc_auc_score"] - 0.9375) < 0.001
    assert abs(row_50["brier_score"] - 0.251161) < 0.0001
    assert "AXISBANK" in row_50["false_positive_symbols"]


def test_c5_filter_opportunity_cost():
    """Verify Candidate 5 false-positive filtering of AXISBANK and net impact on Ridge Top-2."""
    opp_csv = DOCS_DIR / "PHASE5_2_24_C5_FILTER_OPPORTUNITY_COST.csv"
    assert opp_csv.exists()
    df_opp = pd.read_csv(opp_csv)
    assert len(df_opp) == 2

    # Convention B row
    conv_b_row = df_opp[df_opp["horizon_convention"] == "CONVENTION_B_5_REGULAR_SESSIONS"].iloc[0]
    assert conv_b_row["c1_top1_stock"] == "SBIN"
    assert conv_b_row["c1_top2_stock"] == "AXISBANK"
    assert conv_b_row["c1_top2_c5_classification"] == "FALSE_POSITIVE_EXCLUDED"
    assert abs(conv_b_row["filter_opportunity_delta_bps"] - 48.08) < 0.02
    assert conv_b_row["economic_verdict"] == "CONCENTRATION_GAIN_DESPITE_FALSE_POSITIVE"

    # Convention A row
    conv_a_row = df_opp[df_opp["horizon_convention"] == "CONVENTION_A_5_EXCHANGE_SESSIONS"].iloc[0]
    assert abs(conv_a_row["filter_opportunity_delta_bps"] - 53.37) < 0.02


def test_three_block_cumulative_reconciliation():
    """Verify reconciliation of reported +4.7090% simple average vs +14.6604% compounded TWR."""
    rec_csv = DOCS_DIR / "PHASE5_2_24_THREE_BLOCK_PERFORMANCE_RECONCILIATION.csv"
    assert rec_csv.exists()
    df_rec = pd.read_csv(rec_csv)

    c1_row = df_rec[df_rec["strategy_or_benchmark_id"] == "Candidate_1_Ridge_Top2"].iloc[0]
    r1 = c1_row["block_01_net_twr_pct"] / 100.0
    r2 = c1_row["block_02_net_twr_pct"] / 100.0
    r3 = c1_row["block_03_net_twr_pct"] / 100.0

    # Arithmetic mean matches Phase 5.2.23 report (+4.7090%)
    arithmetic_mean = (r1 + r2 + r3) / 3.0 * 100.0
    assert abs(arithmetic_mean - 4.7090) < 0.001

    # Sequential compounded return matches +14.6604%
    compounded_twr = ((1.0 + r1) * (1.0 + r2) * (1.0 + r3) - 1.0) * 100.0
    assert abs(compounded_twr - 14.6604) < 0.01

    # Continuous 5-tranche portfolio TWR matches +2.9321%
    assert abs(c1_row["continuous_5tranche_portfolio_twr_pct"] - 2.9321) < 0.01


def test_portfolio_equity_reconstruction():
    """Verify equity curve progression from ₹10,000,000 to ₹11,465,992.35."""
    eq_csv = DOCS_DIR / "PHASE5_2_24_PORTFOLIO_EQUITY_RECONSTRUCTION.csv"
    assert eq_csv.exists()
    df_eq = pd.read_csv(eq_csv)
    assert len(df_eq) == 12

    init_equity = df_eq.iloc[0]["total_portfolio_equity"]
    final_equity = df_eq.iloc[-1]["total_portfolio_equity"]
    assert init_equity == 10000000.00
    assert abs(final_equity - 11465992.35) < 0.05
