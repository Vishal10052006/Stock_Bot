"""
Comprehensive Unit and Regression Test Suite for Phase 5.2.4:
Prospective Observation Operations & Data Quality Monitoring.

Covers:
1. Non-negotiable governance controls (OBSERVATION_ONLY, broker lock).
2. NSE Trading Calendar handling (weekends, holidays, session counting).
3. Fail-closed market data quality validation (OHLC geometry, negative prices, stale feeds).
4. Model integrity and SHA-256 checksum enforcement across all 5 frozen models.
5. Ledger immutability, cryptographic hash verification, and boundary guards.
6. Idempotency and restart safety for predictions and outcome settlement.
7. Accurate five-trading-session calculation excluding weekends and exchange holidays.
8. Operational incident logging across all standardized categories.
9. Daily operational report generation (JSON + Markdown) with explicit health states.
"""

from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import pytest
import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.daily_observation_orchestrator import (
    DailyExecutionSummary,
    DailyObservationOrchestrator,
)
from ml.evaluation.forward_prediction_engine import (
    ForwardOutcomeRecord,
    ForwardPredictionRecord,
    sha256_dict,
    sha256_file,
)
from ml.evaluation.incident_manager import (
    IncidentCategory,
    IncidentSeverity,
    OperationalIncident,
    OperationalIncidentManager,
)
from ml.evaluation.ledger_monitor import LedgerIntegrityReport, LedgerMonitor
from ml.evaluation.market_data_quality_monitor import (
    DEFAULT_POINT_IN_TIME_UNIVERSE,
    HISTORICAL_CUTOFF_DATE,
    MarketDataQualityMonitor,
    ValidationSummary,
)
from ml.evaluation.model_integrity_monitor import (
    ModelIntegrityMonitor,
    ModelIntegritySummary,
    REGISTERED_MODEL_MANIFEST,
)

FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"
CERTIFIED_PATH = REPO_ROOT / "data" / "certified" / "phase4_4_1_eligible_bars.parquet"


# -----------------------------------------------------------------------------
# 1. GOVERNANCE INVARIANTS & PRESERVATION
# -----------------------------------------------------------------------------

def test_phase5_2_4_governance_invariants():
    """Verify non-negotiable governance: observation only, locked broker, untouched pilot."""
    assert os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() in ("false", "0", "no")
    assert PILOT_PATH.exists()
    assert PILOT_PATH.stat().st_size == 433735
    assert sha256_file(PILOT_PATH) == "dbadfe99769557e7d600dbcc532fdf5b0ad5bd217d7d0acab128d317b899df1a"


def test_phase5_2_4_governance_lockout_trigger(tmp_path, monkeypatch):
    """Verify that setting live broker to true immediately fails with GOVERNANCE_VIOLATION."""
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    inc_mgr = OperationalIncidentManager(incidents_dir=tmp_path / "incidents")
    monitor = ModelIntegrityMonitor(incident_manager=inc_mgr)
    summary = monitor.audit_and_load_models()

    assert summary.is_valid is False
    assert summary.governance_locked is False
    assert summary.status == "FAILED"
    assert any("GOVERNANCE VIOLATION" in r for r in summary.rejection_reasons)


# -----------------------------------------------------------------------------
# 2. NSE TRADING CALENDAR & FIVE-SESSION SETTLEMENT COUNTING
# -----------------------------------------------------------------------------

def test_phase5_2_4_calendar_detection():
    """Verify NSE calendar recognizes trading days, weekends, and holidays."""
    cal = NSETradingCalendar()

    # Valid weekday (Friday)
    assert cal.is_trading_day(date(2026, 10, 16)) is True

    # Weekend (Saturday & Sunday)
    assert cal.is_trading_day(date(2026, 10, 17)) is False
    assert cal.is_trading_day(date(2026, 10, 18)) is False

    # NSE Holiday (2026-10-20 Diwali Balipratipada)
    assert cal.is_trading_day(date(2026, 10, 20)) is False


def test_phase5_2_4_five_trading_sessions_counting():
    """Verify counting of completed trading sessions strictly skips weekends and holidays."""
    cal = NSETradingCalendar()
    monitor = LedgerMonitor(calendar=cal)

    # Start: Friday 2026-10-16.
    # Saturday 10-17: skip
    # Sunday 10-18: skip
    # Monday 10-19: session 1
    # Tuesday 10-20: holiday, skip
    # Wednesday 10-21: session 2
    # Thursday 10-22: session 3
    # Friday 10-23: session 4
    # Saturday 10-24: skip
    # Sunday 10-25: skip
    # Monday 10-26: session 5 (5th completed trading session!)

    start = date(2026, 10, 16)
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 19)) == 1
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 20)) == 1  # holiday
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 21)) == 2
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 22)) == 3
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 23)) == 4
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 25)) == 4  # weekend
    assert monitor.count_completed_trading_sessions(start, date(2026, 10, 26)) == 5  # Exactly 5 sessions


# -----------------------------------------------------------------------------
# 3. MARKET DATA QUALITY MONITOR (FAIL-CLOSED)
# -----------------------------------------------------------------------------

def test_phase5_2_4_data_quality_valid_session():
    """Verify validation passes on clean, geometrically consistent session data."""
    monitor = MarketDataQualityMonitor(universe=["SBIN", "INFY"])
    df_clean = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "SBIN", "open": 600.0, "high": 610.0, "low": 595.0, "close": 605.0, "volume": 100000},
        {"date": "2026-10-16", "symbol": "INFY", "open": 1500.0, "high": 1520.0, "low": 1490.0, "close": 1510.0, "volume": 50000},
    ])
    summary = monitor.validate_session(session_date=date(2026, 10, 16), df_session=df_clean)

    assert summary.is_valid is True
    assert summary.status == "VALID"
    assert summary.valid_symbols == ["INFY", "SBIN"]
    assert len(summary.rejected_symbols) == 0


def test_phase5_2_4_data_quality_ohlc_inversions():
    """Verify fail-closed rejection of geometric OHLC violations."""
    monitor = MarketDataQualityMonitor(universe=["SBIN"])

    # High < Low
    df_bad1 = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "SBIN", "open": 600.0, "high": 590.0, "low": 610.0, "close": 605.0, "volume": 1000},
    ])
    s1 = monitor.validate_session(session_date=date(2026, 10, 16), df_session=df_bad1)
    assert s1.is_valid is False
    assert "SBIN" in s1.rejected_symbols
    assert any("Low (610.0) > High (590.0)" in r for r in s1.rejection_reasons)

    # Close > High
    df_bad2 = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "SBIN", "open": 600.0, "high": 610.0, "low": 590.0, "close": 620.0, "volume": 1000},
    ])
    s2 = monitor.validate_session(session_date=date(2026, 10, 16), df_session=df_bad2)
    assert s2.is_valid is False
    assert any("Close price outside" in r for r in s2.rejection_reasons)


def test_phase5_2_4_data_quality_negative_prices_and_volume():
    """Verify rejection of zero/negative prices and negative volumes."""
    monitor = MarketDataQualityMonitor(universe=["SBIN"])
    df_bad = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "SBIN", "open": -10.0, "high": 610.0, "low": 590.0, "close": 600.0, "volume": -50},
    ])
    s = monitor.validate_session(session_date=date(2026, 10, 16), df_session=df_bad)
    assert s.is_valid is False
    assert any("Non-positive price" in r for r in s.rejection_reasons)
    assert any("Negative volume" in r for r in s.rejection_reasons)


def test_phase5_2_4_data_quality_historical_cutoff_rejection():
    """Verify rejection of bars on or before 2026-10-15."""
    monitor = MarketDataQualityMonitor(universe=["SBIN"])
    df = pd.DataFrame([
        {"date": "2026-10-15", "symbol": "SBIN", "open": 600.0, "high": 610.0, "low": 590.0, "close": 605.0, "volume": 1000},
    ])
    s = monitor.validate_session(session_date=date(2026, 10, 15), df_session=df)
    assert s.is_valid is False
    assert s.status == "REJECTED"
    assert any("violates the historical cutoff" in r for r in s.rejection_reasons)


# -----------------------------------------------------------------------------
# 4. MODEL INTEGRITY MONITOR (CHECKSUMS & DESERIALIZATION)
# -----------------------------------------------------------------------------

def test_phase5_2_4_all_frozen_models_checksum_match():
    """Verify all 5 registered models pass SHA-256 and deserialization verification."""
    monitor = ModelIntegrityMonitor()
    summary = monitor.audit_and_load_models()

    assert summary.is_valid is True
    assert summary.status == "VALID"
    assert len(summary.verified_candidates) == 5
    assert len(summary.failed_candidates) == 0
    assert len(monitor.loaded_artifacts) == 5


def test_phase5_2_4_model_integrity_detects_hash_tampering(tmp_path):
    """Verify that a modified model artifact triggers MODEL_CHECKSUM_MISMATCH."""
    # Create fake tampered model
    fake_dir = tmp_path / "models"
    fake_dir.mkdir()
    fake_file = fake_dir / "candidate1_ridge_5d.joblib"
    fake_file.write_text("tampered_content")

    manifest = dict(REGISTERED_MODEL_MANIFEST)
    manifest["Candidate_1_Ridge_5d"]["expected_hash"] = "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538"

    inc_mgr = OperationalIncidentManager(incidents_dir=tmp_path / "incidents")
    monitor = ModelIntegrityMonitor(models_dir=fake_dir, manifest=manifest, incident_manager=inc_mgr)
    summary = monitor.audit_and_load_models()

    assert summary.is_valid is False
    assert "Candidate_1_Ridge_5d" in summary.failed_candidates
    assert any("Cryptographic hash mismatch" in r for r in summary.rejection_reasons)


# -----------------------------------------------------------------------------
# 5. LEDGER MONITOR & IDEMPOTENCY
# -----------------------------------------------------------------------------

def test_phase5_2_4_prediction_ledger_idempotency(tmp_path):
    """Verify that appending identical predictions multiple times is idempotent without duplicate entries."""
    pred_path = tmp_path / "pred.jsonl"
    out_path = tmp_path / "out.jsonl"
    monitor = LedgerMonitor(prediction_path=pred_path, outcome_path=out_path)

    preds = [
        ForwardPredictionRecord(
            prediction_id="TEST-IDEMPOTENT-001",
            symbol="SBIN",
            prediction_timestamp="2026-10-16T15:30:00+05:30",
            available_ohlcv_timestamp="2026-10-16T15:30:00+05:30",
            feature_values={"rsi_14": 45.0},
            model_name="Candidate_1_Ridge_5d",
            model_version="v1.0",
            model_artifact_hash="dummy_hash",
            predicted_direction=1,
            predicted_return=0.012,
            predicted_downside_probability=0.2,
            forecast_horizon="5d",
            prediction_confidence=0.8,
            data_eligibility_status="CERTIFIED_ELIGIBLE",
        )
    ]

    # First write
    appended1, skipped1 = monitor.append_predictions_idempotent(preds)
    assert appended1 == 1
    assert skipped1 == 0

    # Second write (exact same prediction)
    appended2, skipped2 = monitor.append_predictions_idempotent(preds)
    assert appended2 == 0
    assert skipped2 == 1

    # Verify file has only 1 line
    with open(pred_path) as f:
        lines = [line for line in f if line.strip()]
    assert len(lines) == 1


def test_phase5_2_4_outcome_ledger_duplicate_settlement_rejection(tmp_path):
    """Verify duplicate settlement of the same prediction_id is rejected idempotently."""
    pred_path = tmp_path / "pred.jsonl"
    out_path = tmp_path / "out.jsonl"
    monitor = LedgerMonitor(prediction_path=pred_path, outcome_path=out_path)

    outcomes = [
        ForwardOutcomeRecord(
            outcome_id="OUT-TEST-IDEMPOTENT-001",
            prediction_id="TEST-IDEMPOTENT-001",
            symbol="SBIN",
            prediction_timestamp="2026-10-16T15:30:00+05:30",
            outcome_timestamp="2026-10-26T15:30:00+05:30",
            forecast_horizon="5d",
            entry_price=600.0,
            exit_price=612.0,
            realized_forward_return=0.02,
            realized_mae=-0.005,
            realized_downside_flag=0,
            predicted_return=0.012,
            prediction_error=0.008,
            directional_correctness=True,
        )
    ]

    # First settlement
    appended1, skipped1 = monitor.append_outcomes_idempotent(outcomes)
    assert appended1 == 1
    assert skipped1 == 0

    # Duplicate settlement attempt
    appended2, skipped2 = monitor.append_outcomes_idempotent(outcomes)
    assert appended2 == 0
    assert skipped2 == 1

    # Verify file has only 1 line
    with open(out_path) as f:
        lines = [line for line in f if line.strip()]
    assert len(lines) == 1


# -----------------------------------------------------------------------------
# 6. INCIDENT MANAGEMENT
# -----------------------------------------------------------------------------

def test_phase5_2_4_incident_manager_persistence(tmp_path):
    """Verify structured incident logging and loading."""
    inc_mgr = OperationalIncidentManager(incidents_dir=tmp_path / "incidents")
    inc = inc_mgr.create_incident(
        category=IncidentCategory.MARKET_DATA_MISSING,
        severity=IncidentSeverity.ERROR,
        affected_entity="TCS",
        details="Bhavcopy file missing for trading session",
        processing_stage="DATA_INGESTION",
    )

    assert inc.incident_id.startswith("INC-MARKET_DATA_MISSING")
    all_incs = inc_mgr.load_all_incidents()
    assert len(all_incs) == 1
    assert all_incs[0].affected_entity == "TCS"
    assert all_incs[0].category == IncidentCategory.MARKET_DATA_MISSING


# -----------------------------------------------------------------------------
# 7. DAILY OBSERVATION ORCHESTRATOR END-TO-END
# -----------------------------------------------------------------------------

def test_phase5_2_4_orchestrator_non_trading_day(tmp_path):
    """Verify orchestrator exits cleanly with NO_TRADING_SESSION on weekends."""
    orch = DailyObservationOrchestrator(reports_dir=tmp_path / "reports")
    summary = orch.run_daily_cycle(session_date=date(2026, 10, 18))  # Sunday

    assert summary.overall_status == "NO_TRADING_SESSION"
    assert summary.prediction_generation_status == "SKIPPED"
    assert (tmp_path / "reports" / "daily_operations_2026-10-18.json").exists()
    assert (tmp_path / "reports" / "daily_operations_2026-10-18.md").exists()


def test_phase5_2_4_orchestrator_historical_boundary_violation(tmp_path):
    """Verify orchestrator aborts with FAILED when called on or before 2026-10-15."""
    orch = DailyObservationOrchestrator(reports_dir=tmp_path / "reports")
    summary = orch.run_daily_cycle(session_date=date(2026, 10, 15))

    assert summary.overall_status == "FAILED"
    assert summary.market_data_status == "BOUNDARY_VIOLATION"
    assert any("violates the historical cutoff" in err for err in summary.errors)


# -----------------------------------------------------------------------------
# 8. DELIVERABLES & FINAL DECISION VERIFICATION
# -----------------------------------------------------------------------------

def test_phase5_2_4_deliverables_and_symlinks_exist():
    """Verify all 8 Phase 5.2.4 deliverables exist in docs/ and are symlinked at repo root."""
    deliverables = [
        "PHASE5_2_4_IMPLEMENTATION_REPORT.md",
        "PHASE5_2_4_DATA_QUALITY_REPORT.md",
        "PHASE5_2_4_MODEL_INTEGRITY_REPORT.md",
        "PHASE5_2_4_LEDGER_INTEGRITY_REPORT.md",
        "PHASE5_2_4_OPERATIONAL_RECOVERY_REPORT.md",
        "PHASE5_2_4_TEST_REPORT.md",
        "PHASE5_2_4_DAILY_OPERATIONS_PROTOCOL.md",
        "PHASE5_2_4_FINAL_DECISION.md",
    ]
    for name in deliverables:
        doc_path = DOCS_DIR / name
        root_path = REPO_ROOT / name
        assert doc_path.exists(), f"Missing docs/{name}"
        assert root_path.is_symlink(), f"Missing root symlink for {name}"
        assert root_path.resolve() == doc_path.resolve(), f"Root symlink does not target docs/{name}"


def test_phase5_2_4_final_decision_certification():
    """Verify authoritative final decision certification."""
    dec_path = DOCS_DIR / "PHASE5_2_4_FINAL_DECISION.md"
    assert dec_path.exists()
    text = dec_path.read_text()
    assert "CERTIFIED_FOR_PROSPECTIVE_OPERATIONS" in text
    assert "OBSERVATION_ONLY" in text
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in text

