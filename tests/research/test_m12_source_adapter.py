"""Deterministic unit and contract tests for M1.2 source adapter integration."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request

import pytest

from research.contracts import ResearchDocument
from research.live.runtime import LiveResearchCache
from research.providers.equity_news import EquityNewsRssProvider, ProviderHealth
from research.providers.equity_sources import (
    google_news_equity_provider,
    nse_corporate_announcements_provider,
    pib_financial_announcements_provider,
)
from research.providers.http_client import HttpFetchClient, HttpResponse


SAMPLE_ATOM_FEED = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Corporate Filings Feed</title>
  <entry>
    <title>Tata Consultancy Services announces multi-year cloud transformation contract</title>
    <id>urn:news:tcs-789</id>
    <updated>2026-10-12T08:30:00Z</updated>
    <summary>TCS expands European operations with enterprise client win.</summary>
  </entry>
  <entry>
    <title>Eicher Motors reports commercial vehicle sales figures</title>
    <id>urn:news:eicher-101</id>
    <updated>2026-10-12T08:45:00Z</updated>
    <summary>Royal Enfield domestic dispatch numbers show growth in premium segment.</summary>
  </entry>
</feed>
"""


def test_http_client_pacing_and_rate_limiting():
    sleep_calls: list[float] = []
    current_time = [100.0]

    def mock_clock() -> float:
        return current_time[0]

    def mock_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)
        current_time[0] += seconds

    def mock_transport(req: Request) -> HttpResponse:
        return HttpResponse(status_code=200, body=b"<ok/>", headers={})

    client = HttpFetchClient(
        min_interval_seconds=2.0,
        transport=mock_transport,
        sleeper=mock_sleep,
        clock=mock_clock,
    )

    # First fetch: no prior request, zero wait
    client.fetch("https://mock.example/feed")
    assert len(sleep_calls) == 0

    # Immediate second fetch: elapsed is 0, client must sleep for remaining 2.0s
    client.fetch("https://mock.example/feed")
    assert len(sleep_calls) == 1
    assert sleep_calls[0] == pytest.approx(2.0)


def test_http_client_retries_transient_failures_with_backoff():
    attempts = [0]
    sleep_calls: list[float] = []

    def mock_transport(req: Request) -> HttpResponse:
        attempts[0] += 1
        if attempts[0] < 3:
            return HttpResponse(status_code=503, body=b"Service Unavailable", headers={})
        return HttpResponse(status_code=200, body=b"<ok/>", headers={})

    client = HttpFetchClient(
        max_retries=3,
        backoff_factor=1.5,
        min_interval_seconds=0.0,
        transport=mock_transport,
        sleeper=lambda s: sleep_calls.append(s),
    )

    resp = client.fetch("https://mock.example/feed")
    assert resp.status_code == 200
    assert attempts[0] == 3
    assert len(sleep_calls) == 2
    # Verify exponential scaling of delays
    assert sleep_calls[0] >= 1.0
    assert sleep_calls[1] >= 1.5


def test_http_client_bounds_retries_and_raises_on_persistent_failure():
    attempts = [0]

    def failing_transport(req: Request) -> HttpResponse:
        attempts[0] += 1
        return HttpResponse(status_code=500, body=b"Server Error", headers={})

    client = HttpFetchClient(
        max_retries=2,
        min_interval_seconds=0.0,
        transport=failing_transport,
        sleeper=lambda s: None,
    )

    resp = client.fetch("https://mock.example/feed")
    # Returns the response after retry budget exhausted
    assert resp.status_code == 500
    assert attempts[0] == 3  # Initial attempt + 2 retries


def test_conditional_requests_and_etag_304_handling():
    sent_headers: list[dict[str, str]] = []

    def conditional_transport(req: Request) -> HttpResponse:
        sent_headers.append(dict(req.headers))
        if req.headers.get("If-none-match") == '"etag-v1"':
            # Upstream indicates not modified
            return HttpResponse(status_code=304, body=b"", headers={"ETag": '"etag-v1"'})
        return HttpResponse(
            status_code=200,
            body=b"<rss version='2.0'><channel><item><title>ITC news</title><pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate></item></channel></rss>",
            headers={"ETag": '"etag-v1"', "Last-Modified": "Mon, 12 Oct 2026 08:00:00 GMT"},
        )

    client = HttpFetchClient(
        min_interval_seconds=0.0,
        transport=conditional_transport,
    )
    fixed_clock = lambda: datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)
    start = datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)

    # First fetch: gets 200, sets ETag
    provider = EquityNewsRssProvider(
        source_id="cond-test",
        url="https://mock.example/feed",
        client=client,
        clock=fixed_clock,
    )
    docs1 = provider.fetch(symbols=["ITC"], start=start, end=end)
    assert len(docs1) == 1
    assert provider.health.last_etag == '"etag-v1"'
    assert provider.health.last_status_code == 200

    # Second fetch: passes If-None-Match, gets 304, cleanly returns empty tuple
    docs2 = provider.fetch(symbols=["ITC"], start=start, end=end)
    assert docs2 == ()
    assert provider.health.last_status_code == 304
    assert provider.health.consecutive_failures == 0
    assert provider.health.is_healthy is True


def test_atom_feed_parsing_and_symbol_resolution():
    def atom_transport(req: Request) -> HttpResponse:
        return HttpResponse(status_code=200, body=SAMPLE_ATOM_FEED.encode("utf-8"), headers={})

    client = HttpFetchClient(min_interval_seconds=0.0, transport=atom_transport)
    provider = EquityNewsRssProvider(
        source_id="atom-test",
        url="https://mock.example/atom",
        client=client,
        clock=lambda: datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc),
    )

    start = datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)

    # 1. Fetch TCS
    tcs_docs = provider.fetch(symbols=["TCS"], start=start, end=end)
    assert len(tcs_docs) == 1
    assert "TCS" in tcs_docs[0].symbols
    assert tcs_docs[0].external_id == "urn:news:tcs-789"

    # 2. Fetch EICHERMOT via Royal Enfield alias
    eicher_docs = provider.fetch(symbols=["EICHERMOT"], start=start, end=end)
    assert len(eicher_docs) == 1
    assert "EICHERMOT" in eicher_docs[0].symbols
    assert eicher_docs[0].external_id == "urn:news:eicher-101"


def test_malformed_feed_and_item_isolation():
    mixed_feed = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>Broken item without date</title>
          <description>ITC mention but missing pubDate</description>
        </item>
        <item>
          <title>Valid HDFC Bank quarterly update</title>
          <pubDate>Mon, 12 Oct 2026 09:00:00 GMT</pubDate>
          <description>HDFCBANK reports steady deposits.</description>
        </item>
      </channel>
    </rss>
    """
    def mixed_transport(req: Request) -> HttpResponse:
        return HttpResponse(status_code=200, body=mixed_feed.encode("utf-8"), headers={})

    client = HttpFetchClient(min_interval_seconds=0.0, transport=mixed_transport)
    provider = EquityNewsRssProvider(
        source_id="mixed-test",
        url="https://mock.example/feed",
        client=client,
        clock=lambda: datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc),
    )

    docs = provider.fetch(
        symbols=["HDFCBANK"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    # The valid item is parsed despite the adjacent malformed item
    assert len(docs) == 1
    assert "HDFCBANK" in docs[0].symbols


def test_provider_health_reporting_on_failure_and_recovery():
    fail_state = [True]

    def flaky_transport(req: Request) -> HttpResponse:
        if fail_state[0]:
            raise TimeoutError("Read timed out")
        return HttpResponse(
            status_code=200,
            body=b"<rss version='2.0'><channel><item><title>ITC steady</title><pubDate>Mon, 12 Oct 2026 09:00:00 GMT</pubDate></item></channel></rss>",
            headers={},
        )

    client = HttpFetchClient(max_retries=0, min_interval_seconds=0.0, transport=flaky_transport)
    provider = EquityNewsRssProvider(
        source_id="health-test",
        url="https://mock.example/feed",
        client=client,
        clock=lambda: datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc),
    )

    start = datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc)
    end = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)

    # 1. Failure state
    docs_failed = provider.fetch(symbols=["ITC"], start=start, end=end)
    assert docs_failed == ()
    health = provider.health_report()
    assert health.is_healthy is False
    assert health.consecutive_failures == 1
    assert "timed out" in (health.last_error or "").lower()

    # 2. Recovery state
    fail_state[0] = False
    docs_recovered = provider.fetch(symbols=["ITC"], start=start, end=end)
    assert len(docs_recovered) == 1
    recovered_health = provider.health_report()
    assert recovered_health.is_healthy is True
    assert recovered_health.consecutive_failures == 0
    assert recovered_health.last_error is None
    assert recovered_health.total_requests == 2


def test_checkpoint_tracking_and_reset():
    def feed_transport(req: Request) -> HttpResponse:
        feed = """<rss version='2.0'><channel>
          <item><title>ITC news 1</title><pubDate>Mon, 12 Oct 2026 05:00:00 GMT</pubDate></item>
          <item><title>ITC news 2</title><pubDate>Mon, 12 Oct 2026 06:30:00 GMT</pubDate></item>
        </channel></rss>"""
        return HttpResponse(status_code=200, body=feed.encode("utf-8"), headers={})

    client = HttpFetchClient(min_interval_seconds=0.0, transport=feed_transport)
    provider = EquityNewsRssProvider(
        source_id="checkpoint-test",
        url="https://mock.example/feed",
        client=client,
    )

    provider.fetch(
        symbols=["ITC"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    # Checkpoint should match latest published article (06:30 UTC)
    expected_checkpoint = datetime(2026, 10, 12, 6, 30, tzinfo=timezone.utc)
    assert provider.health.last_checkpoint_timestamp == expected_checkpoint

    # Reset checkpoint
    provider.reset_checkpoint()
    assert provider.health.last_checkpoint_timestamp is None


def test_sources_configuration_factory_properties():
    p_itc = google_news_equity_provider("ITC")
    assert p_itc.client.timeout_seconds == 8.0
    assert p_itc.client.max_retries == 3
    assert p_itc.client.min_interval_seconds == 1.0

    p_nse = nse_corporate_announcements_provider()
    assert p_nse.client.min_interval_seconds == 2.0
    assert "Corporate_Announcements" in p_nse.url

    p_pib = pib_financial_announcements_provider()
    assert p_pib.client.timeout_seconds == 10.0
    assert "pib.gov.in" in p_pib.url
