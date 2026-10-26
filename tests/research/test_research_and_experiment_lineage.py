"""Comprehensive test suite for C01 (Research Workbench) & C03 (Experiment Registry Integration).

Verifies the cryptographic end-to-end lineage:
Research Run / Corpus -> Experiment Record -> Artifact Provenance ->
Candidate Proposal -> Evaluation Evidence -> Phase 20 Promotion Review.

Strict boundaries:
- Fails closed on any missing, altered, or contradictory evidence.
- Observation-only execution: live broker remains locked at all times.
"""

from __future__ import annotations

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest

from candidate_improvement.champion_controller import assert_live_broker_locked
from candidate_improvement.models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    PromotionDecisionState,
    PromotionPolicy,
)
from candidate_improvement.promotion_gate import PromotionGate
from candidate_improvement.provenance import (
    create_candidate_proposal_from_experiment,
    verify_proposal_lineage,
)
from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord, build_lineage
from experiments.record import ExperimentRecord
from learning.models import ErrorClass, LearningExperience, LearningPattern
from research.contracts import ResearchDocument
from research.corpus.schema import (
    HistoricalResearchCorpus,
    ResearchCorpusDocument,
    ResearchCorpusManifest,
)
from research.evaluation.intelligence import (
    ResearchEvaluationObservation,
    evaluate_research_outcomes,
)
from research.evaluation.oos import evaluate_research_oos
from self_learning.experiments import ExperimentArtifact, ExperimentRegistry


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def baseline_fingerprint() -> str:
    return "a" * 64


@pytest.fixture
def sample_research_corpus() -> HistoricalResearchCorpus:
    """Deterministic research corpus with immutable manifest and document."""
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
def sample_experiment_definition() -> ExperimentDefinition:
    return ExperimentDefinition(
        experiment_id="EXP-2026-001",
        research_question="Does higher RVOL threshold filter false breakouts?",
        hypothesis="Increasing baseline minimum RVOL to 1.3 reduces whipsaws.",
        failure_criterion="Net PnL degradation or drawdown increase > 1%.",
        dataset_version="v2026.1",
        code_version="git-f642594",
        period_start="2026-01-01T00:00:00Z",
        period_end="2026-06-30T23:59:59Z",
        symbols=("NIFTY 50", "INFY"),
        method="WALK_FORWARD_CROSS_VALIDATION",
        fixed_parameters=(("timeframe", "5m"),),
        allowed_change=("baseline.minimum_rvol",),
    )


@pytest.fixture
def sample_experiment_record(sample_experiment_definition: ExperimentDefinition) -> ExperimentRecord:
    return ExperimentRecord.from_definition(
        sample_experiment_definition,
        observations=120,
        label_distribution={"PROFITABLE": 75, "LOSS": 45},
        baseline_results={"net_pnl": 12500.0, "win_rate": 0.54, "max_drawdown": 0.045},
        model_results={"net_pnl": 16800.0, "win_rate": 0.62, "max_drawdown": 0.038},
        effective_sample_size_notes="Adequate sample size across 120 validated trades",
        limitations=("Historical regime may shift in volatile macro events",),
        interpretation="Confirmed significant reduction in false breakout losses",
        decision="KEEP",
        root_cause="False breakout noise in low relative volume conditions",
        lesson="Tighter volume threshold protects capital during low-momentum consolidations",
        next_experiment="Evaluate adaptive RVOL scaling by time-of-day",
    )


@pytest.fixture
def sample_learning_experience() -> LearningExperience:
    return LearningExperience(
        pattern=LearningPattern.LOW_RVOL_SIDEWAYS_BREAKOUT,
        error_class=ErrorClass.CONTEXT_LOSS_CLUSTER,
        evidence_count=3,
        population_count=3,
        source_trade_ids=("TRADE-001", "TRADE-002", "TRADE-003"),
        confidence=0.85,
    )


# ---------------------------------------------------------------------------
# Section 1: Module C01 — Research Workbench & Deterministic Corpus
# ---------------------------------------------------------------------------

def test_research_corpus_immutability_and_cryptographic_fingerprint(sample_research_corpus: HistoricalResearchCorpus):
    """C01: Verify research corpus produces a deterministic SHA-256 fingerprint."""
    fp1 = sample_research_corpus.fingerprint
    fp2 = sample_research_corpus.fingerprint
    assert len(fp1) == 64
    assert fp1 == fp2

    # Manifest and document consistency
    assert sample_research_corpus.manifest.dataset_id == "NSE-ANNOUNCEMENTS"
    assert sample_research_corpus.manifest.version == "v2026.1"
    assert len(sample_research_corpus.documents) == 1
    assert sample_research_corpus.documents[0].document.symbols == ("INFY",)


def test_research_out_of_sample_evaluation():
    """C01: Verify out-of-sample evaluation partitions chronologically with zero lookahead."""
    t0 = datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    observations = []
    for i in range(12):
        decision_t = t0 + timedelta(hours=i * 2)
        avail_t = decision_t - timedelta(minutes=5)
        outcome_t = decision_t + timedelta(hours=1)
        observations.append(
            ResearchEvaluationObservation(
                symbol="INFY",
                decision_time=decision_t,
                feature_available_at=avail_t,
                research_score=0.2 + (i % 3) * 0.1,
                outcome_timestamp=outcome_t,
                forward_return=0.01 if i % 2 == 0 else -0.005,
            )
        )

    result = evaluate_research_oos(
        observations,
        train_size=4,
        validation_size=2,
        test_size=2,
        purge=timedelta(minutes=30),
        step=2,
    )
    assert result.observations == 12
    assert len(result.folds) > 0
    assert result.pooled_test_evaluation is not None


# ---------------------------------------------------------------------------
# Section 2: Module C03 — Experiment Registry & Lineage Contracts
# ---------------------------------------------------------------------------

def test_experiment_registry_persistence_and_tamper_detection(
    tmp_path: Path,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
):
    """C03: Verify append-only JSONL ExperimentRegistry registers and verifies artifacts."""
    registry_file = tmp_path / "experiments.jsonl"
    registry = ExperimentRegistry(registry_file)

    artifact = registry.register(sample_experiment_definition, sample_experiment_record)
    assert artifact.fingerprint
    assert len(registry.records()) == 1

    # Duplicate registration must fail closed
    with pytest.raises(ValueError, match="already registered"):
        registry.register(sample_experiment_definition, sample_experiment_record)

    # Tampering with stored record fails closed on reload
    raw_text = registry_file.read_text(encoding="utf-8")
    tampered = raw_text.replace('"observations":120', '"observations":999')
    assert tampered != raw_text, "Failed to replace substring"
    registry_file.write_text(tampered, encoding="utf-8")

    tampered_registry = ExperimentRegistry(registry_file)
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        tampered_registry.records()


def test_lineage_record_generation_and_cryptographic_id(
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
):
    """C03: Verify LineageRecord binds definition, record, dataset, code, and corpus fingerprint."""
    lineage = build_lineage(
        sample_experiment_definition,
        sample_experiment_record,
        artifact_fingerprints={"corpus_fingerprint": sample_research_corpus.fingerprint},
    )

    assert lineage.experiment_id == sample_experiment_definition.experiment_id
    assert lineage.definition_fingerprint == sample_experiment_definition.fingerprint()
    assert lineage.record_fingerprint == sample_experiment_record.fingerprint()
    assert lineage.dataset_version == sample_experiment_definition.dataset_version
    assert lineage.code_version == sample_experiment_definition.code_version
    assert len(lineage.lineage_id) == 64
    assert lineage.lineage_id == lineage.computed_id()


# ---------------------------------------------------------------------------
# Section 3: Safe Integration Bridge (C01/C03 -> Phase 19 Proposals)
# ---------------------------------------------------------------------------

def test_create_candidate_from_experiment_bridge(
    tmp_path: Path,
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify factory builds valid candidate proposal and lineage, registered in experiment registry."""
    reg_file = tmp_path / "experiments.jsonl"
    reg = ExperimentRegistry(reg_file)

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-EXP-001",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
        artifact_fingerprints={"corpus_fingerprint": sample_research_corpus.fingerprint},
        experiment_registry=reg,
    )

    assert proposal.candidate_id == "CAND-EXP-001"
    assert proposal.status == CandidateStatus.PROPOSED
    assert proposal.experiment_id == sample_experiment_definition.experiment_id
    assert proposal.experiment_definition_fingerprint == sample_experiment_definition.fingerprint()
    assert proposal.dataset_version == sample_experiment_definition.dataset_version
    assert proposal.strategy_version == "STRAT-v1.1"

    # Lineage verification passes
    ver_res = verify_proposal_lineage(
        proposal,
        lineage_record=lineage,
        experiment_registry=reg,
    )
    assert ver_res.is_valid is True
    assert ver_res.lineage_id == lineage.lineage_id
    assert ver_res.reasons == ()


def test_verify_proposal_lineage_fail_closed_checks(
    tmp_path: Path,
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    baseline_fingerprint: str,
):
    """Verify that any provenance or fingerprint mismatch fails closed with explicit reasons."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-EXP-FAIL",
    )

    # 1. Tampered lineage ID
    tampered_lineage = LineageRecord(
        experiment_id=lineage.experiment_id,
        definition_fingerprint=lineage.definition_fingerprint,
        record_fingerprint=lineage.record_fingerprint,
        dataset_version=lineage.dataset_version,
        code_version=lineage.code_version,
        artifact_fingerprints=lineage.artifact_fingerprints,
        parent_lineage_ids=lineage.parent_lineage_ids,
        lineage_id="f" * 64,  # altered
    )
    res_tamper = verify_proposal_lineage(proposal, lineage_record=tampered_lineage)
    assert res_tamper.is_valid is False
    assert any("does not match computed hash" in r for r in res_tamper.reasons)

    # 2. Mismatched experiment_id
    mismatched_lineage = LineageRecord(
        experiment_id="OTHER-EXP-ID",
        definition_fingerprint=lineage.definition_fingerprint,
        record_fingerprint=lineage.record_fingerprint,
        dataset_version=lineage.dataset_version,
        code_version=lineage.code_version,
    ).with_computed_id()
    res_id = verify_proposal_lineage(proposal, lineage_record=mismatched_lineage)
    assert res_id.is_valid is False
    assert any("does not match candidate" in r for r in res_id.reasons)

    # 3. Mismatched dataset_version
    mismatched_ds = LineageRecord(
        experiment_id=lineage.experiment_id,
        definition_fingerprint=lineage.definition_fingerprint,
        record_fingerprint=lineage.record_fingerprint,
        dataset_version="v9999.0",
        code_version=lineage.code_version,
    ).with_computed_id()
    res_ds = verify_proposal_lineage(proposal, lineage_record=mismatched_ds)
    assert res_ds.is_valid is False
    assert any("dataset_version" in r for r in res_ds.reasons)

    # 4. Modified experiment-definition fingerprint
    modified_def_fp = LineageRecord(
        experiment_id=lineage.experiment_id,
        definition_fingerprint="1" * 64,
        record_fingerprint=lineage.record_fingerprint,
        dataset_version=lineage.dataset_version,
        code_version=lineage.code_version,
    ).with_computed_id()
    res_fp = verify_proposal_lineage(proposal, lineage_record=modified_def_fp)
    assert res_fp.is_valid is False
    assert any("definition_fingerprint" in r for r in res_fp.reasons)

    # 5. Missing or unknown experiment artifacts in registry
    empty_reg_file = tmp_path / "empty_experiments.jsonl"
    empty_reg = ExperimentRegistry(empty_reg_file)
    res_unk = verify_proposal_lineage(
        proposal,
        lineage_record=lineage,
        experiment_registry=empty_reg,
    )
    assert res_unk.is_valid is False
    assert any("not found in experiment registry" in r for r in res_unk.reasons)


# ---------------------------------------------------------------------------
# Section 4: Promotion Gate Lineage Enforcement (Phase 20)
# ---------------------------------------------------------------------------

def test_promotion_gate_with_verified_lineage_passes(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    baseline_fingerprint: str,
):
    """Verify that PromotionGate accepts a candidate with matching immutable LineageRecord."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-PROMO-OK",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
    )

    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)

    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=16800.0,
            expectancy=140.0,
            win_rate=0.62,
            profit_factor=1.85,
            max_drawdown=0.038,
            trade_count=120,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0,
            expectancy=104.0,
            win_rate=0.54,
            profit_factor=1.45,
            max_drawdown=0.045,
            trade_count=120,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
    )

    assert decision.decision_state == PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes["lineage_provenance_verified"] is True
    assert lineage.lineage_id in decision.audit_evidence_references
    assert len(decision.blocking_reasons) == 0


def test_promotion_gate_with_corrupted_lineage_fails_closed(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    baseline_fingerprint: str,
):
    """Verify that PromotionGate BLOCKS when lineage record is corrupted or mismatched."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-PROMO-BLOCK",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
    )

    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)

    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=16800.0,
            expectancy=140.0,
            win_rate=0.62,
            profit_factor=1.85,
            max_drawdown=0.038,
            trade_count=120,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0,
            expectancy=104.0,
            win_rate=0.54,
            profit_factor=1.45,
            max_drawdown=0.045,
            trade_count=120,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    corrupted_lineage = LineageRecord(
        experiment_id=lineage.experiment_id,
        definition_fingerprint="0" * 64,  # mismatched definition fingerprint
        record_fingerprint=lineage.record_fingerprint,
        dataset_version=lineage.dataset_version,
        code_version=lineage.code_version,
    ).with_computed_id()

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=corrupted_lineage,
    )

    assert decision.decision_state == PromotionDecisionState.BLOCKED
    assert decision.validation_outcomes["lineage_provenance_verified"] is False
    assert any("PROVENANCE_MISMATCH" in r for r in decision.blocking_reasons)


def test_promotion_gate_blocks_when_policy_requires_lineage_and_none_provided(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    baseline_fingerprint: str,
):
    """Verify that when PromotionPolicy.require_lineage_verification=True, missing lineage BLOCKS promotion."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-PROMO-MISSING-LINEAGE",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
    )

    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)

    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=16800.0,
            expectancy=140.0,
            win_rate=0.62,
            profit_factor=1.85,
            max_drawdown=0.038,
            trade_count=120,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0,
            expectancy=104.0,
            win_rate=0.54,
            profit_factor=1.45,
            max_drawdown=0.045,
            trade_count=120,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    strict_policy = PromotionPolicy(require_lineage_verification=True)
    gate = PromotionGate(policy=strict_policy)

    # Evaluate WITHOUT lineage_record
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=None,
    )

    assert decision.decision_state == PromotionDecisionState.BLOCKED
    assert decision.validation_outcomes["lineage_provenance_verified"] is False
    assert any("PROVENANCE_MISSING" in r for r in decision.blocking_reasons)


def test_research_corpus_direct_integration_and_version_mismatch(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify C01 (Research Workbench Corpus) binds directly into proposal and lineage, and detects version mismatch."""
    # 1. Successful direct binding
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-CORPUS-001",
        research_corpus=sample_research_corpus,
    )

    artifact_map = dict(lineage.artifact_fingerprints)
    assert "corpus_fingerprint" in artifact_map
    assert artifact_map["corpus_fingerprint"] == sample_research_corpus.fingerprint

    # Verification with research_corpus passes
    res = verify_proposal_lineage(proposal, lineage_record=lineage, research_corpus=sample_research_corpus)
    assert res.is_valid is True
    assert len(res.reasons) == 0

    # 2. Version mismatch fails closed at creation
    mismatched_manifest = ResearchCorpusManifest(
        dataset_id=sample_research_corpus.manifest.dataset_id,
        version="v2025.MISMATCH",
        source=sample_research_corpus.manifest.source,
        accessed_at=sample_research_corpus.manifest.accessed_at,
        time_start=sample_research_corpus.manifest.time_start,
        time_end=sample_research_corpus.manifest.time_end,
        document_count=sample_research_corpus.manifest.document_count,
    )
    mismatched_corpus = HistoricalResearchCorpus(
        manifest=mismatched_manifest,
        documents=sample_research_corpus.documents,
    )

    with pytest.raises(ValueError, match="does not match experiment_definition dataset_version"):
        create_candidate_proposal_from_experiment(
            experience=sample_learning_experience,
            experiment_definition=sample_experiment_definition,
            experiment_record=sample_experiment_record,
            baseline_strategy_fingerprint=baseline_fingerprint,
            parameter_changes={"baseline.minimum_rvol": 1.3},
            candidate_id="CAND-MISMATCH-001",
            research_corpus=mismatched_corpus,
        )


def test_verify_proposal_lineage_detects_corrupted_research_corpus(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify that tampering with corpus documents or manifest is detected during lineage verification."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-CORPUS-TAMPER",
        research_corpus=sample_research_corpus,
    )

    # Create tampered corpus with modified document payload
    tampered_doc = ResearchDocument(
        document_id="DOC-NSE-001",
        source_id="NSE",
        external_id="EXT-001",
        title="Tampered Document",
        content="Altered content.",
        content_hash="f" * 64,
        published_at=sample_research_corpus.documents[0].document.published_at,
        observed_at=sample_research_corpus.documents[0].document.observed_at,
        processed_at=sample_research_corpus.documents[0].document.processed_at,
        available_at=sample_research_corpus.documents[0].document.available_at,
        symbols=("INFY",),
        entities=("Infosys Ltd",),
    )
    tampered_corpus = HistoricalResearchCorpus(
        manifest=sample_research_corpus.manifest,
        documents=(
            ResearchCorpusDocument(
                document=tampered_doc,
                dataset_id="NSE-ANNOUNCEMENTS",
                dataset_version="v2026.1",
                source_reference="NSE",
            ),
        ),
    )

    res = verify_proposal_lineage(proposal, lineage_record=lineage, research_corpus=tampered_corpus)
    assert res.is_valid is False
    assert any("research corpus fingerprint" in r and "does not match lineage artifact fingerprint" in r for r in res.reasons)


def test_promotion_gate_with_research_corpus_integration_passes(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify PromotionGate passes when provided verified research corpus along with LineageRecord."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-PROMO-CORPUS-OK",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
        research_corpus=sample_research_corpus,
    )

    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=17500.0,
            expectancy=145.0,
            win_rate=0.63,
            profit_factor=1.90,
            max_drawdown=0.035,
            trade_count=120,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0,
            expectancy=104.0,
            win_rate=0.54,
            profit_factor=1.45,
            max_drawdown=0.045,
            trade_count=120,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=sample_research_corpus,
    )

    assert decision.decision_state == PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes["lineage_provenance_verified"] is True
    assert lineage.lineage_id in decision.audit_evidence_references
    assert any(ref.startswith("corpus:") for ref in decision.audit_evidence_references)
    assert len(decision.blocking_reasons) == 0


def test_promotion_gate_rejects_corrupted_research_corpus(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify PromotionGate fails closed when provided corrupted research corpus."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-PROMO-CORPUS-BAD",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
        research_corpus=sample_research_corpus,
    )

    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
        candidate_metrics=CandidateComparisonMetrics(
            net_pnl=17500.0,
            expectancy=145.0,
            win_rate=0.63,
            profit_factor=1.90,
            max_drawdown=0.035,
            trade_count=120,
        ),
        baseline_metrics=CandidateComparisonMetrics(
            net_pnl=12500.0,
            expectancy=104.0,
            win_rate=0.54,
            profit_factor=1.45,
            max_drawdown=0.045,
            trade_count=120,
        ),
        decision=CandidateStatus.ELIGIBLE_FOR_REVIEW,
        leakage_passed=True,
        oos_passed=True,
        walk_forward_passed=True,
        sample_size_passed=True,
    )

    tampered_doc = ResearchDocument(
        document_id="DOC-NSE-001",
        source_id="NSE",
        external_id="EXT-001",
        title="Tampered Document",
        content="Altered content.",
        content_hash="f" * 64,
        published_at=sample_research_corpus.documents[0].document.published_at,
        observed_at=sample_research_corpus.documents[0].document.observed_at,
        processed_at=sample_research_corpus.documents[0].document.processed_at,
        available_at=sample_research_corpus.documents[0].document.available_at,
        symbols=("INFY",),
        entities=("Infosys Ltd",),
    )
    tampered_corpus = HistoricalResearchCorpus(
        manifest=sample_research_corpus.manifest,
        documents=(
            ResearchCorpusDocument(
                document=tampered_doc,
                dataset_id="NSE-ANNOUNCEMENTS",
                dataset_version="v2026.1",
                source_reference="NSE",
            ),
        ),
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=tampered_corpus,
    )

    assert decision.decision_state == PromotionDecisionState.BLOCKED
    assert decision.validation_outcomes["lineage_provenance_verified"] is False
    assert any("PROVENANCE_MISMATCH" in r and "research corpus fingerprint" in r for r in decision.blocking_reasons)


# ---------------------------------------------------------------------------
# Section 4b: Phase 08.6 Adversarial Governance Hardening Tests
# ---------------------------------------------------------------------------

def test_adversarial_valid_corpus_and_experiment_artifact_e2e_and_determinism(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify full end-to-end pipeline with corpus + artifact, and audit reference determinism."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-ADV-E2E",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
        research_corpus=sample_research_corpus,
    )

    artifact = ExperimentArtifact(definition=sample_experiment_definition, record=sample_experiment_record)
    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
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
    decision_1 = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=sample_research_corpus,
        experiment_artifact=artifact,
    )

    decision_2 = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=sample_research_corpus,
        experiment_artifact=artifact,
    )

    assert decision_1.decision_state == PromotionDecisionState.PENDING_APPROVAL
    assert decision_1.validation_outcomes["lineage_provenance_verified"] is True
    assert lineage.lineage_id in decision_1.audit_evidence_references
    assert any(ref.startswith("corpus:") for ref in decision_1.audit_evidence_references)
    assert any(ref.startswith("artifact:") for ref in decision_1.audit_evidence_references)
    # Traceability & strict determinism across repeated evaluation runs
    assert decision_1.audit_evidence_references == decision_2.audit_evidence_references


def test_adversarial_modified_experiment_artifact_fails_closed(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify that any modification to ExperimentArtifact definition or record fails closed."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-ADV-ART-TAMPER",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
        research_corpus=sample_research_corpus,
    )

    # Forged definition with different parameter
    forged_def = ExperimentDefinition(
        experiment_id=sample_experiment_definition.experiment_id,
        research_question=sample_experiment_definition.research_question,
        hypothesis=sample_experiment_definition.hypothesis,
        failure_criterion=sample_experiment_definition.failure_criterion,
        dataset_version=sample_experiment_definition.dataset_version,
        code_version=sample_experiment_definition.code_version,
        period_start=sample_experiment_definition.period_start,
        period_end=sample_experiment_definition.period_end,
        symbols=sample_experiment_definition.symbols,
        method=sample_experiment_definition.method,
        fixed_parameters=(("timeframe", "15m"),),  # altered timeframe
        allowed_change=sample_experiment_definition.allowed_change,
    )
    forged_rec = ExperimentRecord(
        definition_fingerprint=forged_def.fingerprint(),
        observations=sample_experiment_record.observations,
        label_distribution=sample_experiment_record.label_distribution,
        baseline_results=sample_experiment_record.baseline_results,
        model_results=sample_experiment_record.model_results,
        stratified_results=sample_experiment_record.stratified_results,
        effective_sample_size_notes=sample_experiment_record.effective_sample_size_notes,
        limitations=sample_experiment_record.limitations,
        interpretation=sample_experiment_record.interpretation,
        decision=sample_experiment_record.decision,
        root_cause=sample_experiment_record.root_cause,
        lesson=sample_experiment_record.lesson,
        next_experiment=sample_experiment_record.next_experiment,
    )
    forged_artifact = ExperimentArtifact(definition=forged_def, record=forged_rec)

    res = verify_proposal_lineage(
        proposal,
        lineage_record=lineage,
        experiment_artifact=forged_artifact,
        research_corpus=sample_research_corpus,
    )
    assert res.is_valid is False
    assert any("artifact definition fingerprint" in r or "artifact fingerprint" in r for r in res.reasons)

    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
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
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        experiment_artifact=forged_artifact,
    )
    assert decision.decision_state == PromotionDecisionState.BLOCKED
    assert any("PROVENANCE_MISMATCH" in r for r in decision.blocking_reasons)


def test_adversarial_strict_policy_missing_evidence_fails_closed(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify that PromotionPolicy requirements (require_research_corpus, require_experiment_artifact) fail closed."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-ADV-STRICT",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
        research_corpus=sample_research_corpus,
    )
    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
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

    # 1. require_research_corpus=True but none provided
    gate_corpus = PromotionGate(policy=PromotionPolicy(require_research_corpus=True))
    dec_c = gate_corpus.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        research_corpus=None,
    )
    assert dec_c.decision_state == PromotionDecisionState.BLOCKED
    assert any("Promotion policy requires verified research corpus" in r for r in dec_c.blocking_reasons)

    # 2. require_experiment_artifact=True but none provided
    gate_art = PromotionGate(policy=PromotionPolicy(require_experiment_artifact=True))
    dec_a = gate_art.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
        experiment_artifact=None,
    )
    assert dec_a.decision_state == PromotionDecisionState.BLOCKED
    assert any("Promotion policy requires verified experiment artifact" in r for r in dec_a.blocking_reasons)


def test_adversarial_corpus_internal_validation_failure(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    baseline_fingerprint: str,
):
    """Verify that an internally invalid corpus (e.g. duplicate document IDs) is rejected."""
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-ADV-INVALID-DOC",
        research_corpus=sample_research_corpus,
    )

    # Construct invalid corpus with duplicate document IDs
    doc_1 = sample_research_corpus.documents[0]
    duplicate_corpus = HistoricalResearchCorpus(
        manifest=sample_research_corpus.manifest,
        documents=(doc_1, doc_1),
    )

    res = verify_proposal_lineage(proposal, lineage_record=lineage, research_corpus=duplicate_corpus)
    assert res.is_valid is False
    assert any("research corpus internal validation failed" in r and "duplicate document_id" in r for r in res.reasons)


def test_adversarial_legacy_callers_retain_backward_compatibility(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    baseline_fingerprint: str,
):
    """Verify that legacy callers omitting optional research corpus and artifact continue to work."""
    # Creation without research_corpus
    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=baseline_fingerprint,
        parameter_changes={"baseline.minimum_rvol": 1.3},
        candidate_id="CAND-LEGACY-001",
        parent_version="STRAT-v1.0",
        strategy_version="STRAT-v1.1",
    )

    # Lineage verification without research_corpus or experiment_artifact
    res = verify_proposal_lineage(proposal, lineage_record=lineage)
    assert res.is_valid is True

    # PromotionGate evaluation without research_corpus or experiment_artifact
    eligible_proposal = proposal.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)
    report = CandidateComparisonReport(
        candidate_id=eligible_proposal.candidate_id,
        candidate_fingerprint=eligible_proposal.fingerprint,
        baseline_fingerprint=baseline_fingerprint,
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
    decision = gate.evaluate_for_promotion(
        eligible_proposal,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=baseline_fingerprint,
        lineage_record=lineage,
    )
    assert decision.decision_state == PromotionDecisionState.PENDING_APPROVAL
    assert decision.validation_outcomes["lineage_provenance_verified"] is True


# ---------------------------------------------------------------------------
# Section 5: Observation-Only and Zero Live Broker Mutation Assurance
# ---------------------------------------------------------------------------

def test_live_broker_lock_integrity():
    """Verify that throughout all research and experiment lifecycle operations, live trading remains locked."""
    assert_live_broker_locked()


# ---------------------------------------------------------------------------
# Section 6: Phase 08.7 Governance Qualification & End-to-End Pipeline
# ---------------------------------------------------------------------------

def test_e2e_governance_qualification_pipeline_proposed_to_evaluation_to_gate(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    tmp_path: Path,
):
    """Verify full end-to-end integration:
    Corpus -> Definition/Record -> Artifact -> Registry -> Propose -> Evaluate -> Gate -> PENDING_APPROVAL.
    """
    import pandas as pd
    from candidate_improvement.engine import CandidateImprovementEngine
    from trading.strategy.models import StrategyConfig

    engine = CandidateImprovementEngine()
    baseline = StrategyConfig()
    actual_baseline_fp = engine.strategy_config_fingerprint(baseline)

    reg_file = tmp_path / "e2e_registry.jsonl"
    registry = ExperimentRegistry(reg_file)
    artifact = ExperimentArtifact(sample_experiment_definition, sample_experiment_record)

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=actual_baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.25},
        candidate_id="CAND-E2E-QUAL-001",
        parent_version="STRAT-v1.0",
        feature_version="FEAT-v1.0",
        model_version="MOD-v1.0",
        strategy_version="STRAT-v1.1",
        experiment_registry=registry,
        research_corpus=sample_research_corpus,
    )
    assert proposal.status is CandidateStatus.PROPOSED

    # Evaluation dataset
    ds = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=40, freq="1h", tz="UTC"),
        "rvol": [1.3] * 40,
        "regime": ["RANGE"] * 40,
        "regime_prob": [0.6] * 40,
        "prob": [0.65] * 40,
        "margin": [0.2] * 40,
        "ev": [0.005] * 40,
        "cost_fraction": [0.0005] * 40,
        "return": [0.01] * 40,
    })

    def mock_backtest(cfg: StrategyConfig, data: pd.DataFrame):
        if cfg.baseline.minimum_rvol > 1.0:
            return [{"net_pnl": 15.0, "drawdown": 0.05, "rvol": 1.3, "regime": "RANGE"}] * 25
        return [{"net_pnl": 10.0, "drawdown": 0.08, "rvol": 1.3, "regime": "RANGE"}] * 25

    updated_candidate, report = engine.evaluate_proposal(
        proposal,
        baseline,
        ds,
        custom_backtest_fn=mock_backtest,
    )

    assert report.decision is CandidateStatus.ELIGIBLE_FOR_REVIEW
    assert updated_candidate.status is CandidateStatus.ELIGIBLE_FOR_REVIEW
    assert report.fingerprint in updated_candidate.validation_fingerprints

    # Strict governance policy requiring all evidence links
    strict_policy = PromotionPolicy(
        require_lineage_verification=True,
        require_research_corpus=True,
        require_experiment_artifact=True,
    )
    gate = PromotionGate(policy=strict_policy)
    decision = gate.evaluate_for_promotion(
        updated_candidate,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=actual_baseline_fp,
        lineage_record=lineage,
        research_corpus=sample_research_corpus,
        experiment_artifact=artifact,
        experiment_registry=registry,
    )

    assert decision.decision_state is PromotionDecisionState.PENDING_APPROVAL
    assert len(decision.blocking_reasons) == 0
    assert decision.validation_outcomes["lifecycle_status_eligible"] is True
    assert decision.validation_outcomes["parent_champion_matched"] is True
    assert decision.validation_outcomes["lineage_complete"] is True
    assert decision.validation_outcomes["lineage_provenance_verified"] is True
    assert decision.validation_outcomes["candidate_fingerprint_bound"] is True
    assert decision.validation_outcomes["baseline_fingerprint_bound"] is True
    assert decision.validation_outcomes["out_of_sample_passed"] is True
    assert decision.validation_outcomes["net_pnl_improved"] is True
    assert lineage.lineage_id in decision.audit_evidence_references
    assert f"corpus:{sample_research_corpus.fingerprint[:16]}" in decision.audit_evidence_references
    assert f"artifact:{artifact.fingerprint[:16]}" in decision.audit_evidence_references
    assert report.fingerprint in decision.audit_evidence_references


def test_e2e_governance_qualification_tampered_candidate_after_evaluation_fails_closed(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    tmp_path: Path,
):
    """Verify that tampering with candidate parameters after evaluation immediately triggers BLOCKED at the PromotionGate."""
    import pandas as pd
    from candidate_improvement.engine import CandidateImprovementEngine
    from trading.strategy.models import StrategyConfig

    engine = CandidateImprovementEngine()
    baseline = StrategyConfig()
    actual_baseline_fp = engine.strategy_config_fingerprint(baseline)

    reg_file = tmp_path / "e2e_registry_tamper.jsonl"
    registry = ExperimentRegistry(reg_file)
    artifact = ExperimentArtifact(sample_experiment_definition, sample_experiment_record)

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=actual_baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.25},
        candidate_id="CAND-TAMPER-001",
        parent_version="STRAT-v1.0",
        feature_version="FEAT-v1.0",
        model_version="MOD-v1.0",
        strategy_version="STRAT-v1.1",
        experiment_registry=registry,
        research_corpus=sample_research_corpus,
    )

    ds = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=40, freq="1h", tz="UTC"),
        "rvol": [1.3] * 40,
        "regime": ["RANGE"] * 40,
        "regime_prob": [0.6] * 40,
        "prob": [0.65] * 40,
        "margin": [0.2] * 40,
        "ev": [0.005] * 40,
        "cost_fraction": [0.0005] * 40,
        "return": [0.01] * 40,
    })

    def mock_backtest(cfg: StrategyConfig, data: pd.DataFrame):
        return [{"net_pnl": 15.0, "drawdown": 0.05, "rvol": 1.3, "regime": "RANGE"}] * 25

    updated_candidate, report = engine.evaluate_proposal(
        proposal,
        baseline,
        ds,
        custom_backtest_fn=mock_backtest,
    )

    # Malicious actor tampers with parameter_changes after evaluation
    tampered_candidate = CandidateImprovementProposal(
        candidate_id=updated_candidate.candidate_id,
        status=updated_candidate.status,
        hypothesis=updated_candidate.hypothesis,
        rationale=updated_candidate.rationale,
        source_learning_fingerprint=updated_candidate.source_learning_fingerprint,
        source_trade_ids=updated_candidate.source_trade_ids,
        baseline_strategy_fingerprint=updated_candidate.baseline_strategy_fingerprint,
        parameter_changes=(("baseline.minimum_rvol", "2.00"),),  # Tampered!
        experiment_definition_fingerprint=updated_candidate.experiment_definition_fingerprint,
        evidence_confidence=updated_candidate.evidence_confidence,
        evidence_count=updated_candidate.evidence_count,
        parent_version=updated_candidate.parent_version,
        source_evidence_ids=updated_candidate.source_evidence_ids,
        dataset_version=updated_candidate.dataset_version,
        feature_version=updated_candidate.feature_version,
        model_version=updated_candidate.model_version,
        strategy_version=updated_candidate.strategy_version,
        experiment_id=updated_candidate.experiment_id,
        validation_fingerprints=updated_candidate.validation_fingerprints,
    )

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        tampered_candidate,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=actual_baseline_fp,
        lineage_record=lineage,
        research_corpus=sample_research_corpus,
        experiment_artifact=artifact,
        experiment_registry=registry,
    )

    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("FINGERPRINT_MISMATCH" in r for r in decision.blocking_reasons)


def test_e2e_governance_qualification_evaluation_failure_blocks_or_rejects_at_gate(
    sample_learning_experience: LearningExperience,
    sample_experiment_definition: ExperimentDefinition,
    sample_experiment_record: ExperimentRecord,
    sample_research_corpus: HistoricalResearchCorpus,
    tmp_path: Path,
):
    """Verify that if evaluation rejects a candidate (e.g. inferior PnL or small sample), the gate strictly rejects it."""
    import pandas as pd
    from candidate_improvement.engine import CandidateImprovementEngine
    from trading.strategy.models import StrategyConfig

    engine = CandidateImprovementEngine()
    baseline = StrategyConfig()
    actual_baseline_fp = engine.strategy_config_fingerprint(baseline)

    reg_file = tmp_path / "e2e_registry_fail.jsonl"
    registry = ExperimentRegistry(reg_file)
    artifact = ExperimentArtifact(sample_experiment_definition, sample_experiment_record)

    proposal, lineage = create_candidate_proposal_from_experiment(
        experience=sample_learning_experience,
        experiment_definition=sample_experiment_definition,
        experiment_record=sample_experiment_record,
        baseline_strategy_fingerprint=actual_baseline_fp,
        parameter_changes={"baseline.minimum_rvol": 1.25},
        candidate_id="CAND-FAIL-001",
        parent_version="STRAT-v1.0",
        feature_version="FEAT-v1.0",
        model_version="MOD-v1.0",
        strategy_version="STRAT-v1.1",
        experiment_registry=registry,
        research_corpus=sample_research_corpus,
    )

    # Empty/insufficient dataset yielding zero trades
    ds = pd.DataFrame({
        "timestamp": pd.date_range("2026-01-01", periods=10, freq="1h", tz="UTC"),
        "rvol": [0.5] * 10,
        "regime": ["RANGE"] * 10,
        "regime_prob": [0.6] * 10,
        "prob": [0.65] * 10,
        "margin": [0.2] * 10,
        "ev": [0.005] * 10,
        "cost_fraction": [0.0005] * 10,
        "return": [0.0] * 10,
    })

    def inferior_backtest(cfg: StrategyConfig, data: pd.DataFrame):
        return []

    updated_candidate, report = engine.evaluate_proposal(
        proposal,
        baseline,
        ds,
        custom_backtest_fn=inferior_backtest,
    )

    assert report.decision is CandidateStatus.REJECTED
    assert updated_candidate.status is CandidateStatus.REJECTED

    gate = PromotionGate()
    decision = gate.evaluate_for_promotion(
        updated_candidate,
        report,
        current_champion_version="STRAT-v1.0",
        expected_baseline_fingerprint=actual_baseline_fp,
        lineage_record=lineage,
        research_corpus=sample_research_corpus,
        experiment_artifact=artifact,
        experiment_registry=registry,
    )

    assert decision.decision_state is PromotionDecisionState.BLOCKED
    assert any("LIFECYCLE_STATUS_INVALID" in r for r in decision.blocking_reasons)


def test_e2e_governance_qualification_isolation_from_live_broker_and_holdout():
    """Verify that throughout governance qualification, the broker remains locked and P4 holdout remains sealed."""
    import os
    assert os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    assert_live_broker_locked()

    from candidate_improvement.holdout_guard import HoldoutGuard
    seal_meta = HoldoutGuard().get_holdout_seal_metadata()
    assert seal_meta.get("status") == "SEALED_PRISTINE"
    assert "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT" in seal_meta.get("sealed_partition_id", "")

    from trading.risk.engine import RiskConfig
    assert RiskConfig().allow_resize is False
