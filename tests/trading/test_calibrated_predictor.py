"""Unit tests for CalibratedPredictionService."""

from __future__ import annotations

import pandas as pd
import pytest

from ml.prediction.calibrated_predictor import (
    CalibratedPredictionResult,
    CalibratedPredictionService,
    DEFAULT_CALIBRATED_BUNDLE_PATH,
)


def test_calibrated_prediction_service_loads_and_verifies():
    """Verify that CalibratedPredictionService loads the hash-verified artifact."""
    service = CalibratedPredictionService()
    assert service.is_calibrated is True
    assert service.manifest is not None
    assert service.manifest.model_version == "phase9-logistic-v1"
    assert service.manifest.provenance.calibration_version == "isotonic-v1"
    assert service.manifest.artifact_sha256 == "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"


def test_calibrated_prediction_service_inference():
    """Verify inference yields calibrated probability output."""
    service = CalibratedPredictionService()

    # Create synthetic series
    candles = [
        {
            "open": 100.0 + i * 0.1,
            "high": 101.0 + i * 0.1,
            "low": 99.5 + i * 0.1,
            "close": 100.5 + i * 0.1,
            "volume": 1000 + i * 50,
            "rsi_14": 56.0,
            "vwap": 100.2,
            "ema_9": 100.3,
            "ema_20": 100.0,
            "ema_50": 99.5,
            "atr_14": 1.2,
            "rvol_20": 1.1,
        }
        for i in range(12)
    ]

    result = service.predict("RELIANCE", candles)
    assert isinstance(result, CalibratedPredictionResult)
    assert result.symbol == "RELIANCE"
    assert result.is_calibrated is True
    assert result.probability >= 0.0
    assert result.raw_probability >= 0.0
    assert "LONG_SUCCESS" in result.calibrated_probabilities
    assert "SHORT_SUCCESS" in result.calibrated_probabilities
    assert "NO_EDGE" in result.calibrated_probabilities
    assert round(sum(result.calibrated_probabilities.values()), 4) == 1.0
    assert 0.0 <= result.prediction_uncertainty <= 1.0


def test_calibrated_prediction_service_fails_closed_on_missing_bundle(tmp_path):
    """Verify service fails closed when artifact is missing."""
    fake_path = tmp_path / "non_existent_bundle.pkl"
    service = CalibratedPredictionService(artifact_path=fake_path)

    assert service.is_calibrated is False
    res = service.predict("INFY", [{"close": 100.0}])
    assert res.is_calibrated is False
    assert res.directional_edge == "NO_EDGE"
    assert "Fail-closed" in res.notes[0]
