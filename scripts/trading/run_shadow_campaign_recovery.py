#!/usr/bin/env python3
"""Run Live Shadow Soak Campaign Resume & Recovery Harness CLI (SB-PAPER-05.2).

Resumes interrupted or partially-completed live shadow soak campaigns by
discovering prior session state, retrying failed sessions, and generating
auditable recovery reports.

Usage:
    python scripts/trading/run_shadow_campaign_recovery.py \\
        [--target-dates 2026-10-19 2026-10-20] \\
        [--campaign-id SHADOW_CAMPAIGN_V1] \\
        [--max-retries 2] \\
        [--dry-run] \\
        [--operator-approval] \\
        [--output shadow_campaign_recovery.json] \\
        [--report-md shadow_campaign_recovery.md]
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

from trading.paper.shadow_campaign_orchestrator import ShadowCampaignConfig
from trading.paper.shadow_campaign_execution import ShadowSessionPlan
from trading.paper.shadow_campaign_recovery import (
    CampaignRecoveryReport,
    CampaignRecoveryStatus,
    ShadowCampaignRecoveryHarness,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_campaign_recovery")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for shadow campaign recovery harness."""
    parser = argparse.ArgumentParser(
        description="Run Live Shadow Soak Campaign Resume & Recovery Harness (SB-PAPER-05.2)."
    )
    parser.add_argument(
        "--target-dates",
        nargs="+",
        type=str,
        default=[],
        help="List of target session dates (YYYY-MM-DD) for the campaign.",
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
        "--max-retries",
        type=int,
        default=2,
        help="Maximum number of retry attempts per failed session (default: 2).",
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
        help="Permit partial sessions without failing campaign (default: True).",
    )
    parser.add_argument(
        "--no-allow-partial-sessions",
        dest="allow_partial_sessions",
        action="store_false",
        help="Require full 100%% window coverage for all sessions.",
    )
    parser.add_argument(
        "--operator-approval",
        action="store_true",
        default=False,
        help="Confirm explicit human-in-the-loop operator approval.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview the recovery plan without executing any sessions.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory for generated recovery artifacts.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON recovery report.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write Markdown recovery report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 0 if recovery is complete; exit code 1 if partially recovered or failed.",
    )
    return parser


def run_campaign_recovery_cli(argv: list[str] | None = None) -> int:
    """Execute the shadow campaign recovery CLI runner."""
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

    harness = ShadowCampaignRecoveryHarness(
        config=config,
        max_retries=args.max_retries,
        repo_root=REPO_ROOT,
    )
    report = harness.recover_campaign(plans, dry_run=args.dry_run)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON recovery report to: %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown recovery report to: %s", args.report_md)

    print("=" * 80)
    print("STOCK_BOT LIVE SHADOW CAMPAIGN RECOVERY (SB-PAPER-05.2)")
    print("=" * 80)
    print(f"Campaign ID        : {report.campaign_id}")
    print(f"Recovery Status    : {report.status.value}")
    print(f"Dry Run            : {report.dry_run}")
    print(f"Live Broker Lock   : {report.live_locked} (Allowed: {report.allowed})")
    print(f"Total Sessions     : {report.total_sessions}")
    print(f"Skipped (Complete) : {report.skipped_completed}")
    print(f"Retried OK         : {report.retried_sessions}")
    print(f"Newly Executed     : {report.newly_executed}")
    print(f"Still Failed       : {report.still_failed}")
    print(f"Quarantined        : {report.quarantined}")
    print(f"Retry Exhausted    : {report.retry_exhausted}")
    print(f"Cumulative Soak    : {report.cumulative_soak_hours:.2f} hrs")
    print(f"Audit Fingerprint  : {report.fingerprint}")
    print("=" * 80)

    if args.strict:
        if report.status != CampaignRecoveryStatus.RECOVERED:
            logger.error(
                "Strict check failed: Recovery status is %s (not RECOVERED)",
                report.status.value,
            )
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_campaign_recovery_cli())
