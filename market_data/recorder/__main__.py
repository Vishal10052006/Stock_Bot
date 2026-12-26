"""CLI entrypoint for Phase 1 raw market-data recorder and pre-open check.

Usage:
    python -m market_data.recorder --date today --universe nifty50 --dry-run
    python -m market_data.recorder --preopen-check
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date, datetime, time as dt_time
import json
import logging
import sys
from zoneinfo import ZoneInfo

from core.environment import load_environment
from market_data.recorder.auth import redact_secret
from market_data.recorder.preopen_check import run_preopen_health_check
from market_data.recorder.session import RecorderSessionConfig, run_recording_session

IST = ZoneInfo("Asia/Kolkata")


def _parse_date(raw: str) -> date:
    if raw.strip().lower() == "today":
        return datetime.now(IST).date()
    return date.fromisoformat(raw.strip())


def _parse_hhmm(raw: str) -> dt_time:
    parts = raw.strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Expected HH:MM time, got {raw!r}")
    return dt_time(int(parts[0]), int(parts[1]))


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Stock_Bot Phase 1 Upstox V3 Raw Frame Recorder")
    parser.add_argument("--date", default="today", help="Session date YYYY-MM-DD or 'today' (IST)")
    parser.add_argument(
        "--universe",
        default="nifty50",
        choices=["nifty50", "nifty100"],
        help="Universe to record (default: nifty50 until full session zero-drop review)",
    )
    parser.add_argument("--dry-run", action="store_true", help="Record briefly and write nothing permanent")
    parser.add_argument("--dry-run-seconds", type=float, default=60.0, help="Duration for --dry-run")
    parser.add_argument("--preopen-check", action="store_true", help="Run 08:55 IST pre-open health check")
    parser.add_argument("--start-ist", default="09:00", help="IST session start HH:MM (default: 09:00)")
    parser.add_argument("--stop-ist", default="15:35", help="IST session stop HH:MM (default: 15:35)")
    parser.add_argument("--force", action="store_true", help="Record even on NSE holidays/weekends")
    parser.add_argument("--max-keys-per-conn", type=int, default=500, help="Max instruments per WS connection")
    parser.add_argument("--min-free-gb", type=float, default=2.0, help="Pre-open minimum free disk GiB")
    return parser


def main(argv: list[str] | None = None) -> int:
    load_environment(override=False)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    args = build_arg_parser().parse_args(argv)
    target_date = _parse_date(args.date)

    if args.preopen_check:
        report = run_preopen_health_check(
            universe=args.universe,
            as_of_date=target_date,
            min_free_gb=args.min_free_gb,
        )
        print(json.dumps(report.to_dict(), indent=2))
        return 0 if report.passed else 1

    cfg = RecorderSessionConfig(
        session_date=target_date,
        universe=args.universe,
        max_keys_per_connection=args.max_keys_per_conn,
        start_time_ist=_parse_hhmm(args.start_ist),
        stop_time_ist=_parse_hhmm(args.stop_ist),
        dry_run=bool(args.dry_run),
        dry_run_seconds=float(args.dry_run_seconds),
        skip_holidays=not bool(args.force),
    )
    try:
        health = asyncio.run(run_recording_session(cfg))
    except Exception as exc:
        print(redact_secret(f"Recorder error: {exc}"), file=sys.stderr)
        return 1

    print(json.dumps(health, indent=2, sort_keys=True))
    return 0 if int(health.get("drops", 0)) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
