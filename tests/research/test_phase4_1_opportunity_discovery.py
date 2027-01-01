"""Tests for Phase 4.1: Autonomous Strategy Opportunity Discovery & Evidence Ingestion Engine.

Verifies:
1. StrategyOpportunity dataclass contracts, validation, immutability, fingerprinting, and roundtrip serialization.
2. OpportunityClusterer grouping of trade diagnostics, noise suppression of single normal losses,
   and recurrence scoring.
3. ResearchEvidenceCorrelator correlation with research knowledge base, anti-lookahead temporal
   filtering (available_at <= as_of), and distinction between supporting and contradictory evidence.
4. OpportunityRankingEngine deterministic scoring, penalties for missing research or contradictions,
   and lifecycle status determination.
5. StrategyOpportunityStore persistence, atomic writes, thread safety, rehydration, and querying.
6. StrategyOpportunityDiscoveryEngine end-to-end orchestration.
7. Desktop HTTP endpoints: /api/opportunities, /api/opportunities/summary, /api/opportunities/{id},
   and /api/opportunities/{id}/evidence.
8. Safety invariants: live broker locked, Partition 4 untouched, no dynamic code execution.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
from typing import Any
import urllib.request
import urllib.error

import pytest

from analysis.outcome_diagnostics import (
    DiagnosticClassification,
    TradeDiagnosisResult,
)
from desktop.server import create_desktop_server
from research.contracts.models import ResearchDocument
from research.discovery.contracts import ResearchSourceType
from research.discovery.knowledge_base import ResearchKnowledgeBase
from research.hypothesis.opportunity import (
    DEFAULT_OPPORTUNITY_STORE_PATH,
    OpportunityClusterer,
    OpportunityRankingEngine,
    OpportunityStatus,
    ResearchEvidenceCorrelator,
    StrategyOpportunity,
    StrategyOpportunityDiscoveryEngine,
    StrategyOpportunityStore,
    compute_evidence_fingerprint,
)


def _make_diagnosis(
    trade_id: str = "T-001",
    symbol: str = "RELIANCE",
    classification: DiagnosticClassification = DiagnosticClassification.REGIME_MISMATCH,
    is_defect: bool = True,
    confidence: float = 0.85,
    net_pnl: float = -1200.0,
    analyzed_at: datetime | None = None,
    root_cause: str = "Breakout strategy executed in choppy sideways market regime.",
    suggested_improvement: str = "Add ADX > 25 regime confirmation before entering breakout.",
) -> TradeDiagnosisResult:
    now = analyzed_at or datetime.now(timezone.utc)
    return TradeDiagnosisResult(
        trade_id=trade_id,
        symbol=symbol,
        direction="LONG",
        net_pnl=net_pnl,
        gross_pnl=net_pnl + 50.0,
        fees=35.0,
        slippage=15.0,
        classification=classification,
        is_defect=is_defect,
        root_cause_hypothesis=root_cause,
        supporting_evidence=("Regime sideways consolidation",),
        contradictory_evidence=(),
        confidence_score=confidence,
        suggested_improvement=suggested_improvement,
        validation_requirements=("Validate ADX filter on historical 5m bars",),
        analyzed_at=now,
    )


def _make_research_doc(
    doc_id: str,
    title: str,
    content: str,
    symbols: tuple[str, ...] = ("RELIANCE",),
    available_at: datetime | None = None,
    credibility: float = 0.80,
    source_type: str = ResearchSourceType.ARXIV.value,
) -> ResearchDocument:
    now = available_at or datetime.now(timezone.utc)
    return ResearchDocument(
        document_id=doc_id,
        source_id="TEST-SOURCE",
        external_id=f"https://arxiv.org/abs/{doc_id}",
        title=title,
        content=content,
        published_at=now - timedelta(days=1),
        observed_at=now - timedelta(hours=2),
        processed_at=now - timedelta(hours=1),
        available_at=now,
        symbols=symbols,
        entities=("NSE",),
        metadata={"credibility_score": credibility, "source_type": source_type},
    )


# =============================================================================
# 1. Contract & Model Tests
# =============================================================================

class TestStrategyOpportunityContract:
    """Test StrategyOpportunity creation, invariants, fingerprinting, and serialization."""

    def test_opportunity_instantiation_and_immutability(self) -> None:
        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-001",
            title="ADX Filter for RELIANCE",
            description="Empirical regime mismatch mitigation",
            opportunity_category="REGIME_MISMATCH",
            affected_symbols=("RELIANCE",),
            market_regimes=("SIDEWAYS",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-001", "T-002"),
            research_document_ids=("DOC-101",),
            synthesis_ids=(),
            supporting_evidence=({"doc_id": "DOC-101"},),
            contradictory_evidence=(),
            observed_pattern="Choppy breakdown",
            potential_market_mechanism="Mean reversion dominance in low trend regime",
            occurrence_count=2,
            first_observed_at=now - timedelta(days=1),
            last_observed_at=now,
            evidence_confidence=0.85,
            recurrence_score=0.50,
            research_support_score=0.70,
            contradiction_score=0.0,
            priority_score=0.65,
            evidence_fingerprint="abc123def456",
            source_fingerprints=("SRC-DOC-101",),
            status=OpportunityStatus.VALIDATED,
            created_at=now,
            updated_at=now,
        )

        assert opp.opportunity_id == "OPP-001"
        assert opp.status == OpportunityStatus.VALIDATED
        assert opp.priority_score == 0.65

        # Immutability check
        with pytest.raises(FrozenInstanceError):
            opp.priority_score = 0.99  # type: ignore

    def test_invalid_contracts_raise(self) -> None:
        now = datetime.now(timezone.utc)
        base_kwargs = dict(
            opportunity_id="OPP-001",
            title="Valid Title",
            description="Valid Description",
            opportunity_category="REGIME_MISMATCH",
            affected_symbols=("RELIANCE",),
            market_regimes=("SIDEWAYS",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-001",),
            research_document_ids=(),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="Pattern",
            potential_market_mechanism="Mechanism",
            occurrence_count=1,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.80,
            recurrence_score=0.50,
            research_support_score=0.50,
            contradiction_score=0.0,
            priority_score=0.60,
            evidence_fingerprint="fp123",
            source_fingerprints=(),
            status=OpportunityStatus.NEW,
            created_at=now,
            updated_at=now,
        )

        # Empty opportunity_id
        kw = dict(base_kwargs, opportunity_id="")
        with pytest.raises(ValueError, match="opportunity_id"):
            StrategyOpportunity(**kw)

        # Empty title
        kw = dict(base_kwargs, title="   ")
        with pytest.raises(ValueError, match="title"):
            StrategyOpportunity(**kw)

        # Score out of bounds (> 1.0)
        kw = dict(base_kwargs, priority_score=1.5)
        with pytest.raises(ValueError, match="priority_score"):
            StrategyOpportunity(**kw)

        # Score out of bounds (< 0.0)
        kw = dict(base_kwargs, research_support_score=-0.1)
        with pytest.raises(ValueError, match="research_support_score"):
            StrategyOpportunity(**kw)

        # occurrence_count < 1
        kw = dict(base_kwargs, occurrence_count=0)
        with pytest.raises(ValueError, match="occurrence_count"):
            StrategyOpportunity(**kw)

        # Naive datetime
        kw = dict(base_kwargs, created_at=datetime.now())
        with pytest.raises(ValueError, match="timezone-aware"):
            StrategyOpportunity(**kw)

    def test_deterministic_evidence_fingerprint(self) -> None:
        fp1 = compute_evidence_fingerprint(
            category="REGIME_MISMATCH",
            symbols=["reliance", "infy"],
            regimes=["sideways"],
            diagnostics=["T-001", "T-002"],
            research_docs=["DOC-1", "DOC-2"],
            pattern="Breakout failure in sideways",
        )
        # Same values in different order or case should yield identical fingerprint
        fp2 = compute_evidence_fingerprint(
            category="regime_mismatch",
            symbols=["INFY", "RELIANCE"],
            regimes=["SIDEWAYS"],
            diagnostics=["T-002", "T-001"],
            research_docs=["DOC-2", "DOC-1"],
            pattern="Breakout failure in sideways",
        )
        assert fp1 == fp2
        assert len(fp1) == 64

        # Different pattern yields different fingerprint
        fp3 = compute_evidence_fingerprint(
            category="REGIME_MISMATCH",
            symbols=["reliance", "infy"],
            regimes=["sideways"],
            diagnostics=["T-001", "T-002"],
            research_docs=["DOC-1", "DOC-2"],
            pattern="Different pattern",
        )
        assert fp1 != fp3

    def test_serialization_roundtrip(self) -> None:
        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-RT-01",
            title="Roundtrip Test",
            description="Roundtrip description",
            opportunity_category="POOR_ENTRY_TIMING",
            affected_symbols=("TCS",),
            market_regimes=("UNKNOWN",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-100",),
            research_document_ids=("DOC-99",),
            synthesis_ids=(),
            supporting_evidence=({"key": "val"},),
            contradictory_evidence=(),
            observed_pattern="Entry at exhaustion",
            potential_market_mechanism="Liquidity absorption",
            occurrence_count=3,
            first_observed_at=now - timedelta(hours=3),
            last_observed_at=now,
            evidence_confidence=0.75,
            recurrence_score=0.70,
            research_support_score=0.60,
            contradiction_score=0.05,
            priority_score=0.62,
            evidence_fingerprint="fprint999",
            source_fingerprints=("SRC-DOC-99",),
            status=OpportunityStatus.VALIDATED,
            created_at=now,
            updated_at=now,
        )

        d = opp.to_dict()
        assert isinstance(d, dict)
        assert d["status"] == "VALIDATED"
        assert d["first_observed_at"] == opp.first_observed_at.isoformat()

        # Reconstruct
        reconstructed = StrategyOpportunity.from_dict(d)
        assert reconstructed == opp


# =============================================================================
# 2. Diagnostic Clustering Tests
# =============================================================================

class TestOpportunityClusterer:
    """Test clustering of trade diagnostics, noise filtering, and recurrence logic."""

    def test_noise_suppression_single_normal_loss(self) -> None:
        clusterer = OpportunityClusterer(min_recurrence_for_opportunity=2)
        normal_loss = _make_diagnosis(
            trade_id="T-NORM-1",
            symbol="INFY",
            classification=DiagnosticClassification.STATISTICAL_NORMAL_LOSS,
            is_defect=False,
            confidence=0.90,
        )
        # A single normal loss is not an opportunity, it's expected variance
        clusters = clusterer.cluster_diagnostics([normal_loss])
        assert len(clusters) == 0

    def test_recurrent_normal_losses_cluster(self) -> None:
        clusterer = OpportunityClusterer(min_recurrence_for_opportunity=2)
        diag1 = _make_diagnosis(
            trade_id="T-NORM-1",
            symbol="INFY",
            classification=DiagnosticClassification.STATISTICAL_NORMAL_LOSS,
            is_defect=False,
        )
        diag2 = _make_diagnosis(
            trade_id="T-NORM-2",
            symbol="INFY",
            classification=DiagnosticClassification.STATISTICAL_NORMAL_LOSS,
            is_defect=False,
        )
        # Recurrent losses (count >= 2) form a cluster for empirical review
        clusters = clusterer.cluster_diagnostics([diag1, diag2])
        assert len(clusters) == 1
        assert clusters[0]["count"] == 2
        assert clusters[0]["recurrence_score"] == 0.50
        assert clusters[0]["trade_ids"] == ("T-NORM-1", "T-NORM-2")

    def test_structural_defect_clusters_even_single(self) -> None:
        clusterer = OpportunityClusterer(min_recurrence_for_opportunity=2)
        defect = _make_diagnosis(
            trade_id="T-DEFECT-1",
            symbol="RELIANCE",
            classification=DiagnosticClassification.EXECUTION_COST_DRAG,
            is_defect=True,
            confidence=0.85,
        )
        # Defect trade forms cluster even with count=1 because is_defect=True
        clusters = clusterer.cluster_diagnostics([defect])
        assert len(clusters) == 1
        assert clusters[0]["is_defect"] is True
        assert clusters[0]["count"] == 1
        assert clusters[0]["recurrence_score"] == 0.25

    def test_multi_symbol_and_multi_category_separation(self) -> None:
        clusterer = OpportunityClusterer()
        d1 = _make_diagnosis("T-1", "RELIANCE", DiagnosticClassification.REGIME_MISMATCH, is_defect=True)
        d2 = _make_diagnosis("T-2", "RELIANCE", DiagnosticClassification.REGIME_MISMATCH, is_defect=True)
        d3 = _make_diagnosis("T-3", "TCS", DiagnosticClassification.REGIME_MISMATCH, is_defect=True)
        d4 = _make_diagnosis("T-4", "RELIANCE", DiagnosticClassification.POOR_ENTRY_TIMING, is_defect=True)

        clusters = clusterer.cluster_diagnostics([d1, d2, d3, d4])
        # Expected:
        # 1. (REGIME_MISMATCH, RELIANCE) with count 2
        # 2. (REGIME_MISMATCH, TCS) with count 1
        # 3. (POOR_ENTRY_TIMING, RELIANCE) with count 1
        assert len(clusters) == 3

        reliance_regime = next(c for c in clusters if c["symbol"] == "RELIANCE" and c["category"] == "REGIME_MISMATCH")
        assert reliance_regime["count"] == 2
        assert reliance_regime["recurrence_score"] == 0.50


# =============================================================================
# 3. Research Evidence Correlator Tests
# =============================================================================

class TestResearchEvidenceCorrelator:
    """Test correlation with research knowledge base, anti-lookahead causality, and polarity."""

    def test_correlate_supporting_evidence(self, tmp_path: Path) -> None:
        kb_path = tmp_path / "research_kb.jsonl"
        kb = ResearchKnowledgeBase(storage_path=kb_path)

        now = datetime.now(timezone.utc)
        doc = _make_research_doc(
            doc_id="ARXIV-001",
            title="ADX and Regime Filtering for NSE Equities",
            content="Empirical study shows adding ADX regime filter mitigates false breakouts in RELIANCE.",
            symbols=("RELIANCE",),
            available_at=now - timedelta(days=2),
            credibility=0.85,
        )
        kb.add_document(doc)

        cluster = {
            "symbol": "RELIANCE",
            "category": "REGIME_MISMATCH",
            "pattern": "Cluster of trades classified as REGIME_MISMATCH for RELIANCE",
        }

        correlator = ResearchEvidenceCorrelator()
        supporting, contradicting, support_score, contra_score = correlator.correlate(
            cluster, kb, as_of=now
        )

        assert len(supporting) == 1
        assert supporting[0]["document_id"] == "ARXIV-001"
        assert supporting[0]["polarity"] == "SUPPORT"
        assert support_score > 0.30
        assert contra_score == 0.0

    def test_correlate_contradictory_evidence(self, tmp_path: Path) -> None:
        kb_path = tmp_path / "research_kb.jsonl"
        kb = ResearchKnowledgeBase(storage_path=kb_path)

        now = datetime.now(timezone.utc)
        doc = _make_research_doc(
            doc_id="ARXIV-CONTRA-1",
            title="Spurious Alpha and Overfitting in Technical Breakout Rules Across Market Regimes",
            content="Evidence that breakout filters on RELIANCE suffer from curve fit and overfit with no alpha across regimes.",
            symbols=("RELIANCE",),
            available_at=now - timedelta(days=2),
            credibility=0.90,
        )
        kb.add_document(doc)

        cluster = {
            "symbol": "RELIANCE",
            "category": "REGIME_MISMATCH",
            "pattern": "Breakout pattern in RELIANCE",
        }

        correlator = ResearchEvidenceCorrelator()
        supporting, contradicting, support_score, contra_score = correlator.correlate(
            cluster, kb, as_of=now
        )

        assert len(contradicting) == 1
        assert contradicting[0]["polarity"] == "CONTRADICT"
        assert contra_score > 0.30

    def test_anti_lookahead_temporal_leakage_rejected(self, tmp_path: Path) -> None:
        kb_path = tmp_path / "research_kb.jsonl"
        kb = ResearchKnowledgeBase(storage_path=kb_path)

        now = datetime.now(timezone.utc)
        # Future-dated research document (published or available after as_of cutoff)
        future_doc = _make_research_doc(
            doc_id="ARXIV-FUTURE-1",
            title="Future Research on RELIANCE",
            content="Analysis of RELIANCE breakout performance.",
            symbols=("RELIANCE",),
            available_at=now + timedelta(days=2),
        )
        kb.add_document(future_doc)

        cluster = {
            "symbol": "RELIANCE",
            "category": "REGIME_MISMATCH",
            "pattern": "Pattern in RELIANCE",
        }

        correlator = ResearchEvidenceCorrelator()
        supporting, contradicting, support_score, contra_score = correlator.correlate(
            cluster, kb, as_of=now
        )

        # Future document MUST be excluded
        assert len(supporting) == 0
        assert len(contradicting) == 0
        assert support_score == 0.0
        assert contra_score == 0.0

    def test_none_knowledge_base_returns_zeros(self) -> None:
        correlator = ResearchEvidenceCorrelator()
        sup, con, s_score, c_score = correlator.correlate({"symbol": "TCS"}, None)
        assert sup == ()
        assert con == ()
        assert s_score == 0.0
        assert c_score == 0.0


# =============================================================================
# 4. Ranking Engine Tests
# =============================================================================

class TestOpportunityRankingEngine:
    """Test deterministic ranking calculations, penalties, and status assignment."""

    def test_priority_score_deterministic_formula(self) -> None:
        # Formula: 0.35 * recurrence + 0.35 * support + 0.20 * confidence - 0.10 * contradiction
        # 0.35 * 0.50 + 0.35 * 0.70 + 0.20 * 0.80 - 0.10 * 0.10
        # = 0.175 + 0.245 + 0.160 - 0.010 = 0.570
        priority = OpportunityRankingEngine.compute_priority(
            recurrence_score=0.50,
            research_support_score=0.70,
            evidence_confidence=0.80,
            contradiction_score=0.10,
        )
        assert abs(priority - 0.570) < 1e-4

    def test_priority_clamping(self) -> None:
        # High contradiction dampening
        low = OpportunityRankingEngine.compute_priority(
            recurrence_score=0.0,
            research_support_score=0.0,
            evidence_confidence=0.0,
            contradiction_score=1.0,
        )
        assert low == 0.0

        # Maximum possible
        high = OpportunityRankingEngine.compute_priority(
            recurrence_score=1.0,
            research_support_score=1.0,
            evidence_confidence=1.0,
            contradiction_score=0.0,
        )
        assert high <= 1.0

    def test_missing_research_penalizes_priority(self) -> None:
        # With research support:
        p_with_research = OpportunityRankingEngine.compute_priority(
            recurrence_score=0.50,
            research_support_score=0.80,
            evidence_confidence=0.80,
            contradiction_score=0.0,
        )
        # Without research support (0.0):
        p_without_research = OpportunityRankingEngine.compute_priority(
            recurrence_score=0.50,
            research_support_score=0.0,
            evidence_confidence=0.80,
            contradiction_score=0.0,
        )
        assert p_without_research < p_with_research
        assert abs(p_with_research - p_without_research - (0.35 * 0.80)) < 1e-4

    def test_lifecycle_status_assignment(self) -> None:
        # High contradiction
        status = OpportunityRankingEngine.determine_status(
            occurrence_count=3,
            research_support_score=0.30,
            contradiction_score=0.60,
            evidence_confidence=0.80,
        )
        assert status == OpportunityStatus.CONTRADICTED

        # Validated: recurrence >= 2, support >= 0.35, confidence >= 0.60
        status = OpportunityRankingEngine.determine_status(
            occurrence_count=3,
            research_support_score=0.50,
            contradiction_score=0.0,
            evidence_confidence=0.80,
        )
        assert status == OpportunityStatus.VALIDATED

        # Insufficient evidence: low support and single occurrence
        status = OpportunityRankingEngine.determine_status(
            occurrence_count=1,
            research_support_score=0.10,
            contradiction_score=0.0,
            evidence_confidence=0.70,
        )
        assert status == OpportunityStatus.INSUFFICIENT_EVIDENCE

        # Evidence pending: recurrent but awaiting research literature
        status = OpportunityRankingEngine.determine_status(
            occurrence_count=3,
            research_support_score=0.10,
            contradiction_score=0.0,
            evidence_confidence=0.70,
        )
        assert status == OpportunityStatus.EVIDENCE_PENDING


# =============================================================================
# 5. Store & Persistence Tests
# =============================================================================

class TestStrategyOpportunityStore:
    """Test persistence, atomic saving, rehydration, and querying."""

    def test_store_lifecycle_and_rehydration(self, tmp_path: Path) -> None:
        store_path = tmp_path / "opportunities.jsonl"
        store1 = StrategyOpportunityStore(storage_path=store_path)

        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-STORE-1",
            title="Store Test Opportunity",
            description="Testing disk persistence",
            opportunity_category="REGIME_MISMATCH",
            affected_symbols=("RELIANCE",),
            market_regimes=("SIDEWAYS",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-01",),
            research_document_ids=("DOC-01",),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="Pattern",
            potential_market_mechanism="Mechanism",
            occurrence_count=2,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.80,
            recurrence_score=0.50,
            research_support_score=0.60,
            contradiction_score=0.0,
            priority_score=0.65,
            evidence_fingerprint="fp-store-1",
            source_fingerprints=(),
            status=OpportunityStatus.VALIDATED,
            created_at=now,
            updated_at=now,
        )

        store1.save(opp)
        assert store1.count() == 1
        assert store1.get("OPP-STORE-1") is not None

        # Rehydrate into brand new store instance from same path
        store2 = StrategyOpportunityStore(storage_path=store_path)
        assert store2.count() == 1
        loaded = store2.get("OPP-STORE-1")
        assert loaded is not None
        assert loaded.opportunity_id == opp.opportunity_id
        assert loaded.title == opp.title
        assert loaded.status == OpportunityStatus.VALIDATED

    def test_store_query_filtering(self, tmp_path: Path) -> None:
        store_path = tmp_path / "opportunities_query.jsonl"
        store = StrategyOpportunityStore(storage_path=store_path)

        now = datetime.now(timezone.utc)
        opp1 = StrategyOpportunity(
            opportunity_id="OPP-REL-1",
            title="Reliance Trend",
            description="",
            opportunity_category="REGIME_MISMATCH",
            affected_symbols=("RELIANCE",),
            market_regimes=("SIDEWAYS",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-1",),
            research_document_ids=(),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="",
            potential_market_mechanism="",
            occurrence_count=2,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.80,
            recurrence_score=0.50,
            research_support_score=0.60,
            contradiction_score=0.0,
            priority_score=0.75,
            evidence_fingerprint="fp1",
            source_fingerprints=(),
            status=OpportunityStatus.VALIDATED,
            created_at=now,
            updated_at=now,
        )
        opp2 = StrategyOpportunity(
            opportunity_id="OPP-TCS-1",
            title="TCS Reversal",
            description="",
            opportunity_category="TREND_REVERSAL",
            affected_symbols=("TCS",),
            market_regimes=("BULLISH",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-2",),
            research_document_ids=(),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="",
            potential_market_mechanism="",
            occurrence_count=1,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.70,
            recurrence_score=0.25,
            research_support_score=0.20,
            contradiction_score=0.0,
            priority_score=0.35,
            evidence_fingerprint="fp2",
            source_fingerprints=(),
            status=OpportunityStatus.INSUFFICIENT_EVIDENCE,
            created_at=now,
            updated_at=now,
        )

        store.save_batch([opp1, opp2])

        # Filter by symbol
        rel_list = store.list_all(symbol="RELIANCE")
        assert len(rel_list) == 1
        assert rel_list[0].opportunity_id == "OPP-REL-1"

        # Filter by category
        rev_list = store.list_all(category="TREND_REVERSAL")
        assert len(rev_list) == 1
        assert rev_list[0].opportunity_id == "OPP-TCS-1"

        # Filter by status
        val_list = store.list_all(status=OpportunityStatus.VALIDATED)
        assert len(val_list) == 1

        # Filter by min_priority
        high_prio = store.list_all(min_priority=0.50)
        assert len(high_prio) == 1
        assert high_prio[0].opportunity_id == "OPP-REL-1"

        # Summary check
        summ = store.summary()
        assert summ["total_opportunities"] == 2
        assert summ["by_status"]["VALIDATED"] == 1
        assert summ["by_status"]["INSUFFICIENT_EVIDENCE"] == 1
        assert summ["average_priority"] == round((0.75 + 0.35) / 2, 4)


# =============================================================================
# 6. Discovery Engine End-to-End Orchestration Tests
# =============================================================================

class TestStrategyOpportunityDiscoveryEngine:
    """Test unified coordinator pipeline from diagnostics to ranked opportunities."""

    def test_end_to_end_discovery_pipeline(self, tmp_path: Path) -> None:
        kb_path = tmp_path / "research_kb.jsonl"
        opp_path = tmp_path / "opportunities.jsonl"

        kb = ResearchKnowledgeBase(storage_path=kb_path)
        now = datetime.now(timezone.utc)

        # Ingest relevant research into KB
        kb.add_document(_make_research_doc(
            doc_id="DOC-RELIANCE-ADX",
            title="ADX Filters in Choppy Indian Markets",
            content="Study confirms ADX regime filters significantly reduce regime mismatch losses in RELIANCE equities.",
            symbols=("RELIANCE",),
            available_at=now - timedelta(days=1),
            credibility=0.88,
        ))

        store = StrategyOpportunityStore(storage_path=opp_path)
        engine = StrategyOpportunityDiscoveryEngine(store=store)

        # Two recurring REGIME_MISMATCH diagnoses for RELIANCE
        diag1 = _make_diagnosis(trade_id="T-01", symbol="RELIANCE", net_pnl=-800.0)
        diag2 = _make_diagnosis(trade_id="T-02", symbol="RELIANCE", net_pnl=-950.0)
        # One isolated normal loss for INFY (expected variance, suppressed)
        diag3 = _make_diagnosis(
            trade_id="T-03",
            symbol="INFY",
            classification=DiagnosticClassification.STATISTICAL_NORMAL_LOSS,
            is_defect=False,
        )

        opportunities = engine.discover(
            diagnostics=[diag1, diag2, diag3],
            knowledge_base=kb,
            as_of=now,
            persist=True,
        )

        # Exactly 1 opportunity created (RELIANCE), while INFY normal loss was filtered out
        assert len(opportunities) == 1
        opp = opportunities[0]
        assert "RELIANCE" in opp.affected_symbols
        assert opp.opportunity_category == "REGIME_MISMATCH"
        assert opp.occurrence_count == 2
        assert opp.research_support_score > 0.30
        assert opp.status == OpportunityStatus.VALIDATED
        assert opp.priority_score > 0.40

        # Verify persisted in store
        persisted = store.get(opp.opportunity_id)
        assert persisted is not None
        assert persisted.opportunity_id == opp.opportunity_id


# =============================================================================
# 7. Desktop HTTP Endpoints Tests
# =============================================================================

class TestDesktopOpportunityEndpoints:
    """Test read-only /api/opportunities endpoints on local desktop server."""

    @pytest.fixture
    def test_server(self, tmp_path: Path):
        store_path = tmp_path / "opportunities_api.jsonl"
        store = StrategyOpportunityStore(storage_path=store_path)

        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-TEST-ENDPOINT",
            title="API Endpoint Test Opportunity",
            description="Testing HTTP API read surface",
            opportunity_category="VOLATILITY_ESTIMATION_ERROR",
            affected_symbols=("HDFCBANK",),
            market_regimes=("HIGH_VOLATILITY",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-HDFC-1", "T-HDFC-2"),
            research_document_ids=("DOC-VOL-1",),
            synthesis_ids=(),
            supporting_evidence=({"document_id": "DOC-VOL-1", "title": "ATR Volatility Study"},),
            contradictory_evidence=(),
            observed_pattern="Stop breached by noise",
            potential_market_mechanism="ATR expansion",
            occurrence_count=2,
            first_observed_at=now - timedelta(hours=4),
            last_observed_at=now,
            evidence_confidence=0.82,
            recurrence_score=0.50,
            research_support_score=0.65,
            contradiction_score=0.0,
            priority_score=0.68,
            evidence_fingerprint="fp-hdfc-vol",
            source_fingerprints=("SRC-DOC-VOL-1",),
            status=OpportunityStatus.VALIDATED,
            created_at=now,
            updated_at=now,
        )
        store.save(opp)

        port = 18765
        server = create_desktop_server(
            host="127.0.0.1",
            port=port,
            index_html_path=Path("desktop/index.html"),
            opportunity_store=store,
        )

        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        yield port, store, opp

        server.shutdown()
        server.server_close()

    def test_get_opportunities_list_and_summary(self, test_server) -> None:
        port, store, opp = test_server
        base_url = f"http://127.0.0.1:{port}"

        # 1. GET /api/opportunities
        req = urllib.request.Request(f"{base_url}/api/opportunities")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["total"] == 1
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            assert len(data["opportunities"]) == 1
            assert data["opportunities"][0]["opportunity_id"] == "OPP-TEST-ENDPOINT"

        # 2. GET /api/opportunities/summary
        req = urllib.request.Request(f"{base_url}/api/opportunities/summary")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            assert data["summary"]["total_opportunities"] == 1
            assert data["summary"]["by_category"]["VOLATILITY_ESTIMATION_ERROR"] == 1

        # 3. GET /api/opportunities/{id}
        req = urllib.request.Request(f"{base_url}/api/opportunities/OPP-TEST-ENDPOINT")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["opportunity"]["opportunity_id"] == "OPP-TEST-ENDPOINT"
            assert data["authority"] == "OBSERVATION_ONLY"

        # 4. GET /api/opportunities/{id}/evidence
        req = urllib.request.Request(f"{base_url}/api/opportunities/OPP-TEST-ENDPOINT/evidence")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["opportunity_id"] == "OPP-TEST-ENDPOINT"
            assert data["evidence_fingerprint"] == "fp-hdfc-vol"
            assert "T-HDFC-1" in data["originating_diagnostics"]
            assert len(data["supporting_evidence"]) == 1

        # 5. GET /api/opportunities/{non_existent} -> 404
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/opportunities/NON-EXISTENT-ID")
        assert exc_info.value.code == 404

        # 6. GET /api/opportunities with symbol filter matching nothing
        req = urllib.request.Request(f"{base_url}/api/opportunities?symbol=NONEXISTENT")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["total"] == 0
            assert len(data["opportunities"]) == 0

        # 7. GET /api/opportunities with min_priority filter
        req = urllib.request.Request(f"{base_url}/api/opportunities?min_priority=0.99")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["total"] == 0


class TestStoreRobustnessAndConcurrency:
    """Test corrupted lines recovery, clearing, and multi-thread safety of StrategyOpportunityStore."""

    def test_corrupted_jsonl_line_recovery(self, tmp_path: Path) -> None:
        store_path = tmp_path / "corrupted_opportunities.jsonl"
        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-CORRUPT-TEST",
            title="Valid Opportunity",
            description="",
            opportunity_category="REGIME_MISMATCH",
            affected_symbols=("TCS",),
            market_regimes=("SIDEWAYS",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-1",),
            research_document_ids=(),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="",
            potential_market_mechanism="",
            occurrence_count=2,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.80,
            recurrence_score=0.50,
            research_support_score=0.50,
            contradiction_score=0.0,
            priority_score=0.60,
            evidence_fingerprint="fp-corrupt",
            source_fingerprints=(),
            status=OpportunityStatus.NEW,
            created_at=now,
            updated_at=now,
        )

        # Write valid line, corrupted line, then another valid line
        store_path.write_text(
            json.dumps(opp.to_dict()) + "\n"
            + "{INVALID_JSON_CORRUPTED_LINE}\n"
            + json.dumps(opp.to_dict()) + "\n",
            encoding="utf-8",
        )

        # Store should gracefully skip the corrupted line without crashing
        store = StrategyOpportunityStore(storage_path=store_path)
        assert store.count() == 1
        assert store.get("OPP-CORRUPT-TEST") is not None

    def test_store_clear(self, tmp_path: Path) -> None:
        store_path = tmp_path / "store_clear.jsonl"
        store = StrategyOpportunityStore(storage_path=store_path)
        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-CLR-1",
            title="Clear Me",
            description="",
            opportunity_category="POOR_ENTRY_TIMING",
            affected_symbols=("INFY",),
            market_regimes=("UNKNOWN",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-1",),
            research_document_ids=(),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="",
            potential_market_mechanism="",
            occurrence_count=2,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.70,
            recurrence_score=0.50,
            research_support_score=0.50,
            contradiction_score=0.0,
            priority_score=0.55,
            evidence_fingerprint="fp-clr",
            source_fingerprints=(),
            status=OpportunityStatus.NEW,
            created_at=now,
            updated_at=now,
        )
        store.save(opp)
        assert store.count() == 1
        assert store_path.exists()

        store.clear()
        assert store.count() == 0
        assert not store_path.exists()

    def test_concurrent_store_writes(self, tmp_path: Path) -> None:
        store_path = tmp_path / "concurrent_store.jsonl"
        store = StrategyOpportunityStore(storage_path=store_path)
        now = datetime.now(timezone.utc)

        def worker(idx: int) -> None:
            opp = StrategyOpportunity(
                opportunity_id=f"OPP-CONC-{idx}",
                title=f"Concurrent Opp {idx}",
                description="",
                opportunity_category="REGIME_MISMATCH",
                affected_symbols=(f"SYM{idx}",),
                market_regimes=("UNKNOWN",),
                relevant_timeframes=("5m",),
                originating_diagnostics=(f"T-{idx}",),
                research_document_ids=(),
                synthesis_ids=(),
                supporting_evidence=(),
                contradictory_evidence=(),
                observed_pattern="",
                potential_market_mechanism="",
                occurrence_count=2,
                first_observed_at=now,
                last_observed_at=now,
                evidence_confidence=0.75,
                recurrence_score=0.50,
                research_support_score=0.50,
                contradiction_score=0.0,
                priority_score=0.55,
                evidence_fingerprint=f"fp-conc-{idx}",
                source_fingerprints=(),
                status=OpportunityStatus.NEW,
                created_at=now,
                updated_at=now,
            )
            store.save(opp)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert store.count() == 10

    def test_engine_empty_diagnostics_returns_empty(self) -> None:
        engine = StrategyOpportunityDiscoveryEngine()
        res = engine.discover([])
        assert res == []


# =============================================================================
# 8. Governance & Safety Boundary Tests
# =============================================================================

class TestSafetyAndGovernanceInvariants:
    """Verify Phase 4.1 maintains strict governance boundaries."""

    def test_live_broker_locked_and_read_only(self) -> None:
        import os
        from trading.risk.engine import RiskConfig

        # Invariant 1: STOCK_BOT_LIVE_BROKER_ENABLED is false
        live_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        assert live_env in ("false", "0", "no")

        # Invariant 2: allow_resize is False
        risk_cfg = RiskConfig()
        assert risk_cfg.allow_resize is False

    def test_partition_4_sealed(self) -> None:
        # Verify Partition 4 remains sealed and pristine
        from candidate_improvement.holdout_guard import (
            HoldoutGuard,
            HoldoutViolationError,
            ResearchWorkflowMode,
            SEALED_HOLDOUT_END,
            SEALED_HOLDOUT_PARTITION_ID,
            SEALED_HOLDOUT_START,
        )
        assert SEALED_HOLDOUT_PARTITION_ID == "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"

        # Attempting discovery or optimization on P4 MUST raise HoldoutViolationError
        with pytest.raises(HoldoutViolationError):
            HoldoutGuard.check_access(
                start=SEALED_HOLDOUT_START,
                end=SEALED_HOLDOUT_END,
                workflow_mode=ResearchWorkflowMode.DISCOVERY,
            )

    def test_zero_dynamic_code_execution(self) -> None:
        # Verify opportunity discovery does not use eval or exec
        import inspect
        import research.hypothesis.opportunity as opp_mod

        src = inspect.getsource(opp_mod)
        assert "eval(" not in src
        assert "exec(" not in src
