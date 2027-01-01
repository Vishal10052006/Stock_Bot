#!/usr/bin/env python3
"""Re-run Edge Gate & full pre-risk OOS signal set under Navia costs & slippage scenarios.

COST-SENSITIVITY CHECK ONLY:
    No signal re-selection, no parameter re-tuning, and no modifications to
    ``.stock_bot_runtime/edge_validation/`` production store.

Guarantees:
- Section 1 runs the exact frozen Phase-8 Edge Gate (``BaselineStrategy_v1.0`` /
  ``structure_atr_v1.1``, ``DELAY_N_BARS=2``, 5 folds, ``advisory_clamped_v1``) in
  an isolated temporary store (producing n=10 risk-gated OOS entries; clearly labeled
  risk-gated and statistically insufficient, with exact root-cause funnel explanation).
- Section 2 runs the full pre-risk OOS signal set referenced in
  ``docs/RESEARCH_CONCLUSION_20261220.md`` (~6,611 pre-risk OOS signals across the
  same 5 walk-forward folds, N=2 manual-delay execution, independent per-signal
  evaluation without portfolio exposure veto) across the exact same 5 scenarios,
  computing day-clustered 95% bootstrap CIs on gross_bps and net_bps plus
  "required slippage per leg for net = 0".
- Writes ``docs/phase1/EDGE_GATE_COST_SENSITIVITY.md``.

Does not guarantee:
- Live execution performance or strategy edge improvements; strictly measures
  cost-assumption sensitivity on historical Phase-8 baseline signals/trades.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
import math
from pathlib import Path
import sys
import tempfile
import time
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backtesting.costs import (
    CostConfig,
    TransactionCostModel,
    breakeven_gross_bps,
    round_trip_cost_bps,
)
from backtesting.engine import FillTimingMode, HistoricalBacktestEngine
from backtesting.fills import FillConfig, FillModel
from backtesting.slippage import expected_slippage_bps
from backtesting.walk_forward import generate_windows
from edge_validation.gate import EdgeGate
from edge_validation.models import GateRules
from edge_validation.runner import run_validation
from edge_validation.store import EdgeValidationStore
from trading.signals.candidate import build_candidate
from trading.signals.models import CandidateConfig, CandidateDirection
from trading.strategy.engine import StrategyEngine
from trading.strategy.models import StrategyDirection

DEFAULT_DATASET = REPO_ROOT / "data" / "paper" / "strategy_ready_5m_20220101_20261208.parquet"
DEFAULT_OHLCV = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"
DEFAULT_REPORT = REPO_ROOT / "docs" / "phase1" / "EDGE_GATE_COST_SENSITIVITY.md"


@dataclass(frozen=True, slots=True)
class SensitivityScenario:
    name: str
    description: str
    cost_config: CostConfig
    fill_config: FillConfig
    slippage_bps_per_leg: float
    statutory_rt_bps: float
    breakeven_bps: float
    slippage_source: str


def _fixed_slip_nse_fill_config(slip_bps: float) -> FillConfig:
    """Create a FillConfig in 'nse_intraday' mode pinned to exact slip_bps."""
    return FillConfig(
        mode="nse_intraday",
        config_id=f"fixed_nse_{slip_bps:.2f}bps",
        base_bps=float(slip_bps),
        k_vol=0.0,
        k_size=0.0,
        min_bps=float(slip_bps),
        max_bps=float(slip_bps),
        open_close_window_minutes=15,
        open_close_multiplier=1.0,
        max_participation_rate=0.10,
        unfilled_behavior="CANCEL",
    )


def _build_scenarios() -> list[SensitivityScenario]:
    navia_cfg = CostConfig.for_profile("navia_intraday_equity", rounding_mode="broker_rounding")
    navia_rt = round_trip_cost_bps(100_000.0, "BUY", "navia_intraday_equity")

    low_slip = expected_slippage_bps("RELIANCE", "12:00-12:30", 100_000.0, "BUY", tier="high")
    med_slip = expected_slippage_bps("RELIANCE", "12:00-12:30", 100_000.0, "BUY", tier="medium")
    high_slip = expected_slippage_bps("RELIANCE", "12:00-12:30", 100_000.0, "BUY", tier="low")

    return [
        SensitivityScenario(
            name="navia_slippage_low",
            description="Navia Rs 0 brokerage + conservative high-liquidity fallback slippage (1L tier)",
            cost_config=navia_cfg,
            fill_config=_fixed_slip_nse_fill_config(float(low_slip)),
            slippage_bps_per_leg=float(low_slip),
            statutory_rt_bps=navia_rt,
            breakeven_bps=breakeven_gross_bps("navia_intraday_equity", float(low_slip)),
            slippage_source=low_slip.source,
        ),
        SensitivityScenario(
            name="navia_slippage_medium",
            description="Navia Rs 0 brokerage + conservative medium-liquidity fallback slippage (1L tier)",
            cost_config=navia_cfg,
            fill_config=_fixed_slip_nse_fill_config(float(med_slip)),
            slippage_bps_per_leg=float(med_slip),
            statutory_rt_bps=navia_rt,
            breakeven_bps=breakeven_gross_bps("navia_intraday_equity", float(med_slip)),
            slippage_source=med_slip.source,
        ),
        SensitivityScenario(
            name="navia_slippage_high",
            description="Navia Rs 0 brokerage + conservative low-liquidity fallback slippage (1L tier)",
            cost_config=navia_cfg,
            fill_config=_fixed_slip_nse_fill_config(float(high_slip)),
            slippage_bps_per_leg=float(high_slip),
            statutory_rt_bps=navia_rt,
            breakeven_bps=breakeven_gross_bps("navia_intraday_equity", float(high_slip)),
            slippage_source=high_slip.source,
        ),
        SensitivityScenario(
            name="old_assumption_18bps_rt",
            description="Legacy 18 bps round-trip assumption (8 bps fees + 5 bps/leg slippage)",
            cost_config=CostConfig.legacy(brokerage_bps=4.0),
            fill_config=_fixed_slip_nse_fill_config(5.0),
            slippage_bps_per_leg=5.0,
            statutory_rt_bps=8.0,
            breakeven_bps=18.0,
            slippage_source="LEGACY_18_BPS_RT_ASSUMPTION",
        ),
        SensitivityScenario(
            name="old_assumption_30bps_rt",
            description="Legacy 30 bps round-trip assumption (10 bps fees + 10 bps/leg slippage)",
            cost_config=CostConfig.legacy(brokerage_bps=5.0),
            fill_config=_fixed_slip_nse_fill_config(10.0),
            slippage_bps_per_leg=10.0,
            statutory_rt_bps=10.0,
            breakeven_bps=30.0,
            slippage_source="LEGACY_30_BPS_RT_ASSUMPTION",
        ),
    ]


def _load_dataset(dataset_path: Path, ohlcv_path: Path) -> pd.DataFrame:
    df = pd.read_parquet(dataset_path)
    if ohlcv_path.is_file() and "volume" not in df.columns:
        ohlcv = pd.read_parquet(
            ohlcv_path,
            columns=["timestamp", "symbol", "open", "high", "low", "volume"],
        )
        df = df.merge(ohlcv, on=["timestamp", "symbol"], how="left")
    return df


def _day_clustered_bps_ci(
    tdf: pd.DataFrame,
    *,
    day_col: str,
    notional_col: str,
    gross_col: str,
    net_col: str,
    n_boot: int = 1000,
    seed: int = 42,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Day-clustered 95% bootstrap CI on notional-weighted gross_bps and net_bps."""
    if tdf.empty or tdf[notional_col].sum() <= 0:
        return (0.0, 0.0), (0.0, 0.0)
    grp = tdf.groupby(day_col, sort=True)[[notional_col, gross_col, net_col]].sum()
    n_d = len(grp)
    if n_d == 1:
        den = float(grp[notional_col].iloc[0])
        g = float(grp[gross_col].iloc[0] / den * 10_000.0) if den > 0 else 0.0
        n = float(grp[net_col].iloc[0] / den * 10_000.0) if den > 0 else 0.0
        return (g, g), (n, n)

    not_arr = grp[notional_col].to_numpy(dtype=float)
    g_arr = grp[gross_col].to_numpy(dtype=float)
    n_arr = grp[net_col].to_numpy(dtype=float)
    rng = np.random.default_rng(seed)
    b_g = np.empty(n_boot, dtype=float)
    b_n = np.empty(n_boot, dtype=float)
    for b in range(n_boot):
        idx = rng.integers(0, n_d, size=n_d)
        den = float(not_arr[idx].sum())
        if den > 0:
            b_g[b] = float(g_arr[idx].sum() / den * 10_000.0)
            b_n[b] = float(n_arr[idx].sum() / den * 10_000.0)
        else:
            b_g[b] = 0.0
            b_n[b] = 0.0
    g_lo, g_hi = np.percentile(b_g, [2.5, 97.5])
    n_lo, n_hi = np.percentile(b_n, [2.5, 97.5])
    return (float(g_lo), float(g_hi)), (float(n_lo), float(n_hi))


def _req_slippage_per_leg_text(gross_bps: float, stat_rt_bps: float) -> tuple[float | None, str]:
    if gross_bps < stat_rt_bps:
        return None, "undefined (gross < statutory)"
    val = (gross_bps - stat_rt_bps) / 2.0
    return val, f"{val:.2f} bps/leg"


def _run_one_scenario(
    idx: int,
    sc: SensitivityScenario,
    dataset_path_str: str,
    ohlcv_path_str: str,
    store_root: str,
) -> tuple[int, dict[str, Any]]:
    t0 = time.monotonic()
    df = _load_dataset(Path(dataset_path_str), Path(ohlcv_path_str))
    rules = GateRules.from_json()
    store = EdgeValidationStore(Path(store_root) / f"s_{idx}_{sc.name}")
    run = run_validation(
        df,
        strategy_id="BaselineStrategy_v1.0",
        policy_version="structure_atr_v1.1",
        store=store,
        rules=rules,
        fill_timing_mode=FillTimingMode.DELAY_N_BARS,
        fill_delay_bars=2,
        starting_equity=100_000.0,
        folds=5,
        force=True,
        sizing_policy="advisory_clamped_v1",
        cost_config=sc.cost_config,
        fill_config=sc.fill_config,
    )
    status = EdgeGate(store=store, rules=rules).status(
        "BaselineStrategy_v1.0",
        "structure_atr_v1.1",
    )
    outcomes_pq = store.artifacts_dir / f"{run.run_id}.parquet"
    if outcomes_pq.is_file():
        odf = pd.read_parquet(outcomes_pq)
        tot_notional = float(odf["notional"].sum()) if "notional" in odf.columns and not odf.empty else 0.0
        g_ci, n_ci = _day_clustered_bps_ci(
            odf,
            day_col="ist_date",
            notional_col="notional",
            gross_col="gross_pnl",
            net_col="net_pnl",
            n_boot=rules.bootstrap_samples,
            seed=rules.bootstrap_seed,
        )
    else:
        tot_notional = 0.0
        g_ci, n_ci = (0.0, 0.0), (0.0, 0.0)

    avg_notional = (tot_notional / run.entries) if run.entries > 0 else 0.0
    gross_bps = (run.gross_pnl / tot_notional * 10_000.0) if tot_notional > 0 else 0.0
    net_bps = (run.net_pnl / tot_notional * 10_000.0) if tot_notional > 0 else 0.0
    eff_stat_bps = (run.total_fees / tot_notional * 10_000.0) if tot_notional > 0 else sc.statutory_rt_bps
    req_slip, req_slip_text = _req_slippage_per_leg_text(gross_bps, eff_stat_bps)

    dt = time.monotonic() - t0
    print(
        f"[gated {sc.name} in {dt:.1f}s] trades={run.entries} gross={gross_bps:.2f}bps "
        f"net={net_bps:.2f}bps req_slip={req_slip_text} verdict={status.state.value}",
        flush=True,
    )
    return idx, {
        "scenario": sc.name,
        "description": sc.description,
        "slippage_source": sc.slippage_source,
        "slippage_per_leg_bps": round(sc.slippage_bps_per_leg, 2),
        "explicit_rt_bps": round(sc.statutory_rt_bps, 4),
        "effective_stat_rt_bps": round(eff_stat_bps, 4),
        "breakeven_gross_bps": round(sc.breakeven_bps, 4),
        "trades": int(run.entries),
        "days": int(run.days),
        "avg_notional_inr": round(avg_notional, 2),
        "gross_pnl_inr": round(run.gross_pnl, 2),
        "gross_bps": round(gross_bps, 2),
        "gross_ci_lo_bps": round(g_ci[0], 2),
        "gross_ci_hi_bps": round(g_ci[1], 2),
        "total_fees_inr": round(run.total_fees, 2),
        "total_slippage_inr": round(run.total_slippage, 2),
        "net_pnl_inr": round(run.net_pnl, 2),
        "net_bps": round(net_bps, 2),
        "net_ci_lo_bps": round(n_ci[0], 2),
        "net_ci_hi_bps": round(n_ci[1], 2),
        "required_slippage_per_leg_bps": req_slip,
        "required_slippage_per_leg_text": req_slip_text,
        "positive_fold_fraction": round(run.positive_fold_fraction, 3),
        "verdict": status.state.value,
        "reason": status.reason,
    }


def compute_prerisk_oos_sensitivity(
    *,
    dataset_path: Path = DEFAULT_DATASET,
    ohlcv_path: Path = DEFAULT_OHLCV,
    scenarios: list[SensitivityScenario] | None = None,
    n_boot: int = 1000,
    seed: int = 42,
) -> tuple[int, list[dict[str, Any]]]:
    """Evaluate all 5 scenarios on the full pre-risk OOS signal set (~6,611 signals, N=2 delay)."""
    scen_list = scenarios or _build_scenarios()
    need_cols = [
        "timestamp", "symbol", "close", "regime", "regime_probability",
        "vwap_distance_pct", "rvol_20", "higher_high", "higher_low",
        "lower_low", "lower_high", "atr_14", "support_20", "resistance_20",
        "swing_low", "swing_high",
    ]
    df = pd.read_parquet(dataset_path, columns=need_cols)
    ohlcv = pd.read_parquet(
        ohlcv_path,
        columns=["timestamp", "symbol", "open", "high", "low", "volume"],
    )
    df = df.merge(ohlcv, on=["timestamp", "symbol"], how="left")
    del ohlcv

    ts = pd.to_datetime(df["timestamp"], utc=True)
    windows = generate_windows(df, folds=5, train_ratio=0.60, purge_minutes=60)
    strat_engine = StrategyEngine()
    cfg_v11 = CandidateConfig.v1_1()

    long_mask = (
        (df["regime"].astype(str) == "TREND_UP")
        & (df["regime_probability"] >= 0.50)
        & (df["vwap_distance_pct"] > 0.0)
        & (df["rvol_20"] >= 1.0)
        & (df["higher_high"] == True)
        & (df["higher_low"] == True)
    )
    short_mask = (
        (df["regime"].astype(str) == "TREND_DOWN")
        & (df["regime_probability"] >= 0.50)
        & (df["vwap_distance_pct"] < 0.0)
        & (df["rvol_20"] >= 1.0)
        & (df["lower_low"] == True)
        & (df["lower_high"] == True)
    )
    df["_cand_hint"] = long_mask | short_mask

    signals: list[tuple[Any, ...]] = []
    for fid, w in enumerate(windows, 1):
        sub = df.loc[(ts >= w.test_start) & (ts <= w.test_end)].copy()
        sub["timestamp"] = pd.to_datetime(sub["timestamp"], utc=True)
        sub = sub.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
        sub["ist_ts"] = sub["timestamp"].dt.tz_convert("Asia/Kolkata")
        sub["ist_date"] = sub["ist_ts"].dt.date

        for symbol, sym_df in sub.groupby("symbol", sort=False):
            sym_df = sym_df.reset_index(drop=True)
            for day, day_df in sym_df.groupby("ist_date", sort=False):
                day_df = day_df.reset_index(drop=True)
                n_bars = len(day_df)
                if n_bars < 2:
                    continue
                hints = day_df["_cand_hint"].to_numpy(dtype=bool)
                if not hints[:-1].any():
                    continue
                opens = day_df["open"].to_numpy(dtype=float)
                highs = day_df["high"].to_numpy(dtype=float)
                lows = day_df["low"].to_numpy(dtype=float)
                closes = day_df["close"].to_numpy(dtype=float)
                timestamps = day_df["timestamp"].tolist()
                for i in range(n_bars - 1):
                    if not hints[i]:
                        continue
                    row = day_df.iloc[i]
                    si = HistoricalBacktestEngine._strategy_input_from_row(
                        row, timestamp=pd.Timestamp(timestamps[i]), symbol=str(symbol)
                    )
                    decision, _ = strat_engine.decide(si)
                    if decision.direction is StrategyDirection.NO_TRADE:
                        continue
                    cand_dir = (
                        CandidateDirection.LONG
                        if decision.direction is StrategyDirection.LONG
                        else CandidateDirection.SHORT
                    )
                    try:
                        c11 = build_candidate(
                            row, cand_dir, config=cfg_v11, next_bar_row=day_df.iloc[i + 1]
                        )
                    except ValueError:
                        continue
                    stop_dist = abs(c11.entry_price - c11.stop_price)
                    if stop_dist <= 0 or not math.isfinite(stop_dist):
                        continue
                    signals.append(
                        (
                            fid,
                            str(day),
                            decision.direction,
                            stop_dist,
                            opens[i:],
                            highs[i:],
                            lows[i:],
                            closes[i:],
                            timestamps[i:],
                        )
                    )

    del df, ts
    n_signals = len(signals)
    rows: list[dict[str, Any]] = []

    for sc in scen_list:
        cm = TransactionCostModel(sc.cost_config)
        fm = FillModel(sc.fill_config)
        trades: list[tuple[int, str, float, float, float, float, float]] = []

        for fid, day, direction, stop_dist, o_arr, h_arr, l_arr, c_arr, t_arr in signals:
            if len(o_arr) <= 3:
                # N=2 bar falls on session_end bar or beyond; matches EdgeGate no-EOD-entry rule
                continue
            entry_px = float(o_arr[2])
            if not math.isfinite(entry_px) or entry_px <= 0:
                continue
            is_long = direction is StrategyDirection.LONG
            qty = float(min(int(500.0 / stop_dist), int(75_000.0 / entry_px)))
            if qty < 1.0:
                continue

            stop = entry_px - stop_dist if is_long else entry_px + stop_dist
            target = entry_px + 1.5 * stop_dist if is_long else entry_px - 1.5 * stop_dist
            rem_qty = qty
            partial_done = False

            entry_t = pd.Timestamp(t_arr[2])
            f_in = fm.fill(
                price=entry_px,
                quantity=qty,
                direction=direction,
                volatility_bps=0.0,
                bar_volume=1e12,
                timestamp=entry_t,
            )
            c_in = cm.calculate(price=f_in.fill_price, quantity=qty, side=direction).total
            entry_notional = qty * entry_px

            exit_dir = StrategyDirection.SHORT if is_long else StrategyDirection.LONG
            gross = 0.0
            fees = c_in
            slip = f_in.slippage_cost

            for k in range(2, len(o_arr)):
                bt = pd.Timestamp(t_arr[k])
                session_end = k == len(o_arr) - 1
                if session_end:
                    px_exit = float(c_arr[k])
                    f_ex = fm.fill(
                        price=px_exit,
                        quantity=rem_qty,
                        direction=exit_dir,
                        volatility_bps=0.0,
                        bar_volume=1e12,
                        timestamp=bt,
                    )
                    c_ex = cm.calculate(price=f_ex.fill_price, quantity=rem_qty, side=exit_dir).total
                    gross += (px_exit - entry_px) * rem_qty if is_long else (entry_px - px_exit) * rem_qty
                    fees += c_ex
                    slip += f_ex.slippage_cost
                    rem_qty = 0.0
                    break

                hi = float(h_arr[k])
                lo = float(l_arr[k])
                stop_hit = (lo <= stop) if is_long else (hi >= stop)
                targ_hit = (hi >= target) if is_long else (lo <= target)

                if stop_hit:
                    f_ex = fm.fill(
                        price=stop,
                        quantity=rem_qty,
                        direction=exit_dir,
                        volatility_bps=0.0,
                        bar_volume=1e12,
                        timestamp=bt,
                    )
                    c_ex = cm.calculate(price=f_ex.fill_price, quantity=rem_qty, side=exit_dir).total
                    gross += (stop - entry_px) * rem_qty if is_long else (entry_px - stop) * rem_qty
                    fees += c_ex
                    slip += f_ex.slippage_cost
                    rem_qty = 0.0
                    break

                if targ_hit and not partial_done:
                    pq = float(int(rem_qty * 0.5))
                    if pq > 0 and pq < rem_qty:
                        f_ex = fm.fill(
                            price=target,
                            quantity=pq,
                            direction=exit_dir,
                            volatility_bps=0.0,
                            bar_volume=1e12,
                            timestamp=bt,
                        )
                        c_ex = cm.calculate(price=f_ex.fill_price, quantity=pq, side=exit_dir).total
                        gross += (target - entry_px) * pq if is_long else (entry_px - target) * pq
                        fees += c_ex
                        slip += f_ex.slippage_cost
                        rem_qty -= pq
                        partial_done = True
                        stop = entry_px
                        target = float("inf") if is_long else -float("inf")
                    else:
                        f_ex = fm.fill(
                            price=target,
                            quantity=rem_qty,
                            direction=exit_dir,
                            volatility_bps=0.0,
                            bar_volume=1e12,
                            timestamp=bt,
                        )
                        c_ex = cm.calculate(price=f_ex.fill_price, quantity=rem_qty, side=exit_dir).total
                        gross += (target - entry_px) * rem_qty if is_long else (entry_px - target) * rem_qty
                        fees += c_ex
                        slip += f_ex.slippage_cost
                        rem_qty = 0.0
                        break

                if (bt - entry_t).total_seconds() >= 3600.0:
                    px_exit = float(c_arr[k])
                    f_ex = fm.fill(
                        price=px_exit,
                        quantity=rem_qty,
                        direction=exit_dir,
                        volatility_bps=0.0,
                        bar_volume=1e12,
                        timestamp=bt,
                    )
                    c_ex = cm.calculate(price=f_ex.fill_price, quantity=rem_qty, side=exit_dir).total
                    gross += (px_exit - entry_px) * rem_qty if is_long else (entry_px - px_exit) * rem_qty
                    fees += c_ex
                    slip += f_ex.slippage_cost
                    rem_qty = 0.0
                    break

            net = gross - fees - slip
            trades.append((fid, day, entry_notional, gross, fees, slip, net))

        tdf = pd.DataFrame(trades, columns=["fid", "day", "notional", "gross", "fees", "slip", "net"])
        g_ci, n_ci = _day_clustered_bps_ci(
            tdf,
            day_col="day",
            notional_col="notional",
            gross_col="gross",
            net_col="net",
            n_boot=n_boot,
            seed=seed,
        )
        tot_not = float(tdf["notional"].sum()) if not tdf.empty else 0.0
        tot_gross = float(tdf["gross"].sum()) if not tdf.empty else 0.0
        tot_fees = float(tdf["fees"].sum()) if not tdf.empty else 0.0
        tot_slip = float(tdf["slip"].sum()) if not tdf.empty else 0.0
        tot_net = float(tdf["net"].sum()) if not tdf.empty else 0.0
        gross_bps = (tot_gross / tot_not * 10_000.0) if tot_not > 0 else 0.0
        eff_stat_bps = (tot_fees / tot_not * 10_000.0) if tot_not > 0 else sc.statutory_rt_bps
        net_bps = (tot_net / tot_not * 10_000.0) if tot_not > 0 else 0.0
        fold_nets = tdf.groupby("fid")["net"].sum()
        pos_fold_frac = float((fold_nets > 0).sum() / 5.0) if not fold_nets.empty else 0.0
        req_slip, req_slip_text = _req_slippage_per_leg_text(gross_bps, eff_stat_bps)
        verdict = "REJECTED" if (tot_net <= 0.0 or n_ci[0] <= 0.0 or pos_fold_frac < 0.60) else "CANDIDATE"
        reason = (
            f"pre-risk net_bps={net_bps:.2f} (95% CI [{n_ci[0]:.2f}, {n_ci[1]:.2f}]); "
            f"pos_folds={pos_fold_frac:.2f}; req_slip={req_slip_text}"
        )

        print(
            f"[pre-risk {sc.name}] signals={n_signals} trades={len(tdf)} "
            f"gross={gross_bps:+.2f} [{g_ci[0]:+.2f},{g_ci[1]:+.2f}] "
            f"net={net_bps:+.2f} [{n_ci[0]:+.2f},{n_ci[1]:+.2f}] verdict={verdict}",
            flush=True,
        )
        rows.append(
            {
                "scenario": sc.name,
                "description": sc.description,
                "slippage_source": sc.slippage_source,
                "slippage_per_leg_bps": round(sc.slippage_bps_per_leg, 2),
                "explicit_rt_bps": round(sc.statutory_rt_bps, 4),
                "effective_stat_rt_bps": round(eff_stat_bps, 4),
                "breakeven_gross_bps": round(sc.breakeven_bps, 4),
                "signals": n_signals,
                "trades": int(len(tdf)),
                "days": int(tdf["day"].nunique()) if not tdf.empty else 0,
                "gross_pnl_inr": round(tot_gross, 2),
                "gross_bps": round(gross_bps, 2),
                "gross_ci_lo_bps": round(g_ci[0], 2),
                "gross_ci_hi_bps": round(g_ci[1], 2),
                "total_fees_inr": round(tot_fees, 2),
                "total_slippage_inr": round(tot_slip, 2),
                "net_pnl_inr": round(tot_net, 2),
                "net_bps": round(net_bps, 2),
                "net_ci_lo_bps": round(n_ci[0], 2),
                "net_ci_hi_bps": round(n_ci[1], 2),
                "required_slippage_per_leg_bps": req_slip,
                "required_slippage_per_leg_text": req_slip_text,
                "positive_fold_fraction": round(pos_fold_frac, 3),
                "verdict": verdict,
                "reason": reason,
            }
        )
    return n_signals, rows


def run_sensitivity(
    *,
    dataset_path: Path = DEFAULT_DATASET,
    ohlcv_path: Path = DEFAULT_OHLCV,
    output_path: Path = DEFAULT_REPORT,
    workers: int = 5,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    scenarios = _build_scenarios()
    results_by_idx: dict[int, dict[str, Any]] = {}

    with tempfile.TemporaryDirectory(prefix="edge_cost_sens_") as tmp_dir:
        with ProcessPoolExecutor(max_workers=max(1, min(workers, len(scenarios)))) as pool:
            futs = [
                pool.submit(
                    _run_one_scenario,
                    idx,
                    sc,
                    str(dataset_path),
                    str(ohlcv_path),
                    tmp_dir,
                )
                for idx, sc in enumerate(scenarios)
            ]
            for fut in as_completed(futs):
                idx, rec = fut.result()
                results_by_idx[idx] = rec

    gated_rows = [results_by_idx[i] for i in range(len(scenarios))]
    n_signals, prerisk_rows = compute_prerisk_oos_sensitivity(
        dataset_path=dataset_path,
        ohlcv_path=ohlcv_path,
        scenarios=scenarios,
    )

    lines = [
        "# Edge Gate Cost Sensitivity Report (Phase 1 — Navia Cost Profile)",
        "",
        "> **COST-SENSITIVITY CHECK ONLY:** No strategy re-tuning, no signal re-selection, and no new parameters were introduced. "
        "Evaluated on the frozen Phase-8 baseline (`BaselineStrategy_v1.0` / `structure_atr_v1.1`, `DELAY_N_BARS=2`, 5 folds, `advisory_clamped_v1`) "
        f"against `{dataset_path.name}`.",
        "",
        f"- **Generated (UTC):** {datetime.now(timezone.utc).isoformat()}",
        "- **Primary Broker Profile:** `navia_intraday_equity` (Rs 0 brokerage; ~3.5445 bps statutory round trip, `gst_on_ipft=false` pending contract notes)",
        "- **Slippage Fallback Notice:** Fewer than 5 live depth-recorded sessions exist, so scenarios use conservative fallback tiers + explicit legacy 18–30 bps comparisons.",
        "",
        "## Section 1 — Risk-Gated `EdgeGate` Run (RISK-GATED & STATISTICALLY INSUFFICIENT: n = 10 OOS Entries)",
        "",
        "> **STATISTICALLY INSUFFICIENT (`n = 10 < 300`):** This table reproduces the unmodified `EdgeGate` (`HistoricalBacktestEngine`) pipeline under `advisory_clamped_v1`. Treat the net bps here as informational only — see root-cause funnel explanation below and **Section 2** for the full `6,611`-signal pre-risk sensitivity test.",
        "",
        "### Why `EdgeGate` Collapsed from 6,683 Strategy Signals to 10 OOS Entries",
        "",
        "1. **Not fold selection:** All 5 walk-forward OOS folds (`folds=5`, `train_ratio=0.60`, `purge_minutes=60`, `2024-12-18` to `2026-12-08`, `364,536` rows) executed cleanly, generating **`6,683` strategy signals** (`Fold 1: 1,690`, `Fold 2: 686`, `Fold 3: 852`, `Fold 4: 2,063`, `Fold 5: 1,392`), matching the **`6,611` pre-risk valid candidates** in `RESEARCH_CONCLUSION_20261220.md` after skipping `72` end-of-day / invalid-stop signals.",
        "2. **Risk Engine `MAX_GROSS_EXPOSURE = 0.75` veto:** Under `RISK-v1.0` (`risk_per_trade = 0.005` = ₹500 on ₹100k equity), raw stop sizing (`floor(500 / stop_dist)`) with tight 5-min NSE stops (`median 32.2 bps`) yields a median notional of `~₹155k` (`1.55x` equity), exceeding the `0.75` (`₹75,000`) cap. `RiskEngine` therefore rejected **`6,668` signals** with `RiskReasonCode.MAX_GROSS_EXPOSURE` (`reason = \"Maximum gross exposure would be exceeded.\"`) and **`4` signals** with `RiskReasonCode.DUPLICATE_SYMBOL`.",
        "3. **`advisory_clamped_v1` string-match bug in `backtesting/engine.py` (line 366):** Although `EdgeGate` enables `sizing_policy=\"advisory_clamped_v1\"` to clamp notionals down to ₹75,000, `backtesting/engine.py:366` checks the prose `risk.reason` string instead of `risk.reason_code.value` against an out-of-sync tuple (`\"MAX_GROSS_EXPOSURE_EXCEEDED\"`, `\"GROSS_EXPOSURE_LIMIT\"`, etc.) that matches neither `\"Maximum gross exposure would be exceeded.\"` nor `RiskReasonCode.MAX_GROSS_EXPOSURE`. Thus clamping did NOT fire (`non_cap_block = True`), leaving **only the `11` unusually wide-stop signals** (`stop_bps >= 66.7 bps`, where unclamped notional happened to be `<= ₹75k`), which produced **`10` unique `(symbol, entry_time)` entries** (`1` canceled pre-EOD pending fill; `11` closed exit legs due to a `50%` partial TP on `SBIN 2026-02-02`; Fold counts: `4 + 0 + 4 + 2 + 0 = 10`).",
        "",
        "| Scenario | Slip/Leg (bps) | Explicit RT (bps) | Break-Even (bps) | Trades | Gross (bps) [95% CI] | Net (bps) [95% CI] | Req Slip/Leg (Net=0) | Gross PnL (INR) | Fees (INR) | Slippage (INR) | Net PnL (INR) | Pos Fold Frac | Verdict |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for r in gated_rows:
        lines.append(
            f"| `{r['scenario']}` | {r['slippage_per_leg_bps']:.2f} | {r['explicit_rt_bps']:.2f} | "
            f"**{r['breakeven_gross_bps']:.2f}** | {r['trades']} (risk-gated) | "
            f"{r['gross_bps']:+.2f} [{r['gross_ci_lo_bps']:+.2f}, {r['gross_ci_hi_bps']:+.2f}] | "
            f"{r['net_bps']:+.2f} [{r['net_ci_lo_bps']:+.2f}, {r['net_ci_hi_bps']:+.2f}] | "
            f"{r['required_slippage_per_leg_text']} | "
            f"{r['gross_pnl_inr']:.2f} | {r['total_fees_inr']:.2f} | {r['total_slippage_inr']:.2f} | "
            f"{r['net_pnl_inr']:.2f} | {r['positive_fold_fraction']:.2f} | `{r['verdict']}` |"
        )
    lines.extend(["", "### Section 1 Scenario Notes & Required Slippage", ""])
    for r in gated_rows:
        lines.append(
            f"- **`{r['scenario']}`** ({r['description']} — source: `{r['slippage_source']}`): "
            f"`required slippage per leg for net = 0`: **{r['required_slippage_per_leg_text']}** (effective statutory RT={r['effective_stat_rt_bps']:.2f} bps) | Verdict `{r['verdict']}` — {r['reason']}"
        )

    lines.extend(
        [
            "",
            "---",
            "",
            f"## Section 2 — Full Pre-Risk OOS Signal Set (`{n_signals:,}` Signals -> `{prerisk_rows[0]['trades']:,}` `N=2` Trades, 2022–2026)",
            "",
            f"> **UNFILTERED PRE-RISK BENCHMARK:** Evaluates all **`{n_signals:,}` pre-risk OOS signals** across the exact 5 walk-forward folds (`RESEARCH_CONCLUSION_20261220.md` signal set: `BaselineStrategy_v1.0` + `structure_atr_v1.1`). Each signal enters independently at `DELAY_N_BARS=2` (`t+2` open; `234` late-session signals in the last 10m with `t+2` at/after closing bar cannot enter, yielding **`{prerisk_rows[0]['trades']:,}` executable trades** across **`{prerisk_rows[0]['days']}` IST trading days**), sized under `advisory_clamped_v1` (₹75,000 cap on ₹100,000 equity) and managed by exact `HistoricalBacktestEngine` exit semantics (`structure_atr_v1.1` stop, `1.5R` 50%-partial + trailing breakeven, `60m` max hold, EOD exit). 95% confidence intervals use day-clustered bootstrap (`1,000` replicates, `seed=42`).",
            "",
            "| Scenario | Slip/Leg (bps) | Explicit RT (bps) | Break-Even (bps) | Signals | Trades (N=2) | Gross (bps) [95% CI] | Net (bps) [95% CI] | Req Slip/Leg (Net=0) | Gross PnL (INR) | Fees (INR) | Slippage (INR) | Net PnL (INR) | Pos Fold Frac | Verdict |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for r in prerisk_rows:
        lines.append(
            f"| `{r['scenario']}` | {r['slippage_per_leg_bps']:.2f} | {r['explicit_rt_bps']:.2f} | "
            f"**{r['breakeven_gross_bps']:.2f}** | {r['signals']:,} | {r['trades']:,} | "
            f"{r['gross_bps']:+.2f} [{r['gross_ci_lo_bps']:+.2f}, {r['gross_ci_hi_bps']:+.2f}] | "
            f"{r['net_bps']:+.2f} [{r['net_ci_lo_bps']:+.2f}, {r['net_ci_hi_bps']:+.2f}] | "
            f"{r['required_slippage_per_leg_text']} | "
            f"{r['gross_pnl_inr']:.2f} | {r['total_fees_inr']:.2f} | {r['total_slippage_inr']:.2f} | "
            f"{r['net_pnl_inr']:.2f} | {r['positive_fold_fraction']:.2f} | `{r['verdict']}` |"
        )
    lines.extend(["", "### Section 2 Pre-Risk Scenario Summary & Required Slippage", ""])
    for r in prerisk_rows:
        lines.append(
            f"- **`{r['scenario']}`** ({r['description']} — source: `{r['slippage_source']}`): "
            f"gross `{r['gross_bps']:+.2f} bps` (`[{r['gross_ci_lo_bps']:+.2f}, {r['gross_ci_hi_bps']:+.2f}]`), "
            f"net `{r['net_bps']:+.2f} bps` (`[{r['net_ci_lo_bps']:+.2f}, {r['net_ci_hi_bps']:+.2f}]`), "
            f"`required slippage per leg for net = 0`: **{r['required_slippage_per_leg_text']}** | Verdict `{r['verdict']}`"
        )
    lines.append("")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines), encoding="utf-8")
    return gated_rows, prerisk_rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Edge Gate & pre-risk OOS cost-sensitivity under Navia profile")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--ohlcv", default=str(DEFAULT_OHLCV))
    parser.add_argument("--output", default=str(DEFAULT_REPORT))
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args(argv)
    gated_rows, prerisk_rows = run_sensitivity(
        dataset_path=Path(args.dataset),
        ohlcv_path=Path(args.ohlcv),
        output_path=Path(args.output),
        workers=args.workers,
    )
    print(f"Wrote {args.output}:")
    print("  Section 1 (risk-gated EdgeGate, insufficient n):")
    for r in gated_rows:
        print(
            f"    {r['scenario']}: trades={r['trades']} gross={r['gross_bps']:+.2f} "
            f"net={r['net_bps']:+.2f} req_slip={r['required_slippage_per_leg_text']} verdict={r['verdict']}"
        )
    print("  Section 2 (full pre-risk OOS signals):")
    for r in prerisk_rows:
        print(
            f"    {r['scenario']}: signals={r['signals']} trades={r['trades']} gross={r['gross_bps']:+.2f} "
            f"net={r['net_bps']:+.2f} req_slip={r['required_slippage_per_leg_text']} verdict={r['verdict']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
