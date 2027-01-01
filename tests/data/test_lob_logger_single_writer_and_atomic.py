"""Tests for ParquetLOBLogger single-writer cross-process lock, atomic writes, and corruption quarantine."""

from __future__ import annotations

import logging
import os
import time

import pyarrow.parquet as pq

from prediction_engine.lob_logger import ParquetLOBLogger
from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick


def _make_tick(symbol: str = "INFY", ts_ms: int = 1798430400000, ltp: float = 1520.5) -> NormalizedTick:
    return NormalizedTick(
        symbol=symbol,
        timestamp_ms=ts_ms,
        ltp=ltp,
        ltq=10,
        vtt=1000,
        bids=(DepthLevel(price=ltp - 0.5, qty=50, orders=2),),
        asks=(DepthLevel(price=ltp + 0.5, qty=40, orders=1),),
        vwap_hint=ltp,
    )


def test_second_lob_logger_contending_lock_enters_noop_mode(tmp_path, caplog) -> None:
    lock_file = tmp_path / "lob_parquet_writer.lock"
    lob_dir = tmp_path / "lob_logs"

    owner = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file)
    try:
        assert owner.is_write_enabled is True
        assert lock_file.exists()
        assert lock_file.read_text(encoding="utf-8").strip() == str(os.getpid())

        owner.enqueue_tick(_make_tick("INFY", ltp=1500.0))
        written = owner.flush()
        assert written == 1

        day_dirs = [p for p in lob_dir.iterdir() if p.is_dir()]
        assert len(day_dirs) == 1
        parquet_file = day_dirs[0] / "INFY.parquet"
        assert parquet_file.exists()
        mtime_before = parquet_file.stat().st_mtime_ns
        rows_before = pq.read_table(parquet_file).num_rows
        assert rows_before == 1

        with caplog.at_level(logging.WARNING, logger="prediction_engine.lob_logger"):
            contender = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file)
        try:
            assert contender.is_write_enabled is False
            assert any(
                f"LOB Parquet writer lock held by PID {os.getpid()}; disabling duplicate writes in this process"
                in rec.getMessage()
                for rec in caplog.records
            )
            contender.start()
            assert contender._worker_thread is None
            assert contender.enqueue_tick(_make_tick("INFY", ltp=1510.0)) is False
            assert contender.flush() == 0
            assert contender.written_ticks == 0

            # Existing Parquet file must remain untouched
            assert parquet_file.stat().st_mtime_ns == mtime_before
            assert pq.read_table(parquet_file).num_rows == 1
        finally:
            contender.stop()
    finally:
        owner.stop()


def test_env_flag_disables_lob_parquet_writes(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("STOCK_BOT_LOB_PARQUET_WRITE", "false")
    lob_dir = tmp_path / "lob_logs"
    lock_file = tmp_path / "lob_parquet_writer.lock"
    logger = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file)
    try:
        assert logger.is_write_enabled is False
        assert not lock_file.exists()
        assert logger.enqueue_tick(_make_tick("TCS")) is False
        assert logger.flush() == 0
        assert not lob_dir.exists()
    finally:
        logger.stop()


def test_atomic_writes_leave_no_tmp_residue_and_valid_parquet(tmp_path) -> None:
    lob_dir = tmp_path / "lob_logs"
    logger = ParquetLOBLogger(base_dir=lob_dir, flush_interval_sec=0.1, flush_batch_size=4)
    try:
        assert logger.is_write_enabled is True
        logger.enqueue_tick(_make_tick("RELIANCE", ts_ms=1798430400000, ltp=2500.0))
        logger.flush()
        logger.enqueue_tick(_make_tick("RELIANCE", ts_ms=1798430401000, ltp=2501.0))
        logger.flush()

        day_dir = next(p for p in lob_dir.iterdir() if p.is_dir())
        tmp_files = [p for p in day_dir.iterdir() if ".tmp." in p.name or p.name.endswith(".tmp")]
        assert tmp_files == []

        parquet_file = day_dir / "RELIANCE.parquet"
        assert parquet_file.exists()
        table = pq.read_table(parquet_file)
        assert table.num_rows == 2
        assert table.column("ltp").to_pylist() == [2500.0, 2501.0]
    finally:
        logger.stop()


def test_corrupt_parquet_quarantined_and_worker_thread_stays_alive(tmp_path, caplog) -> None:
    lob_dir = tmp_path / "lob_logs"
    logger = ParquetLOBLogger(base_dir=lob_dir, flush_interval_sec=0.1, flush_batch_size=1)
    try:
        tick1 = _make_tick("HDFCBANK", ts_ms=1798430400000, ltp=1650.0)
        target_path = logger._target_path(tick1.symbol, tick1.timestamp_ms)
        target_path.write_bytes(b"CORRUPT_NOT_PARQUET_THRIFT_BYTES")

        with caplog.at_level(logging.ERROR, logger="prediction_engine.lob_logger"):
            logger.start()
            assert logger._worker_thread is not None and logger._worker_thread.is_alive()
            assert logger.enqueue_tick(tick1) is True

            deadline = time.monotonic() + 3.0
            while logger.written_ticks < 1 and time.monotonic() < deadline:
                time.sleep(0.05)

            assert logger.written_ticks == 1
            assert logger.quarantined_files == 1
            assert logger._worker_thread.is_alive()

        corrupt_dir = target_path.parent / "_corrupt"
        assert corrupt_dir.is_dir()
        quarantined = list(corrupt_dir.glob("HDFCBANK.corrupt.*.parquet"))
        assert len(quarantined) == 1
        assert quarantined[0].read_bytes() == b"CORRUPT_NOT_PARQUET_THRIFT_BYTES"

        # Fresh Parquet file is valid and readable, and subsequent ticks still flush
        assert target_path.exists()
        assert pq.read_table(target_path).num_rows == 1

        tick2 = _make_tick("HDFCBANK", ts_ms=1798430401000, ltp=1652.0)
        assert logger.enqueue_tick(tick2) is True
        deadline = time.monotonic() + 3.0
        while logger.written_ticks < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert pq.read_table(target_path).num_rows == 2
        assert any("Quarantined corrupt LOB Parquet file" in rec.getMessage() for rec in caplog.records)
    finally:
        logger.stop()
