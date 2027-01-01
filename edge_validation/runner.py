"""Continuous validation runner for frozen strategy/policy versions."""

from __future__ import annotations

from datetime import datetime, timezone
from dataclasses import replace as dc_replace
import gc
import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import uuid4

import numpy as np
import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import (
    BacktestConfig,
    FillTimingMode,
    HistoricalBacktestEngine,
)
from backtesting.fills import FillConfig, FillModel
from backtesting.walk_forward import generate_windows
from core.fills import IntrabarOrder
from research.hypothesis.models import StrategyHypothesis
from research.hypothesis.store import HypothesisStore
from validation.suite import (
    TRIAL_LEDGER_PATH,
    compute_dsr_and_min_trl,
    load_trial_ledger_stats,
    run_cpcv_validation,
    run_wfa_validation,
)

from .calendar_check import check_market_data_integrity
from .fingerprint import (
    compute_validation_fingerprint,
    current_git_commit,
    dataset_content_hash,
)
from .gate import EdgeGate
from .models import EdgeStatus, GateRules, ValidationRun, canonical_strategy_id
from .store import EdgeValidationStore
from monitoring.receipts import ReceiptStore, ReceiptWriter

logger = logging.getLogger(__name__)

_SHIFTED_SIGNAL_COLUMNS: tuple[str, ...] = (
    "regime",
    "regime_probability",
    "vwap_distance_pct",
    "rvol_20",
    "higher_high",
    "higher_low",
    "lower_low",
    "lower_high",
    "prediction",
    "playbook_dir",
    "playbook_name",
    "playbook_stop_bps",
    "playbook_target_bps",
    "playbook_eod_minute",
    "playbook_trail_atr_mult",
    "m1_orb_wide_dir",
    "m1_orb_wide_sl_bps",
    "m1_orb_wide_tp_bps",
    "m1_vwap_mr_dir",
    "m1_vwap_mr_sl_bps",
    "m1_vwap_mr_tp_bps",
    "m1_gap_and_go_dir",
    "m1_gap_and_go_sl_bps",
    "m1_gap_and_go_tp_bps",
    "m1_pdh_pdl_sweep_dir",
    "m1_pdh_pdl_sweep_sl_bps",
    "m1_pdh_pdl_sweep_tp_bps",
)

_PLAYBOOK_SL_TP_COLS: dict[str, tuple[str, str]] = {
    "M1_ORB_WIDE": ("m1_orb_wide_sl_bps", "m1_orb_wide_tp_bps"),
    "M1_VWAP_MR_RANGE": ("m1_vwap_mr_sl_bps", "m1_vwap_mr_tp_bps"),
    "M1_GAP_AND_GO": ("m1_gap_and_go_sl_bps", "m1_gap_and_go_tp_bps"),
    "M1_PDH_PDL_SWEEP": ("m1_pdh_pdl_sweep_sl_bps", "m1_pdh_pdl_sweep_tp_bps"),
    "PHASE4_ROUTED": ("playbook_stop_bps", "playbook_target_bps"),
}


def apply_playbook_target_rr_override(
    df: pd.DataFrame,
    *,
    playbook_id: str | None,
    target_reward_risk: float | None,
) -> pd.DataFrame:
    """Recompute the active playbook's TP bps column from SL bps * target_reward_risk.

    Uses shallow column replacement (copy(deep=False)) so cached multi-million-row
    Phase 4 DataFrames are never deep-copied or mutated in place.
    """
    if not playbook_id or target_reward_risk is None:
        return df
    rr = float(target_reward_risk)
    if not math.isfinite(rr) or rr <= 0.0:
        return df
    cols = _PLAYBOOK_SL_TP_COLS.get(str(playbook_id))
    if cols is None:
        return df
    sl_col, tp_col = cols
    if sl_col not in df.columns or tp_col not in df.columns:
        return df
    out = df.copy(deep=False)
    sl_vals = pd.to_numeric(df[sl_col], errors="coerce")
    tp_dtype = df[tp_col].dtype
    if pd.api.types.is_float_dtype(tp_dtype):
        out[tp_col] = (sl_vals * rr).astype(tp_dtype)
    else:
        out[tp_col] = (sl_vals * rr).astype(np.float64)
    return out


def _day_clustered_bootstrap_ci(
    entry_df: pd.DataFrame,
    *,
    n_boot: int,
    seed: int,
) -> tuple[float, float]:
    """Bootstrap 95% CI of net expectancy per entry, clustered by IST trading day."""
    if entry_df.empty:
        return 0.0, 0.0

    grouped = (
        entry_df.groupby("ist_date", sort=True)["net_pnl"]
        .agg(["sum", "count"])
        .reset_index()
    )
    sums = grouped["sum"].to_numpy(dtype=float)
    counts = grouped["count"].to_numpy(dtype=float)
    n_days = len(sums)
    if n_days == 0 or counts.sum() == 0:
        return 0.0, 0.0
    if n_days == 1:
        exp = float(sums[0] / counts[0])
        return exp, exp

    rng = np.random.default_rng(seed)
    boot_vals = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.integers(0, n_days, size=n_days)
        tot_cnt = float(counts[idx].sum())
        boot_vals[b] = float(sums[idx].sum() / tot_cnt) if tot_cnt > 0 else 0.0

    lo, hi = np.percentile(boot_vals, [2.5, 97.5])
    return float(lo), float(hi)


def _random_entry_null_distribution(
    df: pd.DataFrame,
    *,
    entry_df: pd.DataFrame,
    strategy_expectancy: float,
    min_entries: int,
    long_fraction: float,
    seed: int,
    n_replications: int,
    cost_model: TransactionCostModel,
    fill_model: FillModel,
    target_rr: float = 1.5,
    horizon_bars: int = 12,
    starting_equity: float = 100_000.0,
) -> dict[str, Any]:
    """Seeded >=1000-replication random-entry null control matching entry count and IST time-of-day."""
    n_entries = len(entry_df)
    reps = max(1, int(n_replications))
    if n_entries <= 0 or df.empty:
        return {
            "null_mean": 0.0,
            "percentiles": {"p5": 0.0, "p25": 0.0, "p50": 0.0, "p75": 0.0, "p95": 0.0},
            "strategy_percentile": 0.0,
            "p_value": 1.0,
            "null_status": "INSUFFICIENT_SAMPLE",
            "replications": reps,
        }

    working = df.copy()
    working["timestamp"] = pd.to_datetime(working["timestamp"], utc=True)
    ist_ts = working["timestamp"].dt.tz_convert("Asia/Kolkata")
    working["ist_date"] = ist_ts.dt.date
    working["ist_hhmm"] = ist_ts.dt.strftime("%H:%M")
    working = working.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)

    # Pre-extract column arrays once for O(1) indexed access (exact numerical parity, zero DataFrame slicing overhead)
    close_arr = pd.to_numeric(working["close"], errors="coerce").to_numpy(dtype=np.float64)
    open_arr = (
        pd.to_numeric(working["open"], errors="coerce").to_numpy(dtype=np.float64)
        if "open" in working.columns
        else close_arr
    )
    high_arr = (
        pd.to_numeric(working["high"], errors="coerce").to_numpy(dtype=np.float64)
        if "high" in working.columns
        else close_arr
    )
    low_arr = (
        pd.to_numeric(working["low"], errors="coerce").to_numpy(dtype=np.float64)
        if "low" in working.columns
        else close_arr
    )
    atr_arr = (
        pd.to_numeric(working["atr_14"], errors="coerce").to_numpy(dtype=np.float64)
        if "atr_14" in working.columns
        else np.full(len(working), np.nan, dtype=np.float64)
    )
    vol_arr = (
        pd.to_numeric(working["volume"], errors="coerce").to_numpy(dtype=np.float64)
        if "volume" in working.columns
        else np.full(len(working), 100_000.0, dtype=np.float64)
    )
    sym_arr = working["symbol"].to_numpy()
    day_arr = working["ist_date"].to_numpy()
    hhmm_arr = working["ist_hhmm"].to_numpy()
    ts_arr = working["timestamp"].tolist()
    n_total_rows = len(working)

    # Pre-index eligible bars by IST HH:MM slot
    by_slot: dict[str, list[tuple[int, int]]] = {}
    all_eligible: list[tuple[int, int]] = []
    for (_sym, _day), grp in working.groupby(["symbol", "ist_date"], sort=False):
        idxs = grp.index.to_numpy()
        for k in range(len(idxs) - 1):
            pair = (int(idxs[k]), int(idxs[k + 1]))
            all_eligible.append(pair)
            slot = str(hhmm_arr[pair[1]])
            by_slot.setdefault(slot, []).append(pair)

    if not all_eligible:
        return {
            "null_mean": 0.0,
            "percentiles": {"p5": 0.0, "p25": 0.0, "p50": 0.0, "p75": 0.0, "p95": 0.0},
            "strategy_percentile": 0.0,
            "p_value": 1.0,
            "null_status": "INSUFFICIENT_SAMPLE",
            "replications": reps,
        }

    # Entry time-of-day slots to match
    entry_slots = (
        pd.to_datetime(entry_df["entry_time"], utc=True)
        .dt.tz_convert("Asia/Kolkata")
        .dt.strftime("%H:%M")
        .tolist()
    )

    from trading.strategy.models import StrategyDirection

    # Cache net PnL for each (sig_i, ent_i, is_long) sampled so 1000 replications run fast
    pnl_cache: dict[tuple[int, int, bool], float] = {}

    def _eval_pair(sig_i: int, ent_i: int, is_long: bool) -> float:
        key = (sig_i, ent_i, is_long)
        cached = pnl_cache.get(key)
        if cached is not None:
            return cached
        raw_open = float(open_arr[ent_i])
        entry_px = raw_open if math.isfinite(raw_open) else float(close_arr[ent_i])
        atr = float(atr_arr[sig_i])
        if not math.isfinite(atr) or atr <= 0:
            atr = entry_px * 0.005
        stop_dist = 1.5 * atr
        stop_px = entry_px - stop_dist if is_long else entry_px + stop_dist
        target_px = entry_px + target_rr * stop_dist if is_long else entry_px - target_rr * stop_dist
        qty = float(
            max(
                1,
                int(min(0.75 * starting_equity, 0.005 * starting_equity / stop_dist * entry_px) / entry_px),
            )
        )
        sym = sym_arr[ent_i]
        day = day_arr[ent_i]
        j_start = ent_i + 1
        j_end = min(n_total_rows, ent_i + 1 + horizon_bars)
        last_close = float(close_arr[ent_i])
        hit_px: float | None = None
        for j in range(j_start, j_end):
            if sym_arr[j] != sym or day_arr[j] != day:
                break
            c_j = float(close_arr[j])
            last_close = c_j
            hi = float(high_arr[j])
            lo = float(low_arr[j])
            if not math.isfinite(hi):
                hi = c_j
            if not math.isfinite(lo):
                lo = c_j
            if is_long:
                if lo <= stop_px:
                    hit_px = stop_px
                    break
                if hi >= target_px:
                    hit_px = target_px
                    break
            else:
                if hi >= stop_px:
                    hit_px = stop_px
                    break
                if lo <= target_px:
                    hit_px = target_px
                    break

        exit_px = hit_px if hit_px is not None else last_close
        sign = 1.0 if is_long else -1.0
        gross = sign * (exit_px - entry_px) * qty
        ent_dir = StrategyDirection.LONG if is_long else StrategyDirection.SHORT
        ext_dir = StrategyDirection.SHORT if is_long else StrategyDirection.LONG
        raw_vol = float(vol_arr[ent_i])
        ent_vol = raw_vol if math.isfinite(raw_vol) and raw_vol > 0 else 100_000.0
        ent_ts = ts_arr[ent_i]
        f_in = fill_model.fill(price=entry_px, quantity=qty, direction=ent_dir, bar_volume=ent_vol, timestamp=ent_ts)
        f_out = fill_model.fill(price=exit_px, quantity=qty, direction=ext_dir, bar_volume=ent_vol, timestamp=ent_ts)
        c_in = cost_model.calculate(price=f_in.fill_price, quantity=qty, side=ent_dir).total
        c_out = cost_model.calculate(price=f_out.fill_price, quantity=qty, side=ext_dir).total
        net = gross - c_in - c_out - f_in.slippage_cost - f_out.slippage_cost
        pnl_cache[key] = net
        return net

    rng = np.random.default_rng(seed)
    rep_means = np.empty(reps, dtype=float)
    for r in range(reps):
        tot = 0.0
        for slot in entry_slots:
            pool = by_slot.get(slot) or all_eligible
            sig_i, ent_i = pool[int(rng.integers(0, len(pool)))]
            is_long = bool(rng.random() < long_fraction)
            tot += _eval_pair(sig_i, ent_i, is_long)
        rep_means[r] = tot / n_entries

    p5, p25, p50, p75, p95 = np.percentile(rep_means, [5, 25, 50, 75, 95])
    null_mean = float(np.mean(rep_means))
    strat_pct = float(np.mean(rep_means <= strategy_expectancy) * 100.0)
    p_val = float((np.sum(rep_means >= strategy_expectancy) + 1) / (reps + 1))

    if n_entries < min_entries:
        null_status = "INSUFFICIENT_SAMPLE"
    elif strategy_expectancy > null_mean and p_val < 0.05:
        null_status = "beats_null"
    else:
        null_status = "NOT_BEATS_NULL"

    return {
        "null_mean": null_mean,
        "percentiles": {
            "p5": float(p5),
            "p25": float(p25),
            "p50": float(p50),
            "p75": float(p75),
            "p95": float(p95),
        },
        "strategy_percentile": strat_pct,
        "p_value": p_val,
        "null_status": null_status,
        "replications": reps,
    }


def _random_entry_null_expectancy(
    df: pd.DataFrame,
    *,
    n_entries: int,
    long_fraction: float,
    seed: int,
    cost_model: TransactionCostModel,
    fill_model: FillModel,
    target_rr: float = 1.5,
    horizon_bars: int = 12,
    starting_equity: float = 100_000.0,
) -> float:
    """Backward-compatible wrapper returning null mean expectancy."""
    if n_entries <= 0 or df.empty:
        return 0.0
    working = df.sort_values(["symbol", "timestamp"], kind="stable")
    sample_times = pd.to_datetime(working["timestamp"].iloc[:n_entries], utc=True).tolist()
    entry_df = pd.DataFrame({"entry_time": sample_times})
    res = _random_entry_null_distribution(
        df,
        entry_df=entry_df,
        strategy_expectancy=0.0,
        min_entries=1,
        long_fraction=long_fraction,
        seed=seed,
        n_replications=50,
        cost_model=cost_model,
        fill_model=fill_model,
        target_rr=target_rr,
        horizon_bars=horizon_bars,
        starting_equity=starting_equity,
    )
    return float(res["null_mean"])


def _compute_entry_profit_factor(entry_df: pd.DataFrame) -> float:
    if entry_df.empty:
        return 0.0
    pnls = entry_df["net_pnl"].to_numpy(dtype=np.float64)
    wins = float(np.sum(pnls[pnls > 0.0]))
    losses = abs(float(np.sum(pnls[pnls < 0.0])))
    if losses > 0.0:
        return wins / losses
    return float("inf") if wins > 0.0 else 0.0


def _compute_bps_stats(
    entry_df: pd.DataFrame,
    *,
    n_boot: int,
    seed: int,
) -> tuple[float, float, float]:
    """Return (mean_net_bps, ci_lower_bps, ci_upper_bps) clustered by IST trading day."""
    if entry_df.empty:
        return 0.0, 0.0, 0.0
    notionals = np.maximum(1e-9, entry_df["notional"].to_numpy(dtype=np.float64))
    bps = (entry_df["net_pnl"].to_numpy(dtype=np.float64) / notionals) * 10_000.0
    mean_bps = float(np.mean(bps))

    work = pd.DataFrame({"ist_date": entry_df["ist_date"].to_numpy(), "bps": bps})
    grouped = work.groupby("ist_date", sort=True)["bps"].agg(["sum", "count"]).reset_index()
    sums = grouped["sum"].to_numpy(dtype=np.float64)
    counts = grouped["count"].to_numpy(dtype=np.float64)
    n_days = len(sums)
    if n_days == 0 or counts.sum() == 0:
        return mean_bps, mean_bps, mean_bps
    if n_days == 1:
        exp = float(sums[0] / counts[0])
        return mean_bps, exp, exp

    rng = np.random.default_rng(seed)
    boot = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        idx = rng.integers(0, n_days, size=n_days)
        tot_cnt = float(counts[idx].sum())
        boot[b] = float(sums[idx].sum() / tot_cnt) if tot_cnt > 0 else 0.0
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return mean_bps, float(lo), float(hi)


def build_shifted_signal_placebo_dataset(
    df: pd.DataFrame,
    *,
    seed: int = 42,
    shift_days: int | None = None,
) -> pd.DataFrame:
    """Create a circular/date-shifted signal placebo preserving IST clock slots & counts.

    Market bars (open/high/low/close/volume/atr/support/resistance) remain pinned to
    their true timestamps, while directional/regime/signal columns are rotated across
    trading sessions matching (symbol, IST HH:MM) to sever causal drift alignment.
    """
    if df.empty:
        return df.copy(deep=True)

    signal_cols = [c for c in _SHIFTED_SIGNAL_COLUMNS if c in df.columns]
    if not signal_cols:
        return df.copy(deep=True)

    out = df.copy(deep=True)
    ts_utc = pd.to_datetime(out["timestamp"], utc=True)
    ist_ts = ts_utc.dt.tz_convert("Asia/Kolkata")
    ist_dates = ist_ts.dt.date.tolist()
    ist_hhmms = ist_ts.dt.strftime("%H:%M").tolist()
    syms = out["symbol"].astype(str).str.strip().str.upper().tolist()

    # Map original position index -> source row index for signal column values
    src_index = np.arange(len(out), dtype=np.int64)
    by_sym_day_slot: dict[str, dict[Any, dict[str, int]]] = {}
    by_sym_day_rows: dict[str, dict[Any, list[int]]] = {}
    for pos, (sym, d_val, hhmm) in enumerate(zip(syms, ist_dates, ist_hhmms)):
        by_sym_day_slot.setdefault(sym, {}).setdefault(d_val, {})[hhmm] = pos
        by_sym_day_rows.setdefault(sym, {}).setdefault(d_val, []).append(pos)

    rng = np.random.default_rng(seed)
    for sym, day_slots in by_sym_day_slot.items():
        ordered_days = sorted(day_slots.keys())
        n_days = len(ordered_days)
        if n_days >= 2:
            k_shift = int(shift_days) if shift_days is not None else max(1, min(n_days - 1, max(3, n_days // 3)))
            k_shift = k_shift % n_days
            if k_shift == 0:
                k_shift = 1
            for d_idx, tgt_day in enumerate(ordered_days):
                src_day = ordered_days[(d_idx - k_shift) % n_days]
                src_slot_map = day_slots[src_day]
                src_rows = by_sym_day_rows[sym][src_day]
                for b_idx, tgt_pos in enumerate(by_sym_day_rows[sym][tgt_day]):
                    hhmm = ist_hhmms[tgt_pos]
                    src_pos = src_slot_map.get(hhmm)
                    if src_pos is None:
                        src_pos = src_rows[b_idx % len(src_rows)]
                    src_index[tgt_pos] = src_pos
        else:
            only_day = ordered_days[0]
            rows_pos = by_sym_day_rows[sym][only_day]
            n_rows = len(rows_pos)
            if n_rows >= 3:
                rot = max(1, n_rows // 3 + int(rng.integers(0, max(1, n_rows // 5))))
                for i, tgt_pos in enumerate(rows_pos):
                    src_index[tgt_pos] = rows_pos[(i - rot) % n_rows]

    for col in signal_cols:
        arr = out[col].to_numpy()
        out[col] = arr[src_index]
    return out


def _compute_concentration_shares(entry_df: pd.DataFrame) -> tuple[float | None, float | None]:
    """Compute max single-stock and single-year share of positive net profits."""
    if entry_df.empty:
        return None, None

    sym_sums = entry_df.groupby("symbol", sort=False)["net_pnl"].sum()
    yr_series = entry_df["ist_date"].astype(str).str.slice(0, 4)
    yr_sums = entry_df.assign(_yr=yr_series).groupby("_yr", sort=False)["net_pnl"].sum()

    def _max_positive_share(series: pd.Series) -> float:
        pos_vals = [max(0.0, float(v)) for v in series.values]
        pos_total = sum(pos_vals)
        if pos_total <= 0.0:
            return 0.0
        return max(pos_vals) / pos_total

    return _max_positive_share(sym_sums), _max_positive_share(yr_sums)


def _compute_realized_r_and_dd(
    entry_df: pd.DataFrame,
    *,
    starting_equity: float,
    planned_rr: float | None = None,
) -> tuple[float | None, float | None, float | None, float | None, float]:
    """Return (planned_rr, avg_win_r, avg_loss_r, expectancy_r, max_drawdown_pct)."""
    if entry_df.empty:
        return planned_rr, None, None, None, 0.0

    # Chronological OOS equity drawdown percentage from parent entry rollup
    sort_cols = [c for c in ("exit_time", "entry_time", "symbol") if c in entry_df.columns]
    ordered = entry_df.sort_values(sort_cols, kind="stable") if sort_cols else entry_df
    eq = float(starting_equity) + np.cumsum(ordered["net_pnl"].to_numpy(dtype=np.float64))
    peaks = np.maximum(float(starting_equity), np.maximum.accumulate(eq))
    dd_pct_arr = np.where(peaks > 0.0, ((peaks - eq) / peaks) * 100.0, 0.0)
    max_dd_pct = max(0.0, float(np.max(dd_pct_arr))) if len(dd_pct_arr) else 0.0

    if "realized_r" not in entry_df.columns:
        return planned_rr, None, None, None, max_dd_pct

    r_series = pd.to_numeric(entry_df["realized_r"], errors="coerce")
    r_vals = [float(v) for v in r_series.tolist() if math.isfinite(float(v))]
    if not r_vals:
        return planned_rr, None, None, None, max_dd_pct

    wins = [r for r in r_vals if r > 0.0]
    losses = [abs(r) for r in r_vals if r < 0.0]
    n_tot = float(len(r_vals))
    win_rate = len(wins) / n_tot
    loss_rate = len(losses) / n_tot
    avg_win_r = float(np.mean(wins)) if wins else 0.0
    avg_loss_r = float(np.mean(losses)) if losses else 0.0
    expectancy_r = float(win_rate * avg_win_r - loss_rate * avg_loss_r)
    return planned_rr, avg_win_r, avg_loss_r, expectancy_r, max_dd_pct


def build_coin_toss_benchmark_dataset(
    data: pd.DataFrame,
    *,
    entry_df: pd.DataFrame,
    fill_timing_mode: FillTimingMode = FillTimingMode.NEXT_BAR_OPEN,
    fill_delay_bars: int = 0,
    strategy_config: Any | None = None,
    seed: int = 42,
) -> pd.DataFrame:
    """Create a deterministic Coin Toss directional control matching entry bars & geometry.

    Preserves exact entry counts, eligible bar timestamps, stops/targets, and costs while
    replacing directional choice with a seeded 50/50 LONG/SHORT flip.
    """
    if data.empty or entry_df.empty:
        return data.iloc[0:0].copy(deep=False)

    from trading.strategy.engine import StrategyEngine

    eff_cfg = StrategyEngine.coerce_config(strategy_config)
    playbook_id = getattr(eff_cfg, "playbook_id", None)

    out = data.copy(deep=False if playbook_id is not None else True)
    ts_utc = pd.to_datetime(out["timestamp"], utc=True)
    out["timestamp"] = ts_utc
    sym_arr = out["symbol"].astype(str).str.strip().str.upper().to_numpy()
    if playbook_id is None:
        out["symbol"] = sym_arr
        out = out.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
        sym_arr = out["symbol"].to_numpy()
        ts_utc = out["timestamp"]

    delay_bars = 1 if fill_timing_mode is FillTimingMode.NEXT_BAR_OPEN else max(0, int(fill_delay_bars))
    entry_syms = set(entry_df["symbol"].astype(str).str.strip().str.upper().unique())
    sym_positions: dict[str, list[int]] = {}
    ts_to_pos: dict[tuple[str, pd.Timestamp], int] = {}
    pos_in_sym: dict[int, int] = {}
    ts_vals = ts_utc.tolist()
    for pos in range(len(sym_arr)):
        sym_u = str(sym_arr[pos])
        if sym_u not in entry_syms:
            continue
        p_list = sym_positions.setdefault(sym_u, [])
        pos_in_sym[pos] = len(p_list)
        p_list.append(pos)
        ts_to_pos[(sym_u, pd.Timestamp(ts_vals[pos]))] = pos

    sig_positions: list[int] = []
    seen_sig: set[int] = set()
    for row_entry in entry_df[["symbol", "entry_time"]].itertuples(index=False):
        sym_u = str(row_entry.symbol).strip().upper()
        ent_ts = pd.Timestamp(row_entry.entry_time)
        if ent_ts.tzinfo is None:
            ent_ts = ent_ts.tz_localize("UTC")
        else:
            ent_ts = ent_ts.tz_convert("UTC")
        ent_pos = ts_to_pos.get((sym_u, ent_ts))
        if ent_pos is None:
            continue
        p_list = sym_positions.get(sym_u, [])
        loc_i = pos_in_sym.get(ent_pos, -1)
        sig_loc = loc_i - delay_bars
        if 0 <= sig_loc < len(p_list):
            sp = p_list[sig_loc]
            if sp not in seen_sig:
                seen_sig.add(sp)
                sig_positions.append(sp)

    sig_positions.sort()
    rng = np.random.default_rng(seed)

    if playbook_id is not None:
        pb_dir_cols = [
            c
            for c in (
                "playbook_dir",
                "m1_orb_wide_dir",
                "m1_vwap_mr_dir",
                "m1_gap_and_go_dir",
                "m1_pdh_pdl_sweep_dir",
            )
            if c in out.columns
        ]
        n_rows = len(out)
        new_dirs = np.zeros(n_rows, dtype=np.int8)
        for sp in sig_positions:
            new_dirs[sp] = 1 if bool(rng.random() < 0.5) else -1
        for col in pb_dir_cols:
            out[col] = new_dirs.copy()
        return out

    # BaselineStrategy path: disable all non-matched rows and flip selected signal bars 50/50
    out["regime"] = "RANGE"
    has_sup = "support_20" in out.columns
    has_res = "resistance_20" in out.columns
    for sp in sig_positions:
        is_long = bool(rng.random() < 0.5)
        close_px = float(out.at[sp, "close"])
        atr_val = float(out.at[sp, "atr_14"]) if "atr_14" in out.columns and pd.notna(out.at[sp, "atr_14"]) else close_px * 0.005
        if not math.isfinite(atr_val) or atr_val <= 0.0:
            atr_val = close_px * 0.005

        stop_dist = 1.5 * atr_val
        if has_sup and pd.notna(out.at[sp, "support_20"]) and float(out.at[sp, "support_20"]) < close_px:
            stop_dist = min(stop_dist, close_px - float(out.at[sp, "support_20"]))
        elif has_res and pd.notna(out.at[sp, "resistance_20"]) and float(out.at[sp, "resistance_20"]) > close_px:
            stop_dist = min(stop_dist, float(out.at[sp, "resistance_20"]) - close_px)
        if not math.isfinite(stop_dist) or stop_dist <= 0.0:
            stop_dist = max(1e-4, 1.5 * atr_val)

        out.at[sp, "regime"] = "TREND_UP" if is_long else "TREND_DOWN"
        if "vwap_distance_pct" in out.columns:
            mag = max(0.1, abs(float(out.at[sp, "vwap_distance_pct"])))
            out.at[sp, "vwap_distance_pct"] = mag if is_long else -mag
        out.at[sp, "higher_high"] = bool(is_long)
        out.at[sp, "higher_low"] = bool(is_long)
        out.at[sp, "lower_low"] = bool(not is_long)
        out.at[sp, "lower_high"] = bool(not is_long)
        if has_sup:
            out.at[sp, "support_20"] = max(1e-6, close_px - stop_dist)
        if has_res:
            out.at[sp, "resistance_20"] = close_px + stop_dist
    return out


def _run_param_perturbation_check(
    data: pd.DataFrame,
    *,
    ts_series: pd.Series,
    windows: tuple[Any, ...],
    pct: float,
    starting_equity: float,
    fill_timing_mode: FillTimingMode,
    fill_delay_bars: int,
    sizing_policy: str | None,
    advisory_position_cap_fraction: float,
    advisory_max_concurrent_positions: int,
    target_reward_risk: float,
    partial_exit_fraction: float,
    max_holding_minutes: float,
    strategy_config: Any | None,
    cost_model: TransactionCostModel,
    fill_model: FillModel,
    explicit_variants: Sequence[Mapping[str, Any]] | None = None,
) -> tuple[float, tuple[dict[str, Any], ...]]:
    """Run causal STOP_FIRST walk-forward checks over +/-pct parameter neighbors."""
    from trading.strategy.engine import StrategyEngine

    base_strat = StrategyEngine.coerce_config(strategy_config)
    variants: list[dict[str, Any]] = []

    if explicit_variants:
        for idx, item in enumerate(explicit_variants):
            variants.append(
                {
                    "label": str(item.get("label", f"variant_{idx}")),
                    "strategy_config": item.get("strategy_config", base_strat),
                    "target_reward_risk": float(item.get("target_reward_risk", target_reward_risk)),
                    "max_holding_minutes": float(item.get("max_holding_minutes", max_holding_minutes)),
                    "data": item.get("data", data),
                }
            )
    else:
        factors = (1.0 - float(pct), 1.0 + float(pct))
        if base_strat.playbook_id is None:
            for fac in factors:
                new_rvol = max(0.05, round(float(base_strat.baseline.minimum_rvol) * fac, 6))
                variants.append(
                    {
                        "label": f"minimum_rvol*{fac:.2f}",
                        "strategy_config": dc_replace(
                            base_strat,
                            baseline=dc_replace(base_strat.baseline, minimum_rvol=new_rvol),
                        ),
                        "target_reward_risk": target_reward_risk,
                        "max_holding_minutes": max_holding_minutes,
                        "data": data,
                    }
                )
            for fac in factors:
                new_prob = min(0.999, max(0.01, round(float(base_strat.baseline.minimum_regime_probability) * fac, 6)))
                variants.append(
                    {
                        "label": f"minimum_regime_probability*{fac:.2f}",
                        "strategy_config": dc_replace(
                            base_strat,
                            baseline=dc_replace(base_strat.baseline, minimum_regime_probability=new_prob),
                        ),
                        "target_reward_risk": target_reward_risk,
                        "max_holding_minutes": max_holding_minutes,
                        "data": data,
                    }
                )
        else:
            sl_cols = [c for c in data.columns if c.endswith("_sl_bps") or c == "playbook_stop_bps"]
            tp_cols = [c for c in data.columns if c.endswith("_tp_bps") or c == "playbook_target_bps"]
            for fac in factors:
                if sl_cols:
                    variants.append(
                        {
                            "label": f"playbook_sl_bps*{fac:.2f}",
                            "strategy_config": base_strat,
                            "target_reward_risk": target_reward_risk,
                            "max_holding_minutes": max_holding_minutes,
                            "scale_cols": sl_cols,
                            "scale_factor": fac,
                        }
                    )
                if tp_cols:
                    variants.append(
                        {
                            "label": f"playbook_tp_bps*{fac:.2f}",
                            "strategy_config": base_strat,
                            "target_reward_risk": target_reward_risk,
                            "max_holding_minutes": max_holding_minutes,
                            "scale_cols": tp_cols,
                            "scale_factor": fac,
                        }
                    )

        for fac in factors:
            variants.append(
                {
                    "label": f"target_reward_risk*{fac:.2f}",
                    "strategy_config": base_strat,
                    "target_reward_risk": max(0.25, float(target_reward_risk) * fac),
                    "max_holding_minutes": max_holding_minutes,
                    "data": data,
                }
            )
            variants.append(
                {
                    "label": f"max_holding_minutes*{fac:.2f}",
                    "strategy_config": base_strat,
                    "target_reward_risk": target_reward_risk,
                    "max_holding_minutes": max(5.0, float(max_holding_minutes) * fac),
                    "data": data,
                }
            )

    if not variants:
        return 0.0, ()

    details: list[dict[str, Any]] = []
    passed_cnt = 0
    for var in variants:
        scale_cols = var.get("scale_cols")
        if scale_cols:
            v_df = data.copy(deep=False)
            fac = float(var["scale_factor"])
            for c in scale_cols:
                v_df[c] = pd.to_numeric(data[c], errors="coerce") * fac
            v_ts = ts_series
        else:
            v_df = var.get("data", data)
            v_ts = ts_series if v_df is data else pd.to_datetime(v_df["timestamp"], utc=True)
        v_entries, _, _, _, _, _ = _run_backtest_over_windows(
            v_df,
            ts_series=v_ts,
            windows=windows,
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            intrabar_order=IntrabarOrder.STOP_FIRST,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
            target_reward_risk=float(var["target_reward_risk"]),
            partial_exit_fraction=partial_exit_fraction,
            max_holding_minutes=float(var["max_holding_minutes"]),
            strategy_config=var["strategy_config"],
            cost_model=cost_model,
            fill_model=fill_model,
            keep_oos_df=False,
        )
        if v_df is not data:
            del v_df
        gc.collect()
        v_n = len(v_entries)
        v_bps, _, _ = _compute_bps_stats(v_entries, n_boot=10, seed=42)
        v_pf = _compute_entry_profit_factor(v_entries)
        _, _, _, v_exp_r, _ = _compute_realized_r_and_dd(
            v_entries,
            starting_equity=starting_equity,
            planned_rr=float(var["target_reward_risk"]),
        )
        v_passed = bool(v_n > 0 and v_bps > 0.0 and v_pf > 1.0)
        if v_passed:
            passed_cnt += 1
        details.append(
            {
                "label": var["label"],
                "entries": int(v_n),
                "net_expectancy_bps": round(float(v_bps), 4),
                "expectancy_r": (round(float(v_exp_r), 4) if v_exp_r is not None else None),
                "profit_factor": round(float(v_pf) if math.isfinite(v_pf) else 9999.0, 4),
                "passed": v_passed,
            }
        )

    return float(passed_cnt) / float(len(variants)), tuple(details)


def append_trial_ledger_record(
    record: Mapping[str, Any],
    *,
    ledger_path: str | Path = TRIAL_LEDGER_PATH,
) -> Path:
    """Append a single completed run record atomically to trial_ledger.jsonl."""
    target = Path(ledger_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(dict(record), sort_keys=True, default=str) + "\n"
    with target.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())
    return target


def _run_backtest_over_windows(
    data: pd.DataFrame,
    *,
    ts_series: pd.Series,
    windows: tuple[Any, ...],
    starting_equity: float,
    fill_timing_mode: FillTimingMode,
    fill_delay_bars: int,
    intrabar_order: IntrabarOrder,
    sizing_policy: str | None,
    advisory_position_cap_fraction: float,
    advisory_max_concurrent_positions: int,
    target_reward_risk: float,
    partial_exit_fraction: float,
    max_holding_minutes: float,
    strategy_config: Any | None,
    cost_model: TransactionCostModel,
    fill_model: FillModel,
    progress_cb: Any | None = None,
    keep_oos_df: bool = True,
) -> tuple[pd.DataFrame, list[float], pd.DataFrame, pd.DataFrame, int, int]:
    all_entries: dict[tuple[str, pd.Timestamp], dict[str, Any]] = {}
    fold_net_pnls: list[float] = []
    oos_frames: list[pd.DataFrame] = []
    event_rows: list[dict[str, Any]] = []
    ambig_bars = 0
    managed_bars = 0

    for fold_idx, w in enumerate(windows, start=1):
        if progress_cb is not None:
            progress_cb(fold_idx, len(windows))
        test_df = data.loc[(ts_series >= w.test_start) & (ts_series <= w.test_end)].copy(deep=keep_oos_df)
        if keep_oos_df:
            oos_frames.append(test_df)
        cfg = BacktestConfig.realistic(
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            intrabar_order=intrabar_order,
            target_reward_risk=target_reward_risk,
            partial_exit_fraction=partial_exit_fraction,
            max_holding_minutes=max_holding_minutes,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
        )
        res = HistoricalBacktestEngine(
            config=cfg,
            strategy_config=strategy_config,
            cost_model=cost_model,
            fill_model=fill_model,
        ).run(test_df)

        ambig_bars += int(res.ambiguous_bar_count)
        managed_bars += int(res.managed_bar_count)
        fold_net = 0.0
        for o in res.outcomes:
            ist_d = str(o.entry_time.tz_convert("Asia/Kolkata").date())
            notional = max(1e-9, float(o.entry_price) * float(o.quantity))
            net_bps = (float(o.net_pnl) / notional) * 10_000.0
            event_rows.append(
                {
                    "date": ist_d,
                    "entry_ts": o.entry_time,
                    "exit_ts": o.exit_time,
                    "net_bps": float(net_bps),
                    "net_pnl": float(o.net_pnl),
                }
            )
            key = (o.symbol, o.entry_time)
            rec = all_entries.setdefault(
                key,
                {
                    "symbol": o.symbol,
                    "entry_time": o.entry_time,
                    "exit_time": o.exit_time,
                    "ist_date": ist_d,
                    "direction": o.direction.value,
                    "gross_pnl": 0.0,
                    "fees": 0.0,
                    "slippage": 0.0,
                    "net_pnl": 0.0,
                    "notional": 0.0,
                    "risk_inr": 0.0,
                    "has_valid_risk": True,
                },
            )
            if o.exit_time > rec["exit_time"]:
                rec["exit_time"] = o.exit_time
            rec["gross_pnl"] += float(o.gross_pnl)
            rec["fees"] += float(o.fees)
            rec["slippage"] += float(o.slippage_cost)
            rec["net_pnl"] += float(o.net_pnl)
            rec["notional"] += float(o.entry_price) * float(o.quantity)
            if o.risk_inr is not None and float(o.risk_inr) > 0.0:
                rec["risk_inr"] += float(o.risk_inr)
            else:
                rec["has_valid_risk"] = False
            fold_net += float(o.net_pnl)
        fold_net_pnls.append(fold_net)

    rows_list = list(all_entries.values())
    for rec in rows_list:
        if rec["has_valid_risk"] and float(rec["risk_inr"]) > 0.0:
            rec["realized_r"] = float(rec["net_pnl"]) / float(rec["risk_inr"])
        else:
            rec["realized_r"] = float("nan")
        rec.pop("has_valid_risk", None)

    entry_df = pd.DataFrame(rows_list)
    oos_all = pd.concat(oos_frames, ignore_index=True) if oos_frames else data.iloc[0:0]
    oos_frames.clear()
    events_df = (
        pd.DataFrame(event_rows)
        if event_rows
        else pd.DataFrame(columns=["date", "entry_ts", "exit_ts", "net_bps", "net_pnl"])
    )
    return entry_df, fold_net_pnls, oos_all, events_df, ambig_bars, managed_bars


def run_validation(
    data: pd.DataFrame,
    *,
    strategy_id: str,
    policy_version: str,
    store: EdgeValidationStore | None = None,
    rules: GateRules | None = None,
    rules_profile: str | None = None,
    fill_timing_mode: FillTimingMode = FillTimingMode.NEXT_BAR_OPEN,
    fill_delay_bars: int = 0,
    starting_equity: float = 100_000.0,
    folds: int = 3,
    train_ratio: float = 0.60,
    spec_version: str = "1.1",
    force: bool = False,
    allow_internal_gaps: bool = False,
    dataset_hash_override: str | None = None,
    sizing_policy: str | None = None,
    advisory_position_cap_fraction: float = 0.75,
    advisory_max_concurrent_positions: int = 1,
    cost_config: CostConfig | None = None,
    fill_config: FillConfig | None = None,
    intrabar_order: IntrabarOrder = IntrabarOrder.STOP_FIRST,
    target_reward_risk: float = 1.50,
    partial_exit_fraction: float = 0.50,
    max_holding_minutes: float = 60.0,
    strategy_config: Any | None = None,
    hypothesis_id: str | None = None,
    require_registered_hypothesis: bool = False,
    hypothesis_store_path: str | Path | None = None,
    experiment_family: str = "ohlcv_v1",
    trial_ledger_path: str | Path | None = None,
    run_dual_mode_fills: bool = False,
    run_shifted_placebo: bool = False,
    run_suite_metrics: bool = False,
    run_2x_slippage_stress: bool | None = None,
    run_param_perturbation: bool | None = None,
    run_coin_toss_control: bool | None = None,
    param_perturbation_variants: Sequence[Mapping[str, Any]] | None = None,
    is_benchmark_only: bool = False,
) -> ValidationRun:
    """Run deterministic frozen-policy walk-forward validation and persist to store."""
    if fill_timing_mode is FillTimingMode.SAME_BAR_CLOSE:
        raise ValueError("EdgeValidation runner requires causal NEXT_BAR_OPEN or DELAY_N_BARS")
    if intrabar_order is not IntrabarOrder.STOP_FIRST:
        raise ValueError("Official gating run must use pessimistic IntrabarOrder.STOP_FIRST")

    registered_hypo: StrategyHypothesis | None = None
    if require_registered_hypothesis or hypothesis_id is not None:
        hstore = HypothesisStore(hypothesis_store_path)
        registered_hypo = hstore.require_registered(hypothesis_id)
        if registered_hypo.experiment_family:
            experiment_family = registered_hypo.experiment_family

    strategy_id = canonical_strategy_id(strategy_id)
    rules_obj = rules or (
        GateRules.from_profile(rules_profile)
        if rules_profile is not None
        else GateRules.from_json()
    )
    if (
        registered_hypo is not None
        and bool(registered_hypo.signal_spec.get("use_ml", False))
        and not rules_obj.use_ml
    ):
        raise ValueError("Phase 5 ML is strictly disabled (use_ml=False) under GateRules")

    store_obj = store or EdgeValidationStore()
    receipt_writer = ReceiptWriter(ReceiptStore(runtime_dir=store_obj.runtime_dir))
    run_receipt_id = f"EVRUN-{uuid4().hex[:10]}"

    cost_cfg = cost_config or CostConfig.nse_intraday_upstox()
    slip_cfg = fill_config or FillConfig.nse_intraday()
    cost_model = TransactionCostModel(cost_cfg)
    fill_model = FillModel(slip_cfg)

    ds_hash = dataset_hash_override or dataset_content_hash(data)
    fp = compute_validation_fingerprint(
        dataset_hash=ds_hash,
        cost_config_id=cost_cfg.config_id,
        slippage_config_id=slip_cfg.config_id,
        fill_timing_mode=fill_timing_mode.value,
        fill_delay_bars=fill_delay_bars,
        policy_version=f"{policy_version}:{sizing_policy}:{advisory_position_cap_fraction}:{advisory_max_concurrent_positions}"
        if sizing_policy
        else policy_version,
        spec_version=spec_version,
        code_commit=current_git_commit(),
        rules_version=rules_obj.rules_version,
    )

    if not force:
        cached = store_obj.latest_by_fingerprint(
            fp,
            strategy_id=strategy_id,
            policy_version=policy_version,
        )
        if cached is not None:
            receipt_writer.finish(
                "backtest_validation",
                run_receipt_id,
                state="SKIPPED",
                trigger="validation_runner",
                expected_every=86400.0,
                inputs_fingerprint=fp,
                stage="cache_hit",
                progress=1.0,
                reason=f"Cache hit for fingerprint {fp[:12]}",
                outputs={
                    "counters": {"entries": cached.entries, "days": cached.days},
                    "cached_run_id": cached.run_id,
                },
            )
            return cached

    receipt_writer.start(
        "backtest_validation",
        run_receipt_id,
        trigger="manual" if force else "validation_runner",
        expected_every=86400.0,
        inputs_fingerprint=fp,
        stage="calendar_check",
        reason=f"Validating {strategy_id} ({policy_version})",
    )

    cal_report = check_market_data_integrity(
        data,
        allow_internal_gaps=allow_internal_gaps,
    )
    now_iso = datetime.now(timezone.utc).isoformat()
    ts_series = pd.to_datetime(data["timestamp"], utc=True) if "timestamp" in data.columns else pd.Series(dtype="datetime64[ns, UTC]")
    data_as_of = ts_series.max().isoformat() if not ts_series.empty else now_iso

    if not cal_report.passed:
        failed_run = ValidationRun(
            run_id=f"EV-{uuid4().hex[:12]}",
            strategy_id=strategy_id,
            policy_version=policy_version,
            fingerprint=fp,
            created_at=now_iso,
            data_as_of=data_as_of,
            entries=0,
            days=0,
            net_expectancy_per_entry=0.0,
            ci_lower=0.0,
            ci_upper=0.0,
            positive_fold_fraction=0.0,
            fold_count=0,
            null_mean_expectancy=0.0,
            beats_null=False,
            gross_pnl=0.0,
            total_fees=0.0,
            total_slippage=0.0,
            net_pnl=0.0,
            fill_timing_mode=fill_timing_mode.value,
            fill_delay_bars=fill_delay_bars,
            rules_version=rules_obj.rules_version,
            forward_shadow_passed=False,
            calendar_ok=False,
            error="; ".join(cal_report.reasons),
        )
        store_obj.append(failed_run)
        receipt_writer.fail(
            "backtest_validation",
            run_receipt_id,
            error=failed_run.error or "calendar_check_failed",
            stage="calendar_check",
            reason=f"Calendar check failed: {failed_run.error}",
        )
        return failed_run

    windows = generate_windows(data, folds=folds, train_ratio=train_ratio, purge_minutes=60)

    def _on_progress(fold_idx: int, total_folds: int) -> None:
        receipt_writer.progress(
            "backtest_validation",
            run_receipt_id,
            stage=f"walk_forward_fold_{fold_idx}_of_{total_folds}",
            progress=round(fold_idx / max(1, total_folds) * 0.75, 3),
            reason=f"Running OOS fold {fold_idx}/{total_folds}",
        )

    entry_df, fold_net_pnls, oos_all, events_df, ambig_bars, managed_bars = _run_backtest_over_windows(
        data,
        ts_series=ts_series,
        windows=windows,
        starting_equity=starting_equity,
        fill_timing_mode=fill_timing_mode,
        fill_delay_bars=fill_delay_bars,
        intrabar_order=IntrabarOrder.STOP_FIRST,
        sizing_policy=sizing_policy,
        advisory_position_cap_fraction=advisory_position_cap_fraction,
        advisory_max_concurrent_positions=advisory_max_concurrent_positions,
        target_reward_risk=target_reward_risk,
        partial_exit_fraction=partial_exit_fraction,
        max_holding_minutes=max_holding_minutes,
        strategy_config=strategy_config,
        cost_model=cost_model,
        fill_model=fill_model,
        progress_cb=_on_progress,
    )

    n_entries = len(entry_df)
    oos_dates = (
        sorted(
            pd.to_datetime(oos_all["timestamp"], utc=True)
            .dt.tz_convert("Asia/Kolkata")
            .dt.strftime("%Y-%m-%d")
            .unique()
        )
        if not oos_all.empty
        else []
    )
    oos_days = len(oos_dates)

    tot_gross = float(entry_df["gross_pnl"].sum()) if n_entries else 0.0
    tot_fees = float(entry_df["fees"].sum()) if n_entries else 0.0
    tot_slip = float(entry_df["slippage"].sum()) if n_entries else 0.0
    tot_net = float(entry_df["net_pnl"].sum()) if n_entries else 0.0
    net_exp = (tot_net / n_entries) if n_entries > 0 else 0.0

    ci_lo, ci_hi = _day_clustered_bootstrap_ci(
        entry_df,
        n_boot=rules_obj.bootstrap_samples,
        seed=rules_obj.bootstrap_seed,
    )
    mean_bps, ci_lo_bps, ci_hi_bps = _compute_bps_stats(
        entry_df,
        n_boot=rules_obj.bootstrap_samples,
        seed=rules_obj.bootstrap_seed,
    )
    profit_factor = _compute_entry_profit_factor(entry_df)
    ambig_rate = (float(ambig_bars) / float(managed_bars)) if managed_bars > 0 else 0.0
    planned_rr_val, avg_win_r, avg_loss_r, exp_r, max_dd_pct = _compute_realized_r_and_dd(
        entry_df,
        starting_equity=starting_equity,
        planned_rr=target_reward_risk,
    )
    universe_symbol_count = (
        int(data["symbol"].astype(str).str.strip().str.upper().nunique())
        if "symbol" in data.columns and not data.empty
        else 0
    )
    max_stock_share, max_year_share = _compute_concentration_shares(entry_df)

    pos_fold_frac = (
        sum(1 for x in fold_net_pnls if x > 0) / len(fold_net_pnls)
        if fold_net_pnls
        else 0.0
    )
    long_frac = (
        float((entry_df["direction"] == "LONG").mean())
        if n_entries > 0
        else 0.5
    )
    null_res = _random_entry_null_distribution(
        oos_all,
        entry_df=entry_df,
        strategy_expectancy=net_exp,
        min_entries=rules_obj.min_entries,
        long_fraction=long_frac,
        seed=rules_obj.null_seed,
        n_replications=rules_obj.null_replications,
        cost_model=cost_model,
        fill_model=fill_model,
        target_rr=target_reward_risk,
        horizon_bars=max(1, int(round(max_holding_minutes / 5.0))),
        starting_equity=starting_equity,
    )
    null_exp = float(null_res["null_mean"])
    null_status = str(null_res["null_status"])
    beats_null = null_status == "beats_null"
    del oos_all
    gc.collect()

    # Companion TARGET_FIRST diagnostic run + fill ambiguity distortion warning
    tf_net_bps: float | None = None
    fill_gap_bps: float | None = None
    ambig_warn = False
    if run_dual_mode_fills:
        if ambig_bars == 0:
            tf_net_bps = float(mean_bps)
            fill_gap_bps = 0.0
        else:
            tf_entries, _, _, _, _, _ = _run_backtest_over_windows(
                data,
                ts_series=ts_series,
                windows=windows,
                starting_equity=starting_equity,
                fill_timing_mode=fill_timing_mode,
                fill_delay_bars=fill_delay_bars,
                intrabar_order=IntrabarOrder.TARGET_FIRST,
                sizing_policy=sizing_policy,
                advisory_position_cap_fraction=advisory_position_cap_fraction,
                advisory_max_concurrent_positions=advisory_max_concurrent_positions,
                target_reward_risk=target_reward_risk,
                partial_exit_fraction=partial_exit_fraction,
                max_holding_minutes=max_holding_minutes,
                strategy_config=strategy_config,
                cost_model=cost_model,
                fill_model=fill_model,
                keep_oos_df=False,
            )
            tf_net_bps, _, _ = _compute_bps_stats(tf_entries, n_boot=10, seed=rules_obj.bootstrap_seed)
            fill_gap_bps = float(tf_net_bps - mean_bps)
            if abs(fill_gap_bps) > rules_obj.max_fill_mode_ambiguity_gap_bps:
                ambig_warn = True
                logger.warning(
                    "Intrabar ambiguity gap |TARGET_FIRST - STOP_FIRST|=%.3f bps exceeds %.2f bps (ambiguous_bars=%d, rate=%.4f)",
                    fill_gap_bps,
                    rules_obj.max_fill_mode_ambiguity_gap_bps,
                    ambig_bars,
                    ambig_rate,
                )

    # Shifted-Signal Placebo (circular date-shifted signals preserving IST clock slots & counts)
    shifted_bps: float | None = None
    beats_shifted: bool | None = None
    if run_shifted_placebo:
        shifted_df = build_shifted_signal_placebo_dataset(data, seed=rules_obj.null_seed)
        sh_ts = pd.to_datetime(shifted_df["timestamp"], utc=True)
        sh_entries, _, _, _, _, _ = _run_backtest_over_windows(
            shifted_df,
            ts_series=sh_ts,
            windows=windows,
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            intrabar_order=IntrabarOrder.STOP_FIRST,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
            target_reward_risk=target_reward_risk,
            partial_exit_fraction=partial_exit_fraction,
            max_holding_minutes=max_holding_minutes,
            strategy_config=strategy_config,
            cost_model=cost_model,
            fill_model=fill_model,
            keep_oos_df=False,
        )
        del shifted_df, sh_ts
        gc.collect()
        shifted_bps, _, _ = _compute_bps_stats(sh_entries, n_boot=10, seed=rules_obj.bootstrap_seed)
        sh_inr = (float(sh_entries["net_pnl"].sum()) / len(sh_entries)) if not sh_entries.empty else 0.0
        beats_shifted = bool((n_entries > 0) and (mean_bps > shifted_bps) and (net_exp > sh_inr))

    # WFA(>=5 cycles) + CPCV(N=6,k=2) + DSR(daily unannualized)
    wfe_pct: float | None = None
    wfa_passed: bool | None = None
    cpcv_pbo: float | None = None
    cpcv_mean_sr: float | None = None
    dsr_val: float | None = None
    sr_daily_unann: float | None = None
    if run_suite_metrics:
        wfa_res = run_wfa_validation(events_df, oos_dates, n_cycles=max(5, folds))
        wfe_pct = float(wfa_res.wfe_pct)
        wfa_passed = bool(wfa_res.passed)

        if len(oos_dates) >= 6:
            cpcv_res = run_cpcv_validation(events_df, oos_dates, n_blocks=6, k_test=2, embargo_days=1)
            cpcv_pbo = float(cpcv_res.pbo)
            cpcv_mean_sr = float(cpcv_res.mean_oos_sharpe)
        else:
            cpcv_pbo = 1.0
            cpcv_mean_sr = 0.0

        daily_map = {d: 0.0 for d in oos_dates}
        if not events_df.empty:
            for d_str, r_bps in zip(events_df["date"].to_numpy(), events_df["net_bps"].to_numpy(dtype=np.float64)):
                if d_str in daily_map:
                    daily_map[d_str] += float(r_bps) / 10_000.0
        daily_rets = np.array([daily_map[d_s] for d_s in sorted(daily_map)], dtype=np.float64)

        eff_ledger = Path(trial_ledger_path) if trial_ledger_path is not None else TRIAL_LEDGER_PATH
        n_trials, var_daily = load_trial_ledger_stats(eff_ledger, experiment_family=experiment_family)
        dsr_res = compute_dsr_and_min_trl(daily_rets, n_trials=n_trials, cross_trial_var_daily=var_daily)
        dsr_val = float(dsr_res.dsr)
        sr_daily_unann = float(dsr_res.sr_daily_hat)

    eff_run_2x = bool(rules_obj.require_2x_slippage_positive) if run_2x_slippage_stress is None else bool(run_2x_slippage_stress)
    stress_2x_bps: float | None = None
    stress_2x_exp_r: float | None = None
    if eff_run_2x:
        stress_entries, _, _, _, _, _ = _run_backtest_over_windows(
            data,
            ts_series=ts_series,
            windows=windows,
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            intrabar_order=IntrabarOrder.STOP_FIRST,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
            target_reward_risk=target_reward_risk,
            partial_exit_fraction=partial_exit_fraction,
            max_holding_minutes=max_holding_minutes,
            strategy_config=strategy_config,
            cost_model=cost_model,
            fill_model=FillModel(slip_cfg.scaled(2.0)),
            keep_oos_df=False,
        )
        stress_2x_bps, _, _ = _compute_bps_stats(stress_entries, n_boot=10, seed=rules_obj.bootstrap_seed)
        _, _, _, stress_2x_exp_r, _ = _compute_realized_r_and_dd(
            stress_entries,
            starting_equity=starting_equity,
            planned_rr=target_reward_risk,
        )
        del stress_entries
        gc.collect()

    eff_run_pert = (
        bool(rules_obj.min_param_perturbation_pass_fraction is not None and rules_obj.param_perturbation_pct > 0.0)
        if run_param_perturbation is None
        else bool(run_param_perturbation)
    )
    pert_pass_frac: float | None = None
    pert_details: tuple[dict[str, Any], ...] = ()
    if eff_run_pert:
        pert_pct = float(rules_obj.param_perturbation_pct) if rules_obj.param_perturbation_pct > 0.0 else 0.20
        pert_pass_frac, pert_details = _run_param_perturbation_check(
            data,
            ts_series=ts_series,
            windows=windows,
            pct=pert_pct,
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
            target_reward_risk=target_reward_risk,
            partial_exit_fraction=partial_exit_fraction,
            max_holding_minutes=max_holding_minutes,
            strategy_config=strategy_config,
            cost_model=cost_model,
            fill_model=fill_model,
            explicit_variants=param_perturbation_variants,
        )

    eff_run_coin = bool(rules_obj.require_beats_coin_toss) if run_coin_toss_control is None else bool(run_coin_toss_control)
    coin_bps: float | None = None
    coin_exp_r: float | None = None
    beats_coin: bool | None = None
    if eff_run_coin:
        coin_df = build_coin_toss_benchmark_dataset(
            data,
            entry_df=entry_df,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            strategy_config=strategy_config,
            seed=rules_obj.coin_toss_seed,
        )
        coin_ts = pd.to_datetime(coin_df["timestamp"], utc=True) if not coin_df.empty else pd.Series(dtype="datetime64[ns, UTC]")
        coin_entries, _, _, _, _, _ = _run_backtest_over_windows(
            coin_df,
            ts_series=coin_ts,
            windows=windows,
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            intrabar_order=IntrabarOrder.STOP_FIRST,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
            target_reward_risk=target_reward_risk,
            partial_exit_fraction=partial_exit_fraction,
            max_holding_minutes=max_holding_minutes,
            strategy_config=strategy_config,
            cost_model=cost_model,
            fill_model=fill_model,
            keep_oos_df=False,
        )
        del coin_df, coin_ts
        gc.collect()
        coin_bps, _, _ = _compute_bps_stats(coin_entries, n_boot=10, seed=rules_obj.bootstrap_seed)
        _, _, _, coin_exp_r, _ = _compute_realized_r_and_dd(
            coin_entries,
            starting_equity=starting_equity,
            planned_rr=target_reward_risk,
        )
        coin_inr = (float(coin_entries["net_pnl"].sum()) / len(coin_entries)) if not coin_entries.empty else 0.0
        beats_coin = bool(
            (n_entries > 0)
            and (mean_bps > coin_bps)
            and (net_exp > coin_inr)
            and (exp_r is None or coin_exp_r is None or exp_r > coin_exp_r)
        )

    eff_benchmark = bool(
        is_benchmark_only
        or strategy_id.strip().upper() in {"COIN_TOSS", "COINTOSS", "COIN_TOSS_BENCHMARK"}
    )

    run = ValidationRun(
        run_id=f"EV-{uuid4().hex[:12]}",
        strategy_id=strategy_id,
        policy_version=policy_version,
        fingerprint=fp,
        created_at=now_iso,
        data_as_of=data_as_of,
        entries=n_entries,
        days=oos_days,
        net_expectancy_per_entry=net_exp,
        ci_lower=ci_lo,
        ci_upper=ci_hi,
        positive_fold_fraction=pos_fold_frac,
        fold_count=len(fold_net_pnls),
        null_mean_expectancy=null_exp,
        beats_null=beats_null,
        gross_pnl=tot_gross,
        total_fees=tot_fees,
        total_slippage=tot_slip,
        net_pnl=tot_net,
        fill_timing_mode=fill_timing_mode.value,
        fill_delay_bars=fill_delay_bars,
        rules_version=rules_obj.rules_version,
        forward_shadow_passed=False,
        calendar_ok=True,
        error=None,
        null_status=null_status,
        null_replications=int(null_res["replications"]),
        null_percentiles=dict(null_res["percentiles"]),
        strategy_null_percentile=float(null_res["strategy_percentile"]),
        null_p_value=float(null_res["p_value"]),
        sizing_policy=sizing_policy,
        hypothesis_id=registered_hypo.hypothesis_id if registered_hypo is not None else hypothesis_id,
        experiment_family=experiment_family,
        profit_factor=float(profit_factor) if math.isfinite(profit_factor) else 9999.0,
        net_expectancy_bps=float(mean_bps),
        ci_lower_bps=float(ci_lo_bps),
        ci_upper_bps=float(ci_hi_bps),
        intrabar_order=IntrabarOrder.STOP_FIRST.value,
        ambiguous_bar_count=int(ambig_bars),
        ambiguous_bar_rate=float(ambig_rate),
        target_first_net_expectancy_bps=tf_net_bps,
        fill_mode_expectancy_gap_bps=fill_gap_bps,
        ambiguity_warning=ambig_warn,
        shifted_placebo_expectancy_bps=shifted_bps,
        beats_shifted_placebo=beats_shifted,
        wfe_pct=wfe_pct,
        wfa_passed=wfa_passed,
        cpcv_pbo=cpcv_pbo,
        cpcv_mean_oos_sharpe=cpcv_mean_sr,
        dsr=dsr_val,
        sr_daily_unannualized=sr_daily_unann,
        cost_profile=cost_cfg.profile,
        slippage_source=slip_cfg.config_id,
        planned_rr=planned_rr_val,
        realized_avg_win_r=avg_win_r,
        realized_avg_loss_r=avg_loss_r,
        expectancy_r=exp_r,
        max_drawdown_pct=max_dd_pct,
        stress_2x_net_expectancy_bps=stress_2x_bps,
        stress_2x_expectancy_r=stress_2x_exp_r,
        param_perturbation_pass_fraction=pert_pass_frac,
        param_perturbation_details=pert_details,
        max_stock_profit_share=max_stock_share,
        max_year_profit_share=max_year_share,
        universe_symbol_count=universe_symbol_count,
        coin_toss_expectancy_bps=coin_bps,
        coin_toss_expectancy_r=coin_exp_r,
        beats_coin_toss=beats_coin,
        is_benchmark_only=eff_benchmark,
    )
    store_obj.append(run, outcomes_df=entry_df if not entry_df.empty else None)

    if trial_ledger_path is not None:
        gate_verdict = EdgeGate(store=store_obj, rules=rules_obj).status(
            strategy_id, policy_version
        )
        append_trial_ledger_record(
            {
                "trial_id": run.run_id,
                "hypothesis_id": run.hypothesis_id,
                "experiment_family": run.experiment_family,
                "trial_category": "strategy_search",
                "timestamp": run.created_at,
                "strategy_id": run.strategy_id,
                "policy_version": run.policy_version,
                "cost_profile": run.cost_profile,
                "slippage_source": run.slippage_source,
                "intrabar_order": run.intrabar_order,
                "oos_trades": run.entries,
                "oos_days": run.days,
                "net_expectancy_per_entry": round(run.net_expectancy_per_entry, 4),
                "net_expectancy_bps": round(float(run.net_expectancy_bps or 0.0), 4),
                "ci_lower_bps": round(float(run.ci_lower_bps or 0.0), 4),
                "profit_factor": round(float(run.profit_factor or 0.0), 4),
                "wfe_pct": run.wfe_pct,
                "pbo": run.cpcv_pbo,
                "dsr": run.dsr,
                "sr_daily_unannualized": run.sr_daily_unannualized if run.sr_daily_unannualized is not None else 0.0,
                "beats_null": run.beats_null,
                "null_p_value": run.null_p_value,
                "beats_shifted_placebo": run.beats_shifted_placebo,
                "shifted_placebo_expectancy_bps": run.shifted_placebo_expectancy_bps,
                "ambiguous_bar_count": run.ambiguous_bar_count,
                "ambiguous_bar_rate": run.ambiguous_bar_rate,
                "fill_mode_expectancy_gap_bps": run.fill_mode_expectancy_gap_bps,
                "expectancy_r": run.expectancy_r,
                "realized_avg_win_r": run.realized_avg_win_r,
                "realized_avg_loss_r": run.realized_avg_loss_r,
                "planned_rr": run.planned_rr,
                "max_drawdown_pct": run.max_drawdown_pct,
                "stress_2x_net_expectancy_bps": run.stress_2x_net_expectancy_bps,
                "param_perturbation_pass_fraction": run.param_perturbation_pass_fraction,
                "max_stock_profit_share": run.max_stock_profit_share,
                "max_year_profit_share": run.max_year_profit_share,
                "beats_coin_toss": run.beats_coin_toss,
                "is_benchmark_only": run.is_benchmark_only,
                "dataset_sha256": ds_hash,
                "use_ml": (
                    bool(registered_hypo.signal_spec.get("use_ml", False))
                    if registered_hypo is not None
                    else False
                ),
                "source": (
                    str(registered_hypo.signal_spec.get("source", "manual"))
                    if registered_hypo is not None
                    else "manual"
                ),
                "status": gate_verdict.state.value,
                "decision": gate_verdict.decision,
            },
            ledger_path=trial_ledger_path,
        )

    receipt_writer.finish(
        "backtest_validation",
        run_receipt_id,
        state="SUCCEEDED",
        stage="completed",
        progress=1.0,
        reason=f"Validated {n_entries} entries over {oos_days} days (net={tot_net:.2f})",
        outputs={
            "counters": {
                "entries": n_entries,
                "days": oos_days,
                "fold_count": len(fold_net_pnls),
                "net_pnl": round(tot_net, 2),
                "gross_pnl": round(tot_gross, 2),
            },
            "validation_run_id": run.run_id,
            "fingerprint": fp,
        },
    )
    return run


def run_phase2_validation(
    data: pd.DataFrame,
    *,
    hypothesis_id: str,
    hypothesis_store_path: str | Path | None = None,
    store: EdgeValidationStore | None = None,
    rules: GateRules | None = None,
    rules_profile: str | None = None,
    trial_ledger_path: str | Path | None = TRIAL_LEDGER_PATH,
    strategy_id: str | None = None,
    policy_version: str | None = None,
    strategy_config: Any | None = None,
    fill_timing_mode: FillTimingMode | None = None,
    fill_delay_bars: int | None = None,
    starting_equity: float = 100_000.0,
    folds: int = 5,
    train_ratio: float = 0.60,
    target_reward_risk: float = 1.50,
    partial_exit_fraction: float = 0.50,
    max_holding_minutes: float = 60.0,
    sizing_policy: str | None = "advisory_clamped_v1",
    advisory_position_cap_fraction: float = 0.75,
    advisory_max_concurrent_positions: int = 1,
    cost_config: CostConfig | None = None,
    fill_config: FillConfig | None = None,
    null_replications: int | None = None,
    param_perturbation_variants: Sequence[Mapping[str, Any]] | None = None,
    is_benchmark_only: bool | None = None,
    dataset_hash_override: str | None = None,
    force: bool = True,
    allow_internal_gaps: bool = False,
) -> tuple[ValidationRun, EdgeStatus]:
    """Run strict Phase 2 pre-registered validation under March 2026 Navia + slippage gates."""
    hstore = HypothesisStore(hypothesis_store_path)
    hypo = hstore.require_registered(hypothesis_id)
    spec = dict(hypo.signal_spec)

    rules_obj = rules or (
        GateRules.from_profile(rules_profile)
        if rules_profile is not None
        else GateRules.from_json()
    )
    if bool(spec.get("use_ml", False)) and not rules_obj.use_ml:
        raise ValueError("Phase 5 ML is strictly disabled (use_ml=False) under GateRules")

    if null_replications is not None:
        from dataclasses import replace as _dc_replace

        rules_obj = _dc_replace(rules_obj, null_replications=int(null_replications))

    eff_strategy_id = str(strategy_id or spec.get("strategy_id") or "BaselineStrategy_v1.0")
    eff_policy_version = str(policy_version or spec.get("policy_version") or "structure_atr_v1.1")
    eff_timing = fill_timing_mode or FillTimingMode(str(spec.get("fill_timing_mode", "NEXT_BAR_OPEN")))
    eff_delay = int(fill_delay_bars if fill_delay_bars is not None else spec.get("fill_delay_bars", 0))
    eff_rr = float(spec.get("target_reward_risk", target_reward_risk))
    eff_partial = float(spec.get("partial_exit_fraction", partial_exit_fraction))
    eff_hold = float(spec.get("max_holding_minutes", max_holding_minutes))
    eff_equity = float(spec.get("starting_equity", starting_equity))
    eff_strategy_cfg = strategy_config
    if eff_strategy_cfg is None and spec.get("playbook_id"):
        from trading.strategy.models import StrategyConfig as _StratConfig

        eff_strategy_cfg = _StratConfig(
            strategy_id=eff_strategy_id,
            playbook_id=str(spec["playbook_id"]),
        )

    if eff_strategy_cfg is not None and eff_strategy_cfg.playbook_id and "target_reward_risk" in spec:
        data = apply_playbook_target_rr_override(
            data,
            playbook_id=str(eff_strategy_cfg.playbook_id),
            target_reward_risk=eff_rr,
        )

    eff_cost = cost_config or CostConfig.for_profile(hypo.cost_preset or rules_obj.cost_profile)
    eff_fill = fill_config or FillConfig.from_conservative_tier(
        tier=hypo.slippage_tier or rules_obj.slippage_tier,
        notional_inr=eff_equity,
    )
    store_obj = store or EdgeValidationStore()
    eff_ledger = Path(trial_ledger_path) if trial_ledger_path is not None else TRIAL_LEDGER_PATH

    run = run_validation(
        data,
        strategy_id=eff_strategy_id,
        policy_version=eff_policy_version,
        store=store_obj,
        rules=rules_obj,
        fill_timing_mode=eff_timing,
        fill_delay_bars=eff_delay,
        starting_equity=eff_equity,
        folds=folds,
        train_ratio=train_ratio,
        force=force,
        allow_internal_gaps=allow_internal_gaps,
        dataset_hash_override=dataset_hash_override,
        sizing_policy=sizing_policy,
        advisory_position_cap_fraction=advisory_position_cap_fraction,
        advisory_max_concurrent_positions=advisory_max_concurrent_positions,
        cost_config=eff_cost,
        fill_config=eff_fill,
        intrabar_order=IntrabarOrder.STOP_FIRST,
        target_reward_risk=eff_rr,
        partial_exit_fraction=eff_partial,
        max_holding_minutes=eff_hold,
        strategy_config=eff_strategy_cfg,
        hypothesis_id=hypo.hypothesis_id,
        require_registered_hypothesis=True,
        hypothesis_store_path=hstore.path,
        experiment_family=hypo.experiment_family,
        trial_ledger_path=eff_ledger,
        run_dual_mode_fills=True,
        run_shifted_placebo=True,
        run_suite_metrics=True,
        param_perturbation_variants=param_perturbation_variants,
        is_benchmark_only=bool(
            is_benchmark_only if is_benchmark_only is not None else spec.get("is_benchmark_only", False)
        ),
    )
    status = EdgeGate(store=store_obj, rules=rules_obj).status(eff_strategy_id, eff_policy_version)
    return run, status
