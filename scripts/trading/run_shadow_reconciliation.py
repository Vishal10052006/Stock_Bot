#!/usr/bin/env python3
"""Run Live Shadow Session Post-Market Reconciliation & Audit Signoff CLI (SB-PAPER-03.4).

Usage:
    python scripts/trading/run_shadow_reconciliation.py \
        [--session-dir .stock_bot_runtime/sessions/SHADOW_SESSION_20261019] \
        [--sessions-base-dir .stock_bot_runtime/sessions] \
        [--campaign-id SHADOW_CAMPAIGN_V1] \
        [--output shadow_reconciliation_report.json] \
        [--report-md shadow_reconciliation_report.md] \
        [--allow-partial] \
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

from trading.paper.shadow_reconciliation import (
    ReconciliationVerdict,
    ShadowCampaignReconciler,
    ShadowSessionReconciler,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_reconciliation")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for shadow reconciliation."""
    parser = argparse.ArgumentParser(
        description="Run Live Shadow Session Post-Market Reconciliation & Audit Signoff (SB-PAPER-03.4)."
    )
    parser.add_argument(
        "--session-dir",
        type=Path,
        default=None,
        help="Path to specific shadow session directory to reconcile.",
    )
    parser.add_argument(
        "--sessions-base-dir",
        type=Path,
        default=None,
        help="Base directory containing multiple shadow session directories to reconcile as a campaign.",
    )
    parser.add_argument(
        "--expected-session-id",
        type=str,
        default=None,
        help="Expected session identifier for single-session reconciliation.",
    )
    parser.add_argument(
        "--campaign-id",
        type=str,
        default="SHADOW_CAMPAIGN_V1",
        help="Campaign identifier for multi-session reconciliation.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON reconciliation report artifact.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write human-readable Markdown reconciliation report.",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        default=True,
        help="Permit PARTIAL session coverage verdict to pass strict check (default: True).",
    )
    parser.add_argument(
        "--no-allow-partial",
        dest="allow_partial",
        action="store_false",
        help="Require strict PASS verdict; reject PARTIAL sessions in strict mode.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 1 if verdict is FAIL (or PARTIAL when allow-partial is False).",
    )
    return parser


def run_reconciliation_cli(argv: list[str] | None = None) -> int:
    """Execute the shadow reconciliation CLI runner."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if not args.session_dir and not args.sessions_base_dir:
        logger.error("Must specify either --session-dir or --sessions-base-dir")
        return 1

    # Single Session Reconciliation
    if args.session_dir:
        sess_dir = args.session_dir.resolve()
        if not sess_dir.is_dir():
            logger.error("Session directory not found: %s", sess_dir)
            return 1

        reconciler = ShadowSessionReconciler(
            session_dir=sess_dir,
            repo_root=REPO_ROOT,
            expected_session_id=args.expected_session_id,
            allow_partial=args.allow_partial,
        )
        report = reconciler.reconcile()

        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
            logger.info("Saved JSON report to: %s", args.output)

        if args.report_md:
            args.report_md.parent.mkdir(parents=True, exist_ok=True)
            args.report_md.write_text(report.to_markdown(), encoding="utf-8")
            logger.info("Saved Markdown report to: %s", args.report_md)

        print("=" * 80)
        print("STOCK_BOT LIVE SHADOW RECONCILIATION REPORT (SB-PAPER-03.4)")
        print("=" * 80)
        print(f"Session ID         : {report.session_id}")
        print(f"Target Date        : {report.target_date}")
        print(f"Verdict            : {report.verdict.value} (is_partial={report.is_partial})")
        print(f"Total Cycles       : {report.total_cycles}")
        print(f"Cadence Gaps       : {report.cadence_gaps}")
        print(f"Alerts Triggered   : {report.total_alerts} (Critical: {report.critical_alerts}, Emergency: {report.emergency_alerts})")
        print(f"Net Realized P&L   : ₹{report.net_realized_pnl:+,.2f}")
        print(f"Open Positions     : {report.open_positions_remaining}")
        print(f"Live Broker Locked : {report.live_locked}")
        print(f"Audit Fingerprint  : {report.fingerprint}")
        print("=" * 80)

        if args.strict:
            if report.verdict == ReconciliationVerdict.FAIL:
                logger.error("Strict check failed: Reconciliation verdict is FAIL")
                return 1
            if report.verdict == ReconciliationVerdict.PARTIAL and not args.allow_partial:
                logger.error("Strict check failed: Partial session rejected under strict criteria")
                return 1

        return 0

    # Multi-Session Campaign Reconciliation
    if args.sessions_base_dir:
        base_dir = args.sessions_base_dir.resolve()
        if not base_dir.is_dir():
            logger.error("Sessions base directory not found: %s", base_dir)
            return 1

        subdirs = sorted([d for d in base_dir.iterdir() if d.is_dir() and (d / "journals").is_dir()])
        if not subdirs:
            logger.error("No valid shadow session directories found under %s", base_dir)
            return 1

        campaign_reconciler = ShadowCampaignReconciler(
            session_dirs=subdirs,
            campaign_id=args.campaign_id,
            repo_root=REPO_ROOT,
            allow_partial=args.allow_partial,
        )
        camp_report = campaign_reconciler.reconcile_campaign()

        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(camp_report.to_dict(), indent=2), encoding="utf-8")
            logger.info("Saved JSON campaign report to: %s", args.output)

        if args.report_md:
            args.report_md.parent.mkdir(parents=True, exist_ok=True)
            args.report_md.write_text(camp_report.to_markdown(), encoding="utf-8")
            logger.info("Saved Markdown campaign report to: %s", args.report_md)

        print("=" * 80)
        print("STOCK_BOT MULTI-DAY SHADOW CAMPAIGN REPORT (SB-PAPER-03.4)")
        print("=" * 80)
        print(f"Campaign ID        : {camp_report.campaign_id}")
        print(f"Overall Verdict    : {camp_report.overall_verdict.value}")
        print(f"Sessions Count     : {camp_report.sessions_count} (Pass: {camp_report.passed_sessions}, Partial: {camp_report.partial_sessions}, Fail: {camp_report.failed_sessions})")
        print(f"Cumulative Soak    : {camp_report.cumulative_soak_hours:.2f} hrs")
        print(f"Total Cycles       : {camp_report.total_cycles}")
        print(f"Net Realized P&L   : ₹{camp_report.cumulative_realized_pnl:+,.2f}")
        print(f"Campaign Fingerprint: {camp_report.fingerprint}")
        print("=" * 80)

        if args.strict:
            if camp_report.overall_verdict == ReconciliationVerdict.FAIL:
                logger.error("Strict check failed: Campaign overall verdict is FAIL")
                return 1
            if camp_report.overall_verdict == ReconciliationVerdict.PARTIAL and not args.allow_partial:
                logger.error("Strict check failed: Campaign partial status rejected under strict criteria")
                return 1

        return 0

    return 0


if __name__ == "__main__":
    sys.exit(run_reconciliation_cli())
