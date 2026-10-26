"""Authoritative regression tests for Phase 19 — Candidate Improvement Engine.

Covers:
- P19.1: Candidate Generation (Evidence ingestion, falsifiable hypothesis, acceptance criteria, frozen baseline immutability).
- P19.2: Candidate Mutation Controls (Strict whitelist, forbidden risk/broker/kill-switch rejection, parameter bounds, idempotency).
- P19.3: Experiment Registry Integration (Immutable experiment binding, idempotent registration, conflicting fingerprint rejection).
- P19.4: Automated 5-Stage Validation Orchestration (BACKTEST, LEAKAGE_AUDIT, OUT_OF_SAMPLE, WALK_FORWARD, PAPER_TRADING, fail-closed).
- P19.5: Candidate Comparison and Ranking (Multi-metric composite evaluation, baseline reference anchor, uncertainty penalties, disclaimer).
- P19.6: Candidate Lifecycle Governance (Strict state machine: RESEARCH -> CANDIDATE -> VALIDATING -> PAPER -> PROMOTION_REVIEW).
- P19.7: Governance & Promotion Review Boundaries (Zero production mutation authority, zero broker order placement, broker LOCKED).
- P19.8: Monitoring & Learning Engine Integration (M-01 to M-24 telemetry, SL-00 to SL-26 failure evidence emission).
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import pytest
import pandas as pd

from candidate_improvement import (
    ALLOWED_CHANGE_FIELDS,
    CandidateChangeField,
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateEvaluationSpec,
    CandidateEvaluator,
    CandidateExperimentBinding,
    CandidateImprovementEngine,
    CandidateImprovementProposal,
    CandidateImprovementStore,
    CandidateRanker,
    CandidateRankingReport,
    CandidateStatus,
    CandidateTelemetryEmitter,
    CandidateValidationStage,
    DuplicateCandidateError,
    LiveTradingLockedError,
    StageValidationResult,
    assert_live_broker_locked,
    can_transition,
    transition_candidate,
    validate_lifecycle_transition,
    validate_parameter_bounds,
)
from experiments.definition import ExperimentDefinition
from learning.models import ErrorClass, LearningExperience, LearningPattern
from trading.strategy.models import BaselineStrategyConfig, StrategyConfig


@pytest.fixture
def baseline_strategy() -> StrategyConfig:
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


@pytest.fixture
def experiment_def() -> ExperimentDefinition:
    return ExperimentDefinition(
        experiment_id="EXP-P19-AUDIT",
        research_question="Does filtering low RVOL breakout bars improve out-of-sample expectancy?",
        hypothesis="Increasing minimum RVOL to 1.15 suppresses false breakouts without excessive trade loss.",
        failure_criterion="Reject if OOS net PnL deteriorates or max drawdown exceeds tolerance.",
        dataset_version="DATA-v1.0",
        code_version="GIT-abc1234",
        period_start="2025-01-01",
        period_end="2026-01-01",
        symbols=("ITC",),
        method="backtest_oos_walk_forward",
        allowed_change=("baseline.minimum_rvol",),
    )


@pytest.fixture
def learning_experience() -> LearningExperience:
    return LearningExperience(
        pattern=LearningPattern.LOW_RVOL_SIDEWAYS_BREAKOUT,
        error_class=ErrorClass.CONTEXT_LOSS_CLUSTER,
        evidence_count=5,
        population_count=10,
        occurrence_rate=0.50,
        confidence=0.85,
        average_reward=-12.5,
        total_reward=-62.5,
        source_trade_ids=("T-01", "T-02", "T-03", "T-04", "T-05"),
        rationale="Systematic false breakout losses under low RVOL conditions in sideways regimes.",
        conditions=("rvol < 1.0", "market_regime == RANGE"),
        average_net_pnl=-12.5,
        total_net_pnl=-62.5,
        detail="Loss clustering in low RVOL breakouts.",
    )


@pytest.fixture
def clean_eval_dataset() -> pd.DataFrame:
    rows = []
    base_ts = pd.Timestamp("2025-01-01 09:15:00", tz="UTC")
    for i in range(60):
        ts = base_ts + pd.Timedelta(minutes=5 * i)
        # Low-RVOL losses (rvol 1.05) filtered out by candidate (min RVOL 1.15) but taken by baseline (min RVOL 1.0)
        if i % 4 == 0:
            rvol = 1.05
            pnl = -0.0050
        else:
            rvol = 1.30
            pnl = 0.0035
        rows.append({
            "timestamp": ts.isoformat(),
            "symbol": "ITC",
            "rvol": rvol,
            "regime": "TREND_UP",
            "regime_probability": 0.80,
            "prediction_prob": 0.70,
            "prediction_margin": 0.25,
            "expected_value": 0.0040,
            "cost_fraction": 0.0005,
            "return": pnl,
            "label": 1 if pnl > 0 else 0,
            "feature_rvol": rvol,
        })
    return pd.DataFrame(rows)


# ============================================================================
# P19.1: Candidate Generation
# ============================================================================

class TestP19_1_CandidateGeneration:
    def test_candidate_generation_with_falsifiable_hypothesis_and_acceptance_criteria(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
    ) -> None:
        engine = CandidateImprovementEngine()
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)

        proposal = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=experiment_def,
            candidate_id="CAND-P19-001",
            expected_benefit="Reduce false breakout losses by 30%",
            failure_conditions=("OOS net PnL < baseline", "Max drawdown > 0.05"),
            acceptance_criteria=("Net PnL > baseline", "Sample size >= 10 trades"),
        )

        assert proposal.candidate_id == "CAND-P19-001"
        assert proposal.status is CandidateStatus.PROPOSED
        assert proposal.expected_benefit == "Reduce false breakout losses by 30%"
        assert proposal.failure_conditions == ("OOS net PnL < baseline", "Max drawdown > 0.05")
        assert proposal.acceptance_criteria == ("Net PnL > baseline", "Sample size >= 10 trades")
        assert len(proposal.fingerprint) == 64

    def test_rejection_of_unfalsifiable_hypothesis(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
    ) -> None:
        engine = CandidateImprovementEngine()
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)

        with pytest.raises(ValueError, match="falsifiable"):
            engine.propose(
                learning_experience,
                baseline_strategy_fingerprint=baseline_fp,
                parameter_changes={"baseline.minimum_rvol": 1.15},
                experiment_definition=experiment_def,
                candidate_id="CAND-UNFALSIFIABLE",
                hypothesis="This strategy is guaranteed profit and always profitable under all conditions",
                failure_conditions=(),  # No testable failure criteria supplied
            )

    def test_frozen_baseline_immutability_during_proposal(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
    ) -> None:
        engine = CandidateImprovementEngine()
        baseline_fp_before = engine.strategy_config_fingerprint(baseline_strategy)
        rvol_before = baseline_strategy.baseline.minimum_rvol

        _ = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp_before,
            parameter_changes={"baseline.minimum_rvol": 1.25},
            experiment_definition=experiment_def,
            candidate_id="CAND-IMMUTABLE",
        )

        assert baseline_strategy.baseline.minimum_rvol == rvol_before
        assert engine.strategy_config_fingerprint(baseline_strategy) == baseline_fp_before

    def test_rejection_of_missing_trade_ids_evidence(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
    ) -> None:
        engine = CandidateImprovementEngine()
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)
        exp_no_trades = LearningExperience(
            pattern=LearningPattern.LOSS,
            source_trade_ids=(),  # Untraceable
            evidence_count=1,
        )

        with pytest.raises(ValueError, match="source_trade_ids"):
            engine.propose(
                exp_no_trades,
                baseline_strategy_fingerprint=baseline_fp,
                parameter_changes={"baseline.minimum_rvol": 1.15},
                experiment_definition=experiment_def,
                candidate_id="CAND-NO-TRADES",
            )

    def test_rejection_of_zero_count_evidence(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
    ) -> None:
        engine = CandidateImprovementEngine()
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)
        exp_zero_count = LearningExperience(
            pattern=LearningPattern.LOSS,
            source_trade_ids=("T-1",),
            evidence_count=0,  # Insufficient
        )

        with pytest.raises(ValueError, match="evidence count"):
            engine.propose(
                exp_zero_count,
                baseline_strategy_fingerprint=baseline_fp,
                parameter_changes={"baseline.minimum_rvol": 1.15},
                experiment_definition=experiment_def,
                candidate_id="CAND-ZERO-COUNT",
            )

    def test_rejection_of_post_cutoff_evidence_at_intake(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
    ) -> None:
        from self_learning.contracts import LearningEvidence
        engine = CandidateImprovementEngine()

        evidence = LearningEvidence(
            evidence_id="LE-FUTURE-001",
            pattern="LOSS",
            error_class="OUTCOME_LOSS",
            source_trade_ids=("T-99",),
            evidence_count=1,
            population_count=1,
            occurrence_rate=1.0,
            confidence=0.9,
            average_reward=-10.0,
            rationale="Future trade evidence",
        )
        setattr(evidence, "timestamp", "2025-06-01T00:00:00+00:00")

        with pytest.raises(ValueError, match="look-ahead violation"):
            engine.propose_from_learning_evidence(
                evidence,
                baseline_strategy=baseline_strategy,
                experiment_definition=experiment_def,
                candidate_id="CAND-FUTURE-EV",
                parameter_changes={"baseline.minimum_rvol": 1.15},
                causal_cutoff="2025-01-01T00:00:00+00:00",
            )


# ============================================================================
# P19.2: Candidate Mutation Controls
# ============================================================================

class TestP19_2_CandidateMutationControls:
    def test_rejection_of_forbidden_risk_and_broker_parameters(self) -> None:
        forbidden_attempts = [
            ("risk_limit", 0.02),
            ("position_size", 100),
            ("stop_loss_pct", 0.01),
            ("broker_token", "SECRET123"),
            ("live_execution_enabled", True),
            ("kill_switch_override", True),
            ("model_weights", "/path/to/weights"),
        ]

        for key, val in forbidden_attempts:
            with pytest.raises(ValueError, match="Forbidden parameter field|forbidden candidate change field"):
                validate_parameter_bounds(key, val)

    def test_parameter_boundary_and_type_enforcement(self) -> None:
        # Invalid RVOL <= 0
        with pytest.raises(ValueError, match="positive"):
            validate_parameter_bounds("baseline.minimum_rvol", 0.0)

        # Invalid regime probability > 1.0
        with pytest.raises(ValueError, match=r"\[0\.0, 1\.0\]"):
            validate_parameter_bounds("baseline.minimum_regime_probability", 1.5)

        # Invalid prediction max age <= 0
        with pytest.raises(ValueError, match="positive integer"):
            validate_parameter_bounds("prediction_max_age_seconds", -10)

        # Valid fields pass without error
        validate_parameter_bounds("baseline.minimum_rvol", 1.15)
        validate_parameter_bounds("prediction_min_probability", 0.70)
        validate_parameter_bounds("allowed_regimes", ["TREND_UP", "RANGE"])
        validate_parameter_bounds("require_prediction_direction_alignment", True)


# ============================================================================
# P19.3: Experiment Registry Integration
# ============================================================================

class TestP19_3_ExperimentRegistryIntegration:
    def test_idempotent_candidate_registration(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
    ) -> None:
        engine = CandidateImprovementEngine()
        store = CandidateImprovementStore(":memory:")
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)

        proposal = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=experiment_def,
            candidate_id="CAND-IDEMPOTENT-001",
        )

        saved1 = store.save_proposal(proposal)
        saved2 = store.save_proposal(proposal)  # Idempotent write
        assert saved1.fingerprint == saved2.fingerprint
        assert store.count() == 1

    def test_rejection_of_conflicting_candidate_identity(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
    ) -> None:
        engine = CandidateImprovementEngine()
        store = CandidateImprovementStore(":memory:")
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)

        p1 = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=experiment_def,
            candidate_id="CAND-CONFLICT-001",
        )
        store.save_proposal(p1)

        # Second candidate with same ID but different mutation
        exp_def2 = ExperimentDefinition(
            experiment_id="EXP-P19-AUDIT",
            research_question="Q",
            hypothesis="H",
            failure_criterion="F",
            dataset_version="DATA-v1.0",
            code_version="GIT-abc1234",
            period_start="2025-01-01",
            period_end="2026-01-01",
            symbols=("ITC",),
            method="backtest_oos_walk_forward",
            allowed_change=("baseline.minimum_rvol",),
        )
        p2 = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.25},
            experiment_definition=exp_def2,
            candidate_id="CAND-CONFLICT-001",
        )

        with pytest.raises(DuplicateCandidateError, match="already exists with different fingerprint"):
            store.save_proposal(p2)


# ============================================================================
# P19.4: Automated 5-Stage Validation Orchestration
# ============================================================================

class TestP19_4_AutomatedValidationOrchestration:
    def test_successful_five_stage_validation(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
        clean_eval_dataset: pd.DataFrame,
    ) -> None:
        engine = CandidateImprovementEngine()
        evaluator = CandidateEvaluator(CandidateEvaluationSpec(minimum_trades=5))
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)

        candidate = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=experiment_def,
            candidate_id="CAND-5STAGE-PASS",
        )

        cand_cfg = engine.materialize_strategy_config(candidate, baseline_strategy)
        report = evaluator.evaluate(
            candidate,
            baseline_strategy,
            cand_cfg,
            clean_eval_dataset,
        )

        assert report.decision is CandidateStatus.ELIGIBLE_FOR_REVIEW
        assert report.passed is True
        assert len(report.stage_results) == 5

        for stage in (
            CandidateValidationStage.BACKTEST,
            CandidateValidationStage.LEAKAGE_AUDIT,
            CandidateValidationStage.OUT_OF_SAMPLE,
            CandidateValidationStage.WALK_FORWARD,
            CandidateValidationStage.PAPER_TRADING,
        ):
            assert stage.value in report.stage_results
            stage_res = report.stage_results[stage.value]
            assert isinstance(stage_res, StageValidationResult)
            assert stage_res.passed is True
            assert stage_res.status == "PASSED"

    def test_leakage_detection_triggers_fail_closed_blocked_across_stages(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
        clean_eval_dataset: pd.DataFrame,
    ) -> None:
        engine = CandidateImprovementEngine()
        evaluator = CandidateEvaluator()
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)

        # Set causal cutoff in the past relative to dataset timestamps
        candidate = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=experiment_def,
            candidate_id="CAND-LEAK-BLOCK",
            causal_cutoff="2024-12-31T23:59:59+00:00",
        )

        cand_cfg = engine.materialize_strategy_config(candidate, baseline_strategy)
        report = evaluator.evaluate(
            candidate,
            baseline_strategy,
            cand_cfg,
            clean_eval_dataset,
        )

        assert report.decision is CandidateStatus.BLOCKED
        assert report.passed is False
        assert report.stage_results[CandidateValidationStage.LEAKAGE_AUDIT.value].status == "BLOCKED"
        assert report.stage_results[CandidateValidationStage.PAPER_TRADING.value].status == "SKIPPED_PREREQUISITE_FAILED"


# ============================================================================
# P19.5: Candidate Comparison and Ranking
# ============================================================================

class TestP19_5_CandidateComparisonAndRanking:
    def test_multi_metric_ranking_with_uncertainty_penalty(self) -> None:
        base_metrics = CandidateComparisonMetrics(
            net_pnl=0.010,
            expectancy=0.001,
            max_drawdown=0.020,
            trade_count=50,
            win_rate=0.55,
            profit_factor=1.5,
        )

        # Candidate A: strong metrics with adequate sample size (50 trades)
        cand_a_metrics = CandidateComparisonMetrics(
            net_pnl=0.025,
            expectancy=0.002,
            max_drawdown=0.018,
            trade_count=50,
            win_rate=0.62,
            profit_factor=2.0,
        )
        report_a = CandidateComparisonReport(
            candidate_id="CAND-A-HIGH-N",
            baseline_fingerprint="base_fp_123",
            candidate_fingerprint="cand_a_fp_123",
            baseline_metrics=base_metrics,
            candidate_metrics=cand_a_metrics,
            leakage_passed=True,
            oos_passed=True,
            walk_forward_passed=True,
            sample_size_passed=True,
            decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        )

        # Candidate B: slightly higher PnL but very small sample size (10 trades -> uncertainty penalty)
        cand_b_metrics = CandidateComparisonMetrics(
            net_pnl=0.028,
            expectancy=0.0028,
            max_drawdown=0.019,
            trade_count=10,
            win_rate=0.60,
            profit_factor=1.9,
        )
        report_b = CandidateComparisonReport(
            candidate_id="CAND-B-LOW-N",
            baseline_fingerprint="base_fp_123",
            candidate_fingerprint="cand_b_fp_123",
            baseline_metrics=base_metrics,
            candidate_metrics=cand_b_metrics,
            leakage_passed=True,
            oos_passed=True,
            walk_forward_passed=True,
            sample_size_passed=True,
            decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        )

        ranker = CandidateRanker(min_sample_size=30)
        ranking_report = ranker.rank((report_a, report_b))

        assert len(ranking_report.rankings) == 2
        # Candidate A ranks #1 because Candidate B is penalized for low sample size
        assert ranking_report.rankings[0].candidate_id == "CAND-A-HIGH-N"
        assert ranking_report.rankings[0].rank == 1
        assert ranking_report.rankings[1].candidate_id == "CAND-B-LOW-N"
        assert ranking_report.rankings[1].uncertainty_penalty > 0.0

        # Mandatory forward-looking risk disclaimer
        assert "Superior historical backtest or out-of-sample results do not guarantee" in ranking_report.disclaimer


# ============================================================================
# P19.6 & P19.7: Candidate Lifecycle & Governance Boundaries
# ============================================================================

class TestP19_6_P19_7_LifecycleAndGovernanceBoundaries:
    def test_lifecycle_transition_validations(self) -> None:
        # Valid progression
        assert can_transition(CandidateStatus.RESEARCH, CandidateStatus.CANDIDATE) is True
        assert can_transition(CandidateStatus.CANDIDATE, CandidateStatus.VALIDATING) is True
        assert can_transition(CandidateStatus.VALIDATING, CandidateStatus.PAPER) is True
        assert can_transition(CandidateStatus.PAPER, CandidateStatus.PROMOTION_REVIEW) is True
        assert can_transition(CandidateStatus.PROMOTION_REVIEW, CandidateStatus.APPROVED) is True

        # Illegal backward transition from terminal state
        assert can_transition(CandidateStatus.REJECTED, CandidateStatus.CANDIDATE) is False
        assert can_transition(CandidateStatus.BLOCKED, CandidateStatus.APPROVED) is False
        with pytest.raises(ValueError, match="Illegal candidate lifecycle transition"):
            validate_lifecycle_transition(CandidateStatus.REJECTED, CandidateStatus.APPROVED)

    def test_live_broker_locked_invariant_is_strictly_enforced(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # By default, assert_live_broker_locked passes when locked
        assert_live_broker_locked()

        # If live broker is unlocked anywhere, fails closed immediately
        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
        with pytest.raises(LiveTradingLockedError, match="CRITICAL GOVERNANCE VIOLATION"):
            assert_live_broker_locked()


# ============================================================================
# P19.8: Monitoring & Learning Engine Integration
# ============================================================================

class TestP19_8_MonitoringAndLearningIntegration:
    def test_monitoring_telemetry_emission(self) -> None:
        report = CandidateComparisonReport(
            candidate_id="CAND-TEL-001",
            baseline_fingerprint="base_fp",
            candidate_fingerprint="cand_fp",
            baseline_metrics=CandidateComparisonMetrics(0.01, 0.001, 0.02, 20, 0.5, 1.2),
            candidate_metrics=CandidateComparisonMetrics(0.03, 0.0015, 0.015, 20, 0.65, 1.8),
            leakage_passed=True,
            oos_passed=True,
            walk_forward_passed=True,
            sample_size_passed=True,
            decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        )

        snapshot = CandidateTelemetryEmitter.emit_monitoring_telemetry(report)
        assert snapshot.trades == 20
        assert snapshot.wins == 13
        assert snapshot.net_pnl == 0.03

    def test_learning_feedback_emission_on_failed_candidate(
        self,
        baseline_strategy: StrategyConfig,
        experiment_def: ExperimentDefinition,
        learning_experience: LearningExperience,
    ) -> None:
        engine = CandidateImprovementEngine()
        baseline_fp = engine.strategy_config_fingerprint(baseline_strategy)
        candidate = engine.propose(
            learning_experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes={"baseline.minimum_rvol": 1.15},
            experiment_definition=experiment_def,
            candidate_id="CAND-FAIL-FEEDBACK",
        )

        failed_report = CandidateComparisonReport(
            candidate_id=candidate.candidate_id,
            baseline_fingerprint=baseline_fp,
            candidate_fingerprint=candidate.fingerprint,
            baseline_metrics=CandidateComparisonMetrics(0.01, 0.001, 0.02, 20, 0.5, 1.2),
            candidate_metrics=CandidateComparisonMetrics(-0.01, -0.0005, 0.05, 20, 0.35, 0.8),
            leakage_passed=True,
            oos_passed=False,
            walk_forward_passed=False,
            sample_size_passed=True,
            decision=CandidateStatus.REJECTED,
            rejection_reasons=("MAX_DRAWDOWN_EXCEEDED: candidate 0.0500 > tolerance",),
        )

        feedback = CandidateTelemetryEmitter.emit_learning_feedback(candidate, failed_report)
        assert feedback is not None
        assert isinstance(feedback, LearningExperience)
        assert feedback.pattern is LearningPattern.COST_DRAG
        assert "MAX_DRAWDOWN_EXCEEDED" in feedback.rationale
        assert "CAND-FAIL-FEEDBACK" in feedback.detail
