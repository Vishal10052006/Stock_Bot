"""Unit and integration tests for MAAHI Phase 7: Night Research & Controlled Self-Learning.

Tests all 11 Master Requirements:
1. Research runs only on approved historical datasets and reproducible snapshots.
2. Daily summaries of signal outcomes, failure reasons, data quality, missed setups, regimes, strategy metrics.
3. Explicit hypotheses with baseline, test design, evaluation period, acceptance thresholds, recorded results.
4. Chronological train/validation/test splits and walk-forward evaluation without temporal leakage.
5. Realistic transaction costs, slippage assumptions, and trading constraints in comparisons.
6. Candidate models or strategies compared against the current approved baseline.
7. Record model artifacts, hashes, dataset versions, metrics, limitations, and review status.
8. Independent validation and explicit human approval required before promotion.
9. Prevention of research jobs from mutating production config, risk limits, signal thresholds, or broker state.
10. Failed, inconclusive, or underpowered experiments rejected and never promoted.
11. Leakage detection, reproducibility, promotion rejection, and artifact integrity.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from backtesting.costs import CostConfig
from journal.empirical_engine import EvaluatedTradeOutcome, ExecutionCategory, TradeOutcomeResult
from maahi.night_research import (
    ApprovedDatasetRecord,
    CandidateArtifactRecord,
    ChronologicalSplit,
    DailyNightSummary,
    DatasetIntegrityError,
    DatasetNotApprovedError,
    DatasetRegistry,
    DatasetStatus,
    GovernanceError,
    HypothesisSpec,
    HypothesisStatus,
    HypothesisStore,
    NightResearchEngine,
    NightResearchPipeline,
    NightSummaryStore,
    ProductionMutationError,
    StrategyComparisonResult,
    TemporalLeakageError,
    create_default_dataset_registry,
)
from self_learning.champion import ChampionState, ChampionStateStore


class TestPhase7NightResearchAndControlledSelfLearning(unittest.TestCase):
    """Test suite for Phase 7 Night Research and Controlled Self-Learning."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

        # Setup champion state store
        self.champion_path = self.temp_path / "champion_state.jsonl"
        self.champion_store = ChampionStateStore(self.champion_path)

        # Initial baseline champion
        initial_state = ChampionState(
            champion_version="phase9-logistic-v1",
            previous_verified_version=None,
            promotion_fingerprint="BASELINE-INITIAL-FINGERPRINT",
            updated_at="2026-09-30T00:00:00Z",
        )
        self.champion_store.append(initial_state)

        # Setup dataset registry
        self.registry = DatasetRegistry()
        self.dataset_content = b"symbol,timestamp,open,high,low,close,volume\nITC,2026-10-01,260,265,259,264,10000"
        self.dataset_hash = hashlib.sha256(self.dataset_content).hexdigest()
        self.dataset_file = self.temp_path / "approved_dataset_v1.csv"
        self.dataset_file.write_bytes(self.dataset_content)

        self.approved_dataset = ApprovedDatasetRecord(
            dataset_id="DS-NSE-2026",
            version="v2026.10-approved",
            file_path=str(self.dataset_file),
            sha256_hash=self.dataset_hash,
            row_count=1000,
            status=DatasetStatus.APPROVED,
            approved_by="DataGovernance-Officer",
            approved_at="2026-10-01T00:00:00Z",
        )
        self.registry.register(self.approved_dataset)

        # Draft unapproved dataset
        self.draft_dataset = ApprovedDatasetRecord(
            dataset_id="DS-DRAFT",
            version="v2026.10-draft",
            file_path="/tmp/draft.csv",
            sha256_hash="0" * 64,
            row_count=500,
            status=DatasetStatus.DRAFT,
            approved_by="",
            approved_at="",
        )
        self.registry.register(self.draft_dataset)

        self.engine = NightResearchEngine(
            registry=self.registry,
            champion_store=self.champion_store,
            cost_config=CostConfig(
                brokerage_bps=3.0,
                exchange_txn_bps=3.25,
                stt_bps=2.5,
                gst_bps=1.1,
                sebi_bps=0.1,
                stamp_duty_bps=1.5,
            ),
            slippage_bps=5.0,
            min_sample_size=10,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # Req 1: Approved historical datasets & reproducible snapshots
    # =========================================================================

    def test_run_research_only_on_approved_historical_datasets(self) -> None:
        # 1. Verified approved dataset succeeds
        verified = self.registry.verify_dataset("v2026.10-approved", content=self.dataset_content)
        self.assertEqual(verified.version, "v2026.10-approved")
        self.assertEqual(verified.status, DatasetStatus.APPROVED)

        # 2. Unregistered dataset fails closed
        with self.assertRaises(DatasetNotApprovedError):
            self.registry.verify_dataset("non-existent-version")

        # 3. Draft dataset fails closed
        with self.assertRaises(DatasetNotApprovedError):
            self.registry.verify_dataset("v2026.10-draft")

        # 4. Checksum mismatch fails closed
        tampered_content = b"tampered content"
        with self.assertRaises(DatasetIntegrityError):
            self.registry.verify_dataset("v2026.10-approved", content=tampered_content)

    # =========================================================================
    # Req 2: Daily summaries of signal outcomes, failure reasons, data quality
    # =========================================================================

    def test_daily_night_summary_production(self) -> None:
        now = datetime(2026, 10, 10, 10, 0, tzinfo=timezone.utc)
        outcomes = [
            EvaluatedTradeOutcome(
                trade_id="T1",
                symbol="ITC",
                direction="BUY",
                category=ExecutionCategory.PAPER,
                outcome=TradeOutcomeResult.TARGET_HIT,
                entry_price=262.0,
                exit_price=266.0,
                entry_time=now,
                exit_time=now,
                quantity=100.0,
                gross_pnl=400.0,
                net_pnl=380.0,
                fees=20.0,
                slippage=0.0,
                is_complete=True,
                strategy_version="STRAT-v1.0",
                market_regime="BULL_TREND",
            ),
            EvaluatedTradeOutcome(
                trade_id="T2",
                symbol="RELIANCE",
                direction="BUY",
                category=ExecutionCategory.PAPER,
                outcome=TradeOutcomeResult.STOP_HIT,
                entry_price=1170.0,
                exit_price=1160.0,
                entry_time=now,
                exit_time=now,
                quantity=20.0,
                gross_pnl=-200.0,
                net_pnl=-215.0,
                fees=15.0,
                slippage=0.0,
                is_complete=True,
                strategy_version="STRAT-v1.0",
                market_regime="CHOPPY",
            ),
        ]
        gate_failures = {"DATA_STALE": 3, "RR_INSUFFICIENT": 2}
        data_quality = {"missing_candles": 0, "feed_disconnects": 0, "stale_incidents": 1}
        missed = [{"symbol": "TCS", "reason": "Operator review timeout"}]

        summary = self.engine.generate_daily_summary(
            session_date="2026-10-10",
            evaluated_outcomes=outcomes,
            gate_failures=gate_failures,
            data_quality_metrics=data_quality,
            missed_setups=missed,
            regimes=["BULL_TREND", "CHOPPY"],
        )

        self.assertIsInstance(summary, DailyNightSummary)
        self.assertEqual(summary.session_date, "2026-10-10")
        self.assertEqual(summary.signals_evaluated, 2)
        self.assertEqual(summary.outcomes["TARGET_HIT"], 1)
        self.assertEqual(summary.outcomes["STOP_HIT"], 1)
        self.assertEqual(summary.failure_reasons["DATA_STALE"], 3)
        self.assertEqual(len(summary.missed_setups), 1)
        self.assertIn("STRAT-v1.0", summary.strategy_performance)
        self.assertEqual(summary.strategy_performance["STRAT-v1.0"]["win_rate"], 0.5)
        self.assertEqual(len(summary.fingerprint), 64)

    # =========================================================================
    # Req 3: Explicit hypotheses with baseline, test design, and thresholds
    # =========================================================================

    def test_explicit_hypothesis_registration(self) -> None:
        hyp = HypothesisSpec(
            hypothesis_id="HYP-2026-VWAP-SLOPE",
            research_question="Does adding a 15m VWAP slope filter improve win rate above baseline?",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-logistic-v2-slope",
            test_design="WALK_FORWARD",
            dataset_version="v2026.10-approved",
            evaluation_period=("2026-09-01", "2026-10-01"),
            acceptance_thresholds={
                "min_win_rate": 0.55,
                "min_profit_factor": 1.4,
                "max_drawdown": 300.0,
                "min_sample_size": 10.0,
            },
            failure_criterion="Reject if candidate net expectancy < baseline or sample_size < 10",
            status=HypothesisStatus.PROPOSED,
            created_at="2026-10-10T00:00:00Z",
        )
        self.engine.register_hypothesis(hyp)
        self.assertIn("HYP-2026-VWAP-SLOPE", self.engine._hypotheses)

        # Registering with unapproved dataset fails closed
        unapproved_hyp = HypothesisSpec(
            hypothesis_id="HYP-FAIL",
            research_question="Test",
            baseline_version="phase9-logistic-v1",
            candidate_version="v2",
            test_design="WALK_FORWARD",
            dataset_version="v2026.10-draft",  # Unapproved!
            evaluation_period=("2026-09-01", "2026-10-01"),
            acceptance_thresholds={},
            failure_criterion="",
        )
        with self.assertRaises(DatasetNotApprovedError):
            self.engine.register_hypothesis(unapproved_hyp)

    # =========================================================================
    # Req 4: Chronological splits and temporal leakage audit
    # =========================================================================

    def test_chronological_splits_and_temporal_leakage_detection(self) -> None:
        # Valid chronological split with 24h purge gap
        valid_split = ChronologicalSplit(
            fold_id=1,
            train_start="2026-01-01T09:15:00+05:30",
            train_end="2026-06-30T15:30:00+05:30",
            val_start="2026-07-02T09:15:00+05:30",  # >24h purge
            val_end="2026-08-31T15:30:00+05:30",
            test_start="2026-09-02T09:15:00+05:30",  # >24h purge
            test_end="2026-10-01T15:30:00+05:30",
            purge_gap_hours=24.0,
        )
        # Should not raise
        valid_split.validate_no_leakage()

        # Leakage case 1: val_start overlaps or has no purge gap after train_end
        leaky_split = ChronologicalSplit(
            fold_id=2,
            train_start="2026-01-01T09:15:00+05:30",
            train_end="2026-06-30T15:30:00+05:30",
            val_start="2026-06-30T16:00:00+05:30",  # Only 30 minutes! (< 24h)
            val_end="2026-08-31T15:30:00+05:30",
            test_start="2026-09-02T09:15:00+05:30",
            test_end="2026-10-01T15:30:00+05:30",
            purge_gap_hours=24.0,
        )
        with self.assertRaises(TemporalLeakageError):
            leaky_split.validate_no_leakage()

        # Leakage case 2: inverted dates
        inverted_split = ChronologicalSplit(
            fold_id=3,
            train_start="2026-06-30T15:30:00+05:30",
            train_end="2026-01-01T09:15:00+05:30",  # Inverted!
            val_start="2026-07-02T09:15:00+05:30",
            val_end="2026-08-31T15:30:00+05:30",
            test_start="2026-09-02T09:15:00+05:30",
            test_end="2026-10-01T15:30:00+05:30",
        )
        with self.assertRaises(TemporalLeakageError):
            inverted_split.validate_no_leakage()

    # =========================================================================
    # Req 5 & 6: Realistic transaction costs, slippage & baseline comparison
    # =========================================================================

    def test_strategy_comparison_with_realistic_transaction_costs(self) -> None:
        hyp = HypothesisSpec(
            hypothesis_id="HYP-COST-TEST",
            research_question="Compare candidate with baseline under fees and slippage",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-logistic-v2",
            test_design="OUT_OF_SAMPLE",
            dataset_version="v2026.10-approved",
            evaluation_period=("2026-09-01", "2026-10-01"),
            acceptance_thresholds={
                "min_win_rate": 0.55,
                "min_profit_factor": 1.2,
                "max_drawdown": 500.0,
                "min_sample_size": 10.0,
            },
            failure_criterion="Reject if net expectancy <= baseline",
            status=HypothesisStatus.PROPOSED,
        )
        self.engine.register_hypothesis(hyp)

        split = ChronologicalSplit(
            fold_id=1,
            train_start="2026-01-01T09:15:00+05:30",
            train_end="2026-06-30T15:30:00+05:30",
            val_start="2026-07-02T09:15:00+05:30",
            val_end="2026-08-31T15:30:00+05:30",
            test_start="2026-09-02T09:15:00+05:30",
            test_end="2026-10-01T15:30:00+05:30",
        )

        # Baseline: 12 trades, 50% win rate
        baseline_pnls = [10.0, -10.0, 15.0, -12.0, 8.0, -9.0, 12.0, -11.0, 14.0, -10.0, 9.0, -12.0]
        # Candidate: 12 trades, 66% win rate with positive expectancy
        candidate_pnls = [25.0, -10.0, 30.0, -12.0, 28.0, 20.0, 15.0, -11.0, 22.0, -10.0, 18.0, 20.0]

        result = self.engine.evaluate_hypothesis(
            "HYP-COST-TEST",
            splits=[split],
            baseline_trade_returns=baseline_pnls,
            candidate_trade_returns=candidate_pnls,
        )

        self.assertIsInstance(result, StrategyComparisonResult)
        self.assertFalse(result.is_underpowered)
        self.assertEqual(result.decision, HypothesisStatus.ACCEPTED)
        self.assertGreater(result.delta_metrics["win_rate"], 0.0)
        self.assertGreater(result.delta_metrics["expectancy"], 0.0)
        self.assertIn("brokerage_bps", result.cost_assumptions)
        self.assertEqual(result.slippage_bps, 5.0)

    # =========================================================================
    # Req 7: Model candidate artifacts, hashes & provenance
    # =========================================================================

    def test_record_candidate_artifact_provenance(self) -> None:
        model_artifact = b"DUMMY_SERIALIZED_MODEL_BYTES_FOR_TESTING"
        artifact_hash = hashlib.sha256(model_artifact).hexdigest()

        candidate = self.engine.register_candidate_artifact(
            candidate_id="CAND-001",
            candidate_version="phase9-logistic-v2",
            parent_version="phase9-logistic-v1",
            artifact_bytes=model_artifact,
            artifact_path="/data/models/candidates/cand_001.pkl",
            dataset_version="v2026.10-approved",
            metrics={"val_accuracy": 0.62, "val_precision": 0.58},
            limitations=["Evaluated on Q3 2026 data only."],
        )

        self.assertEqual(candidate.candidate_id, "CAND-001")
        self.assertEqual(candidate.artifact_sha256, artifact_hash)
        self.assertEqual(candidate.dataset_sha256, self.dataset_hash)
        self.assertEqual(candidate.review_status, "CANDIDATE")
        self.assertFalse(candidate.independent_validation_passed)
        self.assertIsNone(candidate.human_approval)
        self.assertEqual(len(candidate.fingerprint), 64)

    # =========================================================================
    # Req 8: Independent validation & explicit human approval before promotion
    # =========================================================================

    def test_independent_validation_and_human_approval_workflow(self) -> None:
        model_artifact = b"DUMMY_MODEL_V2"
        candidate = self.engine.register_candidate_artifact(
            candidate_id="CAND-002",
            candidate_version="phase9-logistic-v2",
            parent_version="phase9-logistic-v1",
            artifact_bytes=model_artifact,
            artifact_path="/data/models/candidates/cand_002.pkl",
            dataset_version="v2026.10-approved",
            metrics={"val_accuracy": 0.65},
        )

        # 1. Attempting human approval BEFORE independent validation must fail
        with self.assertRaises(GovernanceError):
            self.engine.human_approve_promotion(
                "CAND-002",
                evaluator="Vishal-Reviewer",
                approval_reference="APPR-2026-10",
                rationale="Premature attempt",
            )

        # 2. Perform independent validation with accepted comparison result
        hyp_result = StrategyComparisonResult(
            hypothesis_id="HYP-1",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-logistic-v2",
            dataset_version="v2026.10-approved",
            baseline_metrics={"win_rate": 0.50},
            candidate_metrics={"win_rate": 0.65},
            delta_metrics={"win_rate": 0.15},
            cost_assumptions={},
            slippage_bps=5.0,
            sample_size=25,
            is_underpowered=False,
            decision=HypothesisStatus.ACCEPTED,
            decision_reasons=("Outperforms baseline.",),
            evaluated_at="2026-10-10T00:00:00Z",
        )

        validated = self.engine.validate_candidate_for_review("CAND-002", hypothesis_result=hyp_result)
        self.assertEqual(validated.review_status, "PROMOTION_REVIEW")
        self.assertTrue(validated.independent_validation_passed)

        # 3. Candidate is still NOT promoted (human approval required!)
        self.assertEqual(self.champion_store.current.champion_version, "phase9-logistic-v1")

        # 4. Human approval with missing credentials fails closed
        with self.assertRaises(GovernanceError):
            self.engine.human_approve_promotion(
                "CAND-002",
                evaluator="",  # Empty evaluator
                approval_reference="APPR-2026-10",
                rationale="Approved",
            )

        # 5. Full valid human approval promotes candidate and updates champion store
        promoted = self.engine.human_approve_promotion(
            "CAND-002",
            evaluator="LeadQuant-Vishal",
            approval_reference="GOV-REF-2026-10-A",
            rationale="Statistically significant improvement in walk-forward evaluation.",
        )
        self.assertEqual(promoted.review_status, "PROMOTED")
        self.assertIsNotNone(promoted.human_approval)
        self.assertEqual(promoted.human_approval["evaluator"], "LeadQuant-Vishal")

        # Champion store is updated to new promoted champion
        current_champ = self.champion_store.current
        self.assertEqual(current_champ.champion_version, "phase9-logistic-v2")
        self.assertEqual(current_champ.previous_verified_version, "phase9-logistic-v1")

    # =========================================================================
    # Req 9: Production immutability and zero live broker authority
    # =========================================================================

    def test_production_immutability_and_broker_lock_preserved(self) -> None:
        # Engine starts with production frozen
        self.engine.verify_production_immutability()

        # If production state is violated, research throws ProductionMutationError
        self.engine._broker_execution_locked = False
        with self.assertRaises(ProductionMutationError):
            self.engine.verify_production_immutability()

        self.engine._broker_execution_locked = True
        self.engine._live_risk_limits_frozen = False
        with self.assertRaises(ProductionMutationError):
            self.engine.verify_production_immutability()

    # =========================================================================
    # Req 10: Failed, inconclusive, or underpowered experiments rejected
    # =========================================================================

    def test_underpowered_or_failing_experiments_never_promoted(self) -> None:
        hyp = HypothesisSpec(
            hypothesis_id="HYP-UNDERPOWERED",
            research_question="Test small sample",
            baseline_version="phase9-logistic-v1",
            candidate_version="phase9-logistic-v2-weak",
            test_design="WALK_FORWARD",
            dataset_version="v2026.10-approved",
            evaluation_period=("2026-09-01", "2026-10-01"),
            acceptance_thresholds={"min_sample_size": 15.0},
            failure_criterion="Reject if sample_size < 15",
            status=HypothesisStatus.PROPOSED,
        )
        self.engine.register_hypothesis(hyp)

        split = ChronologicalSplit(
            fold_id=1,
            train_start="2026-01-01T09:15:00+05:30",
            train_end="2026-06-30T15:30:00+05:30",
            val_start="2026-07-02T09:15:00+05:30",
            val_end="2026-08-31T15:30:00+05:30",
            test_start="2026-09-02T09:15:00+05:30",
            test_end="2026-10-01T15:30:00+05:30",
        )

        # Underpowered: only 4 trades (< 15 required)
        result = self.engine.evaluate_hypothesis(
            "HYP-UNDERPOWERED",
            splits=[split],
            baseline_trade_returns=[10.0, -10.0, 5.0, -5.0],
            candidate_trade_returns=[20.0, 20.0, 20.0, 20.0],
        )

        self.assertTrue(result.is_underpowered)
        self.assertEqual(result.decision, HypothesisStatus.INCONCLUSIVE)

        # Candidate registration
        candidate = self.engine.register_candidate_artifact(
            candidate_id="CAND-UNDERPOWERED",
            candidate_version="phase9-logistic-v2-weak",
            parent_version="phase9-logistic-v1",
            artifact_bytes=b"WEAK_MODEL",
            artifact_path="/tmp/weak.pkl",
            dataset_version="v2026.10-approved",
            metrics={},
        )

        # Validation must REJECT underpowered candidate
        validated = self.engine.validate_candidate_for_review(
            "CAND-UNDERPOWERED",
            hypothesis_result=result,
        )
        self.assertEqual(validated.review_status, "REJECTED")
        self.assertFalse(validated.independent_validation_passed)

        # Attempting human approval on REJECTED candidate must raise GovernanceError
        with self.assertRaises(GovernanceError):
            self.engine.human_approve_promotion(
                "CAND-UNDERPOWERED",
                evaluator="Reviewer",
                approval_reference="REF-1",
                rationale="Try to promote weak",
            )

    # =========================================================================
    # Req 11: Reproducibility & deterministic fingerprints
    # =========================================================================

    def test_reproducibility_and_deterministic_fingerprints(self) -> None:
        model_bytes = b"MODEL_DETERMINISTIC_CHECK"
        c1 = self.engine.register_candidate_artifact(
            candidate_id="CAND-DET-1",
            candidate_version="v2.1",
            parent_version="v1.0",
            artifact_bytes=model_bytes,
            artifact_path="/tmp/m1.pkl",
            dataset_version="v2026.10-approved",
            metrics={"acc": 0.65},
        )
        c2 = self.engine.register_candidate_artifact(
            candidate_id="CAND-DET-1",
            candidate_version="v2.1",
            parent_version="v1.0",
            artifact_bytes=model_bytes,
            artifact_path="/tmp/m1.pkl",
            dataset_version="v2026.10-approved",
            metrics={"acc": 0.65},
        )
        # Fingerprints must match identically
        self.assertEqual(c1.fingerprint, c2.fingerprint)
        self.assertEqual(c1.artifact_sha256, c2.artifact_sha256)

    # =========================================================================
    # Req 12: Persistent Stores & Restart Recovery
    # =========================================================================

    def test_hypothesis_and_summary_store_persistence_and_recovery(self) -> None:
        hypo_file = self.temp_path / "hypotheses.jsonl"
        summary_file = self.temp_path / "summaries.jsonl"

        hypo_store = HypothesisStore(hypo_file)
        summary_store = NightSummaryStore(summary_file)

        engine_with_stores = NightResearchEngine(
            registry=self.registry,
            hypothesis_store=hypo_store,
            summary_store=summary_store,
        )

        hyp = HypothesisSpec(
            hypothesis_id="HYP-PERSIST-TEST",
            research_question="Verify persistence across restarts",
            baseline_version="v1",
            candidate_version="v2",
            test_design="WALK_FORWARD",
            dataset_version="v2026.10-approved",
            evaluation_period=("2026-01-01", "2026-02-01"),
            acceptance_thresholds={"min_sample_size": 10.0},
            failure_criterion="",
            status=HypothesisStatus.PROPOSED,
        )
        engine_with_stores.register_hypothesis(hyp)

        # File exists and contains JSON
        self.assertTrue(hypo_file.exists())
        loaded = hypo_store.get("HYP-PERSIST-TEST")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.hypothesis_id, "HYP-PERSIST-TEST")

        # Summary persistence
        summary = engine_with_stores.generate_daily_summary(
            session_date="2026-10-10",
            evaluated_outcomes=[],
        )
        self.assertTrue(summary_file.exists())
        self.assertEqual(len(summary_store.list_all()), 1)

        # Restart recovery into a fresh engine instance
        restarted_engine = NightResearchEngine(
            registry=self.registry,
            hypothesis_store=hypo_store,
            summary_store=summary_store,
        )
        self.assertIn("HYP-PERSIST-TEST", restarted_engine._hypotheses)
        self.assertEqual(len(restarted_engine._summaries), 1)

    # =========================================================================
    # Req 13: Pipeline Execution of HYP-2026-VWAP-SLOPE
    # =========================================================================

    def test_night_research_pipeline_executes_vwap_hypothesis(self) -> None:
        repo_data_dir = Path("data/research")
        pipeline = NightResearchPipeline(data_dir=repo_data_dir)

        # Execute VWAP hypothesis
        result = pipeline.run_vwap_hypothesis("HYP-2026-VWAP-SLOPE")

        self.assertIsInstance(result, StrategyComparisonResult)
        self.assertEqual(result.hypothesis_id, "HYP-2026-VWAP-SLOPE")
        self.assertFalse(result.is_underpowered)
        self.assertGreaterEqual(result.sample_size, 15)
        self.assertIn(result.decision, {HypothesisStatus.ACCEPTED, HypothesisStatus.REJECTED})
        self.assertIn("brokerage_bps", result.cost_assumptions)
        self.assertEqual(result.slippage_bps, 5.0)

        # Verify hypothesis status updated in engine
        spec = pipeline.engine._hypotheses.get("HYP-2026-VWAP-SLOPE")
        self.assertIsNotNone(spec)
        self.assertEqual(spec.status, result.decision)


if __name__ == "__main__":
    unittest.main()

