#!/usr/bin/env python3
"""Backtest proprietary Top-Mover & Relative-Strength strategies across 20 years (2006-2026) of NIFTY 50."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd

DATA_PATH = Path("data/paper/nifty50_daily_20y_2006_2026.parquet")
COST_PCT = 0.0020  # 20 bps round-trip NSE delivery/swing cost (STT + brokerage + slippage)


def prepare(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    df["date"] = df["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date
    df["year"] = df["timestamp"].dt.tz_convert("Asia/Kolkata").dt.year

    nifty = df[df["symbol"] == "NIFTY 50"].copy().sort_values("timestamp")
    nifty["n_sma50"] = nifty["close"].rolling(50).mean()
    nifty["n_sma200"] = nifty["close"].rolling(200).mean()
    nifty["n_ret20"] = nifty["close"].pct_change(20) * 100.0
    n_ctx = nifty[["timestamp", "n_sma50", "n_sma200", "n_ret20", "close"]].rename(columns={"close": "n_close"})

    eq = df[df["symbol"] != "NIFTY 50"].copy()
    parts = []
    for _sym, g in eq.groupby("symbol", sort=False):
        g = g.copy().reset_index(drop=True)
        g["sma20"] = g["close"].rolling(20).mean()
        g["sma50"] = g["close"].rolling(50).mean()
        g["sma200"] = g["close"].rolling(200).mean()
        g["ret1"] = g["close"].pct_change(1) * 100.0
        g["ret5"] = g["close"].pct_change(5) * 100.0
        g["ret20"] = g["close"].pct_change(20) * 100.0
        g["ret60"] = g["close"].pct_change(60) * 100.0
        d = g["close"].diff()
        up2 = d.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
        dn2 = (-d.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean().replace(0, np.nan)
        g["rsi2"] = 100.0 - (100.0 / (1.0 + up2 / dn2))
        avg_v = g["volume"].shift(1).rolling(20).mean().replace(0, np.nan)
        g["rvol"] = (g["volume"] / avg_v).fillna(1.0)
        g["fwd_1d"] = g["close"].shift(-1) / g["close"] - 1.0
        g["fwd_3d"] = g["close"].shift(-3) / g["close"] - 1.0
        g["fwd_5d"] = g["close"].shift(-5) / g["close"] - 1.0
        g["fwd_10d"] = g["close"].shift(-10) / g["close"] - 1.0
        parts.append(g)

    full = pd.concat(parts, ignore_index=True).merge(n_ctx, on="timestamp", how="left")
    full["rs20"] = full["ret20"] - full["n_ret20"]
    full["rank_ret1_desc"] = full.groupby("timestamp")["ret1"].rank(ascending=False, method="min")
    full["rank_ret1_asc"] = full.groupby("timestamp")["ret1"].rank(ascending=True, method="min")
    full["rank_rs60_desc"] = full.groupby("timestamp")["ret60"].rank(ascending=False, method="min")
    return full.dropna(subset=["sma200", "n_sma200", "rsi2", "fwd_10d"]).reset_index(drop=True)


def report(sub: pd.DataFrame, mask: pd.Series, ret_col: str, label: str, *, short: bool = False) -> None:
    r = sub.loc[mask, ret_col]
    if short:
        r = -r
    r = r - COST_PCT
    if len(r) == 0:
        print(f"{label:44s} | 0 trades")
        return
    w = r[r > 0]
    l = r[r <= 0]
    pf = float(w.sum()) / max(1e-9, float(abs(l.sum())))
    print(f"{label:44s} | n={len(r):5d} | WR={len(w)/len(r)*100:5.2f}% | PF={pf:5.3f} | Avg={r.mean()*100:+.2f}% | Sum={r.sum()*100:+.1f}%")


def main() -> None:
    df = prepare(DATA_PATH)
    print(f"20Y Dataset ready: {len(df):,} rows ({df['date'].min()} -> {df['date'].max()})")

    for split, sub in [
        ("IS (2006-2019: 14 Yrs)", df[df["year"] <= 2019]),
        ("OOS (2020-2026: 7 Yrs)", df[df["year"] >= 2020]),
        ("FULL 20Y (2006-2026)", df),
    ]:
        print(f"\n=== {split} ===")
        # 1. RS Leader Pullback (Top-10 RS60 Leader + Uptrend + RSI2 < 15) -> 5d / 10d hold
        m_pb = (
            (sub["rank_rs60_desc"] <= 10)
            & (sub["close"] > sub["sma50"])
            & (sub["close"] > sub["sma200"])
            & (sub["n_close"] > sub["n_sma200"])
            & (sub["rsi2"] < 15.0)
        )
        report(sub, m_pb, "fwd_5d", "1a_RS_Leader_RSI2<15_5d")
        report(sub, m_pb, "fwd_10d", "1b_RS_Leader_RSI2<15_10d")

        # 2. Top-5 RS60 Momentum Leaders (Nifty > SMA50) -> 10d hold
        m_mom = (
            (sub["rank_rs60_desc"] <= 5)
            & (sub["close"] > sub["sma20"])
            & (sub["sma20"] > sub["sma50"])
            & (sub["n_close"] > sub["n_sma50"])
        )
        report(sub, m_mom, "fwd_10d", "2_Top5_RS60_Trend_10d")

        # 3. Daily Top-2 Gainer (>+2.5%, RVOL >= 1.5) -> 3d follow-through
        m_gain = (sub["rank_ret1_desc"] <= 2) & (sub["ret1"] >= 2.5) & (sub["rvol"] >= 1.5)
        report(sub, m_gain, "fwd_3d", "3a_Top2_Gainer_>=2.5pct_3d")

        # 4. Daily Top-2 Loser (<-2.5%, RVOL >= 1.5) -> 3d mean-reversion bounce vs continuation
        m_lose = (sub["rank_ret1_asc"] <= 2) & (sub["ret1"] <= -2.5) & (sub["rvol"] >= 1.5)
        report(sub, m_lose, "fwd_3d", "4a_Top2_Loser_Bounce_3d")
        report(sub, m_lose, "fwd_3d", "4b_Top2_Loser_ShortCont_3d", short=True)


if __name__ == "__main__":
    main()
