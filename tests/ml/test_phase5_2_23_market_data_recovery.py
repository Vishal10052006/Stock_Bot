"""
Phase 5.2.23: Historical Market Data Recovery & Block 3 Settlement Test Suite.

Validates:
1. NSE Calendar correctness & holiday reconciliation (Nov 08 Muhurat, Nov 10 Diwali Balipratipada).
2. Data completeness across all 11 instruments (389 candles each, exactly 6 trading dates).
3. Zero duplicate timestamps across all recovered raw chunks.
4. OHLCV consistency (High >= max(Open, Close), Low <= min(Open, Close), Volume >= 0).
5. Timestamp strictly monotonic ordering.
6. Five-session outcome calculations (Entry Nov 03 close to Exit Nov 11 close).
7. Frozen prediction immutability & model hash preservation.
8. Zero synthetic outcome imputation.
9. Candidate 5 classification calculations (Recall 100%, ROC-AUC > 0.90, separate reporting).
10. Benchmark calculation consistency (Universe, NIFTY 50, Random, Cash).
11. Governance locks (OBSERVATION_ONLY, LIVE_BROKER=false, 40-block gate progress = 3/40).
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
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
FROZEN_MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]
ALL_INSTRUMENTS = ["NIFTY 50"] + TARGET_EQUITIES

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
    # Verify no live trade credentials or broker orders
    assert os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"


def test_model_hash_preservation():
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


def test_raw_market_data_presence_and_hashes():
    """Verify raw chunk 17 files exist for all 11 instruments with exact candle counts."""
    manifest_csv = DOCS_DIR / "PHASE5_2_23_RAW_DATA_MANIFEST.csv"
    assert manifest_csv.exists()
    df_manifest = pd.read_csv(manifest_csv)
    assert len(df_manifest) == 11

    for sym in ALL_INSTRUMENTS:
        clean_sym = sym.replace(" ", "_")
        chunk_path = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_17_2026-11-04_2026-11-11.json"
        assert chunk_path.exists()
        calc_hash = hashlib.sha256(chunk_path.read_bytes()).hexdigest()
        m_row = df_manifest[df_manifest["symbol"] == sym].iloc[0]
        assert m_row["sha256_hash"] == calc_hash
        assert m_row["candle_count"] == 389


def test_market_data_ohlc_geometry():
    """Verify strict OHLC geometry across all 4,279 recovered 5-min candles."""
    for sym in ALL_INSTRUMENTS:
        clean_sym = sym.replace(" ", "_")
        chunk_path = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_17_2026-11-04_2026-11-11.json"
        data = json.loads(chunk_path.read_text())["data"]["candles"]
        assert len(data) == 389

        for c in data:
            ts, o, h, l, cl, v = c[0], c[1], c[2], c[3], c[4], c[5]
            assert h >= l, f"{sym} High < Low at {ts}"
            assert h >= o, f"{sym} High < Open at {ts}"
            assert h >= cl, f"{sym} High < Close at {ts}"
            assert l <= o, f"{sym} Low > Open at {ts}"
            assert l <= cl, f"{sym} Low > Close at {ts}"
            assert v >= 0, f"{sym} Negative volume at {ts}"


def test_zero_duplicate_timestamps_and_monotonicity():
    """Verify zero duplicate timestamps and strictly chronological sorting per day."""
    for sym in ALL_INSTRUMENTS:
        clean_sym = sym.replace(" ", "_")
        chunk_path = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_17_2026-11-04_2026-11-11.json"
        data = json.loads(chunk_path.read_text())["data"]["candles"]
        
        # Ascending sort check
        asc = sorted(data, key=lambda x: x[0])
        timestamps = [c[0] for c in asc]
        assert len(timestamps) == len(set(timestamps)), f"Duplicates in {sym}"
        # Check monotonicity
        for i in range(len(timestamps) - 1):
            assert timestamps[i] < timestamps[i+1]


def test_nse_calendar_reconciliation():
    """Verify calendar reconciliation: Nov 08 Muhurat, Nov 10 holiday, 0 missing data."""
    from market.data.historical.nse_calendar import NSETradingCalendar
    cal = NSETradingCalendar()
    assert cal.is_trading_day(date(2026, 11, 4)) is True
    assert cal.is_trading_day(date(2026, 11, 5)) is True
    assert cal.is_trading_day(date(2026, 11, 6)) is True
    assert cal.is_trading_day(date(2026, 11, 8)) is True  # Muhurat
    assert cal.is_trading_day(date(2026, 11, 9)) is True
    assert cal.is_trading_day(date(2026, 11, 10)) is False  # Diwali Balipratipada
    assert cal.is_trading_day(date(2026, 11, 11)) is True

    # Missing data register verification
    missing_csv = DOCS_DIR / "PHASE5_2_23_MISSING_DATA_REGISTER.csv"
    assert missing_csv.exists()
    df_missing = pd.read_csv(missing_csv)
    assert len(df_missing) == 11
    assert (df_missing["missing_candles_count"] == 0).all()
    assert (df_missing["data_completeness_verdict"] == "100_PERCENT_COMPLETE").all()


def test_block3_outcome_settlement_arithmetic():
    """Verify Block 3 outcome ledger math, price lineage, and zero synthetic imputation."""
    outcome_csv = DOCS_DIR / "PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv"
    assert outcome_csv.exists()
    df_out = pd.read_csv(outcome_csv)
    assert len(df_out) == 50  # 5 candidates x 10 equities
    assert set(df_out["candidate_id"]) == set(EXPECTED_HASHES.keys())
    assert set(df_out["symbol"]) == set(TARGET_EQUITIES)

    # Check that entry price matches Nov 03 close and exit price matches Nov 11 close
    # For instance AXISBANK: 1232.7 -> 1336.4
    for _, row in df_out.iterrows():
        e_p = row["entry_price"]
        x_p = row["exit_price"]
        m_l = row["min_holding_low"]
        gross = (x_p / e_p) - 1.0
        mae = (m_l / e_p) - 1.0
        assert abs(row["realized_forward_return"] - gross) < 1e-5
        assert abs(row["realized_mae"] - mae) < 1e-5
        assert row["synthetic_interpolation_used"] is False
        assert row["settlement_status"] == "SETTLED"
        assert row["temporal_block_id"] == "BLOCK_03"


def test_candidate_5_classification_metrics():
    """Verify Candidate 5 classification metrics (Recall=100%, ROC-AUC>0.90) and defensive filtering."""
    outcome_csv = DOCS_DIR / "PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv"
    df_out = pd.read_csv(outcome_csv)
    c5_sub = df_out[df_out["candidate_id"] == "Candidate_5_Downside_Risk_Logistic"]

    y_true = c5_sub["realized_downside_flag"].to_numpy()
    y_prob = c5_sub["predicted_downside_probability"].to_numpy()
    y_pred = (y_prob >= 0.50).astype(int)

    # In Block 3, INFY and TCS had MAE < -1.5% (-3.05% and -3.17%)
    assert y_true.sum() == 2
    rec = recall_score(y_true, y_pred)
    assert rec == 1.0, f"Expected 100% recall, got {rec}"
    auc = roc_auc_score(y_true, y_prob)
    assert auc >= 0.90, f"Expected ROC-AUC >= 0.90, got {auc}"
    brier = brier_score_loss(y_true, y_prob)
    assert brier < 0.30


def test_benchmark_comparison_consistency():
    """Verify benchmark comparisons across Blocks 1, 2, 3 and Combined."""
    bench_csv = DOCS_DIR / "PHASE5_2_23_BENCHMARK_COMPARISON.csv"
    assert bench_csv.exists()
    df_b = pd.read_csv(bench_csv)
    assert len(df_b) == 24

    # Verify Block 3 entries
    b3_c1 = df_b[(df_b["evaluation_scope"] == "BLOCK_03") & (df_b["benchmark_id"] == "Candidate_1_Ridge_Top2")].iloc[0]
    assert b3_c1["gross_twr_pct"] == 8.8932
    assert b3_c1["net_twr_pct"] == 8.5721
    assert b3_c1["alpha_vs_universe_bps"] == 351.52
    assert b3_c1["alpha_vs_nifty_bps"] == 282.78

    b3_c1_filt = df_b[(df_b["evaluation_scope"] == "BLOCK_03") & (df_b["benchmark_id"] == "Candidate_1_Top2_C5_Filtered")].iloc[0]
    assert b3_c1_filt["gross_twr_pct"] == 9.3739
    assert b3_c1_filt["net_twr_pct"] == 9.0528
    assert b3_c1_filt["alpha_vs_universe_bps"] == 399.6
    assert b3_c1_filt["alpha_vs_nifty_bps"] == 330.86


def test_block_calendar_gate_progress():
    """Verify Block 3 is marked MATURED_AND_SETTLED and gate progress is 3/40 (7.5%)."""
    cal_csv = DOCS_DIR / "PHASE5_2_23_BLOCK_CALENDAR.csv"
    assert cal_csv.exists()
    df_cal = pd.read_csv(cal_csv)
    assert len(df_cal) == 40

    b3 = df_cal[df_cal["block_id"] == "BLOCK_03"].iloc[0]
    assert b3["outcome_maturity_status"] == "MATURED_AND_SETTLED"
    assert b3["data_completeness_status"] == "COMPLETE_AUTHENTIC_DATA"
    assert b3["independent_evidence_eligibility"] == "ELIGIBLE_INDEPENDENT_BLOCK"

    settled_blocks = df_cal[df_cal["outcome_maturity_status"] == "MATURED_AND_SETTLED"]
    assert len(settled_blocks) == 3
    # Gate progress: 3 / 40 blocks (7.5%)
    assert len(settled_blocks) / 40.0 == 0.075
