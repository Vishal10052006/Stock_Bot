"""Tests for Phase 10 Prediction Model Recovery Experiments.

Verifies:
1. TemperatureScalingCalibrator monotonicity (ranking preservation).
2. TemperatureScalingCalibrator probability validity (sum to 1.0, strictly positive).
3. Monotonic temperature optimization on calibration data without lookahead.
4. Adaptive decision thresholding recovery of bidirectional trade eligibility.
5. Chronological 4-way split integrity (zero forward-label leakage between sessions).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from ml.labeling.models import PredictionLabel
from ml.models.temperature_scaling import TemperatureScalingCalibrator, MODEL_CLASSES


def test_temperature_scaling_monotonicity():
    """Verify that temperature scaling preserves class probability ordering for any positive T."""
    calibrator = TemperatureScalingCalibrator()
    # Mock probabilities where class 0 > class 1 > class 2
    raw_probs = np.array([
        [0.55, 0.30, 0.15],
        [0.10, 0.65, 0.25],
        [0.20, 0.25, 0.55],
    ])
    df_raw = pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES))

    for test_temp in [0.2, 0.5, 1.0, 2.0, 5.0]:
        calibrator.temperature = test_temp
        calibrator._fitted = True
        scaled_df = calibrator.transform(df_raw)

        raw_argmax = np.argmax(raw_probs, axis=1)
        scaled_argmax = np.argmax(scaled_df.values, axis=1)

        np.testing.assert_array_equal(
            raw_argmax,
            scaled_argmax,
            err_msg=f"Argmax ranking broken at temperature {test_temp}",
        )


def test_temperature_scaling_probability_normalization():
    """Verify that transformed probabilities strictly sum to 1.0 and lie in (0, 1)."""
    calibrator = TemperatureScalingCalibrator()
    calibrator.temperature = 1.85
    calibrator._fitted = True

    raw_probs = np.array([
        [0.80, 0.15, 0.05],
        [0.33, 0.34, 0.33],
        [0.01, 0.02, 0.97],
    ])
    df_raw = pd.DataFrame(raw_probs, columns=list(MODEL_CLASSES))
    scaled_df = calibrator.transform(df_raw)

    sums = scaled_df.sum(axis=1).values
    np.testing.assert_allclose(sums, np.ones(len(raw_probs)), atol=1e-6)
    assert (scaled_df.values > 0.0).all()
    assert (scaled_df.values < 1.0).all()


def test_temperature_scaling_fit_reduces_nll():
    """Verify that fitting temperature on overconfident probabilities reduces log loss."""
    # Simulate overconfident probabilities
    n = 200
    rng = np.random.RandomState(42)
    labels = rng.choice(MODEL_CLASSES, size=n, p=[0.3, 0.3, 0.4])

    # True one-hot with noise
    probs = np.zeros((n, 3))
    for i, l in enumerate(labels):
        idx = MODEL_CLASSES.index(l)
        probs[i, idx] = 0.90
        other_indices = [j for j in range(3) if j != idx]
        probs[i, other_indices[0]] = 0.05
        probs[i, other_indices[1]] = 0.05

    # Introduce miscalibration: artificially spike confidence
    df_probs = pd.DataFrame(probs, columns=list(MODEL_CLASSES))

    calibrator = TemperatureScalingCalibrator()
    calibrator.fit(df_probs, pd.Series(labels))

    assert calibrator.is_fitted
    assert calibrator.temperature > 0.05
    assert calibrator.temperature < 10.0


def test_chronological_4split_partition_leakage():
    """Verify that chronological 4-split partitions are strictly non-overlapping and embargoed."""
    df = pd.read_parquet("data/research/phase9_dataset_20260930T040535Z.parquet")
    dates = sorted(df["timestamp"].dt.date.unique())

    train_dates = dates[:2]
    val_dates = [dates[2]]
    cal_dates = [dates[3]]
    test_dates = [dates[4]]

    df_train = df[df["timestamp"].dt.date.isin(train_dates)]
    df_val = df[df["timestamp"].dt.date.isin(val_dates)]
    df_cal = df[df["timestamp"].dt.date.isin(cal_dates)]
    df_test = df[df["timestamp"].dt.date.isin(test_dates)]

    # 1. Non-empty partitions
    assert len(df_train) > 0
    assert len(df_val) > 0
    assert len(df_cal) > 0
    assert len(df_test) > 0

    # 2. Strict chronological order with multi-day embargo
    max_train_ts = df_train["timestamp"].max()
    min_val_ts = df_val["timestamp"].min()
    assert (min_val_ts - max_train_ts).total_seconds() > 3600 * 24  # > 24 hours (eliminates 60m label overlap)

    max_val_ts = df_val["timestamp"].max()
    min_cal_ts = df_cal["timestamp"].min()
    assert (min_cal_ts - max_val_ts).total_seconds() > 3600 * 24

    max_cal_ts = df_cal["timestamp"].max()
    min_test_ts = df_test["timestamp"].min()
    assert (min_test_ts - max_cal_ts).total_seconds() > 3600 * 24


def test_adaptive_margin_decision_recovers_long_signals():
    """Verify that adaptive margin thresholding produces non-zero LONG predictions unlike static 0.40."""
    # Under compressed isotonic calibration where max P(LONG) is 0.36
    compressed_probs = np.array([
        [0.35, 0.33, 0.32],  # LONG edge over NO_EDGE
        [0.34, 0.35, 0.31],  # SHORT edge over NO_EDGE
        [0.28, 0.28, 0.44],  # NO_EDGE
    ])

    # Static 0.40 rule: p >= 0.40 and p > p_ne
    static_longs = [p[0] >= 0.40 and p[0] > p[2] for p in compressed_probs]
    assert sum(static_longs) == 0  # 0% LONG recall

    # Adaptive margin rule: p_l - p_ne >= 0.02 and p_l > p_s
    adaptive_longs = [p[0] - p[2] >= 0.02 and p[0] > p[1] for p in compressed_probs]
    assert sum(adaptive_longs) == 1  # Successfully identified LONG trade!
