"""Tests for M1.3 Canonical Document Normalization, causality, and storage round-trip."""
from datetime import datetime, timezone
from pathlib import Path
import pytest
from urllib.error import URLError

from research.contracts import ResearchDocument
from research.normalization.normalizer import (
    DocumentNormalizer,
    clean_canonical_url,
    clean_html_text,
    compute_content_hash,
    generate_canonical_document_id,
)
from research.providers.equity_news import EquityNewsRssProvider
from research.providers.http_client import HttpResponse, Request
from research.storage.jsonl import JsonlResearchStore


def test_clean_html_text_decodes_entities_and_strips_tags():
    raw_html = """
    <div>
        <h1>ITC Q2 &amp;amp; Results &lt;Update&gt;</h1>
        <p>ITC reported &ldquo;strong performance&rdquo; in FMCG &amp; hotels segment.&nbsp;</p>
        <p>Net profit rose 12% YoY.<br/>Revenue &mdash; solid.</p>
    </div>
    """
    cleaned = clean_html_text(raw_html)
    assert "<h1>" not in cleaned
    assert "<div>" not in cleaned
    assert "<p>" not in cleaned
    assert "<br/>" not in cleaned
    # HTML entities decoded
    assert "&amp;" not in cleaned
    assert "&lt;" not in cleaned
    assert "ITC Q2 & Results <Update>" in cleaned
    assert '"strong performance"' in cleaned
    # Non-breaking space removed
    assert "\xa0" not in cleaned
    # Newlines preserved for paragraphs
    assert "\n" in cleaned


def test_clean_canonical_url_strips_tracking_params_and_preserves_query():
    # 1. Strips UTM tags and marketing click IDs
    url_with_tracking = "https://www.moneycontrol.com/news/business/itc-results-1234.html?utm_source=twitter&utm_medium=social&utm_campaign=q2&gclid=xyz123#comments"
    cleaned = clean_canonical_url(url_with_tracking)
    assert cleaned == "https://www.moneycontrol.com/news/business/itc-results-1234.html"

    # 2. Preserves legitimate application query parameters
    url_with_real_params = "https://economictimes.indiatimes.com/article.cms?articleid=98765432&feed=rss&utm_source=rss"
    cleaned_params = clean_canonical_url(url_with_real_params)
    assert "articleid=98765432" in cleaned_params
    assert "feed=rss" in cleaned_params
    assert "utm_source" not in cleaned_params

    # 3. Preserves URNs
    urn = "urn:news:nse-announcement-456"
    assert clean_canonical_url(urn) == urn

    # 4. Rejects non-HTTP schemes
    assert clean_canonical_url("javascript:alert(1)") is None
    assert clean_canonical_url("file:///etc/passwd") is None
    assert clean_canonical_url(None) is None
    assert clean_canonical_url("   ") is None


def test_deterministic_hashes_and_document_identity():
    text1 = "Quarterly results for ITC Limited"
    text2 = "Quarterly results for ITC Limited"
    text3 = "Quarterly results for TCS Limited"

    h1 = compute_content_hash(text1)
    h2 = compute_content_hash(text2)
    h3 = compute_content_hash(text3)

    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 64

    # Document ID determinism and collision resistance
    doc_id1 = generate_canonical_document_id("nse_rss", "guid-123")
    doc_id2 = generate_canonical_document_id("nse_rss", "guid-123")
    doc_id3 = generate_canonical_document_id("bse_rss", "guid-123")
    assert doc_id1 == doc_id2
    assert doc_id1 != doc_id3
    assert len(doc_id1) == 32


def test_normalize_record_enforces_causality_and_timezone_contracts():
    normalizer = DocumentNormalizer()
    now_utc = datetime(2026, 10, 12, 12, 0, 0, tzinfo=timezone.utc)
    pub_utc = datetime(2026, 10, 12, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Valid record succeeds
    doc = normalizer.normalize_record(
        source_id="test-source",
        external_id="item-001",
        title="<b>ITC quarterly dividend declared</b>",
        raw_content="<p>Board recommends dividend of Rs 5 per share.</p>",
        published_at=pub_utc,
        observed_at=now_utc,
        symbols=("ITC",),
        canonical_url="https://example.com/news/itc?utm_source=rss",
    )
    assert doc.title == "ITC quarterly dividend declared"
    assert "Board recommends dividend" in doc.content
    assert doc.symbols == ("ITC",)
    assert doc.metadata.get("canonical_url") == "https://example.com/news/itc"
    assert doc.published_at == pub_utc
    assert doc.observed_at == now_utc
    assert doc.available_at == now_utc
    assert doc.processed_at == now_utc

    # 2. Causality violation: publication after observation strictly raises ValueError
    future_pub = datetime(2026, 10, 12, 13, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="causality violation"):
        normalizer.normalize_record(
            source_id="test-source",
            external_id="item-002",
            title="Future item",
            raw_content="Content",
            published_at=future_pub,
            observed_at=now_utc,
        )

    # 3. Timezone-naive timestamps strictly raise ValueError
    naive_dt = datetime(2026, 10, 12, 10, 0, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        normalizer.normalize_record(
            source_id="test-source",
            external_id="item-003",
            title="Naive item",
            raw_content="Content",
            published_at=naive_dt,
            observed_at=now_utc,
        )

    with pytest.raises(ValueError, match="timezone-aware"):
        normalizer.normalize_record(
            source_id="test-source",
            external_id="item-004",
            title="Naive obs",
            raw_content="Content",
            published_at=pub_utc,
            observed_at=naive_dt,
        )

    # 4. Empty title or content after normalization strictly raises ValueError
    with pytest.raises(ValueError, match="title cannot be empty"):
        normalizer.normalize_record(
            source_id="test-source",
            external_id="item-005",
            title="   <span></span>  ",
            raw_content="Content",
            published_at=pub_utc,
            observed_at=now_utc,
        )


def test_normalize_existing_document():
    normalizer = DocumentNormalizer()
    original = ResearchDocument(
        document_id="doc-99",
        source_id="src-1",
        external_id="ext-1",
        title="<b>Clean Me</b>",
        content="<p>Body with &amp; entity</p>",
        published_at=datetime(2026, 10, 12, 8, 0, tzinfo=timezone.utc),
        observed_at=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
        processed_at=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
        available_at=datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc),
        symbols=("RELIANCE",),
        entities=(),
        language="en",
        content_hash="oldhash",
        metadata={"canonical_url": "https://news.example.com/rel?utm_medium=rss"},
    )
    norm = normalizer.normalize(original)
    assert norm.title == "Clean Me"
    assert norm.content == "Body with & entity"
    assert norm.metadata["canonical_url"] == "https://news.example.com/rel"
    assert norm.content_hash == compute_content_hash("Body with & entity")


def test_equity_news_provider_rejects_future_dated_records():
    feed_with_future_item = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>ITC Future Announcement</title>
          <pubDate>Mon, 12 Oct 2026 15:00:00 GMT</pubDate>
          <description>ITC posts future result preview</description>
          <guid>guid-future-1</guid>
        </item>
        <item>
          <title>ITC Current Announcement</title>
          <pubDate>Mon, 12 Oct 2026 09:00:00 GMT</pubDate>
          <description>ITC announces genuine corporate action</description>
          <guid>guid-valid-1</guid>
        </item>
      </channel>
    </rss>
    """
    from research.providers.http_client import HttpFetchClient

    client = HttpFetchClient(
        min_interval_seconds=0.0,
        transport=lambda req: HttpResponse(status_code=200, body=feed_with_future_item.encode("utf-8"), headers={}),
    )
    # Clock is 10:00 UTC. The 15:00 UTC item is in the future relative to observation clock
    clock_dt = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    provider = EquityNewsRssProvider(
        source_id="future-guard-test",
        url="https://mock.example/feed",
        client=client,
        clock=lambda: clock_dt,
    )

    docs = provider.fetch(
        symbols=["ITC"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 18, 0, tzinfo=timezone.utc),
    )
    # The future item (15:00) MUST be rejected, only valid item (09:00) is returned
    assert len(docs) == 1
    assert docs[0].external_id == "guid-valid-1"
    assert docs[0].published_at == datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)


def test_jsonl_storage_roundtrip_preserves_canonical_documents(tmp_path: Path):
    store_file = tmp_path / "research_feed.jsonl"
    store = JsonlResearchStore(store_file)

    normalizer = DocumentNormalizer()
    now_utc = datetime(2026, 10, 12, 11, 0, 0, tzinfo=timezone.utc)
    pub_utc = datetime(2026, 10, 12, 10, 30, 0, tzinfo=timezone.utc)

    doc1 = normalizer.normalize_record(
        source_id="news_feed",
        external_id="item-101",
        title="<b>ITC expands paperboards division</b>",
        raw_content="<p>ITC Limited is investing in sustainable manufacturing.</p>",
        published_at=pub_utc,
        observed_at=now_utc,
        symbols=("ITC",),
        canonical_url="https://business-standard.com/itc-paperboards?utm_campaign=share",
    )
    doc2 = normalizer.normalize_record(
        source_id="news_feed",
        external_id="item-102",
        title="TCS announces large banking deal",
        raw_content="TCS partners with European commercial bank.",
        published_at=pub_utc,
        observed_at=now_utc,
        symbols=("TCS",),
    )

    # Append to store
    store.append(doc1)
    store.append(doc2)

    # Read back and verify strict preservation of attributes
    read_docs = store.read()
    assert len(read_docs) == 2

    loaded_doc1 = read_docs[0]
    assert loaded_doc1.document_id == doc1.document_id
    assert loaded_doc1.source_id == doc1.source_id
    assert loaded_doc1.external_id == doc1.external_id
    assert loaded_doc1.title == "ITC expands paperboards division"
    assert loaded_doc1.content == "ITC Limited is investing in sustainable manufacturing."
    assert loaded_doc1.content_hash == doc1.content_hash
    assert loaded_doc1.published_at == pub_utc
    assert loaded_doc1.observed_at == now_utc
    assert loaded_doc1.symbols == ("ITC",)
    assert loaded_doc1.metadata["canonical_url"] == "https://business-standard.com/itc-paperboards"

    # Deduplication test
    store.append(doc1)  # Exact duplicate appended
    assert len(store.read()) == 3
    deduped = store.deduplicated()
    assert len(deduped) == 2

