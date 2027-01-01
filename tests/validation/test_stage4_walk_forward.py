"""Unit and regression tests for Stage 4 Walk-Forward Validation & Holdout Isolation."""

from __future__ import annotations

import numpy as np
import pytest

from scripts.run_stage4_walk_forward_validation import calculate_multiclass_ece


def test_calculate_multiclass_ece():
    """Verify multiclass ECE calculation on synthetic calibrated and miscalibrated probabilities."""
    # Perfectly calibrated case
    n = 100
    y_true = np.zeros(n, dtype=int)
    probs = np.zeros((n, 3))
    probs[:, 0] = 1.0  # 100% confidence, 100% correct
    ece_perfect = calculate_multiclass_ece(y_true, probs, n_bins=5)
    assert abs(ece_perfect) < 1e-6

    # Completely overconfident wrong case
    probs_wrong = np.zeros((n, 3))
    probs_wrong[:, 1] = 1.0  # 100% confidence on wrong class
    ece_wrong = calculate_multiclass_ece(y_true, probs_wrong, n_bins=5)
    assert abs(ece_wrong - 1.0) < 1e-6


def test_stage4_report_artifact_exists():
    """Verify that stage 4 validation report was generated and has required keys."""
    import json
    from pathlib import Path

    report_path = Path("data/research/stage4_walk_forward_validation_report.json")
    assert report_path.exists()

    with open(report_path) as f:
        data = json.load(f)

    assert "metadata" in data
    assert "dataset_audit" in data
    assert "walk_forward_folds" in data
    assert "final_holdout_evaluation" in data
    assert data["governance_verification"]["holdout_leakage_prevented"] is True
    assert data["governance_verification"]["purge_respected"] is True
