"""Comprehensive test suite for Phase 4.5 — Candidate Governance Bridge & Promotion Adapter.

Validates:
1. Governance Contracts & Deterministic SHA-256 Fingerprints
2. Evidence Bundle Construction & Provenance Integrity
3. Statistical Governance Gate (Phase 4.4 Multiple Testing Defense Integration)
4. Governance Eligibility Engine (Fail-closed evaluation, 5-stage validation)
5. Governance Review Adapter (Submission, idempotency, duplicate protection)
6. Explicit Human Approval Boundary (Role enforcement, dual authorization, no bot/autonomous approval)
7. Strategy Registry Integration (Handoff to StrategyRegistry, baseline immutability)
8. Append-Only Audit Trail (Thread-safe JSONL persistence & recovery)
9. Desktop API Endpoints (/api/governance/*)
10. Strict Safety Invariants (Broker locked, Risk frozen, Partition 4 sealed, zero eval/exec)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
import time
import urllib.request
import pytest

from candidate_improvement.champion_controller import assert_live_broker_locked
from desktop.server import create_desktop_server
from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from candidate_improvement.models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    CandidateValidationStage,
    StageValidationResult,
)
from candidate_improvement.store import CandidateImprovementStore
from research.hypothesis.candidate_governance import (
    CandidateEvidenceRecord,
    EvidenceBundleBuilder,
    ExperimentEvidenceRecord,
    GovernanceAuditRecord,
    GovernanceAuditStore,
    GovernanceDecision,
    GovernanceDecisionOutcome,
    GovernanceEligibilityEngine,
    GovernanceEligibilityResult,
    GovernanceEligibilityStatus,
    GovernanceEvidenceBundle,
    GovernancePolicy,
    GovernanceReviewAdapter,
    GovernanceReviewRequest,
    HumanGovernanceReviewer,
    PromotionAuthorization,
    ResearchEvidenceRecord,
    StatisticalEvidenceRecord,
    StatisticalGovernanceGate,
    StrategyRegistryPromotionAdapter,
)
from research.hypothesis.experiment_models import (
    AggregateExperimentMetrics,
    ExperimentExecutionRecord,
    ExperimentSpecification,
    ExperimentVerdict,
    FoldMetricResult,
)
from research.hypothesis.models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisStatus,
    RuleCondition,
    StrategyHypothesis,
)
from research.hypothesis.opportunity import (
    OpportunityStatus,
    StrategyOpportunity,
    compute_evidence_fingerprint,
)
from research.hypothesis.statistical_assessment import (
    DSRResult,
    FDRTrialResult,
    PSRResult,
    ReturnMoments,
    StatisticalAssessmentRecord,
    StatisticalAssessmentStore,
    StatisticalVerdict,
)
from trading.risk.engine import RiskConfig
from trading.strategy.models import StrategyConfig
from trading.strategy.registry import (
    STRATEGY_APPROVED,
    STRATEGY_CANDIDATE,
    StrategyRegistration,
    StrategyRegistry,
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def sample_policy() -> GovernancePolicy:
    return GovernancePolicy(
        policy_id="POL-TEST-001",
        policy_version="gov_policy_v4.5",
        required_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        min_distinct_reviewers=2,
        require_statistical_assessment=True,
        require_dsr_pass=True,
        min_dsr_value=0.95,
        require_fdr_control=True,
        max_fdr_q=0.05,
        require_5_stage_validation=True,
        max_evidence_age_hours=72.0,
        allow_single_reviewer=False,
    )


@pytest.fixture
def sample_opportunity() -> StrategyOpportunity:
    now_dt = datetime.now(timezone.utc)
    fp = compute_evidence_fingerprint(
        category="MOMENTUM_BREAKOUT",
        symbols=["RELIANCE"],
        regimes=["BULL_TREND"],
        diagnostics=["DIAG-01"],
        research_docs=["DOC-01"],
        pattern="RVOL >= 1.25 continuation",
    )
    return StrategyOpportunity(
        opportunity_id="OPP-20261102-001",
        title="Momentum Volume Breakout",
        description="Empirical drift continuation post volume expansion.",
        opportunity_category="MOMENTUM_BREAKOUT",
        affected_symbols=("RELIANCE",),
        market_regimes=("BULL_TREND",),
        relevant_timeframes=("5m",),
        originating_diagnostics=("DIAG-01",),
        research_document_ids=("DOC-01",),
        synthesis_ids=(),
        supporting_evidence=({"evidence_id": "EV-001"},),
        contradictory_evidence=(),
        observed_pattern="RVOL >= 1.25 continuation",
        potential_market_mechanism="Institutional order flow accumulation",
        occurrence_count=5,
        first_observed_at=now_dt - timedelta(days=2),
        last_observed_at=now_dt,
        evidence_confidence=0.88,
        recurrence_score=0.85,
        research_support_score=0.90,
        contradiction_score=0.05,
        priority_score=0.89,
        evidence_fingerprint=fp,
        source_fingerprints=("a" * 64,),
        status=OpportunityStatus.VALIDATED,
        created_at=now_dt - timedelta(days=1),
        updated_at=now_dt,
    )


@pytest.fixture
def sample_hypothesis(sample_opportunity: StrategyOpportunity) -> StrategyHypothesis:
    ev = EvidenceReference(
        evidence_id="EV-001",
        source_id="news",
        title="Breakout Evidence",
        available_at="2026-11-01T09:30:00+00:00",
        published_at="2026-11-01T09:15:00+00:00",
        provenance_hash="a" * 64,
        claim_type="VERIFIED_FACT",
    )
    crit = FalsificationCriterion(
        metric="sharpe_ratio",
        operator="<",
        threshold=1.0,
        rationale="Fails if Sharpe < 1.0",
    )
    return StrategyHypothesis(
        hypothesis_id="HYP-20261102-001",
        version="1.0.0",
        title="Momentum Volume Continuation",
        research_question="Does high RVOL lead to persistent 5m drift?",
        target_symbol="RELIANCE",
        hypothesis_statement="RVOL >= 1.25 increases win rate past 55%",
        rationale="Order flow accumulation",
        expected_edge="Expected win rate >= 55%",
        status=HypothesisStatus.VALIDATED,
        evidence_references=(ev,),
        invalidation_criteria=(crit,),
        created_at="2026-11-01T10:15:00+00:00",
    )


@pytest.fixture
def sample_experiment(sample_hypothesis: StrategyHypothesis) -> ExperimentExecutionRecord:
    agg = AggregateExperimentMetrics(
        total_trades=35,
        winning_trades=22,
        losing_trades=13,
        gross_pnl=14000.0,
        net_pnl=12500.0,
        net_return_pct=0.125,
        win_rate=0.62,
        profit_factor=2.1,
        expectancy=25.0,
        average_win=700.0,
        average_loss=350.0,
        max_drawdown=0.08,
        drawdown_duration_bars=15,
        sharpe_ratio=1.92,
        sortino_ratio=2.45,
        total_transaction_costs=1500.0,
        cost_drag_ratio=0.107,
        turnover=1.5,
        positive_fold_ratio=1.0,
        fold_pnl_dispersion=0.05,
        best_fold_net_pnl=4000.0,
        worst_fold_net_pnl=2000.0,
        regime_breakdown={},
        symbol_breakdown={},
    )
    fold = FoldMetricResult(
        fold_id=1,
        trade_count=10,
        winning_trades=6,
        losing_trades=4,
        gross_pnl=3500.0,
        net_pnl=3000.0,
        win_rate=0.60,
        profit_factor=2.0,
        expectancy=20.0,
        max_drawdown=0.05,
        total_fees=300.0,
        total_slippage=200.0,
        turnover=0.5,
        holding_minutes_avg=25.0,
    )
    spec = ExperimentSpecification(
        experiment_id="EXP-20261102-001",
        hypothesis_id=sample_hypothesis.hypothesis_id,
        hypothesis_version=sample_hypothesis.version,
        hypothesis_fingerprint=sample_hypothesis.fingerprint(),
        experiment_version="1.0.0",
        symbol_universe=("RELIANCE",),
        timeframe="5m",
        feature_requirements=(),
        entry_conditions=(),
        exit_conditions=(),
        cost_model_version="v1.0",
        execution_assumptions={},
        partition_policy="PURGED_CHRONOLOGICAL",
        walk_forward_policy={},
        purge_policy="PURGE",
        embargo_policy="EMBARGO",
        evaluation_metrics=("sharpe_ratio",),
        falsification_criteria=(),
        dataset_fingerprint="b" * 64,
        random_seed=42,
        created_at="2026-11-01T10:20:00+00:00",
    )
    return ExperimentExecutionRecord(
        experiment_id="EXP-20261102-001",
        specification=spec,
        verdict=ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
        folds=(),
        fold_results=(fold,),
        aggregate_metrics=agg,
        falsification_evaluations=(),
        dataset_fingerprint="b" * 64,
        specification_fingerprint="c" * 64,
        executed_at="2026-11-01T10:30:00+00:00",
        execution_duration_seconds=12.5,
        result_fingerprint="c" * 64,
        rejection_reasons=(),
    )


@pytest.fixture
def sample_statistical_assessment(sample_experiment: ExperimentExecutionRecord) -> StatisticalAssessmentRecord:
    mom = ReturnMoments(
        sample_size=35,
        mean=0.0015,
        std_dev=0.01,
        variance=0.0001,
        skewness=-0.15,
        kurtosis_pearson=3.2,
        kurtosis_excess=0.2,
        autocorrelation_lag1=0.02,
        effective_sample_size=35.0,
        sharpe_ratio=1.92,
        is_normal=True,
    )
    psr = PSRResult(
        observed_sharpe=1.92,
        benchmark_sharpe=0.0,
        sample_size=35,
        skewness=-0.15,
        kurtosis_pearson=3.2,
        kurtosis_excess=0.2,
        psr_probability=0.97,
        z_stat=1.88,
        is_statistically_significant=True,
        formula_version="1.0.0",
        validation_status="VALID",
    )
    dsr = DSRResult(
        observed_sharpe=1.92,
        benchmark_sharpe=0.0,
        expected_max_sharpe=1.10,
        raw_trials_count=10,
        effective_trials_count=6.5,
        sample_size=35,
        skewness=-0.15,
        kurtosis_pearson=3.2,
        kurtosis_excess=0.2,
        psr_probability=0.97,
        dsr_probability=0.965,
        z_stat=1.85,
        is_statistically_significant=True,
        formula_version="1.0.0",
        dependence_method="FROBENIUS_CORRELATION",
        sensitivity_table={},
        input_fingerprint="a" * 64,
        validation_status="VALID",
        decision_threshold=0.95,
    )
    fdr = FDRTrialResult(
        trial_id="TRIAL-001",
        rank=1,
        raw_p_value=0.002,
        bh_threshold=0.05,
        by_threshold=0.01,
        bh_q_value=0.015,
        by_q_value=0.035,
        bh_rejected=True,
        by_rejected=True,
        observed_sharpe=1.92,
        sample_size=35,
        null_hypothesis="mu <= 0",
    )
    return StatisticalAssessmentRecord(
        assessment_id="STAT-20261102-001",
        trial_id="TRIAL-001",
        family_id="FAM-20261102-01",
        experiment_id=sample_experiment.experiment_id,
        hypothesis_id=sample_experiment.specification.hypothesis_id,
        experiment_result_fingerprint=sample_experiment.result_fingerprint,
        return_series_fingerprint="d" * 64,
        family_fingerprint="e" * 64,
        sample_size=35,
        moments=mom,
        psr_result=psr,
        dsr_result=dsr,
        fdr_trial_result=fdr,
        verdict=StatisticalVerdict.STATISTICALLY_ROBUST,
        explanation="Strategy statistically robust under DSR and BY-FDR controls.",
        limitations=("5m bars only",),
        assessment_fingerprint="f" * 64,
        created_at="2026-11-01T10:45:00+00:00",
    )


@pytest.fixture
def sample_candidate_proposal() -> CandidateImprovementProposal:
    return CandidateImprovementProposal(
        candidate_id="CAND-20261102-001",
        status=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        hypothesis="Tighter RVOL filter reduces bad momentum entries",
        rationale="Order flow edge substantiated by walk-forward folds",
        source_learning_fingerprint="1" * 64,
        source_trade_ids=("TR-001", "TR-002"),
        baseline_strategy_fingerprint="2" * 64,
        parameter_changes=(("baseline.minimum_rvol", "1.25"),),
        experiment_definition_fingerprint="3" * 64,
        evidence_confidence=0.88,
        evidence_count=2,
        parent_version="STRAT-v1.0",
        candidate_strategy_fingerprint="4" * 64,
        source_evidence_ids=("EV-001",),
        strategy_version="STRAT-v1.1",
        experiment_id="EXP-20261102-001",
        created_at="2026-11-01T11:00:00+00:00",
    )


@pytest.fixture
def sample_comparison_report(sample_candidate_proposal: CandidateImprovementProposal) -> CandidateComparisonReport:
    b_metrics = CandidateComparisonMetrics(
        net_pnl=5000.0,
        expectancy=10.0,
        max_drawdown=0.12,
        trade_count=30,
        win_rate=0.52,
        profit_factor=1.4,
    )
    c_metrics = CandidateComparisonMetrics(
        net_pnl=12500.0,
        expectancy=25.0,
        max_drawdown=0.08,
        trade_count=35,
        win_rate=0.62,
        profit_factor=2.1,
    )
    stages = {
        CandidateValidationStage.BACKTEST.value: StageValidationResult(
            stage=CandidateValidationStage.BACKTEST,
            passed=True,
            status="PASSED",
        ),
        CandidateValidationStage.LEAKAGE_AUDIT.value: StageValidationResult(
            stage=CandidateValidationStage.LEAKAGE_AUDIT,
            passed=True,
            status="PASSED",
        ),
        CandidateValidationStage.OUT_OF_SAMPLE.value: StageValidationResult(
            stage=CandidateValidationStage.OUT_OF_SAMPLE,
            passed=True,
            status="PASSED",
        ),
        CandidateValidationStage.WALK_FORWARD.value: StageValidationResult(
            stage=CandidateValidationStage.WALK_FORWARD,
            passed=True,
            status="PASSED",
        ),
        CandidateValidationStage.PAPER_TRADING.value: StageValidationResult(
            stage=CandidateValidationStage.PAPER_TRADING,
            passed=True,
            status="PASSED",
        ),
    }
    return CandidateComparisonReport(
        candidate_id=sample_candidate_proposal.candidate_id,
        baseline_fingerprint="2" * 64,
        candidate_fingerprint=sample_candidate_proposal.fingerprint,
        baseline_metrics=b_metrics,
        candidate_metrics=c_metrics,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        stage_results=stages,
        created_at="2026-11-01T11:05:00+00:00",
    )


# ============================================================================
# 1. Governance Contracts & Fingerprint Tests
# ============================================================================

def test_governance_policy_immutability_and_fingerprint(sample_policy: GovernancePolicy):
    fp1 = sample_policy.fingerprint
    assert len(fp1) == 64
    assert fp1 == sample_policy.fingerprint

    # Validation errors
    with pytest.raises(ValueError, match="policy_id must be non-empty"):
        GovernancePolicy(policy_id="")
    with pytest.raises(ValueError, match="required_roles must not be empty"):
        GovernancePolicy(required_roles=())
    with pytest.raises(ValueError, match="dual authorization requires min_distinct_reviewers >= 2"):
        GovernancePolicy(allow_single_reviewer=False, min_distinct_reviewers=1)


def test_governance_contracts_sha256_and_timestamp_validation(
    sample_candidate_proposal: CandidateImprovementProposal,
):
    now_utc = datetime.now(timezone.utc).isoformat()
    # Bad SHA-256
    with pytest.raises(ValueError, match="candidate_fingerprint must be a valid 64-character SHA-256"):
        GovernanceReviewRequest(
            review_request_id="REV-01",
            candidate_id="CAND-01",
            candidate_version="v1",
            candidate_fingerprint="bad_sha",
            bundle_id="BUN-01",
            bundle_fingerprint="a" * 64,
            eligibility_id="ELIG-01",
            eligibility_fingerprint="b" * 64,
            statistical_assessment_id="STAT-01",
            statistical_assessment_fingerprint="c" * 64,
            created_at=now_utc,
        )

    # Bad timestamp (naive)
    with pytest.raises(ValueError, match="created_at must be timezone-aware ISO-8601"):
        GovernanceReviewRequest(
            review_request_id="REV-01",
            candidate_id="CAND-01",
            candidate_version="v1",
            candidate_fingerprint="a" * 64,
            bundle_id="BUN-01",
            bundle_fingerprint="b" * 64,
            eligibility_id="ELIG-01",
            eligibility_fingerprint="c" * 64,
            statistical_assessment_id="STAT-01",
            statistical_assessment_fingerprint="d" * 64,
            created_at="2026-11-01 10:00:00",
        )


# ============================================================================
# 2. Evidence Bundle Construction & Provenance Tests
# ============================================================================

def test_evidence_bundle_builder_complete_flow(
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
):
    bundle = EvidenceBundleBuilder.build(
        bundle_id="BUNDLE-TEST-001",
        opportunity=sample_opportunity,
        hypothesis=sample_hypothesis,
        experiment=sample_experiment,
        statistical_assessment=sample_statistical_assessment,
        candidate_proposal=sample_candidate_proposal,
        comparison_report=sample_comparison_report,
        policy=sample_policy,
        created_at="2026-11-01T11:10:00+00:00",
    )
    assert bundle.bundle_id == "BUNDLE-TEST-001"
    assert bundle.candidate_id == sample_candidate_proposal.candidate_id
    assert len(bundle.bundle_fingerprint) == 64
    assert bundle.research_evidence.opportunity_id == sample_opportunity.opportunity_id
    assert bundle.experiment_evidence.experiment_id == sample_experiment.experiment_id
    assert bundle.statistical_evidence.assessment_id == sample_statistical_assessment.assessment_id
    assert bundle.candidate_evidence.leakage_passed is True


def test_evidence_bundle_builder_fails_on_lineage_mismatch(
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
):
    # Experiment hypothesis_id does not match
    bad_spec = ExperimentSpecification(
        experiment_id="EXP-BAD",
        hypothesis_id="HYP-OTHER",
        hypothesis_version="1.0.0",
        hypothesis_fingerprint="a" * 64,
        experiment_version="1.0.0",
        symbol_universe=("RELIANCE",),
        timeframe="5m",
        feature_requirements=(),
        entry_conditions=(),
        exit_conditions=(),
        cost_model_version="v1.0",
        execution_assumptions={},
        partition_policy="PURGED_CHRONOLOGICAL",
        walk_forward_policy={},
        purge_policy="PURGE",
        embargo_policy="EMBARGO",
        evaluation_metrics=("sharpe_ratio",),
        falsification_criteria=(),
        dataset_fingerprint="b" * 64,
        random_seed=42,
        created_at="2026-11-01T10:20:00+00:00",
    )
    bad_exp = ExperimentExecutionRecord(
        experiment_id="EXP-BAD",
        specification=bad_spec,
        verdict=ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
        folds=(),
        fold_results=sample_experiment.fold_results,
        aggregate_metrics=sample_experiment.aggregate_metrics,
        falsification_evaluations=(),
        dataset_fingerprint="b" * 64,
        specification_fingerprint="c" * 64,
        executed_at="2026-11-01T10:30:00+00:00",
        execution_duration_seconds=10.0,
        result_fingerprint="c" * 64,
        rejection_reasons=(),
    )
    with pytest.raises(ValueError, match="experiment hypothesis_id.*does not match"):
        EvidenceBundleBuilder.build(
            bundle_id="BUNDLE-MISMATCH",
            opportunity=sample_opportunity,
            hypothesis=sample_hypothesis,
            experiment=bad_exp,
            statistical_assessment=sample_statistical_assessment,
            candidate_proposal=sample_candidate_proposal,
            comparison_report=sample_comparison_report,
            policy=sample_policy,
        )


# ============================================================================
# 3. Statistical Governance Gate Tests
# ============================================================================

def test_statistical_governance_gate_success(
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    store_file = tmp_path / "stat_assessments.jsonl"
    stat_store = StatisticalAssessmentStore(store_file)
    stat_store.save(sample_statistical_assessment)

    gate = StatisticalGovernanceGate(stat_store)
    stat_ev = StatisticalEvidenceRecord(
        assessment_id=sample_statistical_assessment.assessment_id,
        assessment_fingerprint=sample_statistical_assessment.assessment_fingerprint,
        family_id=sample_statistical_assessment.family_id,
        family_fingerprint=sample_statistical_assessment.family_fingerprint,
        sample_size=sample_statistical_assessment.sample_size,
        psr=sample_statistical_assessment.psr_result.psr_probability,
        dsr=sample_statistical_assessment.dsr_result.dsr_probability,
        effective_trials=sample_statistical_assessment.dsr_result.effective_trials_count,
        bh_q_value=0.015,
        by_q_value=0.035,
        verdict=sample_statistical_assessment.verdict.value,
        statistical_limitations=(),
        created_at=sample_statistical_assessment.created_at,
    )
    passed, issues = gate.evaluate(stat_ev, sample_policy)
    assert passed is True
    assert len(issues) == 0


def test_statistical_governance_gate_fails_unpersisted_or_weak(
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    store_file = tmp_path / "stat_empty.jsonl"
    stat_store = StatisticalAssessmentStore(store_file)
    gate = StatisticalGovernanceGate(stat_store)

    stat_ev = StatisticalEvidenceRecord(
        assessment_id="UNPERSISTED",
        assessment_fingerprint="a" * 64,
        family_id="FAM-1",
        family_fingerprint="b" * 64,
        sample_size=35,
        psr=0.96,
        dsr=0.97,
        effective_trials=5.0,
        bh_q_value=0.01,
        by_q_value=0.02,
        verdict="STATISTICALLY_ROBUST",
        statistical_limitations=(),
        created_at=sample_statistical_assessment.created_at,
    )
    passed, issues = gate.evaluate(stat_ev, sample_policy)
    assert passed is False
    assert any("not found in persistent store" in i for i in issues)


# ============================================================================
# 4. Governance Eligibility Engine Tests
# ============================================================================

def test_eligibility_engine_eligible_candidate(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    stat_store = StatisticalAssessmentStore(tmp_path / "stats.jsonl")
    stat_store.save(sample_statistical_assessment)
    stat_gate = StatisticalGovernanceGate(stat_store)

    bundle = EvidenceBundleBuilder.build(
        bundle_id="BUN-ELIG-01",
        opportunity=sample_opportunity,
        hypothesis=sample_hypothesis,
        experiment=sample_experiment,
        statistical_assessment=sample_statistical_assessment,
        candidate_proposal=sample_candidate_proposal,
        comparison_report=sample_comparison_report,
        policy=sample_policy,
        created_at="2026-11-01T11:00:00+00:00",
    )
    eval_time = datetime.fromisoformat("2026-11-01T12:00:00+00:00")
    engine = GovernanceEligibilityEngine(sample_policy, stat_gate)
    result = engine.evaluate(sample_candidate_proposal, bundle, eval_time=eval_time)

    assert result.status == GovernanceEligibilityStatus.ELIGIBLE_FOR_REVIEW
    assert result.is_eligible is True
    assert len(result.blocking_issues) == 0


def test_eligibility_engine_stale_evidence_rejection(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    stat_store = StatisticalAssessmentStore(tmp_path / "stats.jsonl")
    stat_store.save(sample_statistical_assessment)
    stat_gate = StatisticalGovernanceGate(stat_store)

    bundle = EvidenceBundleBuilder.build(
        bundle_id="BUN-STALE-01",
        opportunity=sample_opportunity,
        hypothesis=sample_hypothesis,
        experiment=sample_experiment,
        statistical_assessment=sample_statistical_assessment,
        candidate_proposal=sample_candidate_proposal,
        comparison_report=sample_comparison_report,
        policy=sample_policy,
        created_at="2026-10-20T10:00:00+00:00",  # 12 days old
    )
    eval_time = datetime.fromisoformat("2026-11-01T10:00:00+00:00")
    engine = GovernanceEligibilityEngine(sample_policy, stat_gate)
    result = engine.evaluate(sample_candidate_proposal, bundle, eval_time=eval_time)

    assert result.status == GovernanceEligibilityStatus.STALE_EVIDENCE
    assert result.is_eligible is False
    assert any("exceeds policy maximum" in r for r in result.reasons)


# ============================================================================
# 5. Governance Review Adapter Tests
# ============================================================================

def test_governance_review_adapter_idempotency(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    stat_store = StatisticalAssessmentStore(tmp_path / "stats.jsonl")
    stat_store.save(sample_statistical_assessment)
    stat_gate = StatisticalGovernanceGate(stat_store)
    audit_store = GovernanceAuditStore(tmp_path / "gov_audit.jsonl")

    bundle = EvidenceBundleBuilder.build(
        bundle_id="BUN-REV-01",
        opportunity=sample_opportunity,
        hypothesis=sample_hypothesis,
        experiment=sample_experiment,
        statistical_assessment=sample_statistical_assessment,
        candidate_proposal=sample_candidate_proposal,
        comparison_report=sample_comparison_report,
        policy=sample_policy,
        created_at="2026-11-01T11:00:00+00:00",
    )
    engine = GovernanceEligibilityEngine(sample_policy, stat_gate)
    eval_time = datetime.fromisoformat("2026-11-01T11:00:00+00:00")
    eligibility = engine.evaluate(sample_candidate_proposal, bundle, eval_time=eval_time)

    adapter = GovernanceReviewAdapter(audit_store=audit_store)
    req1 = adapter.submit_for_review(sample_candidate_proposal, bundle, eligibility)
    assert req1.status == "PENDING_REVIEW"

    # Resubmission must be idempotent and return identical request
    req2 = adapter.submit_for_review(sample_candidate_proposal, bundle, eligibility)
    assert req1.fingerprint == req2.fingerprint


# ============================================================================
# 6. Explicit Human Approval Boundary Tests
# ============================================================================

def test_human_governance_reviewer_dual_authorization_success(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    audit_store = GovernanceAuditStore(tmp_path / "gov_audit.jsonl")
    reviewer = HumanGovernanceReviewer(sample_policy, audit_store)

    req = GovernanceReviewRequest(
        review_request_id="REV-DUAL-01",
        candidate_id=sample_candidate_proposal.candidate_id,
        candidate_version="v1.1",
        candidate_fingerprint=sample_candidate_proposal.fingerprint,
        bundle_id="BUN-01",
        bundle_fingerprint="a" * 64,
        eligibility_id="ELIG-01",
        eligibility_fingerprint="b" * 64,
        statistical_assessment_id="STAT-01",
        statistical_assessment_fingerprint="c" * 64,
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    dec1 = reviewer.record_decision(
        req,
        decision_id="DEC-01",
        reviewer_id="Dr. Alice Chen",
        reviewer_role="LEAD_RESEARCHER",
        outcome=GovernanceDecisionOutcome.APPROVED,
        rationale="Hypothesis sound, purged folds stable.",
    )
    dec2 = reviewer.record_decision(
        req,
        decision_id="DEC-02",
        reviewer_id="Marcus Vance",
        reviewer_role="RISK_OFFICER",
        outcome=GovernanceDecisionOutcome.APPROVED,
        rationale="Drawdown within 8%, friction capacity verified.",
    )

    auth = reviewer.evaluate_authorization(
        req,
        [dec1, dec2],
        authorization_id="AUTH-01",
        validation_reference="VAL-REF-01",
        evaluation_fingerprint="d" * 64,
        lineage_id="LIN-01",
    )
    assert auth.authorization_id == "AUTH-01"
    assert len(auth.decisions) == 2


def test_human_governance_reviewer_rejects_autonomous_or_bot(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    audit_store = GovernanceAuditStore(tmp_path / "gov_audit.jsonl")
    reviewer = HumanGovernanceReviewer(sample_policy, audit_store)

    req = GovernanceReviewRequest(
        review_request_id="REV-BOT-01",
        candidate_id=sample_candidate_proposal.candidate_id,
        candidate_version="v1.1",
        candidate_fingerprint=sample_candidate_proposal.fingerprint,
        bundle_id="BUN-01",
        bundle_fingerprint="a" * 64,
        eligibility_id="ELIG-01",
        eligibility_fingerprint="b" * 64,
        statistical_assessment_id="STAT-01",
        statistical_assessment_fingerprint="c" * 64,
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    with pytest.raises(ValueError, match="autonomous reviewer.*forbidden"):
        reviewer.record_decision(
            req,
            decision_id="DEC-BOT",
            reviewer_id="AutoPromotionBot",
            reviewer_role="LEAD_RESEARCHER",
            outcome=GovernanceDecisionOutcome.APPROVED,
            rationale="Auto approval",
        )


# ============================================================================
# 7. Strategy Registry Integration Tests
# ============================================================================

def test_strategy_registry_promotion_adapter_handoff(
    sample_candidate_proposal: CandidateImprovementProposal,
    tmp_path: Path,
):
    now_utc = datetime.now(timezone.utc).isoformat()
    dec = GovernanceDecision(
        decision_id="DEC-REG-01",
        review_request_id="REV-REG-01",
        candidate_id=sample_candidate_proposal.candidate_id,
        candidate_fingerprint=sample_candidate_proposal.fingerprint,
        bundle_fingerprint="a" * 64,
        reviewer_id="Dr. Alice Chen",
        reviewer_role="LEAD_RESEARCHER",
        outcome=GovernanceDecisionOutcome.APPROVED,
        rationale="Approved for registry",
        policy_version="gov_policy_v4.5",
        decision_timestamp=now_utc,
    )
    auth = PromotionAuthorization(
        authorization_id="AUTH-REG-01",
        candidate_id=sample_candidate_proposal.candidate_id,
        strategy_version="STRAT-v1.1",
        candidate_fingerprint=sample_candidate_proposal.fingerprint,
        bundle_fingerprint="a" * 64,
        validation_reference="VAL-001",
        evaluation_fingerprint="b" * 64,
        lineage_id="LIN-001",
        approval_reference="APP-001",
        evaluator="Dr. Alice Chen (LEAD_RESEARCHER)",
        decisions=(dec,),
        authorized_at=now_utc,
    )

    strat_cfg = StrategyConfig(strategy_version="STRAT-v1.1")
    registry = StrategyRegistry()
    adapter = StrategyRegistryPromotionAdapter(registry)

    approved = adapter.handoff_to_registry(auth, strat_cfg)
    assert approved.status == STRATEGY_APPROVED
    assert approved.config.strategy_version == "STRAT-v1.1"
    assert approved.approval_evaluator == "Dr. Alice Chen (LEAD_RESEARCHER)"
    assert len(registry.approved()) == 1


# ============================================================================
# 8. Append-Only Audit Trail Persistence & Recovery Tests
# ============================================================================

def test_governance_audit_store_persistence_and_recovery(tmp_path: Path):
    store_file = tmp_path / "governance_audit.jsonl"
    store1 = GovernanceAuditStore(store_file)

    req = GovernanceReviewRequest(
        review_request_id="REV-STORE-01",
        candidate_id="CAND-01",
        candidate_version="v1",
        candidate_fingerprint="a" * 64,
        bundle_id="BUN-01",
        bundle_fingerprint="b" * 64,
        eligibility_id="ELIG-01",
        eligibility_fingerprint="c" * 64,
        statistical_assessment_id="STAT-01",
        statistical_assessment_fingerprint="d" * 64,
        created_at=datetime.now(timezone.utc).isoformat(),
    )
    store1.save_review_request(req)
    store1.append_audit_event("TEST_EVENT", "E1", "CAND-01", "a" * 64, "Tester", {"foo": "bar"})

    # Reload from disk into new store instance
    store2 = GovernanceAuditStore(store_file)
    recovered_req = store2.get_review_request("REV-STORE-01")
    assert recovered_req is not None
    assert recovered_req.fingerprint == req.fingerprint
    assert len(store2.list_audit_events()) == 1


# ============================================================================
# 9. Strict Safety Invariants Tests
# ============================================================================

def test_mandatory_governance_safety_invariants():
    """Verify non-negotiable safety invariants remain locked throughout Phase 4.5."""
    assert_live_broker_locked()

    # RiskConfig frozen baseline
    risk_cfg = RiskConfig()
    assert risk_cfg.allow_resize is False

    # Partition 4 Sealed Pristine
    with pytest.raises(HoldoutViolationError):
        HoldoutGuard.check_access(
            start=SEALED_HOLDOUT_START,
            end=SEALED_HOLDOUT_END,
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )


# ============================================================================
# 10. Negative Eligibility Evaluation & Fail-Closed Tests
# ============================================================================

def test_eligibility_engine_rejects_blocked_candidate(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    blocked_candidate = sample_candidate_proposal.with_status(CandidateStatus.BLOCKED)
    stat_store = StatisticalAssessmentStore(tmp_path / "stats.jsonl")
    stat_store.save(sample_statistical_assessment)
    stat_gate = StatisticalGovernanceGate(stat_store)

    bundle = EvidenceBundleBuilder.build(
        bundle_id="BUN-BLOCKED",
        opportunity=sample_opportunity,
        hypothesis=sample_hypothesis,
        experiment=sample_experiment,
        statistical_assessment=sample_statistical_assessment,
        candidate_proposal=blocked_candidate,
        comparison_report=sample_comparison_report,
        policy=sample_policy,
        created_at="2026-11-01T11:00:00+00:00",
    )
    engine = GovernanceEligibilityEngine(sample_policy, stat_gate)
    eval_time = datetime.fromisoformat("2026-11-01T11:00:00+00:00")
    res = engine.evaluate(blocked_candidate, bundle, eval_time=eval_time)
    assert res.is_eligible is False
    assert res.status == GovernanceEligibilityStatus.BLOCKED
    assert any("terminal rejected state" in b for b in res.blocking_issues)


def test_eligibility_engine_rejects_leakage_failure(
    sample_candidate_proposal: CandidateImprovementProposal,
    sample_opportunity: StrategyOpportunity,
    sample_hypothesis: StrategyHypothesis,
    sample_experiment: ExperimentExecutionRecord,
    sample_statistical_assessment: StatisticalAssessmentRecord,
    sample_comparison_report: CandidateComparisonReport,
    sample_policy: GovernancePolicy,
    tmp_path: Path,
):
    from dataclasses import replace
    leakage_failed_report = replace(sample_comparison_report, leakage_passed=False)
    stat_store = StatisticalAssessmentStore(tmp_path / "stats.jsonl")
    stat_store.save(sample_statistical_assessment)
    stat_gate = StatisticalGovernanceGate(stat_store)

    bundle = EvidenceBundleBuilder.build(
        bundle_id="BUN-LEAK",
        opportunity=sample_opportunity,
        hypothesis=sample_hypothesis,
        experiment=sample_experiment,
        statistical_assessment=sample_statistical_assessment,
        candidate_proposal=sample_candidate_proposal,
        comparison_report=leakage_failed_report,
        policy=sample_policy,
        created_at="2026-11-01T11:00:00+00:00",
    )
    engine = GovernanceEligibilityEngine(sample_policy, stat_gate)
    eval_time = datetime.fromisoformat("2026-11-01T11:00:00+00:00")
    res = engine.evaluate(sample_candidate_proposal, bundle, eval_time=eval_time)
    assert res.is_eligible is False
    assert res.status == GovernanceEligibilityStatus.BLOCKED
    assert any("leakage" in b.lower() for b in res.blocking_issues)


# ============================================================================
# 11. Desktop API Integration Tests
# ============================================================================

class TestDesktopGovernanceEndpoints:
    @pytest.fixture
    def test_desktop(
        self,
        tmp_path: Path,
        sample_candidate_proposal: CandidateImprovementProposal,
        sample_comparison_report: CandidateComparisonReport,
    ):
        cand_store = CandidateImprovementStore(tmp_path / "candidates.jsonl")
        cand_store.save_proposal(sample_candidate_proposal)
        cand_store.save_evaluation(sample_comparison_report)

        gov_store = GovernanceAuditStore(tmp_path / "gov_ledger.jsonl")
        req = GovernanceReviewRequest(
            review_request_id="REV-API-01",
            candidate_id=sample_candidate_proposal.candidate_id,
            candidate_version="STRAT-v1.1",
            candidate_fingerprint=sample_candidate_proposal.fingerprint,
            bundle_id="BUN-01",
            bundle_fingerprint="a" * 64,
            eligibility_id="ELIG-01",
            eligibility_fingerprint="b" * 64,
            statistical_assessment_id="STAT-01",
            statistical_assessment_fingerprint="c" * 64,
            status="PENDING_REVIEW",
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        gov_store.save_review_request(req)
        gov_store.append_audit_event(
            event_type="TEST_INIT",
            entity_id="REV-API-01",
            candidate_id=sample_candidate_proposal.candidate_id,
            candidate_fingerprint=sample_candidate_proposal.fingerprint,
            actor="TestHarness",
            payload={"info": "init"},
        )

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            candidate_store=cand_store,
            governance_store=gov_store,
        )
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        time.sleep(0.1)

        base_url = f"http://127.0.0.1:{port}"
        yield base_url, cand_store, gov_store

        server.shutdown()
        server.server_close()

    def test_api_governance_summary(self, test_desktop):
        base_url, _, _ = test_desktop
        req = urllib.request.Request(f"{base_url}/api/governance/summary")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            assert "summary" in data
            assert data["total_candidates"] >= 1
            assert data["total_review_requests"] >= 1

    def test_api_governance_candidates_list_and_detail(self, test_desktop):
        base_url, _, _ = test_desktop
        req = urllib.request.Request(f"{base_url}/api/governance/candidates")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["count"] >= 1
            assert len(data["candidates"]) >= 1

        cand_id = data["candidates"][0]["candidate_id"]
        req_item = urllib.request.Request(f"{base_url}/api/governance/candidates/{cand_id}")
        with urllib.request.urlopen(req_item) as resp:
            assert resp.status == 200
            cand_data = json.loads(resp.read().decode())
            assert cand_data["candidate_id"] == cand_id

        req_ev = urllib.request.Request(f"{base_url}/api/governance/candidates/{cand_id}/evidence")
        with urllib.request.urlopen(req_ev) as resp:
            assert resp.status == 200
            ev_data = json.loads(resp.read().decode())
            assert ev_data["candidate_id"] == cand_id
            assert "evaluation" in ev_data

    def test_api_governance_reviews_list_and_get(self, test_desktop):
        base_url, _, _ = test_desktop
        req = urllib.request.Request(f"{base_url}/api/governance/reviews")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["count"] >= 1
            assert data["reviews"][0]["review_request_id"] == "REV-API-01"

        req_item = urllib.request.Request(f"{base_url}/api/governance/reviews/REV-API-01")
        with urllib.request.urlopen(req_item) as resp:
            assert resp.status == 200
            rev_data = json.loads(resp.read().decode())
            assert rev_data["review_id"] == "REV-API-01"
            assert isinstance(rev_data["decisions"], list)

    def test_api_governance_audit(self, test_desktop):
        base_url, _, _ = test_desktop
        req = urllib.request.Request(f"{base_url}/api/governance/audit")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["count"] >= 1
            assert len(data["audit_events"]) >= 1

    def test_api_governance_post_decision(self, test_desktop):
        base_url, _, _ = test_desktop
        payload = json.dumps({
            "reviewer_id": "Dr. Sarah Connor",
            "reviewer_role": "LEAD_RESEARCHER",
            "outcome": "APPROVED",
            "rationale": "Empirical evidence verified against out-of-sample data.",
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{base_url}/api/governance/reviews/REV-API-01/decision",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            res = json.loads(resp.read().decode())
            assert res["authority"] == "OBSERVATION_ONLY"
            assert res["decision"]["reviewer_id"] == "Dr. Sarah Connor"
            assert res["decision"]["outcome"] == "APPROVED"
