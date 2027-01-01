#!/usr/bin/env python3
"""Mock Upstox V3 Tick & Depth Replay Script for Order Flow & Liquidity Heatmap.

Usage:
  .venv/bin/python scripts/replay_microstructure_ticks.py --symbol RELIANCE --url http://127.0.0.1:8766
  .venv/bin/python scripts/replay_microstructure_ticks.py --offline  # In-process verification
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
import urllib.request

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from trading.market_structure.microstructure_engine import MicrostructureRegistry


def build_replay_frames(symbol: str = "RELIANCE", base_price: float = 1246.0) -> list[dict]:
    """Generate realistic Upstox V3 full-depth frames showcasing walls, spoofs, absorption, imbalance, and sweeps."""
    now_ms = int(time.time() * 1000) - 60_000
    frames: list[dict] = []

    for step in range(45):
        ts_ms = now_ms + step * 1000
        # Price path: steady climb -> wall at 1250 -> spoof pull -> sweep above 1250 -> snapback
        if step < 15:
            ltp = round(base_price + step * 0.25, 2)
        elif step < 25:
            ltp = round(base_price + 3.5 + (step % 2) * 0.1, 2)  # Pinned near 1249.5 (absorption zone)
        elif step == 28:
            ltp = round(base_price + 4.4, 2)  # Liquidity sweep above 1250 wall
        elif step == 30:
            ltp = round(base_price + 3.2, 2)  # Snapback below wall
        else:
            ltp = round(base_price + 3.0 - (step - 30) * 0.15, 2)

        bids = [{"price": round(ltp - 0.1 - i * 0.25, 2), "qty": 400 + i * 50, "orders": 4 + i} for i in range(5)]
        asks = [{"price": round(ltp + 0.1 + i * 0.25, 2), "qty": 380 + i * 40, "orders": 3 + i} for i in range(5)]

        # Inject Bid Imbalance (> 3:1) during early accumulation
        if 4 <= step <= 8:
            for b in bids:
                b["qty"] *= 4.0

        # Inject Ask Liquidity Wall at base_price + 4.0 (1250.00)
        if 10 <= step <= 13:
            asks[2] = {"price": round(base_price + 4.0, 2), "qty": 4800.0, "orders": 12}
        # Spoof pull at step 14 (drops >70% within 3s without fill)
        elif step == 14:
            asks[2] = {"price": round(base_price + 4.0, 2), "qty": 250.0, "orders": 1}

        # Re-form genuine Ask Wall at 1250.00 before step 28 sweep
        if 24 <= step <= 27:
            asks[2] = {"price": round(base_price + 4.0, 2), "qty": 5200.0, "orders": 18}

        ltq = 3200.0 if 18 <= step <= 22 else 350.0
        frames.append(
            {
                "symbol": symbol,
                "timestamp_ms": ts_ms,
                "ltp": ltp,
                "ltq": ltq,
                "bids": bids,
                "asks": asks,
            }
        )
    return frames


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Replay synthetic Upstox V3 ticks to Microstructure Engine")
    parser.add_argument("--symbol", default="RELIANCE")
    parser.add_argument("--url", default="http://127.0.0.1:8766")
    parser.add_argument("--delay", type=float, default=0.35)
    parser.add_argument("--offline", action="store_true", help="Run in-process without HTTP server")
    args = parser.parse_args(argv)

    frames = build_replay_frames(symbol=args.symbol)
    if args.offline:
        reg = MicrostructureRegistry(event_log_dir=None)
        from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick
        total_events = 0
        for fr in frames:
            tick = NormalizedTick(
                symbol=fr["symbol"],
                timestamp_ms=fr["timestamp_ms"],
                ltp=fr["ltp"],
                ltq=fr["ltq"],
                bids=tuple(DepthLevel(**b) for b in fr["bids"]),
                asks=tuple(DepthLevel(**a) for a in fr["asks"]),
            )
            evs = reg.ingest_tick(tick)
            total_events += len(evs)
            for ev in evs:
                print(f"[{ev['time_ist']}] {ev['event_type']} @ {ev['price']}: {ev['summary']}")
        snap = reg.get_snapshot(args.symbol)
        print("Offline Replay Metrics:", json.dumps(snap["metrics"], indent=2))
        print("Total Events Detected:", total_events)
        return 0

    endpoint = args.url.rstrip("/") + "/api/microstructure/ingest"
    print(f"Streaming {len(frames)} frames for {args.symbol} -> {endpoint}")
    for fr in frames:
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(fr).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            out = json.loads(resp.read().decode("utf-8"))
            for ev in out.get("events") or []:
                print(f"[{ev['time_ist']}] {ev['event_type']} @ {ev['price']}: {ev['summary']}")
        time.sleep(args.delay)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
