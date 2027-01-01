"""
Phase 5.2.21: Prospective Validation Operations & Independent Evidence Accumulation Tests.

Verifies:
1. Governance locks (OBSERVATION_ONLY, broker disabled).
2. Frozen candidate model artifact hashes (exact bit-level preservation).
3. Ledger immutability (320 predictions, 300 settled outcomes, zero duplicates).
4. Authoritative non-overlapping 5-session block construction:
   - Exactly 40 blocks.
   - Each block has 5 trading sessions.
   - Zero intersection of holding sessions across qualifying independent blocks.
5. NSE holiday and weekend exclusion logic.
6. Overlapping cohorts isolation (Cohorts 2-5 excluded from 40-block gate count).
7. Anti-lookahead temporal ordering (candles -> features -> inference -> publication < outcome).
8. Outcome maturity settlement and zero synthetic imputation.
9. Execution evidence strictly classified as PRICE_REFERENCE_ONLY.
10. Evidence gate status: 2 completed, 38 remaining, promotion locked.
11. Candidate status: HistGBM and Family E permanently rejected, Ridge in active evaluation.
12. All required Phase 5.2.21 deliverables present and non-empty.
13. Authorized decision token: PROSPECTIVE_VALIDATION_OPERATIONAL_CONTINUE_OBSERVATION.
"""

import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from ml.evaluation.prospective_validator import (
    ProspectiveValidator,
    EXPECTED_CANDIDATE_MANIFEST,
    NSE_HOLIDAYS_2026_2027,
    is_nse_trading_day
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
MODELS_DIR = REPO_ROOT / "data/models/phase5_frozen"
DATA_DIR = REPO_ROOT / "data"
PRED_PARQUET = DATA_DIR / "evaluation/phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = DATA_DIR / "evaluation/phase5_2_outcome_ledger.parquet"


# =====================================================================
# 1. GOVERNANCE & INTEGRITY TESTS
# =====================================================================

def test_governance_observation_only_and_broker_disabled():
    """Verify strictly OBSERVATION_ONLY authority and disabled live broker."""
    pv = ProspectiveValidator()
    gov = pv.verify_governance_locks()
    assert gov["observation_only"] is True
    assert gov["broker_disabled"] is True
    assert gov["status"] == "GOVERNANCE_LOCKED_OBSERVATION_ONLY"


def test_frozen_candidate_model_hashes():
    """Verify all 5 frozen candidate model artifacts exactly match registered SHA-256 hashes."""
    pv = ProspectiveValidator()
    hashes = pv.verify_candidate_hashes()
    assert hashes["all_candidates_verified"] is True
    assert hashes["status"] == "ALL_HASHES_VERIFIED"
    for cand_name, meta in hashes["candidates"].items():
        assert meta["verified"] is True
        assert meta["status"] == "VERIFIED_CRYPTO_MATCH"


def test_ledger_immutability_and_row_counts():
    """Verify prediction (320) and outcome (300) ledgers remain intact and unchanged."""
    df_p = pd.read_parquet(PRED_PARQUET)
    assert len(df_p) == 320
    df_o = pd.read_parquet(OUTCOME_PARQUET)
    assert len(df_o) == 300

    # Prediction unique IDs
    assert df_p["prediction_id"].nunique() == 320
    # Outcome unique IDs
    assert df_o["outcome_id"].nunique() == 300


# =====================================================================
# 2. BLOCK CALENDAR & INDEPENDENCE TESTS
# =====================================================================

def test_non_overlapping_block_construction():
    """Verify 40 non-overlapping blocks, 5 sessions each, with zero session intersection."""
    cal_path = DOCS_DIR / "PHASE5_2_21_NON_OVERLAPPING_BLOCK_CALENDAR.csv"
    assert cal_path.exists()
    df_cal = pd.read_csv(cal_path)

    # Exactly 40 blocks
    assert len(df_cal) == 40
    assert (df_cal["trading_sessions_count"] == 5).all()

    # Verify zero intersection of sessions between blocks
    all_sessions_seen = set()
    for _, row in df_cal.iterrows():
        sessions = row["trading_sessions_list"].split(";")
        assert len(sessions) == 5
        for s in sessions:
            assert s not in all_sessions_seen, f"Overlapping session detected: {s} in {row['block_id']}"
            all_sessions_seen.add(s)

    # Total 200 distinct trading sessions
    assert len(all_sessions_seen) == 200


def test_nse_holiday_and_weekend_handling():
    """Verify market holidays and weekends are strictly excluded from trading calendar."""
    cal_path = DOCS_DIR / "PHASE5_2_21_NON_OVERLAPPING_BLOCK_CALENDAR.csv"
    df_cal = pd.read_csv(cal_path)

    for _, row in df_cal.iterrows():
        sessions = row["trading_sessions_list"].split(";")
        for s_str in sessions:
            s_date = pd.to_datetime(s_str).date()
            # Must not be weekend (Saturday=5, Sunday=6)
            assert s_date.weekday() < 5, f"Weekend date found in sessions: {s_date}"
            # Must not be an NSE holiday
            assert s_date not in NSE_HOLIDAYS_2026_2027, f"NSE holiday found in sessions: {s_date}"


def test_independent_block_eligibility_vs_overlapping_cohorts():
    """Verify only Block 1 and Block 2 are counted as independent blocks, not overlapping cohorts."""
    cal_path = DOCS_DIR / "PHASE5_2_21_NON_OVERLAPPING_BLOCK_CALENDAR.csv"
    df_cal = pd.read_csv(cal_path).set_index("block_id")

    # Block 1 and Block 2 completed
    assert df_cal.loc["BLOCK_01", "outcome_maturity_status"] == "MATURED_AND_SETTLED"
    assert df_cal.loc["BLOCK_01", "independent_evidence_eligibility"] == "ELIGIBLE_INDEPENDENT_BLOCK"
    assert df_cal.loc["BLOCK_02", "outcome_maturity_status"] == "MATURED_AND_SETTLED"
    assert df_cal.loc["BLOCK_02", "independent_evidence_eligibility"] == "ELIGIBLE_INDEPENDENT_BLOCK"

    # Blocks 3-40 pending
    for i in range(3, 41):
        b_id = f"BLOCK_{i:02d}"
        assert df_cal.loc[b_id, "outcome_maturity_status"] == "AWAITING_FUTURE_SESSIONS"
        assert df_cal.loc[b_id, "independent_evidence_eligibility"] == "PENDING_FUTURE_DATA_ACCUMULATION"

    # Prediction ledger tags overlapping cohorts
    pred_path = DOCS_DIR / "PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv"
    df_pred = pd.read_csv(pred_path)
    overlapping_preds = df_pred[df_pred["independent_block_eligibility"] == "OVERLAPPING_OBSERVATION"]
    assert len(overlapping_preds) == 200  # 4 cohorts * 50 = 200


# =====================================================================
# 3. OUTCOME MATURITY & ANTI-LOOKAHEAD TESTS
# =====================================================================

def test_anti_lookahead_temporal_ordering():
    """Verify chronological sequence: candle completion <= feature calc <= inference <= publication."""
    pred_path = DOCS_DIR / "PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv"
    df_pred = pd.read_csv(pred_path)

    for _, row in df_pred.iterrows():
        c_ts = pd.to_datetime(row["candle_completion_timestamp"])
        f_ts = pd.to_datetime(row["feature_calculation_timestamp"])
        i_ts = pd.to_datetime(row["inference_timestamp"])
        p_ts = pd.to_datetime(row["signal_publication_timestamp"])

        assert c_ts <= f_ts <= i_ts <= p_ts


def test_outcome_maturity_no_synthetic_imputation():
    """Verify realized forward returns contain zero synthetic 0.00% imputation."""
    out_path = DOCS_DIR / "PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv"
    df_out = pd.read_csv(out_path)

    assert len(df_out) == 300
    assert (df_out["outcome_availability_status"] == "AUTHENTIC_MARKET_DATA_AVAILABLE").all()
    assert (df_out["synthetic_interpolation_used"] == False).all()
    assert (df_out["quarantine_status"] == "CLEAN_PROSPECTIVE_OUTCOME").all()
    assert df_out["realized_forward_return_5d"].isna().sum() == 0


# =====================================================================
# 4. EXECUTION EVIDENCE & PERFORMANCE TESTS
# =====================================================================

def test_execution_evidence_all_price_reference_only():
    """Verify all 600 execution records are classified as PRICE_REFERENCE_ONLY."""
    exec_path = DOCS_DIR / "PHASE5_2_21_EXECUTION_EVIDENCE_LEDGER.csv"
    assert exec_path.exists()
    df_exec = pd.read_csv(exec_path)

    assert len(df_exec) == 600  # 300 buys + 300 sells
    assert (df_exec["execution_evidence_classification"] == "PRICE_REFERENCE_ONLY").all()
    assert (df_exec["fill_verification_status"] == "SIMULATED_REFERENCE_FILL").all()
    assert (df_exec["broker_fill_receipt_available"] == False).all()


def test_block_level_performance_metrics():
    """Verify performance metrics across Block 1, Block 2, and combined independent blocks."""
    perf_path = DOCS_DIR / "PHASE5_2_21_BLOCK_LEVEL_PERFORMANCE.csv"
    assert perf_path.exists()
    df_perf = pd.read_csv(perf_path)

    # Check Candidate 1 in Block 1
    c1_b1 = df_perf[(df_perf["block_id"] == "BLOCK_01") & (df_perf["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    assert pytest.approx(c1_b1["spearman_rank_ic"], abs=1e-2) == 0.0182
    assert pytest.approx(c1_b1["cost_adjusted_net_twr_pct"], abs=1e-2) == 1.22

    # Check Candidate 1 in Block 2
    c1_b2 = df_perf[(df_perf["block_id"] == "BLOCK_02") & (df_perf["candidate_id"] == "Candidate_1_Ridge_5d")].iloc[0]
    assert pytest.approx(c1_b2["spearman_rank_ic"], abs=1e-2) == 0.3212
    assert pytest.approx(c1_b2["cost_adjusted_net_twr_pct"], abs=1e-2) == 4.34

    # Candidate 3 and Candidate 4 are permanently rejected
    assert (df_perf[df_perf["candidate_id"] == "Candidate_3_HistGBM_5d"]["governance_status"] == "PERMANENTLY_REJECTED").all()
    assert (df_perf[df_perf["candidate_id"] == "Candidate_4_Family_E_Rel_Strength"]["governance_status"] == "PERMANENTLY_REJECTED").all()


# =====================================================================
# 5. EVIDENCE GATE & DECISION TOKEN TESTS
# =====================================================================

def test_evidence_gate_status_locked():
    """Verify evidence gate requires 40 blocks, currently has 2, promotion locked."""
    pv = ProspectiveValidator()
    gate = pv.get_gate_progress()

    assert gate["target_blocks"] == 40
    assert gate["completed_blocks"] == 2
    assert gate["remaining_blocks"] == 38
    assert pytest.approx(gate["progress_pct"], abs=1e-2) == 5.0
    assert gate["promotion_eligible"] is False
    assert gate["gate_status"] == "GATE_NOT_MET_INSUFFICIENT_EVIDENCE"


REQUIRED_DELIVERABLES = [
    "docs/PHASE5_2_21_PROSPECTIVE_VALIDATION_PROTOCOL.md",
    "docs/PHASE5_2_21_NON_OVERLAPPING_BLOCK_CALENDAR.csv",
    "docs/PHASE5_2_21_FROZEN_CANDIDATE_REGISTRY.csv",
    "docs/PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv",
    "docs/PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv",
    "docs/PHASE5_2_21_EXECUTION_EVIDENCE_LEDGER.csv",
    "docs/PHASE5_2_21_BLOCK_LEVEL_PERFORMANCE.csv",
    "docs/PHASE5_2_21_BENCHMARK_COMPARISON.csv",
    "docs/PHASE5_2_21_EVIDENCE_GATE_STATUS.md",
    "docs/PHASE5_2_21_DAILY_VALIDATION_STATUS.md",
    "docs/PHASE5_2_21_FINAL_DECISION.md",
]


def test_all_deliverables_exist_and_non_empty():
    """Verify all core Phase 5.2.21 deliverable files exist and are non-empty."""
    for rel_path in REQUIRED_DELIVERABLES:
        fpath = REPO_ROOT / rel_path
        assert fpath.exists(), f"Missing deliverable: {rel_path}"
        assert fpath.stat().st_size > 0, f"Empty deliverable: {rel_path}"


def test_authorized_decision_token():
    """Verify authoritative decision token in PHASE5_2_21_FINAL_DECISION.md."""
    decision_file = DOCS_DIR / "PHASE5_2_21_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    assert "PROSPECTIVE_VALIDATION_OPERATIONAL_CONTINUE_OBSERVATION" in content
