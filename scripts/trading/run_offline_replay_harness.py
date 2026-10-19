#!/usr/bin/env python3
"""Run Offline Replay Harness with Candle Exits (SB-PAPER-01.3.9).

Executes a deterministic offline paper-trading replay across historical strategy-ready
parquet data enriched with 5-minute candles, verifying multi-trade capture,
take-profit/stop-loss settlements, and account ledger invariants.

Example:
    python scripts/trading/run_offline_replay_harness.py \
      --input data/paper/strategy_ready_20260803_20260915_v2.parquet \
      --allow-resize \
      --output data/paper/offline_replay_report.json \
      --markdown-report data/paper/offline_replay_report.md
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.replay_harness import (
    OfflineReplayConfig,
    run_offline_replay,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_offline_replay_harness")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        required=True,
        help="Path to strategy-ready parquet dataset.",
    )
    parser.add_argument(
        "--ohlcv",
        default=None,
        help="Optional path to OHLCV parquet dataset. If omitted, resolved via manifest.",
    )
    parser.add_argument(
        "--output",
        required=True,
        help="Path to output JSON report file.",
    )
    parser.add_argument(
        "--markdown-report",
        default=None,
        help="Optional path to output Markdown audit report file.",
    )
    parser.add_argument(
        "--allow-resize",
        action="store_true",
        default=False,
        help="Allow sizing down orders to fit available gross exposure budget.",
    )
    parser.add_argument(
        "--initial-equity",
        type=float,
        default=100_000.0,
        help="Starting virtual capital (default: 100,000.0).",
    )
    parser.add_argument(
        "--risk-per-trade",
        type=float,
        default=0.005,
        help="Risk fraction per trade (default: 0.005).",
    )
    parser.add_argument(
        "--max-gross-exposure",
        type=float,
        default=0.75,
        help="Max gross exposure fraction (default: 0.75).",
    )
    parser.add_argument(
        "--session-cutoff",
        default="15:15",
        help="Intraday entry cutoff time in HH:MM IST (default: 15:15).",
    )
    parser.add_argument(
        "--dataset-version",
        default="strategy-ready-v2",
        help="Dataset version tag for lineage tracking.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.is_file():
        raise FileNotFoundError(f"Input file not found: {input_path}")

    config = OfflineReplayConfig(
        strategy_ready_path=input_path,
        ohlcv_path=Path(args.ohlcv) if args.ohlcv else None,
        initial_equity=args.initial_equity,
        allow_resize=args.allow_resize,
        risk_per_trade=args.risk_per_trade,
        max_gross_exposure=args.max_gross_exposure,
        session_cutoff_time=args.session_cutoff,
        dataset_version=args.dataset_version,
    )

    logger.info("Executing offline replay with candle exits on %s...", input_path)
    result = run_offline_replay(config)

    # Persist JSON report
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result.to_dict(), indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )
    logger.info("Wrote JSON replay report to %s", out_path)

    # Persist optional Markdown report
    if args.markdown_report:
        md_path = Path(args.markdown_report)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(result.to_markdown(), encoding="utf-8")
        logger.info("Wrote Markdown audit report to %s", md_path)

    # Print summary
    print("=" * 72)
    print("STOCK BOT — OFFLINE REPLAY WITH CANDLE EXITS (SB-PAPER-01.3.9)")
    print("=" * 72)
    print(f"Run ID               : {result.run_id}")
    print(f"Input rows           : {result.metrics.total_rows:,}")
    print(f"Signals generated    : {result.metrics.signals_count:,}")
    print(f"Orders authorized    : {result.metrics.orders_count:,}")
    print(f"Orders filled        : {result.metrics.filled_orders_count:,}")
    print(f"Completed trades     : {result.metrics.completed_trades:,}")
    print(f"Open positions end   : {result.metrics.open_positions_end:,}")
    print(f"Win / Loss count     : {result.metrics.win_count} / {result.metrics.loss_count} ({result.metrics.scratch_count} scratch)")
    print(f"Win rate             : {result.metrics.win_rate * 100:.2f}%")
    print(f"Profit factor        : {result.metrics.profit_factor:.2f}")
    print(f"Starting equity      : ₹{result.metrics.starting_equity:,.2f}")
    print(f"Ending equity        : ₹{result.metrics.ending_equity:,.2f}")
    print(f"Net P&L              : ₹{result.metrics.net_pnl:+,.2f}")
    print(f"Max drawdown         : ₹{result.metrics.max_drawdown:,.2f} ({result.metrics.max_drawdown_pct * 100:.2f}%)")
    print(f"Exit reasons         : {result.metrics.exit_reasons}")
    print(f"Report JSON          : {out_path}")
    print("=" * 72)


if __name__ == "__main__":
    main()
