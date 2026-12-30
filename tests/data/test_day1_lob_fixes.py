"""Unit tests for Day-1 live L2 capture fixes:
1. Full 28-symbol subscription in DailyObservationScheduler.
2. LiveUpstoxScalpingFeed READ_ONLY guard and exponential backoff on Errno 104.
3. audit_lob_day.py pre-open gap filtering & index crossed-book exclusion.
"""

from __future__ import annotations

from datetime import datetime
import errno
import sys
import types
from zoneinfo import ZoneInfo

import pytest

from prediction_engine.config import TRAINING_UNIVERSE_25
from prediction_engine.lob_logger import ParquetLOBLogger
from scripts.audit_lob_day import audit_lob_directory
from trading.live_upstox_scalping_feed import LiveUpstoxScalpingFeed, build_scalping_instrument_map
from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick
from trading.observation.daily_scheduler import build_observation_subscription_map
from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE, FULL_INSTRUMENT_MAP

IST = ZoneInfo("Asia/Kolkata")


def test_observation_subscription_includes_full_28_symbols(monkeypatch) -> None:
    monkeypatch.setenv("UPSTOX_CONTEXT_INSTRUMENT_MAP", '{"NIFTY_FUT": "NSE_FO|58875"}')
    active_map = {s: FULL_INSTRUMENT_MAP[s] for s in FULL_11_INSTRUMENT_UNIVERSE if s in FULL_INSTRUMENT_MAP}
    expected_25 = build_scalping_instrument_map(TRAINING_UNIVERSE_25)

    sub_map, sub_symbols = build_observation_subscription_map(active_map, FULL_11_INSTRUMENT_UNIVERSE)

    assert len(sub_symbols) == 28
    assert len(set(sub_symbols)) == 28
    for eq in expected_25:
        assert eq in sub_symbols
        assert eq in sub_map
    for eq in (
        "ADANIENT", "ADANIPORTS", "BAJFINANCE", "EICHERMOT", "HCLTECH",
        "HINDALCO", "JSWSTEEL", "KOTAKBANK", "M&M", "MARUTI",
        "NTPC", "POWERGRID", "SUNPHARMA", "TATASTEEL", "TRENT",
    ):
        assert eq in sub_symbols
    assert "NIFTY 50" in sub_symbols
    assert "INDIA VIX" in sub_symbols
    assert "NIFTY_FUT" in sub_symbols


def test_scalping_feed_skips_when_lob_lock_held_by_other_instance(tmp_path, monkeypatch) -> None:
    lock_file = tmp_path / "lob_parquet_writer.lock"
    lob_dir = tmp_path / "lob_logs"
    owner = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file)
    contender = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file)
    try:
        assert owner.is_write_enabled is True
        assert contender.is_write_enabled is False

        monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "dummy-token")
        monkeypatch.setenv("UPSTOX_FEED_MODE", "full")
        monkeypatch.delenv("STOCK_BOT_FORCE_SECOND_WS", raising=False)
        monkeypatch.setattr("trading.live_upstox_scalping_feed.get_global_lob_logger", lambda: contender)

        feed = LiveUpstoxScalpingFeed()
        started = feed.start()
        assert started is False
        assert feed.last_error == "skipped_read_only_lob_owner"
        assert feed._thread is None
    finally:
        contender.stop()
        owner.stop()


def test_scalping_feed_exponential_backoff_capped_at_60s_on_errno_104(tmp_path, monkeypatch) -> None:
    lock_file = tmp_path / "lob_parquet_writer.lock"
    lob_dir = tmp_path / "lob_logs"
    owner = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file)
    try:
        monkeypatch.setenv("UPSTOX_ACCESS_TOKEN", "dummy-token")
        monkeypatch.setenv("UPSTOX_FEED_MODE", "full")
        monkeypatch.setattr("trading.live_upstox_scalping_feed.get_global_lob_logger", lambda: owner)

        feed = LiveUpstoxScalpingFeed()

        class FakeWS:
            def send(self, *args, **kwargs):
                return None

            def recv(self):
                raise ConnectionResetError(errno.ECONNRESET, "Connection reset by peer")

            def close(self):
                return None

        fake_ws_mod = types.SimpleNamespace(
            create_connection=lambda uri, timeout=10.0: FakeWS(),
            ABNF=types.SimpleNamespace(OPCODE_BINARY=2),
            WebSocketTimeoutException=TimeoutError,
        )
        monkeypatch.setitem(sys.modules, "websocket", fake_ws_mod)
        monkeypatch.setattr(
            "trading.live_upstox_scalping_feed.get_authorized_websocket_uri",
            lambda token, timeout_seconds=10.0: "wss://example.invalid/feed",
        )
        monkeypatch.setattr("trading.live_upstox_scalping_feed.random.uniform", lambda a, b: 1.0)

        waits: list[float] = []

        def fake_wait(timeout: float) -> bool:
            waits.append(timeout)
            if len(waits) >= 7:
                feed._stop_event.set()
            return feed._stop_event.is_set()

        monkeypatch.setattr(feed._stop_event, "wait", fake_wait)
        feed._run_loop()

        assert waits == [2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    finally:
        owner.stop()


def test_audit_lob_day_filters_preopen_gaps_and_index_books(tmp_path) -> None:
    lob_dir = tmp_path / "lob_logs"
    logger = ParquetLOBLogger(base_dir=lob_dir)
    try:
        # Pre-open tick at 09:08:41 IST followed by 09:15:00 IST (379s gap) and 09:15:05 IST (5s gap)
        t_pre = int(datetime(2026, 12, 28, 9, 8, 41, tzinfo=IST).timestamp() * 1000)
        t_open1 = int(datetime(2026, 12, 28, 9, 15, 0, tzinfo=IST).timestamp() * 1000)
        t_open2 = int(datetime(2026, 12, 28, 9, 15, 5, tzinfo=IST).timestamp() * 1000)

        def _eq_tick(sym: str, ts_ms: int, ltp: float) -> NormalizedTick:
            return NormalizedTick(
                symbol=sym,
                timestamp_ms=ts_ms,
                ltp=ltp,
                ltq=10,
                vtt=100,
                bids=tuple(DepthLevel(price=ltp - 0.5 - i * 0.5, qty=50, orders=1) for i in range(5)),
                asks=tuple(DepthLevel(price=ltp + 0.5 + i * 0.5, qty=50, orders=1) for i in range(5)),
                vwap_hint=ltp,
            )

        for ts, px in ((t_pre, 1500.0), (t_open1, 1502.0), (t_open2, 1503.0)):
            logger.enqueue_tick(_eq_tick("INFY", ts, px))

        # Index ticks with zero book depth should NOT flag crossed_or_zero_books
        for ts, px in ((t_open1, 24000.0), (t_open2, 24005.0)):
            logger.enqueue_tick(
                NormalizedTick(
                    symbol="NIFTY 50",
                    timestamp_ms=ts,
                    ltp=px,
                    ltq=0,
                    vtt=0,
                    bids=(),
                    asks=(),
                    vwap_hint=0.0,
                )
            )
            logger.enqueue_tick(
                NormalizedTick(
                    symbol="INDIA VIX",
                    timestamp_ms=ts,
                    ltp=14.5,
                    ltq=0,
                    vtt=0,
                    bids=(),
                    asks=(),
                    vwap_hint=0.0,
                )
            )
        # Include NIFTY_FUT so extract_causal_lob_features has futures reference
        for ts, px in ((t_open1, 24050.0), (t_open2, 24055.0)):
            logger.enqueue_tick(_eq_tick("NIFTY_FUT", ts, px))

        logger.flush()
    finally:
        logger.stop()

    day_dir = lob_dir / "2026-12-28"
    report = audit_lob_directory(day_dir)
    assert report["status"] == "AUDITED"
    by_sym = {row["symbol"]: row for row in report["per_symbol"]}
    assert by_sym["INFY"]["max_gap_sec"] == 5.0
    assert by_sym["INFY"]["ws_drops_gt_30s"] == 0
    assert by_sym["NIFTY_50"]["crossed_or_zero_books"] == 0
    assert by_sym["INDIA_VIX"]["crossed_or_zero_books"] == 0


def test_rolled_context_instrument_map_resolves_to_canonical_alias_parquet(tmp_path, monkeypatch) -> None:
    import pyarrow.parquet as pq
    from trading.observation.universe import resolve_canonical_lob_symbol

    monkeypatch.setenv("UPSTOX_CONTEXT_INSTRUMENT_MAP", '{"NIFTY_FUT": "NSE_FO|54749"}')
    assert resolve_canonical_lob_symbol("NSE_FO|54749") == "NIFTY_FUT"
    assert resolve_canonical_lob_symbol("NSE_FO_54749") == "NIFTY_FUT"

    lob_dir = tmp_path / "lob_logs"
    lock_file = tmp_path / "lob_parquet_writer.lock"
    logger = ParquetLOBLogger(base_dir=lob_dir, lock_path=lock_file, write_enabled=True)
    try:
        ts_ms = int(datetime(2026, 12, 30, 10, 15, 0, tzinfo=IST).timestamp() * 1000)
        tick = NormalizedTick(
            symbol="NSE_FO|54749",
            timestamp_ms=ts_ms,
            ltp=24120.0,
            ltq=25,
            vtt=5000,
            bids=tuple(DepthLevel(price=24119.0 - i * 0.5, qty=50, orders=1) for i in range(5)),
            asks=tuple(DepthLevel(price=24121.0 + i * 0.5, qty=50, orders=1) for i in range(5)),
            vwap_hint=24110.0,
        )
        assert logger.enqueue_tick(tick) is True
        logger.flush()
    finally:
        logger.stop()

    day_dir = lob_dir / "2026-12-30"
    canonical_pq = day_dir / "NIFTY_FUT.parquet"
    raw_pq = day_dir / "NSE_FO_54749.parquet"
    assert canonical_pq.exists()
    assert not raw_pq.exists()
    tbl = pq.read_table(canonical_pq)
    assert tbl.num_rows == 1
    assert tbl.column("symbol").to_pylist() == ["NIFTY_FUT"]

