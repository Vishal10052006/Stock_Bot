#!/usr/bin/env python3
"""Run Live-Market Feed Paper Preflight & Soak Harness CLI (SB-PAPER-01.4).

Executes live paper preflight verification and multi-symbol soak testing
connecting live operator snapshots to the Unified Paper Execution Loop:
1. Live preflight safety verification (broker lock, model hash, protected memory).
2. Streaming / watching live operator snapshots (operator_snapshot.json).
3. Processing 5m cycles into the Unified Paper Execution Loop.
4. Seamless acceptance gating via the Unified Paper Session Validator.

Exit Codes:
    0: PASS (Preflight satisfied, soak completed, all validation gates passed)
    1: FAIL (Safety violation, preflight failure, or validation defect)
    2: PARTIAL (Incomplete or unfinalized soak session)
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.soak_harness import (
    LiveFeedPaperPreflight,
    LiveMarketPaperSoakHarness,
    PaperSoakConfig,
    PreflightReport,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_live_paper_soak")


def _generate_default_session_id() -> str:
    now_utc = datetime.now(timezone.utc)
    ts_str = now_utc.strftime("%Y%m%d_%H%M%S")
    h = hashlib.sha256(ts_str.encode("utf-8")).hexdigest()[:8].upper()
    return f"SOAK-{ts_str}-{h}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run Live-Market Feed Paper Preflight & Soak Harness (SB-PAPER-01.4)."
    )
    parser.add_argument(
        "--snapshot-path",
        default=None,
        help="Path to live operator snapshot file (operator_snapshot.json) to watch/poll.",
    )
    parser.add_argument(
        "--output-dir",
        default=".stock_bot_runtime/paper_soak",
        help="Output directory for session artifacts (default: .stock_bot_runtime/paper_soak).",
    )
    parser.add_argument(
        "--session-id",
        default=None,
        help="Unique session ID. If omitted, generates deterministic timestamped ID.",
    )
    parser.add_argument(
        "--max-cycles",
        type=int,
        default=None,
        help="Maximum cycles to process before cleanly concluding.",
    )
    parser.add_argument(
        "--poll-interval-seconds",
        type=float,
        default=1.0,
        help="Polling interval in seconds for snapshot watcher (default: 1.0).",
    )
    parser.add_argument(
        "--expected-cadence-seconds",
        type=float,
        default=300.0,
        help="Expected cadence in seconds between candles (default: 300.0).",
    )
    parser.add_argument(
        "--cycle-timeout-seconds",
        type=float,
        default=None,
        help="Timeout in seconds to wait for next snapshot before concluding (default: expected_cadence * 1.5).",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        default=False,
        help="Run preflight safety inspection and exit without running soak cycles.",
    )
    parser.add_argument(
        "--allow-simulated",
        action="store_true",
        default=True,
        help="Allow simulated/file feed if live Upstox token is absent.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional path to output JSON soak report.",
    )
    parser.add_argument(
        "--markdown-report",
        default=None,
        help="Optional path to output Markdown soak report.",
    )

    args = parser.parse_args(argv)

    session_id = args.session_id or _generate_default_session_id()
    out_dir = Path(args.output_dir).resolve()

    config = PaperSoakConfig(
        session_id=session_id,
        output_dir=out_dir,
        snapshot_path=Path(args.snapshot_path) if args.snapshot_path else None,
        max_cycles=args.max_cycles,
        poll_interval_seconds=args.poll_interval_seconds,
        expected_cadence_seconds=args.expected_cadence_seconds,
        cycle_timeout_seconds=args.cycle_timeout_seconds,
        allow_simulated_feed=args.allow_simulated,
        broker_execution=False,
    )

    harness = LiveMarketPaperSoakHarness(config)

    print("=" * 72)
    print("STOCK BOT — LIVE-MARKET FEED PAPER PREFLIGHT & SOAK (SB-PAPER-01.4)")
    print("=" * 72)
    print(f"Session ID           : {session_id}")
    print(f"Output Directory     : {out_dir}")
    print(f"Snapshot Source      : {args.snapshot_path or 'Injected Stream / Simulated'}")
    print(f"Broker Execution     : STRICTLY LOCKED (broker orders = 0)")

    if args.preflight_only:
        report = harness.run_preflight()
        print("-" * 72)
        print("PREFLIGHT INSPECTION REPORT:")
        print(f"Overall Status       : {report.overall_status}")
        print(f"Can Proceed          : {report.can_proceed}")
        for c in report.checks:
            icon = "✓" if c.status.value == "PASS" else ("⚠️" if c.status.value == "WARN" else "❌")
            print(f"  {icon} [{c.status.value:4s}] {c.name:28s} : {c.message}")

        if args.output:
            Path(args.output).write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        if args.markdown_report:
            Path(args.markdown_report).write_text(report.to_markdown(), encoding="utf-8")

        print("=" * 72)
        return 0 if report.can_proceed else 1

    soak_report = harness.run_soak()

    print("-" * 72)
    print("SOAK SESSION SUMMARY:")
    print(f"Status               : {soak_report.status}")
    print(f"Passed               : {soak_report.passed}")
    print(f"Cycles Processed     : {soak_report.cycles_processed:,}")
    print(f"Cadence Gaps         : {soak_report.cadence_gaps_count}")
    print(f"Trades Completed     : {soak_report.total_trades_completed:,}")
    print(f"Starting Equity      : ₹{soak_report.initial_equity:,.2f}")
    print(f"Ending Equity        : ₹{soak_report.final_equity:,.2f}")
    print(f"Realized P&L         : ₹{soak_report.realized_pnl:+,.2f}")

    if soak_report.validation_report:
        vr = soak_report.validation_report
        print(f"Validator Status     : {vr.status.value}")
        if vr.issues:
            print(f"Validator Defects    : {len(vr.issues)}")
            for issue in vr.issues:
                print(f"  ❌ {issue}")

    if args.output:
        Path(args.output).write_text(json.dumps(soak_report.to_dict(), indent=2), encoding="utf-8")
    if args.markdown_report:
        Path(args.markdown_report).write_text(soak_report.to_markdown(), encoding="utf-8")

    print("=" * 72)

    if soak_report.passed:
        return 0
    elif soak_report.status == "PARTIAL":
        return 2
    else:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
