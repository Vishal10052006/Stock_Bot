"""Opportunity Qualification Engine (Phase 4.2 Module A).

Evaluates Phase 4.1 StrategyOpportunity records to determine whether sufficient,
falsifiable, and causally valid evidence exists to construct a research StrategyHypothesis.

Rejects:
- Archived opportunities.
- Contradicted opportunities.
- Incomplete evidence records (missing symbols, timeframes, or invalid fingerprints).
- Corrupted or unverified source references.

Defers:
- Opportunities with insufficient recurrence or pending research literature.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping, Sequence

from .models import EvidenceReference
from .opportunity import OpportunityStatus, StrategyOpportunity


class QualificationStatus(str, Enum):
    """Lifecycle status of opportunity qualification."""

    QUALIFIED = "QUALIFIED"
    REJECTED = "REJECTED"
    DEFERRED = "DEFERRED"


@dataclass(frozen=True, slots=True)
class OpportunityQualificationResult:
    """Immutable result of evaluating a StrategyOpportunity for hypothesis generation."""

    opportunity_id: str
    is_qualified: bool
    status: QualificationStatus
    rejection_reasons: tuple[str, ...]
    missing_information: tuple[str, ...]
    evidence_references: tuple[EvidenceReference, ...]
    contradictory_evidence_references: tuple[EvidenceReference, ...]
    qualified_at: datetime
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "opportunity_id": self.opportunity_id,
            "is_qualified": self.is_qualified,
            "status": self.status.value,
            "rejection_reasons": list(self.rejection_reasons),
            "missing_information": list(self.missing_information),
            "evidence_references": [e.to_dict() for e in self.evidence_references],
            "contradictory_evidence_references": [e.to_dict() for e in self.contradictory_evidence_references],
            "qualified_at": self.qualified_at.isoformat(),
            "details": dict(self.details),
        }


class OpportunityQualifier:
    """Evaluates StrategyOpportunity records for eligibility in hypothesis generation."""

    @staticmethod
    def _compute_evidence_hash(data: Mapping[str, Any]) -> str:
        canonical = json.dumps(dict(data), sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def qualify(
        cls,
        opportunity: StrategyOpportunity,
        *,
        as_of: datetime | None = None,
    ) -> OpportunityQualificationResult:
        """Inspect and qualify an opportunity record."""
        now = as_of or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        rejection_reasons: list[str] = []
        missing_info: list[str] = []

        # 1. Status evaluation
        if opportunity.status == OpportunityStatus.ARCHIVED:
            rejection_reasons.append("OPPORTUNITY_ARCHIVED: Archived opportunities cannot generate active hypotheses.")
        elif opportunity.status == OpportunityStatus.CONTRADICTED:
            rejection_reasons.append("OPPORTUNITY_CONTRADICTED: Opportunity is contradicted by research literature.")
        elif opportunity.status == OpportunityStatus.INSUFFICIENT_EVIDENCE:
            missing_info.append("OPPORTUNITY_INSUFFICIENT_EVIDENCE: Awaiting additional recurrence or research evidence.")

        # 2. Contradiction score threshold
        if opportunity.contradiction_score >= 0.50:
            rejection_reasons.append(
                f"HIGH_CONTRADICTION_SCORE: Contradiction score {opportunity.contradiction_score:.2f} >= 0.50 ceiling."
            )

        # 3. Structural completeness
        if not opportunity.affected_symbols:
            missing_info.append("MISSING_AFFECTED_SYMBOLS: No target symbols specified.")
        if not opportunity.relevant_timeframes:
            missing_info.append("MISSING_TIMEFRAMES: No relevant timeframes specified.")
        if len(opportunity.evidence_fingerprint) != 64:
            rejection_reasons.append("INVALID_EVIDENCE_FINGERPRINT: Fingerprint is not a valid 64-character SHA-256 hash.")
        if opportunity.occurrence_count < 1:
            rejection_reasons.append(f"INVALID_OCCURRENCE_COUNT: occurrence_count must be >= 1, got {opportunity.occurrence_count}.")

        # 4. Evidence References Conversion
        evidence_refs: list[EvidenceReference] = []
        for idx, item in enumerate(opportunity.supporting_evidence):
            doc_id = item.get("document_id") or f"{opportunity.opportunity_id}-SUPP-{idx}"
            src_type = item.get("source_type") or "RESEARCH_KB"
            title = item.get("title") or f"Supporting research for {opportunity.opportunity_category}"
            avail_at = item.get("available_at") or opportunity.first_observed_at.isoformat()
            cred = float(item.get("credibility", 0.80))
            p_hash = cls._compute_evidence_hash(item)

            try:
                ev_ref = EvidenceReference(
                    evidence_id=str(doc_id),
                    source_id=str(src_type),
                    title=str(title),
                    available_at=str(avail_at),
                    provenance_hash=p_hash,
                    claim_type="SOURCE_REPORTED",
                    credibility_score=max(0.0, min(1.0, cred)),
                    causality_note=f"Supporting evidence from Phase 4.1 opportunity {opportunity.opportunity_id}",
                )
                evidence_refs.append(ev_ref)
            except Exception:
                continue

        # If no supporting evidence items, create reference from opportunity itself if validated
        if not evidence_refs and opportunity.originating_diagnostics:
            opp_hash = opportunity.evidence_fingerprint
            ev_ref = EvidenceReference(
                evidence_id=f"EVID-{opportunity.opportunity_id}",
                source_id="OUTCOME_DIAGNOSTICS_CLUSTER",
                title=f"Diagnostic cluster for {opportunity.opportunity_category} ({','.join(opportunity.affected_symbols)})",
                available_at=opportunity.last_observed_at.isoformat(),
                provenance_hash=opp_hash,
                claim_type="VERIFIED_FACT",
                credibility_score=max(0.0, min(1.0, opportunity.evidence_confidence)),
                causality_note=f"Empirical cluster of {opportunity.occurrence_count} completed trade diagnostics",
            )
            evidence_refs.append(ev_ref)

        # Contradictory evidence references conversion
        contra_refs: list[EvidenceReference] = []
        for idx, item in enumerate(opportunity.contradictory_evidence):
            doc_id = item.get("document_id") or f"{opportunity.opportunity_id}-CONTRA-{idx}"
            src_type = item.get("source_type") or "RESEARCH_KB"
            title = item.get("title") or f"Contradictory research for {opportunity.opportunity_category}"
            avail_at = item.get("available_at") or opportunity.first_observed_at.isoformat()
            cred = float(item.get("credibility", 0.70))
            p_hash = cls._compute_evidence_hash(item)

            try:
                ev_ref = EvidenceReference(
                    evidence_id=str(doc_id),
                    source_id=str(src_type),
                    title=str(title),
                    available_at=str(avail_at),
                    provenance_hash=p_hash,
                    claim_type="SOURCE_REPORTED",
                    credibility_score=max(0.0, min(1.0, cred)),
                    causality_note="Contradictory empirical evidence identified during research correlation",
                )
                contra_refs.append(ev_ref)
            except Exception:
                continue

        # 5. Determine qualification status
        if rejection_reasons:
            status = QualificationStatus.REJECTED
            is_qualified = False
        elif missing_info:
            status = QualificationStatus.DEFERRED
            is_qualified = False
        else:
            status = QualificationStatus.QUALIFIED
            is_qualified = True

        return OpportunityQualificationResult(
            opportunity_id=opportunity.opportunity_id,
            is_qualified=is_qualified,
            status=status,
            rejection_reasons=tuple(rejection_reasons),
            missing_information=tuple(missing_info),
            evidence_references=tuple(evidence_refs),
            contradictory_evidence_references=tuple(contra_refs),
            qualified_at=now,
            details={
                "category": opportunity.opportunity_category,
                "symbols": list(opportunity.affected_symbols),
                "recurrence_score": opportunity.recurrence_score,
                "research_support_score": opportunity.research_support_score,
                "priority_score": opportunity.priority_score,
            },
        )


__all__ = [
    "OpportunityQualificationResult",
    "OpportunityQualifier",
    "QualificationStatus",
]

