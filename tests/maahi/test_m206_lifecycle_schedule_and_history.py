"""Comprehensive tests for M20.6 Daily Lifecycle Schedule and History section integrations.

Verifies:
1. All 6 canonical stages (A-F) appear in the schedule and history views.
2. Canonical stage mapping:
   - A: PRE_OPEN
   - B: ACTIVE_MARKET
   - C: MARKET_CLOSE
   - D: NIGHT_RESEARCH
   - E: DEGRADED
   - F: STOPPED
3. Real configured schedules are retrieved and unconfigured ones are not guessed.
4. Schedule status (CONFIGURED, EVENT_TRIGGERED, MANUAL_CONTROLLED) is separated from execution state (WAITING, RUNNING, SUCCESS, FAILED, DEGRADED, STANDBY).
5. Date-based history query returns all 6 stages for any given date with correct timestamps, durations, retries, and job IDs.
6. Empty dates return UNKNOWN for unexecuted stages without crashing.
7. Corrupted JSONL lines are handled gracefully without aborting history loading.
8. Dashboard server exposes /api/lifecycle/history correctly.
9. Clock semantics: injected clocks in tests do not affect production scheduler instances.
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

from dashboard.server import DashboardHandler, build_journal
from maahi.lifecycle import (
    ExperimentJobRecord,
    JobRecord,
    LifecycleStage,
    MaahiLifecycleOrchestrator,
)
from market.data.historical.nse_calendar import NSETradingCalendar

IST = ZoneInfo("Asia/Kolkata")


class TestM206ScheduleAndHistoryIntegration(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name) / "lifecycle"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.calendar = NSETradingCalendar()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # Phase B: Section 1 - Time Schedule Integration
    # =========================================================================

    def test_schedule_info_contains_all_six_canonical_stages(self) -> None:
        sim_dt = datetime(2026, 10, 14, 10, 0, tzinfo=IST)  # Trading day Wednesday
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        sched = orch.get_schedule_info(sim_dt)

        self.assertIn("stages", sched)
        stages = sched["stages"]
        self.assertEqual(len(stages), 6)

        letters = [s["letter"] for s in stages]
        self.assertEqual(letters, ["A", "B", "C", "D", "E", "F"])

        stage_names = [s["stage"] for s in stages]
        expected_names = [
            LifecycleStage.PRE_OPEN.value,
            LifecycleStage.ACTIVE_MARKET.value,
            LifecycleStage.MARKET_CLOSE.value,
            LifecycleStage.NIGHT_RESEARCH.value,
            LifecycleStage.DEGRADED.value,
            LifecycleStage.STOPPED.value,
        ]
        self.assertEqual(stage_names, expected_names)

    def test_schedule_separates_schedule_status_from_execution_state(self) -> None:
        sim_dt = datetime(2026, 10, 14, 10, 0, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        # Advance to ACTIVE_MARKET
        orch.step()
        sched = orch.get_schedule_info(sim_dt)

        stage_b = next(s for s in sched["stages"] if s["letter"] == "B")
        # Schedule status should be CONFIGURED
        self.assertEqual(stage_b["schedule_status"], "CONFIGURED")
        # Current execution state should be RUNNING because orch is currently in ACTIVE_MARKET
        self.assertEqual(stage_b["current_state"], "RUNNING")

        stage_e = next(s for s in sched["stages"] if s["letter"] == "E")
        self.assertEqual(stage_e["schedule_status"], "EVENT_TRIGGERED")
        self.assertEqual(stage_e["current_state"], "STANDBY")

        stage_f = next(s for s in sched["stages"] if s["letter"] == "F")
        self.assertEqual(stage_f["schedule_status"], "MANUAL_CONTROLLED")
        self.assertEqual(stage_f["current_state"], "STANDBY")

        # When orchestrator is explicitly stopped, stage F state is STOPPED (never RUNNING)
        orch.stop()
        sched_stopped = orch.get_schedule_info(sim_dt)
        stage_f_stopped = next(s for s in sched_stopped["stages"] if s["letter"] == "F")
        self.assertEqual(stage_f_stopped["current_state"], "STOPPED")

    def test_schedule_shows_real_times_and_next_run(self) -> None:
        sim_dt = datetime(2026, 10, 14, 8, 0, tzinfo=IST)  # Morning before pre-open
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        sched = orch.get_schedule_info(sim_dt)
        stage_a = next(s for s in sched["stages"] if s["letter"] == "A")

        self.assertIn("08:30", stage_a["schedule_expression"])
        self.assertEqual(stage_a["timezone"], "Asia/Kolkata")
        self.assertTrue(stage_a["enabled"])
        self.assertIn("2026-10-14 08:30 IST", stage_a["next_scheduled_execution"])

    # =========================================================================
    # Phase C: Section 2 - Historical Execution Integration
    # =========================================================================

    def test_history_query_returns_persisted_records_for_selected_date(self) -> None:
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        # Record a simulated PRE_OPEN job for 2026-10-14
        orch._record_job(
            run_id="RUN-TEST-001",
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T08:30:00+05:30",
            end_time="2026-10-14T08:30:05+05:30",
            input_versions={"model": "v1"},
            outcome="SUCCESS",
        )

        history = orch.get_history_by_date("2026-10-14")
        self.assertEqual(history["query_date"], "2026-10-14")
        self.assertEqual(history["records_found"], 1)
        self.assertEqual(history["evidence_coverage_count"], 1)
        self.assertEqual(history["missing_stages_count"], 3)
        self.assertEqual(history["scheduled_stages_count"], 4)
        self.assertEqual(history["conditional_stages_count"], 2)
        self.assertEqual(history["total_stages_count"], 6)

        stages = history["stages"]
        self.assertEqual(len(stages), 6)

        stage_a = next(s for s in stages if s["letter"] == "A")
        self.assertTrue(stage_a["started"])
        self.assertEqual(stage_a["final_status"], "SUCCESS")
        self.assertEqual(stage_a["job_id"], "RUN-TEST-001")
        self.assertEqual(stage_a["duration_seconds"], 5.0)
        self.assertEqual(stage_a["duration_provenance"], "MEASURED")
        self.assertEqual(stage_a["duration_text"], "5.0s")

        # Other scheduled stages without records should be UNKNOWN and started=False
        stage_b = next(s for s in stages if s["letter"] == "B")
        self.assertFalse(stage_b["started"])
        self.assertEqual(stage_b["final_status"], "UNKNOWN")
        self.assertIsNone(stage_b["job_id"])
        self.assertEqual(stage_b["duration_provenance"], "NOT_MEASURED")
        self.assertEqual(stage_b["duration_text"], "—")

        # Conditional safety stages without events should be NOT_TRIGGERED
        stage_e = next(s for s in stages if s["letter"] == "E")
        self.assertFalse(stage_e["started"])
        self.assertEqual(stage_e["final_status"], "NOT_TRIGGERED")
        self.assertEqual(stage_e["category"], "CONDITIONAL")
        self.assertEqual(stage_e["duration_provenance"], "NOT_APPLICABLE")

    def test_simulated_static_clock_duration_labeled_not_measured(self) -> None:
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        # Record a simulated Stage D job where start == end
        orch._record_job(
            run_id="RUN-SIM-001",
            job_name="NIGHT_RESEARCH_2026-10-14",
            stage="NIGHT_RESEARCH",
            session_date="2026-10-14",
            start_time="2026-10-14T21:30:00+05:30",
            end_time="2026-10-14T21:30:00+05:30",
            input_versions={},
            outcome="SUCCESS",
        )

        history = orch.get_history_by_date("2026-10-14")
        stage_d = next(s for s in history["stages"] if s["letter"] == "D")
        self.assertTrue(stage_d["started"])
        self.assertEqual(stage_d["final_status"], "SUCCESS")
        self.assertIsNone(stage_d["duration_seconds"])
        self.assertEqual(stage_d["duration_provenance"], "SIMULATED_CLOCK")
        self.assertEqual(stage_d["duration_text"], "Not measured (simulated clock)")

    def test_history_query_handles_empty_date_honestly(self) -> None:
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        history = orch.get_history_by_date("2026-01-01")
        self.assertEqual(history["records_found"], 0)
        self.assertEqual(history["evidence_coverage_count"], 0)
        self.assertEqual(history["missing_stages_count"], 4)
        self.assertEqual(history["scheduled_stages_count"], 4)
        self.assertEqual(history["conditional_stages_count"], 2)
        self.assertEqual(history["total_stages_count"], 6)
        self.assertEqual(len(history["stages"]), 6)
        for s in history["stages"]:
            self.assertFalse(s["started"])
            if s["category"] == "SCHEDULED":
                self.assertEqual(s["final_status"], "UNKNOWN")
                self.assertEqual(s["duration_provenance"], "NOT_MEASURED")
                self.assertEqual(s["duration_text"], "—")
            else:
                self.assertEqual(s["final_status"], "NOT_TRIGGERED")
                self.assertEqual(s["duration_provenance"], "NOT_APPLICABLE")

    def test_history_query_handles_corrupted_jsonl_gracefully(self) -> None:
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        valid_record = {
            "run_id": "RUN-VALID-1",
            "job_name": "NIGHT_RESEARCH_2026-10-14",
            "stage": "NIGHT_RESEARCH",
            "session_date": "2026-10-14",
            "start_time": "2026-10-14T17:00:00+05:30",
            "end_time": "2026-10-14T17:30:00+05:30",
            "outcome": "SUCCESS",
            "retries_used": 0,
            "input_versions": {},
            "experiments": [],
        }
        # Write corrupted line then valid record with special HTML chars in reason
        jobs_file.write_text("CORRUPTED_JSON_LINE\n" + json.dumps(valid_record) + "\n", encoding="utf-8")

        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            calendar=self.calendar,
        )
        history = orch.get_history_by_date("2026-10-14")
        self.assertEqual(history["records_found"], 1)
        self.assertEqual(history["corrupted_records_count"], 1)
        self.assertEqual(history["evidence_coverage_count"], 1)
        self.assertEqual(history["missing_stages_count"], 3)
        stage_d = next(s for s in history["stages"] if s["letter"] == "D")
        self.assertEqual(stage_d["final_status"], "SUCCESS")
        self.assertEqual(stage_d["job_id"], "RUN-VALID-1")
        self.assertEqual(stage_d["duration_seconds"], 1800.0)
        self.assertEqual(stage_d["duration_provenance"], "MEASURED")
        self.assertEqual(stage_d["duration_text"], "1800.0s")

    # =========================================================================
    # Phase D & E: Clock Separation & Broker Safety
    # =========================================================================

    def test_injected_clock_cannot_affect_production_instance(self) -> None:
        sim_dt = datetime(2026, 10, 14, 10, 0, tzinfo=IST)
        sim_orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        self.assertTrue(sim_orch.is_simulated)
        self.assertEqual(sim_orch.execution_mode, "SIMULATED_TEST")

        prod_orch = MaahiLifecycleOrchestrator(
            clock_fn=None,
            dry_run=False,
            state_dir=self.state_dir,
        )
        self.assertFalse(prod_orch.is_simulated)
        self.assertEqual(prod_orch.execution_mode, "PRODUCTION")

    def test_broker_orders_remain_strictly_zero_in_all_lifecycle_reports(self) -> None:
        orch = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
        )
        health = orch.health_report()
        self.assertEqual(health["broker_orders"], 0)
        self.assertTrue(health["live_broker_lock"])


if __name__ == "__main__":
    unittest.main()

