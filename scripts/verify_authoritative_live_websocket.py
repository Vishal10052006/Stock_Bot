#!/usr/bin/env python3
"""Phase 4.15 Genuine Live Read-Only WebSocket Observation Verification Script.

Executes a live, read-only verification of the Authoritative Market Data Pipeline:
1. Connects to Upstox Market Data Feed V3 WebSocket.
2. Subscribes to the 5 approved universe equities: HDFCBANK, BHARTIARTL, ITC, RELIANCE, TCS.
3. Ingests genuine live Protobuf messages.
4. Records raw binary payload SHA-256 hashes, exchange timestamps, host receipt timestamps, and latencies.
5. Persists immutable tick provenance into an isolated verification directory.
6. Computes empirical latency percentiles strictly from persisted timestamp pairs.
7. Zero live broker orders permitted (OBSERVATION_ONLY).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import sys
import time

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from core.environment import load_environment
    load_environment()
except ImportError:
    pass

from candidate_improvement.champion_controller import assert_live_broker_locked
from market.data.ingestion.providers.upstox.config import UpstoxFeedConfig
from market.data.ingestion.providers.upstox.feed import UpstoxMarketFeed
from market.data.ingestion.providers.upstox.generated import MarketDataFeedV3_pb2
from market.data.ingestion.providers.upstox.instrument_mapper import UpstoxInstrumentMapper
from trading.observation.authoritative_pipeline import AuthoritativeMarketDataPipeline
from trading.observation.universe import (
    AUTHORITATIVE_INSTRUMENT_MAP,
    AUTHORITATIVE_UNIVERSE,
    UNIVERSE_CONFIG_HASH,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("verify_live_websocket")


def run_live_verification(
    duration_seconds: float = 10.0,
    max_frames: int = 25,
    storage_dir: Path | str = ".stock_bot_runtime/test_live_observation",
) -> dict:
    """Execute live read-only WebSocket observation test."""
    assert_live_broker_locked()

    storage_path = Path(storage_dir)
    storage_path.mkdir(parents=True, exist_ok=True)

    session_id = f"SESSION-VERIFY-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}"
    pipeline = AuthoritativeMarketDataPipeline(
        session_id=session_id,
        universe=AUTHORITATIVE_UNIVERSE,
        instrument_map=AUTHORITATIVE_INSTRUMENT_MAP,
        storage_dir=storage_path,
        websocket_session_id=f"UPSTOX-WS-VERIFY-{session_id}",
    )

    feed_config = UpstoxFeedConfig.from_env()
    mapper = UpstoxInstrumentMapper(AUTHORITATIVE_INSTRUMENT_MAP)

    feed = UpstoxMarketFeed(
        config=feed_config,
        instrument_mapper=mapper,
        protobuf_module=MarketDataFeedV3_pb2,
    )

    logger.info("Connecting to Upstox Market Data Feed V3...")
    feed.connect()
    logger.info("Connected! Subscribing to approved universe: %s", AUTHORITATIVE_UNIVERSE)
    feed.subscribe(AUTHORITATIVE_UNIVERSE)

    received_frames_count = 0
    accepted_ticks_count = 0
    start_time = time.monotonic()

    try:
        # Ingest frames directly from feed socket
        ws = feed._ws
        if ws is None:
            raise RuntimeError("WebSocket is not connected")

        logger.info("Listening for live Protobuf frames (duration: %.1fs, max_frames: %d)...", duration_seconds, max_frames)
        while time.monotonic() - start_time < duration_seconds and received_frames_count < max_frames:
            try:
                ws.settimeout(2.0)
                raw_message = ws.recv()
                if raw_message is None:
                    continue
                if isinstance(raw_message, str):
                    logger.warning("Received text frame: %s", raw_message[:100])
                    continue

                receipt_dt = datetime.now(timezone.utc)
                received_frames_count += 1
                accepted_recs = pipeline.process_raw_protobuf_frame(
                    raw_bytes=raw_message,
                    receipt_dt=receipt_dt,
                    protobuf_module=MarketDataFeedV3_pb2,
                )
                accepted_ticks_count += len(accepted_recs)
                if accepted_recs:
                    sample = accepted_recs[0]
                    logger.info(
                        "Frame %d: Accepted %d ticks. Sample: %s LTP=%.2f Latency=%.1fms SHA=%s",
                        received_frames_count,
                        len(accepted_recs),
                        sample.symbol,
                        sample.price,
                        sample.latency_ms,
                        sample.payload_hash[:12],
                    )
            except Exception as e:
                # Timeout or transient socket tick gap
                if "timed out" in str(e).lower():
                    logger.info("Waiting for next tick...")
                    continue
                logger.warning("Error reading frame: %s", e)
                break
    finally:
        logger.info("Closing verification feed connection...")
        try:
            feed._ws.close()
        except Exception:
            pass

    telemetry = pipeline.get_telemetry_snapshot()
    stats = pipeline.compute_empirical_latency_statistics()

    result = {
        "session_id": session_id,
        "universe": list(AUTHORITATIVE_UNIVERSE),
        "universe_config_hash": UNIVERSE_CONFIG_HASH,
        "frames_received": received_frames_count,
        "ticks_accepted": accepted_ticks_count,
        "ticks_rejected": telemetry["rejected_tick_count_by_reason"],
        "symbol_freshness": telemetry["symbol_freshness"],
        "completed_candles": telemetry["completed_candle_count_by_symbol"],
        "latency_percentiles": stats.to_dict(),
        "ticks_path": str(pipeline.ticks_path),
        "ticks_file_exists": pipeline.ticks_path.exists(),
        "ticks_persisted_count": len(pipeline.ticks_path.read_text().splitlines()) if pipeline.ticks_path.exists() else 0,
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "live_broker_locked": True,
    }

    return result


if __name__ == "__main__":
    res = run_live_verification(duration_seconds=8.0, max_frames=20)
    print("\n" + "=" * 80)
    print("PHASE 4.15 GENUINE LIVE WEBSOCKET OBSERVATION RESULT:")
    print("=" * 80)
    print(json.dumps(res, indent=2))
