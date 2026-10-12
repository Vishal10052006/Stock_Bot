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


def adx(
    data: pd.DataFrame,
    period: int = 14,
) -> pd.DataFrame:
    """Calculate Welles Wilder's Average Directional Index (ADX), +DI, and -DI.

    Formulas:
        UpMove = High[t] - High[t-1]
        DownMove = Low[t-1] - Low[t]
        +DM = UpMove if UpMove > DownMove and UpMove > 0 else 0.0
        -DM = DownMove if DownMove > UpMove and DownMove > 0 else 0.0
        TR = max(High - Low, |High - PrevClose|, |Low - PrevClose|)

        ATR = WilderSmooth(TR, period)
        +DI = 100 * WilderSmooth(+DM, period) / ATR
        -DI = 100 * WilderSmooth(-DM, period) / ATR
        DX = 100 * |+DI - -DI| / (+DI + -DI)
        ADX = WilderSmooth(DX, period)

    Returns:
        DataFrame containing:
            plus_di_{period}
            minus_di_{period}
            adx_{period}
    """
    _validate_ohlcv(data)

    if period <= 0:
        raise ValueError("period must be greater than zero")

    high = data["high"].astype(float)
    low = data["low"].astype(float)
    close = data["close"].astype(float)
    prev_close = close.shift(1)

    # 1. True Range
    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    # 2. Directional Movement
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = pd.Series(0.0, index=data.index, dtype=float)
    minus_dm = pd.Series(0.0, index=data.index, dtype=float)

    pos_up = (up_move > down_move) & (up_move > 0)
    pos_down = (down_move > up_move) & (down_move > 0)

    plus_dm[pos_up] = up_move[pos_up]
    minus_dm[pos_down] = down_move[pos_down]

    if not data.empty:
        plus_dm.iloc[0] = np.nan
        minus_dm.iloc[0] = np.nan

    # 3. Wilder smoothing (alpha = 1.0 / period, adjust=False, min_periods=period)
    smooth_tr = tr.ewm(
        alpha=1.0 / period,
        adjust=False,
        min_periods=period,
    ).mean()

    smooth_plus_dm = plus_dm.ewm(
        alpha=1.0 / period,
        adjust=False,
        min_periods=period,
    ).mean()

    smooth_minus_dm = minus_dm.ewm(
        alpha=1.0 / period,
        adjust=False,
        min_periods=period,
    ).mean()

    # 4. Directional Indicators
    plus_di = pd.Series(np.nan, index=data.index, dtype=float)
    minus_di = pd.Series(np.nan, index=data.index, dtype=float)

    valid_tr = smooth_tr.notna() & (smooth_tr > 0)
    plus_di[valid_tr] = 100.0 * (smooth_plus_dm[valid_tr] / smooth_tr[valid_tr])
    minus_di[valid_tr] = 100.0 * (smooth_minus_dm[valid_tr] / smooth_tr[valid_tr])

    # 5. Directional Index (DX)
    di_sum = plus_di + minus_di
    di_diff = (plus_di - minus_di).abs()

    dx = pd.Series(np.nan, index=data.index, dtype=float)
    valid_sum = di_sum.notna() & (di_sum > 0)
    dx[valid_sum] = 100.0 * (di_diff[valid_sum] / di_sum[valid_sum])

    # 6. ADX = Wilder smoothing of DX
    adx_series = dx.ewm(
        alpha=1.0 / period,
        adjust=False,
        min_periods=period,
    ).mean()

    return pd.DataFrame(
        {
            f"plus_di_{period}": plus_di,
            f"minus_di_{period}": minus_di,
            f"adx_{period}": adx_series,
        },
        index=data.index,
    )


def add_trend_indicators(
    data: pd.DataFrame,
    *,
    sma_period: int = 20,
    adx_period: int = 14,
) -> pd.DataFrame:
    """Return a copy of OHLCV data with trend indicators added.

    Added columns:
        ema_9
        ema_20
        ema_50
        sma
        vwap
        plus_di_{adx_period}
        minus_di_{adx_period}
        adx_{adx_period}
    """
    _validate_ohlcv(data)

    if sma_period <= 0:
        raise ValueError(
            "sma_period must be greater than zero"
        )
    if adx_period <= 0:
        raise ValueError(
            "adx_period must be greater than zero"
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

    adx_df = adx(result, period=adx_period)
    result[f"plus_di_{adx_period}"] = adx_df[f"plus_di_{adx_period}"]
    result[f"minus_di_{adx_period}"] = adx_df[f"minus_di_{adx_period}"]
    result[f"adx_{adx_period}"] = adx_df[f"adx_{adx_period}"]
    result["adx"] = adx_df[f"adx_{adx_period}"]
    result["plus_di"] = adx_df[f"plus_di_{adx_period}"]
    result["minus_di"] = adx_df[f"minus_di_{adx_period}"]

    return result

