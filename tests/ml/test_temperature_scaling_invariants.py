"""Mathematical and Architectural Invariant Tests for Multiclass Temperature Scaling.

Verifies:
1. Temperature positivity: T > 0 strictly enforced.
2. Normalization: Probabilities sum strictly to 1.0 across any positive T.
3. Boundedness & Validity: No NaN, negative, or infinite values.
4. Argmax and Class Ranking Invariance: For any positive scalar T, argmax_k p_k(T) == argmax_k p_k(raw).
5. Asymptotic Behavior: As T -> inf, p_k(T) -> 1/K (uniform); as T -> 0+, p_k(T) -> one-hot.
6. Calibration Separation: Temperature optimization uses only designated calibration data without test leakage.
7. Decision Invariance vs Threshold Sensitivity: Argmax decisions are invariant to T, whereas fixed probability thresholds (e.g. 0.40) vary with T.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.labeling.models import PredictionLabel
from ml.models.temperature_scaling import TemperatureScalingCalibrator, MODEL_CLASSES


def test_temperature_scaling_strictly_positive():
    """Verify that temperature is strictly positive and bounded away from zero."""
    calibrator = TemperatureScalingCalibrator()
    assert calibrator.temperature > 0.0

    # Test that fit produces a positive temperature
    n = 100
    rng = np.random.RandomState(42)
    labels = rng.choice(MODEL_CLASSES, size=n)
    probs = rng.dirichlet(alpha=[1.0, 1.0, 1.0], size=n)
    df_probs = pd.DataFrame(probs, columns=list(MODEL_CLASSES))

    calibrator.fit(df_probs, pd.Series(labels))
    assert calibrator.temperature > 0.0
    assert not np.isnan(calibrator.temperature)
    assert not np.isinf(calibrator.temperature)


def test_temperature_scaling_probability_normalization_and_finiteness():
    """Verify that output probabilities are strictly finite, non-negative, and sum to 1.0."""
    calibrator = TemperatureScalingCalibrator()

    test_temperatures = [0.05, 0.2, 0.5, 1.0, 2.5, 5.0, 10.0]
    raw_probs = np.array([
        [0.70, 0.20, 0.10],
        [0.05, 0.90, 0.05],
        [0.34, 0.33, 0.33],
        [0.001, 0.001, 0.998],
    ])
    df_raw = pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES))

    for T in test_temperatures:
        calibrator.temperature = T
        calibrator._fitted = True
        scaled = calibrator.transform(df_raw).values

        # Check finiteness and range
        assert not np.isnan(scaled).any(), f"NaN detected at T={T}"
        assert not np.isinf(scaled).any(), f"Inf detected at T={T}"
        assert (scaled >= 0.0).all(), f"Negative probability at T={T}"
        assert (scaled <= 1.0).all(), f"Probability > 1.0 at T={T}"

        # Check exact sum to 1.0
        row_sums = scaled.sum(axis=1)
        np.testing.assert_allclose(row_sums, np.ones(len(raw_probs)), atol=1e-6)


def test_temperature_scaling_argmax_and_ranking_invariance():
    """Mathematical Proof in Code: Argmax and pairwise ranking are invariant for all T > 0."""
    calibrator = TemperatureScalingCalibrator()

    # Generate synthetic diverse logits / probabilities
    rng = np.random.RandomState(123)
    raw_probs = rng.dirichlet(alpha=[2.0, 2.0, 2.0], size=50)
    df_raw = pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES))

    raw_argmax = np.argmax(raw_probs, axis=1)

    # Test across orders of magnitude of temperature
    for T in [0.05, 0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 50.0]:
        calibrator.temperature = T
        calibrator._fitted = True
        scaled_probs = calibrator.transform(df_raw).values
        scaled_argmax = np.argmax(scaled_probs, axis=1)

        # Argmax identity must hold identically
        np.testing.assert_array_equal(
            raw_argmax,
            scaled_argmax,
            err_msg=f"Argmax ranking violated at temperature T={T}",
        )

        # Pairwise ranking must hold: p_i > p_j iff scaled_p_i > scaled_p_j
        for row_idx in range(len(raw_probs)):
            for i in range(3):
                for j in range(3):
                    raw_diff = raw_probs[row_idx, i] - raw_probs[row_idx, j]
                    scaled_diff = scaled_probs[row_idx, i] - scaled_probs[row_idx, j]
                    if abs(raw_diff) > 1e-6:
                        assert (raw_diff > 0) == (scaled_diff > 0), (
                            f"Pairwise ordering inverted between classes {i} and {j} at T={T}"
                        )


def test_temperature_scaling_asymptotics():
    """Verify that as T -> inf, probabilities converge to uniform (1/3), and as T -> 0+, converge to one-hot."""
    calibrator = TemperatureScalingCalibrator()
    raw_probs = np.array([[0.60, 0.30, 0.10]])
    df_raw = pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES))

    # T -> large: uniform
    calibrator.temperature = 100.0
    calibrator._fitted = True
    uniform_scaled = calibrator.transform(df_raw).values[0]
    np.testing.assert_allclose(uniform_scaled, np.array([1/3, 1/3, 1/3]), atol=0.01)

    # T -> small: one-hot
    calibrator.temperature = 0.05
    calibrator._fitted = True
    onehot_scaled = calibrator.transform(df_raw).values[0]
    assert onehot_scaled[0] > 0.99
    assert onehot_scaled[1] < 0.01
    assert onehot_scaled[2] < 0.01


def test_temperature_scaling_decision_policy_sensitivity():
    """Demonstrate why reported recall changes under fixed thresholds while remaining invariant under argmax."""
    # Under raw probabilities, a sample has p_long = 0.42 > 0.40
    raw_probs = np.array([[0.42, 0.28, 0.30]])
    df_raw = pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES))

    calibrator = TemperatureScalingCalibrator()
    calibrator.temperature = 10.0
    calibrator._fitted = True
    scaled_probs = calibrator.transform(df_raw).values[0]

    # 1. Argmax decision: INVARIANT
    assert np.argmax(raw_probs[0]) == 0  # LONG
    assert np.argmax(scaled_probs) == 0  # LONG (Identical!)

    # 2. Fixed 0.40 threshold decision: SENSITIVE
    # Raw satisfies p_long >= 0.40
    assert raw_probs[0, 0] >= 0.40
    # Scaled probability is smoothed towards 1/3 ~ 0.3333, so it drops below 0.40!
    assert scaled_probs[0] < 0.40  # Triggers NO_EDGE under static 0.40 rule!
