"""Tests for M20.1 MaahiOrchestrator & M20.6 Supervised Daily Lifecycle Integration."""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch

from maahi.lifecycle import (
    ExperimentJobRecord,
    JobRecord,
    LifecycleStage,
    MaahiLifecycleOrchestrator,
)
from maahi.orchestrator import MaahiOrchestrator
from maahi.night_research import NightResearchEngine
from tests.fixtures.night_research_dataset import create_approved_test_dataset


class TestMaahiOrchestrator(unittest.TestCase):
    def test_preflight_check(self) -> None:
        orchestrator = MaahiOrchestrator()
        result = orchestrator.preflight_check()
        self.assertIn("status", result)
        self.assertIn("checks", result)
        self.assertIn("live_broker_locked", result["checks"])
        self.assertTrue(result["checks"]["live_broker_locked"])
        self.assertIn("production_clock_clean", result["checks"])
        self.assertTrue(result["checks"]["production_clock_clean"])

    def test_health_report(self) -> None:
        orchestrator = MaahiOrchestrator()
        report = orchestrator.health_report()
        self.assertEqual(report["runtime"], "MAAHI_JARVIS_RUNTIME")
        self.assertEqual(report["version"], "M20.1-v1")
        self.assertEqual(report["broker_orders"], 0)
        self.assertTrue(report["live_broker_lock"])
        self.assertEqual(report["champion_model"], "phase9-logistic-v1")
        self.assertTrue(len(report["components"]) >= 4)
        self.assertIn("lifecycle", report)
        self.assertIn("stage", report["lifecycle"])
        self.assertIn("last_evaluation_time", report["lifecycle"])
        self.assertIn("last_night_research_job_id", report["lifecycle"])
        self.assertIn("last_execution_outcome", report["lifecycle"])
        self.assertIn("last_research_decisions", report["lifecycle"])

    @patch("subprocess.Popen")
    def test_start_and_stop(self, mock_popen) -> None:
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        with tempfile.TemporaryDirectory() as tmpdir:
            orchestrator = MaahiOrchestrator(
                dry_run=True,
                state_dir=Path(tmpdir) / "lifecycle",
                lifecycle_cadence=0.1,
            )
            report = orchestrator.start()
            self.assertTrue(report["healthy"])
            self.assertEqual(report["status"], "OPERATIONAL")
            self.assertTrue(orchestrator._running)
            self.assertIsNotNone(orchestrator._lifecycle_thread)
            self.assertTrue(orchestrator._lifecycle_thread.is_alive())

            orchestrator.stop()
            self.assertFalse(orchestrator._running)
            self.assertIsNone(orchestrator._lifecycle_thread)
            mock_proc.terminate.assert_called()

    @patch("subprocess.Popen")
    def test_repeated_start_prevents_duplicate_workers(self, mock_popen) -> None:
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        with tempfile.TemporaryDirectory() as tmpdir:
            orchestrator = MaahiOrchestrator(
                dry_run=True,
                state_dir=Path(tmpdir) / "lifecycle",
                lifecycle_cadence=0.1,
            )
            report1 = orchestrator.start()
            worker1 = orchestrator._lifecycle_thread
            self.assertIsNotNone(worker1)

            # Second start invocation
            report2 = orchestrator.start()
            worker2 = orchestrator._lifecycle_thread
            self.assertIs(worker1, worker2)

            orchestrator.stop()
            self.assertIsNone(orchestrator._lifecycle_thread)

    @patch("subprocess.Popen")
    def test_worker_invokes_real_lifecycle_step_and_respects_cadence(self, mock_popen) -> None:
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        mock_lifecycle = MagicMock()
        mock_lifecycle.stage = LifecycleStage.NIGHT_RESEARCH
        mock_lifecycle.degraded_reasons = []
        mock_lifecycle.job_history = []
        mock_lifecycle.is_simulated = False
        mock_lifecycle.execution_mode = "PRODUCTION"

        orchestrator = MaahiOrchestrator(
            lifecycle_cadence=0.03,
            lifecycle_orchestrator=mock_lifecycle,
        )

        orchestrator.start()
        time.sleep(0.12)
        health = orchestrator.health_report()
        orchestrator.stop()

        self.assertGreaterEqual(mock_lifecycle.step.call_count, 2)
        self.assertIsNotNone(health["lifecycle"]["last_evaluation_time"])
        self.assertTrue(health["lifecycle"]["healthy"])
        mock_lifecycle.stop.assert_called_once()

    @patch("subprocess.Popen")
    def test_worker_failure_is_visible_in_health_telemetry_as_degraded(self, mock_popen) -> None:
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        mock_lifecycle = MagicMock()
        mock_lifecycle.stage = LifecycleStage.ACTIVE_MARKET
        mock_lifecycle.degraded_reasons = []
        mock_lifecycle.job_history = []
        mock_lifecycle.step.side_effect = RuntimeError("Market feed connection failure")

        orchestrator = MaahiOrchestrator(
            lifecycle_cadence=0.02,
            lifecycle_orchestrator=mock_lifecycle,
        )

        orchestrator.start()
        time.sleep(0.08)
        health = orchestrator.health_report()
        orchestrator.stop()

        self.assertFalse(health["healthy"])
        self.assertEqual(health["status"], "DEGRADED")
        self.assertFalse(health["lifecycle"]["healthy"])
        self.assertTrue(
            any("Market feed connection failure" in r for r in health["lifecycle"]["degraded_reasons"])
        )
        lifecycle_comp = next(c for c in health["components"] if c["name"] == "M20.6 Daily Lifecycle")
        self.assertFalse(lifecycle_comp["healthy"])
        self.assertEqual(lifecycle_comp["status"], "DEGRADED")

    @patch("subprocess.Popen")
    def test_clean_stop_joins_worker_promptly(self, mock_popen) -> None:
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        with tempfile.TemporaryDirectory() as tmpdir:
            orchestrator = MaahiOrchestrator(
                dry_run=True,
                state_dir=Path(tmpdir) / "lifecycle",
                lifecycle_cadence=60.0,  # Long cadence
            )
            orchestrator.start()
            self.assertTrue(orchestrator._lifecycle_thread.is_alive())

            start_t = time.perf_counter()
            orchestrator.stop()
            duration = time.perf_counter() - start_t

            self.assertLess(duration, 1.5, "Worker did not join promptly via stop event")
            self.assertIsNone(orchestrator._lifecycle_thread)

    def test_simulated_clock_cannot_be_enabled_accidentally_in_production(self) -> None:
        # Default initialization: production clock, real time
        prod_orchestrator = MaahiOrchestrator(dry_run=False)
        self.assertFalse(prod_orchestrator.lifecycle.is_simulated)
        preflight_prod = prod_orchestrator.preflight_check()
        self.assertTrue(preflight_prod["checks"]["production_clock_clean"])

        # Accidentally simulated clock with dry_run=False
        fake_clock = lambda: datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
        accidental_orchestrator = MaahiOrchestrator(
            clock_fn=fake_clock,
            dry_run=False,
        )
        self.assertTrue(accidental_orchestrator.lifecycle.is_simulated)
        preflight_accidental = accidental_orchestrator.preflight_check()
        self.assertFalse(preflight_accidental["checks"]["production_clock_clean"])
        self.assertFalse(preflight_accidental["passed"])
        self.assertEqual(preflight_accidental["status"], "PREFLIGHT_WARNING")

        # Explicit simulation with dry_run=True: permitted
        simulated_orchestrator = MaahiOrchestrator(
            clock_fn=fake_clock,
            dry_run=True,
        )
        self.assertTrue(simulated_orchestrator.lifecycle.is_simulated)
        preflight_sim = simulated_orchestrator.preflight_check()
        self.assertTrue(preflight_sim["checks"]["production_clock_clean"])

    def test_runtime_restart_recovers_persisted_state_without_duplicate_completed_jobs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            repo_root = Path(tmpdir) / "repo"
            state_dir = Path(tmpdir) / "lifecycle"
            registry, _ = create_approved_test_dataset(repo_root / "data" / "research")
            fake_clock = lambda: datetime(2026, 10, 11, 2, 0, tzinfo=timezone.utc)  # Sunday -> Night Research

            # 1. First runtime instance with explicit test-only approved data.
            orchestrator1 = MaahiOrchestrator(
                repo_root=repo_root,
                clock_fn=fake_clock,
                dry_run=True,
                state_dir=state_dir,
                lifecycle_orchestrator=MaahiLifecycleOrchestrator(
                    repo_root=repo_root,
                    clock_fn=fake_clock,
                    dry_run=True,
                    state_dir=state_dir,
                    research_engine=NightResearchEngine(registry=registry),
                ),
            )
            orchestrator1.lifecycle.step()
            jobs1 = len(orchestrator1.lifecycle.job_history)
            self.assertGreaterEqual(jobs1, 1)
            orchestrator1.stop()

            # 2. Second runtime instance on same state directory
            orchestrator2 = MaahiOrchestrator(
                repo_root=repo_root,
                clock_fn=fake_clock,
                dry_run=True,
                state_dir=state_dir,
                lifecycle_orchestrator=MaahiLifecycleOrchestrator(
                    repo_root=repo_root,
                    clock_fn=fake_clock,
                    dry_run=True,
                    state_dir=state_dir,
                    research_engine=NightResearchEngine(registry=registry),
                ),
            )
            self.assertEqual(len(orchestrator2.lifecycle.job_history), jobs1)

            # Step again: should NOT duplicate completed job
            orchestrator2.lifecycle.step()
            self.assertEqual(len(orchestrator2.lifecycle.job_history), jobs1)

            # Telemetry reflects recovered job
            health2 = orchestrator2.health_report()
            self.assertIsNotNone(health2["lifecycle"]["last_night_research_job_id"])
            self.assertEqual(health2["lifecycle"]["last_execution_outcome"], "SUCCESS")
            orchestrator2.stop()

    def test_telemetry_separates_execution_outcome_and_research_decisions(self) -> None:
        mock_lifecycle = MagicMock()
        mock_lifecycle.stage = LifecycleStage.NIGHT_RESEARCH
        mock_lifecycle.degraded_reasons = []
        mock_lifecycle.is_simulated = False
        mock_lifecycle.execution_mode = "PRODUCTION"

        record = JobRecord(
            run_id="RUN-NIGHT_RESEARCH-TEST1234",
            job_name="NIGHT_RESEARCH_2026-10-11",
            stage="NIGHT_RESEARCH",
            session_date="2026-10-11",
            start_time="2026-10-11T02:00:00+05:30",
            end_time="2026-10-11T02:05:00+05:30",
            wall_clock_time="2026-10-11T02:05:00+00:00",
            input_versions={},
            outcome="SUCCESS",  # Execution outcome: SUCCESS
            failure_reason=None,
            retries_used=0,
            experiments=(
                ExperimentJobRecord(
                    run_id="EXP-1",
                    session_date="2026-10-11",
                    hypothesis_id="HYP-2026-VWAP-SLOPE",
                    challenger_version="vwap-slope-v1",
                    dataset_version="v1",
                    dataset_hash="hash1",
                    outcome="SUCCESS",
                    decision="REJECTED",  # Research decision: REJECTED
                    sample_size=200,
                ),
                ExperimentJobRecord(
                    run_id="EXP-2",
                    session_date="2026-10-11",
                    hypothesis_id="HYP-2026-MOMENTUM-V1",
                    challenger_version="momentum-v1",
                    dataset_version="v1",
                    dataset_hash="hash2",
                    outcome="SUCCESS",
                    decision="ACCEPTED",  # Research decision: ACCEPTED
                    sample_size=350,
                ),
            ),
        )
        mock_lifecycle.job_history = [record]

        orchestrator = MaahiOrchestrator(lifecycle_orchestrator=mock_lifecycle)
        report = orchestrator.health_report()

        # Telemetry verification: outcome and decisions are distinctly separated
        self.assertEqual(report["lifecycle"]["last_execution_outcome"], "SUCCESS")
        self.assertEqual(
            report["lifecycle"]["last_research_decisions"],
            {
                "HYP-2026-VWAP-SLOPE": "REJECTED",
                "HYP-2026-MOMENTUM-V1": "ACCEPTED",
            },
        )
        self.assertEqual(report["champion_model"], "phase9-logistic-v1")
        self.assertEqual(report["broker_orders"], 0)
        self.assertTrue(report["live_broker_lock"])


