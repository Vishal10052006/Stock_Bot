"""Pre-configured equity news sources for NSE securities."""
from __future__ import annotations

import urllib.parse
from research.providers.equity_news import EquityNewsRssProvider
from research.providers.http_client import HttpFetchClient


def google_news_equity_provider(symbol: str, exchange: str = "NSE") -> EquityNewsRssProvider:
    """Configures a public Google News RSS feed targeting an NSE equity."""
    query = f"{exchange}:{symbol} OR \"{symbol}\" stock"
    encoded_query = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"
    client = HttpFetchClient(
        timeout_seconds=8.0,
        max_retries=3,
        min_interval_seconds=1.0,
    )
    return EquityNewsRssProvider(
        source_id=f"google-news-{symbol.lower()}",
        url=url,
        client=client,
    )


def nse_corporate_announcements_provider() -> EquityNewsRssProvider:
    """Configures NSE corporate actions and announcements RSS feed."""
    url = "https://nsearchives.nseindia.com/content/RSS/Corporate_Announcements.xml"
    client = HttpFetchClient(
        timeout_seconds=10.0,
        max_retries=3,
        min_interval_seconds=2.0,
    )
    return EquityNewsRssProvider(
        source_id="nse-corporate-announcements",
        url=url,
        client=client,
    )


def pib_financial_announcements_provider() -> EquityNewsRssProvider:
    """Configures PIB Financial and Economic Ministries announcements feed."""
    url = "https://pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=1"
    client = HttpFetchClient(
        timeout_seconds=10.0,
        max_retries=3,
        min_interval_seconds=2.0,
    )
    return EquityNewsRssProvider(
        source_id="pib-financial-announcements",
        url=url,
        client=client,
    )
