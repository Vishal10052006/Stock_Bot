""""MB-23 operational evidence assessment, never a trade-authorization gate."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .contracts import MarketContext


@dataclass(frozen=True, slots=True)
class ReadinessEvidence:
    """Operational evidence declarations backed by source telemetry/artifacts."""

    decision_timestamp: datetime
    max_data_age: timedelta
    source_freshness_verified: bool
    source_coverage_verified: bool
    validation_artifact_id: str
    monitoring_verified: bool = False


@dataclass(frozen=True, slots=True)
class ReadinessReport:
    contract_valid: bool
    causal_boundary_declared: bool
    versioned: bool
    provenance_present: bool
    availability_explicit: bool
    no_trade_authority: bool
    operational_evidence_complete: bool
    ready_for_review: bool
    reasons: tuple[str, ...]


def assess_readiness(
    context: MarketContext,
    *,
    evidence: ReadinessEvidence | None = None,
) -> ReadinessReport:
    """Assess review evidence; this never authorizes a trade.

    Evidence fields are declarations and must be backed by independent artifacts.
    This function cannot independently verify upstream providers or artifact stores.
    """
    reasons: list[str] = []
    contract_valid = (
        context.timestamp == context.state.timestamp
        and context.benchmark.strip().upper() == context.state.benchmark
    )
    causal = context.metadata.provenance.get("causal_boundary") == (
        "information_available_at_context_timestamp"
    )
    versioned = bool(
        context.metadata.market_version
        and context.metadata.data_version
        and context.metadata.feature_version
    )
    provenance = bool(context.metadata.provenance)
    availability = context.state.availability in {
        "AVAILABLE", "PARTIAL", "UNAVAILABLE"
    }
    usable_availability = context.state.availability in {"AVAILABLE", "PARTIAL"}
    no_authority = True

    evidence_complete = False
    if evidence is None:
        reasons.append("operational readiness evidence was not supplied")
    else:
        timestamp_aware = evidence.decision_timestamp.tzinfo is not None
        if not timestamp_aware:
            reasons.append("decision timestamp must be timezone-aware")
        else:
            age = evidence.decision_timestamp - context.timestamp
            if age < timedelta(0):
                reasons.append("context timestamp is later than decision timestamp")
        if evidence.max_data_age < timedelta(0):
            reasons.append("maximum data age must not be negative")
        elif timestamp_aware and evidence.decision_timestamp >= context.timestamp:
            if evidence.decision_timestamp - context.timestamp > evidence.max_data_age:
                reasons.append("context exceeds the declared maximum data age")
        if not evidence.source_freshness_verified:
            reasons.append("source freshness is not verified")
        if not evidence.source_coverage_verified:
            reasons.append("source coverage is not verified")
        if not evidence.monitoring_verified:
            reasons.append("monitoring verification is missing")
        if not evidence.validation_artifact_id.strip():
            reasons.append("validation artifact identity is missing")
        evidence_complete = (
            timestamp_aware
            and evidence.max_data_age >= timedelta(0)
            and evidence.decision_timestamp >= context.timestamp
            and evidence.decision_timestamp - context.timestamp <= evidence.max_data_age
            and evidence.source_freshness_verified
            and evidence.source_coverage_verified
            and evidence.monitoring_verified
            and bool(evidence.validation_artifact_id.strip())
        )

    if not contract_valid:
        reasons.append("context/state contract mismatch")
    if not causal:
        reasons.append("causal boundary is not explicitly declared")
    if not versioned:
        reasons.append("missing version metadata")
    if not provenance:
        reasons.append("missing provenance")
    if not availability:
        reasons.append("invalid availability state")
    elif not usable_availability:
        reasons.append("market context is unavailable")

    ready = all((
        contract_valid, causal, versioned, provenance, availability,
        usable_availability, no_authority, evidence_complete,
    ))
    if not ready:
        reasons.append("production evidence review remains incomplete")

    return ReadinessReport(
        contract_valid=contract_valid,
        causal_boundary_declared=causal,
        versioned=versioned,
        provenance_present=provenance,
        availability_explicit=availability,
        no_trade_authority=no_authority,
        operational_evidence_complete=evidence_complete,
        ready_for_review=ready,
        reasons=tuple(dict.fromkeys(reasons)),
    )
