"""Tests for Stage 5 Economic Edge Backtest & Strategy Integration."""

from __future__ import annotations

import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest

from ml.integration.analysis_prediction import PredictionContext
from ml.models.logistic import MODEL_CLASSES
from trading.strategy.economic_edge import EconomicEdgeConfig, EconomicEdgeEvaluator
from trading.strategy.engine import StrategyEngine
from trading.strategy.models import (
    NoTradeReason,
    StrategyConfig,
    StrategyDecision,
    StrategyDirection,
    StrategyInput,
)


def _make_prediction(
    *,
    timestamp: pd.Timestamp,
    symbol: str,
    p_long: float,
    p_short: float,
    p_no_edge: float,
    expected_return: float = 0.0020,
    uncertainty: float = 0.0050,
) -> PredictionContext:
    probs_df = pd.DataFrame(
        [{"LONG_SUCCESS": p_long, "SHORT_SUCCESS": p_short, "NO_EDGE": p_no_edge}],
        columns=list(MODEL_CLASSES),
    )
    classes = list(MODEL_CLASSES)
    pred_class = classes[int(np.argmax([p_long, p_short, p_no_edge]))]
    return PredictionContext(
        timestamp=timestamp,
        symbol=symbol,
        probabilities=probs_df,
        predicted_class=pred_class,
        model_version="hist_gb_v2",
        feature_version="v2_enhanced_24",
        analysis_version="analysis_v1",
        expected_return=expected_return,
        uncertainty=uncertainty,
    )


def test_economic_edge_evaluator_friction_calculation() -> None:
    config = EconomicEdgeConfig(
        slippage_bps_per_side=5.0,
        exchange_txn_bps=0.69,
        stt_bps=2.50,
        gst_bps=0.12,
        sebi_bps=0.01,
        stamp_duty_bps=0.30,
        min_edge_margin_bps=2.0,
    )
    evaluator = EconomicEdgeEvaluator(config)
    # Total friction = 2 * 5.0 + 0.69 + 2.50 + 0.12 + 0.01 + 0.30 = 13.62 bps
    assert abs(config.total_friction_bps - 13.62) < 1e-4

    ts = pd.Timestamp("2026-08-05 09:30:00+05:30")
    probs = {"LONG_SUCCESS": 0.60, "SHORT_SUCCESS": 0.10, "NO_EDGE": 0.30}

    # Gross return = 5 bps (0.0005) -> net return = 5 - 13.62 = -8.62 bps -> reject
    res_reject = evaluator.evaluate(
        timestamp=ts,
        symbol="RELIANCE",
        probabilities=probs,
        expected_return=0.0005,
        direction_candidate="LONG",
    )
    assert not res_reject.is_economically_viable
    assert res_reject.recommended_direction == "NO_TRADE"
    assert res_reject.rejection_reason == "NET_RETURN_BELOW_COST_HURDLE"

    # Gross return = 25 bps (0.0025) -> net return = 25 - 13.62 = +11.38 bps -> viable
    res_viable = evaluator.evaluate(
        timestamp=ts,
        symbol="RELIANCE",
        probabilities=probs,
        expected_return=0.0025,
        direction_candidate="LONG",
    )
    assert res_viable.is_economically_viable
    assert res_viable.recommended_direction == "LONG"
    assert res_viable.net_expectancy_bps > 0


def test_strategy_engine_rejects_on_no_edge_prediction() -> None:
    ts = pd.Timestamp("2026-08-05 09:30:00+05:30")
    pred = _make_prediction(
        timestamp=ts,
        symbol="ITC",
        p_long=0.05,
        p_short=0.05,
        p_no_edge=0.90,
    )
    strat_cfg = StrategyConfig(
        prediction_min_probability=0.30,
        require_prediction_direction_alignment=True,
    )
    engine = StrategyEngine(strat_cfg)
    inp = StrategyInput(
        timestamp=ts,
        symbol="ITC",
        decision_features={
            "vwap_distance_pct": 0.5,
            "rvol_20": 2.0,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
        },
        prediction=pred,
        regime="TREND_UP",
        regime_probability=0.95,
    )
    decision, trace = engine.decide(inp)
    assert decision.direction is StrategyDirection.NO_TRADE
    assert decision.primary_reason is NoTradeReason.NO_EDGE


def test_strategy_engine_economic_hurdle_filtering() -> None:
    ts = pd.Timestamp("2026-08-05 09:30:00+05:30")
    # Predicted class LONG, but expected return only 4 bps (insufficient for 14 bps friction)
    pred_low_return = _make_prediction(
        timestamp=ts,
        symbol="INFY",
        p_long=0.55,
        p_short=0.15,
        p_no_edge=0.30,
        expected_return=0.0004,  # 4 bps
    )
    econ_evaluator = EconomicEdgeEvaluator(
        EconomicEdgeConfig(slippage_bps_per_side=5.0, min_edge_margin_bps=2.0)
    )
    strat_cfg = StrategyConfig(
        prediction_min_probability=0.30,
        require_prediction_direction_alignment=True,
    )
    engine = StrategyEngine(strat_cfg, economic_evaluator=econ_evaluator)
    inp_low = StrategyInput(
        timestamp=ts,
        symbol="INFY",
        decision_features={
            "vwap_distance_pct": 0.5,
            "rvol_20": 2.0,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "expected_return": 0.0004,
        },
        prediction=pred_low_return,
        regime="TREND_UP",
        regime_probability=0.95,
    )
    dec_low, _ = engine.decide(inp_low)
    assert dec_low.direction is StrategyDirection.NO_TRADE
    assert dec_low.primary_reason is NoTradeReason.EXPECTED_VALUE_BELOW_THRESHOLD

    # Now with high return: 25 bps (exceeds 14 bps friction hurdle)
    pred_high_return = _make_prediction(
        timestamp=ts,
        symbol="INFY",
        p_long=0.55,
        p_short=0.15,
        p_no_edge=0.30,
        expected_return=0.0025,  # 25 bps
    )
    inp_high = StrategyInput(
        timestamp=ts,
        symbol="INFY",
        decision_features={
            "vwap_distance_pct": 0.5,
            "rvol_20": 2.0,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "expected_return": 0.0025,
        },
        prediction=pred_high_return,
        regime="TREND_UP",
        regime_probability=0.95,
    )
    dec_high, _ = engine.decide(inp_high)
    assert dec_high.direction is StrategyDirection.LONG


def test_stage5_report_artifact_exists_and_valid() -> None:
    report_path = Path("data/research/stage5_economic_edge_report.json")
    assert report_path.exists(), "Stage 5 economic report must exist"
    with open(report_path) as f:
        data = json.load(f)
    assert "comparison_summary" in data
    assert "system_a_baseline" in data
    assert "system_b_prediction_filtered" in data
    assert "friction_sensitivity" in data
    assert "economic_verdict" in data
