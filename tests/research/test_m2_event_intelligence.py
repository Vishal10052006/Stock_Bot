"""Comprehensive unit, integration, and point-in-time causality tests for Module M2: Event Intelligence & Sentiment."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest

from research.contracts.models import EventType, ResearchDocument, ResearchEvent
from research.events.clustering import EventClusterer
from research.events.extractor import FinancialEventExtractor
from research.events.quantity_parser import parse_financial_quantities
from research.events.scoring import EventImportanceScorer, EventNoveltyScorer
from research.events.taxonomy import (
    EventCategory,
    EventSubtype,
    FinancialQuantity,
    category_to_event_type,
)
from research.integration.context import ResearchContextBuilder
from research.live.runtime import LiveResearchCache
from research.providers.base import ResearchProvider
from research.sentiment.engine import (
    FinancialSentimentEngine,
    SentimentLabel,
)
from research.storage.event_store import JsonlEventStore
from workers.sentiment_worker import SentimentWorker

UTC = timezone.utc


# ============================================================================
# 1. Taxonomy & Contracts
# ============================================================================

def test_taxonomy_categories_and_mapping():
    assert len(EventCategory) == 14
    assert category_to_event_type(EventCategory.EARNINGS) == EventType.EARNINGS
    assert category_to_event_type(EventCategory.DIVIDENDS_CORPORATE_ACTIONS) == EventType.CORPORATE_ACTION
    assert category_to_event_type(EventCategory.REGULATORY_POLICY) == EventType.REGULATORY
    assert category_to_event_type(EventCategory.LITIGATION_DISPUTES) == EventType.LITIGATION
    assert category_to_event_type(EventCategory.ORDERS_CONTRACTS) == EventType.ORDER_CONTRACT
    assert category_to_event_type(EventCategory.UNCLASSIFIED) == EventType.UNCLASSIFIED


def test_financial_quantity_roundtrip():
    q = FinancialQuantity(
        metric="net_profit",
        value=1250.5,
        unit="crore",
        currency="INR",
        period="Q2",
        is_estimate=False,
        direction="UP",
    )
    d = q.to_dict()
    reconstructed = FinancialQuantity.from_dict(d)
    assert reconstructed == q
    assert reconstructed.value == 1250.5
    assert reconstructed.direction == "UP"


# ============================================================================
# 2. Financial Quantity Parser
# ============================================================================

def test_quantity_parser_inr_crores_and_lakhs():
    text = "Tata Motors bagged order worth Rs 1,450 crore and capex of Rs 85 lakh."
    quantities = parse_financial_quantities(text)
    assert len(quantities) >= 2
    order_q = next(q for q in quantities if q.unit == "crore")
    assert order_q.value == 1450.0
    assert order_q.currency == "INR"

    lakh_q = next(q for q in quantities if q.unit == "lakh")
    assert lakh_q.value == 85.0


def test_quantity_parser_percentages_and_basis_points():
    text = "Infosys Q2 net profit surged 14.5% YoY while RBI hikes repo rate by 25 bps."
    quantities = parse_financial_quantities(text)
    pct_q = next(q for q in quantities if q.unit == "%")
    assert pct_q.value == 14.5
    assert pct_q.period == "YOY"
    assert pct_q.direction == "UP"

    bps_q = next(q for q in quantities if q.unit == "bps")
    assert bps_q.value == 25.0
    assert bps_q.metric == "rate_change_bps"


def test_quantity_parser_dividend_per_share():
    text = "ITC board declared interim dividend of Rs 8.50 per share."
    quantities = parse_financial_quantities(text)
    assert len(quantities) >= 1
    div_q = next(q for q in quantities if q.unit == "rs_per_share")
    assert div_q.value == 8.5
    assert div_q.metric == "dividend_per_share"


# ============================================================================
# 3. Financial Sentiment Engine
# ============================================================================

def test_sentiment_engine_positive_beat():
    engine = FinancialSentimentEngine()
    analysis = engine.analyze_text("Reliance Q2 net profit beats estimates with record revenue and margin expansion.")
    assert analysis.label == SentimentLabel.POSITIVE.value
    assert analysis.score > 0.4
    assert analysis.confidence > 0.5
    assert not analysis.is_negated


def test_sentiment_engine_negative_regulatory():
    engine = FinancialSentimentEngine()
    analysis = engine.analyze_text("SEBI penalty imposed on promoter following forensic audit and auditor resignation.")
    assert analysis.label == SentimentLabel.NEGATIVE.value
    assert analysis.score < -0.4
    assert analysis.confidence > 0.5


def test_sentiment_engine_negation_and_banking_dynamics():
    engine = FinancialSentimentEngine()
    # "loss narrowed" is positive improvement
    a1 = engine.analyze_text("Zomato quarterly loss narrowed significantly as operating metrics improved.")
    assert a1.label == SentimentLabel.POSITIVE.value
    assert a1.score > 0.2

    # "slippages fell" is positive for banks
    a2 = engine.analyze_text("SBI gross NPA improved as slippages fell across corporate books.")
    assert a2.label == SentimentLabel.POSITIVE.value
    assert a2.score > 0.2

    # "failed to meet" is negative
    a3 = engine.analyze_text("Company failed to meet growth targets.")
    assert a3.label == SentimentLabel.NEGATIVE.value
    assert a3.score < -0.2


def test_sentiment_engine_mixed_and_empty():
    engine = FinancialSentimentEngine()
    # Empty
    empty_res = engine.analyze_text("   ")
    assert empty_res.label == SentimentLabel.UNAVAILABLE.value
    assert empty_res.score == 0.0
    assert empty_res.confidence == 0.0

    # Conflicting / Mixed
    mixed_res = engine.analyze_text("Company posted record high revenue jump but net profit plunged due to heavy losses and penalty.")
    assert mixed_res.label == SentimentLabel.MIXED.value
    assert mixed_res.positive_score > 0.5
    assert mixed_res.negative_score > 0.5


# ============================================================================
# 4. Financial Event Extractor
# ============================================================================

def test_event_extractor_earnings_and_quantities():
    extractor = FinancialEventExtractor()
    t = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    doc = ResearchDocument(
        document_id="doc-infy-1",
        source_id="news-et",
        external_id="et-100",
        title="Infosys Q2 PAT surges 12% to Rs 6,500 crore, beats street",
        content="Infosys reported strong Q2 financial results with net profit surging 12% YoY to Rs 6,500 crore.",
        published_at=t,
        observed_at=t,
        processed_at=t,
        available_at=t,
        symbols=("INFY",),
        entities=("Infosys Limited",),
    )

    events = extractor.extract(doc)
    assert len(events) >= 1
    ev = events[0]
    assert ev.document_id == "doc-infy-1"
    assert ev.symbol == "INFY"
    assert ev.event_type == EventType.EARNINGS
    assert ev.attributes["category"] == EventCategory.EARNINGS.value
    assert ev.attributes["sentiment_label"] == SentimentLabel.POSITIVE.value
    assert ev.attributes["sentiment_score"] > 0.2
    assert len(ev.attributes["quantities"]) >= 1
    assert ev.importance >= 0.7


def test_event_extractor_rumor_detection():
    extractor = FinancialEventExtractor()
    t = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    doc = ResearchDocument(
        document_id="doc-rumor-1",
        source_id="news-buzz",
        external_id="buzz-99",
        title="Sources say Tata Sons in talks for major acquisition",
        content="Market speculation and sources say Tata Sons is exploring an unconfirmed acquisition.",
        published_at=t,
        observed_at=t,
        processed_at=t,
        available_at=t,
        symbols=("TATAMOTORS",),
    )

    events = extractor.extract(doc)
    assert len(events) >= 1
    ev = events[0]
    assert ev.attributes["is_rumor"] is True
    assert ev.attributes["is_confirmed"] is False
    assert ev.importance < 0.6  # Rumor discount applied


# ============================================================================
# 5. Importance and Novelty Scoring
# ============================================================================

def test_importance_scorer_regulatory_vs_routine():
    high = EventImportanceScorer.score(
        category=EventCategory.REGULATORY_POLICY,
        subtype=EventSubtype.SEBI_ORDER,
        quantities=(),
        is_rumor=False,
    )
    assert high >= 0.90

    low = EventImportanceScorer.score(
        category=EventCategory.ANALYST_RATINGS,
        subtype=EventSubtype.ANALYST_UPGRADE,
        quantities=(),
        is_rumor=False,
    )
    assert low < 0.50


def test_novelty_scorer_decay():
    t0 = datetime(2026, 10, 12, 8, 0, tzinfo=UTC)
    fp = "EARNINGS:Q2:RELIANCE"

    # 1st observation -> 1.0
    s1 = EventNoveltyScorer.score(event_time=t0, event_fingerprint=fp, prior_fingerprints=())
    assert s1 == 1.0

    # 2nd observation -> 0.40
    priors = [(t0, fp)]
    s2 = EventNoveltyScorer.score(event_time=t0 + timedelta(minutes=10), event_fingerprint=fp, prior_fingerprints=priors)
    assert s2 == 0.40

    # 3rd observation -> 0.20
    priors.append((t0 + timedelta(minutes=10), fp))
    s3 = EventNoveltyScorer.score(event_time=t0 + timedelta(minutes=20), event_fingerprint=fp, prior_fingerprints=priors)
    assert s3 == 0.20


# ============================================================================
# 6. Syndicated Clustering and Conflict Detection
# ============================================================================

def test_event_clustering_and_conflict_detection():
    t1 = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    t2 = datetime(2026, 10, 12, 9, 15, tzinfo=UTC)

    # Source A reports positive earnings beat
    ev1 = ResearchEvent(
        event_id="ev-1",
        document_id="doc-1",
        event_type=EventType.EARNINGS,
        symbol="TCS",
        event_time=t1,
        available_at=t1,
        importance=0.8,
        confidence=0.8,
        evidence="net profit beat estimates",
        attributes={
            "category": EventCategory.EARNINGS.value,
            "subtype": EventSubtype.EARNINGS_BEAT.value,
            "source_id": "economic-times",
            "sentiment_score": 0.75,
            "quantities": [{"metric": "pat", "value": 12000.0}],
        },
    )

    # Source B reports conflicting negative miss
    ev2 = ResearchEvent(
        event_id="ev-2",
        document_id="doc-2",
        event_type=EventType.EARNINGS,
        symbol="TCS",
        event_time=t2,
        available_at=t2,
        importance=0.8,
        confidence=0.75,
        evidence="net profit missed street target",
        attributes={
            "category": EventCategory.EARNINGS.value,
            "subtype": EventSubtype.EARNINGS_BEAT.value,
            "source_id": "moneycontrol",
            "sentiment_score": -0.65,
            "quantities": [{"metric": "pat", "value": 11500.0}],
        },
    )

    clusterer = EventClusterer(time_window=timedelta(hours=24))
    clusters = clusterer.cluster_events([ev1, ev2])

    assert len(clusters) == 1
    clust = clusters[0]
    assert clust.symbol == "TCS"
    assert clust.event_count == 2
    assert "economic-times" in clust.source_ids
    assert "moneycontrol" in clust.source_ids
    assert clust.has_conflict is True
    assert any("Contradictory sentiment" in r for r in clust.conflict_reasons)


# ============================================================================
# 7. Persistent JSONL Event Store & Point-in-Time Causality
# ============================================================================

def test_jsonl_event_store_point_in_time_causality(tmp_path: Path):
    store_path = tmp_path / "events.jsonl"
    store = JsonlEventStore(store_path)

    t_pub = datetime(2026, 10, 12, 8, 30, tzinfo=UTC)
    t_avail_early = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    t_decision = datetime(2026, 10, 12, 9, 15, tzinfo=UTC)
    t_avail_late = datetime(2026, 10, 12, 9, 30, tzinfo=UTC)

    ev_early = ResearchEvent(
        event_id="ev-itc-early",
        document_id="doc-itc-1",
        event_type=EventType.CORPORATE_ACTION,
        symbol="ITC",
        event_time=t_pub,
        available_at=t_avail_early,
        importance=0.7,
        confidence=0.8,
        evidence="interim dividend announced",
        attributes={"category": "DIVIDENDS_CORPORATE_ACTIONS"},
    )

    ev_late = ResearchEvent(
        event_id="ev-itc-late",
        document_id="doc-itc-2",
        event_type=EventType.NEWS,
        symbol="ITC",
        event_time=t_decision,
        available_at=t_avail_late,
        importance=0.6,
        confidence=0.7,
        evidence="brokerage commentary published after decision",
        attributes={"category": "ANALYST_RATINGS"},
    )

    store.append_batch([ev_early, ev_late])

    # 1. Round-trip read
    all_read = store.read()
    assert len(all_read) == 2

    # 2. Point-in-time causal query at 09:15
    # Must include early event (available at 09:00 <= 09:15)
    # Must EXCLUDE late event (available at 09:30 > 09:15)
    causal_snapshot = store.query(symbol="ITC", as_of=t_decision)
    assert len(causal_snapshot) == 1
    assert causal_snapshot[0].event_id == "ev-itc-early"

    # Query at 10:00 includes both
    later_snapshot = store.query(symbol="ITC", as_of=datetime(2026, 10, 12, 10, 0, tzinfo=UTC))
    assert len(later_snapshot) == 2


# ============================================================================
# 8. Subsystem Integration
# ============================================================================

def test_research_context_builder_generates_m2_events_and_sentiments():
    t = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    doc = ResearchDocument(
        document_id="doc-rel-1",
        source_id="news-feed",
        external_id="rel-1",
        title="Reliance quarterly profit jumps 15% with EBITDA margin expansion",
        content="Reliance Industries announced quarterly net profit growth of 15% YoY with robust margins.",
        published_at=t,
        observed_at=t,
        processed_at=t,
        available_at=t,
        symbols=("RELIANCE",),
    )

    builder = ResearchContextBuilder()
    context = builder.build(
        symbol="RELIANCE",
        as_of=t + timedelta(minutes=5),
        documents=(doc,),
    )

    assert len(context.documents) == 1
    assert len(context.events) >= 1
    assert context.events[0].event_type == EventType.EARNINGS
    assert len(context.sentiment) == 1
    assert context.sentiment[0].score > 0.15
    assert context.sentiment[0].label == "positive"


def test_sentiment_worker_m2_direct_analysis_and_documents():
    worker = SentimentWorker()

    # 1. Direct text analysis
    text_res = worker.execute({"text": "SEBI penalty imposed following auditor resignation."})
    assert text_res["success"] is True
    assert text_res["signal"] == "NO_SIGNAL"
    assert text_res["sentiment"] == SentimentLabel.NEGATIVE.value
    assert text_res["score"] < -0.3

    # 2. Active document analysis mode
    t = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)
    doc = ResearchDocument(
        document_id="doc-1",
        source_id="feed",
        external_id="1",
        title="Strong revenue beat",
        content="Record revenue beat and profit surge.",
        published_at=t,
        observed_at=t,
        processed_at=t,
        available_at=t,
        symbols=("TCS",),
    )

    doc_res = worker.execute({"documents": (doc,), "analyze": True})
    assert doc_res["success"] is True
    assert doc_res["sentiment"] == SentimentLabel.POSITIVE.value
    assert doc_res["score"] > 0.3
    assert doc_res["ingestion_status"] == "ANALYZED"


def test_live_research_cache_event_extraction_and_snapshot(tmp_path: Path):
    doc_file = tmp_path / "docs.jsonl"
    event_file = tmp_path / "events.jsonl"
    store_events = JsonlEventStore(event_file)

    t_early = datetime(2026, 10, 12, 8, 30, tzinfo=UTC)
    t_decision = datetime(2026, 10, 12, 9, 0, tzinfo=UTC)

    doc = ResearchDocument(
        document_id="doc-h-1",
        source_id="feed-live",
        external_id="h-100",
        title="HDFC Bank Q2 net profit surges 20% YoY",
        content="HDFC Bank reports quarterly net profit growth of 20% to Rs 16,000 crore.",
        published_at=t_early,
        observed_at=t_early,
        processed_at=t_early,
        available_at=t_early,
        symbols=("HDFCBANK",),
    )

    class DummyProvider(ResearchProvider):
        source_id = "feed-live"
        def fetch(self, *, symbols, start, end):
            return (doc,)

    cache = LiveResearchCache(
        providers=(DummyProvider(),),
        event_store=store_events,
        clock=lambda: t_decision,
    )

    # Refresh extracts events and writes to event_store
    count = cache.refresh(symbols=("HDFCBANK",), start=t_early, end=t_decision)
    assert count == 1

    # Verify event stored on disk
    disk_events = store_events.read()
    assert len(disk_events) >= 1
    assert disk_events[0].symbol == "HDFCBANK"
    assert disk_events[0].event_type == EventType.EARNINGS

    # Verify snapshot_events point-in-time check
    events_at_decision = cache.snapshot_events(symbol="HDFCBANK", as_of=t_decision)
    assert len(events_at_decision) >= 1
    assert events_at_decision[0].available_at <= t_decision

    # Future decision check excludes before availability
    events_prior = cache.snapshot_events(symbol="HDFCBANK", as_of=t_early - timedelta(minutes=5))
    assert len(events_prior) == 0

