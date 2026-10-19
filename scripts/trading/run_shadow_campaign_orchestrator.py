#!/usr/bin/env python3
"""Run Live Shadow Soak Campaign Orchestrator & Cutover Harness CLI (SB-PAPER-04.2).

Orchestrates multi-session live shadow soak campaigns, evaluates soak evidence,
reconciles multi-source session ledgers, and generates authoritative cutover reports.

Usage:
    python scripts/trading/run_shadow_campaign_orchestrator.py \
        [--sessions-base-dir .stock_bot_runtime/sessions] \
        [--campaign-id SHADOW_CAMPAIGN_V1] \
        [--min-soak-hours 12.0] \
        [--min-cycles 1000] \
        [--operator-approval] \
        [--output shadow_campaign_report.json] \
        [--report-md shadow_campaign_report.md] \
        [--strict]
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

from trading.paper.shadow_campaign_orchestrator import (
    CampaignOrchestratorStatus,
    ShadowCampaignConfig,
    ShadowCampaignOrchestrator,
    ShadowCampaignOrchestratorReport,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_campaign_orchestrator")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for shadow campaign orchestrator."""
    parser = argparse.ArgumentParser(
        description="Run Live Shadow Soak Campaign Orchestrator & Cutover Harness (SB-PAPER-04.2)."
    )
    parser.add_argument(
        "session_dirs",
        nargs="*",
        type=Path,
        help="Optional specific session directories to audit in campaign.",
    )
    parser.add_argument(
        "--sessions-base-dir",
        type=Path,
        default=None,
        help="Base directory containing multiple shadow session directories.",
    )
    parser.add_argument(
        "--campaign-id",
        type=str,
        default="SHADOW_CAMPAIGN_V1",
        help="Identifier for the shadow soak campaign.",
    )
    parser.add_argument(
        "--min-soak-hours",
        type=float,
        default=12.0,
        help="Minimum required cumulative active shadow soak duration (default: 12.0h).",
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
        help="Permit partial sessions without failing campaign audit (default: True).",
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
        help="Output directory for generated campaign artifacts.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON campaign report.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write Markdown campaign report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 0 if cutover is certified (cutover_ready=True); exit code 1 if blocked or failed.",
    )
    return parser


def run_campaign_orchestrator_cli(argv: list[str] | None = None) -> int:
    """Execute the shadow campaign orchestrator CLI runner."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    session_dirs: list[Path] = []
    if args.session_dirs:
        session_dirs = [p.resolve() for p in args.session_dirs]

    config = ShadowCampaignConfig(
        campaign_id=args.campaign_id,
        base_dir=args.sessions_base_dir or Path(".stock_bot_runtime/sessions"),
        min_soak_hours=args.min_soak_hours,
        min_cycles=args.min_cycles,
        allow_partial_sessions=args.allow_partial_sessions,
        operator_approval=args.operator_approval,
        output_dir=args.output_dir,
    )

    orchestrator = ShadowCampaignOrchestrator(config=config, repo_root=REPO_ROOT)
    report = orchestrator.run_campaign_audit(
        session_dirs=session_dirs if session_dirs else None,
        sessions_base_dir=args.sessions_base_dir,
    )

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON campaign report to: %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown campaign report to: %s", args.report_md)

    print("=" * 80)
    print("STOCK_BOT LIVE SHADOW CAMPAIGN ORCHESTRATOR & CUTOVER SIGNOFF (SB-PAPER-04.2)")
    print("=" * 80)
    print(f"Campaign ID        : {report.campaign_id}")
    print(f"Orchestrator Status: {report.status.value}")
    print(f"Cutover Certified  : {report.cutover_ready}")
    print(f"Live Broker Lock   : {report.live_locked} (Allowed: {report.allowed})")
    print(f"Operator Approval  : {report.operator_approval}")
    print(f"Sessions Evaluated : {report.total_sessions_evaluated} (Pass: {report.passed_sessions}, Partial: {report.partial_sessions}, Fail: {report.failed_sessions})")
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
    sys.exit(run_campaign_orchestrator_cli())

