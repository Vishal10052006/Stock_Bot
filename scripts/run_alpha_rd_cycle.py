#!/usr/bin/env python3
"""Post-market Autonomous Alpha R&D Cycle CLI (Department 2).

Strictly firewalled:
- Refuses to run during NSE market guard (08:55-15:40 IST on NSE trading days) unless
  ``--ignore-market-guard`` is passed explicitly.
- Reads anonymized Dev-only diagnostics and proposes 1-2 bounded non-ML variants into
  ``.stock_bot_runtime/hypotheses/variant_queue.json`` (<= 10/week cap).
- Writes plain-English lab memo to ``.stock_bot_runtime/alpha_rd/latest_rd_memo.json``.
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import logging
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from market.data.historical.nse_calendar import is_nse_market_guard_active
from research.alpha_rd_agent import AlphaRDAgent

_IST = ZoneInfo("Asia/Kolkata")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("stock_bot.alpha_rd_cli")


def main(argv: list[str] | None = None, *, now_ist: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run one post-market Alpha R&D cycle (Department 2).")
    parser.add_argument("--ignore-market-guard", action="store_true", help="Allow running during 08:55-15:40 IST for offline tests.")
    parser.add_argument("--offline", action="store_true", help="Skip LLM API call and use deterministic offline fallback.")
    parser.add_argument("--no-arxiv", action="store_true", help="Skip arXiv q-fin.TR HTTP fetch.")
    parser.add_argument("--dry-run", action="store_true", help="Validate proposals and write memo without enqueueing into variant_queue.json.")
    parser.add_argument(
        "--thinking-level",
        choices=("LOW", "MEDIUM", "HIGH"),
        default="MEDIUM",
        help="Gemini 3.8 Flash thinking level (MINIMAL is forbidden).",
    )
    args = parser.parse_args(argv)

    cur_ist = now_ist if now_ist is not None else datetime.now(_IST)
    if cur_ist.tzinfo is None:
        cur_ist = cur_ist.replace(tzinfo=_IST)
    else:
        cur_ist = cur_ist.astimezone(_IST)

    guard_active, guard_reason = is_nse_market_guard_active(cur_ist)
    if not args.ignore_market_guard and guard_active:
        logger.warning("Refusing to run Alpha R&D cycle during NSE market guard (%s, 08:55-15:40 IST).", guard_reason)
        print(json.dumps({"status": "DEFERRED_MARKET_GUARD", "reason": guard_reason}))
        return 0

    agent = AlphaRDAgent()
    memo = agent.run_cycle(
        offline=bool(args.offline),
        fetch_arxiv=not bool(args.no_arxiv),
        dry_run=bool(args.dry_run),
        thinking_level=args.thinking_level,
    )
    print(json.dumps(memo, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
