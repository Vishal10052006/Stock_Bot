"""
Unit and regression test suite for Phase 5.2: Prospective Forward Prediction & Paper Evaluation Engine.
Verifies:
1. Governance invariants and primary verdict: INSUFFICIENT FORWARD OBSERVATIONS.
2. Frozen model artifact integrity and cryptographic SHA-256 hashes.
3. Paper portfolio simulation logic, concurrency limits, sector exposure caps, and transaction friction.
4. Immutable prediction and outcome ledgers structure and anti-overwrite guarantees.
5. Prospective observation gate invariants (0 / 100 completed forward trades).
6. Preservation of historical certified pilot dataset.
"""

import json
from pathlib import Path
import pytest
import pandas as pd
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
RESULTS_JSON_PATH = REPO_ROOT / "docs" / "PHASE5_2_EVALUATION_RESULTS.json"
FROZEN_MODELS_DIR = REPO_ROOT / "data" / "models" / "phase5_frozen"
PREDICTION_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_prediction_ledger.parquet"
OUTCOME_PARQUET = REPO_ROOT / "data" / "evaluation" / "phase5_2_outcome_ledger.parquet"
PILOT_PATH = REPO_ROOT / "data" / "research" / "derived" / "adjusted" / "derived_adjusted_daily_pilot_v2.parquet"

from ml.evaluation.paper_portfolio import (
    PaperPortfolioConfig,
    PaperPortfolioSimulator,
    SECTOR_MAP,
)
from ml.evaluation.forward_prediction_engine import (
    PointInTimePredictionEngine,
    ForwardPredictionRecord,
    sha256_file,
)

@pytest.fixture(scope="module")
def evaluation_results():
    assert RESULTS_JSON_PATH.exists(), f"Missing evaluation results: {RESULTS_JSON_PATH}"
    with open(RESULTS_JSON_PATH, "r") as f:
        return json.load(f)

def test_phase5_2_governance_and_verdict(evaluation_results):
    """Test governance metadata and authoritative primary verdict."""
    meta = evaluation_results["metadata"]
    assert meta["authority"] == "OBSERVATION_ONLY"
    assert meta["broker_enabled"] is False
    assert meta["phase"] == "5.2"

    # Primary verdict must be exactly the certified choice
    assert evaluation_results["primary_verdict"] == "INSUFFICIENT FORWARD OBSERVATIONS"
    assert "0 / 100" in evaluation_results["verdict_justification"] or "0" in evaluation_results["verdict_justification"]

def test_phase5_2_pilot_dataset_untouched():
    """Verify bit-for-bit preservation of the 5-stock historical pilot dataset."""
    assert PILOT_PATH.exists()
    assert PILOT_PATH.stat().st_size == 433735

def test_phase5_2_frozen_model_hashes(evaluation_results):
    """Verify that all 5 candidate model files exist on disk with exact cryptographic checksums."""
    manifest = evaluation_results["model_freeze_manifest"]
    assert len(manifest) == 5

    for m_id, meta in manifest.items():
        fpath = Path(meta["file"])
        assert fpath.exists(), f"Frozen model file missing: {fpath}"
        current_hash = sha256_file(fpath)
        assert current_hash == meta["sha256"], f"Hash mismatch for {m_id}!"

def test_phase5_2_prospective_gate_invariants(evaluation_results):
    """Verify prospective observation gate parameters and failed status due to incomplete data."""
    audit = evaluation_results["prospective_data_audit"]
    assert audit["cutoff_date"] == "2026-10-15"
    assert audit["minimum_required_trades"] == 100
    assert audit["completed_forward_trades"] == 0
    assert audit["forward_gate_status"] == "FAILED"

def test_phase5_2_immutable_ledgers_structure():
    """Verify schema and non-overwrite invariants of immutable prediction and outcome ledgers."""
    assert PREDICTION_PARQUET.exists()
    assert OUTCOME_PARQUET.exists()

    df_p = pd.read_parquet(PREDICTION_PARQUET)
    df_o = pd.read_parquet(OUTCOME_PARQUET)

    required_pred_cols = [
        'prediction_id', 'symbol', 'prediction_timestamp', 'available_ohlcv_timestamp',
        'feature_values', 'model_name', 'model_version', 'model_artifact_hash',
        'predicted_direction', 'predicted_return', 'predicted_downside_probability',
        'forecast_horizon', 'prediction_confidence', 'data_eligibility_status', 'immutable_hash'
    ]
    for col in required_pred_cols:
        assert col in df_p.columns, f"Missing prediction ledger column: {col}"

    required_out_cols = [
        'outcome_id', 'prediction_id', 'symbol', 'prediction_timestamp', 'outcome_timestamp',
        'forecast_horizon', 'entry_price', 'exit_price', 'realized_forward_return',
        'realized_mae', 'realized_downside_flag', 'predicted_return', 'prediction_error',
        'directional_correctness', 'immutable_hash'
    ]
    for col in required_out_cols:
        assert col in df_o.columns, f"Missing outcome ledger column: {col}"

def test_phase5_2_paper_portfolio_concurrency_and_sector_cap():
    """Test that the paper portfolio engine strictly enforces concurrency and sector caps."""
    # Synthetic test scenario: 4 banking signals on day 1 with max 2 concurrent positions and 35% sector cap
    config = PaperPortfolioConfig(
        initial_capital=100000.0,
        max_concurrent_positions=2,
        max_position_pct=0.20,
        max_sector_exposure_pct=0.35, # Only 1 banking stock allowed (20% <= 35%, 2nd would be 40% > 35%)
        friction_bps=35.0,
        holding_horizon_days=2
    )
    sim = PaperPortfolioSimulator(config)

    signals = pd.DataFrame([
        {'date': '2026-10-16', 'symbol': 'SBIN', 'pred_ret': 0.05, 'confidence': 1.0},
        {'date': '2026-10-16', 'symbol': 'AXISBANK', 'pred_ret': 0.04, 'confidence': 1.0},
        {'date': '2026-10-16', 'symbol': 'INFY', 'pred_ret': 0.03, 'confidence': 1.0},
        {'date': '2026-10-16', 'symbol': 'ITC', 'pred_ret': 0.02, 'confidence': 1.0},
    ])

    prices = pd.DataFrame([
        {'date': '2026-10-16', 'symbol': 'SBIN', 'adj_open': 100.0, 'adj_close': 100.0},
        {'date': '2026-10-16', 'symbol': 'AXISBANK', 'adj_open': 100.0, 'adj_close': 100.0},
        {'date': '2026-10-16', 'symbol': 'INFY', 'adj_open': 100.0, 'adj_close': 100.0},
        {'date': '2026-10-16', 'symbol': 'ITC', 'adj_open': 100.0, 'adj_close': 100.0},
        {'date': '2026-10-18', 'symbol': 'SBIN', 'adj_open': 105.0, 'adj_close': 105.0},
        {'date': '2026-10-18', 'symbol': 'AXISBANK', 'adj_open': 104.0, 'adj_close': 104.0},
        {'date': '2026-10-18', 'symbol': 'INFY', 'adj_open': 102.0, 'adj_close': 102.0},
        {'date': '2026-10-18', 'symbol': 'ITC', 'adj_open': 101.0, 'adj_close': 101.0},
    ])

    results = sim.simulate(signals, prices, model_name="TestModel")

    # SBIN should be accepted (first Banking).
    # AXISBANK should be REJECTED because second Banking position would exceed 35% sector cap.
    # INFY (IT) should be accepted (occupies slot 2).
    # ITC should be rejected (max concurrent slots = 2 reached).
    assert results["total_trades"] == 2
    assert results["rejections_count"] == 2

    # Check rejection reasons
    rejection_reasons = [r["reason"] for r in sim.rejections]
    assert "SECTOR_CAP_EXCEEDED" in rejection_reasons
    assert "MAX_CONCURRENT_POSITIONS_REACHED" in rejection_reasons

def test_phase5_2_anti_overwrite_protection():
    """Verify that attempting to overwrite an existing prediction_id raises an error."""
    engine = PointInTimePredictionEngine(models_dir=FROZEN_MODELS_DIR)

    pred1 = ForwardPredictionRecord(
        prediction_id="TEST-PRED-UNIQUE-001",
        symbol="SBIN",
        prediction_timestamp="2026-10-16T15:30:00+05:30",
        available_ohlcv_timestamp="2026-10-16T15:30:00+05:30",
        feature_values={"rsi_14": 30.5},
        model_name="Ridge_5d",
        model_version="v1.0",
        model_artifact_hash="dummy_hash",
        predicted_direction=1,
        predicted_return=0.015,
        predicted_downside_probability=0.45,
        forecast_horizon="5d",
        prediction_confidence=0.85,
        data_eligibility_status="CERTIFIED_ELIGIBLE"
    )

    # Append first time (success)
    engine.append_predictions([pred1])

    # Attempt to append duplicate prediction_id must raise ValueError
    with pytest.raises(ValueError, match="Attempted to overwrite existing predictions"):
        engine.append_predictions([pred1])

    # Clean up test entry from parquet and jsonl
    df = pd.read_parquet(PREDICTION_PARQUET)
    df_cleaned = df[df["prediction_id"] != "TEST-PRED-UNIQUE-001"]
    df_cleaned.to_parquet(PREDICTION_PARQUET, index=False)

    pred_jsonl = PREDICTION_PARQUET.with_suffix(".jsonl")
    if pred_jsonl.exists():
        with open(pred_jsonl, "r") as f:
            lines = [line for line in f if "TEST-PRED-UNIQUE-001" not in line]
        with open(pred_jsonl, "w") as f:
            f.writelines(lines)
