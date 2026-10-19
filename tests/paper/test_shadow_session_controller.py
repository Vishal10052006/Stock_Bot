"""Comprehensive regression tests for Live Shadow Session Controller (SB-PAPER-03.1)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

import pytest

from trading.paper.paper_journal import (
    IncompatibleSessionError,
    JournalEventType,
    PaperJournalReader,
)
from trading.paper.premarket_verification import PreMarketVerificationStatus
from trading.paper.shadow_session_controller import (
    PreMarketVerificationBlockedError,
    SessionCollisionError,
    ShadowCycleStatus,
    ShadowSessionConfig,
    ShadowSessionController,
    ShadowSessionReport,
    ShadowSessionState,
)


def _make_sample_snapshot(
    symbol: str = "TCS",
    dt: datetime | None = None,
    broker_orders: int = 0,
    mode: str = "live_market_manual_review",
    include_setup: bool = True,
    setup_id: str = "SETUP-001",
) -> dict:
    timestamp = dt or datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    candle_time = "2026-10-19T09:30:00+05:30"
    valid_until = (timestamp + timedelta(minutes=15)).isoformat()

    snapshot = {
        "mode": mode,
        "authority": "OBSERVATION_ONLY",
        "timestamp": timestamp.isoformat(),
        "execution": {
            "broker_orders": broker_orders,
            "simulated": True,
        },
        "session": {
            "symbol": symbol,
            "exchange": "NSE",
            "timeframe": "5m",
            "data_provider": "Upstox (V3 API)",
            "session_date": "2026-10-19",
            "symbols": [symbol],
        },
        "market": {
            "status": "LIVE_MARKET_OBSERVED",
            "symbol": symbol,
            "decision_time": timestamp.isoformat(),
            "price": 2420.0,
            "candle_time": candle_time,
            "candle_age_seconds": 0.0,
        },
        "views": {
            "daily_shortlist": {
                "active": [
                    {
                        "setup_id": setup_id,
                        "symbol": symbol,
                        "direction": "BUY",
                        "entry_price": 2420.0,
                        "stop_loss": 2390.0,
                        "target": 2480.0,
                        "risk_reward": 2.0,
                        "valid_until": valid_until,
                        "status": "CONFIRMED",
                        "score": 0.85,
                    }
                ]
                if include_setup
                else [],
                "history": [],
            },
            "charts": {
                symbol: [
                    {
                        "open": 2415.0,
                        "high": 2425.0,
                        "low": 2410.0,
                        "close": 2420.0,
                        "volume": 1000,
                        "timestamp": candle_time,
                    }
                ]
            },
            "charts_meta": {
                symbol: {
                    "freshness_state": "LIVE",
                    "candle_age_seconds": 15.0,
                    "is_forming": False,
                }
            },
        },
    }
    return snapshot


def test_shadow_controller_fail_closed_on_weekend(tmp_path):
    """Verify pre-market verification fails closed on non-trading calendar day (Sunday 2026-10-18)."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 18),
        base_output_dir=tmp_path / "sessions",
        enforce_premarket_gate=True,
    )
    controller = ShadowSessionController(config=cfg)

    with pytest.raises(PreMarketVerificationBlockedError) as exc_info:
        controller.initialize_session()

    assert "Pre-market verification failed closed" in str(exc_info.value)
    assert controller.state is ShadowSessionState.BLOCKED_FAIL_CLOSED


def test_shadow_controller_normal_session_initialization(tmp_path):
    """Verify session initializes cleanly on eligible trading day (Monday 2026-10-19)."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_TEST_20261019",
        enforce_premarket_gate=True,
    )
    controller = ShadowSessionController(config=cfg)
    sess_dir = controller.initialize_session()

    assert controller.state is ShadowSessionState.ACTIVE
    assert sess_dir == tmp_path / "sessions" / "SHADOW_TEST_20261019"
    assert (sess_dir / "journals" / "SHADOW_TEST_20261019.jsonl").is_file()

    # Verify SESSION_INIT journal record
    events = PaperJournalReader.read_events(
        sess_dir / "journals" / "SHADOW_TEST_20261019.jsonl",
        expected_session_id="SHADOW_TEST_20261019",
    )
    assert len(events) == 1
    assert events[0].event_type is JournalEventType.SESSION_INIT
    assert events[0].payload["initial_equity"] == 100_000.0


def test_shadow_controller_snapshot_ingestion_and_idempotency(tmp_path):
    """Verify snapshot ingestion and duplicate-event filtering."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_IDEMPOTENCY_TEST",
        require_live_market=False,
    )
    eval_clock = datetime(2026, 10, 19, 4, 1, 0, tzinfo=timezone.utc)
    controller = ShadowSessionController(
        config=cfg,
        clock=lambda: eval_clock,
    )
    controller.initialize_session()

    snap = _make_sample_snapshot(symbol="TCS", dt=eval_clock)

    # 1. First ingestion -> SUCCESS
    res1 = controller.ingest_snapshot(snap)
    assert res1.status is ShadowCycleStatus.SUCCESS
    assert res1.is_duplicate is False
    assert res1.admitted_setups_count == 1
    assert controller.cycles_processed == 1
    assert controller.duplicate_snapshots_filtered == 0

    # 2. Second ingestion with identical snapshot -> DUPLICATE_IGNORED
    res2 = controller.ingest_snapshot(snap)
    assert res2.status is ShadowCycleStatus.DUPLICATE_IGNORED
    assert res2.is_duplicate is True
    assert res2.admitted_setups_count == 0
    assert controller.cycles_processed == 1
    assert controller.duplicate_snapshots_filtered == 1


def test_shadow_controller_rejects_invalid_snapshot(tmp_path):
    """Verify strict fail-closed rejection of invalid snapshot schema, wrong mode, or broker orders."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_INVALID_SNAP_TEST",
        require_live_market=False,
    )
    controller = ShadowSessionController(config=cfg)
    controller.initialize_session()

    # Bad mode
    bad_mode_snap = _make_sample_snapshot(mode="autonomous_execution")
    res_mode = controller.ingest_snapshot(bad_mode_snap)
    assert res_mode.status is ShadowCycleStatus.INVALID_SNAPSHOT
    assert "Invalid snapshot mode" in res_mode.message

    # Non-zero broker orders
    bad_orders_snap = _make_sample_snapshot(broker_orders=1)
    res_orders = controller.ingest_snapshot(bad_orders_snap)
    assert res_orders.status is ShadowCycleStatus.INVALID_SNAPSHOT
    assert "Non-zero broker orders" in res_orders.message

    # Missing timestamp
    bad_ts_snap = _make_sample_snapshot()
    del bad_ts_snap["timestamp"]
    del bad_ts_snap["market"]["decision_time"]
    res_ts = controller.ingest_snapshot(bad_ts_snap)
    assert res_ts.status is ShadowCycleStatus.INVALID_SNAPSHOT


def test_shadow_controller_session_collision_protection(tmp_path):
    """Verify collision protection prevents overwriting an already finalized session."""
    session_id = "SHADOW_COLLISION_TEST"
    sess_dir = tmp_path / "sessions" / session_id
    vs_dir = sess_dir / "virtual_sessions" / session_id
    vs_dir.mkdir(parents=True)
    # Write finalized marker
    (vs_dir / "account_summary.json").write_text("{}", encoding="utf-8")

    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id=session_id,
        allow_session_resume=False,
    )
    controller = ShadowSessionController(config=cfg)

    with pytest.raises(SessionCollisionError):
        controller.initialize_session()


def test_shadow_controller_finalization_and_validation(tmp_path):
    """Verify session finalization, post-session validator execution, and report emission."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_FINALIZE_TEST",
        require_live_market=False,
    )
    eval_clock = datetime(2026, 10, 19, 4, 5, 0, tzinfo=timezone.utc)
    controller = ShadowSessionController(
        config=cfg,
        clock=lambda: eval_clock,
    )
    controller.initialize_session()

    snap = _make_sample_snapshot(symbol="TCS", dt=eval_clock)
    res = controller.ingest_snapshot(snap)
    assert res.status is ShadowCycleStatus.SUCCESS

    report: ShadowSessionReport = controller.finalize_session()

    assert controller.state is ShadowSessionState.FINALIZED
    assert report.state is ShadowSessionState.FINALIZED
    assert report.validation_verdict in ("PASS", "PARTIAL")
    assert report.cycles_processed == 1
    assert report.total_setups_admitted == 1
    assert len(report.fingerprint) == 64

    # Verify persisted report artifacts
    sess_dir = tmp_path / "sessions" / "SHADOW_FINALIZE_TEST"
    assert (sess_dir / "shadow_session_report.json").is_file()
    assert (sess_dir / "shadow_session_report.md").is_file()

    # Markdown checks
    md_content = (sess_dir / "shadow_session_report.md").read_text(encoding="utf-8")
    assert "# STOCK_BOT — Live Shadow Session Audit Report (SB-PAPER-03.1)" in md_content
    assert "DISABLED" in md_content


def test_shadow_controller_cli_execution(tmp_path):
    """Verify CLI runner executes cleanly and returns exit code 0."""
    snap_file = tmp_path / "snapshot.json"
    snap_data = _make_sample_snapshot(symbol="TCS", dt=datetime.now(timezone.utc))
    snap_file.write_text(json.dumps(snap_data), encoding="utf-8")

    out_json = tmp_path / "report.json"
    out_md = tmp_path / "report.md"
    sess_dir = tmp_path / "sessions" / "CLI_TEST_SESSION"

    cmd = [
        sys.executable,
        "scripts/trading/run_shadow_session_controller.py",
        "--target-date",
        "2026-10-19",
        "--session-id",
        "CLI_TEST_SESSION",
        "--session-dir",
        str(sess_dir),
        "--snapshot",
        str(snap_file),
        "--max-future-skew-seconds",
        "-1",
        "--allow-simulated",
        "--output",
        str(out_json),
        "--report-md",
        str(out_md),
        "--strict",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0
    assert "STOCK_BOT LIVE SHADOW SESSION REPORT" in res.stdout
    assert out_json.is_file()
    assert out_md.is_file()

    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["session_id"] == "CLI_TEST_SESSION"
    assert loaded["cycles_processed"] == 1


def test_shadow_controller_interrupted_session_recovery(tmp_path):
    """Verify an interrupted (unfinalized) shadow session recovers state on restart."""
    session_id = "SHADOW_RECOVERY_TEST"
    base_dir = tmp_path / "sessions"
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=base_dir,
        session_id=session_id,
        require_live_market=False,
        max_future_skew_seconds=-1,
        allow_session_resume=True,
    )
    eval_clock_1 = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    controller_1 = ShadowSessionController(config=cfg, clock=lambda: eval_clock_1)
    controller_1.initialize_session()

    snap_1 = _make_sample_snapshot(symbol="TCS", dt=eval_clock_1, setup_id="SETUP-001")
    res_1 = controller_1.ingest_snapshot(snap_1)
    assert res_1.status is ShadowCycleStatus.SUCCESS
    assert res_1.admitted_setups_count == 1

    # Simulate interruption without finalizing: create new controller instance
    eval_clock_2 = datetime(2026, 10, 19, 4, 5, 0, tzinfo=timezone.utc)
    controller_2 = ShadowSessionController(config=cfg, clock=lambda: eval_clock_2)
    controller_2.initialize_session()

    # Verify controller recovered SETUP-001
    assert controller_2.execution_loop.controller.is_setup_processed("SETUP-001")

    # Ingest next snapshot
    snap_2 = _make_sample_snapshot(symbol="INFY", dt=eval_clock_2, setup_id="SETUP-002")
    res_2 = controller_2.ingest_snapshot(snap_2)
    assert res_2.status is ShadowCycleStatus.SUCCESS

    report = controller_2.finalize_session()
    assert report.state is ShadowSessionState.FINALIZED
    assert report.total_setups_admitted == 2


def test_shadow_controller_broker_execution_forbidden():
    """Verify safety invariant: attempting to enable broker execution is strictly forbidden."""
    with pytest.raises(ValueError) as exc_info:
        ShadowSessionConfig(broker_execution=True)
    assert "broker_execution must be strictly False" in str(exc_info.value)


def test_shadow_controller_context_manager(tmp_path):
    """Verify context manager automatically initializes and finalizes session cleanly."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_CTX_TEST",
        require_live_market=False,
        max_future_skew_seconds=-1,
    )
    eval_clock = datetime(2026, 10, 19, 4, 2, 0, tzinfo=timezone.utc)

    with ShadowSessionController(config=cfg, clock=lambda: eval_clock) as controller:
        assert controller.state is ShadowSessionState.ACTIVE
        snap = _make_sample_snapshot(symbol="TCS", dt=eval_clock)
        res = controller.ingest_snapshot(snap)
        assert res.status is ShadowCycleStatus.SUCCESS

    assert controller.state is ShadowSessionState.FINALIZED
    sess_dir = tmp_path / "sessions" / "SHADOW_CTX_TEST"
    assert (sess_dir / "shadow_session_report.json").is_file()


def test_shadow_controller_stale_heartbeat_fails_closed(tmp_path):
    """Verify snapshot heartbeat older than 30s fails closed with CYCLE_FAILED matching 2026-10-19 observation."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_STALE_HEARTBEAT_TEST",
        require_live_market=False,
    )
    # Snapshot generated at 03:47:49 UTC (like observed on 2026-10-19)
    snap_dt = datetime(2026, 10, 19, 3, 47, 49, tzinfo=timezone.utc)
    # Controller evaluates at 03:48:28 UTC (age = 39.0s, > 30.0s)
    eval_clock = datetime(2026, 10, 19, 3, 48, 28, tzinfo=timezone.utc)

    controller = ShadowSessionController(config=cfg, clock=lambda: eval_clock)
    controller.initialize_session()

    snap = _make_sample_snapshot(symbol="ITC", dt=snap_dt)
    res = controller.ingest_snapshot(snap)

    assert res.status is ShadowCycleStatus.CYCLE_FAILED
    assert "Snapshot heartbeat is stale" in res.message
    assert "39.0s exceeds maximum allowed heartbeat age 30.0s" in res.message
    assert res.admitted_setups_count == 0
    assert res.filled_orders_count == 0
    assert res.open_positions_count == 0

    # Ensure session finalizes with zero open positions
    report = controller.finalize_session()
    assert report.open_positions_remaining == 0
    assert report.total_orders_filled == 0
    assert report.live_locked is True


def test_shadow_controller_fresh_heartbeat_succeeds(tmp_path):
    """Verify snapshot heartbeat within 30s (e.g. 5s age) succeeds cleanly."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_FRESH_HEARTBEAT_TEST",
        require_live_market=False,
    )
    snap_dt = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    eval_clock = datetime(2026, 10, 19, 4, 0, 5, tzinfo=timezone.utc)  # 5s age

    controller = ShadowSessionController(config=cfg, clock=lambda: eval_clock)
    controller.initialize_session()

    snap = _make_sample_snapshot(symbol="TCS", dt=snap_dt)
    res = controller.ingest_snapshot(snap)

    assert res.status is ShadowCycleStatus.SUCCESS
    assert res.admitted_setups_count == 1
    assert "stale" not in res.message.lower()


def test_shadow_controller_delayed_publication_and_recovery_sequence(tmp_path):
    """Verify repeated live updates: delayed/stale cycle fails closed while subsequent fresh cycle succeeds."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_SEQUENCE_TEST",
        require_live_market=False,
    )
    current_time = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)

    controller = ShadowSessionController(config=cfg, clock=lambda: current_time)
    controller.initialize_session()

    # Cycle 1: Fresh snapshot at 04:00:00 (age 0s) -> SUCCESS
    snap1 = _make_sample_snapshot(symbol="TCS", dt=current_time, setup_id="SETUP-001")
    res1 = controller.ingest_snapshot(snap1)
    assert res1.status is ShadowCycleStatus.SUCCESS
    assert res1.admitted_setups_count == 1

    # Cycle 2: Delayed publication where snapshot was generated at 04:00:30, but
    # evaluation clock is now 04:01:10 (age = 40.0s > 30.0s) -> CYCLE_FAILED
    current_time = datetime(2026, 10, 19, 4, 1, 10, tzinfo=timezone.utc)
    stale_snap = _make_sample_snapshot(
        symbol="INFY",
        dt=datetime(2026, 10, 19, 4, 0, 30, tzinfo=timezone.utc),
        setup_id="SETUP-002",
    )
    res2 = controller.ingest_snapshot(stale_snap)
    assert res2.status is ShadowCycleStatus.CYCLE_FAILED
    assert "Snapshot heartbeat is stale" in res2.message
    assert res2.admitted_setups_count == 0

    # Cycle 3: Publisher catches up; fresh snapshot at 04:01:08 evaluated at 04:01:10 (age = 2s) -> SUCCESS
    fresh_snap = _make_sample_snapshot(
        symbol="INFY",
        dt=datetime(2026, 10, 19, 4, 1, 8, tzinfo=timezone.utc),
        setup_id="SETUP-003",
    )
    res3 = controller.ingest_snapshot(fresh_snap)
    assert res3.status is ShadowCycleStatus.SUCCESS
    assert res3.admitted_setups_count == 1

    # Total cycles: cycle 1 succeeded, cycle 2 failed, cycle 3 succeeded
    report = controller.finalize_session()
    assert report.open_positions_remaining == 0
    assert report.cycles_processed == 3


def test_shadow_controller_future_skew_fails_closed(tmp_path):
    """Verify snapshot with timestamp skewed into future beyond max_future_skew_seconds fails closed."""
    cfg = ShadowSessionConfig(
        target_date=date(2026, 10, 19),
        base_output_dir=tmp_path / "sessions",
        session_id="SHADOW_SKEW_TEST",
        require_live_market=False,
        max_future_skew_seconds=2.0,
    )
    eval_clock = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    # Snapshot timestamp is 10s in the future
    future_snap_dt = datetime(2026, 10, 19, 4, 0, 10, tzinfo=timezone.utc)

    controller = ShadowSessionController(config=cfg, clock=lambda: eval_clock)
    controller.initialize_session()

    snap = _make_sample_snapshot(symbol="TCS", dt=future_snap_dt)
    res = controller.ingest_snapshot(snap)

    assert res.status is ShadowCycleStatus.INVALID_SNAPSHOT
    assert "future beyond skew threshold" in res.message
    assert res.admitted_setups_count == 0

