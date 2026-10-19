"""Focused unit and integrity tests for PaperJournalWriter and PaperJournalReader (SB-PAPER-01.3.3)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
from unittest.mock import patch
import pytest

from trading.paper.paper_journal import (
    CURRENT_SCHEMA_VERSION,
    CorruptJournalRecordError,
    DuplicateEventIdError,
    IncompatibleSessionError,
    JournalEvent,
    JournalEventType,
    JournalIOError,
    NonMonotonicSequenceError,
    PaperJournalReader,
    PaperJournalWriter,
    validate_event_payload,
)


def _utc(hour: int = 9, minute: int = 15, second: int = 0) -> datetime:
    return datetime(2026, 10, 15, hour, minute, second, tzinfo=timezone.utc)


@pytest.fixture
def journal_path(tmp_path: Path) -> Path:
    return tmp_path / "paper_session_journal.jsonl"


@pytest.fixture
def session_init_payload() -> dict:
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


def test_valid_append_and_replay_full_lifecycle(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-001")

    # 1. SESSION_INIT
    ev1 = writer.append(JournalEventType.SESSION_INIT, session_init_payload, timestamp=_utc(9, 15, 0))
    assert ev1.seq == 1
    assert ev1.event_type is JournalEventType.SESSION_INIT

    # 2. SETUP_ADMITTED
    admitted_payload = {
        "setup_id": "SETUP-RELIANCE-001",
        "symbol": "RELIANCE",
        "direction": "BUY",
        "entry_price": 1200.0,
        "stop_loss": 1190.0,
        "target": 1220.0,
        "risk_reward": 2.0,
        "valid_until": _utc(9, 30, 0).isoformat(),
        "status": "CONFIRMED",
        "snapshot_timestamp": _utc(9, 15, 1).isoformat(),
        "score": 0.85,
    }
    ev2 = writer.append(JournalEventType.SETUP_ADMITTED, admitted_payload, timestamp=_utc(9, 15, 2))
    assert ev2.seq == 2

    # 3. POSITION_OPENED
    opened_payload = {
        "trade_id": "TR-RELIANCE-001",
        "setup_id": "SETUP-RELIANCE-001",
        "symbol": "RELIANCE",
        "direction": "BUY",
        "entry_time": _utc(9, 20, 0).isoformat(),
        "fill_price": 1200.24,
        "requested_price": 1200.0,
        "quantity": 10.0,
        "stop_price": 1190.0,
        "target_price": 1220.0,
        "entry_fees": 6.0,
        "entry_slippage_cost": 2.4,
    }
    ev3 = writer.append(JournalEventType.POSITION_OPENED, opened_payload, timestamp=_utc(9, 20, 0))
    assert ev3.seq == 3

    # 4. CANDLE_INGESTED
    candle_payload = {
        "symbol": "RELIANCE",
        "timestamp": _utc(9, 20, 0).isoformat(),
        "open": 1200.0,
        "high": 1205.0,
        "low": 1198.0,
        "close": 1203.0,
        "volume": 5000.0,
    }
    ev4 = writer.append(JournalEventType.CANDLE_INGESTED, candle_payload, timestamp=_utc(9, 25, 0))
    assert ev4.seq == 4

    # 5. POSITION_CLOSED
    closed_payload = {
        "trade_id": "TR-RELIANCE-001",
        "symbol": "RELIANCE",
        "direction": "BUY",
        "entry_time": _utc(9, 20, 0).isoformat(),
        "exit_time": _utc(9, 30, 0).isoformat(),
        "entry_price": 1200.24,
        "exit_price": 1220.0,
        "quantity": 10.0,
        "gross_pnl": 200.0,
        "fees": 12.0,
        "slippage_cost": 4.8,
        "net_pnl": 183.2,
        "holding_minutes": 10.0,
        "mae": -20.0,
        "mfe": 200.0,
        "exit_reason": "TARGET",
    }
    ev5 = writer.append(JournalEventType.POSITION_CLOSED, closed_payload, timestamp=_utc(9, 30, 0))
    assert ev5.seq == 5

    # 6. SETUP_EXPIRED
    expired_payload = {
        "setup_id": "SETUP-ITC-002",
        "symbol": "ITC",
        "reason": "Validity deadline passed",
        "expired_at": _utc(9, 45, 0).isoformat(),
    }
    ev6 = writer.append(JournalEventType.SETUP_EXPIRED, expired_payload, timestamp=_utc(9, 45, 0))
    assert ev6.seq == 6

    # 7. SETUP_INVALIDATED
    invalidated_payload = {
        "setup_id": "SETUP-TCS-003",
        "symbol": "TCS",
        "reason": "Intraday cutoff reached",
        "invalidated_at": _utc(14, 45, 0).isoformat(),
    }
    ev7 = writer.append(JournalEventType.SETUP_INVALIDATED, invalidated_payload, timestamp=_utc(14, 45, 0))
    assert ev7.seq == 7

    # 8. SESSION_FINALIZE
    finalize_payload = {
        "final_equity": 100_183.2,
        "realized_pnl": 183.2,
        "unrealized_pnl": 0.0,
        "gross_exposure": 0.0,
        "open_positions": 0,
        "completed_trades": 1,
        "finalized_at": _utc(15, 30, 0).isoformat(),
    }
    ev8 = writer.append(JournalEventType.SESSION_FINALIZE, finalize_payload, timestamp=_utc(15, 30, 0))
    assert ev8.seq == 8

    # Replay all events
    events = PaperJournalReader.read_events(journal_path, expected_session_id="SESSION-001")
    assert len(events) == 8
    assert [e.seq for e in events] == list(range(1, 9))
    assert [e.event_type for e in events] == [
        JournalEventType.SESSION_INIT,
        JournalEventType.SETUP_ADMITTED,
        JournalEventType.POSITION_OPENED,
        JournalEventType.CANDLE_INGESTED,
        JournalEventType.POSITION_CLOSED,
        JournalEventType.SETUP_EXPIRED,
        JournalEventType.SETUP_INVALIDATED,
        JournalEventType.SESSION_FINALIZE,
    ]


def test_payload_validation_rejects_missing_and_invalid_fields():
    # SESSION_INIT missing field
    with pytest.raises(CorruptJournalRecordError, match="missing required field"):
        validate_event_payload(JournalEventType.SESSION_INIT, {"initial_equity": 1000.0})

    # Non-finite numbers
    with pytest.raises(CorruptJournalRecordError, match="must be a finite number"):
        validate_event_payload(
            JournalEventType.SESSION_INIT,
            {
                "initial_equity": float("nan"),
                "fee_bps": 5.0,
                "slippage_bps": 2.0,
                "session_cutoff_time": "15:15",
                "market_timezone": "Asia/Kolkata",
            },
        )

    # CANDLE_INGESTED invalid OHLC geometry (high < low)
    with pytest.raises(CorruptJournalRecordError, match="invalid OHLC geometry"):
        validate_event_payload(
            JournalEventType.CANDLE_INGESTED,
            {
                "symbol": "ITC",
                "timestamp": _utc(10, 0, 0).isoformat(),
                "open": 100.0,
                "high": 90.0,  # High less than open
                "low": 95.0,
                "close": 98.0,
                "volume": 100.0,
            },
        )

    # SETUP_ADMITTED invalid direction
    with pytest.raises(CorruptJournalRecordError, match="Invalid setup direction"):
        validate_event_payload(
            JournalEventType.SETUP_ADMITTED,
            {
                "setup_id": "SETUP-01",
                "symbol": "ITC",
                "direction": "INVALID_DIR",
                "entry_price": 100.0,
                "stop_loss": 90.0,
                "target": 120.0,
                "risk_reward": 2.0,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
            },
        )


def test_naive_timestamp_rejected(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-TS")
    naive_ts = datetime(2026, 10, 15, 9, 15, 0)  # No tzinfo
    with pytest.raises(CorruptJournalRecordError, match="timezone-aware"):
        writer.append(JournalEventType.SESSION_INIT, session_init_payload, timestamp=naive_ts)


def test_first_event_must_be_session_init(journal_path: Path):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-INIT-TEST")
    # Write SETUP_ADMITTED as first event directly to file
    raw_event = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "session_id": "SESSION-INIT-TEST",
        "seq": 1,
        "event_id": "EVT-001",
        "event_type": JournalEventType.SETUP_EXPIRED.value,
        "timestamp": _utc(9, 15, 0).isoformat(),
        "payload": {
            "setup_id": "SETUP-01",
            "symbol": "ITC",
            "reason": "Test",
            "expired_at": _utc(9, 15, 0).isoformat(),
        },
    }
    journal_path.write_text(json.dumps(raw_event) + "\n", encoding="utf-8")

    with pytest.raises(IncompatibleSessionError, match="must be SESSION_INIT"):
        PaperJournalReader.read_events(journal_path)


def test_duplicate_event_id_fails_closed(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-DUP-ID")
    writer.append(JournalEventType.SESSION_INIT, session_init_payload, event_id="EXPLICIT-ID-1")

    with pytest.raises(DuplicateEventIdError, match="Duplicate event_id 'EXPLICIT-ID-1'"):
        writer.append(
            JournalEventType.SETUP_EXPIRED,
            {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Test"},
            event_id="EXPLICIT-ID-1",
        )


def test_non_monotonic_sequence_fails_closed(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-SEQ-GAP")
    writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    # Manually append an event with seq=3 instead of seq=2 (sequence gap)
    gap_event = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "session_id": "SESSION-SEQ-GAP",
        "seq": 3,
        "event_id": "EVT-GAP-03",
        "event_type": JournalEventType.SETUP_EXPIRED.value,
        "timestamp": _utc(9, 20, 0).isoformat(),
        "payload": {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Expired"},
    }
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(gap_event) + "\n")

    with pytest.raises(NonMonotonicSequenceError, match="got seq=3, expected seq=2"):
        PaperJournalReader.read_events(journal_path)


def test_mismatched_session_id_fails(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-AAA")
    writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    with pytest.raises(IncompatibleSessionError, match="Mismatched session_id 'SESSION-AAA' at line 1; expected 'SESSION-BBB'"):
        PaperJournalReader.read_events(journal_path, expected_session_id="SESSION-BBB")


def test_flush_and_fsync_invocation(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-FSYNC")
    with patch("os.fsync") as mock_fsync:
        writer.append(JournalEventType.SESSION_INIT, session_init_payload)
        assert mock_fsync.called
        assert mock_fsync.call_count == 1


def test_io_failure_bubbles_up(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-IO-FAIL")
    assert not writer.is_poisoned
    with patch("os.fsync", side_effect=OSError("Disk write error")):
        with pytest.raises(JournalIOError, match="Failed to append and fsync"):
            writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    # Verify memory state was NOT updated on failure and writer is poisoned
    assert writer.last_seq == 0
    assert writer.is_poisoned

    # Subsequent append on the poisoned writer instance immediately fails closed without disk write
    with pytest.raises(JournalIOError, match="writer is in a poisoned state following prior I/O failure"):
        writer.append(JournalEventType.SESSION_INIT, session_init_payload)


def test_corrupt_middle_record_fails_closed(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-CORRUPT-MID")
    writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    # Insert corrupt line in middle
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write("{THIS_IS_NOT_VALID_JSON}\n")

    # Append valid third line
    third_event = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "session_id": "SESSION-CORRUPT-MID",
        "seq": 2,
        "event_id": "EVT-02",
        "event_type": JournalEventType.SETUP_EXPIRED.value,
        "timestamp": _utc(9, 20, 0).isoformat(),
        "payload": {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Expired"},
    }
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(third_event) + "\n")

    with pytest.raises(CorruptJournalRecordError, match="Corrupt JSON record at line 2"):
        PaperJournalReader.read_events(journal_path, repair_trailing_incomplete=True)


def test_incomplete_trailing_record_repair(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-TRAILING")
    ev1 = writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    # Simulate an incomplete trailing write (no trailing newline, partial JSON bytes)
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write('{"schema_version":1,"session_id":"SESSION-TRAILING","seq":2,"event_id":"EVT-INCOM')

    # Without repair: raises CorruptJournalRecordError
    with pytest.raises(CorruptJournalRecordError, match="Incomplete trailing record at EOF"):
        PaperJournalReader.read_events(journal_path, repair_trailing_incomplete=False)

    # With repair: safely truncates incomplete write and returns clean event(s)
    events = PaperJournalReader.read_events(journal_path, repair_trailing_incomplete=True)
    assert len(events) == 1
    assert events[0].seq == 1
    assert events[0].event_type is JournalEventType.SESSION_INIT

    # Verify file was truncated on disk
    re_read = PaperJournalReader.read_events(journal_path, repair_trailing_incomplete=False)
    assert len(re_read) == 1


def test_complete_invalid_final_record_is_never_silently_repaired(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-INVALID-FINAL")
    writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    # Complete line (ends with \n, parses as JSON), but schema validation fails (missing required payload field)
    complete_invalid = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "session_id": "SESSION-INVALID-FINAL",
        "seq": 2,
        "event_id": "EVT-02",
        "event_type": JournalEventType.SETUP_EXPIRED.value,
        "timestamp": _utc(9, 20, 0).isoformat(),
        "payload": {"setup_id": "SETUP-01"},  # missing 'symbol' and 'reason'
    }
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(complete_invalid) + "\n")

    # Even with repair_trailing_incomplete=True, complete invalid records MUST fail closed!
    with pytest.raises(CorruptJournalRecordError, match="missing required non-empty field 'symbol'"):
        PaperJournalReader.read_events(journal_path, repair_trailing_incomplete=True)


def test_deterministic_serialization(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-DET")
    ev1 = writer.append(
        JournalEventType.SESSION_INIT,
        session_init_payload,
        timestamp=_utc(9, 15, 0),
        event_id="EVT-DETERMINISTIC-001",
    )

    line = journal_path.read_text(encoding="utf-8").strip()
    expected = json.dumps(ev1.as_dict(), sort_keys=True, separators=(",", ":"))
    assert line == expected


def test_writer_reinitialization_resumes_sequence(journal_path: Path, session_init_payload: dict):
    writer1 = PaperJournalWriter(journal_path, session_id="SESSION-RESUME")
    writer1.append(JournalEventType.SESSION_INIT, session_init_payload)
    assert writer1.last_seq == 1

    # New writer on same path re-scans and continues from seq=2
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-RESUME")
    assert writer2.last_seq == 1

    ev2 = writer2.append(
        JournalEventType.SETUP_EXPIRED,
        {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Expired"},
    )
    assert ev2.seq == 2

    events = PaperJournalReader.read_events(journal_path)
    assert len(events) == 2
    assert [e.seq for e in events] == [1, 2]


def test_position_closed_direction_validation():
    valid_payload = {
        "trade_id": "TR-01",
        "symbol": "RELIANCE",
        "direction": "INVALID_DIRECTION",
        "entry_time": _utc(9, 15, 0).isoformat(),
        "exit_time": _utc(9, 25, 0).isoformat(),
        "entry_price": 100.0,
        "exit_price": 105.0,
        "quantity": 10.0,
        "gross_pnl": 50.0,
        "fees": 2.0,
        "slippage_cost": 1.0,
        "net_pnl": 47.0,
        "holding_minutes": 10.0,
        "exit_reason": "TARGET",
    }
    with pytest.raises(CorruptJournalRecordError, match="Invalid position direction 'INVALID_DIRECTION'"):
        validate_event_payload(JournalEventType.POSITION_CLOSED, valid_payload)

    # Valid directions pass
    for valid_dir in ("BUY", "SHORT", "SELL", "LONG"):
        valid_payload["direction"] = valid_dir
        validated = validate_event_payload(JournalEventType.POSITION_CLOSED, valid_payload)
        assert validated["direction"] == valid_dir


def test_session_finalize_is_terminal(journal_path: Path, session_init_payload: dict):
    writer = PaperJournalWriter(journal_path, session_id="SESSION-FIN-TERM")
    writer.append(JournalEventType.SESSION_INIT, session_init_payload)

    finalize_payload = {
        "final_equity": 100_000.0,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "gross_exposure": 0.0,
        "open_positions": 0,
        "completed_trades": 0,
        "finalized_at": _utc(15, 30, 0).isoformat(),
    }
    writer.append(JournalEventType.SESSION_FINALIZE, finalize_payload)
    assert writer.is_finalized

    # Attempting to append after SESSION_FINALIZE raises IncompatibleSessionError
    with pytest.raises(IncompatibleSessionError, match="is finalized; no further operational events may be appended"):
        writer.append(
            JournalEventType.SETUP_EXPIRED,
            {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Test"},
        )

    # Re-opening writer on finalized session also detects finalization
    writer2 = PaperJournalWriter(journal_path, session_id="SESSION-FIN-TERM")
    assert writer2.is_finalized
    with pytest.raises(IncompatibleSessionError, match="is finalized"):
        writer2.append(
            JournalEventType.SETUP_EXPIRED,
            {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Test"},
        )

    # If an event appears after SESSION_FINALIZE in the raw file, reader fails closed
    extra_event = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "session_id": "SESSION-FIN-TERM",
        "seq": 3,
        "event_id": "EVT-EXTRA",
        "event_type": JournalEventType.SETUP_EXPIRED.value,
        "timestamp": _utc(15, 35, 0).isoformat(),
        "payload": {"setup_id": "SETUP-01", "symbol": "ITC", "reason": "Test"},
    }
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(extra_event) + "\n")

    with pytest.raises(IncompatibleSessionError, match="SESSION_FINALIZE must be terminal"):
        PaperJournalReader.read_events(journal_path)

