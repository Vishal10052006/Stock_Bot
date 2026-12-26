"""Contracts and schemas for Sustained Controlled Observation & Reliability Qualification.

Authoritative data models for:
- 15-dimension session qualification records
- Append-only session evidence ledger
- Operational incident management
- Sustained cross-session reliability metrics with Wilson confidence intervals
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence


class SessionQualificationStatus(str, Enum):
    """Qualification decision for an individual observation session."""

    PENDING = "PENDING"
    RUNNING = "RUNNING"
    QUALIFIED = "QUALIFIED"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    INCOMPLETE = "INCOMPLETE"
    PENDING_EXECUTION = "PENDING_EXECUTION"  # Backward compatibility alias for PENDING

    @property
    def is_evaluated(self) -> bool:
        """Whether this session counts as an attempted/evaluated observation."""
        return self not in (
            SessionQualificationStatus.PENDING,
            SessionQualificationStatus.PENDING_EXECUTION,
            SessionQualificationStatus.RUNNING,
        )

    @property
    def is_in_flight_or_pending(self) -> bool:
        """Whether this session is scheduled, pending, or actively running."""
        return self in (
            SessionQualificationStatus.PENDING,
            SessionQualificationStatus.PENDING_EXECUTION,
            SessionQualificationStatus.RUNNING,
        )


class IncidentStatus(str, Enum):
    """Operational incident status supporting canonical 5-stage lifecycle and legacy aliases."""

    OPEN = "OPEN"
    INVESTIGATING = "INVESTIGATING"
    AWAITING_OPERATOR_ACTION = "AWAITING_OPERATOR_ACTION"
    REMEDIATION_VERIFIED = "REMEDIATION_VERIFIED"
    CLOSED = "CLOSED"

    # Backward compatibility aliases
    ACTIVE = "ACTIVE"        # maps to OPEN
    BLOCKED = "BLOCKED"      # maps to AWAITING_OPERATOR_ACTION
    RESOLVED = "RESOLVED"    # maps to CLOSED


@dataclass(frozen=True, slots=True)
class OperationalIncident:
    """Immutable record for an operational incident encountered during observation."""

    incident_id: str
    session_id: str
    first_occurrence: str
    recovery_timestamp: str | None
    affected_symbols: tuple[str, ...]
    affected_components: tuple[str, ...]
    root_cause: str
    impact_on_qualification: str
    remediation: str
    recurrence_verification: str
    status: IncidentStatus

    def as_dict(self) -> dict[str, Any]:
        return {
            "incident_id": self.incident_id,
            "session_id": self.session_id,
            "first_occurrence": self.first_occurrence,
            "recovery_timestamp": self.recovery_timestamp,
            "affected_symbols": list(self.affected_symbols),
            "affected_components": list(self.affected_components),
            "root_cause": self.root_cause,
            "impact_on_qualification": self.impact_on_qualification,
            "remediation": self.remediation,
            "recurrence_verification": self.recurrence_verification,
            "status": self.status.value,
        }


@dataclass(frozen=True, slots=True)
class SessionEvidenceRecord:
    """Complete 15-dimension audit record for one genuine NSE observation session."""

    session_id: str
    session_date: str  # YYYY-MM-DD
    git_commit: str
    git_branch: str
    config_version: str
    model_version: str
    feed_provenance: str
    preflight_passed: bool
    preflight_blockers: tuple[str, ...]
    risk_context_passed: bool
    risk_context_error: str | None
    feed_continuity_passed: bool
    timestamp_integrity_passed: bool
    expected_bars: int
    received_bars: int
    data_completeness_pct: float
    symbol_freshness: dict[str, Any]
    pipeline_processing_failures: int
    prediction_decisions_count: int
    strategy_decisions_count: int
    risk_approvals_count: int
    risk_rejections_count: int
    paper_lifecycle_events_count: int
    portfolio_reconciliation_status: str
    cash_discrepancy: float
    circuit_breaker_state: str
    monitoring_incidents_count: int
    restart_incidents_count: int
    operational_incidents: tuple[str, ...]
    qualification_status: SessionQualificationStatus
    qualification_reason: str
    evidence_artifacts: dict[str, str]  # Path -> SHA-256
    feed_outages_count: int = 0
    feed_disconnects_count: int = 0
    latest_heartbeat_timestamp: str | None = None
    evaluated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "session_date": self.session_date,
            "git_commit": self.git_commit,
            "git_branch": self.git_branch,
            "config_version": self.config_version,
            "model_version": self.model_version,
            "feed_provenance": self.feed_provenance,
            "preflight_passed": self.preflight_passed,
            "preflight_blockers": list(self.preflight_blockers),
            "risk_context_passed": self.risk_context_passed,
            "risk_context_error": self.risk_context_error,
            "feed_continuity_passed": self.feed_continuity_passed,
            "feed_outages_count": self.feed_outages_count,
            "feed_disconnects_count": self.feed_disconnects_count,
            "latest_heartbeat_timestamp": self.latest_heartbeat_timestamp,
            "timestamp_integrity_passed": self.timestamp_integrity_passed,
            "expected_bars": self.expected_bars,
            "received_bars": self.received_bars,
            "data_completeness_pct": round(self.data_completeness_pct, 2),
            "symbol_freshness": dict(self.symbol_freshness),
            "pipeline_processing_failures": self.pipeline_processing_failures,
            "prediction_decisions_count": self.prediction_decisions_count,
            "strategy_decisions_count": self.strategy_decisions_count,
            "risk_approvals_count": self.risk_approvals_count,
            "risk_rejections_count": self.risk_rejections_count,
            "paper_lifecycle_events_count": self.paper_lifecycle_events_count,
            "portfolio_reconciliation_status": self.portfolio_reconciliation_status,
            "cash_discrepancy": round(self.cash_discrepancy, 4),
            "circuit_breaker_state": self.circuit_breaker_state,
            "monitoring_incidents_count": self.monitoring_incidents_count,
            "restart_incidents_count": self.restart_incidents_count,
            "operational_incidents": list(self.operational_incidents),
            "qualification_status": self.qualification_status.value,
            "qualification_reason": self.qualification_reason,
            "evidence_artifacts": dict(self.evidence_artifacts),
            "evaluated_at": self.evaluated_at,
        }


@dataclass(frozen=True, slots=True)
class SustainedReliabilityMetric:
    """Quantitative metric tracking cross-session reliability with explicit denominators."""

    metric_name: str
    category: str
    numerator: float | None
    denominator: float | None
    actual_value: float | None
    threshold: float | None
    status: str  # "PASS", "FAIL", "INSUFFICIENT_SAMPLE", "UNDEFINED"
    confidence_lower_95: float | None
    confidence_upper_95: float | None
    observation_window: str
    evidence_source: str
    notes: str = ""

    def as_dict(self) -> dict[str, Any]:
        ci_dict = None
        if self.confidence_lower_95 is not None and self.confidence_upper_95 is not None:
            ci_dict = {
                "lower": round(self.confidence_lower_95, 2),
                "upper": round(self.confidence_upper_95, 2),
            }
        return {
            "metric_name": self.metric_name,
            "category": self.category,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "actual_value": round(self.actual_value, 2) if self.actual_value is not None else None,
            "threshold": round(self.threshold, 2) if self.threshold is not None else None,
            "status": self.status,
            "confidence_interval_95": ci_dict,
            "observation_window": self.observation_window,
            "evidence_source": self.evidence_source,
            "notes": self.notes,
        }


@dataclass(frozen=True, slots=True)
class SustainedObservationSummary:
    """Executive cross-session summary across all attempted controlled observation runs."""

    summary_id: str
    total_attempted_sessions: int
    total_qualified_sessions: int
    total_blocked_sessions: int
    total_failed_sessions: int
    qualification_rate_pct: float
    sustained_qualification_achieved: bool
    minimum_sessions_required: int
    remaining_sessions_required: int
    overall_status: str  # "PASS", "CONDITIONAL PASS", "BLOCKED", "FAIL"
    metrics: dict[str, SustainedReliabilityMetric]
    incidents: tuple[OperationalIncident, ...]
    session_ids: tuple[str, ...]
    total_incomplete_sessions: int = 0
    total_pending_sessions: int = 0
    total_running_sessions: int = 0
    total_recorded_sessions: int = 0
    current_consecutive_streak: int = 0
    longest_consecutive_streak: int = 0
    evaluated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        return {
            "summary_id": self.summary_id,
            "total_attempted_sessions": self.total_attempted_sessions,
            "total_qualified_sessions": self.total_qualified_sessions,
            "total_blocked_sessions": self.total_blocked_sessions,
            "total_failed_sessions": self.total_failed_sessions,
            "total_incomplete_sessions": self.total_incomplete_sessions,
            "total_pending_sessions": self.total_pending_sessions,
            "total_running_sessions": self.total_running_sessions,
            "total_recorded_sessions": self.total_recorded_sessions if self.total_recorded_sessions > 0 else (self.total_attempted_sessions + self.total_pending_sessions + self.total_running_sessions),
            "current_consecutive_streak": self.current_consecutive_streak,
            "longest_consecutive_streak": self.longest_consecutive_streak,
            "qualification_rate_pct": round(self.qualification_rate_pct, 2),
            "sustained_qualification_achieved": self.sustained_qualification_achieved,
            "minimum_sessions_required": self.minimum_sessions_required,
            "remaining_sessions_required": self.remaining_sessions_required,
            "overall_status": self.overall_status,
            "metrics": {k: v.as_dict() for k, v in self.metrics.items()},
            "incidents": [inc.as_dict() for inc in self.incidents],
            "session_ids": list(self.session_ids),
            "evaluated_at": self.evaluated_at,
        }

