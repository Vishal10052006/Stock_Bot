"""Unit, leakage, and historical replay tests for PointInTimeRegimeClassifier.

Validates that:
1. Future candles NEVER alter past classifications (zero lookahead).
2. Stale, missing, or insufficient candles strictly return UNKNOWN.
3. Classifications are 100% deterministic and reproducible.
4. Timezones and session boundaries are strictly adhered to.
"""

from datetime import datetime, timezone
import pandas as pd
import pytest

from trading.market_structure.regime_classifier import (
    MarketRegimeLabel,
    PointInTimeRegimeClassifier,
    PointInTimeRegimeResult,
    RegimeClassificationConfig,
)


@pytest.fixture
def synthetic_nifty_stream() -> pd.DataFrame:
    """Generate a clean synthetic NIFTY session for 2026-08-03."""
    # 09:15 IST is 03:45 UTC
    timestamps = pd.date_range("2026-08-03 03:45:00+00:00", periods=75, freq="5min")
    
    # Session starts at 24000.0, moves up to 24150 (+0.625% bull trend)
    records = []
    price = 24000.0
    for i, ts in enumerate(timestamps):
        o = price
        # Trend up in the first 25 bars, chop afterwards
        if i < 20:
            c = o + 5.0
            h = c + 2.0
            l = o - 2.0
        else:
            c = o - 1.0
            h = o + 4.0
            l = o - 4.0
        price = c
        records.append({
            "timestamp": ts,
            "symbol": "NIFTY 50",
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": 10000.0,
        })
    return pd.DataFrame(records)


def test_classifier_zero_lookahead_replay(synthetic_nifty_stream: pd.DataFrame):
    """Test that appending future candles does NOT change classification at a past timestamp."""
    classifier = PointInTimeRegimeClassifier()
    
    # Decision at bar 15 (05:00 UTC / 10:30 IST)
    eval_ts = synthetic_nifty_stream["timestamp"].iloc[15]
    
    # 1. Classify with only data available up to bar 15
    df_partial = synthetic_nifty_stream.iloc[:16].copy()
    res1 = classifier.classify(df_partial, decision_timestamp=eval_ts)
    
    # 2. Classify with the entire full day (including 60 future bars!)
    res2 = classifier.classify(synthetic_nifty_stream, decision_timestamp=eval_ts)
    
    # Results must be bit-for-bit identical
    assert res1.regime == res2.regime
    assert res1.confidence == res2.confidence
    assert res1.source_data_timestamp == res2.source_data_timestamp
    assert res1.features == res2.features
    assert res1.reason_codes == res2.reason_codes
    assert res1.regime == MarketRegimeLabel.BULL_TREND


def test_insufficient_candles_returns_unknown(synthetic_nifty_stream: pd.DataFrame):
    """Test that fewer than min_session_candles returns UNKNOWN."""
    classifier = PointInTimeRegimeClassifier(RegimeClassificationConfig(min_session_candles=6))
    
    # At bar 3 (only 4 candles: 09:15, 09:20, 09:25, 09:30 IST)
    eval_ts = synthetic_nifty_stream["timestamp"].iloc[3]
    res = classifier.classify(synthetic_nifty_stream, decision_timestamp=eval_ts)
    
    assert res.regime == MarketRegimeLabel.UNKNOWN
    assert res.confidence == 0.0
    assert any("INSUFFICIENT_SESSION_CANDLES" in r for r in res.reason_codes)


def test_stale_data_returns_unknown(synthetic_nifty_stream: pd.DataFrame):
    """Test that excessive lag between latest candle and decision timestamp returns UNKNOWN."""
    classifier = PointInTimeRegimeClassifier(RegimeClassificationConfig(max_stale_seconds=600))
    
    # Decision is evaluated 30 minutes after bar 10 without new candles
    bar_ts = synthetic_nifty_stream["timestamp"].iloc[10]
    stale_eval_ts = bar_ts + pd.Timedelta(minutes=30)
    
    df_slice = synthetic_nifty_stream.iloc[:11].copy()
    res = classifier.classify(df_slice, decision_timestamp=stale_eval_ts)
    
    assert res.regime == MarketRegimeLabel.UNKNOWN
    assert any("STALE_MARKET_DATA" in r for r in res.reason_codes)


def test_empty_or_missing_data_returns_unknown():
    """Test that empty DataFrame returns UNKNOWN."""
    classifier = PointInTimeRegimeClassifier()
    now_ts = datetime.now(timezone.utc)
    res = classifier.classify(pd.DataFrame(), decision_timestamp=now_ts)
    
    assert res.regime == MarketRegimeLabel.UNKNOWN
    assert any("EMPTY_OR_INVALID" in r for r in res.reason_codes)


def test_bear_trend_classification():
    """Test that a downward trending stream classifies as BEAR_TREND."""
    classifier = PointInTimeRegimeClassifier()
    timestamps = pd.date_range("2026-08-04 03:45:00+00:00", periods=20, freq="5min")
    
    records = []
    price = 24000.0
    for i, ts in enumerate(timestamps):
        o = price
        c = o - 6.0  # -120 pts over 20 bars = -0.5%
        h = o + 1.0
        l = c - 1.0
        price = c
        records.append({
            "timestamp": ts,
            "symbol": "NIFTY 50",
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": 10000.0,
        })
    df_bear = pd.DataFrame(records)
    
    eval_ts = timestamps[-1]
    res = classifier.classify(df_bear, decision_timestamp=eval_ts)
    assert res.regime == MarketRegimeLabel.BEAR_TREND
    assert res.confidence > 0.6
    assert any("RETURN_BELOW_BEAR_THRESHOLD" in r for r in res.reason_codes)


def test_compressed_range_classification():
    """Test that narrow range consolidation classifies as COMPRESSED_RANGE."""
    classifier = PointInTimeRegimeClassifier()
    timestamps = pd.date_range("2026-08-05 03:45:00+00:00", periods=20, freq="5min")
    
    records = []
    price = 24000.0
    for i, ts in enumerate(timestamps):
        o = 24000.0 + (i % 3) * 2.0  # oscillation within 6 pts (< 0.03%)
        c = 24000.0 + ((i + 1) % 3) * 2.0
        h = max(o, c) + 1.0
        l = min(o, c) - 1.0
        records.append({
            "timestamp": ts,
            "symbol": "NIFTY 50",
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": 10000.0,
        })
    df_comp = pd.DataFrame(records)
    
    eval_ts = timestamps[-1]
    res = classifier.classify(df_comp, decision_timestamp=eval_ts)
    assert res.regime == MarketRegimeLabel.COMPRESSED_RANGE
    assert any("RANGE_BELOW_EXPANSION" in r for r in res.reason_codes)


def test_volatile_chop_classification():
    """Test that wide range oscillation without directional return classifies as VOLATILE_CHOP."""
    classifier = PointInTimeRegimeClassifier()
    timestamps = pd.date_range("2026-08-06 03:45:00+00:00", periods=20, freq="5min")
    
    records = []
    # Wide swings between 23900 and 24100 (200 pts / 24000 = 0.83% range), closing near 24005 (flat return vs 24000 open)
    for i, ts in enumerate(timestamps):
        if i == 0:
            o, c, h, l = 24000.0, 24080.0, 24100.0, 23900.0
        elif i % 2 == 0:
            o, c, h, l = 23920.0, 24080.0, 24100.0, 23900.0
        else:
            o, c, h, l = 24080.0, 23920.0, 24100.0, 23900.0
        if i == 19:
            c = 24005.0  # End flat (+0.02% from 24000.0 open)
        records.append({
            "timestamp": ts,
            "symbol": "NIFTY 50",
            "open": o,
            "high": h,
            "low": l,
            "close": c,
            "volume": 10000.0,
        })
    df_chop = pd.DataFrame(records)
    
    eval_ts = timestamps[-1]
    res = classifier.classify(df_chop, decision_timestamp=eval_ts)
    assert res.regime == MarketRegimeLabel.VOLATILE_CHOP
    assert any("RANGE_ABOVE_CHOP_THRESHOLD" in r for r in res.reason_codes)
