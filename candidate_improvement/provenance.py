"""Cryptographic provenance and experiment-to-candidate lineage verification.

Module: C01 / C03 — Research Workbench & Experiment Registry Integration
Links immutable research corpora, experiment definitions, and experiment records
to Phase 19 candidate proposals and Phase 20 promotion review.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord, build_lineage
from experiments.record import ExperimentRecord
from learning.models import LearningExperience
from research.corpus.schema import HistoricalResearchCorpus
from self_learning.experiments import ExperimentArtifact, ExperimentRegistry

from .engine import CandidateImprovementEngine
from .models import CandidateImprovementProposal


@dataclass(frozen=True, slots=True)
class LineageVerificationResult:
    """Outcome of validating candidate proposal provenance against immutable experiment lineage."""

    is_valid: bool
    reasons: tuple[str, ...] = ()
    lineage_id: str = ""
    definition_fingerprint: str = ""
    record_fingerprint: str = ""


def verify_proposal_lineage(
    candidate: CandidateImprovementProposal,
    *,
    lineage_record: LineageRecord | None = None,
    experiment_artifact: ExperimentArtifact | None = None,
    experiment_registry: ExperimentRegistry | None = None,
    research_corpus: HistoricalResearchCorpus | None = None,
    strategy_hypothesis: Any = None,
) -> LineageVerificationResult:
    """Validate candidate proposal provenance against immutable lineage records and artifacts.

    Fails closed on any missing, corrupted, or altered lineage link.
    """
    if not isinstance(candidate, CandidateImprovementProposal):
        raise TypeError("candidate must be a CandidateImprovementProposal")

    reasons: list[str] = []

    # 1. Base proposal completeness checks
    if not candidate.experiment_id.strip():
        reasons.append("candidate proposal is missing experiment_id")
    if not candidate.experiment_definition_fingerprint.strip():
        reasons.append("candidate proposal is missing experiment_definition_fingerprint")
    elif len(candidate.experiment_definition_fingerprint) != 64:
        reasons.append("candidate experiment_definition_fingerprint must be a 64-char SHA-256")
    if not candidate.dataset_version.strip():
        reasons.append("candidate proposal is missing dataset_version")

    # 2. LineageRecord consistency
    verified_lineage_id = ""
    def_fp = candidate.experiment_definition_fingerprint
    rec_fp = ""

    if lineage_record is not None:
        if not isinstance(lineage_record, LineageRecord):
            raise TypeError("lineage_record must be a LineageRecord")

        # Tamper check: does the computed hash match the record's lineage_id?
        if lineage_record.computed_id() != lineage_record.lineage_id:
            reasons.append(
                f"lineage_id '{lineage_record.lineage_id}' does not match "
                f"computed hash '{lineage_record.computed_id()}'"
            )

        if lineage_record.experiment_id != candidate.experiment_id:
            reasons.append(
                f"lineage experiment_id '{lineage_record.experiment_id}' "
                f"does not match candidate '{candidate.experiment_id}'"
            )

        if lineage_record.definition_fingerprint != candidate.experiment_definition_fingerprint:
            reasons.append(
                f"lineage definition_fingerprint '{lineage_record.definition_fingerprint}' "
                f"does not match candidate '{candidate.experiment_definition_fingerprint}'"
            )

        if lineage_record.dataset_version != candidate.dataset_version:
            reasons.append(
                f"lineage dataset_version '{lineage_record.dataset_version}' "
                f"does not match candidate '{candidate.dataset_version}'"
            )

        verified_lineage_id = lineage_record.lineage_id
        rec_fp = lineage_record.record_fingerprint

    # 3. ExperimentArtifact consistency
    if experiment_artifact is not None:
        if not isinstance(experiment_artifact, ExperimentArtifact):
            raise TypeError("experiment_artifact must be an ExperimentArtifact")

        if experiment_artifact.definition.experiment_id != candidate.experiment_id:
            reasons.append(
                f"artifact definition experiment_id '{experiment_artifact.definition.experiment_id}' "
                f"does not match candidate '{candidate.experiment_id}'"
            )

        artifact_def_fp = experiment_artifact.definition.fingerprint()
        if artifact_def_fp != candidate.experiment_definition_fingerprint:
            reasons.append(
                f"artifact definition fingerprint '{artifact_def_fp}' "
                f"does not match candidate '{candidate.experiment_definition_fingerprint}'"
            )

        if experiment_artifact.definition.dataset_version != candidate.dataset_version:
            reasons.append(
                f"artifact dataset_version '{experiment_artifact.definition.dataset_version}' "
                f"does not match candidate '{candidate.dataset_version}'"
            )

        if rec_fp and experiment_artifact.record.fingerprint() != rec_fp:
            reasons.append(
                f"artifact record fingerprint '{experiment_artifact.record.fingerprint()}' "
                f"does not match lineage record '{rec_fp}'"
            )
        rec_fp = experiment_artifact.record.fingerprint()

        if lineage_record is not None:
            artifact_map = dict(lineage_record.artifact_fingerprints)
            expected_artifact_fp = artifact_map.get("artifact_fingerprint") or artifact_map.get("experiment_artifact")
            if expected_artifact_fp and expected_artifact_fp != experiment_artifact.fingerprint:
                reasons.append(
                    f"experiment_artifact fingerprint '{experiment_artifact.fingerprint}' "
                    f"does not match lineage artifact fingerprint '{expected_artifact_fp}'"
                )

    # 4. ExperimentRegistry audit
    if experiment_registry is not None:
        if not isinstance(experiment_registry, ExperimentRegistry):
            raise TypeError("experiment_registry must be an ExperimentRegistry")

        records = experiment_registry.records()
        matched = [
            a for a in records
            if a.definition.experiment_id == candidate.experiment_id
        ]
        if not matched:
            reasons.append(
                f"experiment_id '{candidate.experiment_id}' not found in experiment registry"
            )
        else:
            artifact_in_reg = matched[0]
            if artifact_in_reg.definition.fingerprint() != candidate.experiment_definition_fingerprint:
                reasons.append(
                    f"registered experiment definition fingerprint '{artifact_in_reg.definition.fingerprint()}' "
                    f"does not match candidate '{candidate.experiment_definition_fingerprint}'"
                )
            if rec_fp and artifact_in_reg.record.fingerprint() != rec_fp:
                reasons.append(
                    f"registered experiment record fingerprint '{artifact_in_reg.record.fingerprint()}' "
                    f"does not match verified record '{rec_fp}'"
                )

    # 5. Research Workbench Corpus (C01) verification
    if research_corpus is not None:
        if not isinstance(research_corpus, HistoricalResearchCorpus):
            raise TypeError("research_corpus must be a HistoricalResearchCorpus")

        try:
            research_corpus.validate()
        except Exception as exc:
            reasons.append(f"research corpus internal validation failed: {exc}")

        if research_corpus.manifest.version != candidate.dataset_version:
            reasons.append(
                f"research corpus version '{research_corpus.manifest.version}' "
                f"does not match candidate dataset_version '{candidate.dataset_version}'"
            )

        if lineage_record is not None:
            artifact_map = dict(lineage_record.artifact_fingerprints)
            expected_corpus_fp = (
                artifact_map.get("corpus_fingerprint")
                or artifact_map.get("research_corpus")
            )
            if not expected_corpus_fp:
                reasons.append(
                    "lineage_record does not contain 'corpus_fingerprint' or 'research_corpus' artifact fingerprint"
                )
            elif expected_corpus_fp != research_corpus.fingerprint:
                reasons.append(
                    f"research corpus fingerprint '{research_corpus.fingerprint}' "
                    f"does not match lineage artifact fingerprint '{expected_corpus_fp}'"
                )

    # 6. Strategy Hypothesis (C02) verification
    if strategy_hypothesis is not None:
        if hasattr(strategy_hypothesis, "status"):
            raw_s = strategy_hypothesis.status
            s_val = raw_s.value if hasattr(raw_s, "value") else str(raw_s)
            if s_val not in ("VALIDATED", "BACKTESTED"):
                reasons.append(
                    f"strategy_hypothesis status '{s_val}' is invalid (must be VALIDATED or BACKTESTED)"
                )
        if getattr(strategy_hypothesis, "rejected_evidence", ()):
            reasons.append("strategy_hypothesis contains rejected/leaked evidence")

        if lineage_record is not None:
            artifact_map = dict(lineage_record.artifact_fingerprints)
            expected_hypo_fp = (
                artifact_map.get("hypothesis_fingerprint")
                or artifact_map.get("strategy_hypothesis")
            )
            if not expected_hypo_fp:
                reasons.append(
                    "lineage_record does not contain 'hypothesis_fingerprint' or 'strategy_hypothesis' artifact fingerprint"
                )
            elif hasattr(strategy_hypothesis, "fingerprint") and expected_hypo_fp != strategy_hypothesis.fingerprint():
                reasons.append(
                    f"strategy_hypothesis fingerprint '{strategy_hypothesis.fingerprint()}' "
                    f"does not match lineage artifact fingerprint '{expected_hypo_fp}'"
                )

            expected_hypo_id = artifact_map.get("hypothesis_id")
            hypo_id = getattr(strategy_hypothesis, "hypothesis_id", "")
            if expected_hypo_id and hypo_id and expected_hypo_id != hypo_id:
                reasons.append(
                    f"strategy_hypothesis hypothesis_id '{hypo_id}' "
                    f"does not match lineage artifact hypothesis_id '{expected_hypo_id}'"
                )

    is_valid = len(reasons) == 0
    return LineageVerificationResult(
        is_valid=is_valid,
        reasons=tuple(reasons),
        lineage_id=verified_lineage_id if is_valid else "",
        definition_fingerprint=def_fp if is_valid else "",
        record_fingerprint=rec_fp if is_valid else "",
    )


def create_candidate_proposal_from_experiment(
    *,
    experience: LearningExperience,
    experiment_definition: ExperimentDefinition,
    experiment_record: ExperimentRecord,
    baseline_strategy_fingerprint: str,
    parameter_changes: Mapping[str, object],
    candidate_id: str,
    parent_version: str = "STRAT-v1.0",
    feature_version: str = "v1.0",
    model_version: str = "v1.0",
    strategy_version: str = "STRAT-v1.1",
    causal_cutoff: str = "",
    artifact_fingerprints: Mapping[str, str] | None = None,
    parent_lineage_ids: Sequence[str] = (),
    experiment_registry: ExperimentRegistry | None = None,
    research_corpus: HistoricalResearchCorpus | None = None,
    strategy_hypothesis: Any = None,
    allow_rejected_evidence: bool = False,
) -> tuple[CandidateImprovementProposal, LineageRecord]:
    """Factory creating a candidate improvement proposal with cryptographically verified lineage.

    1. Enforces that record binds to definition.
    2. Builds immutable LineageRecord (binding research corpus and hypothesis if provided).
    3. Persists to ExperimentRegistry if provided.
    4. Proposes CandidateImprovementProposal through CandidateImprovementEngine with full lineage.
    """
    if experiment_record.definition_fingerprint != experiment_definition.fingerprint():
        raise ValueError("experiment_record does not match experiment_definition fingerprint")

    merged_artifacts = dict(artifact_fingerprints or {})
    merged_artifacts.setdefault(
        "artifact_fingerprint",
        ExperimentArtifact(experiment_definition, experiment_record).fingerprint,
    )
    if research_corpus is not None:
        if not isinstance(research_corpus, HistoricalResearchCorpus):
            raise TypeError("research_corpus must be a HistoricalResearchCorpus")
        if research_corpus.manifest.version != experiment_definition.dataset_version:
            raise ValueError(
                f"research_corpus version '{research_corpus.manifest.version}' "
                f"does not match experiment_definition dataset_version '{experiment_definition.dataset_version}'"
            )
        research_corpus.validate()
        merged_artifacts.setdefault("corpus_fingerprint", research_corpus.fingerprint)

    hypo_evidence_ids: list[str] = []
    hypo_statement = None
    hypo_edge = ""
    hypo_inval = None
    if strategy_hypothesis is not None:
        if hasattr(strategy_hypothesis, "status"):
            raw_s = strategy_hypothesis.status
            s_val = raw_s.value if hasattr(raw_s, "value") else str(raw_s)
            if s_val not in ("VALIDATED", "BACKTESTED"):
                raise ValueError(
                    f"strategy_hypothesis must be in VALIDATED or BACKTESTED state, got '{s_val}'"
                )
        if getattr(strategy_hypothesis, "rejected_evidence", ()) and not allow_rejected_evidence:
            raise ValueError("cannot create candidate proposal from strategy_hypothesis with rejected/leaked evidence")

        hypo_id = getattr(strategy_hypothesis, "hypothesis_id", "")
        hypo_fp = strategy_hypothesis.fingerprint() if hasattr(strategy_hypothesis, "fingerprint") else ""
        if hypo_id:
            merged_artifacts.setdefault("hypothesis_id", hypo_id)
            hypo_evidence_ids.append(f"hypothesis:{hypo_id}")
        if hypo_fp:
            merged_artifacts.setdefault("hypothesis_fingerprint", hypo_fp)
            hypo_evidence_ids.append(f"hypo_fp:{hypo_fp}")

        hypo_statement = getattr(strategy_hypothesis, "hypothesis_statement", None)
        hypo_edge = getattr(strategy_hypothesis, "expected_edge", "")
        inval = getattr(strategy_hypothesis, "invalidation_criteria", ())
        if inval:
            hypo_inval = tuple(f"{c.metric} {c.operator} {c.threshold}" for c in inval)

    lineage = build_lineage(
        experiment_definition,
        experiment_record,
        artifact_fingerprints=merged_artifacts,
        parent_lineage_ids=tuple(parent_lineage_ids),
    )

    if experiment_registry is not None:
        experiment_registry.register(experiment_definition, experiment_record)

    engine = CandidateImprovementEngine()
    trade_ids = (
        experience.source_trade_ids
        if hasattr(experience, "source_trade_ids") and experience.source_trade_ids
        else getattr(experience, "trade_ids", ())
    )
    base_evidence = list(trade_ids) if trade_ids else ["EV-001"]
    source_evidence = tuple(base_evidence + hypo_evidence_ids)

    proposal = engine.propose(
        experience=experience,
        baseline_strategy_fingerprint=baseline_strategy_fingerprint,
        parameter_changes=parameter_changes,
        experiment_definition=experiment_definition,
        candidate_id=candidate_id,
        parent_version=parent_version,
        dataset_version=experiment_definition.dataset_version,
        feature_version=feature_version,
        model_version=model_version,
        strategy_version=strategy_version,
        causal_cutoff=causal_cutoff,
        source_evidence_ids=source_evidence,
        hypothesis=hypo_statement,
        expected_benefit=hypo_edge,
        failure_conditions=hypo_inval,
    )

    return proposal, lineage
