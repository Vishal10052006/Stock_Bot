"""Diagnostics for Report 3:
- Task 2: Gate diagnostic on 2022-2026 5m OOS folds (NEXT_BAR_OPEN, 1.0x slippage)
- Task 3: Signal event study (+1, +3, +6, +12 bars from next-bar open, day-clustered SEs)
- Task 4: Phase 4 results counting ENTRIES (not partial-exit legs) as trades
"""

from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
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
from trading.risk.engine import RiskConfig, RiskEngine
from trading.risk.pipeline import evaluate_strategy_candidate_risk
from trading.strategy.engine import StrategyEngine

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


def _run_gate_diagnostic_fold(fold_id: int) -> dict[str, Any]:
    test_df = _G_FOLDS[fold_id]
    cfg = BacktestConfig.realistic(
        starting_equity=500_000.0,
        fill_timing_mode=FillTimingMode.NEXT_BAR_OPEN,
    )
    engine = HistoricalBacktestEngine(config=cfg)
    # Shadow RiskEngine with uncapped gross exposure to observe exact proposed_qty
    shadow_risk = RiskEngine(
        config=RiskConfig(
            target_multiple_r=cfg.target_reward_risk,
            quantity_step=cfg.quantity_step,
            max_gross_exposure=1.0,
        )
    )
    shadow_risk_unbounded = RiskEngine(
        config=RiskConfig(
            target_multiple_r=cfg.target_reward_risk,
            quantity_step=cfg.quantity_step,
            max_gross_exposure=1.0,
            allow_resize=True,
        )
    )
    del shadow_risk, shadow_risk_unbounded

    working = engine._prepare_rows(test_df, require_positive_volume=False)
    session_end_rows = engine._session_end_rows(working)
    final_timestamp = working["timestamp"].max()

    rejected_records: list[dict[str, Any]] = []
    # Run standard engine AND intercept portfolio state by replaying with a hook
    # Actually, let's subclass or run step-by-step? Running engine.run() gives us
    # exact steps; to get exact equity & open_gross_exposure at each step, we
    # monkey-patch engine._portfolio_state on this local instance (read-only observer).
    orig_portfolio_state = engine._portfolio_state
    observed_states: list[tuple[pd.Timestamp, str, dict[str, object], pd.Series]] = []

    def _wrapped_portfolio_state(*, timestamp: pd.Timestamp, symbol: str) -> dict[str, object]:
        st = orig_portfolio_state(timestamp=timestamp, symbol=symbol)
        observed_states.append((timestamp, symbol, dict(st), pd.Series(dtype=float)))
        return st

    engine._portfolio_state = _wrapped_portfolio_state  # type: ignore[method-assign]
    res = engine.run(test_df)

    # Map (timestamp, symbol) -> row for proposed_qty calculation
    working_idx = working.set_index(["timestamp", "symbol"], drop=False)
    uncapped_risk = RiskEngine(
        config=RiskConfig(
            target_multiple_r=cfg.target_reward_risk,
            quantity_step=cfg.quantity_step,
            max_gross_exposure=1.0,
            allow_resize=True,
        )
    )

    for step, (_ts, _sym, st, _) in zip(res.steps, observed_states):
        if step.strategy.direction.value == "NO_TRADE":
            continue
        if step.authorization.status.value == "AUTHORIZED":
            continue
        row = working_idx.loc[(step.timestamp, step.symbol)]
        equity = float(st["equity"])
        open_gross = float(st["gross_exposure"])
        rem_cap = max(0.0, 0.75 * equity - open_gross)

        # Compute exact uncapped proposed quantity using candidate + risk_per_trade
        # Evaluate with allow_resize=True & max_gross_exposure=1.0 only gives clamped to 100%,
        # so compute exact risk_budget / stop_distance:
        from trading.strategy.candidate_adapter import build_candidate_from_strategy
        cand = build_candidate_from_strategy(
            step.strategy,
            row,
            config=cfg.candidate_config,
        )
        if cand is not None and abs(cand.entry_price - cand.stop_price) > 0:
            stop_dist = abs(cand.entry_price - cand.stop_price)
            risk_budget = equity * 0.005
            proposed_qty = float(int((risk_budget / stop_dist) / cfg.quantity_step) * cfg.quantity_step)
            proposed_notional = proposed_qty * float(cand.entry_price)
            entry_px = float(cand.entry_price)
        else:
            proposed_qty = 0.0
            proposed_notional = 0.0
            entry_px = float(step.price)

        clamped_qty = float(int((rem_cap / entry_px) / cfg.quantity_step) * cfg.quantity_step) if entry_px > 0 else 0.0
        would_fit = (clamped_qty >= 1.0) and (int(st["open_positions"]) == 0 or not bool(st["symbol_already_open"]))

        rejected_records.append(
            {
                "fold": fold_id,
                "symbol": step.symbol,
                "timestamp": step.timestamp.isoformat(),
                "proposed_qty": proposed_qty,
                "proposed_notional": proposed_notional,
                "equity": equity,
                "open_gross_exposure": open_gross,
                "open_positions": int(st["open_positions"]),
                "remaining_capacity": rem_cap,
                "notional_to_equity": proposed_notional / equity if equity > 0 else 0.0,
                "would_fit_if_clamped": would_fit,
                "rejection_reason": step.risk.reason,
            }
        )

    del uncapped_risk, session_end_rows, final_timestamp
    return {
        "fold_id": fold_id,
        "rejected": rejected_records,
    }


def _run_event_study_fold(fold_id: int) -> list[dict[str, Any]]:
    test_df = _G_FOLDS[fold_id].copy()
    test_df["timestamp"] = pd.to_datetime(test_df["timestamp"], utc=True)
    test_df = test_df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    test_df["ist_ts"] = test_df["timestamp"].dt.tz_convert("Asia/Kolkata")
    test_df["ist_date"] = test_df["ist_ts"].dt.date

    strat_engine = StrategyEngine()
    records: list[dict[str, Any]] = []

    for symbol, sym_df in test_df.groupby("symbol", sort=False):
        sym_df = sym_df.reset_index(drop=True)
        for _day, day_df in sym_df.groupby("ist_date", sort=False):
            day_df = day_df.reset_index(drop=True)
            n_bars = len(day_df)
            if n_bars < 2:
                continue
            opens = day_df["open"].to_numpy(dtype=float)
            closes = day_df["close"].to_numpy(dtype=float)
            timestamps = day_df["timestamp"].tolist()
            ist_times = day_df["ist_ts"].tolist()

            for i in range(n_bars - 1):
                row = day_df.iloc[i]
                si = HistoricalBacktestEngine._strategy_input_from_row(
                    row,
                    timestamp=pd.Timestamp(timestamps[i]),
                    symbol=str(symbol),
                )
                decision, _ = strat_engine.decide(si)
                if decision.direction.value == "NO_TRADE":
                    continue
                entry_open = opens[i + 1]
                if not math.isfinite(entry_open) or entry_open <= 0:
                    continue
                sign = 1.0 if decision.direction.value == "LONG" else -1.0

                rets = {}
                for h in (1, 3, 6, 12):
                    exit_idx = min(n_bars - 1, i + h)
                    exit_close = closes[exit_idx]
                    rets[f"ret_{h}"] = sign * (exit_close - entry_open) / entry_open * 10_000.0

                ist_t = ist_times[i]
                is_open_hour = (ist_t.hour == 9) or (ist_t.hour == 10 and ist_t.minute < 15)
                records.append(
                    {
                        "fold": fold_id,
                        "symbol": str(symbol),
                        "ist_date": str(_day),
                        "is_open_hour": bool(is_open_hour),
                        "direction": decision.direction.value,
                        "entry_open": float(entry_open),
                        **rets,
                    }
                )
    return records


def _clustered_stats(df: pd.DataFrame, col: str) -> dict[str, float]:
    n = len(df)
    if n == 0:
        return {"n": 0, "mean": 0.0, "median": 0.0, "hit_rate": 0.0, "std": 0.0, "t_stat": 0.0}
    vals = df[col].to_numpy(dtype=float)
    mean = float(np.mean(vals))
    median = float(np.median(vals))
    hit_rate = float(np.mean(vals > 0.0))
    std = float(np.std(vals, ddof=1)) if n > 1 else 0.0

    # Cluster SE by trading day (ist_date)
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
    return {
        "n": int(n),
        "mean": mean,
        "median": median,
        "hit_rate": hit_rate,
        "std": std,
        "t_stat": t_stat,
    }


def _count_entry_trades_fold(task: tuple[int, str, bool, FillTimingMode, int]) -> dict[str, Any]:
    fold_id, label, realistic, timing_mode, delay_bars = task
    test_df = _G_FOLDS[fold_id]
    cfg = (
        BacktestConfig.realistic(
            starting_equity=500_000.0,
            fill_timing_mode=timing_mode,
            fill_delay_bars=delay_bars,
        )
        if realistic
        else BacktestConfig(
            starting_equity=500_000.0,
            fill_timing_mode=timing_mode,
            fill_delay_bars=delay_bars,
        )
    )
    run_df = test_df if realistic else test_df.drop(columns=["volume"], errors="ignore")
    res = HistoricalBacktestEngine(config=cfg).run(run_df)
    # Group outcomes by (symbol, entry_time) to count ENTRIES rather than partial-exit legs
    entries: dict[tuple[str, pd.Timestamp], dict[str, float]] = {}
    for o in res.outcomes:
        key = (o.symbol, o.entry_time)
        rec = entries.setdefault(
            key,
            {"gross": 0.0, "fees": 0.0, "slippage": 0.0, "net": 0.0},
        )
        rec["gross"] += float(o.gross_pnl)
        rec["fees"] += float(o.fees)
        rec["slippage"] += float(o.slippage_cost)
        rec["net"] += float(o.net_pnl)

    n_entries = len(entries)
    n_legs = len(res.outcomes)
    wins = sum(1 for v in entries.values() if v["net"] > 0)
    tot_gross = sum(v["gross"] for v in entries.values())
    tot_fees = sum(v["fees"] for v in entries.values())
    tot_slip = sum(v["slippage"] for v in entries.values())
    tot_net = sum(v["net"] for v in entries.values())
    notionals = [float(o.entry_price) * float(o.quantity) for o in res.outcomes]

    return {
        "label": label,
        "fold_id": fold_id,
        "entries": n_entries,
        "legs": n_legs,
        "wins": wins,
        "gross": tot_gross,
        "fees": tot_fees,
        "slippage": tot_slip,
        "net": tot_net,
        "notionals": notionals,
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
        gate_futs = [pool.submit(_run_gate_diagnostic_fold, w.fold_id) for w in windows]
        ev_futs = [pool.submit(_run_event_study_fold, w.fold_id) for w in windows]
        entry_configs = [
            ("LEGACY_SAME_BAR_CLOSE", False, FillTimingMode.SAME_BAR_CLOSE, 0),
            ("REALISTIC_SAME_BAR_CLOSE", True, FillTimingMode.SAME_BAR_CLOSE, 0),
            ("REALISTIC_NEXT_BAR_OPEN", True, FillTimingMode.NEXT_BAR_OPEN, 0),
            ("REALISTIC_DELAY_2_BARS", True, FillTimingMode.DELAY_N_BARS, 2),
        ]
        entry_futs = [
            pool.submit(_count_entry_trades_fold, (w.fold_id, lbl, r, m, d))
            for lbl, r, m, d in entry_configs
            for w in windows
        ]

        gate_res = [f.result() for f in gate_futs]
        ev_rows = [row for f in ev_futs for row in f.result()]
        entry_res = [f.result() for f in entry_futs]

    # --- TASK 2 OUTPUT ---
    all_rej = [rec for g in sorted(gate_res, key=lambda x: x["fold_id"]) for rec in g["rejected"]]
    rej_df = pd.DataFrame(all_rej)
    print("=== TASK 2: GATE DIAGNOSTIC (2022-2026 OOS, NEXT_BAR_OPEN, 1.0x) ===")
    print(f"Total rejected signals: {len(rej_df)}")
    print(f"Rejections by reason: {dict(Counter(rej_df['rejection_reason']))}")
    no_open = int((rej_df["open_positions"] == 0).sum())
    print(f"Rejections with NO open position (open_positions == 0): {no_open} / {len(rej_df)}")
    would_fit = int(rej_df["would_fit_if_clamped"].sum())
    print(f"Signals that would fit if qty clamped to remaining 75% capacity: {would_fit} / {len(rej_df)}")
    ratios = rej_df["notional_to_equity"].to_numpy(dtype=float)
    print(
        "proposed_notional / equity distribution: "
        f"min={ratios.min():.4f}, p10={np.percentile(ratios, 10):.4f}, "
        f"p25={np.percentile(ratios, 25):.4f}, median={np.median(ratios):.4f}, "
        f"p75={np.percentile(ratios, 75):.4f}, p90={np.percentile(ratios, 90):.4f}, "
        f"max={ratios.max():.4f}"
    )
    print("\nSample 10 rejected records:")
    print(rej_df.head(10).to_string(index=False))

    # --- TASK 3 OUTPUT ---
    ev_df = pd.DataFrame(ev_rows)
    print("\n=== TASK 3: SIGNAL EVENT STUDY (OOS PRE-RISK, NEXT-BAR OPEN) ===")
    print("--- Overall ---")
    for h in (1, 3, 6, 12):
        st = _clustered_stats(ev_df, f"ret_{h}")
        print(f"  +{h:2d} bars: n={st['n']}, mean={st['mean']:.3f} bps, median={st['median']:.3f} bps, hit={st['hit_rate']:.4f}, std={st['std']:.3f}, t_clust={st['t_stat']:.3f}")

    print("\n--- By Fold ---")
    for fid in sorted(ev_df["fold"].unique()):
        sub = ev_df[ev_df["fold"] == fid]
        line = f"  Fold {fid} (n={len(sub)}): "
        parts = []
        for h in (1, 3, 6, 12):
            st = _clustered_stats(sub, f"ret_{h}")
            parts.append(f"+{h}b={st['mean']:.2f} (t={st['t_stat']:.2f}, hit={st['hit_rate']:.3f})")
        print(line + " | ".join(parts))

    print("\n--- By Time of Day (Open Hour 09:15-10:15 IST vs Rest) ---")
    for flag, lbl in ((True, "OPEN_HOUR"), (False, "REST_OF_DAY")):
        sub = ev_df[ev_df["is_open_hour"] == flag]
        for h in (1, 3, 6, 12):
            st = _clustered_stats(sub, f"ret_{h}")
            print(f"  {lbl:11s} +{h:2d}b: n={st['n']}, mean={st['mean']:.3f}, median={st['median']:.3f}, hit={st['hit_rate']:.4f}, std={st['std']:.3f}, t_clust={st['t_stat']:.3f}")

    print("\n--- By Symbol ---")
    for sym in sorted(ev_df["symbol"].unique()):
        sub = ev_df[ev_df["symbol"] == sym]
        parts = []
        for h in (1, 3, 6, 12):
            st = _clustered_stats(sub, f"ret_{h}")
            parts.append(f"+{h}b={st['mean']:.2f} (t={st['t_stat']:.2f})")
        print(f"  {sym:10s} (n={len(sub):4d}): " + " | ".join(parts))

    # --- TASK 4 OUTPUT ---
    print("\n=== TASK 4: PHASE 4 RESULTS COUNTING ENTRIES (NOT PARTIAL-EXIT LEGS) ===")
    all_notionals = [n for e in entry_res if e["label"] == "REALISTIC_NEXT_BAR_OPEN" for n in e["notionals"]]
    median_notional = float(np.median(all_notionals)) if all_notionals else 350_000.0
    cost_model = TransactionCostModel(CostConfig.nse_intraday_upstox())
    # Estimate round-trip statutory cost bps at median notional (using price=1000, qty=median_notional/1000)
    est_qty = max(1.0, round(median_notional / 1000.0))
    buy_c = cost_model.calculate(price=1000.0, quantity=est_qty, side="BUY").total
    sell_c = cost_model.calculate(price=1000.0, quantity=est_qty, side="SELL").total
    rt_cost_bps = (buy_c + sell_c) / (1000.0 * est_qty) * 10_000.0
    print(f"Median trade notional (REALISTIC_NEXT_BAR_OPEN): Rs {median_notional:,.2f} -> est. round-trip statutory cost = {rt_cost_bps:.2f} bps (excl. slippage)")

    for lbl, _, _, _ in entry_configs:
        sub = sorted([e for e in entry_res if e["label"] == lbl], key=lambda x: x["fold_id"])
        tot_e = sum(x["entries"] for x in sub)
        tot_l = sum(x["legs"] for x in sub)
        tot_w = sum(x["wins"] for x in sub)
        tot_g = sum(x["gross"] for x in sub)
        tot_f = sum(x["fees"] for x in sub)
        tot_s = sum(x["slippage"] for x in sub)
        tot_n = sum(x["net"] for x in sub)
        win_rate = (tot_w / tot_e) if tot_e else 0.0
        exp_per_entry = (tot_n / tot_e) if tot_e else 0.0
        print(f"\n--- {lbl} ---")
        for x in sub:
            print(f"  Fold {x['fold_id']}: entries={x['entries']} (legs={x['legs']}), wins={x['wins']}, gross={x['gross']:.2f}, fees={x['fees']:.2f}, slip={x['slippage']:.2f}, net={x['net']:.2f}")
        print(f"  TOTAL: entries={tot_e} (legs={tot_l}), win_rate={win_rate:.4f}, expectancy/entry={exp_per_entry:.2f}, gross={tot_g:.2f}, fees={tot_f:.2f}, slip={tot_s:.2f}, net={tot_n:.2f}")

    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
