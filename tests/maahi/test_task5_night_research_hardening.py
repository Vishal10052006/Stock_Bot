#!/usr/bin/env python3
"""Task 5 & 5A: Night Research Production Scheduling & Evidence Integrity Hardening Test Suite.

Verifies:
1. Clock semantics & execution provenance (real-time vs simulated, bounded UTC window).
2. Missing artifact recovery: removal -> detection -> restart -> safe rerun -> validation.
3. Corrupted artifact propagation: SHA-256 reconciliation failure -> dashboard DEGRADED -> safe restoration.
4. Cross-instance & cross-process concurrency: multi-process race -> file lock coordination -> single completed job.
5. Interrupted persistence: truncated JSONL line recovery -> subsequent write preserves and does not mask corruption.
6. Cryptographic dataset verification and strict human-in-the-loop promotion governance.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from maahi.lifecycle import (
    ExperimentJobRecord,
    JobRecord,
    LifecycleStage,
    MaahiLifecycleOrchestrator,
)
from maahi.night_research import (
    CandidateStore,
    DatasetRegistry,
    DatasetStatus,
    ExperimentRunner,
    HypothesisSpec,
    HypothesisStatus,
    HypothesisStore,
    NightResearchEngine,
    StrategyComparisonResult,
    create_default_dataset_registry,
    resolve_authoritative_hypothesis_status,
)
from scripts.publish_live_review_snapshot import _build_authoritative_night_research
from tests.fixtures.night_research_dataset import create_approved_test_dataset

IST = ZoneInfo("Asia/Kolkata")


def _worker_run_orchestrator(state_dir: str, repo_root: str, sim_iso: str) -> dict:
    """Top-level worker function for multi-process concurrency testing."""
    sim_dt = datetime.fromisoformat(sim_iso)
    # Each worker builds its own explicitly approved deterministic fixture registry.
    registry, _ = create_approved_test_dataset(Path(repo_root) / "data" / "research")
    engine = NightResearchEngine(registry=registry)
    orch = MaahiLifecycleOrchestrator(
        clock_fn=lambda: sim_dt,
        dry_run=True,
        state_dir=Path(state_dir),
        repo_root=Path(repo_root),
        research_engine=engine,
    )
    stage = orch.step()
    return {
        "stage": stage.value,
        "job_count": len(orch.job_history),
        "degraded_reasons": list(orch.degraded_reasons),
    }


class TestTask5NightResearchHardening(unittest.TestCase):
    """Rigorous verification of production scheduling and evidence integrity hardening."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name) / "lifecycle"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.repo_root = Path(self.temp_dir.name) / "repo"
        self.research_registry, _ = create_approved_test_dataset(
            self.repo_root / "data" / "research"
        )
        # Keep test-only approval explicit and isolated from production defaults.
        self._registry_patches = [
            patch("maahi.lifecycle.create_default_dataset_registry", return_value=self.research_registry),
            patch("scripts.publish_live_review_snapshot.create_default_dataset_registry", return_value=self.research_registry),
        ]
        for registry_patch in self._registry_patches:
            registry_patch.start()

    def tearDown(self) -> None:
        for registry_patch in reversed(self._registry_patches):
            registry_patch.stop()
        self.temp_dir.cleanup()

    # =========================================================================
    # 1. Clock Semantics & Execution Provenance
    # =========================================================================

    def test_production_clock_obtains_real_time_and_bounded_utc_window(self) -> None:
        """When no clock is injected, orchestrator runs in PRODUCTION mode using real system time within bounded UTC window."""
        orch = MaahiLifecycleOrchestrator(
            clock_fn=None,
            dry_run=False,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        self.assertEqual(orch.execution_mode, "PRODUCTION")
        self.assertFalse(orch.is_simulated)

        # Real clock returns current UTC / IST time
        now_dt = orch.current_time_ist()
        self.assertEqual(now_dt.tzinfo, IST)

        # Bounded UTC window check (+/- 5.0 seconds from actual system time)
        system_utc = datetime.now(timezone.utc)
        diff_seconds = abs((now_dt.astimezone(timezone.utc) - system_utc).total_seconds())
        self.assertLess(diff_seconds, 5.0)

    def test_injected_clock_explicitly_tagged_as_simulated_test(self) -> None:
        """Injected test clock is tagged as SIMULATED_TEST with is_simulated=True and real wall-clock provenance."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        self.assertEqual(orch.execution_mode, "SIMULATED_TEST")
        self.assertTrue(orch.is_simulated)

        stage = orch.step()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)
        job = orch.job_history[0]
        self.assertEqual(job.execution_mode, "SIMULATED_TEST")
        self.assertTrue(job.is_simulated)
        self.assertTrue(bool(job.wall_clock_time))

        # Wall clock is recent system UTC
        wall_dt = datetime.fromisoformat(job.wall_clock_time)
        diff_seconds = abs((datetime.now(timezone.utc) - wall_dt).total_seconds())
        self.assertLess(diff_seconds, 10.0)

    def test_dashboard_cannot_present_simulated_job_as_production(self) -> None:
        """Authoritative dashboard strictly preserves provenance and flags simulated runs."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch.step()

        dash = _build_authoritative_night_research(
            sim_dt.isoformat(),
            jobs_path=self.state_dir / "lifecycle_jobs.jsonl",
        )
        self.assertEqual(dash["execution_mode"], "SIMULATED_TEST")
        self.assertTrue(dash["is_simulated"])
        self.assertNotEqual(dash["execution_mode"], "PRODUCTION")

    # =========================================================================
    # 2. Idempotency and Recovery Scenarios (Isolated Storage)
    # =========================================================================

    def test_scenario_1_first_scheduled_execution_creates_one_job(self) -> None:
        """Scenario 1: First scheduled execution creates exactly one job."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch.step()
        self.assertEqual(len(orch.job_history), 1)
        self.assertEqual(orch.job_history[0].stage, "NIGHT_RESEARCH")

    def test_scenario_2_repeated_invocation_does_not_duplicate_completed_job(self) -> None:
        """Scenario 2: Repeated invocations for the same session date do not duplicate completed job."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch.step()
        orch.step()
        orch.step()
        self.assertEqual(len(orch.job_history), 1)

    def test_scenario_3_process_restart_preserves_and_reconstructs_job_state(self) -> None:
        """Scenario 3: Process restart preserves and correctly reconstructs job state."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch1 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch1.step()
        run_id = orch1.job_history[0].run_id

        # Restart fresh instance pointing to same storage
        orch2 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        self.assertEqual(len(orch2.job_history), 1)
        reconstructed = orch2.job_history[0]
        self.assertEqual(reconstructed.run_id, run_id)
        self.assertEqual(reconstructed.stage, "NIGHT_RESEARCH")
        self.assertEqual(reconstructed.outcome, "SUCCESS")
        self.assertEqual(reconstructed.execution_mode, "SIMULATED_TEST")
        self.assertTrue(reconstructed.is_simulated)

    def test_scenario_4_missing_experiment_artifact_triggers_safe_recovery_and_validates_replacement(self) -> None:
        """Scenario 4: Missing artifact is never reported as success, triggers rerun, and validates replacement."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch1 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch1.step()
        job1 = orch1.job_history[0]
        success_exps = [e for e in job1.experiments if e.outcome == "SUCCESS" and e.artifact_path]
        self.assertGreater(len(success_exps), 0)

        # Remove an artifact file to simulate missing file
        art_path = Path(success_exps[0].artifact_path)
        self.assertTrue(art_path.exists())
        art_path.unlink()
        self.assertFalse(art_path.exists())

        # 1. Missing artifact must NEVER be reported as completed success
        self.assertFalse(orch1._is_job_completed(job1.job_name))

        # 2. Restart orchestrator and invoke normal lifecycle/scheduler path
        orch2 = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        self.assertFalse(orch2._is_job_completed(job1.job_name))

        # Invoke normal lifecycle step: must safely rerun and generate replacement artifact
        stage = orch2.step()
        self.assertEqual(stage, LifecycleStage.NIGHT_RESEARCH)

        # 3. Verify replacement artifact exists on disk and is cryptographically verified
        job2 = orch2.job_history[-1]
        self.assertEqual(job2.outcome, "SUCCESS")
        self.assertTrue(art_path.exists())
        new_sha = hashlib.sha256(art_path.read_bytes()).hexdigest()
        self.assertEqual(job2.experiments[0].artifact_sha256, new_sha)

        # 4. Now the job is verified completed
        self.assertTrue(orch2._is_job_completed(job1.job_name))

    def test_scenario_5_corrupted_artifact_fails_reconciliation_and_degrades_dashboard(self) -> None:
        """Scenario 5: Corrupted artifact fails SHA-256 reconciliation and authoritative dashboard marks DEGRADED."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        orch.step()
        job = orch.job_history[0]
        success_exps = [e for e in job.experiments if e.outcome == "SUCCESS" and e.artifact_path]
        self.assertGreater(len(success_exps), 0)

        art_path = Path(success_exps[0].artifact_path)
        art_backup = art_path.read_text(encoding="utf-8")

        # Corrupt file content
        art_path.write_text('{"tampered": "corrupted_content"}', encoding="utf-8")
        try:
            # 1. Orchestrator reconciliation fails
            self.assertFalse(orch._is_job_completed(job.job_name))

            # 2. Authoritative dashboard reports DEGRADED and flags integrity failure
            dash = _build_authoritative_night_research(
                sim_dt.isoformat(),
                jobs_path=self.state_dir / "lifecycle_jobs.jsonl",
            )
            self.assertEqual(dash["status"], "DEGRADED")
            self.assertIn("Artifact SHA-256 mismatch", dash["last_failure_reason"])

            # 3. Corrupted hypothesis is never reported as valid or accepted
            corrupted_h = next(h for h in dash["hypotheses"] if h["hypothesis_id"] == success_exps[0].hypothesis_id)
            self.assertIsNone(corrupted_h["artifact_sha256"])
            self.assertEqual(corrupted_h["status"], "NOT_RUN")
        finally:
            art_path.write_text(art_backup, encoding="utf-8")

    def test_scenario_6_partial_experiment_failure_produces_correct_aggregate_outcome(self) -> None:
        """Scenario 6: Partial failure results in DEGRADED aggregate outcome without masking failures."""
        from unittest.mock import patch

        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )

        orig_run = ExperimentRunner.run_experiment

        def mock_failing_vwap(runner, hyp_id, **kwargs):
            if "VWAP" in hyp_id:
                raise ValueError("VWAP calculation exception")
            return orig_run(runner, hyp_id, **kwargs)

        with patch.object(ExperimentRunner, "run_experiment", side_effect=mock_failing_vwap, autospec=True):
            orch.step()

        job = orch.job_history[0]
        self.assertEqual(job.outcome, "DEGRADED")
        outcomes = {e.hypothesis_id: e.outcome for e in job.experiments}
        self.assertEqual(outcomes["HYP-2026-VWAP-SLOPE"], "FAILED")
        self.assertEqual(outcomes["HYP-2026-MOMENTUM-V1"], "SUCCESS")

    def test_scenario_7a_concurrent_threads_prevent_conflicting_completed_jobs(self) -> None:
        """Scenario 7A: Concurrent step calls in multiple threads record exactly one completed job."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(orch.step) for _ in range(4)]
            for f in concurrent.futures.as_completed(futures):
                stage = f.result()
                self.assertIn(stage, (LifecycleStage.NIGHT_RESEARCH, LifecycleStage.DEGRADED))

        # Exactly 1 completed job in history
        completed_jobs = [j for j in orch.job_history if j.outcome == "SUCCESS"]
        self.assertEqual(len(completed_jobs), 1)

    def test_scenario_7b_cross_process_concurrency_file_lock_coordination(self) -> None:
        """Scenario 7B: Separate processes running concurrently coordinate via file lock without duplicate completed jobs."""
        sim_dt = datetime(2026, 10, 11, 21, 30, tzinfo=IST)
        sim_iso = sim_dt.isoformat()

        with concurrent.futures.ProcessPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(_worker_run_orchestrator, str(self.state_dir), str(self.repo_root), sim_iso)
            f2 = pool.submit(_worker_run_orchestrator, str(self.state_dir), str(self.repo_root), sim_iso)
            res1 = f1.result()
            res2 = f2.result()

        # Both processes finished safely
        self.assertIn(res1["stage"], ("NIGHT_RESEARCH", "DEGRADED"))
        self.assertIn(res2["stage"], ("NIGHT_RESEARCH", "DEGRADED"))

        # Inspect persisted jobs file
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        lines = [json.loads(line) for line in jobs_file.read_text(encoding="utf-8").splitlines() if line.strip()]

        # Exactly one completed SUCCESS job recorded
        success_jobs = [j for j in lines if j.get("outcome") == "SUCCESS"]
        self.assertEqual(len(success_jobs), 1)

        # No duplicate run IDs
        run_ids = [j["run_id"] for j in lines]
        self.assertEqual(len(run_ids), len(set(run_ids)))

    def test_scenario_8_interrupted_write_recovered_and_subsequent_writes_do_not_mask_corruption(self) -> None:
        """Scenario 8: A truncated record without trailing newline is reported as degraded, and subsequent writes preserve it cleanly."""
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        valid_record = {
            "run_id": "RUN-VALID-001",
            "job_name": "NIGHT_RESEARCH_2026-10-11",
            "stage": "NIGHT_RESEARCH",
            "session_date": "2026-10-11",
            "start_time": "2026-10-11T21:30:00+05:30",
            "end_time": "2026-10-11T21:30:00+05:30",
            "wall_clock_time": "2026-10-11T16:00:00Z",
            "execution_mode": "SIMULATED_TEST",
            "is_simulated": True,
            "input_versions": {},
            "outcome": "SUCCESS",
            "failure_reason": None,
            "retries_used": 0,
            "experiments": [],
        }
        with open(jobs_file, "w", encoding="utf-8") as f:
            f.write(json.dumps(valid_record) + "\n")
            f.write('{"run_id": "RUN-CORRUPT", "job_name": ')  # Truncated without newline

        orch1 = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        # Exactly one valid job loaded
        self.assertEqual(len(orch1.job_history), 1)
        self.assertEqual(orch1.job_history[0].run_id, "RUN-VALID-001")
        self.assertTrue(any("Corrupted or partial job record" in r for r in orch1.degraded_reasons))

        # Now write a second valid record
        orch1._record_job(
            run_id="RUN-VALID-002",
            job_name="NIGHT_RESEARCH_2026-10-12",
            stage="NIGHT_RESEARCH",
            session_date="2026-10-12",
            start_time="2026-10-12T21:30:00+05:30",
            end_time="2026-10-12T21:30:00+05:30",
            input_versions={},
            outcome="SUCCESS",
        )

        # Inspect the file content: corrupted line was not merged/masked
        content_lines = jobs_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(content_lines), 3)
        self.assertTrue(content_lines[1].startswith('{"run_id": "RUN-CORRUPT"'))
        rec2_parsed = json.loads(content_lines[2])
        self.assertEqual(rec2_parsed["run_id"], "RUN-VALID-002")

        # A restarted orchestrator loads both valid records and still detects the corruption
        orch2 = MaahiLifecycleOrchestrator(
            dry_run=True,
            state_dir=self.state_dir,
            repo_root=self.repo_root,
        )
        self.assertEqual(len(orch2.job_history), 2)
        self.assertEqual(orch2.job_history[1].run_id, "RUN-VALID-002")
        self.assertTrue(any("Corrupted or partial job record" in r for r in orch2.degraded_reasons))

    # =========================================================================
    # 3. Governance and Rejection Semantics
    # =========================================================================

    def test_governance_rejection_of_unapproved_candidate(self) -> None:
        """Candidate with strong metrics but lacking human approval reference is never ACCEPTED."""
        hyp = HypothesisSpec(
            hypothesis_id="HYP-UNAPPROVED-01",
            research_question="Unapproved candidate evaluation",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-candidate-unapproved",
            test_design="WALK_FORWARD",
            dataset_version="phase9-real-20260930T040535Z",
            evaluation_period=("2026-06-29", "2026-09-11"),
            acceptance_thresholds={"min_win_rate": 0.50},
            failure_criterion="Reject if win_rate < 0.50",
            status=HypothesisStatus.ACCEPTED,  # Attempting to declare accepted
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        # Without candidate_record approval_reference
        status = resolve_authoritative_hypothesis_status(hyp, artifact_exists=True)
        self.assertEqual(status, "REVIEW_REQUIRED")


if __name__ == "__main__":
    unittest.main()
