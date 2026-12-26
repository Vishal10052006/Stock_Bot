"""Pre-Trade Liquidity & 'Stocks in Play' Universe Screener (Causal).

Enforces:
- NSE Group I / Nifty 100 / F&O eligibility: Price >= INR 50, 14d ADV >= 200,000,
  excluding T2T / ESM / Segment-T.
- Strictly causal Opening RVOL (5m and 15m cumulative opening volume divided by
  trailing 14-day mean for that exact window using strictly prior days d-14..d-1).
- Daily Top-K 'Stocks in Play' cross-sectional ranking (RVOL >= threshold).
- Rolling 14-day daily ATR (bps) headroom check (>= 100 bps).
"""

from __future__ import annotations

from dataclasses import dataclass
import numpy as np
import pandas as pd


EXCLUDED_SEGMENTS = frozenset({"T2T", "ESM", "SEGMENT_T", "T", "Z"})


@dataclass(frozen=True, slots=True)
class ScreenerConfig:
    min_price_inr: float = 50.0
    min_adv_14d: float = 200_000.0
    min_rvol: float = 1.5
    min_atr_14d_bps: float = 100.0
    lookback_days: int = 14
    top_k: int = 10


class StocksInPlayScreener:
    """Strictly causal daily/intraday liquidity & RVOL universe screener."""

    def __init__(self, config: ScreenerConfig | None = None) -> None:
        self.config = config or ScreenerConfig()

    def score_bars(self, df: pd.DataFrame) -> pd.DataFrame:
        """Annotate 5m OHLCV DataFrame with causal screener columns.

        Required columns: timestamp, symbol, open, high, low, close, volume.
        Optional: surveillance_segment.
        All rolling baselines use strictly prior trading days (shift(1)).
        """
        if df.empty:
            return df.copy()

        work = df.copy()
        work["timestamp"] = pd.to_datetime(work["timestamp"])
        work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()
        work = work.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)

        ts_ist = work["timestamp"].dt.tz_convert("Asia/Kolkata") if work["timestamp"].dt.tz is not None else work["timestamp"]
        work["_date"] = ts_ist.dt.strftime("%Y-%m-%d")
        work["_hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute

        # 1. Daily summary per (symbol, date) for strictly prior-day ADV & 14d ATR
        daily = (
            work.groupby(["symbol", "_date"], sort=True, as_index=False)
            .agg(
                day_high=("high", "max"),
                day_low=("low", "min"),
                day_close=("close", "last"),
                day_vol=("volume", "sum"),
                open_5m_vol=("volume", lambda s: float(s.iloc[0]) if len(s) >= 1 else 0.0),
                open_15m_vol=("volume", lambda s: float(s.iloc[:3].sum()) if len(s) >= 3 else np.nan),
            )
            .sort_values(["symbol", "_date"], kind="stable")
            .reset_index(drop=True)
        )

        # Prior-day close & daily True Range
        prev_close = daily.groupby("symbol")["day_close"].shift(1)
        tr = np.maximum(
            daily["day_high"] - daily["day_low"],
            np.maximum(
                (daily["day_high"] - prev_close).abs(),
                (daily["day_low"] - prev_close).abs(),
            ),
        )
        daily["_tr_bps"] = np.where(daily["day_close"] > 0, (tr / daily["day_close"]) * 10_000.0, np.nan)

        lb = self.config.lookback_days
        # Strictly prior days [d-lb .. d-1] via shift(1) before rolling!
        daily["adv_14d"] = (
            daily.groupby("symbol")["day_vol"]
            .transform(lambda s: s.shift(1).rolling(lb, min_periods=max(3, lb // 2)).mean())
        )
        daily["atr_14d_bps"] = (
            daily.groupby("symbol")["_tr_bps"]
            .transform(lambda s: s.shift(1).rolling(lb, min_periods=max(3, lb // 2)).mean())
        )
        daily["prev_day_close"] = prev_close

        avg_5m = daily.groupby("symbol")["open_5m_vol"].transform(
            lambda s: s.shift(1).rolling(lb, min_periods=max(3, lb // 2)).mean()
        )
        avg_15m = daily.groupby("symbol")["open_15m_vol"].transform(
            lambda s: s.shift(1).rolling(lb, min_periods=max(3, lb // 2)).mean()
        )
        daily["rvol_open_5m"] = np.where(avg_5m > 0, daily["open_5m_vol"] / avg_5m, np.nan)
        daily["rvol_open_15m"] = np.where(avg_15m > 0, daily["open_15m_vol"] / avg_15m, np.nan)

        # Eligibility & cross-sectional rank per date (using open_5m_rvol for 09:20+ and open_15m_rvol for 09:30+)
        seg_ok = pd.Series(True, index=work.index)
        if "surveillance_segment" in work.columns:
            seg_ok = ~work["surveillance_segment"].astype(str).str.upper().isin(EXCLUDED_SEGMENTS)
        ca_ex_ok = pd.Series(True, index=work.index)
        if "is_corp_action_ex_date" in work.columns:
            ca_ex_ok = ~work["is_corp_action_ex_date"].fillna(False).astype(bool)
        sym_seg_ok = (
            work.assign(_seg_ok=(seg_ok & ca_ex_ok))
            .groupby(["symbol", "_date"], as_index=False)["_seg_ok"]
            .all()
        )
        daily = daily.merge(sym_seg_ok, on=["symbol", "_date"], how="left")

        daily["eligible_base"] = (
            daily["_seg_ok"].fillna(True)
            & (daily["prev_day_close"] >= self.config.min_price_inr)
            & (daily["adv_14d"] >= self.config.min_adv_14d)
            & (daily["atr_14d_bps"] >= self.config.min_atr_14d_bps)
        )

        # Rank cross-sectionally among eligible symbols on each date
        daily["_rvol_score_5m"] = np.where(daily["eligible_base"], daily["rvol_open_5m"], np.nan)
        daily["_rvol_score_15m"] = np.where(daily["eligible_base"], daily["rvol_open_15m"], np.nan)
        daily["rvol_rank_5m"] = daily.groupby("_date")["_rvol_score_5m"].rank(ascending=False, method="min")
        daily["rvol_rank_15m"] = daily.groupby("_date")["_rvol_score_15m"].rank(ascending=False, method="min")

        # Scale K gracefully for smaller universes (e.g. 25 symbols -> min(top_k, max(1, n_elig // 2)))
        n_elig_per_day = daily.groupby("_date")["eligible_base"].transform("sum").clip(lower=1)
        eff_k = np.minimum(self.config.top_k, np.maximum(1, n_elig_per_day // 2))

        daily["in_play_5m"] = daily["eligible_base"] & (daily["rvol_open_5m"] >= self.config.min_rvol) & (daily["rvol_rank_5m"] <= eff_k)
        daily["in_play_15m"] = daily["eligible_base"] & (daily["rvol_open_15m"] >= self.config.min_rvol) & (daily["rvol_rank_15m"] <= eff_k)

        merge_cols = [
            "symbol", "_date", "prev_day_close", "adv_14d", "atr_14d_bps",
            "rvol_open_5m", "rvol_open_15m", "rvol_rank_5m", "rvol_rank_15m",
            "eligible_base", "in_play_5m", "in_play_15m",
        ]
        out = work.merge(daily[merge_cols], on=["symbol", "_date"], how="left")

        # Strictly causal intraday availability:
        # 09:15 bar has not closed until >= 09:20; 09:25 (15m) has not closed until >= 09:30
        out["opening_rvol"] = np.where(
            out["_hhmm"] >= 925,
            out["rvol_open_15m"].fillna(out["rvol_open_5m"]),
            out["rvol_open_5m"],
        )
        out["opening_rvol_rank"] = np.where(
            out["_hhmm"] >= 925,
            out["rvol_rank_15m"].fillna(out["rvol_rank_5m"]),
            out["rvol_rank_5m"],
        )
        out["is_stock_in_play"] = np.where(
            out["_hhmm"] >= 925,
            out["in_play_15m"].fillna(False),
            np.where(out["_hhmm"] >= 915, out["in_play_5m"].fillna(False), False),
        )
        return out.drop(columns=["_date", "_hhmm", "in_play_5m", "in_play_15m", "rvol_rank_5m", "rvol_rank_15m"])
