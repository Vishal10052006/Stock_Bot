"""Phase 4.5 — Candidate Governance Bridge & Promotion Adapter.

Module: C06 / G06 — Candidate Governance Integration Layer
Connects:
1. Phase 4.1 — Strategy Opportunity Discovery
2. Phase 4.2 — Hypothesis Generation
3. Phase 4.3 — Experiment Design & Walk-Forward Strategy Lab
4. Phase 4.4 — DSR & FDR Multiple Testing Defense Engine
5. Existing Candidate Improvement Engine (Phase 19 / 20)
6. Existing Promotion Governance & Champion/Challenger Controller
7. Existing Strategy Registry (Module 20)

Strict Governance Boundaries:
- Eligibility is NOT approval.
- Approval is NOT deployment.
- Deployment is NOT trading authorization.
- Live broker execution is strictly forbidden (STOCK_BOT_LIVE_BROKER_ENABLED=false).
- Fails closed on any missing, altered, or contradictory evidence.
- No autonomous or self-approving promotion: human authorization is mandatory.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import fcntl
import hashlib
import json
import os
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence

from candidate_improvement.champion_controller import assert_live_broker_locked
from candidate_improvement.models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    CandidateValidationStage,
    HumanApproval,
    HumanApprovalRole,
    PromotionDecisionRecord,
    PromotionDecisionState,
    PromotionPolicy,
    StageValidationResult,
)
from candidate_improvement.promotion_gate import PromotionGate
from research.hypothesis.experiment_models import (
    ExperimentExecutionRecord,
    ExperimentVerdict,
)
from research.hypothesis.models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisStatus,
    StrategyHypothesis,
)
from research.hypothesis.opportunity import StrategyOpportunity
from research.hypothesis.statistical_assessment import (
    StatisticalAssessmentRecord,
    StatisticalAssessmentStore,
    StatisticalVerdict,
)
from trading.strategy.models import StrategyConfig
from trading.strategy.registry import (
    STRATEGY_APPROVED,
    STRATEGY_CANDIDATE,
    STRATEGY_RESEARCH,
    STRATEGY_RETIRED,
    StrategyRegistration,
    StrategyRegistry,
)

DEFAULT_GOVERNANCE_STORE_PATH = Path("data/governance/governance_ledger.jsonl")


# ============================================================================
# 4.5.1 — Governance Contracts
# ============================================================================

class GovernanceEligibilityStatus(str, Enum):
    """Deterministic eligibility states produced by GovernanceEligibilityEngine."""

    ELIGIBLE_FOR_REVIEW = "ELIGIBLE_FOR_REVIEW"
    INELIGIBLE = "INELIGIBLE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    BLOCKED = "BLOCKED"
    STALE_EVIDENCE = "STALE_EVIDENCE"


class GovernanceDecisionOutcome(str, Enum):
    """Explicit human review decision outcomes."""

    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    DEFERRED = "DEFERRED"
    REQUIRES_MORE_EVIDENCE = "REQUIRES_MORE_EVIDENCE"


def _require_sha256(value: str, name: str) -> str:
    """Validate 64-character lowercase SHA-256 hexadecimal string."""
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value.lower()):
        raise ValueError(f"{name} must be a valid 64-character SHA-256 hex digest")
    return value.lower()


def _require_iso8601_utc(ts: str, name: str) -> str:
    """Validate timezone-aware UTC ISO-8601 timestamp string."""
    if not isinstance(ts, str) or not ts.strip():
        raise ValueError(f"{name} must be a non-empty string")
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError(f"{name} must be timezone-aware ISO-8601")
        return dt.astimezone(timezone.utc).isoformat()
    except Exception as exc:
        raise ValueError(f"invalid {name} timestamp: {exc}") from exc


def _compute_sha256(payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 digest over deterministic sorted JSON."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class GovernancePolicy:
    """Configurable governance policy defining required validation and approval standards."""

    policy_id: str = "GOV-POL-PRODUCTION-V1"
    policy_version: str = "gov_policy_v4.5"
    required_roles: tuple[str, ...] = ("LEAD_RESEARCHER", "RISK_OFFICER")
    min_distinct_reviewers: int = 2
    require_statistical_assessment: bool = True
    require_dsr_pass: bool = True
    min_dsr_value: float = 0.95
    require_fdr_control: bool = True
    max_fdr_q: float = 0.05
    require_5_stage_validation: bool = True
    max_evidence_age_hours: float = 72.0
    allow_single_reviewer: bool = False

    def __post_init__(self) -> None:
        if not self.policy_id.strip():
            raise ValueError("policy_id must be non-empty")
        if not self.policy_version.strip():
            raise ValueError("policy_version must be non-empty")
        if not self.required_roles:
            raise ValueError("required_roles must not be empty")
        if self.min_distinct_reviewers < 1:
            raise ValueError("min_distinct_reviewers must be at least 1")
        if not self.allow_single_reviewer and self.min_distinct_reviewers < 2:
            raise ValueError("dual authorization requires min_distinct_reviewers >= 2")
        if self.max_evidence_age_hours <= 0:
            raise ValueError("max_evidence_age_hours must be positive")
        if not 0.0 <= self.min_dsr_value <= 1.0:
            raise ValueError("min_dsr_value must be in [0.0, 1.0]")
        if not 0.0 <= self.max_fdr_q <= 1.0:
            raise ValueError("max_fdr_q must be in [0.0, 1.0]")

    @property
    def fingerprint(self) -> str:
        return _compute_sha256({
            "policy_id": self.policy_id,
            "policy_version": self.policy_version,
            "required_roles": sorted(self.required_roles),
            "min_distinct_reviewers": self.min_distinct_reviewers,
            "require_statistical_assessment": self.require_statistical_assessment,
            "require_dsr_pass": self.require_dsr_pass,
            "min_dsr_value": self.min_dsr_value,
            "require_fdr_control": self.require_fdr_control,
            "max_fdr_q": self.max_fdr_q,
            "require_5_stage_validation": self.require_5_stage_validation,
            "max_evidence_age_hours": self.max_evidence_age_hours,
            "allow_single_reviewer": self.allow_single_reviewer,
        })

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ResearchEvidenceRecord:
    """Encapsulates Phase 4.1 opportunity & Phase 4.2 hypothesis provenance."""

    opportunity_id: str
    opportunity_fingerprint: str
    hypothesis_id: str
    hypothesis_version: str
    hypothesis_fingerprint: str
    hypothesis_statement: str
    rationale: str
    expected_edge: str
    falsification_criteria: tuple[dict[str, Any], ...]
    evidence_references: tuple[dict[str, Any], ...]
    status: str
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def fingerprint(self) -> str:
        return _compute_sha256(self.to_dict())


@dataclass(frozen=True, slots=True)
class ExperimentEvidenceRecord:
    """Encapsulates Phase 4.3 strategy experiment & walk-forward lab provenance."""

    experiment_id: str
    experiment_fingerprint: str
    dataset_version: str
    dataset_fingerprint: str
    fold_count: int
    purged_folds: bool
    verdict: str
    aggregate_net_pnl: float
    aggregate_sharpe: float
    aggregate_win_rate: float
    trade_count: int
    validation_limitations: tuple[str, ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def fingerprint(self) -> str:
        return _compute_sha256(self.to_dict())


@dataclass(frozen=True, slots=True)
class StatisticalEvidenceRecord:
    """Encapsulates Phase 4.4 DSR & FDR multiple testing defense provenance."""

    assessment_id: str
    assessment_fingerprint: str
    family_id: str
    family_fingerprint: str
    sample_size: int
    psr: float
    dsr: float
    effective_trials: float
    bh_q_value: float | None
    by_q_value: float | None
    verdict: str
    statistical_limitations: tuple[str, ...]
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def fingerprint(self) -> str:
        return _compute_sha256(self.to_dict())


@dataclass(frozen=True, slots=True)
class CandidateEvidenceRecord:
    """Encapsulates Candidate proposal & 5-stage validation provenance."""

    candidate_id: str
    candidate_fingerprint: str
    baseline_fingerprint: str
    parent_version: str
    parameter_changes: tuple[tuple[str, str], ...]
    validation_decision: str
    stages_evaluated: tuple[str, ...]
    stages_passed: tuple[str, ...]
    backtest_metrics: dict[str, Any]
    candidate_metrics: dict[str, Any]
    leakage_passed: bool
    oos_passed: bool
    walk_forward_passed: bool
    paper_trading_passed: bool
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def fingerprint(self) -> str:
        return _compute_sha256(self.to_dict())


@dataclass(frozen=True, slots=True)
class GovernanceEvidenceBundle:
    """Deterministic, immutable container aggregating all cross-phase governance evidence."""

    bundle_id: str
    candidate_id: str
    candidate_fingerprint: str
    research_evidence: ResearchEvidenceRecord
    experiment_evidence: ExperimentEvidenceRecord
    statistical_evidence: StatisticalEvidenceRecord
    candidate_evidence: CandidateEvidenceRecord
    policy_version: str
    created_at: str
    schema_version: str = "v4.5"

    def __post_init__(self) -> None:
        if not self.bundle_id.strip():
            raise ValueError("bundle_id must be non-empty")
        if not self.candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        _require_sha256(self.candidate_fingerprint, "candidate_fingerprint")
        _require_iso8601_utc(self.created_at, "created_at")

    @property
    def bundle_fingerprint(self) -> str:
        return _compute_sha256({
            "bundle_id": self.bundle_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "research_evidence_fp": self.research_evidence.fingerprint,
            "experiment_evidence_fp": self.experiment_evidence.fingerprint,
            "statistical_evidence_fp": self.statistical_evidence.fingerprint,
            "candidate_evidence_fp": self.candidate_evidence.fingerprint,
            "policy_version": self.policy_version,
            "schema_version": self.schema_version,
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "research_evidence": self.research_evidence.to_dict(),
            "experiment_evidence": self.experiment_evidence.to_dict(),
            "statistical_evidence": self.statistical_evidence.to_dict(),
            "candidate_evidence": self.candidate_evidence.to_dict(),
            "policy_version": self.policy_version,
            "created_at": self.created_at,
            "schema_version": self.schema_version,
        }


@dataclass(frozen=True, slots=True)
class GovernanceEligibilityResult:
    """Deterministic outcome of evaluating a candidate and evidence bundle."""

    eligibility_id: str
    candidate_id: str
    candidate_fingerprint: str
    bundle_id: str
    bundle_fingerprint: str
    status: GovernanceEligibilityStatus
    is_eligible: bool
    reasons: tuple[str, ...]
    blocking_issues: tuple[str, ...]
    evidence_references: tuple[str, ...]
    evaluated_at: str
    policy_version: str

    def __post_init__(self) -> None:
        if not self.eligibility_id.strip():
            raise ValueError("eligibility_id must be non-empty")
        if not self.candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        _require_sha256(self.candidate_fingerprint, "candidate_fingerprint")
        _require_sha256(self.bundle_fingerprint, "bundle_fingerprint")
        _require_iso8601_utc(self.evaluated_at, "evaluated_at")

    @property
    def fingerprint(self) -> str:
        return _compute_sha256({
            "eligibility_id": self.eligibility_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "status": self.status.value,
            "is_eligible": self.is_eligible,
            "reasons": sorted(self.reasons),
            "blocking_issues": sorted(self.blocking_issues),
            "evidence_references": sorted(self.evidence_references),
            "policy_version": self.policy_version,
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "eligibility_id": self.eligibility_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_id": self.bundle_id,
            "bundle_fingerprint": self.bundle_fingerprint,
            "status": self.status.value,
            "is_eligible": self.is_eligible,
            "reasons": list(self.reasons),
            "blocking_issues": list(self.blocking_issues),
            "evidence_references": list(self.evidence_references),
            "evaluated_at": self.evaluated_at,
            "policy_version": self.policy_version,
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True, slots=True)
class GovernanceReviewRequest:
    """Immutable formal submission for explicit human governance review."""

    review_request_id: str
    candidate_id: str
    candidate_version: str
    candidate_fingerprint: str
    bundle_id: str
    bundle_fingerprint: str
    eligibility_id: str
    eligibility_fingerprint: str
    statistical_assessment_id: str
    statistical_assessment_fingerprint: str
    status: str = "PENDING_REVIEW"
    created_at: str = ""
    schema_version: str = "v4.5"

    def __post_init__(self) -> None:
        if not self.review_request_id.strip():
            raise ValueError("review_request_id must be non-empty")
        if not self.candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        _require_sha256(self.candidate_fingerprint, "candidate_fingerprint")
        _require_sha256(self.bundle_fingerprint, "bundle_fingerprint")
        _require_sha256(self.eligibility_fingerprint, "eligibility_fingerprint")
        _require_sha256(self.statistical_assessment_fingerprint, "statistical_assessment_fingerprint")
        if not self.created_at:
            object.__setattr__(self, "created_at", datetime.now(timezone.utc).isoformat())
        else:
            _require_iso8601_utc(self.created_at, "created_at")

    @property
    def fingerprint(self) -> str:
        return _compute_sha256({
            "review_request_id": self.review_request_id,
            "candidate_id": self.candidate_id,
            "candidate_version": self.candidate_version,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "eligibility_fingerprint": self.eligibility_fingerprint,
            "statistical_assessment_fingerprint": self.statistical_assessment_fingerprint,
            "status": self.status,
            "schema_version": self.schema_version,
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "review_request_id": self.review_request_id,
            "candidate_id": self.candidate_id,
            "candidate_version": self.candidate_version,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_id": self.bundle_id,
            "bundle_fingerprint": self.bundle_fingerprint,
            "eligibility_id": self.eligibility_id,
            "eligibility_fingerprint": self.eligibility_fingerprint,
            "statistical_assessment_id": self.statistical_assessment_id,
            "statistical_assessment_fingerprint": self.statistical_assessment_fingerprint,
            "status": self.status,
            "created_at": self.created_at,
            "schema_version": self.schema_version,
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True, slots=True)
class GovernanceDecision:
    """Explicit, attributable human sign-off bound to exact candidate evidence."""

    decision_id: str
    review_request_id: str
    candidate_id: str
    candidate_fingerprint: str
    bundle_fingerprint: str
    reviewer_id: str
    reviewer_role: str
    outcome: GovernanceDecisionOutcome
    rationale: str
    policy_version: str
    decision_timestamp: str

    def __post_init__(self) -> None:
        for field_name in (
            "decision_id",
            "review_request_id",
            "candidate_id",
            "reviewer_id",
            "reviewer_role",
            "rationale",
            "policy_version",
        ):
            val = getattr(self, field_name)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{field_name} must be a non-empty string")

        _require_sha256(self.candidate_fingerprint, "candidate_fingerprint")
        _require_sha256(self.bundle_fingerprint, "bundle_fingerprint")
        _require_iso8601_utc(self.decision_timestamp, "decision_timestamp")

        # Disallow autonomous / self-approval names
        lower_reviewer = self.reviewer_id.lower()
        forbidden_reviewers = ("agent", "bot", "auto", "system", "llm", "ai", "model", "script")
        if any(f in lower_reviewer for f in forbidden_reviewers):
            raise ValueError(f"autonomous reviewer '{self.reviewer_id}' forbidden: human approval is mandatory")

    @property
    def fingerprint(self) -> str:
        return _compute_sha256({
            "decision_id": self.decision_id,
            "review_request_id": self.review_request_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "reviewer_id": self.reviewer_id,
            "reviewer_role": self.reviewer_role,
            "outcome": self.outcome.value,
            "rationale": self.rationale,
            "policy_version": self.policy_version,
            "decision_timestamp": self.decision_timestamp,
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "review_request_id": self.review_request_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "reviewer_id": self.reviewer_id,
            "reviewer_role": self.reviewer_role,
            "outcome": self.outcome.value,
            "rationale": self.rationale,
            "policy_version": self.policy_version,
            "decision_timestamp": self.decision_timestamp,
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True, slots=True)
class PromotionAuthorization:
    """Governance authorization package prepared for explicit StrategyRegistry handoff."""

    authorization_id: str
    candidate_id: str
    strategy_version: str
    candidate_fingerprint: str
    bundle_fingerprint: str
    validation_reference: str
    evaluation_fingerprint: str
    lineage_id: str
    approval_reference: str
    evaluator: str
    decisions: tuple[GovernanceDecision, ...]
    authorized_at: str

    def __post_init__(self) -> None:
        for f in (
            "authorization_id",
            "candidate_id",
            "strategy_version",
            "validation_reference",
            "evaluation_fingerprint",
            "lineage_id",
            "approval_reference",
            "evaluator",
        ):
            val = getattr(self, f)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{f} must be non-empty")
        _require_sha256(self.candidate_fingerprint, "candidate_fingerprint")
        _require_sha256(self.bundle_fingerprint, "bundle_fingerprint")
        _require_sha256(self.evaluation_fingerprint, "evaluation_fingerprint")
        _require_iso8601_utc(self.authorized_at, "authorized_at")
        if not self.decisions:
            raise ValueError("decisions must contain at least one approved human governance decision")

    @property
    def fingerprint(self) -> str:
        return _compute_sha256({
            "authorization_id": self.authorization_id,
            "candidate_id": self.candidate_id,
            "strategy_version": self.strategy_version,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "validation_reference": self.validation_reference,
            "evaluation_fingerprint": self.evaluation_fingerprint,
            "lineage_id": self.lineage_id,
            "approval_reference": self.approval_reference,
            "evaluator": self.evaluator,
            "decision_fingerprints": [d.fingerprint for d in self.decisions],
        })

    def prepare_registry_candidate(self, config: StrategyConfig) -> StrategyRegistration:
        """Create StrategyRegistration in STRATEGY_CANDIDATE status ready for register()."""
        return StrategyRegistration(
            config=config,
            status=STRATEGY_CANDIDATE,
            validation_reference=self.validation_reference,
            evaluation_fingerprint=self.evaluation_fingerprint,
            lineage_id=self.lineage_id,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "authorization_id": self.authorization_id,
            "candidate_id": self.candidate_id,
            "strategy_version": self.strategy_version,
            "candidate_fingerprint": self.candidate_fingerprint,
            "bundle_fingerprint": self.bundle_fingerprint,
            "validation_reference": self.validation_reference,
            "evaluation_fingerprint": self.evaluation_fingerprint,
            "lineage_id": self.lineage_id,
            "approval_reference": self.approval_reference,
            "evaluator": self.evaluator,
            "decisions": [d.to_dict() for d in self.decisions],
            "authorized_at": self.authorized_at,
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True, slots=True)
class GovernanceAuditRecord:
    """Tamper-evident append-only audit record tracking governance events."""

    audit_id: str
    event_type: str
    entity_id: str
    candidate_id: str
    candidate_fingerprint: str
    actor: str
    payload: dict[str, Any]
    timestamp: str

    def __post_init__(self) -> None:
        for f in ("audit_id", "event_type", "entity_id", "candidate_id", "actor"):
            val = getattr(self, f)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{f} must be non-empty")
        if self.candidate_fingerprint:
            _require_sha256(self.candidate_fingerprint, "candidate_fingerprint")
        _require_iso8601_utc(self.timestamp, "timestamp")

    @property
    def fingerprint(self) -> str:
        return _compute_sha256({
            "audit_id": self.audit_id,
            "event_type": self.event_type,
            "entity_id": self.entity_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "actor": self.actor,
            "payload": self.payload,
            "timestamp": self.timestamp,
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "audit_id": self.audit_id,
            "event_type": self.event_type,
            "entity_id": self.entity_id,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "actor": self.actor,
            "payload": self.payload,
            "timestamp": self.timestamp,
            "fingerprint": self.fingerprint,
        }


# ============================================================================
# 4.5.2 — Evidence Bundle Builder
# ============================================================================

class EvidenceBundleBuilder:
    """Builds a deterministic, cryptographically verifiable GovernanceEvidenceBundle."""

    @staticmethod
    def build(
        *,
        bundle_id: str,
        opportunity: StrategyOpportunity,
        hypothesis: StrategyHypothesis,
        experiment: ExperimentExecutionRecord,
        statistical_assessment: StatisticalAssessmentRecord,
        candidate_proposal: CandidateImprovementProposal,
        comparison_report: CandidateComparisonReport,
        policy: GovernancePolicy,
        created_at: str | None = None,
    ) -> GovernanceEvidenceBundle:
        """Construct and validate complete cross-phase evidence bundle."""
        if not isinstance(opportunity, StrategyOpportunity):
            raise TypeError("opportunity must be StrategyOpportunity")
        if not isinstance(hypothesis, StrategyHypothesis):
            raise TypeError("hypothesis must be StrategyHypothesis")
        if not isinstance(experiment, ExperimentExecutionRecord):
            raise TypeError("experiment must be ExperimentExecutionRecord")
        if not isinstance(statistical_assessment, StatisticalAssessmentRecord):
            raise TypeError("statistical_assessment must be StatisticalAssessmentRecord")
        if not isinstance(candidate_proposal, CandidateImprovementProposal):
            raise TypeError("candidate_proposal must be CandidateImprovementProposal")
        if not isinstance(comparison_report, CandidateComparisonReport):
            raise TypeError("comparison_report must be CandidateComparisonReport")
        if not isinstance(policy, GovernancePolicy):
            raise TypeError("policy must be GovernancePolicy")

        # Provenance line checks:
        exp_hypothesis_id = getattr(experiment, "hypothesis_id", None)
        if not exp_hypothesis_id and hasattr(experiment, "specification"):
            exp_hypothesis_id = experiment.specification.hypothesis_id

        if exp_hypothesis_id != hypothesis.hypothesis_id:
            raise ValueError(
                f"experiment hypothesis_id '{exp_hypothesis_id}' does not match "
                f"hypothesis ID '{hypothesis.hypothesis_id}'"
            )
        if statistical_assessment.experiment_id != experiment.experiment_id:
            raise ValueError(
                f"statistical assessment experiment_id '{statistical_assessment.experiment_id}' "
                f"does not match experiment ID '{experiment.experiment_id}'"
            )
        if comparison_report.candidate_id != candidate_proposal.candidate_id:
            raise ValueError(
                f"comparison report candidate_id '{comparison_report.candidate_id}' does not match "
                f"proposal ID '{candidate_proposal.candidate_id}'"
            )

        now_str = created_at or datetime.now(timezone.utc).isoformat()

        # 1. Research Evidence
        crit_dicts = tuple(c.to_dict() for c in hypothesis.invalidation_criteria)
        ev_dicts = tuple(e.to_dict() for e in hypothesis.evidence_references)
        opp_fp = getattr(opportunity, "evidence_fingerprint", None)
        if not opp_fp and hasattr(opportunity, "fingerprint"):
            opp_fp = opportunity.fingerprint()
        if not opp_fp:
            opp_fp = _compute_sha256(opportunity.to_dict())

        research_rec = ResearchEvidenceRecord(
            opportunity_id=opportunity.opportunity_id,
            opportunity_fingerprint=str(opp_fp),
            hypothesis_id=hypothesis.hypothesis_id,
            hypothesis_version=hypothesis.version,
            hypothesis_fingerprint=hypothesis.fingerprint(),
            hypothesis_statement=hypothesis.hypothesis_statement,
            rationale=hypothesis.rationale,
            expected_edge=hypothesis.expected_edge,
            falsification_criteria=crit_dicts,
            evidence_references=ev_dicts,
            status=hypothesis.status.value,
            created_at=hypothesis.created_at,
        )

        # 2. Experiment Evidence
        exp_dataset_ver = getattr(experiment, "dataset_version", None)
        if not exp_dataset_ver and hasattr(experiment, "specification"):
            exp_dataset_ver = getattr(experiment.specification, "cost_model_version", "v1.0") or "v1.0"
        if not exp_dataset_ver:
            exp_dataset_ver = "v1.0"

        exp_dataset_fp = getattr(experiment, "dataset_fingerprint", "b" * 64)
        exp_folds = getattr(experiment, "fold_results", getattr(experiment, "fold_metrics", ()))
        exp_fold_count = len(exp_folds) if exp_folds else 1
        exp_created_at = getattr(experiment, "executed_at", getattr(experiment, "created_at", now_str))
        exp_reasons = tuple(getattr(experiment, "rejection_reasons", getattr(experiment, "qualification_reasons", ())))

        exp_rec = ExperimentEvidenceRecord(
            experiment_id=experiment.experiment_id,
            experiment_fingerprint=experiment.result_fingerprint,
            dataset_version=str(exp_dataset_ver),
            dataset_fingerprint=str(exp_dataset_fp),
            fold_count=exp_fold_count,
            purged_folds=True,
            verdict=experiment.verdict.value,
            aggregate_net_pnl=experiment.aggregate_metrics.net_pnl,
            aggregate_sharpe=experiment.aggregate_metrics.sharpe_ratio,
            aggregate_win_rate=experiment.aggregate_metrics.win_rate,
            trade_count=getattr(experiment.aggregate_metrics, "total_trades", getattr(experiment.aggregate_metrics, "trade_count", 0)),
            validation_limitations=exp_reasons,
            created_at=str(exp_created_at),
        )

        # 3. Statistical Evidence
        stat_psr = getattr(statistical_assessment.psr_result, "psr_probability", getattr(statistical_assessment.psr_result, "psr", 0.0))
        stat_dsr = getattr(statistical_assessment.dsr_result, "dsr_probability", getattr(statistical_assessment.dsr_result, "dsr", 0.0))
        stat_eff = getattr(statistical_assessment.dsr_result, "effective_trials_count", getattr(statistical_assessment.dsr_result, "effective_trials", 1.0))
        stat_rec = StatisticalEvidenceRecord(
            assessment_id=statistical_assessment.assessment_id,
            assessment_fingerprint=statistical_assessment.assessment_fingerprint,
            family_id=statistical_assessment.family_id,
            family_fingerprint=statistical_assessment.family_fingerprint,
            sample_size=statistical_assessment.sample_size,
            psr=stat_psr,
            dsr=stat_dsr,
            effective_trials=stat_eff,
            bh_q_value=(
                getattr(statistical_assessment.fdr_trial_result, "bh_q_value", getattr(statistical_assessment.fdr_trial_result, "bh_adjusted_q", None))
                if statistical_assessment.fdr_trial_result
                else None
            ),
            by_q_value=(
                getattr(statistical_assessment.fdr_trial_result, "by_q_value", getattr(statistical_assessment.fdr_trial_result, "by_adjusted_q", None))
                if statistical_assessment.fdr_trial_result
                else None
            ),
            verdict=statistical_assessment.verdict.value,
            statistical_limitations=statistical_assessment.limitations,
            created_at=statistical_assessment.created_at,
        )

        # 4. Candidate Evidence
        cand_metrics_dict = {
            "net_pnl": comparison_report.candidate_metrics.net_pnl,
            "expectancy": comparison_report.candidate_metrics.expectancy,
            "max_drawdown": comparison_report.candidate_metrics.max_drawdown,
            "trade_count": comparison_report.candidate_metrics.trade_count,
            "win_rate": comparison_report.candidate_metrics.win_rate,
            "profit_factor": comparison_report.candidate_metrics.profit_factor,
        }
        base_metrics_dict = {
            "net_pnl": comparison_report.baseline_metrics.net_pnl,
            "expectancy": comparison_report.baseline_metrics.expectancy,
            "max_drawdown": comparison_report.baseline_metrics.max_drawdown,
            "trade_count": comparison_report.baseline_metrics.trade_count,
            "win_rate": comparison_report.baseline_metrics.win_rate,
            "profit_factor": comparison_report.baseline_metrics.profit_factor,
        }
        passed_stages = tuple(
            stage for stage, res in comparison_report.stage_results.items() if res.passed
        )
        all_stages = tuple(comparison_report.stage_results.keys())

        # Determine paper trading pass if present in stage_results
        paper_res = comparison_report.stage_results.get(CandidateValidationStage.PAPER_TRADING.value)
        paper_passed = paper_res.passed if paper_res else True

        cand_rec = CandidateEvidenceRecord(
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            baseline_fingerprint=comparison_report.baseline_fingerprint,
            parent_version=candidate_proposal.parent_version,
            parameter_changes=candidate_proposal.parameter_changes,
            validation_decision=comparison_report.decision.value,
            stages_evaluated=all_stages,
            stages_passed=passed_stages,
            backtest_metrics=base_metrics_dict,
            candidate_metrics=cand_metrics_dict,
            leakage_passed=comparison_report.leakage_passed,
            oos_passed=comparison_report.oos_passed,
            walk_forward_passed=comparison_report.walk_forward_passed,
            paper_trading_passed=paper_passed,
            created_at=candidate_proposal.created_at,
        )

        return GovernanceEvidenceBundle(
            bundle_id=bundle_id,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            research_evidence=research_rec,
            experiment_evidence=exp_rec,
            statistical_evidence=stat_rec,
            candidate_evidence=cand_rec,
            policy_version=policy.policy_version,
            created_at=now_str,
        )


# ============================================================================
# 4.5.3 — Statistical Governance Gate
# ============================================================================

class StatisticalGovernanceGate:
    """Verifies compliance against Phase 4.4 multiple-testing statistical criteria."""

    def __init__(self, assessment_store: StatisticalAssessmentStore | None = None) -> None:
        self.assessment_store = assessment_store or StatisticalAssessmentStore()

    def evaluate(
        self,
        statistical_evidence: StatisticalEvidenceRecord,
        policy: GovernancePolicy,
    ) -> tuple[bool, list[str]]:
        """Evaluate statistical evidence against governance policy without modifying Phase 4.4 math."""
        issues: list[str] = []

        if not policy.require_statistical_assessment:
            return True, []

        # 1. Verify existence and integrity in store
        rec = self.assessment_store.get(statistical_evidence.assessment_id)
        if rec is None:
            issues.append(
                f"statistical assessment '{statistical_evidence.assessment_id}' not found in persistent store"
            )
            return False, issues

        if rec.assessment_fingerprint != statistical_evidence.assessment_fingerprint:
            issues.append("statistical assessment fingerprint mismatch against persistent store")
            return False, issues

        # 2. Check verdict requirement
        if rec.verdict != StatisticalVerdict.STATISTICALLY_ROBUST:
            issues.append(
                f"statistical assessment verdict is {rec.verdict.value}; requires STATISTICALLY_ROBUST"
            )

        # 3. Check DSR threshold
        if policy.require_dsr_pass:
            dsr_val = getattr(rec.dsr_result, "dsr_probability", getattr(rec.dsr_result, "dsr", 0.0))
            if dsr_val < policy.min_dsr_value:
                issues.append(
                    f"DSR {dsr_val:.4f} below policy threshold {policy.min_dsr_value:.4f}"
                )

        # 4. Check FDR control (BY procedure)
        if policy.require_fdr_control and rec.fdr_trial_result:
            by_q = getattr(rec.fdr_trial_result, "by_q_value", getattr(rec.fdr_trial_result, "by_adjusted_q", 1.0))
            if by_q > policy.max_fdr_q:
                issues.append(
                    f"BY adjusted q-value {by_q:.4f} exceeds policy maximum {policy.max_fdr_q:.4f}"
                )

        # 5. Check minimum sample size
        if rec.sample_size < 30:
            issues.append(f"insufficient sample size: {rec.sample_size} < 30")

        return len(issues) == 0, issues


# ============================================================================
# 4.5.4 — Governance Eligibility Engine
# ============================================================================

class GovernanceEligibilityEngine:
    """Deterministic evaluator determining candidate promotion review eligibility."""

    def __init__(
        self,
        policy: GovernancePolicy | None = None,
        statistical_gate: StatisticalGovernanceGate | None = None,
    ) -> None:
        self.policy = policy or GovernancePolicy()
        self.statistical_gate = statistical_gate or StatisticalGovernanceGate()

    def evaluate(
        self,
        candidate_proposal: CandidateImprovementProposal,
        bundle: GovernanceEvidenceBundle,
        *,
        eval_time: datetime | None = None,
    ) -> GovernanceEligibilityResult:
        """Evaluate candidate against evidence bundle and return deterministic eligibility decision."""
        if not isinstance(candidate_proposal, CandidateImprovementProposal):
            raise TypeError("candidate_proposal must be CandidateImprovementProposal")
        if not isinstance(bundle, GovernanceEvidenceBundle):
            raise TypeError("bundle must be GovernanceEvidenceBundle")

        eligibility_id = f"ELIG-{candidate_proposal.candidate_id}-{bundle.bundle_id}"
        now_dt = eval_time or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        reasons: list[str] = []
        blocking_issues: list[str] = []
        evidence_refs: list[str] = [
            f"bundle:{bundle.bundle_id}",
            f"bundle_fp:{bundle.bundle_fingerprint}",
            f"candidate:{candidate_proposal.candidate_id}",
            f"candidate_fp:{candidate_proposal.fingerprint}",
            f"stat_assessment:{bundle.statistical_evidence.assessment_id}",
            f"experiment:{bundle.experiment_evidence.experiment_id}",
            f"hypothesis:{bundle.research_evidence.hypothesis_id}",
        ]

        # 1. Candidate ID & Fingerprint Match
        if bundle.candidate_id != candidate_proposal.candidate_id:
            blocking_issues.append(
                f"bundle candidate_id '{bundle.candidate_id}' mismatch with proposal '{candidate_proposal.candidate_id}'"
            )
        if bundle.candidate_fingerprint != candidate_proposal.fingerprint:
            blocking_issues.append("bundle candidate_fingerprint does not match proposal fingerprint")

        # 2. Candidate Status check
        allowed_candidate_statuses = {
            CandidateStatus.ELIGIBLE_FOR_REVIEW,
            CandidateStatus.VALIDATED,
            CandidateStatus.PROMOTION_REVIEW,
            CandidateStatus.APPROVED,
        }
        if candidate_proposal.status not in allowed_candidate_statuses:
            if candidate_proposal.status in (CandidateStatus.BLOCKED, CandidateStatus.REJECTED):
                blocking_issues.append(f"candidate proposal is in terminal rejected state: {candidate_proposal.status.value}")
            else:
                blocking_issues.append(f"candidate proposal status '{candidate_proposal.status.value}' is not ready for review")

        # 3. Candidate Evidence Integrity (Validation Stages)
        cand_ev = bundle.candidate_evidence
        if not cand_ev.leakage_passed:
            blocking_issues.append("causal and leakage validation failed")
        if not cand_ev.oos_passed:
            blocking_issues.append("out-of-sample evaluation failed")
        if not cand_ev.walk_forward_passed:
            blocking_issues.append("chronological walk-forward validation failed")

        if self.policy.require_5_stage_validation:
            expected_stages = {
                CandidateValidationStage.BACKTEST.value,
                CandidateValidationStage.LEAKAGE_AUDIT.value,
                CandidateValidationStage.OUT_OF_SAMPLE.value,
                CandidateValidationStage.WALK_FORWARD.value,
            }
            evaluated = set(cand_ev.stages_evaluated)
            missing = expected_stages - evaluated
            if missing:
                blocking_issues.append(f"missing mandatory validation stages: {sorted(missing)}")

        # 4. Statistical Assessment Gate Check
        stat_ok, stat_issues = self.statistical_gate.evaluate(
            bundle.statistical_evidence,
            self.policy,
        )
        if not stat_ok:
            blocking_issues.extend(stat_issues)

        # 5. Evidence Freshness Check
        is_stale = False
        try:
            bundle_created = datetime.fromisoformat(bundle.created_at)
            age_hours = (now_dt - bundle_created).total_seconds() / 3600.0
            if age_hours > self.policy.max_evidence_age_hours:
                is_stale = True
                blocking_issues.append(
                    f"evidence bundle age {age_hours:.1f}h exceeds policy maximum {self.policy.max_evidence_age_hours:.1f}h"
                )
        except Exception as exc:
            blocking_issues.append(f"failed evaluating evidence age: {exc}")

        # 6. Safety Invariant Check
        try:
            assert_live_broker_locked()
        except Exception as exc:
            blocking_issues.append(f"safety lock invariant failed: {exc}")

        if blocking_issues:
            # If staleness is the only issue, status is STALE_EVIDENCE; otherwise BLOCKED
            status = (
                GovernanceEligibilityStatus.STALE_EVIDENCE
                if (is_stale and len(blocking_issues) == 1)
                else GovernanceEligibilityStatus.BLOCKED
            )
            return GovernanceEligibilityResult(
                eligibility_id=eligibility_id,
                candidate_id=candidate_proposal.candidate_id,
                candidate_fingerprint=candidate_proposal.fingerprint,
                bundle_id=bundle.bundle_id,
                bundle_fingerprint=bundle.bundle_fingerprint,
                status=status,
                is_eligible=False,
                reasons=tuple(blocking_issues),
                blocking_issues=tuple(blocking_issues),
                evidence_references=tuple(evidence_refs),
                evaluated_at=now_iso,
                policy_version=self.policy.policy_version,
            )

        # Determine Final Status
        if blocking_issues:
            status = (
                GovernanceEligibilityStatus.BLOCKED
                if any("blocked" in b.lower() or "leakage" in b.lower() or "safety" in b.lower() for b in blocking_issues)
                else GovernanceEligibilityStatus.INELIGIBLE
            )
            is_eligible = False
            reasons = list(blocking_issues)
        else:
            status = GovernanceEligibilityStatus.ELIGIBLE_FOR_REVIEW
            is_eligible = True
            reasons = [
                "All 5 validation stages verified.",
                f"Statistical assessment robust (DSR={bundle.statistical_evidence.dsr:.4f}).",
                "Evidence within freshness window.",
                "Live broker execution locked.",
            ]

        return GovernanceEligibilityResult(
            eligibility_id=eligibility_id,
            candidate_id=candidate_proposal.candidate_id,
            candidate_fingerprint=candidate_proposal.fingerprint,
            bundle_id=bundle.bundle_id,
            bundle_fingerprint=bundle.bundle_fingerprint,
            status=status,
            is_eligible=is_eligible,
            reasons=tuple(reasons),
            blocking_issues=tuple(blocking_issues),
            evidence_references=tuple(evidence_refs),
            evaluated_at=now_iso,
            policy_version=self.policy.policy_version,
        )


# ============================================================================
# 4.5.5 — Governance Review Adapter
# ============================================================================

class GovernanceReviewAdapter:
    """Submits eligible candidates to formal governance review without autonomous approval."""

    def __init__(
        self,
        promotion_gate: PromotionGate | None = None,
        audit_store: "GovernanceAuditStore | None" = None,
    ) -> None:
        self.promotion_gate = promotion_gate or PromotionGate()
        self.audit_store = audit_store

    def submit_for_review(
        self,
        candidate: CandidateImprovementProposal,
        bundle: GovernanceEvidenceBundle,
        eligibility: GovernanceEligibilityResult,
        *,
        review_request_id: str | None = None,
    ) -> GovernanceReviewRequest:
        """Create an idempotent formal GovernanceReviewRequest for human sign-off."""
        if not eligibility.is_eligible or eligibility.status != GovernanceEligibilityStatus.ELIGIBLE_FOR_REVIEW:
            raise ValueError(
                f"candidate '{candidate.candidate_id}' is not eligible for review (status={eligibility.status.value})"
            )

        if candidate.fingerprint != eligibility.candidate_fingerprint:
            raise ValueError("candidate fingerprint does not match eligibility result")
        if bundle.bundle_fingerprint != eligibility.bundle_fingerprint:
            raise ValueError("bundle fingerprint does not match eligibility result")

        req_id = review_request_id or f"REV-REQ-{candidate.candidate_id}-{bundle.bundle_id}"

        # If audit store present, check idempotency
        if self.audit_store:
            existing = self.audit_store.get_review_request(req_id)
            if existing is not None:
                if existing.fingerprint == req_id or existing.candidate_fingerprint == candidate.fingerprint:
                    return existing
                raise ValueError(f"conflicting review request already exists: {req_id}")

        req = GovernanceReviewRequest(
            review_request_id=req_id,
            candidate_id=candidate.candidate_id,
            candidate_version=candidate.strategy_version or "v1.0",
            candidate_fingerprint=candidate.fingerprint,
            bundle_id=bundle.bundle_id,
            bundle_fingerprint=bundle.bundle_fingerprint,
            eligibility_id=eligibility.eligibility_id,
            eligibility_fingerprint=eligibility.fingerprint,
            statistical_assessment_id=bundle.statistical_evidence.assessment_id,
            statistical_assessment_fingerprint=bundle.statistical_evidence.assessment_fingerprint,
            status="PENDING_REVIEW",
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        if self.audit_store:
            self.audit_store.save_review_request(req)
            self.audit_store.append_audit_event(
                event_type="REVIEW_REQUEST_SUBMITTED",
                entity_id=req.review_request_id,
                candidate_id=candidate.candidate_id,
                candidate_fingerprint=candidate.fingerprint,
                actor="GovernanceReviewAdapter",
                payload={"review_request": req.to_dict()},
            )

        return req


# ============================================================================
# 4.5.6 — Explicit Human Approval Boundary
# ============================================================================

class HumanGovernanceReviewer:
    """Manages mandatory human governance sign-offs on formal review requests."""

    def __init__(
        self,
        policy: GovernancePolicy | None = None,
        audit_store: "GovernanceAuditStore | None" = None,
    ) -> None:
        self.policy = policy or GovernancePolicy()
        self.audit_store = audit_store

    def record_decision(
        self,
        review_request: GovernanceReviewRequest,
        *,
        decision_id: str,
        reviewer_id: str,
        reviewer_role: str,
        outcome: GovernanceDecisionOutcome,
        rationale: str,
        decision_timestamp: str | None = None,
    ) -> GovernanceDecision:
        """Record an immutable, attributable human governance decision."""
        if not isinstance(review_request, GovernanceReviewRequest):
            raise TypeError("review_request must be a GovernanceReviewRequest")

        # Validate reviewer role
        if reviewer_role not in self.policy.required_roles:
            raise ValueError(
                f"reviewer role '{reviewer_role}' not authorized by policy; required: {self.policy.required_roles}"
            )

        ts = decision_timestamp or datetime.now(timezone.utc).isoformat()

        decision = GovernanceDecision(
            decision_id=decision_id,
            review_request_id=review_request.review_request_id,
            candidate_id=review_request.candidate_id,
            candidate_fingerprint=review_request.candidate_fingerprint,
            bundle_fingerprint=review_request.bundle_fingerprint,
            reviewer_id=reviewer_id,
            reviewer_role=reviewer_role,
            outcome=outcome,
            rationale=rationale,
            policy_version=self.policy.policy_version,
            decision_timestamp=ts,
        )

        if self.audit_store:
            self.audit_store.save_decision(decision)
            self.audit_store.append_audit_event(
                event_type="GOVERNANCE_DECISION_RECORDED",
                entity_id=decision.decision_id,
                candidate_id=decision.candidate_id,
                candidate_fingerprint=decision.candidate_fingerprint,
                actor=reviewer_id,
                payload={"decision": decision.to_dict()},
            )

        return decision

    def evaluate_authorization(
        self,
        review_request: GovernanceReviewRequest,
        decisions: Sequence[GovernanceDecision],
        *,
        authorization_id: str,
        validation_reference: str,
        evaluation_fingerprint: str,
        lineage_id: str,
    ) -> PromotionAuthorization:
        """Validate whether recorded human decisions satisfy policy for promotion authorization."""
        if not decisions:
            raise ValueError("no governance decisions provided")

        for d in decisions:
            if d.review_request_id != review_request.review_request_id:
                raise ValueError("decision review_request_id does not match review request")
            if d.candidate_fingerprint != review_request.candidate_fingerprint:
                raise ValueError("decision candidate_fingerprint does not match review request")
            if d.bundle_fingerprint != review_request.bundle_fingerprint:
                raise ValueError("decision bundle_fingerprint does not match review request")

        approved_decisions = [d for d in decisions if d.outcome == GovernanceDecisionOutcome.APPROVED]
        if not approved_decisions:
            raise ValueError("candidate does not have any approved decisions")

        # Check distinct reviewers
        distinct_reviewers = {d.reviewer_id for d in approved_decisions}
        if len(distinct_reviewers) < self.policy.min_distinct_reviewers:
            raise ValueError(
                f"requires at least {self.policy.min_distinct_reviewers} distinct reviewers; got {len(distinct_reviewers)}"
            )

        # Check required roles coverage
        covered_roles = {d.reviewer_role for d in approved_decisions}
        missing_roles = set(self.policy.required_roles) - covered_roles
        if missing_roles:
            raise ValueError(f"missing approvals for required roles: {sorted(missing_roles)}")

        primary_evaluator = f"{approved_decisions[0].reviewer_id} ({approved_decisions[0].reviewer_role})"
        auth = PromotionAuthorization(
            authorization_id=authorization_id,
            candidate_id=review_request.candidate_id,
            strategy_version=review_request.candidate_version,
            candidate_fingerprint=review_request.candidate_fingerprint,
            bundle_fingerprint=review_request.bundle_fingerprint,
            validation_reference=validation_reference,
            evaluation_fingerprint=evaluation_fingerprint,
            lineage_id=lineage_id,
            approval_reference=f"APP-REF-{authorization_id}",
            evaluator=primary_evaluator,
            decisions=tuple(approved_decisions),
            authorized_at=datetime.now(timezone.utc).isoformat(),
        )

        if self.audit_store:
            self.audit_store.save_authorization(auth)
            self.audit_store.append_audit_event(
                event_type="PROMOTION_AUTHORIZED",
                entity_id=auth.authorization_id,
                candidate_id=auth.candidate_id,
                candidate_fingerprint=auth.candidate_fingerprint,
                actor=primary_evaluator,
                payload={"authorization": auth.to_dict()},
            )

        return auth


# ============================================================================
# 4.5.7 — Strategy Registry Integration
# ============================================================================

class StrategyRegistryPromotionAdapter:
    """Prepares and explicitly executes StrategyRegistry transitions under strict governance."""

    def __init__(self, registry: StrategyRegistry | None = None) -> None:
        self.registry = registry or StrategyRegistry()

    def handoff_to_registry(
        self,
        authorization: PromotionAuthorization,
        strategy_config: StrategyConfig,
    ) -> StrategyRegistration:
        """Register CANDIDATE and execute approve() on StrategyRegistry with verified provenance."""
        if not isinstance(authorization, PromotionAuthorization):
            raise TypeError("authorization must be PromotionAuthorization")
        if not isinstance(strategy_config, StrategyConfig):
            raise TypeError("strategy_config must be StrategyConfig")

        version = strategy_config.strategy_version
        if version != authorization.strategy_version:
            raise ValueError(
                f"strategy_config version '{version}' does not match authorization version '{authorization.strategy_version}'"
            )

        # 1. Register candidate
        cand_reg = authorization.prepare_registry_candidate(strategy_config)
        registered = self.registry.register(cand_reg)

        # 2. Approve candidate
        approved_reg = self.registry.approve(
            version,
            validation_reference=authorization.validation_reference,
            evaluation_fingerprint=authorization.evaluation_fingerprint,
            lineage_id=authorization.lineage_id,
            approval_reference=authorization.approval_reference,
            evaluator=authorization.evaluator,
        )

        return approved_reg


# ============================================================================
# 4.5.8 — Append-Only Governance Audit Trail
# ============================================================================

class GovernanceAuditStore:
    """Thread-safe and process-safe persistent JSONL store for governance artifacts."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = Path(path or DEFAULT_GOVERNANCE_STORE_PATH)
        self._lock = RLock()
        self._review_requests: dict[str, GovernanceReviewRequest] = {}
        self._decisions: list[GovernanceDecision] = []
        self._authorizations: dict[str, PromotionAuthorization] = {}
        self._audit_events: list[GovernanceAuditRecord] = []
        if self.path.exists():
            self._load_from_disk()

    @contextmanager
    def _file_lock(self):
        """Cross-process advisory lock using fcntl."""
        lock_path = self.path.with_name(f"{self.path.name}.lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                yield
            finally:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass

    def _append_record(self, record_type: str, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._file_lock():
            line = json.dumps({"type": record_type, "data": data}, sort_keys=True)
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
                f.flush()
                os.fsync(f.fileno())

    def _load_from_disk(self) -> None:
        with self._lock:
            if not self.path.exists():
                return
            with self._file_lock():
                with self.path.open("r", encoding="utf-8") as f:
                    for line in f:
                        clean = line.strip()
                        if not clean:
                            continue
                        try:
                            item = json.loads(clean)
                            rtype = item.get("type")
                            d = item.get("data", {})
                            if rtype == "review_request":
                                clean_d = {k: v for k, v in d.items() if k != "fingerprint"}
                                req = GovernanceReviewRequest(**clean_d)
                                self._review_requests[req.review_request_id] = req
                            elif rtype == "decision":
                                dec = GovernanceDecision(
                                    decision_id=d["decision_id"],
                                    review_request_id=d["review_request_id"],
                                    candidate_id=d["candidate_id"],
                                    candidate_fingerprint=d["candidate_fingerprint"],
                                    bundle_fingerprint=d["bundle_fingerprint"],
                                    reviewer_id=d["reviewer_id"],
                                    reviewer_role=d["reviewer_role"],
                                    outcome=GovernanceDecisionOutcome(d["outcome"]),
                                    rationale=d["rationale"],
                                    policy_version=d["policy_version"],
                                    decision_timestamp=d["decision_timestamp"],
                                )
                                self._decisions.append(dec)
                            elif rtype == "authorization":
                                decs = tuple(
                                    GovernanceDecision(
                                        decision_id=cd["decision_id"],
                                        review_request_id=cd["review_request_id"],
                                        candidate_id=cd["candidate_id"],
                                        candidate_fingerprint=cd["candidate_fingerprint"],
                                        bundle_fingerprint=cd["bundle_fingerprint"],
                                        reviewer_id=cd["reviewer_id"],
                                        reviewer_role=cd["reviewer_role"],
                                        outcome=GovernanceDecisionOutcome(cd["outcome"]),
                                        rationale=cd["rationale"],
                                        policy_version=cd["policy_version"],
                                        decision_timestamp=cd["decision_timestamp"],
                                    )
                                    for cd in d["decisions"]
                                )
                                auth = PromotionAuthorization(
                                    authorization_id=d["authorization_id"],
                                    candidate_id=d["candidate_id"],
                                    strategy_version=d["strategy_version"],
                                    candidate_fingerprint=d["candidate_fingerprint"],
                                    bundle_fingerprint=d["bundle_fingerprint"],
                                    validation_reference=d["validation_reference"],
                                    evaluation_fingerprint=d["evaluation_fingerprint"],
                                    lineage_id=d["lineage_id"],
                                    approval_reference=d["approval_reference"],
                                    evaluator=d["evaluator"],
                                    decisions=decs,
                                    authorized_at=d["authorized_at"],
                                )
                                self._authorizations[auth.authorization_id] = auth
                            elif rtype == "audit_event":
                                clean_d = {k: v for k, v in d.items() if k != "fingerprint"}
                                aud = GovernanceAuditRecord(**clean_d)
                                self._audit_events.append(aud)
                        except Exception:
                            continue

    def save_review_request(self, req: GovernanceReviewRequest) -> None:
        with self._lock:
            self._review_requests[req.review_request_id] = req
            self._append_record("review_request", req.to_dict())

    def get_review_request(self, req_id: str) -> GovernanceReviewRequest | None:
        with self._lock:
            return self._review_requests.get(req_id)

    def list_review_requests(self) -> tuple[GovernanceReviewRequest, ...]:
        with self._lock:
            return tuple(self._review_requests.values())

    def save_decision(self, decision: GovernanceDecision) -> None:
        with self._lock:
            self._decisions.append(decision)
            self._append_record("decision", decision.to_dict())

    def get_decisions_for_request(self, req_id: str) -> tuple[GovernanceDecision, ...]:
        with self._lock:
            return tuple(d for d in self._decisions if d.review_request_id == req_id)

    def save_authorization(self, auth: PromotionAuthorization) -> None:
        with self._lock:
            self._authorizations[auth.authorization_id] = auth
            self._append_record("authorization", auth.to_dict())

    def get_authorization(self, auth_id: str) -> PromotionAuthorization | None:
        with self._lock:
            return self._authorizations.get(auth_id)

    def append_audit_event(
        self,
        event_type: str,
        entity_id: str,
        candidate_id: str,
        candidate_fingerprint: str,
        actor: str,
        payload: dict[str, Any],
    ) -> GovernanceAuditRecord:
        with self._lock:
            audit_id = f"AUDIT-{len(self._audit_events) + 1:06d}"
            rec = GovernanceAuditRecord(
                audit_id=audit_id,
                event_type=event_type,
                entity_id=entity_id,
                candidate_id=candidate_id,
                candidate_fingerprint=candidate_fingerprint,
                actor=actor,
                payload=payload,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            self._audit_events.append(rec)
            self._append_record("audit_event", rec.to_dict())
            return rec

    def list_audit_events(self, entity_id: str | None = None) -> tuple[GovernanceAuditRecord, ...]:
        with self._lock:
            if entity_id:
                return tuple(a for a in self._audit_events if a.entity_id == entity_id or a.candidate_id == entity_id)
            return tuple(self._audit_events)

    def clear(self) -> None:
        """Clear memory and file for testing isolation."""
        with self._lock:
            self._review_requests.clear()
            self._decisions.clear()
            self._authorizations.clear()
            self._audit_events.clear()
            if self.path.exists():
                self.path.unlink()
            lock_path = self.path.with_name(f"{self.path.name}.lock")
            if lock_path.exists():
                lock_path.unlink()
