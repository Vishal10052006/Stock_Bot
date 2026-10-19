#!/usr/bin/env python3
"""Unified Paper Session Validator CLI (SB-PAPER-01.3.10).

Validates complete end-to-end invariants of a unified paper-trading session:
1. Append-only event journal schema, sequencing, and monotonic ordering.
2. Setup and order state machine transition integrity.
3. Account ledger and virtual session equity reconciliation.
4. Summary SHA-256 fingerprint verification.
5. Strict broker order isolation (zero live broker orders).

Usage:
    python scripts/validate_unified_paper_session.py <session_dir_or_journal> [--allow-partial] [--output report.json]

Exit Codes:
    0: PASS (All validation gates satisfied)
    1: FAIL (Defects, corruption, lifecycle violations, or accounting mismatch)
    2: PARTIAL (Incomplete session coverage when --allow-partial is set)
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.session_validator import (
    SessionValidationStatus,
    validate_unified_paper_session,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("validate_unified_paper_session")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "session_target",
        help="Path to session directory or session journal file (*.jsonl)",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        default=False,
        help="Allow unfinalized or partial session without failing immediately (returns exit 2).",
    )
    parser.add_argument(
        "--session-id",
        default=None,
        help="Optional expected session ID to verify against artifacts.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Optional path to output JSON validation report file.",
    )
    parser.add_argument(
        "--markdown-report",
        default=None,
        help="Optional path to output Markdown validation report file.",
    )
    args = parser.parse_args()

    target_path = Path(args.session_target)
    if not target_path.exists():
        print(f"[VALIDATION FAIL] Target path does not exist: {target_path}", file=sys.stderr)
        return 1

    report = validate_unified_paper_session(
        target_path,
        allow_partial=args.allow_partial,
        expected_session_id=args.session_id,
    )

    # Optional report persistence
    if args.output:
        out_p = Path(args.output)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(
            json.dumps(report.to_dict(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )

    if args.markdown_report:
        md_p = Path(args.markdown_report)
        md_p.parent.mkdir(parents=True, exist_ok=True)
        md_p.write_text(report.to_markdown(), encoding="utf-8")

    # Console display
    print("=" * 72)
    print("STOCK BOT — UNIFIED PAPER SESSION VALIDATOR (SB-PAPER-01.3.10)")
    print("=" * 72)
    print(f"Session ID           : {report.session_id}")
    print(f"Validation Status    : {report.status.value}")
    print(f"Is Finalized         : {report.is_finalized}")
    print(f"Is Partial           : {report.is_partial}")
    if report.metrics:
        m = report.metrics
        print(f"Journal Events       : {m.total_journal_events:,}")
        print(f"Setups Admitted      : {m.admitted_setups:,}")
        print(f"Orders Filled        : {m.orders_filled:,}")
        print(f"Trades Completed     : {m.positions_closed:,}")
        print(f"Open Positions End   : {m.open_positions_end:,}")
        print(f"Starting Equity      : ₹{m.initial_equity:,.2f}")
        print(f"Ending Equity        : ₹{m.final_equity:,.2f}")
        print(f"Realized P&L         : ₹{m.realized_pnl:+,.2f}")
        print(f"Win Rate             : {m.win_rate * 100:.2f}% ({m.win_count}W / {m.loss_count}L)")
        print(f"Exit Reasons         : {m.exit_reasons}")

    if report.issues:
        print("-" * 72)
        print(f"DEFECTS FOUND ({len(report.issues)}):")
        for issue in report.issues:
            print(f"  ❌ {issue}")

    if report.warnings:
        print("-" * 72)
        print(f"WARNINGS ({len(report.warnings)}):")
        for warning in report.warnings:
            print(f"  ⚠️  {warning}")

    print("=" * 72)

    if report.status is SessionValidationStatus.PASS:
        return 0
    elif report.status is SessionValidationStatus.PARTIAL:
        return 2
    else:
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
