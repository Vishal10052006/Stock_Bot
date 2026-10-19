"""Comprehensive regression and acceptance test suite for Unified Paper Session Validator (SB-PAPER-01.3.10).

Covers:
1. End-to-end validation of complete, finalized unified paper sessions (PASS -> 0).
2. Diagnostic evaluation of partial / unfinalized sessions (PARTIAL -> 2 vs FAIL -> 1).
3. Fail-closed detection of corrupt or truncated journal records.
4. Fail-closed detection of non-monotonic sequence gaps or timestamp regressions.
5. Setup and position lifecycle invariant enforcement (causal timing, exit reasons, orphan trades).
6. Account ledger and summary reconciliation (equity accounting, realized P&L matching, fingerprint tampering).
7. Strict broker isolation safety rule enforcement (zero live broker orders).
8. CLI runner interface with exit codes (0, 1, 2) and JSON/Markdown artifact output.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import pytest

from scripts.run_unified_paper_loop import run_unified_paper_replay
from scripts.validate_unified_paper_session import main as cli_main
from trading.paper.exit_engine import ExitReason
from trading.paper.paper_journal import (
    JournalEventType,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.paper.session_validator import (
    SessionValidationReport,
    SessionValidationStatus,
    validate_unified_paper_session,
    _verify_summary_fingerprint,
)


IST = timezone(timedelta(hours=5, minutes=30))


def _make_validator_fixture_snapshot(
    tmp_path: Path,
    *,
    num_bars: int = 4,
    start_time: str = "2026-10-15T09:15:00+05:30",
    symbols: tuple[str, ...] = ("ITC", "RELIANCE"),
    fillable_setup: bool = True,
    exit_type: str = "TARGET",
    complete_session: bool = True,
    market_status: str | None = None,
    session_state_status: str | None = None,
    session_date: str = "2026-10-15",
) -> Path:
    """Generate a deterministic multi-symbol snapshot fixture for validation tests."""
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
            low_p = (base_price - 2.0) if (fillable_setup and sym == "ITC" and i == 2) else (base_price + i - 0.5)
            high_p = base_price + i + 2.0
            open_p = base_price + i
            close_p = base_price + i + 0.5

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
        setup1 = {
            "setup_id": "SETUP-VAL-FILLABLE",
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

    effective_market_status = market_status or ("POST_MARKET_CLOSED" if complete_session else "LIVE_OPEN")
    effective_session_state_status = session_state_status or ("POST_MARKET_CLOSED" if complete_session else "LIVE_OPEN")

    payload: dict[str, Any] = {
        "timestamp": (start_dt + (num_bars * tf_delta)).isoformat(),
        "market": {
            "status": effective_market_status,
            "is_live": not complete_session,
            "freshness_state": "MARKET_CLOSED" if complete_session else "LIVE",
            "symbol": symbols[0],
            "candle_age_seconds": 2.0,
            "candle_time": charts[symbols[0]][-1]["timestamp"],
            "last_valid_candle_time": charts[symbols[0]][-1]["timestamp"],
            "session_date": session_date,
        },
        "metadata": {
            "snapshot_generation_time": (start_dt + (num_bars * tf_delta)).isoformat(),
            "exchange": "NSE",
            "session_date": session_date,
            "candle_start_time": charts[symbols[0]][-1]["timestamp"],
            "candle_end_time": (start_dt + (num_bars * tf_delta)).isoformat(),
            "session_state": {
                "is_trading_day": True,
                "is_open": not complete_session,
                "status": effective_session_state_status,
                "session_date": session_date,
            },
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
            "daily_shortlist": daily_shortlist,
        },
    }

    snap_file = tmp_path / "validator_input_snapshot.json"
    snap_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return snap_file


class TestSessionValidatorSuccess:
    """Test suite for valid completed unified paper sessions."""

    def test_validate_completed_replay_session_directory(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=4, fillable_setup=True, exit_type="TARGET")
        out_dir = tmp_path / "valid_replay_out"
        session_id = "VALID-REPLAY-001"

        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
            initial_equity=100_000.0,
        )

        report = validate_unified_paper_session(out_dir, expected_session_id=session_id)

        assert report.passed is True
        assert report.status is SessionValidationStatus.PASS
        assert report.is_finalized is True
        assert report.is_partial is False
        assert len(report.issues) == 0
        assert report.session_id == session_id

        # Verify metrics
        assert report.metrics is not None
        m = report.metrics
        assert m.initial_equity == pytest.approx(100_000.0)
        assert m.total_journal_events >= 5
        assert m.ledger_marks_count == 75
        assert m.orders_filled == 1
        assert m.positions_closed == 1
        assert m.open_positions_end == 0
        assert "TARGET" in m.exit_reasons
        assert m.win_count == 1
        assert m.win_rate == 1.0

        # Verify serialization and markdown generation
        dict_report = report.to_dict()
        assert dict_report["status"] == "PASS"
        assert dict_report["session_id"] == session_id
        assert dict_report["metrics"]["positions_closed"] == 1

        md_report = report.to_markdown()
        assert "Unified Paper Session Validation Report" in md_report
        assert "PASS" in md_report
        assert "TARGET" in md_report

    def test_validate_journal_file_target(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=3, fillable_setup=False)
        out_dir = tmp_path / "out_journal_target"
        session_id = "JOURNAL-TARGET-001"

        summary = run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
        )

        journal_file = Path(summary["journal_file"])
        report = validate_unified_paper_session(journal_file)

        assert report.passed is True
        assert report.status is SessionValidationStatus.PASS
        assert report.session_id == session_id
        assert "journal" in report.artifacts
        assert "ledger" in report.artifacts
        assert "summary" in report.artifacts


class TestSessionValidatorPartialAndUnfinalized:
    """Test suite for partial or unfinalized sessions."""

    def test_partial_session_without_allow_partial_fails(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=4)
        out_dir = tmp_path / "partial_out"
        session_id = "PARTIAL-FAIL-001"

        # max_bars=2 produces a partial unfinalized session
        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
            max_bars=2,
        )

        report = validate_unified_paper_session(out_dir, allow_partial=False)

        assert report.passed is False
        assert report.status is SessionValidationStatus.FAIL
        assert report.is_partial is True
        assert report.is_finalized is False
        assert any("unfinalized" in issue for issue in report.issues)

    def test_partial_session_with_allow_partial_passes_as_partial(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=4)
        out_dir = tmp_path / "partial_allowed_out"
        session_id = "PARTIAL-ALLOW-001"

        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
            max_bars=2,
        )

        report = validate_unified_paper_session(out_dir, allow_partial=True)

        assert report.status is SessionValidationStatus.PARTIAL
        assert report.is_partial is True
        assert report.is_finalized is False
        assert len(report.issues) == 0
        assert any("partial/unfinalized" in warning for warning in report.warnings)


class TestSessionValidatorFailClosedIntegrity:
    """Test suite verifying fail-closed detection of journal, sequence, and causal violations."""

    def test_corrupt_journal_record_fails_closed(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=2)
        out_dir = tmp_path / "corrupt_journal_out"
        session_id = "CORRUPT-JRN-001"

        summary = run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
        )

        # Corrupt the journal by appending a malformed JSON line
        journal_p = Path(summary["journal_file"])
        with journal_p.open("a", encoding="utf-8") as f:
            f.write("{ invalid json line ...\n")

        report = validate_unified_paper_session(out_dir)

        assert report.passed is False
        assert report.status is SessionValidationStatus.FAIL
        assert any("Journal read error" in issue or "malformed" in issue for issue in report.issues)

    def test_non_monotonic_sequence_gap_fails(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "gap_out"
        session_id = "GAP-001"
        journals_dir = out_dir / "journals"
        journals_dir.mkdir(parents=True)
        j_file = journals_dir / f"{session_id}.jsonl"

        now = datetime.now(timezone.utc)
        # Manually create journal with a gap: seq 1, then seq 3
        evt1 = {
            "schema_version": 1,
            "session_id": session_id,
            "seq": 1,
            "event_id": "EVT-1",
            "event_type": "SESSION_INIT",
            "timestamp": now.isoformat(),
            "payload": {"session_id": session_id, "initial_equity": 100000.0, "clock_mode": "SIMULATED"},
        }
        evt2 = {
            "schema_version": 1,
            "session_id": session_id,
            "seq": 3,  # GAP!
            "event_id": "EVT-2",
            "event_type": "SESSION_FINALIZE",
            "timestamp": (now + timedelta(seconds=1)).isoformat(),
            "payload": {"session_id": session_id, "final_equity": 100000.0, "total_trades": 0, "open_positions": 0},
        }
        with j_file.open("w", encoding="utf-8") as f:
            f.write(json.dumps(evt1) + "\n" + json.dumps(evt2) + "\n")

        # Fake ledger
        vs_dir = out_dir / "virtual_sessions" / session_id
        vs_dir.mkdir(parents=True)
        (vs_dir / "account_ledger.jsonl").write_text(
            json.dumps({"timestamp": now.isoformat(), "equity": 100000.0, "realized_pnl": 0.0, "unrealized_pnl": 0.0, "gross_exposure": 0.0, "open_positions": 0}) + "\n"
        )

        report = validate_unified_paper_session(out_dir)

        assert report.passed is False
        assert report.status is SessionValidationStatus.FAIL
        assert any("Non-monotonic sequence" in issue or "Journal read error" in issue for issue in report.issues)

    def test_causal_timing_inversion_fails(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "causal_out"
        session_id = "CAUSAL-001"
        journals_dir = out_dir / "journals"
        journals_dir.mkdir(parents=True)
        j_file = journals_dir / f"{session_id}.jsonl"

        now = datetime.now(timezone.utc)
        events = [
            {
                "schema_version": 1,
                "session_id": session_id,
                "seq": 1,
                "event_id": "EVT-1",
                "event_type": "SESSION_INIT",
                "timestamp": now.isoformat(),
                "payload": {
                    "session_id": session_id,
                    "initial_equity": 100000.0,
                    "fee_bps": 5.0,
                    "slippage_bps": 2.0,
                    "session_cutoff_time": "15:15",
                    "market_timezone": "Asia/Kolkata",
                },
            },
            {
                "schema_version": 1,
                "session_id": session_id,
                "seq": 2,
                "event_id": "EVT-2",
                "event_type": "POSITION_OPENED",
                "timestamp": (now + timedelta(minutes=5)).isoformat(),
                "payload": {
                    "trade_id": "TR-CAUSAL",
                    "setup_id": "SET-1",
                    "symbol": "ITC",
                    "direction": "BUY",
                    "entry_time": (now + timedelta(minutes=5)).isoformat(),
                    "fill_price": 250.0,
                    "requested_price": 250.0,
                    "quantity": 10.0,
                    "stop_price": 240.0,
                    "target_price": 260.0,
                },
            },
            {
                "schema_version": 1,
                "session_id": session_id,
                "seq": 3,
                "event_id": "EVT-3",
                "event_type": "POSITION_CLOSED",
                "timestamp": (now + timedelta(minutes=6)).isoformat(),
                "payload": {
                    "trade_id": "TR-CAUSAL",
                    "symbol": "ITC",
                    "direction": "BUY",
                    "entry_time": (now + timedelta(minutes=5)).isoformat(),
                    "exit_time": (now + timedelta(minutes=4)).isoformat(),  # Inverted! Exit before entry!
                    "entry_price": 250.0,
                    "exit_price": 255.0,
                    "quantity": 10.0,
                    "gross_pnl": 50.0,
                    "fees": 1.0,
                    "slippage_cost": 0.5,
                    "net_pnl": 48.5,
                    "holding_minutes": 5.0,
                    "exit_reason": "TARGET",
                },
            },
            {
                "schema_version": 1,
                "session_id": session_id,
                "seq": 4,
                "event_id": "EVT-4",
                "event_type": "SESSION_FINALIZE",
                "timestamp": (now + timedelta(minutes=10)).isoformat(),
                "payload": {
                    "final_equity": 100048.5,
                    "realized_pnl": 48.5,
                    "unrealized_pnl": 0.0,
                    "gross_exposure": 0.0,
                    "open_positions": 0,
                    "completed_trades": 1,
                },
            },
        ]
        with j_file.open("w", encoding="utf-8") as f:
            for ev in events:
                f.write(json.dumps(ev) + "\n")

        vs_dir = out_dir / "virtual_sessions" / session_id
        vs_dir.mkdir(parents=True)
        (vs_dir / "account_ledger.jsonl").write_text(
            json.dumps({"timestamp": now.isoformat(), "equity": 100048.5, "realized_pnl": 48.5, "unrealized_pnl": 0.0, "gross_exposure": 0.0, "open_positions": 0}) + "\n"
        )
        summary = {
            "session_id": session_id,
            "initial_equity": 100000.0,
            "final_equity": 100048.5,
            "realized_pnl": 48.5,
            "unrealized_pnl": 0.0,
            "gross_exposure": 0.0,
            "open_positions": 0,
            "completed_trades": 1,
            "live_broker_orders": 0,
            "account_ledger": str(vs_dir / "account_ledger.jsonl"),
        }
        canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"))
        summary["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        (vs_dir / "account_summary.json").write_text(json.dumps(summary, indent=2))

        report = validate_unified_paper_session(out_dir)

        assert report.passed is False
        assert any("precedes entry_time" in issue for issue in report.issues)


class TestSessionValidatorAccountingAndSafety:
    """Test suite for ledger/summary reconciliation, fingerprint integrity, and broker isolation."""

    def test_tampered_fingerprint_fails(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=3)
        out_dir = tmp_path / "tampered_fp_out"
        session_id = "TAMPER-FP-001"

        summary_dict = run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
        )

        summary_p = Path(summary_dict["account_summary_file"])
        data = json.loads(summary_p.read_text(encoding="utf-8"))
        data["fingerprint"] = "bad_fingerprint_hex_0000000000"
        summary_p.write_text(json.dumps(data, indent=2), encoding="utf-8")

        report = validate_unified_paper_session(out_dir)

        assert report.passed is False
        assert any("fingerprint mismatch" in issue for issue in report.issues)

    def test_accounting_mismatch_fails(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=3)
        out_dir = tmp_path / "mismatch_out"
        session_id = "MISMATCH-001"

        summary_dict = run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
        )

        summary_p = Path(summary_dict["account_summary_file"])
        data = json.loads(summary_p.read_text(encoding="utf-8"))
        # Tamper final_equity so init + realized + unrealized != final_equity
        data["final_equity"] = 999_999.0
        # Recompute fingerprint for tampered data
        payload = {k: v for k, v in data.items() if k != "fingerprint"}
        data["fingerprint"] = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        summary_p.write_text(json.dumps(data, indent=2), encoding="utf-8")

        report = validate_unified_paper_session(out_dir)

        assert report.passed is False
        assert any("Summary equity accounting mismatch" in issue for issue in report.issues)

    def test_non_zero_live_broker_orders_fails_closed(self, tmp_path: Path) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=3)
        out_dir = tmp_path / "broker_safety_out"
        session_id = "SAFETY-BROKER-001"

        summary_dict = run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
        )

        summary_p = Path(summary_dict["account_summary_file"])
        data = json.loads(summary_p.read_text(encoding="utf-8"))
        data["live_broker_orders"] = 1  # Safety violation!
        payload = {k: v for k, v in data.items() if k != "fingerprint"}
        data["fingerprint"] = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
        summary_p.write_text(json.dumps(data, indent=2), encoding="utf-8")

        report = validate_unified_paper_session(out_dir)

        assert report.passed is False
        assert any("Non-zero live broker orders" in issue for issue in report.issues)


class TestSessionValidatorCLI:
    """Test suite for CLI execution and exit code semantics."""

    def test_cli_runner_pass(self, tmp_path: Path, monkeypatch) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=3)
        out_dir = tmp_path / "cli_pass_out"
        session_id = "CLI-PASS-001"

        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
        )

        report_json = tmp_path / "report.json"
        report_md = tmp_path / "report.md"

        monkeypatch.setattr(
            "sys.argv",
            [
                "validate_unified_paper_session.py",
                str(out_dir),
                "--output",
                str(report_json),
                "--markdown-report",
                str(report_md),
            ],
        )

        code = cli_main()
        assert code == 0
        assert report_json.exists()
        assert report_md.exists()

        saved_data = json.loads(report_json.read_text(encoding="utf-8"))
        assert saved_data["status"] == "PASS"

    def test_cli_runner_fail(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(
            "sys.argv",
            ["validate_unified_paper_session.py", str(tmp_path / "non_existent_session")],
        )
        code = cli_main()
        assert code == 1

    def test_cli_runner_partial(self, tmp_path: Path, monkeypatch) -> None:
        snap_file = _make_validator_fixture_snapshot(tmp_path, num_bars=4)
        out_dir = tmp_path / "cli_partial_out"
        session_id = "CLI-PARTIAL-001"

        run_unified_paper_replay(
            snapshot_path=snap_file,
            output_dir=out_dir,
            session_id=session_id,
            max_bars=2,
        )

        # Without --allow-partial: exit code 1
        monkeypatch.setattr(
            "sys.argv",
            ["validate_unified_paper_session.py", str(out_dir)],
        )
        assert cli_main() == 1

        # With --allow-partial: exit code 2
        monkeypatch.setattr(
            "sys.argv",
            ["validate_unified_paper_session.py", str(out_dir), "--allow-partial"],
        )
        assert cli_main() == 2
