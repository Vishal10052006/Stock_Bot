#!/usr/bin/env python3
"""Run Live Shadow Production Cutover & Deployment Signoff Gate CLI (SB-PAPER-04.1).

Evaluates live shadow session evidence against Phase 26 Controlled Deployment
Governance and generates authoritative production cutover signoff reports.

Usage:
    python scripts/trading/run_shadow_production_gate.py \
        [--session-dir .stock_bot_runtime/sessions/SHADOW_SESSION_20261019] \
        [--sessions-base-dir .stock_bot_runtime/sessions] \
        [--operator-approval] \
        [--min-soak-hours 12.0] \
        [--min-cycles 1000] \
        [--output shadow_production_signoff.json] \
        [--report-md shadow_production_signoff.md] \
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

from trading.paper.shadow_production_gate import (
    ShadowProductionGate,
    ShadowProductionGateStatus,
    ShadowProductionSignoffReport,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_production_gate")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for shadow production gate evaluation."""
    parser = argparse.ArgumentParser(
        description="Run Live Shadow Production Cutover & Deployment Signoff Gate (SB-PAPER-04.1)."
    )
    parser.add_argument(
        "targets",
        nargs="*",
        type=Path,
        help="Optional session directories to evaluate.",
    )
    parser.add_argument(
        "--session-dir",
        type=Path,
        default=None,
        help="Path to specific shadow session directory to evaluate.",
    )
    parser.add_argument(
        "--sessions-base-dir",
        type=Path,
        default=None,
        help="Base directory containing multiple shadow session directories.",
    )
    parser.add_argument(
        "--operator-approval",
        action="store_true",
        default=False,
        help="Confirm explicit human-in-the-loop operator approval for production cutover.",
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
        help="Permit partial session reconciliations without failing the gate (default: True).",
    )
    parser.add_argument(
        "--no-allow-partial-sessions",
        dest="allow_partial_sessions",
        action="store_false",
        help="Require full 100%% window coverage for all sessions.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Output directory for generated signoff artifacts.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON signoff report.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write Markdown signoff report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 0 if cutover is certified (ready=True); exit code 1 if blocked or failed.",
    )
    return parser


def run_production_gate_cli(argv: list[str] | None = None) -> int:
    """Execute the shadow production gate CLI runner."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    session_dirs: list[Path] = []
    if args.targets:
        session_dirs.extend([p.resolve() for p in args.targets])
    if args.session_dir:
        session_dirs.append(args.session_dir.resolve())

    gate = ShadowProductionGate(
        repo_root=REPO_ROOT,
        min_soak_hours=args.min_soak_hours,
        min_cycles=args.min_cycles,
        allow_partial_sessions=args.allow_partial_sessions,
    )

    report = gate.evaluate(
        session_dirs=session_dirs if session_dirs else None,
        sessions_base_dir=args.sessions_base_dir,
        operator_approval=args.operator_approval,
        output_dir=args.output_dir,
    )

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON production signoff to: %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown production signoff to: %s", args.report_md)

    print("=" * 80)
    print("STOCK_BOT LIVE SHADOW PRODUCTION CUTOVER & DEPLOYMENT SIGNOFF (SB-PAPER-04.1)")
    print("=" * 80)
    print(f"Gate Status        : {report.status.value}")
    print(f"Cutover Certified  : {report.ready}")
    print(f"Live Broker Lock   : {report.live_locked} (Allowed: {report.allowed})")
    print(f"Deployment Gate    : {report.deployment_decision}")
    print(f"Operator Approval  : {report.operator_approval}")
    print(f"Sessions Evaluated : {report.total_sessions_evaluated} (Pass: {report.passed_sessions}, Partial: {report.partial_sessions}, Fail: {report.failed_sessions})")
    print(f"Cumulative Soak    : {report.cumulative_soak_hours:.2f} hrs across {report.total_cycles_processed:,} cycles")
    print(f"Net Realized P&L   : ₹{report.cumulative_realized_pnl:+,.2f}")
    print(f"Protected Memory   : {report.protected_memory_hash[:16]}... (Verified)")
    print(f"Champion Model     : {report.champion_model_version} ({report.champion_model_hash[:16]}...)")
    print(f"Signoff Fingerprint: {report.fingerprint}")
    print("=" * 80)

    if args.strict:
        if not report.ready:
            logger.error("Strict check failed: Production cutover is not ready (status=%s, failed_gates=%s)", report.status.value, report.failed_gates)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_production_gate_cli())
