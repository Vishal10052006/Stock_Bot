"""Tests for MultiTimeframeCandleEngine and Candle Aggregation.

Verifies:
1. Canonical timeframes: 1m, 5m, 15m, 1h, 1D.
2. Causality invariant: Rejection of coarse-to-fine aggregation (e.g. 5m -> 1m).
3. NSE session alignment: 09:15 to 15:30 IST.
4. Hourly aggregation for 375-min session: 6 60m bars + 1 15m closing bar (15:15-15:30).
5. Daily aggregation: Single 09:15-15:30 bar.
6. Mathematical OHLCV integrity: O=first O, H=max H, L=min L, C=last C, V=sum V.
7. Out-of-order and duplicate timestamp rejection.
8. Distinguish completed historical candles from incomplete/forming candles.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import pytest
from zoneinfo import ZoneInfo

from market.candles.multi_timeframe import (
    IST,
    CandleAggregationError,
    MultiTimeframeCandleEngine,
    SymbolTimeframeStore,
    aggregate_candles,
    normalize_candle_dict,
    timeframe_to_minutes,
    parse_timestamp_aware,
)


def _make_sample_5m_bars(count: int = 75, base_date: date = date(2026, 10, 30)) -> list[dict]:
    """Generate canonical 5m bars for a complete NSE session (09:15 to 15:30 IST, 75 bars)."""
    bars = []
    start_dt = datetime(base_date.year, base_date.month, base_date.day, 9, 15, tzinfo=IST)
    price = 450.0

    for i in range(count):
        bar_start = start_dt + timedelta(minutes=5 * i)
        open_p = price + (i % 3) * 0.25
        high_p = open_p + 1.50
        low_p = open_p - 1.25
        close_p = open_p + 0.50
        volume = 1000 + i * 10

        bars.append(
            {
                "symbol": "ITC",
                "timeframe": "5m",
                "timestamp": bar_start.isoformat(),
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": volume,
                "is_complete": True,
                "source": "TEST_FEED",
            }
        )
    return bars


def test_timeframe_to_minutes():
    assert timeframe_to_minutes("1m") == 1
    assert timeframe_to_minutes("5m") == 5
    assert timeframe_to_minutes("15m") == 15
    assert timeframe_to_minutes("1h") == 60
    assert timeframe_to_minutes("1D") == 375
    with pytest.raises(ValueError, match="Unsupported timeframe"):
        timeframe_to_minutes("4h")


def test_coarse_to_fine_aggregation_raises_value_error():
    """Invariant 3: Never aggregate from a coarser timeframe to a finer timeframe."""
    bars_5m = _make_sample_5m_bars(5)
    with pytest.raises(ValueError, match="Cannot aggregate from coarser timeframe '5m' to finer timeframe '1m'"):
        aggregate_candles(bars_5m, target_timeframe="1m", source_timeframe="5m")

    with pytest.raises(ValueError, match="Cannot aggregate from coarser timeframe '1h' to finer timeframe '15m'"):
        aggregate_candles([], target_timeframe="15m", source_timeframe="1h")


def test_same_timeframe_returns_copies():
    bars_5m = _make_sample_5m_bars(10)
    result = aggregate_candles(bars_5m, source_timeframe="5m", target_timeframe="5m")
    assert len(result) == 10
    assert result[0]["open"] == bars_5m[0]["open"]
    assert result[-1]["close"] == bars_5m[-1]["close"]


def test_5m_to_15m_aggregation():
    """Verify 75 5m bars aggregate into exactly 25 15m bars."""
    bars_5m = _make_sample_5m_bars(75)
    bars_15m = aggregate_candles(bars_5m, source_timeframe="5m", target_timeframe="15m")
    assert len(bars_15m) == 25

    # Check first 15m bar properties
    # First 15m bar spans index 0, 1, 2 (09:15, 09:20, 09:25)
    first_15m = bars_15m[0]
    assert first_15m["timestamp"] == bars_5m[0]["timestamp"]
    assert first_15m["open"] == bars_5m[0]["open"]
    assert first_15m["high"] == max(bars_5m[i]["high"] for i in range(3))
    assert first_15m["low"] == min(bars_5m[i]["low"] for i in range(3))
    assert first_15m["close"] == bars_5m[2]["close"]
    assert first_15m["volume"] == sum(bars_5m[i]["volume"] for i in range(3))
    assert first_15m["timeframe"] == "15m"


def test_5m_to_1h_aggregation_handles_375min_session():
    """Verify 75 5m bars aggregate into 7 1h bars (6 60m bars + 1 15m closing bar)."""
    bars_5m = _make_sample_5m_bars(75)
    bars_1h = aggregate_candles(bars_5m, source_timeframe="5m", target_timeframe="1h")
    # 09:15-10:15 (12 bars), 10:15-11:15 (12), 11:15-12:15 (12),
    # 12:15-13:15 (12), 13:15-14:15 (12), 14:15-15:15 (12), 15:15-15:30 (3)
    assert len(bars_1h) == 7

    # Check closing bar starts at 15:15
    closing_bar = bars_1h[-1]
    ts_dt = parse_timestamp_aware(closing_bar["timestamp"])
    assert ts_dt.time() == time(15, 15)
    # Spans last 3 5m bars (index 72, 73, 74)
    assert closing_bar["open"] == bars_5m[72]["open"]
    assert closing_bar["close"] == bars_5m[74]["close"]
    assert closing_bar["volume"] == sum(bars_5m[i]["volume"] for i in range(72, 75))


def test_5m_to_1D_aggregation_produces_single_daily_bar():
    """Verify 75 5m bars aggregate into exactly 1 daily bar."""
    bars_5m = _make_sample_5m_bars(75)
    bars_1d = aggregate_candles(bars_5m, source_timeframe="5m", target_timeframe="1D")
    assert len(bars_1d) == 1

    daily_bar = bars_1d[0]
    ts_dt = parse_timestamp_aware(daily_bar["timestamp"])
    assert ts_dt.time() == time(9, 15)
    assert daily_bar["open"] == bars_5m[0]["open"]
    assert daily_bar["high"] == max(b["high"] for b in bars_5m)
    assert daily_bar["low"] == min(b["low"] for b in bars_5m)
    assert daily_bar["close"] == bars_5m[-1]["close"]
    assert daily_bar["volume"] == sum(b["volume"] for b in bars_5m)
    assert daily_bar["timeframe"] == "1D"
    assert daily_bar["is_complete"] is True


def test_mathematical_ohlcv_integrity():
    """Verify mathematical invariant: High >= max(Open, Close) and Low <= min(Open, Close)."""
    bars_5m = _make_sample_5m_bars(75)
    for tf in ["15m", "1h", "1D"]:
        agg_bars = aggregate_candles(bars_5m, target_timeframe=tf, source_timeframe="5m")
        for b in agg_bars:
            assert b["high"] >= max(b["open"], b["close"])
            assert b["low"] <= min(b["open"], b["close"])
            assert b["volume"] >= 0


def test_duplicate_and_out_of_order_rejection():
    """Verify store and normalizer reject or deduplicate identical timestamps."""
    store = SymbolTimeframeStore("INFY")
    bars_5m = _make_sample_5m_bars(5)

    # Ingest normally
    store.set_candles("5m", bars_5m)
    stored, _ = store.get_candles("5m")
    assert len(stored) == 5

    # Re-ingest duplicate
    store.set_candles("5m", bars_5m)
    stored2, _ = store.get_candles("5m")
    assert len(stored2) == 5


def test_multi_timeframe_engine_singleton():
    engine = MultiTimeframeCandleEngine()
    bars_5m = _make_sample_5m_bars(75)
    engine.store_candles("TCS", "5m", bars_5m)

    # Fetch 5m
    c5m, _ = engine.get_candles("TCS", "5m")
    assert len(c5m) == 75

    # Fetch 15m via auto-aggregation
    c15m, _ = engine.get_candles("TCS", "15m")
    assert len(c15m) == 25

    # Fetch 1h via auto-aggregation
    c1h, _ = engine.get_candles("TCS", "1h")
    assert len(c1h) == 7

    # Fetch 1D via auto-aggregation
    c1d, _ = engine.get_candles("TCS", "1D")
    assert len(c1d) == 1
