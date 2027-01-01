#!/usr/bin/env python3
"""STOCK_BOT — CLI Entrypoint for Process Supervised Daily Observation Scheduler."""

import argparse
import logging
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.observation.supervisor import ProcessSupervisor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [SUPERVISOR] %(message)s",
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-restarts", type=int, default=5, help="Max restarts per window (default: 5)")
    parser.add_argument("--window", type=float, default=300.0, help="Restart window seconds (default: 300.0)")
    parser.add_argument("--backoff", type=float, default=5.0, help="Initial restart backoff seconds (default: 5.0)")
    parser.add_argument("--max-backoff", type=float, default=60.0, help="Max backoff seconds (default: 60.0)")
    args = parser.parse_args()

    supervisor = ProcessSupervisor(
        repo_root=REPO_ROOT,
        max_restarts=args.max_restarts,
        restart_window_seconds=args.window,
        initial_backoff_seconds=args.backoff,
        max_backoff_seconds=args.max_backoff,
    )
    return supervisor.run()


if __name__ == "__main__":
    sys.exit(main())
