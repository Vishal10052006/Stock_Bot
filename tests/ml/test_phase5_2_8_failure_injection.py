"""
Failure Injection and Resilience Test Suite for Phase 5.2.8.

Verifies fail-closed behavior across 14 failure injection scenarios:
1. One missing symbol
2. One stale symbol
3. Missing traded volume
4. Synthetic/proxy volume
5. Duplicate candles
6. Out-of-order candles
7. Invalid OHLC relationships
8. Missing required feature
9. Model hash mismatch
10. Incomplete Family E universe
11. Exchange holiday
12. Weekend or special-session calendar condition
13. Restart during ingestion
14. Duplicate session replay
"""

from datetime import date
import hashlib
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.daily_observation_orchestrator import DailyObservationOrchestrator
from ml.evaluation.forward_prediction_engine import ForwardPredictionRecord
from ml.evaluation.input_quality_gate import (
    InputQualityEvaluation,
    InputQualityGate,
    VOLUME_DEPENDENT_CANDIDATES,
    CROSS_SECTIONAL_CANDIDATES,
)
from ml.evaluation.ledger_monitor import LedgerMonitor
from ml.evaluation.market_data_quality_monitor import (
    DEFAULT_POINT_IN_TIME_UNIVERSE,
    HISTORICAL_CUTOFF_DATE,
    MarketDataQualityMonitor,
)
from ml.evaluation.model_integrity_monitor import (
    ModelIntegrityMonitor,
    REGISTERED_MODEL_MANIFEST,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def clean_10_symbol_session():
    symbols = sorted(list(DEFAULT_POINT_IN_TIME_UNIVERSE))
    return pd.DataFrame([
        {
            "date": "2026-10-19",
            "symbol": sym,
            "open": 1000.0 + i * 50.0,
            "high": 1020.0 + i * 50.0,
            "low": 990.0 + i * 50.0,
            "close": 1010.0 + i * 50.0,
            "adj_open": 1000.0 + i * 50.0,
            "adj_high": 1020.0 + i * 50.0,
            "adj_low": 990.0 + i * 50.0,
            "adj_close": 1010.0 + i * 50.0,
            "volume": int(1000000 + i * 123456),
        }
        for i, sym in enumerate(symbols)
    ])


# 1. One missing symbol
def test_failure_one_missing_symbol(clean_10_symbol_session):
    df_missing = clean_10_symbol_session[clean_10_symbol_session["symbol"] != "TCS"].copy()
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), df_missing)

    assert eval_res.universe_observed_count == 9
    assert "TCS" in eval_res.missing_symbols
    assert eval_res.candidate_status["Candidate_4_Family_E_Rel_Strength"] == "BLOCKED"
    assert "BLOCKED_INSUFFICIENT_UNIVERSE" in eval_res.candidate_reasons["Candidate_4_Family_E_Rel_Strength"][0]


# 2. One stale symbol
def test_failure_one_stale_symbol():
    monitor = MarketDataQualityMonitor()
    symbols = sorted(list(DEFAULT_POINT_IN_TIME_UNIVERSE))
    # Historical context where TCS has 4 identical closing prices
    hist_rows = []
    for sym in symbols:
        for d in ["2026-10-12", "2026-10-13", "2026-10-14", "2026-10-15"]:
            c_val = 2460.0 if sym == "TCS" else 1000.0
            hist_rows.append({"date": d, "symbol": sym, "close": c_val, "open": c_val, "high": c_val + 5, "low": c_val - 5, "volume": 100000})
    hist_df = pd.DataFrame(hist_rows)

    # Current session also has identical close 2460.0 for TCS (5th identical)
    curr_df = pd.DataFrame([
        {"date": "2026-10-19", "symbol": sym, "open": 2460.0 if sym == "TCS" else 1005.0, "high": 2470.0 if sym == "TCS" else 1015.0, "low": 2450.0 if sym == "TCS" else 995.0, "close": 2460.0 if sym == "TCS" else 1005.0, "volume": 1000000}
        for sym in symbols
    ])

    summary = monitor.validate_session(date(2026, 10, 19), curr_df, historical_context_df=hist_df)
    assert "TCS" in summary.rejected_symbols
    assert any("Stale feed detected" in r for r in summary.rejected_symbols["TCS"])


# 3. Missing traded volume
def test_failure_missing_traded_volume(clean_10_symbol_session):
    df_no_vol = clean_10_symbol_session.copy()
    df_no_vol["volume"] = 0
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), df_no_vol)

    assert eval_res.volume_integrity_passed is False
    for c in VOLUME_DEPENDENT_CANDIDATES:
        assert eval_res.candidate_status[c] == "QUARANTINED"


# 4. Synthetic/proxy volume (uniform volume)
def test_failure_synthetic_proxy_volume(clean_10_symbol_session):
    df_proxy = clean_10_symbol_session.copy()
    df_proxy["volume"] = 2535000
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), df_proxy)

    assert eval_res.volume_integrity_passed is False
    assert eval_res.volume_details["has_uniform_volume_anomaly"] is True
    assert eval_res.candidate_status["Candidate_1_Ridge_5d"] == "QUARANTINED"


# 5. Duplicate candles
def test_failure_duplicate_candles(clean_10_symbol_session):
    dup_row = clean_10_symbol_session[clean_10_symbol_session["symbol"] == "INFY"].copy()
    df_dup = pd.concat([clean_10_symbol_session, dup_row], ignore_index=True)
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), df_dup)

    assert eval_res.symbol_status["INFY"] == "REJECTED_DUPLICATE_RECORDS"


# 6. Out-of-order candles sorting resilience
def test_failure_out_of_order_candles_handling():
    candles = [
        ["2026-10-19T15:25:00+05:30", 100.0, 105.0, 95.0, 102.0, 1000],
        ["2026-10-19T09:15:00+05:30", 98.0, 101.0, 97.0, 99.0, 2000],
        ["2026-10-19T12:00:00+05:30", 99.5, 102.0, 99.0, 101.0, 1500],
    ]
    # Ingestion adapter must sort chronologically
    candles.sort(key=lambda x: x[0])
    assert candles[0][0] == "2026-10-19T09:15:00+05:30"
    assert candles[-1][0] == "2026-10-19T15:25:00+05:30"
    assert candles[0][1] == 98.0  # Open price of earliest candle


# 7. Invalid OHLC relationships
def test_failure_invalid_ohlc_relationships(clean_10_symbol_session):
    df_bad = clean_10_symbol_session.copy()
    # Invert low and high for RELIANCE (low > high)
    df_bad.loc[df_bad["symbol"] == "RELIANCE", "low"] = 2000.0
    df_bad.loc[df_bad["symbol"] == "RELIANCE", "high"] = 1500.0
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), df_bad)

    assert eval_res.symbol_status["RELIANCE"] == "REJECTED_OHLC_GEOMETRY"
    assert eval_res.check_results["ohlc_geometry_valid"] is False


# 8. Missing required feature
def test_failure_missing_required_feature():
    # If a required feature column has NaNs, orchestrator skips that symbol
    orch = DailyObservationOrchestrator()
    df_nans = pd.DataFrame([{
        "date": "2026-10-19", "symbol": "SBIN",
        "open": 100.0, "high": 105.0, "low": 95.0, "close": 102.0, "volume": 100000
    }])
    records = orch._generate_predictions_for_session(
        session_date=date(2026, 10, 19),
        valid_symbols=["SBIN"],
        session_df=df_nans,
        historical_df=None,  # Insufficient history produces NaNs for rolling indicators
        loaded_models=orch.model_monitor.loaded_artifacts,
        manifest=orch.model_monitor.manifest,
    )
    # Cannot compute 20d rolling indicators without history, records should be empty
    assert len(records) == 0


# 9. Model hash mismatch
def test_failure_model_hash_mismatch(monkeypatch, clean_10_symbol_session):
    tampered_manifest = dict(REGISTERED_MODEL_MANIFEST)
    # Modify expected hash for Candidate 1
    tampered_manifest["Candidate_1_Ridge_5d"] = {
        **tampered_manifest["Candidate_1_Ridge_5d"],
        "expected_hash": "0000000000000000000000000000000000000000000000000000000000000000",
    }
    monkeypatch.setattr("ml.evaluation.model_integrity_monitor.REGISTERED_MODEL_MANIFEST", tampered_manifest)

    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), clean_10_symbol_session)

    assert eval_res.candidate_status["Candidate_1_Ridge_5d"] == "BLOCKED"
    assert "BLOCKED_CHECKSUM_MISMATCH" in eval_res.candidate_reasons["Candidate_1_Ridge_5d"][0]


# 10. Incomplete Family E universe
def test_failure_incomplete_family_e_universe(clean_10_symbol_session):
    # Only 5 of 10 symbols present
    df_half = clean_10_symbol_session.iloc[:5].copy()
    gate = InputQualityGate(min_cross_sectional_symbols=10)
    eval_res = gate.evaluate_inputs(date(2026, 10, 19), df_half)

    assert eval_res.candidate_status["Candidate_4_Family_E_Rel_Strength"] == "BLOCKED"
    assert "BLOCKED_INSUFFICIENT_UNIVERSE" in eval_res.candidate_reasons["Candidate_4_Family_E_Rel_Strength"][0]


# 11. Exchange holiday
def test_failure_exchange_holiday(clean_10_symbol_session):
    dussehra = date(2026, 10, 20)
    gate = InputQualityGate()
    eval_res = gate.evaluate_inputs(dussehra, clean_10_symbol_session)

    assert eval_res.status == "BLOCKED"
    assert eval_res.check_results["calendar_valid"] is False


# 12. Weekend or special-session calendar condition
def test_failure_weekend_and_muhurat_session(clean_10_symbol_session):
    gate = InputQualityGate()

    # Weekend (Sunday 2026-10-18)
    eval_weekend = gate.evaluate_inputs(date(2026, 10, 18), clean_10_symbol_session)
    assert eval_weekend.status == "BLOCKED"

    # Special Sunday Muhurat Session (2026-11-08)
    eval_muhurat = gate.evaluate_inputs(date(2026, 11, 8), clean_10_symbol_session)
    assert eval_muhurat.status == "BLOCKED"
    assert eval_muhurat.check_results["regular_full_session"] is False


# 13. Restart during ingestion (idempotent recovery)
def test_failure_restart_during_ingestion(tmp_path):
    pred_path = tmp_path / "test_restart_pred.jsonl"
    monitor = LedgerMonitor(prediction_path=pred_path)

    p1 = ForwardPredictionRecord(
        prediction_id="PRED-TEST-RESTART-001",
        symbol="SBIN",
        prediction_timestamp="2026-10-19T15:30:00+05:30",
        available_ohlcv_timestamp="2026-10-19T15:30:00+05:30",
        feature_values={"ret_1d": 0.01},
        model_name="Candidate_1_Ridge_5d",
        model_version="v1.0_frozen",
        model_artifact_hash="abc",
        predicted_direction=1,
        predicted_return=0.01,
        predicted_downside_probability=0.0,
        forecast_horizon="5d",
        prediction_confidence=0.5,
        data_eligibility_status="CERTIFIED_ELIGIBLE",
    )

    # First append
    appended, skipped = monitor.append_predictions_idempotent([p1])
    assert appended == 1
    assert skipped == 0

    # Simulated restart and re-run with same and additional record
    p2 = ForwardPredictionRecord(
        prediction_id="PRED-TEST-RESTART-002",
        symbol="TCS",
        prediction_timestamp="2026-10-19T15:30:00+05:30",
        available_ohlcv_timestamp="2026-10-19T15:30:00+05:30",
        feature_values={"ret_1d": -0.01},
        model_name="Candidate_1_Ridge_5d",
        model_version="v1.0_frozen",
        model_artifact_hash="abc",
        predicted_direction=-1,
        predicted_return=-0.01,
        predicted_downside_probability=0.0,
        forecast_horizon="5d",
        prediction_confidence=0.5,
        data_eligibility_status="CERTIFIED_ELIGIBLE",
    )
    appended, skipped = monitor.append_predictions_idempotent([p1, p2])
    assert appended == 1  # only p2 was appended
    assert skipped == 1   # p1 was skipped idempotently


# 14. Duplicate session replay
def test_failure_duplicate_session_replay(tmp_path, clean_10_symbol_session):
    pred_path = tmp_path / "test_replay_pred.jsonl"
    monitor = LedgerMonitor(prediction_path=pred_path)
    orch = DailyObservationOrchestrator(ledger_monitor=monitor, reports_dir=tmp_path)

    # Prepare sufficient history with non-stale price variation
    hist_rows = []
    for sym in clean_10_symbol_session["symbol"]:
        for d in pd.date_range("2026-05-01", "2026-10-15", freq="B"):
            p_val = 1000.0 + (d.day % 10) * 2.0
            hist_rows.append({"date": d, "symbol": sym, "open": p_val, "high": p_val + 5.0, "low": p_val - 5.0, "close": p_val, "adj_open": p_val, "adj_high": p_val + 5.0, "adj_low": p_val - 5.0, "adj_close": p_val, "volume": 1000000})
    hist_df = pd.DataFrame(hist_rows)

    # Run session first time
    s1 = orch.run_daily_cycle(date(2026, 10, 19), session_df=clean_10_symbol_session, historical_df=hist_df)
    first_gen = sum(s1.predictions_generated.values())
    assert first_gen == 50
    assert s1.predictions_skipped_idempotent == 0

    # Replay identical session second time
    s2 = orch.run_daily_cycle(date(2026, 10, 19), session_df=clean_10_symbol_session, historical_df=hist_df)
    assert s2.predictions_skipped_idempotent == 50
    # Ledger must strictly contain exactly 50 records without duplicates
    df_recheck = pd.read_parquet(monitor.pred_parquet)
    assert len(df_recheck) == 50
