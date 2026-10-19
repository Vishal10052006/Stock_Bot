"""
Regression and equivalence test suite for StrategyEngine.decide().

Verifies that the optimized single-dictionary Series construction produces
decisions, traces, reasons, candidate targets, stop losses, and feature
dictionaries identical to the legacy multi-assignment Series construction.
"""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import pytest

from trading.risk.engine import RiskEngine
from trading.risk.pipeline import evaluate_strategy_candidate_risk
from trading.signals.models import TradeCandidate
from trading.strategy.baseline import evaluate_row
from trading.strategy.candidate_adapter import build_candidate_from_strategy
from trading.strategy.engine import (
    StrategyEngine,
    StrategyInput,
    StrategyTrace,
    prediction_allows_direction,
    prediction_evidence,
)
from trading.strategy.models import (
    NoTradeReason,
    StrategyDecision,
    StrategyDirection,
)


def decide_reference(
    engine: StrategyEngine,
    strategy_input: StrategyInput,
) -> tuple[StrategyDecision, StrategyTrace]:
    """Reference implementation mimicking the pre-optimization Series construction."""
    engine._validate_input(strategy_input)
    stages = ["INPUT_VALIDATION", "CONTEXT_VALIDATION"]

    row = pd.Series(dict(strategy_input.decision_features))
    row["timestamp"] = strategy_input.timestamp
    row["symbol"] = strategy_input.symbol
    row["regime"] = strategy_input.regime
    row["regime_probability"] = strategy_input.regime_probability

    pred_cls, pred_prob, pred_margin, pred_error = prediction_evidence(
        strategy_input.prediction,
        timestamp=strategy_input.timestamp,
        symbol=strategy_input.symbol,
        config=engine.config,
    )
    stages.append("PREDICTION_VALIDATION")
    if pred_error is not None:
        return engine._reject(
            strategy_input, pred_error, stages, pred_cls, pred_prob, pred_margin
        )

    baseline = evaluate_row(row, config=engine.config.baseline)
    stages.append("BASELINE_STRATEGY")

    checks = (
        ("REGIME_FILTER", engine._regime_reason(strategy_input)),
        (
            "PREDICTION_POLICY",
            prediction_allows_direction(
                pred_cls,
                baseline.direction,
                config=engine.config,
                probability=pred_prob,
                margin=pred_margin,
            ),
        ),
        (
            "ANALYSIS_FILTER",
            engine._analysis_reason(strategy_input, baseline.direction),
        ),
        ("LIQUIDITY_FILTER", engine._liquidity_reason(strategy_input)),
        ("COST_FILTER", engine._cost_reason(strategy_input)),
    )

    for stage, reason in checks:
        if reason is not None:
            return engine._reject(
                strategy_input,
                reason,
                stages + [stage],
                pred_cls,
                pred_prob,
                pred_margin,
                baseline.rationale,
            )

    if baseline.direction is StrategyDirection.NO_TRADE:
        reason = (
            NoTradeReason.REGIME_NOT_ELIGIBLE
            if strategy_input.regime not in engine.config.allowed_regimes
            else NoTradeReason.STRATEGY_CONDITION_FAILED
        )
        return engine._reject(
            strategy_input,
            reason,
            stages + ["FINAL_DECISION"],
            pred_cls,
            pred_prob,
            pred_margin,
            baseline.rationale,
        )

    decision = StrategyDecision(
        timestamp=strategy_input.timestamp,
        symbol=strategy_input.symbol,
        direction=baseline.direction,
        strategy_version=engine.config.strategy_version,
        rationale=baseline.rationale,
        prediction_class=pred_cls,
        prediction_probability=pred_prob,
        prediction_margin=pred_margin,
        regime=strategy_input.regime,
        regime_probability=strategy_input.regime_probability,
        estimated_cost=strategy_input.cost_estimate,
        slippage_assumption_bps=strategy_input.slippage_bps,
        research_version=strategy_input.versions.get("research"),
        analysis_version=strategy_input.versions.get("analysis"),
        market_version=strategy_input.versions.get("market"),
        prediction_model_version=getattr(
            strategy_input.prediction, "model_version", None
        ),
        feature_version=strategy_input.versions.get("feature"),
        cost_model_version=engine.config.cost_model_version,
        provenance={
            "strategy_id": engine.config.strategy_id,
            "strategy_version": engine.config.strategy_version,
            "candidate_policy_version": engine.config.candidate_policy_version,
        },
        features=strategy_input.decision_features,
    )
    return decision, StrategyTrace(tuple(stages + ["FINAL_DECISION"]), ())


def _assert_decision_equivalence(
    d_opt: StrategyDecision,
    t_opt: StrategyTrace,
    d_ref: StrategyDecision,
    t_ref: StrategyTrace,
) -> None:
    """Verify bitwise and semantic equivalence across decision and trace."""
    assert d_opt.timestamp == d_ref.timestamp
    assert d_opt.symbol == d_ref.symbol
    assert d_opt.direction is d_ref.direction
    assert d_opt.strategy_version == d_ref.strategy_version
    assert d_opt.rationale == d_ref.rationale
    assert d_opt.primary_reason == d_ref.primary_reason
    assert d_opt.secondary_reasons == d_ref.secondary_reasons
    assert d_opt.regime == d_ref.regime
    assert d_opt.regime_probability == d_ref.regime_probability
    assert d_opt.prediction_class == d_ref.prediction_class
    assert d_opt.prediction_probability == d_ref.prediction_probability
    assert d_opt.prediction_margin == d_ref.prediction_margin
    assert d_opt.features == d_ref.features
    assert d_opt.provenance == d_ref.provenance
    assert t_opt.stages == t_ref.stages
    assert t_opt.failed_reasons == t_ref.failed_reasons


def test_equivalence_long_candidate() -> None:
    """Validate LONG trade decision and candidate equivalence."""
    engine = StrategyEngine()
    features = {
        "vwap_distance_pct": 0.45,
        "rvol_20": 1.6,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
    }
    s_in = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 10:00:00+00:00"),
        symbol="RELIANCE",
        decision_features=features,
        regime="TREND_UP",
        regime_probability=0.88,
    )

    d_opt, t_opt = engine.decide(s_in)
    d_ref, t_ref = decide_reference(engine, s_in)

    _assert_decision_equivalence(d_opt, t_opt, d_ref, t_ref)
    assert d_opt.direction is StrategyDirection.LONG

    # Downstream candidate equivalence
    row = pd.Series({
        **features,
        "timestamp": s_in.timestamp,
        "symbol": s_in.symbol,
        "close": 2500.0,
        "swing_low": 2480.0,
        "atr_14": 15.0,
    })
    c_opt = build_candidate_from_strategy(d_opt, row)
    c_ref = build_candidate_from_strategy(d_ref, row)

    assert isinstance(c_opt, TradeCandidate)
    assert c_opt.direction == c_ref.direction
    assert c_opt.entry_price == c_ref.entry_price == 2500.0
    assert c_opt.stop_price == c_ref.stop_price
    assert c_opt.stop_distance == c_ref.stop_distance


def test_equivalence_short_candidate() -> None:
    """Validate SHORT trade decision and candidate equivalence."""
    engine = StrategyEngine()
    features = {
        "vwap_distance_pct": -0.55,
        "rvol_20": 1.75,
        "higher_high": False,
        "higher_low": False,
        "lower_low": True,
        "lower_high": True,
    }
    s_in = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 11:30:00+00:00"),
        symbol="TCS",
        decision_features=features,
        regime="TREND_DOWN",
        regime_probability=0.92,
    )

    d_opt, t_opt = engine.decide(s_in)
    d_ref, t_ref = decide_reference(engine, s_in)

    _assert_decision_equivalence(d_opt, t_opt, d_ref, t_ref)
    assert d_opt.direction is StrategyDirection.SHORT

    # Downstream candidate equivalence
    row = pd.Series({
        **features,
        "timestamp": s_in.timestamp,
        "symbol": s_in.symbol,
        "close": 3200.0,
        "swing_high": 3230.0,
        "atr_14": 20.0,
    })
    c_opt = build_candidate_from_strategy(d_opt, row)
    c_ref = build_candidate_from_strategy(d_ref, row)

    assert isinstance(c_opt, TradeCandidate)
    assert c_opt.direction == c_ref.direction
    assert c_opt.entry_price == c_ref.entry_price == 3200.0
    assert c_opt.stop_price == c_ref.stop_price
    assert c_opt.stop_distance == c_ref.stop_distance


@pytest.mark.parametrize(
    ("regime", "regime_prob", "vwap_dist", "rvol", "hh", "hl", "ll", "lh", "expected_reason"),
    [
        ("RANGE", 0.90, 0.5, 1.5, True, True, False, False, NoTradeReason.REGIME_NOT_ELIGIBLE),
        ("TREND_UP", 0.40, 0.5, 1.5, True, True, False, False, NoTradeReason.REGIME_CONFIDENCE_TOO_LOW),
        ("TREND_UP", 0.85, -0.2, 1.5, True, True, False, False, NoTradeReason.STRATEGY_CONDITION_FAILED),
        ("TREND_UP", 0.85, 0.5, 0.7, True, True, False, False, NoTradeReason.STRATEGY_CONDITION_FAILED),
        ("TREND_UP", 0.85, 0.5, 1.5, False, True, False, False, NoTradeReason.STRATEGY_CONDITION_FAILED),
        ("TREND_DOWN", 0.85, 0.3, 1.5, False, False, True, True, NoTradeReason.STRATEGY_CONDITION_FAILED),
        ("TREND_DOWN", 0.85, -0.4, 0.5, False, False, True, True, NoTradeReason.STRATEGY_CONDITION_FAILED),
        ("HIGH_VOLATILITY", 0.90, 0.5, 1.5, True, True, False, False, NoTradeReason.REGIME_NOT_ELIGIBLE),
    ],
)
def test_equivalence_no_trade_variations(
    regime: str,
    regime_prob: float,
    vwap_dist: float,
    rvol: float,
    hh: bool,
    hl: bool,
    ll: bool,
    lh: bool,
    expected_reason: NoTradeReason,
) -> None:
    """Verify equivalence across multiple NO_TRADE conditions and rejections."""
    engine = StrategyEngine()
    features = {
        "vwap_distance_pct": vwap_dist,
        "rvol_20": rvol,
        "higher_high": hh,
        "higher_low": hl,
        "lower_low": ll,
        "lower_high": lh,
    }
    s_in = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 12:00:00+00:00"),
        symbol="INFY",
        decision_features=features,
        regime=regime,
        regime_probability=regime_prob,
    )

    d_opt, t_opt = engine.decide(s_in)
    d_ref, t_ref = decide_reference(engine, s_in)

    _assert_decision_equivalence(d_opt, t_opt, d_ref, t_ref)
    assert d_opt.direction is StrategyDirection.NO_TRADE
    assert d_opt.primary_reason == expected_reason


def test_equivalence_boundary_conditions() -> None:
    """Verify behavior at exact threshold boundaries (regime prob=0.50, rvol=1.0)."""
    engine = StrategyEngine()
    # Exactly on boundary: regime_prob = 0.50, rvol = 1.0 -> should pass baseline
    features = {
        "vwap_distance_pct": 0.1,
        "rvol_20": 1.0,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
    }
    s_in_boundary = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 13:00:00+00:00"),
        symbol="HDFCBANK",
        decision_features=features,
        regime="TREND_UP",
        regime_probability=0.50,
    )
    d_opt, t_opt = engine.decide(s_in_boundary)
    d_ref, t_ref = decide_reference(engine, s_in_boundary)
    _assert_decision_equivalence(d_opt, t_opt, d_ref, t_ref)
    assert d_opt.direction is StrategyDirection.LONG

    # Just below boundary: regime_prob = 0.4999 -> should fail
    s_in_below = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 13:05:00+00:00"),
        symbol="HDFCBANK",
        decision_features=features,
        regime="TREND_UP",
        regime_probability=0.4999,
    )
    d_opt_b, t_opt_b = engine.decide(s_in_below)
    d_ref_b, t_ref_b = decide_reference(engine, s_in_below)
    _assert_decision_equivalence(d_opt_b, t_opt_b, d_ref_b, t_ref_b)
    assert d_opt_b.direction is StrategyDirection.NO_TRADE
    assert d_opt_b.primary_reason is NoTradeReason.REGIME_CONFIDENCE_TOO_LOW


def test_equivalence_edge_cases_and_exceptions() -> None:
    """Verify that input validation and malformed inputs fail identically."""
    engine = StrategyEngine()

    # 1. Missing required feature
    features_missing = {
        "vwap_distance_pct": 0.5,
        "rvol_20": 1.5,
        "higher_high": True,
        # 'higher_low' omitted
        "lower_low": False,
        "lower_high": False,
    }
    s_in_missing = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 14:00:00+00:00"),
        symbol="SBIN",
        decision_features=features_missing,
        regime="TREND_UP",
        regime_probability=0.85,
    )
    with pytest.raises(ValueError, match="missing required fields") as exc_opt:
        engine.decide(s_in_missing)
    with pytest.raises(ValueError, match="missing required fields") as exc_ref:
        decide_reference(engine, s_in_missing)
    assert str(exc_opt.value) == str(exc_ref.value)

    # 2. NaN in numeric feature
    features_nan = {
        "vwap_distance_pct": float("nan"),
        "rvol_20": 1.5,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
    }
    s_in_nan = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 14:05:00+00:00"),
        symbol="SBIN",
        decision_features=features_nan,
        regime="TREND_UP",
        regime_probability=0.85,
    )
    with pytest.raises(ValueError, match="must not be missing") as exc_opt:
        engine.decide(s_in_nan)
    with pytest.raises(ValueError, match="must not be missing") as exc_ref:
        decide_reference(engine, s_in_nan)
    assert str(exc_opt.value) == str(exc_ref.value)

    # 3. Non-boolean in structure feature
    features_bad_bool = {
        "vwap_distance_pct": 0.5,
        "rvol_20": 1.5,
        "higher_high": "not_a_bool",
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
    }
    s_in_bad_bool = StrategyInput(
        timestamp=pd.Timestamp("2026-09-20 14:10:00+00:00"),
        symbol="SBIN",
        decision_features=features_bad_bool,
        regime="TREND_UP",
        regime_probability=0.85,
    )
    with pytest.raises(ValueError, match="must be boolean") as exc_opt:
        engine.decide(s_in_bad_bool)
    with pytest.raises(ValueError, match="must be boolean") as exc_ref:
        decide_reference(engine, s_in_bad_bool)
    assert str(exc_opt.value) == str(exc_ref.value)


def test_equivalence_empirical_dataset_sample() -> None:
    """Verify bitwise equivalence across empirical paper-trading dataset rows."""
    dataset_path = Path("data/paper/strategy_ready_20260803_20260915_v2.parquet")
    if not dataset_path.exists():
        pytest.skip(f"Empirical dataset not found at {dataset_path}")

    df = pd.read_parquet(dataset_path)
    engine = StrategyEngine()
    risk_engine = RiskEngine()

    sample_size = min(1000, len(df))
    for i in range(sample_size):
        r = df.iloc[i]
        features = {
            "vwap_distance_pct": float(r["vwap_distance_pct"]),
            "rvol_20": float(r["rvol_20"]),
            "higher_high": bool(r["higher_high"]),
            "higher_low": bool(r["higher_low"]),
            "lower_low": bool(r["lower_low"]),
            "lower_high": bool(r["lower_high"]),
        }
        ts = pd.to_datetime(r["timestamp"], utc=True)
        s_in = StrategyInput(
            timestamp=ts,
            symbol=str(r["symbol"]),
            decision_features=features,
            regime=str(r["regime"]),
            regime_probability=float(r["regime_probability"]),
        )

        d_opt, t_opt = engine.decide(s_in)
        d_ref, t_ref = decide_reference(engine, s_in)

        _assert_decision_equivalence(d_opt, t_opt, d_ref, t_ref)

        # Also verify downstream RiskAssessment equivalence
        r_tz = r.copy()
        r_tz["timestamp"] = ts
        a_opt = evaluate_strategy_candidate_risk(
            d_opt,
            r_tz,
            risk_engine,
            available_equity=100000.0,
            day_start_equity=100000.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            open_positions=0,
            trades_today=0,
            gross_exposure=0.0,
            symbol_already_open=False,
        )
        a_ref = evaluate_strategy_candidate_risk(
            d_ref,
            r_tz,
            risk_engine,
            available_equity=100000.0,
            day_start_equity=100000.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            open_positions=0,
            trades_today=0,
            gross_exposure=0.0,
            symbol_already_open=False,
        )

        assert a_opt.decision.status == a_ref.decision.status
        assert a_opt.decision.reason == a_ref.decision.reason
        assert a_opt.entry_price == a_ref.entry_price
        assert a_opt.stop_price == a_ref.stop_price
        assert a_opt.target_price == a_ref.target_price
        assert a_opt.position_size == a_ref.position_size
