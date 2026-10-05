from types import SimpleNamespace

import pandas as pd

from nse_universe.v1_gates import V1_HARD_GATE_NAMES, build_v1_hard_gate_report


TS = pd.Timestamp.now(tz="UTC") - pd.Timedelta(minutes=1)


def _candidate():
    return SimpleNamespace(
        symbol="AAA",
        instrument_key="NSE_EQ|AAA",
        sector_status="AVAILABLE",
        price=100.0,
    )


def _prediction():
    return SimpleNamespace(
        timestamp=TS,
        analysis_version="AN-v1",
        feature_version="FV-v1",
        probabilities=pd.DataFrame(
            [{"LONG_SUCCESS": 0.70, "SHORT_SUCCESS": 0.10, "NO_EDGE": 0.20}]
        ),
    )


def _decision():
    return SimpleNamespace(
        prediction=_prediction(),
        risk_context=SimpleNamespace(
            as_of=TS - pd.Timedelta(seconds=2),
            max_age_seconds=30.0,
            market_data_valid=True,
            validation_error=lambda *, observed_at, decision_timestamp: None,
            system_ready=True,
            kill_switch_active=False,
        ),
        research_context=SimpleNamespace(as_of=TS - pd.Timedelta(minutes=1)),
        market_context=SimpleNamespace(timestamp=TS),
        sector_context={"sector": "NIFTY_IT"},
        risk_assessment=SimpleNamespace(entry_price=100.0, stop_price=95.0, target_price=110.0),
    )


def _strategy():
    return SimpleNamespace(
        timestamp=TS,
        direction=SimpleNamespace(value="LONG"),
        entry_reference=100.0,
        stop_reference=95.0,
        target_reference=110.0,
    )


def _risk():
    return SimpleNamespace(status=SimpleNamespace(value="APPROVED"))


def test_v1_hard_gate_report_requires_all_named_gates():
    report = build_v1_hard_gate_report(
        candidate=_candidate(),
        strategy=_strategy(),
        risk=_risk(),
        portfolio_approved=True,
        decision=_decision(),
        candle_timestamp=TS,
    )
    assert tuple(report.states) == V1_HARD_GATE_NAMES
    assert report.approved is True
    assert report.failed == ()


def test_v1_hard_gate_portfolio_failure_is_fail_closed():
    report = build_v1_hard_gate_report(
        candidate=_candidate(),
        strategy=_strategy(),
        risk=_risk(),
        portfolio_approved=False,
        decision=_decision(),
        candle_timestamp=TS,
    )
    assert report.approved is False
    assert "portfolio_approved" in report.failed


def test_v1_hard_gate_missing_research_is_wait_condition():
    decision = _decision()
    decision.research_context = None
    report = build_v1_hard_gate_report(
        candidate=_candidate(),
        strategy=_strategy(),
        risk=_risk(),
        portfolio_approved=True,
        decision=decision,
        candle_timestamp=TS,
    )
    assert report.approved is False
    assert "research_valid" in report.failed
