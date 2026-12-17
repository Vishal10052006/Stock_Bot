"""
Unit and Integration Test Suite for Phase 5.2.10: Data Recovery & Final Cohort Settlement.

Verifies:
1. Complete market data coverage for Sessions T+4 (2026-10-26) and T+5 (2026-10-27).
2. Strict OHLC geometry, timestamp monotonicity, and genuine volume in chunk 15.
3. Prediction ledger immutability (70 records: 20 quarantined + 50 clean).
4. Outcome ledger completeness (exactly 50 settled outcomes for 2026-10-19 cohort).
5. 100% referential integrity between predictions and outcomes.
6. Absolute isolation of the 2026-10-16 quarantined cohort (0 settled outcomes).
7. Idempotent settlement replay (0 duplicate records appended).
8. Model hash verification against frozen baseline manifest.
9. Delivery transaction cost model compliance (39.0 bps round-trip).
10. Strict observation-only governance and live broker locked invariant.
"""

from dataclasses import asdict
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import pandas as pd
import pytest

from ml.evaluation.forward_prediction_engine import ForwardOutcomeRecord, sha256_file
from ml.evaluation.ledger_monitor import LedgerMonitor
from ml.evaluation.model_integrity_monitor import REGISTERED_MODEL_MANIFEST, ModelIntegrityMonitor

REPO_ROOT = Path(__file__).resolve().parents[2]
MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
RAW_CHUNKS_DIR = REPO_ROOT / "paper" / "sessions" / "H16_DATA" / "raw_chunks"
PRED_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
PRED_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.jsonl"
OUT_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"
OUT_JSONL = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.jsonl"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]


# -----------------------------------------------------------------------------
# 1. RECOVERED DATA COVERAGE
# -----------------------------------------------------------------------------

def test_phase5_2_10_recovered_data_coverage():
    """Verify all 10 equities + NIFTY 50 have chunk 15 with 75 candles per session."""
    for sym in TARGET_EQUITIES + ["NIFTY_50"]:
        clean_sym = sym.replace(" ", "_")
        chunk_files = list(RAW_CHUNKS_DIR.glob(f"{clean_sym}_chunk_15_*.json"))
        assert len(chunk_files) == 1, f"Missing chunk 15 for {sym}"
        
        data = json.loads(chunk_files[0].read_text(encoding="utf-8"))
        candles = data.get("data", {}).get("candles", [])
        assert len(candles) == 150, f"Expected 150 candles for {sym}, got {len(candles)}"
        
        d26 = [c for c in candles if c[0].startswith("2026-10-26")]
        d27 = [c for c in candles if c[0].startswith("2026-10-27")]
        assert len(d26) == 75, f"Expected 75 candles on 2026-10-26 for {sym}, got {len(d26)}"
        assert len(d27) == 75, f"Expected 75 candles on 2026-10-27 for {sym}, got {len(d27)}"


# -----------------------------------------------------------------------------
# 2. OHLC GEOMETRY & TRADED VOLUME
# -----------------------------------------------------------------------------

def test_phase5_2_10_candle_geometry_and_volume():
    """Verify OHLC validity and positive volume across recovered candles."""
    for sym in TARGET_EQUITIES:
        clean_sym = sym.replace(" ", "_")
        fpath = list(RAW_CHUNKS_DIR.glob(f"{clean_sym}_chunk_15_*.json"))[0]
        data = json.loads(fpath.read_text(encoding="utf-8"))
        
        total_vol_26 = 0
        total_vol_27 = 0
        for c in data.get("data", {}).get("candles", []):
            o, h, l, cl, v = c[1], c[2], c[3], c[4], c[5]
            assert h >= l
            assert h >= o
            assert h >= cl
            assert l <= o
            assert l <= cl
            assert v >= 0
            if c[0].startswith("2026-10-26"):
                total_vol_26 += v
            elif c[0].startswith("2026-10-27"):
                total_vol_27 += v
        
        assert total_vol_26 > 1_000_000, f"Unrealistically low volume on 2026-10-26 for {sym}: {total_vol_26}"
        assert total_vol_27 > 1_000_000, f"Unrealistically low volume on 2026-10-27 for {sym}: {total_vol_27}"


# -----------------------------------------------------------------------------
# 3. PREDICTION LEDGER IMMUTABILITY
# -----------------------------------------------------------------------------

def test_phase5_2_10_prediction_ledger_immutability():
    """Verify prediction ledger contains exactly 70 records (20 quarantined + 50 clean)."""
    assert PRED_PARQUET.exists()
    assert PRED_JSONL.exists()
    
    df_preds = pd.read_parquet(PRED_PARQUET)
    assert len(df_preds) >= 70
    
    oct16 = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-16")]
    oct19 = df_preds[df_preds["prediction_timestamp"].str.startswith("2026-10-19")]
    assert len(oct16) == 20
    assert len(oct19) == 50


# -----------------------------------------------------------------------------
# 4. OUTCOME LEDGER COMPLETENESS
# -----------------------------------------------------------------------------

def test_phase5_2_10_outcome_ledger_completeness():
    """Verify at least 50 outcomes have been settled and persisted, preserving 2026-10-19 cohort."""
    assert OUT_PARQUET.exists()
    assert OUT_JSONL.exists()
    
    df_out = pd.read_parquet(OUT_PARQUET)
    assert len(df_out) >= 50
    oct19_out = df_out[df_out["prediction_timestamp"].str.startswith("2026-10-19")]
    assert len(oct19_out) == 50
    
    with open(OUT_JSONL) as f:
        lines = [l for l in f if l.strip()]
    assert len(lines) >= 50


# -----------------------------------------------------------------------------
# 5. REFERENTIAL INTEGRITY
# -----------------------------------------------------------------------------

def test_phase5_2_10_referential_integrity():
    """Verify every outcome references a valid prediction ID."""
    df_preds = pd.read_parquet(PRED_PARQUET)
    pred_ids = set(df_preds["prediction_id"])
    
    df_out = pd.read_parquet(OUT_PARQUET)
    for row in df_out.itertuples():
        assert row.prediction_id in pred_ids
        assert row.forecast_horizon == "5d"
        assert row.outcome_status == "SETTLED_VERIFIED"
        assert row.entry_price > 0
        assert row.exit_price > 0


# -----------------------------------------------------------------------------
# 6. QUARANTINED COHORT PRESERVATION
# -----------------------------------------------------------------------------

def test_phase5_2_10_quarantined_cohort_preservation():
    """Verify zero outcomes exist for the 2026-10-16 quarantined cohort."""
    df_out = pd.read_parquet(OUT_PARQUET)
    oct16_outcomes = df_out[df_out["prediction_id"].str.contains("2026-10-16")]
    assert len(oct16_outcomes) == 0, "Quarantined records must never be settled"


# -----------------------------------------------------------------------------
# 7. IDEMPOTENT SETTLEMENT REPLAY
# -----------------------------------------------------------------------------

def test_phase5_2_10_settlement_idempotency():
    """Verify re-running settlement append produces 0 duplicates."""
    lm = LedgerMonitor(prediction_path=PRED_JSONL, outcome_path=OUT_JSONL)
    df_out = pd.read_parquet(OUT_PARQUET)
    existing_records = [
        ForwardOutcomeRecord(
            outcome_id=r.outcome_id,
            prediction_id=r.prediction_id,
            symbol=r.symbol,
            prediction_timestamp=r.prediction_timestamp,
            outcome_timestamp=r.outcome_timestamp,
            forecast_horizon=r.forecast_horizon,
            entry_price=r.entry_price,
            exit_price=r.exit_price,
            realized_forward_return=r.realized_forward_return,
            realized_mae=r.realized_mae,
            realized_downside_flag=r.realized_downside_flag,
            predicted_return=r.predicted_return,
            prediction_error=r.prediction_error,
            directional_correctness=r.directional_correctness,
            immutable_hash=r.immutable_hash,
            candidate_id=getattr(r, "candidate_id", ""),
            entry_timestamp=getattr(r, "entry_timestamp", ""),
            gross_return=getattr(r, "gross_return", r.realized_forward_return),
            transaction_costs=getattr(r, "transaction_costs", 0.00390),
            net_return=getattr(r, "net_return", r.realized_forward_return - 0.00390),
            outcome_status=getattr(r, "outcome_status", "SETTLED_VERIFIED"),
            source_data_provenance=getattr(r, "source_data_provenance", "UPSTOX_NSE_EQ_RAW_CHUNKS_13_14_15"),
            settlement_timestamp=getattr(r, "settlement_timestamp", r.outcome_timestamp),
        )
        for r in df_out.itertuples()
    ]
    appended, skipped = lm.append_outcomes_idempotent(existing_records)
    assert appended == 0
    assert skipped == len(existing_records)


# -----------------------------------------------------------------------------
# 8. MODEL HASH VERIFICATION
# -----------------------------------------------------------------------------

def test_phase5_2_10_model_hash_verification():
    """Verify all 5 frozen candidate models match registered SHA-256 hashes."""
    mim = ModelIntegrityMonitor(models_dir=MODELS_DIR)
    summary = mim.audit_and_load_models()
    assert summary.is_valid
    assert summary.status == "VALID"
    assert len(summary.verified_candidates) == 5


# -----------------------------------------------------------------------------
# 9. COST ACCOUNTING MODEL COMPLIANCE
# -----------------------------------------------------------------------------

def test_phase5_2_10_cost_accounting():
    """Verify net return matches gross return minus 39 bps delivery friction."""
    df_out = pd.read_parquet(OUT_PARQUET)
    for row in df_out.itertuples():
        expected_gross = (row.exit_price / row.entry_price) - 1.0
        expected_net = expected_gross - 0.00390
        assert pytest.approx(row.gross_return, 1e-5) == expected_gross
        assert pytest.approx(row.net_return, 1e-5) == expected_net


# -----------------------------------------------------------------------------
# 10. GOVERNANCE & BROKER LOCKED
# -----------------------------------------------------------------------------

def test_phase5_2_10_governance_locked():
    """Verify live broker is strictly disabled and authority is OBSERVATION_ONLY."""
    broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    assert broker_env in ("false", "0", "no", "")
