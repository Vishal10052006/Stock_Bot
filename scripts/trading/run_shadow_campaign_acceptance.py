#!/usr/bin/env python3
"""Run End-to-End Campaign Acceptance Verification CLI (SB-PAPER-05.3).

Validates the complete live shadow soak campaign pipeline and issues a unified
acceptance certificate with upstream fingerprint provenance chain.

Usage:
    python scripts/trading/run_shadow_campaign_acceptance.py \\
        [--execution-report campaign_execution_report.json] \\
        [--recovery-report campaign_recovery_report.json] \\
        [--signoff-report signoff_report.json] \\
        [--session-dirs dir1 dir2 ...] \\
        [--operator-approval] \\
        [--output acceptance_report.json] \\
        [--report-md acceptance_report.md] \\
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

from trading.paper.shadow_campaign_orchestrator import ShadowCampaignConfig
from trading.paper.shadow_campaign_acceptance import (
    AcceptanceStatus,
    CampaignAcceptanceReport,
    ShadowCampaignAcceptanceGate,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_campaign_acceptance")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for campaign acceptance verification."""
    parser = argparse.ArgumentParser(
        description="Run End-to-End Campaign Acceptance Verification & Certification Gate (SB-PAPER-05.3)."
    )
    parser.add_argument(
        "--execution-report",
        type=Path,
        default=None,
        help="Path to campaign execution report JSON (SB-PAPER-05.1).",
    )
    parser.add_argument(
        "--recovery-report",
        type=Path,
        default=None,
        help="Path to campaign recovery report JSON (SB-PAPER-05.2).",
    )
    parser.add_argument(
        "--signoff-report",
        type=Path,
        default=None,
        help="Path to production gate signoff report JSON (SB-PAPER-04.1).",
    )
    parser.add_argument(
        "--session-dirs",
        nargs="*",
        type=Path,
        default=[],
        help="Paths to finalized session directories for reconciliation verification.",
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
        help="Permit partial sessions without failing acceptance (default: True).",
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
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory for acceptance certificate artifacts.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON acceptance report.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write Markdown acceptance report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 0 if accepted; exit code 1 if rejected or blocked.",
    )
    return parser


def _load_json(path: Path) -> dict | None:
    """Load and return JSON from file, or None if missing."""
    if path and path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def run_campaign_acceptance_cli(argv: list[str] | None = None) -> int:
    """Execute the campaign acceptance verification CLI runner."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    config = ShadowCampaignConfig(
        campaign_id=args.campaign_id,
        min_soak_hours=args.min_soak_hours,
        min_cycles=args.min_cycles,
        allow_partial_sessions=args.allow_partial_sessions,
        operator_approval=args.operator_approval,
        output_dir=args.output_dir,
    )

    exec_report = _load_json(args.execution_report) if args.execution_report else None
    recovery_report = _load_json(args.recovery_report) if args.recovery_report else None
    signoff_report = _load_json(args.signoff_report) if args.signoff_report else None

    gate = ShadowCampaignAcceptanceGate(
        config=config,
        repo_root=REPO_ROOT,
    )
    report = gate.verify(
        execution_report=exec_report,
        recovery_report=recovery_report,
        signoff_report=signoff_report,
        session_dirs=args.session_dirs,
        operator_approval=args.operator_approval,
        output_dir=args.output_dir,
    )

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON acceptance report to: %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown acceptance report to: %s", args.report_md)

    print("=" * 80)
    print("STOCK_BOT END-TO-END CAMPAIGN ACCEPTANCE (SB-PAPER-05.3)")
    print("=" * 80)
    print(f"Campaign ID         : {report.campaign_id}")
    print(f"Acceptance Status   : {report.status.value}")
    print(f"Accepted            : {report.accepted}")
    print(f"Live Broker Lock    : {report.live_locked} (Allowed: {report.allowed})")
    print(f"Operator Approval   : {report.operator_approval}")
    print(f"Recovery Performed  : {report.recovery_performed}")
    print(f"Sessions            : {report.total_sessions} (Pass: {report.passed_sessions}, Fail: {report.failed_sessions})")
    print(f"Cumulative Soak     : {report.cumulative_soak_hours:.2f} hrs across {report.total_cycles_processed:,} cycles")
    print(f"Net Realized P&L    : ₹{report.cumulative_realized_pnl:+,.2f}")
    print(f"Upstream Chain      : {len(report.upstream_fingerprints)} reports cross-referenced")
    print(f"Certificate FP      : {report.fingerprint}")
    print("=" * 80)

    if args.strict:
        if report.status not in (AcceptanceStatus.ACCEPTED, AcceptanceStatus.CONDITIONALLY_ACCEPTED):
            logger.error(
                "Strict check failed: Acceptance status is %s", report.status.value
            )
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_campaign_acceptance_cli())

