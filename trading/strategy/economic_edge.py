"""Economic Edge Evaluator for STOCK_BOT quantitative strategy decisions.

This component bridges the prediction layer and the strategy layer:
It calculates expected net return after deducting brokerage, exchange charges,
STT, GST, SEBI charges, stamp duty, and slippage. A trade opportunity is
authorized only when the net expectancy is positive and exceeds the required
economic edge margin.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel


@dataclass(frozen=True, slots=True)
class EconomicEdgeConfig:
    """Configurable economic evaluation parameters."""

    slippage_bps_per_side: float = 5.0   # 10 bps round trip
    brokerage_bps: float = 0.0
    exchange_txn_bps: float = 0.69       # NSE cash turnover charges
    stt_bps: float = 2.50                # Equity intraday / delivery STT
    gst_bps: float = 0.12                # 18% on brokerage + txn
    sebi_bps: float = 0.01               # SEBI turnover charge
    stamp_duty_bps: float = 0.30         # State stamp duty
    min_edge_margin_bps: float = 2.0     # Required net profit margin above costs
    min_win_probability: float = 0.30    # Minimum directional probability
    max_uncertainty: float = 0.0200      # Uncertainty limit

    @property
    def total_friction_bps(self) -> float:
        """Total round-trip friction in basis points."""
        two_way_slippage = 2.0 * self.slippage_bps_per_side
        fee_costs = (
            self.brokerage_bps
            + self.exchange_txn_bps
            + self.stt_bps
            + self.gst_bps
            + self.sebi_bps
            + self.stamp_duty_bps
        )
        return two_way_slippage + fee_costs


@dataclass(frozen=True, slots=True)
class EconomicEvaluationResult:
    """Detailed economic edge assessment for a single decision timestamp."""

    timestamp: pd.Timestamp
    symbol: str
    is_economically_viable: bool
    recommended_direction: str  # 'LONG', 'SHORT', or 'NO_TRADE'
    expected_gross_return: float
    total_friction: float
    expected_net_return: float
    net_expectancy_bps: float
    rejection_reason: str | None = None


class EconomicEdgeEvaluator:
    """Evaluates whether predicted return justifies transaction friction."""

    def __init__(self, config: EconomicEdgeConfig | None = None) -> None:
        self.config = config or EconomicEdgeConfig()
        self._cost_model = TransactionCostModel(
            CostConfig(
                brokerage_bps=self.config.brokerage_bps,
                exchange_txn_bps=self.config.exchange_txn_bps,
                stt_bps=self.config.stt_bps,
                gst_bps=self.config.gst_bps,
                sebi_bps=self.config.sebi_bps,
                stamp_duty_bps=self.config.stamp_duty_bps,
            )
        )

    def evaluate(
        self,
        *,
        timestamp: pd.Timestamp,
        symbol: str,
        probabilities: Mapping[str, float],
        expected_return: float,
        uncertainty: float = 0.0,
        direction_candidate: str = "NO_TRADE",
    ) -> EconomicEvaluationResult:
        """Evaluate expected net return for candidate trade direction."""
        ts = pd.Timestamp(timestamp)
        sym = str(symbol).strip().upper()
        dir_cand = str(direction_candidate).strip().upper()

        friction_ratio = self.config.total_friction_bps / 10_000.0
        min_margin_ratio = self.config.min_edge_margin_bps / 10_000.0

        p_long = float(probabilities.get("LONG_SUCCESS", 0.0))
        p_short = float(probabilities.get("SHORT_SUCCESS", 0.0))

        # Check uncertainty
        if uncertainty > self.config.max_uncertainty:
            return EconomicEvaluationResult(
                timestamp=ts,
                symbol=sym,
                is_economically_viable=False,
                recommended_direction="NO_TRADE",
                expected_gross_return=float(expected_return),
                total_friction=friction_ratio,
                expected_net_return=0.0,
                net_expectancy_bps=0.0,
                rejection_reason="UNCERTAINTY_EXCEEDS_THRESHOLD",
            )

        if dir_cand == "LONG":
            gross_ret = float(expected_return)
            net_ret = gross_ret - friction_ratio
            net_bps = net_ret * 10_000.0
            viable = (
                net_ret >= min_margin_ratio
                and p_long >= self.config.min_win_probability
            )
            reason = None if viable else (
                "INSUFFICIENT_PROBABILITY" if p_long < self.config.min_win_probability
                else "NET_RETURN_BELOW_COST_HURDLE"
            )
            return EconomicEvaluationResult(
                timestamp=ts,
                symbol=sym,
                is_economically_viable=viable,
                recommended_direction="LONG" if viable else "NO_TRADE",
                expected_gross_return=gross_ret,
                total_friction=friction_ratio,
                expected_net_return=net_ret,
                net_expectancy_bps=net_bps,
                rejection_reason=reason,
            )

        elif dir_cand == "SHORT":
            gross_ret = -float(expected_return)
            net_ret = gross_ret - friction_ratio
            net_bps = net_ret * 10_000.0
            viable = (
                net_ret >= min_margin_ratio
                and p_short >= self.config.min_win_probability
            )
            reason = None if viable else (
                "INSUFFICIENT_PROBABILITY" if p_short < self.config.min_win_probability
                else "NET_RETURN_BELOW_COST_HURDLE"
            )
            return EconomicEvaluationResult(
                timestamp=ts,
                symbol=sym,
                is_economically_viable=viable,
                recommended_direction="SHORT" if viable else "NO_TRADE",
                expected_gross_return=gross_ret,
                total_friction=friction_ratio,
                expected_net_return=net_ret,
                net_expectancy_bps=net_bps,
                rejection_reason=reason,
            )

        else:
            return EconomicEvaluationResult(
                timestamp=ts,
                symbol=sym,
                is_economically_viable=False,
                recommended_direction="NO_TRADE",
                expected_gross_return=float(expected_return),
                total_friction=friction_ratio,
                expected_net_return=0.0,
                net_expectancy_bps=0.0,
                rejection_reason="NO_DIRECTIONAL_CANDIDATE",
            )
