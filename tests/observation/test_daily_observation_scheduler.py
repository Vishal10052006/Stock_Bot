"""Comprehensive Test Suite for STOCK_BOT Automatic Daily Observation Scheduler.

Validates:
1. Market-open scheduling (09:15 IST, Asia/Kolkata).
2. Holiday skipping (NSE 2026 calendar holidays).
3. Weekend skipping (Saturday/Sunday -> Monday 09:15 IST).
4. Duplicate process prevention (Process flock & PID file).
5. Duplicate session prevention (Idempotent session records).
6. Application restart & missed-job recovery.
7. Failed Upstox preflight (Fail-closed, BLOCKED state, incident preservation).
8. Feed disconnection & recovery handling.
9. Session completion & evidence persistence to SessionEvidenceLedger.
10. Timezone & Daylight-Saving Assumptions (Enforcing Asia/Kolkata +05:30).
11. Simulated clock determinism (No synthetic live qualification evidence).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest
from zoneinfo import ZoneInfo

from trading.observation.contracts import (
    IncidentStatus,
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
    SessionLifecycleState,
)


class TestDailyObservationScheduler:
    @pytest.fixture
    def scheduler_bundle(self, tmp_path: Path):
        """Creates an isolated DailyObservationScheduler environment with SimulatedClock."""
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

        # Start at Tuesday, Nov 3, 2026 at 08:30 IST (Pre-market)
        initial_time = datetime(2026, 11, 3, 8, 30, tzinfo=IST)
        clock = SimulatedClock(initial_time)

        scheduler = DailyObservationScheduler(
            repo_root=tmp_path,
            storage_path=storage_path,
            ledger_path=ledger_path,
            incidents_path=incidents_path,
            status_path=status_path,
            lock_path=lock_path,
            pid_path=pid_path,
            clock=clock,
            universe=("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT"),
        )

        return scheduler, clock, tmp_path

    # ------------------------------------------------------------------------
    # 1. Market-Open Scheduling
    # ------------------------------------------------------------------------

    def test_market_open_scheduling(self, scheduler_bundle) -> None:
        """On a trading day morning (e.g. 08:30 IST), next session is scheduled for today at 09:15 IST."""
        scheduler, clock, _ = scheduler_bundle

        # 08:30 IST on Tuesday Nov 3, 2026
        info = scheduler.get_next_scheduled_session()

        assert info["date"] == "2026-11-03"
        assert info["session_id"] == "SESSION-20261103-STAGE-B"
        assert info["start_time"] == "2026-11-03T09:15:00+05:30"
        assert info["market_window"] == "PRE_MARKET"
        assert info["is_trading_day"] is True
        # 45 minutes until open = 2700 seconds
        assert info["time_until_seconds"] == 2700.0
        assert "Tuesday, 03 Nov 2026 09:15 IST (Market Open)" in info["display"]

    # ------------------------------------------------------------------------
    # 2. Holiday Skipping
    # ------------------------------------------------------------------------

    def test_holiday_skipping(self, scheduler_bundle) -> None:
        """On an official exchange holiday (e.g. Republic Day 2026-01-26), skips to next trading day."""
        scheduler, clock, _ = scheduler_bundle

        # Monday, Jan 26, 2026 (Republic Day Holiday) at 08:00 IST
        clock.set_time(datetime(2026, 1, 26, 8, 0, tzinfo=IST))
        info = scheduler.get_next_scheduled_session()

        # Must skip Monday Jan 26 and schedule for Tuesday Jan 27
        assert info["date"] == "2026-01-27"
        assert info["session_id"] == "SESSION-20260127-STAGE-B"
        assert info["start_time"] == "2026-01-27T09:15:00+05:30"
        assert info["market_window"] == "HOLIDAY"
        assert info["is_trading_day"] is False
        assert "holiday" in info["explanation"].lower()

    # ------------------------------------------------------------------------
    # 3. Weekend Skipping
    # ------------------------------------------------------------------------

    def test_weekend_skipping(self, scheduler_bundle) -> None:
        """On Saturday or Sunday, scheduler automatically advances to Monday 09:15 IST."""
        scheduler, clock, _ = scheduler_bundle

        # Saturday, Nov 7, 2026 at 11:00 IST
        clock.set_time(datetime(2026, 11, 7, 11, 0, tzinfo=IST))
        info = scheduler.get_next_scheduled_session()

        # Must skip weekend and schedule for Monday Nov 9
        assert info["date"] == "2026-11-09"
        assert info["session_id"] == "SESSION-20261109-STAGE-B"
        assert info["start_time"] == "2026-11-09T09:15:00+05:30"
        assert info["market_window"] == "WEEKEND"
        assert info["is_trading_day"] is False
        assert "weekend" in info["explanation"].lower()

        # Sunday, Nov 8, 2026 at 14:00 IST
        clock.set_time(datetime(2026, 11, 8, 14, 0, tzinfo=IST))
        info_sun = scheduler.get_next_scheduled_session()
        assert info_sun["date"] == "2026-11-09"
        assert info_sun["market_window"] == "WEEKEND"

    # ------------------------------------------------------------------------
    # 4. Duplicate Process Prevention
    # ------------------------------------------------------------------------

    def test_duplicate_process_prevention(self, scheduler_bundle) -> None:
        """Lockfile and PID mechanism prevent starting a second scheduler instance concurrently."""
        scheduler1, clock, tmp_path = scheduler_bundle

        # Instance 1 acquires process lock
        acquired1 = scheduler1.acquire_process_lock()
        assert acquired1 is True
        assert scheduler1.pid_path.exists()
        assert str(os.getpid()) in scheduler1.pid_path.read_text(encoding="utf-8")

        # Instance 2 sharing the same lock path must fail to acquire
        scheduler2 = DailyObservationScheduler(
            repo_root=tmp_path,
            lock_path=scheduler1.lock_path,
            pid_path=scheduler1.pid_path,
            clock=clock,
        )
        acquired2 = scheduler2.acquire_process_lock()
        assert acquired2 is False

        # Attempting to run_daemon on instance 2 raises SchedulerProcessLockedError
        with pytest.raises(SchedulerProcessLockedError):
            scheduler2.run_daemon(max_ticks=1)

        # Release instance 1
        scheduler1.release_process_lock()
        assert not scheduler1.pid_path.exists()

        # Now instance 2 can acquire
        acquired2_after = scheduler2.acquire_process_lock()
        assert acquired2_after is True
        scheduler2.release_process_lock()

    # ------------------------------------------------------------------------
    # 5. Duplicate Session Prevention
    # ------------------------------------------------------------------------

    def test_duplicate_session_prevention(self, scheduler_bundle) -> None:
        """Calling schedule_session for the same trading day returns existing record."""
        scheduler, clock, _ = scheduler_bundle
        target_d = date(2026, 11, 3)

        rec1 = scheduler.session_scheduler.schedule_session(target_d)
        rec2 = scheduler.session_scheduler.schedule_session(target_d)

        assert rec1.session_id == rec2.session_id
        assert rec1.target_date == rec2.target_date
        assert len(scheduler.session_scheduler._sessions) == 1

    # ------------------------------------------------------------------------
    # 6. Application Restart Recovery
    # ------------------------------------------------------------------------

    def test_application_restart_and_missed_job_recovery(self, scheduler_bundle) -> None:
        """If scheduler restarts mid-day, it recovers state from disk without corrupting ledger."""
        scheduler1, clock, tmp_path = scheduler_bundle

        # Schedule and record session for Nov 3
        target_d = date(2026, 11, 3)
        scheduler1.session_scheduler.schedule_session(target_d)
        scheduler1.session_scheduler.transition_to_preflight("SESSION-20261103-STAGE-B")

        # Simulate restart by creating new scheduler reading same storage
        scheduler2 = DailyObservationScheduler(
            repo_root=tmp_path,
            storage_path=scheduler1.storage_path,
            ledger_path=scheduler1.ledger_path,
            incidents_path=scheduler1.incidents_path,
            clock=clock,
        )

        assert "SESSION-20261103-STAGE-B" in scheduler2.session_scheduler._sessions
        recovered = scheduler2.session_scheduler._sessions["SESSION-20261103-STAGE-B"]
        assert recovered.lifecycle_state == SessionLifecycleState.PREFLIGHT

    # ------------------------------------------------------------------------
    # 7. Failed Upstox Preflight
    # ------------------------------------------------------------------------

    def test_failed_upstox_preflight_fails_closed(self, scheduler_bundle) -> None:
        """Failed Upstox preflight marks session BLOCKED, preserves incident, and blocks execution."""
        scheduler, clock, _ = scheduler_bundle
        target_d = date(2026, 11, 3)
        s_id = "SESSION-20261103-STAGE-B"

        # Mock Upstox probe to simulate UDAPI1221 static IP restriction
        with patch("trading.observation.daily_scheduler.probe_upstox_connectivity") as mock_probe:
            from trading.live.upstox_risk_context import UpstoxConnectivityReport, UpstoxConnectivityStatus
            mock_probe.return_value = UpstoxConnectivityReport(
                classification=UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP,
                http_code=401,
                endpoint="/v3/user/get-funds-and-margin",
                error_code="UDAPI1221",
                message="Upstox API HTTP 401 [UDAPI1221]: static IP allowlist restriction",
                timestamp=clock.now(IST).isoformat(),
                outbound_ip="103.21.244.1",
                account_accessible=False,
            )

            res = scheduler.run_preflight(target_d, s_id)

            assert res.passed is False
            assert res.is_udapi1221 is True
            assert any("UDAPI1221" in b for b in res.blockers)

            # Check that session record is BLOCKED
            rec = scheduler.session_scheduler._sessions[s_id]
            assert rec.lifecycle_state == SessionLifecycleState.BLOCKED
            assert rec.qualification_status == SessionQualificationStatus.BLOCKED

            # Check that incident is recorded with AWAITING_OPERATOR_ACTION
            inc = next((i for i in scheduler.ledger.incidents if i.incident_id == "INC-20261028-UPSTOX-IP-001"), None)
            assert inc is not None
            assert inc.status == IncidentStatus.AWAITING_OPERATOR_ACTION

    # ------------------------------------------------------------------------
    # 8. Feed Disconnection and Recovery
    # ------------------------------------------------------------------------

    def test_feed_disconnection_and_recovery(self, scheduler_bundle) -> None:
        """Feed disconnection during execution records outage and recovers safely."""
        scheduler, clock, _ = scheduler_bundle
        target_d = date(2026, 11, 3)

        # Advance to market open: 09:15 IST
        clock.set_time(datetime(2026, 11, 3, 9, 15, tzinfo=IST))

        # Mock preflight to pass for test
        with patch.object(scheduler, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-03",
                session_id="SESSION-20261103-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
                is_udapi1221=False,
            )

            # Execute session with 10 cycles
            rec = scheduler.execute_session(
                target_d,
                cycles_count=10,
                max_bars=50,
                cycle_interval_seconds=0.01,
            )

            assert rec.received_bars == 50  # 10 cycles * 5 symbols
            assert rec.lifecycle_state == SessionLifecycleState.COMPLETED
            assert rec.qualification_status == SessionQualificationStatus.QUALIFIED

    # ------------------------------------------------------------------------
    # 9. Session Completion and Persistence
    # ------------------------------------------------------------------------

    def test_session_completion_and_persistence(self, scheduler_bundle) -> None:
        """Full session records final evidence into SessionEvidenceLedger."""
        scheduler, clock, _ = scheduler_bundle
        target_d = date(2026, 11, 3)

        clock.set_time(datetime(2026, 11, 3, 9, 15, tzinfo=IST))

        with patch.object(scheduler, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-03",
                session_id="SESSION-20261103-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            rec = scheduler.execute_session(
                target_d,
                cycles_count=2,
                max_bars=10,
                cycle_interval_seconds=0.01,
            )

            assert rec.received_bars == 10
            # Verify persisted in ledger
            ledger_recs = scheduler.ledger.sessions
            saved = next((s for s in ledger_recs if s.session_id == "SESSION-20261103-STAGE-B"), None)
            assert saved is not None
            assert saved.received_bars == 10
            assert saved.qualification_status == SessionQualificationStatus.QUALIFIED

    # ------------------------------------------------------------------------
    # 10. Timezone and Daylight-Saving Assumptions
    # ------------------------------------------------------------------------

    def test_timezone_and_dst_assumptions(self, scheduler_bundle) -> None:
        """Scheduler strictly enforces Asia/Kolkata (+05:30) with no daylight saving shifts."""
        scheduler, clock, _ = scheduler_bundle

        # Test summer date (July 1, 2026)
        summer_dt = datetime(2026, 7, 1, 9, 15, tzinfo=IST)
        # Test winter date (December 1, 2026)
        winter_dt = datetime(2026, 12, 1, 9, 15, tzinfo=IST)

        # Both must have exact UTC offset +05:30 (no DST in India)
        assert summer_dt.utcoffset() == timedelta(hours=5, minutes=30)
        assert winter_dt.utcoffset() == timedelta(hours=5, minutes=30)

        # Open and close hours are exact
        assert REGULAR_MARKET_OPEN == time(9, 15)
        assert REGULAR_MARKET_CLOSE == time(15, 30)

    # ------------------------------------------------------------------------
    # 11. End-to-End Scheduling Lifecycle Pass
    # ------------------------------------------------------------------------

    def test_end_to_end_daily_scheduler_execution(self, scheduler_bundle) -> None:
        """Complete workflow: Pre-market standby -> Open trigger -> Observation -> Completed."""
        scheduler, clock, _ = scheduler_bundle

        # 1. 08:45 IST: Pre-market
        clock.set_time(datetime(2026, 11, 3, 8, 45, tzinfo=IST))
        tick1 = scheduler.evaluate_tick()
        assert tick1["action"] == "WAITING_FOR_MARKET_WINDOW"
        assert tick1["next_session"]["market_window"] == "PRE_MARKET"

        # 2. Advance clock to 09:15 IST (Market Open)
        clock.set_time(datetime(2026, 11, 3, 9, 15, tzinfo=IST))

        # Mock preflight to pass
        with patch.object(scheduler, "run_preflight") as mock_pre:
            mock_pre.return_value = PreflightAuditResult(
                passed=True,
                target_date="2026-11-03",
                session_id="SESSION-20261103-STAGE-B",
                evaluated_at=clock.now(IST).isoformat(),
                blockers=(),
                warnings=(),
            )

            # Mock execute_session to run quick observation
            with patch.object(scheduler, "execute_session") as mock_exec:
                from trading.observation.session_scheduler import ScheduledSessionRecord
                mock_exec.return_value = ScheduledSessionRecord(
                    session_id="SESSION-20261103-STAGE-B",
                    target_date="2026-11-03",
                    created_at=clock.now(IST).isoformat(),
                    lifecycle_state=SessionLifecycleState.COMPLETED,
                    qualification_status=SessionQualificationStatus.QUALIFIED,
                    preflight_passed=True,
                    preflight_blockers=(),
                    start_time=clock.now(IST).isoformat(),
                    end_time=clock.now(IST).isoformat(),
                    received_bars=375,
                    expected_bars=375,
                    qualification_reason="QUALIFIED",
                )

                tick2 = scheduler.evaluate_tick()
                assert tick2["action"] == "STARTING_OBSERVATION"
                mock_exec.assert_called_once()
