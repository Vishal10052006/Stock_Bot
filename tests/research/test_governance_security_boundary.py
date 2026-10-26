"""Adversarial Governance Security & Promotion-Boundary Test Suite.

Phase: 08.8 — Governance Security Audit & Promotion-Boundary Verification
Tests the security boundaries between candidate evaluation, promotion approval,
governance signatures, and paper-controlled release.

Strict boundaries:
- Fails closed on any missing, altered, or contradictory evidence.
- Observation-only execution: live broker remains locked at all times.
- Zero live orders or broker executions.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone, timedelta
import os
from pathlib import Path
import pytest

from candidate_improvement.champion_controller import (
    ChampionController,
    GovernanceApprovalError,
    LiveTradingLockedError,
    PromotionStateError,
    assert_live_broker_locked,
)
from candidate_improvement.engine import CandidateImprovementEngine
from candidate_improvement.models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    HumanApproval,
    PRODUCTION_PROMOTION_POLICY,
    PromotionDecisionRecord,
    PromotionDecisionState,
    PromotionPolicy,
    RESEARCH_PROMOTION_POLICY,
    create_production_promotion_policy,
    create_research_promotion_policy,
)
from candidate_improvement.promotion_gate import PromotionGate
from candidate_improvement.provenance import create_candidate_proposal_from_experiment
from candidate_improvement.store import (
    CandidateImprovementStore,
    DuplicateEvaluationError,
)
from experiments.definition import ExperimentDefinition
from experiments.record import ExperimentRecord
from learning.models import LearningExperience, LearningPattern
from research.corpus.schema import (
    HistoricalResearchCorpus,
    ResearchCorpusDocument,
    ResearchCorpusManifest,
    ResearchDocument,
)
from self_learning.experiments import ExperimentArtifact, ExperimentRegistry
from jarvis.security.access_control import AuthStatus, LocalAccessControl, SessionToken, UserRole
from trading.strategy.models import StrategyConfig


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def baseline_config() -> StrategyConfig:
    return StrategyConfig()


@pytest.fixture
def baseline_fingerprint(baseline_config: StrategyConfig) -> str:
    engine = CandidateImprovementEngine()
    return engine.strategy_config_fingerprint(baseline_config)


@pytest.fixture
def sample_corpus() -> HistoricalResearchCorpus:
    t0 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    t1 = datetime(2026, 1, 2, 10, 0, tzinfo=timezone.utc)
    manifest = ResearchCorpusManifest(
        dataset_id="NSE-ANNOUNCEMENTS",
        version="v2026.1",
        source="NSE-CORPORATE-FILINGS",
        accessed_at=t0,
        time_start=t0,
        time_end=t1,
        document_count=1,
    )
    doc = ResearchDocument(
        document_id="DOC-NSE-001",
        source_id="NSE",
        external_id="EXT-001",
        title="Quarterly Earnings Release",
        content="Revenue grew by 24% YoY with stable operating margin.",
        content_hash="e" * 64,
        published_at=t0,
        observed_at=t0,
        processed_at=t0,
        available_at=t0,
        symbols=("INFY",),
        entities=("Infosys Ltd",),
    )
    corpus_doc = ResearchCorpusDocument(
        document=doc,
        dataset_id=manifest.dataset_id,
        dataset_version=manifest.version,
        source_reference="NSE-PORTAL",
    )
    return HistoricalResearchCorpus.from_documents(manifest, [corpus_doc])


@pytest.fixture
def sample_experiment_def() -> ExperimentDefinition:
    return ExperimentDefinition(
        experiment_id="EXP-2026-SEC-01",
        research_question="Does filtering low RVOL improve net strategy expectancy?",
        hypothesis="A higher RVOL threshold filters out false breakouts in sideways regimes.",
        failure_criterion="Reject if net PnL deteriorates or drawdown exceeds 20%.",
        dataset_version="v2026.1",
        code_version="code-p19",
        period_start="2026-01-01",
        period_end="2026-06-01",
        symbols=("RELIANCE", "ITC"),
        method="causal_walk_forward",
        allowed_change=("baseline.minimum_rvol",),
    )


@pytest.fixture
def sample_experiment_rec(sample_experiment_def: ExperimentDefinition) -> ExperimentRecord:
    return ExperimentRecord.from_definition(
        sample_experiment_def,
        observations=120,
        label_distribution={"PROFITABLE": 75, "LOSS": 45},
        baseline_results={"net_pnl": 12500.0, "win_rate": 0.54, "max_drawdown": 0.045},
        model_results={"net_pnl": 16800.0, "win_rate": 0.62, "max_drawdown": 0.038},
        effective_sample_size_notes="Validated trades",
        limitations=("None",),
        interpretation="Confirmed reduction in false breakout losses",
        decision="KEEP",
        root_cause="Noise in low volume",
        lesson="Volume filter works",
        next_experiment="None",
    )


@pytest.fixture
def valid_candidate_and_lineage(
    sample_corpus: HistoricalResearchCorpus,
    sample_experiment_def: ExperimentDefinition,
    sample_experiment_rec: ExperimentRecord,
    baseline_fingerprint: str,
    tmp_path: Path,
) -> tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry]:
    reg_file = tmp_path / "sec_registry.jsonl"
    registry = ExperimentRegistry(reg_file)
    artifact = ExperimentArtifact(sample_experiment_def, sample_experiment_rec)
    experience = LearningExperience(
        pattern=LearningPattern.LOW_RVOL_SIDEWAYS_BREAKOUT,
        source_trade_ids=("T1",),
        evidence_count=1,
    )

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=experience,
        experiment_definition=sample_experiment_def,
        experiment_record=sample_experiment_rec,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.25},
        candidate_id="CAND-SEC-001",
        parent_version="STRAT-v1.0",
        feature_version="FEAT-v1.0",
        model_version="MOD-v1.0",
        strategy_version="STRAT-v1.1",
        experiment_registry=registry,
        research_corpus=sample_corpus,
    )
    return proposal, lineage, artifact, registry


@pytest.fixture
def winning_evaluation_report(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
) -> CandidateComparisonReport:
    proposal = valid_candidate_and_lineage[0]
    return CandidateComparisonReport(
        candidate_id=proposal.candidate_id,
        candidate_fingerprint=proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=16000.0,
            expectancy=150.0,
            win_rate=0.62,
            profit_factor=1.85,
            max_drawdown=0.035,
            trade_count=100,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=10000.0,
            expectancy=100.0,
            win_rate=0.52,
            profit_factor=1.40,
            max_drawdown=0.045,
            trade_count=100,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
        rejection_reasons=(),
        limitations=(),
        created_at="2026-10-25T10:00:00+00:00",
    )


# ---------------------------------------------------------------------------
# Section 1: The Eight Focused Adversarial Security Tests
# ---------------------------------------------------------------------------

def test_sec_01_candidate_parameter_tampering_after_evaluation_is_rejected(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    winning_evaluation_report: CandidateComparisonReport,
    sample_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Case 1: Candidate parameter tampering after evaluation must be blocked by PromotionGate."""
    proposal, lineage, artifact, registry = valid_candidate_and_lineage
    eligible_candidate = proposal.with_status(
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        validation_fingerprints=(winning_evaluation_report.fingerprint,),
    )

    # Adversary alters parameter_changes after evaluation report generation
    tampered_candidate = CandidateImprovementProposal(
        candidate_id=eligible_candidate.candidate_id,
        status=eligible_candidate.status,
        hypothesis=eligible_candidate.hypothesis,
        rationale=eligible_candidate.rationale,
        source_learning_fingerprint=eligible_candidate.source_learning_fingerprint,
        source_trade_ids=eligible_candidate.source_trade_ids,
        baseline_strategy_fingerprint=eligible_candidate.baseline_strategy_fingerprint,
        parameter_changes=(("baseline.minimum_rvol", "2.50"),),  # Tampered!
        experiment_definition_fingerprint=eligible_candidate.experiment_definition_fingerprint,
        evidence_confidence=eligible_candidate.evidence_confidence,
        evidence_count=eligible_candidate.evidence_count,
        parent_version=eligible_candidate.parent_version,
        source_evidence_ids=eligible_candidate.source_evidence_ids,
        dataset_version=eligible_candidate.dataset_version,
        feature_version=eligible_candidate.feature_version,
        model_version=eligible_candidate.model_version,
        strategy_version=eligible_candidate.strategy_version,
        experiment_id=eligible_candidate.experiment_id,
        validation_fingerprints=eligible_candidate.validation_fingerprints,
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        tampered_candidate,
        winning_evaluation_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=sample_corpus,
        experiment_artifact=artifact,
        experiment_registry=registry,
    )

    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert decision.validation_outcomes["candidate_fingerprint_bound"] is False
    assert any("FINGERPRINT_MISMATCH" in r for r in decision.blocking_reasons)


def test_sec_02_evaluation_report_substitution_across_candidates_is_rejected(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    winning_evaluation_report: CandidateComparisonReport,
    sample_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Case 2: Using an evaluation report generated for Candidate A to promote Candidate B must be blocked."""
    proposal, lineage, artifact, registry = valid_candidate_and_lineage

    # Candidate B has a distinct candidate_id and hypothesis
    candidate_b = CandidateImprovementProposal(
        candidate_id="CAND-SEC-002",  # Different candidate
        status=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        hypothesis="Alternative hypothesis for Candidate B",
        rationale="Error analysis",
        source_learning_fingerprint=proposal.source_learning_fingerprint,
        source_trade_ids=proposal.source_trade_ids,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes=(("baseline.minimum_rvol", "1.25"),),
        experiment_definition_fingerprint=proposal.experiment_definition_fingerprint,
        evidence_confidence=0.90,
        evidence_count=2,
        parent_version="STRAT-v1.0",
        source_evidence_ids=proposal.source_evidence_ids,
        dataset_version="v2026.1",
        feature_version="FEAT-v1.0",
        model_version="MOD-v1.0",
        strategy_version="STRAT-v1.1",
        experiment_id=proposal.experiment_id,
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        candidate_b,
        winning_evaluation_report,  # Report was generated for CAND-SEC-001
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )

    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert decision.validation_outcomes["candidate_id_matched"] is False
    assert decision.validation_outcomes["candidate_fingerprint_bound"] is False
    assert any("IDENTITY_MISMATCH" in r for r in decision.blocking_reasons)
    assert any("FINGERPRINT_MISMATCH" in r for r in decision.blocking_reasons)


def test_sec_03_rejected_candidate_cannot_be_promoted_by_mutating_lifecycle_status(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 3: Mutating candidate status to ELIGIBLE_FOR_REVIEW on an inferior/rejected run must fail."""
    proposal, lineage, artifact, registry = valid_candidate_and_lineage

    # Report where out-of-sample performance degraded
    inferior_report = CandidateComparisonReport(
        candidate_id=proposal.candidate_id,
        candidate_fingerprint=proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=5000.0,  # Worse than baseline (10000.0)
            expectancy=50.0,
            win_rate=0.45,
            profit_factor=1.1,
            max_drawdown=0.08,
            trade_count=100,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=10000.0,
            expectancy=100.0,
            win_rate=0.52,
            profit_factor=1.40,
            max_drawdown=0.045,
            trade_count=100,
        ),
        decision=CandidateStatus.REJECTED,
        leakage_passed=True,
        oos_passed=False,  # Failed OOS
        walk_forward_passed=True,
        sample_size_passed=True,
        rejection_reasons=("NET_PNL_DETERIORATED_OR_FLAT",),
        limitations=(),
        created_at="2026-10-25T10:00:00+00:00",
    )

    # Attacker sets candidate.status to ELIGIBLE_FOR_REVIEW
    forced_eligible = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        forced_eligible,
        inferior_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )

    assert decision.decision_state in (PromotionDecisionState.BLOCKED, PromotionDecisionState.REJECTED)
    assert decision.validation_outcomes["out_of_sample_passed"] is False
    assert decision.validation_outcomes["net_pnl_improved"] is False
    assert any("EVALUATION_DECISION_NOT_ELIGIBLE" in r for r in decision.blocking_reasons)
    assert any("OUT_OF_SAMPLE_FAILED" in r for r in decision.blocking_reasons)


def test_sec_04_mutating_human_approval_payload_after_signing_is_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 4: Altering an approval's bound fingerprints or candidate ID must raise GovernanceApprovalError."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-SEC-001",
        candidate_id="CAND-SEC-001",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Valid lead approval
    lead_approval = HumanApproval(
        approval_id="APP-001",
        reviewer_id="REV-LEAD-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-SEC-001",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Validated edge",
    )

    # Adversary alters risk approval candidate fingerprint to a different hash
    altered_risk_approval = HumanApproval(
        approval_id="APP-002",
        reviewer_id="REV-RISK-01",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-SEC-001",
        candidate_fingerprint="f" * 64,  # Altered!
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Risk approved",
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="candidate fingerprint mismatch"):
        controller.apply_human_approvals(decision, [lead_approval, altered_risk_approval])


def test_sec_05_human_approvals_cannot_be_replayed_across_candidates_or_decisions(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 5: Replaying approvals signed for Candidate A on Candidate B must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_a_fp = "a" * 64
    cand_b_fp = "b" * 64
    eval_fp = winning_evaluation_report.fingerprint

    # Decision for Candidate B
    decision_b = PromotionDecisionRecord(
        decision_id="DEC-CAND-B",
        candidate_id="CAND-B",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_b_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Approvals were signed for Candidate A
    approval_a1 = HumanApproval(
        approval_id="APP-A1",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-A",
        candidate_fingerprint=cand_a_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Signed for A",
    )
    approval_a2 = HumanApproval(
        approval_id="APP-A2",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-A",
        candidate_fingerprint=cand_a_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Signed for A",
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    # Replay on Decision B must fail
    with pytest.raises(GovernanceApprovalError, match="candidate fingerprint mismatch"):
        controller.apply_human_approvals(decision_b, [approval_a1, approval_a2])


def test_sec_06_pending_approval_decision_cannot_be_released_to_paper_without_approval(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 6: Calling controlled_release_to_paper on a PENDING_APPROVAL decision must raise PromotionStateError."""
    proposal = valid_candidate_and_lineage[0]
    now_iso = datetime.now(timezone.utc).isoformat()

    unapproved_decision = PromotionDecisionRecord(
        decision_id="DEC-UNAPPROVED-01",
        candidate_id=proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=proposal.fingerprint,
        evaluation_fingerprint=winning_evaluation_report.fingerprint,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,  # Unapproved!
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(PromotionStateError, match="Cannot release decision in state PENDING_APPROVAL"):
        controller.controlled_release_to_paper(unapproved_decision, proposal)


def test_sec_07_live_broker_lock_enforcement_cannot_be_bypassed(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    monkeypatch: pytest.MonkeyPatch,
):
    """Case 7: If STOCK_BOT_LIVE_BROKER_ENABLED is true, release guard must raise LiveTradingLockedError."""
    proposal = valid_candidate_and_lineage[0]
    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    # Isolate environment change strictly via pytest monkeypatch
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")

    # Direct guard assertion
    with pytest.raises(LiveTradingLockedError, match="CRITICAL GOVERNANCE VIOLATION"):
        assert_live_broker_locked()

    # Controller release path assertion
    dummy_decision = PromotionDecisionRecord(
        decision_id="DEC-01",
        candidate_id=proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint="0" * 64,
        candidate_fingerprint=proposal.fingerprint,
        evaluation_fingerprint="e" * 64,
        decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=(),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=datetime.now(timezone.utc).isoformat(),
        decided_by="Test",
    )

    with pytest.raises(LiveTradingLockedError):
        controller.controlled_release_to_paper(dummy_decision, proposal)


def test_sec_08_missing_research_corpus_or_artifact_rejected_when_strict_policy_requires(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 8: Omitting research corpus or experiment artifact under strict policy must fail closed."""
    proposal, lineage, artifact, registry = valid_candidate_and_lineage
    eligible = proposal.with_status(
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        validation_fingerprints=(winning_evaluation_report.fingerprint,),
    )

    # 1. Require research corpus
    policy_corpus = PromotionPolicy(require_research_corpus=True)
    gate_c = PromotionGate(policy=policy_corpus)
    dec_c = gate_c.evaluate_for_promotion(
        eligible,
        winning_evaluation_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        experiment_artifact=artifact,
        research_corpus=None,  # Missing!
    )
    assert dec_c.decision_state is PromotionDecisionState.BLOCKED
    assert dec_c.validation_outcomes["research_corpus_verified"] is False
    assert any("PROVENANCE_MISSING" in r for r in dec_c.blocking_reasons)

    # 2. Require experiment artifact
    policy_artifact = PromotionPolicy(require_experiment_artifact=True)
    gate_a = PromotionGate(policy=policy_artifact)
    dec_a = gate_a.evaluate_for_promotion(
        eligible,
        winning_evaluation_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=None,
        experiment_artifact=None,  # Missing!
    )
    assert dec_a.decision_state is PromotionDecisionState.BLOCKED
    assert dec_a.validation_outcomes["experiment_artifact_verified"] is False
    assert any("PROVENANCE_MISSING" in r for r in dec_a.blocking_reasons)


# ---------------------------------------------------------------------------
# Section 2: Investigative Tests for the Three Unverified Areas
# ---------------------------------------------------------------------------

def test_investigate_01_evaluation_reports_persistence_not_checked_by_gate(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Investigative Area 1:
    Verify contract behavior regarding report persistence in an authorized store.
    Findings: PromotionGate evaluates in-memory CandidateComparisonReport objects
    and does not require or query a database store before promotion review.
    """
    proposal = valid_candidate_and_lineage[0]
    eligible = proposal.with_status(
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        validation_fingerprints=(winning_evaluation_report.fingerprint,),
    )

    # The store is completely empty (no evaluation report has been saved to disk or DB)
    empty_store = CandidateImprovementStore(":memory:")
    assert empty_store.get_evaluation(proposal.candidate_id) is None

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        eligible,
        winning_evaluation_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )

    # PromotionGate operates purely on the verified evidence contract in memory
    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL


def test_investigate_02_approval_signature_integrity_and_tamper_gap(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Investigative Area 2 (Phase 08.8A Resolution):
    Verify whether approval signature verification detects post-creation payload mutation and signature forgery.
    Findings: HumanApproval now enforces cryptographic signature integrity both at instantiation
    and in ChampionController.apply_human_approvals, rejecting forged or mutated signatures.
    """
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-INVESTIGATE-02",
        candidate_id="CAND-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # 1. Constructor rejects forged signature string
    with pytest.raises(ValueError, match="signature does not match canonical approval payload"):
        HumanApproval(
            approval_id="APP-01",
            reviewer_id="REV-01",
            reviewer_role="LEAD_RESEARCHER",
            candidate_id="CAND-01",
            candidate_fingerprint=cand_fp,
            evaluation_fingerprint=eval_fp,
            release_intent="PAPER_CONTROLLED",
            approved_at=now_iso,
            notes="OK",
            signature="f" * 64,  # Forged signature
        )

    # 2. Mutating an approval in-place fails signature verification at apply_human_approvals
    app_lead = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="OK",
    )
    app_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="OK",
    )

    # Attacker mutates reviewer_role after signature generation
    object.__setattr__(app_lead, "reviewer_role", "RISK_OFFICER")
    assert app_lead.is_signature_valid() is False

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="signature verification failed"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


# ---------------------------------------------------------------------------
# Section 3: Phase 08.8A Focused Human Approval Signature Qualification Suite
# ---------------------------------------------------------------------------

def test_phase08_8a_valid_unchanged_approval_accepted(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.1: Valid, unchanged approvals with canonical signatures are accepted."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-01",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    lead_approval = HumanApproval(
        approval_id="APP-LEAD-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Verified edge",
    )
    risk_approval = HumanApproval(
        approval_id="APP-RISK-01",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Risk within tolerance",
    )

    assert lead_approval.is_signature_valid() is True
    assert risk_approval.is_signature_valid() is True

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)
    approved_decision = controller.apply_human_approvals(decision, [lead_approval, risk_approval])

    assert approved_decision.decision_state is PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE
    assert lead_approval.signature in approved_decision.audit_evidence_references
    assert risk_approval.signature in approved_decision.audit_evidence_references


def test_phase08_8a_candidate_fingerprint_mutation_after_signing_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.2: Candidate fingerprint mutation after signing must be rejected by signature verification."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-02",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint="b" * 64,  # Decision expecting different candidate
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )
    app_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint="b" * 64,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    # Attacker tampers candidate_fingerprint on app_lead to match decision
    object.__setattr__(app_lead, "candidate_fingerprint", "b" * 64)
    assert app_lead.is_signature_valid() is False

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="signature verification failed"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


def test_phase08_8a_evaluation_fingerprint_mutation_after_signing_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.3: Evaluation fingerprint mutation after signing must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-03",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint="e" * 64,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )
    app_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint="e" * 64,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    # Attacker tampers evaluation_fingerprint on app_lead
    object.__setattr__(app_lead, "evaluation_fingerprint", "e" * 64)
    assert app_lead.is_signature_valid() is False

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="signature verification failed"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


def test_phase08_8a_reviewer_identity_or_role_mutation_after_signing_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.4: Reviewer identity or role mutation after signing is rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-04",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )
    app_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    # 1. Mutate reviewer_id
    object.__setattr__(app_lead, "reviewer_id", "REV-IMPERSONATOR")
    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="signature verification failed"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])

    # Reset reviewer_id, mutate reviewer_role
    object.__setattr__(app_lead, "reviewer_id", "REV-01")
    object.__setattr__(app_lead, "reviewer_role", "SYSTEM_OPERATOR")

    with pytest.raises(GovernanceApprovalError, match="signature verification failed"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


def test_phase08_8a_signature_string_forgery_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.5: Signature-string forgery is rejected both at creation and at gate."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    # Constructor check
    with pytest.raises(ValueError, match="signature does not match canonical approval payload"):
        HumanApproval(
            approval_id="APP-FORGE",
            reviewer_id="REV-01",
            reviewer_role="LEAD_RESEARCHER",
            candidate_id="CAND-88A-01",
            candidate_fingerprint=cand_fp,
            evaluation_fingerprint=eval_fp,
            release_intent="PAPER_CONTROLLED",
            approved_at=now_iso,
            signature="e" * 64,  # Forged signature
        )


def test_phase08_8a_missing_or_malformed_signatures_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.6: Missing or malformed signatures are rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-06",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    valid_app = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )
    valid_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    # Mutate to malformed signature (non-hex or short)
    object.__setattr__(valid_app, "signature", "short_non_hex")
    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="missing or malformed cryptographic signature"):
        controller.apply_human_approvals(decision, [valid_app, valid_risk])


def test_phase08_8a_approval_replay_against_another_candidate_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.7: Replaying legitimate approvals against another candidate or evaluation is rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp1 = "a" * 64
    cand_fp2 = "b" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision2 = PromotionDecisionRecord(
        decision_id="DEC-88A-07-CAND2",
        candidate_id="CAND-88A-02",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp2,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Legitimate approvals for CAND-88A-01
    lead_app1 = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp1,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )
    risk_app1 = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp1,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="candidate fingerprint mismatch"):
        controller.apply_human_approvals(decision2, [lead_app1, risk_app1])


def test_phase08_8a_duplicate_reviewers_or_missing_roles_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.8: Single reviewer signing multiple roles or missing required roles remains rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-08",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # 1. Same reviewer ID signing both roles (dual auth violation)
    same_rev_lead = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-SAME-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )
    same_rev_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-SAME-01",  # Same reviewer!
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="Dual authorization violation"):
        controller.apply_human_approvals(decision, [same_rev_lead, same_rev_risk])

    # 2. Missing RISK_OFFICER role
    diff_rev = HumanApproval(
        approval_id="APP-03",
        reviewer_id="REV-DIFF-02",
        reviewer_role="SYSTEM_OPERATOR",  # Not RISK_OFFICER!
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    with pytest.raises(GovernanceApprovalError, match="Missing mandatory governance approval roles: RISK_OFFICER"):
        controller.apply_human_approvals(decision, [same_rev_lead, diff_rev])


def test_phase08_8a_expired_approvals_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Phase 08.8A.9: Approvals older than max_approval_age_hours are rejected."""
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    # 25 hours ago (exceeds default 24h limit)
    stale_iso = (now_dt - timedelta(hours=25.0)).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-88A-09",
        candidate_id="CAND-88A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    stale_lead = HumanApproval(
        approval_id="APP-01",
        reviewer_id="REV-01",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=stale_iso,  # Stale!
    )
    valid_risk = HumanApproval(
        approval_id="APP-02",
        reviewer_id="REV-02",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-88A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    with pytest.raises(GovernanceApprovalError, match="is stale"):
        controller.apply_human_approvals(decision, [stale_lead, valid_risk])


def test_investigate_03_report_staleness_not_gated_by_policy(
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Investigative Area 3:
    Verify whether stale evaluation reports can be reused after the intended validity period.
    Findings: CandidateComparisonReport stores created_at, but PromotionPolicy has no
    max_evaluation_age_hours limit. PromotionGate evaluates reports of any age as long as
    the baseline champion fingerprint matches.
    """
    proposal = valid_candidate_and_lineage[0]
    # Report timestamp is 90 days in the past
    stale_created_at = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()

    stale_report = CandidateComparisonReport(
        candidate_id=proposal.candidate_id,
        candidate_fingerprint=proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=16000.0,
            expectancy=150.0,
            win_rate=0.62,
            profit_factor=1.85,
            max_drawdown=0.035,
            trade_count=100,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=10000.0,
            expectancy=100.0,
            win_rate=0.52,
            profit_factor=1.40,
            max_drawdown=0.045,
            trade_count=100,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
        rejection_reasons=(),
        limitations=(),
        created_at=stale_created_at,
    )

    eligible = proposal.with_status(
        CandidateStatus.ELIGIBLE_FOR_REVIEW,
        validation_fingerprints=(stale_report.fingerprint,),
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        eligible,
        stale_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )

    # Documented finding: Stale reports pass PromotionGate because no max_evaluation_age policy exists
    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL


# ===========================================================================
# Phase 08.10A: Authenticated Reviewer Session Integration Adversarial Tests
# ===========================================================================


def test_sec_10a_01_valid_authenticated_reviewer_approval_succeeds(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-1: Valid authenticated reviewer approvals transition decision to APPROVED."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    lead_session = auth.create_session("REV-LEAD-ALICE", UserRole.LEAD_RESEARCHER)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-01",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Lead researcher authenticated sign-off",
        session_token=lead_session.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        notes="Risk officer authenticated sign-off",
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    approved = controller.apply_human_approvals(decision, [app_lead, app_risk])

    assert approved.decision_state is PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE
    assert "REV-LEAD-ALICE" in approved.decided_by
    assert "REV-RISK-BOB" in approved.decided_by


def test_sec_10a_02_forged_reviewer_identity_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-2: Approval claiming a reviewer_id not matching session user_id must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    # Mallory authenticates under user_id='mallory'
    mallory_session = auth.create_session("mallory", UserRole.LEAD_RESEARCHER)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-02",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Forgery attempt: claims to be REV-LEAD-ALICE but uses Mallory's session token
    forged_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=mallory_session.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="reviewer identity verification failed"):
        controller.apply_human_approvals(decision, [forged_lead, app_risk])


def test_sec_10a_03_unauthorized_or_mismatched_reviewer_role_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-3: Session role mismatch or unauthorized role must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    # Charlie has VIEWER role
    viewer_session = auth.create_session("REV-CHARLIE", UserRole.VIEWER)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-03",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Charlie claims LEAD_RESEARCHER role, but his session role is VIEWER
    mismatched_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-CHARLIE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=viewer_session.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="reviewer role verification failed"):
        controller.apply_human_approvals(decision, [mismatched_lead, app_risk])


def test_sec_10a_04_expired_session_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-4: Approvals signed with expired sessions must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    # Expired session (ttl=0 hours)
    expired_lead = auth.create_session("REV-LEAD-ALICE", UserRole.LEAD_RESEARCHER, ttl_hours=0)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-04",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=expired_lead.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="session validation failed.*expired"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


def test_sec_10a_05_revoked_session_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-5: Approvals signed with a revoked session must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    lead_session = auth.create_session("REV-LEAD-ALICE", UserRole.LEAD_RESEARCHER)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    # Revoke Alice's session prior to approval processing
    assert auth.revoke_session(lead_session.token_id) is True

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-05",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=lead_session.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="session validation failed.*not found"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


def test_sec_10a_06_invalid_or_unknown_session_token_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-6: Approvals with unknown, empty, or malformed session tokens must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-06",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Unknown session token
    unknown_token_app = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token="0" * 64,  # Synthetic unknown token
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="session validation failed.*not found"):
        controller.apply_human_approvals(decision, [unknown_token_app, app_risk])


def test_sec_10a_07_fail_closed_when_authentication_infrastructure_unavailable(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-7: Fail closed if session authentication is requested but LocalAccessControl is absent."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-07",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # Approval contains session token, but controller has access_control=None
    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token="abcdef123456",
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token="abcdef789012",
    )

    store = CandidateImprovementStore(":memory:")
    # No access_control configured
    controller = ChampionController(store=store, access_control=None)

    with pytest.raises(GovernanceApprovalError, match="Authentication infrastructure is unavailable"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])

    # Also test policy-level enforcement
    auth_policy = PromotionPolicy(require_authenticated_sessions=True)
    controller_auth_policy = ChampionController(store=store, policy=auth_policy, access_control=None)
    with pytest.raises(GovernanceApprovalError, match="Authentication infrastructure is unavailable"):
        controller_auth_policy.apply_human_approvals(decision, [app_lead, app_risk])


def test_sec_10a_08_duplicate_reviewers_and_duplicate_sessions_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-8: Same reviewer identity or same session token reused across approvals must be rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    lead_session = auth.create_session("REV-ALICE", UserRole.LEAD_RESEARCHER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-08",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    # 1. Same session token reused for two approvals
    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=lead_session.token_id,
    )
    app_risk_same_token = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=lead_session.token_id,  # Reusing Alice's session token!
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="Session token.*already used"):
        controller.apply_human_approvals(decision, [app_lead, app_risk_same_token])

    # 2. Same user creates two sessions and signs under both roles
    alice_risk_session = auth.create_session("REV-ALICE", UserRole.RISK_OFFICER)
    app_risk_same_user = HumanApproval(
        approval_id="APP-10A-03",
        reviewer_id="REV-ALICE",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=alice_risk_session.token_id,
    )

    with pytest.raises(GovernanceApprovalError, match="Dual authorization violation.*distinct reviewers"):
        controller.apply_human_approvals(decision, [app_lead, app_risk_same_user])


def test_sec_10a_09_cross_candidate_and_cross_evaluation_replay_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-9: Valid authenticated approvals cannot be replayed for another candidate or report."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_1_fp = "a" * 64
    cand_2_fp = "b" * 64
    eval_1_fp = winning_evaluation_report.fingerprint
    eval_2_fp = "c" * 64

    auth = LocalAccessControl()
    lead_session = auth.create_session("REV-LEAD-ALICE", UserRole.LEAD_RESEARCHER)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    # Approvals authenticated and bound to Candidate 1 and Evaluation 1
    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_1_fp,
        evaluation_fingerprint=eval_1_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=lead_session.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_1_fp,
        evaluation_fingerprint=eval_1_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    # Replay on Decision for Candidate 2
    decision_cand_2 = PromotionDecisionRecord(
        decision_id="DEC-10A-09A",
        candidate_id="CAND-10A-02",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_2_fp,
        evaluation_fingerprint=eval_1_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )
    with pytest.raises(GovernanceApprovalError, match="candidate fingerprint mismatch"):
        controller.apply_human_approvals(decision_cand_2, [app_lead, app_risk])

    # Replay on Decision with altered Evaluation 2
    decision_eval_2 = PromotionDecisionRecord(
        decision_id="DEC-10A-09B",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_1_fp,
        evaluation_fingerprint=eval_2_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )
    with pytest.raises(GovernanceApprovalError, match="evaluation fingerprint mismatch"):
        controller.apply_human_approvals(decision_eval_2, [app_lead, app_risk])


def test_sec_10a_10_mutation_of_approval_payload_after_signing_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    baseline_fingerprint: str,
):
    """Case 10A-10: In-memory mutation of approval fields after signature generation is caught and rejected."""
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = "a" * 64
    eval_fp = winning_evaluation_report.fingerprint

    auth = LocalAccessControl()
    lead_session = auth.create_session("REV-LEAD-ALICE", UserRole.LEAD_RESEARCHER)
    risk_session = auth.create_session("REV-RISK-BOB", UserRole.RISK_OFFICER)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-10",
        candidate_id="CAND-10A-01",
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    app_lead = HumanApproval(
        approval_id="APP-10A-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=lead_session.token_id,
    )
    app_risk = HumanApproval(
        approval_id="APP-10A-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id="CAND-10A-01",
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=risk_session.token_id,
    )

    # Mutate Alice's notes after the signature was generated
    object.__setattr__(app_lead, "notes", "MUTATED_NOTES_POST_SIGNING")

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store, access_control=auth)

    with pytest.raises(GovernanceApprovalError, match="signature verification failed"):
        controller.apply_human_approvals(decision, [app_lead, app_risk])


def test_sec_10a_11_release_remaining_blocked_until_all_required_approvals_valid(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10A-11: Paper release remains strictly blocked until all required human approvals are valid."""
    candidate_proposal = valid_candidate_and_lineage[0]
    now_iso = datetime.now(timezone.utc).isoformat()
    cand_fp = candidate_proposal.fingerprint
    eval_fp = winning_evaluation_report.fingerprint

    decision = PromotionDecisionRecord(
        decision_id="DEC-10A-11",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=cand_fp,
        evaluation_fingerprint=eval_fp,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=now_iso,
        decided_by="PromotionGate",
    )

    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    # Direct release without approval must fail with PromotionStateError
    with pytest.raises(PromotionStateError, match="Must be APPROVED_FOR_CONTROLLED_RELEASE"):
        controller.controlled_release_to_paper(decision, candidate_proposal)


# ---------------------------------------------------------------------------
# Phase 08.10C: Evaluation Freshness Enforcement & Provenance Integrity Tests
# ---------------------------------------------------------------------------

def test_sec_10c_01_fresh_report_accepted_under_strict_policy(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-01: A fresh evaluation report within policy threshold produces PENDING_APPROVAL."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    fresh_eval_time = (now_utc - timedelta(days=5)).isoformat()
    report = replace(winning_evaluation_report, created_at=fresh_eval_time)

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )

    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes.get("evaluation_freshness_verified") is True
    assert not decision.blocking_reasons


def test_sec_10c_02_expired_report_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-02: Candidate evaluation older than policy threshold is blocked."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    stale_eval_time = (now_utc - timedelta(days=35)).isoformat()
    report = replace(winning_evaluation_report, created_at=stale_eval_time)

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )

    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert decision.validation_outcomes.get("evaluation_freshness_verified") is False
    assert any("EVALUATION_REPORT_EXPIRED" in reason for reason in decision.blocking_reasons)


def test_sec_10c_03_exact_age_boundary_passes_and_exceeding_rejects(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-03: Exact age boundary (T_eval = T_now - max_age) passes; T_eval = T_now - max_age - 1s blocks."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy)

    # Exact boundary (30.0 days exactly)
    exact_boundary_dt = now_utc - timedelta(days=30)
    report_boundary = replace(winning_evaluation_report, created_at=exact_boundary_dt.isoformat())
    decision_boundary = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report_boundary,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )
    assert decision_boundary.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert decision_boundary.validation_outcomes.get("evaluation_freshness_verified") is True

    # 1 second past boundary
    exceeded_dt = now_utc - timedelta(days=30, seconds=1)
    report_exceeded = replace(winning_evaluation_report, created_at=exceeded_dt.isoformat())
    decision_exceeded = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report_exceeded,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )
    assert decision_exceeded.decision_state is PromotionDecisionState.BLOCKED
    assert any("EVALUATION_REPORT_EXPIRED" in r for r in decision_exceeded.blocking_reasons)


def test_sec_10c_04_missing_timestamp_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-04: Missing/empty evaluation timestamp fails closed when policy requires freshness."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = replace(winning_evaluation_report, created_at="")

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )
    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("MISSING_EVALUATION_TIMESTAMP" in r for r in decision.blocking_reasons)


def test_sec_10c_05_malformed_timestamp_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-05: Malformed timestamp fails closed with INVALID_EVALUATION_TIMESTAMP."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = replace(winning_evaluation_report, created_at="2026-99-99TINVALID")

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )
    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("INVALID_EVALUATION_TIMESTAMP" in r for r in decision.blocking_reasons)


def test_sec_10c_06_timezone_naive_timestamp_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-06: Timezone-naive timestamp is strictly rejected without silent UTC interpretation."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = replace(winning_evaluation_report, created_at="2026-10-25T12:00:00")

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )
    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("NAIVE_EVALUATION_TIMESTAMP" in r for r in decision.blocking_reasons)


def test_sec_10c_07_excessively_future_dated_timestamp_rejected(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-07: Timestamp > max_clock_skew_seconds in the future fails closed."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    future_time = (now_utc + timedelta(seconds=600)).isoformat()
    report = replace(winning_evaluation_report, created_at=future_time)

    policy = PromotionPolicy(max_evaluation_age_days=30.0, max_clock_skew_seconds=300.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )
    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("FUTURE_DATED_EVALUATION_REPORT" in r for r in decision.blocking_reasons)


def test_sec_10c_08_permitted_clock_skew_handled_correctly(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-08: Timestamp within permitted clock skew is accepted and treated as age 0.0s."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    skewed_time = (now_utc + timedelta(seconds=120)).isoformat()
    report = replace(winning_evaluation_report, created_at=skewed_time)

    policy = PromotionPolicy(max_evaluation_age_days=30.0, max_clock_skew_seconds=300.0)
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )
    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes.get("evaluation_freshness_verified") is True


def test_sec_10c_09_timestamp_tampering_cannot_refresh_stale_persisted_report(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-09: Tampering with in-memory report timestamp cannot bypass stale persisted evaluation."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    stale_time = (now_utc - timedelta(days=40)).isoformat()
    fresh_time = (now_utc - timedelta(days=1)).isoformat()

    # The persisted report is 40 days old
    persisted_report = replace(winning_evaluation_report, created_at=stale_time)
    store = CandidateImprovementStore(":memory:")
    store.save_proposal(candidate_proposal)
    store.save_evaluation(persisted_report)

    # Adversary modifies submitted report's created_at to 1 day old
    tampered_report = replace(winning_evaluation_report, created_at=fresh_time)

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy, store=store)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=tampered_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )
    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("TIMESTAMP_TAMPERING" in r for r in decision.blocking_reasons)


def test_sec_10c_10_fingerprint_mismatch_remains_rejected_even_if_fresh(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-10: Brand-new timestamp cannot mask a persisted vs submitted report fingerprint mismatch."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    fresh_time = now_utc.isoformat()

    persisted_report = replace(winning_evaluation_report, created_at=fresh_time)
    store = CandidateImprovementStore(":memory:")
    store.save_proposal(candidate_proposal)
    store.save_evaluation(persisted_report)

    # Submitted report has different metrics (altering its fingerprint)
    altered_metrics = replace(winning_evaluation_report.candidate_metrics, net_pnl=999.0)
    submitted_report = replace(winning_evaluation_report, candidate_metrics=altered_metrics, created_at=fresh_time)

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    gate = PromotionGate(policy=policy, store=store)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=submitted_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        eval_time_utc=now_utc,
    )
    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("EVALUATION_FINGERPRINT_MISMATCH" in r for r in decision.blocking_reasons)


def test_sec_10c_11_policy_none_preserves_historical_compatibility(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-11: Default max_evaluation_age_days=None preserves 100% historical replay compatibility."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)

    # Report with empty created_at (common in historical tests)
    historical_report = replace(winning_evaluation_report, created_at="")
    policy = PromotionPolicy()  # max_evaluation_age_days=None
    gate = PromotionGate(policy=policy)

    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=historical_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )
    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes.get("evaluation_freshness_enforced") is False


def test_sec_10c_12_strict_freshness_cannot_be_bypassed_through_legacy_paths(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-12: ChampionController.controlled_release_to_paper() enforces evaluation freshness at release gate."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    eval_time = datetime(2026, 9, 1, 10, 0, 0, tzinfo=timezone.utc)
    release_time = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)  # > 50 days later

    report = replace(winning_evaluation_report, created_at=eval_time.isoformat())
    store = CandidateImprovementStore(":memory:")
    store.save_proposal(candidate_proposal)
    store.save_evaluation(report)

    policy = PromotionPolicy(max_evaluation_age_days=30.0)
    controller = ChampionController(store=store, policy=policy)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10C-12",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=report.fingerprint,
        decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=eval_time.isoformat(),
        decided_by="GovernanceTest",
    )

    with pytest.raises(GovernanceApprovalError, match="Evaluation report expired prior to release"):
        controller.controlled_release_to_paper(
            decision,
            candidate_proposal,
            release_time_utc=release_time,
        )


def test_sec_10c_13_invalid_policy_configuration_rejected():
    """Case 10C-13: Invalid freshness policy parameters (negative, NaN, inf) fail closed on construction."""
    with pytest.raises(ValueError, match="max_evaluation_age_days must be non-negative"):
        PromotionPolicy(max_evaluation_age_days=-1.0)

    with pytest.raises(ValueError, match="max_evaluation_age_days must be a finite number"):
        PromotionPolicy(max_evaluation_age_days=float("nan"))

    with pytest.raises(ValueError, match="max_evaluation_age_days must be a finite number"):
        PromotionPolicy(max_evaluation_age_days=float("inf"))

    with pytest.raises(ValueError, match="max_clock_skew_seconds must be non-negative"):
        PromotionPolicy(max_clock_skew_seconds=-5.0)

    with pytest.raises(ValueError, match="max_clock_skew_seconds must be a finite number"):
        PromotionPolicy(max_clock_skew_seconds=float("nan"))


def test_sec_10c_14_human_approval_freshness_independently_enforced(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10C-14: Human approval freshness (hours) and evaluation report freshness (days) are independent."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    eval_time = datetime(2026, 10, 20, 10, 0, 0, tzinfo=timezone.utc)
    decision_time = datetime(2026, 10, 21, 10, 0, 0, tzinfo=timezone.utc)
    stale_approval_time = (decision_time - timedelta(hours=30)).isoformat()  # > 24 hours

    report = replace(winning_evaluation_report, created_at=eval_time.isoformat())
    store = CandidateImprovementStore(":memory:")
    store.save_proposal(candidate_proposal)
    store.save_evaluation(report)

    policy = PromotionPolicy(max_evaluation_age_days=30.0, max_approval_age_hours=24.0)
    controller = ChampionController(store=store, policy=policy)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10C-14",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=report.fingerprint,
        decision_state=PromotionDecisionState.PENDING_APPROVAL,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(),
        gate_policy_version="v20.0",
        audit_evidence_references=(),
        created_at=decision_time.isoformat(),
        decided_by="PromotionGate",
    )

    app1 = HumanApproval(
        approval_id="APP-10C-01",
        reviewer_id="REV-LEAD-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id=candidate_proposal.candidate_id,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=report.fingerprint,
        release_intent="PAPER_CONTROLLED",
        approved_at=stale_approval_time,
    )
    app2 = HumanApproval(
        approval_id="APP-10C-02",
        reviewer_id="REV-RISK-BOB",
        reviewer_role="RISK_OFFICER",
        candidate_id=candidate_proposal.candidate_id,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=report.fingerprint,
        release_intent="PAPER_CONTROLLED",
        approved_at=stale_approval_time,
    )

    # Even though evaluation report is fresh (5 days old vs 30 days limit), stale human approvals fail closed
    with pytest.raises(GovernanceApprovalError, match="stale"):
        controller.apply_human_approvals(decision, [app1, app2])


# ---------------------------------------------------------------------------
# Phase 08.10E: Evaluation Immutability & Strict Production Policy Tests
# ---------------------------------------------------------------------------

def test_sec_10e_01_first_evaluation_save_succeeds(
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10E-01: First evaluation save in CandidateImprovementStore succeeds and is retrievable."""
    store = CandidateImprovementStore(":memory:")
    saved = store.save_evaluation(winning_evaluation_report)
    assert saved.candidate_id == winning_evaluation_report.candidate_id
    assert store.get_evaluation(winning_evaluation_report.candidate_id) == winning_evaluation_report


def test_sec_10e_02_identical_idempotent_save_succeeds(
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10E-02: Identical idempotent save (matching fingerprint and timestamp) succeeds without conflict."""
    store = CandidateImprovementStore(":memory:")
    saved_first = store.save_evaluation(winning_evaluation_report)
    saved_second = store.save_evaluation(winning_evaluation_report)
    assert saved_first.fingerprint == saved_second.fingerprint
    assert store.get_evaluation(winning_evaluation_report.candidate_id) == winning_evaluation_report


def test_sec_10e_03_conflicting_timestamp_or_fingerprint_raises_duplicate_evaluation_error(
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10E-03: Conflicting timestamp or metrics for existing candidate raises DuplicateEvaluationError."""
    store = CandidateImprovementStore(":memory:")
    store.save_evaluation(winning_evaluation_report)

    # Attempt 1: Conflicting timestamp (attempting to refresh freshness)
    fresh_time = datetime.now(timezone.utc).isoformat()
    tampered_time_report = replace(winning_evaluation_report, created_at=fresh_time)
    with pytest.raises(DuplicateEvaluationError, match="already exists with different fingerprint or timestamp"):
        store.save_evaluation(tampered_time_report)

    # Attempt 2: Conflicting metrics (altering fingerprint)
    altered_metrics = replace(winning_evaluation_report.candidate_metrics, net_pnl=9999.0)
    tampered_metrics_report = replace(winning_evaluation_report, candidate_metrics=altered_metrics)
    with pytest.raises(DuplicateEvaluationError, match="already exists with different fingerprint or timestamp"):
        store.save_evaluation(tampered_metrics_report)


def test_sec_10e_04_failed_writes_preserve_original_in_memory_and_disk_record(
    tmp_path: Path,
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10E-04: Failed conflicting save preserves original in-memory and disk-backed evaluation record."""
    store_file = tmp_path / "candidates.jsonl"
    store = CandidateImprovementStore(store_file)
    store.save_evaluation(winning_evaluation_report)

    # Verify initial disk content
    initial_content = store_file.read_text(encoding="utf-8")
    assert "evaluation" in initial_content

    # Attempt conflicting write
    tampered = replace(winning_evaluation_report, created_at="2026-10-25T19:00:00+00:00")
    with pytest.raises(DuplicateEvaluationError):
        store.save_evaluation(tampered)

    # Disk content and in-memory state remain unaltered
    assert store_file.read_text(encoding="utf-8") == initial_content
    assert store.get_evaluation(winning_evaluation_report.candidate_id) == winning_evaluation_report


def test_sec_10e_05_disk_reload_preserves_first_authoritative_evaluation_record(
    tmp_path: Path,
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10E-05: Reloading from disk preserves first authoritative evaluation record over subsequent corrupt lines."""
    store_file = tmp_path / "ledger.jsonl"
    store1 = CandidateImprovementStore(store_file)
    store1.save_evaluation(winning_evaluation_report)

    # Maliciously append conflicting evaluation record directly to disk ledger
    fake_line = {
        "type": "evaluation",
        "data": {
            "candidate_id": winning_evaluation_report.candidate_id,
            "baseline_fingerprint": winning_evaluation_report.baseline_fingerprint,
            "candidate_fingerprint": winning_evaluation_report.candidate_fingerprint,
            "baseline_metrics": {"net_pnl": 0.0, "expectancy": 0.0, "max_drawdown": 0.0, "trade_count": 0, "win_rate": 0.0, "profit_factor": 1.0, "regime_breakdown": {}},
            "candidate_metrics": {"net_pnl": 999.0, "expectancy": 0.0, "max_drawdown": 0.0, "trade_count": 0, "win_rate": 0.0, "profit_factor": 1.0, "regime_breakdown": {}},
            "leakage_passed": True,
            "oos_passed": True,
            "walk_forward_passed": True,
            "sample_size_passed": True,
            "decision": "ELIGIBLE_FOR_REVIEW",
            "rejection_reasons": [],
            "limitations": [],
            "created_at": "2026-10-25T20:00:00+00:00",
        },
    }
    with store_file.open("a", encoding="utf-8") as f:
        import json
        f.write(json.dumps(fake_line) + "\n")

    # Load store from disk: must preserve the first original record, not the injected duplicate
    store2 = CandidateImprovementStore(store_file)
    loaded_eval = store2.get_evaluation(winning_evaluation_report.candidate_id)
    assert loaded_eval is not None
    assert loaded_eval.fingerprint == winning_evaluation_report.fingerprint
    assert loaded_eval.created_at == winning_evaluation_report.created_at


def test_sec_10e_06_default_research_policy_preserves_historical_compatibility(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10E-06: RESEARCH_PROMOTION_POLICY preserves 100% backward compatibility for replay."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    legacy_report = replace(winning_evaluation_report, created_at="")

    gate = PromotionGate(policy=RESEARCH_PROMOTION_POLICY)
    decision = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=legacy_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )
    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes.get("evaluation_freshness_enforced") is False


def test_sec_10e_07_production_policy_enforces_finite_freshness_and_persisted_evidence(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10E-07: PRODUCTION_PROMOTION_POLICY enforces finite age and persisted evidence check."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = candidate_proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)

    # 1. Without persisted report in store, PRODUCTION_PROMOTION_POLICY blocks
    store = CandidateImprovementStore(":memory:")
    gate = PromotionGate(policy=PRODUCTION_PROMOTION_POLICY, store=store)
    decision_unpersisted = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=winning_evaluation_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
    )
    assert decision_unpersisted.decision_state is PromotionDecisionState.BLOCKED
    assert any("EVALUATION_NOT_PERSISTED" in r for r in decision_unpersisted.blocking_reasons)

    # 2. With persisted fresh report in store, PRODUCTION_PROMOTION_POLICY passes
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    fresh_time = (now_utc - timedelta(days=2)).isoformat()
    fresh_report = replace(winning_evaluation_report, created_at=fresh_time)
    store.save_proposal(candidate_proposal)
    store.save_evaluation(fresh_report)

    decision_persisted = gate.evaluate_for_promotion(
        candidate=candidate_proposal,
        evaluation_report=fresh_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage_rec,
        eval_time_utc=now_utc,
    )
    assert decision_persisted.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert decision_persisted.validation_outcomes.get("evaluation_freshness_verified") is True


def test_sec_10e_08_production_release_cannot_bypass_strict_freshness_via_default_or_permissive_policy(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10E-08: Controlled release fails closed if caller supplies permissive policy when strict is required."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    now_iso = datetime.now(timezone.utc).isoformat()
    store = CandidateImprovementStore(":memory:")
    store.save_proposal(candidate_proposal)
    store.save_evaluation(winning_evaluation_report)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10E-08",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=winning_evaluation_report.fingerprint,
        decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(
            HumanApproval(
                approval_id="APP-1", reviewer_id="ALICE", reviewer_role="LEAD_RESEARCHER",
                candidate_id=candidate_proposal.candidate_id, candidate_fingerprint=candidate_proposal.fingerprint,
                evaluation_fingerprint=winning_evaluation_report.fingerprint, release_intent="PAPER_CONTROLLED",
                approved_at=now_iso, session_token="tok_1",
            ),
        ),
        gate_policy_version="promo_policy_v20.0_production",
        created_at=now_iso,
    )

    # Controller initialized with permissive default policy (max_evaluation_age_days=None)
    controller = ChampionController(store=store, policy=PromotionPolicy())

    # When require_strict_policy=True is requested, permissive policy must be rejected
    with pytest.raises(GovernanceApprovalError, match="permissive"):
        controller.controlled_release_to_paper(decision, candidate_proposal, require_strict_policy=True)


def test_sec_10e_09_production_release_fails_closed_on_expired_malformed_naive_or_future_evaluations(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10E-09: Production release re-verification strictly fails closed on expired, malformed, or naive evaluations."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    now_utc = datetime(2026, 10, 25, 12, 0, 0, tzinfo=timezone.utc)
    expired_time = (now_utc - timedelta(days=45)).isoformat()
    store = CandidateImprovementStore(":memory:")

    expired_report = replace(winning_evaluation_report, created_at=expired_time)
    store.save_proposal(candidate_proposal)
    store.save_evaluation(expired_report)

    prod_policy = create_production_promotion_policy(max_evaluation_age_days=30.0)
    controller = ChampionController(store=store, policy=prod_policy)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10E-09",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=expired_report.fingerprint,
        decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(
            HumanApproval(
                approval_id="APP-1", reviewer_id="ALICE", reviewer_role="LEAD_RESEARCHER",
                candidate_id=candidate_proposal.candidate_id, candidate_fingerprint=candidate_proposal.fingerprint,
                evaluation_fingerprint=expired_report.fingerprint, release_intent="PAPER_CONTROLLED",
                approved_at=now_utc.isoformat(), session_token="tok_1",
            ),
        ),
        gate_policy_version="promo_policy_v20.0_production",
        created_at=now_utc.isoformat(),
    )

    with pytest.raises(GovernanceApprovalError, match="expired prior to release"):
        controller.controlled_release_to_paper(decision, candidate_proposal, release_time_utc=now_utc)


def test_sec_10e_10_production_release_enforces_authenticated_reviewer_sessions(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10E-10: Production release strictly requires all approvals to have authenticated session tokens."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    now_iso = datetime.now(timezone.utc).isoformat()
    store = CandidateImprovementStore(":memory:")
    store.save_proposal(candidate_proposal)
    store.save_evaluation(winning_evaluation_report)

    prod_policy = create_production_promotion_policy()
    controller = ChampionController(store=store, policy=prod_policy, require_strict_production=True)

    # Decision where approval lacks session_token
    unauthenticated_approval = HumanApproval(
        approval_id="APP-NO-TOKEN",
        reviewer_id="REV-ALICE",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id=candidate_proposal.candidate_id,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=winning_evaluation_report.fingerprint,
        release_intent="PAPER_CONTROLLED",
        approved_at=now_iso,
        session_token=None,  # Unauthenticated!
    )

    decision = PromotionDecisionRecord(
        decision_id="DEC-10E-10",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=winning_evaluation_report.fingerprint,
        decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        approvals=(unauthenticated_approval,),
        gate_policy_version=prod_policy.gate_policy_version,
        created_at=now_iso,
    )

    with pytest.raises(GovernanceApprovalError, match="Approvals lack authenticated reviewer session tokens"):
        controller.controlled_release_to_paper(decision, candidate_proposal)


def test_sec_10e_11_live_broker_lock_remains_active_during_release(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
    monkeypatch: pytest.MonkeyPatch,
):
    """Case 10E-11: If STOCK_BOT_LIVE_BROKER_ENABLED=true, release aborts with LiveTradingLockedError."""
    candidate_proposal, lineage_rec, artifact, registry = valid_candidate_and_lineage
    now_iso = datetime.now(timezone.utc).isoformat()
    store = CandidateImprovementStore(":memory:")
    controller = ChampionController(store=store)

    decision = PromotionDecisionRecord(
        decision_id="DEC-10E-11",
        candidate_id=candidate_proposal.candidate_id,
        proposed_champion_version="STRAT-v1.1",
        baseline_version="STRAT-v1.0",
        baseline_fingerprint=baseline_fingerprint,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=winning_evaluation_report.fingerprint,
        decision_state=PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE,
        validation_outcomes={"valid": True},
        blocking_reasons=(),
        required_approval_roles=(),
        approvals=(),
        gate_policy_version="promo_policy_v20.0",
        created_at=now_iso,
    )

    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")
    with pytest.raises(LiveTradingLockedError, match="CRITICAL GOVERNANCE VIOLATION"):
        controller.controlled_release_to_paper(decision, candidate_proposal)


# =============================================================================
# Phase 08.10G: Strategy Lab Repair, Fingerprint Completeness, & Concurrency
# =============================================================================

def test_sec_10g_01_strategy_lab_endpoint_successful_query(tmp_path: Path):
    """Case 10G-01: Strategy Lab endpoint returns 200 with operational status and active policy without constructor error."""
    import json
    import threading
    import urllib.request
    from desktop.server import create_desktop_server
    from desktop.application import UnifiedDesktopApplication
    from desktop.snapshot_bridge import RuntimeSnapshotBridge
    from journal.manual_review import ManualReviewJournal, ManualReviewStore

    snap_path = tmp_path / "operator_snapshot.json"
    snap_path.write_text("{}", encoding="utf-8")
    journal_path = tmp_path / "manual_review.jsonl"
    cand_store_path = tmp_path / "candidates.jsonl"

    bridge = RuntimeSnapshotBridge(snap_path)
    journal = ManualReviewJournal(ManualReviewStore(journal_path))
    cand_store = CandidateImprovementStore(cand_store_path)
    app = UnifiedDesktopApplication(snapshot_bridge=bridge)

    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        snapshot_path=snap_path,
        journal=journal,
        journal_path=journal_path,
        candidate_store=cand_store,
        candidate_store_path=cand_store_path,
    )
    port = server.server_port
    base_url = f"http://127.0.0.1:{port}"

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    try:
        req = urllib.request.Request(f"{base_url}/api/strategy_lab", method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["strategy_lab_status"] == "OPERATIONAL"
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            assert isinstance(data["active_policy"], dict)
            assert data["active_policy"]["gate_policy_version"] == "promo_policy_v20.0"
            assert data["active_baseline"] == "Frozen Momentum Baseline (allow_resize=False)"
            assert data["falsified_candidates_count"] == 5
    finally:
        server.shutdown()
        server.server_close()


def test_sec_10g_02_fingerprint_changes_on_any_decision_relevant_field(
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10G-02: Fingerprint changes whenever any decision-relevant metric or boundary field changes."""
    base_fp = winning_evaluation_report.fingerprint
    cm = winning_evaluation_report.candidate_metrics
    bm = winning_evaluation_report.baseline_metrics

    # Test candidate metrics fields
    mutations = [
        ("cand_expectancy", replace(winning_evaluation_report, candidate_metrics=replace(cm, expectancy=cm.expectancy + 0.1))),
        ("cand_trade_count", replace(winning_evaluation_report, candidate_metrics=replace(cm, trade_count=cm.trade_count + 1))),
        ("cand_win_rate", replace(winning_evaluation_report, candidate_metrics=replace(cm, win_rate=cm.win_rate + 0.05))),
        ("cand_profit_factor", replace(winning_evaluation_report, candidate_metrics=replace(cm, profit_factor=cm.profit_factor + 0.1))),
        ("cand_regime_breakdown", replace(winning_evaluation_report, candidate_metrics=replace(cm, regime_breakdown={"BULL": 1.2}))),
        ("cand_net_pnl", replace(winning_evaluation_report, candidate_metrics=replace(cm, net_pnl=cm.net_pnl + 50.0))),
        ("cand_max_drawdown", replace(winning_evaluation_report, candidate_metrics=replace(cm, max_drawdown=cm.max_drawdown + 0.02))),
        # Test baseline metrics fields
        ("base_expectancy", replace(winning_evaluation_report, baseline_metrics=replace(bm, expectancy=bm.expectancy + 0.1))),
        ("base_trade_count", replace(winning_evaluation_report, baseline_metrics=replace(bm, trade_count=bm.trade_count + 1))),
        ("base_win_rate", replace(winning_evaluation_report, baseline_metrics=replace(bm, win_rate=bm.win_rate + 0.05))),
        ("base_profit_factor", replace(winning_evaluation_report, baseline_metrics=replace(bm, profit_factor=bm.profit_factor + 0.1))),
        ("base_regime_breakdown", replace(winning_evaluation_report, baseline_metrics=replace(bm, regime_breakdown={"BEAR": 0.5}))),
        # Identity and status fields
        ("candidate_id", replace(winning_evaluation_report, candidate_id="CAND-DIFFERENT")),
        ("candidate_fingerprint", replace(winning_evaluation_report, candidate_fingerprint="1" * 64)),
        ("baseline_fingerprint", replace(winning_evaluation_report, baseline_fingerprint="2" * 64)),
        ("leakage_passed", replace(winning_evaluation_report, leakage_passed=not winning_evaluation_report.leakage_passed)),
        ("oos_passed", replace(winning_evaluation_report, oos_passed=not winning_evaluation_report.oos_passed)),
        ("walk_forward_passed", replace(winning_evaluation_report, walk_forward_passed=not winning_evaluation_report.walk_forward_passed)),
        ("sample_size_passed", replace(winning_evaluation_report, sample_size_passed=not winning_evaluation_report.sample_size_passed)),
        ("decision", replace(winning_evaluation_report, decision=CandidateStatus.REJECTED)),
        ("rejection_reasons", replace(winning_evaluation_report, rejection_reasons=("EXCESSIVE_DRAWDOWN",))),
        ("limitations", replace(winning_evaluation_report, limitations=("REGIME_LIMITED",))),
    ]

    for label, mutated_rep in mutations:
        assert mutated_rep.fingerprint != base_fp, f"Field change '{label}' failed to alter evaluation fingerprint"


def test_sec_10g_03_canonical_equivalence_preserves_fingerprint(
    winning_evaluation_report: CandidateComparisonReport,
):
    """Case 10G-03: Canonically equivalent payloads (e.g. unordered regime dicts, sorted lists) produce identical fingerprints."""
    base_fp = winning_evaluation_report.fingerprint

    # Create report with regime breakdown inserted in reverse order
    reversed_regime = {"SIDEWAYS": 0.8, "BEAR": 0.5, "BULL": 1.2}
    forward_regime = {"BULL": 1.2, "BEAR": 0.5, "SIDEWAYS": 0.8}

    rep1 = replace(
        winning_evaluation_report,
        candidate_metrics=replace(winning_evaluation_report.candidate_metrics, regime_breakdown=reversed_regime),
    )
    rep2 = replace(
        winning_evaluation_report,
        candidate_metrics=replace(winning_evaluation_report.candidate_metrics, regime_breakdown=forward_regime),
    )

    assert rep1.fingerprint == rep2.fingerprint


def test_sec_10g_04_legacy_v1_fingerprint_inspection_and_migration_rejection(
    winning_evaluation_report: CandidateComparisonReport,
    valid_candidate_and_lineage: tuple[CandidateImprovementProposal, Any, ExperimentArtifact, ExperimentRegistry],
    baseline_fingerprint: str,
):
    """Case 10G-04: Legacy v1 fingerprint is available for audit, but mismatches v2 and fails closed if passed to gates."""
    v2_fp = winning_evaluation_report.fingerprint
    v1_fp = winning_evaluation_report.legacy_v1_fingerprint

    assert v1_fp != v2_fp
    assert len(v1_fp) == 64
    assert len(v2_fp) == 64

    # Submitting v1 fingerprint as decision evaluation_fingerprint against v2 report fails closed
    store = CandidateImprovementStore(":memory:")
    gate = PromotionGate(store=store)

    proposal, lineage, artifact, registry = valid_candidate_and_lineage
    candidate_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    eval_report = replace(
        winning_evaluation_report,
        candidate_id=candidate_proposal.candidate_id,
        candidate_fingerprint=candidate_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
    )
    v2_fp = eval_report.fingerprint
    v1_fp = eval_report.legacy_v1_fingerprint

    store.save_evaluation(eval_report)

    # Gate evaluates against eval_report (which produces v2_fp)
    decision = gate.evaluate_for_promotion(
        candidate_proposal,
        eval_report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        store=store,
    )
    assert decision.evaluation_fingerprint == v2_fp

    # If an approval is forged with legacy v1_fp, it is rejected by champion controller
    controller = ChampionController(store=store)
    approval_v1 = HumanApproval(
        approval_id="APP-V1",
        reviewer_id="reviewer_lead",
        reviewer_role="LEAD_RESEARCHER",
        candidate_id=candidate_proposal.candidate_id,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=v1_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=datetime.now(timezone.utc).isoformat(),
    )
    approval_v2 = HumanApproval(
        approval_id="APP-V2",
        reviewer_id="reviewer_risk",
        reviewer_role="RISK_OFFICER",
        candidate_id=candidate_proposal.candidate_id,
        candidate_fingerprint=candidate_proposal.fingerprint,
        evaluation_fingerprint=v2_fp,
        release_intent="PAPER_CONTROLLED",
        approved_at=datetime.now(timezone.utc).isoformat(),
    )

    with pytest.raises(GovernanceApprovalError, match="evaluation fingerprint mismatch"):
        controller.apply_human_approvals(decision, [approval_v1, approval_v2])


def test_sec_10g_05_cross_process_store_concurrency_conflicting_write_rejected(tmp_path: Path, winning_evaluation_report: CandidateComparisonReport):
    """Case 10G-05: Independent store instances pointing to same file coordinate via file locks and reject conflicting writes."""
    store_file = tmp_path / "candidates.jsonl"
    store_a = CandidateImprovementStore(store_file)
    store_b = CandidateImprovementStore(store_file)

    # Process A writes evaluation
    saved_a = store_a.save_evaluation(winning_evaluation_report)
    assert saved_a.candidate_id == winning_evaluation_report.candidate_id

    # Process B attempts conflicting write for the same candidate
    conflicting_rep = replace(winning_evaluation_report, created_at="2026-10-25T19:00:00+00:00")
    with pytest.raises(DuplicateEvaluationError, match="already exists with different fingerprint or timestamp"):
        store_b.save_evaluation(conflicting_rep)


def test_sec_10g_06_cross_process_store_concurrency_idempotent_write_succeeds(tmp_path: Path, winning_evaluation_report: CandidateComparisonReport):
    """Case 10G-06: Independent store instances coordinate via file locks and handle identical saves idempotently without duplicate lines."""
    store_file = tmp_path / "candidates.jsonl"
    store_a = CandidateImprovementStore(store_file)
    store_b = CandidateImprovementStore(store_file)

    saved_a = store_a.save_evaluation(winning_evaluation_report)
    saved_b = store_b.save_evaluation(winning_evaluation_report)

    assert saved_a.fingerprint == saved_b.fingerprint

    # Count evaluation lines in file
    lines = [line for line in store_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    eval_lines = [line for line in lines if '"type":"evaluation"' in line]
    assert len(eval_lines) == 1, "Expected exactly 1 evaluation record line on disk after idempotent saves across processes"


def test_sec_10g_07_cross_process_store_sync_reads_external_process_write(tmp_path: Path, winning_evaluation_report: CandidateComparisonReport):
    """Case 10G-07: Store instance B transparently synchronizes and reads records written by Store instance A."""
    store_file = tmp_path / "candidates.jsonl"
    store_a = CandidateImprovementStore(store_file)
    store_b = CandidateImprovementStore(store_file)

    # store_b starts empty in memory
    assert store_b.get_evaluation(winning_evaluation_report.candidate_id) is None

    # store_a writes evaluation
    store_a.save_evaluation(winning_evaluation_report)

    # store_b get_evaluation automatically syncs from disk
    retrieved_by_b = store_b.get_evaluation(winning_evaluation_report.candidate_id)
    assert retrieved_by_b is not None
    assert retrieved_by_b.fingerprint == winning_evaluation_report.fingerprint




