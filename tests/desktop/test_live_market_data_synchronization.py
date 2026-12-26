"""Comprehensive regression test suite for Live Market Data Pipeline Integrity & Synchronization.

Covers:
1. Live quote integrity and price verification invariant (cannot claim VERIFIED_LIVE when feed/freshness/session unverified).
2. Feed connectivity and error handling (circuit breaker states, disconnects).
3. Genuine zero volume vs. unavailable volume distinction.
4. RVOL baseline handling: None when baseline is missing, never defaults to 1.00x.
5. Technical indicators: latest candle timestamp and freshness attachment.
6. Market regime: fail-closed UNAVAILABLE when candle history is insufficient or unverified.
7. Exchange calendar and market session detection (PRE_OPEN, OPEN, CLOSED, UNKNOWN).
8. Data freshness state computation and clock skew rejection.
9. Dashboard DOM elements and synchronization across all 8 overview cards.
10. Governance: STRICT observation-only mode, 0 live broker orders, locked position sizing.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from desktop.read_models import build_market_dashboard, MarketDashboardState

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")


def test_verified_live_price_requires_complete_evidence() -> None:
    """A price CANNOT receive VERIFIED_LIVE status unless feed is CONNECTED, session is OPEN, and freshness is LIVE."""
    now_live = datetime(2026, 11, 2, 4, 30, tzinfo=UTC)  # Monday 10:00 AM IST (Active Market)
    live_candle = {
        "timestamp": "2026-11-02T10:00:00+05:30",
        "open": 268.0, "high": 268.5, "low": 267.9, "close": 268.3, "volume": 125000,
        "source_event_time": "2026-11-02T10:00:00+05:30",
        "ingestion_time": "2026-11-02T10:00:02+05:30",
    }

    # Case A: Complete valid evidence during open session -> VERIFIED_LIVE
    market_payload_valid = {
        "symbol": "ITC",
        "price": 268.30,
        "timeframe": "5m",
        "candle": live_candle,
        "candles": [live_candle] * 25,
        "status": "OBSERVED",
        "data_source": "UPSTOX_LIVE_FEED",
        "session_state": {"status": "LIVE_MARKET_OPEN", "is_open": True},
        "metadata": {
            "provider_health": {"healthy": True, "circuit_state": "CLOSED", "last_success_time": "2026-11-02T10:00:02+05:30"},
            "source_event_time": "2026-11-02T10:00:00+05:30",
            "ingestion_time": "2026-11-02T10:00:02+05:30",
            "session_state": {"status": "LIVE_MARKET_OPEN", "is_open": True},
        },
    }
    state = build_market_dashboard(market=market_payload_valid, now=now_live)
    assert state.price == 268.30
    assert state.price_status == "VERIFIED_LIVE"
    assert state.feed_status == "CONNECTED"
    assert state.session_state == "OPEN"
    assert state.freshness_state == "LIVE"


def test_unverified_feed_blocks_verified_live_price() -> None:
    """When feed status is UNKNOWN, FEED_ERROR or CIRCUIT_OPEN, price must NOT claim VERIFIED_LIVE."""
    now_live = datetime(2026, 11, 2, 4, 30, tzinfo=UTC)  # Monday 10:00 AM IST

    # Feed failed / error
    market_payload_error = {
        "symbol": "ITC",
        "price": 268.30,
        "status": "FEED_ERROR: Connection timed out",
        "metadata": {
            "provider_health": {"healthy": False, "circuit_state": "OPEN", "last_error": "Connection timed out"},
            "session_state": {"status": "LIVE_MARKET_OPEN", "is_open": True},
        },
    }
    state = build_market_dashboard(market=market_payload_error, now=now_live)
    assert state.price == 268.30
    assert state.price_status == "UNVERIFIED_FALLBACK"
    assert state.feed_status == "CIRCUIT_OPEN"
    assert state.freshness_state == "UNAVAILABLE"


def test_market_closed_maps_price_to_closing_reference() -> None:
    """When market session is CLOSED, price must be CLOSING_REFERENCE, never VERIFIED_LIVE."""
    now_weekend = datetime(2026, 11, 1, 10, 0, tzinfo=UTC)  # Sunday
    market_closed = {
        "symbol": "ITC",
        "price": 268.30,
        "metadata": {
            "provider_health": {"healthy": True, "circuit_state": "CLOSED"},
        },
    }
    state = build_market_dashboard(market=market_closed, now=now_weekend)
    assert state.price == 268.30
    assert state.price_status == "CLOSING_REFERENCE"
    assert state.session_state == "CLOSED"
    assert state.freshness_state == "MARKET_CLOSED"


def test_genuine_zero_volume_versus_unavailable_volume() -> None:
    """Distinguish confirmed zero trades from unreceived / unavailable volume."""
    now_live = datetime(2026, 11, 2, 4, 30, tzinfo=UTC)
    live_candle = {"timestamp": "2026-11-02T10:00:00+05:30", "open": 268.0, "high": 268.0, "low": 268.0, "close": 268.0}

    # Case A: Volume not provided / unavailable
    market_no_vol = {
        "symbol": "ITC",
        "price": 268.30,
        "candle": live_candle,
        "candles": [live_candle],
        "metadata": {"provider_health": {"healthy": True}},
    }
    state_no_vol = build_market_dashboard(market=market_no_vol, now=now_live)
    assert state_no_vol.volume is None
    assert state_no_vol.volume_status == "UNAVAILABLE"

    # Case B: Confirmed 0 trades during open session
    market_zero_vol = {
        "symbol": "ITC",
        "price": 268.30,
        "volume": 0,
        "candle": {**live_candle, "source_event_time": "2026-11-02T10:00:00+05:30"},
        "candles": [{**live_candle, "volume": 0}],
        "session_state": "OPEN",
        "metadata": {
            "provider_health": {"healthy": True, "circuit_state": "CLOSED", "last_success_time": "2026-11-02T10:00:00+05:30"},
            "session_state": {"status": "LIVE_MARKET_OPEN", "is_open": True},
            "source_event_time": "2026-11-02T10:00:00+05:30",
        },
    }
    state_zero_vol = build_market_dashboard(market=market_zero_vol, now=now_live)
    assert state_zero_vol.volume == 0
    assert state_zero_vol.volume_status == "ZERO_TRADES"

    # Case C: Positive verified trading volume
    market_pos_vol = {
        "symbol": "ITC",
        "price": 268.30,
        "volume": 450000,
        "candle": live_candle,
        "candles": [{**live_candle, "volume": 450000}],
        "metadata": {"provider_health": {"healthy": True}},
    }
    state_pos_vol = build_market_dashboard(market=market_pos_vol, now=now_live)
    assert state_pos_vol.volume == 450000
    assert state_pos_vol.volume_status == "VERIFIED"


def test_rvol_never_defaults_to_one_when_baseline_absent() -> None:
    """When a 20-period baseline is missing, RVOL must remain None, never coerced to 1.00x."""
    now_live = datetime(2026, 11, 2, 4, 30, tzinfo=UTC)
    # Candle has volume but no rvol_20 calculated
    candle_without_rvol = {
        "timestamp": "2026-11-02T10:00:00+05:30",
        "open": 268.0, "high": 268.5, "low": 267.9, "close": 268.3,
        "volume": 12000,
    }
    market = {
        "symbol": "ITC",
        "price": 268.30,
        "candle": candle_without_rvol,
        "candles": [candle_without_rvol] * 5,  # Only 5 bars, cannot compute 20-period baseline
        "metadata": {"provider_health": {"healthy": True}},
    }
    state = build_market_dashboard(market=market, now=now_live)
    assert state.relative_volume is None


def test_market_regime_fails_closed_when_inputs_insufficient() -> None:
    """Market regime must be UNAVAILABLE when candle history is insufficient (< 20 bars)."""
    now_live = datetime(2026, 11, 2, 4, 30, tzinfo=UTC)
    candle = {"timestamp": "2026-11-02T10:00:00+05:30", "close": 268.30}
    market_scant = {
        "symbol": "ITC",
        "price": 268.30,
        "candle": candle,
        "candles": [candle] * 3,  # Only 3 bars
        "metadata": {"provider_health": {"healthy": True}},
    }
    state = build_market_dashboard(market=market_scant, now=now_live)
    assert state.regime == "UNAVAILABLE"
    assert state.regime_status == "UNAVAILABLE"
    assert any("regime" in r.lower() for r in state.diagnostic_reasons)


def test_indicators_attach_timestamp_and_freshness_provenance() -> None:
    """Technical indicators must expose the latest candle timestamp and freshness state."""
    now_live = datetime(2026, 11, 2, 4, 30, tzinfo=UTC)
    candle = {
        "timestamp": "2026-11-02T10:00:00+05:30",
        "open": 268.0, "high": 268.5, "low": 267.9, "close": 268.3,
        "ema_9": 268.10, "ema_20": 267.80, "rsi_14": 58.40,
        "source_event_time": "2026-11-02T10:00:00+05:30",
        "ingestion_time": "2026-11-02T10:00:02+05:30",
    }
    market = {
        "symbol": "ITC",
        "price": 268.30,
        "candle": candle,
        "candles": [candle] * 25,
        "indicators": {"ema_9": 268.10, "ema_20": 267.80, "rsi_14": 58.40},
        "metadata": {
            "provider_health": {"healthy": True, "circuit_state": "CLOSED", "last_success_time": "2026-11-02T10:00:02+05:30"},
            "session_state": {"status": "LIVE_MARKET_OPEN", "is_open": True},
            "source_event_time": "2026-11-02T10:00:00+05:30",
            "ingestion_time": "2026-11-02T10:00:02+05:30",
        },
    }
    state = build_market_dashboard(market=market, now=now_live)
    assert state.indicators_timestamp == "2026-11-02T10:00:00+05:30"
    assert state.indicators_freshness == "LIVE"
    assert state.indicators["ema_9"] == 268.10


def test_clock_skew_future_timestamp_fails_closed() -> None:
    """Future timestamps > 2s ahead of system clock fail closed to UNAVAILABLE."""
    now = datetime(2026, 11, 2, 4, 30, 0, tzinfo=UTC)
    future_candle = {
        "timestamp": "2026-11-02T10:00:10+05:30",  # 10s into future
        "source_event_time": "2026-11-02T10:00:10+05:30",
        "close": 268.30,
    }
    market = {
        "symbol": "ITC",
        "price": 268.30,
        "candle": future_candle,
        "metadata": {"provider_health": {"healthy": True}},
    }
    state = build_market_dashboard(market=market, now=now)
    assert state.freshness_state == "UNAVAILABLE"
    assert state.price_status == "UNAVAILABLE"
    assert any("clock skew" in r.lower() for r in state.diagnostic_reasons)


def test_html_contains_all_overview_card_ids_and_dynamic_dom_updates() -> None:
    """desktop/index.html includes IDs for all 8 overview cards and updates them in updateMarketDashboardDOM."""
    html_path = Path("desktop/index.html")
    assert html_path.exists()
    content = html_path.read_text(encoding="utf-8")

    # Overview Card IDs
    assert '"market-selected-symbol"' in content
    assert 'id="market-price-val"' in content
    assert 'id="market-price-badge"' in content
    assert '"market-volume-val"' in content
    assert '"market-sector-val"' in content
    assert '"market-session-val"' in content
    assert '"market-freshness-val"' in content
    assert '"market-feed-status-val"' in content
    assert '"market-live-exec-val"' in content

    # Indicators card removed from visible layout
    assert "market-indicators-card" not in content

    # updateMarketDashboardDOM synchronization
    assert "document.getElementById(\"market-selected-symbol\")" in content
    assert "document.getElementById(\"market-volume-val\")" in content
    assert "document.getElementById(\"market-sector-val\")" in content
    assert "document.getElementById(\"market-session-val\")" in content
    assert "document.getElementById(\"market-freshness-val\")" in content
    assert "document.getElementById(\"market-feed-status-val\")" in content

    # No hardcoded fallbacks in Volume/RVOL rendering
    assert 'v.volume || 0' not in content
    assert 'v.relative_volume || 1.0' not in content


def test_trading_governance_invariants_strictly_preserved() -> None:
    """Non-negotiable governance: OBSERVATION_ONLY authority, 0 live broker orders, locked execution."""
    from desktop.read_models import build_market_dashboard
    state = build_market_dashboard(symbol="ITC")
    assert state.authority == "OBSERVATION_ONLY"
    assert state.live_execution_state == "LOCKED"
    assert state.pipeline_health["causal_flow"]["live_broker_locked"] is True
    assert state.pipeline_health["stages"]["execution"]["status"] == "LOCKED"
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false locked" in state.pipeline_health["stages"]["execution"]["reason"]
