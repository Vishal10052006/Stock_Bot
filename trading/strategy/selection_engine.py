"""Strategy Selection Engine for STOCK_BOT.

Centralized engine responsible for:
1. Identifying current market regime.
2. Evaluating eligible candidate setup families.
3. Calculating path-dependent First-Passage expected net value.
4. Evaluating session-clustered statistical confidence.
5. Applying structural and risk gates.
6. Selecting the single best eligible opportunity or returning NO_TRADE with full audit provenance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from trading.strategy.economic_edge import EconomicEdgeConfig, EconomicEdgeEvaluator


class SetupFamilyType(str, Enum):
    """Categorized Strategy Setup Families."""

    VWAP_MEAN_REVERSION = "VWAP_MEAN_REVERSION"
    STRUCTURAL_BREAKOUT_RETEST = "STRUCTURAL_BREAKOUT_RETEST"
    TREND_PULLBACK_CONTINUATION = "TREND_PULLBACK_CONTINUATION"
    OPENING_RANGE_EXPANSION = "OPENING_RANGE_EXPANSION"
    EXHAUSTION_REVERSAL = "EXHAUSTION_REVERSAL"
    NO_SETUP = "NO_SETUP"


class SelectionDecisionStatus(str, Enum):
    """Authoritative decision status from the Selection Engine."""

    QUALIFIED_ACTIONABLE = "QUALIFIED_ACTIONABLE"
    REJECTED_NEGATIVE_EXPECTANCY = "REJECTED_NEGATIVE_EXPECTANCY"
    REJECTED_CONFIDENCE_BOUND = "REJECTED_CONFIDENCE_BOUND"
    REJECTED_MARKET_STRUCTURE = "REJECTED_MARKET_STRUCTURE"
    REJECTED_RISK_GATES = "REJECTED_RISK_GATES"
    NO_TRADE = "NO_TRADE"


@dataclass(frozen=True, slots=True)
class FirstPassageProbabilities:
    """Path-dependent probabilities over a fixed intraday horizon."""

    p_target_first: float
    p_stop_first: float
    p_time_expiry: float

    def __post_init__(self) -> None:
        total = self.p_target_first + self.p_stop_first + self.p_time_expiry
        if not (0.95 <= total <= 1.05):
            raise ValueError(f"Probabilities must sum to ~1.0, got {total}")


@dataclass(frozen=True, slots=True)
class CandidateSetupEvaluation:
    """Comprehensive evaluation record for a candidate stock setup."""

    symbol: str
    decision_timestamp: pd.Timestamp
    setup_family: SetupFamilyType
    direction: str  # 'LONG', 'SHORT', or 'NO_TRADE'
    current_price: float
    entry_reference: float
    stop_loss_price: float
    target_price: float
    risk_reward_ratio: float
    first_passage_probs: FirstPassageProbabilities
    expected_gross_bps: float
    friction_bps: float
    expected_net_bps: float
    clustered_se_bps: float
    ci_95_lower_bps: float
    ci_95_upper_bps: float
    market_regime: str
    decision_status: SelectionDecisionStatus
    is_actionable: bool
    rejection_reasons: tuple[str, ...] = field(default_factory=tuple)
    audit_trace: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class StrategySelectionResult:
    """Final unified selection output for the execution and desktop layers."""

    timestamp: pd.Timestamp
    top_candidate: CandidateSetupEvaluation | None
    ranked_candidates: tuple[CandidateSetupEvaluation, ...]
    total_evaluated: int
    qualified_count: int
    market_regime: str
    decision_status: SelectionDecisionStatus
    decision_summary: str


class StrategySelectionEngine:
    """Centralized Strategy Selection Engine with First-Passage Expected Value Gating."""

    def __init__(
        self,
        *,
        friction_bps: float = 14.0,
        min_net_expectancy_bps: float = 2.0,
        enforce_ci_lower_bound: bool = True,
        max_stop_loss_pct: float = 0.02,
    ) -> None:
        self.friction_bps = float(friction_bps)
        self.min_net_expectancy_bps = float(min_net_expectancy_bps)
        self.enforce_ci_lower_bound = bool(enforce_ci_lower_bound)
        self.max_stop_loss_pct = float(max_stop_loss_pct)

    def evaluate_candidate(
        self,
        *,
        symbol: str,
        timestamp: pd.Timestamp,
        current_price: float,
        setup_family: SetupFamilyType,
        direction: str,
        entry_price: float,
        stop_loss_price: float,
        target_price: float,
        first_passage_probs: FirstPassageProbabilities,
        expected_expiry_return_bps: float = 0.0,
        clustered_se_bps: float = 3.5,
        market_regime: str = "RANGE",
        market_structure_approved: bool = True,
        risk_approved: bool = True,
        structure_rejection_reason: str | None = None,
    ) -> CandidateSetupEvaluation:
        """Evaluate a single candidate stock against First-Passage Expected Net Value."""
        sym = symbol.strip().upper()
        dir_clean = direction.strip().upper()

        if dir_clean not in ("LONG", "SHORT"):
            return CandidateSetupEvaluation(
                symbol=sym,
                decision_timestamp=timestamp,
                setup_family=setup_family,
                direction="NO_TRADE",
                current_price=current_price,
                entry_reference=current_price,
                stop_loss_price=current_price,
                target_price=current_price,
                risk_reward_ratio=0.0,
                first_passage_probs=first_passage_probs,
                expected_gross_bps=0.0,
                friction_bps=self.friction_bps,
                expected_net_bps=-self.friction_bps,
                clustered_se_bps=clustered_se_bps,
                ci_95_lower_bps=-self.friction_bps,
                ci_95_upper_bps=-self.friction_bps,
                market_regime=market_regime,
                decision_status=SelectionDecisionStatus.NO_TRADE,
                is_actionable=False,
                rejection_reasons=("Direction is NO_TRADE",),
            )

        # 1. Geometry verification
        if dir_clean == "LONG":
            risk = max(1e-4, entry_price - stop_loss_price)
            reward = max(1e-4, target_price - entry_price)
        else:
            risk = max(1e-4, stop_loss_price - entry_price)
            reward = max(1e-4, entry_price - target_price)

        rr_ratio = reward / risk
        target_return_bps = (reward / entry_price) * 10_000.0
        stop_loss_bps = (risk / entry_price) * 10_000.0

        # 2. First-Passage Expected Gross & Net Return:
        # E[Gross] = P(target) * TargetReward - P(stop) * StopLoss + P(expiry) * ExpiryReturn
        expected_gross_bps = (
            first_passage_probs.p_target_first * target_return_bps
            - first_passage_probs.p_stop_first * stop_loss_bps
            + first_passage_probs.p_time_expiry * expected_expiry_return_bps
        )

        expected_net_bps = expected_gross_bps - self.friction_bps
        ci_lower = expected_net_bps - 1.96 * clustered_se_bps
        ci_upper = expected_net_bps + 1.96 * clustered_se_bps

        rejections: list[str] = []
        status = SelectionDecisionStatus.QUALIFIED_ACTIONABLE

        # 3. Gate Checks
        if not market_structure_approved:
            status = SelectionDecisionStatus.REJECTED_MARKET_STRUCTURE
            rejections.append(structure_rejection_reason or "Market structure gate blocked entry")

        if not risk_approved:
            status = SelectionDecisionStatus.REJECTED_RISK_GATES
            rejections.append("Risk Engine limits breached or not cleared")

        if expected_net_bps < self.min_net_expectancy_bps:
            if status == SelectionDecisionStatus.QUALIFIED_ACTIONABLE:
                status = SelectionDecisionStatus.REJECTED_NEGATIVE_EXPECTANCY
            rejections.append(
                f"Expected net value ({expected_net_bps:+.1f} bps) below minimum hurdle ({self.min_net_expectancy_bps:+.1f} bps)"
            )

        if self.enforce_ci_lower_bound and ci_lower <= 0.0:
            if status == SelectionDecisionStatus.QUALIFIED_ACTIONABLE:
                status = SelectionDecisionStatus.REJECTED_CONFIDENCE_BOUND
            rejections.append(
                f"Session-clustered 95% lower confidence bound ({ci_lower:+.1f} bps) is non-positive"
            )

        is_act = (status == SelectionDecisionStatus.QUALIFIED_ACTIONABLE)

        return CandidateSetupEvaluation(
            symbol=sym,
            decision_timestamp=timestamp,
            setup_family=setup_family,
            direction=dir_clean if is_act else "NO_TRADE",
            current_price=current_price,
            entry_reference=entry_price,
            stop_loss_price=stop_loss_price,
            target_price=target_price,
            risk_reward_ratio=round(rr_ratio, 2),
            first_passage_probs=first_passage_probs,
            expected_gross_bps=round(expected_gross_bps, 2),
            friction_bps=self.friction_bps,
            expected_net_bps=round(expected_net_bps, 2),
            clustered_se_bps=round(clustered_se_bps, 2),
            ci_95_lower_bps=round(ci_lower, 2),
            ci_95_upper_bps=round(ci_upper, 2),
            market_regime=market_regime,
            decision_status=status,
            is_actionable=is_act,
            rejection_reasons=tuple(rejections),
            audit_trace={
                "target_return_bps": round(target_return_bps, 2),
                "stop_loss_bps": round(stop_loss_bps, 2),
                "p_target": first_passage_probs.p_target_first,
                "p_stop": first_passage_probs.p_stop_first,
                "p_expiry": first_passage_probs.p_time_expiry,
            },
        )

    def select_top_opportunity(
        self,
        candidates: Sequence[CandidateSetupEvaluation],
        timestamp: pd.Timestamp | None = None,
        market_regime: str = "RANGE",
    ) -> StrategySelectionResult:
        """Rank qualified setups by risk-adjusted net value, or return NO_TRADE."""
        ts = timestamp or pd.Timestamp.now(tz="UTC")
        total_eval = len(candidates)

        qualified = [c for c in candidates if c.is_actionable]
        # Rank by net expectancy descending
        ranked = sorted(
            candidates,
            key=lambda c: (c.is_actionable, c.expected_net_bps, c.ci_95_lower_bps),
            reverse=True,
        )

        top = qualified[0] if qualified else None

        if top is not None:
            summary = (
                f"Qualified {top.direction} opportunity in {top.symbol} [{top.setup_family.value}] "
                f"with net expectancy {top.expected_net_bps:+.1f} bps (95% CI: [{top.ci_95_lower_bps:+.1f}, {top.ci_95_upper_bps:+.1f}] bps) "
                f"after {top.friction_bps:.1f} bps friction."
            )
            decision_status = SelectionDecisionStatus.QUALIFIED_ACTIONABLE
        else:
            summary = (
                f"NO_TRADE: All {total_eval} evaluated candidates failed statistical expectancy "
                f"or market structure clearance in {market_regime} regime."
            )
            decision_status = SelectionDecisionStatus.NO_TRADE

        return StrategySelectionResult(
            timestamp=ts,
            top_candidate=top,
            ranked_candidates=tuple(ranked),
            total_evaluated=total_eval,
            qualified_count=len(qualified),
            market_regime=market_regime,
            decision_status=decision_status,
            decision_summary=summary,
        )
