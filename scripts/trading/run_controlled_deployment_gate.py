#!/usr/bin/env python3
"""Run Controlled Shadow Deployment Gate CLI (SB-PAPER-02.2).

Usage:
    python scripts/trading/run_controlled_deployment_gate.py [CAMPAIGN_DIRS...] \
        [--operator-approval] [--required-hours 12.0] [--max-gap-minutes 10.0] \
        [--output report.json] [--report-md signoff.md] [--strict]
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

from trading.paper.deployment_governance import (
    ControlledShadowDeploymentHarness,
    GovernanceVerdict,
    evaluate_shadow_deployment_governance,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_controlled_deployment_gate")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for controlled deployment evaluation."""
    parser = argparse.ArgumentParser(
        description="Run Controlled Shadow Deployment Gate & Cutover Governance Harness (SB-PAPER-02.2)."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        type=Path,
        help="One or more paper soak campaign directories (default: canonical runtime soak).",
    )
    parser.add_argument(
        "--operator-approval",
        action="store_true",
        help="Assert explicit operator human-in-the-loop signoff.",
    )
    parser.add_argument(
        "--live-lock-override",
        action="store_true",
        help="Attempt live-lock override (strictly rejected by fail-closed governance).",
    )
    parser.add_argument(
        "--required-hours",
        type=float,
        default=12.0,
        help="Minimum required cumulative active market hours (default: 12.0h).",
    )
    parser.add_argument(
        "--max-gap-minutes",
        type=float,
        default=10.0,
        help="Maximum allowable tick/mark cadence interval in minutes (default: 10.0m).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON governance decision artifact.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write human-readable Markdown governance audit report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return 0 if all 8 checklist gates pass (even though live execution is BLOCKED); 1 if any checklist gate fails.",
    )
    return parser


def main() -> int:
    """CLI execution entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args()

    targets = args.targets or None

    harness = ControlledShadowDeploymentHarness(
        required_hours=args.required_hours,
        max_gap_minutes=args.max_gap_minutes,
    )
    report = harness.evaluate(
        campaign_targets=targets,
        operator_approval=args.operator_approval,
        live_lock_override=args.live_lock_override,
    )
    report_dict = report.to_dict()

    print("=" * 76)
    print("STOCK BOT — CONTROLLED SHADOW DEPLOYMENT GATE (SB-PAPER-02.2)")
    print("=" * 76)
    print(f"Governance Verdict   : {report.verdict.value}")
    print(f"Execution Allowed    : {report.allowed} (LIVE EXECUTION STRICTLY LOCKED)")
    print(f"Gate Status          : {report.status}")
    print(f"Evaluation Reason    : {report.reason}")
    print(f"Evaluated At (UTC)   : {report.evaluated_at}")
    print(f"Decision Fingerprint : {report.fingerprint}")
    print("-" * 76)
    print("Deployment Checklist Gates:")
    for gate, passed in report.checklist.items():
        mark = "✓" if passed else "✗"
        print(f"  [{mark}] {gate:<28}: {'PASS' if passed else 'FAIL'}")
    print("-" * 76)
    print("Failed / Blocking Gates:")
    for fg in report.failed_gates:
        print(f"  [!] {fg}")
    print("=" * 76)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report_dict, indent=2, sort_keys=True), encoding="utf-8")
        print(f"Wrote JSON decision artifact to {args.output}")

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        print(f"Wrote Markdown governance report to {args.report_md}")

    if args.strict:
        return 0 if report.verdict is GovernanceVerdict.GOVERNED_BLOCKED else 1

    return 0 if report.verdict is GovernanceVerdict.GOVERNED_BLOCKED else 1


if __name__ == "__main__":
    raise SystemExit(main())

