"""Causal Intraday Clock, Path-Efficiency Filters, Filtered HMM & Structural M1 Sleeves."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from enum import Enum
import math
import numpy as np
import pandas as pd


class ClockWindow(str, Enum):
    OPENING_NOISE = "OPENING_NOISE"    # 09:15 - 09:30 IST
    TREND_SESSION = "TREND_SESSION"    # 09:30 - 11:00 & 13:30 - 14:30 IST
    MIDDAY_CHOP = "MIDDAY_CHOP"        # 11:00 - 13:30 IST
    LATE_SESSION = "LATE_SESSION"      # 14:30 - 14:45 IST
    CLOSE_BLOCKED = "CLOSE_BLOCKED"    # >= 14:45 IST


@dataclass(frozen=True, slots=True)
class RegimeConfig:
    chop_period: int = 14
    adx_period: int = 14
    chop_congested_threshold: float = 61.8
    chop_trend_threshold: float = 38.2
    adx_trend_threshold: float = 25.0
    vix_block_threshold: float = 25.0
    vix_flatten_threshold: float = 30.0
    mr_vwap_z_threshold: float = 1.5


def classify_ist_window(ts: pd.Timestamp) -> ClockWindow:
    t_ist = ts.tz_convert("Asia/Kolkata").time() if ts.tzinfo is not None else ts.time()
    if t_ist < time(9, 30):
        return ClockWindow.OPENING_NOISE
    if time(9, 30) <= t_ist < time(11, 0):
        return ClockWindow.TREND_SESSION
    if time(11, 0) <= t_ist < time(13, 30):
        return ClockWindow.MIDDAY_CHOP
    if time(13, 30) <= t_ist < time(14, 30):
        return ClockWindow.TREND_SESSION
    if time(14, 30) <= t_ist < time(14, 45):
        return ClockWindow.LATE_SESSION
    return ClockWindow.CLOSE_BLOCKED


class CausalRegimeHMM:
    """2-state Gaussian HMM using strictly causal filtered probabilities P(s_t | o_{1:t}).

    NEVER uses Viterbi or forward-backward smoothing, and enforces a minimum
    dwell time to suppress bar-to-bar regime whipsaw.
    """

    def __init__(self, *, min_dwell_bars: int = 3) -> None:
        self.min_dwell_bars = max(1, int(min_dwell_bars))
        self.means = np.array([0.0, 0.0], dtype=np.float64)
        self.stds = np.array([0.002, 0.006], dtype=np.float64)
        self.trans = np.array([[0.92, 0.08], [0.10, 0.90]], dtype=np.float64)
        self.init_prob = np.array([0.5, 0.5], dtype=np.float64)

    def fit(self, log_returns: np.ndarray) -> "CausalRegimeHMM":
        arr = np.abs(np.asarray(log_returns, dtype=np.float64))
        arr = arr[np.isfinite(arr)]
        if len(arr) >= 20:
            q_low, q_high = np.quantile(arr, [0.35, 0.75])
            self.means = np.array([float(q_low), float(q_high)], dtype=np.float64)
            s_low = float(np.std(arr[arr <= np.median(arr)]) + 1e-5)
            s_high = float(np.std(arr[arr > np.median(arr)]) + 1e-5)
            self.stds = np.array([max(1e-4, s_low), max(2e-4, s_high)], dtype=np.float64)
        return self

    def filter_series(self, log_returns: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return causal filtered P(high_vol | o_{1:t}) and dwell-filtered state {0, 1}."""
        obs = np.abs(np.asarray(log_returns, dtype=np.float64))
        n = len(obs)
        p_high = np.full(n, 0.5, dtype=np.float64)
        states = np.zeros(n, dtype=np.int32)

        alpha = self.init_prob.copy()
        cur_state = 0
        dwell = 0

        for i in range(n):
            x = obs[i]
            if np.isfinite(x):
                pred = alpha @ self.trans
                emit = np.exp(-0.5 * ((x - self.means) / self.stds) ** 2) / (self.stds * math.sqrt(2.0 * math.pi))
                post = pred * np.maximum(emit, 1e-12)
                s = float(np.sum(post))
                alpha = post / s if s > 0 else np.array([0.5, 0.5])
            p_high[i] = float(alpha[1])
            raw_state = 1 if alpha[1] >= 0.5 else 0
            if raw_state != cur_state:
                if dwell >= self.min_dwell_bars:
                    cur_state = raw_state
                    dwell = 1
                else:
                    dwell += 1
            else:
                dwell += 1
            states[i] = cur_state

        return p_high, states


def compute_causal_regime_features(
    df: pd.DataFrame,
    config: RegimeConfig | None = None,
) -> pd.DataFrame:
    """Compute strictly causal CHOP, ADX, Session VWAP Z-score, and IST clock windows."""
    cfg = config or RegimeConfig()
    if df.empty:
        return df.copy()

    work = df.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()
    work = work.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)

    ts_ist = work["timestamp"].dt.tz_convert("Asia/Kolkata") if work["timestamp"].dt.tz is not None else work["timestamp"]
    work["_date"] = ts_ist.dt.strftime("%Y-%m-%d")
    work["clock_window"] = [classify_ist_window(pd.Timestamp(t)).value for t in work["timestamp"]]

    n_chop = cfg.chop_period
    n_adx = cfg.adx_period

    def _per_symbol(grp: pd.DataFrame) -> pd.DataFrame:
        g = grp.copy()
        prev_c = g["close"].shift(1)
        prev_h = g["high"].shift(1)
        prev_l = g["low"].shift(1)

        tr = np.maximum(
            g["high"] - g["low"],
            np.maximum((g["high"] - prev_c).abs(), (g["low"] - prev_c).abs()),
        )
        sum_tr = tr.rolling(n_chop, min_periods=n_chop).sum()
        max_h = g["high"].rolling(n_chop, min_periods=n_chop).max()
        min_l = g["low"].rolling(n_chop, min_periods=n_chop).min()
        hl_span = max_h - min_l
        chop = np.where(
            (hl_span > 0) & (sum_tr > 0),
            100.0 * np.log10(sum_tr / hl_span) / math.log10(n_chop),
            np.nan,
        )
        g["chop_14"] = chop
        # Causal expanding percentile of CHOP
        g["chop_pct_rank"] = pd.Series(chop, index=g.index).expanding(min_periods=20).rank(pct=True)

        # Causal Wilder-style ADX(14)
        up_move = g["high"] - prev_h
        down_move = prev_l - g["low"]
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        atr_w = tr.ewm(alpha=1.0 / n_adx, adjust=False, min_periods=n_adx).mean()
        plus_di = 100.0 * pd.Series(plus_dm, index=g.index).ewm(alpha=1.0 / n_adx, adjust=False, min_periods=n_adx).mean() / atr_w.replace(0.0, np.nan)
        minus_di = 100.0 * pd.Series(minus_dm, index=g.index).ewm(alpha=1.0 / n_adx, adjust=False, min_periods=n_adx).mean() / atr_w.replace(0.0, np.nan)
        dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
        g["adx_14"] = dx.ewm(alpha=1.0 / n_adx, adjust=False, min_periods=n_adx).mean()
        g["atr_14_causal"] = atr_w

        # Causal Session VWAP & ATR-normalized VWAP distance
        tp = (g["high"] + g["low"] + g["close"]) / 3.0
        pv = tp * g["volume"]
        cum_pv = pv.groupby(g["_date"]).cumsum()
        cum_v = g["volume"].groupby(g["_date"]).cumsum().replace(0.0, np.nan)
        g["session_vwap"] = cum_pv / cum_v
        g["vwap_atr_z"] = (g["close"] - g["session_vwap"]) / atr_w.replace(0.0, np.nan)
        return g

    parts = [_per_symbol(grp) for _, grp in work.groupby("symbol", sort=False)]
    out = pd.concat(parts, ignore_index=True) if parts else work.copy()
    if "india_vix" in out.columns:
        out["vix_crisis_block"] = out["india_vix"] > cfg.vix_block_threshold
        out["vix_crisis_flatten"] = out["india_vix"] > cfg.vix_flatten_threshold
    else:
        out["vix_crisis_block"] = False
        out["vix_crisis_flatten"] = False

    return out.drop(columns=["_date"])


def generate_structural_m1_sleeves(
    df: pd.DataFrame,
    config: RegimeConfig | None = None,
) -> pd.DataFrame:
    """Emit causal M1-Breakout (ORB + VWAP) and M1-MeanReversion sleeves with per-symbol/day latch.

    Enforces:
    - Strict Stocks-in-Play mask (is_stock_in_play)
    - Causal Opening Range (09:15-09:25 IST) computed only after 09:30 IST
    - Max 1 M1_BREAKOUT per (symbol, date) and max 1 M1_MEAN_REVERSION per (symbol, date)
    """
    cfg = config or RegimeConfig()
    work = df.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    ts_ist = work["timestamp"].dt.tz_convert("Asia/Kolkata") if work["timestamp"].dt.tz is not None else work["timestamp"]
    work["_date"] = ts_ist.dt.strftime("%Y-%m-%d")
    work["_hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute

    in_play = work["is_stock_in_play"].fillna(False) if "is_stock_in_play" in work.columns else pd.Series(True, index=work.index)
    vix_ok = ~work["vix_crisis_block"].fillna(False) if "vix_crisis_block" in work.columns else pd.Series(True, index=work.index)

    # Causal Opening Range (09:15..09:25 bars, strictly completed before 09:30)
    orb_mask = work["_hhmm"] < 930
    orb_stats = (
        work[orb_mask]
        .groupby(["symbol", "_date"], as_index=False)
        .agg(orb_high=("high", "max"), orb_low=("low", "min"))
    )
    work = work.merge(orb_stats, on=["symbol", "_date"], how="left")

    # M1-Breakout: TREND_SESSION, Stock in Play, not congested CHOP, VWAP aligned, breaks ORB H/L
    trend_win = work["clock_window"] == ClockWindow.TREND_SESSION.value
    not_chop = work["chop_14"].fillna(50.0) <= cfg.chop_congested_threshold
    bo_long_raw = trend_win & in_play & vix_ok & not_chop & (work["close"] > work["session_vwap"]) & (work["close"] > work["orb_high"])
    bo_short_raw = trend_win & in_play & vix_ok & not_chop & (work["close"] < work["session_vwap"]) & (work["close"] < work["orb_low"])

    # M1-MeanReversion: MIDDAY_CHOP, Stock in Play, rangebound, fade extended VWAP Z
    mr_win = work["clock_window"] == ClockWindow.MIDDAY_CHOP.value
    range_ok = (work["chop_14"].fillna(50.0) >= 55.0) | (work["adx_14"].fillna(20.0) < cfg.adx_trend_threshold)
    mr_long_raw = mr_win & in_play & vix_ok & range_ok & (work["vwap_atr_z"] <= -cfg.mr_vwap_z_threshold)
    mr_short_raw = mr_win & in_play & vix_ok & range_ok & (work["vwap_atr_z"] >= cfg.mr_vwap_z_threshold)

    # Per-(symbol, date) latch: keep strictly the FIRST trigger per sleeve per session
    bo_any = bo_long_raw | bo_short_raw
    mr_any = mr_long_raw | mr_short_raw
    bo_first = bo_any & (bo_any.groupby([work["symbol"], work["_date"]]).cumsum() == 1)
    mr_first = mr_any & (mr_any.groupby([work["symbol"], work["_date"]]).cumsum() == 1)

    bo_dir = np.where(bo_first & bo_long_raw, 1, np.where(bo_first & bo_short_raw, -1, 0))
    mr_dir = np.where(mr_first & mr_long_raw, 1, np.where(mr_first & mr_short_raw, -1, 0))

    work["m1_sleeve_dir"] = np.where(bo_dir != 0, bo_dir, mr_dir)
    work["m1_sleeve_name"] = np.where(
        bo_dir != 0,
        "M1_BREAKOUT",
        np.where(mr_dir != 0, "M1_MEAN_REVERSION", "NONE"),
    )
    return work.drop(columns=["_date", "_hhmm"])
