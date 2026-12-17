"""Unit tests for HistGradientBoostingOutcomeModel and Probability Calibration."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.models.hist_gradient_boosting import (
    HistGradientBoostingConfig,
    HistGradientBoostingOutcomeModel,
    MODEL_CLASSES,
)
from ml.models.calibration import (
    ChronologicalProbabilityCalibrator,
    IsotonicProbabilityCalibrator,
    SigmoidProbabilityCalibrator,
)


def test_hist_gradient_boosting_config_validation():
    config = HistGradientBoostingConfig(learning_rate=0.05, max_iter=100)
    assert config.learning_rate == 0.05
    assert config.max_iter == 100

    with pytest.raises(ValueError, match="learning_rate must be positive"):
        HistGradientBoostingConfig(learning_rate=-0.01)

    with pytest.raises(ValueError, match="max_iter must be greater than 0"):
        HistGradientBoostingConfig(max_iter=0)


def test_hist_gradient_boosting_fit_and_predict():
    np.random.seed(42)
    n = 150
    p = 10
    X = np.random.randn(n, p)
    # Add a few NaNs to verify native NaN handling
    X[0, 1] = np.nan
    X[5, 3] = np.nan

    classes = list(MODEL_CLASSES)
    y = np.random.choice(classes, size=n)

    model = HistGradientBoostingOutcomeModel()
    assert not model.is_fitted

    with pytest.raises(RuntimeError, match="must be fitted"):
        model.predict_proba(X)

    model.fit(X, y)
    assert model.is_fitted
    assert model.feature_count == p

    probs = model.predict_proba(X)
    assert isinstance(probs, pd.DataFrame)
    assert list(probs.columns) == classes
    assert len(probs) == n
    assert np.isfinite(probs.to_numpy()).all()
    assert np.allclose(probs.sum(axis=1), 1.0, atol=1e-6)


def test_sigmoid_probability_calibrator():
    np.random.seed(42)
    n = 100
    classes = list(MODEL_CLASSES)
    raw_probs = np.random.dirichlet([1, 1, 1], size=n)
    probs_df = pd.DataFrame(raw_probs, columns=classes)
    y_true = np.random.choice(classes, size=n)

    calibrator = SigmoidProbabilityCalibrator(C=1.0)
    assert not calibrator.is_fitted

    calibrator.fit(probs_df, y_true)
    assert calibrator.is_fitted

    calibrated_df = calibrator.transform(probs_df)
    assert isinstance(calibrated_df, pd.DataFrame)
    assert list(calibrated_df.columns) == classes
    assert len(calibrated_df) == n
    assert np.isfinite(calibrated_df.to_numpy()).all()
    assert np.allclose(calibrated_df.sum(axis=1), 1.0, atol=1e-6)


def test_chronological_probability_calibrator_wrapper():
    classes = list(MODEL_CLASSES)
    probs_df = pd.DataFrame(np.full((30, 3), 1.0 / 3.0), columns=classes)
    y_true = np.array([classes[i % 3] for i in range(30)])

    calibrator_sig = ChronologicalProbabilityCalibrator(method="sigmoid")
    calibrator_sig.fit(probs_df, y_true)
    assert calibrator_sig.is_fitted
    res_sig = calibrator_sig.transform(probs_df)
    assert res_sig.shape == (30, 3)

    calibrator_iso = ChronologicalProbabilityCalibrator(method="isotonic")
    calibrator_iso.fit(probs_df, y_true)
    assert calibrator_iso.is_fitted
    res_iso = calibrator_iso.transform(probs_df)
    assert res_iso.shape == (30, 3)
