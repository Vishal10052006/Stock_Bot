#!/usr/bin/env python3
"""Run Real-Time Ingestion Watcher & Cadence Drift Monitor CLI (SB-PAPER-03.2).

Usage:
    python scripts/trading/run_cadence_drift_monitor.py \
        [--snapshot-dir path/to/snapshots] \
        [--expected-cadence 300.0] \
        [--drift-tolerance-pct 0.20] \
        [--output cadence_report.json] \
        [--report-md cadence_report.md] \
        [--strict]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.ingestion_watcher import (
    CadenceMonitoringReport,
    IngestionWatcherConfig,
    IngestionWatcherStatus,
    RealTimeIngestionWatcher,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_cadence_drift_monitor")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for cadence drift monitor."""
    parser = argparse.ArgumentParser(
        description="Run Real-Time Ingestion Watcher & Cadence Drift Monitor (SB-PAPER-03.2)."
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=None,
        help="Path to single snapshot JSON file to inspect.",
    )
    parser.add_argument(
        "--snapshot-dir",
        type=Path,
        default=None,
        help="Directory containing chronological snapshot JSON files to inspect.",
    )
    parser.add_argument(
        "--expected-cadence",
        type=float,
        default=300.0,
        help="Expected cadence interval in seconds (default: 300.0s).",
    )
    parser.add_argument(
        "--drift-tolerance-pct",
        type=float,
        default=0.20,
        help="Allowable drift tolerance percentage before warning (default: 0.20 = 20%%).",
    )
    parser.add_argument(
        "--max-candle-age",
        type=float,
        default=300.0,
        help="Maximum allowable candle age in seconds (default: 300.0s).",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default="WATCHER_SESSION",
        help="Session identifier for audit reporting.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON cadence monitoring report artifact.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write human-readable Markdown cadence report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return 0 if status is HEALTHY or DEGRADED; exit with 1 if CRITICAL_BLOCKED.",
    )
    return parser


def main() -> int:
    """CLI execution entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args()

    cfg = IngestionWatcherConfig(
        expected_cadence_seconds=args.expected_cadence,
        drift_tolerance_pct=args.drift_tolerance_pct,
        max_candle_age_seconds=args.max_candle_age,
        broker_execution=False,
    )
    watcher = RealTimeIngestionWatcher(config=cfg)

    snapshots: list[Path] = []
    if args.snapshot and args.snapshot.is_file():
        snapshots.append(args.snapshot)
    if args.snapshot_dir and args.snapshot_dir.is_dir():
        snapshots.extend(sorted(args.snapshot_dir.glob("*.json")))

    if not snapshots:
        logger.error("No snapshots provided via --snapshot or --snapshot-dir")
        return 1

    for snap_p in snapshots:
        result = watcher.inspect(snap_p)
        logger.info(
            "Inspected %s: valid=%s duplicate=%s out_of_order=%s anomalies=%d (%s)",
            snap_p.name,
            result.valid,
            result.is_duplicate,
            result.is_out_of_order,
            len(result.anomalies),
            result.message,
        )

    report = watcher.generate_report(session_id=args.session_id)

    print("=" * 80)
    print(f"STOCK_BOT CADENCE & FEED INTEGRITY MONITOR ({report.code_version})")
    print("=" * 80)
    print(f"Session ID            : {report.session_id}")
    print(f"Watcher Status        : {report.status.value}")
    print(f"Total Evaluated       : {report.total_inspections}")
    print(f"Valid Processed       : {report.valid_snapshots_count}")
    print(f"Duplicates Filtered   : {report.duplicate_count}")
    print(f"Cadence Drifts        : {report.cadence_drift_count}")
    print(f"Missing Updates       : {report.missing_update_count}")
    print(f"Stale Data Detected   : {report.stale_count}")
    print(f"Out-of-Order Events   : {report.out_of_order_count}")
    print(f"Critical Anomalies    : {report.critical_anomalies_count}")
    print(f"Average Cadence       : {report.average_interval_seconds:.2f}s (Min: {report.min_observed_interval_seconds:.2f}s, Max: {report.max_observed_interval_seconds:.2f}s)")
    print(f"Audit Fingerprint     : {report.fingerprint}")
    print("=" * 80)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON report to %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown report to %s", args.report_md)

    if args.strict:
        return 0 if report.status is not IngestionWatcherStatus.CRITICAL_BLOCKED else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
