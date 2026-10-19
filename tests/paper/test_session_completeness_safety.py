"""Focused regression test suite for Replay Session Completeness & Finalization Safety (SB-PAPER-01.3.7.4.7C).

Verifies the core safety invariant:
    A missing final candle must NEVER be treated as proof that a session completed.
    A truncated, interrupted, or metadata-contradictory snapshot must never be finalized,
    force-square-off open positions, generate complete account ledgers, or allow equity rollover.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from scripts.run_unified_paper_loop import (
    main as cli_main,
    run_unified_paper_replay,
    validate_session_rollover,
)
from tests.paper.test_unified_paper_cli import _make_cli_test_snapshot
from trading.paper.paper_journal import (
    JournalEventType,
    PaperJournalReader,
)

IST = timezone(timedelta(hours=5, minutes=30))


def test_interrupted_27_bar_snapshot_cannot_finalize(tmp_path: Path) -> None:
    """1. Interrupted 27-bar snapshot (11:30 IST) must be marked PARTIAL_INTERRUPTED and not finalized."""
    # Create 27 bars (09:15 to 11:25 start timestamps) with fillable setup and LIVE_OPEN status
    snap_file = _make_cli_test_snapshot(
        tmp_path,
        num_bars=27,
        fillable_setup=True,
        market_status="LIVE_OPEN",
        session_state_status="LIVE_OPEN",
    )
    out_dir = tmp_path / "replay_27bar"
    session_id = "INTERRUPTED-27BAR-001"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=session_id,
        initial_equity=100_000.0,
    )

    # Replay processed all 27 bars in the snapshot, but session was interrupted!
    assert summary["bars_processed"] == 27
    assert summary["total_bars_available"] == 27
    assert summary["is_partial"] is True
    assert summary["is_finalized"] is False
    assert (
        "ACTIVE_SESSION_INTERRUPTED" in summary["completion_reason"]
        or "MISSING_FINAL_CANDLE" in summary["completion_reason"]
    )

    # Positions filled during the session must NOT be force-closed!
    assert summary["orders_filled"] == 1
    assert summary["trades_exited"] == 0
    assert summary["open_positions_remaining"] == 1

    # Complete-session ledger and summary must NOT exist
    vs_dir = out_dir / "virtual_sessions" / session_id
    assert summary["ledger_file"] is None
    assert summary["account_summary_file"] is None
    assert not (vs_dir / "account_summary.json").exists()
    assert not (vs_dir / "account_ledger.jsonl").exists()

    # Diagnostic partial ledger must exist
    assert summary["partial_ledger_file"] is not None
    assert Path(summary["partial_ledger_file"]).exists()

    # Journal must NOT contain SESSION_FINALIZE
    events = PaperJournalReader.read_events(Path(summary["journal_file"]), expected_session_id=session_id)
    event_types = [e.event_type for e in events]
    assert JournalEventType.POSITION_OPENED in event_types
    assert JournalEventType.SESSION_FINALIZE not in event_types


def test_snapshot_ending_before_final_candle_cannot_finalize(tmp_path: Path) -> None:
    """2. Snapshot ending before expected final candle (15:25 IST) must not finalize."""
    # 70 bars (09:15 to 15:00 start timestamps) even if status erroneously claims POST_MARKET_CLOSED
    snap_file = _make_cli_test_snapshot(
        tmp_path,
        num_bars=70,
        fillable_setup=False,
        market_status="POST_MARKET_CLOSED",
        session_state_status="POST_MARKET_CLOSED",
    )
    out_dir = tmp_path / "replay_70bar"
    session_id = "MISSING-FINAL-CANDLE-001"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=session_id,
        initial_equity=100_000.0,
    )

    assert summary["bars_processed"] == 70
    assert summary["total_bars_available"] == 70
    assert summary["is_partial"] is True
    assert summary["is_finalized"] is False
    assert summary["session_mode"] == "PARTIAL_INTERRUPTED"
    assert summary["status"] == "PARTIAL_INTERRUPTED"
    assert "MISSING_FINAL_CANDLE" in summary["completion_reason"]
    assert summary["ledger_file"] is None


def test_contradictory_or_missing_completion_metadata_fails_closed(tmp_path: Path) -> None:
    """3. Snapshot with contradictory or missing completion metadata fails closed to unfinalized."""
    out_dir = tmp_path / "meta_audit"

    # Subcase A: Missing metadata (75 bars, but metadata omitted)
    snap_missing = _make_cli_test_snapshot(
        tmp_path / "missing_meta",
        num_bars=75,
        omit_metadata=True,
        market_status="",  # Empty status
    )
    res_missing = run_unified_paper_replay(
        snapshot_path=snap_missing,
        output_dir=out_dir,
        session_id="META-MISSING-001",
    )
    assert res_missing["is_partial"] is True
    assert res_missing["is_finalized"] is False
    assert "MISSING_SESSION_METADATA" in res_missing["completion_reason"]

    # Subcase B: Contradictory metadata (market.status=LIVE_OPEN conflicts with session_state=POST_MARKET_CLOSED)
    snap_conflict = _make_cli_test_snapshot(
        tmp_path / "conflict_meta",
        num_bars=75,
        market_status="LIVE_OPEN",
        session_state_status="POST_MARKET_CLOSED",
    )
    res_conflict = run_unified_paper_replay(
        snapshot_path=snap_conflict,
        output_dir=out_dir,
        session_id="META-CONFLICT-001",
    )
    assert res_conflict["is_partial"] is True
    assert res_conflict["is_finalized"] is False
    assert "ACTIVE_SESSION_INTERRUPTED" in res_conflict["completion_reason"]

    # Subcase C: Stale metadata date (candle date 2026-10-15, session_date 2026-10-14)
    snap_stale = _make_cli_test_snapshot(
        tmp_path / "stale_meta",
        num_bars=75,
        complete_session=True,
        session_date="2026-10-14",
    )
    res_stale = run_unified_paper_replay(
        snapshot_path=snap_stale,
        output_dir=out_dir,
        session_id="META-STALE-001",
    )
    assert res_stale["is_partial"] is True
    assert res_stale["is_finalized"] is False
    assert "STALE_METADATA_DATE" in res_stale["completion_reason"]


def test_valid_complete_session_snapshot_finalizes_cleanly(tmp_path: Path) -> None:
    """4. Valid complete-session snapshot (75 bars, 15:25 IST final candle, POST_MARKET_CLOSED) finalizes cleanly."""
    snap_file = _make_cli_test_snapshot(
        tmp_path,
        complete_session=True,
        fillable_setup=True,
    )
    out_dir = tmp_path / "valid_complete"
    session_id = "VALID-COMPLETE-001"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=session_id,
        initial_equity=100_000.0,
    )

    assert summary["is_partial"] is False
    assert summary["is_finalized"] is True
    assert summary["session_mode"] == "COMPLETE_SESSION"
    assert summary["status"] == "COMPLETED_FINALIZED"
    assert summary["completion_reason"] == "COMPLETE_FULL_DAY"
    assert summary["bars_processed"] == 75
    assert summary["total_bars_available"] == 75
    assert summary["open_positions_remaining"] == 0

    # Complete-session ledger and summary must exist
    assert summary["ledger_file"] is not None
    assert Path(summary["ledger_file"]).exists()
    assert summary["account_summary_file"] is not None
    assert Path(summary["account_summary_file"]).exists()

    # Journal must conclude with SESSION_FINALIZE
    events = PaperJournalReader.read_events(Path(summary["journal_file"]), expected_session_id=session_id)
    assert events[-1].event_type == JournalEventType.SESSION_FINALIZE


def test_explicit_max_bars_partial_replay_safeguard(tmp_path: Path) -> None:
    """5. Explicit max_bars partial replay maintains PARTIAL_DIAGNOSTIC safeguard."""
    snap_file = _make_cli_test_snapshot(
        tmp_path,
        complete_session=True,
    )
    out_dir = tmp_path / "max_bars_diag"
    session_id = "DIAGNOSTIC-MAX-BARS-001"

    summary = run_unified_paper_replay(
        snapshot_path=snap_file,
        output_dir=out_dir,
        session_id=session_id,
        max_bars=10,
    )

    assert summary["bars_processed"] == 10
    assert summary["total_bars_available"] == 75
    assert summary["is_partial"] is True
    assert summary["is_finalized"] is False
    assert summary["session_mode"] == "PARTIAL_DIAGNOSTIC"
    assert summary["status"] == "PARTIAL_DIAGNOSTIC"
    assert summary["completion_reason"] == "USER_REQUESTED_MAX_BARS"
    assert summary["ledger_file"] is None
    assert summary["account_summary_file"] is None
    assert Path(summary["partial_ledger_file"]).exists()


def test_multisession_rollover_after_interrupted_session_fails_closed(tmp_path: Path) -> None:
    """6. Multi-session rollover from an interrupted or unfinalized session fails closed."""
    out_dir = tmp_path / "multisession"

    # Step 1: Run an interrupted session
    snap_interrupted = _make_cli_test_snapshot(
        tmp_path / "day1_interrupted",
        num_bars=27,
    )
    summary_day1 = run_unified_paper_replay(
        snapshot_path=snap_interrupted,
        output_dir=out_dir,
        session_id="DAY1-INTERRUPTED",
    )
    assert summary_day1["is_finalized"] is False

    # Step 2: Attempt rollover to Day 2 via Python API -> Must fail closed!
    snap_day2 = _make_cli_test_snapshot(
        tmp_path / "day2",
        complete_session=True,
    )
    with pytest.raises(RuntimeError, match="Cannot carry over equity from unfinalized or interrupted session"):
        run_unified_paper_replay(
            snapshot_path=snap_day2,
            output_dir=out_dir,
            session_id="DAY2-FAIL",
            previous_session_summary=summary_day1,
        )

    # Step 3: Attempt rollover via validate_session_rollover helper -> Must fail closed!
    with pytest.raises(RuntimeError, match="Only COMPLETED_FINALIZED sessions can roll equity forward"):
        validate_session_rollover(summary_day1)

    with pytest.raises(RuntimeError, match="Only COMPLETED_FINALIZED sessions can roll equity forward"):
        validate_session_rollover(summary_day1["summary_file"])

    # Step 4: Attempt rollover via CLI argument --rollover-from -> Must fail closed (exit code 1)!
    cli_argv = [
        "--snapshot-path", str(snap_day2),
        "--output-dir", str(out_dir),
        "--session-id", "DAY2-CLI-FAIL",
        "--rollover-from", str(summary_day1["summary_file"]),
    ]
    ret = cli_main(cli_argv)
    assert ret == 1

    # Step 5: Clean complete session Day 1 -> Valid rollover succeeds!
    snap_day1_clean = _make_cli_test_snapshot(
        tmp_path / "day1_clean",
        complete_session=True,
    )
    summary_day1_clean = run_unified_paper_replay(
        snapshot_path=snap_day1_clean,
        output_dir=out_dir,
        session_id="DAY1-CLEAN",
        initial_equity=125_000.0,
    )
    assert summary_day1_clean["is_finalized"] is True

    # Rollover to Day 2 succeeds with clean equity carried forward
    summary_day2_clean = run_unified_paper_replay(
        snapshot_path=snap_day2,
        output_dir=out_dir,
        session_id="DAY2-CLEAN",
        previous_session_summary=summary_day1_clean,
    )
    assert summary_day2_clean["initial_equity"] == pytest.approx(125_000.0)
    assert summary_day2_clean["is_finalized"] is True
