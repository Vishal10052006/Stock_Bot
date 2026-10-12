"""Unit and numerical tests for the Indicator Confirmation Engine."""

from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
import pytest

from market.indicators.confirmation import (
    ConfirmationEvidenceItem,
    ConfirmationProfile,
    ConfirmationStatus,
    EvidenceGroup,
    build_confirmation_profile,
)

IST = ZoneInfo("Asia/Kolkata")


def test_build_confirmation_profile_bullish_aligned() -> None:
    """All indicators aligned with BUY direction produces CONFIRMED overall status."""
    row = {
        "close": 150.0,
        "ema_9": 149.0,
        "ema_20": 147.0,
        "ema_50": 144.0,
        "vwap": 148.0,
        "adx_14": 28.5,
        "plus_di_14": 32.0,
        "minus_di_14": 12.0,
        "rsi_14": 56.0,
        "macd": 1.2,
        "macd_signal": 0.8,
        "macd_histogram": 0.4,
        "rvol_20": 1.5,
        "volume": 250000,
        "atr_14": 1.8,
        "bb_upper": 153.0,
        "bb_lower": 145.0,
        "bb_middle": 149.0,
        "market_return_1": 0.002,
    }

    profile = build_confirmation_profile(
        symbol="HDFCBANK",
        direction="BUY",
        row=row,
        timestamp="2026-10-12T10:00:00+05:30",
        entry=150.0,
        stop_loss=148.0,
        target=154.0,
    )

    assert profile.symbol == "HDFCBANK"
    assert profile.direction == "BUY"
    assert profile.overall_status == "CONFIRMED"
    assert profile.supporting_count >= 5
    assert profile.contradicting_count == 0

    # Verify group statuses
    assert profile.group_statuses["trend"] == "SUPPORTS"
    assert profile.group_statuses["momentum"] == "SUPPORTS"
    assert profile.group_statuses["volume"] == "SUPPORTS"
    assert profile.group_statuses["volatility"] == "SUPPORTS"
    assert profile.group_statuses["market_context"] == "SUPPORTS"


def test_build_confirmation_profile_overbought_exhaustion() -> None:
    """RSI > 70 in a BUY setup contradicts momentum with overbought warning."""
    row = {
        "close": 265.0,
        "ema_9": 263.0,
        "ema_20": 260.0,
        "vwap": 262.0,
        "rsi_14": 74.5,  # Overbought exhaustion trap
        "macd": 0.5,
        "macd_signal": 0.6,
        "macd_histogram": -0.1,  # Bearish MACD momentum
        "rvol_20": 0.6,  # Low volume
        "atr_14": 2.0,
    }

    profile = build_confirmation_profile(
        symbol="ITC",
        direction="BUY",
        row=row,
        timestamp="2026-10-12T10:30:00+05:30",
    )

    assert profile.group_statuses["momentum"] == "CONTRADICTS"
    assert profile.group_statuses["volume"] == "CONTRADICTS"
    # Contradicting momentum and volume prevents CONFIRMED status
    assert profile.overall_status in ("CONFLICTED", "UNCONFIRMED")


def test_build_confirmation_profile_warming_up_and_unavailable() -> None:
    """Missing or NaN values produce explicit WARMING_UP or UNAVAILABLE, never silent 0."""
    row = {
        "close": 100.0,
        "ema_9": float("nan"),
        "ema_20": float("nan"),
        "vwap": None,
        "adx_14": float("nan"),
        "rsi_14": None,
        "volume": None,
    }

    profile = build_confirmation_profile(
        symbol="TCS",
        direction="BUY",
        row=row,
        timestamp="2026-10-12T09:20:00+05:30",
    )

    statuses = {item.name: item.status for item in profile.items}
    assert statuses["ema_alignment"] == ConfirmationStatus.WARMING_UP
    assert statuses["vwap_relation"] in (ConfirmationStatus.UNAVAILABLE, ConfirmationStatus.WARMING_UP)
    assert statuses["adx_trend"] == ConfirmationStatus.WARMING_UP
    assert statuses["rsi_momentum"] == ConfirmationStatus.WARMING_UP
    assert statuses["volume_participation"] == ConfirmationStatus.UNAVAILABLE

    assert profile.unavailable_count >= 4
    assert profile.supporting_count == 0


def test_build_confirmation_profile_correlated_indicators_grouping() -> None:
    """Trend group items (EMA, VWAP, ADX) are grouped together to prevent vote inflation."""
    row = {
        "close": 100.0,
        # Trend supports
        "ema_9": 99.0,
        "ema_20": 98.0,
        "vwap": 99.0,
        "adx_14": 26.0,
        "plus_di_14": 30.0,
        "minus_di_14": 15.0,
        # But momentum contradicts
        "rsi_14": 78.0,
        "macd": 0.1,
        "macd_signal": 0.3,
        "macd_histogram": -0.2,
        # Volume contradicts
        "rvol_20": 0.5,
    }

    profile = build_confirmation_profile(
        symbol="RELIANCE",
        direction="BUY",
        row=row,
        timestamp="2026-10-12T11:00:00+05:30",
    )

    # Trend has 3 supporting items
    trend_items = [i for i in profile.items if i.group == EvidenceGroup.TREND]
    assert all(i.status == ConfirmationStatus.SUPPORTS for i in trend_items)
    # But because momentum and volume contradict, overall status cannot be CONFIRMED
    assert profile.overall_status != "CONFIRMED"
    assert profile.group_statuses["trend"] == "SUPPORTS"
    assert profile.group_statuses["momentum"] == "CONTRADICTS"
    assert profile.group_statuses["volume"] == "CONTRADICTS"


def test_confirmation_profile_serialization() -> None:
    """Confirmation profile correctly serializes to dict for API/snapshot delivery."""
    row = {"close": 100.0, "vwap": 99.5, "rsi_14": 52.0}
    profile = build_confirmation_profile(
        symbol="ITC",
        direction="WAIT",
        row=row,
        timestamp="2026-10-12T11:00:00+05:30",
    )
    d = profile.to_dict()
    assert d["symbol"] == "ITC"
    assert d["direction"] == "WAIT"
    assert isinstance(d["items"], list)
    assert len(d["items"]) > 0
    assert "group_statuses" in d

