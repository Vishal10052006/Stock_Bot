"""Tests for Daily Lifecycle Duration, In-Flight Persistence, and History Classification.

Verifies fixes for:
1. P0: Accurate Execution Duration (sub-second ms formatting, monotonic timing, error preservation).
2. P0: ACTIVE_MARKET session persistence (in-flight record, heartbeat updates, market close finalization, stop cancellation).
3. P1: Historical ledger classification (4 scheduled stages vs 2 conditional safety stages).
4. P1: API and Dashboard consistency (in-progress duration, heartbeat display, stage detail audit fields).
5. P2: Crash recovery and dead PID stale job detection.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import unittest
from zoneinfo import ZoneInfo

from maahi.hardening import BrokerLockGuard, CircuitState
from maahi.lifecycle import (
    IST,
    JobRecord,
    LifecycleStage,
    MaahiLifecycleOrchestrator,
)
from market.data.historical.nse_calendar import NSETradingCalendar


class MockCircuitBreaker:
    def __init__(self, state: CircuitState = CircuitState.CLOSED) -> None:
        self.state = state


class MockMarketFeed:
    def __init__(self, healthy: bool = True) -> None:
        self.healthy = healthy
        self.last_error: str | None = None
        self.circuit_breaker = MockCircuitBreaker()
        self.instrument_map = {
            "NSE:RELIANCE": "2885",
            "NSE:TCS": "11536",
            "NSE:INFY": "1594",
        }


def read_persisted_jobs(state_dir: Path) -> list[JobRecord]:
    jobs_file = state_dir / "lifecycle_jobs.jsonl"
    if not jobs_file.exists():
        return []
    records = []
    for line in jobs_file.read_text(encoding="utf-8").strip().splitlines():
        if line.strip():
            records.append(JobRecord.from_dict(json.loads(line)))
    return records


class TestLifecycleDurationAndPersistence(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name)
        self.calendar = NSETradingCalendar()
        self.feed = MockMarketFeed(healthy=True)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # Implementation 1: Accurate Execution Duration (P0)
    # =========================================================================

    def test_subsecond_duration_formatting_ms(self) -> None:
        """Positive sub-second executions must be formatted in ms, never rounded to 0.0s."""
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
        )
        # Create a job record with 0.72 ms execution
        orch._record_job(
            run_id="RUN-SUBSEC-01",
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T08:30:00.100000+05:30",
            end_time="2026-10-14T08:30:00.100720+05:30",
            input_versions={"model": "v1"},
            outcome="SUCCESS",
            duration_ms=0.72,
        )

        history = orch.get_history_by_date("2026-10-14")
        stage_a = next(s for s in history["stages"] if s["letter"] == "A")
        self.assertEqual(stage_a["duration_provenance"], "MEASURED")
        self.assertIn("ms", stage_a["duration_text"])
        self.assertEqual(stage_a["duration_text"], "0.7ms")
        self.assertNotEqual(stage_a["duration_text"], "0.0s")

    def test_pre_open_measures_duration_accurately(self) -> None:
        """_run_pre_open measures elapsed time and records duration_ms > 0 in non-simulated mode."""
        sim_dt = datetime(2026, 10, 14, 8, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
            clock_fn=lambda: sim_dt,
        )
        orch._run_pre_open(sim_dt)

        jobs = read_persisted_jobs(self.state_dir)
        self.assertEqual(len(jobs), 1)
        rec = jobs[0]
        self.assertEqual(rec.stage, "PRE_OPEN")
        self.assertEqual(rec.outcome, "SUCCESS")
        self.assertIsNotNone(rec.duration_ms)
        self.assertGreater(rec.duration_ms, 0.0)

    def test_pre_open_exception_timing_and_failure_preserved(self) -> None:
        """Exceptions in pre-open preserve measured execution time and record failure details."""
        sim_dt = datetime(2026, 10, 14, 8, 30, tzinfo=IST)
        broken_feed = MockMarketFeed(healthy=False)
        broken_feed.last_error = "Connection reset by peer"

        orch = MaahiLifecycleOrchestrator(
            dry_run=False,  # Not dry-run so health check enforces live health
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=broken_feed,
            clock_fn=lambda: sim_dt,
        )
        orch._run_pre_open(sim_dt)

        jobs = read_persisted_jobs(self.state_dir)
        self.assertEqual(len(jobs), 1)
        rec = jobs[0]
        self.assertEqual(rec.stage, "PRE_OPEN")
        self.assertEqual(rec.outcome, "FAILED")
        self.assertIsNotNone(rec.duration_ms)
        self.assertGreater(rec.duration_ms, 0.0)
        self.assertIsNotNone(rec.failure_reason)
        self.assertIn("Connection reset by peer", rec.failure_reason)

    def test_legacy_record_without_duration_ms_handled(self) -> None:
        """Legacy JSONL records without duration_ms or heartbeat_time are safely parsed and queried."""
        legacy_data = {
            "run_id": "RUN-LEGACY-01",
            "job_name": "MARKET_CLOSE_2026-10-14",
            "stage": "MARKET_CLOSE",
            "session_date": "2026-10-14",
            "start_time": "2026-10-14T15:35:00+05:30",
            "end_time": "2026-10-14T15:35:02+05:30",
            "outcome": "SUCCESS",
            "retries_used": 0,
            "input_versions": {},
            "experiments": [],
        }
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        jobs_file.write_text(json.dumps(legacy_data) + "\n", encoding="utf-8")

        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
        )
        history = orch.get_history_by_date("2026-10-14")
        stage_c = next(s for s in history["stages"] if s["letter"] == "C")
        self.assertEqual(stage_c["final_status"], "SUCCESS")
        self.assertEqual(stage_c["duration_seconds"], 2.0)
        self.assertEqual(stage_c["duration_provenance"], "MEASURED")
        self.assertEqual(stage_c["duration_text"], "2.0s")
        self.assertIsNone(stage_c["heartbeat_time"])

    # =========================================================================
    # Implementation 2: ACTIVE_MARKET Persistence (P0)
    # =========================================================================

    def test_active_market_in_flight_persistence_and_heartbeat(self) -> None:
        """Entering ACTIVE_MARKET creates an in-flight persisted record with RUNNING and heartbeat."""
        sim_dt = datetime(2026, 10, 14, 9, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
            clock_fn=lambda: sim_dt,
        )
        orch._run_active_market(sim_dt)

        # Check in-flight tracking
        session_str = "2026-10-14"
        self.assertIn(session_str, orch._active_jobs)
        active_rec = orch._active_jobs[session_str]
        self.assertEqual(active_rec.stage, "ACTIVE_MARKET")
        self.assertEqual(active_rec.outcome, "RUNNING")
        self.assertEqual(active_rec.heartbeat_time, sim_dt.isoformat())
        self.assertEqual(active_rec.attempt, 1)

        # Ensure persisted to disk
        persisted = read_persisted_jobs(self.state_dir)
        self.assertTrue(any(j.run_id == active_rec.run_id and j.outcome == "RUNNING" for j in persisted))

        # Subsequent step() call updates heartbeat
        sim_dt2 = sim_dt + timedelta(minutes=5)
        orch.clock_fn = lambda: sim_dt2
        orch._run_active_market(sim_dt2)

        updated_rec = orch._active_jobs[session_str]
        self.assertEqual(updated_rec.run_id, active_rec.run_id)  # Same run_id, no duplication
        self.assertEqual(updated_rec.heartbeat_time, sim_dt2.isoformat())

    def test_active_market_finalization_at_market_close(self) -> None:
        """Market close finalizes in-flight active market job with terminal status and measured duration."""
        sim_dt_start = datetime(2026, 10, 14, 9, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
            clock_fn=lambda: sim_dt_start,
        )
        orch._run_active_market(sim_dt_start)
        session_str = "2026-10-14"
        self.assertIn(session_str, orch._active_jobs)

        # Close market
        sim_dt_close = datetime(2026, 10, 14, 15, 35, tzinfo=IST)
        orch.clock_fn = lambda: sim_dt_close
        orch._run_market_close(sim_dt_close)

        # In-flight tracker should now be empty
        self.assertNotIn(session_str, orch._active_jobs)

        # Check persisted jobs
        persisted = read_persisted_jobs(self.state_dir)
        active_records = [j for j in persisted if j.stage == "ACTIVE_MARKET"]
        self.assertGreaterEqual(len(active_records), 1)
        final_active = active_records[-1]
        self.assertEqual(final_active.outcome, "SUCCESS")
        self.assertEqual(final_active.end_time, sim_dt_close.isoformat())
        self.assertIsNotNone(final_active.duration_ms)

        # Close record should also exist
        close_records = [j for j in persisted if j.stage == "MARKET_CLOSE"]
        self.assertEqual(len(close_records), 1)
        self.assertEqual(close_records[0].outcome, "SUCCESS")

    def test_active_market_cancellation_on_orchestrator_stop(self) -> None:
        """Stopping the orchestrator while active market is in-flight marks it CANCELLED."""
        sim_dt = datetime(2026, 10, 14, 10, 0, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
            clock_fn=lambda: sim_dt,
        )
        orch._run_active_market(sim_dt)
        session_str = "2026-10-14"
        self.assertIn(session_str, orch._active_jobs)

        orch.stop()
        self.assertNotIn(session_str, orch._active_jobs)

        persisted = read_persisted_jobs(self.state_dir)
        final_active = [j for j in persisted if j.stage == "ACTIVE_MARKET"][-1]
        self.assertEqual(final_active.outcome, "CANCELLED")
        self.assertIn("shutdown", (final_active.failure_reason or "").lower())

    # =========================================================================
    # Implementation 3: Historical Ledger Classification (P1)
    # =========================================================================

    def test_scheduled_vs_conditional_ledger_classification(self) -> None:
        """Historical ledger distinguishes 4 scheduled stages from 2 conditional safety stages."""
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
        )
        # Record successful pre_open and active_market
        orch._record_job(
            run_id="R1",
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T08:30:00+05:30",
            end_time="2026-10-14T08:30:02+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        orch._record_job(
            run_id="R2",
            job_name="ACTIVE_MARKET_2026-10-14",
            stage="ACTIVE_MARKET",
            session_date="2026-10-14",
            start_time="2026-10-14T09:15:00+05:30",
            end_time="2026-10-14T15:30:00+05:30",
            input_versions={},
            outcome="SUCCESS",
        )

        history = orch.get_history_by_date("2026-10-14")
        self.assertEqual(history["scheduled_stages_count"], 4)
        self.assertEqual(history["conditional_stages_count"], 2)
        self.assertEqual(history["evidence_coverage_count"], 2)  # 2 of 4 scheduled covered
        self.assertEqual(history["missing_stages_count"], 2)     # 2 scheduled missing (C, D)
        self.assertEqual(history["conditional_events_count"], 0) # 0 degradation/stop events

        stages = history["stages"]
        stage_c = next(s for s in stages if s["letter"] == "C")
        self.assertEqual(stage_c["category"], "SCHEDULED")
        self.assertEqual(stage_c["final_status"], "UNKNOWN")

        stage_e = next(s for s in stages if s["letter"] == "E")
        self.assertEqual(stage_e["category"], "CONDITIONAL")
        self.assertEqual(stage_e["final_status"], "NOT_TRIGGERED")
        self.assertIn("Standby", stage_e["duration_text"])

        stage_f = next(s for s in stages if s["letter"] == "F")
        self.assertEqual(stage_f["category"], "CONDITIONAL")
        self.assertEqual(stage_f["final_status"], "NOT_TRIGGERED")
        self.assertIn("Standby", stage_f["duration_text"])

    def test_conditional_stage_triggered_on_degradation_incident(self) -> None:
        """When an actual degradation event occurs, DEGRADED stage records an audit trail."""
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
        )
        orch._record_job(
            run_id="R-DEG-01",
            job_name="DEGRADED_INCIDENT_2026-10-14",
            stage="DEGRADED",
            session_date="2026-10-14",
            start_time="2026-10-14T11:00:00+05:30",
            end_time="2026-10-14T11:05:00+05:30",
            input_versions={},
            outcome="DEGRADED",
            failure_reason="Feed disconnection limit exceeded (3 drops)",
        )

        history = orch.get_history_by_date("2026-10-14")
        self.assertEqual(history["conditional_events_count"], 1)
        stage_e = next(s for s in history["stages"] if s["letter"] == "E")
        self.assertTrue(stage_e["started"])
        self.assertEqual(stage_e["final_status"], "DEGRADED")
        self.assertEqual(stage_e["failure_reason"], "Feed disconnection limit exceeded (3 drops)")

    # =========================================================================
    # Implementation 4 & 5: In-Flight History Visibility & Crash Recovery
    # =========================================================================

    def test_history_shows_active_in_flight_job_as_in_progress(self) -> None:
        """Historical ledger query returns in-flight RUNNING jobs with duration 'In Progress'."""
        sim_dt = datetime(2026, 10, 14, 10, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
            clock_fn=lambda: sim_dt,
        )
        orch._run_active_market(sim_dt)

        history = orch.get_history_by_date("2026-10-14")
        stage_b = next(s for s in history["stages"] if s["letter"] == "B")
        self.assertTrue(stage_b["started"])
        self.assertEqual(stage_b["final_status"], "RUNNING")
        self.assertEqual(stage_b["duration_provenance"], "IN_PROGRESS")
        self.assertEqual(stage_b["duration_text"], "IN PROGRESS")
        self.assertEqual(stage_b["heartbeat_time"], sim_dt.isoformat())

    def test_stale_job_crash_recovery_dead_pid(self) -> None:
        """On orchestrator restart, in-flight jobs from a dead process are classified as INTERRUPTED."""
        # Write an in-flight RUNNING job record with a non-existent PID
        dead_pid = 99999999
        s_date = str(datetime.now(IST).date())
        stale_record = {
            "run_id": "RUN-CRASHED-01",
            "job_name": f"ACTIVE_MARKET_{s_date}",
            "stage": "ACTIVE_MARKET",
            "session_date": s_date,
            "start_time": f"{s_date}T09:15:00+05:30",
            "end_time": "",
            "wall_clock_time": "2026-10-14T03:45:00Z",
            "outcome": "RUNNING",
            "heartbeat_time": f"{s_date}T09:20:00+05:30",
            "process_id": dead_pid,
            "attempt": 1,
            "input_versions": {},
            "experiments": [],
        }
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        jobs_file.write_text(json.dumps(stale_record) + "\n", encoding="utf-8")

        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
        )

        persisted = read_persisted_jobs(self.state_dir)
        crashed_job = [j for j in persisted if j.run_id == "RUN-CRASHED-01"][-1]
        self.assertEqual(crashed_job.outcome, "INTERRUPTED")
        self.assertIn("Process crashed or was killed", crashed_job.failure_reason or "")

    def test_broker_orders_fail_closed_in_all_reports(self) -> None:
        """Broker lock guard strictly verified: broker_orders == 0 in all reports."""
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
            market_feed=self.feed,
        )
        report = orch.health_report()
        self.assertEqual(report["broker_orders"], 0)
        self.assertTrue(report["live_broker_lock"])
        BrokerLockGuard.assert_live_broker_locked()


if __name__ == "__main__":
    unittest.main()
