"""Focused crash-safety and journal-backed setup lifecycle tests (SB-PAPER-01.3.4)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import patch
import pytest

from trading.paper.paper_journal import (
    CURRENT_SCHEMA_VERSION,
    CorruptJournalRecordError,
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.paper.shortlist_controller import (
    AcceptedCandidate,
    ShortlistControllerConfig,
    ShortlistPaperController,
)
from trading.paper.snapshot_adapter import (
    PaperEntryIntent,
    SnapshotAdapter,
    SnapshotAdapterConfig,
)
from v1_signal.contracts import V1SetupStatus, V1Signal


def _utc(hour: int = 9, minute: int = 30, second: int = 0) -> datetime:
    return datetime(2026, 10, 15, hour, minute, second, tzinfo=timezone.utc)


def _build_snapshot_file(
    path: Path,
    *,
    snapshot_time: datetime | None = None,
    active_setups: list[dict] | None = None,
) -> Path:
    snap_dt = snapshot_time or _utc(9, 30, 0)
    if active_setups is None:
        active_setups = [
            {
                "setup_id": "SETUP-ITC-001",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "risk_reward": 2.0,
                "valid_until": (snap_dt + timedelta(minutes=15)).isoformat(),
                "status": "CONFIRMED",
                "score": 0.88,
                "ltp": 261.50,
                "change_pct": 0.005,
            },
            {
                "setup_id": "SETUP-RELIANCE-002",
                "symbol": "RELIANCE",
                "direction": "SHORT",
                "entry": 1200.00,
                "stop_loss": 1210.00,
                "target": 1180.00,
                "risk_reward": 2.0,
                "valid_until": (snap_dt + timedelta(minutes=15)).isoformat(),
                "status": "CONFIRMED",
                "score": 0.82,
                "ltp": 1202.00,
                "change_pct": -0.004,
            },
        ]

    payload = {
        "timestamp": snap_dt.isoformat(),
        "market": {
            "status": "LIVE_OPEN",
            "is_live": True,
            "freshness_state": "LIVE",
            "freshness_reason": "Live data stream active",
            "candle_age_seconds": 10.0,
            "symbol": "ITC",
            "session_date": "2026-10-15",
            "candle_time": snap_dt.isoformat(),
            "price": 262.15,
        },
        "metadata": {
            "snapshot_generation_time": snap_dt.isoformat(),
            "exchange": "NSE",
        },
        "views": {
            "daily_shortlist": {
                "active": active_setups,
                "history": [],
            },
        },
    }

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


@pytest.fixture
def snapshot_file(tmp_path: Path) -> Path:
    return _build_snapshot_file(tmp_path / "operator_snapshot.json")


@pytest.fixture
def journal_path(tmp_path: Path) -> Path:
    return tmp_path / "paper_journal.jsonl"


def test_new_session_initialization_appends_session_init(
    journal_path: Path,
    snapshot_file: Path,
):
    session_id = "SESSION-NEW-01"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    clock = lambda: _utc(9, 30, 0)

    controller = ShortlistPaperController(
        journal=writer,
        clock=clock,
        session_config={
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
    )

    # SESSION_INIT must be written on startup
    assert writer.last_seq == 1
    events = PaperJournalReader.read_events(journal_path)
    assert len(events) == 1
    assert events[0].event_type is JournalEventType.SESSION_INIT
    assert events[0].payload["initial_equity"] == 100_000.0


def test_admission_event_durability_before_registry_mutation(
    journal_path: Path,
    snapshot_file: Path,
):
    session_id = "SESSION-ADMIT-01"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    clock = lambda: _utc(9, 30, 0)

    controller = ShortlistPaperController(journal=writer, clock=clock)
    assert writer.last_seq == 1  # SESSION_INIT

    batch = controller.process_snapshot(snapshot_file)
    assert batch.success
    assert batch.accepted_count == 2
    assert controller.processed_setup_count == 2
    assert controller.pending_setup_count == 2

    # Events on disk: SESSION_INIT (1), SETUP_ADMITTED for ITC (2), SETUP_ADMITTED for RELIANCE (3)
    assert writer.last_seq == 3
    events = PaperJournalReader.read_events(journal_path)
    assert len(events) == 3
    assert events[1].event_type is JournalEventType.SETUP_ADMITTED
    assert events[1].payload["setup_id"] == "SETUP-ITC-001"
    assert events[2].event_type is JournalEventType.SETUP_ADMITTED
    assert events[2].payload["setup_id"] == "SETUP-RELIANCE-002"


def test_repeated_snapshots_after_restart_deduplicate(
    journal_path: Path,
    snapshot_file: Path,
):
    session_id = "SESSION-REPLAY-01"
    clock = lambda: _utc(9, 30, 0)

    # 1. First run: process snapshot and admit 2 setups
    writer1 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl1 = ShortlistPaperController(journal=writer1, clock=clock)
    batch1 = ctrl1.process_snapshot(snapshot_file)
    assert batch1.accepted_count == 2
    assert writer1.last_seq == 3

    # 2. Restart: new controller instance with same journal path
    writer2 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl2 = ShortlistPaperController(journal=writer2, clock=clock)

    # Replay on startup must recover both admitted setup IDs
    assert ctrl2.processed_setup_count == 2
    assert ctrl2.pending_setup_count == 2
    assert ctrl2.is_setup_processed("SETUP-ITC-001")
    assert ctrl2.is_setup_processed("SETUP-RELIANCE-002")
    assert ctrl2.is_setup_pending("SETUP-ITC-001")
    assert ctrl2.is_setup_pending("SETUP-RELIANCE-002")

    # 3. Process the snapshot again: both must be rejected as duplicates!
    batch2 = ctrl2.process_snapshot(snapshot_file)
    assert batch2.success
    assert batch2.accepted_count == 0
    assert batch2.duplicate_count == 2
    # No new events written
    assert writer2.last_seq == 3


def test_expiry_and_invalidation_replay(
    journal_path: Path,
    snapshot_file: Path,
):
    session_id = "SESSION-LIFECYCLE-01"
    clock = lambda: _utc(9, 30, 0)

    # 1. Admit setups
    writer1 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl1 = ShortlistPaperController(journal=writer1, clock=clock)
    ctrl1.process_snapshot(snapshot_file)
    assert ctrl1.pending_setup_count == 2

    # 2. Expire ITC and Invalidate RELIANCE
    ctrl1.expire_setup("SETUP-ITC-001", reason="Validity deadline elapsed")
    ctrl1.invalidate_setup("SETUP-RELIANCE-002", reason="Stop loss breached before entry")

    assert ctrl1.pending_setup_count == 0
    assert ctrl1.is_setup_expired("SETUP-ITC-001")
    assert ctrl1.is_setup_invalidated("SETUP-RELIANCE-002")
    assert writer1.last_seq == 5  # SESSION_INIT (1) + 2 ADMITTED + 1 EXPIRED + 1 INVALIDATED

    # 3. Restart controller
    writer2 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl2 = ShortlistPaperController(journal=writer2, clock=clock)

    # Replay must accurately restore that both setups were processed, but none are pending
    assert ctrl2.processed_setup_count == 2
    assert ctrl2.pending_setup_count == 0
    assert ctrl2.is_setup_expired("SETUP-ITC-001")
    assert ctrl2.is_setup_invalidated("SETUP-RELIANCE-002")
    assert not ctrl2.is_setup_pending("SETUP-ITC-001")
    assert not ctrl2.is_setup_pending("SETUP-RELIANCE-002")


def test_preservation_of_frozen_setup_levels(
    journal_path: Path,
    tmp_path: Path,
):
    session_id = "SESSION-FROZEN-01"
    clock = lambda: _utc(9, 30, 0)

    # 1. Initial snapshot with original frozen levels
    snap1_file = _build_snapshot_file(
        tmp_path / "snap1.json",
        snapshot_time=_utc(9, 30, 0),
        active_setups=[
            {
                "setup_id": "SETUP-ITC-FROZEN",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 262.00,
                "stop_loss": 260.00,
                "target": 266.00,
                "risk_reward": 2.0,
                "valid_until": _utc(9, 45, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.85,
                "ltp": 261.50,
                "change_pct": 0.005,
            }
        ],
    )

    writer1 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl1 = ShortlistPaperController(journal=writer1, clock=clock)
    ctrl1.process_snapshot(snap1_file)

    itc1 = ctrl1.get_pending_setup("SETUP-ITC-FROZEN")
    assert itc1 is not None
    assert itc1.entry_price == 262.00
    assert itc1.stop_loss == 260.00
    assert itc1.target == 266.00

    # 2. Restart controller and process a modified snapshot (simulating producer changing LTP or dynamic levels)
    writer2 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl2 = ShortlistPaperController(journal=writer2, clock=lambda: _utc(9, 31, 5))

    snap2_file = _build_snapshot_file(
        tmp_path / "snap2.json",
        snapshot_time=_utc(9, 31, 0),
        active_setups=[
            {
                "setup_id": "SETUP-ITC-FROZEN",
                "symbol": "ITC",
                "direction": "BUY",
                "entry": 265.00,  # Refreshed dynamic entry (must be ignored!)
                "stop_loss": 263.00,
                "target": 270.00,
                "risk_reward": 2.5,
                "valid_until": _utc(10, 0, 0).isoformat(),
                "status": "CONFIRMED",
                "score": 0.95,
                "ltp": 264.00,
                "change_pct": 0.015,
            }
        ],
    )

    batch2 = ctrl2.process_snapshot(snap2_file)
    assert batch2.duplicate_count == 1

    # Original frozen levels MUST remain strictly preserved!
    itc2 = ctrl2.get_pending_setup("SETUP-ITC-FROZEN")
    assert itc2 is not None
    assert itc2.entry_price == 262.00
    assert itc2.stop_loss == 260.00
    assert itc2.target == 266.00
    assert itc2.valid_until == _utc(9, 45, 0)


def test_crash_after_durable_admission_recovers_idempotently(
    journal_path: Path,
    session_id: str = "SESSION-CRASH-01",
):
    clock = lambda: _utc(9, 30, 0)
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
    )

    # Durably write SETUP_ADMITTED directly to journal (simulating crash before memory was updated)
    writer.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-CRASH-001",
            "symbol": "TCS",
            "direction": "BUY",
            "entry_price": 3200.0,
            "stop_loss": 3180.0,
            "target": 3250.0,
            "risk_reward": 2.5,
            "valid_until": _utc(9, 45, 0).isoformat(),
            "status": "CONFIRMED",
            "snapshot_timestamp": _utc(9, 30, 0).isoformat(),
            "score": 0.90,
        },
    )

    # Restart controller: must recover SETUP-CRASH-001 into in-memory registry
    writer_restarted = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl = ShortlistPaperController(journal=writer_restarted, clock=clock)

    assert ctrl.is_setup_processed("SETUP-CRASH-001")
    assert ctrl.is_setup_pending("SETUP-CRASH-001")
    candidate = ctrl.get_pending_setup("SETUP-CRASH-001")
    assert candidate is not None
    assert candidate.entry_price == 3200.0


def test_journal_io_failure_blocks_admission(
    journal_path: Path,
    snapshot_file: Path,
):
    session_id = "SESSION-IO-FAIL-01"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    clock = lambda: _utc(9, 30, 0)
    controller = ShortlistPaperController(journal=writer, clock=clock)

    # Simulate fsync failure during snapshot processing
    with patch("os.fsync", side_effect=OSError("Disk write error")):
        with pytest.raises(JournalIOError, match="Failed to append and fsync"):
            controller.process_snapshot(snapshot_file)

    # In-memory registry must NOT be mutated on failure and writer is poisoned
    assert controller.processed_setup_count == 0
    assert controller.pending_setup_count == 0
    assert writer.is_poisoned

    # A second append attempt on the poisoned writer must immediately fail closed without writing
    records_before = journal_path.read_text(encoding="utf-8").count("\n")
    with pytest.raises(JournalIOError, match="writer is in a poisoned state"):
        writer.append(
            JournalEventType.SETUP_EXPIRED,
            {"setup_id": "SETUP-TEST", "symbol": "ITC", "reason": "Test"},
        )
    records_after = journal_path.read_text(encoding="utf-8").count("\n")
    assert records_before == records_after


def test_corrupt_journal_blocks_startup(
    journal_path: Path,
):
    session_id = "SESSION-CORRUPT-STARTUP"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "strategy_version": "STRAT-v1.0",
            "model_version": "v1.0",
            "risk_version": "RISK-v1.0",
        },
    )

    # Corrupt line in journal
    with open(journal_path, "a", encoding="utf-8") as f:
        f.write("{THIS_IS_CORRUPTED_JSON}\n")

    # Re-opening writer and controller must fail closed
    with pytest.raises(CorruptJournalRecordError):
        PaperJournalWriter(journal_path, session_id=session_id)


def test_session_configuration_mismatch_fails_closed(
    journal_path: Path,
):
    session_id = "SESSION-CONFIG-MISMATCH"
    writer1 = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl1 = ShortlistPaperController(
        journal=writer1,
        session_config={
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
        },
    )

    # Restart controller with mismatched initial_equity
    writer2 = PaperJournalWriter(journal_path, session_id=session_id)
    with pytest.raises(IncompatibleSessionError, match="Session configuration mismatch for 'initial_equity'"):
        ShortlistPaperController(
            journal=writer2,
            session_config={
                "initial_equity": 200_000.0,  # Mismatched!
                "fee_bps": 5.0,
                "slippage_bps": 2.0,
                "session_cutoff_time": "15:15",
                "market_timezone": "Asia/Kolkata",
            },
        )


def test_session_finalize_prevents_subsequent_operations(
    journal_path: Path,
    snapshot_file: Path,
):
    session_id = "SESSION-FINALIZE-CONTROLLER"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    clock = lambda: _utc(9, 30, 0)
    controller = ShortlistPaperController(journal=writer, clock=clock)

    controller.finalize_session(
        final_equity=100_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        gross_exposure=0.0,
        open_positions=0,
        completed_trades=0,
    )

    # Further snapshots must fail closed
    with pytest.raises(IncompatibleSessionError, match="is finalized; no further snapshots can be processed"):
        controller.process_snapshot(snapshot_file)

    # Initializing a new controller on finalized journal must fail closed
    writer2 = PaperJournalWriter(journal_path, session_id=session_id)
    with pytest.raises(IncompatibleSessionError, match="is finalized; cannot resume controller"):
        ShortlistPaperController(journal=writer2, clock=clock)


def test_controller_finalization_without_journal_blocks_operations(snapshot_file: Path):
    clock = lambda: _utc(9, 30, 0)
    controller = ShortlistPaperController(journal=None, clock=clock)
    assert not controller.is_finalized

    controller.finalize_session(
        final_equity=100_000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        gross_exposure=0.0,
        open_positions=0,
        completed_trades=0,
    )
    assert controller.is_finalized

    # Calling finalize_session again raises IncompatibleSessionError
    with pytest.raises(IncompatibleSessionError, match="is already finalized"):
        controller.finalize_session()

    # Process snapshot on finalized unjournaled controller must fail closed
    with pytest.raises(IncompatibleSessionError, match="is finalized; no further snapshots can be processed"):
        controller.process_snapshot(snapshot_file)

    # Lifecycle mutations must fail closed
    with pytest.raises(IncompatibleSessionError, match="is finalized; cannot expire setup"):
        controller.expire_setup("ANY-SETUP")

    with pytest.raises(IncompatibleSessionError, match="is finalized; cannot invalidate setup"):
        controller.invalidate_setup("ANY-SETUP")


def test_recovery_expiry_evaluation_strict_boundary(
    journal_path: Path,
):
    session_id = "SESSION-RECOVERY-EXPIRY"
    t_start = _utc(9, 30, 0)
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
        },
        timestamp=t_start,
    )

    # 1. SETUP-PAST: deadline at 09:40:00 (strictly past at 09:45:00)
    writer.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-PAST",
            "symbol": "ITC",
            "direction": "BUY",
            "entry_price": 260.0,
            "stop_loss": 255.0,
            "target": 270.0,
            "risk_reward": 2.0,
            "valid_until": _utc(9, 40, 0).isoformat(),
            "status": "CONFIRMED",
        },
        timestamp=t_start,
    )

    # 2. SETUP-EXACT: deadline exactly at 09:45:00 (boundary test: now == valid_until is NOT expired)
    writer.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-EXACT",
            "symbol": "TCS",
            "direction": "BUY",
            "entry_price": 3200.0,
            "stop_loss": 3150.0,
            "target": 3300.0,
            "risk_reward": 2.0,
            "valid_until": _utc(9, 45, 0).isoformat(),
            "status": "CONFIRMED",
        },
        timestamp=t_start,
    )

    # 3. SETUP-FUTURE: deadline at 09:50:00 (future valid)
    writer.append(
        JournalEventType.SETUP_ADMITTED,
        {
            "setup_id": "SETUP-FUTURE",
            "symbol": "INFY",
            "direction": "BUY",
            "entry_price": 1800.0,
            "stop_loss": 1780.0,
            "target": 1840.0,
            "risk_reward": 2.0,
            "valid_until": _utc(9, 50, 0).isoformat(),
            "status": "CONFIRMED",
        },
        timestamp=t_start,
    )

    # Restart controller at authoritative time 09:45:00
    t_restart = _utc(9, 45, 0)
    writer_restarted = PaperJournalWriter(journal_path, session_id=session_id)
    ctrl = ShortlistPaperController(
        journal=writer_restarted,
        clock=lambda: t_restart,
        session_config={
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
        },
    )

    # SETUP-PAST must be expired automatically during recovery
    assert ctrl.is_setup_expired("SETUP-PAST")
    assert not ctrl.is_setup_pending("SETUP-PAST")

    # SETUP-EXACT must remain pending (now == valid_until is NOT expired)
    assert ctrl.is_setup_pending("SETUP-EXACT")
    assert not ctrl.is_setup_expired("SETUP-EXACT")

    # SETUP-FUTURE must remain pending
    assert ctrl.is_setup_pending("SETUP-FUTURE")
    assert not ctrl.is_setup_expired("SETUP-FUTURE")

    assert ctrl.pending_setup_count == 2
    assert ctrl.processed_setup_count == 3


def test_session_configuration_missing_keys_and_typos_fail_closed(journal_path: Path):
    session_id = "SESSION-CONFIG-STRICT"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    ShortlistPaperController(
        journal=writer,
        session_config={
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
        },
    )

    # 1. Typo in expected config key
    writer2 = PaperJournalWriter(journal_path, session_id=session_id)
    with pytest.raises(IncompatibleSessionError, match="missing from journal SESSION_INIT"):
        ShortlistPaperController(
            journal=writer2,
            session_config={
                "initial_capital": 100_000.0,  # Typo!
                "fee_bps": 5.0,
                "slippage_bps": 2.0,
                "session_cutoff_time": "15:15",
                "market_timezone": "Asia/Kolkata",
            },
        )

    # 2. Expected custom key missing from journal SESSION_INIT
    writer3 = PaperJournalWriter(journal_path, session_id=session_id)
    with pytest.raises(IncompatibleSessionError, match="Expected session configuration key 'strategy_version' missing from journal SESSION_INIT"):
        ShortlistPaperController(
            journal=writer3,
            session_config={
                "initial_equity": 100_000.0,
                "fee_bps": 5.0,
                "slippage_bps": 2.0,
                "session_cutoff_time": "15:15",
                "market_timezone": "Asia/Kolkata",
                "strategy_version": "STRAT-v2.0",  # Missing in journal!
            },
        )

    # 3. Journal record missing a required schema key fails closed with CorruptJournalRecordError
    corrupt_journal_path = journal_path.parent / "corrupt_init_journal.jsonl"
    corrupt_event = {
        "schema_version": CURRENT_SCHEMA_VERSION,
        "session_id": "SESSION-CORRUPT-INIT",
        "seq": 1,
        "event_id": "EVT-CORRUPT-01",
        "event_type": JournalEventType.SESSION_INIT.value,
        "timestamp": _utc(9, 30, 0).isoformat(),
        "payload": {
            "initial_equity": 100_000.0,
            # fee_bps missing!
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
        },
    }
    corrupt_journal_path.write_text(json.dumps(corrupt_event) + "\n", encoding="utf-8")
    with pytest.raises(CorruptJournalRecordError, match="SESSION_INIT payload missing required field 'fee_bps'"):
        PaperJournalWriter(corrupt_journal_path, session_id="SESSION-CORRUPT-INIT")


def test_lifecycle_transitions_are_idempotent(journal_path: Path, snapshot_file: Path):
    session_id = "SESSION-IDEMPOTENT-LIFECYCLE"
    writer = PaperJournalWriter(journal_path, session_id=session_id)
    clock = lambda: _utc(9, 30, 0)
    controller = ShortlistPaperController(journal=writer, clock=clock)

    controller.process_snapshot(snapshot_file)
    assert controller.is_setup_pending("SETUP-ITC-001")
    assert controller.is_setup_pending("SETUP-RELIANCE-002")
    seq_after_admit = writer.last_seq

    # 1. First expiry returns True and appends event
    assert controller.expire_setup("SETUP-ITC-001") is True
    assert writer.last_seq == seq_after_admit + 1
    assert controller.is_setup_expired("SETUP-ITC-001")
    assert not controller.is_setup_pending("SETUP-ITC-001")

    # 2. Repeated expiry returns False (idempotent) and appends NO event
    assert controller.expire_setup("SETUP-ITC-001") is False
    assert writer.last_seq == seq_after_admit + 1

    # 3. Invalidation on already expired setup returns False and appends NO event
    assert controller.invalidate_setup("SETUP-ITC-001") is False
    assert writer.last_seq == seq_after_admit + 1

    # 4. First invalidation on RELIANCE returns True and appends event
    assert controller.invalidate_setup("SETUP-RELIANCE-002") is True
    assert writer.last_seq == seq_after_admit + 2
    assert controller.is_setup_invalidated("SETUP-RELIANCE-002")
    assert not controller.is_setup_pending("SETUP-RELIANCE-002")

    # 5. Repeated invalidation returns False (idempotent) and appends NO event
    assert controller.invalidate_setup("SETUP-RELIANCE-002") is False
    assert writer.last_seq == seq_after_admit + 2

    # 6. Expiry on already invalidated setup returns False and appends NO event
    assert controller.expire_setup("SETUP-RELIANCE-002") is False
    assert writer.last_seq == seq_after_admit + 2


def test_strict_clock_contract_rejects_naive_datetime(snapshot_file: Path):
    # Timezone-aware clock passes
    aware_clock = lambda: _utc(9, 30, 0)
    ctrl_ok = ShortlistPaperController(clock=aware_clock)
    assert ctrl_ok._now().tzinfo is not None

    # Timezone-naive clock on controller raises ValueError
    naive_clock = lambda: datetime(2026, 10, 15, 9, 30, 0)
    ctrl_naive = ShortlistPaperController(clock=naive_clock)
    with pytest.raises(ValueError, match="Authoritative clock must return timezone-aware datetime"):
        ctrl_naive.process_snapshot(snapshot_file)

    # Timezone-naive clock on SnapshotAdapter fails closed with error
    adapter = SnapshotAdapter(clock=naive_clock)
    res = adapter.read_snapshot(snapshot_file)
    assert not res.success
    assert "clock provider returned timezone-naive datetime" in res.errors
