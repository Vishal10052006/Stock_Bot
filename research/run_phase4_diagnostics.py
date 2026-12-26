"""Tasks 3, 4, 5, 6: Signal funnel, slippage sensitivity matrix, full OOS ledger, and volume-merge check."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import replace
import time
from typing import Any

import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import (
    BacktestConfig,
    FillTimingMode,
    HistoricalBacktestEngine,
)
from backtesting.fills import FillConfig, FillModel
from backtesting.metrics import BacktestMetrics, calculate_metrics
from backtesting.walk_forward import WalkForwardWindow, generate_windows

STRATEGY_PATH = "data/paper/strategy_ready_5m_20220101_20261208.parquet"
OHLCV_PATH = "data/paper/ohlcv_5m_20220101_20261208.parquet"

_G_FOLDS: dict[int, pd.DataFrame] = {}


def _load_merged_dataset() -> tuple[pd.DataFrame, dict[str, Any]]:
    strat = pd.read_parquet(STRATEGY_PATH)
    ohlcv = pd.read_parquet(
        OHLCV_PATH,
        columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"],
    )
    merged = strat.merge(
        ohlcv,
        on=["timestamp", "symbol"],
        how="left",
        suffixes=("", "_ohlcv"),
    )
    close_diff = float((merged["close"] - merged["close_ohlcv"]).abs().max())
    stats = {
        "strat_rows": len(strat),
        "ohlcv_rows": len(ohlcv),
        "merged_rows": len(merged),
        "strat_min": str(strat["timestamp"].min()),
        "strat_max": str(strat["timestamp"].max()),
        "ohlcv_min": str(ohlcv["timestamp"].min()),
        "ohlcv_max": str(ohlcv["timestamp"].max()),
        "missing_volume": int(merged["volume"].isna().sum()),
        "zero_volume": int((merged["volume"] <= 0).sum()),
        "max_close_diff": close_diff,
    }
    merged = merged.drop(columns=["close_ohlcv"])
    return merged, stats


def _init_worker(folds: dict[int, pd.DataFrame]) -> None:
    global _G_FOLDS
    _G_FOLDS = folds


def _scaled_fill_config(scale: float) -> FillConfig:
    base = FillConfig.nse_intraday()
    return replace(
        base,
        base_bps=base.base_bps * scale,
        k_vol=base.k_vol * scale,
        k_size=base.k_size * scale,
        min_bps=base.min_bps * scale,
        max_bps=base.max_bps * scale,
    )


def _infer_exit_reason(
    outcome: Any,
    test_df: pd.DataFrame,
    max_holding_minutes: float = 60.0,
) -> str:
    if outcome.holding_minutes >= max_holding_minutes - 1e-9:
        return "MAX_HOLDING_EXPIRY"
    ist_exit = outcome.exit_time.tz_convert("Asia/Kolkata")
    if ist_exit.hour == 15 and ist_exit.minute >= 20:
        return "SESSION_END_FLATTEN"
    if outcome.net_pnl > 0 or outcome.gross_pnl > 0:
        return "TARGET_OR_SIGNAL"
    return "STOP_OR_END"


def _run_one_fold(task: tuple[int, str, float, FillTimingMode, int]) -> dict[str, Any]:
    fold_id, mode_label, slip_scale, timing_mode, delay_bars = task
    test_df = _G_FOLDS[fold_id]
    cfg = BacktestConfig.realistic(
        starting_equity=500_000.0,
        fill_timing_mode=timing_mode,
        fill_delay_bars=delay_bars,
    )
    fill_model = FillModel(_scaled_fill_config(slip_scale))
    cost_model = TransactionCostModel(CostConfig.nse_intraday_upstox())
    res = HistoricalBacktestEngine(
        config=cfg,
        cost_model=cost_model,
        fill_model=fill_model,
    ).run(test_df)
    metrics: BacktestMetrics = calculate_metrics(res.outcomes)

    signals = 0
    risk_approvals = 0
    risk_rejections: Counter[str] = Counter()
    fills = 0
    rejected_zero_vol = 0
    unfilled_cap_orders = 0
    unfilled_cap_qty = 0.0

    for step in res.steps:
        if step.strategy.direction.value != "NO_TRADE":
            signals += 1
            if step.authorization.status.value == "AUTHORIZED":
                risk_approvals += 1
            else:
                risk_rejections[step.risk.reason] += 1
        if step.order is not None:
            if step.order.status.value == "FILLED":
                fills += 1
                if step.order.unfilled_quantity > 0:
                    unfilled_cap_orders += 1
                    unfilled_cap_qty += float(step.order.unfilled_quantity)
            else:
                if "volume" in step.order.reason.lower():
                    rejected_zero_vol += 1

    ledger = []
    for o in res.outcomes:
        ledger.append(
            {
                "fold": fold_id,
                "symbol": o.symbol,
                "entry_time": o.entry_time.isoformat(),
                "exit_time": o.exit_time.isoformat(),
                "side": o.direction.value,
                "qty": float(o.quantity),
                "entry_price": float(o.entry_price),
                "exit_price": float(o.exit_price),
                "gross_pnl": float(o.gross_pnl),
                "fees": float(o.fees),
                "slippage": float(o.slippage_cost),
                "net_pnl": float(o.net_pnl),
                "exit_reason": _infer_exit_reason(o, test_df),
            }
        )

    return {
        "fold_id": fold_id,
        "mode_label": mode_label,
        "slip_scale": slip_scale,
        "metrics": {
            "trade_count": metrics.trade_count,
            "gross_pnl": metrics.gross_pnl,
            "total_fees": metrics.total_fees,
            "total_slippage": metrics.total_slippage,
            "net_pnl": metrics.net_pnl,
        },
        "funnel": {
            "bars": len(test_df),
            "signals": signals,
            "risk_approvals": risk_approvals,
            "risk_rejections": dict(risk_rejections),
            "fills": fills,
            "rejected_zero_vol": rejected_zero_vol,
            "unfilled_cap_orders": unfilled_cap_orders,
            "unfilled_cap_qty": unfilled_cap_qty,
        },
        "ledger": ledger,
    }


def main() -> None:
    t0 = time.time()
    df, merge_stats = _load_merged_dataset()
    print("=== TASK 6: VOLUME MERGE VERIFICATION ===")
    for k, v in merge_stats.items():
        print(f"  {k}: {v}")

    windows: tuple[WalkForwardWindow, ...] = generate_windows(
        df,
        folds=5,
        train_ratio=0.60,
        purge_minutes=60,
    )
    ts = pd.to_datetime(df["timestamp"], utc=True)
    fold_dfs: dict[int, pd.DataFrame] = {}
    for w in windows:
        mask = (ts >= w.test_start) & (ts <= w.test_end)
        fold_dfs[w.fold_id] = df.loc[mask].copy(deep=True)

    modes = [
        ("SAME_BAR_CLOSE", FillTimingMode.SAME_BAR_CLOSE, 0),
        ("NEXT_BAR_OPEN", FillTimingMode.NEXT_BAR_OPEN, 0),
        ("DELAY_2_BARS", FillTimingMode.DELAY_N_BARS, 2),
    ]
    scales = [0.5, 1.0, 1.5, 2.0]
    tasks = [
        (w.fold_id, label, scale, mode, delay)
        for label, mode, delay in modes
        for scale in scales
        for w in windows
    ]

    results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=8, initializer=_init_worker, initargs=(fold_dfs,)) as pool:
        futures = [pool.submit(_run_one_fold, t) for t in tasks]
        for fut in as_completed(futures):
            results.append(fut.result())

    # Sort deterministically
    results.sort(key=lambda r: (r["mode_label"], r["slip_scale"], r["fold_id"]))

    print("\n=== TASK 3: SIGNAL FUNNEL DIAGNOSTIC (1.0x slippage, SAME_BAR_CLOSE) ===")
    print("| Fold | Bars | Signals | Risk Approved | Risk Rejected | Fills | Zero-Vol Rejected | Cap-Unfilled Orders | Rejection Reasons |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for r in results:
        if r["mode_label"] == "SAME_BAR_CLOSE" and r["slip_scale"] == 1.0:
            f = r["funnel"]
            rej_total = sum(f["risk_rejections"].values())
            print(
                f"| {r['fold_id']} | {f['bars']} | {f['signals']} | {f['risk_approvals']} | "
                f"{rej_total} | {f['fills']} | {f['rejected_zero_vol']} | "
                f"{f['unfilled_cap_orders']} ({f['unfilled_cap_qty']:.1f}) | {f['risk_rejections']} |"
            )

    print("\n=== TASK 4: SLIPPAGE SENSITIVITY MATRIX ===")
    print("| Fill Mode | Slip Scale | Fold | Trades | Gross PnL | Fees | Slippage | Net PnL |")
    print("| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |")
    for label, _, _ in modes:
        for scale in scales:
            sub = [r for r in results if r["mode_label"] == label and r["slip_scale"] == scale]
            tot_t = sum(r["metrics"]["trade_count"] for r in sub)
            tot_g = sum(r["metrics"]["gross_pnl"] for r in sub)
            tot_f = sum(r["metrics"]["total_fees"] for r in sub)
            tot_s = sum(r["metrics"]["total_slippage"] for r in sub)
            tot_n = sum(r["metrics"]["net_pnl"] for r in sub)
            for r in sub:
                m = r["metrics"]
                print(
                    f"| {label} | {scale:.1f}x | {r['fold_id']} | {m['trade_count']} | "
                    f"{m['gross_pnl']:.2f} | {m['total_fees']:.2f} | {m['total_slippage']:.2f} | {m['net_pnl']:.2f} |"
                )
            print(
                f"| {label} | {scale:.1f}x | **TOTAL** | **{tot_t}** | **{tot_g:.2f}** | "
                f"**{tot_f:.2f}** | **{tot_s:.2f}** | **{tot_n:.2f}** |"
            )

    print("\n=== TASK 5: FULL OOS TRADE LEDGER (1.0x slippage, SAME_BAR_CLOSE) ===")
    print("| Fold | Symbol | Entry Time | Exit Time | Side | Qty | Entry Px | Exit Px | Gross | Fees | Slippage | Net | Exit Reason |")
    print("| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for r in results:
        if r["mode_label"] == "SAME_BAR_CLOSE" and r["slip_scale"] == 1.0:
            for t in r["ledger"]:
                print(
                    f"| {t['fold']} | {t['symbol']} | {t['entry_time']} | {t['exit_time']} | "
                    f"{t['side']} | {t['qty']:.1f} | {t['entry_price']:.4f} | {t['exit_price']:.4f} | "
                    f"{t['gross_pnl']:.2f} | {t['fees']:.2f} | {t['slippage']:.2f} | {t['net_pnl']:.2f} | {t['exit_reason']} |"
                )

    print("\n=== TASK 5B: FULL OOS TRADE LEDGER (1.0x slippage, NEXT_BAR_OPEN) ===")
    print("| Fold | Symbol | Entry Time | Exit Time | Side | Qty | Entry Px | Exit Px | Gross | Fees | Slippage | Net | Exit Reason |")
    print("| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for r in results:
        if r["mode_label"] == "NEXT_BAR_OPEN" and r["slip_scale"] == 1.0:
            for t in r["ledger"]:
                print(
                    f"| {t['fold']} | {t['symbol']} | {t['entry_time']} | {t['exit_time']} | "
                    f"{t['side']} | {t['qty']:.1f} | {t['entry_price']:.4f} | {t['exit_price']:.4f} | "
                    f"{t['gross_pnl']:.2f} | {t['fees']:.2f} | {t['slippage']:.2f} | {t['net_pnl']:.2f} | {t['exit_reason']} |"
                )

    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
