"""End-to-end D2 decoder + fake-WS capture + deterministic replay candle parity tests."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd
import pyarrow.parquet as pq
import pytest
import websockets.asyncio.server as ws_server

from core.data_pipeline import ParquetDataPipeline
from market_data.candles_bridge import TickCandleBridge, candles_sha256
from market_data.contracts.decoded_schema import validate_decoded_table
from market_data.decode import CLEANING_VERSION, decode_raw_day, depth_wide_to_long_table
from market_data.recorder.client import ReconnectPolicy, UpstoxRawRecorderClient
from market_data.recorder.proto import MarketDataFeedV3_pb2 as pb
from market_data.recorder.universe_loader import ConnectionPlan
from market_data.recorder.writer import RawFrameWriter
from market_data.replay import replay_day, verify_live_vs_replay_candle_parity
import prediction_engine.lob_logger as lob_mod
from trading.market_structure.microstructure_engine import extract_upstox_v3_ticks

IST = ZoneInfo("Asia/Kolkata")


def _encode_frame(
    *,
    entries: list[tuple[str, float, int, int, int]],  # (ikey, ltp, ltq, vtt, ts_ms)
    feed_type: int = pb.live_feed,
    crossed_book: bool = False,
) -> bytes:
    msg = pb.FeedResponse()
    msg.type = feed_type
    msg.currentTs = entries[0][4]
    for ikey, ltp, ltq, vtt, ts_ms in entries:
        feed = msg.feeds[ikey]
        feed.requestMode = pb.full_d5
        mff = feed.fullFeed.marketFF
        mff.ltpc.ltp = ltp
        mff.ltpc.ltt = ts_ms
        mff.ltpc.ltq = ltq
        mff.ltpc.cp = round(ltp - 5.0, 2)
        mff.atp = round(ltp - 0.5, 2)
        mff.vtt = vtt
        mff.tbq = 2500.0
        mff.tsq = 2400.0
        for lvl in range(5):
            q = mff.marketLevel.bidAskQuote.add()
            if crossed_book and lvl == 0:
                q.bidP = ltp + 1.0
                q.askP = ltp - 1.0
            else:
                q.bidP = round(ltp - 0.25 * (lvl + 1), 2)
                q.askP = round(ltp + 0.25 * (lvl + 1), 2)
            q.bidQ = 100 * (lvl + 1)
            q.askQ = 120 * (lvl + 1)
        bar1 = mff.marketOHLC.ohlc.add()
        bar1.interval = "I1"
        bar1.open = ltp - 0.5
        bar1.high = ltp + 0.5
        bar1.low = ltp - 1.0
        bar1.close = ltp
        bar1.vol = max(1, ltq)
        bar1.ts = (ts_ms // 60_000) * 60_000
    return msg.SerializeToString()


def test_fake_ws_record_decode_idempotency_and_live_replay_parity(tmp_path: Path) -> None:
    """Full pipeline: fake WS -> raw Parquet -> D2 decode -> Polars/DuckDB -> replay == live parity."""
    data_root = tmp_path / "data"
    session_date = "2026-12-24"
    key_to_sym = {
        "NSE_EQ|INE002A01018": "RELIANCE",
        "NSE_EQ|INE467B01029": "TCS",
    }

    t0 = datetime(2026, 12, 24, 9, 15, 0, tzinfo=IST)
    t0_ms = int(t0.timestamp() * 1000)

    # Multi-symbol synthetic session spanning 09:15..09:26 IST (crossed 2x 5m & 11x 1m buckets)
    raw_payloads: list[bytes] = []
    live_bridge = TickCandleBridge(timeframes=(1, 5))

    vtt_rel = 0
    vtt_tcs = 0
    for m_idx in range(12):
        for s_offset, ltq in ((5, 100), (35, 150)):
            ts_ms = t0_ms + (m_idx * 60 + s_offset) * 1000
            vtt_rel += ltq
            vtt_tcs += ltq * 2
            rel_px = 2500.0 + m_idx * 0.8 + (0.2 if s_offset == 35 else -0.1)
            tcs_px = 3900.0 - m_idx * 0.5 + (0.3 if s_offset == 35 else 0.0)
            frame = _encode_frame(
                entries=[
                    ("NSE_EQ|INE002A01018", rel_px, ltq, vtt_rel, ts_ms),
                    ("NSE_EQ|INE467B01029", tcs_px, ltq * 2, vtt_tcs, ts_ms),
                ],
                feed_type=pb.initial_feed if (m_idx == 0 and s_offset == 5) else pb.live_feed,
            )
            raw_payloads.append(frame)

            # Live candle builder consuming the exact same stream synchronously
            for ikey, ltp, q, vtt in (
                ("NSE_EQ|INE002A01018", rel_px, ltq, vtt_rel),
                ("NSE_EQ|INE467B01029", tcs_px, ltq * 2, vtt_tcs),
            ):
                live_bridge.process_tick(
                    {
                        "symbol": key_to_sym[ikey],
                        "ltp": ltp,
                        "ltq": q,
                        "vtt": vtt,
                        "ltt_ms": ts_ms,
                        "current_ts_ms": ts_ms,
                        "recv_ts_wall_ns": ts_ms * 1_000_000,
                    }
                )
    live_bridge.flush()
    live_candles = live_bridge.to_dataframes()

    async def _run_fake_ws() -> None:
        stop_ev = asyncio.Event()

        async def _handler(ws) -> None:
            _ = await ws.recv()  # Binary sub payload
            for payload in raw_payloads:
                await ws.send(payload)
            await stop_ev.wait()

        async with ws_server.serve(_handler, "127.0.0.1", 0) as srv:
            port = srv.sockets[0].getsockname()[1]
            writer = RawFrameWriter(
                raw_root=data_root / "raw",
                session_date=session_date,
                instrument_key_to_symbol=key_to_sym,
                flush_batch_rows=10,
                flush_interval_seconds=0.1,
            )
            writer.start()
            plan = ConnectionPlan(
                conn_id=0,
                mode_to_keys={"full": ("NSE_EQ|INE002A01018", "NSE_EQ|INE467B01029")},
            )
            client = UpstoxRawRecorderClient(
                connections=[plan],
                writer=writer,
                authorize_fn=lambda: f"ws://127.0.0.1:{port}",
                reconnect_policy=ReconnectPolicy(initial_delay_seconds=0.05, max_delay_seconds=0.1, jitter_seconds=0.0),
            )

            async def _wait_and_stop() -> None:
                deadline = asyncio.get_running_loop().time() + 5.0
                while writer.health_snapshot()["frames"] < len(raw_payloads):
                    if asyncio.get_running_loop().time() >= deadline:
                        break
                    await asyncio.sleep(0.02)
                stop_ev.set()

            stopper = asyncio.create_task(_wait_and_stop())
            try:
                await client.run(stop_ev)
            finally:
                stop_ev.set()
                await stopper
                writer.stop()

    asyncio.run(_run_fake_ws())

    # 1. Decode once & twice -> verify byte-identical Parquet outputs & B1 schemas
    res1 = decode_raw_day(
        session_date,
        raw_root=data_root / "raw",
        output_root=data_root,
        symbol_key_map=key_to_sym,
    )
    res2 = decode_raw_day(
        session_date,
        raw_root=data_root / "raw",
        output_root=data_root,
        symbol_key_map=key_to_sym,
    )
    assert res1.file_hashes == res2.file_hashes
    assert res1.cleaning_version == CLEANING_VERSION
    assert res1.ticks_rows == len(raw_payloads) * 2
    assert res1.depth_rows == len(raw_payloads) * 2

    ticks_tbl = pq.read_table(res1.ticks_path)
    depth_tbl = pq.read_table(res1.depth_path)
    ohlc_tbl = pq.read_table(res1.ohlc_path)
    rejects_tbl = pq.read_table(res1.rejects_path)
    validate_decoded_table("ticks", ticks_tbl, require_cleaning_version=True)
    validate_decoded_table("depth_wide", depth_tbl, require_cleaning_version=True)
    validate_decoded_table("depth", depth_wide_to_long_table(depth_tbl), require_cleaning_version=True)
    validate_decoded_table("ohlc", ohlc_tbl, require_cleaning_version=True)
    validate_decoded_table("rejects", rejects_tbl, require_cleaning_version=True)

    # 2. Verify Polars + DuckDB ParquetDataPipeline queries ticks + depth seamlessly
    pipe = ParquetDataPipeline()
    pl_ticks = pipe.load_polars(f"{data_root}/ticks/date={session_date}/*.parquet", symbols=["RELIANCE"], timestamp_col="ltt_ms")
    pl_depth = pipe.load_polars(f"{data_root}/depth/date={session_date}/*.parquet", symbols=["TCS"], timestamp_col="event_ts")
    assert pl_ticks.height == len(raw_payloads)
    assert pl_depth.height == len(raw_payloads)
    assert (pl_depth["depth_count"] == 5).all()

    # 3. Replay from decoded + raw -> assert 100% bit-identical parity against live_candles
    rep_dec = replay_day(session_date, data_root=data_root, source="decoded", write_outputs=True)
    parity = verify_live_vs_replay_candle_parity(live_candles, rep_dec.candles_by_tf)
    assert parity.passed is True, parity.mismatches
    assert parity.missing_bars == 0 and parity.extra_bars == 0
    assert parity.max_ohlcv_abs_diff == 0.0
    assert parity.live_sha256 == parity.replay_sha256

    # Negative check: perturbing replay candle fails parity check cleanly
    bad_replay = {tf: df.copy() for tf, df in rep_dec.candles_by_tf.items()}
    bad_replay[5].loc[0, "close"] += 0.01
    bad_parity = verify_live_vs_replay_candle_parity(live_candles, bad_replay)
    assert bad_parity.passed is False
    assert bad_parity.max_ohlcv_abs_diff >= 0.009

    # 4. Also test replay from data/lob_logs/<date>/ using ParquetDataPipeline + ParquetLOBLogger
    lob_logger = lob_mod.ParquetLOBLogger(base_dir=data_root / "lob_logs")
    for payload in raw_payloads:
        msg = pb.FeedResponse.FromString(payload)
        for tick in extract_upstox_v3_ticks(msg):
            # Map instrument key to matching live symbol for parity comparison
            sym_mapped = type(tick)(
                symbol=key_to_sym[tick.symbol],
                timestamp_ms=tick.timestamp_ms,
                ltp=tick.ltp,
                ltq=tick.ltq,
                vtt=tick.vtt,
                bids=tick.bids,
                asks=tick.asks,
                vwap_hint=tick.vwap_hint,
            )
            lob_logger.enqueue_tick(sym_mapped)
    lob_logger.flush()
    lob_logger.stop(timeout=2.0)

    rep_lob = replay_day(session_date, data_root=data_root, source="lob_logs")
    parity_lob = verify_live_vs_replay_candle_parity(live_candles, rep_lob.candles_by_tf)
    assert parity_lob.passed is True, parity_lob.mismatches
    assert parity_lob.max_ohlcv_abs_diff == 0.0

    # Verify DuckDB direct query on data/lob_logs/
    with duckdb.connect(":memory:") as con:
        lob_cnt = con.execute("SELECT COUNT(*) FROM read_parquet(?)", [f"{data_root}/lob_logs/{session_date}/*.parquet"]).fetchone()[0]
    assert lob_cnt == len(raw_payloads) * 2


def test_decoder_flags_crossed_book_and_zero_price_without_silently_ignoring(tmp_path: Path) -> None:
    raw_root = tmp_path / "raw"
    out_root = tmp_path / "out"
    ts_ms = int(datetime(2026, 12, 24, 9, 20, 0, tzinfo=IST).timestamp() * 1000)

    good_frame = _encode_frame(entries=[("NSE_EQ|INE002A01018", 2500.0, 10, 100, ts_ms)])
    crossed_frame = _encode_frame(entries=[("NSE_EQ|INE002A01018", 2501.0, 10, 110, ts_ms + 1000)], crossed_book=True)
    zero_frame = _encode_frame(entries=[("NSE_EQ|INE002A01018", 0.0, 0, 110, ts_ms + 2000)])

    writer = RawFrameWriter(
        raw_root=raw_root,
        session_date="2026-12-24",
        instrument_key_to_symbol={"NSE_EQ|INE002A01018": "RELIANCE"},
        flush_batch_rows=10,
    )
    writer.start()
    for i, frame in enumerate((good_frame, crossed_frame, zero_frame)):
        writer.enqueue_frame(conn_id=0, recv_ts_wall_ns=(ts_ms + i * 1000) * 1_000_000, recv_ts_mono_ns=100 + i, frame_bytes=frame)
    writer.stop()

    res = decode_raw_day(
        "2026-12-24",
        raw_root=raw_root,
        output_root=out_root,
        symbol_key_map={"NSE_EQ|INE002A01018": "RELIANCE"},
    )
    assert res.ticks_rows == 2  # zero_frame dropped, good & crossed LTPC kept
    assert res.depth_rows == 1  # crossed book rejected from clean depth table
    assert res.rejects_rows == 2
    assert res.per_symbol_rejects["RELIANCE"]["CROSSED_OR_LOCKED_BOOK"] == 1
    assert res.per_symbol_rejects["RELIANCE"]["ZERO_OR_NEGATIVE_PRICE"] == 1
