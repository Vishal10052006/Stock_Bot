"""Triple-Barrier Labeling and Purged Walk-Forward Cross-Validation (Zero Leakage)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterator

import numpy as np
import pandas as pd

from prediction_engine.config import ScalpingConfig


@dataclass(frozen=True, slots=True)
class TripleBarrierResult:
    """Labeled dataset output from Triple-Barrier simulation."""

    labels: np.ndarray          # 1 = BUY, -1 = SHORT, 0 = NO_TRADE
    exit_ts_ms: np.ndarray      # Timestamp when barrier was touched (for purging)
    net_ret_buy: np.ndarray     # Net return if BUY taken
    net_ret_short: np.ndarray   # Net return if SHORT taken
    buy_win: np.ndarray         # 1 if BUY hit target before SL & net > 0
    short_win: np.ndarray       # 1 if SHORT hit target before SL & net > 0


def compute_triple_barrier_labels(
    df: pd.DataFrame,
    config: ScalpingConfig | None = None,
) -> TripleBarrierResult:
    """Apply Triple-Barrier Labeling on chronological tick/bar DataFrame.

    Barriers:
      - Upper = +auto_target_pct (0.45%) or 1.5 * ATR
      - Lower = -hard_sl_pct (0.30%) or 1.0 * ATR
      - Vertical = time_stop_seconds (15 minutes = 900,000 ms)
    """
    cfg = config or ScalpingConfig()
    n = len(df)
    ts = df["timestamp_ms"].to_numpy(dtype=np.int64)
    ltp = df["ltp"].to_numpy(dtype=np.float64)
    atr_arr = df["atr_pct"].to_numpy(dtype=np.float64) if "atr_pct" in df.columns else np.zeros(n)

    labels = np.zeros(n, dtype=np.int32)
    exit_ts = ts.copy()
    net_ret_buy = np.zeros(n, dtype=np.float64)
    net_ret_short = np.zeros(n, dtype=np.float64)
    buy_win = np.zeros(n, dtype=np.int32)
    short_win = np.zeros(n, dtype=np.int32)

    cost = cfg.total_roundtrip_cost_pct
    horizon_ms = int(cfg.time_stop_seconds) * 1000

    for i in range(n):
        p0 = ltp[i]
        if p0 <= 0 or not np.isfinite(p0):
            continue

        if cfg.use_atr_barriers and atr_arr[i] > 0:
            tp_pct = max(cfg.auto_target_pct * 0.5, cfg.atr_target_mult * atr_arr[i])
            sl_pct = max(cfg.hard_sl_pct * 0.5, cfg.atr_sl_mult * atr_arr[i])
        else:
            tp_pct = cfg.auto_target_pct
            sl_pct = cfg.hard_sl_pct

        t_limit = ts[i] + horizon_ms

        # Simulate LONG (BUY) and SHORT independently so both directions are evaluated cleanly
        b_ret = 0.0
        b_exit_t = ts[i]
        b_hit = 0
        for j in range(i + 1, n):
            if ts[j] > t_limit:
                b_ret = (ltp[j - 1] - p0) / p0
                b_exit_t = ts[j - 1]
                break
            ret = (ltp[j] - p0) / p0
            if ret >= tp_pct:
                b_ret = tp_pct
                b_exit_t = ts[j]
                b_hit = 1
                break
            if ret <= -sl_pct:
                b_ret = -sl_pct
                b_exit_t = ts[j]
                b_hit = -1
                break
        else:
            if n - 1 > i:
                b_ret = (ltp[-1] - p0) / p0
                b_exit_t = ts[-1]

        s_ret = 0.0
        s_exit_t = ts[i]
        s_hit = 0
        for j in range(i + 1, n):
            if ts[j] > t_limit:
                s_ret = (p0 - ltp[j - 1]) / p0
                s_exit_t = ts[j - 1]
                break
            ret = (p0 - ltp[j]) / p0
            if ret >= tp_pct:
                s_ret = tp_pct
                s_exit_t = ts[j]
                s_hit = 1
                break
            if ret <= -sl_pct:
                s_ret = -sl_pct
                s_exit_t = ts[j]
                s_hit = -1
                break
        else:
            if n - 1 > i:
                s_ret = (p0 - ltp[-1]) / p0
                s_exit_t = ts[-1]

        n_b = b_ret - cost
        n_s = s_ret - cost
        net_ret_buy[i] = n_b
        net_ret_short[i] = n_s

        if b_hit == 1 and n_b > 0:
            buy_win[i] = 1
        if s_hit == 1 and n_s > 0:
            short_win[i] = 1

        if b_hit == 1 and s_hit != 1:
            labels[i] = 1
            exit_ts[i] = b_exit_t
        elif s_hit == 1 and b_hit != 1:
            labels[i] = -1
            exit_ts[i] = s_exit_t
        else:
            labels[i] = 0
            exit_ts[i] = max(b_exit_t, s_exit_t)

    return TripleBarrierResult(
        labels=labels,
        exit_ts_ms=exit_ts,
        net_ret_buy=net_ret_buy,
        net_ret_short=net_ret_short,
        buy_win=buy_win,
        short_win=short_win,
    )


class PurgedWalkForwardCV:
    """Chronological Walk-Forward CV with label-span purging and time-based embargo gap."""

    def __init__(
        self,
        n_splits: int = 4,
        embargo_bars: int = 15,
        min_train_size: int = 100,
        bar_interval_ms: int = 300_000,
    ) -> None:
        self.n_splits = max(2, int(n_splits))
        self.embargo_bars = max(0, int(embargo_bars))
        self.min_train_size = max(20, int(min_train_size))
        self.bar_interval_ms = max(1, int(bar_interval_ms))

    def split(
        self,
        timestamp_ms: np.ndarray,
        exit_ts_ms: np.ndarray,
    ) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        n = len(timestamp_ms)
        if n < self.min_train_size + self.n_splits:
            return
        fold_size = max(10, (n - self.min_train_size) // self.n_splits)
        unique_ts = np.unique(timestamp_ms)
        if len(unique_ts) >= 2:
            diffs = np.diff(unique_ts)
            pos_diffs = diffs[diffs > 0]
            inferred_ms = int(np.median(pos_diffs)) if len(pos_diffs) > 0 else self.bar_interval_ms
        else:
            inferred_ms = self.bar_interval_ms
        embargo_ms = self.embargo_bars * max(1, min(self.bar_interval_ms, inferred_ms))

        for fold in range(self.n_splits):
            test_start = self.min_train_size + fold * fold_size
            test_end = min(n, test_start + fold_size) if fold < self.n_splits - 1 else n
            if test_start >= n or test_end <= test_start:
                continue

            test_start_ts = int(timestamp_ms[test_start])
            embargo_cutoff_ts = test_start_ts - embargo_ms
            train_candidates = np.arange(0, test_start, dtype=np.int64)
            # Time-based embargo + purge any training sample whose label span overlaps test window
            purged_mask = (
                (timestamp_ms[train_candidates] < embargo_cutoff_ts)
                & (exit_ts_ms[train_candidates] < test_start_ts)
            )
            train_idx = train_candidates[purged_mask]
            test_idx = np.arange(test_start, test_end, dtype=np.int64)

            if len(train_idx) >= 20 and len(test_idx) >= 5:
                yield train_idx, test_idx
