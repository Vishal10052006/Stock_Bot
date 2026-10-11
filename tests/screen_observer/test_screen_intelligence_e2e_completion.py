"""End-to-end integration and completion tests for STOCK_BOT Screen Intelligence.

Validates:
- ScreenIntelligenceContext and downstream analysis adapter
- ScreenEvidenceTimeline (bounded buffer, deduplication, thread-safety, persistence)
- ScreenAlertManager (multi-condition detection, auto-recovery, cooldown)
- Decision explanation synthesizer (9 audit questions, narrative generation)
- Live review snapshot serialization & cross-engine evidence view
- Safety invariants: strictly OBSERVATION_ONLY, broker_orders = 0, no synthetic orders
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import pandas as pd
import pytest

from screen_observer.alerts import ScreenAlert, ScreenAlertManager
from screen_observer.contracts import (
    CandleObservation,
    ChartObservation,
    FieldUncertainty,
    ObserverState,
    OrderFormObservation,
    ScreenConfidence,
    ScreenObservation,
    VisibleTradeFields,
    VisualContext,
    WindowObservation,
)
from screen_observer.explanation import (
    ScreenDecisionExplanation,
    explain_screen_decision,
)
from screen_observer.integration import (
    ScreenIntelligenceContext,
    get_screen_intelligence_context,
    screen_context_for_analysis,
)
from screen_observer.multi_timeframe import (
    ContradictionSeverity,
    CrossTimeframeContradiction,
    CrossTimeframeContradictionCode,
    MultiTimeframeAnalysisContext,
)
from screen_observer.structure import (
    ChartStructureInterpretation,
    SupportResistanceZone,
    TrendStructure,
)
from screen_observer.timeline import (
    ScreenEvidenceTimeline,
    ScreenTimelineEvent,
)


@pytest.fixture
def sample_observation() -> ScreenObservation:
    now = pd.Timestamp("2026-10-11 10:00:00", tz="UTC")
    return ScreenObservation(
        observed_at=now,
        target_window=WindowObservation(
            title="ITC 5m TradingView — Upstox Desktop",
            application="TradingView",
            left=0,
            top=0,
            width=1920,
            height=1080,
        ),
        chart=ChartObservation(
            detected=True,
            left=100,
            top=60,
            width=1720,
            height=920,
            confidence=0.95,
        ),
        confidence=ScreenConfidence(
            overall=0.96,
            symbol=0.98,
            timeframe=0.95,
            chart=0.95,
            candles=0.92,
            indicators=0.90,
            ocr=0.96,
        ),
        symbol="ITC",
        timeframe="5m",
        candles=CandleObservation(
            bullish=18,
            bearish=12,
            confidence=0.92,
        ),
        trade_fields=VisibleTradeFields(
            ltp=262.45,
            order_status="NONE",
            confidence=0.96,
        ),
        order_form=OrderFormObservation(
            detected=False,
            button_label="BUY",
            has_input_fields=False,
            confidence=0.90,
        ),
        indicators=("VWAP", "EMA(9)", "EMA(21)", "RSI(14)"),
    )


# ---------------------------------------------------------------------------
# 1. ScreenIntelligenceContext & Adapter Tests
# ---------------------------------------------------------------------------


def test_screen_intelligence_context_creation(sample_observation: ScreenObservation) -> None:
    now = pd.Timestamp("2026-10-11 10:00:10", tz="UTC")
    context = get_screen_intelligence_context(
        sample_observation,
        market_symbol="ITC",
        market_timeframe="5m",
        decision_timestamp=now,
        market_price=262.45,
        max_age_seconds=30.0,
    )

    assert isinstance(context, ScreenIntelligenceContext)
    assert context.authority == "OBSERVATION_ONLY"
    assert context.usable is True
    assert context.symbol == "ITC"
    assert context.timeframe == "5m"
    assert context.screen_ltp == 262.45
    assert context.reconciliation.status == "MATCH"
    assert context.structure.trend in (TrendStructure.UPTREND, TrendStructure.RANGE_BOUND, TrendStructure.AMBIGUOUS)

    # Serializability
    serialized = context.as_dict()
    assert isinstance(serialized, dict)
    assert serialized["authority"] == "OBSERVATION_ONLY"
    json_str = json.dumps(serialized)
    assert len(json_str) > 0


def test_screen_intelligence_context_authority_lock() -> None:
    now = pd.Timestamp("2026-10-11 10:00:00", tz="UTC")
    ctx = VisualContext(
        observed_at=now,
        symbol="ITC",
        timeframe="5m",
        indicators=(),
        chart_detected=True,
        candle_observation=CandleObservation(10, 5, 0.9),
        confidence=ScreenConfidence(0.9),
    )
    # Attempting to assign trading execution authority must fail closed
    with pytest.raises(ValueError, match="strictly be OBSERVATION_ONLY"):
        ScreenIntelligenceContext(
            observed_at=now,
            decision_timestamp=now,
            visual_context=ctx,
            analysis_context=None,  # type: ignore
            reconciliation=None,    # type: ignore
            structure=None,         # type: ignore
            multi_timeframe=None,
            symbol="ITC",
            timeframe="5m",
            market_price=262.45,
            screen_ltp=262.45,
            usable=True,
            authority="BROKER_ORDER_EXECUTOR",
        )


def test_downstream_analysis_adapter(sample_observation: ScreenObservation) -> None:
    now = pd.Timestamp("2026-10-11 10:00:05", tz="UTC")
    context = get_screen_intelligence_context(
        sample_observation,
        market_symbol="ITC",
        market_timeframe="5m",
        decision_timestamp=now,
        market_price=262.45,
    )

    adapter_payload = screen_context_for_analysis(context)
    assert adapter_payload["authority"] == "OBSERVATION_ONLY"
    assert adapter_payload["visual_available"] is True
    assert adapter_payload["observed_symbol"] == "ITC"
    assert adapter_payload["observed_timeframe"] == "5m"
    assert adapter_payload["screen_ltp"] == 262.45
    assert adapter_payload["reconciliation_status"] == "MATCH"
    assert adapter_payload["order_form_detected"] is False


# ---------------------------------------------------------------------------
# 2. ScreenEvidenceTimeline Tests
# ---------------------------------------------------------------------------


def test_timeline_bounded_ring_buffer(tmp_path: Path) -> None:
    persist_file = tmp_path / "test_timeline.jsonl"
    timeline = ScreenEvidenceTimeline(
        max_events=5,
        dedup_window_seconds=0.01,
        persist_path=persist_file,
    )

    for i in range(10):
        t = pd.Timestamp(f"2026-10-11 10:00:{i:02d}", tz="UTC")
        timeline.record_event(
            event_type="TEST_EVENT",
            message=f"Event {i}",
            timestamp=t,
        )

    recent = timeline.get_recent_events(limit=10)
    assert len(recent) == 5
    # Most recent should be Event 9
    assert recent[0].message == "Event 9"
    assert recent[-1].message == "Event 5"

    # Verify persisted reload
    reloaded = ScreenEvidenceTimeline(max_events=5, persist_path=persist_file)
    reloaded_events = reloaded.get_recent_events(limit=10)
    assert len(reloaded_events) == 5
    assert reloaded_events[0].message == "Event 9"


def test_timeline_deduplication() -> None:
    timeline = ScreenEvidenceTimeline(max_events=10, dedup_window_seconds=2.0)
    t0 = pd.Timestamp("2026-10-11 10:00:00", tz="UTC")
    t1 = pd.Timestamp("2026-10-11 10:00:01", tz="UTC")
    t2 = pd.Timestamp("2026-10-11 10:00:05", tz="UTC")

    # Record first event
    ev1 = timeline.record_event("TICK", "Price 100", timestamp=t0)
    assert ev1 is not None

    # Immediate duplicate within 2s window -> suppressed
    ev2 = timeline.record_event("TICK", "Price 100", timestamp=t1)
    assert ev2 is None
    assert len(timeline.get_recent_events()) == 1

    # After cooldown expires -> allowed
    ev3 = timeline.record_event("TICK", "Price 100", timestamp=t2)
    assert ev3 is not None
    assert len(timeline.get_recent_events()) == 2


def test_timeline_concurrency() -> None:
    timeline = ScreenEvidenceTimeline(max_events=100, dedup_window_seconds=0.0)

    def worker(worker_id: int):
        for i in range(20):
            timeline.record_event(
                "CONCURRENT",
                f"Worker {worker_id} event {i}",
                timestamp=pd.Timestamp.now(tz="UTC"),
            )

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    events = timeline.get_recent_events(limit=100)
    assert len(events) == 100


# ---------------------------------------------------------------------------
# 3. ScreenAlertManager Tests
# ---------------------------------------------------------------------------


def test_alert_manager_conditions(sample_observation: ScreenObservation) -> None:
    manager = ScreenAlertManager(
        price_mismatch_pct_threshold=0.015,
        max_age_seconds=20.0,
    )
    t_now = pd.Timestamp("2026-10-11 10:00:05", tz="UTC")

    # 1. Nominal case -> 0 alerts
    ctx = get_screen_intelligence_context(
        sample_observation,
        market_symbol="ITC",
        market_timeframe="5m",
        decision_timestamp=t_now,
        market_price=262.45,
    )
    alerts = manager.evaluate(ctx, now=t_now)
    assert len(alerts) == 0

    # 2. Window missing alert
    alerts_missing = manager.evaluate(None, observer_state=ObserverState.NO_WINDOW, now=t_now)
    assert any(a.alert_type == "WINDOW_NOT_FOUND" for a in alerts_missing)

    # 3. Stale observation alert
    t_stale = pd.Timestamp("2026-10-11 10:01:00", tz="UTC")  # 55s later
    alerts_stale = manager.evaluate(ctx, now=t_stale)
    assert any(a.alert_type == "STALE_OBSERVATION" for a in alerts_stale)

    # 4. Price mismatch alert
    ctx_mismatch = get_screen_intelligence_context(
        sample_observation,
        market_symbol="ITC",
        market_timeframe="5m",
        decision_timestamp=t_now,
        market_price=250.00,  # 5% deviation
    )
    alerts_price = manager.evaluate(ctx_mismatch, now=t_now)
    assert any(a.alert_type == "PRICE_MISMATCH" for a in alerts_price)

    # 5. Auto-recovery when nominal context returns
    alerts_recovered = manager.evaluate(ctx, now=t_now)
    assert len(alerts_recovered) == 0


def test_alert_order_form_safe_reminder(sample_observation: ScreenObservation) -> None:
    # When order form is visible, alert is informational and reminds that broker is locked
    obs_with_form = ScreenObservation(
        observed_at=sample_observation.observed_at,
        target_window=sample_observation.target_window,
        chart=sample_observation.chart,
        confidence=sample_observation.confidence,
        symbol=sample_observation.symbol,
        timeframe=sample_observation.timeframe,
        candles=sample_observation.candles,
        trade_fields=sample_observation.trade_fields,
        order_form=OrderFormObservation(
            detected=True,
            button_label="BUY MARKET",
            has_input_fields=True,
            confidence=0.95,
        ),
    )
    t_now = pd.Timestamp("2026-10-11 10:00:05", tz="UTC")
    ctx = get_screen_intelligence_context(
        obs_with_form,
        market_symbol="ITC",
        market_timeframe="5m",
        decision_timestamp=t_now,
        market_price=262.45,
    )
    manager = ScreenAlertManager()
    alerts = manager.evaluate(ctx, now=t_now)
    of_alert = next((a for a in alerts if a.alert_type == "ORDER_FORM_DETECTED"), None)
    assert of_alert is not None
    assert of_alert.severity == "INFO"
    assert "broker_orders=0" in of_alert.description


# ---------------------------------------------------------------------------
# 4. Decision Explanation & Narrative Tests
# ---------------------------------------------------------------------------


def test_decision_explanation_synthesis(sample_observation: ScreenObservation) -> None:
    t_now = pd.Timestamp("2026-10-11 10:00:05", tz="UTC")
    ctx = get_screen_intelligence_context(
        sample_observation,
        market_symbol="ITC",
        market_timeframe="5m",
        decision_timestamp=t_now,
        market_price=262.45,
    )

    explanation = explain_screen_decision(ctx)
    assert isinstance(explanation, ScreenDecisionExplanation)
    assert explanation.verdict == "CONFIRMED"
    assert explanation.authority == "OBSERVATION_ONLY"
    assert explanation.broker_locked is True
    assert "ITC" in explanation.summary
    assert len(explanation.reliable_fields) > 0
    assert "### Screen Intelligence Review:" in explanation.narrative_markdown
    assert "broker_orders = 0" in explanation.narrative_markdown

    # Serializability
    exp_dict = explanation.as_dict()
    assert isinstance(exp_dict, dict)
    assert json.dumps(exp_dict)


def test_decision_explanation_contradiction_handling(sample_observation: ScreenObservation) -> None:
    t_now = pd.Timestamp("2026-10-11 10:00:05", tz="UTC")
    # Simulate higher timeframe with critical contradiction
    higher_structure = ChartStructureInterpretation(
        symbol="ITC",
        timeframe="1h",
        trend=TrendStructure.DOWNTREND,
        confidence=0.85,
    )
    primary_structure = ChartStructureInterpretation(
        symbol="ITC",
        timeframe="5m",
        trend=TrendStructure.UPTREND,
        confidence=0.85,
    )
    contradiction = CrossTimeframeContradiction(
        code=CrossTimeframeContradictionCode.TREND_CONTRADICTION,
        severity=ContradictionSeverity.CRITICAL,
        primary_timeframe="5m",
        secondary_timeframe="1h",
        message="5m UPTREND directly conflicts with 1h DOWNTREND",
    )
    mtf_ctx = MultiTimeframeAnalysisContext(
        symbol="ITC",
        primary_timeframe="5m",
        higher_timeframe="1h",
        primary_structure=primary_structure,
        higher_structure=higher_structure,
        contradictions=(contradiction,),
        directional_alignment="CONTRADICTION",
        quality_status="INVALID",
    )

    ctx = ScreenIntelligenceContext(
        observed_at=t_now,
        decision_timestamp=t_now,
        visual_context=sample_observation,  # type: ignore
        analysis_context=None,              # type: ignore
        reconciliation=sample_observation,  # type: ignore
        structure=primary_structure,
        multi_timeframe=mtf_ctx,
        symbol="ITC",
        timeframe="5m",
        market_price=262.45,
        screen_ltp=262.45,
        usable=False,
    )

    explanation = explain_screen_decision(ctx)
    assert explanation.verdict == "CONTRADICTED"
    assert "conflicts" in explanation.summary.lower()


# ---------------------------------------------------------------------------
# 5. Full Pipeline & Snapshot Integrity Verification
# ---------------------------------------------------------------------------


def test_operator_snapshot_screen_intelligence_payload() -> None:
    from scripts.publish_live_review_snapshot import _build_authoritative_screen_intelligence

    now_iso = "2026-10-11T10:00:00+00:00"
    dec_iso = "2026-10-11T10:00:00+00:00"
    candles = [
        {"timestamp": "2026-10-11T09:45:00Z", "open": 260.0, "high": 261.0, "low": 259.8, "close": 260.5, "volume": 10000},
        {"timestamp": "2026-10-11T09:50:00Z", "open": 260.5, "high": 262.0, "low": 260.2, "close": 261.8, "volume": 15000},
        {"timestamp": "2026-10-11T09:55:00Z", "open": 261.8, "high": 262.6, "low": 261.5, "close": 262.45, "volume": 20000},
    ]

    meta_obs, intel_full = _build_authoritative_screen_intelligence(
        now_iso=now_iso,
        symbol="ITC",
        price=262.45,
        decision_time_iso=dec_iso,
        canonical_candles=candles,
    )

    # Check meta_obs backward-compatibility
    assert meta_obs["authority"] == "OBSERVATION_ONLY"
    assert meta_obs["screen_symbol"] == "ITC"
    assert meta_obs["screen_ltp"] == 262.45
    assert meta_obs["reconciliation_status"] == "MATCH"

    # Check rich intel_full
    assert intel_full["status"] == "READY"
    assert "context" in intel_full
    assert "explanation" in intel_full
    assert "alerts" in intel_full
    assert "timeline" in intel_full
    assert intel_full["explanation"]["verdict"] == "CONFIRMED"

    # Strict JSON serializability test
    serialized = json.dumps({"meta": meta_obs, "intel": intel_full})
    assert len(serialized) > 0
    deserialized = json.loads(serialized)
    assert deserialized["intel"]["explanation"]["verdict"] == "CONFIRMED"
