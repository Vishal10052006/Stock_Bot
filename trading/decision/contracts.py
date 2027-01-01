"""Canonical Decision Pipeline contracts for STOCK_BOT Module M4.

Defines the single authoritative Decision contract capturing the unified evaluation
of market data, research context, prediction, strategy, portfolio constraints,
pre-trade risk limits, and M3 NewsRiskGate.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
from typing import Any, Mapping, Sequence
import pandas as pd


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class DecisionStatus(str, Enum):
    """Explicit lifecycle status for a decision evaluation."""

    PROPOSED = "PROPOSED"                     # Candidate created but not fully evaluated
    BLOCKED = "BLOCKED"                       # A mandatory hard gate or risk limit failed
    REVIEW_REQUIRED = "REVIEW_REQUIRED"       # Evaluated but non-blocking risk/uncertainty requires operator review
    ELIGIBLE_FOR_REVIEW = "ELIGIBLE_FOR_REVIEW" # All mandatory gates passed; awaiting human operator authorization
    INVALID_INPUT = "INVALID_INPUT"           # Required input contracts failed structural validation
    DATA_UNAVAILABLE = "DATA_UNAVAILABLE"     # Required upstream data (market, account, prediction) is missing
    ERROR = "ERROR"                           # Unexpected evaluation or runtime failure; fails safe
    EXPIRED = "EXPIRED"                       # Candidate or supporting evidence exceeded its allowed validity window


class EligibilityStatus(str, Enum):
    """Actionable stage eligibility for the evaluated candidate."""

    NOT_ELIGIBLE = "NOT_ELIGIBLE"             # Candidate prohibited from progressing
    REVIEW_REQUIRED = "REVIEW_REQUIRED"       # Candidate held for mandatory manual operator inspection
    ELIGIBLE_FOR_REVIEW = "ELIGIBLE_FOR_REVIEW" # Candidate eligible for manual review and order confirmation


class DecisionGateName(str, Enum):
    """Canonical sequence of gate names in the decision pipeline."""

    MARKET_DATA_FRESHNESS = "MARKET_DATA_FRESHNESS"
    RESEARCH_CAUSALITY = "RESEARCH_CAUSALITY"
    NEWS_RISK_GATE = "NEWS_RISK_GATE"
    PREDICTION_VALIDITY = "PREDICTION_VALIDITY"
    STRATEGY_APPROVAL = "STRATEGY_APPROVAL"
    PORTFOLIO_CONSTRAINTS = "PORTFOLIO_CONSTRAINTS"
    RISK_LIMITS = "RISK_LIMITS"
    EXECUTION_SAFETY = "EXECUTION_SAFETY"


@dataclass(frozen=True, slots=True)
class GateResult:
    """Deterministic result of one individual gate evaluation."""

    gate_name: str
    passed: bool
    blocked: bool
    status: str
    reason: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "gate_name": self.gate_name,
            "passed": self.passed,
            "blocked": self.blocked,
            "status": self.status,
            "reason": self.reason,
            "details": dict(self.details),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> GateResult:
        return cls(
            gate_name=str(data["gate_name"]),
            passed=bool(data["passed"]),
            blocked=bool(data["blocked"]),
            status=str(data["status"]),
            reason=str(data["reason"]),
            details=dict(data.get("details", {})),
        )


def compute_decision_id(
    symbol: str,
    decision_time: datetime | pd.Timestamp,
    candidate_id: str,
    policy_version: str,
) -> str:
    """Generate a deterministic, unique decision ID based on inputs."""
    dec_utc = _require_aware(decision_time, "decision_time")
    norm_sym = symbol.strip().upper()
    norm_cid = candidate_id.strip()
    raw = f"{norm_sym}:{dec_utc.isoformat()}:{norm_cid}:{policy_version}"
    digest = sha256(raw.encode("utf-8")).hexdigest()[:20]
    return f"DEC-{norm_sym}-{digest}"


@dataclass(frozen=True, slots=True)
class CanonicalDecisionRecord:
    """Auditable, canonical decision record for one evaluated candidate."""

    decision_id: str
    candidate_id: str
    symbol: str
    decision_time: datetime
    decision_available_at: datetime
    evaluated_at: datetime
    decision_status: DecisionStatus
    eligibility_status: EligibilityStatus
    strategy_assessment: Mapping[str, Any]
    prediction_assessment: Mapping[str, Any]
    market_data_status: Mapping[str, Any]
    research_context_status: Mapping[str, Any]
    news_risk_assessment: Mapping[str, Any] | None
    portfolio_assessment: Mapping[str, Any]
    risk_assessment: Mapping[str, Any]
    gate_results: tuple[GateResult, ...]
    reason_codes: tuple[str, ...]
    evidence_references: Mapping[str, Any]
    policy_version: str
    warnings: tuple[str, ...]
    uncertainty_flags: tuple[str, ...]
    explanation: str
    audit_metadata: Mapping[str, Any] = field(default_factory=dict)
    manual_review_required: bool = True
    execution_locked: bool = True

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if not self.decision_id.strip():
            raise ValueError("decision_id must not be empty")
        if not self.candidate_id.strip():
            raise ValueError("candidate_id must not be empty")

        dec_utc = _require_aware(self.decision_time, "decision_time")
        avail_utc = _require_aware(self.decision_available_at, "decision_available_at")
        eval_utc = _require_aware(self.evaluated_at, "evaluated_at")

        if avail_utc < dec_utc:
            raise ValueError("decision_available_at cannot precede decision_time")

        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "decision_time", dec_utc)
        object.__setattr__(self, "decision_available_at", avail_utc)
        object.__setattr__(self, "evaluated_at", eval_utc)
        object.__setattr__(self, "manual_review_required", True)
        object.__setattr__(self, "execution_locked", True)

    @property
    def is_eligible_for_review(self) -> bool:
        """Whether candidate satisfies all gates and is waiting for manual review."""
        return (
            self.decision_status is DecisionStatus.ELIGIBLE_FOR_REVIEW
            and self.eligibility_status is EligibilityStatus.ELIGIBLE_FOR_REVIEW
        )

    @property
    def is_blocked(self) -> bool:
        """Whether candidate failed a mandatory hard gate or risk constraint."""
        return self.decision_status is DecisionStatus.BLOCKED

    @property
    def is_review_required(self) -> bool:
        """Whether candidate has non-blocking warnings requiring operator attention."""
        return self.decision_status is DecisionStatus.REVIEW_REQUIRED

    def to_dict(self) -> dict[str, Any]:
        """Deterministic dictionary serialization."""
        return {
            "decision_id": self.decision_id,
            "candidate_id": self.candidate_id,
            "symbol": self.symbol,
            "decision_time": self.decision_time.isoformat(),
            "decision_available_at": self.decision_available_at.isoformat(),
            "evaluated_at": self.evaluated_at.isoformat(),
            "decision_status": self.decision_status.value,
            "eligibility_status": self.eligibility_status.value,
            "strategy_assessment": dict(self.strategy_assessment),
            "prediction_assessment": dict(self.prediction_assessment),
            "market_data_status": dict(self.market_data_status),
            "research_context_status": dict(self.research_context_status),
            "news_risk_assessment": dict(self.news_risk_assessment) if self.news_risk_assessment is not None else None,
            "portfolio_assessment": dict(self.portfolio_assessment),
            "risk_assessment": dict(self.risk_assessment),
            "gate_results": [g.to_dict() for g in self.gate_results],
            "reason_codes": list(self.reason_codes),
            "evidence_references": dict(self.evidence_references),
            "policy_version": self.policy_version,
            "warnings": list(self.warnings),
            "uncertainty_flags": list(self.uncertainty_flags),
            "explanation": self.explanation,
            "audit_metadata": dict(self.audit_metadata),
            "manual_review_required": self.manual_review_required,
            "execution_locked": self.execution_locked,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> CanonicalDecisionRecord:
        """Deterministic deserialization."""
        gate_res = tuple(GateResult.from_dict(g) for g in data.get("gate_results", ()))
        nra = data.get("news_risk_assessment")
        return cls(
            decision_id=str(data["decision_id"]),
            candidate_id=str(data["candidate_id"]),
            symbol=str(data["symbol"]),
            decision_time=datetime.fromisoformat(str(data["decision_time"])),
            decision_available_at=datetime.fromisoformat(str(data["decision_available_at"])),
            evaluated_at=datetime.fromisoformat(str(data["evaluated_at"])),
            decision_status=DecisionStatus(str(data["decision_status"])),
            eligibility_status=EligibilityStatus(str(data["eligibility_status"])),
            strategy_assessment=dict(data.get("strategy_assessment", {})),
            prediction_assessment=dict(data.get("prediction_assessment", {})),
            market_data_status=dict(data.get("market_data_status", {})),
            research_context_status=dict(data.get("research_context_status", {})),
            news_risk_assessment=dict(nra) if nra is not None else None,
            portfolio_assessment=dict(data.get("portfolio_assessment", {})),
            risk_assessment=dict(data.get("risk_assessment", {})),
            gate_results=gate_res,
            reason_codes=tuple(str(r) for r in data.get("reason_codes", ())),
            evidence_references=dict(data.get("evidence_references", {})),
            policy_version=str(data.get("policy_version", "M4-DECISION-v1.0")),
            warnings=tuple(str(w) for w in data.get("warnings", ())),
            uncertainty_flags=tuple(str(u) for u in data.get("uncertainty_flags", ())),
            explanation=str(data.get("explanation", "")),
            audit_metadata=dict(data.get("audit_metadata", {})),
            manual_review_required=bool(data.get("manual_review_required", True)),
            execution_locked=bool(data.get("execution_locked", True)),
        )
