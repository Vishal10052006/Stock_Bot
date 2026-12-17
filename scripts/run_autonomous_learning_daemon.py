#!/usr/bin/env python3
"""Local autonomous daemon for Stock_Bot backtesting, internet learning, and log maintenance.

Runs in observation-only mode (live broker strictly locked), performs:
1. Internet news/catalyst learning
2. SL/Target outcome learning
3. Multi-strategy backtesting + rolling walk-forward OOS evaluation
4. Automatic runtime log rotation

Sends desktop notifications (via notify-send when available) and logs cycle
summaries so you always know what the bot is doing in the background.
"""
from __future__ import annotations

import argparse
import logging
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from learning.autonomous_background_learner import AutonomousBackgroundLearner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("stock_bot.autonomous_daemon")


def notify_desktop(title: str, body: str, *, enabled: bool = True) -> None:
    """Send a best-effort Linux desktop notification without failing if headless."""
    if not enabled:
        return
    notify_bin = shutil.which("notify-send")
    if not notify_bin:
        return
    try:
        subprocess.run(
            [notify_bin, "--app-name=Stock_Bot", title, body],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3.0,
        )
    except Exception:
        pass


def run_once(learner: AutonomousBackgroundLearner, *, notify: bool = True) -> dict:
    """Execute one autonomous learning + backtesting cycle with status notifications."""
    logger.info("Starting Stock_Bot backtesting & internet learning cycle...")
    notify_desktop(
        "Stock_Bot: Background Learning Started",
        "Running internet news scan, SL/Target outcome review, and walk-forward backtesting...",
        enabled=notify,
    )
    status = learner.run_cycle()
    best = status.get("best_strategy") or {}
    best_name = best.get("name", "None")
    best_score = best.get("composite_score", "N/A")
    net_info = status.get("internet_learning", {})
    new_insights = net_info.get("new_insights", 0)
    cycle_num = status.get("cycle_count", "?")

    summary = (
        f"Cycle #{cycle_num} complete in {status.get('duration_ms', 0)} ms | "
        f"Best Strategy: {best_name} (Score {best_score}) | "
        f"New internet insights: {new_insights}"
    )
    logger.info(summary)
    notify_desktop("Stock_Bot: Cycle Complete", summary, enabled=notify)
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Stock_Bot Autonomous Learning & Backtesting Daemon")
    parser.add_argument("--interval", type=float, default=900.0, help="Seconds between cycles (default: 900s / 15m)")
    parser.add_argument("--once", action="store_true", help="Run a single cycle and exit")
    parser.add_argument("--no-notify", action="store_true", help="Disable desktop notifications")
    args = parser.parse_args(argv)

    # Hard safety lock: never enable live broker from the background learning daemon
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"

    learner = AutonomousBackgroundLearner()
    notify = not args.no_notify

    if args.once:
        run_once(learner, notify=notify)
        return 0

    running = True

    def _handle_signal(signum, _frame) -> None:
        nonlocal running
        logger.info("Received signal %s; shutting down autonomous daemon cleanly.", signum)
        running = False

    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    interval = max(30.0, float(args.interval))
    logger.info("Stock_Bot Autonomous Daemon online (interval=%.0fs, observation-only).", interval)
    while running:
        try:
            run_once(learner, notify=notify)
        except Exception as exc:
            logger.exception("Autonomous cycle failed: %s", exc)
            notify_desktop("Stock_Bot: Cycle Error", str(exc)[:180], enabled=notify)

        slept = 0.0
        while running and slept < interval:
            step = min(1.0, interval - slept)
            time.sleep(step)
            slept += step

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
