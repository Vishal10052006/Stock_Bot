"""Fake WebSocket server tests for Phase 1 D1-lite lossless raw recorder."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
import json
import logging
import os
from pathlib import Path
import signal
import threading
import time
from zoneinfo import ZoneInfo

import pyarrow.parquet as pq
import pytest
import websockets.asyncio.server as ws_server

from market_data.recorder.client import ReconnectPolicy, UpstoxRawRecorderClient
from market_data.recorder.proto import MarketDataFeedV3_pb2 as pb
from market_data.recorder.session import RecorderSessionConfig, run_recording_session
from market_data.recorder.universe_loader import ConnectionPlan
from market_data.recorder.writer import DEFAULT_QUEUE_MAXSIZE, RawFrameWriter

IST = ZoneInfo("Asia/Kolkata")


def _build_sample_frame(
    instrument_key: str = "NSE_EQ|INE002A01018",
    *,
    ltp: float = 2500.0,
    ltq: int = 25,
    ltt_ms: int = 1766375100000,
    feed_type: int = pb.live_feed,
) -> bytes:
    msg = pb.FeedResponse()
    msg.type = feed_type
    msg.currentTs = ltt_ms
    feed = msg.feeds[instrument_key]
    feed.requestMode = pb.full_d5
    mff = feed.fullFeed.marketFF
    mff.ltpc.ltp = ltp
    mff.ltpc.ltt = ltt_ms
    mff.ltpc.ltq = ltq
    mff.ltpc.cp = 2490.0
    mff.atp = 2498.5
    mff.vtt = 150_000
    mff.tbq = 5000.0
    mff.tsq = 4500.0
    for lvl in range(5):
        q = mff.marketLevel.bidAskQuote.add()
        q.bidP = ltp - 0.5 * (lvl + 1)
        q.bidQ = 100 + lvl * 10
        q.askP = ltp + 0.5 * (lvl + 1)
        q.askQ = 110 + lvl * 10
    return msg.SerializeToString()


def test_stalled_writer_increments_drops_logs_loudly_and_records_health(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    gate = threading.Event()
    writer_entered = threading.Event()

    def _stall_writer() -> None:
        writer_entered.set()
        gate.wait(timeout=3.0)

    writer = RawFrameWriter(
        raw_root=tmp_path / "raw",
        session_date="2026-12-22",
        queue_maxsize=4,
        flush_batch_rows=1,
        flush_interval_seconds=0.05,
        on_before_batch_write=_stall_writer,
    )
    writer.start()
    sample = _build_sample_frame()

    with caplog.at_level(logging.CRITICAL):
        # Enqueue 1 frame so writer enters _flush_batch and blocks on `gate`
        assert writer.enqueue_frame(conn_id=0, recv_ts_wall_ns=100, recv_ts_mono_ns=100, frame_bytes=sample)
        assert writer_entered.wait(timeout=2.0)

        # Fill bounded queue (size 4) and overflow
        dropped = 0
        for i in range(12):
            ok = writer.enqueue_frame(
                conn_id=0,
                recv_ts_wall_ns=200 + i,
                recv_ts_mono_ns=200 + i,
                frame_bytes=sample,
            )
            if not ok:
                dropped += 1

    gate.set()
    writer.stop(timeout=5.0)

    assert dropped >= 8
    health = writer.health_snapshot()
    assert health["drops"] == dropped
    assert health["drops_per_conn"]["0"] == dropped
    assert any("RAW_QUEUE_FULL" in rec.message for rec in caplog.records)

    events_tbl = pq.read_table(tmp_path / "raw" / "date=2026-12-22" / "session_events.parquet")
    event_types = events_tbl.column("event_type").to_pylist()
    assert "drops" in event_types


def test_burst_rate_zero_drops_at_default_queue_size(tmp_path: Path) -> None:
    """Burst 10,000 protobuf frames (~10x peak 1,000 fps open burst) with 0 drops."""
    writer = RawFrameWriter(
        raw_root=tmp_path / "raw",
        session_date="2026-12-22",
        queue_maxsize=DEFAULT_QUEUE_MAXSIZE,
        flush_batch_rows=500,
        flush_interval_seconds=0.1,
    )
    writer.start()
    sample = _build_sample_frame()
    burst_count = 10_000
    t0 = time.monotonic()
    for i in range(burst_count):
        ok = writer.enqueue_frame(
            conn_id=0,
            recv_ts_wall_ns=1_000_000 + i,
            recv_ts_mono_ns=1_000_000 + i,
            frame_bytes=sample,
        )
        assert ok is True
    writer.stop(timeout=10.0)
    elapsed = time.monotonic() - t0

    health = writer.health_snapshot()
    assert health["drops"] == 0
    assert health["frames"] == burst_count
    assert health["bytes_per_conn"]["0"] > 0
    assert elapsed < 10.0

    parts = sorted((tmp_path / "raw" / "date=2026-12-22" / "conn=0").glob("part-*.parquet"))
    assert len(parts) >= 1
    total_rows = sum(pq.read_table(p).num_rows for p in parts)
    assert total_rows == burst_count


def test_leftover_tmp_quarantined_and_logged_on_startup(tmp_path: Path) -> None:
    date_dir = tmp_path / "raw" / "date=2026-12-22" / "conn=0"
    date_dir.mkdir(parents=True, exist_ok=True)
    # Write one valid prior part (seq 0..1) and one crashed .tmp
    writer0 = RawFrameWriter(raw_root=tmp_path / "raw", session_date="2026-12-22")
    writer0.start()
    writer0.enqueue_frame(conn_id=0, recv_ts_wall_ns=10, recv_ts_mono_ns=10, frame_bytes=_build_sample_frame())
    writer0.enqueue_frame(conn_id=0, recv_ts_wall_ns=11, recv_ts_mono_ns=11, frame_bytes=_build_sample_frame())
    writer0.stop()

    leftover_tmp = date_dir / ".part-000002.parquet.tmp"
    leftover_tmp.write_bytes(b"corrupt_partial_crash_bytes")

    writer1 = RawFrameWriter(raw_root=tmp_path / "raw", session_date="2026-12-22")
    writer1.start()
    writer1.enqueue_frame(conn_id=0, recv_ts_wall_ns=12, recv_ts_mono_ns=12, frame_bytes=_build_sample_frame())
    writer1.stop()

    assert not leftover_tmp.exists()
    quarantined = list((tmp_path / "raw" / "date=2026-12-22" / "quarantine" / "conn=0").glob("*.quarantine.*"))
    assert len(quarantined) == 1

    # Original part-000001 untouched, new part-000002 continues seq at 2
    p1 = pq.read_table(date_dir / "part-000001.parquet")
    p2 = pq.read_table(date_dir / "part-000002.parquet")
    assert p1.column("seq").to_pylist() == [0, 1]
    assert p2.column("seq").to_pylist() == [2]

    health = writer1.health_snapshot()
    assert health["leftover_tmp_quarantined"] == 1
    events_tbl = pq.read_table(tmp_path / "raw" / "date=2026-12-22" / "session_events.parquet")
    assert "leftover_tmp_handled" in events_tbl.column("event_type").to_pylist()


def test_fake_ws_disconnect_resubscribe_and_snapshot_flagging(tmp_path: Path) -> None:
    asyncio.run(_run_fake_ws_disconnect_resubscribe_and_snapshot_flagging(tmp_path))


async def _run_fake_ws_disconnect_resubscribe_and_snapshot_flagging(tmp_path: Path) -> None:
    sub_frames: list[tuple[bool, dict]] = []
    conn_count = 0

    snap_frame = _build_sample_frame(ltp=2500.0, feed_type=pb.initial_feed)
    live_frame_1 = _build_sample_frame(ltp=2501.0, feed_type=pb.live_feed)
    live_frame_2 = _build_sample_frame(ltp=2502.0, feed_type=pb.live_feed)

    async def _handler(ws) -> None:
        nonlocal conn_count
        conn_count += 1
        sub_raw = await ws.recv()
        # Must be sent as binary frame (bytes)
        is_binary = isinstance(sub_raw, (bytes, bytearray))
        sub_json = json.loads(sub_raw.decode("utf-8") if is_binary else sub_raw)
        sub_frames.append((is_binary, sub_json))

        await ws.send(snap_frame)
        if conn_count == 1:
            await ws.send(live_frame_1)
            await ws.close(code=1012, reason="simulated_restart")
        else:
            await ws.send(live_frame_2)
            await asyncio.sleep(0.3)

    async with ws_server.serve(_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}"

        writer = RawFrameWriter(
            raw_root=tmp_path / "raw",
            session_date="2026-12-22",
            instrument_key_to_symbol={"NSE_EQ|INE002A01018": "RELIANCE"},
            flush_batch_rows=1,
            flush_interval_seconds=0.05,
        )
        writer.start()

        # Simulate suspend jump on 3rd clock poll
        wall_calls = 0

        def _fake_wall() -> int:
            nonlocal wall_calls
            wall_calls += 1
            base = 1_766_375_100_000_000_000
            return base + (60_000_000_000 if wall_calls >= 4 else 0)

        plan = ConnectionPlan(conn_id=0, mode_to_keys={"full": ("NSE_EQ|INE002A01018",)})
        client = UpstoxRawRecorderClient(
            connections=[plan],
            writer=writer,
            authorize_fn=lambda: ws_url,
            reconnect_policy=ReconnectPolicy(initial_delay_seconds=0.05, max_delay_seconds=0.1, jitter_seconds=0.01),
            suspend_jump_threshold_seconds=5.0,
            wall_clock_ns=_fake_wall,
        )

        stop_event = asyncio.Event()

        async def _stop_later() -> None:
            for _ in range(50):
                if conn_count >= 2 and writer.current_seq(0) >= 4:
                    break
                await asyncio.sleep(0.05)
            stop_event.set()

        await asyncio.gather(
            client.run(stop_event, suspend_poll_seconds=0.05),
            _stop_later(),
        )
        writer.stop(timeout=5.0)

    assert len(sub_frames) >= 2
    assert all(is_bin for is_bin, _ in sub_frames)
    assert sub_frames[0][1]["method"] == "sub"
    assert sub_frames[0][1]["data"]["mode"] == "full"

    health = writer.health_snapshot()
    assert health["drops"] == 0
    assert health["frames"] == 4
    assert health["disconnects"] >= 1
    assert health["reconnects"] >= 1
    assert health["suspend_events"] >= 1
    assert "RELIANCE" in health["per_symbol_first_last_tick"]

    events = pq.read_table(tmp_path / "raw" / "date=2026-12-22" / "session_events.parquet").to_pylist()
    disconnect_evs = [e for e in events if e["event_type"] == "disconnect"]
    assert disconnect_evs and disconnect_evs[0]["close_code"] == 1012
    assert sum(1 for e in events if e["event_type"] == "snapshot_phase_start") >= 2
    assert any(e["event_type"] == "resubscribe" for e in events)
    assert any(e["event_type"] == "suspend_detected" for e in events)


def test_sigterm_flushes_final_batch_and_dry_run_writes_nothing_permanent(tmp_path: Path) -> None:
    asyncio.run(_run_sigterm_flushes_final_batch_and_dry_run_writes_nothing_permanent(tmp_path))


async def _run_sigterm_flushes_final_batch_and_dry_run_writes_nothing_permanent(tmp_path: Path) -> None:
    sample = _build_sample_frame()

    async def _handler(ws) -> None:
        await ws.recv()
        for _ in range(5):
            await ws.send(sample)
            await asyncio.sleep(0.02)
        await asyncio.sleep(2.0)

    async with ws_server.serve(_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}"

        # 1. Dry-run writes nothing permanent to tmp_path/data
        data_root = tmp_path / "data"
        dry_cfg = RecorderSessionConfig(
            session_date=date(2026, 12, 22),
            universe="nifty50",
            data_root=data_root,
            dry_run=True,
            dry_run_seconds=0.35,
            skip_holidays=False,
        )
        dry_health = await run_recording_session(
            dry_cfg,
            authorize_fn=lambda: ws_url,
            install_signal_handlers=False,
        )
        assert dry_health["status"] == "DRY_RUN_COMPLETE"
        assert dry_health["frames"] >= 5
        assert dry_health["drops"] == 0
        assert not (data_root / "raw").exists()
        assert not (data_root / "health").exists()

        # 2. Live session receiving SIGTERM mid-session flushes final batch cleanly
        live_cfg = RecorderSessionConfig(
            session_date=date(2026, 12, 22),
            universe="nifty50",
            data_root=data_root,
            flush_batch_rows=1000,  # force buffered frames until SIGTERM flush
            flush_interval_seconds=60.0,
            dry_run=False,
            skip_holidays=False,
        )

        async def _send_sigterm_after_frames() -> None:
            await asyncio.sleep(0.35)
            os.kill(os.getpid(), signal.SIGTERM)

        live_health, _ = await asyncio.gather(
            run_recording_session(
                live_cfg,
                authorize_fn=lambda: ws_url,
                now_ist_fn=lambda: datetime(2026, 12, 22, 9, 15, tzinfo=IST),
                install_signal_handlers=True,
            ),
            _send_sigterm_after_frames(),
        )

        assert live_health["frames"] >= 5
        assert live_health["drops"] == 0
        assert (data_root / "health" / "date=2026-12-22" / "session_health.json").exists()
        assert (data_root / "raw" / "date=2026-12-22" / "symbol_key_map.json").exists()
        parts = list((data_root / "raw" / "date=2026-12-22" / "conn=0").glob("part-*.parquet"))
        assert len(parts) >= 1
        assert sum(pq.read_table(p).num_rows for p in parts) == live_health["frames"]
        ev_tbl = pq.read_table(data_root / "raw" / "date=2026-12-22" / "session_events.parquet")
        assert "sigterm_flush" in ev_tbl.column("event_type").to_pylist()


def test_committed_fixture_replay_over_fake_ws_and_cli_exit_codes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    asyncio.run(_run_committed_fixture_replay(tmp_path))

    # CLI --preopen-check returns non-zero when token is missing
    from market_data.recorder.__main__ import main as recorder_main

    monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "")
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    rc = recorder_main(["--preopen-check", "--date", "2026-12-22"])
    assert rc == 1


async def _run_committed_fixture_replay(tmp_path: Path) -> None:
    fixture_path = Path("tests/fixtures/phase1/sample_v3_frames.parquet")
    frames = pq.read_table(fixture_path).column("frame_bytes").to_pylist()
    assert len(frames) == 5

    async def _handler(ws) -> None:
        await ws.recv()
        for fbytes in frames:
            await ws.send(fbytes)
        await asyncio.sleep(0.5)

    async with ws_server.serve(_handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        ws_url = f"ws://127.0.0.1:{port}"
        data_root = tmp_path / "data"
        cfg = RecorderSessionConfig(
            session_date=date(2026, 12, 22),
            universe="nifty50",
            data_root=data_root,
            flush_batch_rows=10,
            flush_interval_seconds=0.05,
            dry_run=False,
            skip_holidays=False,
        )
        stop_ev = asyncio.Event()

        async def _stop_after_5() -> None:
            parts_dir = data_root / "raw" / "date=2026-12-22" / "conn=0"
            for _ in range(60):
                if parts_dir.exists() and sum(pq.read_table(p).num_rows for p in parts_dir.glob("part-*.parquet")) >= 5:
                    break
                await asyncio.sleep(0.05)
            stop_ev.set()

        health, _ = await asyncio.gather(
            run_recording_session(
                cfg,
                authorize_fn=lambda: ws_url,
                now_ist_fn=lambda: datetime(2026, 12, 22, 9, 15, tzinfo=IST),
                install_signal_handlers=False,
                external_stop_event=stop_ev,
            ),
            _stop_after_5(),
        )
        assert health["frames"] == 5
        assert health["drops"] == 0
        assert health["bytes"] > 0
        assert "RELIANCE" in health["per_symbol_first_last_tick"]
        assert "INDIA VIX" in health["per_symbol_first_last_tick"]

