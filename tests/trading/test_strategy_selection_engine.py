"""Unit and integration tests for StrategySelectionEngine."""

from __future__ import annotations

import pandas as pd
import pytest

from trading.strategy.selection_engine import (
    CandidateSetupEvaluation,
    FirstPassageProbabilities,
    SelectionDecisionStatus,
    SetupFamilyType,
    StrategySelectionEngine,
    StrategySelectionResult,
)


def _ts() -> pd.Timestamp:
    return pd.Timestamp("2026-11-18 10:00:00", tz="Asia/Kolkata")


class TestStrategySelectionEngine:
    """Test suite for StrategySelectionEngine."""

    def test_first_passage_probabilities_validation(self) -> None:
        """Validates that probabilities sum to ~1.0."""
        probs = FirstPassageProbabilities(p_target_first=0.45, p_stop_first=0.25, p_time_expiry=0.30)
        assert probs.p_target_first == 0.45

        with pytest.raises(ValueError, match="Probabilities must sum to ~1.0"):
            FirstPassageProbabilities(p_target_first=0.8, p_stop_first=0.8, p_time_expiry=0.8)

    def test_qualified_setup_with_positive_confidence_bound(self) -> None:
        """A setup with positive net value and positive lower 95% bound is QUALIFIED_ACTIONABLE."""
        engine = StrategySelectionEngine(friction_bps=14.0, min_net_expectancy_bps=2.0)
        probs = FirstPassageProbabilities(p_target_first=0.60, p_stop_first=0.20, p_time_expiry=0.20)

        # 100 pt target, 50 pt stop on 2500 price (Target=400 bps, Stop=200 bps)
        # E[Gross] = 0.60 * 400 - 0.20 * 200 = 240 - 40 = 200 bps
        # E[Net] = 200 - 14 = 186 bps
        # CI Lower (SE=5 bps) = 186 - 1.96 * 5 = 176.2 bps > 0
        cand = engine.evaluate_candidate(
            symbol="RELIANCE",
            timestamp=_ts(),
            current_price=2500.0,
            setup_family=SetupFamilyType.TREND_PULLBACK_CONTINUATION,
            direction="LONG",
            entry_price=2500.0,
            stop_loss_price=2450.0,
            target_price=2600.0,
            first_passage_probs=probs,
            clustered_se_bps=5.0,
            market_regime="TREND_UP",
            market_structure_approved=True,
            risk_approved=True,
        )

        assert cand.is_actionable is True
        assert cand.decision_status == SelectionDecisionStatus.QUALIFIED_ACTIONABLE
        assert cand.direction == "LONG"
        assert cand.expected_net_bps == pytest.approx(186.0, rel=1e-2)
        assert cand.ci_95_lower_bps > 0.0

    def test_rejection_due_to_negative_confidence_bound(self) -> None:
        """When net expectancy is positive but lower 95% bound is negative, candidate is rejected."""
        engine = StrategySelectionEngine(friction_bps=14.0, min_net_expectancy_bps=2.0, enforce_ci_lower_bound=True)
        # Moderate probabilities: Target=150 bps, Stop=100 bps
        # E[Gross] = 0.40 * 150 - 0.35 * 100 = 60 - 35 = 25 bps
        # E[Net] = 25 - 14 = 11 bps
        # If clustered SE is 8 bps: CI Lower = 11 - 1.96 * 8 = -4.68 bps <= 0
        probs = FirstPassageProbabilities(p_target_first=0.40, p_stop_first=0.35, p_time_expiry=0.25)
        cand = engine.evaluate_candidate(
            symbol="TCS",
            timestamp=_ts(),
            current_price=3500.0,
            setup_family=SetupFamilyType.STRUCTURAL_BREAKOUT_RETEST,
            direction="LONG",
            entry_price=3500.0,
            stop_loss_price=3465.0,
            target_price=3552.5,
            first_passage_probs=probs,
            clustered_se_bps=8.0,
            market_regime="RANGE",
            market_structure_approved=True,
            risk_approved=True,
        )

        assert cand.is_actionable is False
        assert cand.decision_status == SelectionDecisionStatus.REJECTED_CONFIDENCE_BOUND
        assert cand.direction == "NO_TRADE"
        assert "Session-clustered 95% lower confidence bound" in cand.rejection_reasons[0]

    def test_rejection_due_to_market_structure_blocking(self) -> None:
        """Market structure rejection blocks entry even if expected value is positive."""
        engine = StrategySelectionEngine(friction_bps=14.0)
        probs = FirstPassageProbabilities(p_target_first=0.70, p_stop_first=0.15, p_time_expiry=0.15)
        cand = engine.evaluate_candidate(
            symbol="INFY",
            timestamp=_ts(),
            current_price=1500.0,
            setup_family=SetupFamilyType.VWAP_MEAN_REVERSION,
            direction="LONG",
            entry_price=1500.0,
            stop_loss_price=1480.0,
            target_price=1540.0,
            first_passage_probs=probs,
            clustered_se_bps=3.0,
            market_regime="RANGE",
            market_structure_approved=False,
            structure_rejection_reason="Price testing significant resistance band; immediate buy blocked",
            risk_approved=True,
        )

        assert cand.is_actionable is False
        assert cand.decision_status == SelectionDecisionStatus.REJECTED_MARKET_STRUCTURE
        assert cand.direction == "NO_TRADE"
        assert "Price testing significant resistance" in cand.rejection_reasons[0]

    def test_select_top_opportunity_ranking_and_no_trade_fallback(self) -> None:
        """Top opportunity ranks actionable candidate; falls back cleanly to NO_TRADE when all fail."""
        engine = StrategySelectionEngine(friction_bps=14.0)
        probs_bad = FirstPassageProbabilities(p_target_first=0.25, p_stop_first=0.50, p_time_expiry=0.25)
        c1 = engine.evaluate_candidate(
            symbol="TCS",
            timestamp=_ts(),
            current_price=3500.0,
            setup_family=SetupFamilyType.TREND_PULLBACK_CONTINUATION,
            direction="LONG",
            entry_price=3500.0,
            stop_loss_price=3465.0,
            target_price=3550.0,
            first_passage_probs=probs_bad,
        )
        c2 = engine.evaluate_candidate(
            symbol="INFY",
            timestamp=_ts(),
            current_price=1500.0,
            setup_family=SetupFamilyType.STRUCTURAL_BREAKOUT_RETEST,
            direction="SHORT",
            entry_price=1500.0,
            stop_loss_price=1515.0,
            target_price=1470.0,
            first_passage_probs=probs_bad,
        )

        res = engine.select_top_opportunity([c1, c2], timestamp=_ts(), market_regime="RANGE")
        assert res.decision_status == SelectionDecisionStatus.NO_TRADE
        assert res.top_candidate is None
        assert res.qualified_count == 0
        assert "NO_TRADE: All 2 evaluated candidates failed" in res.decision_summary
