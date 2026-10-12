"""Tests for causal EquityNewsRssProvider and equity news sources."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from xml.etree import ElementTree

import pytest

from research.contracts import ResearchDocument
from research.live.runtime import LiveResearchCache
from research.providers.equity_news import EquityNewsRssProvider
from research.providers.equity_sources import google_news_equity_provider, nse_corporate_announcements_provider


SAMPLE_RSS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Indian Financial Market News</title>
    <link>https://example.com/news</link>
    <item>
      <title>ITC Limited reports quarterly business update and cigarette excise tax impact</title>
      <link>https://example.com/news/itc-123</link>
      <guid>itc-news-guid-101</guid>
      <pubDate>Mon, 12 Oct 2026 06:15:00 GMT</pubDate>
      <description>ITC shares face selling pressure as analysts weigh excise duty considerations.</description>
    </item>
    <item>
      <title>HDFC Bank posts steady loan growth in Q2 advance release</title>
      <link>https://example.com/news/hdfc-456</link>
      <guid>hdfc-news-guid-102</guid>
      <pubDate>Mon, 12 Oct 2026 07:30:00 GMT</pubDate>
      <description>HDFCBANK reports robust deposit expansion above peer averages.</description>
    </item>
    <item>
      <title>Unrelated global commodity update without tracked equities</title>
      <link>https://example.com/news/unrelated-789</link>
      <guid>unrelated-guid-103</guid>
      <pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate>
      <description>Brent crude hovers around 75 dollars per barrel.</description>
    </item>
  </channel>
</rss>
"""


def test_equity_news_rss_provider_fetches_and_resolves_symbols():
    def mock_fetcher(url: str, timeout: float) -> bytes:
        return SAMPLE_RSS_XML.encode("utf-8")

    provider = EquityNewsRssProvider(
        source_id="test-equity-rss",
        url="https://mock.example/feed.xml",
        fetcher=mock_fetcher,
    )

    start = datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)

    # 1. Fetch for ITC specifically
    itc_docs = provider.fetch(symbols=["ITC"], start=start, end=end)
    assert len(itc_docs) == 1
    doc = itc_docs[0]
    assert isinstance(doc, ResearchDocument)
    assert doc.source_id == "test-equity-rss"
    assert doc.external_id == "itc-news-guid-101"
    assert "ITC" in doc.symbols
    assert doc.published_at == datetime(2026, 10, 12, 6, 15, tzinfo=timezone.utc)
    assert doc.observed_at >= doc.published_at
    assert doc.available_at >= doc.observed_at
    assert len(doc.content_hash) == 64

    # 2. Fetch for HDFCBANK
    hdfc_docs = provider.fetch(symbols=["HDFCBANK"], start=start, end=end)
    assert len(hdfc_docs) == 1
    assert "HDFCBANK" in hdfc_docs[0].symbols

    # 3. Unrelated ticker returns empty
    tcs_docs = provider.fetch(symbols=["TCS"], start=start, end=end)
    assert len(tcs_docs) == 0


def test_equity_news_word_boundary_prevents_false_positives():
    mock_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>Markets rally with high turnover on Monday</title>
          <pubDate>Mon, 12 Oct 2026 07:00:00 GMT</pubDate>
          <description>Investors wait for guidance from companies.</description>
        </item>
      </channel>
    </rss>
    """
    provider = EquityNewsRssProvider(
        source_id="test-boundary",
        url="https://mock.example/feed.xml",
        fetcher=lambda u, t: mock_xml.encode("utf-8"),
    )

    # "WITH" contains "IT", but should NOT match "ITC"
    docs = provider.fetch(
        symbols=["ITC"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    assert len(docs) == 0


def test_equity_news_fails_closed_on_network_and_parse_errors():
    def broken_fetcher(url: str, timeout: float) -> bytes:
        raise OSError("Connection refused by upstream feed")

    provider = EquityNewsRssProvider(
        source_id="test-failing",
        url="https://mock.example/feed.xml",
        fetcher=broken_fetcher,
    )

    docs = provider.fetch(
        symbols=["ITC"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    assert docs == ()

    # Malformed XML fails closed
    malformed_provider = EquityNewsRssProvider(
        source_id="test-malformed",
        url="https://mock.example/feed.xml",
        fetcher=lambda u, t: b"Not valid XML <broken>",
    )
    docs_bad = malformed_provider.fetch(
        symbols=["ITC"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    assert docs_bad == ()


def test_equity_news_integrates_with_live_research_cache():
    def mock_fetcher(url: str, timeout: float) -> bytes:
        return SAMPLE_RSS_XML.encode("utf-8")

    fixed_now = datetime(2026, 10, 12, 9, 15, tzinfo=timezone.utc)
    provider = EquityNewsRssProvider(
        source_id="equity-live-test",
        url="https://mock.example/feed.xml",
        fetcher=mock_fetcher,
        clock=lambda: fixed_now,
    )

    cache = LiveResearchCache(
        providers=(provider,),
        clock=lambda: fixed_now,
    )

    start = datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 10, 12, 9, 0, tzinfo=timezone.utc)

    count = cache.refresh(symbols=["ITC", "HDFCBANK"], start=start, end=end)
    assert count == 2

    # Point-in-time snapshot as of 09:15 UTC retrieves causal ITC document
    snapshot = cache.snapshot(symbol="ITC", as_of=fixed_now)
    assert len(snapshot) == 1
    assert snapshot[0].external_id == "itc-news-guid-101"
    assert "ITC" in snapshot[0].symbols

    # Pre-publication snapshot returns zero (no lookahead leakage)
    earlier = datetime(2026, 10, 12, 5, 0, tzinfo=timezone.utc)
    early_snapshot = cache.snapshot(symbol="ITC", as_of=earlier)
    assert len(early_snapshot) == 0


def test_preconfigured_equity_sources_instantiate():
    p_itc = google_news_equity_provider("ITC")
    assert p_itc.source_id == "google-news-itc"
    assert "news.google.com" in p_itc.url

    p_corp = nse_corporate_announcements_provider()
    assert p_corp.source_id == "nse-corporate-announcements"
    assert "nseindia.com" in p_corp.url

