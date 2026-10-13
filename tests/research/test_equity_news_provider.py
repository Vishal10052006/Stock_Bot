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


def test_indian_news_sources_registry_and_coverage():
    from research.providers.equity_sources import (
        bse_corporate_announcements_provider,
        get_default_indian_news_providers,
        mint_market_news_provider,
        pib_financial_announcements_provider,
        rbi_press_releases_provider,
        sebi_regulatory_announcements_provider,
    )

    p_rbi = rbi_press_releases_provider()
    assert p_rbi.source_id == "rbi-press-releases"
    assert "rbi.org.in" in p_rbi.url

    p_sebi = sebi_regulatory_announcements_provider()
    assert p_sebi.source_id == "sebi-announcements"
    assert "sebi.gov.in" in p_sebi.url

    p_mint = mint_market_news_provider()
    assert p_mint.source_id == "livemint-markets"
    assert "livemint.com" in p_mint.url

    p_bse = bse_corporate_announcements_provider()
    assert p_bse.source_id == "bse-corporate-announcements"
    assert "bseindia.com" in p_bse.url

    p_pib = pib_financial_announcements_provider()
    assert p_pib.source_id == "pib-financial-announcements"
    assert "pib.gov.in" in p_pib.url

    # Multi-tier default suite
    suite = get_default_indian_news_providers(symbols=("ITC", "RELIANCE"))
    source_ids = {p.source_id for p in suite}
    assert "nse-corporate-announcements" in source_ids
    assert "bse-corporate-announcements" in source_ids
    assert "rbi-press-releases" in source_ids
    assert "sebi-announcements" in source_ids
    assert "pib-financial-announcements" in source_ids
    assert "livemint-markets" in source_ids
    assert "google-news-itc" in source_ids
    assert "google-news-reliance" in source_ids


def test_http_client_304_not_modified_and_etag_caching():
    from research.providers.http_client import HttpFetchClient, HttpResponse

    calls = []

    def mock_transport(req):
        calls.append(req)
        if req.headers.get("If-none-match") == '"hash123"' or req.headers.get("If-None-Match") == '"hash123"':
            return HttpResponse(status_code=304, body=b"", headers={"etag": '"hash123"'})
        return HttpResponse(status_code=200, body=b"<xml>Fresh content</xml>", headers={"etag": '"hash123"'})

    client = HttpFetchClient(min_interval_seconds=0.0, transport=mock_transport)

    resp1 = client.fetch("https://mock.example/feed.xml")
    assert resp1.status_code == 200
    assert resp1.body == b"<xml>Fresh content</xml>"

    resp2 = client.fetch("https://mock.example/feed.xml", etag='"hash123"')
    assert resp2.status_code == 304
    assert resp2.body == b""
    assert len(calls) == 2


def test_http_client_429_rate_limit_backoff_and_recovery():
    from research.providers.http_client import HttpFetchClient, HttpResponse

    attempts = 0
    sleeps = []

    def mock_transport(req):
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return HttpResponse(status_code=429, body=b"Too Many Requests", headers={})
        return HttpResponse(status_code=200, body=b"<xml>Success after retry</xml>", headers={})

    client = HttpFetchClient(
        max_retries=3,
        backoff_factor=1.5,
        min_interval_seconds=0.0,
        transport=mock_transport,
        sleeper=lambda d: sleeps.append(d),
    )

    resp = client.fetch("https://mock.example/feed.xml")
    assert resp.status_code == 200
    assert attempts == 3
    assert len(sleeps) == 2
    assert sleeps[0] >= 1.0


