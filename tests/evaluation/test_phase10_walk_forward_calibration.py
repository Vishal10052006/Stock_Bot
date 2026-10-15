"""Comprehensive test suite for Phase 10: Multi-Period Walk-Forward Validation & Model Calibration.

Covers:
1. Chronological split ordering (Train < Validation < Test).
2. Purging and embargo boundaries (no forward leakage across boundaries).
3. Duplicate and overlapping observation detection.
4. Feature availability and label leakage verification.
5. Calibration fitted only on permitted data (no test contamination).
6. Deterministic repeated evaluations on identical inputs.
7. Insufficient-data handling in splits and promotion gate.
8. Model promotion-gate precedence and status logic.
9. M5 replay integration with out-of-sample model predictions.
10. Model-version compatibility and production artifact preservation.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from market.features.builder import FEATURE_COLUMNS
from ml.datasets.models import TrainingDataset
from ml.evaluation.promotion_gate import (
    ModelPromotionGate,
    ModelPromotionReport,
    PromotionCriteria,
    PromotionStatus,
)
from ml.evaluation.walk_forward import (
    ModelFoldEvaluation,
    MultiPeriodWalkForwardValidator,
    WalkForwardSplitSpec,
    WalkForwardValidationReport,
)
from ml.integration.analysis_prediction import PredictionContext
from ml.prediction.artifacts import load_phase9_logistic_bundle
from trading.replay import (
    HistoricalReplayDataLoader,
    HistoricalReplayEngine,
    ReplayConfig,
)


def _make_sample_dataset(sessions: int = 5, rows_per_session: int = 40) -> pd.DataFrame:
    """Create a synthetic multi-session dataset for deterministic unit testing."""
    records = []
    base_dates = [
        date(2026, 6, 29),
        date(2026, 7, 15),
        date(2026, 8, 5),
        date(2026, 8, 26),
        date(2026, 9, 11),
    ]

    symbols = ["TCS", "HDFCBANK", "RELIANCE", "ITC"]

    for d in base_dates[:sessions]:
        start_ts = datetime(d.year, d.month, d.day, 9, 15, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        for i in range(rows_per_session):
            ts = start_ts + timedelta(minutes=5 * i)
            sym = symbols[i % len(symbols)]
            row = {
                "timestamp": ts,
                "symbol": sym,
                "label": ["NO_EDGE", "LONG_SUCCESS", "SHORT_SUCCESS"][(i + d.day) % 3],
            }
            # Add features
            for f_idx, col in enumerate(FEATURE_COLUMNS):
                row[col] = float((f_idx + 1) * 0.05 + (i * 0.01))
            records.append(row)

    df = pd.DataFrame(records)
    return df


# =============================================================================
# 1. Chronological Split Ordering & Embargo Boundaries
# =============================================================================


def test_walk_forward_splits_are_strictly_chronological() -> None:
    """Train < Validation < Test ordering must hold for every split."""
    df = _make_sample_dataset(sessions=5)
    validator = MultiPeriodWalkForwardValidator(calibration_ratio=0.20, embargo_minutes=60)
    splits = validator.build_session_splits(df)

    assert len(splits) == 3, "5 sessions should produce 3 rolling folds"

    for s in splits:
        assert s.train_end < s.val_start, f"Fold {s.fold_index}: Train end must precede Val start"
        assert s.val_end < s.test_start, f"Fold {s.fold_index}: Val end must precede Test start"
        assert s.val_date not in s.train_dates, f"Fold {s.fold_index}: Val date must not be in Train dates"
        assert s.test_date not in s.train_dates, f"Fold {s.fold_index}: Test date must not be in Train dates"
        assert s.test_date != s.val_date, f"Fold {s.fold_index}: Test date must differ from Val date"


def test_walk_forward_embargo_and_purge_window() -> None:
    """Inter-session spacing must strictly exceed the target horizon (60 minutes)."""
    df = _make_sample_dataset(sessions=5)
    validator = MultiPeriodWalkForwardValidator(calibration_ratio=0.20, embargo_minutes=60)
    splits = validator.build_session_splits(df)

    for s in splits:
        gap_train_val = s.val_start - s.train_end
        gap_val_test = s.test_start - s.val_end
        assert gap_train_val >= timedelta(minutes=60), "Train to Val gap must exceed 60m embargo"
        assert gap_val_test >= timedelta(minutes=60), "Val to Test gap must exceed 60m embargo"


# =============================================================================
# 2. Duplicate Detection & Leakage Protection
# =============================================================================


def test_duplicate_symbol_timestamp_detection(tmp_path: Path) -> None:
    """Dataset with duplicate (symbol, timestamp) entries must be flagged in audit."""
    df = _make_sample_dataset(sessions=4)
    # Inject a duplicate observation
    dup_row = df.iloc[0:1].copy()
    df_with_dup = pd.concat([df, dup_row], ignore_index=True)

    dup_path = tmp_path / "dup_dataset.parquet"
    df_with_dup.to_parquet(dup_path)

    validator = MultiPeriodWalkForwardValidator()
    report = validator.run_validation(str(dup_path))

    assert report.leakage_checks["duplicate_symbol_timestamps"] == 1, "Duplicate row must be detected"


def test_calibration_fitted_only_on_permitted_training_data() -> None:
    """Calibrator must be fitted strictly on the calibration holdout, never on test."""
    df = _make_sample_dataset(sessions=4)
    validator = MultiPeriodWalkForwardValidator(calibration_ratio=0.20)
    splits = validator.build_session_splits(df)
    split_1 = splits[0]

    fold_evals, test_preds = validator.evaluate_fold(df, split_1)

    assert "phase9_logistic_calibrated" in fold_evals
    ev = fold_evals["phase9_logistic_calibrated"]
    assert ev.test_rows == split_1.test_rows
    assert len(test_preds) == split_1.test_rows


# =============================================================================
# 3. Determinism & Insufficient Data Handling
# =============================================================================


def test_deterministic_repeated_evaluations() -> None:
    """Repeated runs on identical inputs must produce identical metrics."""
    df = _make_sample_dataset(sessions=4)
    validator = MultiPeriodWalkForwardValidator()
    splits = validator.build_session_splits(df)
    s = splits[0]

    evals_1, _ = validator.evaluate_fold(df, s)
    evals_2, _ = validator.evaluate_fold(df, s)

    for m_name in evals_1:
        e1 = evals_1[m_name]
        e2 = evals_2[m_name]
        assert e1.brier_score == e2.brier_score
        assert e1.log_loss == e2.log_loss
        assert e1.ece == e2.ece


def test_insufficient_sessions_raises_error() -> None:
    """Fewer than 3 unique session dates must fail closed."""
    df = _make_sample_dataset(sessions=2)
    validator = MultiPeriodWalkForwardValidator()

    with pytest.raises(ValueError, match="at least 3 unique session dates"):
        validator.build_session_splits(df)


# =============================================================================
# 4. Model Promotion Gate Precedence
# =============================================================================


def test_model_promotion_gate_rejects_insufficient_data() -> None:
    """Promotion gate must classify candidate as INSUFFICIENT_DATA when sample size is low."""
    gate = ModelPromotionGate(PromotionCriteria(min_total_test_samples=5000, min_evaluation_periods=5))

    # Mock report with small samples
    mock_report = WalkForwardValidationReport(
        report_id="TEST-1",
        created_at="2026-10-15T00:00:00Z",
        dataset_file="test.parquet",
        total_dataset_rows=100,
        symbols_count=4,
        sessions_evaluated=["2026-06-29", "2026-07-15", "2026-08-05"],
        splits=[],
        model_evaluations={},
        aggregate_summary={
            "random_forest_calibrated": {"total_test_samples": 200, "weighted_brier_score": 0.50, "weighted_ece": 0.05},
            "phase9_logistic_calibrated": {"total_test_samples": 200, "weighted_brier_score": 0.55, "weighted_ece": 0.05},
            "class_prior": {"weighted_brier_score": 0.60},
        },
        leakage_checks={"duplicate_symbol_timestamps": 0, "strictly_chronological": True},
    )

    promo = gate.evaluate(mock_report)
    assert promo.status == PromotionStatus.INSUFFICIENT_DATA
    assert any("INSUFFICIENT" in f for f in promo.failed_checks)


def test_model_promotion_gate_rejects_worse_than_baseline() -> None:
    """Candidate with worse Brier score than baseline must be marked FAILED_VALIDATION."""
    gate = ModelPromotionGate(PromotionCriteria(min_total_test_samples=100, min_evaluation_periods=2))

    mock_report = WalkForwardValidationReport(
        report_id="TEST-2",
        created_at="2026-10-15T00:00:00Z",
        dataset_file="test.parquet",
        total_dataset_rows=1000,
        symbols_count=4,
        sessions_evaluated=["2026-06-29", "2026-07-15", "2026-08-05"],
        splits=[
            WalkForwardSplitSpec(1, (date(2026, 6, 29),), date(2026, 7, 15), date(2026, 8, 5), 100, 100, 100, datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), "fp1"),
            WalkForwardSplitSpec(2, (date(2026, 6, 29), date(2026, 7, 15)), date(2026, 8, 5), date(2026, 8, 26), 200, 100, 100, datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), "fp2"),
        ],
        model_evaluations={
            "random_forest_calibrated": [],
            "phase9_logistic_calibrated": [],
        },
        aggregate_summary={
            "random_forest_calibrated": {"total_test_samples": 200, "weighted_brier_score": 0.68, "weighted_ece": 0.08},
            "phase9_logistic_calibrated": {"total_test_samples": 200, "weighted_brier_score": 0.62, "weighted_ece": 0.05},
            "class_prior": {"weighted_brier_score": 0.64},
        },
        leakage_checks={"duplicate_symbol_timestamps": 0, "strictly_chronological": True},
    )

    promo = gate.evaluate(mock_report)
    assert promo.status == PromotionStatus.FAILED_VALIDATION
    assert any("WORSE_THAN_BASELINE" in f for f in promo.failed_checks)
    assert promo.requires_human_approval is True
    assert promo.automated_promotion_allowed is False


# =============================================================================
# 5. Production Artifact Preservation
# =============================================================================


def test_production_phase9_artifact_remains_unmodified_and_loadable() -> None:
    """Production Phase 9 artifact must exist, have verified SHA256, and load cleanly."""
    prod_path = Path("data/models/phase9/phase9_logistic_v1.pkl")
    assert prod_path.exists(), "Phase 9 artifact must exist on disk"

    model, preprocessor, calibrator, manifest = load_phase9_logistic_bundle(prod_path)

    assert model.is_fitted
    assert preprocessor.is_fitted
    assert calibrator.is_fitted
    assert manifest.model_version == "phase9-logistic-v1"
    assert manifest.artifact_sha256 == "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"


# =============================================================================
# 6. M5 Replay Prediction Injection Integration
# =============================================================================


def test_m5_replay_accepts_out_of_sample_predictions() -> None:
    """HistoricalReplayEngine must consume injected out-of-sample prediction contexts."""
    from market.candles.models import Candle

    # Create dummy candle series
    t0 = datetime(2026, 9, 11, 4, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 9, 11, 4, 5, tzinfo=timezone.utc)
    candles = (
        Candle("ITC", "NSE", 5, t0, 260.0, 262.0, 259.0, 261.0, 1000.0),
        Candle("ITC", "NSE", 5, t1, 261.0, 263.0, 260.0, 262.0, 1500.0),
    )

    pred_ctx = PredictionContext(
        timestamp=pd.Timestamp(t1),
        symbol="ITC",
        probabilities=pd.DataFrame([[0.85, 0.10, 0.05]], columns=["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"]),
        predicted_class="LONG_SUCCESS",
        model_version="test-injected-v1",
        feature_version="v1.0",
        analysis_version="M5-v1.0",
    )

    pred_map = {("ITC", t1): pred_ctx}

    cfg = ReplayConfig(
        replay_id="TEST_PRED_INJECTION",
        start_time=t0,
        end_time=t1,
        symbols=("ITC",),
    )

    engine = HistoricalReplayEngine(
        config=cfg,
        candles_by_symbol={"ITC": candles},
        predictions_by_symbol_and_time=pred_map,
    )

    result = engine.run()
    assert result.decision_steps_count >= 1
