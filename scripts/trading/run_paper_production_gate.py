#!/usr/bin/env python3
"""Run Paper Trading Production Readiness Gate CLI (SB-PAPER-02.1).

Usage:
    python scripts/trading/run_paper_production_gate.py [CAMPAIGN_OR_SESSION_DIRS...] \
        [--required-hours 12.0] [--max-gap-minutes 10.0] \
        [--output report.json] [--report-md signoff.md] [--strict-exit-code]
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

from trading.paper.production_gate import (
    PaperProductionReadinessGate,
    PaperReadinessGateStatus,
    evaluate_paper_production_readiness,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_paper_production_gate")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build command-line parser for paper production readiness evaluation."""
    parser = argparse.ArgumentParser(
        description="Run Paper Trading Production Readiness Gate & Audit Signoff (SB-PAPER-02.1)."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        type=Path,
        help="One or more paper soak campaign directories, session folders, or journal files.",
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
        help="Path to write JSON readiness evidence artifact.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write human-readable Markdown signoff report.",
    )
    parser.add_argument(
        "--strict-exit-code",
        action="store_true",
        help="Return 0 for PASS, 2 for PARTIAL, 1 for BLOCKED/FAIL.",
    )
    return parser


def main() -> int:
    """CLI execution entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args()

    targets = args.targets or None

    gate = PaperProductionReadinessGate(
        required_hours=args.required_hours,
        max_gap_minutes=args.max_gap_minutes,
    )
    report = gate.evaluate(campaign_targets=targets)
    report_dict = report.to_dict()

    print("=" * 76)
    print("STOCK BOT — PAPER TRADING PRODUCTION READINESS GATE (SB-PAPER-02.1)")
    print("=" * 76)
    print(f"Overall Status       : {report.status.value}")
    print(f"Production Ready     : {report.ready}")
    print(f"Live Lock Enforced   : {report.live_locked} (BROKER ORDERING LOCKED)")
    print(f"Market Hours Soak    : {report.total_market_hours_observed:.2f}h / {args.required_hours:.2f}h required")
    print(f"Live Broker Orders   : {report.total_broker_orders} (Strict Invariant == 0)")
    print(f"Champion Model Hash  : {report.champion_model_hash[:16]}...")
    print(f"Protected Memory Hash: {report.protected_memory_hash[:16]}...")
    print(f"Evidence Fingerprint : {report.fingerprint}")
    print("-" * 76)
    print("Individual Gates Evaluation:")
    for g in report.gates:
        mark = "✓" if g.passed else "✗"
        print(f"  [{mark}] {g.name:<36}: {g.status:<7} ({g.evidence})")
    print("=" * 76)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report_dict, indent=2, sort_keys=True), encoding="utf-8")
        print(f"Wrote JSON evidence to {args.output}")

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        print(f"Wrote Markdown report to {args.report_md}")

    if args.strict_exit_code:
        if report.status is PaperReadinessGateStatus.PASS:
            return 0
        elif report.status is PaperReadinessGateStatus.PARTIAL:
            return 2
        else:
            return 1

    return 0 if report.status is PaperReadinessGateStatus.PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
