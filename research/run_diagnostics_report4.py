"""Report 4 diagnostics: Tasks 2, 3, 5, 7, 8, 9."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import math
import time
from typing import Any

import numpy as np
import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import (
    BacktestConfig,
    FillTimingMode,
    HistoricalBacktestEngine,
)
from backtesting.fills import FillConfig, FillModel
from backtesting.walk_forward import WalkForwardWindow, generate_windows
from ml.labeling.engine import label_candidate
from ml.labeling.models import (
    LabelingConfig,
    TradeCandidate as LabelCandidate,
    TradeDirection,
)
from trading.signals.candidate import build_candidate
from trading.signals.models import CandidateConfig, CandidateDirection
from trading.strategy.engine import StrategyEngine
from trading.strategy.models import StrategyDirection

STRATEGY_PATH = "data/paper/strategy_ready_5m_20220101_20261208.parquet"
OHLCV_PATH = "data/paper/ohlcv_5m_20220101_20261208.parquet"

_G_FOLDS: dict[int, pd.DataFrame] = {}


def _load_merged_dataset() -> pd.DataFrame:
    strat = pd.read_parquet(STRATEGY_PATH)
    ohlcv = pd.read_parquet(
        OHLCV_PATH,
        columns=["timestamp", "symbol", "open", "high", "low", "volume"],
    )
    return strat.merge(ohlcv, on=["timestamp", "symbol"], how="left")


def _init_worker(folds: dict[int, pd.DataFrame]) -> None:
    global _G_FOLDS
    _G_FOLDS = folds


def _run_wf_fold(task: tuple[int, float]) -> dict[str, Any]:
    fold_id, equity = task
    test_df = _G_FOLDS[fold_id]
    cfg = BacktestConfig.realistic(
        starting_equity=equity,
        fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
    )
    res = HistoricalBacktestEngine(config=cfg).run(test_df)

    rej_reasons: Counter[str] = Counter()
    for step in res.steps:
        if step.strategy.direction.value != "NO_TRADE" and step.authorization.status.value != "AUTHORIZED":
            rej_reasons[step.risk.reason] += 1

    entries: dict[tuple[str, pd.Timestamp], dict[str, float]] = {}
    tot_notional = 0.0
    for o in res.outcomes:
        key = (o.symbol, o.entry_time)
        rec = entries.setdefault(key, {"gross": 0.0, "fees": 0.0, "slip": 0.0, "net": 0.0})
        rec["gross"] += float(o.gross_pnl)
        rec["fees"] += float(o.fees)
        rec["slip"] += float(o.slippage_cost)
        rec["net"] += float(o.net_pnl)
        tot_notional += (float(o.entry_price) + float(o.exit_price)) * float(o.quantity)

    return {
        "fold_id": fold_id,
        "equity": equity,
        "entries": len(entries),
        "legs": len(res.outcomes),
        "gross": sum(v["gross"] for v in entries.values()),
        "fees": sum(v["fees"] for v in entries.values()),
        "slippage": sum(v["slip"] for v in entries.values()),
        "net": sum(v["net"] for v in entries.values()),
        "notional_rt": tot_notional,
        "rejections": dict(rej_reasons),
    }


def _clustered_stats(df: pd.DataFrame, col: str) -> dict[str, float]:
    n = len(df)
    if n == 0:
        return {"n": 0, "mean": 0.0, "median": 0.0, "hit_rate": 0.0, "t_stat": 0.0}
    vals = df[col].to_numpy(dtype=float)
    mean = float(np.mean(vals))
    median = float(np.median(vals))
    hit_rate = float(np.mean(vals > 0.0))
    centered = vals - mean
    tmp = pd.DataFrame({"day": df["ist_date"].values, "c": centered})
    day_sums = tmp.groupby("day")["c"].sum().to_numpy(dtype=float)
    d = len(day_sums)
    if d > 1:
        var_mean = (d / (d - 1)) * float(np.sum(day_sums ** 2)) / (n ** 2)
        se = math.sqrt(max(0.0, var_mean))
        t_stat = mean / se if se > 0 else 0.0
    else:
        t_stat = 0.0
    return {"n": int(n), "mean": mean, "median": median, "hit_rate": hit_rate, "t_stat": t_stat}


def _run_signal_studies_fold(fold_id: int) -> dict[str, Any]:
    test_df = _G_FOLDS[fold_id].copy()
    test_df["timestamp"] = pd.to_datetime(test_df["timestamp"], utc=True)
    test_df = test_df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    test_df["ist_ts"] = test_df["timestamp"].dt.tz_convert("Asia/Kolkata")
    test_df["ist_date"] = test_df["ist_ts"].dt.date

    strat_engine = StrategyEngine()
    cost_model = TransactionCostModel(CostConfig.nse_intraday_upstox())
    fill_model = FillModel(FillConfig.nse_intraday())
    cfg_v10 = CandidateConfig()
    cfg_v11 = CandidateConfig.v1_1()
    lbl_cfg = LabelingConfig()

    cost_r_rows: list[dict[str, Any]] = []
    label_rows: list[dict[str, Any]] = []
    delay_rows: list[dict[str, Any]] = []
    limit_rows: list[dict[str, Any]] = []
    exec_rows: list[dict[str, Any]] = []

    for symbol, sym_df in test_df.groupby("symbol", sort=False):
        sym_df = sym_df.reset_index(drop=True)
        for _day, day_df in sym_df.groupby("ist_date", sort=False):
            day_df = day_df.reset_index(drop=True)
            n_bars = len(day_df)
            if n_bars < 2:
                continue
            opens = day_df["open"].to_numpy(dtype=float)
            highs = day_df["high"].to_numpy(dtype=float)
            lows = day_df["low"].to_numpy(dtype=float)
            closes = day_df["close"].to_numpy(dtype=float)
            vols = day_df["volume"].to_numpy(dtype=float)
            timestamps = day_df["timestamp"].tolist()
            ist_times = day_df["ist_ts"].tolist()

            for i in range(n_bars - 1):
                row = day_df.iloc[i]
                ts_i = pd.Timestamp(timestamps[i])
                si = HistoricalBacktestEngine._strategy_input_from_row(
                    row, timestamp=ts_i, symbol=str(symbol)
                )
                decision, _ = strat_engine.decide(si)
                if decision.direction is StrategyDirection.NO_TRADE:
                    continue

                cand_dir = (
                    CandidateDirection.LONG
                    if decision.direction is StrategyDirection.LONG
                    else CandidateDirection.SHORT
                )
                lbl_dir = (
                    TradeDirection.LONG
                    if decision.direction is StrategyDirection.LONG
                    else TradeDirection.SHORT
                )
                sign = 1.0 if cand_dir is CandidateDirection.LONG else -1.0
                ist_t = ist_times[i]
                is_open_hour = (ist_t.hour == 9) or (ist_t.hour == 10 and ist_t.minute < 15)

                # Candidate v1.0 & v1.1
                nxt_row = day_df.iloc[i + 1]
                try:
                    c10 = build_candidate(row, cand_dir, config=cfg_v10)
                    c11 = build_candidate(row, cand_dir, config=cfg_v11, next_bar_row=nxt_row)
                except ValueError:
                    continue

                # Task 5: v1.0 vs v1.1 labels on same-day candles
                lc10 = LabelCandidate(
                    timestamp=c10.timestamp,
                    symbol=c10.symbol,
                    direction=lbl_dir,
                    entry_price=c10.entry_price,
                    stop_price=c10.stop_price,
                )
                lc11 = LabelCandidate(
                    timestamp=c11.timestamp,
                    symbol=c11.symbol,
                    direction=lbl_dir,
                    entry_price=c11.entry_price,
                    stop_price=c11.stop_price,
                    entry_timestamp=c11.entry_timestamp,
                )
                out10 = label_candidate(day_df, lc10, lbl_cfg)
                out11 = label_candidate(day_df, lc11, lbl_cfg)
                label_rows.append(
                    {
                        "fold": fold_id,
                        "v10": out10.label.value,
                        "v11": out11.label.value,
                    }
                )

                # Task 9: Executability at 100k capital, 75k cap
                stop_dist = abs(c10.entry_price - c10.stop_price)
                qty_raw = float(int(500.0 / stop_dist)) if stop_dist > 0 else 0.0
                notional_raw = qty_raw * c10.entry_price
                capped_notional = min(notional_raw, 75_000.0)
                qty_clamped = float(int(capped_notional / c10.entry_price)) if c10.entry_price > 0 else 0.0
                planned_risk = qty_clamped * stop_dist
                exec_rows.append(
                    {
                        "qty_raw": qty_raw,
                        "notional_raw": notional_raw,
                        "notional_to_100k": notional_raw / 100_000.0,
                        "qty_clamped": qty_clamped,
                        "fits_1share": qty_clamped >= 1.0,
                        "planned_risk": planned_risk,
                    }
                )

                # Task 3: Cost-in-R at spec capital (cap 75k)
                spec_qty = max(1.0, qty_clamped)
                spec_notional = spec_qty * c11.entry_price
                buy_fee = cost_model.calculate(price=c11.entry_price, quantity=spec_qty, side="BUY").total
                sell_fee = cost_model.calculate(price=c11.entry_price, quantity=spec_qty, side="SELL").total
                stat_bps = (buy_fee + sell_fee) / spec_notional * 10_000.0

                prev_vol_bps = (
                    (highs[i - 1] - lows[i - 1]) / closes[i - 1] * 10_000.0
                    if i > 0 and closes[i - 1] > 0
                    else 0.0
                )
                nxt_vol = float(vols[i + 1]) if math.isfinite(vols[i + 1]) and vols[i + 1] > 0 else 1.0
                nxt_ts = pd.Timestamp(timestamps[i + 1])
                e_fill = fill_model.fill(
                    price=c11.entry_price,
                    quantity=spec_qty,
                    direction=decision.direction,
                    volatility_bps=prev_vol_bps,
                    bar_volume=nxt_vol,
                    timestamp=nxt_ts,
                )
                exit_dir = StrategyDirection.SHORT if decision.direction is StrategyDirection.LONG else StrategyDirection.LONG
                x_fill = fill_model.fill(
                    price=c11.entry_price,
                    quantity=spec_qty,
                    direction=exit_dir,
                    volatility_bps=prev_vol_bps,
                    bar_volume=nxt_vol,
                    timestamp=nxt_ts,
                )
                slip_bps = float(e_fill.slippage_bps_applied + x_fill.slippage_bps_applied)
                tot_cost_bps = stat_bps + slip_bps
                stop_bps = abs(c11.entry_price - c11.stop_price) / c11.entry_price * 10_000.0
                cost_in_r = tot_cost_bps / stop_bps if stop_bps > 0 else 0.0
                be_hit = (1.0 + cost_in_r) / 2.5
                cost_r_rows.append(
                    {
                        "symbol": str(symbol),
                        "is_open_hour": is_open_hour,
                        "stop_bps": stop_bps,
                        "stat_bps": stat_bps,
                        "slip_bps": slip_bps,
                        "tot_cost_bps": tot_cost_bps,
                        "cost_in_r": cost_in_r,
                        "be_hit": be_hit,
                    }
                )

                # Task 7: Manual-delay event study (N = 1, 2, 3)
                for n_delay in (1, 2, 3):
                    fill_idx = i + n_delay
                    if fill_idx >= n_bars:
                        continue
                    fill_open = opens[fill_idx]
                    if not math.isfinite(fill_open) or fill_open <= 0:
                        continue
                    d_rec: dict[str, Any] = {
                        "ist_date": str(_day),
                        "is_open_hour": is_open_hour,
                        "n_delay": n_delay,
                        "tot_cost_bps": tot_cost_bps,
                    }
                    for h in (3, 6, 12):
                        exit_idx = min(n_bars - 1, fill_idx + h)
                        d_rec[f"ret_{h}"] = sign * (closes[exit_idx] - fill_open) / fill_open * 10_000.0
                    delay_rows.append(d_rec)

                # Task 8: Limit-order fill study (limit = close_i, delay N=1,2,3, valid 2 bars)
                limit_px = closes[i]
                for n_delay in (1, 2, 3):
                    start_idx = i + n_delay
                    end_idx = min(n_bars - 1, start_idx + 1)
                    if start_idx >= n_bars:
                        continue
                    # Check strict (low < limit / high > limit) and touch (low <= limit / high >= limit)
                    for variant, strict in (("STRICT", True), ("TOUCH", False)):
                        filled_idx = None
                        for b in range(start_idx, end_idx + 1):
                            if cand_dir is CandidateDirection.LONG:
                                hit = (lows[b] < limit_px) if strict else (lows[b] <= limit_px)
                            else:
                                hit = (highs[b] > limit_px) if strict else (highs[b] >= limit_px)
                            if hit:
                                filled_idx = b
                                break
                        is_filled = filled_idx is not None
                        ref_idx = filled_idx if filled_idx is not None else start_idx
                        exit_idx = min(n_bars - 1, ref_idx + 6)
                        ref_px = limit_px if is_filled else opens[start_idx]
                        gross_ret = sign * (closes[exit_idx] - ref_px) / ref_px * 10_000.0
                        net_stat = gross_ret - stat_bps
                        limit_rows.append(
                            {
                                "n_delay": n_delay,
                                "variant": variant,
                                "filled": is_filled,
                                "gross_ret_6b": gross_ret,
                                "net_stat_6b": net_stat,
                            }
                        )

    return {
        "fold_id": fold_id,
        "cost_r": cost_r_rows,
        "labels": label_rows,
        "delay": delay_rows,
        "limit": limit_rows,
        "exec": exec_rows,
    }


def main() -> None:
    t0 = time.time()
    df = _load_merged_dataset()
    windows: tuple[WalkForwardWindow, ...] = generate_windows(
        df, folds=5, train_ratio=0.60, purge_minutes=60
    )
    ts = pd.to_datetime(df["timestamp"], utc=True)
    fold_dfs = {
        w.fold_id: df.loc[(ts >= w.test_start) & (ts <= w.test_end)].copy(deep=True)
        for w in windows
    }

    with ProcessPoolExecutor(max_workers=12, initializer=_init_worker, initargs=(fold_dfs,)) as pool:
        wf_futs = [
            pool.submit(_run_wf_fold, (w.fold_id, eq))
            for eq in (100_000.0, 500_000.0)
            for w in windows
        ]
        sig_futs = [pool.submit(_run_signal_studies_fold, w.fold_id) for w in windows]
        wf_res = [f.result() for f in wf_futs]
        sig_res = [f.result() for f in sig_futs]

    # --- TASK 2 ---
    print("=== TASK 2: NEXT_BAR_OPEN WALK-FORWARD (100k vs 500k) ===")
    for eq in (100_000.0, 500_000.0):
        sub = sorted([r for r in wf_res if r["equity"] == eq], key=lambda x: x["fold_id"])
        tot_e = sum(r["entries"] for r in sub)
        tot_l = sum(r["legs"] for r in sub)
        tot_g = sum(r["gross"] for r in sub)
        tot_f = sum(r["fees"] for r in sub)
        tot_s = sum(r["slippage"] for r in sub)
        tot_n = sum(r["net"] for r in sub)
        tot_not = sum(r["notional_rt"] for r in sub)
        rej_all: Counter[str] = Counter()
        for r in sub:
            rej_all.update(r["rejections"])
        eff_rt_bps = ((tot_f + tot_s) / (tot_not / 2.0) * 10_000.0) if tot_not > 0 else 0.0
        eff_stat_bps = (tot_f / (tot_not / 2.0) * 10_000.0) if tot_not > 0 else 0.0
        print(
            f"Equity={eq:,.0f}: entries={tot_e} (legs={tot_l}), gross={tot_g:.2f}, "
            f"fees={tot_f:.2f}, slippage={tot_s:.2f}, net={tot_n:.2f}, "
            f"eff_stat_rt_bps={eff_stat_bps:.2f}, eff_total_rt_bps={eff_rt_bps:.2f}"
        )
        print(f"  Rejections: {dict(rej_all)}")

    # --- TASK 3 ---
    cr_df = pd.DataFrame([row for s in sig_res for row in s["cost_r"]])
    print("\n=== TASK 3: COST-IN-R DIAGNOSTIC (100k spec capital, 75k cap) ===")
    for label, sub in [("OVERALL", cr_df), ("OPEN_HOUR", cr_df[cr_df["is_open_hour"]]), ("REST_OF_DAY", cr_df[~cr_df["is_open_hour"]])]:
        print(f"--- {label} (n={len(sub)}) ---")
        for col in ("stop_bps", "stat_bps", "slip_bps", "tot_cost_bps", "cost_in_r", "be_hit"):
            v = sub[col].to_numpy(dtype=float)
            print(
                f"  {col:12s}: min={v.min():.4f}, p25={np.percentile(v,25):.4f}, "
                f"median={np.median(v):.4f}, p75={np.percentile(v,75):.4f}, max={v.max():.4f}"
            )
    print("--- BY SYMBOL (medians) ---")
    for sym, sub in cr_df.groupby("symbol"):
        print(
            f"  {sym:10s} (n={len(sub):4d}): stop_bps={sub['stop_bps'].median():.2f}, "
            f"stat_bps={sub['stat_bps'].median():.2f}, slip_bps={sub['slip_bps'].median():.2f}, "
            f"cost_in_r={sub['cost_in_r'].median():.4f}, be_hit={sub['be_hit'].median():.4f}"
        )

    # --- TASK 5 ---
    lbl_df = pd.DataFrame([row for s in sig_res for row in s["labels"]])
    print("\n=== TASK 5: LABEL DISTRIBUTIONS v1.0 vs v1.1 ===")
    for fid in sorted(lbl_df["fold"].unique()):
        sub = lbl_df[lbl_df["fold"] == fid]
        c10 = dict(Counter(sub["v10"]))
        c11 = dict(Counter(sub["v11"]))
        print(f"  Fold {fid} (n={len(sub)}): v1.0={c10} | v1.1={c11}")
    c10_all = Counter(lbl_df["v10"])
    c11_all = Counter(lbl_df["v11"])
    n_tot = len(lbl_df)
    print(f"  OVERALL (n={n_tot}):")
    for k in ("LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"):
        print(f"    {k:14s}: v1.0={c10_all[k]:4d} ({c10_all[k]/n_tot:.4f}) | v1.1={c11_all[k]:4d} ({c11_all[k]/n_tot:.4f})")

    # --- TASK 7 ---
    del_df = pd.DataFrame([row for s in sig_res for row in s["delay"]])
    print("\n=== TASK 7: MANUAL-DELAY EVENT STUDY (OPEN of t+N) ===")
    med_cost = float(cr_df["tot_cost_bps"].median())
    print(f"Modeled median round-trip cost (statutory + slippage at 100k/75k cap): {med_cost:.2f} bps")
    for n_delay in (1, 2, 3):
        sub_n = del_df[del_df["n_delay"] == n_delay]
        for grp_lbl, sub in [("OVERALL", sub_n), ("OPEN_HOUR", sub_n[sub_n["is_open_hour"]]), ("REST_OF_DAY", sub_n[~sub_n["is_open_hour"]])]:
            parts = []
            for h in (3, 6, 12):
                st = _clustered_stats(sub, f"ret_{h}")
                parts.append(f"+{h}b: n={st['n']}, mean={st['mean']:.2f}, med={st['median']:.2f}, hit={st['hit_rate']:.3f}, t={st['t_stat']:.2f}")
            print(f"  N={n_delay} ({n_delay*5:2d}m) {grp_lbl:11s}: " + " | ".join(parts))

    # --- TASK 8 ---
    lim_df = pd.DataFrame([row for s in sig_res for row in s["limit"]])
    print("\n=== TASK 8: LIMIT-ORDER FILL STUDY (limit=close_t, valid 2 bars) ===")
    for n_delay in (1, 2, 3):
        for var in ("STRICT", "TOUCH"):
            sub = lim_df[(lim_df["n_delay"] == n_delay) & (lim_df["variant"] == var)]
            f_sub = sub[sub["filled"]]
            m_sub = sub[~sub["filled"]]
            fill_rate = len(f_sub) / len(sub) if len(sub) else 0.0
            print(
                f"  N={n_delay} {var:6s}: fill_rate={fill_rate:.4f} ({len(f_sub)}/{len(sub)}) | "
                f"FILLED net_stat_6b={f_sub['net_stat_6b'].mean():.2f} bps | "
                f"MISSED net_stat_6b={m_sub['net_stat_6b'].mean():.2f} bps"
            )

    # --- TASK 9 ---
    ex_df = pd.DataFrame([row for s in sig_res for row in s["exec"]])
    print("\n=== TASK 9: RECOMMENDATION EXECUTABILITY AUDIT (100k capital, 75k cap) ===")
    print(f"Total pre-risk signals: {len(ex_df)}")
    print(f"Signals with clamped_qty >= 1 share: {int(ex_df['fits_1share'].sum())} / {len(ex_df)} ({ex_df['fits_1share'].mean():.4f})")
    for col in ("qty_raw", "notional_raw", "notional_to_100k", "qty_clamped", "planned_risk"):
        v = ex_df[col].to_numpy(dtype=float)
        print(
            f"  {col:16s}: min={v.min():.2f}, p25={np.percentile(v,25):.2f}, "
            f"median={np.median(v):.2f}, p75={np.percentile(v,75):.2f}, max={v.max():.2f}"
        )

    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
