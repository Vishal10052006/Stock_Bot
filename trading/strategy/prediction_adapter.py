"""AB-26 adapter from PredictionContext to StrategyDecision.

Prediction probabilities and expected returns are evidence for strategy
evaluation. Downstream Strategy and Risk engines retain authority for
decisioning and risk gating. The Prediction layer never executes orders.
"""

from __future__ import annotations

import pandas as pd

from ml.integration.analysis_prediction import PredictionContext
from .baseline import evaluate_row
from .economic_edge import EconomicEdgeEvaluator
from .engine import StrategyEngine
from .models import (
    BaselineStrategyConfig,
    NoTradeReason,
    StrategyConfig,
    StrategyDecision,
    StrategyDirection,
    StrategyInput,
)


def strategy_from_prediction(
    prediction: PredictionContext | object,
    *,
    decision_features: pd.Series,
    regime: str,
    regime_probability: float,
    config: BaselineStrategyConfig | StrategyConfig | None = None,
    expected_return: float | None = None,
    uncertainty: float = 0.0,
    economic_evaluator: EconomicEdgeEvaluator | None = None,
) -> StrategyDecision:
    """Evaluate strategy rules with prediction context and economic edge filtering.

    When `config` is `None` or `BaselineStrategyConfig`, deterministic Phase 8
    behavior is preserved identically. When `config` is a `StrategyConfig` with
    prediction filters enabled or when an `EconomicEdgeEvaluator` is provided,
    unprofitable or weak-probability signals are rejected with an explicit
    `NoTradeReason`.
    """
    if not isinstance(decision_features, pd.Series):
        raise TypeError("decision_features must be a pandas Series")

    ts = getattr(prediction, "timestamp", None)
    sym = getattr(prediction, "symbol", None)
    if ts is None or sym is None:
        raise TypeError("prediction must provide timestamp and symbol")

    row = decision_features.copy()
    row["timestamp"] = ts
    row["symbol"] = sym
    row["regime"] = regime
    row["regime_probability"] = regime_probability

    # Legacy baseline path
    if isinstance(config, BaselineStrategyConfig) or (config is None and economic_evaluator is None):
        base_cfg = config if isinstance(config, BaselineStrategyConfig) else None
        return evaluate_row(row, config=base_cfg)

    # Advanced StrategyConfig path with StrategyEngine
    strat_cfg = StrategyEngine.coerce_config(config)
    strat_input = StrategyInput(
        timestamp=pd.Timestamp(ts),
        symbol=str(sym),
        decision_features=dict(decision_features),
        prediction=prediction,
        regime=str(regime),
        regime_probability=float(regime_probability),
    )

    decision, _trace = StrategyEngine(strat_cfg).decide(strat_input)

    # Optional Economic Edge filter
    if (
        economic_evaluator is not None
        and decision.direction is not StrategyDirection.NO_TRADE
        and expected_return is not None
    ):
        probs_dict = {}
        probs_df = getattr(prediction, "probabilities", None)
        if probs_df is not None and not probs_df.empty:
            probs_dict = {
                "LONG_SUCCESS": float(probs_df.iloc[0].get("LONG_SUCCESS", 0.0)),
                "SHORT_SUCCESS": float(probs_df.iloc[0].get("SHORT_SUCCESS", 0.0)),
                "NO_EDGE": float(probs_df.iloc[0].get("NO_EDGE", 0.0)),
            }

        econ_res = economic_evaluator.evaluate(
            timestamp=pd.Timestamp(ts),
            symbol=str(sym),
            probabilities=probs_dict,
            expected_return=expected_return,
            uncertainty=uncertainty,
            direction_candidate=decision.direction.value,
        )

        if not econ_res.is_economically_viable:
            return StrategyDecision(
                timestamp=pd.Timestamp(ts),
                symbol=str(sym),
                direction=StrategyDirection.NO_TRADE,
                strategy_version=strat_cfg.strategy_version,
                rationale=(
                    f"Economic edge hurdle rejected trade: {econ_res.rejection_reason} "
                    f"(Net bps: {econ_res.net_expectancy_bps:.2f})"
                ),
                primary_reason=NoTradeReason.EXPECTED_VALUE_BELOW_THRESHOLD,
            )

    return decision
