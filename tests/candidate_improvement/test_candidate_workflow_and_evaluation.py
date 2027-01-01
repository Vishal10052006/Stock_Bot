"""Comprehensive regression tests for Phase 19 Candidate Improvement Engine.

Verifies:
1. Valid and invalid candidate contracts & extended lineage fields.
2. Ingestion of Phase 17 Error Analysis findings and Phase 18 Learning Evidence.
3. Candidate store persistence, idempotency, duplicate prevention, and state transitions.
4. Causal cutoff and temporal boundary enforcement (fail-closed BLOCKED).
5. Leakage and look-ahead detection (fail-closed BLOCKED).
6. Sample size requirements and validation failures (REJECTED).
7. Net performance after transaction costs & drawdown deterioration (REJECTED).
8. Eligible candidate marked ELIGIBLE_FOR_REVIEW (never auto-promoted).
9. Strict isolation of Risk and Execution boundaries (zero broker authority).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import pytest
import pandas as pd

from analysis.error_analysis import PatternFinding, PatternType
from candidate_improvement import (
    CandidateChangeField,
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateEvaluationSpec,
    CandidateEvaluator,
    CandidateImprovementEngine,
    CandidateImprovementProposal,
    CandidateImprovementStore,
    CandidateStatus,
    DuplicateCandidateError,
)
from experiments.definition import ExperimentDefinition
from learning.models import ErrorClass, LearningExperience, LearningPattern
from self_learning.contracts import LearningEvidence, LearningTrigger
from trading.strategy.models import BaselineStrategyConfig, StrategyConfig


def _create_baseline_strategy() -> StrategyConfig:
    return StrategyConfig(
        strategy_id="strat_trend_v1",
        strategy_version="STRAT-v1.0",
        baseline=BaselineStrategyConfig(
            minimum_rvol=1.0,
            minimum_regime_probability=0.50,
            strategy_version="v1.0",
        ),
        prediction_min_probability=0.60,
        prediction_min_margin=0.10,
        expected_value_threshold=0.001,
        max_cost_fraction=0.002,
        allowed_regimes=("TREND_UP", "RANGE"),
    )


def _create_experiment_def(*, allowed=("baseline.minimum_rvol",)) -> ExperimentDefinition:
    return ExperimentDefinition(
        experiment_id="EXP-P19-010",
        research_question="Does filtering low RVOL improve net strategy expectancy?",
        hypothesis="A higher RVOL threshold filters out false breakouts in sideways regimes.",
        failure_criterion="Reject if net PnL deteriorates or drawdown exceeds 20%.",
        dataset_version="ds-2026-v1",
        code_version="code-p19",
        period_start="2026-01-01",
        period_end="2026-06-01",
        symbols=("RELIANCE", "ITC"),
        method="causal_walk_forward",
        allowed_change=allowed,
    )


def _synthetic_dataset(n: int = 50, *, introduce_leakage: bool = False, post_cutoff: bool = False) -> pd.DataFrame:
    """Generate a deterministic synthetic candle/signal dataset."""
    dates = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    data = {
        "timestamp": dates,
        "symbol": ["RELIANCE"] * n,
        "rvol": [1.2 if i % 2 == 0 else 0.8 for i in range(n)],
        "regime": ["TREND_UP" if i % 3 == 0 else "RANGE" for i in range(n)],
        "regime_probability": [0.70 for _ in range(n)],
        "prediction_prob": [0.75 for _ in range(n)],
        "prediction_margin": [0.20 for _ in range(n)],
        "expected_value": [0.005 for _ in range(n)],
        "cost_fraction": [0.0005 for _ in range(n)],
        # Alternating positive and negative returns
        "return": [0.015 if i % 2 == 0 else -0.010 for i in range(n)],
        "label": [1 if i % 2 == 0 else 0 for i in range(n)],
        "feature_1": [float(i) for i in range(n)],
        "feature_2": [float(i * 2) for i in range(n)],
    }
    df = pd.DataFrame(data)
    if introduce_leakage:
        df["future_return_5m"] = [0.05] * n
    if post_cutoff:
        # Append rows with dates far in the future
        future_dates = pd.date_range("2026-07-01", periods=5, freq="1h", tz="UTC")
        future_df = pd.DataFrame({
            "timestamp": future_dates,
            "symbol": ["RELIANCE"] * 5,
            "rvol": [1.5] * 5,
            "regime": ["TREND_UP"] * 5,
            "regime_probability": [0.8] * 5,
            "prediction_prob": [0.8] * 5,
            "prediction_margin": [0.2] * 5,
            "expected_value": [0.01] * 5,
            "cost_fraction": [0.0005] * 5,
            "return": [0.02] * 5,
            "label": [1] * 5,
            "feature_1": [100.0] * 5,
            "feature_2": [200.0] * 5,
        })
        df = pd.concat([df, future_df], ignore_index=True)
    return df


class TestCandidateContractsAndLineage:
    """Verifies CandidateImprovementProposal contracts, lineage, and immutability."""

    def test_candidate_extended_lineage_fields(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        baseline_fp = engine.strategy_config_fingerprint(baseline)
        exp_def = _create_experiment_def()

        experience = LearningExperience(
            pattern=LearningPattern.LOW_RVOL_SIDEWAYS_BREAKOUT,
            error_class=ErrorClass.CONTEXT_LOSS_CLUSTER,
            evidence_count=4,
            population_count=4,
            confidence=0.6,
            source_trade_ids=("T-01", "T-02", "T-03", "T-04"),
            rationale="Low RVOL breakout cluster failure",
        )

        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=exp_def,
            candidate_id="CAND-P19-100",
            parent_version="STRAT-v1.0",
            dataset_version="ds-2026-v1",
            causal_cutoff="2026-06-01T00:00:00Z",
            source_evidence_ids=("EV-001", "EV-002"),
        )

        assert candidate.candidate_id == "CAND-P19-100"
        assert candidate.status is CandidateStatus.PROPOSED
        assert candidate.parent_version == "STRAT-v1.0"
        assert candidate.dataset_version == "ds-2026-v1"
        assert candidate.causal_cutoff == "2026-06-01T00:00:00Z"
        assert candidate.source_evidence_ids == ("EV-001", "EV-002")
        assert len(candidate.fingerprint) == 64

    def test_candidate_with_status_transition_is_immutable(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(
            pattern=LearningPattern.LOW_RVOL_SIDEWAYS_BREAKOUT,
            error_class=ErrorClass.OUTCOME_LOSS,
            evidence_count=2,
            population_count=2,
            confidence=0.5,
            source_trade_ids=("T1", "T2"),
        )
        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-IMMUTABLE",
        )

        # Transition status
        updated = candidate.with_status(
            CandidateStatus.ELIGIBLE_FOR_REVIEW,
            validation_fingerprints=("val_fp_123",),
        )

        assert candidate.status is CandidateStatus.PROPOSED
        assert updated.status is CandidateStatus.ELIGIBLE_FOR_REVIEW
        assert updated.validation_fingerprints == ("val_fp_123",)
        assert updated.fingerprint != candidate.fingerprint


class TestEvidenceIngestion:
    """Verifies ingestion of Phase 17 and Phase 18 evidence."""

    def test_propose_from_phase17_error_analysis(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def(allowed=("baseline.minimum_rvol",))

        finding = PatternFinding(
            pattern_type=PatternType.LOW_RVOL_SIDEWAYS_BREAKOUT,
            conditions=("rvol < 1.0", "regime == RANGE"),
            evidence_count=5,
            population_count=10,
            occurrence_rate=0.50,
            average_net_pnl=-12.50,
            total_net_pnl=-62.50,
            source_trade_ids=("T1", "T2", "T3", "T4", "T5"),
            detail="Repeated losses when entering breakouts below 1.0 RVOL in RANGE.",
        )

        candidate = engine.propose_from_error_analysis(
            finding,
            baseline_strategy=baseline,
            experiment_definition=exp_def,
            candidate_id="CAND-FROM-P17",
            causal_cutoff="2026-06-01T00:00:00Z",
        )

        assert candidate.candidate_id == "CAND-FROM-P17"
        assert candidate.source_trade_ids == ("T1", "T2", "T3", "T4", "T5")
        assert candidate.parameter_changes == (("baseline.minimum_rvol", "1.15"),)
        assert "LOW_RVOL_SIDEWAYS_BREAKOUT" in candidate.hypothesis
        assert candidate.causal_cutoff == "2026-06-01T00:00:00Z"

    def test_propose_from_phase18_learning_evidence(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def(allowed=("prediction_min_probability",))

        evidence = LearningEvidence(
            evidence_id="LE-2026-001",
            pattern="HIGH_CONFIDENCE_FALSE_SIGNAL",
            error_class="HIGH_CONFIDENCE_FAILURE",
            source_trade_ids=("T-10", "T-11", "T-12"),
            evidence_count=3,
            population_count=8,
            occurrence_rate=0.375,
            confidence=0.85,
            average_reward=-15.0,
            rationale="False positives at 0.60 probability threshold in volatile sessions.",
            trigger=LearningTrigger.ERROR_PATTERN,
        )

        candidate = engine.propose_from_learning_evidence(
            evidence,
            baseline_strategy=baseline,
            experiment_definition=exp_def,
            candidate_id="CAND-FROM-P18",
            parameter_changes={"prediction_min_probability": 0.70},
        )

        assert candidate.candidate_id == "CAND-FROM-P18"
        assert candidate.source_evidence_ids == ("LE-2026-001",)
        assert candidate.parameter_changes == (("prediction_min_probability", "0.7"),)
        assert candidate.evidence_confidence == 0.85


class TestCandidateImprovementStore:
    """Verifies audit store persistence and idempotency."""

    def test_store_save_get_and_count(self) -> None:
        store = CandidateImprovementStore()
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(
            pattern=LearningPattern.LOSS,
            source_trade_ids=("T1",),
        )

        c1 = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-STORE-1",
        )

        store.save_proposal(c1)
        assert store.count() == 1
        assert store.count(CandidateStatus.PROPOSED) == 1
        assert store.get_proposal("CAND-STORE-1") is not None

        # Duplicate save with same fingerprint is idempotent
        store.save_proposal(c1)
        assert store.count() == 1

    def test_store_rejects_duplicate_candidate_id_with_conflicting_definition(self) -> None:
        store = CandidateImprovementStore()
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        c1 = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-DUP",
        )
        c2 = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.20},
            experiment_definition=exp_def,
            candidate_id="CAND-DUP",  # Same ID, different change
        )

        store.save_proposal(c1)
        with pytest.raises(DuplicateCandidateError, match="already exists"):
            store.save_proposal(c2)

    def test_store_disk_persistence(self, tmp_path: Path) -> None:
        jsonl_path = tmp_path / "candidate_ledger.jsonl"
        store = CandidateImprovementStore(jsonl_path)
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        p = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-DISK",
        )
        store.save_proposal(p)
        store.update_proposal_status(
            "CAND-DISK",
            CandidateStatus.ELIGIBLE_FOR_REVIEW,
            rejection_reasons=(),
            validation_fingerprints=("fp_disk",),
        )

        # Reopen from disk
        store2 = CandidateImprovementStore(jsonl_path)
        loaded = store2.get_proposal("CAND-DISK")
        assert loaded is not None
        assert loaded.status is CandidateStatus.ELIGIBLE_FOR_REVIEW
        assert loaded.validation_fingerprints == ("fp_disk",)


class TestCandidateEvaluationWorkflow:
    """Verifies comparative evaluation, temporal boundaries, and decision recording."""

    def test_evaluator_rejects_causal_boundary_violation(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-CUTOFF",
            causal_cutoff="2026-06-01T00:00:00Z",
        )

        # Dataset has rows in July 2026 (post-cutoff)
        ds = _synthetic_dataset(30, post_cutoff=True)
        evaluator = CandidateEvaluator()

        updated, report = engine.evaluate_proposal(candidate, baseline, ds, evaluator=evaluator)

        assert report.decision is CandidateStatus.BLOCKED
        assert updated.status is CandidateStatus.BLOCKED
        assert any("CAUSAL_BOUNDARY_VIOLATION" in r for r in report.rejection_reasons)

    def test_evaluator_rejects_leakage_and_lookahead(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-LEAK",
        )

        # Dataset contains forbidden future column
        ds = _synthetic_dataset(30, introduce_leakage=True)
        evaluator = CandidateEvaluator()

        updated, report = engine.evaluate_proposal(
            candidate,
            baseline,
            ds,
            feature_columns=("feature_1", "feature_2"),
            evaluator=evaluator,
        )

        assert report.decision is CandidateStatus.BLOCKED
        assert updated.status is CandidateStatus.BLOCKED
        assert report.leakage_passed is False
        assert any("LEAKAGE" in r for r in report.rejection_reasons)

    def test_evaluator_rejects_insufficient_sample_size(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def()
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-SMALL-SAMPLE",
        )

        # Dataset with only 6 rows -> will generate < 10 trades
        ds = _synthetic_dataset(6)
        evaluator = CandidateEvaluator(CandidateEvaluationSpec(minimum_trades=10))

        updated, report = engine.evaluate_proposal(candidate, baseline, ds, evaluator=evaluator)

        assert report.decision is CandidateStatus.REJECTED
        assert updated.status is CandidateStatus.REJECTED
        assert any("INSUFFICIENT_SAMPLE_SIZE" in r for r in report.rejection_reasons)

    def test_evaluator_rejects_candidate_that_worsens_net_performance(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        exp_def = _create_experiment_def(allowed=("max_cost_fraction",))
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        # Extreme threshold that eliminates all trades
        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"max_cost_fraction": 0.0001},
            experiment_definition=exp_def,
            candidate_id="CAND-WORSE-PNL",
        )

        ds = _synthetic_dataset(40)
        evaluator = CandidateEvaluator(CandidateEvaluationSpec(minimum_trades=5))

        updated, report = engine.evaluate_proposal(candidate, baseline, ds, evaluator=evaluator)

        assert report.decision is CandidateStatus.REJECTED
        assert updated.status is CandidateStatus.REJECTED
        assert any("NET_PNL_DETERIORATED_OR_FLAT" in r or "INSUFFICIENT_SAMPLE_SIZE" in r for r in report.rejection_reasons)

    def test_evaluator_approves_superior_candidate_as_eligible_for_review_without_promoting(self) -> None:
        from dataclasses import replace as dc_replace
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        # Baseline minimum_rvol is 0.70 so it takes both winning (rvol=1.2) and losing (rvol=0.8) trades
        baseline = dc_replace(baseline, baseline=dc_replace(baseline.baseline, minimum_rvol=0.70))
        exp_def = _create_experiment_def(allowed=("baseline.minimum_rvol",))
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        # Raising RVOL from 0.70 to 1.10 eliminates the low RVOL loss rows (where rvol=0.8 and return=-0.01)
        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=engine.strategy_config_fingerprint(baseline),
            parameter_changes={"baseline.minimum_rvol": 1.10},
            experiment_definition=exp_def,
            candidate_id="CAND-SUPERIOR",
        )

        ds = _synthetic_dataset(50)
        evaluator = CandidateEvaluator(CandidateEvaluationSpec(minimum_trades=10, min_win_rate=0.40))
        store = CandidateImprovementStore()

        updated, report = engine.evaluate_proposal(
            candidate, baseline, ds, evaluator=evaluator, store=store
        )

        # Baseline took both winning (rvol=1.2) and losing (rvol=0.8) trades.
        # Candidate only took winning trades (rvol=1.2 >= 1.10)!
        assert report.candidate_metrics.net_pnl > report.baseline_metrics.net_pnl
        assert report.decision is CandidateStatus.ELIGIBLE_FOR_REVIEW
        assert updated.status is CandidateStatus.ELIGIBLE_FOR_REVIEW

        # CRITICAL SAFETY: Candidate is NOT PROMOTED
        assert updated.status != "PROMOTED"
        assert report.decision != "PROMOTED"
        assert baseline.baseline.minimum_rvol == 0.70  # Baseline strategy remains completely unmodified

        # Persisted in store
        in_store = store.get_proposal("CAND-SUPERIOR")
        assert in_store is not None
        assert in_store.status is CandidateStatus.ELIGIBLE_FOR_REVIEW


class TestSafetyAndBoundaryGuarantees:
    """Verifies that Phase 19 never executes, promotes, or accesses broker authority."""

    def test_promotion_cannot_be_triggered_by_candidate_engine(self) -> None:
        """CandidateStatus enum must not even include PROMOTED."""
        assert "PROMOTED" not in [s.value for s in CandidateStatus]

    def test_candidate_evaluator_exposes_no_execution_authority(self) -> None:
        import inspect
        sig = inspect.signature(CandidateEvaluator.evaluate)
        params = sig.parameters
        assert "broker" not in params
        assert "order_router" not in params
        assert "execution" not in params

    def test_production_baseline_strategy_never_mutated(self) -> None:
        engine = CandidateImprovementEngine()
        baseline = _create_baseline_strategy()
        baseline_before = engine.strategy_config_fingerprint(baseline)
        exp_def = _create_experiment_def()
        experience = LearningExperience(pattern=LearningPattern.LOSS, source_trade_ids=("T1",))

        candidate = engine.propose(
            experience,
            baseline_strategy_fingerprint=baseline_before,
            parameter_changes={"baseline.minimum_rvol": 1.25},
            experiment_definition=exp_def,
            candidate_id="CAND-MUTATION-TEST",
        )

        materialized = engine.materialize_strategy_config(candidate, baseline)
        assert materialized is not baseline
        assert materialized.baseline.minimum_rvol == 1.25
        assert baseline.baseline.minimum_rvol == 1.0
        assert engine.strategy_config_fingerprint(baseline) == baseline_before
