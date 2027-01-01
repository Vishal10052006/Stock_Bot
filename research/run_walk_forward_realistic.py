"""Phase 4 walk-forward measurement: legacy vs realistic NSE costs & slippage."""

from __future__ import annotations

import argparse
from pathlib import Path
import time

import pandas as pd

from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.metrics import BacktestMetrics, calculate_metrics
from backtesting.walk_forward import evaluate_walk_forward


def _run_wf(
    df: pd.DataFrame,
    *,
    realistic: bool,
    folds: int = 5,
    starting_equity: float = 500_000.0,
) -> tuple[list[tuple[int, BacktestMetrics]], dict[str, float]]:
    def _evaluator(_train: pd.DataFrame, test: pd.DataFrame) -> BacktestMetrics:
        cfg = (
            BacktestConfig.realistic(starting_equity=starting_equity)
            if realistic
            else BacktestConfig(starting_equity=starting_equity)
        )
        res = HistoricalBacktestEngine(config=cfg).run(test)
        return calculate_metrics(res.outcomes)

    report = evaluate_walk_forward(
        df,
        folds=folds,
        train_ratio=0.60,
        purge_minutes=60,
        evaluator=_evaluator,
    )
    fold_rows = [
        (w.fold_id, res)
        for w, res in zip(report.windows, report.results)
        if isinstance(res, BacktestMetrics)
    ]
    return fold_rows, report.summary


def _print_table(
    label: str,
    fold_rows: list[tuple[int, BacktestMetrics]],
    summary: dict[str, float],
) -> None:
    print(f"\n=== {label} ===")
    print(
        "| Fold | Trades | Gross PnL | Fees | Slippage | Net PnL | Win Rate | Expectancy | Profit Factor | Sharpe (sqrt(N)) | Max DD |"
    )
    print(
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"
    )
    tot_trades = 0
    tot_gross = 0.0
    tot_fees = 0.0
    tot_slip = 0.0
    tot_net = 0.0
    for fold_id, m in fold_rows:
        tot_trades += m.trade_count
        tot_gross += m.gross_pnl
        tot_fees += m.total_fees
        tot_slip += m.total_slippage
        tot_net += m.net_pnl
        print(
            f"| {fold_id} | {m.trade_count} | {m.gross_pnl:.2f} | {m.total_fees:.2f} | "
            f"{m.total_slippage:.2f} | {m.net_pnl:.2f} | {m.win_rate:.4f} | "
            f"{m.expectancy:.2f} | {m.profit_factor:.4f} | {m.sharpe_ratio:.4f} | "
            f"{m.maximum_drawdown:.2f} |"
        )
    tot_friction = tot_fees + tot_slip
    drag_pct = (tot_friction / abs(tot_gross) * 100.0) if abs(tot_gross) > 1e-9 else 0.0
    print(
        f"| TOTAL | {tot_trades} | {tot_gross:.2f} | {tot_fees:.2f} | "
        f"{tot_slip:.2f} | {tot_net:.2f} | - | {summary['average_expectancy']:.2f} | "
        f"- | - | {summary['worst_drawdown']:.2f} |"
    )
    print(
        f"Summary: positive_fold_fraction={summary['positive_fold_fraction']:.4f}, "
        f"total_friction={tot_friction:.2f}, friction_vs_abs_gross_pct={drag_pct:.2f}%"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dataset",
        default="data/paper/strategy_ready_20260803_20260915_v2.parquet",
    )
    parser.add_argument("--ohlcv", default=None)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--only-realistic", action="store_true")
    args = parser.parse_args()

    t0 = time.time()
    df = pd.read_parquet(args.dataset)
    if args.ohlcv:
        ohlcv = pd.read_parquet(args.ohlcv, columns=["timestamp", "symbol", "high", "low", "volume"])
        df = df.merge(ohlcv, on=["timestamp", "symbol"], how="left")
    print(
        f"Dataset: {args.dataset} | rows={len(df)} | symbols={df['symbol'].nunique()} | "
        f"range={df['timestamp'].min()} -> {df['timestamp'].max()}"
    )

    if not args.only_realistic:
        legacy_folds, legacy_sum = _run_wf(df, realistic=False, folds=args.folds)
        _print_table("LEGACY (2 bps fee + 5 bps fixed slippage)", legacy_folds, legacy_sum)
    real_folds, real_sum = _run_wf(df, realistic=True, folds=args.folds)
    _print_table("REALISTIC (Upstox NSE Intraday + Dynamic Slippage)", real_folds, real_sum)
    print(f"\nElapsed: {time.time() - t0:.2f}s")


if __name__ == "__main__":
    main()
