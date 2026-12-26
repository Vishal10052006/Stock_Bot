#!/usr/bin/env python3
"""Backtest phase9_logistic_v1.pkl across 5 years (2022-2026) of 5m NSE data."""

from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from market.features.builder import build_features
from market.indicators.engine import IndicatorEngine
from ml.prediction.artifacts import load_phase9_logistic_bundle

IST = ZoneInfo("Asia/Kolkata")
DATA_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
MODEL_PATH = Path("data/models/phase9/phase9_logistic_v1.pkl")
ROUND_TRIP_COST_PCT = 0.0014


def eval_ml(df: pd.DataFrame, prob_thresh: float, *, vwap_max: float | None, rr_ratio: float, sl_mult: float, label: str) -> None:
    p_l = df["p_long"].to_numpy()
    p_s = df["p_short"].to_numpy()
    vdist = df["vwap_dist_pct"].to_numpy()
    hhmm = df["hhmm"].to_numpy()
    syms = df["symbol"].to_numpy()
    dates = df["ist_date"].to_numpy()
    years = df["year"].to_numpy()
    highs = df["high"].to_numpy()
    lows = df["low"].to_numpy()
    closes = df["close"].to_numpy()
    atrs = df["atr_14"].to_numpy()
    nslope = df["nifty_slope_pct"].to_numpy()

    l_mask = (p_l >= prob_thresh) & (p_l > p_s) & (hhmm >= 930) & (hhmm <= 1430)
    s_mask = (p_s >= prob_thresh) & (p_s > p_l) & (hhmm >= 930) & (hhmm <= 1430)
    if vwap_max is not None:
        l_mask &= (vdist >= 0.0) & (vdist <= vwap_max) & (nslope > 0.0)
        s_mask &= (vdist <= 0.0) & (vdist >= -vwap_max) & (nslope < 0.0)

    sig = np.where(l_mask, 1, np.where(s_mask, -1, 0))
    rets, yr_list = [], []
    i, n = 0, len(df)
    while i < n - 1:
        d = sig[i]
        if d == 0:
            i += 1
            continue
        cs, cd, entry = syms[i], dates[i], closes[i]
        risk = max(sl_mult * atrs[i], entry * 0.003)
        sl = entry - risk if d == 1 else entry + risk
        tgt = entry + rr_ratio * risk if d == 1 else entry - rr_ratio * risk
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
        yr_list.append(int(years[i]))
        i = j + 1

    if not rets:
        print(f"{label:42s} | 0 trades")
        return
    a = np.array(rets)
    w, l = a[a > 0], a[a <= 0]
    pf = float(w.sum()) / max(1e-9, float(abs(l.sum())))
    print(f"{label:42s} | trades={len(a):5d} | WR={len(w)/len(a)*100:5.2f}% | PF={pf:5.3f} | Net={a.sum()*100:7.2f}% | Avg={a.mean()*10000:6.2f} bps")


def main() -> None:
    model, preprocessor, calibrator, manifest = load_phase9_logistic_bundle(MODEL_PATH)
    print(f"Loaded {manifest.model_version} (calibrator={manifest.provenance.calibration_version})")

    raw = pd.read_parquet(DATA_PATH)
    raw["timestamp"] = pd.to_datetime(raw["timestamp"], utc=True)
    raw = raw.sort_values(["symbol", "timestamp"]).reset_index(drop=True)

    nifty = raw[raw["symbol"] == "NIFTY 50"].copy().sort_values("timestamp").reset_index(drop=True)
    ret = nifty["close"].pct_change()
    nifty["return_1"] = ret
    nifty["return_3"] = nifty["close"].pct_change(3)
    nifty["return_12"] = nifty["close"].pct_change(12)
    nifty["volatility_20"] = ret.rolling(20).std().fillna(0.0)
    n_ef = nifty["close"].ewm(span=8, adjust=False).mean()
    n_es = nifty["close"].ewm(span=21, adjust=False).mean()
    nifty["nifty_slope_pct"] = ((n_ef - n_es) / n_es) * 100.0
    n_slope_map = nifty[["timestamp", "nifty_slope_pct"]]

    ind_engine = IndicatorEngine()
    nifty_ctx = nifty[["timestamp", "open", "high", "low", "close", "volume", "return_1", "return_3", "return_12", "volatility_20"]]

    eq = raw[raw["symbol"] != "NIFTY 50"].copy()
    scored_parts: list[pd.DataFrame] = []
    for sym, g in eq.groupby("symbol", sort=False):
        g = g.sort_values("timestamp").reset_index(drop=True)
        g_in = g[["timestamp", "open", "high", "low", "close", "volume"]].copy()
        g_in["symbol"] = sym
        indicators = ind_engine.calculate(g_in)
        features = build_features(indicators, market_context=nifty_ctx)
        X_proc = preprocessor.transform(features.drop(columns=["timestamp", "symbol"], errors="ignore"))
        raw_probs = model.predict_proba(X_proc)
        probs = calibrator.transform(raw_probs) if calibrator is not None else raw_probs

        aligned = g.copy().reset_index(drop=True)
        aligned["p_long"] = probs["LONG_SUCCESS"].to_numpy() if hasattr(probs, "columns") else probs[:, 0]
        aligned["p_short"] = probs["SHORT_SUCCESS"].to_numpy() if hasattr(probs, "columns") else probs[:, 1]
        aligned["p_no_edge"] = probs["NO_EDGE"].to_numpy() if hasattr(probs, "columns") else probs[:, 2]

        ts_ist = aligned["timestamp"].dt.tz_convert(IST)
        aligned["ist_date"] = ts_ist.dt.date
        aligned["hhmm"] = ts_ist.dt.hour * 100 + ts_ist.dt.minute
        aligned["year"] = ts_ist.dt.year

        prev_c = aligned["close"].shift(1)
        tr = pd.concat(
            [aligned["high"] - aligned["low"], (aligned["high"] - prev_c).abs(), (aligned["low"] - prev_c).abs()],
            axis=1,
        ).max(axis=1)
        aligned["atr_14"] = tr.ewm(alpha=1.0 / 14.0, min_periods=14, adjust=False).mean()
        tp = (aligned["high"] + aligned["low"] + aligned["close"]) / 3.0
        pv = tp * aligned["volume"]
        vwap = pv.groupby(aligned["ist_date"]).cumsum() / aligned["volume"].groupby(aligned["ist_date"]).cumsum().replace(0, np.nan)
        aligned["vwap_dist_pct"] = ((aligned["close"] - vwap) / vwap) * 100.0
        scored_parts.append(aligned)
        print(f"Scored {sym}: {len(aligned):,} bars | p_long max={aligned['p_long'].max():.3f}, p_short max={aligned['p_short'].max():.3f}")

    full = pd.concat(scored_parts, ignore_index=True).merge(n_slope_map, on="timestamp", how="left")
    full = full.dropna(subset=["atr_14", "vwap_dist_pct", "nifty_slope_pct"]).reset_index(drop=True)

    for split_name, sub in [("2022-2024 (IS)", full[full["year"] <= 2024]), ("2025-2026 (OOS)", full[full["year"] >= 2025]), ("FULL 5Y (2022-2026)", full)]:
        print(f"\n=== {split_name} ===")
        for thresh in (0.45, 0.55, 0.65, 0.72):
            eval_ml(sub, thresh, vwap_max=None, rr_ratio=2.0, sl_mult=1.5, label=f"Phase9_Raw p>={thresh:.2f} RR2.0")
            eval_ml(sub, thresh, vwap_max=0.75, rr_ratio=2.0, sl_mult=1.5, label=f"Phase9+VWAP<=0.75+Nifty p>={thresh:.2f}")


if __name__ == "__main__":
    main()
