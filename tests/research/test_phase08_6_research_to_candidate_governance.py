"""Comprehensive Governance & Lineage Verification Suite for Phase 08.6.

Phase 08.6: Research-to-Candidate Governance Hardening.
Tests:
1. Evidence integrity & validation: malformed provenance, bad timestamps, temporal ordering.
2. Point-in-time correctness: future-dated evidence rejection, causal cutoff enforcement.
3. Hypothesis quality: falsifiability enforcement, status validation (VALIDATED/BACKTESTED).
4. Candidate proposal gating: rejection of DRAFT/REJECTED hypotheses, rejected evidence fail-closed.
5. LineageRecord cryptographic binding: hypothesis_id and hypothesis_fingerprint recording.
6. PromotionGate strict policy: require_hypothesis fails closed on omission or tampering.
7. End-to-end lifecycle governance: immutable store, duplicate protection, and terminal state isolation.
8. Non-negotiable safety invariants: broker locked, observation-only authority, holdout sealed.
"""

from __future__ import annotations

import dataclasses
from datetime import datetime, timezone
import json
from pathlib import Path
import pytest

from candidate_improvement.champion_controller import assert_live_broker_locked
from candidate_improvement.engine import CandidateImprovementEngine
from candidate_improvement.holdout_guard import HoldoutGuard
from candidate_improvement.lifecycle import can_transition, transition_candidate, validate_lifecycle_transition
from candidate_improvement.models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    PromotionDecisionRecord,
    PromotionDecisionState,
    PromotionPolicy,
)
from candidate_improvement.promotion_gate import PromotionGate
from candidate_improvement.provenance import (
    create_candidate_proposal_from_experiment,
    verify_proposal_lineage,
)
from candidate_improvement.store import (
    CandidateImprovementStore,
    CandidateNotFoundError,
    DuplicateCandidateError,
)
from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord
from experiments.record import ExperimentRecord
from learning.models import ErrorClass, LearningExperience, LearningPattern
from research.corpus.schema import HistoricalResearchCorpus, ResearchDocument, ResearchCorpusManifest
from research.hypothesis.builder import DEFAULT_FALSIFICATION_CRITERIA, StrategyHypothesisBuilder
from research.hypothesis.models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisStatus,
    StrategyHypothesis,
)
from research.hypothesis.validator import HypothesisValidator, validate_hypothesis
from self_learning.experiments import ExperimentArtifact, ExperimentRegistry
from trading.risk.engine import RiskConfig
from trading.strategy.models import StrategyConfig

VALID_HASH_A = "a" * 64
VALID_HASH_B = "b" * 64
VALID_HASH_C = "c" * 64


@pytest.fixture
def sample_valid_hypothesis() -> StrategyHypothesis:
    """Provide a validated StrategyHypothesis with point-in-time evidence."""
    ev = EvidenceReference(
        evidence_id="EVID-001",
        source_id="exchange_news",
        title="Positive earnings surprise",
        available_at="2026-08-01T10:00:00+00:00",
        published_at="2026-08-01T09:30:00+00:00",
        provenance_hash=VALID_HASH_A,
        claim_type="VERIFIED_FACT",
        credibility_score=0.95,
    )
    return StrategyHypothesisBuilder.create_hypothesis(
        hypothesis_id="HYPO-08-6-ALPHA",
        title="Post-Earnings Momentum Drift",
        research_question="Does earnings surprise create persistent 5m positive drift?",
        target_symbol="RELIANCE",
        hypothesis_statement="RELIANCE experiences 5m momentum continuation post verified surprise.",
        rationale="Order flow imbalance following positive earnings.",
        expected_edge="Expected win rate >= 55.0% under transaction friction.",
        evidence_references=[ev],
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
        decision_timestamp="2026-08-01T12:00:00+00:00",
    )


@pytest.fixture
def sample_experience() -> LearningExperience:
    return LearningExperience(
        pattern=LearningPattern.LOSS,
        error_class=ErrorClass.OUTCOME_LOSS,
        symbol="RELIANCE",
        evidence_count=5,
        population_count=10,
        confidence=0.85,
        source_trade_ids=("T-01", "T-02", "T-03", "T-04", "T-05"),
        rationale="Empirical momentum loss cluster.",
    )


@pytest.fixture
def sample_experiment_def() -> ExperimentDefinition:
    return ExperimentDefinition(
        experiment_id="EXP-GOV-08-6",
        research_question="Can volume threshold reduce drift losses?",
        hypothesis="Increasing rvol threshold reduces bad entries.",
        failure_criterion="net_pnl <= 0",
        dataset_version="phase9-real",
        code_version="v1.0",
        period_start="2026-08-01",
        period_end="2026-09-01",
        symbols=("RELIANCE",),
        method="HISTORICAL_REPLAY",
        allowed_change=("baseline.minimum_rvol",),
    )


@pytest.fixture
def sample_experiment_rec(sample_experiment_def: ExperimentDefinition) -> ExperimentRecord:
    return ExperimentRecord.from_definition(
        sample_experiment_def,
        observations=20,
        label_distribution={"POSITIVE": 12, "NEGATIVE": 8},
        baseline_results={"net_pnl": 12500.0, "win_rate": 0.54},
        model_results={"net_pnl": 18200.0, "win_rate": 0.62},
        stratified_results={"BULL": {"net_pnl": 10000.0}},
        effective_sample_size_notes="Adequate sample size across 20 trades",
        limitations=("5m bars only",),
        interpretation="Higher rvol successfully filtered false breakouts",
        decision="KEEP",
        root_cause="Low volume false breakouts",
        lesson="RVOL >= 1.25 filters whipsaws",
        next_experiment="Test dynamic trailing stop",
    )


# ===========================================================================
# 1. Evidence Integrity & Point-in-Time Correctness Tests
# ===========================================================================

def test_evidence_integrity_temporal_ordering_violation_rejected():
    """Verify that evidence with available_at < published_at is strictly rejected."""
    bad_ev = EvidenceReference(
        evidence_id="EVID-BAD-TIME",
        source_id="news",
        title="Time-traveling news",
        available_at="2026-08-01T08:00:00+00:00",  # 08:00
        published_at="2026-08-01T09:00:00+00:00",  # 09:00 (after available_at!)
        provenance_hash=VALID_HASH_A,
    )
    hypo = StrategyHypothesis(
        hypothesis_id="HYPO-TIME-VIOLATION",
        version="1.0.0",
        title="Temporal Ordering Test",
        research_question="Does temporal ordering validate?",
        target_symbol="RELIANCE",
        hypothesis_statement="Statement",
        rationale="Rationale",
        expected_edge="Edge",
        evidence_references=(bad_ev,),
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
    )
    is_valid, errors, valid_ev, rejected_ev = HypothesisValidator.validate(hypo)
    assert is_valid is False
    assert any("invalid temporal ordering" in err for err in errors)
    assert len(rejected_ev) == 1
    assert rejected_ev[0]["reason"] == "INVALID_TEMPORAL_ORDERING"


def test_hypothesis_with_zero_valid_evidence_fails_validation():
    """Verify that a hypothesis where all evidence is rejected cannot be marked VALIDATED."""
    leaked_ev = EvidenceReference(
        evidence_id="EVID-LEAKED",
        source_id="news",
        title="Future Leaked News",
        available_at="2026-08-20T12:00:00+00:00",
        provenance_hash=VALID_HASH_A,
    )
    # Decision cutoff is 2026-08-10, so leaked_ev postdates it
    hypo = StrategyHypothesis(
        hypothesis_id="HYPO-ALL-LEAKED",
        version="1.0.0",
        title="All Leaked Test",
        research_question="Does zero valid evidence fail?",
        target_symbol="RELIANCE",
        hypothesis_statement="Statement",
        rationale="Rationale",
        expected_edge="Edge",
        evidence_references=(leaked_ev,),
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
        decision_timestamp="2026-08-10T00:00:00+00:00",
    )
    is_valid, errors, valid_ev, rejected_ev = HypothesisValidator.validate(
        hypo, decision_timestamp="2026-08-10T00:00:00+00:00"
    )
    assert is_valid is False
    assert len(valid_ev) == 0
    assert any("zero valid point-in-time evidence references" in err for err in errors)


# ===========================================================================
# 2. Hypothesis Quality & Lifecycle Gating in Candidate Intake
# ===========================================================================

def test_candidate_engine_rejects_draft_hypothesis(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
):
    """Verify that CandidateImprovementEngine rejects hypotheses in DRAFT status."""
    engine = CandidateImprovementEngine()
    draft_hypo = StrategyHypothesis(
        hypothesis_id="HYPO-DRAFT",
        version="1.0.0",
        title=sample_valid_hypothesis.title,
        research_question=sample_valid_hypothesis.research_question,
        target_symbol=sample_valid_hypothesis.target_symbol,
        hypothesis_statement=sample_valid_hypothesis.hypothesis_statement,
        rationale=sample_valid_hypothesis.rationale,
        expected_edge=sample_valid_hypothesis.expected_edge,
        status=HypothesisStatus.DRAFT,  # DRAFT!
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
    )
    with pytest.raises(ValueError, match="must be in VALIDATED or BACKTESTED state"):
        engine.propose_candidate_from_strategy_hypothesis(
            strategy_hypothesis=draft_hypo,
            experience=sample_experience,
            parameter_changes={"baseline.minimum_rvol": 1.3},
            experiment_definition=sample_experiment_def,
            candidate_id="CAND-REJECT-DRAFT",
        )


def test_candidate_engine_rejects_rejected_hypothesis(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
):
    """Verify that CandidateImprovementEngine rejects hypotheses in REJECTED status."""
    engine = CandidateImprovementEngine()
    rejected_hypo = StrategyHypothesis(
        hypothesis_id="HYPO-REJECTED",
        version="1.0.0",
        title=sample_valid_hypothesis.title,
        research_question=sample_valid_hypothesis.research_question,
        target_symbol=sample_valid_hypothesis.target_symbol,
        hypothesis_statement=sample_valid_hypothesis.hypothesis_statement,
        rationale=sample_valid_hypothesis.rationale,
        expected_edge=sample_valid_hypothesis.expected_edge,
        status=HypothesisStatus.REJECTED,  # REJECTED!
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
    )
    with pytest.raises(ValueError, match="must be in VALIDATED or BACKTESTED state"):
        engine.propose_candidate_from_strategy_hypothesis(
            strategy_hypothesis=rejected_hypo,
            experience=sample_experience,
            parameter_changes={"baseline.minimum_rvol": 1.3},
            experiment_definition=sample_experiment_def,
            candidate_id="CAND-REJECT-STATUS",
        )


def test_candidate_engine_rejects_hypothesis_with_rejected_evidence(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
):
    """Verify that CandidateImprovementEngine fails closed when hypothesis contains rejected evidence."""
    engine = CandidateImprovementEngine()
    hypo_with_rejections = StrategyHypothesis(
        hypothesis_id="HYPO-WITH-LEAK",
        version="1.0.0",
        title=sample_valid_hypothesis.title,
        research_question=sample_valid_hypothesis.research_question,
        target_symbol=sample_valid_hypothesis.target_symbol,
        hypothesis_statement=sample_valid_hypothesis.hypothesis_statement,
        rationale=sample_valid_hypothesis.rationale,
        expected_edge=sample_valid_hypothesis.expected_edge,
        status=HypothesisStatus.VALIDATED,
        evidence_references=sample_valid_hypothesis.evidence_references,
        rejected_evidence=({"evidence_id": "EV-LEAK", "reason": "CAUSAL_LEAKAGE"},),
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
    )
    with pytest.raises(ValueError, match="cannot propose candidate from strategy_hypothesis with rejected/leaked evidence"):
        engine.propose_candidate_from_strategy_hypothesis(
            strategy_hypothesis=hypo_with_rejections,
            experience=sample_experience,
            parameter_changes={"baseline.minimum_rvol": 1.3},
            experiment_definition=sample_experiment_def,
            candidate_id="CAND-FAIL-LEAKED-EV",
        )


def test_candidate_engine_enforces_causal_cutoff_against_evidence_timestamps(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
):
    """Verify that CandidateImprovementEngine rejects evidence timestamps postdating causal_cutoff."""
    engine = CandidateImprovementEngine()
    # sample_valid_hypothesis has available_at="2026-08-01T10:00:00+00:00"
    # Setting causal_cutoff to 2026-07-31 must raise look-ahead leakage error
    with pytest.raises(ValueError, match=r"postdates causal_cutoff.*look-ahead leakage"):
        engine.propose_candidate_from_strategy_hypothesis(
            strategy_hypothesis=sample_valid_hypothesis,
            experience=sample_experience,
            parameter_changes={"baseline.minimum_rvol": 1.3},
            experiment_definition=sample_experiment_def,
            candidate_id="CAND-LEAK-CUTOFF",
            causal_cutoff="2026-07-31T23:59:59+00:00",
        )


def test_candidate_engine_binds_hypothesis_identity_and_fingerprint(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
):
    """Verify that candidate proposals cleanly bind hypothesis ID and hypothesis fingerprint in source_evidence_ids."""
    engine = CandidateImprovementEngine()
    proposal = engine.propose_candidate_from_strategy_hypothesis(
        strategy_hypothesis=sample_valid_hypothesis,
        experience=sample_experience,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        experiment_definition=sample_experiment_def,
        candidate_id="CAND-BOUND-001",
    )
    assert proposal.status == CandidateStatus.PROPOSED
    assert f"hypothesis:{sample_valid_hypothesis.hypothesis_id}" in proposal.source_evidence_ids
    assert f"hypo_fp:{sample_valid_hypothesis.fingerprint()}" in proposal.source_evidence_ids


# ===========================================================================
# 3. Provenance & Experiment Lineage with Strategy Hypothesis Tests
# ===========================================================================

def test_create_candidate_from_experiment_with_hypothesis(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
    sample_experiment_rec: ExperimentRecord,
):
    """Verify create_candidate_proposal_from_experiment embeds hypothesis identity in LineageRecord."""
    baseline_fp = CandidateImprovementEngine().strategy_config_fingerprint(StrategyConfig())

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_experience,
        experiment_definition=sample_experiment_def,
        experiment_record=sample_experiment_rec,
        baseline_strategy_fingerprint=baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-EXP-HYPO-001",
        strategy_hypothesis=sample_valid_hypothesis,
    )
    artifact_map = dict(lineage.artifact_fingerprints)
    assert "hypothesis_id" in artifact_map
    assert artifact_map["hypothesis_id"] == sample_valid_hypothesis.hypothesis_id
    assert "hypothesis_fingerprint" in artifact_map
    assert artifact_map["hypothesis_fingerprint"] == sample_valid_hypothesis.fingerprint()

    # Verify lineage verification passes
    ver_res = verify_proposal_lineage(
        proposal,
        lineage_record=lineage,
        strategy_hypothesis=sample_valid_hypothesis,
    )
    assert ver_res.is_valid is True
    assert ver_res.lineage_id == lineage.lineage_id


def test_verify_proposal_lineage_fails_on_tampered_hypothesis(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
    sample_experiment_rec: ExperimentRecord,
):
    """Verify that tampering with hypothesis statement or parameters triggers fail-closed rejection."""
    baseline_fp = CandidateImprovementEngine().strategy_config_fingerprint(StrategyConfig())

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_experience,
        experiment_definition=sample_experiment_def,
        experiment_record=sample_experiment_rec,
        baseline_strategy_fingerprint=baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-TAMPER-HYPO",
        strategy_hypothesis=sample_valid_hypothesis,
    )

    # Tampered hypothesis with different title and edge
    tampered_hypo = StrategyHypothesis(
        hypothesis_id=sample_valid_hypothesis.hypothesis_id,
        version=sample_valid_hypothesis.version,
        title="Tampered Hypothesis",
        research_question=sample_valid_hypothesis.research_question,
        target_symbol=sample_valid_hypothesis.target_symbol,
        hypothesis_statement="Altered statement post-binding.",
        rationale=sample_valid_hypothesis.rationale,
        expected_edge="Altered edge.",
        status=HypothesisStatus.VALIDATED,
        evidence_references=sample_valid_hypothesis.evidence_references,
        invalidation_criteria=sample_valid_hypothesis.invalidation_criteria,
    )

    ver_res = verify_proposal_lineage(
        proposal,
        lineage_record=lineage,
        strategy_hypothesis=tampered_hypo,
    )
    assert ver_res.is_valid is False
    assert any("does not match lineage artifact fingerprint" in r for r in ver_res.reasons)


# ===========================================================================
# 4. Promotion Gate Strict Policy & Hypothesis Enforcement Tests
# ===========================================================================

def test_promotion_gate_strict_policy_require_hypothesis_fails_closed(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
    sample_experiment_rec: ExperimentRecord,
):
    """Verify that PromotionPolicy(require_hypothesis=True) blocks promotion when hypothesis is omitted."""
    baseline_fp = CandidateImprovementEngine().strategy_config_fingerprint(StrategyConfig())

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_experience,
        experiment_definition=sample_experiment_def,
        experiment_record=sample_experiment_rec,
        baseline_strategy_fingerprint=baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-STRICT-HYPO",
        strategy_hypothesis=sample_valid_hypothesis,
    )
    eligible = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible.candidate_id,
        candidate_fingerprint=eligible.fingerprint,
        baseline_fingerprint=baseline_fp,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=18000.0, expectancy=150.0, win_rate=0.64, profit_factor=2.0, max_drawdown=0.03, trade_count=120
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0, expectancy=104.0, win_rate=0.54, profit_factor=1.45, max_drawdown=0.045, trade_count=120
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    gate = PromotionGate(policy=PromotionPolicy(require_hypothesis=True))

    # Omitted hypothesis
    decision_missing = gate.evaluate_for_promotion(
        eligible,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fp,
        lineage_record=lineage,
        strategy_hypothesis=None,
    )
    assert decision_missing.decision_state == PromotionDecisionState.BLOCKED
    assert any("Promotion policy requires verified strategy hypothesis" in r for r in decision_missing.blocking_reasons)

    # Provided valid hypothesis
    decision_pass = gate.evaluate_for_promotion(
        eligible,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fp,
        lineage_record=lineage,
        strategy_hypothesis=sample_valid_hypothesis,
    )
    assert decision_pass.decision_state == PromotionDecisionState.PENDING_APPROVAL
    assert any(f"hypothesis:{sample_valid_hypothesis.hypothesis_id}" in ref for ref in decision_pass.audit_evidence_references)
    assert any(f"hypo:{sample_valid_hypothesis.fingerprint()[:16]}" in ref for ref in decision_pass.audit_evidence_references)


def test_promotion_gate_blocks_on_unvalidated_hypothesis_status(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
    sample_experiment_rec: ExperimentRecord,
):
    """Verify that PromotionGate blocks candidate promotion if hypothesis is in DRAFT status."""
    baseline_fp = CandidateImprovementEngine().strategy_config_fingerprint(StrategyConfig())

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_experience,
        experiment_definition=sample_experiment_def,
        experiment_record=sample_experiment_rec,
        baseline_strategy_fingerprint=baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-DRAFT-HYPO-GATE",
        strategy_hypothesis=sample_valid_hypothesis,
    )
    eligible = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible.candidate_id,
        candidate_fingerprint=eligible.fingerprint,
        baseline_fingerprint=baseline_fp,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=18000.0, expectancy=150.0, win_rate=0.64, profit_factor=2.0, max_drawdown=0.03, trade_count=120
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0, expectancy=104.0, win_rate=0.54, profit_factor=1.45, max_drawdown=0.045, trade_count=120
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    gate = PromotionGate()
    draft_hypo = dataclasses.replace(sample_valid_hypothesis, status=HypothesisStatus.DRAFT)
    decision = gate.evaluate_for_promotion(
        eligible,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fp,
        lineage_record=lineage,
        strategy_hypothesis=draft_hypo,
    )
    assert decision.decision_state == PromotionDecisionState.BLOCKED
    assert any("strategy_hypothesis status 'DRAFT' is invalid" in r for r in decision.blocking_reasons)


# ===========================================================================
# 5. Lifecycle Governance, Immutability & Safety Invariants
# ===========================================================================

def test_lifecycle_terminal_states_cannot_transition():
    """Verify that terminal states (REJECTED, BLOCKED, ROLLED_BACK) cannot transition to active states."""
    assert can_transition(CandidateStatus.REJECTED, CandidateStatus.PROPOSED) is False
    assert can_transition(CandidateStatus.REJECTED, CandidateStatus.ELIGIBLE_FOR_REVIEW) is False
    assert can_transition(CandidateStatus.BLOCKED, CandidateStatus.PROPOSED) is False
    assert can_transition(CandidateStatus.ROLLED_BACK, CandidateStatus.PROPOSED) is False

    with pytest.raises(ValueError, match="Illegal candidate lifecycle transition"):
        validate_lifecycle_transition(CandidateStatus.REJECTED, CandidateStatus.ELIGIBLE_FOR_REVIEW)


def test_candidate_store_idempotency_and_duplicate_rejection(
    sample_valid_hypothesis: StrategyHypothesis,
    sample_experience: LearningExperience,
    sample_experiment_def: ExperimentDefinition,
):
    """Verify CandidateImprovementStore allows identical saves (idempotent) and rejects conflicting fingerprints."""
    engine = CandidateImprovementEngine()
    store = CandidateImprovementStore()

    p1 = engine.propose_candidate_from_strategy_hypothesis(
        strategy_hypothesis=sample_valid_hypothesis,
        experience=sample_experience,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        experiment_definition=sample_experiment_def,
        candidate_id="CAND-STORE-001",
    )
    saved1 = store.save_proposal(p1)
    assert saved1.candidate_id == "CAND-STORE-001"

    # Exact duplicate save succeeds (idempotent)
    saved2 = store.save_proposal(p1)
    assert saved2.fingerprint == p1.fingerprint

    # Conflicting candidate with same ID but different changes raises DuplicateCandidateError
    p_conflicting = engine.propose_candidate_from_strategy_hypothesis(
        strategy_hypothesis=sample_valid_hypothesis,
        experience=sample_experience,
        parameter_changes={"baseline.minimum_rvol": 1.4},  # Different parameter!
        experiment_definition=sample_experiment_def,
        candidate_id="CAND-STORE-001",
    )
    with pytest.raises(DuplicateCandidateError, match="already exists with different fingerprint"):
        store.save_proposal(p_conflicting)


def test_mandatory_governance_safety_invariants():
    """Verify non-negotiable safety invariants: broker locked, risk frozen, holdout sealed."""
    # 1. Live broker locked
    assert_live_broker_locked()

    # 2. Risk sizing frozen
    assert RiskConfig().allow_resize is False

    # 3. Partition 4 holdout sealed pristine
    guard = HoldoutGuard()
    meta = guard.get_holdout_seal_metadata()
    assert meta["status"] == "SEALED_PRISTINE"
    assert "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT" in meta["sealed_partition_id"]
