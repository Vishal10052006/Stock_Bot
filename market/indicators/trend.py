"""Trend indicators for OHLCV market data.

The functions in this module calculate deterministic technical indicators
from validated OHLCV data.

Reference:
    ROADMAP_STOCK-BOT.pdf — Phase 4, Indicator Engine.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _validate_ohlcv(data: pd.DataFrame) -> None:
    """Validate the minimum OHLCV columns required by this module."""
    required_columns = {
        "open",
        "high",
        "low",
        "close",
        "volume",
    }

    missing = required_columns.difference(data.columns)

    if missing:
        raise ValueError(
            f"missing required OHLCV columns: {sorted(missing)}"
        )


def ema(
    close: pd.Series,
    period: int,
) -> pd.Series:
    """Calculate exponential moving average."""
    if period <= 0:
        raise ValueError("period must be greater than zero")

    if not isinstance(close, pd.Series):
        raise TypeError("close must be a pandas Series")

    return close.ewm(
        span=period,
        adjust=False,
        min_periods=period,
    ).mean()


def sma(
    close: pd.Series,
    period: int,
) -> pd.Series:
    """Calculate simple moving average."""
    if period <= 0:
        raise ValueError("period must be greater than zero")

    if not isinstance(close, pd.Series):
        raise TypeError("close must be a pandas Series")

    return close.rolling(
        window=period,
        min_periods=period,
    ).mean()


def vwap(data: pd.DataFrame) -> pd.Series:
    """Calculate cumulative session VWAP.

    The input must contain:
        high, low, close, volume

    If a ``timestamp`` column is present, VWAP resets automatically at
    each calendar day. The timestamp must be timezone-aware.

    Formula:
        Typical Price = (High + Low + Close) / 3
        VWAP = cumulative(Typical Price * Volume) / cumulative(Volume)
    """
    _validate_ohlcv(data)

    if "timestamp" not in data.columns:
        raise ValueError(
            "timestamp column is required for session VWAP"
        )

    timestamps = pd.to_datetime(
        data["timestamp"],
        errors="raise",
    )

    if timestamps.dt.tz is None:
        raise ValueError(
            "timestamp must be timezone-aware"
        )

    typical_price = (
        data["high"]
        + data["low"]
        + data["close"]
    ) / 3.0

    price_volume = typical_price * data["volume"]

    session_key = timestamps.dt.date

    cumulative_pv = price_volume.groupby(
        session_key,
        sort=False,
    ).cumsum()

    cumulative_volume = data["volume"].groupby(
        session_key,
        sort=False,
    ).cumsum()

    result = cumulative_pv / cumulative_volume

    # A zero-volume session cannot produce a meaningful VWAP.
    result = result.replace(
        [np.inf, -np.inf],
        np.nan,
    )

    return result.rename("vwap")


def vwap_bands(
    data: pd.DataFrame,
    *,
    eps: float = 1e-6,
) -> pd.DataFrame:
    """Calculate strictly causal cumulative session VWAP and volume-weighted std bands.

    Resets cleanly at each IST trading date (09:15 IST) and groups independently per
    ``symbol`` when present. Uses shifted-anchor variance around each session's initial
    typical price to eliminate floating-point catastrophic cancellation while preserving
    100% prefix invariance under arbitrary sequence truncation.
    """
    _validate_ohlcv(data)
    if "timestamp" not in data.columns:
        raise ValueError("timestamp column is required for session VWAP bands")
    if eps <= 0.0:
        raise ValueError("eps must be positive")

    timestamps = pd.to_datetime(data["timestamp"], errors="raise")
    if timestamps.dt.tz is None:
        raise ValueError("timestamp must be timezone-aware")

    ts_ist = timestamps.dt.tz_convert("Asia/Kolkata")
    date_key = ts_ist.dt.date
    if "symbol" in data.columns:
        sym_key = data["symbol"].astype(str).str.strip().str.upper()
        group_keys = [sym_key, date_key]
    else:
        group_keys = [date_key]

    tp = (
        data["high"].astype(float)
        + data["low"].astype(float)
        + data["close"].astype(float)
    ) / 3.0
    vol = data["volume"].astype(float)

    tp0 = tp.groupby(group_keys, sort=False).transform("first")
    delta = tp - tp0
    cum_v = vol.groupby(group_keys, sort=False).cumsum()
    cum_dv = (delta * vol).groupby(group_keys, sort=False).cumsum()
    cum_d2v = ((delta * delta) * vol).groupby(group_keys, sort=False).cumsum()

    valid_v = cum_v > 0.0
    mean_d = np.where(valid_v, cum_dv / cum_v, np.nan)
    mean_d2 = np.where(valid_v, cum_d2v / cum_v, np.nan)
    var_vwap = np.where(valid_v, np.maximum(mean_d2 - (mean_d * mean_d), 0.0), np.nan)

    vwap_val = np.where(valid_v, tp0.to_numpy(dtype=np.float64) + mean_d, np.nan)
    std_val = np.where(valid_v, np.sqrt(var_vwap), np.nan)
    close_arr = data["close"].to_numpy(dtype=np.float64)
    z_val = np.where(valid_v, (close_arr - vwap_val) / np.maximum(std_val, float(eps)), np.nan)

    return pd.DataFrame(
        {
            "vwap": vwap_val,
            "vwap_std": std_val,
            "vwap_upper_1s": vwap_val + std_val,
            "vwap_lower_1s": vwap_val - std_val,
            "vwap_upper_2s": vwap_val + 2.0 * std_val,
            "vwap_lower_2s": vwap_val - 2.0 * std_val,
            "vwap_zscore": z_val,
        },
        index=data.index,
    )


def add_trend_indicators(
    data: pd.DataFrame,
    *,
    sma_period: int = 20,
) -> pd.DataFrame:
    """Return a copy of OHLCV data with trend indicators added.

    Added columns:
        ema_9
        ema_20
        ema_50
        sma
        vwap
    """
    _validate_ohlcv(data)

    if sma_period <= 0:
        raise ValueError(
            "sma_period must be greater than zero"
        )

    result = data.copy()

    result["ema_9"] = ema(
        result["close"],
        9,
    )

    result["ema_20"] = ema(
        result["close"],
        20,
    )

    result["ema_50"] = ema(
        result["close"],
        50,
    )

    result["sma"] = sma(
        result["close"],
        sma_period,
    )

    result["vwap"] = vwap(result)

    return result
