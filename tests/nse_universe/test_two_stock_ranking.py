"""Tests for multi-stock candidate selection, 2-setup limit, and deterministic ranking."""

from __future__ import annotations

import pandas as pd
import pytest

from nse_universe.final_decision import (
    FinalCandidateEngine,
    FinalCandidateEvaluation,
    FinalCandidateInput,
    FinalCandidateResult,
    FinalEligibility,
    FinalRejectReason,
)
from nse_universe.models import Candidate
from nse_universe.v1_gates import V1HardGateReport
from trading.risk.gate import RiskDecision, RiskDecisionStatus
from trading.strategy.models import StrategyDecision, StrategyDirection


TS = pd.Timestamp("2026-10-14 09:45:00+05:30")


def _make_candidate(symbol: str, rank: int = 1, sector: str = "IT", score: float = 0.9, price: float = 100.0) -> Candidate:
    return Candidate(
        rank=rank,
        symbol=symbol,
        instrument_key=f"NSE_EQ|{symbol}",
        sector=sector,
        price=price,
        change_pct=0.02,
        turnover=1_000_000.0,
        liquidity_score=0.9,
        market_score=0.9,
        sector_score=0.8,
        opportunity_score=score,
        direction_hint="LONG",
        sector_status="AVAILABLE",
    )


def _make_strategy(symbol: str, direction: StrategyDirection = StrategyDirection.LONG, probability: float = 0.85, margin: float = 0.25) -> StrategyDecision:
    if direction is StrategyDirection.LONG:
        entry, stop, target = 100.0, 95.0, 110.0  # R:R = 15/5 = 3.0
    else:
        entry, stop, target = 100.0, 105.0, 90.0  # R:R = 10/5 = 2.0
    return StrategyDecision(
        timestamp=TS,
        symbol=symbol,
        direction=direction,
        strategy_version="STRAT-v1.0",
        rationale="validated trend opportunity",
        prediction_probability=probability,
        prediction_margin=margin,
        prediction_model_version="model-v1",
        feature_version="features-v1",
        entry_reference=entry,
        stop_reference=stop,
        target_reference=target,
    )


def _make_risk(symbol: str, status: RiskDecisionStatus = RiskDecisionStatus.APPROVED, direction: StrategyDirection = StrategyDirection.LONG) -> RiskDecision:
    return RiskDecision(
        timestamp=TS,
        symbol=symbol,
        status=status,
        strategy_direction=direction,
        reason="risk gate passed",
        approved_quantity=1.0 if status is RiskDecisionStatus.APPROVED else 0.0,
        approved_notional=100.0 if status is RiskDecisionStatus.APPROVED else 0.0,
    )


def _make_item(
    symbol: str = "AAA",
    rank: int = 1,
    sector: str = "IT",
    score: float = 0.9,
    direction: StrategyDirection = StrategyDirection.LONG,
    risk_status: RiskDecisionStatus = RiskDecisionStatus.APPROVED,
    portfolio_approved: bool = True,
    evidence_complete: bool = True,
) -> FinalCandidateInput:
    c = _make_candidate(symbol=symbol, rank=rank, sector=sector, score=score)
    s = _make_strategy(symbol=symbol, direction=direction)
    r = _make_risk(symbol=symbol, status=risk_status, direction=direction)
    gates = V1HardGateReport(
        states={
            "tradable": True,
            "data_fresh": True,
            "causal": True,
            "research_valid": True,
            "analysis_valid": True,
            "prediction_valid": True,
            "strategy_approved": True,
            "risk_approved": risk_status is RiskDecisionStatus.APPROVED,
            "portfolio_approved": portfolio_approved,
            "entry_sl_target_valid": True,
            "rr_valid": True,
        },
        reasons={},
    )
    return FinalCandidateInput(
        candidate=c,
        strategy=s,
        risk=r,
        portfolio_approved=portfolio_approved,
        evidence_complete=evidence_complete,
        gate_report=gates,
    )


def test_zero_eligible_candidates_returns_empty_tuple_and_none_selected():
    """No eligible candidate: selected_candidates is () and selected is None."""
    items = [
        _make_item("AAA", portfolio_approved=False),
        _make_item("BBB", risk_status=RiskDecisionStatus.REJECTED),
    ]
    result = FinalCandidateEngine().rank(items)
    assert result.status == "WAIT"
    assert result.selected is None
    assert result.selected_candidates == ()
    assert len(result.eligible) == 0


def test_one_eligible_candidate_selects_exactly_one():
    """Single eligible candidate: selected_candidates has length 1, selected matches selected_candidates[0]."""
    items = [
        _make_item("AAA", score=0.85),
        _make_item("BBB", portfolio_approved=False),
    ]
    result = FinalCandidateEngine().rank(items)
    assert result.status == "VALID_SETUP"
    assert len(result.selected_candidates) == 1
    assert result.selected_candidates[0].candidate.symbol == "AAA"
    assert result.selected is result.selected_candidates[0]


def test_two_eligible_candidates_selects_exactly_two():
    """Two eligible candidates: selected_candidates has length 2, selected is top candidate."""
    items = [
        _make_item("AAA", score=0.90, rank=1, sector="IT"),
        _make_item("BBB", score=0.80, rank=2, sector="BANK"),
    ]
    result = FinalCandidateEngine().rank(items)
    assert result.status == "VALID_SETUP"
    assert len(result.selected_candidates) == 2
    assert result.selected_candidates[0].candidate.symbol == "AAA"
    assert result.selected_candidates[1].candidate.symbol == "BBB"
    assert result.selected is result.selected_candidates[0]


def test_three_eligible_candidates_capped_at_two():
    """Three or more eligible candidates: selected_candidates is strictly capped at 2."""
    items = [
        _make_item("AAA", score=0.95, rank=1, sector="IT"),
        _make_item("BBB", score=0.85, rank=2, sector="BANK"),
        _make_item("CCC", score=0.75, rank=3, sector="AUTO"),
    ]
    result = FinalCandidateEngine().rank(items)
    assert result.status == "VALID_SETUP"
    assert len(result.selected_candidates) == 2
    assert [c.candidate.symbol for c in result.selected_candidates] == ["AAA", "BBB"]
    assert len(result.eligible) == 3


def test_supports_both_buy_and_short_opportunities():
    """System supports both BUY (LONG) and SHORT directions simultaneously in selection."""
    long_item = _make_item("AAA", score=0.90, direction=StrategyDirection.LONG, sector="IT")
    short_item = _make_item("BBB", score=0.85, direction=StrategyDirection.SHORT, sector="BANK")
    result = FinalCandidateEngine().rank([long_item, short_item])
    assert len(result.selected_candidates) == 2
    assert result.selected_candidates[0].direction == "LONG"
    assert result.selected_candidates[1].direction == "SHORT"


def test_sector_concentration_filtering_when_disabled_allows_diversified_pick():
    """When allow_same_sector=False, second candidate with same sector as first is rejected in favor of diversified candidate."""
    items = [
        _make_item("AAA", score=0.95, rank=1, sector="IT"),
        _make_item("BBB", score=0.90, rank=2, sector="IT"),      # Same sector
        _make_item("CCC", score=0.80, rank=3, sector="AUTO"),    # Diversified
    ]
    result = FinalCandidateEngine().rank(items, allow_same_sector=False)
    assert len(result.selected_candidates) == 2
    assert [c.candidate.symbol for c in result.selected_candidates] == ["AAA", "CCC"]


def test_final_candidate_result_as_dict_contract():
    """FinalCandidateResult.as_dict() serializes selected_candidates, selected, eligible, and status."""
    items = [
        _make_item("AAA", score=0.90, rank=1, sector="IT"),
        _make_item("BBB", score=0.80, rank=2, sector="BANK"),
    ]
    res = FinalCandidateEngine().rank(items)
    d = res.as_dict()
    assert d["status"] == "VALID_SETUP"
    assert d["selected"]["symbol"] == "AAA"
    assert len(d["selected_candidates"]) == 2
    assert d["selected_candidates"][0]["symbol"] == "AAA"
    assert d["selected_candidates"][1]["symbol"] == "BBB"
    assert len(d["eligible"]) == 2


def test_final_candidate_result_validation_caps_at_two():
    """FinalCandidateResult enforces max 2 candidates in selected_candidates."""
    evals = tuple(
        FinalCandidateEvaluation(
            candidate=_make_candidate(f"SYM{i}"),
            eligibility=FinalEligibility.ELIGIBLE,
            final_score=0.9 - (i * 0.1),
            reject_reasons=(),
            strategy_version="v1",
            risk_version="v1",
            portfolio_approved=True,
            provenance={},
        )
        for i in range(3)
    )
    with pytest.raises(ValueError, match="at most 2"):
        FinalCandidateResult(
            evaluations=evals,
            eligible=evals,
            selected_candidates=evals,  # 3 items -> illegal
        )

