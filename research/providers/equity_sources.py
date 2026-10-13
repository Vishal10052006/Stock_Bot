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


def rbi_press_releases_provider() -> EquityNewsRssProvider:
    """Configures Reserve Bank of India official press releases RSS feed."""
    url = "https://rbi.org.in/pressreleases_rss.xml"
    client = HttpFetchClient(
        timeout_seconds=10.0,
        max_retries=3,
        min_interval_seconds=3.0,
    )
    return EquityNewsRssProvider(
        source_id="rbi-press-releases",
        url=url,
        client=client,
    )


def sebi_regulatory_announcements_provider() -> EquityNewsRssProvider:
    """Configures SEBI orders and circulars announcement feed."""
    url = "https://www.sebi.gov.in/sebirss.xml"
    client = HttpFetchClient(
        timeout_seconds=10.0,
        max_retries=3,
        min_interval_seconds=3.0,
    )
    return EquityNewsRssProvider(
        source_id="sebi-announcements",
        url=url,
        client=client,
    )


def mint_market_news_provider() -> EquityNewsRssProvider:
    """Configures Livemint market and corporate news RSS feed."""
    url = "https://www.livemint.com/rss/markets"
    client = HttpFetchClient(
        timeout_seconds=8.0,
        max_retries=3,
        min_interval_seconds=2.0,
    )
    return EquityNewsRssProvider(
        source_id="livemint-markets",
        url=url,
        client=client,
    )


def bse_corporate_announcements_provider() -> EquityNewsRssProvider:
    """Configures BSE corporate announcements public feed."""
    url = "https://www.bseindia.com/data/xml/Corporate_Actions.xml"
    client = HttpFetchClient(
        timeout_seconds=10.0,
        max_retries=3,
        min_interval_seconds=3.0,
    )
    return EquityNewsRssProvider(
        source_id="bse-corporate-announcements",
        url=url,
        client=client,
    )


def get_default_indian_news_providers(
    symbols: tuple[str, ...] = ("ITC", "RELIANCE", "TCS", "HDFCBANK", "EICHERMOT"),
) -> tuple[EquityNewsRssProvider, ...]:
    """Returns canonical multi-tier Indian equity news and announcement providers."""
    providers: list[EquityNewsRssProvider] = [
        nse_corporate_announcements_provider(),
        pib_financial_announcements_provider(),
        rbi_press_releases_provider(),
        sebi_regulatory_announcements_provider(),
        mint_market_news_provider(),
        bse_corporate_announcements_provider(),
    ]
    for sym in symbols:
        providers.append(google_news_equity_provider(sym))
    return tuple(providers)

