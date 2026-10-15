"""Unit and integration tests for Phase 11: Alpha Diagnostics and Feature Value Research."""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from market.features.builder import FEATURE_COLUMNS
from research.alpha.diagnostics import (
    FEATURE_GROUP_DEFINITIONS,
    AlphaDiagnosticsEngine,
)


def _make_mock_dataset(n_samples: int = 300) -> pd.DataFrame:
    """Generate deterministic mock dataset spanning 3 daily sessions."""
    rng = np.random.RandomState(42)
    sessions = [
        pd.Timestamp("2026-06-29", tz="UTC"),
        pd.Timestamp("2026-07-15", tz="UTC"),
        pd.Timestamp("2026-08-05", tz="UTC"),
    ]
    rows = []
    classes = ["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"]

    for i in range(n_samples):
        sess = sessions[i % len(sessions)]
        t = sess + pd.Timedelta(minutes=5 * (i // len(sessions)))
        row = {
            "timestamp": t,
            "symbol": f"SYM_{i % 4}",
            "label": str(rng.choice(classes)),
        }
        for f in FEATURE_COLUMNS:
            # Inject some NaNs on retest feature to simulate real missingness
            if "retest" in f and i % 5 == 0:
                row[f] = np.nan
            else:
                row[f] = float(rng.randn())
        rows.append(row)

    df = pd.DataFrame(rows)
    return df


def test_feature_group_definitions_are_valid() -> None:
    """All features in group definitions must belong to canonical FEATURE_COLUMNS."""
    known_features = set(FEATURE_COLUMNS)
    for g_name, feats in FEATURE_GROUP_DEFINITIONS.items():
        assert len(feats) > 0, f"Group {g_name} must not be empty"
        for f in feats:
            assert f in known_features, f"Unknown feature '{f}' in group '{g_name}'"


def test_univariate_feature_diagnostics_on_dataset() -> None:
    """Engine must compute finite univariate metrics without crashing on missing values."""
    df = _make_mock_dataset(n_samples=180)
    engine = AlphaDiagnosticsEngine(calibration_ratio=0.20, embargo_minutes=60)
    splits = engine.validator.build_session_splits(df)

    # Test on a small subset of features for speed
    test_features = ("price_ema_9_distance_pct", "rsi_14", "retest_distance_pct")
    
    # Temporarily evaluate subset
    orig_cols = FEATURE_COLUMNS
    diagnostics = engine.evaluate_univariate_features(df, splits)
    assert len(diagnostics) == len(orig_cols)

    d_map = {d.feature: d for d in diagnostics}
    for feat in test_features:
        d = d_map[feat]
        assert np.isfinite(d.mean_directional_ic)
        assert np.isfinite(d.out_of_sample_brier)
        assert 0.0 <= d.auc_long <= 1.0
        assert 0.0 <= d.auc_short <= 1.0
        assert 0.0 <= d.missing_pct <= 100.0


def test_timestamp_clustered_bootstrap_reproducibility() -> None:
    """Clustered bootstrap must be deterministic given a fixed random seed."""
    rng = np.random.RandomState(42)
    n = 100
    classes = ["LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"]
    y_true = pd.Series(rng.choice(classes, size=n))
    probs = pd.DataFrame(rng.dirichlet((1, 1, 1), size=n), columns=classes)
    # Timestamps with clusters
    ts = pd.Series([pd.Timestamp(f"2026-08-05 {i // 5:02d}:00:00", tz="UTC") for i in range(n)])

    engine = AlphaDiagnosticsEngine()
    ci1_low, ci1_high = engine._timestamp_clustered_bootstrap_brier_ci(
        y_true, probs, ts, iterations=100, seed=42
    )
    ci2_low, ci2_high = engine._timestamp_clustered_bootstrap_brier_ci(
        y_true, probs, ts, iterations=100, seed=42
    )

    assert ci1_low == ci2_low
    assert ci1_high == ci2_high
    assert ci1_low < ci1_high


def test_feature_group_ablation_isolation() -> None:
    """Ablation on single group must depend strictly on that group's feature columns."""
    df = _make_mock_dataset(n_samples=180)
    engine = AlphaDiagnosticsEngine()
    splits = engine.validator.build_session_splits(df)

    test_groups = {
        "volatility_only": ("atr_normalized", "bb_width_normalized"),
        "volume_only": ("rvol_20", "volume_change_1"),
    }

    results = engine.evaluate_feature_group_ablations(df, splits, groups=test_groups)
    assert len(results) == 2
    r_map = {r.group_name: r for r in results}

    assert r_map["volatility_only"].features_count == 2
    assert r_map["volume_only"].features_count == 2
    assert np.isfinite(r_map["volatility_only"].calibrated_weighted_brier)
    assert np.isfinite(r_map["volume_only"].calibrated_weighted_brier)


def test_production_artifact_and_safety_invariants_preserved() -> None:
    """Production artifact must match SHA256 and LIVE_LOCKED must remain enforced."""
    prod_path = Path("data/models/phase9/phase9_logistic_v1.pkl")
    assert prod_path.exists()

    h = hashlib.sha256()
    with prod_path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    assert h.hexdigest() == "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"

    from execution.safety import SafetyBlock
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
