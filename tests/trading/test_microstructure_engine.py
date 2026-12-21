"""Unit tests for the Real-Time Market Microstructure, Order Flow, and Heatmap Engine."""

from __future__ import annotations

import json
from pathlib import Path

from trading.market_structure.microstructure_engine import (
    DepthLevel,
    InstrumentMicrostructureEngine,
    MicrostructureRegistry,
    NormalizedTick,
    extract_upstox_v3_ticks,
)


def test_quote_and_tick_rule_cvd_and_vwap_profile(tmp_path: Path) -> None:
    eng = InstrumentMicrostructureEngine("RELIANCE", tick_size=0.05, event_log_dir=tmp_path)
    bids = (DepthLevel(1000.0, 200), DepthLevel(999.5, 200))
    asks = (DepthLevel(1000.5, 200), DepthLevel(1001.0, 200))

    # 1. Aggressive buy at ask (1000.5 >= 1000.5) -> +500
    eng.process_tick(NormalizedTick("RELIANCE", 1_700_000_001_000, 1000.5, 500, bids=bids, asks=asks))
    # 2. Aggressive sell at bid (1000.0 <= 1000.0) -> -200
    eng.process_tick(NormalizedTick("RELIANCE", 1_700_000_002_000, 1000.0, 200, bids=bids, asks=asks))
    # 3. Inside spread uptick (1000.2 > 1000.0) -> Tick Rule +300
    eng.process_tick(NormalizedTick("RELIANCE", 1_700_000_003_000, 1000.2, 300, bids=bids, asks=asks))

    snap = eng.get_snapshot()
    m = snap["metrics"]
    assert m["cvd"] == 600.0
    assert m["candle_delta"] == 600.0
    assert m["vwap"] > 1000.0
    assert m["poc"] > 0
    assert m["vah"] >= m["poc"] >= m["val"] > 0


def test_upstox_v3_full_and_full_d30_extraction_and_zero_depth_safety() -> None:
    # 30-level depth payload + zero/empty depth level safety
    d30_quotes = [
        {"bidP": 2500.0 - i * 0.5, "bidQ": 100 + i * 10, "noOfBidOrders": 2, "askP": 2500.5 + i * 0.5, "askQ": 120 + i * 10, "noOfAskOrders": 3}
        for i in range(30)
    ]
    d30_quotes.append({"bidP": 0.0, "bidQ": 0.0, "askP": 0.0, "askQ": 0.0})
    payload = {
        "feeds": {
            "NSE_EQ|INE002A01018": {
                "fullFeed": {
                    "marketFF": {
                        "ltpc": {"ltp": 2500.5, "ltq": 150, "ltt": 1700000005000},
                        "vtt": 10500,
                        "marketLevel": {"bidAskQuote": d30_quotes},
                    }
                }
            },
            "NSE_EQ|ZERO_DEPTH": {
                "ltpc": {"ltp": 100.0, "ltq": 10, "ltt": 1700000005000}
            },
        }
    }
    ticks = extract_upstox_v3_ticks(payload)
    assert len(ticks) == 2
    assert len(ticks[0].bids) == 30
    assert len(ticks[0].asks) == 30
    assert ticks[1].bids == () and ticks[1].asks == ()


def test_wall_spoof_pull_imbalance_sweep_and_jsonl_logging(tmp_path: Path) -> None:
    eng = InstrumentMicrostructureEngine("TCS", tick_size=0.05, event_log_dir=tmp_path)
    base_ms = 1_700_000_000_000

    # Normal depth baseline
    normal_bids = tuple(DepthLevel(3500.0 - i * 0.5, 200.0) for i in range(5))
    normal_asks = tuple(DepthLevel(3500.5 + i * 0.5, 200.0) for i in range(5))
    for i in range(5):
        eng.process_tick(NormalizedTick("TCS", base_ms + i * 500, 3500.2, 50.0, bids=normal_bids, asks=normal_asks))

    # Inject Ask Wall (5000 >> 3 * 200) -> LIQUIDITY_WALL + IMBALANCE (ask > 3x bid)
    wall_asks = (DepthLevel(3500.5, 200.0), DepthLevel(3501.0, 5000.0)) + normal_asks[2:]
    evs1 = eng.process_tick(NormalizedTick("TCS", base_ms + 3000, 3500.2, 50.0, bids=normal_bids, asks=wall_asks))
    ev_types = {e["event_type"] for e in evs1}
    assert "LIQUIDITY_WALL" in ev_types
    assert "IMBALANCE" in ev_types

    # Pull >70% within 2 seconds without price reaching 3501.0 -> SPOOF_PULL
    pulled_asks = (DepthLevel(3500.5, 200.0), DepthLevel(3501.0, 100.0)) + normal_asks[2:]
    evs2 = eng.process_tick(NormalizedTick("TCS", base_ms + 4500, 3500.2, 20.0, bids=normal_bids, asks=pulled_asks))
    assert any(e["event_type"] == "SPOOF_PULL" for e in evs2)

    # Re-introduce wall at 3502.0, spike above it, then snap back within 15s -> LIQUIDITY_SWEEP
    wall2_asks = (DepthLevel(3500.5, 200.0), DepthLevel(3501.0, 200.0), DepthLevel(3501.5, 200.0), DepthLevel(3502.0, 5500.0), DepthLevel(3502.5, 200.0))
    eng.process_tick(NormalizedTick("TCS", base_ms + 10_000, 3500.4, 40.0, bids=normal_bids, asks=wall2_asks))
    eng.process_tick(NormalizedTick("TCS", base_ms + 12_000, 3502.5, 100.0, bids=normal_bids, asks=wall2_asks))
    evs3 = eng.process_tick(NormalizedTick("TCS", base_ms + 15_000, 3501.0, 100.0, bids=normal_bids, asks=wall2_asks))
    assert any(e["event_type"] == "LIQUIDITY_SWEEP" for e in evs3)

    # Verify JSONL event file written
    jsonl_files = list(tmp_path.glob("events_*.jsonl"))
    assert len(jsonl_files) == 1
    lines = [json.loads(line) for line in jsonl_files[0].read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) >= 3


def test_absorption_and_nonblocking_registry(tmp_path: Path) -> None:
    reg = MicrostructureRegistry(event_log_dir=tmp_path)
    bids = (DepthLevel(500.0, 100), DepthLevel(499.5, 100))
    asks = (DepthLevel(500.5, 100), DepthLevel(501.0, 100))
    base_ms = 1_700_000_000_000

    all_evs: list[dict] = []
    for i in range(8):
        all_evs.extend(reg.ingest_tick(NormalizedTick("SBIN", base_ms + i * 500, 500.5, 50.0, bids=bids, asks=asks)))
    # Heavy volume (>2x avg) pinned at 500.5 -> ABSORPTION
    all_evs.extend(reg.ingest_tick(NormalizedTick("SBIN", base_ms + 4500, 500.5, 1200.0, bids=bids, asks=asks)))
    assert any(e["event_type"] == "ABSORPTION" for e in all_evs)

    # Non-blocking enqueue must return immediately
    reg.enqueue_upstox_feed_nonblocking({"feeds": {"SBIN": {"ltpc": {"ltp": 500.6, "ltq": 25, "ltt": base_ms + 5000}}}})
    snap = reg.get_snapshot("SBIN")
    assert snap["authority"] == "OBSERVATION_ONLY"
    assert snap["metrics"]["ltp"] >= 500.5
