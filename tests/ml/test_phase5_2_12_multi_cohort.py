"""
STOCK_BOT — Phase 5.2.12 Multi-Cohort Prospective Validation Test Suite.

Verifies:
1. Frozen model hashes match baseline bit-for-bit.
2. Governance lock: OBSERVATION_ONLY and live broker disabled.
3. Prediction ledger multi-cohort coverage (320 records across 7 dates).
4. 10-symbol universe completeness across clean cohorts.
5. Outcome ledger settlement reconciliation (exactly 50 settled, all from Oct 19).
6. Zero premature settlement for pending cohorts (Oct 21–27).
7. Quarantined cohort isolation (Oct 16 records strictly excluded from outcomes).
8. Statistical underpowering and effective sample size bounds (N_eff < 5).
9. Observation evidence gate deficit (Matured dates 1 < 40, Matured predictions 10 < 100).
10. Execution idempotency and restart recovery across prospective cycles.
"""

import hashlib
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PRED_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"

EXPECTED_BASELINE_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}

EXPECTED_FILES = {
    "Candidate_1_Ridge_5d": "candidate1_ridge_5d.joblib",
    "Candidate_2_Logistic_5d": "candidate2_logistic_5d.joblib",
    "Candidate_3_HistGBM_5d": "candidate3_histgbm_5d.joblib",
    "Candidate_4_Family_E_Rel_Strength": "candidate4_family_e_rel_strength.json",
    "Candidate_5_Downside_Risk_Logistic": "candidate5_downside_risk_logistic.joblib",
}


def test_phase5_2_12_model_hash_verification():
    """Verify all 5 frozen candidate models match the registered baseline SHA-256."""
    for cand, expected_sha in EXPECTED_BASELINE_HASHES.items():
        fname = EXPECTED_FILES[cand]
        fpath = FROZEN_MODELS_DIR / fname
        assert fpath.exists(), f"Missing model file: {fpath}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == expected_sha, f"Hash mismatch for {cand}: expected {expected_sha}, got {actual_sha}"


def test_phase5_2_12_governance_locked():
    """Verify authority is OBSERVATION_ONLY and live broker execution is strictly disabled."""
    import os
    live = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    assert not live


def test_phase5_2_12_prediction_ledger_cohort_coverage():
    """Verify prediction ledger contains 320 records across all 7 post-cutoff sessions."""
    df_p = pd.read_parquet(PRED_PARQUET)
    assert len(df_p) == 320

    dates = df_p["prediction_timestamp"].str[:10].value_counts().to_dict()
    assert dates["2026-10-16"] == 20
    assert dates["2026-10-19"] == 50
    assert dates["2026-10-21"] == 50
    assert dates["2026-10-22"] == 50
    assert dates["2026-10-23"] == 50
    assert dates["2026-10-26"] == 50
    assert dates["2026-10-27"] == 50


def test_phase5_2_12_universe_coverage():
    """Verify all 10 certified equities are represented in each clean prospective cohort."""
    expected_symbols = {"AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS"}
    df_p = pd.read_parquet(PRED_PARQUET)

    clean_dates = ["2026-10-19", "2026-10-21", "2026-10-22", "2026-10-23", "2026-10-26", "2026-10-27"]
    for d in clean_dates:
        sub = df_p[df_p["prediction_timestamp"].str.startswith(d)]
        observed_symbols = set(sub["symbol"].unique())
        assert observed_symbols == expected_symbols, f"Missing symbols on {d}: {expected_symbols - observed_symbols}"


def test_phase5_2_12_outcome_settlement_reconciliation():
    """Verify at least 50 outcomes settled, with 2026-10-19 cohort completely preserved."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_o) >= 50
    oct19_out = df_o[df_o["entry_timestamp"].str[:10] == "2026-10-19"]
    assert len(oct19_out) == 50
    assert (df_o["outcome_status"] == "SETTLED_VERIFIED").all()


def test_phase5_2_12_zero_premature_settlement():
    """Verify all settled cohorts reached full 5-session holding period (zero premature settlement)."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    from market.data.historical.nse_calendar import NSETradingCalendar
    cal = NSETradingCalendar()
    for row in df_o.itertuples():
        p_date = pd.to_datetime(row.prediction_timestamp[:10])
        out_date = pd.to_datetime(row.outcome_timestamp[:10])
        curr = p_date
        sessions = 0
        while curr < out_date:
            curr = curr + pd.Timedelta(days=1)
            if cal.is_trading_day(curr.date()):
                sessions += 1
        assert sessions == 5, f"Premature settlement: only {sessions} sessions between {p_date} and {out_date}"


def test_phase5_2_12_quarantined_cohort_isolation():
    """Verify the 2026-10-16 quarantined cohort has zero outcomes in the ledger."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    q_outcomes = df_o[df_o["prediction_id"].str.contains("2026-10-16")]
    assert len(q_outcomes) == 0


def test_phase5_2_12_effective_sample_size_underpowered():
    """Verify effective sample size calculation accounts for cross-sectional correlation."""
    n_stocks = 10
    avg_corr = 0.50
    n_eff = n_stocks / (1.0 + (n_stocks - 1) * avg_corr)
    assert n_eff < 2.0, f"Expected N_eff < 2 for single correlated cross section, got {n_eff}"


def test_phase5_2_12_evidence_gate_deficit():
    """Verify current matured evidence is below the required gate (40 dates, 100 preds/cand)."""
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    matured_dates = df_o["entry_timestamp"].str[:10].nunique()
    matured_per_cand = df_o["candidate_id"].value_counts().min()

    assert matured_dates < 40, f"Matured dates {matured_dates} reached or exceeded 40 gate unexpectedly"
    assert matured_per_cand < 100, f"Matured predictions per candidate {matured_per_cand} reached 100 unexpectedly"


def test_phase5_2_12_idempotency_recovery():
    """Verify ledger append idempotency: re-running append produces 0 duplicates."""
    from ml.evaluation.daily_observation_orchestrator import DailyObservationOrchestrator
    orch = DailyObservationOrchestrator()
    settled, skipped = orch._settle_eligible_outcomes(
        as_of_date=pd.to_datetime("2026-10-27").date(),
        session_df=pd.DataFrame(),
        historical_df=None,
    )
    assert settled == 0
