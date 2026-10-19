#!/usr/bin/env python3
"""Run Live Shadow Session Ingestion & Execution Controller CLI (SB-PAPER-03.1).

Usage:
    python scripts/trading/run_shadow_session_controller.py \
        [--target-date 2026-10-19] \
        [--snapshot .stock_bot_runtime/sessions/V1_11_3_LIVE_PREFLIGHT/operator_snapshot.json] \
        [--session-dir .stock_bot_runtime/sessions/SHADOW_SESSION_20261019] \
        [--output shadow_session_report.json] \
        [--report-md shadow_session_report.md] \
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

from trading.paper.shadow_session_controller import (
    PreMarketVerificationBlockedError,
    ShadowCycleStatus,
    ShadowSessionConfig,
    ShadowSessionController,
    ShadowSessionReport,
    ShadowSessionState,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_session_controller")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for live shadow controller."""
    parser = argparse.ArgumentParser(
        description="Run Live Shadow Session Ingestion & Execution Controller (SB-PAPER-03.1)."
    )
    parser.add_argument(
        "--target-date",
        type=str,
        default=None,
        help="Target session date in ISO format YYYY-MM-DD (defaults to next eligible NSE trading day).",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default=None,
        help="Explicit session ID identifier (defaults to SHADOW_SESSION_YYYYMMDD).",
    )
    parser.add_argument(
        "--session-dir",
        type=Path,
        default=None,
        help="Custom base session directory for shadow logs and journals.",
    )
    parser.add_argument(
        "--snapshot",
        type=Path,
        default=None,
        help="Path to operator snapshot JSON artifact to ingest.",
    )
    parser.add_argument(
        "--snapshot-dir",
        type=Path,
        default=None,
        help="Directory containing chronological snapshots to batch-ingest.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON shadow session audit report.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write human-readable Markdown shadow audit report.",
    )
    parser.add_argument(
        "--no-premarket-enforce",
        action="store_true",
        help="Bypass fail-closed premarket verification (strictly for testing).",
    )
    parser.add_argument(
        "--max-future-skew-seconds",
        type=float,
        default=2.0,
        help="Maximum permitted future skew in seconds (default: 2.0; set negative to disable).",
    )
    parser.add_argument(
        "--allow-simulated",
        action="store_true",
        help="Allow simulated snapshot playback without requiring live market exchange hours.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return 0 only if post-session validation verdict is PASS or PARTIAL; exit with 1 otherwise.",
    )
    return parser


def main() -> int:
    """CLI execution entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args()

    skew = args.max_future_skew_seconds if args.max_future_skew_seconds >= 0 else None

    cfg = ShadowSessionConfig(
        target_date=args.target_date,
        session_id=args.session_id,
        base_output_dir=args.session_dir.parent if args.session_dir else None,
        max_future_skew_seconds=skew,
        require_live_market=not args.allow_simulated,
        enforce_premarket_gate=not args.no_premarket_enforce,
        broker_execution=False,
    )

    controller = ShadowSessionController(config=cfg, repo_root=REPO_ROOT)

    try:
        controller.initialize_session()
    except PreMarketVerificationBlockedError as exc:
        logger.error("Pre-market verification blocked session: %s", exc)
        print("=" * 80)
        print("STOCK_BOT SHADOW SESSION BLOCKED (SB-PAPER-03.1)")
        print(f"Reason: {exc}")
        print("=" * 80)
        return 1

    snapshots_to_process: list[Path] = []
    if args.snapshot:
        snapshots_to_process.append(args.snapshot)
    if args.snapshot_dir and args.snapshot_dir.is_dir():
        found = sorted(args.snapshot_dir.glob("*.json"))
        snapshots_to_process.extend(found)

    for snap_p in snapshots_to_process:
        cycle_res = controller.ingest_snapshot(snap_p)
        logger.info(
            "Cycle %s: status=%s admitted=%d filled=%d open=%d equity=%.2f (%s) - %s",
            cycle_res.cycle_id,
            cycle_res.status.value,
            cycle_res.admitted_setups_count,
            cycle_res.filled_orders_count,
            cycle_res.open_positions_count,
            cycle_res.current_equity,
            snap_p.name,
            cycle_res.message,
        )

    # Finalize session and validate
    report = controller.finalize_session()

    # Print summary banner
    print("=" * 80)
    print(f"STOCK_BOT LIVE SHADOW SESSION REPORT ({report.code_version})")
    print("=" * 80)
    print(f"Session ID             : {report.session_id}")
    print(f"Target Date            : {report.target_date}")
    print(f"State                  : {report.state.value}")
    print(f"Pre-Market Status      : {report.premarket_status}")
    print(f"Validation Verdict     : {report.validation_verdict} (is_partial={report.is_partial})")
    print(f"Cycles Processed       : {report.cycles_processed}")
    print(f"Duplicates Filtered    : {report.duplicate_snapshots_filtered}")
    print(f"Setups Admitted        : {report.total_setups_admitted}")
    print(f"Orders Filled          : {report.total_orders_filled}")
    print(f"Positions Closed       : {report.total_positions_closed}")
    print(f"Final Virtual Equity   : ₹{report.final_equity:,.2f} (PnL: ₹{report.realized_pnl:+,.2f})")
    print(f"Session Directory      : {report.session_output_dir}")
    print(f"Broker Live Locked     : {report.live_locked} (STOCK_BOT_LIVE_BROKER_ENABLED=false)")
    print(f"Audit Fingerprint      : {report.fingerprint}")
    print("=" * 80)

    # Write requested outputs
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON report to %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(report.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown report to %s", args.report_md)

    if args.strict:
        return 0 if report.validation_verdict in ("PASS", "PARTIAL") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
