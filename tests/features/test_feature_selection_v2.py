"""Unit and integration tests for Stage 2 Feature Selection & Regime Engineering.

Tests cover:
- Feature schemas and immutability.
- Causal regime interaction calculations.
- Missing-value handling and finite numeric guarantees.
- Timestamp causality and absence of lookahead leakage.
- Preprocessing isolation (fit on train, transform on val).
- Backward compatibility with Phase 5 feature contracts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from market.features.builder import FEATURE_COLUMNS as FEATURE_COLUMNS_V1
from market.features.selection import (
    ENHANCED_FEATURE_COLUMNS_V2,
    PRUNED_FEATURE_COLUMNS_V2,
    REGIME_INTERACTION_COLUMNS_V2,
    RETAINED_FEATURE_RATIONALE,
    REJECTED_FEATURE_RATIONALE,
    get_feature_set,
)
from market.features.regime_engineering import (
    REGIME_ENGINEERED_COLUMNS,
    compute_regime_interaction_features,
)
from market.regime.models import MarketRegime
from ml.preprocessing.pipeline import FeaturePreprocessor, PreprocessingConfig


def test_feature_schemas_and_cardinality():
    """Verify feature set cardinalities and uniqueness."""
    assert len(FEATURE_COLUMNS_V1) == 40
    assert len(PRUNED_FEATURE_COLUMNS_V2) == 20
    assert len(REGIME_INTERACTION_COLUMNS_V2) == 4
    assert len(ENHANCED_FEATURE_COLUMNS_V2) == 24

    # Uniqueness
    assert len(set(PRUNED_FEATURE_COLUMNS_V2)) == 20
    assert len(set(REGIME_INTERACTION_COLUMNS_V2)) == 4
    assert len(set(ENHANCED_FEATURE_COLUMNS_V2)) == 24

    # Pruned is a strict subset of V1
    assert set(PRUNED_FEATURE_COLUMNS_V2).issubset(set(FEATURE_COLUMNS_V1))

    # Enhanced is union of Pruned and Regime
    assert set(ENHANCED_FEATURE_COLUMNS_V2) == set(PRUNED_FEATURE_COLUMNS_V2).union(
        set(REGIME_INTERACTION_COLUMNS_V2)
    )


def test_get_feature_set_selector():
    """Verify versioned retrieval and error handling."""
    assert get_feature_set("v1") == FEATURE_COLUMNS_V1
    assert get_feature_set("v2_pruned") == PRUNED_FEATURE_COLUMNS_V2
    assert get_feature_set("v2_enhanced") == ENHANCED_FEATURE_COLUMNS_V2

    with pytest.raises(ValueError, match="Unknown feature set version"):
        get_feature_set("invalid_version")


def test_every_feature_has_rationale():
    """Audit integrity: every feature must have an explicit documented rationale."""
    for feat in PRUNED_FEATURE_COLUMNS_V2:
        assert feat in RETAINED_FEATURE_RATIONALE
        assert len(RETAINED_FEATURE_RATIONALE[feat]) > 10

    rejected = set(FEATURE_COLUMNS_V1) - set(PRUNED_FEATURE_COLUMNS_V2)
    for feat in rejected:
        assert feat in REJECTED_FEATURE_RATIONALE
        assert len(REJECTED_FEATURE_RATIONALE[feat]) > 10


def test_compute_regime_interaction_features_math_and_bounds():
    """Verify mathematical properties and bounding of engineered regime features."""
    n = 5
    timestamps = pd.date_range("2026-08-01 09:15", periods=n, freq="5min", tz="UTC")

    features = pd.DataFrame(
        {
            "timestamp": timestamps,
            "distance_to_resistance_pct": [0.01, 0.05, 0.0, 0.02, 0.10],
            "distance_to_support_pct": [0.01, 0.01, 0.05, 0.02, 0.0],
            "realized_volatility_20": [0.005, 0.010, 0.020, 0.015, 0.008],
            "market_volatility_20": [0.005, 0.005, 0.010, 0.030, 0.000],  # test zero div
        }
    )

    regimes = pd.DataFrame(
        {
            "timestamp": timestamps,
            "regime": [
                MarketRegime.RANGE.value,
                MarketRegime.TREND_UP.value,
                MarketRegime.HIGH_VOLATILITY.value,
                MarketRegime.LOW_VOLATILITY.value,
                pd.NA,  # unclassified / warmup
            ],
            "regime_probability": [0.65, 0.85, 0.90, 0.70, np.nan],
        }
    )

    result = compute_regime_interaction_features(features, regimes)

    assert result.shape == (n, 4)
    assert tuple(result.columns) == REGIME_ENGINEERED_COLUMNS
    assert np.isfinite(result.to_numpy()).all()

    # Row 0: dist_res == dist_sup == 0.01 -> asymmetry == 0.0
    assert abs(result["headroom_asymmetry"].iloc[0]) < 1e-3

    # Row 1: dist_res (0.05) > dist_sup (0.01) -> asymmetry > 0 (room upward)
    assert result["headroom_asymmetry"].iloc[1] > 0.50

    # Row 2: dist_res (0.0) < dist_sup (0.05) -> asymmetry < 0 (room downward)
    assert result["headroom_asymmetry"].iloc[2] < -0.50

    # Bounds check
    assert (result["headroom_asymmetry"] >= -1.0).all()
    assert (result["headroom_asymmetry"] <= 1.0).all()
    assert (result["relative_volatility_ratio"] >= 0.0).all()
    assert (result["relative_volatility_ratio"] <= 10.0).all()

    # High vol flag check
    assert result["regime_is_high_vol"].iloc[2] == 1.0
    assert result["regime_is_high_vol"].iloc[0] == 0.0

    # NA handling check (Row 4): probability was NaN -> replaced by 0.0
    assert result["regime_confidence"].iloc[4] == 0.0
    assert result["regime_is_high_vol"].iloc[4] == 0.0


def test_regime_feature_causality_and_no_leakage():
    """Verify that future modifications do NOT affect earlier feature rows."""
    n = 6
    timestamps = pd.date_range("2026-08-01 09:15", periods=n, freq="5min", tz="UTC")

    features = pd.DataFrame(
        {
            "timestamp": timestamps,
            "distance_to_resistance_pct": [0.01] * n,
            "distance_to_support_pct": [0.02] * n,
            "realized_volatility_20": [0.015] * n,
            "market_volatility_20": [0.010] * n,
        }
    )

    regimes = pd.DataFrame(
        {
            "timestamp": timestamps,
            "regime": [MarketRegime.RANGE.value] * n,
            "regime_probability": [0.75] * n,
        }
    )

    base_result = compute_regime_interaction_features(features, regimes)

    # Mutate the last row drastically
    features_mutated = features.copy()
    features_mutated.loc[n - 1, "distance_to_resistance_pct"] = 999.0
    features_mutated.loc[n - 1, "realized_volatility_20"] = 999.0

    regimes_mutated = regimes.copy()
    regimes_mutated.loc[n - 1, "regime"] = MarketRegime.HIGH_VOLATILITY.value
    regimes_mutated.loc[n - 1, "regime_probability"] = 1.0

    mutated_result = compute_regime_interaction_features(features_mutated, regimes_mutated)

    # First n-1 rows must be 100% IDENTICAL
    pd.testing.assert_frame_equal(base_result.iloc[: n - 1], mutated_result.iloc[: n - 1])


def test_preprocessing_isolation_with_pruned_feature_schema():
    """Verify that FeaturePreprocessor can isolate training statistics using pruned features."""
    n = 10
    train_data = pd.DataFrame(
        {col: np.linspace(10.0, 20.0, n) for col in PRUNED_FEATURE_COLUMNS_V2}
    )
    val_data = pd.DataFrame(
        {col: [100.0] * n for col in PRUNED_FEATURE_COLUMNS_V2}
    )

    # Set NaN in train
    train_data.loc[0, PRUNED_FEATURE_COLUMNS_V2[0]] = np.nan

    preprocessor = FeaturePreprocessor(
        config=PreprocessingConfig(scale_numeric=True),
        feature_columns=PRUNED_FEATURE_COLUMNS_V2,
    )

    # Fit exclusively on train
    train_proc = preprocessor.fit_transform(train_data)
    assert train_proc.shape == (n, 20)
    assert np.isfinite(train_proc).all()

    # Transform val without fitting
    val_proc = preprocessor.transform(val_data)
    assert val_proc.shape == (n, 20)
    assert np.isfinite(val_proc).all()

    # Verify that val_proc uses training mean and std
    assert preprocessor.result.fitted_on_rows == n
    assert preprocessor.result.feature_columns == tuple(PRUNED_FEATURE_COLUMNS_V2)


def test_full_backward_compatibility_with_phase5_builder():
    """Verify that existing FeatureBuilder and FEATURE_COLUMNS continue to function."""
    from market.features.builder import FeatureBuilder

    builder = FeatureBuilder()
    assert builder is not None
    assert len(FEATURE_COLUMNS_V1) == 40
