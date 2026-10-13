"""Canonical News Risk Gate contracts and reason codes.

References:
- TRADING_SPECIFICATION.md
- Module M3 — NEWS_RISK_GATE
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
from typing import Any, Mapping


def _require_aware(dt: datetime, name: str) -> datetime:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class NewsRiskGateStatus(str, Enum):
    """Explicit deterministic gate outcome."""

    CLEAR = "CLEAR"        # Sufficient, fresh coverage; no qualifying adverse news condition found.
    WARN = "WARN"          # Relevant risk exists; candidate held for review or noted, not hard blocked.
    BLOCK = "BLOCK"        # Explicit policy hard-block; candidate prohibited from execution.
    UNKNOWN = "UNKNOWN"    # Coverage missing, stale, ambiguous, or uninitialized; fails safe.
    ERROR = "ERROR"        # Evaluation failure or corrupted input; fails safe.


class NewsRiskLevel(str, Enum):
    """Severity classification of evaluated news risk."""

    NONE = "NONE"
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class DataFreshnessStatus(str, Enum):
    """Freshness status of evaluated news research."""

    FRESH = "FRESH"
    STALE = "STALE"
    MISSING = "MISSING"
    FUTURE_REJECTED = "FUTURE_REJECTED"


class CoverageStatus(str, Enum):
    """Coverage adequacy status for the candidate symbol."""

    FULL = "FULL"
    PARTIAL = "PARTIAL"
    UNAVAILABLE = "UNAVAILABLE"


class NewsRiskReasonCode(str, Enum):
    """Stable, machine-readable reason codes for news risk determinations."""

    # Clear
    NO_ADVERSE_EVENTS_CLEAR = "NO_ADVERSE_EVENTS_CLEAR"

    # Blocks
    REGULATORY_ENFORCEMENT_BLOCK = "REGULATORY_ENFORCEMENT_BLOCK"
    AUDITOR_RESIGNATION_BLOCK = "AUDITOR_RESIGNATION_BLOCK"
    INSOLVENCY_NCLT_BLOCK = "INSOLVENCY_NCLT_BLOCK"
    OPERATIONAL_DISRUPTION_BLOCK = "OPERATIONAL_DISRUPTION_BLOCK"
    EARNINGS_COLLAPSE_BLOCK = "EARNINGS_COLLAPSE_BLOCK"
    FRAUD_INVESTIGATION_BLOCK = "FRAUD_INVESTIGATION_BLOCK"
    PROMOTER_CRISIS_BLOCK = "PROMOTER_CRISIS_BLOCK"
    CRITICAL_RISK_SCORE_BLOCK = "CRITICAL_RISK_SCORE_BLOCK"

    # Warnings
    EARNINGS_DETERIORATION_WARN = "EARNINGS_DETERIORATION_WARN"
    MANAGEMENT_CHANGE_WARN = "MANAGEMENT_CHANGE_WARN"
    LITIGATION_DISPUTE_WARN = "LITIGATION_DISPUTE_WARN"
    ANALYST_DOWNGRADE_WARN = "ANALYST_DOWNGRADE_WARN"
    UNCONFIRMED_RUMOR_WARN = "UNCONFIRMED_RUMOR_WARN"
    CONFLICTING_SOURCES_WARN = "CONFLICTING_SOURCES_WARN"
    TAX_DEMAND_WARN = "TAX_DEMAND_WARN"
    MARGIN_COMPRESSION_WARN = "MARGIN_COMPRESSION_WARN"
    HIGH_SEVERITY_EVENT_WARN = "HIGH_SEVERITY_EVENT_WARN"
    SECTOR_CONTAGION_WARN = "SECTOR_CONTAGION_WARN"
    MACRO_HEADWIND_WARN = "MACRO_HEADWIND_WARN"
    COMMODITY_PRICE_SHOCK_WARN = "COMMODITY_PRICE_SHOCK_WARN"

    # Unknown / Incomplete / Fail-safe
    RESEARCH_DATA_STALE_UNKNOWN = "RESEARCH_DATA_STALE_UNKNOWN"
    RESEARCH_DATA_MISSING_UNKNOWN = "RESEARCH_DATA_MISSING_UNKNOWN"
    RESEARCH_DATA_FUTURE_REJECTED = "RESEARCH_DATA_FUTURE_REJECTED"
    RESEARCH_PROVIDER_FAILURE = "RESEARCH_PROVIDER_FAILURE"
    SYMBOL_COVERAGE_UNAVAILABLE = "SYMBOL_COVERAGE_UNAVAILABLE"
    EVALUATION_ERROR = "EVALUATION_ERROR"


@dataclass(frozen=True, slots=True)
class NewsRiskAssessment:
    """Canonical, auditable news risk evaluation for a proposed trading candidate."""

    assessment_id: str
    symbol: str
    decision_time: datetime
    assessment_available_at: datetime
    gate_status: NewsRiskGateStatus
    risk_level: NewsRiskLevel
    risk_score: float
    reason_codes: tuple[str, ...]
    event_ids: tuple[str, ...]
    source_document_ids: tuple[str, ...]
    data_freshness: str
    coverage_status: str
    uncertainty_flags: tuple[str, ...]
    evaluated_at: datetime
    policy_version: str
    explanation: str
    attributes: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")

        # Normalize and validate timestamps
        dec_utc = _require_aware(self.decision_time, "decision_time")
        avail_utc = _require_aware(self.assessment_available_at, "assessment_available_at")
        eval_utc = _require_aware(self.evaluated_at, "evaluated_at")

        # Assessment cannot become available before the decision cutoff it evaluates
        if avail_utc < dec_utc:
            raise ValueError("assessment_available_at cannot precede decision_time")

        if not 0.0 <= self.risk_score <= 1.0:
            raise ValueError("risk_score must be bounded in [0.0, 1.0]")

        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "decision_time", dec_utc)
        object.__setattr__(self, "assessment_available_at", avail_utc)
        object.__setattr__(self, "evaluated_at", eval_utc)

    @property
    def is_actionable(self) -> bool:
        """Whether candidate is permitted to proceed towards execution (CLEAR or WARN)."""
        return self.gate_status in {NewsRiskGateStatus.CLEAR, NewsRiskGateStatus.WARN}

    @property
    def is_blocked(self) -> bool:
        """Whether candidate is explicitly prohibited from proceeding."""
        return self.gate_status is NewsRiskGateStatus.BLOCK

    @property
    def is_unknown(self) -> bool:
        """Whether research information is missing, stale, or errored."""
        return self.gate_status in {NewsRiskGateStatus.UNKNOWN, NewsRiskGateStatus.ERROR}

    def to_dict(self) -> dict[str, Any]:
        """Deterministic dictionary serialization."""
        payload = asdict(self)
        payload["gate_status"] = self.gate_status.value
        payload["risk_level"] = self.risk_level.value
        payload["decision_time"] = self.decision_time.isoformat()
        payload["assessment_available_at"] = self.assessment_available_at.isoformat()
        payload["evaluated_at"] = self.evaluated_at.isoformat()
        payload["reason_codes"] = list(self.reason_codes)
        payload["event_ids"] = list(self.event_ids)
        payload["source_document_ids"] = list(self.source_document_ids)
        payload["uncertainty_flags"] = list(self.uncertainty_flags)
        payload["attributes"] = dict(self.attributes)
        return payload

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> NewsRiskAssessment:
        """Deterministic deserialization."""
        return cls(
            assessment_id=str(data["assessment_id"]),
            symbol=str(data["symbol"]),
            decision_time=datetime.fromisoformat(str(data["decision_time"])),
            assessment_available_at=datetime.fromisoformat(str(data["assessment_available_at"])),
            gate_status=NewsRiskGateStatus(data["gate_status"]),
            risk_level=NewsRiskLevel(data["risk_level"]),
            risk_score=float(data["risk_score"]),
            reason_codes=tuple(str(rc) for rc in data.get("reason_codes", ())),
            event_ids=tuple(str(eid) for eid in data.get("event_ids", ())),
            source_document_ids=tuple(str(did) for did in data.get("source_document_ids", ())),
            data_freshness=str(data.get("data_freshness", DataFreshnessStatus.FRESH.value)),
            coverage_status=str(data.get("coverage_status", CoverageStatus.FULL.value)),
            uncertainty_flags=tuple(str(uf) for uf in data.get("uncertainty_flags", ())),
            evaluated_at=datetime.fromisoformat(str(data["evaluated_at"])),
            policy_version=str(data["policy_version"]),
            explanation=str(data["explanation"]),
            attributes=dict(data.get("attributes", {})),
        )


def compute_assessment_id(
    symbol: str,
    decision_time: datetime,
    policy_version: str,
    event_ids: tuple[str, ...],
) -> str:
    """Generate a deterministic, unique assessment ID based on inputs."""
    events_key = ",".join(sorted(event_ids))
    raw = f"{symbol.strip().upper()}:{decision_time.isoformat()}:{policy_version}:{events_key}"
    digest = sha256(raw.encode("utf-8")).hexdigest()[:20]
    return f"NRA-{symbol.strip().upper()}-{digest}"

