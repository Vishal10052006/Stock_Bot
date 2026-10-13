#!/usr/bin/env python3
"""CLI utility: Comprehensive read-only diagnostic health audit of the live STOCK_BOT pipeline."""
import argparse
import json
import sys
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from monitoring.pipeline_audit import LivePipelineHealthAuditor


def main() -> int:
    parser = argparse.ArgumentParser(description="Live STOCK_BOT Pipeline Health Audit")
    parser.add_argument(
        "--runtime-dir",
        default=".stock_bot_runtime",
        type=Path,
        help="Path to runtime directory",
    )
    parser.add_argument(
        "--snapshot-path",
        default=".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json",
        type=Path,
        help="Path to operator snapshot JSON",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output raw JSON format",
    )
    args = parser.parse_args()

    auditor = LivePipelineHealthAuditor(
        runtime_dir=args.runtime_dir,
        snapshot_path=args.snapshot_path,
    )
    report = auditor.audit()

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.format_console_report())

    # Exit code: 0 if healthy/degraded, 1 if stale/unavailable/error
    if report.overall_status.value in {"ERROR", "UNAVAILABLE"}:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

