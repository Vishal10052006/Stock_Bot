"""Continuous validation runner for frozen strategy/policy versions."""

from __future__ import annotations

from datetime import datetime, timezone
import math
from pathlib import Path
from typing import Any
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

from .calendar_check import check_market_data_integrity
from .fingerprint import (
    compute_validation_fingerprint,
    current_git_commit,
    dataset_content_hash,
)
from .models import GateRules, ValidationRun, canonical_strategy_id
from .store import EdgeValidationStore
from monitoring.receipts import ReceiptStore, ReceiptWriter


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

    # Pre-index eligible bars by IST HH:MM slot
    by_slot: dict[str, list[tuple[int, int]]] = {}
    all_eligible: list[tuple[int, int]] = []
    for (_sym, _day), grp in working.groupby(["symbol", "ist_date"], sort=False):
        idxs = grp.index.to_numpy()
        for k in range(len(idxs) - 1):
            pair = (int(idxs[k]), int(idxs[k + 1]))
            all_eligible.append(pair)
            slot = str(working.iloc[pair[1]]["ist_hhmm"])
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
        if key in pnl_cache:
            return pnl_cache[key]
        sig_row = working.iloc[sig_i]
        ent_row = working.iloc[ent_i]
        entry_px = (
            float(ent_row["open"])
            if "open" in ent_row.index and pd.notna(ent_row["open"])
            else float(ent_row["close"])
        )
        atr = float(sig_row.get("atr_14", entry_px * 0.005))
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
        sym = ent_row["symbol"]
        day = ent_row["ist_date"]
        sub = working.iloc[ent_i + 1 : ent_i + 1 + horizon_bars]
        sub = sub[(sub["symbol"] == sym) & (sub["ist_date"] == day)]
        exit_px = float(sub.iloc[-1]["close"]) if not sub.empty else float(ent_row["close"])
        for _, bar in sub.iterrows():
            hi = float(bar.get("high", bar["close"]))
            lo = float(bar.get("low", bar["close"]))
            if is_long:
                if lo <= stop_px:
                    exit_px = stop_px
                    break
                if hi >= target_px:
                    exit_px = target_px
                    break
            else:
                if hi >= stop_px:
                    exit_px = stop_px
                    break
                if lo <= target_px:
                    exit_px = target_px
                    break

        sign = 1.0 if is_long else -1.0
        gross = sign * (exit_px - entry_px) * qty
        ent_dir = StrategyDirection.LONG if is_long else StrategyDirection.SHORT
        ext_dir = StrategyDirection.SHORT if is_long else StrategyDirection.LONG
        ent_vol = float(ent_row["volume"]) if pd.notna(ent_row["volume"]) and ent_row["volume"] > 0 else 100_000.0
        f_in = fill_model.fill(price=entry_px, quantity=qty, direction=ent_dir, bar_volume=ent_vol, timestamp=ent_row["timestamp"])
        f_out = fill_model.fill(price=exit_px, quantity=qty, direction=ext_dir, bar_volume=ent_vol, timestamp=ent_row["timestamp"])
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


def run_validation(
    data: pd.DataFrame,
    *,
    strategy_id: str,
    policy_version: str,
    store: EdgeValidationStore | None = None,
    rules: GateRules | None = None,
    fill_timing_mode: FillTimingMode = FillTimingMode.NEXT_BAR_OPEN,
    fill_delay_bars: int = 0,
    starting_equity: float = 100_000.0,
    folds: int = 3,
    spec_version: str = "1.1",
    force: bool = False,
    allow_internal_gaps: bool = False,
    dataset_hash_override: str | None = None,
    sizing_policy: str | None = None,
    advisory_position_cap_fraction: float = 0.75,
    advisory_max_concurrent_positions: int = 1,
) -> ValidationRun:
    """Run deterministic frozen-policy walk-forward validation and persist to store."""
    if fill_timing_mode is FillTimingMode.SAME_BAR_CLOSE:
        raise ValueError("EdgeValidation runner requires causal NEXT_BAR_OPEN or DELAY_N_BARS")

    strategy_id = canonical_strategy_id(strategy_id)
    rules_obj = rules or GateRules.from_json()
    store_obj = store or EdgeValidationStore()
    receipt_writer = ReceiptWriter(ReceiptStore(runtime_dir=store_obj.runtime_dir))
    run_receipt_id = f"EVRUN-{uuid4().hex[:10]}"

    cost_cfg = CostConfig.nse_intraday_upstox()
    slip_cfg = FillConfig.nse_intraday()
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

    windows = generate_windows(data, folds=folds, train_ratio=0.60, purge_minutes=60)
    all_entries: dict[tuple[str, pd.Timestamp], dict[str, Any]] = {}
    fold_net_pnls: list[float] = []
    oos_frames: list[pd.DataFrame] = []

    for fold_idx, w in enumerate(windows, start=1):
        receipt_writer.progress(
            "backtest_validation",
            run_receipt_id,
            stage=f"walk_forward_fold_{fold_idx}_of_{len(windows)}",
            progress=round(fold_idx / max(1, len(windows)) * 0.85, 3),
            reason=f"Running OOS fold {fold_idx}/{len(windows)}",
        )
        test_df = data.loc[(ts_series >= w.test_start) & (ts_series <= w.test_end)].copy(deep=True)
        oos_frames.append(test_df)
        cfg = BacktestConfig.realistic(
            starting_equity=starting_equity,
            fill_timing_mode=fill_timing_mode,
            fill_delay_bars=fill_delay_bars,
            sizing_policy=sizing_policy,
            advisory_position_cap_fraction=advisory_position_cap_fraction,
            advisory_max_concurrent_positions=advisory_max_concurrent_positions,
        )
        res = HistoricalBacktestEngine(
            config=cfg,
            cost_model=cost_model,
            fill_model=fill_model,
        ).run(test_df)

        fold_net = 0.0
        for o in res.outcomes:
            key = (o.symbol, o.entry_time)
            rec = all_entries.setdefault(
                key,
                {
                    "symbol": o.symbol,
                    "entry_time": o.entry_time,
                    "ist_date": str(o.entry_time.tz_convert("Asia/Kolkata").date()),
                    "direction": o.direction.value,
                    "gross_pnl": 0.0,
                    "fees": 0.0,
                    "slippage": 0.0,
                    "net_pnl": 0.0,
                },
            )
            rec["gross_pnl"] += float(o.gross_pnl)
            rec["fees"] += float(o.fees)
            rec["slippage"] += float(o.slippage_cost)
            rec["net_pnl"] += float(o.net_pnl)
            fold_net += float(o.net_pnl)
        fold_net_pnls.append(fold_net)

    entry_df = pd.DataFrame(list(all_entries.values()))
    n_entries = len(entry_df)
    oos_all = pd.concat(oos_frames, ignore_index=True) if oos_frames else data.iloc[0:0]
    oos_days = int(
        pd.to_datetime(oos_all["timestamp"], utc=True)
        .dt.tz_convert("Asia/Kolkata")
        .dt.date.nunique()
    ) if not oos_all.empty else 0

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
        starting_equity=starting_equity,
    )
    null_exp = float(null_res["null_mean"])
    null_status = str(null_res["null_status"])
    beats_null = null_status == "beats_null"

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
    )
    store_obj.append(run, outcomes_df=entry_df if not entry_df.empty else None)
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
