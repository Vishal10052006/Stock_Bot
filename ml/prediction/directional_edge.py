"""Directional edge predictor with explicit economic abstention.

This predictor replaces raw argmax classification with an evidence-based
decision boundary:
1. Long opportunity:
   - P(LONG_SUCCESS) >= min_probability
   - Expected Return >= min_expected_return
   - Uncertainty <= max_uncertainty
   - Net Expectancy > 0
2. Short opportunity:
   - P(SHORT_SUCCESS) >= min_probability
   - Expected Return <= -min_expected_return
   - Uncertainty <= max_uncertainty
   - Net Expectancy > 0
3. Otherwise:
   - NO_EDGE
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Sequence

import numpy as np
import pandas as pd

from ml.prediction.contracts import (
    ClassificationPrediction,
    PredictionLineage,
    PredictionProvenance,
    ReturnForecast,
    hash_prediction_inputs,
)
from ml.models.logistic import MODEL_CLASSES


@dataclass(frozen=True, slots=True)
class EdgeHurdleConfig:
    """Configurable thresholds for edge confirmation and abstention."""

    min_probability: float = 0.30
    min_probability_ratio: float = 1.10  # P(class) / P_prior(class)
    min_expected_return: float = 0.0005  # 5 bps hurdle
    max_uncertainty: float = 0.0200      # Maximum acceptable return residual/spread
    target_return: float = 0.0050        # Assumed take-profit barrier (+50 bps)
    stop_loss: float = 0.0033            # Assumed stop-loss barrier (-33 bps)
    friction_bps: float = 14.0           # Brokerage + slippage round-trip
    long_prior: float = 0.25             # Training baseline long frequency
    short_prior: float = 0.28            # Training baseline short frequency

    def __post_init__(self) -> None:
        if not 0.0 <= self.min_probability <= 1.0:
            raise ValueError("min_probability must be in [0, 1]")
        if self.min_probability_ratio < 1.0:
            raise ValueError("min_probability_ratio must be >= 1.0")
        if self.min_expected_return < 0.0:
            raise ValueError("min_expected_return must be non-negative")
        if self.max_uncertainty <= 0.0:
            raise ValueError("max_uncertainty must be positive")
        if self.target_return <= 0.0 or self.stop_loss <= 0.0:
            raise ValueError("target_return and stop_loss must be positive")
        if self.friction_bps < 0.0:
            raise ValueError("friction_bps must be non-negative")


@dataclass(frozen=True, slots=True)
class DirectionalEdgeDecision:
    """Actionable prediction decision emitted at decision time."""

    timestamp: pd.Timestamp
    symbol: str
    decision: str  # 'LONG', 'SHORT', or 'NO_EDGE'
    probabilities: Mapping[str, float]
    expected_return: float
    uncertainty: float
    net_expectancy: float
    regime: str
    is_abstention: bool
    provenance: PredictionProvenance
    lineage: PredictionLineage | None = None

    def __post_init__(self) -> None:
        if self.decision not in {"LONG", "SHORT", "NO_EDGE"}:
            raise ValueError(f"Invalid decision: {self.decision}")
        if not np.isfinite(self.expected_return):
            raise ValueError("expected_return must be finite")
        if not np.isfinite(self.net_expectancy):
            raise ValueError("net_expectancy must be finite")


class DirectionalEdgePredictor:
    """Model-neutral edge predictor that evaluates probabilities and payoffs."""

    def __init__(
        self,
        config: EdgeHurdleConfig | None = None,
        provenance: PredictionProvenance | None = None,
    ) -> None:
        self.config = config or EdgeHurdleConfig()
        self.provenance = provenance or PredictionProvenance(
            model_version="directional-edge-v1.0",
            model_family="edge_hurdle_abstention",
            dataset_version="phase9",
            feature_version="v2_pruned",
            target_version="phase7_barriers",
            code_version="stage3",
        )

    def evaluate_edge(
        self,
        *,
        timestamp: pd.Timestamp,
        symbol: str,
        probabilities: Mapping[str, float],
        expected_return: float,
        uncertainty: float,
        regime: str = "UNKNOWN",
        feature_row: Mapping[str, object] | None = None,
    ) -> DirectionalEdgeDecision:
        """Evaluate a single prediction against economic hurdles."""
        ts = pd.Timestamp(timestamp)
        if ts.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        if not str(symbol).strip():
            raise ValueError("symbol must not be empty")

        p_long = float(probabilities.get("LONG_SUCCESS", 0.0))
        p_short = float(probabilities.get("SHORT_SUCCESS", 0.0))
        p_no_edge = float(probabilities.get("NO_EDGE", 0.0))

        prob_sum = p_long + p_short + p_no_edge
        if not (0.999 <= prob_sum <= 1.001):
            raise ValueError(f"Probabilities must sum to 1.0, got {prob_sum}")

        friction_ratio = self.config.friction_bps / 10_000.0

        # Calculate conditional economic expectancy directly from expected return:
        # Expected Net Return = Expected Gross Return - Friction
        long_net_expectancy = float(expected_return) - friction_ratio
        short_net_expectancy = -float(expected_return) - friction_ratio

        decision = "NO_EDGE"
        net_expectancy = 0.0
        is_abstention = True

        # Edge Hurdle 1: Long Opportunity
        long_ratio = p_long / max(self.config.long_prior, 1e-4)
        if (
            p_long >= self.config.min_probability
            and long_ratio >= self.config.min_probability_ratio
            and expected_return >= self.config.min_expected_return
            and uncertainty <= self.config.max_uncertainty
            and long_net_expectancy > 0.0
        ):
            decision = "LONG"
            net_expectancy = long_net_expectancy
            is_abstention = False

        # Edge Hurdle 2: Short Opportunity
        short_ratio = p_short / max(self.config.short_prior, 1e-4)
        if (
            decision == "NO_EDGE"
            and p_short >= self.config.min_probability
            and short_ratio >= self.config.min_probability_ratio
            and expected_return <= -self.config.min_expected_return
            and uncertainty <= self.config.max_uncertainty
            and short_net_expectancy > 0.0
        ):
            decision = "SHORT"
            net_expectancy = short_net_expectancy
            is_abstention = False

        lineage = None
        if feature_row is not None:
            feature_names = tuple(sorted(str(k) for k in feature_row.keys()))
            feature_hash = hash_prediction_inputs(feature_row)
            lineage = PredictionLineage(
                source_type="directional_edge_evaluator",
                source_version="v1.0",
                input_timestamp=ts,
                input_symbol=str(symbol).strip().upper(),
                feature_names=feature_names,
                feature_hash=feature_hash,
            )

        return DirectionalEdgeDecision(
            timestamp=ts,
            symbol=str(symbol).strip().upper(),
            decision=decision,
            probabilities={
                "LONG_SUCCESS": p_long,
                "SHORT_SUCCESS": p_short,
                "NO_EDGE": p_no_edge,
            },
            expected_return=float(expected_return),
            uncertainty=float(uncertainty),
            net_expectancy=float(net_expectancy),
            regime=str(regime),
            is_abstention=is_abstention,
            provenance=self.provenance,
            lineage=lineage,
        )

    def predict_batch(
        self,
        *,
        timestamps: pd.Series | Sequence[pd.Timestamp],
        symbols: pd.Series | Sequence[str],
        probabilities_df: pd.DataFrame,
        expected_returns: pd.Series | np.ndarray,
        uncertainties: pd.Series | np.ndarray,
        regimes: pd.Series | Sequence[str] | None = None,
    ) -> tuple[DirectionalEdgeDecision, ...]:
        """Vectorized/batch edge decisions over multiple rows."""
        n = len(timestamps)
        if len(symbols) != n or len(probabilities_df) != n or len(expected_returns) != n:
            raise ValueError("All batch inputs must have identical length")

        exp_ret = np.asarray(expected_returns, dtype=float)
        unc = np.asarray(uncertainties, dtype=float)
        reg_list = list(regimes) if regimes is not None else ["UNKNOWN"] * n

        decisions = []
        for i in range(n):
            row_prob = {
                "LONG_SUCCESS": float(probabilities_df["LONG_SUCCESS"].iloc[i]),
                "SHORT_SUCCESS": float(probabilities_df["SHORT_SUCCESS"].iloc[i]),
                "NO_EDGE": float(probabilities_df["NO_EDGE"].iloc[i]),
            }
            dec = self.evaluate_edge(
                timestamp=pd.Timestamp(timestamps[i]),
                symbol=str(symbols[i]),
                probabilities=row_prob,
                expected_return=float(exp_ret[i]),
                uncertainty=float(unc[i]),
                regime=str(reg_list[i]),
            )
            decisions.append(dec)

        return tuple(decisions)
