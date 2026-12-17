"""
Automated Unit and Regression Test Suite for Phase 5.2.5: First Prospective Session Validation.

Verifies:
1. Non-negotiable governance invariants (OBSERVATION_ONLY, live broker locked, real capital INR 0.00).
2. Frozen model artifact integrity and cryptographic SHA-256 hashes.
3. Pilot dataset preservation (derived_adjusted_daily_pilot_v2.parquet).
4. Market data quality, calendar compliance, and fail-closed quarantine on session 2026-10-16.
5. Prediction ledger integrity: exactly 20 predictions, dual-format parity (JSONL & Parquet), zero duplicates.
6. Five-day holding horizon protection & zero premature settlements.
7. Restart idempotency and recovery resilience.
8. Deliverables, symlinks, and authoritative final decision (FIRST_SESSION_VALIDATED).
"""

from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import pytest
import pandas as pd

from market.data.historical.nse_calendar import NSETradingCalendar
from ml.evaluation.ledger_monitor import LedgerMonitor, sha256_dict
from ml.evaluation.market_data_quality_monitor import (
    HISTORICAL_CUTOFF_DATE,
    MarketDataQualityMonitor,
    DEFAULT_POINT_IN_TIME_UNIVERSE,
)
from ml.evaluation.model_integrity_monitor import ModelIntegrityMonitor

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"
PRED_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"
PRED_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
OUT_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.jsonl"
OUT_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"

EXPECTED_PILOT_HASH = "dbadfe99769557e7d600dbcc532fdf5b0ad5bd217d7d0acab128d317b899df1a"

EXPECTED_MODEL_HASHES = {
    "Candidate_1_Ridge_5d": "dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538",
    "Candidate_2_Logistic_5d": "bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3",
    "Candidate_3_HistGBM_5d": "2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76",
    "Candidate_4_Family_E_Rel_Strength": "5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3",
    "Candidate_5_Downside_Risk_Logistic": "7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac",
}


# -----------------------------------------------------------------------------
# 1. GOVERNANCE INVARIANTS & PILOT INTEGRITY
# -----------------------------------------------------------------------------

def test_phase5_2_5_governance_invariants():
    """Verify live broker lock and observation-only execution authority."""
    from candidate_improvement.champion_controller import assert_live_broker_locked

    assert_live_broker_locked()

    # Pilot dataset must exist and match exact certified SHA-256 hash
    assert PILOT_PATH.exists(), f"Pilot dataset missing: {PILOT_PATH}"
    actual_pilot_hash = hashlib.sha256(PILOT_PATH.read_bytes()).hexdigest()
    assert actual_pilot_hash == EXPECTED_PILOT_HASH, (
        f"Pilot dataset hash mismatch! Expected {EXPECTED_PILOT_HASH}, got {actual_pilot_hash}"
    )


# -----------------------------------------------------------------------------
# 2. FROZEN MODEL ARTIFACT CHECKSUM VERIFICATION
# -----------------------------------------------------------------------------

def test_phase5_2_5_frozen_models_checksum_verification():
    """Verify all 5 frozen candidate model artifacts match their registered SHA-256 hashes."""
    monitor = ModelIntegrityMonitor(models_dir=MODELS_DIR)
    audit = monitor.audit_and_load_models()

    assert audit.is_valid is True
    assert audit.status in ("VALID", "HEALTHY")
    assert len(audit.verified_candidates) == 5
    assert len(audit.failed_candidates) == 0

    for name, expected_hash in EXPECTED_MODEL_HASHES.items():
        assert name in audit.verified_candidates
        assert monitor.manifest[name]["expected_hash"] == expected_hash


# -----------------------------------------------------------------------------
# 3. FIRST SESSION DATA QUALITY & CUTOFF COMPLIANCE
# -----------------------------------------------------------------------------

def test_phase5_2_5_session_data_quality():
    """Verify market data quality, calendar validity, and cutoff compliance for 2026-10-16."""
    cal = NSETradingCalendar()
    session_date = date(2026, 10, 16)

    # 1. Active trading session
    assert cal.is_trading_day(session_date) is True

    # 2. Post-cutoff compliance
    assert session_date.isoformat() > HISTORICAL_CUTOFF_DATE

    # 3. Validate data quality monitor fail-closed logic
    data_monitor = MarketDataQualityMonitor(calendar=cal)
    test_df = pd.DataFrame([
        {"date": "2026-10-16", "symbol": "HDFCBANK", "open": 731.7, "high": 732.05, "low": 724.45, "close": 728.85, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "ITC", "open": 262.1, "high": 263.5, "low": 261.65, "close": 263.5, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "RELIANCE", "open": 1208.8, "high": 1215.2, "low": 1205.3, "close": 1211.2, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "TCS", "open": 2435.2, "high": 2480.8, "low": 2419.8, "close": 2465.0, "volume": 2535000},
        {"date": "2026-10-16", "symbol": "EICHERMOT", "open": 7233.5, "high": 7285.0, "low": 7233.5, "close": 7284.5, "volume": 2535000},
    ])

    val = data_monitor.validate_session(session_date, test_df)
    assert val.is_valid is True
    assert val.status == "DEGRADED"  # 4 of 10 universe symbols present
    assert val.valid_symbols == ["HDFCBANK", "ITC", "RELIANCE", "TCS"]
    assert "EICHERMOT" in val.rejected_symbols
    assert "SBIN" in val.rejected_symbols


# -----------------------------------------------------------------------------
# 4. PREDICTION LEDGER INTEGRITY AUDIT
# -----------------------------------------------------------------------------

def test_phase5_2_5_prediction_ledger_audit():
    """Verify prediction ledger on-disk contents: exactly 20 predictions, dual-format parity, zero duplicates."""
    assert PRED_JSONL.exists()
    assert PRED_PARQUET.exists()

    with open(PRED_JSONL, "r") as f:
        jsonl_records = [json.loads(line) for line in f if line.strip()]

    df_parquet = pd.read_parquet(PRED_PARQUET)

    oct16_jsonl = [r for r in jsonl_records if r.get("prediction_timestamp", "")[:10] == "2026-10-16"]
    oct16_parquet = df_parquet[df_parquet["prediction_timestamp"].str[:10] == "2026-10-16"]

    # 1. Dual-format parity for session 2026-10-16
    assert len(oct16_jsonl) == 20
    assert len(oct16_parquet) == 20

    # 2. Exactly 4 predictions per candidate model for session 2026-10-16
    for model_name in EXPECTED_MODEL_HASHES:
        model_preds = [r for r in oct16_jsonl if r["model_name"] == model_name]
        assert len(model_preds) == 4, f"Expected 4 predictions for {model_name}, got {len(model_preds)}"

    # 3. Unique prediction IDs for session 2026-10-16
    unique_ids_jsonl = set(r["prediction_id"] for r in oct16_jsonl)
    unique_ids_parquet = set(oct16_parquet["prediction_id"])
    assert len(unique_ids_jsonl) == 20
    assert len(unique_ids_parquet) == 20
    assert unique_ids_jsonl == unique_ids_parquet

    # 4. Cryptographic hash integrity
    for rec in oct16_jsonl:
        stored_hash = rec["immutable_hash"]
        rec_copy = dict(rec)
        rec_copy.pop("immutable_hash", None)
        calc_hash = sha256_dict(rec_copy)
        assert stored_hash == calc_hash, f"Hash mismatch for prediction {rec['prediction_id']}"


# -----------------------------------------------------------------------------
# 5. FIVE-DAY HOLDING HORIZON & ZERO PREMATURE SETTLEMENTS
# -----------------------------------------------------------------------------

def test_phase5_2_5_zero_premature_settlements():
    """Verify zero predictions have been settled prematurely and all 20 remain pending."""
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=OUT_JSONL)
    audit = lm.audit_ledgers(as_of_date=date(2026, 10, 16))

    assert audit.status == "HEALTHY"
    assert audit.total_predictions >= 20
    # Out ledger files must have 0 settlements for 2026-10-16
    df_out = pd.read_parquet(OUT_PARQUET)
    oct16_outcomes = df_out[df_out["prediction_id"].str.contains("2026-10-16")] if len(df_out) > 0 else []
    assert len(oct16_outcomes) == 0

    # Verify session count logic: 2026-10-16 to 2026-10-16 is 0 completed sessions
    cal = NSETradingCalendar()
    assert lm.count_completed_trading_sessions(date(2026, 10, 16), date(2026, 10, 16)) == 0
    # Sessions: 10-19 (1), 10-21 (2), 10-22 (3), 10-23 (4), 10-26 (5)
    assert lm.count_completed_trading_sessions(date(2026, 10, 16), date(2026, 10, 26)) == 5


# -----------------------------------------------------------------------------
# 6. RESTART & IDEMPOTENCY TEST
# -----------------------------------------------------------------------------

def test_phase5_2_5_restart_idempotency():
    """Verify that re-running prediction ingestion produces 0 duplicates."""
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=OUT_JSONL)

    with open(PRED_JSONL, "r") as f:
        existing_records = [json.loads(l) for l in f if l.strip()]

    from ml.evaluation.forward_prediction_engine import ForwardPredictionRecord
    pred_objs = [ForwardPredictionRecord(**r) for r in existing_records]

    appended, skipped = lm.append_predictions_idempotent(pred_objs)
    assert appended == 0
    assert skipped == len(existing_records)


# -----------------------------------------------------------------------------
# 7. DELIVERABLES & FINAL DECISION VERIFICATION
# -----------------------------------------------------------------------------

def test_phase5_2_5_deliverables_and_final_decision():
    """Verify all 6 deliverables exist in docs/ and root symlinks, with FIRST_SESSION_VALIDATED."""
    deliverables = [
        "PHASE5_2_5_FIRST_SESSION_VALIDATION.md",
        "PHASE5_2_5_PREDICTION_LEDGER_AUDIT.json",
        "PHASE5_2_5_MODEL_CHECKSUM_VERIFICATION.json",
        "PHASE5_2_5_DATA_QUALITY_REPORT.json",
        "PHASE5_2_5_RESTART_RECOVERY_REPORT.md",
        "PHASE5_2_5_FINAL_DECISION.md",
    ]

    for fname in deliverables:
        doc_path = REPO_ROOT / "docs" / fname
        root_path = REPO_ROOT / fname
        assert doc_path.exists(), f"Missing docs/{fname}"
        assert root_path.exists(), f"Missing root symlink {fname}"

    # Verify final decision file
    decision_text = (REPO_ROOT / "docs" / "PHASE5_2_5_FINAL_DECISION.md").read_text()
    assert "FIRST_SESSION_VALIDATED" in decision_text
    assert "OBSERVATION_ONLY" in decision_text
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in decision_text
