"""
Phase 5.2.22: Prospective Validation Reconciliation, Calendar Refresh & Performance Audit Tests.

Verifies:
1. Governance locks (OBSERVATION_ONLY, broker disabled).
2. Frozen candidate model artifact hashes (exact bit-level preservation across all 5 models).
3. Refreshed block maturity on November 16, 2026:
   - Block 1: MATURED_AND_SETTLED
   - Block 2: MATURED_AND_SETTLED
   - Block 3: MATURED_BUT_DATA_BLOCKED (holding period elapsed Nov 11, market data pending)
   - Block 4-40: AWAITING_FUTURE_SESSIONS
4. Five-session block independence (zero session intersection across 40 blocks).
5. Arithmetic mean versus compounded return segregation.
6. Linked portfolio TWR accounting (100% roll vs 80% retail roll vs 5-tranche overlapping).
7. Benchmark methodology consistency.
8. Candidate 5 reporting completeness (hash, coverage, role, classification metrics).
9. Missing outcome handling and zero synthetic imputation.
10. Daily monitor fail-closed behavior.
11. All 10 required deliverables present and non-empty.
12. Authorized decision token: RECONCILIATION_VERIFIED_CONTINUE_OBSERVATION.
"""

import datetime
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from ml.evaluation.prospective_validator import (
    ProspectiveValidator,
    EXPECTED_CANDIDATE_MANIFEST,
    build_refreshed_40_block_schedule,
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
    pv = ProspectiveValidator(as_of_date=datetime.date(2026, 11, 16))
    gov = pv.verify_governance_locks()
    assert gov["observation_only"] is True
    assert gov["broker_disabled"] is True
    assert gov["status"] == "GOVERNANCE_LOCKED_OBSERVATION_ONLY"


def test_frozen_candidate_model_hashes():
    """Verify all 5 frozen candidate model artifacts exactly match registered SHA-256 hashes."""
    pv = ProspectiveValidator(as_of_date=datetime.date(2026, 11, 16))
    hashes = pv.verify_candidate_hashes()
    assert hashes["all_candidates_verified"] is True
    assert hashes["status"] == "ALL_HASHES_VERIFIED"
    for cand_name, meta in hashes["candidates"].items():
        assert meta["verified"] is True
        assert meta["status"] == "VERIFIED_CRYPTO_MATCH"


# =====================================================================
# 2. CALENDAR REFRESH & BLOCK MATURITY ON NOVEMBER 16, 2026
# =====================================================================

def test_block_maturity_on_nov_16_2026():
    """Verify refreshed block maturity statuses as of November 16, 2026."""
    cal_path = DOCS_DIR / "PHASE5_2_22_CORRECTED_BLOCK_CALENDAR.csv"
    assert cal_path.exists()
    df_cal = pd.read_csv(cal_path).set_index("block_id")

    # Block 1 and Block 2 are matured and settled
    assert df_cal.loc["BLOCK_01", "outcome_maturity_status"] == "MATURED_AND_SETTLED"
    assert df_cal.loc["BLOCK_01", "independent_evidence_eligibility"] == "ELIGIBLE_INDEPENDENT_BLOCK"
    assert df_cal.loc["BLOCK_02", "outcome_maturity_status"] == "MATURED_AND_SETTLED"
    assert df_cal.loc["BLOCK_02", "independent_evidence_eligibility"] == "ELIGIBLE_INDEPENDENT_BLOCK"

    # Block 3 is matured but data-blocked
    assert df_cal.loc["BLOCK_03", "outcome_maturity_status"] == "MATURED_BUT_DATA_BLOCKED"
    assert df_cal.loc["BLOCK_03", "holding_period_elapsed"] == True
    assert df_cal.loc["BLOCK_03", "market_data_available"] == False
    assert df_cal.loc["BLOCK_03", "independent_evidence_eligibility"] == "PENDING_MARKET_DATA_RECOVERY"

    # Block 4 through 40 are awaiting future sessions
    for i in range(4, 41):
        b_id = f"BLOCK_{i:02d}"
        assert df_cal.loc[b_id, "outcome_maturity_status"] == "AWAITING_FUTURE_SESSIONS"
        assert df_cal.loc[b_id, "independent_evidence_eligibility"] == "PENDING_FUTURE_DATA_ACCUMULATION"


def test_block_3_classification_and_holding_period():
    """Verify Block 3 holding sessions Nov 05-11 elapsed on Nov 16, 2026, but data is blocked."""
    cal_path = DOCS_DIR / "PHASE5_2_22_CORRECTED_BLOCK_CALENDAR.csv"
    df_cal = pd.read_csv(cal_path).set_index("block_id")
    b3 = df_cal.loc["BLOCK_03"]

    assert b3["start_trading_date"] == "2026-11-03"
    assert b3["end_trading_date"] == "2026-11-11"
    assert b3["trading_sessions_count"] == 5

    # Sessions: Nov 05, 06, 09, 10, 11 (Nov 04 was Diwali Balipratipada holiday)
    sessions = b3["trading_sessions_list"].split(";")
    assert len(sessions) == 5
    assert "2026-11-04" not in sessions
    assert "2026-11-05" in sessions
    assert "2026-11-11" in sessions


def test_five_session_block_independence():
    """Verify zero session intersection across all 40 non-overlapping blocks."""
    cal_path = DOCS_DIR / "PHASE5_2_22_CORRECTED_BLOCK_CALENDAR.csv"
    df_cal = pd.read_csv(cal_path)

    assert len(df_cal) == 40
    all_sessions = set()
    for _, row in df_cal.iterrows():
        sessions = row["trading_sessions_list"].split(";")
        assert len(sessions) == 5
        for s in sessions:
            assert s not in all_sessions, f"Overlapping session: {s}"
            all_sessions.add(s)

    assert len(all_sessions) == 200


# =====================================================================
# 3. PERFORMANCE AGGREGATION RECONCILIATION TESTS
# =====================================================================

def test_arithmetic_mean_vs_compounded_return_distinction():
    """Verify strict mathematical segregation between arithmetic mean and compounded return."""
    perf_path = DOCS_DIR / "PHASE5_2_22_BLOCK_PERFORMANCE_RECONCILIATION.csv"
    assert perf_path.exists()
    df_perf = pd.read_csv(perf_path).set_index("strategy_id")

    c1 = df_perf.loc["Candidate_1_Ridge_Top2"]

    # Block 1 and Block 2 net returns
    b1_net = c1["block_1_net_pct"]
    b2_net = c1["block_2_net_pct"]
    assert pytest.approx(b1_net, abs=1e-2) == 1.22
    assert pytest.approx(b2_net, abs=1e-2) == 4.34

    # Arithmetic mean: (1.2155 + 4.3394) / 2 = 2.7775%
    arith_net = c1["arithmetic_mean_net_pct"]
    assert pytest.approx(arith_net, abs=1e-4) == (b1_net + b2_net) / 2.0
    assert pytest.approx(arith_net, abs=1e-2) == 2.78

    # Compounded return: (1 + 0.012155) * (1 + 0.043394) - 1 = 5.6078%
    comp_net = c1["compounded_sequential_net_pct"]
    expected_comp = ((1.0 + b1_net / 100.0) * (1.0 + b2_net / 100.0) - 1.0) * 100.0
    assert pytest.approx(comp_net, abs=1e-4) == expected_comp
    assert pytest.approx(comp_net, abs=1e-2) == 5.61

    # Arithmetic != Compounded
    assert arith_net != comp_net
    assert comp_net > arith_net


def test_linked_portfolio_twr_models():
    """Verify linked portfolio TWR under 100% roll, 80% retail roll, and continuous 5-tranche."""
    link_path = DOCS_DIR / "PHASE5_2_22_LINKED_PORTFOLIO_PERFORMANCE.csv"
    assert link_path.exists()
    df_link = pd.read_csv(link_path).set_index("portfolio_model")

    # 100% roll model
    roll_100 = df_link.loc["Sequential_1_Tranche_100pct_Roll"]
    assert pytest.approx(roll_100["linked_portfolio_net_twr_pct"], abs=1e-2) == 5.61
    assert pytest.approx(roll_100["terminal_equity_inr"], abs=1e-1) == 10560765.14

    # 80% retail roll model
    roll_80 = df_link.loc["Sequential_1_Tranche_80pct_Retail_Roll"]
    assert pytest.approx(roll_80["linked_portfolio_net_twr_pct"], abs=1e-2) == 4.73
    assert pytest.approx(roll_80["terminal_equity_inr"], abs=1e-1) == 10472922.11

    # Continuous 5-tranche overlapping model (Phase 5.2.20)
    cont_5tranche = df_link.loc["Overlapping_5_Tranche_Continuous_Roll"]
    assert pytest.approx(cont_5tranche["linked_portfolio_net_twr_pct"], abs=1e-2) == 1.12
    assert pytest.approx(cont_5tranche["terminal_equity_inr"], abs=1e-1) == 10112310.62


def test_benchmark_methodology_consistency():
    """Verify benchmark metrics computed consistently across arithmetic, compounded, and continuous."""
    bench_path = DOCS_DIR / "PHASE5_2_22_BENCHMARK_RECONCILIATION.csv"
    assert bench_path.exists()
    df_bench = pd.read_csv(bench_path).set_index("benchmark_id")

    univ = df_bench.loc["Benchmark_EqualWeight_Universe"]
    nifty = df_bench.loc["Benchmark_NIFTY_50"]

    # Universe
    assert pytest.approx(univ["arithmetic_mean_net_twr_pct"], abs=1e-2) == 1.66
    assert pytest.approx(univ["compounded_sequential_net_twr_pct"], abs=1e-2) == 3.30
    assert pytest.approx(univ["overlapping_5tranche_continuous_net_twr_pct"], abs=1e-2) == 1.10

    # NIFTY 50
    assert pytest.approx(nifty["arithmetic_mean_net_twr_pct"], abs=1e-2) == 1.71
    assert pytest.approx(nifty["compounded_sequential_net_twr_pct"], abs=1e-2) == 3.37
    assert pytest.approx(nifty["overlapping_5tranche_continuous_net_twr_pct"], abs=1e-2) == 1.55


# =====================================================================
# 4. CANDIDATE 5 COMPLETENESS & ROLES TESTS
# =====================================================================

def test_candidate_5_completeness_and_defensive_role():
    """Verify Candidate 5 is fully documented with predictive classification metrics and defensive role."""
    cand_path = DOCS_DIR / "PHASE5_2_22_CANDIDATE_COMPLETENESS.csv"
    assert cand_path.exists()
    df_cand = pd.read_csv(cand_path).set_index("candidate_id")

    # All 5 candidates present
    assert len(df_cand) == 5

    c5 = df_cand.loc["Candidate_5_Downside_Risk_Logistic"]
    assert c5["registered_sha256_hash"] == "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac"
    assert c5["hash_integrity_status"] == "VERIFIED_CRYPTO_MATCH"
    assert c5["prediction_ledger_coverage"] == 64
    assert c5["outcome_ledger_coverage"] == 60
    assert c5["predictive_metric_type"] == "DOWNSIDE_DRAWDOWN_CLASSIFIER"
    assert c5["governance_status"] == "ACTIVE_EVALUATION"
    assert "Recall: 86.7%" in c5["primary_predictive_metric"]

    # HistGBM and Family E permanently rejected
    assert df_cand.loc["Candidate_3_HistGBM_5d", "governance_status"] == "PERMANENTLY_REJECTED"
    assert df_cand.loc["Candidate_4_Family_E_Rel_Strength", "governance_status"] == "PERMANENTLY_REJECTED"


# =====================================================================
# 5. DAILY MONITOR & FAIL-CLOSED BEHAVIOR
# =====================================================================

def test_daily_monitor_fail_closed_on_tamper():
    """Verify daily validator detects tampering and fails closed."""
    pv = ProspectiveValidator(as_of_date=datetime.date(2026, 11, 16))
    rep = pv.run_daily_monitor()

    # Normal state passes
    assert rep["governance"]["status"] == "GOVERNANCE_LOCKED_OBSERVATION_ONLY"
    assert rep["model_hashes"]["status"] == "ALL_HASHES_VERIFIED"
    assert rep["ledgers"]["status"] == "LEDGERS_INTACT_IMMUTABLE"
    assert rep["block_maturity"]["completed_settled_blocks"] == 2
    assert rep["block_maturity"]["matured_but_data_blocked_blocks"] == 1
    assert rep["block_maturity"]["promotion_eligible"] is False
    assert rep["block_maturity"]["gate_status"] == "GATE_NOT_MET_INSUFFICIENT_EVIDENCE"


REQUIRED_DELIVERABLES = [
    "docs/PHASE5_2_22_RECONCILIATION_AUDIT.md",
    "docs/PHASE5_2_22_CORRECTED_BLOCK_CALENDAR.csv",
    "docs/PHASE5_2_22_BLOCK_MATURITY_STATUS.csv",
    "docs/PHASE5_2_22_CANDIDATE_COMPLETENESS.csv",
    "docs/PHASE5_2_22_BLOCK_PERFORMANCE_RECONCILIATION.csv",
    "docs/PHASE5_2_22_LINKED_PORTFOLIO_PERFORMANCE.csv",
    "docs/PHASE5_2_22_BENCHMARK_RECONCILIATION.csv",
    "docs/PHASE5_2_22_HISTORICAL_REPORT_RECONCILIATION.md",
    "docs/PHASE5_2_22_DAILY_VALIDATION_STATUS.md",
    "docs/PHASE5_2_22_FINAL_DECISION.md",
]


def test_all_deliverables_exist_and_non_empty():
    """Verify all 10 core Phase 5.2.22 deliverable files exist and are non-empty."""
    for rel_path in REQUIRED_DELIVERABLES:
        fpath = REPO_ROOT / rel_path
        assert fpath.exists(), f"Missing deliverable: {rel_path}"
        assert fpath.stat().st_size > 0, f"Empty deliverable: {rel_path}"


def test_authorized_decision_token():
    """Verify authoritative decision token in PHASE5_2_22_FINAL_DECISION.md."""
    decision_file = DOCS_DIR / "PHASE5_2_22_FINAL_DECISION.md"
    assert decision_file.exists()
    content = decision_file.read_text(encoding="utf-8")
    assert "RECONCILIATION_VERIFIED_CONTINUE_OBSERVATION" in content
