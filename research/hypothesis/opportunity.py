"""Autonomous Strategy Opportunity Discovery & Evidence Ingestion Engine (Phase 4.1).

Aggregates diagnostic findings from completed trade outcomes (Phase 2), correlates them
with empirical research knowledge (Phase 3), and derives prioritized, evidence-backed
quantitative strategy opportunities ready for hypothesis generation (Phase 4.2).

Strict Invariants & Safety Boundaries:
1. Phase 4.1 Scope Only: Discovers and ranks empirical opportunities; does NOT generate
   executable strategy code, does NOT run backtests, does NOT submit candidates to PromotionGate.
2. Anti-Lookahead Temporal Safety: Strict causal boundary (available_at <= as_of).
   Future-dated research documents are rejected.
3. No Noise Amplification: Statistically normal single losses are treated as expected
   variance unless confirmed by recurrence (occurrence_count >= 2) or high-confidence structural defect.
4. Transparent & Falsifiable: Every opportunity retains complete cryptographic evidence lineage,
   deterministic fingerprinting, and bidirectional audit references.
5. Live Broker Locked: Zero broker interactions, read-only observation authority.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from pathlib import Path
import threading
from typing import Any, Callable, Mapping, Sequence

from analysis.outcome_diagnostics import (
    DiagnosticClassification,
    TradeDiagnosisResult,
)
from research.contracts.models import ResearchDocument
from research.discovery.contracts import ResearchSourceType, ResearchSynthesisReport
from research.discovery.knowledge_base import ResearchKnowledgeBase


class OpportunityStatus(str, Enum):
    """Lifecycle status of a quantitative strategy opportunity."""

    NEW = "NEW"
    EVIDENCE_PENDING = "EVIDENCE_PENDING"
    VALIDATED = "VALIDATED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    CONTRADICTED = "CONTRADICTED"
    ARCHIVED = "ARCHIVED"


DEFAULT_OPPORTUNITY_STORE_PATH = Path(".stock_bot_runtime/research/strategy_opportunities.jsonl")


def compute_evidence_fingerprint(
    category: str,
    symbols: Sequence[str],
    regimes: Sequence[str],
    diagnostics: Sequence[str],
    research_docs: Sequence[str],
    pattern: str,
) -> str:
    """Compute a deterministic SHA-256 fingerprint for opportunity evidence lineage."""
    payload = {
        "category": str(category).strip().upper(),
        "symbols": sorted(s.strip().upper() for s in symbols if s.strip()),
        "regimes": sorted(r.strip().upper() for r in regimes if r.strip()),
        "diagnostics": sorted(d.strip() for d in diagnostics if d.strip()),
        "research_docs": sorted(rd.strip() for rd in research_docs if rd.strip()),
        "pattern": str(pattern).strip(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class StrategyOpportunity:
    """Canonical, evidence-backed strategy opportunity record (Phase 4.1)."""

    opportunity_id: str
    title: str
    description: str
    opportunity_category: str
    affected_symbols: tuple[str, ...]
    market_regimes: tuple[str, ...]
    relevant_timeframes: tuple[str, ...]
    originating_diagnostics: tuple[str, ...]
    research_document_ids: tuple[str, ...]
    synthesis_ids: tuple[str, ...]
    supporting_evidence: tuple[dict[str, Any], ...]
    contradictory_evidence: tuple[dict[str, Any], ...]
    observed_pattern: str
    potential_market_mechanism: str
    occurrence_count: int
    first_observed_at: datetime
    last_observed_at: datetime
    evidence_confidence: float
    recurrence_score: float
    research_support_score: float
    contradiction_score: float
    priority_score: float
    evidence_fingerprint: str
    source_fingerprints: tuple[str, ...]
    status: OpportunityStatus
    created_at: datetime
    updated_at: datetime
    schema_version: str = "1.0.0"

    def __post_init__(self) -> None:
        if not self.opportunity_id or not self.opportunity_id.strip():
            raise ValueError("opportunity_id must not be empty")
        if not self.title or not self.title.strip():
            raise ValueError("title must not be empty")
        if not self.opportunity_category or not self.opportunity_category.strip():
            raise ValueError("opportunity_category must not be empty")
        if self.occurrence_count < 1:
            raise ValueError(f"occurrence_count must be >= 1, got {self.occurrence_count}")

        for score_name, score_val in (
            ("evidence_confidence", self.evidence_confidence),
            ("recurrence_score", self.recurrence_score),
            ("research_support_score", self.research_support_score),
            ("contradiction_score", self.contradiction_score),
            ("priority_score", self.priority_score),
        ):
            if not 0.0 <= score_val <= 1.0:
                raise ValueError(f"{score_name} must be within [0.0, 1.0], got {score_val}")

        for dt_name, dt_val in (
            ("first_observed_at", self.first_observed_at),
            ("last_observed_at", self.last_observed_at),
            ("created_at", self.created_at),
            ("updated_at", self.updated_at),
        ):
            if dt_val.tzinfo is None:
                raise ValueError(f"{dt_name} must be timezone-aware")

        if not self.evidence_fingerprint or not self.evidence_fingerprint.strip():
            raise ValueError("evidence_fingerprint must not be empty")

    def to_dict(self) -> dict[str, Any]:
        """Serialize record to canonical JSON-compatible dictionary."""
        data = asdict(self)
        data["status"] = self.status.value
        data["first_observed_at"] = self.first_observed_at.isoformat()
        data["last_observed_at"] = self.last_observed_at.isoformat()
        data["created_at"] = self.created_at.isoformat()
        data["updated_at"] = self.updated_at.isoformat()
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StrategyOpportunity:
        """Instantiate opportunity from dictionary representation."""
        parsed = dict(data)
        parsed["status"] = OpportunityStatus(parsed["status"])
        for k in ("first_observed_at", "last_observed_at", "created_at", "updated_at"):
            val = parsed[k]
            if isinstance(val, str):
                parsed[k] = datetime.fromisoformat(val)
        for k in (
            "affected_symbols",
            "market_regimes",
            "relevant_timeframes",
            "originating_diagnostics",
            "research_document_ids",
            "synthesis_ids",
            "source_fingerprints",
        ):
            parsed[k] = tuple(parsed.get(k, ()))
        parsed["supporting_evidence"] = tuple(parsed.get("supporting_evidence", ()))
        parsed["contradictory_evidence"] = tuple(parsed.get("contradictory_evidence", ()))
        return cls(**parsed)


class OpportunityClusterer:
    """Clusters trade diagnosis results into grouped opportunity candidates.

    Applies statistical filtering to eliminate single-loss random noise while
    identifying recurrent defect patterns or repeatable winning dynamics.
    """

    def __init__(self, *, min_recurrence_for_opportunity: int = 2) -> None:
        self.min_recurrence = min_recurrence_for_opportunity

    def cluster_diagnostics(
        self,
        diagnostics: Sequence[TradeDiagnosisResult],
    ) -> list[dict[str, Any]]:
        """Group diagnostic findings by (classification, symbol).

        Suppresses isolated statistical normal losses that represent expected variance.
        """
        if not diagnostics:
            return []

        grouped: dict[tuple[str, str], list[TradeDiagnosisResult]] = defaultdict(list)
        for diag in diagnostics:
            # Single normal losses without defects are filtered out early unless recurrent
            grouped[(diag.classification.value, diag.symbol.upper())].append(diag)

        clusters: list[dict[str, Any]] = []

        for (classification, symbol), items in grouped.items():
            count = len(items)
            is_defect = any(item.is_defect for item in items)

            # Single normal loss is statistical noise; ignore
            if count < self.min_recurrence and not is_defect:
                continue

            # Sort by analyzed_at
            sorted_items = sorted(items, key=lambda x: x.analyzed_at)
            first_seen = sorted_items[0].analyzed_at
            last_seen = sorted_items[-1].analyzed_at

            # Recurrence score: 1 item -> 0.20, 2 items -> 0.50, 3 items -> 0.70, 5+ -> 1.0
            if count <= 1:
                recurrence_score = 0.25 if is_defect else 0.10
            elif count == 2:
                recurrence_score = 0.50
            elif count == 3:
                recurrence_score = 0.70
            elif count == 4:
                recurrence_score = 0.85
            else:
                recurrence_score = 1.0

            # Confidence score: average of diagnostic confidence
            avg_confidence = sum(item.confidence_score for item in items) / count

            # Consolidate root causes, improvements, and validation requirements
            root_causes = list(dict.fromkeys(item.root_cause_hypothesis for item in items))
            improvements = list(dict.fromkeys(item.suggested_improvement for item in items))
            val_reqs = list(
                dict.fromkeys(req for item in items for req in item.validation_requirements)
            )

            pattern = f"Cluster of {count} trades classified as {classification} for {symbol}."
            if root_causes:
                mechanism = "; ".join(root_causes[:3])
            else:
                mechanism = f"Observed pattern in {classification} requiring empirical verification."

            trade_ids = tuple(item.trade_id for item in items)
            directions = tuple(dict.fromkeys(item.direction for item in items))
            total_net_pnl = sum(item.net_pnl for item in items)

            clusters.append({
                "category": classification,
                "symbol": symbol,
                "symbols": (symbol,),
                "count": count,
                "is_defect": is_defect,
                "first_seen": first_seen,
                "last_seen": last_seen,
                "recurrence_score": recurrence_score,
                "avg_confidence": avg_confidence,
                "trade_ids": trade_ids,
                "pattern": pattern,
                "mechanism": mechanism,
                "suggested_improvements": improvements,
                "validation_requirements": val_reqs,
                "total_net_pnl": total_net_pnl,
                "directions": directions,
            })

        return clusters


class ResearchEvidenceCorrelator:
    """Correlates opportunity candidates with empirical research literature & documents.

    Enforces strict anti-lookahead causality (available_at <= as_of).
    Distinguishes supporting empirical evidence from contradictory evidence.
    """

    def __init__(self, *, min_similarity_threshold: float = 0.15) -> None:
        self.min_similarity_threshold = min_similarity_threshold

    def correlate(
        self,
        cluster: Mapping[str, Any],
        knowledge_base: ResearchKnowledgeBase | None,
        *,
        as_of: datetime | None = None,
    ) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...], float, float]:
        """Correlate a cluster with research knowledge base.

        Returns:
            (supporting_evidence, contradictory_evidence, research_support_score, contradiction_score)
        """
        if knowledge_base is None:
            return (), (), 0.0, 0.0

        cutoff = as_of or datetime.now(timezone.utc)
        if cutoff.tzinfo is None:
            cutoff = cutoff.replace(tzinfo=timezone.utc)

        symbol = str(cluster.get("symbol", "")).upper()
        category = str(cluster.get("category", "")).upper()
        pattern = str(cluster.get("pattern", "")).lower()

        # Query knowledge base for symbol and generic research
        candidate_docs: list[ResearchDocument] = []
        if symbol and hasattr(knowledge_base, "query"):
            candidate_docs.extend(knowledge_base.query(symbols=[symbol]))

        if hasattr(knowledge_base, "all_documents"):
            all_docs = list(knowledge_base.all_documents())
        elif hasattr(knowledge_base, "list_all"):
            all_docs = list(knowledge_base.list_all())
        else:
            all_docs = []

        category_tokens = set(category.lower().split("_"))
        for doc in all_docs:
            if doc not in candidate_docs:
                doc_text = (doc.title + " " + doc.content).lower()
                if any(tok in doc_text for tok in category_tokens if len(tok) > 3):
                    candidate_docs.append(doc)

        supporting: list[dict[str, Any]] = []
        contradictory: list[dict[str, Any]] = []

        # Keywords indicating contradictory findings or fragility
        contradiction_markers = (
            "curve fit",
            "overfit",
            "no alpha",
            "spurious",
            "failed replication",
            "random walk",
            "efficient market",
            "statistically insignificant",
            "data snooping",
            "falsified",
            "contradict",
            "drawdown risk",
        )

        for doc in candidate_docs:
            # 1. Strict anti-lookahead causality check
            if doc.available_at > cutoff:
                # Document was not available at decision time / as_of
                continue

            doc_text = (doc.title + " " + doc.content).lower()
            reliability = float(doc.metadata.get("credibility_score", 0.70))

            # Check for contradiction
            is_contradiction = any(marker in doc_text for marker in contradiction_markers)

            # Check relevance
            relevance = 0.0
            if symbol and symbol.lower() in doc_text:
                relevance += 0.40
            if any(tok in doc_text for tok in category_tokens if len(tok) > 3):
                relevance += 0.40

            if relevance < self.min_similarity_threshold:
                continue

            evidence_item = {
                "document_id": doc.document_id,
                "source_type": str(doc.metadata.get("source_type", "UNKNOWN")),
                "title": doc.title,
                "polarity": "CONTRADICT" if is_contradiction else "SUPPORT",
                "credibility": round(reliability, 3),
                "relevance": round(relevance, 3),
                "summary": doc.content[:240].strip() + ("..." if len(doc.content) > 240 else ""),
                "available_at": doc.available_at.isoformat(),
            }

            if is_contradiction:
                contradictory.append(evidence_item)
            else:
                supporting.append(evidence_item)

        # Compute support score: weighted by credibility and volume
        if supporting:
            raw_support = sum(e["credibility"] * e["relevance"] for e in supporting)
            support_score = min(1.0, raw_support / (1.0 + 0.5 * len(supporting)))
        else:
            support_score = 0.0

        if contradictory:
            raw_contra = sum(e["credibility"] * e["relevance"] for e in contradictory)
            contra_score = min(1.0, raw_contra / (1.0 + 0.5 * len(contradictory)))
        else:
            contra_score = 0.0

        return (
            tuple(supporting),
            tuple(contradictory),
            round(support_score, 4),
            round(contra_score, 4),
        )


class OpportunityRankingEngine:
    """Transparent, deterministic ranking engine for strategy opportunities.

    Formula:
        Priority = Clamp(0.35 * Recurrence + 0.35 * ResearchSupport + 0.20 * Confidence - 0.10 * Contradiction, 0.0, 1.0)

    Missing research penalizes the score (research_support = 0.0).
    Contradictory findings directly penalize the score.
    """

    RECURRENCE_WEIGHT = 0.35
    RESEARCH_SUPPORT_WEIGHT = 0.35
    CONFIDENCE_WEIGHT = 0.20
    CONTRADICTION_PENALTY_WEIGHT = 0.10

    @classmethod
    def compute_priority(
        cls,
        *,
        recurrence_score: float,
        research_support_score: float,
        evidence_confidence: float,
        contradiction_score: float,
    ) -> float:
        """Compute the deterministic priority score."""
        raw_priority = (
            cls.RECURRENCE_WEIGHT * recurrence_score
            + cls.RESEARCH_SUPPORT_WEIGHT * research_support_score
            + cls.CONFIDENCE_WEIGHT * evidence_confidence
            - cls.CONTRADICTION_PENALTY_WEIGHT * contradiction_score
        )
        return round(max(0.0, min(1.0, raw_priority)), 4)

    @classmethod
    def determine_status(
        cls,
        *,
        occurrence_count: int,
        research_support_score: float,
        contradiction_score: float,
        evidence_confidence: float,
    ) -> OpportunityStatus:
        """Determine opportunity lifecycle status based on evidence thresholds."""
        if contradiction_score > 0.40 and contradiction_score >= research_support_score:
            return OpportunityStatus.CONTRADICTED

        if research_support_score >= 0.35 and occurrence_count >= 2 and evidence_confidence >= 0.60:
            return OpportunityStatus.VALIDATED

        if research_support_score < 0.15 and occurrence_count < 2:
            return OpportunityStatus.INSUFFICIENT_EVIDENCE

        if research_support_score < 0.15:
            return OpportunityStatus.EVIDENCE_PENDING

        return OpportunityStatus.NEW


class StrategyOpportunityStore:
    """Thread-safe persistent JSONL store for StrategyOpportunity records."""

    def __init__(self, storage_path: str | Path = DEFAULT_OPPORTUNITY_STORE_PATH) -> None:
        self.path = Path(storage_path)
        self._lock = threading.RLock()
        self._opportunities: dict[str, StrategyOpportunity] = {}
        with self._lock:
            self._rehydrate()

    def _rehydrate(self) -> None:
        """Load persisted opportunities from disk across restarts."""
        if not self.path.exists():
            return
        with self.path.open("r", encoding="utf-8") as f:
            for line in f:
                raw = line.strip()
                if not raw:
                    continue
                try:
                    data = json.loads(raw)
                    opp = StrategyOpportunity.from_dict(data)
                    self._opportunities[opp.opportunity_id] = opp
                except Exception:
                    continue

    def save(self, opportunity: StrategyOpportunity) -> None:
        """Persist or update an opportunity record atomically."""
        with self._lock:
            self._opportunities[opportunity.opportunity_id] = opportunity
            self._flush()

    def save_batch(self, opportunities: Sequence[StrategyOpportunity]) -> None:
        """Persist multiple opportunities atomically."""
        with self._lock:
            for opp in opportunities:
                self._opportunities[opp.opportunity_id] = opp
            self._flush()

    def _flush(self) -> None:
        """Write all active opportunities atomically to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            for opp in self._opportunities.values():
                f.write(json.dumps(opp.to_dict(), sort_keys=True, separators=(",", ":")) + "\n")
        tmp_path.replace(self.path)

    def get(self, opportunity_id: str) -> StrategyOpportunity | None:
        """Retrieve an opportunity by ID."""
        with self._lock:
            return self._opportunities.get(opportunity_id)

    def list_all(
        self,
        *,
        symbol: str | None = None,
        category: str | None = None,
        status: OpportunityStatus | str | None = None,
        min_priority: float | None = None,
    ) -> list[StrategyOpportunity]:
        """List opportunities matching optional filters, sorted by priority descending."""
        with self._lock:
            results = list(self._opportunities.values())

        if symbol:
            sym_clean = symbol.strip().upper()
            results = [r for r in results if sym_clean in r.affected_symbols]
        if category:
            cat_clean = category.strip().upper()
            results = [r for r in results if r.opportunity_category.upper() == cat_clean]
        if status:
            stat_val = status.value if isinstance(status, OpportunityStatus) else str(status).upper()
            results = [r for r in results if r.status.value == stat_val]
        if min_priority is not None:
            results = [r for r in results if r.priority_score >= min_priority]

        return sorted(results, key=lambda x: x.priority_score, reverse=True)

    def count(self) -> int:
        with self._lock:
            return len(self._opportunities)

    def summary(self) -> dict[str, Any]:
        """Produce an aggregated summary of all stored opportunities."""
        with self._lock:
            items = list(self._opportunities.values())

        by_status: dict[str, int] = defaultdict(int)
        by_category: dict[str, int] = defaultdict(int)
        total_priority = 0.0

        for it in items:
            by_status[it.status.value] += 1
            by_category[it.opportunity_category] += 1
            total_priority += it.priority_score

        avg_priority = round(total_priority / len(items), 4) if items else 0.0

        return {
            "total_opportunities": len(items),
            "by_status": dict(by_status),
            "by_category": dict(by_category),
            "average_priority": avg_priority,
            "storage_path": str(self.path),
        }

    def clear(self) -> None:
        """Clear memory and file (used for isolated tests)."""
        with self._lock:
            self._opportunities.clear()
            if self.path.exists():
                self.path.unlink()


class StrategyOpportunityDiscoveryEngine:
    """Unified coordinator for Phase 4.1 Opportunity Discovery & Ingestion.

    Integrates:
    1. Diagnostics Intake & Clustering (`OpportunityClusterer`)
    2. Empirical Research Correlation (`ResearchEvidenceCorrelator`)
    3. Multi-factor Deterministic Ranking (`OpportunityRankingEngine`)
    4. Persistent Thread-Safe Storage (`StrategyOpportunityStore`)
    """

    def __init__(
        self,
        *,
        store: StrategyOpportunityStore | None = None,
        clusterer: OpportunityClusterer | None = None,
        correlator: ResearchEvidenceCorrelator | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.store = store or StrategyOpportunityStore()
        self.clusterer = clusterer or OpportunityClusterer()
        self.correlator = correlator or ResearchEvidenceCorrelator()
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def discover(
        self,
        diagnostics: Sequence[TradeDiagnosisResult],
        knowledge_base: ResearchKnowledgeBase | None = None,
        *,
        as_of: datetime | None = None,
        persist: bool = True,
    ) -> list[StrategyOpportunity]:
        """Run the end-to-end opportunity discovery pipeline.

        Returns prioritized list of StrategyOpportunity records.
        """
        now = as_of or self.clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        # Step 1: Cluster diagnostics
        clusters = self.clusterer.cluster_diagnostics(diagnostics)
        if not clusters:
            return []

        discovered: list[StrategyOpportunity] = []

        for cluster in clusters:
            category = cluster["category"]
            symbol = cluster["symbol"]
            symbols = cluster["symbols"]
            count = cluster["count"]
            trade_ids = cluster["trade_ids"]
            pattern = cluster["pattern"]
            mechanism = cluster["mechanism"]
            first_seen = cluster["first_seen"]
            last_seen = cluster["last_seen"]
            recurrence_score = cluster["recurrence_score"]
            avg_confidence = cluster["avg_confidence"]

            # Step 2: Correlate with empirical research literature
            supporting, contradicting, support_score, contra_score = self.correlator.correlate(
                cluster,
                knowledge_base,
                as_of=now,
            )

            # Step 3: Multi-factor deterministic ranking
            priority = OpportunityRankingEngine.compute_priority(
                recurrence_score=recurrence_score,
                research_support_score=support_score,
                evidence_confidence=avg_confidence,
                contradiction_score=contra_score,
            )

            # Step 4: Determine status
            status = OpportunityRankingEngine.determine_status(
                occurrence_count=count,
                research_support_score=support_score,
                contradiction_score=contra_score,
                evidence_confidence=avg_confidence,
            )

            research_doc_ids = tuple(
                e["document_id"] for e in list(supporting) + list(contradicting)
            )

            fingerprint = compute_evidence_fingerprint(
                category=category,
                symbols=symbols,
                regimes=("UNKNOWN",),
                diagnostics=trade_ids,
                research_docs=research_doc_ids,
                pattern=pattern,
            )

            opp_id = f"OPP-{category}-{symbol}-{fingerprint[:12]}"
            title = f"{category} Mitigation / Exploitation Pattern ({symbol})"
            description = (
                f"Empirically observed {category} pattern across {count} trade outcomes "
                f"in {symbol}. Recurrence score: {recurrence_score:.2f}, Research support: {support_score:.2f}."
            )

            opportunity = StrategyOpportunity(
                opportunity_id=opp_id,
                title=title,
                description=description,
                opportunity_category=category,
                affected_symbols=symbols,
                market_regimes=("UNKNOWN",),
                relevant_timeframes=("5m",),
                originating_diagnostics=trade_ids,
                research_document_ids=research_doc_ids,
                synthesis_ids=(),
                supporting_evidence=supporting,
                contradictory_evidence=contradicting,
                observed_pattern=pattern,
                potential_market_mechanism=mechanism,
                occurrence_count=count,
                first_observed_at=first_seen,
                last_observed_at=last_seen,
                evidence_confidence=round(avg_confidence, 4),
                recurrence_score=round(recurrence_score, 4),
                research_support_score=round(support_score, 4),
                contradiction_score=round(contra_score, 4),
                priority_score=priority,
                evidence_fingerprint=fingerprint,
                source_fingerprints=tuple(f"SRC-{did}" for did in research_doc_ids),
                status=status,
                created_at=now,
                updated_at=now,
            )

            discovered.append(opportunity)

        # Sort by priority descending
        discovered.sort(key=lambda x: x.priority_score, reverse=True)

        if persist:
            self.store.save_batch(discovered)

        return discovered


__all__ = [
    "DEFAULT_OPPORTUNITY_STORE_PATH",
    "OpportunityClusterer",
    "OpportunityRankingEngine",
    "OpportunityStatus",
    "ResearchEvidenceCorrelator",
    "StrategyOpportunity",
    "StrategyOpportunityDiscoveryEngine",
    "StrategyOpportunityStore",
    "compute_evidence_fingerprint",
]
