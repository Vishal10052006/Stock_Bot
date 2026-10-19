#!/usr/bin/env python3
"""Run Live Shadow Soak Campaign Execution Engine CLI (SB-PAPER-05.1).

Dispatches and executes multi-session live shadow soak campaigns, enforcing
pre-market gating, cadence monitoring, mandatory square-off, and production cutover signoff.

Usage:
    python scripts/trading/run_shadow_campaign_execution.py \
        [--target-dates 2026-10-19 2026-10-20] \
        [--campaign-id SHADOW_CAMPAIGN_V1] \
        [--operator-approval] \
        [--min-soak-hours 12.0] \
        [--output shadow_campaign_execution.json] \
        [--report-md shadow_campaign_execution.md] \
        [--strict]
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
import json
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.shadow_campaign_orchestrator import ShadowCampaignConfig
from trading.paper.shadow_campaign_execution import (
    ShadowCampaignExecutionEngine,
    ShadowCampaignExecutionReport,
    ShadowSessionPlan,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_campaign_execution")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for shadow campaign execution engine."""
    parser = argparse.ArgumentParser(
        description="Run Live Shadow Soak Campaign Execution Engine & Dispatcher (SB-PAPER-05.1)."
    )
    parser.add_argument(
        "--target-dates",
        nargs="+",
        type=str,
        default=[],
        help="List of target session dates (YYYY-MM-DD) to execute in the campaign.",
    )
    parser.add_argument(
        "--sessions-base-dir",
        type=Path,
        default=None,
        help="Base directory for campaign session workspaces.",
    )
    parser.add_argument(
        "--campaign-id",
        type=str,
        default="SHADOW_CAMPAIGN_V1",
        help="Campaign identifier string.",
    )
    parser.add_argument(
        "--min-soak-hours",
        type=float,
        default=12.0,
        help="Minimum required cumulative active shadow soak hours (default: 12.0h).",
    )
    parser.add_argument(
        "--min-cycles",
        type=int,
        default=1000,
        help="Minimum required cumulative execution cycles processed (default: 1000).",
    )
    parser.add_argument(
        "--allow-partial-sessions",
        action="store_true",
        default=True,
        help="Permit partial sessions without failing campaign cutover gate (default: True).",
    )
    parser.add_argument(
        "--no-allow-partial-sessions",
        dest="allow_partial_sessions",
        action="store_false",
        help="Require full 100%% window coverage for all sessions in campaign.",
    )
    parser.add_argument(
        "--operator-approval",
        action="store_true",
        default=False,
        help="Confirm explicit human-in-the-loop operator approval for production cutover.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory for generated campaign execution artifacts.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON execution report.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write Markdown execution report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 0 if cutover is certified (cutover_ready=True); exit code 1 if blocked or failed.",
    )
    return parser


def run_campaign_execution_cli(argv: list[str] | None = None) -> int:
    """Execute the shadow campaign execution CLI runner."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    config = ShadowCampaignConfig(
        campaign_id=args.campaign_id,
        base_dir=args.sessions_base_dir or Path(".stock_bot_runtime/sessions"),
        min_soak_hours=args.min_soak_hours,
        min_cycles=args.min_cycles,
        allow_partial_sessions=args.allow_partial_sessions,
        operator_approval=args.operator_approval,
        output_dir=args.output_dir,
    )

    plans: list[ShadowSessionPlan] = []
    for d_str in args.target_dates:
        plans.append(ShadowSessionPlan(target_date=d_str))

    engine = ShadowCampaignExecutionEngine(config=config, repo_root=REPO_ROOT)
    report = engine.execute_campaign(plans)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON execution report to: %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown execution report to: %s", args.report_md)

    print("=" * 80)
    print("STOCK_BOT LIVE SHADOW CAMPAIGN EXECUTION & CUTOVER (SB-PAPER-05.1)")
    print("=" * 80)
    print(f"Campaign ID        : {report.campaign_id}")
    print(f"Status             : {report.status.value}")
    print(f"Cutover Ready      : {report.cutover_ready}")
    print(f"Live Broker Lock   : {report.live_locked} (Allowed: {report.allowed})")
    print(f"Operator Approval  : {report.operator_approval}")
    print(f"Sessions Executed  : {report.total_sessions_executed}/{report.total_sessions_planned} (Pass: {report.passed_sessions}, Partial: {report.partial_sessions}, Fail: {report.failed_sessions})")
    print(f"Cumulative Soak    : {report.cumulative_soak_hours:.2f} hrs across {report.total_cycles_processed:,} cycles")
    print(f"Net Realized P&L   : ₹{report.cumulative_realized_pnl:+,.2f}")
    print(f"Audit Fingerprint  : {report.fingerprint}")
    print("=" * 80)

    if args.strict:
        if not report.cutover_ready:
            logger.error("Strict check failed: Campaign cutover is not ready (status=%s)", report.status.value)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_campaign_execution_cli())
