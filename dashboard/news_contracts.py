"""Canonical typed contracts for Module M6: News Monitoring & Dashboard.

Defines serializable, point-in-time safe models for dashboard observability,
news ingestion health, event intelligence, news-risk monitoring, decision review,
and replay validation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import html
from typing import Any, Generic, Sequence, TypeVar
from urllib.parse import urlparse
import pandas as pd


T = TypeVar("T")


def _require_aware_iso(dt: datetime | pd.Timestamp | str | None) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, str):
        if not dt.strip():
            return None
        parsed = pd.Timestamp(dt)
        if parsed.tzinfo is None:
            parsed = parsed.tz_localize("UTC")
        return parsed.tz_convert("UTC").isoformat()
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            dt = dt.tz_localize("UTC")
        return dt.tz_convert("UTC").isoformat()
    if dt.tzinfo is None or dt.utcoffset() is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def sanitize_text(text: str | None) -> str:
    """Escape text safely to prevent XSS injection from untrusted feed content."""
    if not text:
        return ""
    return html.escape(str(text).strip())


def sanitize_url(url: str | None) -> str | None:
    """Validate and sanitize URL scheme, preventing javascript: or data: injection."""
    if not url:
        return None
    cleaned = str(url).strip()
    try:
        parsed = urlparse(cleaned)
        if parsed.scheme.lower() in {"http", "https"}:
            return cleaned
    except Exception:
        pass
    return None


class ProviderStatus(str, Enum):
    HEALTHY = "HEALTHY"
    HEALTHY_WITH_NEW_CONTENT = "HEALTHY_WITH_NEW_CONTENT"
    HEALTHY_NO_NEW_CONTENT = "HEALTHY_NO_NEW_CONTENT"
    DEGRADED = "DEGRADED"
    STALE = "STALE"
    FAILED = "FAILED"
    UNAVAILABLE = "UNAVAILABLE"
    UNCONFIGURED = "UNCONFIGURED"
    NOT_VERIFIED = "NOT_VERIFIED"


class FreshnessCategory(str, Enum):
    LIVE = "LIVE"
    DELAYED = "DELAYED"
    STALE = "STALE"
    MISSING = "MISSING"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class ProviderHealthSummary:
    """Observability telemetry for a single news/research ingestion provider."""
    source_id: str
    provider_type: str
    status: ProviderStatus
    total_documents_ingested: int
    consecutive_failures: int
    last_success_timestamp: str | None = None
    last_attempt_timestamp: str | None = None
    last_checkpoint_timestamp: str | None = None
    last_error: str | None = None
    latency_ms: float | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "provider_type": self.provider_type,
            "status": self.status.value,
            "total_documents_ingested": self.total_documents_ingested,
            "consecutive_failures": self.consecutive_failures,
            "last_success_timestamp": self.last_success_timestamp,
            "last_attempt_timestamp": self.last_attempt_timestamp,
            "last_checkpoint_timestamp": self.last_checkpoint_timestamp,
            "last_error": sanitize_text(self.last_error) if self.last_error else None,
            "latency_ms": self.latency_ms,
            "details": self.details,
        }


@dataclass(frozen=True)
class NewsFeedItem:
    """Item for the unified dashboard news and event intelligence feed."""
    document_id: str
    title: str
    source_id: str
    published_at: str
    available_at: str
    observed_at: str
    symbols: tuple[str, ...] = ()
    entities: tuple[str, ...] = ()
    event_id: str | None = None
    event_type: str | None = None
    event_category: str | None = None
    event_subtype: str | None = None
    sentiment_score: float | None = None
    sentiment_label: str | None = None  # BULLISH, BEARISH, NEUTRAL, UNAVAILABLE
    importance: float | None = None
    novelty_score: float | None = None
    content_snippet: str | None = None
    source_url: str | None = None
    external_id: str | None = None
    quantities: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "document_id": self.document_id,
            "title": sanitize_text(self.title),
            "source_id": sanitize_text(self.source_id),
            "published_at": self.published_at,
            "available_at": self.available_at,
            "observed_at": self.observed_at,
            "symbols": list(self.symbols),
            "entities": list(self.entities),
            "event_id": self.event_id,
            "event_type": self.event_type,
            "event_category": self.event_category,
            "event_subtype": self.event_subtype,
            "sentiment_score": self.sentiment_score,
            "sentiment_label": self.sentiment_label or "UNAVAILABLE",
            "importance": self.importance,
            "novelty_score": self.novelty_score,
            "content_snippet": sanitize_text(self.content_snippet) if self.content_snippet else None,
            "source_url": sanitize_url(self.source_url),
            "external_id": sanitize_text(self.external_id) if self.external_id else None,
            "quantities": self.quantities,
        }


@dataclass(frozen=True)
class PerSymbolNewsRiskStatus:
    """Point-in-time M3 risk status and event intelligence summary for a symbol."""
    symbol: str
    gate_status: str  # CLEAR, WARN, BLOCK, UNKNOWN, ERROR
    risk_level: str   # NONE, LOW, MEDIUM, HIGH, CRITICAL
    risk_score: float
    reason_codes: tuple[str, ...]
    explanation: str
    data_freshness: str
    coverage_status: str
    as_of: str
    is_blocked: bool
    requires_manual_review: bool
    recent_events_count: int = 0
    latest_event_timestamp: str | None = None
    dominant_sentiment: str | None = None
    recent_events: tuple[dict[str, Any], ...] = ()
    latest_news_available_at: str | None = None
    news_context_age_seconds: float | None = None
    news_context_age_human: str | None = None
    entity_resolution_confidence: float = 0.95
    uncertainty_flags: tuple[str, ...] = ()
    sector_propagation_references: tuple[dict[str, Any], ...] = ()
    m4_final_decision: str | None = None
    m4_reasons: tuple[str, ...] = ()
    m4_decision_id: str | None = None
    decision_input_fingerprint: str | None = None
    last_successful_evaluation_timestamp: str | None = None
    news_context_state: str = "FRESH"

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "gate_status": self.gate_status,
            "risk_level": self.risk_level,
            "risk_score": self.risk_score,
            "reason_codes": list(self.reason_codes),
            "explanation": sanitize_text(self.explanation),
            "data_freshness": self.data_freshness,
            "coverage_status": self.coverage_status,
            "as_of": self.as_of,
            "is_blocked": self.is_blocked,
            "requires_manual_review": self.requires_manual_review,
            "recent_events_count": self.recent_events_count,
            "latest_event_timestamp": self.latest_event_timestamp,
            "dominant_sentiment": self.dominant_sentiment or "UNAVAILABLE",
            "recent_events": list(self.recent_events),
            "latest_news_available_at": self.latest_news_available_at,
            "news_context_age_seconds": self.news_context_age_seconds,
            "news_context_age_human": self.news_context_age_human or "—",
            "entity_resolution_confidence": self.entity_resolution_confidence,
            "uncertainty_flags": list(self.uncertainty_flags),
            "sector_propagation_references": list(self.sector_propagation_references),
            "m4_final_decision": self.m4_final_decision or "NO_DECISION_RECORD",
            "m4_reasons": list(self.m4_reasons),
            "m4_decision_id": self.m4_decision_id,
            "decision_input_fingerprint": self.decision_input_fingerprint,
            "last_successful_evaluation_timestamp": self.last_successful_evaluation_timestamp,
            "news_context_state": self.news_context_state,
        }


@dataclass(frozen=True)
class DecisionMonitorItem:
    """Detailed summary of an M4 canonical decision for operator inspection."""
    decision_id: str
    symbol: str
    candidate_id: str
    final_status: str  # APPROVED, BLOCKED, WAIT, DATA_UNAVAILABLE, MANUAL_REVIEW
    decision_time: str
    decision_available_at: str
    reconciler_action: str
    reconciliation_reason: str
    requires_manual_review: bool
    m3_news_risk_status: str | None = None
    m3_risk_reasons: tuple[str, ...] = ()
    stage_breakdown: dict[str, Any] = field(default_factory=dict)
    freshness_warnings: tuple[str, ...] = ()
    provenance: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_id": self.decision_id,
            "symbol": self.symbol,
            "candidate_id": self.candidate_id,
            "final_status": self.final_status,
            "decision_time": self.decision_time,
            "decision_available_at": self.decision_available_at,
            "reconciler_action": self.reconciler_action,
            "reconciliation_reason": sanitize_text(self.reconciliation_reason),
            "requires_manual_review": self.requires_manual_review,
            "m3_news_risk_status": self.m3_news_risk_status,
            "m3_risk_reasons": list(self.m3_risk_reasons),
            "stage_breakdown": self.stage_breakdown,
            "freshness_warnings": list(self.freshness_warnings),
            "provenance": self.provenance,
        }


@dataclass(frozen=True)
class ReplayRunSummary:
    """Historical replay and validation run summary for M5 observability."""
    replay_id: str
    status: str
    start_time: str
    end_time: str
    symbols: tuple[str, ...]
    total_steps: int
    approved_decisions: int
    blocked_decisions: int
    simulated_trades: int
    total_return_pct: float | None = None
    win_rate: float | None = None
    profit_factor: float | None = None
    sharpe_ratio: float | None = None
    max_drawdown_pct: float | None = None
    causality_violations_count: int = 0
    data_quality_issues_count: int = 0
    news_risk_gate_enabled: bool = True
    is_simulated: bool = True
    ablation_summary: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "replay_id": self.replay_id,
            "status": self.status,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "symbols": list(self.symbols),
            "total_steps": self.total_steps,
            "approved_decisions": self.approved_decisions,
            "blocked_decisions": self.blocked_decisions,
            "simulated_trades": self.simulated_trades,
            "total_return_pct": self.total_return_pct,
            "win_rate": self.win_rate,
            "profit_factor": self.profit_factor,
            "sharpe_ratio": self.sharpe_ratio,
            "max_drawdown_pct": self.max_drawdown_pct,
            "causality_violations_count": self.causality_violations_count,
            "data_quality_issues_count": self.data_quality_issues_count,
            "news_risk_gate_enabled": self.news_risk_gate_enabled,
            "is_simulated": True,
            "ablation_summary": self.ablation_summary,
        }


@dataclass(frozen=True)
class SubsystemDiagnostics:
    """Health diagnostic for a single pipeline subsystem."""
    subsystem_id: str
    name: str
    status: str  # HEALTHY, DEGRADED, STALE, UNAVAILABLE, ERROR
    freshness: str
    last_active_timestamp: str | None = None
    message: str | None = None
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "subsystem_id": self.subsystem_id,
            "name": self.name,
            "status": self.status,
            "freshness": self.freshness,
            "last_active_timestamp": self.last_active_timestamp,
            "message": sanitize_text(self.message) if self.message else None,
            "metrics": self.metrics,
        }


@dataclass(frozen=True)
class SystemDiagnostics:
    """System-wide health diagnostic matrix across M1–M5."""
    timestamp: str
    overall_status: str
    broker_status: str
    subsystems: dict[str, Any] = field(default_factory=dict)
    providers: tuple[dict[str, Any], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "overall_status": self.overall_status,
            "broker_status": self.broker_status,
            "subsystems": self.subsystems,
            "providers": list(self.providers),
        }


@dataclass(frozen=True)
class NewsMonitoringSummary:
    """Top-level aggregate telemetry for the M6 dashboard overview."""
    timestamp: str
    overall_health: str  # HEALTHY, DEGRADED, ERROR, UNAVAILABLE
    total_documents: int
    total_events: int
    total_decisions: int
    active_providers_count: int
    healthy_providers_count: int
    latest_ingestion_timestamp: str | None = None
    latest_event_timestamp: str | None = None
    latest_decision_timestamp: str | None = None
    news_risk_distribution: dict[str, int] = field(default_factory=dict)
    decision_outcomes_distribution: dict[str, int] = field(default_factory=dict)
    latest_replay_status: str | None = None
    broker_locked: bool = True
    broker_orders_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "overall_health": self.overall_health,
            "total_documents": self.total_documents,
            "total_events": self.total_events,
            "total_decisions": self.total_decisions,
            "active_providers_count": self.active_providers_count,
            "healthy_providers_count": self.healthy_providers_count,
            "latest_ingestion_timestamp": self.latest_ingestion_timestamp,
            "latest_event_timestamp": self.latest_event_timestamp,
            "latest_decision_timestamp": self.latest_decision_timestamp,
            "news_risk_distribution": self.news_risk_distribution,
            "decision_outcomes_distribution": self.decision_outcomes_distribution,
            "latest_replay_status": self.latest_replay_status,
            "broker_locked": True,
            "broker_orders_count": 0,
        }


@dataclass(frozen=True)
class PaginatedResponse(Generic[T]):
    """Standardized bounded paginated response envelope."""
    items: Sequence[T]
    total: int
    limit: int
    offset: int
    has_more: bool

    def to_dict(self) -> dict[str, Any]:
        serialized_items = [
            it.to_dict() if hasattr(it, "to_dict") else it for it in self.items
        ]
        return {
            "items": serialized_items,
            "total": self.total,
            "limit": self.limit,
            "offset": self.offset,
            "has_more": self.has_more,
        }


__all__ = [
    "DecisionMonitorItem",
    "FreshnessCategory",
    "NewsFeedItem",
    "NewsMonitoringSummary",
    "PaginatedResponse",
    "PerSymbolNewsRiskStatus",
    "ProviderHealthSummary",
    "ProviderStatus",
    "ReplayRunSummary",
    "SubsystemDiagnostics",
    "sanitize_text",
    "sanitize_url",
]
