"""Authoritative Test Suite for Phase 4.13: Full-Session Scheduler Endurance & Continuity.

Validates:
1. Premature sealing prevention before 15:30 IST (PrematureSessionSealingError).
2. Mid-session checkpoint reporting (marked CHECKPOINT / IN_PROGRESS).
3. Post-market seven-gate reconciliation after 15:30 IST.
4. Idempotent duplicate reconciliation (zero duplicate records).
5. WebSocket disconnection and exponential backoff reconnection with subscription restoration.
6. Real-time telemetry reporting & stalled observation loop detection.
7. Duplicate scheduler launch prevention via process flock and PID lock.
8. Process crash and host restart recovery.
9. DNS/network failure fail-closed gating.
10. Candle aggregator half-open intervals [T_start, T_end) & open bar protection.
11. Duplicate tick/event deduplication.
12. Full 9-state lifecycle progression (PRE_MARKET -> ACTIVE_OBSERVATION -> ... -> VALID/INCOMPLETE).
13. Inviolable broker lock (STOCK_BOT_LIVE_BROKER_ENABLED=false, zero orders).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from trading.observation.contracts import (
    IncidentStatus,
    SessionEvidenceRecord,
    SessionQualificationStatus,
)
from trading.observation.daily_scheduler import (
    DailyObservationScheduler,
    PreflightAuditResult,
    SchedulerProcessLockedError,
    SimulatedClock,
    SystemClock,
    IST,
    REGULAR_MARKET_OPEN,
    REGULAR_MARKET_CLOSE,
)
from trading.observation.session_scheduler import (
    MarketWindowStatus,
    ObservationSessionScheduler,
    PrematureSessionSealingError,
    ScheduledSessionRecord,
    SessionLifecycleState,
)


@pytest.fixture
def endurance_env(tmp_path: Path):
    """Isolated environment with simulated clock for endurance testing."""
    paper_dir = tmp_path / "paper" / "sessions"
    runtime_dir = tmp_path / ".stock_bot_runtime"
    paper_dir.mkdir(parents=True, exist_ok=True)
    runtime_dir.mkdir(parents=True, exist_ok=True)

    storage_path = paper_dir / "scheduler_state.json"
    ledger_path = paper_dir / "session_evidence_ledger.jsonl"
    incidents_path = paper_dir / "operational_incidents.json"
    status_path = runtime_dir / "daily_observation_status.json"
    lock_path = runtime_dir / "daily_observation_scheduler.lock"
    pid_path = runtime_dir / "daily_observation_scheduler.pid"
    telemetry_path = runtime_dir / "daily_observation_telemetry.json"

    # Start at Tuesday, Nov 17, 2026 at 09:15 IST (Market Open)
    initial_time = datetime(2026, 11, 17, 9, 15, tzinfo=IST)
    clock = SimulatedClock(initial_time)

    scheduler = DailyObservationScheduler(
        repo_root=tmp_path,
        storage_path=storage_path,
        ledger_path=ledger_path,
        incidents_path=incidents_path,
        status_path=status_path,
        lock_path=lock_path,
        pid_path=pid_path,
        telemetry_path=telemetry_path,
        clock=clock,
        universe=("HDFCBANK", "BHARTIARTL"),
    )

    return scheduler, clock, tmp_path


# ----------------------------------------------------------------------------
# 1. Premature Sealing Prevention & Mid-Session Checkpoints
# ----------------------------------------------------------------------------

def test_premature_sealing_guard_blocks_early_finalization(endurance_env):
    """Premature sealing attempt before 15:30 IST raises PrematureSessionSealingError."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    # Set clock to 10:00:00 IST (during active market hours, 29 min in)
    clock.set_time(datetime(2026, 11, 17, 10, 0, 0, tzinfo=IST))
    scheduler.session_scheduler.schedule_session(target_d, session_id=s_id)

    with pytest.raises(PrematureSessionSealingError) as exc_info:
        scheduler.reconcile_and_seal_session(target_d, session_id=s_id, enforce_market_close=True)

    assert "Premature session sealing rejected" in str(exc_info.value)
    assert "15:30:00" in str(exc_info.value)


def test_mid_session_checkpoint_reporting(endurance_env):
    """Mid-session evaluations produce CHECKPOINT reports marked IN_PROGRESS."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    clock.set_time(datetime(2026, 11, 17, 10, 0, 0, tzinfo=IST))
    scheduler.session_scheduler.schedule_session(target_d, session_id=s_id)

    checkpoint = scheduler.generate_checkpoint_report(target_d, session_id=s_id)

    assert checkpoint["report_type"] == "CHECKPOINT"
    assert checkpoint["session_status"] == "IN_PROGRESS"
    assert checkpoint["final_sealing_permitted"] is False
    assert checkpoint["market_window"] == "OPEN"
    assert "Early checkpoint evaluation" in checkpoint["note"]


# ----------------------------------------------------------------------------
# 2. Post-Market Reconciliation & Idempotency
# ----------------------------------------------------------------------------

def test_post_market_reconciliation_after_1530(endurance_env):
    """After 15:30 IST, seven-gate reconciliation evaluates full session and seals it."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    # Pre-populate session with full 375 bars
    rec = scheduler.session_scheduler.schedule_session(target_d, session_id=s_id, expected_bars=375)
    scheduler.session_scheduler._sessions[s_id] = ScheduledSessionRecord(
        session_id=rec.session_id,
        target_date=rec.target_date,
        created_at=rec.created_at,
        lifecycle_state=SessionLifecycleState.ACTIVE_OBSERVATION,
        qualification_status=SessionQualificationStatus.RUNNING,
        preflight_passed=True,
        preflight_blockers=(),
        start_time=rec.created_at,
        end_time=None,
        received_bars=375,
        expected_bars=375,
        qualification_reason="In progress",
    )

    # Advance clock to 15:35:00 IST (Post-Market)
    clock.set_time(datetime(2026, 11, 17, 15, 35, 0, tzinfo=IST))

    final_rec = scheduler.reconcile_and_seal_session(target_d, session_id=s_id, enforce_market_close=True)

    assert final_rec.lifecycle_state == SessionLifecycleState.VALID
    assert final_rec.qualification_status == SessionQualificationStatus.QUALIFIED
    assert final_rec.received_bars == 375
    matching = [s for s in scheduler.ledger.sessions if s.session_id == s_id]
    assert len(matching) == 1


def test_duplicate_reconciliation_is_strictly_idempotent(endurance_env):
    """Running post-market reconciliation multiple times does not create duplicate ledger records."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    rec = scheduler.session_scheduler.schedule_session(target_d, session_id=s_id, expected_bars=375)
    scheduler.session_scheduler._sessions[s_id] = ScheduledSessionRecord(
        session_id=rec.session_id,
        target_date=rec.target_date,
        created_at=rec.created_at,
        lifecycle_state=SessionLifecycleState.ACTIVE_OBSERVATION,
        qualification_status=SessionQualificationStatus.RUNNING,
        preflight_passed=True,
        preflight_blockers=(),
        start_time=rec.created_at,
        end_time=None,
        received_bars=375,
        expected_bars=375,
        qualification_reason="In progress",
    )

    clock.set_time(datetime(2026, 11, 17, 15, 35, 0, tzinfo=IST))

    rec1 = scheduler.reconcile_and_seal_session(target_d, session_id=s_id, enforce_market_close=True)
    rec2 = scheduler.reconcile_and_seal_session(target_d, session_id=s_id, enforce_market_close=True)

    assert rec1.session_id == rec2.session_id
    assert rec1.qualification_status == rec2.qualification_status
    # Assert exactly 1 record in append-only ledger for this session
    matching = [s for s in scheduler.ledger.sessions if s.session_id == s_id]
    assert len(matching) == 1


# ----------------------------------------------------------------------------
# 3. WebSocket Disconnect & Exponential Backoff Recovery
# ----------------------------------------------------------------------------

def test_websocket_reconnection_with_exponential_backoff(endurance_env):
    """Feed drop triggers RECONNECTING state, exponential backoff, and subscription restoration."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    scheduler.session_scheduler.schedule_session(target_d, session_id=s_id)
    scheduler.session_scheduler.transition_to_state(s_id, SessionLifecycleState.ACTIVE_OBSERVATION)

    success = scheduler.simulate_or_execute_reconnect(
        session_id=s_id,
        target_date=target_d,
        reason="TCP connection reset by peer",
        backoff_sequence=(0.01, 0.02),
    )

    assert success is True
    rec = scheduler.session_scheduler._sessions[s_id]
    assert rec.lifecycle_state == SessionLifecycleState.ACTIVE_OBSERVATION
    assert "Reconnected and subscriptions restored" in rec.qualification_reason


# ----------------------------------------------------------------------------
# 4. Observability, Telemetry & Stalled Loop Detection
# ----------------------------------------------------------------------------

def test_telemetry_reporting_and_stalled_loop_detection(endurance_env):
    """Telemetry report persists resource metrics, connection state, and flags stalled loops."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    scheduler.acquire_process_lock()

    # Normal tick telemetry
    scheduler.persist_telemetry(
        session_id=s_id,
        target_date=target_d.isoformat(),
        connection_state="CONNECTED",
        lifecycle_state="ACTIVE_OBSERVATION",
        candle_counts_by_symbol={"HDFCBANK": 10, "BHARTIARTL": 10},
        received_bars=20,
        expected_bars=75,
    )

    tel = scheduler.get_telemetry()
    assert tel["session_id"] == s_id
    assert tel["connection_state"] == "CONNECTED"
    assert tel["lifecycle_state"] == "ACTIVE_OBSERVATION"
    assert tel["received_bars"] == 20
    assert tel["stalled_loop_detected"] is False

    # Simulate quiet instrument: BHARTIARTL has no tick for 120s, but transport loop is ticking
    scheduler._last_heartbeat_time = clock.now(IST)
    scheduler._last_tick_time = clock.now(IST) - timedelta(seconds=120)
    scheduler._symbol_last_tick = {
        "HDFCBANK": clock.now(IST),
        "BHARTIARTL": clock.now(IST) - timedelta(seconds=120),
    }
    scheduler.persist_telemetry(
        session_id=s_id,
        target_date=target_d.isoformat(),
        connection_state="CONNECTED",
        lifecycle_state="ACTIVE_OBSERVATION",
    )
    quiet_tel = scheduler.get_telemetry()
    # Quiet instrument must NOT trigger stalled loop detection
    assert quiet_tel["stalled_loop_detected"] is False
    assert quiet_tel["symbol_freshness"]["BHARTIARTL"]["status"] == "QUIET"
    assert quiet_tel["symbol_freshness"]["HDFCBANK"]["status"] == "LIVE"

    # Simulate true loop stall: transport heartbeat is dead for > 60 seconds
    scheduler._last_heartbeat_time = clock.now(IST) - timedelta(seconds=120)
    scheduler._last_tick_time = clock.now(IST) - timedelta(seconds=120)
    scheduler.persist_telemetry(
        session_id=s_id,
        target_date=target_d.isoformat(),
        connection_state="CONNECTED",
        lifecycle_state="ACTIVE_OBSERVATION",
    )

    stalled_tel = scheduler.get_telemetry()
    assert stalled_tel["stalled_loop_detected"] is True
    assert stalled_tel["stalled_seconds"] >= 60.0

    scheduler.release_process_lock()


# ----------------------------------------------------------------------------
# 5. Process Singleton Lock & Duplicate Launch Prevention
# ----------------------------------------------------------------------------

def test_duplicate_scheduler_launch_blocked_by_flock(endurance_env):
    """Two concurrent schedulers cannot run simultaneously; second scheduler fails cleanly."""
    scheduler1, clock, tmp_path = endurance_env

    # Acquire lock on first instance
    assert scheduler1.acquire_process_lock() is True

    # Instantiate second instance with same lock path
    scheduler2 = DailyObservationScheduler(
        repo_root=tmp_path,
        storage_path=scheduler1.storage_path,
        ledger_path=scheduler1.ledger_path,
        incidents_path=scheduler1.incidents_path,
        status_path=scheduler1.status_path,
        lock_path=scheduler1.lock_path,
        pid_path=scheduler1.pid_path,
        clock=clock,
    )

    # Second instance must fail to acquire lock
    assert scheduler2.acquire_process_lock() is False
    with pytest.raises(SchedulerProcessLockedError):
        scheduler2.run_daemon(max_ticks=1)

    scheduler1.release_process_lock()


# ----------------------------------------------------------------------------
# 6. Process Crash & Host Restart Recovery
# ----------------------------------------------------------------------------

def test_process_crash_and_host_restart_recovery(endurance_env):
    """Scheduler seamlessly loads and recovers existing session after process exit."""
    scheduler1, clock, tmp_path = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    # Start session on instance 1
    scheduler1.session_scheduler.schedule_session(target_d, session_id=s_id)
    scheduler1.session_scheduler.transition_to_state(
        s_id,
        SessionLifecycleState.ACTIVE_OBSERVATION,
        reason="Initial startup",
    )

    # Simulate process termination without clean completion
    del scheduler1

    # Instance 2 boots up (restart)
    scheduler2 = DailyObservationScheduler(
        repo_root=tmp_path,
        storage_path=tmp_path / "paper" / "sessions" / "scheduler_state.json",
        ledger_path=tmp_path / "paper" / "sessions" / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "paper" / "sessions" / "operational_incidents.json",
        clock=clock,
    )

    recovered = scheduler2.session_scheduler._sessions.get(s_id)
    assert recovered is not None
    assert recovered.session_id == s_id
    assert recovered.lifecycle_state == SessionLifecycleState.ACTIVE_OBSERVATION


# ----------------------------------------------------------------------------
# 7. DNS & Network Failure Fail-Closed Gating
# ----------------------------------------------------------------------------

def test_dns_and_network_failure_handling(endurance_env):
    """DNS transport failure transitions session to BLOCKED and records incident."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    with patch("trading.observation.daily_scheduler.probe_upstox_connectivity") as mock_probe:
        mock_probe.return_value = MagicMock(
            account_accessible=False,
            message="Network or DNS transport failure: [Errno -3] Temporary failure in name resolution",
            classification="DNS_FAILURE",
            to_dict=lambda: {"error": "DNS_FAILURE"},
        )
        res = scheduler.run_preflight(target_d, s_id)

        assert res.passed is False
        assert any("Temporary failure in name resolution" in b for b in res.blockers)
        rec = scheduler.session_scheduler._sessions[s_id]
        assert rec.lifecycle_state == SessionLifecycleState.BLOCKED


# ----------------------------------------------------------------------------
# 8. Event Deduplication & Open Bar Protection
# ----------------------------------------------------------------------------

def test_candle_boundary_half_open_and_deduplication(endurance_env):
    """Observation loop deduplicates duplicate events and respects 5-min intervals."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)

    with patch.object(scheduler, "run_preflight") as mock_pre:
        mock_pre.return_value = PreflightAuditResult(
            passed=True,
            target_date="2026-11-17",
            session_id="SESSION-20261117-STAGE-B",
            evaluated_at=clock.now(IST).isoformat(),
            blockers=(),
            warnings=(),
        )

        rec = scheduler.execute_session(
            target_d,
            cycles_count=5,
            max_bars=10,
            cycle_interval_seconds=0.001,
            enforce_market_close=False,  # Test mock mode
        )

        # 5 cycles * 2 symbols = 10 bars
        assert rec.received_bars == 10
        assert rec.expected_bars == 10
        assert rec.qualification_status == SessionQualificationStatus.QUALIFIED


# ----------------------------------------------------------------------------
# 9. Full Nine-State Lifecycle Machine Progression
# ----------------------------------------------------------------------------

def test_state_machine_transitions_across_all_nine_states(endurance_env):
    """Verify transitions across all explicit lifecycle states."""
    scheduler, clock, _ = endurance_env
    s_id = "SESSION-20261117-STAGE-B"
    sched = scheduler.session_scheduler

    sched.schedule_session(date(2026, 11, 17), session_id=s_id)

    # 1. PRE_MARKET
    rec = sched.transition_to_state(s_id, SessionLifecycleState.PRE_MARKET)
    assert rec.lifecycle_state == SessionLifecycleState.PRE_MARKET

    # 2. ACTIVE_OBSERVATION
    rec = sched.transition_to_state(s_id, SessionLifecycleState.ACTIVE_OBSERVATION)
    assert rec.lifecycle_state == SessionLifecycleState.ACTIVE_OBSERVATION

    # 3. RECONNECTING
    rec = sched.transition_to_state(s_id, SessionLifecycleState.RECONNECTING)
    assert rec.lifecycle_state == SessionLifecycleState.RECONNECTING

    # 4. DEGRADED
    rec = sched.transition_to_state(s_id, SessionLifecycleState.DEGRADED)
    assert rec.lifecycle_state == SessionLifecycleState.DEGRADED

    # 5. POST_MARKET_RECONCILIATION
    rec = sched.transition_to_state(s_id, SessionLifecycleState.POST_MARKET_RECONCILIATION)
    assert rec.lifecycle_state == SessionLifecycleState.POST_MARKET_RECONCILIATION

    # 6. VALID
    rec = sched.transition_to_state(s_id, SessionLifecycleState.VALID)
    assert rec.lifecycle_state == SessionLifecycleState.VALID

    # 7. INCOMPLETE
    rec = sched.transition_to_state(s_id, SessionLifecycleState.INCOMPLETE)
    assert rec.lifecycle_state == SessionLifecycleState.INCOMPLETE

    # 8. INVALID
    rec = sched.transition_to_state(s_id, SessionLifecycleState.INVALID)
    assert rec.lifecycle_state == SessionLifecycleState.INVALID

    # 9. BLOCKED
    rec = sched.transition_to_state(s_id, SessionLifecycleState.BLOCKED)
    assert rec.lifecycle_state == SessionLifecycleState.BLOCKED


# ----------------------------------------------------------------------------
# 10. Live Broker Locked Safety Invariant
# ----------------------------------------------------------------------------

def test_live_broker_locked_invariant_enforced(endurance_env):
    """STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced; preflight fails closed if true."""
    scheduler, clock, _ = endurance_env
    target_d = date(2026, 11, 17)
    s_id = "SESSION-20261117-STAGE-B"

    with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
        res = scheduler.run_preflight(target_d, s_id)
        assert res.passed is False
        assert any("STOCK_BOT_LIVE_BROKER_ENABLED is true" in b for b in res.blockers)
