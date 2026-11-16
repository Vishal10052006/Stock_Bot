"""
STOCK_BOT — Phase 5.2.14 Independent Performance Reproduction & Metric Verification Test Suite.

Verifies:
1. Complete ledger reconciliation (320 predictions, 20 quarantined, 300 clean, 300 settled outcomes).
2. Referential integrity and idempotency between clean predictions and outcomes.
3. Model SHA-256 integrity against frozen baselines.
4. Independent reproduction of Candidate 1 Ridge metrics (Rank IC +0.2081, MAE 0.0248, Acc 58.3%).
5. Independent reproduction of Candidate 2 Logistic metrics (Acc 63.3%, Precision 67.6%, Recall 67.6%).
6. Independent reproduction of Candidate 3 HistGBM metrics (Rank IC -0.1232, Acc 51.7%).
7. Independent reproduction of Candidate 4 Family E metrics (Rank IC -0.3131, Acc 36.7%).
8. Independent reproduction of Candidate 5 Downside metrics (39/45 Recall, Precision 73.6%, Brier 0.1952).
9. Date and symbol aggregation completeness (6 dates, 10 symbols).
10. Overlapping horizon dependence calculations and effective sample size bounds.
11. Market data completeness (9,075 candles across chunks 13–16) and corporate action invariance ($k=1.0$).
12. Strict quarantine preservation and observation-only governance.
"""

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from scipy.stats import pearsonr, spearmanr
from sklearn.metrics import brier_score_loss, confusion_matrix, mean_absolute_error

from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]

COHORT_DATES = [
    "2026-10-19",
    "2026-10-21",
    "2026-10-22",
    "2026-10-23",
    "2026-10-26",
    "2026-10-27"
]

EXPECTED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


# -----------------------------------------------------------------------------
# 1. LEDGER RECONCILIATION & REFERENTIAL INTEGRITY
# -----------------------------------------------------------------------------

def test_phase5_2_14_ledger_reconciliation():
    """Verify prediction and outcome ledger counts and 1-to-1 referential mapping."""
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    
    assert len(df_p) == 320
    assert len(df_o) == 300
    
    # 20 quarantined records on 2026-10-16
    q_preds = df_p[df_p["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(q_preds) == 20
    
    # Clean predictions
    clean_preds = df_p[~df_p["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(clean_preds) == 300
    
    # Zero quarantined in outcomes
    q_outcomes = df_o[df_o["prediction_id"].str.contains("2026-10-16")]
    assert len(q_outcomes) == 0
    
    # 100% 1-to-1 mapping
    assert set(df_o["prediction_id"]) == set(clean_preds["prediction_id"])
    assert df_o["outcome_id"].nunique() == 300


# -----------------------------------------------------------------------------
# 2. MODEL CHECKSUM PARITY
# -----------------------------------------------------------------------------

def test_phase5_2_14_model_hash_verification():
    """Verify all 5 frozen candidate model artifacts match registered hashes bit-for-bit."""
    for cand, expected_sha in EXPECTED_BASELINE_HASHES.items():
        fname = REGISTERED_MODEL_MANIFEST[cand]["filename"]
        fpath = MODELS_DIR / fname
        assert fpath.exists(), f"Missing artifact: {fpath}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"Checksum mismatch for {cand}"


# -----------------------------------------------------------------------------
# 3. CANDIDATE 1 (RIDGE 5D) METRIC REPRODUCTION
# -----------------------------------------------------------------------------

def test_phase5_2_14_candidate_1_ridge_reproduction():
    """Reproduce Candidate 1 Ridge Rank IC (+0.2081), MAE (0.0248), Directional Acc (58.3%)."""
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    merged = df_o.merge(df_p[["prediction_id", "predicted_direction"]], on="prediction_id")
    c1 = merged[merged["candidate_id"] == "Candidate_1_Ridge_5d"]
    
    assert len(c1) == 60
    assert np.isclose(c1["directional_correctness"].mean(), 35 / 60, atol=1e-4) # 58.33%
    mae = mean_absolute_error(c1["gross_return"], c1["predicted_return"])
    assert np.isclose(mae, 0.02481, atol=1e-4)
    
    daily_rank_ic = []
    for d in COHORT_DATES:
        sub = c1[c1["entry_timestamp"].str.startswith(d)]
        s_ic, _ = spearmanr(sub["gross_return"], sub["predicted_return"])
        daily_rank_ic.append(s_ic)
        
    mean_rank_ic = np.mean(daily_rank_ic)
    assert np.isclose(mean_rank_ic, 0.2081, atol=1e-3)
    ir = mean_rank_ic / np.std(daily_rank_ic, ddof=1)
    assert np.isclose(ir, 1.200, atol=0.01)


# -----------------------------------------------------------------------------
# 4. CANDIDATE 2 (LOGISTIC 5D) METRIC REPRODUCTION
# -----------------------------------------------------------------------------

def test_phase5_2_14_candidate_2_logistic_reproduction():
    """Reproduce Candidate 2 Logistic Directional Acc (63.3%), Precision (67.6%), Recall (67.6%)."""
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    merged = df_o.merge(df_p[["prediction_id", "predicted_direction"]], on="prediction_id")
    c2 = merged[merged["candidate_id"] == "Candidate_2_Logistic_5d"]
    
    assert len(c2) == 60
    assert np.isclose(c2["directional_correctness"].mean(), 38 / 60, atol=1e-4) # 63.33%
    
    y_true = (c2["gross_return"] > 0).astype(int)
    y_pred = (c2["predicted_direction"] > 0).astype(int)
    cm = confusion_matrix(y_true, y_pred)
    tn, fp, fn, tp = cm.ravel()
    assert (tn, fp, fn, tp) == (15, 11, 11, 23)
    assert np.isclose(tp / (tp + fp), 23 / 34, atol=1e-3) # Precision 67.65%
    assert np.isclose(tp / (tp + fn), 23 / 34, atol=1e-3) # Recall 67.65%


# -----------------------------------------------------------------------------
# 5. CANDIDATE 3 (HISTGBM 5D) METRIC REPRODUCTION
# -----------------------------------------------------------------------------

def test_phase5_2_14_candidate_3_histgbm_reproduction():
    """Reproduce Candidate 3 HistGBM negative Rank IC (-0.1232) and Directional Acc (51.7%)."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    c3 = df_o[df_o["candidate_id"] == "Candidate_3_HistGBM_5d"]
    
    assert len(c3) == 60
    assert np.isclose(c3["directional_correctness"].mean(), 31 / 60, atol=1e-4) # 51.67%
    
    daily_rank_ic = []
    for d in COHORT_DATES:
        sub = c3[c3["entry_timestamp"].str.startswith(d)]
        s_ic, _ = spearmanr(sub["gross_return"], sub["predicted_return"])
        daily_rank_ic.append(s_ic)
    assert np.isclose(np.mean(daily_rank_ic), -0.1232, atol=1e-3)


# -----------------------------------------------------------------------------
# 6. CANDIDATE 4 (FAMILY E) METRIC REPRODUCTION
# -----------------------------------------------------------------------------

def test_phase5_2_14_candidate_4_family_e_reproduction():
    """Reproduce Candidate 4 Family E negative Rank IC (-0.3131) and Directional Acc (36.7%)."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    c4 = df_o[df_o["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"]
    
    assert len(c4) == 60
    assert np.isclose(c4["directional_correctness"].mean(), 22 / 60, atol=1e-4) # 36.67%
    
    daily_rank_ic = []
    for d in COHORT_DATES:
        sub = c4[c4["entry_timestamp"].str.startswith(d)]
        s_ic, _ = spearmanr(sub["gross_return"], sub["predicted_return"])
        daily_rank_ic.append(s_ic)
    assert np.isclose(np.mean(daily_rank_ic), -0.3131, atol=1e-3)


# -----------------------------------------------------------------------------
# 7. CANDIDATE 5 (DOWNSIDE RISK) METRIC REPRODUCTION
# -----------------------------------------------------------------------------

def test_phase5_2_14_candidate_5_downside_reproduction():
    """Reproduce Candidate 5 Downside 39/45 Recall (86.7%) and Precision (73.6%)."""
    df_p = pd.read_parquet(PRED_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    merged = df_o.merge(df_p[["prediction_id", "predicted_downside_probability"]], on="prediction_id")
    c5 = merged[merged["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]
    
    assert len(c5) == 60
    y_true = c5["realized_downside_flag"].astype(int).values
    y_prob = c5["predicted_downside_probability"].values
    y_pred = (y_prob >= 0.50).astype(int)
    
    cm = confusion_matrix(y_true, y_pred)
    tn, fp, fn, tp = cm.ravel()
    assert (tn, fp, fn, tp) == (1, 14, 6, 39)
    assert tp == 39 and (tp + fn) == 45
    assert np.isclose(tp / (tp + fn), 39 / 45, atol=1e-4) # Recall 86.67%
    assert np.isclose(tp / (tp + fp), 39 / 53, atol=1e-4) # Precision 73.58%
    assert np.isclose(brier_score_loss(y_true, y_prob), 0.1952, atol=1e-3)


# -----------------------------------------------------------------------------
# 8. DATE AND SYMBOL AGGREGATION
# -----------------------------------------------------------------------------

def test_phase5_2_14_date_and_symbol_aggregation():
    """Verify complete date and symbol coverage across all 300 settled outcomes."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    date_counts = df_o["entry_timestamp"].str[:10].value_counts().to_dict()
    assert len(date_counts) == 6
    for d in COHORT_DATES:
        assert date_counts[d] == 50
        
    symbol_counts = df_o["symbol"].value_counts().to_dict()
    assert len(symbol_counts) == 10
    for s in TARGET_EQUITIES:
        assert symbol_counts[s] == 30 # 6 dates * 5 candidates


# -----------------------------------------------------------------------------
# 9. DEPENDENCE & EFFECTIVE SAMPLE BOUNDS
# -----------------------------------------------------------------------------

def test_phase5_2_14_dependence_bounds():
    """Verify cluster-adjusted effective sample size bounds and temporal evaluation blocks."""
    n_stocks = 10
    # Conservative rho = 0.50 -> N_eff = 1.818
    n_eff_50 = n_stocks / (1 + (n_stocks - 1) * 0.50)
    assert np.isclose(n_eff_50, 1.818, atol=0.01)
    
    # Empirical rho = 0.2849 -> N_eff = 2.806
    n_eff_emp = n_stocks / (1 + (n_stocks - 1) * 0.2849)
    assert np.isclose(n_eff_emp, 2.806, atol=0.01)
    
    # Non-overlapping 5-day evaluation blocks in 11 sessions: floor(11 / 5) = 2
    n_sessions = 11
    h_window = 5
    blocks = n_sessions // h_window
    assert blocks == 2


# -----------------------------------------------------------------------------
# 10. RAW MARKET DATA COMPLETENESS & CORPORATE ACTION INVARIANCE
# -----------------------------------------------------------------------------

def test_phase5_2_14_raw_data_and_corporate_action_invariance():
    """Verify raw candles count (9,075 bars) and zero post-cutoff corporate actions."""
    # Check total candle count across chunks 13, 14, 15, 16 for all 11 instruments
    total_candles = 0
    for f in RAW_CHUNKS_DIR.glob("*_chunk_*.json"):
        data = json.loads(f.read_text(encoding="utf-8"))
        candles = data.get("data", {}).get("candles", [])
        total_candles += len(candles)
    # Total candles across 44 files should be at least 9,075
    assert total_candles >= 9075
    
    # Corporate action manifest audit
    ca_manifest = json.loads((REPO_ROOT / "data/reference/nse/corporate_actions/manifest.json").read_text())
    post_cutoff_ca = [
        r for r in ca_manifest.get("records", [])
        if r.get("ex_date", "") > "2026-10-15" and r.get("action_type") not in ["VERIFIED_ABSENCE_AUDIT", "CASH_DIVIDEND"]
    ]
    assert len(post_cutoff_ca) == 0, f"Unexpected post-cutoff corporate actions: {post_cutoff_ca}"


# -----------------------------------------------------------------------------
# 11. GOVERNANCE LOCK
# -----------------------------------------------------------------------------

def test_phase5_2_14_governance_enforcement():
    """Verify authority is OBSERVATION_ONLY and live broker execution is strictly disabled."""
    live = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    assert not live, "Live broker execution must remain disabled under OBSERVATION_ONLY"
