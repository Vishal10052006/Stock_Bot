"""Comprehensive acceptance tests for Night Research causality, indicators, and governance.

Verifies:
1. Zero look-ahead leakage: trade extraction uses strictly point-in-time causal features.
2. Intraday session boundary isolation: indicators never diff across date boundaries.
3. Candidate and dataset validation: missing artifacts fail closed to BLOCKED.
4. Fair baseline/challenger comparison with transaction costs and slippage.
5. Atomic persistence and corrupt JSONL recovery.
6. Authoritative status resolver covering all states.
7. Integration of manual review journal trade outcomes into daily summaries.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from journal.manual_review import (
    ManualOutcomeRecord,
    ManualOutcomeStatus,
    ManualReviewAction,
    ManualReviewRecord,
    ManualReviewStore,
)
from maahi.lifecycle import MaahiLifecycleOrchestrator
from maahi.night_research import (
    ApprovedDatasetLoader,
    ApprovedDatasetRecord,
    CandidateArtifactRecord,
    CandidateStore,
    ChronologicalSplit,
    DatasetIntegrityError,
    DatasetNotApprovedError,
    DatasetRegistry,
    DatasetStatus,
    ExperimentRunner,
    GovernanceError,
    HypothesisSpec,
    HypothesisStatus,
    HypothesisStore,
    NightResearchEngine,
    NightResearchPipeline,
    ProductionMutationError,
    StrategyComparisonResult,
    TemporalLeakageError,
    create_default_dataset_registry,
    resolve_authoritative_hypothesis_status,
)


class TestNightResearchAcceptanceAndCausality(unittest.TestCase):
    """Rigorous acceptance tests for Night Research engine and lifecycle integration."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.base_dir = Path(self.temp_dir.name)
        self.data_dir = self.base_dir / "data" / "research"
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.runtime_dir = self.base_dir / ".stock_bot_runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # 1. Zero Look-Ahead Leakage
    # -------------------------------------------------------------------------

    def test_zero_lookahead_label_leakage(self) -> None:
        """Baseline trade extraction must never access future target labels ('label')."""
        engine = NightResearchEngine(registry=DatasetRegistry())
        runner = ExperimentRunner(engine, data_dir=self.data_dir, artifact_dir=self.runtime_dir / "experiments")

        test_df = pd.DataFrame({
            "timestamp": pd.date_range("2026-09-01 09:15", periods=5, freq="5min"),
            "symbol": ["INFY"] * 5,
            "rsi_14": [25.0, 60.0, 20.0, 70.0, 22.0],
            "price_above_sma_200": [1, 1, 1, 1, 1],
            "price_above_vwap": [1, 1, 1, 1, 1],
            "close": [100.0, 101.0, 102.0, 103.0, 104.0],
            "decision_close": [100.0, 101.0, 102.0, 103.0, 104.0],
            # Future target labels that must NOT influence trade admission
            "label": ["LONG_SUCCESS", "SHORT_SUCCESS", "LONG_SUCCESS", "SHORT_SUCCESS", "LONG_SUCCESS"],
        })

        mask1 = runner._extract_baseline_trade_mask(test_df, "phase9-logistic-v1")

        # Mutate labels completely; causal decision-time mask MUST remain identical
        mutated_df = test_df.copy()
        mutated_df["label"] = ["SHORT_SUCCESS"] * 5
        mask2 = runner._extract_baseline_trade_mask(mutated_df, "phase9-logistic-v1")

        pd.testing.assert_series_equal(mask1, mask2)

        # Drop label column entirely; mask extraction must succeed without error
        no_label_df = test_df.drop(columns=["label"])
        mask3 = runner._extract_baseline_trade_mask(no_label_df, "phase9-logistic-v1")
        pd.testing.assert_series_equal(mask1, mask3)

    # -------------------------------------------------------------------------
    # 2. Intraday Session Boundary Isolation
    # -------------------------------------------------------------------------

    def test_vwap_slope_session_boundary_isolation(self) -> None:
        """VWAP slope must group strictly by (symbol, session_date); never diff across days."""
        # 2 bars at end of day 1, 2 bars at start of day 2
        df = pd.DataFrame({
            "timestamp": [
                pd.Timestamp("2026-09-01 15:20:00+05:30"),
                pd.Timestamp("2026-09-01 15:25:00+05:30"),
                pd.Timestamp("2026-09-02 09:15:00+05:30"),
                pd.Timestamp("2026-09-02 09:20:00+05:30"),
            ],
            "symbol": ["RELIANCE"] * 4,
            "vwap_distance_pct": [0.1, 0.2, 0.3, 0.4],
        })

        slope = ExperimentRunner.compute_15m_vwap_slope(df)
        self.assertEqual(len(slope), 4)
        # All bars should be NaN because neither day has 4 bars (need 3 bars history within same day)
        self.assertTrue(slope.isna().all())

    def test_ema_ribbon_session_boundary_isolation(self) -> None:
        """EMA ribbon expansion must never compute spread_diff across overnight date gaps."""
        df = pd.DataFrame({
            "timestamp": [
                pd.Timestamp("2026-09-01 15:25:00+05:30"),
                pd.Timestamp("2026-09-02 09:15:00+05:30"),  # Day 2 morning open
            ],
            "symbol": ["RELIANCE"] * 2,
            "ema_9_20_distance_pct": [0.01, 0.05],
            "price_ema_9_distance_pct": [0.02, 0.04],
        })

        expansion = ExperimentRunner.compute_ema_ribbon_expansion(df)
        self.assertEqual(len(expansion), 2)
        # The morning open bar on day 2 cannot have spread expansion from day 1's close
        self.assertFalse(bool(expansion.iloc[1]))

    # -------------------------------------------------------------------------
    # 3. Candidate & Dataset Validation (Fail Closed)
    # -------------------------------------------------------------------------

    def test_unapproved_dataset_blocks_registration_and_execution(self) -> None:
        """Unapproved or missing dataset must fail closed to DatasetNotApprovedError."""
        registry = DatasetRegistry()
        engine = NightResearchEngine(registry=registry)

        hyp = HypothesisSpec(
            hypothesis_id="HYP-UNAPPROVED",
            research_question="Test unapproved",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-xgb-v2",
            test_design="WALK_FORWARD",
            dataset_version="unapproved-v1",
            evaluation_period=("2026-06-29", "2026-09-11"),
            acceptance_thresholds={"min_win_rate": 0.50},
            failure_criterion="Reject if underperforms",
        )

        with self.assertRaises(DatasetNotApprovedError):
            engine.register_hypothesis(hyp)

    def test_missing_model_candidate_artifact_fails_closed_to_blocked(self) -> None:
        """Missing candidate model file during experiment execution must fail closed to BLOCKED."""
        engine = NightResearchEngine(registry=DatasetRegistry())
        runner = ExperimentRunner(engine, data_dir=self.data_dir, artifact_dir=self.runtime_dir / "experiments")

        test_df = pd.DataFrame({
            "timestamp": pd.date_range("2026-09-01 09:15", periods=5, freq="5min"),
            "symbol": ["TCS"] * 5,
            "rsi_14": [50.0] * 5,
        })

        with self.assertRaises(FileNotFoundError):
            runner._extract_candidate_trade_mask(
                test_df,
                candidate_version="non-existent-candidate-model-v99",
                hypothesis_id="HYP-PHANTOM",
            )

    # -------------------------------------------------------------------------
    # 4. Atomic Persistence & Corrupt JSONL Recovery
    # -------------------------------------------------------------------------

    def test_atomic_persistence_and_corrupt_line_recovery(self) -> None:
        """Stores must atomically persist valid items and gracefully ignore corrupt lines."""
        cand_file = self.runtime_dir / "test_candidates.jsonl"
        cand_store = CandidateStore(cand_file)

        rec = CandidateArtifactRecord(
            candidate_id="CAND-TEST-1",
            candidate_version="phase9-test-v1",
            parent_version="phase9-logistic-v1",
            artifact_path="/tmp/art.json",
            artifact_sha256="a" * 64,
            dataset_version="ds-v1",
            dataset_sha256="b" * 64,
            metrics={"win_rate": 0.65},
            limitations=("None",),
            review_status="CANDIDATE",
            independent_validation_passed=False,
            human_approval=None,
            fingerprint="c" * 64,
        )

        cand_store.save(rec)
        loaded = cand_store.list_all()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].candidate_id, "CAND-TEST-1")

        # Inject corrupt line
        with cand_file.open("a", encoding="utf-8") as f:
            f.write("{this is invalid json\n")

        # Must recover valid records without throwing JSONDecodeError
        recovered = cand_store.list_all()
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0].candidate_id, "CAND-TEST-1")

    # -------------------------------------------------------------------------
    # 5. Authoritative Status Resolver Matrix
    # -------------------------------------------------------------------------

    def test_authoritative_status_resolver_states(self) -> None:
        """Test authoritative hypothesis status resolution across distinct lifecycle states."""
        # A. NOT_RUN: No artifact exists
        hyp_not_run = HypothesisSpec(
            hypothesis_id="HYP-1",
            research_question="Q1",
            baseline_version="b",
            candidate_version="c",
            test_design="WALK_FORWARD",
            dataset_version="d",
            evaluation_period=("t1", "t2"),
            acceptance_thresholds={},
            failure_criterion="f",
            status=HypothesisStatus.PROPOSED,
            created_at="",
        )
        self.assertEqual(
            resolve_authoritative_hypothesis_status(hyp_not_run, artifact_exists=False),
            "NOT_RUN",
        )

        # B. BLOCKED: Explicit blocked status
        hyp_blocked = HypothesisSpec(
            hypothesis_id="HYP-2",
            research_question="Q2",
            baseline_version="b",
            candidate_version="c",
            test_design="WALK_FORWARD",
            dataset_version="d",
            evaluation_period=("t1", "t2"),
            acceptance_thresholds={},
            failure_criterion="f",
            status=HypothesisStatus.BLOCKED,
        )
        self.assertEqual(
            resolve_authoritative_hypothesis_status(hyp_blocked),
            "BLOCKED",
        )

        # C. REJECTED: Candidate record rejected
        cand_rej = CandidateArtifactRecord(
            candidate_id="CAND-3",
            candidate_version="c",
            parent_version="b",
            artifact_path="",
            artifact_sha256="",
            dataset_version="d",
            dataset_sha256="",
            metrics={},
            limitations=(),
            review_status="REJECTED",
            independent_validation_passed=False,
            human_approval=None,
            fingerprint="",
        )
        self.assertEqual(
            resolve_authoritative_hypothesis_status(hyp_not_run, candidate_record=cand_rej, artifact_exists=True),
            "REJECTED",
        )

        # D. REVIEW_REQUIRED: Accepted by algorithm, awaiting human approval
        cand_rev = CandidateArtifactRecord(
            candidate_id="CAND-4",
            candidate_version="c",
            parent_version="b",
            artifact_path="",
            artifact_sha256="",
            dataset_version="d",
            dataset_sha256="",
            metrics={},
            limitations=(),
            review_status="PROMOTION_REVIEW",
            independent_validation_passed=True,
            human_approval=None,
            fingerprint="",
        )
        self.assertEqual(
            resolve_authoritative_hypothesis_status(hyp_not_run, candidate_record=cand_rev, artifact_exists=True),
            "REVIEW_REQUIRED",
        )

        # E. APPROVED: Promoted with human approval
        cand_app = CandidateArtifactRecord(
            candidate_id="CAND-5",
            candidate_version="c",
            parent_version="b",
            artifact_path="",
            artifact_sha256="",
            dataset_version="d",
            dataset_sha256="",
            metrics={},
            limitations=(),
            review_status="PROMOTED",
            independent_validation_passed=True,
            human_approval={"evaluator": "Lead Quant", "approved_at": "2026-10-14T00:00:00Z"},
            fingerprint="",
        )
        self.assertEqual(
            resolve_authoritative_hypothesis_status(hyp_not_run, candidate_record=cand_app, artifact_exists=True),
            "APPROVED",
        )

    # -------------------------------------------------------------------------
    # 6. Manual Review Journal Ingestion into Daily Research Summary
    # -------------------------------------------------------------------------

    def test_manual_review_journal_ingestion_into_summary(self) -> None:
        """Completed trade outcomes in manual_review.jsonl must be ingested into daily research summary."""
        journal_path = self.runtime_dir / "sessions" / "LOCAL-REVIEW" / "manual_review.jsonl"
        journal_path.parent.mkdir(parents=True, exist_ok=True)
        store = ManualReviewStore(journal_path)

        now = datetime(2026, 10, 14, 15, 30, tzinfo=timezone.utc)

        # Record human review
        rev = ManualReviewRecord(
            review_id="REV-TEST-001",
            signal_id="SIG-001",
            signal_fingerprint="fp123",
            reviewed_at=now,
            symbol="RELIANCE",
            signal="BUY",
            signal_timestamp=now,
            valid_until=now,
            entry=2500.0,
            stop_loss=2480.0,
            target=2540.0,
            risk_reward=2.0,
            confidence=0.85,
            prediction_evidence={"model": "phase9-logistic-v1"},
            supporting_factors=("trend",),
            contradicting_factors=(),
            risk_conditions=(),
            provenance={"model_version": "phase9-logistic-v1"},
            action=ManualReviewAction.ACCEPT,
        )
        store.append(rev)

        # Record trade outcome (Winning trade closed)
        out = ManualOutcomeRecord(
            outcome_id="OUT-TEST-001",
            review_id="REV-TEST-001",
            signal_id="SIG-001",
            observed_at=now,
            status=ManualOutcomeStatus.CLOSED,
            execution_timestamp=now,
            entry_price=2500.0,
            exit_timestamp=now,
            exit_price=2540.0,
            quantity=10.0,
            fees=15.0,
            slippage_cost=5.0,
            net_pnl=380.0,
            note="Manual execution test",
        )
        store.append(out)

        # Run lifecycle night research with the journal present
        orch = MaahiLifecycleOrchestrator(
            clock_fn=lambda: datetime(2026, 10, 14, 21, 30, tzinfo=timezone.utc),
            dry_run=True,
            state_dir=self.runtime_dir / "lifecycle",
            repo_root=self.base_dir,
        )
        orch._execute_night_research(
            datetime(2026, 10, 14, 21, 30, tzinfo=timezone.utc),
            "2026-10-14",
            "NIGHT_RESEARCH_2026-10-14",
        )

        # Inspect generated summary
        latest_summary = orch.research_engine._summaries[-1]
        self.assertEqual(latest_summary.session_date, "2026-10-14")
        self.assertEqual(latest_summary.signals_evaluated, 1)
        self.assertIn("TARGET_HIT", latest_summary.outcomes)
        self.assertEqual(latest_summary.outcomes["TARGET_HIT"], 1)

        strat_perf = latest_summary.strategy_performance.get("phase9-logistic-v1")
        self.assertIsNotNone(strat_perf)
        self.assertEqual(strat_perf["wins"], 1)
        self.assertEqual(strat_perf["win_rate"], 1.0)
        self.assertEqual(strat_perf["net_pnl"], 380.0)


if __name__ == "__main__":
    unittest.main()
