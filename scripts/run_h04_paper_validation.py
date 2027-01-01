#!/usr/bin/env python3
"""Run H04 Controlled Paper-Trading Validation on Historical Parquet Dataset.

Evaluates the end-to-end trading pipeline using chronological replay and
simulated paper execution across 10 liquid symbols.

Usage:
    .venv/bin/python scripts/run_h04_paper_validation.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import sys

# Ensure repository root is on sys.path
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd

from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.metrics import calculate_metrics, BacktestMetrics


DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")
BENCHMARK_PATH = Path("data/research_archive/nifty50_5min_20260803_20260915.parquet")
OUTPUT_DIR = Path("paper/sessions/H04_VALIDATION")


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_benchmark_metrics(benchmark_df: pd.DataFrame, start_ts: pd.Timestamp, end_ts: pd.Timestamp) -> dict[str, float]:
    df = benchmark_df[(benchmark_df["timestamp"] >= start_ts) & (benchmark_df["timestamp"] <= end_ts)].sort_values("timestamp")
    if df.empty:
        return {"return_pct": 0.0, "start_close": 0.0, "end_close": 0.0}
    start_close = float(df["close"].iloc[0])
    end_close = float(df["close"].iloc[-1])
    ret_pct = ((end_close - start_close) / start_close) * 100.0

    # Max drawdown of benchmark
    closes = df["close"].values
    running_max = pd.Series(closes).cummax()
    drawdowns = (pd.Series(closes) - running_max) / running_max
    max_dd_pct = float(abs(drawdowns.min())) * 100.0

    return {
        "start_close": start_close,
        "end_close": end_close,
        "return_pct": ret_pct,
        "max_drawdown_pct": max_dd_pct,
    }


def run_partition(name: str, df: pd.DataFrame, initial_equity: float = 500_000.0) -> dict[str, object]:
    engine = HistoricalBacktestEngine(
        config=BacktestConfig(
            starting_equity=initial_equity,
            risk_enabled=True,
        )
    )
    result = engine.run(df)
    metrics: BacktestMetrics = calculate_metrics(result.outcomes)

    # Strategy decision breakdown
    strat_directions: dict[str, int] = {}
    no_trade_reasons: dict[str, int] = {}
    risk_statuses: dict[str, int] = {}
    risk_reason_codes: dict[str, int] = {}

    for step in result.steps:
        d = step.strategy.direction.value
        strat_directions[d] = strat_directions.get(d, 0) + 1
        if step.strategy.primary_reason:
            r = step.strategy.primary_reason.value
            no_trade_reasons[r] = no_trade_reasons.get(r, 0) + 1
        if step.risk:
            s = step.risk.status.value
            risk_statuses[s] = risk_statuses.get(s, 0) + 1
            if step.risk.reason_code:
                rc = step.risk.reason_code.value
                risk_reason_codes[rc] = risk_reason_codes.get(rc, 0) + 1

    total_return_pct = (metrics.net_pnl / initial_equity) * 100.0
    max_dd_pct = (metrics.maximum_drawdown / initial_equity) * 100.0

    return {
        "partition": name,
        "row_count": len(df),
        "start_timestamp": str(df["timestamp"].min()),
        "end_timestamp": str(df["timestamp"].max()),
        "initial_equity": initial_equity,
        "final_equity": initial_equity + metrics.net_pnl,
        "gross_pnl": metrics.gross_pnl,
        "net_pnl": metrics.net_pnl,
        "total_return_pct": total_return_pct,
        "maximum_drawdown": metrics.maximum_drawdown,
        "maximum_drawdown_pct": max_dd_pct,
        "total_fees": metrics.total_fees,
        "total_slippage": metrics.total_slippage,
        "trade_count": metrics.trade_count,
        "winning_trades": metrics.winning_trades,
        "losing_trades": metrics.losing_trades,
        "win_rate": metrics.win_rate,
        "average_win": metrics.average_win,
        "average_loss": metrics.average_loss,
        "profit_factor": metrics.profit_factor if math.isfinite(metrics.profit_factor) else "inf",
        "expectancy": metrics.expectancy,
        "sharpe_ratio": metrics.sharpe_ratio,
        "sortino_ratio": metrics.sortino_ratio,
        "exposure_minutes": metrics.exposure_minutes,
        "turnover": metrics.turnover,
        "strategy_directions": strat_directions,
        "no_trade_reasons": no_trade_reasons,
        "risk_statuses": risk_statuses,
        "risk_reason_codes": risk_reason_codes,
        "fingerprint": result.fingerprint,
    }


def main() -> int:
    print("=" * 70)
    print("STOCK_BOT H04 — CONTROLLED PAPER-TRADING VALIDATION")
    print("=" * 70)

    # 1. Dataset verification
    if not DATASET_PATH.exists():
        print(f"Error: Dataset not found at {DATASET_PATH}", file=sys.stderr)
        return 1
    ds_sha = file_sha256(DATASET_PATH)
    print(f"Dataset: {DATASET_PATH}")
    print(f"SHA-256: {ds_sha}")

    bench_sha = file_sha256(BENCHMARK_PATH) if BENCHMARK_PATH.exists() else "N/A"
    print(f"Benchmark: {BENCHMARK_PATH} (SHA-256: {bench_sha})")

    df = pd.read_parquet(DATASET_PATH)
    bench_df = pd.read_parquet(BENCHMARK_PATH) if BENCHMARK_PATH.exists() else pd.DataFrame()

    print(f"Loaded {len(df):,} candles across {df['symbol'].nunique()} symbols.")
    print(f"Symbols: {sorted(df['symbol'].unique())}")
    print(f"Timespan: {df['timestamp'].min()} to {df['timestamp'].max()}")

    # 2. Partitions
    split_date = pd.Timestamp("2026-09-01 00:00:00+00:00")
    df_full = df.copy()
    df_is = df[df["timestamp"] < split_date].copy()
    df_oos = df[df["timestamp"] >= split_date].copy()

    print(f"\nPartitions:")
    print(f"  Full:       {len(df_full):,} rows ({df_full['timestamp'].min()} to {df_full['timestamp'].max()})")
    print(f"  In-Sample:  {len(df_is):,} rows ({df_is['timestamp'].min()} to {df_is['timestamp'].max()})")
    print(f"  Out-Sample: {len(df_oos):,} rows ({df_oos['timestamp'].min()} to {df_oos['timestamp'].max()})")

    # 3. Benchmark calculation
    bench_full = compute_benchmark_metrics(bench_df, df_full["timestamp"].min(), df_full["timestamp"].max()) if not bench_df.empty else {}
    bench_is = compute_benchmark_metrics(bench_df, df_is["timestamp"].min(), df_is["timestamp"].max()) if not bench_df.empty else {}
    bench_oos = compute_benchmark_metrics(bench_df, df_oos["timestamp"].min(), df_oos["timestamp"].max()) if not bench_df.empty else {}

    print(f"\nNIFTY 50 Benchmark Returns:")
    print(f"  Full:       {bench_full.get('return_pct', 0.0):+.2f}% (Max DD: {bench_full.get('max_drawdown_pct', 0.0):.2f}%)")
    print(f"  In-Sample:  {bench_is.get('return_pct', 0.0):+.2f}% (Max DD: {bench_is.get('max_drawdown_pct', 0.0):.2f}%)")
    print(f"  Out-Sample: {bench_oos.get('return_pct', 0.0):+.2f}% (Max DD: {bench_oos.get('max_drawdown_pct', 0.0):.2f}%)")

    # 4. Run Backtests
    print("\nRunning historical replay simulations...")
    res_full = run_partition("FULL", df_full)
    res_is = run_partition("IN_SAMPLE", df_is)
    res_oos = run_partition("OUT_OF_SAMPLE", df_oos)

    # 5. Output Summary
    print("\n" + "=" * 70)
    print("REPLAY PERFORMANCE SUMMARY")
    print("=" * 70)
    for p_name, res, bench in [("FULL", res_full, bench_full), ("IN-SAMPLE", res_is, bench_is), ("OUT-OF-SAMPLE", res_oos, bench_oos)]:
        print(f"\n--- {p_name} ---")
        print(f"  Rows Replayed:      {res['row_count']:,}")
        print(f"  Initial Equity:     ₹{res['initial_equity']:,.2f}")
        print(f"  Final Equity:       ₹{res['final_equity']:,.2f}")
        print(f"  Net P&L:            ₹{res['net_pnl']:+,.2f} ({res['total_return_pct']:+.4f}%)")
        print(f"  Benchmark Return:   {bench.get('return_pct', 0.0):+.2f}%")
        print(f"  Gross P&L:          ₹{res['gross_pnl']:+,.2f}")
        print(f"  Total Fees:         ₹{res['total_fees']:,.2f}")
        print(f"  Total Slippage:     ₹{res['total_slippage']:,.2f}")
        print(f"  Max Drawdown:       ₹{res['maximum_drawdown']:,.2f} ({res['maximum_drawdown_pct']:.4f}%)")
        print(f"  Trade Count:        {res['trade_count']}")
        print(f"  Win Rate:           {res['win_rate'] * 100:.1f}%")
        print(f"  Profit Factor:      {res['profit_factor']}")
        print(f"  Sharpe Ratio:       {res['sharpe_ratio']:.4f}")
        print(f"  Fingerprint:        {res['fingerprint'][:16]}...")

    # 6. Save JSON Evidence
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = OUTPUT_DIR / "paper_validation_summary.json"
    evidence = {
        "validation_metadata": {
            "module": "H04",
            "name": "Controlled Paper-Trading Validation",
            "timestamp": pd.Timestamp.now(tz="UTC").isoformat(),
            "dataset": {
                "path": str(DATASET_PATH),
                "sha256": ds_sha,
                "rows": len(df),
                "symbols": sorted(df["symbol"].unique()),
            },
            "benchmark": {
                "path": str(BENCHMARK_PATH),
                "sha256": bench_sha,
                "metrics": {
                    "full": bench_full,
                    "in_sample": bench_is,
                    "out_of_sample": bench_oos,
                },
            },
            "cost_assumptions": {
                "fee_bps": 2.0,
                "slippage_bps": 5.0,
                "source": "Standard NSE cash intraday broker simulator baseline",
            },
            "live_broker_lock": {
                "STOCK_BOT_LIVE_BROKER_ENABLED": os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false"),
                "status": "LOCKED_FAIL_CLOSED",
                "orders_sent_to_broker": 0,
            },
        },
        "results": {
            "full": res_full,
            "in_sample": res_is,
            "out_of_sample": res_oos,
        },
    }

    summary_path.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    print(f"\nSaved structured evidence to {summary_path}")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
