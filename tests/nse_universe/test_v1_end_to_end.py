from types import SimpleNamespace

import pandas as pd

from nse_universe.handoff import NSEFinalHandoff
from nse_universe.models import Candidate
from trading.risk.gate import RiskDecisionStatus
from trading.strategy.models import StrategyDecision, StrategyDirection
from v1_signal import V1Signal, build_v1_signal_from_decision


TS = pd.Timestamp("2026-10-05T09:30:00Z")


def _candidate():
    return Candidate(
        rank=1,
        symbol="RELIANCE",
        instrument_key="NSE_EQ|RELIANCE",
        sector="ENERGY",
        sector_status="AVAILABLE",
        price=2500.0,
        change_pct=0.01,
        turnover=10_000_000.0,
        liquidity_score=0.9,
        market_score=0.9,
        sector_score=0.8,
        opportunity_score=0.85,
        direction_hint="LONG",
    )


def _decision():
    prediction = SimpleNamespace(
        timestamp=TS,
        predicted_class="LONG_SUCCESS",
        probabilities=pd.DataFrame(
            [{"LONG_SUCCESS": 0.80, "SHORT_SUCCESS": 0.10, "NO_EDGE": 0.10}]
        ),
        model_version="model-v1",
        feature_version="feature-v1",
        analysis_version="analysis-v1",
        target_version="target-v1",
        calibration_version="cal-v1",
    )
    strategy = StrategyDecision(
        timestamp=TS,
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        strategy_version="strategy-v1",
        rationale="Trend and prediction conditions passed.",
        prediction_class="LONG_SUCCESS",
        prediction_probability=0.80,
        prediction_margin=0.20,
        regime="TREND_UP",
        regime_probability=0.90,
        entry_reference=2500.0,
        stop_reference=2475.0,
        target_reference=2550.0,
        provenance={"data_version": "upstox-live-v1"},
        features={"rvol_20": 1.5},
    )
    risk = SimpleNamespace(
        status=RiskDecisionStatus.APPROVED,
        risk_version="risk-v1",
    )
    risk_context = SimpleNamespace(
        as_of=TS - pd.Timedelta(seconds=2),
        max_age_seconds=30.0,
        market_data_valid=True,
        system_ready=True,
        kill_switch_active=False,
        validation_error=lambda *, observed_at, decision_timestamp: None,
    )
    return SimpleNamespace(
        prediction=prediction,
        strategy=strategy,
        risk_status="APPROVED",
        risk_reason="Risk limits passed.",
        risk_version="risk-v1",
        risk_context=risk_context,
        risk_assessment=SimpleNamespace(
            entry_price=2500.0,
            stop_price=2475.0,
            target_price=2550.0,
        ),
        research_context=SimpleNamespace(as_of=TS - pd.Timedelta(minutes=1), research_stance="POSITIVE"),
        market_context=SimpleNamespace(timestamp=TS),
        sector_context={"sector": "ENERGY"},
        fundamental_context={"available": True},
    )


def test_whole_nse_handoff_to_canonical_v1_signal_is_end_to_end():
    candidate = _candidate()
    decision = _decision()
    candle = SimpleNamespace(timestamp=TS, symbol="RELIANCE")

    handoff = NSEFinalHandoff(
        [candidate],
        portfolio_approved={"RELIANCE": True},
    )
    result = handoff.observe(decision, candle)

    assert result.status == "VALID_SETUP"
    assert result.selected is not None
    assert result.selected.candidate.symbol == "RELIANCE"
    assert result.selected.gates["approved"] is True

    signal = build_v1_signal_from_decision(
        decision,
        valid_until=TS + pd.Timedelta(minutes=5),
        gates=result.selected.gates,
    )
    assert signal.signal is V1Signal.BUY
    assert signal.entry == 2500.0
    assert signal.stop_loss == 2475.0
    assert signal.target == 2550.0
    assert signal.risk_reward == 2.0
    assert signal.level_reasons["entry"]
    assert signal.gates["approved"] is True


def test_whole_nse_handoff_portfolio_veto_becomes_wait():
    candidate = _candidate()
    decision = _decision()
    candle = SimpleNamespace(timestamp=TS, symbol="RELIANCE")

    handoff = NSEFinalHandoff(
        [candidate],
        portfolio_approved={"RELIANCE": False},
    )
    result = handoff.observe(decision, candle)

    assert result.status == "WAIT"
    assert result.selected is None
    evaluation = result.evaluations[0]
    assert evaluation.is_eligible is False

    signal = build_v1_signal_from_decision(
        decision,
        valid_until=TS + pd.Timedelta(minutes=5),
        gates=evaluation.gates,
    )
    assert signal.signal is V1Signal.WAIT
    assert signal.entry is None
    assert signal.stop_loss is None
    assert signal.target is None
