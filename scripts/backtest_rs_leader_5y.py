#!/usr/bin/env python3
"""Backtest proprietary Cross-Sectional Relative-Strength Leader/Laggard + Order-Flow strategy on 5Y data."""

from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
DATA_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
ROUND_TRIP_COST_PCT = 0.0014  # 14 bps NSE cash intraday


def prepare_cross_sectional(path: Path) -> pd.DataFrame:
    raw = pd.read_parquet(path)
    raw["timestamp"] = pd.to_datetime(raw["timestamp"], utc=True)
    raw = raw.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    ts_ist = raw["timestamp"].dt.tz_convert(IST)
    raw["ist_date"] = ts_ist.dt.date
    raw["hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute
    raw["year"] = ts_ist.dt.year

    nifty = raw[raw["symbol"] == "NIFTY 50"].copy().sort_values("timestamp")
    n_open = nifty.groupby("ist_date")["open"].transform("first")
    nifty["nifty_day_pct"] = ((nifty["close"] - n_open) / n_open) * 100.0
    n_ef = nifty["close"].ewm(span=8, adjust=False).mean()
    n_es = nifty["close"].ewm(span=21, adjust=False).mean()
    nifty["nifty_slope"] = ((n_ef - n_es) / n_es) * 100.0
    n_ctx = nifty[["timestamp", "nifty_day_pct", "nifty_slope"]]

    eq = raw[raw["symbol"] != "NIFTY 50"].copy()
    parts: list[pd.DataFrame] = []
    for _sym, g in eq.groupby("symbol", sort=False):
        g = g.copy().reset_index(drop=True)
        prev_c = g["close"].shift(1)
        tr = pd.concat(
            [g["high"] - g["low"], (g["high"] - prev_c).abs(), (g["low"] - prev_c).abs()],
            axis=1,
        ).max(axis=1)
        g["atr_14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()

        tp = (g["high"] + g["low"] + g["close"]) / 3.0
        vwap = (tp * g["volume"]).groupby(g["ist_date"]).cumsum() / g["volume"].groupby(g["ist_date"]).cumsum().replace(0, np.nan)
        g["vwap"] = vwap
        g["vwap_dist_pct"] = ((g["close"] - vwap) / vwap) * 100.0

        day_open = g.groupby("ist_date")["open"].transform("first")
        g["day_chg_pct"] = ((g["close"] - day_open) / day_open) * 100.0

        avg_v = g["volume"].shift(1).rolling(20, min_periods=5).mean().replace(0, np.nan)
        g["rvol"] = (g["volume"] / avg_v).fillna(1.0)

        # Bar CLV order-flow proxy
        rng = (g["high"] - g["low"]).replace(0, np.nan)
        g["clv"] = (((g["close"] - g["low"]) - (g["high"] - g["close"])) / rng).fillna(0.0)
        g["ema_8"] = g["close"].ewm(span=8, adjust=False).mean()
        g["ema_21"] = g["close"].ewm(span=21, adjust=False).mean()
        parts.append(g)

    df = pd.concat(parts, ignore_index=True).merge(n_ctx, on="timestamp", how="left")
    df["rs_vs_nifty"] = df["day_chg_pct"] - df["nifty_day_pct"]

    # Cross-sectional rank at each timestamp (1 = strongest leader, 1 = weakest laggard)
    df["rs_rank_desc"] = df.groupby("timestamp")["rs_vs_nifty"].rank(ascending=False, method="min")
    df["rs_rank_asc"] = df.groupby("timestamp")["rs_vs_nifty"].rank(ascending=True, method="min")
    return df.dropna(subset=["atr_14", "vwap", "rs_vs_nifty"]).sort_values(["symbol", "timestamp"]).reset_index(drop=True)


def run_sim(sub: pd.DataFrame, sig_mask: np.ndarray, sl_atr: float, rr: float, label: str, *, trail_at_1r: bool = False) -> None:
    syms = sub["symbol"].to_numpy()
    dates = sub["ist_date"].to_numpy()
    hhmm = sub["hhmm"].to_numpy()
    highs = sub["high"].to_numpy()
    lows = sub["low"].to_numpy()
    closes = sub["close"].to_numpy()
    atrs = sub["atr_14"].to_numpy()

    rets = []
    i, n = 0, len(sub)
    while i < n - 1:
        d = sig_mask[i]
        if d == 0:
            i += 1
            continue
        cs, cd, entry = syms[i], dates[i], closes[i]
        risk = max(sl_atr * atrs[i], entry * 0.0035)
        sl = entry - risk if d == 1 else entry + risk
        tgt = entry + rr * risk if d == 1 else entry - rr * risk
        t1 = entry + 1.0 * risk if d == 1 else entry - 1.0 * risk
        hit_t1 = False
        j = i + 1
        ep = entry
        while j < n and syms[j] == cs and dates[j] == cd:
            if d == 1:
                if lows[j] <= sl:
                    ep = sl
                    break
                if highs[j] >= tgt:
                    ep = tgt
                    break
                if trail_at_1r and not hit_t1 and highs[j] >= t1:
                    hit_t1 = True
                    sl = entry  # move SL to breakeven after +1R
            else:
                if highs[j] >= sl:
                    ep = sl
                    break
                if lows[j] <= tgt:
                    ep = tgt
                    break
                if trail_at_1r and not hit_t1 and lows[j] <= t1:
                    hit_t1 = True
                    sl = entry
            if hhmm[j] >= 1515:
                ep = closes[j]
                break
            j += 1
        else:
            ep = closes[j - 1]
        g = ((ep - entry) / entry) if d == 1 else ((entry - ep) / entry)
        rets.append(g - ROUND_TRIP_COST_PCT)
        i = j + 1

    if not rets:
        print(f"{label:44s} | 0 trades")
        return
    a = np.array(rets)
    w, l = a[a > 0], a[a <= 0]
    pf = float(w.sum()) / max(1e-9, float(abs(l.sum())))
    print(f"{label:44s} | n={len(a):4d} | WR={len(w)/len(a)*100:5.2f}% | PF={pf:5.3f} | Net={a.sum()*100:7.2f}% | Avg={a.mean()*10000:6.2f} bps")


def main() -> None:
    df = prepare_cross_sectional(DATA_PATH)
    for split, sub in [("IS 2022-2024", df[df["year"] <= 2024].reset_index(drop=True)), ("OOS 2025-2026", df[df["year"] >= 2025].reset_index(drop=True))]:
        print(f"\n=== {split} ===")
        # Strategy 1: Top-1 RS Leader/Laggard Pullback to VWAP/EMA8 + Order-Flow CLV
        s1 = np.where(
            (sub["hhmm"] >= 945) & (sub["hhmm"] <= 1330)
            & (sub["rs_rank_desc"] == 1)
            & (sub["rs_vs_nifty"] >= 0.80)
            & (sub["day_chg_pct"] >= 1.00)
            & (sub["vwap_dist_pct"] >= 0.0) & (sub["vwap_dist_pct"] <= 0.60)
            & (sub["clv"] >= 0.25)
            & (sub["rvol"] >= 1.1)
            & (sub["nifty_slope"] >= -0.02),
            1,
            np.where(
                (sub["hhmm"] >= 945) & (sub["hhmm"] <= 1330)
                & (sub["rs_rank_asc"] == 1)
                & (sub["rs_vs_nifty"] <= -0.80)
                & (sub["day_chg_pct"] <= -1.00)
                & (sub["vwap_dist_pct"] <= 0.0) & (sub["vwap_dist_pct"] >= -0.60)
                & (sub["clv"] <= -0.25)
                & (sub["rvol"] >= 1.1)
                & (sub["nifty_slope"] <= 0.02),
                -1,
                0,
            ),
        )
        run_sim(sub, s1, 1.8, 2.0, "RS_Top1_Pullback_RR2.0")
        run_sim(sub, s1, 1.8, 2.0, "RS_Top1_Pullback_RR2.0_TrailBE", trail_at_1r=True)

        # Strategy 2: Top-2 RS Leader/Laggard Momentum Continuation (early morning 09:30-11:30)
        s2 = np.where(
            (sub["hhmm"] >= 930) & (sub["hhmm"] <= 1130)
            & (sub["rs_rank_desc"] <= 2)
            & (sub["rs_vs_nifty"] >= 1.00)
            & (sub["ema_8"] > sub["ema_21"])
            & (sub["clv"] >= 0.35)
            & (sub["rvol"] >= 1.5),
            1,
            np.where(
                (sub["hhmm"] >= 930) & (sub["hhmm"] <= 1130)
                & (sub["rs_rank_asc"] <= 2)
                & (sub["rs_vs_nifty"] <= -1.00)
                & (sub["ema_8"] < sub["ema_21"])
                & (sub["clv"] <= -0.35)
                & (sub["rvol"] >= 1.5),
                -1,
                0,
            ),
        )
        run_sim(sub, s2, 2.0, 2.5, "RS_Top2_MorningMom_RR2.5")

        # Strategy 3: Mean-Reversion Fade of Overextended Laggard/Leader at 10:30-14:00 (2.0% move + reversal bar)
        s3 = np.where(
            (sub["hhmm"] >= 1030) & (sub["hhmm"] <= 1400)
            & (sub["rs_rank_asc"] == 1)
            & (sub["day_chg_pct"] <= -2.00)
            & (sub["vwap_dist_pct"] <= -1.00)
            & (sub["clv"] >= 0.50)
            & (sub["rvol"] >= 1.2),
            1,
            np.where(
                (sub["hhmm"] >= 1030) & (sub["hhmm"] <= 1400)
                & (sub["rs_rank_desc"] == 1)
                & (sub["day_chg_pct"] >= 2.00)
                & (sub["vwap_dist_pct"] >= 1.00)
                & (sub["clv"] <= -0.50)
                & (sub["rvol"] >= 1.2),
                -1,
                0,
            ),
        )
        run_sim(sub, s3, 1.5, 2.0, "RS_ExtremeFade_2pct_RR2.0")


if __name__ == "__main__":
    main()
