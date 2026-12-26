#!/usr/bin/env python3
"""DEPRECATED: Legacy RSS autonomous daemon superseded by scripts/run_alpha_rd_cycle.py.

This module is retained only for historical compatibility. Use Department 2
(``scripts/run_alpha_rd_cycle.py`` + ``systemd/stock-bot-alpha-rd.timer``) for
post-market quantitative R&D instead of the legacy RSS loop.

Local autonomous daemon for Stock_Bot backtesting, internet learning, and log maintenance.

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
from datetime import datetime, time as dt_time, timezone
import fcntl
import logging
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from learning.autonomous_background_learner import AutonomousBackgroundLearner
from market.data.historical.nse_calendar import (
    NSE_MARKET_GUARD_END_IST as MARKET_GUARD_END_IST,
    NSE_MARKET_GUARD_START_IST as MARKET_GUARD_START_IST,
    NSETradingCalendar,
    is_nse_market_guard_active,
)

_IST = ZoneInfo("Asia/Kolkata")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("stock_bot.autonomous_daemon")


DEFAULT_LOCK_PATH = PROJECT_ROOT / ".stock_bot_runtime" / "locks" / "autonomous_learning_daemon.lock"


class SingleInstanceLock:
    """Non-blocking fcntl.flock single-instance guard."""

    def __init__(self, lock_path: Path | str = DEFAULT_LOCK_PATH) -> None:
        self.lock_path = Path(lock_path)
        self._fh = None

    def acquire(self) -> bool:
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        fh = self.lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fh.close()
            return False
        fh.seek(0)
        fh.truncate()
        fh.write(f"{os.getpid()}\n")
        fh.flush()
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is not None:
            try:
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                self._fh.close()
            except Exception:
                pass
            self._fh = None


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
    parser.add_argument("--lock-file", default=None, help="Path to single-instance fcntl lock file")
    parser.add_argument(
        "--ignore-market-guard",
        action="store_true",
        help="Bypass the 08:55-15:40 IST NSE market-hours compute isolation guard",
    )
    args = parser.parse_args(argv)

    # Hard safety lock: never enable live broker from the background learning daemon
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"

    lock_path = Path(args.lock_file or os.environ.get("STOCK_BOT_AUTONOMOUS_LOCK_PATH") or DEFAULT_LOCK_PATH)
    instance_lock = SingleInstanceLock(lock_path)
    if not instance_lock.acquire():
        logger.warning("Another autonomous learning daemon instance is already running (lock=%s); exiting cleanly (0) to avoid systemd Restart=on-failure loop.", lock_path)
        return 0

    try:
        learner = AutonomousBackgroundLearner()
        notify = not args.no_notify

        def _emit_research_heartbeat(
            items: int,
            err: str | None = None,
            claimed_status: str = "ACTIVE",
        ) -> None:
            try:
                from maahi.hud.heartbeat import WorkerHeartbeat, write_heartbeat
                from jarvis.config import DEFAULT_RUNTIME_DIR

                now_iso = datetime.now(timezone.utc).isoformat()
                rt_dir = Path(os.getenv("STOCK_BOT_RUNTIME_DIR") or DEFAULT_RUNTIME_DIR)
                write_heartbeat(
                    rt_dir,
                    WorkerHeartbeat(
                        worker="research_bot",
                        pid=os.getpid(),
                        timestamp=now_iso,
                        items_processed=max(1, int(items)),
                        last_output_ts=now_iso,
                        last_error=err,
                        claimed_status=claimed_status,
                    ),
                )
            except Exception:
                pass

        if args.once:
            if not args.ignore_market_guard:
                guard_active, guard_reason = is_nse_market_guard_active()
                if guard_active:
                    logger.info(
                        "NSE market-hours guard active (%s, 08:55-15:40 IST); skipping --once learning cycle.",
                        guard_reason,
                    )
                    _emit_research_heartbeat(1, None, claimed_status="PAUSED_MARKET_HOURS")
                    return 0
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

        last_items = 1
        last_err: str | None = None
        last_guard_logged = False
        while running:
            guard_active, guard_reason = (
                (False, "BYPASSED")
                if args.ignore_market_guard
                else is_nse_market_guard_active()
            )
            if guard_active:
                if not last_guard_logged:
                    logger.info(
                        "NSE market-hours compute guard active (%s, 08:55-15:40 IST); pausing learning/backtests to isolate live capture.",
                        guard_reason,
                    )
                    last_guard_logged = True
                hb_status = "PAUSED_MARKET_HOURS"
                sleep_window = min(interval, 60.0)
            else:
                last_guard_logged = False
                hb_status = "ACTIVE"
                sleep_window = interval
                try:
                    st = run_once(learner, notify=notify)
                    last_items = max(1, int((st or {}).get("cycle_count") or 1))
                    last_err = None
                except Exception as exc:
                    logger.exception("Autonomous cycle failed: %s", exc)
                    last_err = str(exc)[:180]
                    notify_desktop("Stock_Bot: Cycle Error", last_err, enabled=notify)

            _emit_research_heartbeat(last_items, last_err, claimed_status=hb_status)

            slept = 0.0
            hb_elapsed = 0.0
            while running and slept < sleep_window:
                step = min(1.0, sleep_window - slept)
                time.sleep(step)
                slept += step
                hb_elapsed += step
                if hb_elapsed >= 15.0:
                    hb_elapsed = 0.0
                    _emit_research_heartbeat(last_items, last_err, claimed_status=hb_status)

        return 0
    finally:
        instance_lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
