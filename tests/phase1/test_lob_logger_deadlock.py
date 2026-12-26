"""Regression tests for P0 LOB logger deadlock fix and live capture pipeline wiring."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime
from pathlib import Path
import threading
from zoneinfo import ZoneInfo

import duckdb
import polars as pl
import pyarrow.parquet as pq
import pytest

from core.data_pipeline import ParquetDataPipeline
from market_data.recorder.proto import MarketDataFeedV3_pb2 as pb
import prediction_engine.lob_logger as lob_mod
from trading.market_structure.microstructure_engine import extract_upstox_v3_ticks

IST = ZoneInfo("Asia/Kolkata")


def _make_full_depth_feed_response(
    *,
    ts_ms: int,
    include_vix: bool = True,
    include_nifty_fut: bool = True,
) -> pb.FeedResponse:
    resp = pb.FeedResponse()
    resp.type = pb.live_feed
    resp.currentTs = ts_ms

    for sym_key, base_px in (("NSE_EQ|INE002A01018", 2500.0),):
        feed = resp.feeds[sym_key]
        feed.requestMode = pb.full_d5
        mff = feed.fullFeed.marketFF
        mff.ltpc.ltp = base_px
        mff.ltpc.ltt = ts_ms
        mff.ltpc.ltq = 25
        mff.ltpc.cp = base_px - 10.0
        mff.atp = base_px - 1.5
        mff.vtt = 150_000
        for lvl in range(5):
            q = mff.marketLevel.bidAskQuote.add()
            q.bidP = base_px - 0.5 * (lvl + 1)
            q.bidQ = 100 + lvl * 10
            q.askP = base_px + 0.5 * (lvl + 1)
            q.askQ = 110 + lvl * 10

    if include_nifty_fut:
        fut = resp.feeds["NSE_FO|58875"]
        fut.requestMode = pb.full_d5
        fmff = fut.fullFeed.marketFF
        fmff.ltpc.ltp = 24250.0
        fmff.ltpc.ltt = ts_ms
        fmff.ltpc.ltq = 50
        fmff.ltpc.cp = 24200.0
        fmff.atp = 24240.0
        fmff.vtt = 500_000
        for lvl in range(5):
            q = fmff.marketLevel.bidAskQuote.add()
            q.bidP = 24250.0 - 0.5 * (lvl + 1)
            q.bidQ = 200 + lvl * 10
            q.askP = 24250.0 + 0.5 * (lvl + 1)
            q.askQ = 210 + lvl * 10

    if include_vix:
        vix = resp.feeds["NSE_INDEX|India VIX"]
        vix.requestMode = pb.full_d5
        iff = vix.fullFeed.indexFF
        iff.ltpc.ltp = 14.25
        iff.ltpc.ltt = ts_ms
        iff.ltpc.ltq = 0
        iff.ltpc.cp = 14.10

    return resp


def test_global_lob_logger_cold_and_8_thread_concurrency_within_3s(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cold init and 8-thread concurrent access to get_global_lob_logger() must never deadlock."""
    monkeypatch.setattr(lob_mod, "_GLOBAL_LOB_LOGGER", None)
    monkeypatch.setattr(lob_mod, "_GLOBAL_LOB_HEALTH_MONITOR", None)

    # 1. Cold single-thread initialization under 3s watchdog
    with ThreadPoolExecutor(max_workers=1) as pool:
        fut = pool.submit(lob_mod.get_global_lob_logger)
        logger_cold = fut.result(timeout=3.0)
    assert isinstance(logger_cold, lob_mod.ParquetLOBLogger)
    logger_cold.stop(timeout=1.0)

    # 2. Re-reset and hammer from 8 threads simultaneously behind a barrier under 3s timeout
    monkeypatch.setattr(lob_mod, "_GLOBAL_LOB_LOGGER", None)
    monkeypatch.setattr(lob_mod, "_GLOBAL_LOB_HEALTH_MONITOR", None)
    barrier = threading.Barrier(8)

    def _worker():
        barrier.wait(timeout=2.0)
        lg = lob_mod.get_global_lob_logger()
        hm = lob_mod.get_global_lob_health_monitor()
        return id(lg), id(hm)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_worker) for _ in range(8)]
        results = []
        for f in futs:
            try:
                results.append(f.result(timeout=3.0))
            except FutureTimeoutError:  # pragma: no cover
                pytest.fail("Deadlock detected in concurrent get_global_lob_logger() initialization")

    assert len({r[0] for r in results}) == 1
    assert len({r[1] for r in results}) == 1
    lob_mod.get_global_lob_logger().stop(timeout=1.0)


def test_enqueue_100_synthetic_full_depth_ticks_including_nifty_fut_and_vix(tmp_path: Path) -> None:
    """Enqueue 100 synthetic Upstox V3 frames, flush zstd Parquet, verify depth_count == 5 & DuckDB queryability."""
    monitor = lob_mod.LOBDepthHealthMonitor(incident_log_path=tmp_path / "incidents.jsonl")
    logger = lob_mod.ParquetLOBLogger(
        base_dir=tmp_path / "lob_logs",
        compression="zstd",
        health_monitor=monitor,
    )
    base_ms = int(datetime(2026, 12, 23, 9, 20, 0, tzinfo=IST).timestamp() * 1000)

    total_enqueued = 0
    for idx in range(100):
        resp = _make_full_depth_feed_response(ts_ms=base_ms + idx * 1000)
        ticks = extract_upstox_v3_ticks(resp)
        assert len(ticks) == 3
        total_enqueued += logger.enqueue_ticks(ticks)

    assert total_enqueued == 300
    logger.flush()
    logger.stop(timeout=3.0)
    assert logger.dropped_ticks == 0

    day_dir = tmp_path / "lob_logs" / "2026-12-23"
    assert day_dir.is_dir()

    rel_pq = day_dir / "RELIANCE.parquet"
    fut_pq = day_dir / "NIFTY_FUT.parquet"
    vix_pq = day_dir / "INDIA_VIX.parquet"
    assert rel_pq.is_file() and rel_pq.stat().st_size > 0
    assert fut_pq.is_file() and fut_pq.stat().st_size > 0
    assert vix_pq.is_file() and vix_pq.stat().st_size > 0
    assert not (day_dir / "NSE_EQ_INE002A01018.parquet").exists()
    assert not (day_dir / "NSE_FO_58875.parquet").exists()
    assert not (day_dir / "NSE_INDEX_INDIA_VIX.parquet").exists()

    # Verify zstd compression & depth_count == 5 for full-depth equity and NIFTY_FUT
    for path in (rel_pq, fut_pq):
        meta = pq.ParquetFile(path).metadata
        assert meta.num_rows == 100
        assert meta.row_group(0).column(0).compression.lower() == "zstd"
        df = pl.read_parquet(path)
        assert (df["depth_count"] == 5).all()
        assert (df["bid_p_1"] > 0).all()
        assert (df["ask_p_5"] > df["ask_p_1"]).all()

    # Verify Polars + DuckDB query works seamlessly
    pipe = ParquetDataPipeline()
    queried = pipe.load_polars(
        f"{day_dir}/*.parquet",
        symbols=["NIFTY_FUT"],
        timestamp_col="timestamp_ms",
    )
    assert queried.height == 100
    assert (queried["depth_count"] == 5).all()

    # Quick SQL check directly via DuckDB
    with duckdb.connect(":memory:") as con:
        cnt = con.execute("SELECT COUNT(*) FROM read_parquet(?)", [f"{day_dir}/*.parquet"]).fetchone()[0]
    assert cnt == 300
