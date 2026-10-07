import pandas as pd
import pytest

from nse_universe.handoff import NSEFinalHandoff
from nse_universe.models import Candidate
from trading.risk.gate import RiskDecisionStatus
from trading.strategy.models import StrategyDecision, StrategyDirection


class _Prediction:
    timestamp = pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=1)
    model_version = "phase9-logistic-v1"
    feature_version = "features-v1"
    analysis_version = "analysis-v1"
    predicted_class = "LONG_SUCCESS"
    probabilities = pd.DataFrame(
        [{"LONG_SUCCESS": 0.72, "SHORT_SUCCESS": 0.10, "NO_EDGE": 0.18}]
    )


class _Candle:
    symbol = "AAA"
    timestamp = _Prediction.timestamp


class _Decision:
    prediction = _Prediction()
    strategy = StrategyDecision(
        timestamp=_Prediction.timestamp,
        symbol="AAA",
        direction=StrategyDirection.LONG,
        strategy_version="STRAT-v1.0",
        rationale="test setup",
        prediction_probability=0.72,
        prediction_margin=0.54,
        prediction_model_version="phase9-logistic-v1",
        feature_version="features-v1",
        entry_reference=100.0,
        stop_reference=95.0,
        target_reference=110.0,
    )
    risk_status = RiskDecisionStatus.APPROVED.value
    risk_reason = "approved"
    risk_version = "RISK-v1"
    research_context = type("Research", (), {"as_of": _Prediction.timestamp - pd.Timedelta(minutes=1)})()
    market_context = type("Market", (), {"timestamp": _Prediction.timestamp})()
    sector_context = {"sector": "NIFTY_IT"}
    fundamental_context = {"available": False}
    risk_context = type(
        "RiskContext",
        (),
        {
            "as_of": _Prediction.timestamp - pd.Timedelta(seconds=1),
            "max_age_seconds": 30.0,
            "market_data_valid": True,
            "system_ready": True,
            "kill_switch_active": False,
            "validation_error": lambda self, *, observed_at, decision_timestamp: None,
        },
    )()


def _candidate(symbol="AAA"):
    return Candidate(
        rank=1,
        symbol=symbol,
        instrument_key=f"NSE_EQ|{symbol}",
        sector="NIFTY_IT",
        price=100.0,
        change_pct=2.0,
        turnover=1_000_000.0,
        liquidity_score=0.9,
        market_score=0.8,
        sector_score=0.7,
        opportunity_score=0.95,
        direction_hint="LONG",
        sector_status="AVAILABLE",
    )


_Decision.research_context = _Decision.research_context
_Decision.market_context = _Decision.market_context
_Decision.sector_context = _Decision.sector_context
_Decision.fundamental_context = _Decision.fundamental_context


def test_u08_selects_only_valid_canonical_setup():
    result = NSEFinalHandoff([_candidate()], portfolio_approved={"AAA": True}).observe(
        _Decision(), _Candle()
    )

    assert result.status == "VALID_SETUP"
    assert result.selected is not None
    assert result.selected.candidate.symbol == "AAA"
    assert result.selected.final_score is not None


def test_u08_blocks_without_portfolio_approval():
    result = NSEFinalHandoff([_candidate()]).observe(_Decision(), _Candle())

    assert result.status == "WAIT"
    assert result.selected is None
    assert "PORTFOLIO_REJECTED" in {
        reason.value for reason in result.evaluations[0].reject_reasons
    }


def test_u08_rejects_unknown_symbol():
    with pytest.raises(ValueError, match="not an NSE handoff candidate"):
        NSEFinalHandoff([_candidate()]).observe(
            _Decision(), type("C", (), {"symbol": "BBB", "timestamp": _Candle.timestamp})()
        )


def test_u08_blocks_without_live_risk_context():
    decision = type(
        "Decision",
        (),
        {
            "prediction": _Prediction(),
            "strategy": _Decision.strategy,
            "risk_status": RiskDecisionStatus.APPROVED.value,
            "risk_reason": "approved",
            "risk_version": "RISK-v1",
            "risk_context": None,
        },
    )()
    result = NSEFinalHandoff([_candidate()], portfolio_approved={"AAA": True}).observe(
        decision, _Candle()
    )
    assert result.status == "WAIT"


def test_u08_rehydrates_serialized_candidate_mapping():
    result = NSEFinalHandoff(
        [_candidate().as_dict()],
        portfolio_approved={"AAA": True},
    ).observe(_Decision(), _Candle())

    assert result.status == "VALID_SETUP"
    assert result.selected is not None
    assert result.selected.candidate.symbol == "AAA"
