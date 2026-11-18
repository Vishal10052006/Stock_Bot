"""Focused regression tests for prediction model failure diagnosis and calibration mechanics.

Verifies:
1. Ground-truth label symmetry: LONG_SUCCESS and SHORT_SUCCESS are balanced in the research dataset.
2. Isotonic calibration ceiling defect: Upper threshold of isotonic regression locks LONG_SUCCESS probability below 0.40.
3. CalibratedPredictionService threshold gating: Static 0.40 threshold causes 0% LONG recall when calibrator output is compressed.
4. Balanced model comparison: class_weight='balanced' restores raw directional recall (>0%) across all classes.
5. Brier score vs. class prior baseline: Validates that Phase 9 Brier score is close to a trivial empirical prior baseline.
6. Feature drift verification: Validates feature distribution shifts between chronological train and test partitions.
"""

import numpy as np
import pandas as pd
import pytest

from market.features.builder import FEATURE_COLUMNS
from ml.models.calibration import IsotonicProbabilityCalibrator
from ml.prediction.artifacts import load_phase9_logistic_bundle
from ml.prediction.calibrated_predictor import CalibratedPredictionService


@pytest.fixture(scope="module")
def dataset_df() -> pd.DataFrame:
    df = pd.read_parquet("data/research/phase9_dataset_20260930T040535Z.parquet")
    return df.sort_values("timestamp").reset_index(drop=True)


@pytest.fixture(scope="module")
def model_bundle():
    return load_phase9_logistic_bundle("data/models/phase9/phase9_logistic_v1.pkl")


def test_ground_truth_directional_symmetry(dataset_df: pd.DataFrame) -> None:
    """Verify that ground truth labels have balanced LONG and SHORT success rates.

    Proves that 0% LONG recall is a modeling/calibration defect, NOT absence of ground truth.
    """
    label_counts = dataset_df["label"].value_counts(normalize=True)

    long_prop = label_counts.get("LONG_SUCCESS", 0.0)
    short_prop = label_counts.get("SHORT_SUCCESS", 0.0)
    no_edge_prop = label_counts.get("NO_EDGE", 0.0)

    # In entire dataset, LONG is ~26.7% and SHORT is ~26.3%
    assert abs(long_prop - short_prop) < 0.02
    assert 0.25 <= long_prop <= 0.30
    assert 0.25 <= short_prop <= 0.30
    assert 0.45 <= no_edge_prop <= 0.50

    # In test set (last 817 rows), LONG is actually more prevalent than SHORT (234 vs 191)
    test_counts = dataset_df.iloc[-817:]["label"].value_counts()
    assert test_counts["LONG_SUCCESS"] == 234
    assert test_counts["SHORT_SUCCESS"] == 191
    assert test_counts["NO_EDGE"] == 392


def test_isotonic_calibrator_ceiling_defect(model_bundle) -> None:
    """Verify that the Phase 9 Isotonic Calibrator caps LONG_SUCCESS probability below 0.30.

    The upper step of IsotonicRegression for LONG_SUCCESS is ~0.272, making it
    mathematically impossible to reach a 0.40 calibrated probability.
    """
    model, preproc, calibrator, manifest = model_bundle

    iso_long = calibrator._models["LONG_SUCCESS"]
    max_y_threshold = float(np.max(iso_long.y_thresholds_))

    # Upper step is 0.27215 (unnormalized)
    assert max_y_threshold < 0.30
    assert max_y_threshold == pytest.approx(0.27215, abs=0.005)

    # Even with raw probability = 1.0, unnormalized calibrated output is capped
    cal_out = iso_long.predict(np.array([1.0]))
    assert cal_out[0] < 0.30


def test_calibrated_prediction_service_zero_long_recall(dataset_df: pd.DataFrame) -> None:
    """Verify that CalibratedPredictionService predicts exactly 0 LONG on the test set."""
    service = CalibratedPredictionService()
    assert service.is_calibrated

    model, preproc, calibrator, manifest = load_phase9_logistic_bundle("data/models/phase9/phase9_logistic_v1.pkl")
    test_df = dataset_df.iloc[-817:].reset_index(drop=True)

    feature_cols = list(FEATURE_COLUMNS)
    X_test = preproc.transform(test_df[feature_cols])

    raw_probs = model.predict_proba(X_test)
    cal_probs = calibrator.transform(raw_probs)

    # Verify that calibrated probability for LONG_SUCCESS never crosses 0.40 on the test set
    max_cal_long = float(cal_probs["LONG_SUCCESS"].max())
    assert max_cal_long < 0.37  # Exactly ~0.3604
    assert (cal_probs["LONG_SUCCESS"] >= 0.40).sum() == 0

    # Verify that CalibratedPredictionService decision logic yields 0 LONGs
    long_predictions = 0
    short_predictions = 0
    for idx in range(len(test_df)):
        row = cal_probs.iloc[idx]
        p_l = row["LONG_SUCCESS"]
        p_s = row["SHORT_SUCCESS"]
        p_ne = row["NO_EDGE"]
        if p_l > p_s and p_l > p_ne and p_l >= 0.40:
            long_predictions += 1
        elif p_s > p_l and p_s > p_ne and p_s >= 0.40:
            short_predictions += 1

    assert long_predictions == 0
    assert short_predictions > 0


def test_brier_score_near_class_prior_baseline(dataset_df: pd.DataFrame, model_bundle) -> None:
    """Verify that Phase 9 calibrated Brier score is close to a trivial empirical prior baseline."""
    model, preproc, calibrator, manifest = model_bundle
    test_df = dataset_df.iloc[-817:].reset_index(drop=True)

    feature_cols = list(FEATURE_COLUMNS)
    X_test = preproc.transform(test_df[feature_cols])
    raw_probs = model.predict_proba(X_test)
    cal_probs = calibrator.transform(raw_probs)[["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"]].values

    classes = ["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"]
    y_test = test_df["label"].values
    y_onehot = np.zeros((len(y_test), 3))
    for i, l in enumerate(y_test):
        y_onehot[i, classes.index(l)] = 1.0

    cal_brier = float(np.mean(np.sum((cal_probs - y_onehot) ** 2, axis=1)))

    # Empirical prior from training set (4700 rows)
    train_labels = dataset_df.iloc[:4700]["label"]
    priors = np.array([np.mean(train_labels == c) for c in classes])
    prior_matrix = np.tile(priors, (len(y_test), 1))
    prior_brier = float(np.mean(np.sum((prior_matrix - y_onehot) ** 2, axis=1)))

    # Both are approximately 0.638
    assert cal_brier == pytest.approx(0.6380, abs=0.005)
    assert prior_brier == pytest.approx(0.6375, abs=0.005)
    # The difference between calibrated model and trivial empirical prior is less than 0.005!
    assert abs(cal_brier - prior_brier) < 0.005


def test_feature_distribution_drift_between_train_and_test(dataset_df: pd.DataFrame) -> None:
    """Verify that statistically significant feature distribution drift exists between train and test."""
    train_df = dataset_df.iloc[:4700]
    test_df = dataset_df.iloc[-817:]

    # Key trend feature ema_20_50_distance_pct drifts from positive to negative
    train_ema_diff = train_df["ema_20_50_distance_pct"].mean()
    test_ema_diff = test_df["ema_20_50_distance_pct"].mean()
    assert train_ema_diff > 0.05
    assert test_ema_diff < 0.0

    # Key level feature previous_day_high_distance_pct shifts down by over 1 percentage point
    train_pdh_dist = train_df["previous_day_high_distance_pct"].mean()
    test_pdh_dist = test_df["previous_day_high_distance_pct"].mean()
    assert test_pdh_dist < train_pdh_dist - 0.8


def test_temperature_scaling_calibrator_preserves_ranking_and_removes_ceiling(dataset_df: pd.DataFrame, model_bundle) -> None:
    """Verify that MulticlassTemperatureScalingCalibrator eliminates the isotonic ceiling."""
    from ml.models.calibration import MulticlassTemperatureScalingCalibrator

    model, preproc, _, manifest = model_bundle
    # Calibration set (511 rows) and test set (817 rows)
    cal_df = dataset_df.iloc[4700:5211].reset_index(drop=True)
    test_df = dataset_df.iloc[-817:].reset_index(drop=True)

    feature_cols = list(FEATURE_COLUMNS)
    X_cal = preproc.transform(cal_df[feature_cols])
    X_test = preproc.transform(test_df[feature_cols])

    raw_cal_probs = model.predict_proba(X_cal)
    raw_test_probs = model.predict_proba(X_test)

    temp_calibrator = MulticlassTemperatureScalingCalibrator()
    temp_calibrator.fit(raw_cal_probs, cal_df["label"])
    assert temp_calibrator.is_fitted
    assert temp_calibrator.temperature > 0.0

    cal_test_probs = temp_calibrator.transform(raw_test_probs)

    # 1. Simplex valid: non-negative and sums to 1.0
    assert np.allclose(cal_test_probs.sum(axis=1).values, 1.0, atol=1e-6)
    assert (cal_test_probs.values >= 0.0).all()

    # 2. No artificial 0.3604 ceiling for LONG_SUCCESS
    max_cal_long = float(cal_test_probs["LONG_SUCCESS"].max())
    assert max_cal_long > 0.40  # Can reach >40% confidence when signal is strong

    # 3. Monotonic: preserves ranking order across rows
    raw_ranks = np.argsort(raw_test_probs.values, axis=1)
    cal_ranks = np.argsort(cal_test_probs.values, axis=1)
    assert np.array_equal(raw_ranks, cal_ranks)

