"""
Unit and Integration Tests for Phase 5.2.7 Prospective Pipeline Correction.

Verifies:
1. NSE Calendar updates (Dussehra 10-20, Muhurat 11-08, Diwali-Balipratipada 11-10)
   and exclusion of Sunday Muhurat from multi-day horizon holding protocol.
2. Volume authenticity verification and rejection of tick-count proxy multipliers.
3. Cross-sectional model protection and BLOCKED_INSUFFICIENT_UNIVERSE gating for Candidate 4.
4. InputQualityGate multi-candidate evaluation (ELIGIBLE, QUARANTINED, BLOCKED).
5. First prospective session quarantine manifest integrity against prediction ledger.
6. DailyObservationOrchestrator integration with InputQualityGate.
"""

from datetime import date, timedelta
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from market.data.historical.nse_calendar import (
    NSE_2026_HOLIDAY_NAMES,
    NSE_2026_SPECIAL_SESSIONS,
    NSETradingCalendar,
)
from ml.evaluation.daily_observation_orchestrator import DailyObservationOrchestrator
from ml.evaluation.input_quality_gate import (
    InputQualityEvaluation,
    InputQualityGate,
    VOLUME_DEPENDENT_CANDIDATES,
    CROSS_SECTIONAL_CANDIDATES,
)
from ml.evaluation.market_data_quality_monitor import (
    DEFAULT_POINT_IN_TIME_UNIVERSE,
    HISTORICAL_CUTOFF_DATE,
)
from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST

REPO_ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. NSE Calendar Correction Tests
# ---------------------------------------------------------------------------

def test_nse_calendar_holiday_metadata():
    cal = NSETradingCalendar()

    # Dussehra
    dussehra = date(2026, 10, 20)
    assert not cal.is_trading_day(dussehra)
    assert cal.get_holiday_name(dussehra) == "Dussehra"
    assert cal.is_regular_full_session(dussehra) is False

    # Diwali-Balipratipada
    balipratipada = date(2026, 11, 10)
    assert not cal.is_trading_day(balipratipada)
    assert cal.get_holiday_name(balipratipada) == "Diwali-Balipratipada"
    assert cal.is_regular_full_session(balipratipada) is False

    # Diwali Laxmi Pujan (Sunday Muhurat)
    muhurat = date(2026, 11, 8)
    assert cal.is_special_muhurat_session(muhurat) is True
    assert cal.is_regular_full_session(muhurat) is False
    assert NSE_2026_SPECIAL_SESSIONS[muhurat] == "Diwali Laxmi Pujan (Muhurat Trading)"


def test_nse_calendar_muhurat_exclusion_from_holding_horizon():
    cal = NSETradingCalendar()

    # Start before Muhurat: Friday 2026-11-06
    start_date = date(2026, 11, 6)
    # Day 1: Mon 2026-11-09 (Sun 2026-11-08 Muhurat skipped for 5d regular protocol)
    # (Tue 2026-11-10 is Diwali-Balipratipada holiday)
    # Day 2: Wed 2026-11-11
    # Day 3: Thu 2026-11-12
    # Day 4: Fri 2026-11-13
    # (Sat/Sun 14/15)
    # Day 5: Mon 2026-11-16
    h_date_without_muhurat = cal.get_horizon_session(start_date, horizon_days=5, include_muhurat=False)
    assert h_date_without_muhurat == date(2026, 11, 16)

    # Count without muhurat must be 5
    count_without = cal.count_completed_trading_sessions(start_date, date(2026, 11, 16), include_muhurat=False)
    assert count_without == 5


def test_nse_calendar_five_day_horizon_from_first_session():
    cal = NSETradingCalendar()
    start_date = date(2026, 10, 16)  # Friday (Session 0)
    # Day 1: 2026-10-19 (Mon)
    # (2026-10-20 Tue Dussehra)
    # Day 2: 2026-10-21 (Wed)
    # Day 3: 2026-10-22 (Thu)
    # Day 4: 2026-10-23 (Fri)
    # Day 5: 2026-10-26 (Mon)
    h_date = cal.get_horizon_session(start_date, horizon_days=5)
    assert h_date == date(2026, 10, 26)
    count = cal.count_completed_trading_sessions(start_date, date(2026, 10, 26))
    assert count == 5


# ---------------------------------------------------------------------------
# 2. Volume Integrity and Proxy Rejection Tests
# ---------------------------------------------------------------------------

def test_gate_rejects_uniform_volume_proxy():
    gate = InputQualityGate()
    # 4 stocks with identical volume (exact reproduction of 2026-10-16 proxy)
    df = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "HDFCBANK", "open": 730.0, "high": 735.0, "low": 725.0, "close": 731.7, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "ITC", "open": 420.0, "high": 425.0, "low": 418.0, "close": 422.0, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "RELIANCE", "open": 1390.0, "high": 1400.0, "low": 1385.0, "close": 1395.0, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "TCS", "open": 3050.0, "high": 3080.0, "low": 3040.0, "close": 3060.0, "volume": 2535000},
    ])
    eval_res = gate.evaluate_inputs(date(2026, 10, 16), df)

    assert eval_res.volume_integrity_passed is False
    assert eval_res.volume_details["has_uniform_volume_anomaly"] is True
    assert eval_res.volume_details["has_proxy_multiplier_anomaly"] is True
    # Volume-dependent candidates quarantined
    for c in VOLUME_DEPENDENT_CANDIDATES:
        assert eval_res.candidate_status[c] == "QUARANTINED"


def test_gate_accepts_authentic_variable_volumes():
    gate = InputQualityGate()
    symbols = list(DEFAULT_POINT_IN_TIME_UNIVERSE)
    df = pd.DataFrame([
        {
            "date": "2026-10-16",
            "symbol": sym,
            "open": 500.0,
            "high": 510.0,
            "low": 490.0,
            "close": 505.0,
            "volume": int(1000000 + i * 234567),
        }
        for i, sym in enumerate(symbols)
    ])
    eval_res = gate.evaluate_inputs(date(2026, 10, 16), df)

    assert eval_res.volume_integrity_passed is True
    assert eval_res.volume_details["has_uniform_volume_anomaly"] is False
    assert eval_res.status == "ELIGIBLE"
    assert eval_res.overall_eligible is True


# ---------------------------------------------------------------------------
# 3. Cross-Sectional Panel Completeness Tests (Candidate 4)
# ---------------------------------------------------------------------------

def test_candidate4_blocked_on_incomplete_universe():
    gate = InputQualityGate(min_cross_sectional_symbols=10)
    # Only 4 of 10 symbols present
    df = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "HDFCBANK", "open": 730.0, "high": 735.0, "low": 725.0, "close": 731.7, "volume": 28926422},
        {"date": "2026-10-16", "symbol": "ITC", "open": 420.0, "high": 425.0, "low": 418.0, "close": 422.0, "volume": 12987873},
        {"date": "2026-10-16", "symbol": "RELIANCE", "open": 1390.0, "high": 1400.0, "low": 1385.0, "close": 1395.0, "volume": 17221171},
        {"date": "2026-10-16", "symbol": "TCS", "open": 3050.0, "high": 3080.0, "low": 3040.0, "close": 3060.0, "volume": 12163965},
    ])
    eval_res = gate.evaluate_inputs(date(2026, 10, 16), df)

    # Candidate 4 must be BLOCKED
    assert eval_res.candidate_status["Candidate_4_Family_E_Rel_Strength"] == "BLOCKED"
    assert "BLOCKED_INSUFFICIENT_UNIVERSE" in eval_res.candidate_reasons["Candidate_4_Family_E_Rel_Strength"][0]
    assert eval_res.universe_observed_count == 4
    assert eval_res.universe_required_count == 10
    assert len(eval_res.missing_symbols) == 6


def test_candidate4_eligible_when_full_universe_observed():
    gate = InputQualityGate(min_cross_sectional_symbols=10)
    symbols = list(DEFAULT_POINT_IN_TIME_UNIVERSE)
    df = pd.DataFrame([
        {
            "date": "2026-10-16",
            "symbol": sym,
            "open": 100.0,
            "high": 110.0,
            "low": 90.0,
            "close": 105.0,
            "volume": 1000000 + i * 50000,
        }
        for i, sym in enumerate(symbols)
    ])
    eval_res = gate.evaluate_inputs(date(2026, 10, 16), df)

    assert eval_res.candidate_status["Candidate_4_Family_E_Rel_Strength"] == "ELIGIBLE"
    assert eval_res.universe_observed_count == 10
    assert len(eval_res.missing_symbols) == 0


# ---------------------------------------------------------------------------
# 4. InputQualityGate Status Hierarchy Tests
# ---------------------------------------------------------------------------

def test_gate_rejects_exchange_holiday():
    gate = InputQualityGate()
    holiday = date(2026, 10, 20)  # Dussehra
    df = pd.DataFrame([{"date": "2026-10-20", "symbol": "TCS", "open": 100, "high": 110, "low": 90, "close": 105, "volume": 1000}])
    eval_res = gate.evaluate_inputs(holiday, df)

    assert eval_res.status == "BLOCKED"
    assert eval_res.overall_eligible is False
    assert eval_res.check_results["calendar_valid"] is False


def test_gate_rejects_pre_cutoff_date():
    gate = InputQualityGate()
    pre_cutoff = date(2026, 10, 15)  # Historical cutoff boundary
    df = pd.DataFrame([{"date": "2026-10-15", "symbol": "TCS", "open": 100, "high": 110, "low": 90, "close": 105, "volume": 1000}])
    eval_res = gate.evaluate_inputs(pre_cutoff, df)

    assert eval_res.status == "BLOCKED"
    assert eval_res.overall_eligible is False
    assert eval_res.check_results["historical_boundary_valid"] is False


def test_gate_rejects_empty_data():
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 16), pd.DataFrame())

    assert eval_res.status == "BLOCKED"
    assert eval_res.overall_eligible is False
    assert eval_res.check_results["data_present"] is False


# ---------------------------------------------------------------------------
# 5. First Session Quarantine Register Audit
# ---------------------------------------------------------------------------

def test_first_session_quarantine_manifest_integrity():
    q_path = REPO_ROOT / "docs" / "PHASE5_2_7_FIRST_SESSION_QUARANTINE.json"
    assert q_path.exists(), "Quarantine manifest must exist in docs/"

    with open(q_path, "r") as f:
        manifest = json.load(f)

    meta = manifest["audit_metadata"]
    assert meta["session_date"] == "2026-10-16"
    assert meta["total_predictions_evaluated"] == 20
    assert meta["total_quarantined_count"] == 20
    assert meta["total_eligible_primary_count"] == 0
    assert meta["overall_evaluation_eligibility"] == "INELIGIBLE_FOR_PRIMARY_PERFORMANCE_EVALUATION"

    # Verify against actual prediction ledger
    ledger_path = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
    ledger_df = pd.read_parquet(ledger_path)
    oct16_df = ledger_df[ledger_df["prediction_timestamp"].str[:10] == "2026-10-16"]
    assert len(oct16_df) == 20

    # Ensure all 20 prediction IDs match exactly
    manifest_preds = {p["prediction_id"]: p for p in manifest["quarantined_predictions"]}
    for _, row in oct16_df.iterrows():
        p_id = row["prediction_id"]
        assert p_id in manifest_preds
        assert manifest_preds[p_id]["immutable_hash"] == row["immutable_hash"]

    # Verify Candidate 4 vs other candidates quarantine status
    for p in manifest["quarantined_predictions"]:
        if p["model_name"] == "Candidate_4_Family_E_Rel_Strength":
            assert p["audited_quarantine_status"] == "BLOCKED_INSUFFICIENT_UNIVERSE"
        else:
            assert p["audited_quarantine_status"] == "QUARANTINED_INPUT_QUALITY"


# ---------------------------------------------------------------------------
# 6. DailyObservationOrchestrator Integration
# ---------------------------------------------------------------------------

def test_orchestrator_integrates_input_quality_gate(tmp_path):
    orchestrator = DailyObservationOrchestrator(reports_dir=tmp_path)
    assert hasattr(orchestrator, "input_quality_gate")
    assert isinstance(orchestrator.input_quality_gate, InputQualityGate)

    # When running on bad data with identical proxy volume, orchestrator must report DEGRADED/QUARANTINED
    df_proxy = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "HDFCBANK", "open": 730.0, "high": 735.0, "low": 725.0, "close": 731.7, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "ITC", "open": 420.0, "high": 425.0, "low": 418.0, "close": 422.0, "volume": 2535000},
    ])
    summary = orchestrator.run_daily_cycle(
        session_date=date(2026, 10, 16),
        session_df=df_proxy,
        force_settlement_only=True,  # Test preflight and gate without modifying ledgers
    )

    assert summary.input_quality_status == "QUARANTINED"
    assert any("[InputQualityGate]" in w for w in summary.warnings)
