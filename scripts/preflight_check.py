#!/usr/bin/env python3
"""One-command preflight health check for live Upstox V3 scalping, PAPER_TRADING=True, model, and LOB logging."""

from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import urllib.request
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from prediction_engine.config import ScalpingConfig
from prediction_engine.models import ScalpingPredictor

IST = ZoneInfo("Asia/Kolkata")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scalping & LOB Live Health Check")
    parser.add_argument("--url", default="http://127.0.0.1:8766")
    args = parser.parse_args(argv)
    base = args.url.rstrip("/")

    ok = True
    cfg = ScalpingConfig()
    print(f"1. PAPER_TRADING config     : {cfg.paper_trading} (max_trades/day={cfg.max_trades_per_day}, cooldown={cfg.per_symbol_cooldown_minutes}m)")
    if not cfg.paper_trading:
        ok = False

    pred = ScalpingPredictor.load_default(cfg)
    print(f"2. ScalpingPredictor model  : {'LOADED' if pred is not None else 'MISSING'}")
    if pred is None:
        ok = False

    try:
        with urllib.request.urlopen(f"{base}/api/scalping/state", timeout=4.0) as r:
            st = json.loads(r.read().decode("utf-8"))
        guard = st.get("guardrails") or {}
        print(f"3. /api/scalping/state      : paper_trading={guard.get('paper_trading')} | active={len(st.get('active_trades') or [])} | closed={len(st.get('closed_trades') or [])}")
        if guard.get("paper_trading") is not True:
            ok = False
    except Exception as exc:
        print(f"3. /api/scalping/state      : FAIL ({exc})")
        ok = False

    try:
        with urllib.request.urlopen(f"{base}/api/scalping/watchlist", timeout=4.0) as r:
            wl = json.loads(r.read().decode("utf-8"))
        stocks = wl.get("stocks_in_play") or []
        nonzero = [s for s in stocks if float(s.get("ltp") or 0) > 0]
        print(
            f"4. /api/scalping/watchlist  : nifty_ltp={wl.get('nifty_ltp')} | nifty_vwap={wl.get('nifty_vwap')} | "
            f"regime={wl.get('nifty_regime')} | live_symbols={len(nonzero)}/{len(stocks)} | refresh={wl.get('last_refresh_ist')}"
        )
        if not nonzero:
            ok = False
    except Exception as exc:
        print(f"4. /api/scalping/watchlist  : FAIL ({exc})")
        ok = False

    today_dir = REPO_ROOT / "data" / "lob_logs" / datetime.now(IST).strftime("%Y-%m-%d")
    pq_files = sorted(today_dir.glob("*.parquet")) if today_dir.exists() else []
    print(f"5. Parquet LOB logs         : {len(pq_files)} files in {today_dir}")
    if not pq_files:
        ok = False

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
