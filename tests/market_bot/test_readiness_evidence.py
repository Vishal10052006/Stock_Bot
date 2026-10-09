""""Operational evidence requirements for Market Bot readiness."""
from dataclasses import replace
from datetime import timedelta

import pandas as pd

from market.bot.orchestrator import MarketBot, MarketBotConfig
from market.bot.readiness import ReadinessEvidence, assess_readiness


def _context():
    ts = pd.date_range("2026-01-01", periods=60, freq="D", tz="UTC")
    frame = pd.DataFrame({"timestamp": ts, "close": range(100, 160)})
    return MarketBot(MarketBotConfig(benchmark="NIFTY", data_version="test")).build(
        benchmark_data=frame
    )


def _complete_evidence(context):
    return ReadinessEvidence(
        decision_timestamp=context.timestamp,
        max_data_age=timedelta(minutes=1),
        source_freshness_verified=True,
        source_coverage_verified=True,
        validation_artifact_id="ci-run-123",
        monitoring_verified=True,
    )


def test_readiness_fails_closed_without_operational_evidence():
    report = assess_readiness(_context())
    assert report.ready_for_review is False
    assert report.operational_evidence_complete is False
    assert any("evidence was not supplied" in reason for reason in report.reasons)


def test_readiness_requires_freshness_coverage_monitoring_and_artifact():
    context = _context()
    report = assess_readiness(context, evidence=_complete_evidence(context))
    assert report.operational_evidence_complete is True
    assert report.no_trade_authority is True


def test_readiness_rejects_future_context_and_missing_monitoring():
    context = _context()
    evidence = ReadinessEvidence(
        decision_timestamp=context.timestamp - timedelta(seconds=1),
        max_data_age=timedelta(minutes=1),
        source_freshness_verified=True,
        source_coverage_verified=True,
        validation_artifact_id="ci-run-123",
        monitoring_verified=False,
    )
    report = assess_readiness(context, evidence=evidence)
    assert report.operational_evidence_complete is False
    assert any("later than decision" in reason for reason in report.reasons)
    assert any("monitoring verification is missing" in reason for reason in report.reasons)


def test_readiness_rejects_unavailable_context_even_with_complete_evidence():
    context = _context()
    unavailable_state = replace(context.state, availability="UNAVAILABLE")
    unavailable_context = replace(context, state=unavailable_state)

    report = assess_readiness(
        unavailable_context,
        evidence=_complete_evidence(unavailable_context),
    )

    assert report.availability_explicit is True
    assert report.operational_evidence_complete is True
    assert report.ready_for_review is False
    assert "market context is unavailable" in report.reasons
