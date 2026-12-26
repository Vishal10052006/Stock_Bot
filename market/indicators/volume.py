"""Volume indicators for OHLCV market data.

Reference:
    ROADMAP_STOCK-BOT.pdf — Phase 4, Indicator Engine.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _validate_volume(volume: pd.Series) -> None:
    """Validate a volume series."""
    if not isinstance(volume, pd.Series):
        raise TypeError("volume must be a pandas Series")

    if volume.empty:
        raise ValueError("volume must not be empty")

    if not pd.api.types.is_numeric_dtype(volume):
        raise TypeError(
            "volume must contain numeric values"
        )

    if (volume < 0).any():
        raise ValueError(
            "volume must be non-negative"
        )


def rvol(
    volume: pd.Series,
    period: int = 20,
) -> pd.Series:
    """Calculate Relative Volume.

    RVOL compares the current candle volume with the average
    volume of the preceding ``period`` candles.

    Formula:

        RVOL =
            Current Volume
            -----------------------------
            Mean of Previous N Volumes

    The current candle is deliberately excluded from the
    reference average to avoid using the observation being
    evaluated as part of its own baseline.
    """
    _validate_volume(volume)

    if period <= 0:
        raise ValueError(
            "period must be greater than zero"
        )

    previous_average = (
        volume
        .shift(1)
        .rolling(
            window=period,
            min_periods=period,
        )
        .mean()
    )

    result = (
        volume
        .div(previous_average)
        .replace(
            [np.inf, -np.inf],
            np.nan,
        )
    )

    return result.rename(f"rvol_{period}")


def volume_change(
    volume: pd.Series,
    period: int = 1,
) -> pd.Series:
    """Calculate percentage change in volume.

    Formula:

        Volume Change =
            ((Current Volume / Previous Volume) - 1) × 100
    """
    _validate_volume(volume)

    if period <= 0:
        raise ValueError(
            "period must be greater than zero"
        )

    result = (
        volume
        .div(volume.shift(period))
        .sub(1.0)
        .mul(100.0)
        .replace(
            [np.inf, -np.inf],
            np.nan,
        )
    )

    return result.rename(
        f"volume_change_{period}"
    )


def cvd_5m_indicators(
    data: pd.DataFrame,
    *,
    zscore_window: int = 20,
    slope_period: int = 5,
) -> pd.DataFrame:
    """Compute strictly causal session cumulative volume delta (CVD) for 5m OHLCV bars.

    Classifies each bar's volume using Bar-Close Location (CLV) with prior-close
    tick-rule fallback on zero-range bars, resets cumulatively at each IST trading date
    per symbol, and derives causal intra-session z-score and slope.
    """
    required = {"high", "low", "close", "volume", "timestamp"}
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"missing required OHLCV columns: {sorted(missing)}")
    if zscore_window <= 1:
        raise ValueError("zscore_window must be > 1")
    if slope_period <= 0:
        raise ValueError("slope_period must be > 0")

    _validate_volume(data["volume"])
    timestamps = pd.to_datetime(data["timestamp"], errors="raise")
    if timestamps.dt.tz is None:
        raise ValueError("timestamp must be timezone-aware")

    ts_ist = timestamps.dt.tz_convert("Asia/Kolkata")
    date_key = ts_ist.dt.date
    if "symbol" in data.columns:
        sym_key = data["symbol"].astype(str).str.strip().str.upper()
        sess_keys = [sym_key, date_key]
    else:
        sym_key = pd.Series("SYMBOL", index=data.index)
        sess_keys = [date_key]

    high = data["high"].astype(float)
    low = data["low"].astype(float)
    close = data["close"].astype(float)
    vol = data["volume"].astype(float)
    prev_close = close.groupby(sym_key, sort=False).shift(1)

    hl_range = high - low
    clv = np.where(
        hl_range > 0.0,
        ((close - low) - (high - close)) / hl_range,
        np.sign((close - prev_close).fillna(0.0)),
    )
    signed_vol = pd.Series(
        vol.to_numpy(dtype=np.float64) * np.clip(clv, -1.0, 1.0),
        index=data.index,
        dtype=np.float64,
    )

    cvd_session = signed_vol.groupby(sess_keys, sort=False).cumsum()
    min_p = min(5, zscore_window)
    roll_mean = cvd_session.groupby(sess_keys, sort=False).transform(
        lambda s: s.rolling(window=zscore_window, min_periods=min_p).mean()
    )
    roll_std = (
        cvd_session.groupby(sess_keys, sort=False)
        .transform(lambda s: s.rolling(window=zscore_window, min_periods=min_p).std())
        .replace(0.0, np.nan)
    )
    cvd_z = ((cvd_session - roll_mean) / roll_std).replace([np.inf, -np.inf], np.nan)
    cvd_slope = cvd_session.groupby(sess_keys, sort=False).diff(slope_period) / float(slope_period)

    return pd.DataFrame(
        {
            "cvd_5m": cvd_session,
            "cvd_5m_zscore": cvd_z,
            "cvd_5m_slope_5": cvd_slope,
        },
        index=data.index,
    )


def add_volume_indicators(
    data: pd.DataFrame,
    *,
    rvol_period: int = 20,
    volume_change_period: int = 1,
) -> pd.DataFrame:
    """Add volume indicators to an OHLCV DataFrame.

    Added columns:

        rvol_20
        volume_change_1
    """
    if "volume" not in data.columns:
        raise ValueError(
            "missing required OHLCV columns: ['volume']"
        )

    result = data.copy()

    result[
        f"rvol_{rvol_period}"
    ] = rvol(
        result["volume"],
        rvol_period,
    )

    result[
        f"volume_change_{volume_change_period}"
    ] = volume_change(
        result["volume"],
        volume_change_period,
    )

    return result
