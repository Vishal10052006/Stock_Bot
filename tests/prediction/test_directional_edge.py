"""Unit tests for DirectionalEdgePredictor."""

from __future__ import annotations

import pandas as pd
import pytest

from ml.prediction.directional_edge import (
    DirectionalEdgeDecision,
    DirectionalEdgePredictor,
    EdgeHurdleConfig,
)


def test_edge_hurdle_config_validation():
    config = EdgeHurdleConfig(min_probability=0.45, friction_bps=14.0)
    assert config.min_probability == 0.45
    assert config.friction_bps == 14.0

    with pytest.raises(ValueError, match="min_probability must be in"):
        EdgeHurdleConfig(min_probability=1.5)


def test_directional_edge_evaluator_long_and_short():
    predictor = DirectionalEdgePredictor(
        config=EdgeHurdleConfig(
            min_probability=0.40,
            min_expected_return=0.0014,
            max_uncertainty=0.015,
            target_return=0.0050,
            stop_loss=0.0030,
            friction_bps=14.0,  # 0.0014
        )
    )

    ts = pd.Timestamp("2026-08-01 10:00:00", tz="UTC")

    # 1. High probability LONG opportunity with positive net expectancy
    # Long Expectancy = 0.55 * 0.0050 - 0.45 * 0.0030 - 0.0014 = 0.00275 - 0.00135 - 0.0014 = 0.0
    # Let's make P(Long) = 0.60 -> 0.60 * 0.0050 - 0.40 * 0.0030 - 0.0014 = 0.0030 - 0.0012 - 0.0014 = +0.0004
    long_decision = predictor.evaluate_edge(
        timestamp=ts,
        symbol="RELIANCE",
        probabilities={"LONG_SUCCESS": 0.60, "SHORT_SUCCESS": 0.20, "NO_EDGE": 0.20},
        expected_return=0.0030,
        uncertainty=0.0050,
        regime="TREND_UP",
    )
    assert long_decision.decision == "LONG"
    assert not long_decision.is_abstention
    assert long_decision.net_expectancy > 0.0

    # 2. High probability SHORT opportunity
    short_decision = predictor.evaluate_edge(
        timestamp=ts,
        symbol="INFY",
        probabilities={"LONG_SUCCESS": 0.15, "SHORT_SUCCESS": 0.60, "NO_EDGE": 0.25},
        expected_return=-0.0030,
        uncertainty=0.0050,
        regime="TREND_DOWN",
    )
    assert short_decision.decision == "SHORT"
    assert not short_decision.is_abstention
    assert short_decision.net_expectancy > 0.0

    # 3. Insufficient probability -> Abstain to NO_EDGE
    weak_decision = predictor.evaluate_edge(
        timestamp=ts,
        symbol="TCS",
        probabilities={"LONG_SUCCESS": 0.35, "SHORT_SUCCESS": 0.35, "NO_EDGE": 0.30},
        expected_return=0.0010,
        uncertainty=0.0050,
        regime="RANGE",
    )
    assert weak_decision.decision == "NO_EDGE"
    assert weak_decision.is_abstention

    # 4. Excessive uncertainty -> Abstain to NO_EDGE even if probability is high
    uncertain_decision = predictor.evaluate_edge(
        timestamp=ts,
        symbol="HDFCBANK",
        probabilities={"LONG_SUCCESS": 0.60, "SHORT_SUCCESS": 0.20, "NO_EDGE": 0.20},
        expected_return=0.0030,
        uncertainty=0.0300,  # exceeds max 0.015
        regime="HIGH_VOLATILITY",
    )
    assert uncertain_decision.decision == "NO_EDGE"
    assert uncertain_decision.is_abstention
