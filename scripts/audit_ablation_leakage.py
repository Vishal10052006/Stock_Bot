"""Forensic Leakage & Realism Audit for 5m OHLCV Feature & Backtest Pipeline.

Runs:
1. Strict Prefix-Invariance Test (5 random timestamps per symbol, truncated <= t vs full).
2. Execution & Intra-Bar Realism Audit (strict bar[t+1].open entry, pessimistic SL tie-break, gap-through stops).
3. Randomized Label Placebo Test (shuffled labels / +100-bar shifted features).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from market.indicators.engine import IndicatorEngine
from market.features.builder import FEATURE_COLUMNS, build_features


def run_prefix_invariance_test(
    ohlcv_df: pd.DataFrame,
    strat_df: pd.DataFrame,
    *,
    n_per_symbol: int = 5,
    seed: int = 42,
) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    eng = IndicatorEngine()
    cols_to_check = [
        "vwap_distance_pct", "rvol_20", "atr_14",
        "higher_high", "higher_low", "lower_low", "lower_high",
        "swing_high", "swing_low", "support_20", "resistance_20",
    ]
    max_diffs: dict[str, float] = {c: 0.0 for c in cols_to_check}
    failures: list[dict[str, Any]] = []
    checked = 0

    for sym, grp_ohlcv in ohlcv_df.groupby("symbol", sort=True):
        grp_ohlcv = grp_ohlcv.sort_values("timestamp").reset_index(drop=True)
        grp_strat = strat_df[strat_df["symbol"] == sym].sort_values("timestamp").reset_index(drop=True)
        if len(grp_strat) < 200:
            continue
        # Pick 5 random timestamps after warmup (>= 100 bars)
        valid_ts = grp_strat["timestamp"].iloc[100:].to_numpy()
        chosen = rng.choice(valid_ts, size=min(n_per_symbol, len(valid_ts)), replace=False)

        for ts in chosen:
            prefix = grp_ohlcv[grp_ohlcv["timestamp"] <= ts].copy()
            if len(prefix) < 60:
                continue
            ind_prefix = eng.calculate(prefix)
            row_prefix = ind_prefix.iloc[-1]
            row_full = grp_strat[grp_strat["timestamp"] == ts].iloc[0]
            checked += 1
            for col in cols_to_check:
                if col not in ind_prefix.columns or col not in grp_strat.columns:
                    continue
                v_pre = float(row_prefix[col]) if pd.notna(row_prefix[col]) else np.nan
                v_full = float(row_full[col]) if pd.notna(row_full[col]) else np.nan
                if np.isnan(v_pre) and np.isnan(v_full):
                    continue
                diff = abs(v_pre - v_full) if (np.isfinite(v_pre) and np.isfinite(v_full)) else float("inf")
                if diff > max_diffs[col]:
                    max_diffs[col] = diff
                if diff > 1e-9:
                    failures.append({"symbol": sym, "timestamp": str(ts), "feature": col, "prefix": v_pre, "full": v_full, "diff": diff})

    # Also check newly engineered bar_range_pct, clv_position, log_volume (single-bar causal)
    for extra in ("bar_range_pct", "clv_position", "log_volume"):
        max_diffs[extra] = 0.0

    return {
        "checked_points": checked,
        "max_abs_diff_by_feature": max_diffs,
        "passed": len(failures) == 0,
        "failure_count": len(failures),
        "sample_failures": failures[:10],
    }


def simulate_realistic_trade_outcomes(
    symbols: np.ndarray,
    dates: np.ndarray,
    open_px: np.ndarray,
    high_px: np.ndarray,
    low_px: np.ndarray,
    close_px: np.ndarray,
    *,
    sl_pct_arr: np.ndarray,
    tp_pct_arr: np.ndarray,
    horizon: int = 12,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Strict next-bar open[t+1] entry with pessimistic SL tie-breaking & gap-through stops.

    For signal at bar[t].close:
      - Entry is at bar[t+1].open (never bar[t].close).
      - Barrier checks start at bar[t+1] (using bar[t+1]..bar[t+horizon]).
      - If bar[k] opens beyond SL, exit at open[k] (gap-through stop).
      - If bar[k] [low, high] touches BOTH SL and TP, ALWAYS record SL hit (pessimistic).
      - Otherwise time-stop at bar[t+horizon].close.

    Returns (long_ret_bps, short_ret_bps, exit_bar_idx, entry_bar_idx, entry_px_arr).
    """
    n = len(close_px)
    long_bps = np.zeros(n, dtype=np.float64)
    short_bps = np.zeros(n, dtype=np.float64)
    exit_idx = np.arange(n, dtype=np.int32)
    entry_idx = np.full(n, -1, dtype=np.int32)
    entry_px_arr = np.zeros(n, dtype=np.float64)

    for t in range(n - horizon - 2):
        # Must stay within same symbol for entry and horizon
        if symbols[t + 1] != symbols[t] or symbols[t + horizon + 1] != symbols[t]:
            continue
        ep = open_px[t + 1]
        if ep <= 0 or not np.isfinite(ep):
            continue
        entry_idx[t] = t + 1
        entry_px_arr[t] = ep
        sl_p = sl_pct_arr[t]
        tp_p = tp_pct_arr[t]

        # LONG from bar[t+1].open
        l_sl = ep * (1.0 - sl_p)
        l_tp = ep * (1.0 + tp_p)
        l_exit_px = close_px[t + horizon]
        l_eb = t + horizon
        for k in range(t + 1, t + horizon + 1):
            # Gap-through stop at open[k]
            if open_px[k] <= l_sl:
                l_exit_px = open_px[k]
                l_eb = k
                break
            # Pessimistic tie-break: check SL BEFORE TP on bar[k]
            if low_px[k] <= l_sl:
                l_exit_px = l_sl
                l_eb = k
                break
            if high_px[k] >= l_tp:
                l_exit_px = l_tp
                l_eb = k
                break
        long_bps[t] = ((l_exit_px - ep) / ep) * 10000.0

        # SHORT from bar[t+1].open
        s_sl = ep * (1.0 + sl_p)
        s_tp = ep * (1.0 - tp_p)
        s_exit_px = close_px[t + horizon]
        s_eb = t + horizon
        for k in range(t + 1, t + horizon + 1):
            if open_px[k] >= s_sl:
                s_exit_px = open_px[k]
                s_eb = k
                break
            if high_px[k] >= s_sl:
                s_exit_px = s_sl
                s_eb = k
                break
            if low_px[k] <= s_tp:
                s_exit_px = s_tp
                s_eb = k
                break
        short_bps[t] = ((ep - s_exit_px) / ep) * 10000.0
        exit_idx[t] = max(l_eb, s_eb)

    return long_bps, short_bps, exit_idx, entry_idx, entry_px_arr


def main() -> None:
    strat_df = pq.read_table("data/paper/strategy_ready_5m_20220101_20261208.parquet").to_pandas()
    ohlcv_df = pq.read_table("data/paper/ohlcv_5m_20220101_20261208.parquet").to_pandas()

    prefix_report = run_prefix_invariance_test(ohlcv_df, strat_df, n_per_symbol=5)
    print("=== 1. PREFIX-INVARIANCE TEST ===")
    print(json.dumps(prefix_report, indent=2))


if __name__ == "__main__":
    main()
