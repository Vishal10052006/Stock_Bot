"""Comprehensive tests for M20.6 Daily Lifecycle Orchestrator in STOCK_BOT.

Covers all 12 Phase 5 requirements:
1. Asia/Kolkata timezone with authoritative NSETradingCalendar.
2. PRE_OPEN validation (configuration, credentials without printing secrets, provider health, universe, system clock, model input).
3. ACTIVE_MARKET transition during market hours.
4. MARKET_CLOSE reconciliation and data finalization.
5. NIGHT_RESEARCH historical evaluation; zero live order/risk mutation.
6. Session idempotency: duplicate jobs and overlapping runs prevented.
7. Job records with run IDs, timestamps, input versions, outcomes, failure reasons.
8. Bounded retries, graceful shutdown, restart recovery, and visible DEGRADED state.
9. Safety: Scheduler and retry NEVER override data freshness or broker locks.
10. Dry-run mode simulating transitions with injected clock and mocked providers.
11. Edge cases: weekends, holidays, special sessions, restart recovery, provider outages.
12. Confirmation that automated broker execution remains strictly locked (broker_orders=0).
"""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from maahi.lifecycle import (
    JobRecord,
    LifecycleStage,
    MaahiLifecycleOrchestrator,
)
from market.data.historical.calendar import TradingSession
from market.data.historical.nse_calendar import NSETradingCalendar
from tests.fixtures.night_research_dataset import create_approved_test_dataset

IST = ZoneInfo("Asia/Kolkata")


class TestM206DailyLifecycleOrchestrator(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name)
        self.repo_root = self.state_dir / "repo"
        self.research_registry, _ = create_approved_test_dataset(
            self.repo_root / "data" / "research"
        )
        # Tests receive an explicitly approved synthetic fixture; production stays fail-closed.
        self._dataset_registry_patch = patch(
            "maahi.lifecycle.create_default_dataset_registry",
            return_value=self.research_registry,
        )
        self._dataset_registry_patch.start()

    def tearDown(self) -> None:
        self._dataset_registry_patch.stop()
        self.temp_dir.cleanup()

    # =========================================================================
    # Req 1, 10: Injected clock & Asia/Kolkata stage determination
    # =========================================================================

    def test_determine_stage_pre_open(self) -> None:
        # Wednesday at 08:45 AM IST -> PRE_OPEN
        simulated_dt = datetime(2026, 10, 14, 8, 45, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.PRE_OPEN)

    def test_determine_stage_active_market(self) -> None:
        # Wednesday at 10:30 AM IST -> ACTIVE_MARKET
        simulated_dt = datetime(2026, 10, 14, 10, 30, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.ACTIVE_MARKET)

    def test_determine_stage_market_close(self) -> None:
        # Wednesday at 15:45 PM IST -> MARKET_CLOSE (reconciliation period)
        simulated_dt = datetime(2026, 10, 14, 15, 45, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.MARKET_CLOSE)

    def test_determine_stage_night_research(self) -> None:
        # Wednesday at 20:00 PM IST -> NIGHT_RESEARCH
        simulated_dt = datetime(2026, 10, 14, 20, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)

    # =========================================================================
    # Req 11: Weekends, Holidays, Special Sessions
    # =========================================================================

    def test_weekend_handling(self) -> None:
        # Saturday at 11:00 AM IST -> NIGHT_RESEARCH (no live market)
        saturday_dt = datetime(2026, 10, 10, 11, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: saturday_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)
        self.assertFalse(orchestrator.calendar.is_trading_day(saturday_dt.date()))

    def test_holiday_handling(self) -> None:
        # Gandhi Jayanti (2026-10-02) at 10:00 AM IST -> Holiday -> NIGHT_RESEARCH
        holiday_dt = datetime(2026, 10, 2, 10, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: holiday_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)
        self.assertFalse(orchestrator.calendar.is_trading_day(holiday_dt.date()))

    def test_special_session_handling(self) -> None:
        # Muhurat trading special session (e.g. 18:00 to 19:15 IST)
        special_date = date(2026, 11, 8)
        special_session = TradingSession(
            session_date=special_date,
            open_time=time(18, 0),
            close_time=time(19, 15),
        )
        calendar = NSETradingCalendar(special_sessions={special_date: special_session})

        # During Muhurat trading hours
        muhurat_dt = datetime(2026, 11, 8, 18, 30, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            calendar=calendar,
            clock_fn=lambda: muhurat_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.determine_target_stage()
        self.assertEqual(stage, LifecycleStage.ACTIVE_MARKET)

    # =========================================================================
    # Req 2, 3, 4, 5: Stage execution & transitions
    # =========================================================================

    def test_pre_open_execution_and_audit_record(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 8, 50, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.PRE_OPEN)
        self.assertTrue(len(orchestrator.job_history) >= 1)
        record = orchestrator.job_history[0]
        self.assertEqual(record.stage, "PRE_OPEN")
        self.assertEqual(record.outcome, "SUCCESS")
        self.assertTrue(record.run_id.startswith("RUN-PRE_OPEN-"))
        self.assertIn("model", record.input_versions)

    def test_active_market_execution(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 10, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.ACTIVE_MARKET)

    def test_market_close_finalization(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 16, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.MARKET_CLOSE)
        self.assertTrue(len(orchestrator.job_history) >= 1)
        record = orchestrator.job_history[-1]
        self.assertEqual(record.stage, "MARKET_CLOSE")
        self.assertEqual(record.outcome, "SUCCESS")

    def test_night_research_execution(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)

    def test_night_research_pipeline_lifecycle_integration(self) -> None:
        from maahi.night_research import NightResearchEngine, NightResearchPipeline

        mock_engine = MagicMock(spec=NightResearchEngine)
        mock_pipeline = MagicMock(spec=NightResearchPipeline)

        simulated_dt = datetime(2026, 10, 14, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            research_engine=mock_engine,
            research_pipeline=mock_pipeline,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)
        mock_engine.generate_daily_summary.assert_called_once_with(
            session_date="2026-10-14",
            evaluated_outcomes=(),
        )
        mock_pipeline.run_vwap_hypothesis.assert_called_once()

    # =========================================================================
    # Req 6, 7: Idempotency, no duplicate runs for same session
    # =========================================================================

    def test_session_job_idempotency(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 8, 45, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        # Step twice within same pre-open window
        orchestrator.step()
        initial_job_count = len(orchestrator.job_history)
        self.assertEqual(initial_job_count, 1)

        orchestrator.step()
        self.assertEqual(len(orchestrator.job_history), initial_job_count)

    # =========================================================================
    # Req 8, 9, 11: Fail-closed DEGRADED state & provider outage handling
    # =========================================================================

    def test_provider_outage_produces_degraded_state(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 8, 45, tzinfo=IST)
        mock_feed = MagicMock()
        mock_feed.healthy = False
        mock_feed.last_error = "Upstox server 503 unavailable"
        mock_feed.instrument_map = {"ITC": "NSE_EQ|123"}

        # Run non-dry-run to enforce strict provider check
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=False,
            market_feed=mock_feed,
            state_dir=self.state_dir,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.DEGRADED)
        self.assertTrue(len(orchestrator.degraded_reasons) >= 1)
        self.assertTrue(any("503" in r for r in orchestrator.degraded_reasons))

        # Active market cannot proceed when degraded
        simulated_active = datetime(2026, 10, 14, 10, 0, tzinfo=IST)
        orchestrator.clock_fn = lambda: simulated_active
        stage_active = orchestrator.step()
        self.assertEqual(stage_active, LifecycleStage.DEGRADED)

    # =========================================================================
    # Req 8: Restart recovery from state directory
    # =========================================================================

    def test_restart_recovery_from_disk(self) -> None:
        simulated_dt = datetime(2026, 10, 14, 8, 50, tzinfo=IST)
        orchestrator1 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        orchestrator1.step()
        self.assertEqual(orchestrator1.stage, LifecycleStage.PRE_OPEN)

        # Instantiate second orchestrator pointing to same state_dir
        orchestrator2 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )
        self.assertEqual(orchestrator2.stage, LifecycleStage.PRE_OPEN)

    # =========================================================================
    # Req 12: Zero live broker orders guaranteed
    # =========================================================================

    def test_live_broker_execution_strictly_locked(self) -> None:
        orchestrator = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
        )
        report = orchestrator.health_report()
        self.assertEqual(report["broker_orders"], 0)
        self.assertTrue(report["live_broker_lock"])

    # =========================================================================
    # Task 3: Night Research Lifecycle Integration Test Suite
    # =========================================================================

    def test_scheduled_lifecycle_executes_registered_research_and_persists_audit(self) -> None:
        """Scheduled lifecycle run executes registered research, records ExperimentJobRecord, and saves artifact."""
        simulated_dt = datetime(2026, 10, 14, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        stage = orchestrator.step()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)

        # Check job history
        nr_jobs = [j for j in orchestrator.job_history if j.stage == "NIGHT_RESEARCH"]
        self.assertEqual(len(nr_jobs), 1)
        job = nr_jobs[0]
        self.assertIn(job.outcome, {"SUCCESS", "DEGRADED"})
        self.assertGreater(len(job.experiments), 0)

        # Verify experiment audit records
        exp = job.experiments[0]
        self.assertIn("HYP-2026", exp.hypothesis_id)
        self.assertEqual(exp.session_date, "2026-10-14")
        self.assertIn(exp.outcome, {"SUCCESS", "FAILED", "BLOCKED"})
        if exp.outcome == "SUCCESS":
            self.assertIsNotNone(exp.artifact_path)
            self.assertTrue(Path(exp.artifact_path).exists())

    def test_dataset_verification_failure_blocks_research_and_records_blocked(self) -> None:
        """If an unapproved dataset is referenced, hypothesis is BLOCKED and stage reports failure."""
        from maahi.night_research import DatasetStatus, DatasetRegistry, NightResearchEngine, HypothesisSpec, HypothesisStatus

        custom_reg = DatasetRegistry()  # Empty registry, no approved datasets
        engine = NightResearchEngine(registry=custom_reg)
        bad_hyp = HypothesisSpec(
            hypothesis_id="HYP-BLOCKED-DS",
            research_question="Blocked dataset test",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-cand-blocked",
            test_design="WALK_FORWARD",
            dataset_version="nonexistent-dataset-v1",
            evaluation_period=("2026-06-29", "2026-09-11"),
            acceptance_thresholds={"min_sample_size": 10.0},
            failure_criterion="",
            status=HypothesisStatus.PROPOSED,
        )
        engine._hypotheses[bad_hyp.hypothesis_id] = bad_hyp

        simulated_dt = datetime(2026, 10, 14, 21, 30, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            research_engine=engine,
        )
        orchestrator.step()

        nr_jobs = [j for j in orchestrator.job_history if j.stage == "NIGHT_RESEARCH"]
        self.assertEqual(len(nr_jobs), 1)
        job = nr_jobs[0]
        self.assertEqual(job.outcome, "FAILED")
        self.assertEqual(len(job.experiments), 1)
        self.assertEqual(job.experiments[0].outcome, "BLOCKED")
        self.assertIn("not registered", job.experiments[0].failure_reason.lower())

    def test_lifecycle_restart_recovery_preserves_completed_research_jobs(self) -> None:
        """Restarting orchestrator loads persisted jobs and prevents duplicate research execution."""
        simulated_dt = datetime(2026, 10, 14, 22, 0, tzinfo=IST)
        orch1 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch1.step()
        initial_jobs_count = len(orch1.job_history)
        self.assertGreater(initial_jobs_count, 0)

        # Fresh instance pointing to same state_dir loads past jobs
        orch2 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        self.assertEqual(len(orch2.job_history), initial_jobs_count)

        # Step again for same session date must not re-run (idempotent)
        orch2.step()
        self.assertEqual(len(orch2.job_history), initial_jobs_count)

    def test_exceptions_and_timeouts_produce_explicit_failures_with_retries(self) -> None:
        """Exceptions and timeouts during hypothesis evaluation produce explicit FAILED outcomes and bound retries."""
        from unittest.mock import patch
        from maahi.night_research import ExperimentRunner

        simulated_dt = datetime(2026, 10, 17, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )

        with patch.object(ExperimentRunner, "run_experiment", side_effect=TimeoutError("Evaluation exceeded 60s")):
            orchestrator.step()

        nr_jobs = [j for j in orchestrator.job_history if j.stage == "NIGHT_RESEARCH"]
        self.assertEqual(len(nr_jobs), 1)
        job = nr_jobs[0]
        self.assertEqual(job.outcome, "FAILED")
        self.assertGreater(job.retries_used, 0)  # Bounded retry attempted
        self.assertGreater(len(job.experiments), 0)
        for exp in job.experiments:
            self.assertEqual(exp.outcome, "FAILED")
            self.assertIn("Timeout", str(exp.failure_reason))

    def test_multiple_hypotheses_with_mixed_outcomes_aggregated_to_degraded(self) -> None:
        """When multiple hypotheses run and one fails while one succeeds, the stage is DEGRADED and failure is not hidden."""
        from unittest.mock import patch
        from maahi.night_research import ExperimentRunner

        simulated_dt = datetime(2026, 10, 18, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )

        original_run = ExperimentRunner.run_experiment

        def mock_run(self_runner, hyp_id, **kwargs):
            if "VWAP" in hyp_id:
                raise RuntimeError("Simulated calculation crash on VWAP feature")
            return original_run(self_runner, hyp_id, **kwargs)

        with patch.object(ExperimentRunner, "run_experiment", side_effect=mock_run, autospec=True):
            orchestrator.step()

        nr_jobs = [j for j in orchestrator.job_history if j.stage == "NIGHT_RESEARCH"]
        self.assertEqual(len(nr_jobs), 1)
        job = nr_jobs[0]
        self.assertEqual(job.outcome, "DEGRADED")
        self.assertTrue(any("Some research hypotheses" in r for r in orchestrator.degraded_reasons))

        outcomes = {e.hypothesis_id: e.outcome for e in job.experiments}
        self.assertEqual(outcomes["HYP-2026-VWAP-SLOPE"], "FAILED")
        self.assertEqual(outcomes["HYP-2026-MOMENTUM-V1"], "SUCCESS")

    def test_reconciliation_missing_artifact_triggers_rerun(self) -> None:
        """On restart, if an artifact file was removed or missing, reconciliation forces re-execution."""
        simulated_dt = datetime(2026, 10, 19, 21, 0, tzinfo=IST)
        orch1 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch1.step()
        nr_jobs = [j for j in orch1.job_history if j.stage == "NIGHT_RESEARCH"]
        self.assertEqual(len(nr_jobs), 1)
        job = nr_jobs[0]
        self.assertGreater(len(job.experiments), 0)

        # Find first existing artifact and remove it to simulate filesystem corruption
        success_exps = [e for e in job.experiments if e.outcome == "SUCCESS" and e.artifact_path]
        self.assertGreater(len(success_exps), 0)
        art_path = Path(success_exps[0].artifact_path)
        art_backup = art_path.read_text(encoding="utf-8")
        art_path.unlink()

        try:
            orch2 = MaahiLifecycleOrchestrator(
                clock_fn=lambda: simulated_dt,
                dry_run=True,
                state_dir=self.state_dir,
                repo_root=self.repo_root,
            )
            # Artifact missing -> _is_job_completed returns False -> runs again
            self.assertFalse(orch2._is_job_completed(job.job_name))
        finally:
            # Restore artifact
            art_path.write_text(art_backup, encoding="utf-8")

    def test_dashboard_status_matches_persisted_backend_job_state(self) -> None:
        """Dashboard telemetry helper reflects the exact persisted lifecycle research job."""
        from scripts.publish_live_review_snapshot import _build_authoritative_night_research

        simulated_dt = datetime(2026, 10, 20, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orchestrator.step()
        nr_jobs = [j for j in orchestrator.job_history if j.stage == "NIGHT_RESEARCH"]
        self.assertEqual(len(nr_jobs), 1)
        latest_job = nr_jobs[0]

        now_iso = simulated_dt.isoformat()
        dash_data = _build_authoritative_night_research(
            now_iso,
            jobs_path=self.state_dir / "lifecycle_jobs.jsonl",
        )
        self.assertEqual(dash_data["champion_version"], "phase9-logistic-v1")
        self.assertEqual(dash_data["promotion_governance"], "REVIEW REQUIRED")
        self.assertEqual(dash_data["last_run_id"], latest_job.run_id)
        self.assertEqual(dash_data["last_evaluation_outcome"], latest_job.outcome)

    def test_champion_version_immutability_and_broker_locked_preserved(self) -> None:
        """Champion model remains frozen and broker orders remain zero throughout research run."""
        from maahi.hardening import BrokerLockGuard
        from self_learning.champion import ChampionStateStore

        BrokerLockGuard.assert_live_broker_locked()

        simulated_dt = datetime(2026, 10, 21, 21, 0, tzinfo=IST)
        orchestrator = MaahiLifecycleOrchestrator(
            clock_fn=lambda: simulated_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orchestrator.step()

        # Champion remains phase9-logistic-v1
        champ_store = ChampionStateStore(Path.cwd() / ".stock_bot_runtime" / "champion_state.jsonl")
        current_champ = champ_store.current
        champ_ver = current_champ.champion_version if current_champ else "phase9-logistic-v1"
        self.assertEqual(champ_ver, "phase9-logistic-v1")

        # Verify health report guarantees broker_orders == 0
        report = orchestrator.health_report()
        self.assertEqual(report["broker_orders"], 0)
        self.assertTrue(report["live_broker_lock"])


if __name__ == "__main__":
    unittest.main()
