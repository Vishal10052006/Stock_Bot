#!/usr/bin/env python3
"""Causal 5-year intraday backtester & walk-forward optimizer using VWAP-pullback + NIFTY 50 alignment + chop filters."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

IST = ZoneInfo("Asia/Kolkata")
DATA_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
ROUND_TRIP_COST_PCT = 0.0014  # 14 bps NSE intraday round-trip cost


@dataclass(frozen=True)
class StratConfig:
    name: str
    direction_mode: str  # "BOTH", "LONG_ONLY"
    max_vwap_dist_pct: float  # max distance from intraday VWAP at entry (%)
    min_vwap_dist_pct: float  # min distance from VWAP (%)
    min_rvol: float
    require_nifty_align: bool
    nifty_max_stretch_pct: float
    start_hhmm: int  # e.g. 945 for 09:45 IST
    end_hhmm: int    # e.g. 1415 for 14:15 IST
    sl_atr_mult: float
    rr_ratio: float
    pullback_lookback: int  # bars for prior swing high/low breakout + pullback


def prepare_data(path: Path) -> pd.DataFrame:
    df = pd.read_parquet(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    ts_ist = df["timestamp"].dt.tz_convert(IST)
    df["ist_date"] = ts_ist.dt.date
    df["hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute
    df["year"] = ts_ist.dt.year

    # Build NIFTY 50 benchmark causal context
    nifty = df[df["symbol"] == "NIFTY 50"].copy().sort_values("timestamp")
    n_tp = (nifty["high"] + nifty["low"] + nifty["close"]) / 3.0
    n_ema_f = nifty["close"].ewm(span=8, adjust=False).mean()
    n_ema_s = nifty["close"].ewm(span=21, adjust=False).mean()
    nifty["nifty_slope_pct"] = ((n_ema_f - n_ema_s) / n_ema_s) * 100.0
    # Day open reference for NIFTY intraday stretch
    n_day_open = nifty.groupby("ist_date")["open"].transform("first")
    nifty["nifty_day_chg_pct"] = ((nifty["close"] - n_day_open) / n_day_open) * 100.0
    nifty["nifty_red_2"] = (nifty["close"] < nifty["open"]) & (nifty["close"].shift(1) < nifty["open"].shift(1))
    nifty["nifty_green_2"] = (nifty["close"] > nifty["open"]) & (nifty["close"].shift(1) > nifty["open"].shift(1))

    n_ctx = nifty[["timestamp", "nifty_slope_pct", "nifty_day_chg_pct", "nifty_red_2", "nifty_green_2"]]

    eq = df[df["symbol"] != "NIFTY 50"].copy()
    parts: list[pd.DataFrame] = []
    for _sym, g in eq.groupby("symbol", sort=False):
        g = g.copy()
        prev_c = g["close"].shift(1)
        tr = pd.concat(
            [g["high"] - g["low"], (g["high"] - prev_c).abs(), (g["low"] - prev_c).abs()],
            axis=1,
        ).max(axis=1)
        g["atr_14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()

        tp = (g["high"] + g["low"] + g["close"]) / 3.0
        pv = tp * g["volume"]
        cum_pv = pv.groupby(g["ist_date"]).cumsum()
        cum_vol = g["volume"].groupby(g["ist_date"]).cumsum().replace(0, np.nan)
        g["vwap"] = cum_pv / cum_vol
        g["vwap_dist_pct"] = ((g["close"] - g["vwap"]) / g["vwap"]) * 100.0

        avg_v = g["volume"].shift(1).rolling(20, min_periods=5).mean().replace(0, np.nan)
        g["rvol"] = (g["volume"] / avg_v).fillna(1.0)

        g["ema_8"] = g["close"].ewm(span=8, adjust=False).mean()
        g["ema_21"] = g["close"].ewm(span=21, adjust=False).mean()
        g["prev_high_12"] = g["high"].shift(1).rolling(12, min_periods=6).max()
        g["prev_low_12"] = g["low"].shift(1).rolling(12, min_periods=6).min()
        g["prev_close"] = prev_c
        g["prev_open"] = g["open"].shift(1)
        parts.append(g)

    eq = pd.concat(parts, ignore_index=True)
    eq = eq.merge(n_ctx, on="timestamp", how="left")
    eq = eq.dropna(subset=["atr_14", "vwap_dist_pct", "prev_high_12", "nifty_slope_pct"]).reset_index(drop=True)
    return eq


def simulate(df: pd.DataFrame, cfg: StratConfig) -> dict:
    """Causal bar-by-bar simulation per symbol with conservative intrabar SL-first tie-breaking."""
    # Precompute entry signal mask vectorially
    long_pullback = (
        (df["close"] > df["open"])  # bullish confirmation candle
        & (df["close"] > df["vwap"])
        & (df["ema_8"] > df["ema_21"])
        & (df["low"] <= df["vwap"] + 0.5 * df["atr_14"])  # pulled back near VWAP/EMA support
        & (df["vwap_dist_pct"] >= cfg.min_vwap_dist_pct)
        & (df["vwap_dist_pct"] <= cfg.max_vwap_dist_pct)
        & (df["rvol"] >= cfg.min_rvol)
        & (df["hhmm"] >= cfg.start_hhmm)
        & (df["hhmm"] <= cfg.end_hhmm)
    )
    if cfg.require_nifty_align:
        long_pullback &= (
            (df["nifty_slope_pct"] > 0.03)
            & (~df["nifty_red_2"].fillna(False))
            & (df["nifty_day_chg_pct"] <= cfg.nifty_max_stretch_pct)
        )

    short_pullback = pd.Series(False, index=df.index)
    if cfg.direction_mode == "BOTH":
        short_pullback = (
            (df["close"] < df["open"])
            & (df["close"] < df["vwap"])
            & (df["ema_8"] < df["ema_21"])
            & (df["high"] >= df["vwap"] - 0.5 * df["atr_14"])
            & (df["vwap_dist_pct"] <= -cfg.min_vwap_dist_pct)
            & (df["vwap_dist_pct"] >= -cfg.max_vwap_dist_pct)
            & (df["rvol"] >= cfg.min_rvol)
            & (df["hhmm"] >= cfg.start_hhmm)
            & (df["hhmm"] <= cfg.end_hhmm)
        )
        if cfg.require_nifty_align:
            short_pullback &= (
                (df["nifty_slope_pct"] < -0.03)
                & (~df["nifty_green_2"].fillna(False))
                & (df["nifty_day_chg_pct"] >= -cfg.nifty_max_stretch_pct)
            )

    sig_arr = np.where(long_pullback.to_numpy(), 1, np.where(short_pullback.to_numpy(), -1, 0))
    syms = df["symbol"].to_numpy()
    dates = df["ist_date"].to_numpy()
    hhmm = df["hhmm"].to_numpy()
    years = df["year"].to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    closes = df["close"].to_numpy()
    atrs = df["atr_14"].to_numpy()

    trades_ret: list[float] = []
    trades_yr: list[int] = []

    n = len(df)
    i = 0
    while i < n - 1:
        s_dir = sig_arr[i]
        if s_dir == 0:
            i += 1
            continue
        cur_sym = syms[i]
        cur_date = dates[i]
        entry = closes[i]
        risk = max(cfg.sl_atr_mult * atrs[i], entry * 0.0025)
        if s_dir == 1:
            sl = entry - risk
            tgt = entry + cfg.rr_ratio * risk
        else:
            sl = entry + risk
            tgt = entry - cfg.rr_ratio * risk

        j = i + 1
        exit_px = entry
        while j < n and syms[j] == cur_sym and dates[j] == cur_date:
            if s_dir == 1:
                if lows[j] <= sl:
                    exit_px = sl
                    break
                if highs[j] >= tgt:
                    exit_px = tgt
                    break
            else:
                if highs[j] >= sl:
                    exit_px = sl
                    break
                if lows[j] <= tgt:
                    exit_px = tgt
                    break
            if hhmm[j] >= 1515:
                exit_px = closes[j]
                break
            j += 1
        else:
            exit_px = closes[j - 1]

        gross = ((exit_px - entry) / entry) if s_dir == 1 else ((entry - exit_px) / entry)
        net = gross - ROUND_TRIP_COST_PCT
        trades_ret.append(net)
        trades_yr.append(int(years[i]))
        # Jump past exit bar (no overlapping position in same symbol)
        i = j + 1

    if not trades_ret:
        return {"trades": 0, "wr": 0.0, "pf": 0.0, "net_pct": 0.0, "avg_bps": 0.0}

    arr = np.array(trades_ret)
    wins = arr[arr > 0]
    losses = arr[arr <= 0]
    gross_win = float(wins.sum()) if len(wins) else 0.0
    gross_loss = float(abs(losses.sum())) if len(losses) else 1e-9
    pf = gross_win / gross_loss if gross_loss > 0 else 99.0
    wr = (len(wins) / len(arr)) * 100.0
    net_pct = float(arr.sum()) * 100.0
    avg_bps = float(arr.mean()) * 10000.0
    return {
        "trades": len(arr),
        "wr": round(wr, 2),
        "pf": round(pf, 3),
        "net_pct": round(net_pct, 2),
        "avg_bps": round(avg_bps, 2),
        "by_year": {
            y: {
                "trades": int((np.array(trades_yr) == y).sum()),
                "net_pct": round(float(arr[np.array(trades_yr) == y].sum()) * 100.0, 2),
                "pf": round(
                    float(arr[(np.array(trades_yr) == y) & (arr > 0)].sum())
                    / max(1e-9, float(abs(arr[(np.array(trades_yr) == y) & (arr <= 0)].sum()))),
                    3,
                ),
            }
            for y in sorted(set(trades_yr))
        },
    }


def main() -> None:
    print("Loading 5-year OHLCV dataset...")
    df = prepare_data(DATA_PATH)
    print(f"Prepared {len(df):,} equity bars ({df['ist_date'].min()} -> {df['ist_date'].max()})")

    is_df = df[df["year"] <= 2024].reset_index(drop=True)
    oos_df = df[df["year"] >= 2025].reset_index(drop=True)

    configs = [
        StratConfig("Baseline_NoFilter", "BOTH", 2.0, 0.0, 0.45, False, 5.0, 920, 1445, 1.5, 2.0, 12),
        StratConfig("VWAP_Pullback_RR2_Nifty", "BOTH", 0.55, 0.05, 0.55, True, 0.90, 945, 1415, 1.5, 2.0, 12),
        StratConfig("VWAP_Pullback_RR2.5_Nifty", "BOTH", 0.50, 0.05, 0.65, True, 0.85, 945, 1400, 1.5, 2.5, 12),
        StratConfig("LongOnly_VWAP_Pullback_RR2.5", "LONG_ONLY", 0.50, 0.05, 0.65, True, 0.85, 945, 1400, 1.5, 2.5, 12),
        StratConfig("Tight_VWAP_Pullback_RR3_Nifty", "BOTH", 0.40, 0.02, 0.70, True, 0.80, 945, 1345, 1.8, 3.0, 12),
        StratConfig("WideSL_VWAP_Pullback_RR2_Nifty", "BOTH", 0.45, 0.02, 0.60, True, 0.80, 945, 1400, 2.2, 2.0, 12),
    ]

    print("\n=== IN-SAMPLE (2022-2024) ===")
    for cfg in configs:
        r = simulate(is_df, cfg)
        print(f"{cfg.name:32s} | trades={r['trades']:5d} | WR={r['wr']:5.2f}% | PF={r['pf']:5.3f} | Net={r['net_pct']:7.2f}% | Avg={r['avg_bps']:6.2f} bps")

    print("\n=== OUT-OF-SAMPLE (2025-2026) ===")
    for cfg in configs:
        r = simulate(oos_df, cfg)
        print(f"{cfg.name:32s} | trades={r['trades']:5d} | WR={r['wr']:5.2f}% | PF={r['pf']:5.3f} | Net={r['net_pct']:7.2f}% | Avg={r['avg_bps']:6.2f} bps")

    print("\n=== FULL 5-YEAR BREAKDOWN (Best Configs) ===")
    for cfg in configs[1:]:
        r = simulate(df, cfg)
        print(f"\n{cfg.name}: trades={r['trades']}, WR={r['wr']}%, PF={r['pf']}, Net={r['net_pct']}%, Avg={r['avg_bps']} bps")
        for yr, ys in r.get("by_year", {}).items():
            print(f"  {yr}: trades={ys['trades']:4d} | PF={ys['pf']:5.3f} | Net={ys['net_pct']:7.2f}%")


if __name__ == "__main__":
    main()
