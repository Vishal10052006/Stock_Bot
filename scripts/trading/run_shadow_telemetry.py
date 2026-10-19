#!/usr/bin/env python3
"""Run Real-Time Telemetry, Heartbeat Streaming & Alerting CLI (SB-PAPER-03.3).

Provides CLI inspection and evaluation of live shadow session telemetry:
1. Validates monotonic sequencing and replay-safety of events.jsonl, alerts.jsonl, and heartbeats.jsonl.
2. Checks alert thresholds (INFO, WARNING, CRITICAL, EMERGENCY).
3. Evaluates heartbeat gaps and stream health.
4. Synthesizes authoritative JSON and Markdown session telemetry summaries with SHA-256 fingerprints.

Usage:
    python scripts/trading/run_shadow_telemetry.py \
        --session-dir .stock_bot_runtime/sessions/SHADOW_SESSION_20261019 \
        [--output telemetry_summary.json] \
        [--report-md telemetry_summary.md] \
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

from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowTelemetryEngine,
    ShadowTelemetrySummary,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_shadow_telemetry")


def build_arg_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser for telemetry inspection and reporting."""
    parser = argparse.ArgumentParser(
        description="Inspect and evaluate shadow paper session telemetry (SB-PAPER-03.3)."
    )
    parser.add_argument(
        "--session-dir",
        type=Path,
        required=True,
        help="Path to session directory containing 'telemetry' subdirectory.",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default=None,
        help="Explicit session ID (defaults to session directory name).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Path to write JSON telemetry summary.",
    )
    parser.add_argument(
        "--report-md",
        type=Path,
        default=None,
        help="Path to write Markdown telemetry report.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit code 1 if any CRITICAL or EMERGENCY alerts exist, or health is CRITICAL/BLOCKED.",
    )
    return parser


def run_telemetry_cli(argv: list[str] | None = None) -> int:
    """Execute the telemetry CLI runner."""
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    session_dir = args.session_dir.resolve()
    if not session_dir.is_dir():
        logger.error("Session directory not found: %s", session_dir)
        return 1

    session_id = args.session_id or session_dir.name
    telemetry_dir = session_dir / "telemetry"

    if not telemetry_dir.is_dir():
        logger.error("Telemetry directory not found at: %s", telemetry_dir)
        return 1

    engine = ShadowTelemetryEngine(
        session_id=session_id,
        output_dir=session_dir,
    )

    summary = engine.generate_summary()

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(summary.to_dict(), indent=2), encoding="utf-8")
        logger.info("Saved JSON telemetry summary to: %s", args.output)

    if args.report_md:
        args.report_md.parent.mkdir(parents=True, exist_ok=True)
        args.report_md.write_text(summary.to_markdown(), encoding="utf-8")
        logger.info("Saved Markdown telemetry summary to: %s", args.report_md)

    logger.info(
        "Telemetry Summary for Session '%s': Events=%d, Alerts=%d (Crit=%d, Emer=%d), Heartbeats=%d, Health=%s",
        summary.session_id,
        summary.total_events,
        summary.total_alerts,
        summary.critical_alerts,
        summary.emergency_alerts,
        summary.total_heartbeats,
        summary.final_health_state.value,
    )

    if args.strict:
        if summary.emergency_alerts > 0 or summary.critical_alerts > 0:
            logger.error("Strict mode failure: %d critical/emergency alerts detected",
                         summary.emergency_alerts + summary.critical_alerts)
            return 1
        if summary.final_health_state in (HeartbeatState.CRITICAL, HeartbeatState.BLOCKED):
            logger.error("Strict mode failure: Health state is %s", summary.final_health_state.value)
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(run_telemetry_cli())
