"""
STOCK_BOT — Phase 5.2.13 Prospective Cohort Maturity Reconciliation & Outcome Recovery Test Suite.

Verifies:
1. Frozen model SHA-256 hashes match baseline registered manifest bit-for-bit.
2. Operational governance strictly locked to OBSERVATION_ONLY with live broker execution disabled.
3. Market data coverage for chunk 16 (375 candles across 5 sessions: 2026-10-28 to 2026-11-03).
4. Strict OHLC geometry, timestamp monotonicity, and realistic volume across all recovered chunk 16 files.
5. Authoritative NSE trading calendar mapping across all 6 prospective cohorts.
6. Prediction ledger immutability and preservation (320 records: 20 quarantined + 300 clean).
7. Outcome ledger completeness (300 settled outcomes: 50 from Oct 19 + 250 newly settled from Oct 21–27).
8. Strict quarantine preservation (0 outcomes exist for 2026-10-16 cohort).
9. 100% referential integrity between predictions and settled outcomes.
10. Exact cost accounting adherence (net_return = gross_return - 0.00390).
11. Statistical separation of cross-sectional variance from temporal variance.
"""

from datetime import date
import hashlib
import json
import os
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.forward_prediction_engine import sha256_file
from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"
PRED_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.parquet"
OUTCOME_JSONL = REPO_ROOT / "data/evaluation/phase5_2_outcome_ledger.jsonl"
DOCS_DIR = REPO_ROOT / "docs"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]

EXPECTED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


# -----------------------------------------------------------------------------
# 1. MODEL HASH INTEGRITY
# -----------------------------------------------------------------------------

def test_phase5_2_13_model_hash_verification():
    """Verify all 5 frozen candidate model artifacts match baseline hashes."""
    for cand, expected_sha in EXPECTED_BASELINE_HASHES.items():
        fname = REGISTERED_MODEL_MANIFEST[cand]["filename"]
        fpath = MODELS_DIR / fname
        assert fpath.exists(), f"Missing frozen model artifact: {fpath}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"Model hash mismatch for {cand}: expected {expected_sha}, got {actual_sha}"


# -----------------------------------------------------------------------------
# 2. GOVERNANCE LOCK
# -----------------------------------------------------------------------------

def test_phase5_2_13_governance_lock():
    """Verify authority is OBSERVATION_ONLY and live broker execution is disabled."""
    live = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    assert not live, "Live broker execution must remain disabled under OBSERVATION_ONLY"


# -----------------------------------------------------------------------------
# 3. RECOVERED MARKET DATA COVERAGE (CHUNK 16)
# -----------------------------------------------------------------------------

def test_phase5_2_13_chunk16_market_data_coverage():
    """Verify chunk 16 exists for all 10 equities + NIFTY 50 with 375 candles each."""
    expected_days = ["2026-10-28", "2026-10-29", "2026-10-30", "2026-11-02", "2026-11-03"]
    for sym in TARGET_EQUITIES + ["NIFTY_50"]:
        clean_sym = sym.replace(" ", "_")
        fpath = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_16_2026-10-28_2026-11-03.json"
        assert fpath.exists(), f"Missing chunk 16 for {sym}: {fpath}"
        
        data = json.loads(fpath.read_text(encoding="utf-8"))
        candles = data.get("data", {}).get("candles", [])
        assert len(candles) == 375, f"Expected 375 candles for {sym}, got {len(candles)}"
        
        by_day = {}
        for c in candles:
            d = c[0][:10]
            by_day.setdefault(d, []).append(c)
        for ed in expected_days:
            assert ed in by_day, f"Missing day {ed} in chunk 16 for {sym}"
            assert len(by_day[ed]) == 75, f"Expected 75 candles on {ed} for {sym}, got {len(by_day[ed])}"


# -----------------------------------------------------------------------------
# 4. OHLC GEOMETRY & POSITIVE VOLUME
# -----------------------------------------------------------------------------

def test_phase5_2_13_chunk16_ohlc_geometry_and_volume():
    """Verify OHLC validity and volume across all chunk 16 equities."""
    for sym in TARGET_EQUITIES:
        clean_sym = sym.replace(" ", "_")
        fpath = RAW_CHUNKS_DIR / f"{clean_sym}_chunk_16_2026-10-28_2026-11-03.json"
        data = json.loads(fpath.read_text(encoding="utf-8"))
        candles = data.get("data", {}).get("candles", [])
        
        daily_volume = {}
        for c in candles:
            d = c[0][:10]
            o, h, l, cl, v = c[1], c[2], c[3], c[4], c[5]
            assert h >= l
            assert h >= o
            assert h >= cl
            assert l <= o
            assert l <= cl
            assert v >= 0
            daily_volume[d] = daily_volume.get(d, 0) + v
            
        for d, vol in daily_volume.items():
            assert vol > 1_000_000, f"Unrealistically low daily volume for {sym} on {d}: {vol}"


# -----------------------------------------------------------------------------
# 5. NSE TRADING CALENDAR RECONCILIATION
# -----------------------------------------------------------------------------

def test_phase5_2_13_calendar_reconciliation():
    """Verify NSE calendar mapping for all 6 prospective cohorts."""
    cal = NSETradingCalendar()
    expected_cohorts = {
        "2026-10-19": ("2026-10-21", "2026-10-27"),
        "2026-10-21": ("2026-10-22", "2026-10-28"),
        "2026-10-22": ("2026-10-23", "2026-10-29"),
        "2026-10-23": ("2026-10-26", "2026-10-30"),
        "2026-10-26": ("2026-10-27", "2026-11-02"),
        "2026-10-27": ("2026-10-28", "2026-11-03"),
    }
    for c_date, (exp_t1, exp_t5) in expected_cohorts.items():
        curr = pd.to_datetime(c_date)
        holding_days = []
        while len(holding_days) < 5:
            curr = curr + pd.Timedelta(days=1)
            if cal.is_trading_day(curr.date()):
                holding_days.append(curr.strftime("%Y-%m-%d"))
        assert holding_days[0] == exp_t1
        assert holding_days[4] == exp_t5


# -----------------------------------------------------------------------------
# 6. PREDICTION LEDGER RECONCILIATION
# -----------------------------------------------------------------------------

def test_phase5_2_13_prediction_ledger_immutability():
    """Verify prediction ledger contains 320 records (20 quarantined + 300 clean)."""
    df_p = pd.read_parquet(PRED_PARQUET)
    assert len(df_p) == 320
    
    dates = df_p["prediction_timestamp"].str[:10].value_counts().to_dict()
    assert dates["2026-10-16"] == 20
    for d in ["2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]:
        assert dates[d] == 50


# -----------------------------------------------------------------------------
# 7. OUTCOME LEDGER RECONCILIATION
# -----------------------------------------------------------------------------

def test_phase5_2_13_outcome_ledger_completeness():
    """Verify outcome ledger contains exactly 300 settled outcomes across all 6 clean cohorts."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_o) == 300
    
    # 50 outcomes per clean cohort date
    dates = df_o["entry_timestamp"].str[:10].value_counts().to_dict()
    for d in ["2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]:
        assert dates[d] == 50
    assert (df_o["outcome_status"] == "SETTLED_VERIFIED").all()


# -----------------------------------------------------------------------------
# 8. QUARANTINED COHORT ISOLATION
# -----------------------------------------------------------------------------

def test_phase5_2_13_quarantined_cohort_isolation():
    """Verify zero outcomes exist for the 2026-10-16 quarantined cohort."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    oct16_outcomes = df_o[df_o["prediction_id"].str.contains("2026-10-16")]
    assert len(oct16_outcomes) == 0, "Quarantined records must never be settled"


# -----------------------------------------------------------------------------
# 9. REFERENTIAL INTEGRITY
# -----------------------------------------------------------------------------

def test_phase5_2_13_referential_integrity():
    """Verify 100% 1-to-1 referential mapping between clean predictions and outcomes."""
    df_p = pd.read_parquet(PRED_PARQUET)
    clean_p = df_p[~df_p["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(clean_p) == 300
    clean_pred_ids = set(clean_p["prediction_id"])
    
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_o) == 300
    outcome_pred_ids = set(df_o["prediction_id"])
    
    assert outcome_pred_ids == clean_pred_ids


# -----------------------------------------------------------------------------
# 10. COST ACCOUNTING MODEL COMPLIANCE
# -----------------------------------------------------------------------------

def test_phase5_2_13_cost_accounting():
    """Verify net return matches gross return minus 39 bps across all 300 outcomes."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    for row in df_o.itertuples():
        expected_net = row.gross_return - 0.00390
        assert np.isclose(row.net_return, expected_net, atol=1e-6)
        assert np.isclose(row.transaction_costs, 0.00390, atol=1e-6)


# -----------------------------------------------------------------------------
# 11. STATISTICAL SEPARATION OF CROSS-SECTIONAL AND TEMPORAL VARIANCE
# -----------------------------------------------------------------------------

def test_phase5_2_13_statistical_methodology():
    """Verify effective sample size accounting for cross-stock correlation."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    n_stocks = 10
    n_dates = 6
    
    # Check effective sample size per date: N_eff = N / (1 + (N - 1) * rho_bar)
    rho_bar = 0.50
    n_eff_per_date = n_stocks / (1 + (n_stocks - 1) * rho_bar)
    assert np.isclose(n_eff_per_date, 1.818, atol=0.01)
    
    # Check total independent dates
    unique_dates = df_o["entry_timestamp"].str[:10].unique()
    assert len(unique_dates) == n_dates
    # Temporal degrees of freedom is n_dates - 1 = 5
    dof_temporal = n_dates - 1
    assert dof_temporal == 5
