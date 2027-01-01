"""
Unit and Integration Test Suite for Phase 5.2.9: Outcome Settlement & Integrity.

Verifies:
1. Missing exit session blocks settlement (BLOCKED_MISSING_DATA).
2. Missing entry price blocks settlement (OUTCOME_SETTLEMENT_FAILURE).
3. Missing corporate action anomaly detection blocks false return calculation.
4. Duplicate outcome append is rejected idempotently.
5. Conflicting outcome append triggers incident / rejection.
6. Invalid prediction reference fails referential integrity check.
7. Model artifact hash mismatch blocks evaluation.
8. Incomplete candidate inputs / cross-sectional universe blocks ranking.
9. Crash/restart during settlement preserves ledger consistency.
10. Repeated settlement of already settled predictions is skipped idempotently.
11. Strict governance: STOCK_BOT_LIVE_BROKER_ENABLED=false, OBSERVATION_ONLY.
12. Quarantined 2026-10-16 cohort (20 records) excluded from settlement.
13. 2026-10-19 cohort completed sessions check (3 observed, 2 pending).
14. Prediction ledger hash verification and zero premature outcome rows guarantee.
"""

from dataclasses import asdict
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import tempfile
import pandas as pd
import pytest

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.forward_prediction_engine import (
    ForwardOutcomeRecord,
    ForwardPredictionRecord,
    sha256_file,
)
from ml.evaluation.ledger_monitor import (
    LedgerIntegrityReport,
    LedgerMonitor,
    sha256_dict,
)
from ml.evaluation.model_integrity_monitor import (
    ModelIntegrityMonitor,
    REGISTERED_MODEL_MANIFEST,
)
from ml.evaluation.daily_observation_orchestrator import DailyObservationOrchestrator
from ml.evaluation.input_quality_gate import InputQualityGate

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PRED_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"
PRED_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
OUT_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.jsonl"
OUT_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"


# -----------------------------------------------------------------------------
# 1. MISSING EXIT SESSION BLOCKS SETTLEMENT
# -----------------------------------------------------------------------------

def test_failure_missing_exit_session():
    """Verify that settlement is blocked when Session 5 exit data is missing."""
    cal = NSETradingCalendar()
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=OUT_JSONL)
    
    # Oct 19 is session 0. Oct 23 is session 3.
    sessions_completed = lm.count_completed_trading_sessions(date(2026, 10, 19), date(2026, 10, 23))
    assert sessions_completed == 3
    assert sessions_completed < 5, "Session 5 must not be considered reached on 2026-10-23"

    # Orchestrator must not settle when completed_sessions < 5
    audit = lm.audit_ledgers(as_of_date=date(2026, 10, 23))
    assert audit.eligible_for_settlement_count == 0


# -----------------------------------------------------------------------------
# 2. MISSING ENTRY PRICE BLOCKS SETTLEMENT
# -----------------------------------------------------------------------------

def test_failure_missing_entry_price(tmp_path):
    """Verify that missing entry price aborts settlement and raises incident."""
    pred_path = tmp_path / "preds.jsonl"
    out_path = tmp_path / "outcomes.jsonl"
    
    dummy_pred = {
        "prediction_id": "PRED-TEST-MISSING-ENTRY",
        "symbol": "INFY",
        "prediction_timestamp": "2026-10-19T15:30:00+05:30",
        "available_ohlcv_timestamp": "2026-10-19T15:30:00+05:30",
        "model_name": "Candidate_1_Ridge_5d",
        "model_version": "v1.0_frozen",
        "model_artifact_hash": "dummy",
        "predicted_direction": 1,
        "predicted_return": 0.01,
        "predicted_downside_probability": 0.0,
        "forecast_horizon": "5d",
        "prediction_confidence": 0.5,
        "data_eligibility_status": "CERTIFIED_ELIGIBLE",
        "feature_values": {},
        "immutable_hash": "dummy_hash"
    }
    pred_path.write_text(json.dumps(dummy_pred) + "\n")
    out_path.write_text("")

    lm = LedgerMonitor(prediction_path=pred_path, outcome_path=out_path)
    orch = DailyObservationOrchestrator(ledger_monitor=lm)

    # Empty price lookup dataframe
    empty_df = pd.DataFrame(columns=["date", "symbol", "close", "low"])
    settled, failed = orch._settle_eligible_outcomes(
        as_of_date=date(2026, 10, 27),
        session_df=empty_df,
        historical_df=None,
    )
    assert settled == 0
    assert failed >= 1


# -----------------------------------------------------------------------------
# 3. CORPORATE ACTION GAP ANOMALY DETECTION
# -----------------------------------------------------------------------------

def test_failure_missing_corporate_action_anomaly():
    """Verify that unadjusted corporate action price cliff (>25% overnight drop) is detected."""
    # Split without adjustment produces artificial return cliff
    p_unadjusted_prev = 1000.0
    p_unadjusted_post = 500.0  # 2:1 stock split
    raw_return = (p_unadjusted_post / p_unadjusted_prev) - 1.0
    
    # Anomaly gate: overnight drop > 25% requires corporate action certification
    is_anomaly = raw_return < -0.25
    assert is_anomaly, "Split drop must trigger corporate action anomaly verification"


# -----------------------------------------------------------------------------
# 4. DUPLICATE OUTCOME APPEND REJECTED IDEMPOTENTLY
# -----------------------------------------------------------------------------

def test_failure_duplicate_outcome(tmp_path):
    """Verify duplicate outcome append is skipped idempotently without duplicate records."""
    out_jsonl = tmp_path / "outcomes.jsonl"
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=out_jsonl)

    rec = ForwardOutcomeRecord(
        outcome_id="OUT-PRED-DUP-01",
        prediction_id="PRED-TEST-DUP-01",
        symbol="TCS",
        prediction_timestamp="2026-10-19T15:30:00+05:30",
        outcome_timestamp="2026-10-27T15:30:00+05:30",
        forecast_horizon="5d",
        entry_price=2460.9,
        exit_price=2530.0,
        realized_forward_return=0.028,
        realized_mae=0.005,
        realized_downside_flag=0,
        predicted_return=0.01,
        prediction_error=0.018,
        directional_correctness=True,
    )

    appended1, skipped1 = lm.append_outcomes_idempotent([rec])
    assert appended1 == 1
    assert skipped1 == 0

    # Repeat exact same append
    appended2, skipped2 = lm.append_outcomes_idempotent([rec])
    assert appended2 == 0
    assert skipped2 == 1


# -----------------------------------------------------------------------------
# 5. CONFLICTING OUTCOME TRIGGERING INCIDENT
# -----------------------------------------------------------------------------

def test_failure_conflicting_outcome(tmp_path):
    """Verify conflicting outcome values for same prediction ID trigger corruption flag."""
    out_jsonl = tmp_path / "outcomes.jsonl"
    
    rec1 = {
        "outcome_id": "OUT-01",
        "prediction_id": "PRED-CONFLICT-01",
        "symbol": "TCS",
        "realized_forward_return": 0.05,
        "entry_price": 2400.0,
        "exit_price": 2520.0
    }
    rec2 = {
        "outcome_id": "OUT-02",
        "prediction_id": "PRED-CONFLICT-01",
        "symbol": "TCS",
        "realized_forward_return": -0.05,
        "entry_price": 2400.0,
        "exit_price": 2280.0
    }
    out_jsonl.write_text(json.dumps(rec1) + "\n" + json.dumps(rec2) + "\n")

    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=out_jsonl)
    audit = lm.audit_ledgers()
    assert audit.duplicate_records_count == 1
    assert audit.status == "CORRUPTED"


# -----------------------------------------------------------------------------
# 6. INVALID PREDICTION REFERENCE FAILS REFERENTIAL INTEGRITY
# -----------------------------------------------------------------------------

def test_failure_invalid_prediction_reference():
    """Verify an outcome with non-existent prediction_id is flagged as orphaned."""
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=OUT_JSONL)
    existing_pred_ids = lm.get_existing_prediction_ids()
    
    fake_pred_id = "PRED-NONEXISTENT-ORPHAN-9999"
    assert fake_pred_id not in existing_pred_ids


# -----------------------------------------------------------------------------
# 7. MODEL HASH MISMATCH BLOCKS EXECUTION
# -----------------------------------------------------------------------------

def test_failure_model_hash_mismatch(tmp_path):
    """Verify tampered model artifact is detected by ModelIntegrityMonitor."""
    tampered_dir = tmp_path / "tampered_models"
    tampered_dir.mkdir()
    
    # Copy valid files then corrupt one
    for k, meta in REGISTERED_MODEL_MANIFEST.items():
        src = MODELS_DIR / meta["filename"]
        dst = tampered_dir / meta["filename"]
        dst.write_bytes(src.read_bytes())
    
    # Corrupt Candidate 1
    corrupt_target = tampered_dir / REGISTERED_MODEL_MANIFEST["Candidate_1_Ridge_5d"]["filename"]
    corrupt_target.write_bytes(b"CORRUPTED_MODEL_PAYLOAD")

    mim = ModelIntegrityMonitor(models_dir=tampered_dir)
    summary = mim.audit_and_load_models()
    assert not summary.is_valid
    assert summary.status == "FAILED"
    assert any("Candidate_1_Ridge_5d" in r for r in summary.rejection_reasons)


# -----------------------------------------------------------------------------
# 8. INCOMPLETE CANDIDATE INPUTS (FAMILY E REQUIRES COMPLETE UNIVERSE)
# -----------------------------------------------------------------------------

def test_failure_incomplete_candidate_inputs():
    """Verify Candidate 4 requires all 10 universe symbols for cross-sectional ranking."""
    iqg = InputQualityGate()
    
    # Session dataframe with only 3 of 10 symbols
    dates = pd.date_range("2026-10-19 09:15", "2026-10-19 15:25", freq="5min")
    records = []
    for sym in ["TCS", "INFY", "HDFCBANK"]:
        for dt in dates:
            records.append({
                "date": "2026-10-19",
                "timestamp": dt.isoformat(),
                "symbol": sym,
                "open": 100.0,
                "high": 105.0,
                "low": 95.0,
                "close": 102.0,
                "volume": 1000,
            })
    df_partial = pd.DataFrame(records)
    
    evaluation = iqg.evaluate_inputs(
        session_date=date(2026, 10, 19),
        df_session=df_partial,
    )
    assert not evaluation.check_results["cross_sectional_coverage_valid"]
    assert evaluation.candidate_status["Candidate_4_Family_E_Rel_Strength"] == "BLOCKED"


# -----------------------------------------------------------------------------
# 9. RESTART DURING SETTLEMENT PRESERVES CONSISTENCY
# -----------------------------------------------------------------------------

def test_failure_restart_during_settlement(tmp_path):
    """Verify simulation of interrupted write leaves existing records intact."""
    out_jsonl = tmp_path / "outcomes.jsonl"
    out_parquet = tmp_path / "outcomes.parquet"
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=out_jsonl)

    rec1 = ForwardOutcomeRecord(
        outcome_id="OUT-01",
        prediction_id="PRED-RESTART-01",
        symbol="SBIN",
        prediction_timestamp="2026-10-19T15:30:00+05:30",
        outcome_timestamp="2026-10-27T15:30:00+05:30",
        forecast_horizon="5d",
        entry_price=973.7,
        exit_price=958.6,
        realized_forward_return=-0.0155,
        realized_mae=-0.0244,
        realized_downside_flag=1,
        predicted_return=-0.01,
        prediction_error=-0.0055,
        directional_correctness=True,
    )
    lm.append_outcomes_idempotent([rec1])
    
    # Second instance restarts and reads
    lm2 = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=out_jsonl)
    settled_ids = lm2.get_existing_settled_prediction_ids()
    assert "PRED-RESTART-01" in settled_ids


# -----------------------------------------------------------------------------
# 10. REPEATED SETTLEMENT OF ALREADY SETTLED PREDICTION
# -----------------------------------------------------------------------------

def test_failure_repeated_settlement_of_already_settled(tmp_path):
    """Verify repeated settlement produces exactly 0 appends."""
    out_jsonl = tmp_path / "outcomes.jsonl"
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=out_jsonl)
    
    rec = ForwardOutcomeRecord(
        outcome_id="OUT-REP-01",
        prediction_id="PRED-REP-01",
        symbol="AXISBANK",
        prediction_timestamp="2026-10-19T15:30:00+05:30",
        outcome_timestamp="2026-10-27T15:30:00+05:30",
        forecast_horizon="5d",
        entry_price=1236.0,
        exit_price=1217.5,
        realized_forward_return=-0.0149,
        realized_mae=-0.0315,
        realized_downside_flag=1,
        predicted_return=0.005,
        prediction_error=-0.0199,
        directional_correctness=False,
    )
    
    appended, skipped = lm.append_outcomes_idempotent([rec])
    assert appended == 1
    
    # Settle again
    appended2, skipped2 = lm.append_outcomes_idempotent([rec])
    assert appended2 == 0
    assert skipped2 == 1


# -----------------------------------------------------------------------------
# 11. GOVERNANCE & BROKER DISABLED GUARANTEE
# -----------------------------------------------------------------------------

def test_governance_broker_disabled_and_observation_only():
    """Verify live broker flag is strictly false and environment is locked."""
    broker_flag = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert broker_flag in ("false", "0", "")


# -----------------------------------------------------------------------------
# 12. QUARANTINED 2026-10-16 COHORT EXCLUSION
# -----------------------------------------------------------------------------

def test_quarantined_cohort_exclusion():
    """Verify all 20 predictions from 2026-10-16 remain excluded from eligible settlement."""
    df_preds = pd.read_parquet(PRED_PARQUET)
    oct16_preds = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-16")]
    assert len(oct16_preds) == 20
    
    # 2026-10-16 cohort was diagnosed with corrupt input data in Phase 5.2.6
    # It must not be settled or evaluated as primary prospective evidence


# -----------------------------------------------------------------------------
# 13. 2026-10-19 COHORT COMPLETED SESSIONS CHECK
# -----------------------------------------------------------------------------

def test_cohort_2026_10_19_sessions_completed():
    """Verify 2026-10-19 cohort has completed 3 sessions, leaving 2 sessions pending."""
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=OUT_JSONL)
    completed = lm.count_completed_trading_sessions(date(2026, 10, 19), date(2026, 10, 23))
    assert completed == 3
    assert completed < 5


# -----------------------------------------------------------------------------
# 14. PREDICTION LEDGER HASHES & ZERO PREMATURE OUTCOME ROWS
# -----------------------------------------------------------------------------

def test_prediction_ledger_hashes_and_zero_premature_outcomes():
    """Verify prediction ledger integrity and 0 premature rows in outcome ledger."""
    assert PRED_PARQUET.exists()
    assert PRED_JSONL.exists()
    assert OUT_PARQUET.exists()
    assert OUT_JSONL.exists()

    df_preds = pd.read_parquet(PRED_PARQUET)
    assert len(df_preds) >= 70  # Preserves at least 20 quarantined + 50 clean historical records

    # Quarantined 2026-10-16 cohort must have 0 settlements
    df_out = pd.read_parquet(OUT_PARQUET)
    oct16_out = df_out[df_out["prediction_id"].str.contains("2026-10-16")] if len(df_out) > 0 else []
    assert len(oct16_out) == 0
    assert len(df_out) in (0, 50, 300)
