#!/usr/bin/env python3
"""M20.1 — Unified Startup Launcher for MAAHI (JARVIS Mode).

One controlled startup command initializes the runtime, connects the real-market
data feed, boots the unified dashboard, and reports component health.

Live broker order routing remains fail-closed (broker_orders = 0).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import signal
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

try:
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

from maahi.orchestrator import MaahiOrchestrator


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Boot MAAHI Autonomous Trading OS (JARVIS Mode)"
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Dashboard host interface (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Dashboard port (default: 8765)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Real-market feed polling cadence in seconds (default: 1.0)",
    )
    parser.add_argument(
        "--lifecycle-cadence",
        type=float,
        default=60.0,
        help="Daily lifecycle evaluation cadence in seconds (default: 60.0)",
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="Run preflight checks and exit without launching services",
    )
    args = parser.parse_args()

    orchestrator = MaahiOrchestrator(
        repo_root=REPO_ROOT,
        host=args.host,
        port=args.port,
        interval=args.interval,
        lifecycle_cadence=args.lifecycle_cadence,
    )

    print("=" * 68)
    print("  MAAHI — AUTONOMOUS TRADING RESEARCH OS (JARVIS MODE)")
    print("=" * 68)
    print("Preflight validation...")
    preflight = orchestrator.preflight_check()
    for name, ok in preflight.get("checks", {}).items():
        status_tag = "[PASS]" if ok else "[WARN]"
        print(f"  {status_tag:<8} {name}")

    if args.preflight_only:
        print(f"\nPreflight Status: {preflight['status']}")
        return 0 if preflight["passed"] else 1

    print("\nBooting Maahi Runtime...")
    report = orchestrator.start()
    print(f"Runtime Status   : {report['status']}")
    print(f"Dashboard URL    : http://{args.host}:{args.port}/")
    print(f"Execution Safety : Fail-Closed (Live broker orders: 0)")
    print(f"Feed Cadence     : {args.interval}s real-market cadence")
    print("\nSupervised Components:")
    for comp in report.get("components", []):
        health_icon = "●" if comp["healthy"] else "○"
        print(f"  {health_icon} {comp['name']:<28} [{comp['status']}] - {comp['details']}")

    print("\nMaahi is running. Press Ctrl+C to safely shut down.")
    print("=" * 68)

    def handle_signal(sig, frame):
        print("\nInitiating safe shutdown...")
        orchestrator.stop()
        print("All Maahi services stopped cleanly.")
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        handle_signal(signal.SIGINT, None)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
