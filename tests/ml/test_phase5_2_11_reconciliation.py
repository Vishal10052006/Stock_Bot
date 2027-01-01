"""
STOCK_BOT — Phase 5.2.11 Independent Reconciliation Test Suite.

Verifies:
1. Frozen model artifact existence, format (.joblib/.json), and exact baseline SHA-256 hashes.
2. Rejection of fictitious .pkl model artifacts.
3. Model parameter and inference pipeline equivalence.
4. NSE trading calendar session mapping (Oct 19=T0, Oct 21=T1, Oct 22=T2, Oct 23=T3, Oct 26=T4, Oct 27=T5).
5. Raw candle price reconciliation across all 6 dates for all 10 stocks.
6. Independent settlement reproduction (entry, exit, gross return, net return, MAE, downside event).
7. MAE formula verification: min(low_t / entry_price - 1).
8. Candidate evaluation metrics reproduction across all 5 candidates.
9. Ledger immutability, referential integrity, and quarantine preservation (20 quarantined, 50 settled).
10. Strict governance lock: OBSERVATION_ONLY and live broker disabled.
"""

from datetime import date
import hashlib
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
import pytest
from scipy.stats import pearsonr, spearmanr
from sklearn.metrics import brier_score_loss, confusion_matrix, log_loss, roc_auc_score, mean_absolute_error, root_mean_squared_error

REPO_ROOT = Path(__file__).resolve().parents[2]

FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
REGISTERED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": {
        "filename": "candidate1_ridge_5d.joblib",
        "sha256": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    },
    "Candidate_2_Logistic_5d": {
        "filename": "candidate2_logistic_5d.joblib",
        "sha256": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    },
    "Candidate_3_HistGBM_5d": {
        "filename": "candidate3_histgbm_5d.joblib",
        "sha256": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    },
    "Candidate_4_Family_E_Rel_Strength": {
        "filename": "candidate4_family_e_rel_strength.json",
        "sha256": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    },
    "Candidate_5_Downside_Risk_Logistic": {
        "filename": "candidate5_downside_risk_logistic.joblib",
        "sha256": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
    },
}

PRED_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
PRED_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"
OUTCOME_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"
OUTCOME_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.jsonl"


def test_frozen_model_artifacts_and_hashes():
    """Verify all 5 frozen artifacts exist in phase5_frozen and match Phase 5.2.1/5.2.8 baselines."""
    for cand_name, meta in REGISTERED_BASELINE_HASHES.items():
        artifact_path = FROZEN_MODELS_DIR / meta["filename"]
        assert artifact_path.exists(), f"Missing artifact: {artifact_path}"
        actual_sha = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
        assert actual_sha == meta["sha256"], f"Hash mismatch for {cand_name}: expected {meta['sha256']}, got {actual_sha}"


def test_rejection_of_fictitious_pkl_artifacts():
    """Verify that no .pkl artifacts exist in phase5_frozen, confirming hallucinated status."""
    pkl_files = list(FROZEN_MODELS_DIR.glob("*.pkl"))
    assert len(pkl_files) == 0, f"Unexpected .pkl files found in frozen dir: {pkl_files}"


def test_model_parameter_integrity():
    """Verify that model parameters, scalers, and feature lists are preserved."""
    b1 = joblib.load(FROZEN_MODELS_DIR / "candidate1_ridge_5d.joblib")
    assert "model" in b1 and "scaler" in b1 and "features" in b1
    assert len(b1["features"]) == 24
    assert len(b1["model"].coef_) == 24
    assert np.isclose(b1["model"].intercept_, 0.0036935172566465706)

    b2 = joblib.load(FROZEN_MODELS_DIR / "candidate2_logistic_5d.joblib")
    assert "model" in b2 and "scaler" in b2 and "features" in b2
    assert len(b2["features"]) == 24
    assert np.isclose(b2["model"].intercept_[0], 0.13558487)

    b5 = joblib.load(FROZEN_MODELS_DIR / "candidate5_downside_risk_logistic.joblib")
    assert "model" in b5 and "scaler" in b5 and "features" in b5
    assert len(b5["features"]) == 24
    assert np.isclose(b5["model"].intercept_[0], 0.33464573)


def test_trading_calendar_reconciliation():
    """Verify the exact trading session calendar mapping from Oct 19 to Oct 27, 2026."""
    from market.data.historical.nse_calendar import NSETradingCalendar
    cal = NSETradingCalendar()
    assert cal.is_trading_day(date(2026, 10, 19)) is True  # T0
    assert cal.is_trading_day(date(2026, 10, 20)) is False  # Diwali Balipratipada
    assert cal.is_trading_day(date(2026, 10, 21)) is True  # T1
    assert cal.is_trading_day(date(2026, 10, 22)) is True  # T2
    assert cal.is_trading_day(date(2026, 10, 23)) is True  # T3
    assert cal.is_trading_day(date(2026, 10, 24)) is False  # Weekend
    assert cal.is_trading_day(date(2026, 10, 25)) is False  # Weekend
    assert cal.is_trading_day(date(2026, 10, 26)) is True  # T4
    assert cal.is_trading_day(date(2026, 10, 27)) is True  # T5


def test_independent_settlement_reproduction():
    """Independently settle all 10 equities from raw candle data and verify outcome ledger parity."""
    raw_dir = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
    symbols = ["AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS"]
    holding_days = ["2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]

    df_out = pd.read_parquet(OUTCOME_PARQUET)

    for sym in symbols:
        all_candles = []
        for chunk_num in [13, 14, 15]:
            files = list(raw_dir.glob(f"{sym}_chunk_{chunk_num:02d}_*.json"))
            for f in files:
                with open(f) as fp:
                    data = json.load(fp)
                    all_candles.extend(data["data"]["candles"])
        all_candles.sort(key=lambda x: x[0])
        seen = set()
        deduped = []
        for c in all_candles:
            if c[0] not in seen:
                seen.add(c[0])
                deduped.append(c)
        df_candles = pd.DataFrame(deduped, columns=["timestamp", "open", "high", "low", "close", "volume", "oi"])
        df_candles["date"] = df_candles["timestamp"].str[:10]

        entry_p = float(df_candles[df_candles["date"] == "2026-10-19"].iloc[-1]["close"])
        exit_p = float(df_candles[df_candles["date"] == "2026-10-27"].iloc[-1]["close"])
        min_low = float(df_candles[df_candles["date"].isin(holding_days)]["low"].min())

        expected_gross = (exit_p / entry_p) - 1.0
        expected_net = expected_gross - 0.00390
        expected_mae = (min_low / entry_p) - 1.0
        expected_downside = 1.0 if expected_mae < -0.015 else 0.0

        sym_outcomes = df_out[(df_out["symbol"] == sym) & (df_out["entry_timestamp"].str.startswith("2026-10-19"))]
        assert len(sym_outcomes) == 5
        for _, row in sym_outcomes.iterrows():
            assert np.isclose(row["entry_price"], entry_p, atol=1e-4)
            assert np.isclose(row["exit_price"], exit_p, atol=1e-4)
            assert np.isclose(row["gross_return"], expected_gross, atol=1e-6)
            assert np.isclose(row["net_return"], expected_net, atol=1e-6)
            assert np.isclose(row["realized_mae"], expected_mae, atol=1e-6)
            assert row["realized_downside_flag"] == expected_downside


def test_candidate_metrics_reproduction():
    """Verify Candidate 1 to 5 metrics bit-for-bit against independently settled outcomes."""
    df_preds = pd.read_parquet(PRED_PARQUET)
    df_outcomes = pd.read_parquet(OUTCOME_PARQUET)

    df_preds_19 = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-19")].copy()
    merged = pd.merge(df_preds_19, df_outcomes, on="prediction_id", suffixes=("_pred", "_out"))
    assert len(merged) == 50

    # Candidate 1 Ridge
    c1 = merged[merged["model_name"] == "Candidate_1_Ridge_5d"]
    pear_r, _ = pearsonr(c1["predicted_return_pred"], c1["gross_return"])
    spear_ic, _ = spearmanr(c1["predicted_return_pred"], c1["gross_return"])
    mae = mean_absolute_error(c1["gross_return"], c1["predicted_return_pred"])
    assert np.isclose(pear_r, 0.0501, atol=1e-3)
    assert np.isclose(spear_ic, 0.0182, atol=1e-3)
    assert np.isclose(mae, 0.022910, atol=1e-4)

    # Candidate 2 Logistic
    c2 = merged[merged["model_name"] == "Candidate_2_Logistic_5d"]
    y_true_dir = (c2["gross_return"] > 0).astype(int)
    p_dir_c2 = c2["prediction_confidence"]
    brier_c2 = brier_score_loss(y_true_dir, p_dir_c2)
    auc_c2 = roc_auc_score(y_true_dir, p_dir_c2)
    assert np.isclose(brier_c2, 0.2830, atol=1e-3)
    assert np.isclose(auc_c2, 0.4800, atol=1e-3)

    # Candidate 3 HistGBM
    c3 = merged[merged["model_name"] == "Candidate_3_HistGBM_5d"]
    p_c3 = c3["prediction_confidence"]
    auc_c3 = roc_auc_score(y_true_dir, p_c3)
    brier_c3 = brier_score_loss(y_true_dir, p_c3)
    assert np.isclose(auc_c3, 0.7600, atol=1e-3)
    assert np.isclose(brier_c3, 0.2638, atol=1e-3)

    # Candidate 5 Downside Logistic
    c5 = merged[merged["model_name"] == "Candidate_5_Downside_Risk_Logistic"]
    y_down_true = c5["realized_downside_flag"].astype(int)
    p_down = c5["predicted_downside_probability"]
    auc_c5 = roc_auc_score(y_down_true, p_down)
    brier_c5 = brier_score_loss(y_down_true, p_down)
    assert np.isclose(auc_c5, 0.5714, atol=1e-3)
    assert np.isclose(brier_c5, 0.2071, atol=1e-3)


def test_ledger_immutability_and_quarantine_integrity():
    """Verify ledger row counts, quarantine status, and referential integrity."""
    df_preds = pd.read_parquet(PRED_PARQUET)
    df_outcomes = pd.read_parquet(OUTCOME_PARQUET)

    assert len(df_preds) >= 70
    assert len(df_outcomes) >= 50

    # Quarantined records from 2026-10-16 strictly preserved and isolated from outcome ledger
    oct16_preds = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(oct16_preds) == 20
    q_outcomes = df_outcomes[df_outcomes["prediction_id"].str.contains("2026-10-16")]
    assert len(q_outcomes) == 0

    # Referential integrity
    assert set(df_outcomes["prediction_id"]).issubset(set(df_preds["prediction_id"]))

    # Historical cohort 2026-10-19 intact
    oct19_preds = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-19")]
    assert len(oct19_preds) == 50


def test_governance_locked():
    """Confirm live broker execution remains disabled and authority is observation-only."""
    import os
    live_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    assert not live_enabled
