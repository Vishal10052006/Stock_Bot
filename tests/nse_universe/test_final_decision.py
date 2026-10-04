import pandas as pd
import pytest

from nse_universe.final_decision import (
    FinalCandidateEngine,
    FinalCandidateInput,
    FinalEligibility,
    FinalRejectReason,
)
from nse_universe.models import Candidate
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


def strategy(symbol="AAA", direction=StrategyDirection.LONG, probability=0.8, margin=0.2, entry=100.0, stop=98.0, target=104.0):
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


def test_missing_entry_is_hard_gate():
    result = FinalCandidateEngine().rank(
        [item(strategy=strategy(entry=None))]
    )
    assert result.selected is None
    assert FinalRejectReason.ENTRY_INVALID in result.evaluations[0].reject_reasons


def test_invalid_long_level_geometry_is_hard_gate():
    result = FinalCandidateEngine().rank(
        [item(strategy=strategy(stop=101.0, target=104.0))]
    )
    assert result.selected is None
    assert FinalRejectReason.RISK_REWARD_INVALID in result.evaluations[0].reject_reasons


def test_invalid_short_level_geometry_is_hard_gate():
    result = FinalCandidateEngine().rank(
        [item(
            candidate=candidate(),
            strategy=strategy(direction=StrategyDirection.SHORT, entry=100.0, stop=98.0, target=95.0),
            risk=risk(),
        )]
    )
    assert result.selected is None
    assert FinalRejectReason.RISK_REWARD_INVALID in result.evaluations[0].reject_reasons


def test_valid_trade_levels_produce_deterministic_risk_reward():
    result = FinalCandidateEngine().rank([item()])
    selected = result.selected
    assert selected is not None
    assert selected.entry == pytest.approx(100.0)
    assert selected.stop_loss == pytest.approx(98.0)
    assert selected.target == pytest.approx(104.0)
    assert selected.risk_reward == pytest.approx(2.0)


def test_selected_setup_exports_complete_trade_contract():
    result = FinalCandidateEngine().rank([item()])
    selected = result.selected
    assert selected is not None

    payload = selected.as_dict()

    assert payload["symbol"] == "AAA"
    assert payload["direction"] == "LONG"
    assert payload["entry"] == pytest.approx(100.0)
    assert payload["stop_loss"] == pytest.approx(98.0)
    assert payload["target"] == pytest.approx(104.0)
    assert payload["risk_reward"] == pytest.approx(2.0)
    assert payload["strategy_reason"] == "validated trend opportunity"
    assert payload["prediction_probability"] == pytest.approx(0.8)
    assert payload["prediction_edge"] == pytest.approx(0.2)
    assert payload["risk_status"] == RiskDecisionStatus.APPROVED.value


def test_missing_target_is_hard_gate():
    result = FinalCandidateEngine().rank(
        [item(strategy=strategy(target=None))]
    )
    assert result.selected is None
    assert FinalRejectReason.TARGET_INVALID in result.evaluations[0].reject_reasons
