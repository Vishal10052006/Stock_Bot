"""Comprehensive tests for multi-symbol 5-minute candle ingestion (SB-PAPER-01.3.5)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import patch
import pytest

from trading.paper.candle_ingestion import (
    CandleBootstrapPolicy,
    CandleIngestionBatchResult,
    CandleIngestionConfig,
    IngestedCandle,
    MultiSymbolCandleIngestionEngine,
    SymbolCandleResult,
)
from trading.paper.paper_journal import (
    CURRENT_SCHEMA_VERSION,
    CorruptJournalRecordError,
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)


def _utc(hour: int = 9, minute: int = 30, second: int = 0) -> datetime:
    return datetime(2026, 10, 15, hour, minute, second, tzinfo=timezone.utc)


def _make_candle_dict(
    ts: datetime,
    o: float = 100.0,
    h: float = 105.0,
    l: float = 99.0,
    c: float = 103.0,
    v: float = 1000.0,
) -> dict:
    return {
        "timestamp": ts.isoformat(),
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v,
    }


def _build_snapshot_payload(
    *,
    snapshot_time: datetime,
    charts: dict[str, list[dict]],
    charts_meta: dict[str, dict] | None = None,
) -> dict:
    if charts_meta is None:
        charts_meta = {}
        for sym in charts:
            charts_meta[sym] = {
                "freshness_state": "LIVE",
                "candle_age_seconds": 15.0,
                "is_forming": False,
            }

    return {
        "timestamp": snapshot_time.isoformat(),
        "metadata": {
            "snapshot_generation_time": snapshot_time.isoformat(),
            "exchange": "NSE",
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
        },
    }


def _session_init_payload(session_id: str = "SESSION-TEST-001") -> dict:
    return {
        "initial_equity": 100_000.0,
        "fee_bps": 5.0,
        "slippage_bps": 2.0,
        "session_cutoff_time": "15:15",
        "market_timezone": "Asia/Kolkata",
        "strategy_version": "STRAT-v1.0",
        "model_version": "phase9-logistic-v1",
        "risk_version": "RISK-v1.0",
    }


def _create_journal(tmp_path: Path, session_id: str = "SESSION-TEST-001") -> PaperJournalWriter:
    writer = PaperJournalWriter(tmp_path / f"{session_id}.jsonl", session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        _session_init_payload(session_id),
        timestamp=_utc(9, 15, 0),
    )
    return writer


# ==============================================================================
# 1. Multi-symbol independent cursors
# ==============================================================================

def test_multi_symbol_independent_cursors(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: now,
    )

    c1_infy = _make_candle_dict(_utc(9, 15, 0), 1500.0, 1510.0, 1495.0, 1505.0)
    c2_infy = _make_candle_dict(_utc(9, 20, 0), 1505.0, 1515.0, 1500.0, 1512.0)
    c1_tcs = _make_candle_dict(_utc(9, 15, 0), 3500.0, 3520.0, 3490.0, 3510.0)

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={
            "INFY": [c1_infy, c2_infy],
            "TCS": [c1_tcs],
        },
    )

    batch = engine.ingest_snapshot(snap)
    assert batch.success is True
    assert batch.all_symbols_successful is True
    assert batch.total_ingested_count == 3

    assert engine.get_cursor("INFY") == _utc(9, 20, 0)
    assert engine.get_cursor("TCS") == _utc(9, 15, 0)
    assert set(engine.active_symbols) == {"INFY", "TCS"}


# ==============================================================================
# 2. Repeated snapshots / idempotent deduplication
# ==============================================================================

def test_repeated_snapshots_idempotent_deduplication(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: now,
    )

    c1 = _make_candle_dict(_utc(9, 15, 0), 100.0, 105.0, 99.0, 102.0)
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [c1]},
    )

    res1 = engine.ingest_snapshot(snap)
    assert res1.success is True
    assert res1.symbol_results["ITC"].ingested_count == 1
    assert res1.symbol_results["ITC"].duplicate_count == 0
    assert engine.get_cursor("ITC") == _utc(9, 15, 0)
    seq_after_first = writer.last_seq

    # Send exact same snapshot again
    res2 = engine.ingest_snapshot(snap)
    assert res2.success is True
    assert res2.symbol_results["ITC"].ingested_count == 0
    assert res2.symbol_results["ITC"].duplicate_count == 1
    assert engine.get_cursor("ITC") == _utc(9, 15, 0)
    # No extra journal event written
    assert writer.last_seq == seq_after_first


# ==============================================================================
# 3. Out of order and older candles
# ==============================================================================

def test_out_of_order_candles_within_series_fail_closed(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 35, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(),
        journal=writer,
        clock=lambda: now,
    )

    # Inverted order: 09:20 before 09:15
    c_later = _make_candle_dict(_utc(9, 20, 0))
    c_earlier = _make_candle_dict(_utc(9, 15, 0))
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 34, 50),
        charts={"ITC": [c_later, c_earlier]},
    )

    batch = engine.ingest_snapshot(snap)
    assert batch.success is True
    itc_res = batch.symbol_results["ITC"]
    assert itc_res.success is False
    assert any("Non-chronological candle input" in err for err in itc_res.errors)
    assert engine.get_cursor("ITC") is None


def test_older_candles_after_cursor_ignored_as_duplicates(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: now,
    )

    c1 = _make_candle_dict(_utc(9, 15, 0))
    c2 = _make_candle_dict(_utc(9, 20, 0))
    snap1 = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [c1, c2]},
    )
    engine.ingest_snapshot(snap1)
    assert engine.get_cursor("ITC") == _utc(9, 20, 0)

    # Snapshot containing old c1 only
    snap2 = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [c1]},
    )
    res2 = engine.ingest_snapshot(snap2)
    assert res2.symbol_results["ITC"].success is True
    assert res2.symbol_results["ITC"].ingested_count == 0
    assert res2.symbol_results["ITC"].duplicate_count == 1
    # Cursor does not regress
    assert engine.get_cursor("ITC") == _utc(9, 20, 0)


# ==============================================================================
# 4. Candle gaps >5 minutes detected and reported
# ==============================================================================

def test_candle_gap_detected_and_reported(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 45, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: now,
    )

    c1 = _make_candle_dict(_utc(9, 15, 0))
    # Gap: skipped 09:20 and 09:25; next is 09:30 (expected was 09:20)
    c2 = _make_candle_dict(_utc(9, 30, 0))

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 44, 50),
        charts={"ITC": [c1, c2]},
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is True
    itc_res = res.symbol_results["ITC"]
    assert itc_res.success is True
    assert itc_res.ingested_count == 2
    assert itc_res.has_gaps is True
    # Gap from 09:20 (expected) to 09:30 is 10 minutes = 600s
    assert itc_res.gaps_detected == (600.0,)
    assert itc_res.ingested_candles[1].is_gap is True
    assert itc_res.ingested_candles[1].gap_seconds == 600.0


# ==============================================================================
# 5. Malformed, incomplete, non-finite candles rejected
# ==============================================================================

@pytest.mark.parametrize(
    "bad_candle,expected_err",
    [
        ({"timestamp": "2026-10-15T09:15:00Z", "open": "not_a_num", "high": 105.0, "low": 99.0, "close": 102.0}, "Invalid numeric OHLCV"),
        ({"timestamp": "2026-10-15T09:15:00Z", "open": 100.0, "high": 90.0, "low": 99.0, "close": 102.0}, "Candle contract violation"),  # high < low
        ({"timestamp": "2026-10-15T09:15:00Z", "open": -10.0, "high": 105.0, "low": 99.0, "close": 102.0}, "Candle contract violation"),  # open <= 0
        ({"open": 100.0, "high": 105.0, "low": 99.0, "close": 102.0}, "missing timestamp"),
        ("not_a_dict", "is not a dictionary"),
    ],
)
def test_malformed_candles_rejected(tmp_path: Path, bad_candle: any, expected_err: str):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(),
        journal=writer,
        clock=lambda: now,
    )

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [bad_candle]},
    )

    batch = engine.ingest_snapshot(snap)
    assert batch.success is True
    itc_res = batch.symbol_results["ITC"]
    assert itc_res.success is False
    assert any(expected_err in err for err in itc_res.errors)


# ==============================================================================
# 6. Stale heartbeat vs stale candle metadata & clock skew
# ==============================================================================

def test_stale_heartbeat_fails_closed(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(max_heartbeat_age_seconds=30.0),
        journal=writer,
        clock=lambda: now,
    )

    # Heartbeat is 45 seconds old (>30s)
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 15),
        charts={"ITC": [_make_candle_dict(_utc(9, 15, 0))]},
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is False
    assert any("Snapshot heartbeat is stale" in err for err in res.errors)
    assert res.heartbeat_age_seconds == 45.0
    assert engine.get_cursor("ITC") is None


def test_stale_candle_metadata_fails_closed(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(max_candle_age_seconds=300.0),
        journal=writer,
        clock=lambda: now,
    )

    # Heartbeat is fresh (5s old), but candle metadata age is 350s (>300s)
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 55),
        charts={"ITC": [_make_candle_dict(_utc(9, 15, 0))]},
        charts_meta={
            "ITC": {
                "freshness_state": "LIVE",
                "candle_age_seconds": 350.0,
                "is_forming": False,
            }
        },
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is True  # Snapshot batch accepted, but ITC symbol failed
    assert res.symbol_results["ITC"].success is False
    assert any("Candle age 350.0s exceeds maximum allowed" in err for err in res.symbol_results["ITC"].errors)
    assert engine.get_cursor("ITC") is None


def test_future_clock_skew_fails_closed(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(max_future_skew_seconds=2.0),
        journal=writer,
        clock=lambda: now,
    )

    # Snapshot is 10s into the future
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 30, 10),
        charts={"ITC": [_make_candle_dict(_utc(9, 15, 0))]},
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is False
    assert any("is in the future by" in err for err in res.errors)


# ==============================================================================
# 7. Missing metadata and timezone-naive timestamps
# ==============================================================================

def test_missing_metadata_fails_closed_under_live_market(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(require_live_market=True),
        journal=writer,
        clock=lambda: now,
    )

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [_make_candle_dict(_utc(9, 15, 0))]},
        charts_meta={},  # Empty metadata
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is True
    assert res.symbol_results["ITC"].success is False
    assert any("Missing charts_meta metadata" in err for err in res.symbol_results["ITC"].errors)


def test_timezone_naive_timestamp_in_candle_fails(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(),
        journal=writer,
        clock=lambda: now,
    )

    naive_candle = {
        "timestamp": "2026-10-15 09:15:00",  # naive
        "open": 100.0,
        "high": 105.0,
        "low": 99.0,
        "close": 102.0,
    }
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [naive_candle]},
    )

    res = engine.ingest_snapshot(snap)
    assert res.symbol_results["ITC"].success is False
    assert any("must be timezone-aware" in err for err in res.symbol_results["ITC"].errors)


# ==============================================================================
# 8. Journal append failure prevents cursor advancement & poisons writer
# ==============================================================================

def test_journal_append_failure_prevents_cursor_advancement(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(),
        journal=writer,
        clock=lambda: now,
    )

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [_make_candle_dict(_utc(9, 15, 0))]},
    )

    with patch("os.fsync", side_effect=OSError("Disk full or I/O error")):
        res = engine.ingest_snapshot(snap)

    assert res.symbol_results["ITC"].success is False
    assert any("Journal persistence failure" in err for err in res.symbol_results["ITC"].errors)
    # In-memory cursor must NOT have advanced
    assert engine.get_cursor("ITC") is None
    # Writer is poisoned
    assert writer.is_poisoned is True

    # Subsequent ingestion attempts must fail closed immediately
    with pytest.raises(JournalIOError, match="writer is poisoned"):
        engine.ingest_snapshot(snap)


# ==============================================================================
# 9. Recovery: reconstructing cursors from journal events after restart
# ==============================================================================

def test_recovery_reconstructs_cursors_after_restart(tmp_path: Path):
    journal_path = tmp_path / "SESSION-RESTART.jsonl"
    writer = PaperJournalWriter(journal_path, session_id="SESSION-RESTART")
    writer.append(
        JournalEventType.SESSION_INIT,
        _session_init_payload("SESSION-RESTART"),
        timestamp=_utc(9, 15, 0),
    )

    engine1 = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: _utc(9, 35, 0),
    )

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 34, 50),
        charts={
            "ITC": [_make_candle_dict(_utc(9, 15, 0)), _make_candle_dict(_utc(9, 20, 0))],
            "TCS": [_make_candle_dict(_utc(9, 15, 0))],
        },
    )
    engine1.ingest_snapshot(snap)
    assert engine1.get_cursor("ITC") == _utc(9, 20, 0)
    assert engine1.get_cursor("TCS") == _utc(9, 15, 0)

    # Re-open with new writer instance reading same journal file
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-RESTART")
    engine2 = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(),
        journal=writer2,
        clock=lambda: _utc(9, 40, 0),
    )

    # Recovered cursors must match exactly
    assert engine2.get_cursor("ITC") == _utc(9, 20, 0)
    assert engine2.get_cursor("TCS") == _utc(9, 15, 0)
    assert set(engine2.active_symbols) == {"ITC", "TCS"}


# ==============================================================================
# 10. Crash recovery: non-monotonic journal records detected
# ==============================================================================

def test_recovery_fails_on_non_monotonic_journal_timestamps(tmp_path: Path):
    journal_path = tmp_path / "SESSION-NON-MONO.jsonl"
    writer = PaperJournalWriter(journal_path, session_id="SESSION-NON-MONO")
    writer.append(
        JournalEventType.SESSION_INIT,
        _session_init_payload("SESSION-NON-MONO"),
        timestamp=_utc(9, 15, 0),
    )

    # Durably write two candle events where second timestamp is earlier
    writer.append(
        JournalEventType.CANDLE_INGESTED,
        {"symbol": "ITC", "timestamp": "2026-10-15T09:20:00+00:00", "open": 100.0, "high": 105.0, "low": 99.0, "close": 102.0, "volume": 100.0},
    )
    writer.append(
        JournalEventType.CANDLE_INGESTED,
        {"symbol": "ITC", "timestamp": "2026-10-15T09:15:00+00:00", "open": 100.0, "high": 105.0, "low": 99.0, "close": 102.0, "volume": 100.0},
    )

    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-NON-MONO")
    with pytest.raises(CorruptJournalRecordError, match="Non-monotonic candle timestamp in journal"):
        MultiSymbolCandleIngestionEngine(
            journal=writer2,
            clock=lambda: _utc(9, 30, 0),
        )


# ==============================================================================
# 11. Initial startup: SEED_LATEST_ONLY vs INGEST_ALL_COMPLETED
# ==============================================================================

def test_bootstrap_policy_seed_latest_only(tmp_path: Path):
    writer = _create_journal(tmp_path, "SESSION-SEED")
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.SEED_LATEST_ONLY),
        journal=writer,
        clock=lambda: _utc(9, 35, 0),
    )

    bars = [
        _make_candle_dict(_utc(9, 15, 0)),
        _make_candle_dict(_utc(9, 20, 0)),
        _make_candle_dict(_utc(9, 25, 0)),
    ]
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 34, 50),
        charts={"ITC": bars},
    )

    res = engine.ingest_snapshot(snap)
    itc_res = res.symbol_results["ITC"]
    assert itc_res.success is True
    # Only the latest bar (09:25) is ingested
    assert itc_res.ingested_count == 1
    assert itc_res.ingested_candles[0].timestamp == _utc(9, 25, 0)
    assert itc_res.duplicate_count == 2
    assert engine.get_cursor("ITC") == _utc(9, 25, 0)


def test_bootstrap_policy_ingest_all_completed(tmp_path: Path):
    writer = _create_journal(tmp_path, "SESSION-ALL")
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: _utc(9, 35, 0),
    )

    bars = [
        _make_candle_dict(_utc(9, 15, 0)),
        _make_candle_dict(_utc(9, 20, 0)),
        _make_candle_dict(_utc(9, 25, 0)),
    ]
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 34, 50),
        charts={"ITC": bars},
    )

    res = engine.ingest_snapshot(snap)
    itc_res = res.symbol_results["ITC"]
    assert itc_res.success is True
    # All 3 bars ingested
    assert itc_res.ingested_count == 3
    assert itc_res.duplicate_count == 0
    assert engine.get_cursor("ITC") == _utc(9, 25, 0)


# ==============================================================================
# 12. Independent symbol isolation
# ==============================================================================

def test_independent_symbol_isolation(tmp_path: Path):
    writer = _create_journal(tmp_path)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: _utc(9, 30, 0),
    )

    # Symbol A is valid; Symbol B has invalid price geometry (high < low)
    valid_c = _make_candle_dict(_utc(9, 15, 0), 100.0, 105.0, 99.0, 102.0)
    invalid_c = _make_candle_dict(_utc(9, 15, 0), 100.0, 90.0, 105.0, 102.0)

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={
            "ITC": [valid_c],
            "BADSYM": [invalid_c],
        },
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is True
    assert res.symbol_results["ITC"].success is True
    assert res.symbol_results["ITC"].ingested_count == 1
    assert engine.get_cursor("ITC") == _utc(9, 15, 0)

    assert res.symbol_results["BADSYM"].success is False
    assert engine.get_cursor("BADSYM") is None


# ==============================================================================
# 13. Finalized and poisoned journal rejection
# ==============================================================================

def test_finalized_journal_rejected(tmp_path: Path):
    writer = _create_journal(tmp_path, "SESSION-FINALIZED")
    writer.append(
        JournalEventType.SESSION_FINALIZE,
        {
            "final_equity": 100_000.0,
            "realized_pnl": 0.0,
            "unrealized_pnl": 0.0,
            "gross_exposure": 0.0,
            "open_positions": 0,
            "completed_trades": 0,
        },
        timestamp=_utc(15, 30, 0),
    )

    # Engine initialization with finalized writer fails
    with pytest.raises(IncompatibleSessionError, match="is finalized"):
        MultiSymbolCandleIngestionEngine(journal=writer)


def test_poisoned_journal_rejected(tmp_path: Path):
    writer = _create_journal(tmp_path, "SESSION-POISON")
    with patch("os.fsync", side_effect=OSError("Disk failed")):
        with pytest.raises(JournalIOError):
            writer.append(
                JournalEventType.SESSION_FINALIZE,
                {
                    "final_equity": 100_000.0,
                    "realized_pnl": 0.0,
                    "unrealized_pnl": 0.0,
                    "gross_exposure": 0.0,
                    "open_positions": 0,
                    "completed_trades": 0,
                },
                timestamp=_utc(15, 30, 0),
            )
    assert writer.is_poisoned is True

    # Engine initialization with poisoned writer fails
    with pytest.raises(JournalIOError, match="is poisoned"):
        MultiSymbolCandleIngestionEngine(journal=writer)


# ==============================================================================
# 14. Forming candle filtering
# ==============================================================================

def test_forming_candle_filtered_out(tmp_path: Path):
    writer = _create_journal(tmp_path)
    # Clock is at 09:28:00
    now = _utc(9, 28, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: now,
    )

    # 09:20 bar completes at 09:25 <= 09:28 (completed)
    c1 = _make_candle_dict(_utc(9, 20, 0))
    # 09:25 bar completes at 09:30 > 09:28 (forming in real time)
    c2 = _make_candle_dict(_utc(9, 25, 0))

    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 27, 50),
        charts={"ITC": [c1, c2]},
    )

    res = engine.ingest_snapshot(snap)
    assert res.success is True
    itc_res = res.symbol_results["ITC"]
    # Only completed candle (c1) is ingested; c2 is skipped as forming
    assert itc_res.ingested_count == 1
    assert itc_res.ingested_candles[0].timestamp == _utc(9, 20, 0)
    assert engine.get_cursor("ITC") == _utc(9, 20, 0)


def test_forming_flag_in_meta_filtered_out(tmp_path: Path):
    writer = _create_journal(tmp_path)
    now = _utc(9, 30, 0)
    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED),
        journal=writer,
        clock=lambda: now,
    )

    c1 = _make_candle_dict(_utc(9, 20, 0))
    c2 = _make_candle_dict(_utc(9, 25, 0))

    # Even if clock is at 09:30:00, if charts_meta marks is_forming: True
    snap = _build_snapshot_payload(
        snapshot_time=_utc(9, 29, 50),
        charts={"ITC": [c1, c2]},
        charts_meta={
            "ITC": {
                "freshness_state": "LIVE",
                "candle_age_seconds": 15.0,
                "is_forming": True,
            }
        },
    )

    res = engine.ingest_snapshot(snap)
    itc_res = res.symbol_results["ITC"]
    assert itc_res.ingested_count == 1
    assert itc_res.ingested_candles[0].timestamp == _utc(9, 20, 0)
