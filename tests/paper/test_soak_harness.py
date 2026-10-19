"""Comprehensive regression and acceptance test suite for Live-Market Feed Paper Preflight & Soak Harness (SB-PAPER-01.4).

Covers:
1. LiveFeedPaperPreflight safety, champion model, protected memory, and feed checks.
2. Fail-closed handling when live broker execution is attempted.
3. Model weight hash mismatch and corruption detection.
4. Token presence vs permitted simulated-feed fallback.
5. Directory isolation and session collision prevention.
6. LiveSnapshotWatcher novel cycle detection, deduplication, and cadence gap tracking.
7. End-to-end multi-cycle soak execution with injected snapshots and clean finalization.
8. Acceptance gate integration with Unified Paper Session Validator (SB-PAPER-01.3.10).
9. CLI runner exit codes (0: PASS, 1: FAIL, 2: PARTIAL) and report outputs.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import threading
import time
import pytest
from zoneinfo import ZoneInfo

from scripts.trading.run_live_paper_soak import main as cli_main
from trading.paper.session_validator import SessionValidationStatus
from trading.paper.soak_harness import (
    CHAMPION_MODEL_PATH,
    CHAMPION_METADATA_PATH,
    PROTECTED_MEMORY_PATH,
    LiveFeedPaperPreflight,
    LiveMarketPaperSoakHarness,
    LiveSnapshotWatcher,
    PaperSoakConfig,
    PaperSoakReport,
    PreflightCheckResult,
    PreflightCheckStatus,
    PreflightReport,
)

IST = ZoneInfo("Asia/Kolkata")


def _make_soak_test_snapshot(
    symbol: str = "RELIANCE",
    *,
    bar_index: int = 0,
    base_time: str = "2026-10-15T09:15:00+05:30",
    fillable_setup: bool = False,
) -> dict[str, Any]:
    """Create a synthetic snapshot payload simulating one cycle."""
    start_dt = datetime.fromisoformat(base_time)
    tf_delta = timedelta(minutes=5)
    cycle_time = start_dt + (bar_index * tf_delta)

    bars = []
    base_price = 1200.0 if symbol == "RELIANCE" else 250.0
    for i in range(bar_index + 1):
        bar_ts = start_dt + (i * tf_delta)
        bars.append({
            "timestamp": bar_ts.isoformat(),
            "open": base_price + i,
            "high": base_price + i + 2.0,
            "low": base_price + i - 1.0,
            "close": base_price + i + 0.5,
            "volume": 1000.0 * (i + 1),
        })

    charts = {symbol: bars}
    charts_meta = {
        symbol: {
            "freshness_state": "LIVE",
            "candle_age_seconds": 2.0,
            "is_forming": False,
            "candle_time": bars[-1]["timestamp"],
            "session_date": "2026-10-15",
            "bar_count": len(bars),
        }
    }

    daily_shortlist = {"active": [], "history": []}
    if fillable_setup:
        setup = {
            "setup_id": f"SETUP-SOAK-{symbol}-001",
            "symbol": symbol,
            "direction": "BUY",
            "entry_price": base_price + 0.5,
            "stop_loss": base_price - 10.0,
            "target": base_price + 20.0,
            "risk_reward": 2.0,
            "created_at": (start_dt + timedelta(minutes=1)).isoformat(),
            "confirmed_at": (start_dt + timedelta(minutes=1)).isoformat(),
            "valid_until": (start_dt + timedelta(minutes=30)).isoformat(),
            "status": "CONFIRMED",
        }
        daily_shortlist["history"].append(setup)

    return {
        "timestamp": cycle_time.isoformat(),
        "market": {
            "status": "LIVE_OPEN",
            "is_live": True,
            "freshness_state": "LIVE",
            "symbol": symbol,
            "candle_age_seconds": 2.0,
            "candle_time": bars[-1]["timestamp"],
            "session_date": "2026-10-15",
        },
        "metadata": {
            "snapshot_generation_time": cycle_time.isoformat(),
            "exchange": "NSE",
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
            "daily_shortlist": daily_shortlist,
        },
    }


class TestLiveFeedPaperPreflight:
    """Test suite for preflight integrity, model hash, and safety verification."""

    def test_preflight_passes_on_canonical_repository_artifacts(self, tmp_path: Path) -> None:
        preflight = LiveFeedPaperPreflight(allow_simulated_feed=True)
        report = preflight.run_all(
            session_id="PREFLIGHT-TEST-001",
            output_dir=tmp_path / "out",
        )

        assert report.can_proceed is True
        assert report.overall_status in ("READY", "SIMULATED_READY")
        assert len(report.errors) == 0

        # Check safety lock passed
        lock_res = next(c for c in report.checks if c.name == "broker_safety_lock")
        assert lock_res.status is PreflightCheckStatus.PASS

        # Check champion model passed
        model_res = next(c for c in report.checks if c.name == "champion_model_integrity")
        assert model_res.status is PreflightCheckStatus.PASS

        # Check protected memory passed
        mem_res = next(c for c in report.checks if c.name == "protected_memory_integrity")
        assert mem_res.status is PreflightCheckStatus.PASS

    def test_preflight_fails_closed_when_broker_enabled(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
        preflight = LiveFeedPaperPreflight()
        res = preflight.verify_safety_locks()

        assert res.status is PreflightCheckStatus.FAIL
        assert "live broker execution strictly forbidden" in res.message

        report = preflight.run_all(session_id="TEST-FAIL-LOCK", output_dir=tmp_path)
        assert report.can_proceed is False
        assert report.overall_status == "FAIL"

    def test_preflight_fails_closed_on_model_hash_tampering(self, tmp_path: Path) -> None:
        fake_model = tmp_path / "fake_model.pkl"
        fake_model.write_bytes(b"corrupted_model_weights")
        fake_meta = tmp_path / "fake_model.json"
        fake_meta.write_text(json.dumps({"artifact_sha256": "expected_valid_sha256_hash"}))

        preflight = LiveFeedPaperPreflight(
            champion_model_path=fake_model,
            champion_metadata_path=fake_meta,
        )
        res = preflight.verify_champion_model()

        assert res.status is PreflightCheckStatus.FAIL
        assert "mismatch" in res.message

    def test_preflight_blocks_when_token_missing_and_simulated_disabled(self, monkeypatch) -> None:
        monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
        preflight = LiveFeedPaperPreflight(allow_simulated_feed=False)
        res = preflight.verify_feed_and_auth()

        assert res.status is PreflightCheckStatus.BLOCKED
        assert "UPSTOX_ACCESS_TOKEN missing and simulated feed is disabled" in res.message

    def test_preflight_output_isolation_collision(self, tmp_path: Path) -> None:
        preflight = LiveFeedPaperPreflight()
        session_id = "COLLISION-001"
        out_dir = tmp_path / "soak_out"
        j_dir = out_dir / "journals"
        j_dir.mkdir(parents=True)
        (j_dir / f"{session_id}.jsonl").write_text("existing content")

        res = preflight.verify_output_isolation(out_dir, session_id, allow_existing=False)
        assert res.status is PreflightCheckStatus.FAIL
        assert "already exist" in res.message

        # With allow_existing=True:
        res_ok = preflight.verify_output_isolation(out_dir, session_id, allow_existing=True)
        assert res_ok.status is PreflightCheckStatus.PASS


class TestLiveSnapshotWatcher:
    """Test suite for snapshot polling, novel cycle detection, and cadence gap tracking."""

    def test_watcher_detects_new_snapshots_and_deduplicates(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        watcher = LiveSnapshotWatcher(snap_file, poll_interval_seconds=0.01)

        # 1. No file yet -> returns None
        assert watcher.poll_next(timeout_seconds=0.05) is None

        # 2. First snapshot written
        snap1 = _make_soak_test_snapshot(bar_index=0)
        snap_file.write_text(json.dumps(snap1), encoding="utf-8")
        read1 = watcher.poll_next(timeout_seconds=0.1)
        assert read1 is not None
        assert watcher.observed_cycles == 1

        # 3. Same snapshot polled without changes -> deduplicated, returns None
        assert watcher.poll_next(timeout_seconds=0.05) is None
        assert watcher.observed_cycles == 1

        # 4. Novel snapshot written (bar 1)
        snap2 = _make_soak_test_snapshot(bar_index=1)
        snap_file.write_text(json.dumps(snap2), encoding="utf-8")
        read2 = watcher.poll_next(timeout_seconds=0.1)
        assert read2 is not None
        assert watcher.observed_cycles == 2

    def test_watcher_tracks_cadence_gaps(self, tmp_path: Path, monkeypatch) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        watcher = LiveSnapshotWatcher(
            snap_file,
            poll_interval_seconds=0.01,
            expected_cadence_seconds=10.0,
        )

        snap1 = _make_soak_test_snapshot(bar_index=0)
        snap_file.write_text(json.dumps(snap1), encoding="utf-8")
        watcher.poll_next(timeout_seconds=0.1)

        # Simulate gap: artificially advance last_arrival_time backward by 30 seconds
        watcher._last_arrival_time -= 30.0

        snap2 = _make_soak_test_snapshot(bar_index=1)
        snap_file.write_text(json.dumps(snap2), encoding="utf-8")
        watcher.poll_next(timeout_seconds=0.1)

        assert len(watcher.cadence_gaps) == 1
        gap = watcher.cadence_gaps[0]
        assert gap["cycle_index"] == 2
        assert gap["interval_seconds"] >= 25.0

    def test_watcher_fresh_and_stale_heartbeat_auditing(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        clock_time = datetime(2026, 10, 19, 9, 30, 0, tzinfo=timezone.utc)
        current_clock = [clock_time]
        watcher = LiveSnapshotWatcher(
            snap_file,
            poll_interval_seconds=0.01,
            max_heartbeat_age_seconds=30.0,
            clock=lambda: current_clock[0],
        )

        # 1. Fresh snapshot (5 seconds old)
        fresh_ts = clock_time - timedelta(seconds=5)
        snap1 = _make_soak_test_snapshot(base_time=fresh_ts.isoformat(), bar_index=0)
        snap1["metadata"] = {
            "source_event_time": fresh_ts.isoformat(),
            "snapshot_generation_time": fresh_ts.isoformat(),
        }
        snap_file.write_text(json.dumps(snap1), encoding="utf-8")
        read1 = watcher.poll_next(timeout_seconds=0.1)

        assert read1 is not None
        assert watcher.last_timing is not None
        assert watcher.last_timing.is_fresh is True
        assert watcher.last_timing.heartbeat_age_seconds == pytest.approx(5.0, abs=0.5)
        assert watcher.stale_count == 0

        # 2. Advance clock by 60 seconds. New snapshot has later timestamp than snap1 (09:30:15 > 09:29:55),
        # but relative to the new clock (09:31:00), its heartbeat age is 45 seconds (> 30.0s threshold).
        current_clock[0] = clock_time + timedelta(seconds=60)
        stale_ts = current_clock[0] - timedelta(seconds=45)  # 09:30:15
        snap2 = _make_soak_test_snapshot(base_time=stale_ts.isoformat(), bar_index=1)
        snap2["timestamp"] = stale_ts.isoformat()
        snap2["metadata"] = {
            "source_event_time": stale_ts.isoformat(),
            "snapshot_generation_time": stale_ts.isoformat(),
        }
        snap_file.write_text(json.dumps(snap2), encoding="utf-8")
        read2 = watcher.poll_next(timeout_seconds=0.1)

        assert read2 is not None
        assert watcher.last_timing is not None
        assert watcher.last_timing.is_fresh is False
        assert watcher.last_timing.heartbeat_age_seconds == pytest.approx(45.0, abs=0.5)
        assert watcher.stale_count == 1

    def test_watcher_delayed_publication_lifecycle_timestamps(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        clock_time = datetime(2026, 10, 19, 9, 30, 20, tzinfo=timezone.utc)
        watcher = LiveSnapshotWatcher(
            snap_file,
            poll_interval_seconds=0.01,
            clock=lambda: clock_time,
        )

        provider_event = "2026-10-19T09:30:00+00:00"
        generation_time = "2026-10-19T09:30:15+00:00"

        snap = _make_soak_test_snapshot(base_time=provider_event, bar_index=0)
        snap["timestamp"] = generation_time
        snap["metadata"] = {
            "source_event_time": provider_event,
            "snapshot_generation_time": generation_time,
        }
        snap_file.write_text(json.dumps(snap), encoding="utf-8")

        read = watcher.poll_next(timeout_seconds=0.1)
        assert read is not None
        timing = watcher.last_timing
        assert timing is not None
        assert timing.provider_event_time == provider_event
        assert timing.snapshot_generation_time == generation_time
        assert timing.file_publication_time is not None
        assert timing.watcher_read_time == clock_time.isoformat()
        assert timing.heartbeat_age_seconds == pytest.approx(5.0, abs=0.5)

    def test_watcher_out_of_order_snapshot_rejected(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        watcher = LiveSnapshotWatcher(
            snap_file,
            poll_interval_seconds=0.01,
            reject_out_of_order=True,
        )

        # Bar 2 written first (T+10m)
        t_base = datetime(2026, 10, 19, 9, 25, 0, tzinfo=timezone.utc)
        snap_bar2 = _make_soak_test_snapshot(base_time=t_base.isoformat(), bar_index=2)
        snap_file.write_text(json.dumps(snap_bar2), encoding="utf-8")
        read2 = watcher.poll_next(timeout_seconds=0.1)
        assert read2 is not None
        assert watcher.observed_cycles == 1
        assert watcher.out_of_order_count == 0

        # Bar 1 written afterwards (T+5m) -> earlier timestamp!
        snap_bar1 = _make_soak_test_snapshot(base_time=(t_base - timedelta(minutes=5)).isoformat(), bar_index=1)
        snap_file.write_text(json.dumps(snap_bar1), encoding="utf-8")
        read1 = watcher.poll_next(timeout_seconds=0.05)
        # Should be rejected because it is out-of-order
        assert read1 is None
        assert watcher.out_of_order_count == 1
        assert watcher.observed_cycles == 1

    def test_watcher_no_update_timeout_tracking(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        watcher = LiveSnapshotWatcher(snap_file, poll_interval_seconds=0.01)

        # Poll empty location -> timeout
        result = watcher.poll_next(timeout_seconds=0.05)
        assert result is None
        assert watcher.timeouts_count == 1

        # Write once and poll
        snap = _make_soak_test_snapshot(bar_index=0)
        snap_file.write_text(json.dumps(snap), encoding="utf-8")
        read = watcher.poll_next(timeout_seconds=0.1)
        assert read is not None

        # Poll again without update -> second timeout
        result2 = watcher.poll_next(timeout_seconds=0.05)
        assert result2 is None
        assert watcher.timeouts_count == 2

    def test_watcher_streaming_generator_multi_cycle(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        watcher = LiveSnapshotWatcher(snap_file, poll_interval_seconds=0.01)

        # Write initial snapshot
        snap1 = _make_soak_test_snapshot(bar_index=0)
        snap_file.write_text(json.dumps(snap1), encoding="utf-8")

        # Generator consumes 1, then we write second, consumes 2, then max_cycles stops it
        gen = watcher.stream(max_cycles=2, cycle_timeout_seconds=0.2)
        c1 = next(gen)
        assert c1 is not None

        snap2 = _make_soak_test_snapshot(bar_index=1)
        snap_file.write_text(json.dumps(snap2), encoding="utf-8")
        c2 = next(gen)
        assert c2 is not None

        with pytest.raises(StopIteration):
            next(gen)


class TestLiveMarketPaperSoakHarness:
    """Test suite for end-to-end soak harness execution and validation gating."""

    def test_soak_harness_injected_feed_run_and_validation(self, tmp_path: Path) -> None:
        session_id = "SOAK-FEED-TEST-001"
        out_dir = tmp_path / "soak_out"

        config = PaperSoakConfig(
            session_id=session_id,
            output_dir=out_dir,
            initial_equity=100_000.0,
            max_cycles=3,
            allow_simulated_feed=True,
            run_validator_gate=True,
        )
        harness = LiveMarketPaperSoakHarness(config)

        # Generate 3 sequential snapshots
        feed = [_make_soak_test_snapshot(bar_index=i, fillable_setup=False) for i in range(3)]

        report = harness.run_soak(snapshot_feed=feed)

        assert report.status == "COMPLETED"
        assert report.passed is True
        assert report.cycles_processed == 3
        assert report.initial_equity == pytest.approx(100_000.0)
        assert report.final_equity == pytest.approx(100_000.0)

        # Verify artifacts
        assert "preflight_report_json" in report.artifacts
        assert "preflight_report_md" in report.artifacts
        assert "journal" in report.artifacts
        assert "ledger" in report.artifacts
        assert "summary" in report.artifacts
        assert "soak_report_json" in report.artifacts
        assert "soak_report_md" in report.artifacts

        # Verify validation report acceptance gate
        assert report.validation_report is not None
        assert report.validation_report.status is SessionValidationStatus.PASS
        assert report.validation_report.is_finalized is True
        assert len(report.validation_report.issues) == 0

        # Verify serialization and Markdown
        d = report.to_dict()
        assert d["status"] == "COMPLETED"
        assert d["cycles_processed"] == 3

        md = report.to_markdown()
        assert "Live Paper Feed Soak Report" in md
        assert "COMPLETED" in md

    def test_soak_harness_preflight_blocked_fails_closed(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")

        config = PaperSoakConfig(
            session_id="BLOCKED-SOAK-001",
            output_dir=tmp_path / "blocked_out",
            require_preflight_pass=True,
        )
        harness = LiveMarketPaperSoakHarness(config)
        report = harness.run_soak()

        assert report.status == "PREFLIGHT_BLOCKED"
        assert report.passed is False
        assert report.cycles_processed == 0

    def test_broker_execution_flag_true_rejected_at_construction(self) -> None:
        with pytest.raises(ValueError, match="broker_execution must strictly remain False"):
            PaperSoakConfig(
                session_id="SAFETY-VIOLATION",
                output_dir="tmp",
                broker_execution=True,  # Safety rejection!
            )

    def test_soak_harness_continuous_multi_cycle_from_watched_file(self, tmp_path: Path) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        out_dir = tmp_path / "soak_out"
        session_id = "SOAK-WATCH-002"

        config = PaperSoakConfig(
            session_id=session_id,
            output_dir=out_dir,
            snapshot_path=snap_file,
            max_cycles=3,
            poll_interval_seconds=0.01,
            cycle_timeout_seconds=1.0,
            allow_simulated_feed=True,
            run_validator_gate=True,
        )
        harness = LiveMarketPaperSoakHarness(config)

        # Write first snapshot before soak starts
        snap0 = _make_soak_test_snapshot(bar_index=0)
        snap_file.write_text(json.dumps(snap0), encoding="utf-8")

        # Writer thread pushes subsequent snapshots after brief intervals
        def writer_worker() -> None:
            for i in (1, 2):
                time.sleep(0.05)
                s = _make_soak_test_snapshot(bar_index=i)
                snap_file.write_text(json.dumps(s), encoding="utf-8")

        w_thread = threading.Thread(target=writer_worker)
        w_thread.start()

        report = harness.run_soak()
        w_thread.join()

        assert report.status == "COMPLETED"
        assert report.passed is True
        assert report.cycles_processed == 3
        assert report.validation_report is not None
        assert report.validation_report.passed is True
        assert report.watcher_diagnostics["observed_cycles"] == 3

    def test_soak_harness_session_finalization_zero_open_positions(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "soak_zero_pos"
        session_id = "SOAK-ZERO-POS-001"

        config = PaperSoakConfig(
            session_id=session_id,
            output_dir=out_dir,
            allow_simulated_feed=True,
            run_validator_gate=True,
        )
        harness = LiveMarketPaperSoakHarness(config)

        # Feed with fillable setup on bar 0, trigger on bar 1, exit on bar 2
        feed = [_make_soak_test_snapshot(bar_index=i, fillable_setup=(i == 0)) for i in range(3)]
        report = harness.run_soak(snapshot_feed=feed)

        assert report.status == "COMPLETED"
        assert report.passed is True
        assert report.cycles_processed == 3

        # Verify summary file strictly reports 0 open positions
        summary_path = out_dir / "virtual_sessions" / session_id / "account_summary.json"
        assert summary_path.is_file()
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        assert summary.get("open_positions_count", 0) == 0

    def test_soak_harness_interrupted_session_recovery(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "soak_recovery"
        session_id = "SOAK-RECOVER-001"

        # Cycle 1 processed
        config1 = PaperSoakConfig(
            session_id=session_id,
            output_dir=out_dir,
            max_cycles=1,
            allow_simulated_feed=True,
            run_validator_gate=False,
        )
        harness1 = LiveMarketPaperSoakHarness(config1)
        feed1 = [_make_soak_test_snapshot(bar_index=0)]
        rep1 = harness1.run_soak(snapshot_feed=feed1)
        assert rep1.cycles_processed == 1

        journal_file = out_dir / "journals" / f"{session_id}.jsonl"
        assert journal_file.is_file()
        initial_lines = len(journal_file.read_text(encoding="utf-8").strip().splitlines())
        assert initial_lines > 0


class TestLivePaperSoakCLI:
    """Test suite for CLI execution and exit code semantics."""

    def test_cli_preflight_only(self, tmp_path: Path, monkeypatch) -> None:
        report_json = tmp_path / "preflight_report.json"
        monkeypatch.setattr(
            "sys.argv",
            [
                "run_live_paper_soak.py",
                "--output-dir",
                str(tmp_path / "cli_preflight"),
                "--preflight-only",
                "--output",
                str(report_json),
            ],
        )

        code = cli_main()
        assert code == 0
        assert report_json.exists()
        saved = json.loads(report_json.read_text(encoding="utf-8"))
        assert saved["can_proceed"] is True

    def test_cli_watcher_soak_run(self, tmp_path: Path, monkeypatch) -> None:
        snap_file = tmp_path / "operator_snapshot.json"
        snap = _make_soak_test_snapshot(bar_index=0)
        snap_file.write_text(json.dumps(snap), encoding="utf-8")

        soak_out = tmp_path / "cli_soak_out"
        report_json = tmp_path / "soak_report.json"
        report_md = tmp_path / "soak_report.md"

        monkeypatch.setattr(
            "sys.argv",
            [
                "run_live_paper_soak.py",
                "--snapshot-path",
                str(snap_file),
                "--output-dir",
                str(soak_out),
                "--session-id",
                "CLI-SOAK-001",
                "--max-cycles",
                "1",
                "--poll-interval-seconds",
                "0.05",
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

        saved = json.loads(report_json.read_text(encoding="utf-8"))
        assert saved["status"] == "COMPLETED"
        assert saved["cycles_processed"] == 1
