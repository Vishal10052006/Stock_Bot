#!/usr/bin/env python3
"""Run Pre-Market Live Shadow Verification & Cutover Validation Harness (SB-PAPER-02.3).

Usage:
    python scripts/trading/run_premarket_shadow_verification.py \
        [--target-date 2026-10-19] \
        [--snapshot .stock_bot_runtime/sessions/V1_11_3_LIVE_PREFLIGHT/operator_snapshot.json] \
        [--output premarket_report.json] \
        [--report-md premarket_report.md] \
        [--strict]
"""

from __future__ import annotations

import argparse
from datetime import date
import json
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.premarket_verification import (
    PreMarketShadowVerificationHarness,
    PreMarketVerificationStatus,
    verify_premarket_live_shadow,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_premarket_shadow_verification")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for pre-market verification."""
    parser = argparse.ArgumentParser(
        description="Run Pre-Market Live Shadow Verification & Cutover Validation Harness (SB-PAPER-02.3)."
    )
    parser.add_argument(
        "--target-date",
        type=str,
        default=None,
        help="Target session date in ISO format YYYY-MM-DD (defaults to next eligible NSE trading day).",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=None,
        help="Path to operator snapshot feed JSON artifact (optional).",
    )
    parser.add_argument(
        "--output-base-dir",
        type=Path,
        default=None,
        help="Base directory for shadow session workspaces (default: .stock_bot_runtime/sessions).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON pre-market verification report artifact.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write human-readable Markdown verification report.",
    )
    parser.add_argument(
        "--no-operator-approval",
        action="store_true",
        help="Omit operator signoff to test gate enforcement.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return 0 only if status is READY_FOR_SHADOW; exit with 1 otherwise.",
    )
    return parser


def main() -> int:
    """CLI execution entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args()

    harness = PreMarketShadowVerificationHarness(repo_root=REPO_ROOT)
    report = harness.verify(
        target_date=args.target_date,
        snapshot_path=args.snapshot,
        output_base_dir=args.output_base_dir,
        operator_approval=not args.no_operator_approval,
    )

    # Console Summary Banner
    print("=" * 80)
    print(f"STOCK_BOT PRE-MARKET LIVE SHADOW VERIFICATION ({report.code_version})")
    print("=" * 80)
    print(f"Verification Status  : {report.status.value}")
    print(f"Ready for Shadow     : {report.ready}")
    print(f"Target Date          : {report.target_date} ({'Trading Day' if report.is_trading_day else 'NON-TRADING DAY'})")
    print(f"Market Session Hours : {report.market_open_time} - {report.market_close_time} IST (Cutoff: {report.entry_cutoff_time})")
    print(f"Session Directory    : {report.session_output_dir}")
    print(f"Broker Live Locked   : {report.live_locked} (STOCK_BOT_LIVE_BROKER_ENABLED=false)")
    print(f"Champion Model Hash  : {report.champion_model_hash[:16]}... (phase9-logistic-v1)")
    print(f"Protected Memory Hash: {report.protected_memory_hash[:16]}... (long_term_memory.json)")
    print(f"Report Fingerprint   : {report.fingerprint}")
    print("-" * 80)
    print("Pre-Market Gate Results:")
    for g in report.gates:
        mark = "✓" if g.passed else "✗"
        print(f"  [{mark}] {g.name:<38} : {g.status:<16} | {g.evidence}")
    print("=" * 80)

    # Persist JSON report if requested
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON pre-market verification report to %s", args.output)

    # Persist Markdown report if requested
    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown pre-market verification report to %s", args.report_md)

    if args.strict:
        return 0 if report.status is PreMarketVerificationStatus.READY_FOR_SHADOW else 1
    return 0 if report.ready or report.status is PreMarketVerificationStatus.READY_FOR_SHADOW else 1


if __name__ == "__main__":
    sys.exit(main())

