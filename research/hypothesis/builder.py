"""Strategy Hypothesis Builder for Module C02.

Connects C01 Research Workbench evidence to falsifiable strategy hypothesis generation.
Enforces point-in-time boundaries, claim-type provenance, and falsifiability criteria.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from typing import Any, Iterable, Mapping, Sequence

from .models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisRevision,
    HypothesisStatus,
    RuleCondition,
    StrategyHypothesis,
)
from .validator import HypothesisValidator


DEFAULT_FALSIFICATION_CRITERIA: tuple[FalsificationCriterion, ...] = (
    FalsificationCriterion(
        metric="min_win_rate",
        operator="<",
        threshold=0.50,
        rationale="Reject if Out-of-Sample win rate falls below 50.0% under transaction friction.",
    ),
    FalsificationCriterion(
        metric="min_profit_factor",
        operator="<",
        threshold=1.05,
        rationale="Reject if gross wins do not cover gross losses with at least 1.05 profit factor.",
    ),
    FalsificationCriterion(
        metric="min_sample_size",
        operator="<",
        threshold=10.0,
        rationale="Reject if statistical sample size is insufficient (< 10 completed trades).",
    ),
    FalsificationCriterion(
        metric="net_pnl",
        operator="<=",
        threshold=0.0,
        rationale="Reject if strategy cannot achieve positive net PnL under retail 14.0 bps round-trip friction.",
    ),
    FalsificationCriterion(
        metric="max_drawdown",
        operator=">",
        threshold=5000.0,
        rationale="Reject if historical drawdown exceeds risk ceiling of ₹5,000.00.",
    ),
)


class StrategyHypothesisBuilder:
    """Builder for constructing, refining, and versioning falsifiable strategy hypotheses."""

    @classmethod
    def create_hypothesis(
        cls,
        *,
        hypothesis_id: str,
        title: str,
        research_question: str,
        target_symbol: str,
        hypothesis_statement: str,
        rationale: str,
        expected_edge: str,
        invalidation_criteria: Sequence[FalsificationCriterion] | None = None,
        market: str = "NSE_CASH",
        timeframe: str = "5m",
        market_regime: str = "ANY",
        evidence_references: Sequence[EvidenceReference] = (),
        entry_conditions: Sequence[RuleCondition] = (),
        exit_conditions: Sequence[RuleCondition] = (),
        required_features: Sequence[str] = ("close", "volume", "vwap"),
        known_assumptions: Sequence[str] | None = None,
        known_limitations: Sequence[str] = (),
        decision_timestamp: datetime | str | None = None,
        version: str = "1.0.0",
        author: str = "RESEARCH_LEAD",
    ) -> StrategyHypothesis:
        """Create and validate a new StrategyHypothesis."""
        criteria = tuple(invalidation_criteria or DEFAULT_FALSIFICATION_CRITERIA)

        decision_iso = None
        if decision_timestamp is not None:
            if isinstance(decision_timestamp, datetime):
                decision_iso = (
                    decision_timestamp.astimezone(timezone.utc).isoformat()
                    if decision_timestamp.tzinfo
                    else decision_timestamp.replace(tzinfo=timezone.utc).isoformat()
                )
            else:
                decision_iso = str(decision_timestamp)

        initial_hypo = StrategyHypothesis(
            hypothesis_id=hypothesis_id.strip(),
            version=version.strip(),
            title=title.strip(),
            research_question=research_question.strip(),
            target_symbol=target_symbol.strip().upper(),
            market=market.strip(),
            timeframe=timeframe.strip(),
            market_regime=market_regime.strip(),
            hypothesis_statement=hypothesis_statement.strip(),
            rationale=rationale.strip(),
            expected_edge=expected_edge.strip(),
            evidence_references=tuple(evidence_references),
            entry_conditions=tuple(entry_conditions),
            exit_conditions=tuple(exit_conditions),
            invalidation_criteria=criteria,
            required_features=tuple(required_features),
            known_assumptions=tuple(known_assumptions) if known_assumptions else (
                "14.0 bps round-trip transaction costs apply on cash equity",
                "Execution on next 5m bar open without lookahead leakage",
            ),
            known_limitations=tuple(known_limitations),
            decision_timestamp=decision_iso,
            status=HypothesisStatus.DRAFT,
        )

        is_valid, errors, valid_ev, rejected_ev = HypothesisValidator.validate(
            initial_hypo,
            decision_timestamp=decision_iso,
        )

        new_status = HypothesisStatus.VALIDATED if is_valid else HypothesisStatus.DRAFT
        initial_revision = HypothesisRevision(
            version=version,
            timestamp=initial_hypo.created_at,
            status=new_status.value,
            author=author,
            summary_of_changes=f"Initial hypothesis creation (validation status: {new_status.value})",
            fingerprint=initial_hypo.fingerprint(),
        )

        return StrategyHypothesis(
            hypothesis_id=initial_hypo.hypothesis_id,
            version=initial_hypo.version,
            title=initial_hypo.title,
            research_question=initial_hypo.research_question,
            target_symbol=initial_hypo.target_symbol,
            market=initial_hypo.market,
            timeframe=initial_hypo.timeframe,
            market_regime=initial_hypo.market_regime,
            hypothesis_statement=initial_hypo.hypothesis_statement,
            rationale=initial_hypo.rationale,
            expected_edge=initial_hypo.expected_edge,
            evidence_references=valid_ev,
            rejected_evidence=rejected_ev,
            entry_conditions=initial_hypo.entry_conditions,
            exit_conditions=initial_hypo.exit_conditions,
            invalidation_criteria=initial_hypo.invalidation_criteria,
            required_features=initial_hypo.required_features,
            known_assumptions=initial_hypo.known_assumptions,
            known_limitations=initial_hypo.known_limitations,
            decision_timestamp=decision_iso,
            status=new_status,
            created_at=initial_hypo.created_at,
            updated_at=initial_hypo.created_at,
            revision_history=(initial_revision,),
        )

    @classmethod
    def from_c01_evidence(
        cls,
        evidence_items: Iterable[Any],
        *,
        hypothesis_id: str,
        title: str,
        research_question: str,
        target_symbol: str,
        hypothesis_statement: str,
        rationale: str,
        expected_edge: str,
        decision_timestamp: datetime | str | None = None,
        entry_conditions: Sequence[RuleCondition] = (),
        exit_conditions: Sequence[RuleCondition] = (),
        invalidation_criteria: Sequence[FalsificationCriterion] | None = None,
        market_regime: str = "ANY",
        author: str = "RESEARCH_LEAD",
    ) -> StrategyHypothesis:
        """Construct a validated StrategyHypothesis directly from C01 Research evidence items."""
        evidence_refs: list[EvidenceReference] = []

        for item in evidence_items:
            # Handle ResearchEvidenceItem, ResearchDocument, or dict
            ev_id = getattr(item, "evidence_id", None) or (
                getattr(item, "document_id", None) if hasattr(item, "document_id") else (
                    item.get("evidence_id") if isinstance(item, Mapping) else (
                        item.get("document_id") if isinstance(item, Mapping) else None
                    )
                )
            )
            src = getattr(item, "source", None) or (
                getattr(item, "source_id", None) if hasattr(item, "source_id") else (
                    item.get("source") if isinstance(item, Mapping) else (
                        item.get("source_id") if isinstance(item, Mapping) else "unknown"
                    )
                )
            )
            item_title = getattr(item, "title", None) or (item.get("title") if isinstance(item, Mapping) else "Untitled Evidence")
            avail = getattr(item, "available_at", None) or (
                getattr(item, "timestamp", None) if hasattr(item, "timestamp") else (
                    item.get("available_at") if isinstance(item, Mapping) else (
                        item.get("timestamp") if isinstance(item, Mapping) else None
                    )
                )
            )
            if hasattr(avail, "isoformat"):
                avail = avail.isoformat()
            avail_str = str(avail) if avail else datetime.now(timezone.utc).isoformat()

            pub = getattr(item, "published_at", None) or (item.get("published_at") if isinstance(item, Mapping) else None)
            if hasattr(pub, "isoformat"):
                pub = pub.isoformat()

            prov = getattr(item, "provenance_hash", None) or (
                getattr(item, "content_hash", None) if hasattr(item, "content_hash") else (
                    item.get("provenance_hash") if isinstance(item, Mapping) else (
                        item.get("content_hash") if isinstance(item, Mapping) else None
                    )
                )
            )
            if not prov or len(str(prov)) != 64:
                # Calculate deterministic fallback SHA-256
                hasher = hashlib.sha256()
                hasher.update(str(src).encode("utf-8"))
                hasher.update(str(item_title).encode("utf-8"))
                hasher.update(avail_str.encode("utf-8"))
                prov = hasher.hexdigest()

            claim = getattr(item, "claim_type", None) or (item.get("claim_type") if isinstance(item, Mapping) else "SOURCE_REPORTED")
            cred = getattr(item, "credibility_score", None) or (item.get("credibility_score") if isinstance(item, Mapping) else 0.85)
            url_val = getattr(item, "url", None) or (item.get("url") if isinstance(item, Mapping) else None)

            evidence_refs.append(
                EvidenceReference(
                    evidence_id=str(ev_id or f"ev_{len(evidence_refs)+1}"),
                    source_id=str(src),
                    title=str(item_title),
                    available_at=avail_str,
                    published_at=str(pub) if pub else None,
                    provenance_hash=str(prov),
                    claim_type=str(claim),
                    credibility_score=float(cred or 0.85),
                    url=str(url_val) if url_val else None,
                )
            )

        return cls.create_hypothesis(
            hypothesis_id=hypothesis_id,
            title=title,
            research_question=research_question,
            target_symbol=target_symbol,
            hypothesis_statement=hypothesis_statement,
            rationale=rationale,
            expected_edge=expected_edge,
            invalidation_criteria=invalidation_criteria,
            evidence_references=evidence_refs,
            entry_conditions=entry_conditions,
            exit_conditions=exit_conditions,
            decision_timestamp=decision_timestamp,
            market_regime=market_regime,
            author=author,
        )

    @classmethod
    def create_revision(
        cls,
        hypothesis: StrategyHypothesis,
        *,
        summary_of_changes: str,
        author: str,
        new_version: str | None = None,
        updated_statement: str | None = None,
        updated_rationale: str | None = None,
        updated_edge: str | None = None,
        additional_evidence: Sequence[EvidenceReference] = (),
        updated_entry_conditions: Sequence[RuleCondition] | None = None,
        updated_exit_conditions: Sequence[RuleCondition] | None = None,
        updated_invalidation_criteria: Sequence[FalsificationCriterion] | None = None,
        decision_timestamp: datetime | str | None = None,
    ) -> StrategyHypothesis:
        """Produce an immutable revision of an existing StrategyHypothesis."""
        if not summary_of_changes.strip():
            raise ValueError("summary_of_changes must be non-empty")
        if not author.strip():
            raise ValueError("author must be non-empty")

        ver = new_version or cls._bump_minor(hypothesis.version)
        stmt = updated_statement or hypothesis.hypothesis_statement
        rat = updated_rationale or hypothesis.rationale
        edge = updated_edge or hypothesis.expected_edge
        entry = tuple(updated_entry_conditions) if updated_entry_conditions is not None else hypothesis.entry_conditions
        exit_c = tuple(updated_exit_conditions) if updated_exit_conditions is not None else hypothesis.exit_conditions
        inval = tuple(updated_invalidation_criteria) if updated_invalidation_criteria is not None else hypothesis.invalidation_criteria
        evidence = tuple(list(hypothesis.evidence_references) + list(additional_evidence))

        eff_decision = decision_timestamp or hypothesis.decision_timestamp

        rev_hypo = StrategyHypothesis(
            hypothesis_id=hypothesis.hypothesis_id,
            version=ver,
            title=hypothesis.title,
            research_question=hypothesis.research_question,
            target_symbol=hypothesis.target_symbol,
            market=hypothesis.market,
            timeframe=hypothesis.timeframe,
            market_regime=hypothesis.market_regime,
            hypothesis_statement=stmt,
            rationale=rat,
            expected_edge=edge,
            evidence_references=evidence,
            rejected_evidence=hypothesis.rejected_evidence,
            entry_conditions=entry,
            exit_conditions=exit_c,
            invalidation_criteria=inval,
            required_features=hypothesis.required_features,
            known_assumptions=hypothesis.known_assumptions,
            known_limitations=hypothesis.known_limitations,
            decision_timestamp=str(eff_decision) if eff_decision else None,
            status=hypothesis.status,
            created_at=hypothesis.created_at,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )

        is_valid, errors, valid_ev, rejected_ev = HypothesisValidator.validate(
            rev_hypo,
            decision_timestamp=eff_decision,
        )

        new_status = HypothesisStatus.VALIDATED if is_valid else HypothesisStatus.DRAFT
        new_rev = HypothesisRevision(
            version=ver,
            timestamp=rev_hypo.updated_at,
            status=new_status.value,
            author=author,
            summary_of_changes=summary_of_changes,
            fingerprint=rev_hypo.fingerprint(),
        )

        return StrategyHypothesis(
            hypothesis_id=rev_hypo.hypothesis_id,
            version=rev_hypo.version,
            title=rev_hypo.title,
            research_question=rev_hypo.research_question,
            target_symbol=rev_hypo.target_symbol,
            market=rev_hypo.market,
            timeframe=rev_hypo.timeframe,
            market_regime=rev_hypo.market_regime,
            hypothesis_statement=rev_hypo.hypothesis_statement,
            rationale=rev_hypo.rationale,
            expected_edge=rev_hypo.expected_edge,
            evidence_references=valid_ev,
            rejected_evidence=rejected_ev,
            entry_conditions=rev_hypo.entry_conditions,
            exit_conditions=rev_hypo.exit_conditions,
            invalidation_criteria=rev_hypo.invalidation_criteria,
            required_features=rev_hypo.required_features,
            known_assumptions=rev_hypo.known_assumptions,
            known_limitations=rev_hypo.known_limitations,
            decision_timestamp=rev_hypo.decision_timestamp,
            status=new_status,
            created_at=rev_hypo.created_at,
            updated_at=rev_hypo.updated_at,
            revision_history=hypothesis.revision_history + (new_rev,),
        )

    @staticmethod
    def _bump_minor(version_str: str) -> str:
        parts = version_str.split(".")
        if len(parts) >= 2 and parts[1].isdigit():
            parts[1] = str(int(parts[1]) + 1)
            return ".".join(parts)
        return f"{version_str}.1"
