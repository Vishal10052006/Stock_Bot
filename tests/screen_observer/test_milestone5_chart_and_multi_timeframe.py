"""Deterministic tests for Screen Observer Milestone 5: Chart & Multi-Timeframe Analytical Interpretation (S02, S03, S10)."""

import pandas as pd
import pytest

from screen_observer.contracts import (
    CandleObservation,
    ChartObservation,
    ScreenConfidence,
    ScreenObservation,
    VisualContext,
)
from screen_observer.structure import (
    ChartStructureInterpretation,
    PriceExtremum,
    SupportResistanceZone,
    TrendStructure,
    interpret_chart_structure,
)
from screen_observer.multi_timeframe import (
    ContradictionSeverity,
    CrossTimeframeContradiction,
    CrossTimeframeContradictionCode,
    MultiTimeframeAnalysisContext,
    evaluate_multi_timeframe_context,
)


def _sample_ohlcv(trend: str = "up", n: int = 30) -> pd.DataFrame:
    base = 1000.0
    records = []
    # Generate waveform with peaks at indices 5 and 15, trough at 10
    pattern = [
        10, 12, 14, 16, 18, 30, 18, 16, 14, 12, 5, 12, 14, 16, 18, 35, 18, 16, 14, 12,
        20, 22, 24, 26, 28, 30, 32, 34, 36, 38
    ]
    for i in range(n):
        val = pattern[i] if i < len(pattern) else i
        if trend == "up":
            close = base + i * 2.0 + val
        elif trend == "down":
            close = base - i * 2.0 - val
        else:
            close = base + val
        high = close + 2.0
        low = close - 2.0
        open_val = close - 1.0
        records.append({
            "open": open_val,
            "high": high,
            "low": low,
            "close": close,
            "volume": 1000,
        })
    df = pd.DataFrame(records)
    df.index = pd.date_range("2026-10-10 09:15", periods=n, freq="5min")
    return df


def _sample_visual_context(
    symbol: str = "RELIANCE",
    timeframe: str = "5m",
    bullish: int = 8,
    bearish: int = 2,
    confidence: float = 0.8,
    chart_detected: bool = True,
    observed_at: pd.Timestamp | None = None,
) -> VisualContext:
    if observed_at is None:
        observed_at = pd.Timestamp("2026-10-10 10:00:00+05:30")
    elif observed_at.tzinfo is None:
        observed_at = observed_at.tz_localize("Asia/Kolkata")
    return VisualContext(
        observed_at=observed_at,
        symbol=symbol,
        timeframe=timeframe,
        indicators=("RSI", "SUPERTREND"),
        chart_detected=chart_detected,
        candle_observation=CandleObservation(bullish=bullish, bearish=bearish, confidence=confidence),
        confidence=ScreenConfidence(overall=confidence, candles=confidence, chart=0.9 if chart_detected else 0.0),
    )


def test_structure_contracts_authority_boundary():
    """Ensure SupportResistanceZone, PriceExtremum, and ChartStructureInterpretation reject is_authoritative=True."""
    with pytest.raises(ValueError, match="cannot be authoritative"):
        SupportResistanceZone(
            level=2500.0,
            zone_type="SUPPORT",
            status="VALIDATED",
            confidence=0.8,
            is_authoritative=True,
        )

    with pytest.raises(ValueError, match="cannot be authoritative"):
        ChartStructureInterpretation(
            symbol="RELIANCE",
            timeframe="5m",
            trend=TrendStructure.UPTREND,
            is_authoritative=True,
        )

    with pytest.raises(ValueError, match="cannot be authoritative"):
        MultiTimeframeAnalysisContext(
            symbol="RELIANCE",
            primary_timeframe="5m",
            higher_timeframe="1h",
            primary_structure=ChartStructureInterpretation(
                symbol="RELIANCE", timeframe="5m", trend=TrendStructure.UPTREND, confidence=0.7
            ),
            higher_structure=None,
            is_authoritative=True,
        )


def test_interpret_chart_structure_visual_only():
    """Test visual structure classification without canonical OHLCV."""
    # Bullish heavy -> UPTREND
    ctx_bull = _sample_visual_context(bullish=9, bearish=1, confidence=0.75)
    interp_bull = interpret_chart_structure(ctx_bull)
    assert interp_bull.trend == TrendStructure.UPTREND
    assert interp_bull.confidence <= 0.60  # Visual only capped
    assert interp_bull.source == "visual"
    assert interp_bull.uncertainty_status == "OK"
    assert not interp_bull.is_authoritative

    # Bearish heavy -> DOWNTREND
    ctx_bear = _sample_visual_context(bullish=1, bearish=9, confidence=0.75)
    interp_bear = interpret_chart_structure(ctx_bear)
    assert interp_bear.trend == TrendStructure.DOWNTREND

    # Balanced -> RANGE_BOUND
    ctx_range = _sample_visual_context(bullish=5, bearish=5, confidence=0.75)
    interp_range = interpret_chart_structure(ctx_range)
    assert interp_range.trend == TrendStructure.RANGE_BOUND

    # Low count / low confidence -> AMBIGUOUS
    ctx_amb = _sample_visual_context(bullish=1, bearish=1, confidence=0.15)
    interp_amb = interpret_chart_structure(ctx_amb)
    assert interp_amb.trend == TrendStructure.AMBIGUOUS
    assert interp_amb.uncertainty_status == "AMBIGUOUS"


def test_interpret_chart_structure_chart_not_detected():
    """Fail closed when chart is not detected."""
    ctx_no_chart = _sample_visual_context(chart_detected=False)
    interp = interpret_chart_structure(ctx_no_chart)
    assert interp.trend == TrendStructure.UNAVAILABLE
    assert interp.confidence == 0.0
    assert interp.uncertainty_status == "UNAVAILABLE"


def test_interpret_chart_structure_with_canonical_ohlcv_agreement():
    """Canonical OHLCV validates structure, raising confidence and populating S/R zones."""
    ohlcv = _sample_ohlcv(trend="up", n=30)
    ctx = _sample_visual_context(bullish=9, bearish=1, confidence=0.80)
    interp = interpret_chart_structure(ctx, canonical_ohlcv=ohlcv)

    assert interp.trend == TrendStructure.UPTREND
    assert interp.confidence >= 0.70
    assert interp.source == "hybrid"
    assert len(interp.support_resistance_zones) >= 2
    support_zone = [z for z in interp.support_resistance_zones if z.zone_type == "SUPPORT"][0]
    assert support_zone.status == "VALIDATED"
    assert support_zone.source == "canonical"
    assert len(interp.swing_extrema) > 0


def test_interpret_chart_structure_with_canonical_ohlcv_contradiction():
    """Visual bullish vs Canonical downtrend results in AMBIGUOUS and reduced confidence."""
    ohlcv_down = _sample_ohlcv(trend="down", n=30)
    ctx_bull = _sample_visual_context(bullish=9, bearish=1, confidence=0.80)
    interp = interpret_chart_structure(ctx_bull, canonical_ohlcv=ohlcv_down)

    assert interp.trend == TrendStructure.AMBIGUOUS
    assert interp.confidence <= 0.50
    assert interp.diagnostics.get("trend_reconciliation") == "CONTRADICTION"


def test_interpret_chart_structure_visual_level_hypotheses():
    """Unvalidated visual price levels are recorded as HYPOTHESIS with capped confidence."""
    ctx = _sample_visual_context(bullish=6, bearish=4, confidence=0.7)
    interp = interpret_chart_structure(ctx, visual_price_levels=(2450.0, 2550.0))
    hypotheses = [z for z in interp.support_resistance_zones if z.status == "HYPOTHESIS"]
    assert len(hypotheses) == 2
    for h in hypotheses:
        assert h.source == "visual"
        assert h.confidence <= 0.50


def test_multi_timeframe_aligned_bullish():
    """5m and 1h both bullish results in ALIGNED_BULLISH and VALID status."""
    now = pd.Timestamp("2026-10-10 10:00:00")
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", bullish=8, bearish=2, observed_at=now)
    h_ctx = _sample_visual_context(symbol="TCS", timeframe="1h", bullish=9, bearish=1, observed_at=now)

    mtf = evaluate_multi_timeframe_context(p_ctx, h_ctx, decision_timestamp=now)
    assert mtf.directional_alignment == "ALIGNED_BULLISH"
    assert mtf.quality_status == "VALID"
    assert len(mtf.contradictions) == 0
    assert not mtf.is_authoritative


def test_multi_timeframe_trend_contradiction():
    """5m bullish vs 1h bearish flags TREND_CONTRADICTION with HIGH severity."""
    now = pd.Timestamp("2026-10-10 10:00:00")
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", bullish=8, bearish=2, observed_at=now)
    h_ctx = _sample_visual_context(symbol="TCS", timeframe="1h", bullish=1, bearish=9, observed_at=now)

    mtf = evaluate_multi_timeframe_context(p_ctx, h_ctx, decision_timestamp=now)
    assert mtf.directional_alignment == "CONTRADICTION"
    assert mtf.quality_status == "CONTRADICTED"
    assert len(mtf.contradictions) == 1
    c = mtf.contradictions[0]
    assert c.code == CrossTimeframeContradictionCode.TREND_CONTRADICTION
    assert c.severity == ContradictionSeverity.HIGH


def test_multi_timeframe_instrument_mismatch():
    """Cross-comparing different symbols flags INSTRUMENT_MISMATCH with CRITICAL severity."""
    now = pd.Timestamp("2026-10-10 10:00:00")
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", observed_at=now)
    h_ctx = _sample_visual_context(symbol="INFY", timeframe="1h", observed_at=now)

    mtf = evaluate_multi_timeframe_context(p_ctx, h_ctx, decision_timestamp=now)
    assert mtf.quality_status == "INVALID"
    crit = [c for c in mtf.contradictions if c.code == CrossTimeframeContradictionCode.INSTRUMENT_MISMATCH]
    assert len(crit) == 1
    assert crit[0].severity == ContradictionSeverity.CRITICAL


def test_multi_timeframe_causality_future_timestamp_rejected():
    """Observation timestamp ahead of decision timestamp is flagged as FUTURE_TIMESTAMP with CRITICAL severity."""
    decision_time = pd.Timestamp("2026-10-10 10:00:00")
    future_time = pd.Timestamp("2026-10-10 10:05:00")
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", observed_at=future_time)
    h_ctx = _sample_visual_context(symbol="TCS", timeframe="1h", observed_at=decision_time)

    mtf = evaluate_multi_timeframe_context(p_ctx, h_ctx, decision_timestamp=decision_time)
    assert mtf.quality_status == "INVALID"
    fut = [c for c in mtf.contradictions if c.code == CrossTimeframeContradictionCode.FUTURE_TIMESTAMP]
    assert len(fut) == 1
    assert fut[0].severity == ContradictionSeverity.CRITICAL


def test_multi_timeframe_stale_observation():
    """Observation older than max_age_seconds is flagged as STALE_TIMEFRAME."""
    now = pd.Timestamp("2026-10-10 10:00:00")
    old = pd.Timestamp("2026-10-10 09:58:00")  # 120s old
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", observed_at=old)
    h_ctx = _sample_visual_context(symbol="TCS", timeframe="1h", observed_at=now)

    mtf = evaluate_multi_timeframe_context(p_ctx, h_ctx, decision_timestamp=now, max_age_seconds=60.0)
    assert mtf.quality_status == "CONTRADICTED"
    stale = [c for c in mtf.contradictions if c.code == CrossTimeframeContradictionCode.STALE_TIMEFRAME]
    assert len(stale) == 1
    assert stale[0].severity == ContradictionSeverity.HIGH


def test_multi_timeframe_missing_higher_timeframe():
    """When no higher timeframe is supplied, returns INCOMPLETE status and MISSING_HIGHER_TIMEFRAME."""
    now = pd.Timestamp("2026-10-10 10:00:00")
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", observed_at=now)

    mtf = evaluate_multi_timeframe_context(p_ctx, None, decision_timestamp=now)
    assert mtf.higher_timeframe is None
    assert mtf.quality_status == "INCOMPLETE"
    missing = [c for c in mtf.contradictions if c.code == CrossTimeframeContradictionCode.MISSING_HIGHER_TIMEFRAME]
    assert len(missing) == 1
    assert missing[0].severity == ContradictionSeverity.MEDIUM


def test_serialization_as_dict():
    """Ensure as_dict() works cleanly on all Milestone 5 dataclasses."""
    now = pd.Timestamp("2026-10-10 10:00:00")
    p_ctx = _sample_visual_context(symbol="TCS", timeframe="5m", observed_at=now)
    h_ctx = _sample_visual_context(symbol="TCS", timeframe="1h", observed_at=now)

    mtf = evaluate_multi_timeframe_context(p_ctx, h_ctx, decision_timestamp=now)
    d = mtf.as_dict()
    assert d["symbol"] == "TCS"
    assert d["primary_timeframe"] == "5m"
    assert d["higher_timeframe"] == "1h"
    assert "primary_structure" in d
    assert "higher_structure" in d
    assert "directional_alignment" in d
    assert d["is_authoritative"] is False
