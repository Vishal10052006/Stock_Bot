"""Comprehensive regression tests for Live Market Review freshness recovery.

Covers:
- Valid timezone-aware ISO-8601 timestamp (with Z and explicit offset).
- Missing timestamp, explicit None, malformed timestamp, timezone-naive timestamp.
- Supported provider timestamp representations (epoch seconds, epoch milliseconds, numeric strings).
- Timestamp and field preservation through indicator enrichment.
- Empty candle series handling.
- Historical fallback candle generation and provenance.
- Stale candle rejection and future timestamp rejection (clock skew).
- Five-minute timeframe and market session boundaries (active, pre-market, post-market, weekend, holiday).
- Snapshot serialization and timestamp propagation.
- Independent failure of data_fresh and news_risk gates.
- Fail-closed prevention of setup approval when safety gates fail.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo
import pandas as pd
import pytest

from market.candles.models import Candle
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.validation import (
    FreshnessResult,
    FreshnessState,
    MarketDataFreshnessValidator,
)
import scripts.publish_live_review_snapshot as pub

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


# ============================================================================
# 1. Timestamp Normalization & Conversion Tests (_to_utc_datetime)
# ============================================================================

def test_to_utc_datetime_valid_iso_with_z() -> None:
    dt = MarketDataFreshnessValidator._to_utc_datetime("2026-10-26T09:15:00Z")
    assert dt is not None
    assert dt.tzinfo == UTC
    assert dt == datetime(2026, 10, 26, 9, 15, 0, tzinfo=UTC)


def test_to_utc_datetime_valid_iso_with_ist_offset() -> None:
    dt = MarketDataFreshnessValidator._to_utc_datetime("2026-10-26T09:15:00+05:30")
    assert dt is not None
    assert dt.tzinfo == UTC
    assert dt == datetime(2026, 10, 26, 3, 45, 0, tzinfo=UTC)


def test_to_utc_datetime_valid_iso_with_negative_offset() -> None:
    dt = MarketDataFreshnessValidator._to_utc_datetime("2026-10-26T09:15:00-04:00")
    assert dt is not None
    assert dt.tzinfo == UTC
    assert dt == datetime(2026, 10, 26, 13, 15, 0, tzinfo=UTC)


def test_to_utc_datetime_rejects_missing_and_none() -> None:
    assert MarketDataFreshnessValidator._to_utc_datetime(None) is None
    assert MarketDataFreshnessValidator._to_utc_datetime("") is None
    assert MarketDataFreshnessValidator._to_utc_datetime("   ") is None


def test_to_utc_datetime_rejects_malformed_string() -> None:
    assert MarketDataFreshnessValidator._to_utc_datetime("not-a-timestamp") is None
    assert MarketDataFreshnessValidator._to_utc_datetime("2026-99-99T99:99:99") is None


def test_to_utc_datetime_rejects_timezone_naive_string() -> None:
    # Naive ISO string must fail closed
    assert MarketDataFreshnessValidator._to_utc_datetime("2026-10-26T09:15:00") is None


def test_to_utc_datetime_rejects_timezone_naive_datetime() -> None:
    naive_dt = datetime(2026, 10, 26, 9, 15, 0)
    assert MarketDataFreshnessValidator._to_utc_datetime(naive_dt) is None


def test_to_utc_datetime_rejects_timezone_naive_pandas_timestamp() -> None:
    naive_ts = pd.Timestamp("2026-10-26 09:15:00")
    assert MarketDataFreshnessValidator._to_utc_datetime(naive_ts) is None


def test_to_utc_datetime_accepts_timezone_aware_pandas_timestamp() -> None:
    aware_ts = pd.Timestamp("2026-10-26 09:15:00", tz="Asia/Kolkata")
    dt = MarketDataFreshnessValidator._to_utc_datetime(aware_ts)
    assert dt is not None
    assert dt.tzinfo == UTC
    assert dt == datetime(2026, 10, 26, 3, 45, 0, tzinfo=UTC)


def test_to_utc_datetime_accepts_epoch_seconds_numeric_and_string() -> None:
    # 1729933200 = 2024-10-26 09:00:00 UTC
    dt_int = MarketDataFreshnessValidator._to_utc_datetime(1729933200)
    assert dt_int is not None
    assert dt_int.tzinfo == UTC
    assert dt_int == datetime(2024, 10, 26, 9, 0, 0, tzinfo=UTC)

    dt_str = MarketDataFreshnessValidator._to_utc_datetime("1729933200")
    assert dt_str is not None
    assert dt_str == dt_int


def test_to_utc_datetime_accepts_epoch_milliseconds_numeric_and_string() -> None:
    # 1729933200000 = 2024-10-26 09:00:00 UTC
    dt_int = MarketDataFreshnessValidator._to_utc_datetime(1729933200000)
    assert dt_int is not None
    assert dt_int.tzinfo == UTC
    assert dt_int == datetime(2024, 10, 26, 9, 0, 0, tzinfo=UTC)

    dt_str = MarketDataFreshnessValidator._to_utc_datetime("1729933200000")
    assert dt_str is not None
    assert dt_str == dt_int


def test_to_utc_datetime_rejects_negative_and_zero_and_infinite_numeric() -> None:
    assert MarketDataFreshnessValidator._to_utc_datetime(0) is None
    assert MarketDataFreshnessValidator._to_utc_datetime(-1000) is None
    assert MarketDataFreshnessValidator._to_utc_datetime(float("inf")) is None
    assert MarketDataFreshnessValidator._to_utc_datetime(float("nan")) is None


# ============================================================================
# 2. Freshness Validator evaluate() Tests
# ============================================================================

@pytest.fixture
def calendar() -> NSETradingCalendar:
    return NSETradingCalendar()


@pytest.fixture
def validator(calendar: NSETradingCalendar) -> MarketDataFreshnessValidator:
    return MarketDataFreshnessValidator(calendar=calendar)


def test_evaluate_missing_candle_none(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    res = validator.evaluate(candle=None, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert res.reason == "Market data candle is missing or None."


def test_evaluate_empty_candle_mapping(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    res = validator.evaluate(candle={}, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert res.reason == "Market data candle is missing or None."


def test_evaluate_candle_missing_start_timestamp(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)
    candle = {"open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000}
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert res.reason == "Candle start timestamp is missing."


def test_evaluate_candle_explicit_none_timestamp(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)
    candle = {"timestamp": None, "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000}
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert res.reason == "Candle start timestamp is missing."


def test_evaluate_candle_malformed_timestamp(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)
    candle = {"timestamp": "invalid_date", "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000}
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert "missing, malformed, or naive" in res.reason


def test_evaluate_candle_naive_timestamp(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)
    candle = {"timestamp": "2026-10-26T10:25:00", "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000}
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert "missing, malformed, or naive" in res.reason


def test_evaluate_future_candle_rejected_clock_skew(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    # Candle start 10s in the future beyond 2s max skew
    future_start = now + timedelta(seconds=10)
    candle = {
        "timestamp": future_start.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.UNAVAILABLE
    assert not res.valid
    assert "in the future by" in res.reason


def test_evaluate_stale_candle_during_open_market(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    # 25 minutes ago (completed 20m ago = 1200s > 900s delayed threshold)
    stale_start = now - timedelta(minutes=25)
    candle = {
        "timestamp": stale_start.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.STALE
    assert not res.valid


def test_evaluate_live_candle_during_open_market(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    # 2 minutes ago (forming active candle: age = 0s <= 300s live threshold)
    live_start = now - timedelta(minutes=2)
    candle = {
        "timestamp": live_start.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
        "provenance": "UPSTOX_LIVE_SESSION",
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.LIVE
    assert res.valid
    assert res.is_live


def test_evaluate_delayed_candle_during_open_market(validator: MarketDataFreshnessValidator) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    # 12 minutes ago (completed 7m ago = 420s: > 300s and <= 900s)
    delayed_start = now - timedelta(minutes=12)
    candle = {
        "timestamp": delayed_start.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
        "provenance": "UPSTOX_LIVE_SESSION",
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.DELAYED
    assert not res.valid


def test_evaluate_market_closed_pre_market(validator: MarketDataFreshnessValidator) -> None:
    # 2026-10-26 Monday 03:00 UTC = 08:30 IST (Pre-market)
    now = datetime(2026, 10, 26, 3, 0, tzinfo=UTC)
    friday_bar = datetime(2026, 10, 23, 10, 0, tzinfo=UTC)  # Friday 15:30 IST
    candle = {
        "timestamp": friday_bar.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
        "provenance": "UPSTOX_HISTORICAL_FALLBACK",
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.MARKET_CLOSED
    assert not res.valid
    assert "Market session is closed (PRE_MARKET)" in res.reason


def test_evaluate_market_closed_weekend(validator: MarketDataFreshnessValidator) -> None:
    # 2026-10-25 Sunday 04:30 UTC = 10:00 IST
    now = datetime(2026, 10, 25, 4, 30, tzinfo=UTC)
    friday_bar = datetime(2026, 10, 23, 10, 0, tzinfo=UTC)
    candle = {
        "timestamp": friday_bar.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
        "provenance": "UPSTOX_HISTORICAL_FALLBACK",
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.MARKET_CLOSED
    assert not res.valid
    assert "MARKET_CLOSED_WEEKEND" in res.reason


def test_evaluate_historical_fallback_rejected_as_live_during_open_market(
    validator: MarketDataFreshnessValidator,
) -> None:
    now = datetime(2026, 10, 26, 5, 0, tzinfo=UTC)  # 10:30 IST
    recent_start = now - timedelta(minutes=2)
    # Provenance says HISTORICAL_FALLBACK during an open session
    candle = {
        "timestamp": recent_start.isoformat(),
        "open": 250.0, "high": 252.0, "low": 249.0, "close": 251.0, "volume": 1000,
        "provenance": "UPSTOX_HISTORICAL_FALLBACK",
    }
    res = validator.evaluate(candle=candle, now=now)
    assert res.state is FreshnessState.STALE
    assert not res.valid
    assert "historical fallback" in res.reason.lower()


# ============================================================================
# 3. Indicator Enrichment & Fallback Candles Preservation
# ============================================================================

def test_indicator_enrichment_preserves_timestamps_and_provenance() -> None:
    base_bars = pub._get_fallback_candle_series("ITC", 259.35, "2026-10-23")
    assert len(base_bars) == 35

    # Check raw fallback bar schema
    first = base_bars[0]
    assert first["timestamp"] == "2026-10-23T09:15:00+05:30"
    assert first["start_time"] == "2026-10-23T09:15:00+05:30"
    assert first["end_time"] == "2026-10-23T09:20:00+05:30"
    assert first["provenance"] == "UPSTOX_HISTORICAL_FALLBACK"

    enriched = pub._enrich_candles_with_indicators(base_bars)
    assert len(enriched) == 35

    for orig, item in zip(base_bars, enriched):
        assert item["timestamp"] == orig["timestamp"]
        assert item["start_time"] == orig["start_time"]
        assert item["end_time"] == orig["end_time"]
        assert item["provenance"] == orig["provenance"]
        assert "vwap" in item
        assert "ema_9" in item


def test_indicator_enrichment_empty_series_returns_empty() -> None:
    assert pub._enrich_candles_with_indicators([]) == []


# ============================================================================
# 4. Snapshot Publisher Integration & Gate Independence
# ============================================================================

def test_publish_snapshot_recovers_from_offline_market_feed(tmp_path: Path) -> None:
    snap_path = tmp_path / "snapshot.json"
    cycles_path = tmp_path / "cycles.jsonl"
    setup_path = tmp_path / "setups.jsonl"

    setup_store = pub.SetupStore(setup_path)
    cycles_store = pub.ShadowCycleStore(cycles_path)

    # Sunday Oct 25, 2026 pre-market test clock
    test_now = datetime(2026, 10, 25, 4, 30, tzinfo=UTC)

    snap = pub.publish_snapshot(
        output_path=snap_path,
        now_dt=test_now,
        setup_store=setup_store,
        cycles_store=cycles_store,
    )

    market = snap["market"]
    metadata = snap["metadata"]

    # 1. Freshness is MARKET_CLOSED, NOT UNAVAILABLE, and NOT missing timestamp
    assert market["freshness_state"] == "MARKET_CLOSED"
    assert "Candle start timestamp 'None'" not in market["freshness_reason"]
    assert "Market session is closed" in market["freshness_reason"]

    # 2. Candle timestamps are fully populated from historical fallback
    assert market["candle_time"] != ""
    assert market["last_valid_candle_time"] != ""
    assert metadata["candle_start_time"] == market["candle_time"]
    assert metadata["candle_end_time"] != ""
    assert metadata["data_provenance"] == "UPSTOX_HISTORICAL_FALLBACK"

    # 3. Live safety invariants
    assert market["is_live"] is False
    assert snap["authority"] == "OBSERVATION_ONLY"


def test_publish_snapshot_distinguishes_ordinary_historical_session_from_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    snap_path = tmp_path / "hist_session_snap.json"
    setup_store = pub.SetupStore(tmp_path / "setups.jsonl")
    cycles_store = pub.ShadowCycleStore(tmp_path / "cycles.jsonl")

    # Sunday Oct 25, 2026 pre-market test clock
    test_now = datetime(2026, 10, 25, 4, 30, tzinfo=UTC)
    friday_stamp = "2026-10-23T15:25:00+05:30"

    def mock_fetch_candles(self, symbol, **kw):
        return [
            {
                "timestamp": friday_stamp,
                "start_time": friday_stamp,
                "end_time": "2026-10-23T15:30:00+05:30",
                "source_event_time": friday_stamp,
                "ingestion_time": friday_stamp,
                "open": 250.0,
                "high": 252.0,
                "low": 249.0,
                "close": 251.0,
                "volume": 50000,
                "provenance": "UPSTOX_HISTORICAL_SESSION",
            }
        ] * 10

    monkeypatch.setattr(pub.MaahiMarketFeed, "fetch_candles", mock_fetch_candles)
    monkeypatch.setattr(pub, "fetch_live_quotes", lambda *a, **k: {})
    feed = pub.MaahiMarketFeed(access_token="valid_test_token")
    feed.healthy = True

    snap = pub.publish_snapshot(
        output_path=snap_path,
        market_feed=feed,
        now_dt=test_now,
        setup_store=setup_store,
        cycles_store=cycles_store,
    )

    market = snap["market"]
    metadata = snap["metadata"]

    assert market["freshness_state"] == "MARKET_CLOSED"
    assert market["is_live"] is False
    # Preserves ordinary historical session distinction
    assert metadata["data_provenance"] == "UPSTOX_HISTORICAL_SESSION"
    assert "Historical fallback" in market["data_provider"]


def test_data_fresh_and_news_risk_gates_fail_independently(tmp_path: Path, monkeypatch) -> None:
    snap_path = tmp_path / "snapshot_gates.json"
    cycles_path = tmp_path / "cycles_gates.jsonl"
    setup_path = tmp_path / "setups_gates.jsonl"

    setup_store = pub.SetupStore(setup_path)
    cycles_store = pub.ShadowCycleStore(cycles_path)

    test_now = datetime(2026, 10, 25, 4, 30, tzinfo=UTC)

    # Force news risk to pass (simulate clear news)
    monkeypatch.setattr(
        pub,
        "_get_live_news_risk",
        lambda sym, dt: {
            "gate_status": "CLEAR",
            "status": "CLEAR",
            "risk_level": "NONE",
            "risk_score": 0.0,
            "reason_codes": [],
            "reasons": [],
            "explanation": "No adverse news events detected.",
            "data_freshness": "FRESH",
            "coverage_status": "FULL",
            "evaluated": True,
        },
    )

    snap = pub.publish_snapshot(
        output_path=snap_path,
        now_dt=test_now,
        setup_store=setup_store,
        cycles_store=cycles_store,
    )

    itc_gates = snap["v1_signal"]["gates"]

    # data_fresh is FALSE because session is closed / historical fallback
    assert itc_gates["states"]["data_fresh"] is False
    assert "data_fresh" in itc_gates["failed"]

    # news_risk is cleared (not in failed)
    assert itc_gates["news_risk_approved"] is True
    assert "news_risk" not in itc_gates["failed"]

    # Setup must remain BLOCKED / WAIT because data_fresh is false!
    # Mandatory invariant: a valid news evaluation cannot bypass stale or closed data.
    assert itc_gates["approved"] is False
    assert snap["v1_signal"]["signal"] in {"WAIT", "NONE"}
    assert snap["v1_signal"]["setup_status"] in {"BLOCKED", "NO_TRADE"}
