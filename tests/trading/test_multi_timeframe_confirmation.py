"""Unit tests for MultiTimeframeConfirmationEngine."""

from __future__ import annotations

import pytest

from trading.recommendation.models import RecommendationDirection
from trading.strategy.multi_timeframe_confirmation import (
    MultiTimeframeConfirmationEngine,
    MultiTimeframeConfirmationResult,
    TrendBias,
)


def _generate_candles(n: int, base: float, trend: float = 0.0, rsi: float = 55.0, rvol: float = 1.1) -> list[dict]:
    return [
        {
            "open": base + i * trend,
            "high": base + i * trend + 1.0,
            "low": base + i * trend - 1.0,
            "close": base + i * trend + 0.5,
            "volume": 10000,
            "ema_9": base + i * trend + 0.4,
            "ema_20": base + i * trend + 0.2,
            "ema_50": base + i * trend,
            "vwap": base + i * trend + 0.1,
            "rsi_14": rsi,
            "atr_14": 1.5,
            "rvol_20": rvol,
            "adx_14": 28.0,
        }
        for i in range(n)
    ]


def test_mtf_bullish_alignment_happy_path():
    """Verify clean 1h + 15m + 5m bullish alignment yields BUY."""
    engine = MultiTimeframeConfirmationEngine()

    c1h = _generate_candles(15, base=100.0, trend=1.0, rsi=58.0, rvol=1.2)
    c15m = _generate_candles(15, base=110.0, trend=0.5, rsi=56.0, rvol=1.1)
    c5m = _generate_candles(10, base=115.0, trend=0.2, rsi=54.0, rvol=1.0)

    result = engine.evaluate(
        symbol="SBIN",
        current_price=117.0,
        candles_1h=c1h,
        candles_15m=c15m,
        candles_5m=c5m,
    )

    assert isinstance(result, MultiTimeframeConfirmationResult)
    assert result.is_aligned is True
    assert result.recommended_direction == RecommendationDirection.BUY
    assert result.ideal_entry_price > 0
    assert result.structural_stop_loss < result.ideal_entry_price
    assert result.structural_target_1 > result.ideal_entry_price
    assert result.reward_to_risk >= 1.5


def test_mtf_vetoes_overextended_rsi():
    """Verify RSI > 74 vetoes BUY to prevent chasing overbought extremes."""
    engine = MultiTimeframeConfirmationEngine(rsi_overbought=74.0)

    c1h = _generate_candles(15, base=100.0, trend=1.0, rsi=60.0)
    # 15m RSI is extreme (82.0)
    c15m = _generate_candles(15, base=110.0, trend=0.5, rsi=82.0)
    c5m = _generate_candles(10, base=115.0, trend=0.2, rsi=78.0)

    result = engine.evaluate(
        symbol="RELIANCE",
        current_price=117.0,
        candles_1h=c1h,
        candles_15m=c15m,
        candles_5m=c5m,
    )

    assert result.is_aligned is False
    assert result.recommended_direction == RecommendationDirection.NO_TRADE
    assert any("overextended" in reason.lower() for reason in result.veto_reasons)


def test_mtf_vetoes_conflicting_timeframe_bias():
    """Verify conflicting 1h bearish vs 15m bullish yields NO_TRADE."""
    engine = MultiTimeframeConfirmationEngine()

    # 1h is in strong downtrend (bearish)
    c1h = _generate_candles(15, base=100.0, trend=-1.0, rsi=42.0)
    # 15m is bouncing (bullish)
    c15m = _generate_candles(15, base=85.0, trend=0.5, rsi=56.0)
    c5m = _generate_candles(10, base=88.0, trend=0.2, rsi=55.0)

    result = engine.evaluate(
        symbol="INFY",
        current_price=89.0,
        candles_1h=c1h,
        candles_15m=c15m,
        candles_5m=c5m,
    )

    assert result.is_aligned is False
    assert result.recommended_direction == RecommendationDirection.NO_TRADE
    assert any("conflict" in reason.lower() for reason in result.veto_reasons)
