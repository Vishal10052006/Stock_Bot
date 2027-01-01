#!/usr/bin/env python3
"""Train causal HistGradientBoosting triple-barrier model on 2022-2024, tune on 2025, evaluate strictly OOS on 2026."""

from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

IST = ZoneInfo("Asia/Kolkata")
DATA_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
MODEL_OUT = Path("data/models/phase10_hgb_5y_v1.pkl")
ROUND_TRIP_COST_PCT = 0.0014
TP_PCT = 0.010   # +1.0% target
SL_PCT = 0.005   # -0.5% stop loss (2:1 R:R)


def build_dataset(path: Path) -> pd.DataFrame:
    raw = pd.read_parquet(path)
    raw["timestamp"] = pd.to_datetime(raw["timestamp"], utc=True)
    raw = raw.sort_values(["symbol", "timestamp"]).reset_index(drop=True)
    ts_ist = raw["timestamp"].dt.tz_convert(IST)
    raw["ist_date"] = ts_ist.dt.date
    raw["hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute
    raw["year"] = ts_ist.dt.year

    # NIFTY 50 causal features
    nifty = raw[raw["symbol"] == "NIFTY 50"].copy().sort_values("timestamp").reset_index(drop=True)
    n_day_open = nifty.groupby("ist_date")["open"].transform("first")
    nifty["nifty_ret_1"] = nifty["close"].pct_change(1) * 100.0
    nifty["nifty_ret_6"] = nifty["close"].pct_change(6) * 100.0
    nifty["nifty_ret_12"] = nifty["close"].pct_change(12) * 100.0
    nifty["nifty_day_chg_pct"] = ((nifty["close"] - n_day_open) / n_day_open) * 100.0
    n_ef = nifty["close"].ewm(span=8, adjust=False).mean()
    n_es = nifty["close"].ewm(span=21, adjust=False).mean()
    nifty["nifty_ema_slope"] = ((n_ef - n_es) / n_es) * 100.0
    n_ctx = nifty[["timestamp", "nifty_ret_1", "nifty_ret_6", "nifty_ret_12", "nifty_day_chg_pct", "nifty_ema_slope"]]

    eq = raw[raw["symbol"] != "NIFTY 50"].copy()
    parts: list[pd.DataFrame] = []
    for _sym, g in eq.groupby("symbol", sort=False):
        g = g.copy().reset_index(drop=True)
        prev_c = g["close"].shift(1)
        tr = pd.concat(
            [g["high"] - g["low"], (g["high"] - prev_c).abs(), (g["low"] - prev_c).abs()],
            axis=1,
        ).max(axis=1)
        g["atr_pct"] = (tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean() / g["close"]) * 100.0

        tp = (g["high"] + g["low"] + g["close"]) / 3.0
        vwap = (tp * g["volume"]).groupby(g["ist_date"]).cumsum() / g["volume"].groupby(g["ist_date"]).cumsum().replace(0, np.nan)
        g["vwap_dist_pct"] = ((g["close"] - vwap) / vwap) * 100.0

        avg_v = g["volume"].shift(1).rolling(20, min_periods=5).mean().replace(0, np.nan)
        g["rvol_20"] = (g["volume"] / avg_v).fillna(1.0).clip(0.0, 20.0)

        g["ret_1"] = g["close"].pct_change(1) * 100.0
        g["ret_3"] = g["close"].pct_change(3) * 100.0
        g["ret_6"] = g["close"].pct_change(6) * 100.0
        g["ret_12"] = g["close"].pct_change(12) * 100.0
        g["ret_36"] = g["close"].pct_change(36) * 100.0
        g["ret_75"] = g["close"].pct_change(75) * 100.0

        ef = g["close"].ewm(span=8, adjust=False).mean()
        es = g["close"].ewm(span=21, adjust=False).mean()
        g["ema_slope"] = ((ef - es) / es) * 100.0

        rng = (g["high"] - g["low"]).replace(0, np.nan)
        g["bar_body_pct"] = ((g["close"] - g["open"]) / rng).fillna(0.0)
        g["upper_wick_pct"] = ((g["high"] - np.maximum(g["open"], g["close"])) / rng).fillna(0.0)
        g["lower_wick_pct"] = ((np.minimum(g["open"], g["close"]) - g["low"]) / rng).fillna(0.0)

        day_open = g.groupby("ist_date")["open"].transform("first")
        day_high = g.groupby("ist_date")["high"].cummax()
        day_low = g.groupby("ist_date")["low"].cummin()
        g["day_chg_pct"] = ((g["close"] - day_open) / day_open) * 100.0
        g["pos_in_day_range"] = ((g["close"] - day_low) / (day_high - day_low).replace(0, np.nan)).fillna(0.5)

        # Triple-barrier intraday label (0=NO_EDGE, 1=LONG_WIN, 2=SHORT_WIN)
        n = len(g)
        labels = np.zeros(n, dtype=np.int8)
        dates = g["ist_date"].to_numpy()
        hhmm = g["hhmm"].to_numpy()
        highs = g["high"].to_numpy()
        lows = g["low"].to_numpy()
        closes = g["close"].to_numpy()

        for i in range(n - 1):
            if hhmm[i] < 925 or hhmm[i] > 1415:
                continue
            c0 = closes[i]
            l_tp, l_sl = c0 * (1.0 + TP_PCT), c0 * (1.0 - SL_PCT)
            s_tp, s_sl = c0 * (1.0 - TP_PCT), c0 * (1.0 + SL_PCT)
            l_hit = 0  # 1=win, -1=loss
            s_hit = 0
            cd = dates[i]
            j = i + 1
            while j < n and dates[j] == cd and hhmm[j] <= 1515:
                if l_hit == 0:
                    if lows[j] <= l_sl:
                        l_hit = -1
                    elif highs[j] >= l_tp:
                        l_hit = 1
                if s_hit == 0:
                    if highs[j] >= s_sl:
                        s_hit = -1
                    elif lows[j] <= s_tp:
                        s_hit = 1
                if l_hit != 0 and s_hit != 0:
                    break
                j += 1
            if l_hit == 1 and s_hit != 1:
                labels[i] = 1
            elif s_hit == 1 and l_hit != 1:
                labels[i] = 2
        g["label"] = labels
        parts.append(g)

    full = pd.concat(parts, ignore_index=True).merge(n_ctx, on="timestamp", how="left")
    full["rel_str_12"] = full["ret_12"] - full["nifty_ret_12"]
    full["rel_str_day"] = full["day_chg_pct"] - full["nifty_day_chg_pct"]
    full = full.dropna().reset_index(drop=True)
    return full


def simulate_probs(df: pd.DataFrame, p_long: np.ndarray, p_short: np.ndarray, thresh: float, label: str) -> None:
    hhmm = df["hhmm"].to_numpy()
    syms = df["symbol"].to_numpy()
    dates = df["ist_date"].to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    closes = df["close"].to_numpy()

    l_mask = (p_long >= thresh) & (p_long > p_short) & (hhmm >= 930) & (hhmm <= 1415)
    s_mask = (p_short >= thresh) & (p_short > p_long) & (hhmm >= 930) & (hhmm <= 1415)
    sig = np.where(l_mask, 1, np.where(s_mask, -1, 0))

    rets = []
    i, n = 0, len(df)
    while i < n - 1:
        d = sig[i]
        if d == 0:
            i += 1
            continue
        cs, cd, entry = syms[i], dates[i], closes[i]
        sl = entry * (1.0 - SL_PCT) if d == 1 else entry * (1.0 + SL_PCT)
        tgt = entry * (1.0 + TP_PCT) if d == 1 else entry * (1.0 - TP_PCT)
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
            else:
                if highs[j] >= sl:
                    ep = sl
                    break
                if lows[j] <= tgt:
                    ep = tgt
                    break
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
        print(f"{label:38s} | 0 trades")
        return
    a = np.array(rets)
    w, l = a[a > 0], a[a <= 0]
    pf = float(w.sum()) / max(1e-9, float(abs(l.sum())))
    print(f"{label:38s} | trades={len(a):5d} | WR={len(w)/len(a)*100:5.2f}% | PF={pf:5.3f} | Net={a.sum()*100:7.2f}% | Avg={a.mean()*10000:6.2f} bps")


def main() -> None:
    print("Building 5-year causal features & triple-barrier labels...")
    df = build_dataset(DATA_PATH)
    feature_cols = [
        "hhmm", "atr_pct", "vwap_dist_pct", "rvol_20",
        "ret_1", "ret_3", "ret_6", "ret_12", "ret_36", "ret_75",
        "ema_slope", "bar_body_pct", "upper_wick_pct", "lower_wick_pct",
        "day_chg_pct", "pos_in_day_range",
        "nifty_ret_1", "nifty_ret_6", "nifty_ret_12", "nifty_day_chg_pct", "nifty_ema_slope",
        "rel_str_12", "rel_str_day",
    ]
    train_df = df[(df["year"] <= 2024) & (df["hhmm"] >= 925) & (df["hhmm"] <= 1415)].reset_index(drop=True)
    val_df = df[df["year"] == 2025].reset_index(drop=True)
    oos_df = df[df["year"] == 2026].reset_index(drop=True)

    print(f"Train (2022-2024): {len(train_df):,} | Val (2025): {len(val_df):,} | OOS (2026): {len(oos_df):,}")
    print("Label distribution in Train:", pd.Series(train_df["label"]).value_counts(normalize=True).round(3).to_dict())

    clf = HistGradientBoostingClassifier(
        max_iter=250,
        learning_rate=0.05,
        max_depth=5,
        min_samples_leaf=200,
        l2_regularization=2.0,
        random_state=42,
    )
    clf.fit(train_df[feature_cols], train_df["label"])

    for split_name, sub in [("VAL (2025)", val_df), ("STRICT OOS (2026)", oos_df)]:
        probs = clf.predict_proba(sub[feature_cols])
        p_long, p_short = probs[:, 1], probs[:, 2]
        print(f"\n=== {split_name} (max p_long={p_long.max():.3f}, p_short={p_short.max():.3f}) ===")
        for th in (0.35, 0.40, 0.45, 0.50, 0.55):
            simulate_probs(sub, p_long, p_short, th, f"HGB p>={th:.2f} (1.0% TP / 0.5% SL)")


if __name__ == "__main__":
    main()
