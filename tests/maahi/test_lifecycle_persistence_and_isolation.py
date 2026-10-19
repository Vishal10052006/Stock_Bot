"""M20.6 / V1.11.3 — Lifecycle Persistence & Simulated-State Isolation Test Suite.

Verifies:
1. Simulated and test orchestrators default to an isolated state directory and never contaminate production state.
2. Explicitly supplied state_dir is strictly preserved for both simulated and production modes without redirection.
3. Repeated persistence of the same run ID is idempotent under process-safe locking, even when runtime metadata differs.
4. Multiprocessing concurrent cooperating writers test with actual file locking.
5. Legitimate state transitions (RUNNING -> SUCCESS) are appended to the journal.
6. Terminal-state regression (terminal -> RUNNING) is rejected and diagnosed.
7. Conflicting terminal outcomes (SUCCESS -> FAILED) are rejected and diagnosed.
8. Historical duplicate run IDs in JSONL are detected and surfaced as explicit degraded diagnostics without rewriting history.
9. Lifecycle stage (e.g. PRE_OPEN, ACTIVE_MARKET) remains strictly separate from job outcomes (e.g. SUCCESS), with verified ordering semantics.
10. Storage errors during _load_state surface actionable diagnostics with credential redaction.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import multiprocessing as mp
import os
from pathlib import Path
import tempfile
import time
from typing import Any
import unittest
from zoneinfo import ZoneInfo

from maahi.lifecycle import (
    JobRecord,
    LifecycleStage,
    MaahiLifecycleOrchestrator,
    canonical_job_dict,
)
from market.data.historical.nse_calendar import NSETradingCalendar

IST = ZoneInfo("Asia/Kolkata")


def _concurrent_writer_worker(state_dir_str: str, record_dict: dict[str, Any], count: int) -> None:
    """Multiprocessing worker that repeatedly attempts to persist a record under actual file locks."""
    state_dir = Path(state_dir_str)
    orch = MaahiLifecycleOrchestrator(
        dry_run=True,
        state_dir=state_dir,
    )
    rec = JobRecord.from_dict(record_dict)
    for _ in range(count):
        orch._append_persisted_job(rec)


class TestLifecyclePersistenceAndIsolation(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_dir = Path(self.temp_dir.name) / "lifecycle"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.repo_root = Path(self.temp_dir.name) / "repo"
        self.repo_root.mkdir(parents=True, exist_ok=True)
        self.calendar = NSETradingCalendar()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # Task B: Simulated-State Isolation
    # =========================================================================

    def test_simulated_orchestrator_uses_isolated_state_by_default(self) -> None:
        """Simulated orchestrators (injected clock or SIMULATED_TEST) use isolated state directory by default."""
        sim_dt = datetime(2026, 10, 14, 9, 0, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=None,  # Default configuration
        )
        self.assertTrue(orch.is_simulated)
        self.assertEqual(orch.execution_mode, "SIMULATED_TEST")

        # Must NOT point to production runtime state
        prod_dir = self.repo_root / ".stock_bot_runtime" / "lifecycle"
        self.assertNotEqual(orch.state_dir, prod_dir)
        self.assertEqual(orch.state_dir, self.repo_root / ".stock_bot_runtime" / "simulated_lifecycle")

        # Stepping the orchestrator writes to the isolated simulated directory, NOT production
        orch.step()
        sim_jobs_file = orch.state_dir / "lifecycle_jobs.jsonl"
        prod_jobs_file = prod_dir / "lifecycle_jobs.jsonl"

        self.assertTrue(sim_jobs_file.exists())
        self.assertFalse(prod_jobs_file.exists())

    def test_explicitly_supplied_state_dir_is_strictly_preserved(self) -> None:
        """An explicitly passed state_dir is strictly preserved without silent redirection."""
        custom_dir = self.repo_root / ".stock_bot_runtime" / "custom_test_dir"
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            clock_fn=lambda: datetime(2026, 10, 14, 9, 0, tzinfo=IST),
            dry_run=True,
            state_dir=custom_dir,
        )
        self.assertEqual(orch.state_dir, custom_dir)
        self.assertTrue(custom_dir.exists())

    def test_production_orchestrator_defaults_to_production_lifecycle_dir(self) -> None:
        """Production orchestrators default to .stock_bot_runtime/lifecycle when state_dir is None."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            clock_fn=None,
            dry_run=False,
            state_dir=None,
        )
        self.assertFalse(orch.is_simulated)
        self.assertEqual(orch.execution_mode, "PRODUCTION")
        self.assertEqual(orch.state_dir, self.repo_root / ".stock_bot_runtime" / "lifecycle")

    # =========================================================================
    # Task C: Persisted Run-ID Idempotency & Canonical Comparison
    # =========================================================================

    def test_persisted_run_id_idempotency_under_process_lock(self) -> None:
        """Repeated persistence of the same run ID and outcome is idempotent and does not duplicate JSONL lines."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"

        run_id = "RUN-IDEMPOTENT-001"
        # First persistence
        orch._record_job(
            run_id=run_id,
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        lines_1 = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines_1), 1)

        # Repeated persistence of the exact same run_id and outcome
        orch._record_job(
            run_id=run_id,
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        lines_2 = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines_2), 1, "Repeated persistence of identical run_id must not append duplicate line")
        self.assertEqual(len(orch.job_history), 1)

    def test_identical_duplicate_writes_with_differing_runtime_metadata(self) -> None:
        """Canonically identical records with differing wall_clock_time or process_id are treated as idempotent."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        run_id = "RUN-CANONICAL-001"

        rec1 = JobRecord(
            run_id=run_id,
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            wall_clock_time="2026-10-14T03:30:00.123456Z",
            execution_mode="DRY_RUN",
            is_simulated=False,
            input_versions={"model": "v1"},
            outcome="SUCCESS",
            failure_reason=None,
            retries_used=0,
            duration_ms=100.5,
            heartbeat_time="2026-10-14T09:00:01+05:30",
            attempt=1,
            process_id=1111,
        )
        orch._append_persisted_job(rec1)
        self.assertEqual(len(jobs_file.read_text().splitlines()), 1)

        # rec2 has the same canonical fields, but different wall_clock_time, process_id, duration_ms
        rec2 = JobRecord(
            run_id=run_id,
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            wall_clock_time="2026-10-14T03:35:00.999999Z",  # Different wall clock
            execution_mode="DRY_RUN",
            is_simulated=False,
            input_versions={"model": "v1"},
            outcome="SUCCESS",
            failure_reason=None,
            retries_used=0,
            duration_ms=105.2,  # Different duration
            heartbeat_time="2026-10-14T09:05:00+05:30",  # Different heartbeat
            attempt=1,
            process_id=2222,  # Different PID
        )
        self.assertEqual(canonical_job_dict(rec1), canonical_job_dict(rec2))
        orch._append_persisted_job(rec2)

        lines = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, "Canonically identical record must not append duplicate line")

    def test_multiprocessing_concurrent_cooperating_writers(self) -> None:
        """Two concurrent processes repeatedly attempting to persist the same canonical record result in exactly 1 line."""
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        run_id = "RUN-MULTIPROCESS-001"
        rec = JobRecord(
            run_id=run_id,
            job_name="NIGHT_RESEARCH_2026-10-14",
            stage="NIGHT_RESEARCH",
            session_date="2026-10-14",
            start_time="2026-10-14T21:30:00+05:30",
            end_time="2026-10-14T21:30:05+05:30",
            wall_clock_time="2026-10-14T16:00:00Z",
            execution_mode="SIMULATED_TEST",
            is_simulated=True,
            input_versions={"research_engine": "phase7"},
            outcome="SUCCESS",
            failure_reason=None,
            retries_used=0,
        )
        rec_dict = rec.to_dict()

        # Start two worker processes that concurrently attempt 20 writes each
        ctx = mp.get_context("spawn")
        p1 = ctx.Process(target=_concurrent_writer_worker, args=(str(self.state_dir), rec_dict, 20))
        p2 = ctx.Process(target=_concurrent_writer_worker, args=(str(self.state_dir), rec_dict, 20))

        p1.start()
        p2.start()
        p1.join(timeout=10.0)
        p2.join(timeout=10.0)

        self.assertEqual(p1.exitcode, 0)
        self.assertEqual(p2.exitcode, 0)

        lines = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 1, "Concurrent writes of identical record must result in exactly 1 line")

    # =========================================================================
    # Task C: Legitimate State Transitions & Regression Rejection
    # =========================================================================

    def test_legitimate_state_transition_preserves_progression(self) -> None:
        """Transition from RUNNING to SUCCESS under the same run_id is preserved, but repeated SUCCESS is idempotent."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"

        run_id = "RUN-ACTIVE-TRANSITION-001"
        rec_running = JobRecord(
            run_id=run_id,
            job_name="ACTIVE_MARKET_2026-10-14",
            stage="ACTIVE_MARKET",
            session_date="2026-10-14",
            start_time="2026-10-14T09:15:00+05:30",
            end_time="",
            input_versions={},
            outcome="RUNNING",
        )
        orch._append_persisted_job(rec_running)

        lines = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)

        rec_final = JobRecord(
            run_id=run_id,
            job_name="ACTIVE_MARKET_2026-10-14",
            stage="ACTIVE_MARKET",
            session_date="2026-10-14",
            start_time="2026-10-14T09:15:00+05:30",
            end_time="2026-10-14T15:30:00+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        orch._append_persisted_job(rec_final)

        lines_after_finish = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines_after_finish), 2, "RUNNING -> SUCCESS status transition must be appended")

        # Repeated call with final SUCCESS must be idempotent
        orch._append_persisted_job(rec_final)
        lines_repeated = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines_repeated), 2, "Repeated final record must not append a duplicate line")

    def test_terminal_state_regression_rejected_and_diagnosed(self) -> None:
        """A completed job cannot regress to RUNNING; attempting to regress raises ValueError and records diagnostic."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        run_id = "RUN-REGRESSION-001"

        rec_success = JobRecord(
            run_id=run_id,
            job_name="ACTIVE_MARKET_2026-10-14",
            stage="ACTIVE_MARKET",
            session_date="2026-10-14",
            start_time="2026-10-14T09:15:00+05:30",
            end_time="2026-10-14T15:30:00+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        orch._append_persisted_job(rec_success)

        # Attempt to regress back to RUNNING
        rec_running = JobRecord(
            run_id=run_id,
            job_name="ACTIVE_MARKET_2026-10-14",
            stage="ACTIVE_MARKET",
            session_date="2026-10-14",
            start_time="2026-10-14T09:15:00+05:30",
            end_time="",
            input_versions={},
            outcome="RUNNING",
        )
        with self.assertRaises(ValueError) as ctx:
            orch._append_persisted_job(rec_running)

        self.assertIn("Invalid state regression", str(ctx.exception))
        self.assertTrue(any("Invalid state regression" in r for r in orch.degraded_reasons))

        # Ensure journal was not corrupted or appended to
        lines = [l.strip() for l in jobs_file.read_text().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["outcome"], "SUCCESS")

    def test_conflicting_terminal_outcomes_rejected_and_diagnosed(self) -> None:
        """Conflicting terminal outcomes for the same run_id raise ValueError and record diagnostic."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        run_id = "RUN-CONFLICT-001"

        rec_success = JobRecord(
            run_id=run_id,
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        orch._append_persisted_job(rec_success)

        # Attempt conflicting FAILED outcome
        rec_failed = JobRecord(
            run_id=run_id,
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            input_versions={},
            outcome="FAILED",
            failure_reason="Simulated conflict",
        )
        with self.assertRaises(ValueError) as ctx:
            orch._append_persisted_job(rec_failed)

        self.assertIn("Conflicting terminal outcome", str(ctx.exception))
        self.assertTrue(any("Conflicting terminal outcome" in r for r in orch.degraded_reasons))

        lines = [l.strip() for l in jobs_file.read_text().splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)

    # =========================================================================
    # Task C: Historical Duplicate & Anomaly Detection on Disk Load
    # =========================================================================

    def test_duplicate_run_id_detection_surfaces_degraded_diagnostic(self) -> None:
        """Historical duplicate records in JSONL are detected and surface explicit degraded diagnostics without rewriting history."""
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        duplicate_run_id = "RUN-NIGHT_RESEARCH-DBB46E408D"
        record_template = {
            "run_id": duplicate_run_id,
            "job_name": "NIGHT_RESEARCH_2026-10-18",
            "stage": "NIGHT_RESEARCH",
            "session_date": "2026-10-18",
            "start_time": "2026-10-18T21:30:00+05:30",
            "end_time": "2026-10-18T21:30:00+05:30",
            "wall_clock_time": "2026-10-14T07:21:06Z",
            "execution_mode": "SIMULATED_TEST",
            "is_simulated": True,
            "input_versions": {},
            "outcome": "SUCCESS",
            "failure_reason": None,
            "retries_used": 0,
            "experiments": [],
        }

        # Write 3 duplicate records to simulate the historical file
        with open(jobs_file, "w", encoding="utf-8") as f:
            for _ in range(3):
                f.write(json.dumps(record_template) + "\n")

        # Load orchestrator pointing to this state directory
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )

        # In-memory history deduplicates by run_id
        self.assertEqual(len(orch.job_history), 1)

        # Degraded diagnostic must explicitly report the duplicate run_id
        self.assertTrue(
            any(f"Duplicate persisted job record encountered for run_id '{duplicate_run_id}'" in r for r in orch.degraded_reasons),
            f"Expected duplicate diagnostic in degraded_reasons: {orch.degraded_reasons}",
        )

        # Historical file MUST NOT be rewritten or truncated
        lines_on_disk = [l.strip() for l in jobs_file.read_text(encoding="utf-8").splitlines() if l.strip()]
        self.assertEqual(len(lines_on_disk), 3, "Historical records must not be deleted or rewritten")

    def test_load_state_detects_historical_regression_and_conflicts(self) -> None:
        """Historical regressions or conflicting outcomes in legacy files are diagnosed on load without crashing."""
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        with open(jobs_file, "w", encoding="utf-8") as f:
            # 1. Terminal followed by RUNNING
            f.write(json.dumps({
                "run_id": "RUN-HIST-REGRESS",
                "job_name": "ACTIVE_MARKET_2026-10-14",
                "stage": "ACTIVE_MARKET",
                "session_date": "2026-10-14",
                "outcome": "SUCCESS",
            }) + "\n")
            f.write(json.dumps({
                "run_id": "RUN-HIST-REGRESS",
                "job_name": "ACTIVE_MARKET_2026-10-14",
                "stage": "ACTIVE_MARKET",
                "session_date": "2026-10-14",
                "outcome": "RUNNING",
            }) + "\n")
            # 2. Conflicting terminal outcomes
            f.write(json.dumps({
                "run_id": "RUN-HIST-CONFLICT",
                "job_name": "PRE_OPEN_2026-10-14",
                "stage": "PRE_OPEN",
                "session_date": "2026-10-14",
                "outcome": "SUCCESS",
            }) + "\n")
            f.write(json.dumps({
                "run_id": "RUN-HIST-CONFLICT",
                "job_name": "PRE_OPEN_2026-10-14",
                "stage": "PRE_OPEN",
                "session_date": "2026-10-14",
                "outcome": "FAILED",
            }) + "\n")

        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )

        self.assertTrue(any("Invalid state regression encountered for run_id 'RUN-HIST-REGRESS'" in r for r in orch.degraded_reasons))
        self.assertTrue(any("Conflicting terminal outcome encountered for run_id 'RUN-HIST-CONFLICT'" in r for r in orch.degraded_reasons))

    # =========================================================================
    # Task D: Lifecycle Status Semantics & Ordering
    # =========================================================================

    def test_lifecycle_stage_separate_from_last_job_outcome(self) -> None:
        """Current lifecycle stage (e.g. PRE_OPEN) is strictly separate from the last job's outcome (e.g. SUCCESS)."""
        sim_dt = datetime(2026, 10, 14, 9, 0, tzinfo=IST)
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            clock_fn=lambda: sim_dt,
            dry_run=True,
            state_dir=self.state_dir,
        )

        stage = orch.step()
        # Stage must be PRE_OPEN (an active stage), NOT "SUCCESS"
        self.assertEqual(stage, LifecycleStage.PRE_OPEN)
        self.assertEqual(orch.stage, LifecycleStage.PRE_OPEN)
        self.assertIsInstance(orch.stage, LifecycleStage)

        # The last job's outcome is SUCCESS
        self.assertEqual(orch.last_job_outcome, "SUCCESS")
        self.assertEqual(len(orch.job_history), 1)
        self.assertEqual(orch.job_history[0].outcome, "SUCCESS")

        # In health_report, stage and last_job_outcome are separate distinct fields
        health = orch.health_report()
        self.assertEqual(health["stage"], "PRE_OPEN")
        self.assertEqual(health["last_job_outcome"], "SUCCESS")
        self.assertNotEqual(health["stage"], health["last_job_outcome"])

    def test_last_job_outcome_ordering_semantics(self) -> None:
        """last_job_outcome reflects the most recently recorded job in job_history chronological order."""
        orch = MaahiLifecycleOrchestrator(
            repo_root=self.repo_root,
            dry_run=True,
            state_dir=self.state_dir,
        )
        self.assertIsNone(orch.last_job_outcome, "Empty job history must yield None for last_job_outcome")

        # First job: SUCCESS
        orch._record_job(
            run_id="RUN-SEQ-001",
            job_name="PRE_OPEN_2026-10-14",
            stage="PRE_OPEN",
            session_date="2026-10-14",
            start_time="2026-10-14T09:00:00+05:30",
            end_time="2026-10-14T09:00:01+05:30",
            input_versions={},
            outcome="SUCCESS",
        )
        self.assertEqual(orch.last_job_outcome, "SUCCESS")

        # Second job: FAILED
        orch._record_job(
            run_id="RUN-SEQ-002",
            job_name="MARKET_CLOSE_2026-10-14",
            stage="MARKET_CLOSE",
            session_date="2026-10-14",
            start_time="2026-10-14T15:30:00+05:30",
            end_time="2026-10-14T15:30:05+05:30",
            input_versions={},
            outcome="FAILED",
            failure_reason="Simulated close failure",
        )
        # Outcome must reflect the most recent job, NOT the first
        self.assertEqual(orch.last_job_outcome, "FAILED")
        self.assertEqual(len(orch.job_history), 2)
        self.assertEqual(orch.job_history[0].outcome, "SUCCESS")
        self.assertEqual(orch.job_history[1].outcome, "FAILED")

    # =========================================================================
    # Task E: Persistence Error Handling & Secret Redaction
    # =========================================================================

    def test_load_state_surfaces_storage_errors_with_secret_redaction(self) -> None:
        """Storage failures during _load_state are not swallowed and secrets are redacted."""
        secret_token = "upstox_super_secret_token_12345"
        os.environ["UPSTOX_ACCESS_TOKEN"] = secret_token

        try:
            state_file = self.state_dir / "lifecycle_state.json"
            # Write invalid JSON that includes the secret token in the content
            state_file.write_text(f'{{"stage": "PRE_OPEN", "token": "{secret_token}", INVALID_JSON}}', encoding="utf-8")

            orch = MaahiLifecycleOrchestrator(
                repo_root=self.repo_root,
                dry_run=True,
                state_dir=self.state_dir,
            )

            # Diagnostic must be surfaced, not silently swallowed
            self.assertTrue(len(orch.degraded_reasons) >= 1)
            self.assertTrue(any("Storage error reading lifecycle_state.json" in r for r in orch.degraded_reasons))

            # Secret MUST NOT appear in degraded_reasons
            for reason in orch.degraded_reasons:
                self.assertNotIn(secret_token, reason)
        finally:
            os.environ.pop("UPSTOX_ACCESS_TOKEN", None)


if __name__ == "__main__":
    unittest.main()
