"""Phase-19 candidate improvement contracts.

Candidate improvements are immutable research proposals. They can describe a
strategy-side change, bind that change to learning evidence and a frozen
experiment definition, and nothing more. They cannot mutate strategy/risk
configuration or authorize execution.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
import hashlib
import json
from math import isfinite
from typing import TYPE_CHECKING, Any, Mapping

if TYPE_CHECKING:
    from experiments.runner import ExperimentExecution


class CandidateStatus(str, Enum):
    PROPOSED = "PROPOSED"
    EVALUATING = "EVALUATING"
    VALIDATED = "VALIDATED"
    ELIGIBLE_FOR_REVIEW = "ELIGIBLE_FOR_REVIEW"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED_FOR_CONTROLLED_RELEASE = "APPROVED_FOR_CONTROLLED_RELEASE"
    RELEASED = "RELEASED"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"
    ROLLED_BACK = "ROLLED_BACK"

    # Canonical Phase 19 lifecycle milestones
    RESEARCH = "RESEARCH"
    CANDIDATE = "CANDIDATE"
    VALIDATING = "VALIDATING"
    PAPER = "PAPER"
    PROMOTION_REVIEW = "PROMOTION_REVIEW"
    APPROVED = "APPROVED"


class CandidateValidationStage(str, Enum):
    """The 5 authoritative validation stages required by Phase 19."""

    BACKTEST = "BACKTEST"
    LEAKAGE_AUDIT = "LEAKAGE_AUDIT"
    OUT_OF_SAMPLE = "OUT_OF_SAMPLE"
    WALK_FORWARD = "WALK_FORWARD"
    PAPER_TRADING = "PAPER_TRADING"


@dataclass(frozen=True, slots=True)
class StageValidationResult:
    """Stage-specific evaluation evidence, metrics, limitations, and reproducibility metadata."""

    stage: CandidateValidationStage
    passed: bool
    status: str  # "PASSED", "FAILED", "BLOCKED", "SKIPPED_PREREQUISITE_FAILED"
    metrics: Mapping[str, Any] = field(default_factory=dict)
    failures: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    artifact_fingerprint: str = ""
    reproducibility_metadata: Mapping[str, Any] = field(default_factory=dict)
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "stage": self.stage.value,
            "passed": self.passed,
            "status": self.status,
            "metrics": dict(self.metrics),
            "failures": list(self.failures),
            "limitations": list(self.limitations),
            "artifact_fingerprint": self.artifact_fingerprint,
            "reproducibility_metadata": dict(self.reproducibility_metadata),
            "created_at": self.created_at,
        }

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class CandidateChangeField(str, Enum):
    MINIMUM_RVOL = "baseline.minimum_rvol"
    MINIMUM_REGIME_PROBABILITY = "baseline.minimum_regime_probability"
    PREDICTION_MIN_PROBABILITY = "prediction_min_probability"
    PREDICTION_MIN_MARGIN = "prediction_min_margin"
    PREDICTION_MAX_AGE_SECONDS = "prediction_max_age_seconds"
    EXPECTED_VALUE_THRESHOLD = "expected_value_threshold"
    MAX_COST_FRACTION = "max_cost_fraction"
    ALLOWED_REGIMES = "allowed_regimes"
    REQUIRE_PREDICTION_DIRECTION_ALIGNMENT = "require_prediction_direction_alignment"
    REQUIRE_ANALYSIS_ALIGNMENT = "require_analysis_alignment"
    REQUIRE_LIQUIDITY_WHEN_PRESENT = "require_liquidity_when_present"


ALLOWED_CHANGE_FIELDS = frozenset(item.value for item in CandidateChangeField)

FORBIDDEN_PARAMETER_KEYWORDS = frozenset({
    "risk",
    "size",
    "sizing",
    "stop",
    "target",
    "broker",
    "token",
    "key",
    "secret",
    "permission",
    "live",
    "kill",
    "weight",
    "runtime",
})


def validate_parameter_bounds(key: str, value: Any) -> None:
    """Enforce strict parameter bounds, types, and schema whitelist for candidates.

    Rejects modifications to risk limits, sizing, safety controls, broker settings,
    execution permissions, kill switches, model weights, or runtime configuration.
    """
    if not isinstance(key, str) or not key.strip():
        raise ValueError("parameter field name must be a non-empty string")

    lower_key = str(key).lower()
    for kw in FORBIDDEN_PARAMETER_KEYWORDS:
        if kw in lower_key and key not in ALLOWED_CHANGE_FIELDS:
            raise ValueError(
                f"Forbidden parameter field '{key}': modifying risk limits, sizing, safety controls, "
                "broker settings, execution permissions, or model weights is strictly forbidden."
            )

    if key not in ALLOWED_CHANGE_FIELDS:
        raise ValueError(f"forbidden candidate change field: {key}")

    # Deserialize value if serialized string
    parsed_value = value
    if isinstance(value, str):
        try:
            parsed_value = json.loads(value)
        except Exception:
            parsed_value = value

    if key == CandidateChangeField.MINIMUM_RVOL.value:
        if not isinstance(parsed_value, (int, float)) or not isfinite(float(parsed_value)):
            raise ValueError(f"{key} must be a finite number")
        if float(parsed_value) <= 0.0:
            raise ValueError(f"{key} must be positive (> 0.0)")

    elif key == CandidateChangeField.MINIMUM_REGIME_PROBABILITY.value:
        if not isinstance(parsed_value, (int, float)) or not isfinite(float(parsed_value)):
            raise ValueError(f"{key} must be a finite number")
        if not 0.0 <= float(parsed_value) <= 1.0:
            raise ValueError(f"{key} must be in [0.0, 1.0]")

    elif key == CandidateChangeField.PREDICTION_MIN_PROBABILITY.value:
        if not isinstance(parsed_value, (int, float)) or not isfinite(float(parsed_value)):
            raise ValueError(f"{key} must be a finite number")
        if not 0.0 <= float(parsed_value) <= 1.0:
            raise ValueError(f"{key} must be in [0.0, 1.0]")

    elif key == CandidateChangeField.PREDICTION_MIN_MARGIN.value:
        if not isinstance(parsed_value, (int, float)) or not isfinite(float(parsed_value)):
            raise ValueError(f"{key} must be a finite number")
        if float(parsed_value) < 0.0:
            raise ValueError(f"{key} must be non-negative (>= 0.0)")

    elif key == CandidateChangeField.PREDICTION_MAX_AGE_SECONDS.value:
        if not isinstance(parsed_value, int) or isinstance(parsed_value, bool) or parsed_value <= 0:
            raise ValueError(f"{key} must be a positive integer")

    elif key == CandidateChangeField.EXPECTED_VALUE_THRESHOLD.value:
        if not isinstance(parsed_value, (int, float)) or not isfinite(float(parsed_value)):
            raise ValueError(f"{key} must be a finite number")

    elif key == CandidateChangeField.MAX_COST_FRACTION.value:
        if not isinstance(parsed_value, (int, float)) or not isfinite(float(parsed_value)):
            raise ValueError(f"{key} must be a finite number")
        if not 0.0 < float(parsed_value) <= 1.0:
            raise ValueError(f"{key} must be in (0.0, 1.0]")

    elif key == CandidateChangeField.ALLOWED_REGIMES.value:
        if not isinstance(parsed_value, (list, tuple)) or not parsed_value:
            raise ValueError(f"{key} must be a non-empty sequence")
        if any(not isinstance(r, str) or not r.strip() for r in parsed_value):
            raise ValueError(f"{key} items must be non-empty strings")

    elif key in (
        CandidateChangeField.REQUIRE_PREDICTION_DIRECTION_ALIGNMENT.value,
        CandidateChangeField.REQUIRE_ANALYSIS_ALIGNMENT.value,
        CandidateChangeField.REQUIRE_LIQUIDITY_WHEN_PRESENT.value,
    ):
        if not isinstance(parsed_value, bool):
            raise ValueError(f"{key} must be a boolean")



@dataclass(frozen=True, slots=True)
class CandidateImprovementProposal:
    """One auditable, non-deployable strategy-change proposal."""

    candidate_id: str
    status: CandidateStatus
    hypothesis: str
    rationale: str
    source_learning_fingerprint: str
    source_trade_ids: tuple[str, ...]
    baseline_strategy_fingerprint: str
    parameter_changes: tuple[tuple[str, str], ...]
    experiment_definition_fingerprint: str
    evidence_confidence: float
    evidence_count: int
    parent_version: str = "STRAT-v1.0"
    candidate_strategy_fingerprint: str = ""
    source_evidence_ids: tuple[str, ...] = ()
    dataset_version: str = ""
    feature_version: str = ""
    model_version: str = ""
    strategy_version: str = ""
    experiment_id: str = ""
    created_at: str = ""
    causal_cutoff: str = ""
    validation_fingerprints: tuple[str, ...] = ()
    rejection_reasons: tuple[str, ...] = ()
    known_limitations: tuple[str, ...] = ()
    expected_benefit: str = ""
    failure_conditions: tuple[str, ...] = ()
    acceptance_criteria: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "candidate_id",
            "hypothesis",
            "rationale",
            "source_learning_fingerprint",
            "baseline_strategy_fingerprint",
            "experiment_definition_fingerprint",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if not self.source_trade_ids:
            raise ValueError("source_trade_ids must not be empty")
        if len(self.source_trade_ids) != len(set(self.source_trade_ids)):
            raise ValueError("source_trade_ids must be unique")
        keys = tuple(key for key, _ in self.parameter_changes)
        if len(keys) != len(set(keys)):
            raise ValueError("parameter_changes keys must be unique")
        if any(key not in ALLOWED_CHANGE_FIELDS for key in keys):
            raise ValueError("parameter_changes contains a forbidden field")
        if self.evidence_count < 1:
            raise ValueError("evidence_count must be positive")
        if not 0.0 <= self.evidence_confidence <= 1.0:
            raise ValueError("evidence_confidence must be in [0, 1]")

        # Falsifiable hypothesis check
        h_lower = self.hypothesis.lower().strip()
        unfalsifiable_terms = (
            "always profitable",
            "never loses",
            "guaranteed profit",
            "cannot fail",
            "unfalsifiable claim",
        )
        if any(term in h_lower for term in unfalsifiable_terms):
            raise ValueError("hypothesis must be falsifiable and cannot contain unfalsifiable assertions")

    def to_dict(self) -> dict[str, object]:
        return {
            "candidate_id": self.candidate_id,
            "status": self.status.value,
            "hypothesis": self.hypothesis,
            "rationale": self.rationale,
            "source_learning_fingerprint": self.source_learning_fingerprint,
            "source_trade_ids": list(self.source_trade_ids),
            "baseline_strategy_fingerprint": self.baseline_strategy_fingerprint,
            "parameter_changes": {k: v for k, v in self.parameter_changes},
            "experiment_definition_fingerprint": self.experiment_definition_fingerprint,
            "evidence_confidence": self.evidence_confidence,
            "evidence_count": self.evidence_count,
            "parent_version": self.parent_version,
            "candidate_strategy_fingerprint": self.candidate_strategy_fingerprint,
            "source_evidence_ids": list(self.source_evidence_ids),
            "dataset_version": self.dataset_version,
            "feature_version": self.feature_version,
            "model_version": self.model_version,
            "strategy_version": self.strategy_version,
            "experiment_id": self.experiment_id,
            "created_at": self.created_at,
            "causal_cutoff": self.causal_cutoff,
            "validation_fingerprints": list(self.validation_fingerprints),
            "rejection_reasons": list(self.rejection_reasons),
            "known_limitations": list(self.known_limitations),
            "expected_benefit": self.expected_benefit,
            "failure_conditions": list(self.failure_conditions),
            "acceptance_criteria": list(self.acceptance_criteria),
        }

    def with_status(
        self,
        new_status: CandidateStatus,
        *,
        rejection_reasons: tuple[str, ...] | None = None,
        validation_fingerprints: tuple[str, ...] | None = None,
    ) -> "CandidateImprovementProposal":
        """Return an immutable copy with updated lifecycle status and audit metadata."""
        updated_reasons = (
            self.rejection_reasons
            if rejection_reasons is None
            else tuple(rejection_reasons)
        )
        updated_fingerprints = (
            self.validation_fingerprints
            if validation_fingerprints is None
            else tuple(validation_fingerprints)
        )
        return replace(
            self,
            status=new_status,
            rejection_reasons=updated_reasons,
            validation_fingerprints=updated_fingerprints,
        )

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CandidateComparisonMetrics:
    """Quantitative performance and risk profile under transaction costs."""

    net_pnl: float
    expectancy: float
    max_drawdown: float
    trade_count: int
    win_rate: float
    profit_factor: float
    regime_breakdown: Mapping[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in ("net_pnl", "expectancy", "max_drawdown", "win_rate", "profit_factor"):
            val = getattr(self, name)
            if not isinstance(val, (int, float)) or not isfinite(float(val)):
                raise ValueError(f"{name} must be finite")
        if self.trade_count < 0:
            raise ValueError("trade_count must not be negative")


@dataclass(frozen=True, slots=True)
class CandidateComparisonReport:
    """Immutable report comparing candidate against frozen baseline."""

    candidate_id: str
    baseline_fingerprint: str
    candidate_fingerprint: str
    baseline_metrics: CandidateComparisonMetrics
    candidate_metrics: CandidateComparisonMetrics
    leakage_passed: bool
    oos_passed: bool
    walk_forward_passed: bool
    sample_size_passed: bool
    decision: CandidateStatus
    rejection_reasons: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    created_at: str = ""
    stage_results: Mapping[str, StageValidationResult] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.candidate_id.strip():
            raise ValueError("candidate_id must not be empty")

    @property
    def passed(self) -> bool:
        return self.decision in (CandidateStatus.ELIGIBLE_FOR_REVIEW, CandidateStatus.PROMOTION_REVIEW)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "baseline_fingerprint": self.baseline_fingerprint,
            "candidate_fingerprint": self.candidate_fingerprint,
            "baseline_metrics": {
                "net_pnl": self.baseline_metrics.net_pnl,
                "expectancy": self.baseline_metrics.expectancy,
                "max_drawdown": self.baseline_metrics.max_drawdown,
                "trade_count": self.baseline_metrics.trade_count,
                "win_rate": self.baseline_metrics.win_rate,
                "profit_factor": self.baseline_metrics.profit_factor,
                "regime_breakdown": dict(self.baseline_metrics.regime_breakdown),
            },
            "candidate_metrics": {
                "net_pnl": self.candidate_metrics.net_pnl,
                "expectancy": self.candidate_metrics.expectancy,
                "max_drawdown": self.candidate_metrics.max_drawdown,
                "trade_count": self.candidate_metrics.trade_count,
                "win_rate": self.candidate_metrics.win_rate,
                "profit_factor": self.candidate_metrics.profit_factor,
                "regime_breakdown": dict(self.candidate_metrics.regime_breakdown),
            },
            "leakage_passed": self.leakage_passed,
            "oos_passed": self.oos_passed,
            "walk_forward_passed": self.walk_forward_passed,
            "sample_size_passed": self.sample_size_passed,
            "decision": self.decision.value,
            "rejection_reasons": list(self.rejection_reasons),
            "limitations": list(self.limitations),
            "created_at": self.created_at,
            "stage_results": {k: v.to_dict() for k, v in self.stage_results.items()},
        }

    @property
    def fingerprint(self) -> str:
        """Authoritative canonical SHA-256 fingerprint covering all decision-relevant fields."""
        def _canonical_metrics(m: CandidateComparisonMetrics) -> dict[str, Any]:
            return {
                "expectancy": float(m.expectancy),
                "max_drawdown": float(m.max_drawdown),
                "net_pnl": float(m.net_pnl),
                "profit_factor": float(m.profit_factor),
                "regime_breakdown": {str(k): float(v) for k, v in sorted(m.regime_breakdown.items())},
                "trade_count": int(m.trade_count),
                "win_rate": float(m.win_rate),
            }

        canonical = json.dumps(
            {
                "baseline_fingerprint": self.baseline_fingerprint,
                "baseline_metrics": _canonical_metrics(self.baseline_metrics),
                "candidate_fingerprint": self.candidate_fingerprint,
                "candidate_id": self.candidate_id,
                "candidate_metrics": _canonical_metrics(self.candidate_metrics),
                "decision": self.decision.value,
                "leakage_passed": bool(self.leakage_passed),
                "limitations": sorted(self.limitations),
                "oos_passed": bool(self.oos_passed),
                "rejection_reasons": sorted(self.rejection_reasons),
                "sample_size_passed": bool(self.sample_size_passed),
                "schema_version": "v2",
                "walk_forward_passed": bool(self.walk_forward_passed),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @property
    def legacy_v1_fingerprint(self) -> str:
        """Legacy v1 fingerprint calculation for audit and migration inspection."""
        canonical = json.dumps(
            {
                "candidate_id": self.candidate_id,
                "baseline_fingerprint": self.baseline_fingerprint,
                "candidate_fingerprint": self.candidate_fingerprint,
                "baseline_net_pnl": self.baseline_metrics.net_pnl,
                "candidate_net_pnl": self.candidate_metrics.net_pnl,
                "baseline_max_drawdown": self.baseline_metrics.max_drawdown,
                "candidate_max_drawdown": self.candidate_metrics.max_drawdown,
                "leakage_passed": self.leakage_passed,
                "oos_passed": self.oos_passed,
                "walk_forward_passed": self.walk_forward_passed,
                "sample_size_passed": self.sample_size_passed,
                "decision": self.decision.value,
                "rejection_reasons": list(self.rejection_reasons),
                "limitations": list(self.limitations),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CandidateEvaluationSpec:
    """Evaluation boundaries and thresholds for Phase 19 comparison."""

    minimum_trades: int = 10
    max_drawdown_limit: float = 0.25
    max_drawdown_degradation_tolerance: float = 0.05
    min_win_rate: float = 0.40
    cost_per_trade: float = 0.0005
    min_walk_forward_positive_fraction: float = 0.50


@dataclass(frozen=True, slots=True)
class CandidateValidation:
    """Validation result; validation does not promote or deploy a candidate."""

    accepted: bool
    candidate_fingerprint: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CandidateExperimentBinding:
    """Immutable proof that a candidate is bound to one frozen experiment."""

    candidate_fingerprint: str
    experiment_definition_fingerprint: str
    baseline_strategy_fingerprint: str
    parameter_changes: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        for name in (
            "candidate_fingerprint",
            "experiment_definition_fingerprint",
            "baseline_strategy_fingerprint",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
            if len(value) != 64 or any(character not in "0123456789abcdef" for character in value):
                raise ValueError(f"{name} must be a SHA-256 hex digest")

        if not self.parameter_changes:
            raise ValueError("parameter_changes must not be empty")

        keys = tuple(key for key, _ in self.parameter_changes)
        if len(keys) != len(set(keys)):
            raise ValueError("parameter_changes keys must be unique")
        if any(key not in ALLOWED_CHANGE_FIELDS for key in keys):
            raise ValueError("parameter_changes contains a forbidden field")

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(
            {
                "candidate_fingerprint": self.candidate_fingerprint,
                "experiment_definition_fingerprint": self.experiment_definition_fingerprint,
                "baseline_strategy_fingerprint": self.baseline_strategy_fingerprint,
                "parameter_changes": list(self.parameter_changes),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class CandidateExperimentExecution:
    """Immutable candidate binding paired with the existing experiment result."""

    binding: CandidateExperimentBinding
    execution: "ExperimentExecution"

    def __post_init__(self) -> None:
        from experiments.runner import ExperimentExecution

        if not isinstance(self.execution, ExperimentExecution):
            raise TypeError("execution must be an ExperimentExecution")
        if self.binding.experiment_definition_fingerprint != self.execution.definition.fingerprint():
            raise ValueError("binding does not match executed experiment definition")

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(
            {
                "binding": self.binding.fingerprint,
                "execution_record": self.execution.record.fingerprint,
                "experiment_definition": self.execution.definition.fingerprint(),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ============================================================================
# Phase 20: Promotion Governance & Champion/Challenger Contracts
# ============================================================================


class PromotionDecisionState(str, Enum):
    """Lifecycle states produced by the deterministic PromotionGate."""

    BLOCKED = "BLOCKED"
    REJECTED = "REJECTED"
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED_FOR_CONTROLLED_RELEASE = "APPROVED_FOR_CONTROLLED_RELEASE"
    RELEASED = "RELEASED"
    ROLLED_BACK = "ROLLED_BACK"


class HumanApprovalRole(str, Enum):
    """Governance roles required for candidate promotion."""

    LEAD_RESEARCHER = "LEAD_RESEARCHER"
    RISK_OFFICER = "RISK_OFFICER"
    SYSTEM_OPERATOR = "SYSTEM_OPERATOR"


@dataclass(frozen=True, slots=True)
class HumanApproval:
    """Explicit, attributable human sign-off bound to exact candidate evidence."""

    approval_id: str
    reviewer_id: str
    reviewer_role: str
    candidate_id: str
    candidate_fingerprint: str
    evaluation_fingerprint: str
    release_intent: str
    approved_at: str
    notes: str = ""
    signature: str = ""
    session_token: str | None = None

    def __post_init__(self) -> None:
        for name in (
            "approval_id",
            "reviewer_id",
            "reviewer_role",
            "candidate_id",
            "candidate_fingerprint",
            "evaluation_fingerprint",
            "release_intent",
            "approved_at",
        ):
            val = getattr(self, name)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{name} must be a non-empty string")

        if self.session_token is not None:
            if not isinstance(self.session_token, str) or not self.session_token.strip():
                raise ValueError("session_token must be a non-empty string when provided")

        for name in ("candidate_fingerprint", "evaluation_fingerprint"):
            val = getattr(self, name)
            if len(val) != 64 or any(c not in "0123456789abcdef" for c in val):
                raise ValueError(f"{name} must be a valid lowercase SHA-256 hex digest")

        # Verify timezone-aware ISO-8601
        from datetime import datetime
        try:
            dt = datetime.fromisoformat(self.approved_at)
            if dt.tzinfo is None or dt.utcoffset() is None:
                raise ValueError("approved_at must be timezone-aware ISO-8601")
        except Exception as exc:
            raise ValueError(f"invalid approved_at timestamp: {exc}") from exc

        if not self.signature:
            object.__setattr__(
                self,
                "signature",
                self.compute_signature(),
            )
        else:
            if len(self.signature) != 64 or any(c not in "0123456789abcdef" for c in self.signature):
                raise ValueError("signature must be a valid lowercase SHA-256 hex digest")
            if self.signature != self.compute_signature():
                raise ValueError("signature does not match canonical approval payload")

    def compute_signature(self) -> str:
        """Compute deterministic SHA-256 digest over canonical approval payload."""
        sig_payload = json.dumps(
            {
                "approval_id": self.approval_id,
                "reviewer_id": self.reviewer_id,
                "reviewer_role": self.reviewer_role,
                "candidate_id": self.candidate_id,
                "candidate_fingerprint": self.candidate_fingerprint,
                "evaluation_fingerprint": self.evaluation_fingerprint,
                "release_intent": self.release_intent,
                "approved_at": self.approved_at,
                "notes": self.notes,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()

    def is_signature_valid(self) -> bool:
        """Verify whether the assigned signature matches the canonical payload digest."""
        if not self.signature or len(self.signature) != 64 or any(c not in "0123456789abcdef" for c in self.signature):
            return False
        return self.signature == self.compute_signature()

    def to_dict(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "reviewer_id": self.reviewer_id,
            "reviewer_role": self.reviewer_role,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "evaluation_fingerprint": self.evaluation_fingerprint,
            "release_intent": self.release_intent,
            "approved_at": self.approved_at,
            "notes": self.notes,
            "signature": self.signature,
        }


@dataclass(frozen=True, slots=True)
class PromotionPolicy:
    """Configurable promotion governance policy with fail-closed defaults."""

    gate_policy_version: str = "promo_policy_v20.0"
    required_roles: tuple[str, ...] = ("LEAD_RESEARCHER", "RISK_OFFICER")
    min_distinct_reviewers: int = 2
    max_approval_age_hours: float = 24.0
    max_paper_drawdown_limit: float = 0.25
    max_drawdown_degradation_tolerance: float = 0.05
    allow_single_reviewer: bool = False
    require_lineage_verification: bool = False
    require_research_corpus: bool = False
    require_experiment_artifact: bool = False
    require_hypothesis: bool = False
    require_authenticated_sessions: bool = False
    require_persisted_evaluation: bool = False
    max_evaluation_age_days: float | None = None
    max_clock_skew_seconds: float = 300.0

    def __post_init__(self) -> None:
        if not self.gate_policy_version.strip():
            raise ValueError("gate_policy_version must not be empty")
        if not self.required_roles:
            raise ValueError("required_roles must not be empty")
        if self.min_distinct_reviewers < 1:
            raise ValueError("min_distinct_reviewers must be at least 1")
        if not self.allow_single_reviewer and self.min_distinct_reviewers < 2:
            raise ValueError("dual authorization requires min_distinct_reviewers >= 2")
        if self.max_approval_age_hours <= 0:
            raise ValueError("max_approval_age_hours must be positive")
        if self.max_evaluation_age_days is not None:
            if not isinstance(self.max_evaluation_age_days, (int, float)) or not isfinite(self.max_evaluation_age_days):
                raise ValueError("max_evaluation_age_days must be a finite number")
            if self.max_evaluation_age_days < 0:
                raise ValueError("max_evaluation_age_days must be non-negative")
        if not isinstance(self.max_clock_skew_seconds, (int, float)) or not isfinite(self.max_clock_skew_seconds):
            raise ValueError("max_clock_skew_seconds must be a finite number")
        if self.max_clock_skew_seconds < 0:
            raise ValueError("max_clock_skew_seconds must be non-negative")

    def as_dict(self) -> dict[str, Any]:
        """Convert policy configuration to serializable dictionary."""
        from dataclasses import asdict
        return asdict(self)


def create_production_promotion_policy(
    *,
    max_evaluation_age_days: float = 30.0,
    max_clock_skew_seconds: float = 300.0,
    max_approval_age_hours: float = 24.0,
    require_persisted_evaluation: bool = True,
    require_authenticated_sessions: bool = True,
    require_lineage_verification: bool = True,
    require_research_corpus: bool = False,
    require_experiment_artifact: bool = False,
    require_hypothesis: bool = False,
    gate_policy_version: str = "promo_policy_v20.0_production",
    **kwargs: Any,
) -> PromotionPolicy:
    """Factory creating an immutable PromotionPolicy preconfigured for strict production governance."""
    return PromotionPolicy(
        gate_policy_version=gate_policy_version,
        required_roles=("LEAD_RESEARCHER", "RISK_OFFICER"),
        min_distinct_reviewers=2,
        max_approval_age_hours=max_approval_age_hours,
        allow_single_reviewer=False,
        require_lineage_verification=require_lineage_verification,
        require_research_corpus=require_research_corpus,
        require_experiment_artifact=require_experiment_artifact,
        require_hypothesis=require_hypothesis,
        require_authenticated_sessions=require_authenticated_sessions,
        require_persisted_evaluation=require_persisted_evaluation,
        max_evaluation_age_days=max_evaluation_age_days,
        max_clock_skew_seconds=max_clock_skew_seconds,
        **kwargs,
    )


def create_research_promotion_policy(
    *,
    gate_policy_version: str = "promo_policy_v20.0_research",
    **kwargs: Any,
) -> PromotionPolicy:
    """Factory creating a PromotionPolicy configured for historical research and backtest replay."""
    return PromotionPolicy(
        gate_policy_version=gate_policy_version,
        max_evaluation_age_days=None,
        require_persisted_evaluation=False,
        require_authenticated_sessions=False,
        **kwargs,
    )


PRODUCTION_PROMOTION_POLICY = create_production_promotion_policy()
RESEARCH_PROMOTION_POLICY = create_research_promotion_policy()


@dataclass(frozen=True, slots=True)
class PromotionDecisionRecord:
    """Immutable audit record created by PromotionGate."""

    decision_id: str
    candidate_id: str
    proposed_champion_version: str
    baseline_version: str
    baseline_fingerprint: str
    candidate_fingerprint: str
    evaluation_fingerprint: str
    decision_state: PromotionDecisionState
    validation_outcomes: Mapping[str, bool]
    blocking_reasons: tuple[str, ...] = ()
    required_approval_roles: tuple[str, ...] = ()
    approvals: tuple[HumanApproval, ...] = ()
    gate_policy_version: str = "promo_policy_v20.0"
    audit_evidence_references: tuple[str, ...] = ()
    created_at: str = ""
    decided_by: str = "PromotionGate"

    def __post_init__(self) -> None:
        for name in (
            "decision_id",
            "candidate_id",
            "proposed_champion_version",
            "baseline_version",
            "baseline_fingerprint",
            "candidate_fingerprint",
            "evaluation_fingerprint",
            "created_at",
            "decided_by",
        ):
            val = getattr(self, name)
            if not isinstance(val, str) or not val.strip():
                raise ValueError(f"{name} must be a non-empty string")

        if self.proposed_champion_version == self.baseline_version:
            raise ValueError("proposed_champion_version must differ from baseline_version")

        for name in ("baseline_fingerprint", "candidate_fingerprint", "evaluation_fingerprint"):
            val = getattr(self, name)
            if len(val) != 64 or any(c not in "0123456789abcdef" for c in val):
                raise ValueError(f"{name} must be a SHA-256 hex digest")

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "candidate_id": self.candidate_id,
            "proposed_champion_version": self.proposed_champion_version,
            "baseline_version": self.baseline_version,
            "baseline_fingerprint": self.baseline_fingerprint,
            "candidate_fingerprint": self.candidate_fingerprint,
            "evaluation_fingerprint": self.evaluation_fingerprint,
            "decision_state": self.decision_state.value,
            "validation_outcomes": dict(self.validation_outcomes),
            "blocking_reasons": list(self.blocking_reasons),
            "required_approval_roles": list(self.required_approval_roles),
            "approvals": [a.to_dict() for a in self.approvals],
            "gate_policy_version": self.gate_policy_version,
            "audit_evidence_references": list(self.audit_evidence_references),
            "created_at": self.created_at,
            "decided_by": self.decided_by,
        }

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ChampionRecord:
    """Immutable entry in the versioned champion lineage journal."""

    champion_id: str
    champion_version: str
    parent_lineage: str | None = None
    candidate_id: str | None = None
    candidate_fingerprint: str | None = None
    promotion_decision_id: str | None = None
    promotion_decision_fingerprint: str | None = None
    release_status: str = "ACTIVE"
    strategy_config_fingerprint: str = ""
    parameter_changes: tuple[tuple[str, str], ...] = ()
    regression_evidence: tuple[str, ...] = ()
    rollback_target: str | None = None
    rollback_reason: str | None = None
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.champion_id.strip():
            raise ValueError("champion_id must not be empty")
        if not self.champion_version.strip():
            raise ValueError("champion_version must not be empty")
        if self.parent_lineage == self.champion_version:
            raise ValueError("parent_lineage must differ from champion_version")
        if self.rollback_target == self.champion_version:
            raise ValueError("rollback_target must differ from champion_version")

    def to_dict(self) -> dict[str, Any]:
        return {
            "champion_id": self.champion_id,
            "champion_version": self.champion_version,
            "parent_lineage": self.parent_lineage,
            "candidate_id": self.candidate_id,
            "candidate_fingerprint": self.candidate_fingerprint,
            "promotion_decision_id": self.promotion_decision_id,
            "promotion_decision_fingerprint": self.promotion_decision_fingerprint,
            "release_status": self.release_status,
            "strategy_config_fingerprint": self.strategy_config_fingerprint,
            "parameter_changes": {k: v for k, v in self.parameter_changes},
            "regression_evidence": list(self.regression_evidence),
            "rollback_target": self.rollback_target,
            "rollback_reason": self.rollback_reason,
            "created_at": self.created_at,
        }

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ReleaseHealthMetrics:
    """Observed runtime metrics from controlled paper release."""

    candidate_id: str
    champion_version: str
    paper_trade_count: int
    paper_net_pnl: float
    paper_max_drawdown: float
    paper_win_rate: float
    drawdown_degradation: float
    regression_detected: bool
    regression_reasons: tuple[str, ...] = ()
