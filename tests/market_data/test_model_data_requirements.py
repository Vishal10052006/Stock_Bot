"""Tests for Model-Specific Historical Data Requirements and Readiness Validation.

Verifies:
1. Canonical contracts: ModelDataRequirements, ModelReadinessResult, ModelReadinessStatus.
2. Registry coverage: All 9 models and visual profiles registered with evidence-based lookback.
3. Fail-closed behavior: INSUFFICIENT_HISTORY, WARMUP_INCOMPLETE, DATA_STALE, DATA_GAP_DETECTED.
4. Model inference fail-closed integration with predict_from_analysis.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from intelligence.analysis.contracts import AnalysisInput
from intelligence.analysis.engine import AnalysisEngine
from market.data.model_requirements import (
    MODEL_DATA_REGISTRY,
    ModelDataRequirements,
    ModelReadinessResult,
    ModelReadinessStatus,
)
from ml.integration.analysis_prediction import predict_from_analysis
from ml.models.logistic import LogisticOutcomeModel
from ml.preprocessing.models import BOOLEAN_FEATURES, NUMERIC_FEATURES
from ml.preprocessing.pipeline import FeaturePreprocessor


def _training_frame(rows: int = 12) -> tuple[pd.DataFrame, pd.Series]:
    data: dict[str, list[object]] = {}
    for index, column in enumerate(NUMERIC_FEATURES):
        data[column] = [float(index + row + 1) / 100.0 for row in range(rows)]
    for index, column in enumerate(sorted(BOOLEAN_FEATURES)):
        data[column] = [bool((index + row) % 2) for row in range(rows)]

    labels = pd.Series(
        ["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"] * (rows // 3)
        + ["LONG_SUCCESS"] * (rows % 3),
        name="label",
    )
    return pd.DataFrame(data), labels


def test_registry_contains_all_core_models():
    """Verify registry has all core models and analysis engines."""
    reqs = {m.model_id: m for m in MODEL_DATA_REGISTRY.list_all()}
    expected_models = [
        "prediction_engine",
        "feature_engine",
        "indicator_engine",
        "strategy_engine",
        "regime_engine",
        "signal_quality_engine",
        "risk_engine",
        "screen_observer",
        "chart_5m",
    ]
    for model_id in expected_models:
        assert model_id in reqs, f"Model {model_id} missing from requirements registry"
        m = reqs[model_id]
        assert m.minimum_history_bars > 0
        assert m.warmup_bars >= m.minimum_history_bars
        assert m.preferred_history_bars >= m.warmup_bars
        assert m.maximum_history_bars >= m.preferred_history_bars


def test_prediction_engine_lookback_specification():
    """Verify prediction engine requirements: min 50 bars (EMA 50), warmup 75 bars (1 full NSE session)."""
    p = MODEL_DATA_REGISTRY.get("prediction_engine")
    assert p is not None
    assert "5m" in p.required_timeframes
    assert p.minimum_history_bars == 50
    assert p.warmup_bars == 75
    assert p.preferred_history_bars == 375
    assert p.maximum_history_bars == 2250


def test_validate_model_readiness_ready():
    """Test normal READY state when data is fresh, complete, and sufficient."""
    res = MODEL_DATA_REGISTRY.validate_readiness(
        model_id="prediction_engine",
        available_bars=100,
        timeframe="5m",
        data_age_seconds=60.0,
        missing_bar_count=0,
    )
    assert res.status == ModelReadinessStatus.READY
    assert res.is_ready is True
    assert res.available_bars == 100
    assert res.required_bars == 50


def test_validate_model_readiness_insufficient_history():
    """Test fail-closed when available bars are below minimum_history_bars."""
    res = MODEL_DATA_REGISTRY.validate_readiness(
        model_id="prediction_engine",
        available_bars=35,
        timeframe="5m",
        data_age_seconds=60.0,
        missing_bar_count=0,
    )
    assert res.status == ModelReadinessStatus.INSUFFICIENT_HISTORY
    assert res.is_ready is False
    assert "35 bars available < 50 required" in res.message


def test_validate_model_readiness_warmup_incomplete():
    """Test WARMUP_INCOMPLETE when bars >= min_required but < warmup_bars."""
    res = MODEL_DATA_REGISTRY.validate_readiness(
        model_id="prediction_engine",
        available_bars=60,
        timeframe="5m",
        data_age_seconds=60.0,
        missing_bar_count=0,
    )
    assert res.status == ModelReadinessStatus.WARMUP_INCOMPLETE
    assert res.is_ready is False  # fail-closed during warm-up phase
    assert "Warm-up incomplete: 60 bars < 75 warm-up bars required" in res.message


def test_validate_model_readiness_data_stale():
    """Test DATA_STALE when newest bar age exceeds max allowed latency."""
    res = MODEL_DATA_REGISTRY.validate_readiness(
        model_id="prediction_engine",
        available_bars=100,
        timeframe="5m",
        data_age_seconds=3600.0,  # 1 hour stale
        max_staleness_seconds=900.0,
        missing_bar_count=0,
    )
    assert res.status == ModelReadinessStatus.DATA_STALE
    assert res.is_ready is False
    assert "stale" in res.message.lower()


def test_validate_model_readiness_gap_detected():
    """Test DATA_GAP_DETECTED when missing_bar_count drops data completeness below minimum."""
    res = MODEL_DATA_REGISTRY.validate_readiness(
        model_id="prediction_engine",
        available_bars=100,
        timeframe="5m",
        data_age_seconds=60.0,
        missing_bar_count=30,  # 30% gap
    )
    assert res.status == ModelReadinessStatus.DATA_GAP_DETECTED
    assert res.is_ready is False


def test_predict_from_analysis_fail_closed_on_insufficient_history():
    """Verify ml.integration.analysis_prediction fails closed if available_history_bars < 50."""
    X_train, y_train = _training_frame()
    preprocessor = FeaturePreprocessor()
    X_transformed = preprocessor.fit_transform(X_train)

    model = LogisticOutcomeModel()
    model.fit(X_transformed, y_train)

    features = {
        column: (True if column in BOOLEAN_FEATURES else float(X_train.iloc[-1][column]))
        for column in X_train.columns
    }

    analysis = AnalysisEngine().analyze(
        AnalysisInput(
            timestamp=pd.Timestamp("2026-09-20 10:25:00+05:30"),
            symbol="RELIANCE",
            features=features,
            data_version="market-test-v1",
            feature_version="v1.0",
        )
    )

    # Calling with available_history_bars = 20 should fail closed with ValueError
    with pytest.raises(ValueError, match="INSUFFICIENT_HISTORY"):
        predict_from_analysis(
            analysis,
            model=model,
            preprocessor=preprocessor,
            available_history_bars=20,
        )

    # Calling with available_history_bars = 75 should succeed
    prediction = predict_from_analysis(
        analysis,
        model=model,
        preprocessor=preprocessor,
        available_history_bars=75,
    )
    assert prediction.symbol == "RELIANCE"
    assert prediction.predicted_class in {"LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"}


def test_validate_model_readiness_upstox_v3_permitted():
    """Verify that 'Upstox V3' and normalized Upstox sources are permitted across models."""
    from market.data.model_requirements import MODEL_DATA_REGISTRY, ModelReadinessStatus

    for model in MODEL_DATA_REGISTRY.list_all():
        req_tf = model.required_timeframes[0]
        res = MODEL_DATA_REGISTRY.validate_readiness(
            model.model_id,
            available_bars=model.preferred_history_bars,
            timeframe=req_tf,
            data_source="Upstox V3",
        )
        assert res.status != ModelReadinessStatus.INVALID_DATA, f"{model.model_id} failed with {res.message}"
        assert "not permitted" not in res.message

