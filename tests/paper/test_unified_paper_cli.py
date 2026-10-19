"""Focused integration tests for Unified Paper Replay CLI (SB-PAPER-01.3.7.3)."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from paper.virtual_session import VirtualAccountSnapshot
from scripts.run_unified_paper_loop import (
    main,
    run_unified_paper_replay,
    _compute_deterministic_session_id,
)
from trading.paper.paper_journal import (
    JournalEventType,
    PaperJournalReader,
)


IST = timezone(timedelta(hours=5, minutes=30))


def _make_cli_test_snapshot(
    tmp_path: Path,
    *,
    num_bars: int = 4,
    start_time: str = "2026-10-15T09:15:00+05:30",
    symbols: tuple[str, ...] = ("ITC", "RELIANCE"),
    fillable_setup: bool = False,
    exit_type: str | None = None,
    complete_session: bool = False,
    market_status: str | None = None,
    session_state_status: str | None = None,
    session_date: str = "2026-10-15",
    omit_metadata: bool = False,
) -> Path:
    """Create a synthetic snapshot fixture for CLI integration testing."""
    if complete_session:
        num_bars = 75

    start_dt = datetime.fromisoformat(start_time)
    tf_delta = timedelta(minutes=5)

    charts = {}
    charts_meta = {}

    for sym in symbols:
        bar_list = []
        base_price = 250.0 if sym == "ITC" else 1200.0
        for i in range(num_bars):
            bar_ts = start_dt + (i * tf_delta)
            # If fillable_setup requested, bar 2 low reaches 248.0 (below entry 250.0)
            offset = float(i % 3)
            low_p = (base_price - 2.0) if (fillable_setup and sym == "ITC" and i == 2) else (base_price + offset - 0.5)
            high_p = base_price + offset + 2.0
            open_p = base_price + offset
            close_p = base_price + offset + 0.5

            if fillable_setup and sym == "ITC" and i == 3 and exit_type:
                if exit_type == "TARGET":
                    open_p = base_price + 3.0
                    high_p = 266.0
                    low_p = base_price + 1.0
                    close_p = 265.5
                elif exit_type == "STOP_LOSS":
                    open_p = base_price - 5.0
                    high_p = base_price - 4.0
                    low_p = 239.0
                    close_p = base_price - 10.0

            bar_list.append({
                "timestamp": bar_ts.isoformat(),
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": 1000.0 * (i + 1),
            })
        charts[sym] = bar_list
        last_ts = bar_list[-1]["timestamp"]
        charts_meta[sym] = {
            "freshness_state": "MARKET_CLOSED" if complete_session else "LIVE",
            "candle_age_seconds": 2.0,
            "is_forming": False,
            "candle_time": last_ts,
            "session_date": session_date,
            "bar_count": num_bars,
        }

    daily_shortlist = {"active": [], "history": []}
    if fillable_setup:
        # Setup confirmed at 09:16, active at bar 0 completion (09:20), touched at bar 2 (09:25-09:30)
        setup1 = {
            "setup_id": "SETUP-CLI-FILLABLE",
            "symbol": "ITC",
            "direction": "BUY",
            "entry_price": 250.0,
            "stop_loss": 240.0,
            "target": 265.0,
            "risk_reward": 1.5,
            "created_at": (start_dt + timedelta(minutes=1)).isoformat(),
            "confirmed_at": (start_dt + timedelta(minutes=1)).isoformat(),
            "valid_until": (start_dt + timedelta(minutes=30)).isoformat(),
            "status": "CONFIRMED",
        }
        daily_shortlist["history"].append(setup1)

    if market_status is not None:
        effective_market_status = market_status
    else:
        effective_market_status = "POST_MARKET_CLOSED" if complete_session else "LIVE_OPEN"

    if session_state_status is not None:
        effective_session_state_status = session_state_status
    else:
        effective_session_state_status = "POST_MARKET_CLOSED" if complete_session else "LIVE_OPEN"

    payload: dict[str, Any] = {
        "timestamp": (start_dt + (num_bars * tf_delta)).isoformat(),
        "market": {
            "is_live": not complete_session,
            "freshness_state": "MARKET_CLOSED" if complete_session else "LIVE",
            "symbol": symbols[0],
            "candle_age_seconds": 2.0,
            "candle_time": charts[symbols[0]][-1]["timestamp"],
            "last_valid_candle_time": charts[symbols[0]][-1]["timestamp"],
            "session_date": session_date,
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
            "daily_shortlist": daily_shortlist,
        },
    }
    if effective_market_status:
        payload["market"]["status"] = effective_market_status

    if not omit_metadata:
        session_state_dict: dict[str, Any] = {
            "is_trading_day": True,
            "is_open": not complete_session,
            "session_date": session_date,
        }
        if effective_session_state_status:
            session_state_dict["status"] = effective_session_state_status

        payload["metadata"] = {
            "snapshot_generation_time": (start_dt + (num_bars * tf_delta)).isoformat(),
            "exchange": "NSE",
            "session_date": session_date,
            "candle_start_time": charts[symbols[0]][-1]["timestamp"],
            "candle_end_time": (start_dt + (num_bars * tf_delta)).isoformat(),
            "session_state": session_state_dict,
        }

    snap_file = tmp_path / "operator_snapshot.json"
    snap_file.parent.mkdir(parents=True, exist_ok=True)
    snap_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return snap_file


def test_cli_valid_one_session_replay(tmp_path):
    """Verify clean execution of a single full replay session with output validation."""
    snap_file = _make_cli_test_snapshot(tmp_path, complete_session=True)
    out_dir = tmp_path / "replay_output"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="CLI-RUN-001",
        initial_equity=100_000.0,
    )

    assert summary["status"] == "COMPLETED_FINALIZED"
    assert summary["session_id"] == "CLI-RUN-001"
    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["broker_execution"] is False
    assert summary["is_finalized"] is True
    assert summary["open_positions_remaining"] == 0

    # Verify journal file existence and readability
    journal_path = Path(summary["journal_file"])
    assert journal_path.exists()
    events = PaperJournalReader.read_events(journal_path, expected_session_id="CLI-RUN-001")
    assert len(events) >= 5
    assert events[0].event_type == JournalEventType.SESSION_INIT
    assert events[-1].event_type == JournalEventType.SESSION_FINALIZE

    # Verify virtual account ledger and summary
    ledger_path = Path(summary["ledger_file"])
    assert ledger_path.exists()
    ledger_lines = ledger_path.read_text(encoding="utf-8").strip().split("\n")
    assert len(ledger_lines) == 75

    summary_path = Path(summary["summary_file"])
    assert summary_path.exists()
    data = json.loads(summary_path.read_text(encoding="utf-8"))
    assert data["session_id"] == "CLI-RUN-001"
    assert data["final_equity"] == pytest.approx(100_000.0)


def test_cli_invalid_or_missing_input(tmp_path):
    """Verify CLI fails closed on non-existent or corrupt snapshot input."""
    out_dir = tmp_path / "out"

    # Missing file
    with pytest.raises(FileNotFoundError, match="does not exist"):
        run_unified_paper_replay(
            snapshot_path=tmp_path / "non_existent.json",
            output_dir=out_dir,
        )

    # Corrupt JSON file
    corrupt_file = tmp_path / "corrupt.json"
    corrupt_file.write_text("{ corrupt ...", encoding="utf-8")
    with pytest.raises(Exception):
        run_unified_paper_replay(
            snapshot_path=corrupt_file,
            output_dir=out_dir,
        )


def test_cli_collision_guard_and_deterministic_session_id(tmp_path):
    """Verify fail-closed collision prevention and deterministic session ID generation."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=2)
    out_dir = tmp_path / "out"

    # Compute deterministic session ID
    det_id = _compute_deterministic_session_id(snap_file)
    assert det_id.startswith("REPLAY-")

    # Run 1 succeeds
    run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=det_id,
        allow_existing_session=False,
    )

    # Run 2 with same session_id and allow_existing_session=False fails closed!
    with pytest.raises(RuntimeError, match="Journal already exists"):
        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=det_id,
            allow_existing_session=False,
        )


def test_cli_simulated_clock_injection(tmp_path):
    """Verify injected authoritative clock strictly governs event timestamps in journal."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=3, start_time="2026-10-15T09:15:00+05:30")
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="CLOCK-TEST-001",
        latency_seconds=2.0,
    )

    events = PaperJournalReader.read_events(Path(summary["journal_file"]))
    # First event SESSION_INIT is at 09:15:00 IST (03:45:00 UTC)
    assert events[0].timestamp == datetime(2026, 10, 15, 3, 45, tzinfo=timezone.utc)
    # Subsequent candle events must fall within the simulated 2026-10-15 trading window
    for e in events:
        assert e.timestamp.year == 2026
        assert e.timestamp.month == 10
        assert e.timestamp.day == 15


def test_cli_session_scoping_isolation(tmp_path):
    """Verify distinct sessions produce completely isolated journals and ledgers."""
    snap_file = _make_cli_test_snapshot(tmp_path, complete_session=True)
    out_dir = tmp_path / "out"

    res_a = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="SESSION-A",
    )
    res_b = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="SESSION-B",
    )

    assert Path(res_a["journal_file"]).name == "SESSION-A.jsonl"
    assert Path(res_b["journal_file"]).name == "SESSION-B.jsonl"
    assert Path(res_a["ledger_file"]).parent.name == "SESSION-A"
    assert Path(res_b["ledger_file"]).parent.name == "SESSION-B"

    events_a = PaperJournalReader.read_events(Path(res_a["journal_file"]))
    events_b = PaperJournalReader.read_events(Path(res_b["journal_file"]))
    assert all(e.session_id == "SESSION-A" for e in events_a)
    assert all(e.session_id == "SESSION-B" for e in events_b)


def test_cli_finalization_and_position_squareoff(tmp_path):
    """Verify open positions are squared off cleanly at finalization with SESSION_CLOSE."""
    snap_file = _make_cli_test_snapshot(tmp_path, complete_session=True, fillable_setup=True)
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="FILL-TEST-001",
    )

    assert summary["orders_filled"] == 1
    assert summary["trades_exited"] == 1
    assert summary["open_positions_remaining"] == 0
    assert summary["completed_outcomes_count"] == 1

    # Verify POSITION_CLOSED event logged with SESSION_CLOSE in journal
    events = PaperJournalReader.read_events(Path(summary["journal_file"]))
    closed_events = [e for e in events if e.event_type == JournalEventType.POSITION_CLOSED]
    assert len(closed_events) == 1
    assert closed_events[0].payload["exit_reason"] == "SESSION_CLOSE"


def test_cli_broker_execution_disabled(tmp_path):
    """Verify broker execution remains strictly disabled throughout CLI replay."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=2)
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="SAFETY-TEST-001",
    )

    assert summary["broker_execution"] is False
    events = PaperJournalReader.read_events(Path(summary["journal_file"]))
    # No broker events
    for e in events:
        assert "broker_order" not in e.payload
        assert e.payload.get("broker_execution", False) is False


def test_cli_entrypoint_main_sys_argv(tmp_path):
    """Verify main() entrypoint parses arguments and exits with code 0."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=2)
    out_dir = tmp_path / "out"

    argv = [
        "--snapshot-path", str(snap_file),
        "--output-dir", str(out_dir),
        "--session-id", "MAIN-TEST-001",
        "--max-bars", "2",
    ]
    ret = main(argv)
    assert ret == 0


def test_cli_recorded_full_day_replay(tmp_path):
    """Verify full-day replay of recorded 2026-10-15 shadow session via CLI."""
    fixture_path = Path(".stock_bot_runtime/sessions/V1_11_2_FULL_DAY_SHADOW_20261015/operator_snapshot.json")
    if not fixture_path.exists():
        pytest.skip(f"Fixture {fixture_path} not found")

    out_dir = tmp_path / "full_day_replay"
    summary = run_unified_paper_replay(
        snapshot_path=fixture_path,
        output_dir=out_dir,
        session_id="FULL-DAY-REPLAY-20261015",
    )

    assert summary["status"] == "COMPLETED_FINALIZED"
    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["open_positions_remaining"] == 0
    assert summary["pending_setups_remaining"] == 0
    assert summary["setups_admitted"] == 68
    assert summary["is_finalized"] is True
    assert Path(summary["journal_file"]).exists()
    assert Path(summary["ledger_file"]).exists()


def test_cli_max_bars_below_total_bars(tmp_path):
    """Verify replay with max_bars < total_bars produces an unfinalized partial diagnostic run."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=6)
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="PARTIAL-001",
        max_bars=3,
    )

    assert summary["bars_processed"] == 3
    assert summary["total_bars_available"] == 6
    assert summary["is_partial"] is True
    assert summary["is_finalized"] is False
    assert summary["session_mode"] == "PARTIAL_DIAGNOSTIC"
    assert summary["status"] == "PARTIAL_DIAGNOSTIC"
    assert summary["ledger_file"] is None
    assert summary["account_summary_file"] is None

    # Complete-session ledger and summary must NOT exist
    vs_dir = out_dir / "virtual_sessions" / "PARTIAL-001"
    assert not (vs_dir / "account_summary.json").exists()
    assert not (vs_dir / "account_ledger.jsonl").exists()

    # Diagnostic partial ledger must exist and contain 3 point-in-time marks
    assert (vs_dir / "partial_account_ledger.jsonl").exists()
    lines = (vs_dir / "partial_account_ledger.jsonl").read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 3


def test_cli_max_bars_equal_total_bars(tmp_path):
    """Verify replay with max_bars == total_bars completes and finalizes as a full session."""
    snap_file = _make_cli_test_snapshot(tmp_path, complete_session=True)
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="EQUAL-001",
        max_bars=75,
    )

    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["is_partial"] is False
    assert summary["is_finalized"] is True
    assert summary["session_mode"] == "COMPLETE_SESSION"
    assert summary["status"] == "COMPLETED_FINALIZED"
    assert summary["ledger_file"] is not None
    assert Path(summary["ledger_file"]).exists()
    assert summary["account_summary_file"] is not None
    assert Path(summary["account_summary_file"]).exists()


def test_cli_no_max_bars_argument(tmp_path):
    """Verify replay without max_bars processes all bars and finalizes completely."""
    snap_file = _make_cli_test_snapshot(tmp_path, complete_session=True)
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="NO-MAX-001",
        max_bars=None,
    )

    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["is_partial"] is False
    assert summary["is_finalized"] is True
    assert summary["session_mode"] == "COMPLETE_SESSION"
    assert summary["status"] == "COMPLETED_FINALIZED"


def test_cli_partial_run_journal_and_position_status(tmp_path):
    """Verify partial replay preserves open positions and does not log false SESSION_CLOSE or SESSION_FINALIZE."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=5, fillable_setup=True)
    out_dir = tmp_path / "out"

    # Truncate at bar 3 (bars 0, 1, 2 processed; setup fills at bar 2)
    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="PARTIAL-POS-001",
        max_bars=3,
    )

    assert summary["is_partial"] is True
    assert summary["is_finalized"] is False
    assert summary["orders_filled"] == 1
    # Trade must NOT be force-closed: it remains an active open position!
    assert summary["trades_exited"] == 0
    assert summary["open_positions_remaining"] == 1
    assert summary["completed_outcomes_count"] == 0

    # Journal must remain valid, unpoisoned, and free of premature finalization events
    journal_path = Path(summary["journal_file"])
    events = PaperJournalReader.read_events(journal_path, expected_session_id="PARTIAL-POS-001")
    event_types = [e.event_type for e in events]
    assert JournalEventType.POSITION_OPENED in event_types
    assert JournalEventType.SESSION_FINALIZE not in event_types
    for e in events:
        if e.event_type == JournalEventType.POSITION_CLOSED:
            assert e.payload.get("exit_reason") != "SESSION_CLOSE"


def test_cli_complete_session_finalization(tmp_path):
    """Verify complete session cleanly squares off open positions with SESSION_CLOSE and emits SESSION_FINALIZE."""
    snap_file = _make_cli_test_snapshot(tmp_path, complete_session=True, fillable_setup=True)
    out_dir = tmp_path / "out"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="COMPLETE-POS-001",
        max_bars=75,
    )

    assert summary["is_partial"] is False
    assert summary["is_finalized"] is True
    assert summary["orders_filled"] == 1
    assert summary["trades_exited"] == 1
    assert summary["open_positions_remaining"] == 0

    # Journal must include POSITION_CLOSED with SESSION_CLOSE and terminate with SESSION_FINALIZE
    journal_path = Path(summary["journal_file"])
    events = PaperJournalReader.read_events(journal_path, expected_session_id="COMPLETE-POS-001")
    assert events[-1].event_type == JournalEventType.SESSION_FINALIZE
    closed_events = [e for e in events if e.event_type == JournalEventType.POSITION_CLOSED]
    assert len(closed_events) == 1
    assert closed_events[0].payload["exit_reason"] == "SESSION_CLOSE"


def test_cli_repeated_run_collision_protection_partial_and_complete(tmp_path):
    """Verify collision protection fails closed on repeated runs for both partial and complete replays."""
    snap_file = _make_cli_test_snapshot(tmp_path, num_bars=4)
    out_dir = tmp_path / "out"

    # 1. Partial session collision
    run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id="COLLISION-PARTIAL",
        max_bars=2,
    )
    with pytest.raises(RuntimeError, match="Journal already exists"):
        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id="COLLISION-PARTIAL",
            max_bars=2,
            allow_existing_session=False,
        )

    # 2. Complete session collision
    snap_file_complete = _make_cli_test_snapshot(tmp_path / "complete_dir", complete_session=True)
    run_unified_paper_replay(
        snapshot_path=snap_file_complete,
        output_dir=out_dir,
        session_id="COLLISION-COMPLETE",
    )
    with pytest.raises(RuntimeError, match="Journal already exists"):
        run_unified_paper_replay(
            snapshot_path=snap_file_complete,
            output_dir=out_dir,
            session_id="COLLISION-COMPLETE",
            allow_existing_session=False,
        )


def test_cli_in_session_target_exit(tmp_path: Path):
    """CLI replay with fill and subsequent in-session TARGET exit before cutoff."""
    snap_file = _make_cli_test_snapshot(
        tmp_path,
        complete_session=True,
        fillable_setup=True,
        exit_type="TARGET",
    )
    out_dir = tmp_path / "out_target"
    session_id = "SESSION-TARGET-EXIT-001"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=session_id,
        initial_equity=100_000.0,
    )

    assert summary["status"] == "COMPLETED_FINALIZED"
    assert summary["is_partial"] is False
    assert summary["is_finalized"] is True
    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["orders_filled"] == 1
    assert summary["trades_exited"] == 1
    assert summary["open_positions_remaining"] == 0
    assert summary["realized_pnl"] > 0

    # Read journal events and verify lifecycle
    journal_path = Path(summary["journal_file"])
    events = PaperJournalReader.read_events(journal_path, expected_session_id=session_id)

    opened_events = [e for e in events if e.event_type == JournalEventType.POSITION_OPENED]
    assert len(opened_events) == 1
    trade_id = opened_events[0].payload["trade_id"]
    assert trade_id.startswith("TRADE-ITC-SETUP-CLI-FILLABLE-")

    closed_events = [e for e in events if e.event_type == JournalEventType.POSITION_CLOSED]
    assert len(closed_events) == 1
    assert closed_events[0].payload["trade_id"] == trade_id
    assert closed_events[0].payload["exit_reason"] == "TARGET"
    assert closed_events[0].payload["symbol"] == "ITC"
    assert closed_events[0].payload["net_pnl"] > 0

    # Verify final equity reconciliation
    assert round(summary["final_equity"], 2) == round(
        100_000.0 + summary["realized_pnl"], 2
    )
    # Ensure session finalizes cleanly with zero remaining positions to close
    assert events[-1].event_type == JournalEventType.SESSION_FINALIZE


def test_cli_in_session_stop_loss_exit(tmp_path: Path):
    """CLI replay with fill and subsequent in-session STOP_LOSS exit before cutoff."""
    snap_file = _make_cli_test_snapshot(
        tmp_path,
        complete_session=True,
        fillable_setup=True,
        exit_type="STOP_LOSS",
    )
    out_dir = tmp_path / "out_sl"
    session_id = "SESSION-SL-EXIT-001"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=session_id,
        initial_equity=100_000.0,
    )

    assert summary["status"] == "COMPLETED_FINALIZED"
    assert summary["is_partial"] is False
    assert summary["is_finalized"] is True
    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["orders_filled"] == 1
    assert summary["trades_exited"] == 1
    assert summary["open_positions_remaining"] == 0
    assert summary["realized_pnl"] < 0

    # Read journal events and verify lifecycle
    journal_path = Path(summary["journal_file"])
    events = PaperJournalReader.read_events(journal_path, expected_session_id=session_id)

    opened_events = [e for e in events if e.event_type == JournalEventType.POSITION_OPENED]
    assert len(opened_events) == 1
    trade_id = opened_events[0].payload["trade_id"]
    assert trade_id.startswith("TRADE-ITC-SETUP-CLI-FILLABLE-")

    closed_events = [e for e in events if e.event_type == JournalEventType.POSITION_CLOSED]
    assert len(closed_events) == 1
    assert closed_events[0].payload["trade_id"] == trade_id
    assert closed_events[0].payload["exit_reason"] == "STOP_LOSS"
    assert closed_events[0].payload["symbol"] == "ITC"
    assert closed_events[0].payload["net_pnl"] < 0

    # Verify final equity reconciliation
    assert round(summary["final_equity"], 2) == round(
        100_000.0 + summary["realized_pnl"], 2
    )
    # Ensure session finalizes cleanly with zero remaining positions to close
    assert events[-1].event_type == JournalEventType.SESSION_FINALIZE

