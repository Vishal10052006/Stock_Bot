import pandas as pd
import pytest

from nse_universe.final_decision import (
    FinalCandidateEngine,
    FinalCandidateInput,
    FinalEligibility,
    FinalRejectReason,
)
from nse_universe.models import Candidate
from nse_universe.v1_gates import V1HardGateReport
from trading.risk.gate import RiskDecision, RiskDecisionStatus
from trading.strategy.models import StrategyDecision, StrategyDirection


TS = pd.Timestamp("2026-10-04 10:00:00+05:30")


def candidate(symbol="AAA", score=0.9):
    return Candidate(
        rank=1,
        symbol=symbol,
        instrument_key=f"NSE_EQ|{symbol}",
        sector="IT",
        price=100.0,
        change_pct=0.02,
        turnover=1_000_000.0,
        liquidity_score=0.9,
        market_score=0.9,
        sector_score=0.8,
        opportunity_score=score,
        direction_hint="LONG",
        sector_status="AVAILABLE",
    )


def strategy(symbol="AAA", direction=StrategyDirection.LONG, probability=0.8, margin=0.2):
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
        entry_reference=100.0,
        stop_reference=95.0,
        target_reference=107.5,
    )


def risk(symbol="AAA", status=RiskDecisionStatus.APPROVED):
    return RiskDecision(
        timestamp=TS,
        symbol=symbol,
        status=status,
        strategy_direction=StrategyDirection.LONG,
        reason="risk gate result",
        approved_quantity=1.0 if status is RiskDecisionStatus.APPROVED else 0.0,
        approved_notional=100.0 if status is RiskDecisionStatus.APPROVED else 0.0,
    )


def item(**kwargs):
    c = kwargs.pop("candidate", candidate())
    s = kwargs.pop("strategy", strategy(c.symbol))
    r = kwargs.pop("risk", risk(c.symbol))
    return FinalCandidateInput(
        candidate=c,
        strategy=s,
        risk=r,
        portfolio_approved=kwargs.pop("portfolio_approved", True),
        evidence_complete=kwargs.pop("evidence_complete", True),
        gate_report=kwargs.pop(
            "gate_report",
            V1HardGateReport(
                states={
                    "tradable": True,
                    "data_fresh": True,
                    "causal": True,
                    "research_valid": True,
                    "analysis_valid": True,
                    "prediction_valid": True,
                    "strategy_approved": True,
                    "risk_approved": True,
                    "portfolio_approved": True,
                    "entry_sl_target_valid": True,
                    "rr_valid": True,
                },
                reasons={},
            ),
        ),
        **kwargs,
    )


def test_valid_candidate_is_eligible():
    result = FinalCandidateEngine().rank([item()])
    assert result.status == "VALID_SETUP"
    assert result.selected is not None
    assert result.selected.eligibility is FinalEligibility.ELIGIBLE


def test_strategy_no_trade_is_hard_gate():
    result = FinalCandidateEngine().rank(
        [item(strategy=strategy(direction=StrategyDirection.NO_TRADE, probability=0.8, margin=0.2))]
    )
    assert result.selected is None
    assert FinalRejectReason.STRATEGY_NO_TRADE in result.evaluations[0].reject_reasons


def test_risk_rejection_is_hard_gate():
    result = FinalCandidateEngine().rank([item(risk=risk(status=RiskDecisionStatus.REJECTED))])
    assert result.selected is None
    assert FinalRejectReason.RISK_REJECTED in result.evaluations[0].reject_reasons


def test_portfolio_rejection_is_hard_gate():
    result = FinalCandidateEngine().rank([item(portfolio_approved=False)])
    assert result.selected is None
    assert FinalRejectReason.PORTFOLIO_REJECTED in result.evaluations[0].reject_reasons


def test_prediction_evidence_is_required():
    result = FinalCandidateEngine().rank(
        [item(strategy=strategy(probability=None, margin=None))]
    )
    assert result.selected is None
    assert FinalRejectReason.PREDICTION_EVIDENCE_MISSING in result.evaluations[0].reject_reasons


def test_future_prediction_timestamp_is_rejected():
    result = FinalCandidateEngine().rank(
        [item(prediction_timestamp=TS + pd.Timedelta(minutes=1))]
    )
    assert result.selected is None
    assert FinalRejectReason.TIMESTAMP_MISMATCH in result.evaluations[0].reject_reasons


def test_symbol_mismatch_is_rejected():
    result = FinalCandidateEngine().rank(
        [item(strategy=strategy(symbol="BBB"))]
    )
    assert result.selected is None
    assert FinalRejectReason.SYMBOL_MISMATCH in result.evaluations[0].reject_reasons


def test_no_eligible_candidates_returns_wait():
    result = FinalCandidateEngine().rank(
        [item(portfolio_approved=False), item(risk=risk(status=RiskDecisionStatus.REJECTED))]
    )
    assert result.status == "WAIT"
    assert result.selected is None


def test_deterministic_ranking_selects_highest_final_score():
    result = FinalCandidateEngine().rank(
        [
            item(candidate=candidate("AAA", 0.70), strategy=strategy("AAA", probability=0.70, margin=0.10), risk=risk("AAA")),
            item(candidate=candidate("BBB", 0.95), strategy=strategy("BBB", probability=0.95, margin=0.30), risk=risk("BBB")),
        ]
    )
    assert [x.candidate.symbol for x in result.eligible] == ["BBB", "AAA"]
    assert result.selected.candidate.symbol == "BBB"


def test_evidence_incomplete_is_hard_gate():
    result = FinalCandidateEngine().rank([item(evidence_complete=False)])
    assert result.selected is None
    assert FinalRejectReason.EVIDENCE_INCOMPLETE in result.evaluations[0].reject_reasons


def test_invalid_levels_are_hard_gates():
    bad = strategy()
    bad = StrategyDecision(
        timestamp=bad.timestamp,
        symbol=bad.symbol,
        direction=bad.direction,
        strategy_version=bad.strategy_version,
        rationale=bad.rationale,
        prediction_probability=bad.prediction_probability,
        prediction_margin=bad.prediction_margin,
        prediction_model_version=bad.prediction_model_version,
        feature_version=bad.feature_version,
        entry_reference=100.0,
        stop_reference=101.0,
        target_reference=107.5,
    )
    result = FinalCandidateEngine().rank([item(strategy=bad)])
    assert result.selected is None
    assert FinalRejectReason.RISK_REWARD_INVALID in result.evaluations[0].reject_reasons


def test_rr_is_part_of_final_score():
    first = item()
    higher_rr = StrategyDecision(
        timestamp=TS,
        symbol="AAA",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="validated trend opportunity",
        prediction_probability=0.8,
        prediction_margin=0.2,
        prediction_model_version="model-v1",
        feature_version="features-v1",
        entry_reference=100.0,
        stop_reference=95.0,
        target_reference=115.0,
    )
    second = item(candidate=candidate("BBB", 0.9), strategy=StrategyDecision(
        timestamp=TS,
        symbol="BBB",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="validated trend opportunity",
        prediction_probability=0.8,
        prediction_margin=0.2,
        prediction_model_version="model-v1",
        feature_version="features-v1",
        entry_reference=100.0,
        stop_reference=95.0,
        target_reference=115.0,
    ), risk=risk("BBB"))
    result = FinalCandidateEngine().rank([first, second])
    assert result.selected is not None
    assert result.selected.candidate.symbol == "BBB"
