"""Tests for M1.4 Entity and Symbol Resolution."""
from datetime import datetime, timezone
import random
import pytest

from research.entities.master import EntityMaster
from research.entities.registry import (
    AMBIGUOUS_GROUP_ALIASES,
    COMMON_WORD_STOPWORDS,
    DEFAULT_EQUITY_ALIASES,
    normalize_symbol,
)
from research.entities.resolver import EntityResolutionDetails, EntityResolver
from research.normalization.normalizer import DocumentNormalizer
from research.providers.equity_news import EquityNewsRssProvider
from research.providers.http_client import HttpResponse, Request


def test_exact_canonical_ticker_resolution():
    resolver = EntityResolver()
    assert resolver.resolve("Quarterly report for ITC shows growth.") == ("ITC",)
    assert resolver.resolve("TCS won a large enterprise banking deal.") == ("TCS",)
    assert resolver.resolve("RELIANCE reports quarterly revenue increase.") == ("RELIANCE",)


def test_multi_word_company_name_resolution():
    resolver = EntityResolver()
    assert resolver.resolve("Tata Consultancy Services signs cloud migration deal.") == ("TCS",)
    assert resolver.resolve("Royal Enfield motorcycle dispatches beat monthly estimates.") == ("EICHERMOT",)
    assert resolver.resolve("State Bank of India raises deposit interest rates.") == ("SBIN",)
    assert resolver.resolve("Hindustan Unilever volume growth remains steady.") == ("HINDUNILVR",)


def test_verified_aliases_and_legal_suffix_variations():
    resolver = EntityResolver()
    assert resolver.resolve("ITC Ltd declares interim dividend.") == ("ITC",)
    assert resolver.resolve("ITC Limited convenes annual general meeting.") == ("ITC",)
    assert resolver.resolve("Reliance Industries Ltd expands renewable energy footprint.") == ("RELIANCE",)
    assert resolver.resolve("Reliance Industries Limited secures government solar allocation.") == ("RELIANCE",)
    assert resolver.resolve("RIL announces new consumer retail outlets.") == ("RELIANCE",)


def test_nse_bse_suffix_and_prefix_normalization():
    # normalize_symbol utility
    assert normalize_symbol("ITC.NS") == "ITC"
    assert normalize_symbol("NSE:TCS") == "TCS"
    assert normalize_symbol("BSE:RELIANCE") == "RELIANCE"
    assert normalize_symbol("INFY:BSE") == "INFY"
    assert normalize_symbol("HDFCBANK-EQ") == "HDFCBANK"
    assert normalize_symbol("  tatasteel.ns  ") == "TATASTEEL"

    # Resolver text matching with exchange annotations
    resolver = EntityResolver()
    assert resolver.resolve("Broker initiates BUY on NSE:ITC with target price 520.") == ("ITC",)
    assert resolver.resolve("Trading alert for TCS.NS shows volume spike.") == ("TCS",)
    assert resolver.resolve("Block deal executed for INFY-EQ.") == ("INFY",)


def test_common_word_and_substring_false_positives():
    resolver = EntityResolver()
    # "WITH" has "IT", "ON" has "ON", "CAN" has "CAN", "MIND" has "IN"
    text = (
        "Markets rally with high turnover on Monday as investors wait for guidance "
        "and look into what they can achieve over time."
    )
    assert resolver.resolve(text) == ()

    # "IT" alone should not trigger unless uppercase and qualified
    assert resolver.resolve("The company discussed it during the meeting.") == ()
    assert resolver.resolve("He went on to describe the plan.") == ()


def test_short_ticker_embedded_in_unrelated_words():
    resolver = EntityResolver()
    # "SWITCH" contains "ITC"
    assert resolver.resolve("The board decided to SWITCH suppliers for logistics.") == ()
    # "NOTIFICATION" contains "TCS"
    assert resolver.resolve("Company sent a NOTIFICATION to all shareholders.") == ()
    # "RELIANT" contains "RELIAN"
    assert resolver.resolve("Firms are becoming RELIANT on global supply chains.") == ()
    # "MOTOR" contains "MOT"
    assert resolver.resolve("The motor vehicle sector faced raw material delays.") == ()


def test_multiple_companies_in_single_document():
    resolver = EntityResolver()
    text = (
        "HDFC Bank and Tata Consultancy Services collaborate on core banking migration, "
        "while Reliance Industries continues digital infrastructure rollout."
    )
    resolved = resolver.resolve(text)
    assert resolved == ("HDFCBANK", "RELIANCE", "TCS")


def test_duplicate_alias_matches_without_duplicate_symbols():
    resolver = EntityResolver()
    text = (
        "ITC Ltd posted solid cigarette revenues. ITC Limited also saw hotel occupancy rebound. "
        "Analysts maintain positive outlook for ITC."
    )
    assert resolver.resolve(text) == ("ITC",)


def test_overlapping_aliases_and_deterministic_precedence():
    resolver = EntityResolver()
    # "Tata Consultancy Services" must resolve to "TCS" and NOT leave an ambiguous "TATA"
    details = resolver.resolve_detailed("Tata Consultancy Services reports quarterly results.")
    assert details.symbols == ("TCS",)
    assert details.ambiguous_mentions == ()

    # "Eicher Motors" and "Royal Enfield" both resolve to "EICHERMOT"
    details2 = resolver.resolve_detailed("Eicher Motors reports rising Royal Enfield sales.")
    assert details2.symbols == ("EICHERMOT",)


def test_ambiguous_and_unknown_company_names():
    resolver = EntityResolver()
    # Standalone "Tata" without subsidiary modifier is identified as ambiguous and not arbitrarily resolved
    details = resolver.resolve_detailed("Tata group explores consolidation across legacy business units.")
    assert details.symbols == ()
    assert "TATA" in details.ambiguous_mentions

    # Unknown company name
    details_unknown = resolver.resolve_detailed("Acme Global Widget Enterprise signs lease.")
    assert details_unknown.symbols == ()
    assert details_unknown.ambiguous_mentions == ()


def test_unicode_punctuation_and_whitespace_variations():
    resolver = EntityResolver()
    # L&T variations
    assert resolver.resolve("L&T secures major EPC infrastructure contract.") == ("LT",)
    assert resolver.resolve("L & T construction division wins metro rail order.") == ("LT",)
    assert resolver.resolve("Larsen & Toubro announces international order win.") == ("LT",)
    assert resolver.resolve("Larsen and Toubro board approves dividend.") == ("LT",)

    # Dr. Reddy's variations (with smart quotes and punctuation)
    assert resolver.resolve("Dr. Reddy's receives USFDA establishment inspection report.") == ("DRREDDY",)
    assert resolver.resolve("Dr Reddy’s Laboratories launches generic medication.") == ("DRREDDY",)
    assert resolver.resolve("Dr Reddys gets regulatory clearance.") == ("DRREDDY",)

    # M&M variations
    assert resolver.resolve("M&M reports tractor and utility vehicle sales.") == ("M&M",)
    assert resolver.resolve("Mahindra & Mahindra expands electric SUV production.") == ("M&M",)


def test_deterministic_output_independent_of_alias_registry_order():
    # Construct resolver with shuffled aliases
    items = list(DEFAULT_EQUITY_ALIASES.items())
    sample_text = (
        "Reliance Industries and HDFC Bank lead morning trading gains, "
        "while Tata Consultancy Services and ITC remain resilient."
    )

    expected = EntityResolver().resolve(sample_text)

    for seed in (42, 101, 999):
        shuffled = items.copy()
        random.Random(seed).shuffle(shuffled)
        shuffled_dict = dict(shuffled)
        custom_resolver = EntityResolver(aliases=shuffled_dict, include_defaults=False)
        assert custom_resolver.resolve(sample_text) == expected


def test_integration_with_equity_news_rss_provider():
    xml_feed = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <item>
          <title>Tata Consultancy Services inks European cloud partnership</title>
          <pubDate>Mon, 12 Oct 2026 07:30:00 GMT</pubDate>
          <description>TCS deployed enterprise architecture across multiple jurisdictions.</description>
          <link>https://example.com/tcs-deal?utm_source=rss</link>
        </item>
        <item>
          <title>Royal Enfield domestic dispatch numbers show growth</title>
          <pubDate>Mon, 12 Oct 2026 08:00:00 GMT</pubDate>
          <description>Eicher Motors reports premium motorcycle sales expansion.</description>
          <link>https://example.com/eicher-sales</link>
        </item>
      </channel>
    </rss>
    """
    from research.providers.http_client import HttpFetchClient

    client = HttpFetchClient(
        min_interval_seconds=0.0,
        transport=lambda req: HttpResponse(status_code=200, body=xml_feed.encode("utf-8"), headers={}),
    )
    provider = EquityNewsRssProvider(
        source_id="rss-entity-test",
        url="https://mock.example/feed",
        client=client,
        clock=lambda: datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc),
    )

    # 1. Fetch specifically for TCS
    tcs_docs = provider.fetch(
        symbols=["TCS"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    assert len(tcs_docs) == 1
    assert tcs_docs[0].symbols == ("TCS",)
    assert tcs_docs[0].entities == ("TCS",)

    # 2. Fetch specifically for EICHERMOT
    eicher_docs = provider.fetch(
        symbols=["EICHERMOT"],
        start=datetime(2026, 10, 12, 0, 0, tzinfo=timezone.utc),
        end=datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc),
    )
    assert len(eicher_docs) == 1
    assert eicher_docs[0].symbols == ("EICHERMOT",)
    assert eicher_docs[0].entities == ("EICHERMOT",)


def test_backward_compatibility_with_entity_master(tmp_path):
    # Verify EntityMaster from RB-3 continues to work seamlessly
    csv_file = tmp_path / "entities.csv"
    csv_file.write_text(
        "symbol,company_name,isin\n"
        "ITC,ITC Limited,INE154A01025\n"
        "TCS,Tata Consultancy Services,INE467B01029\n",
        encoding="utf-8",
    )
    master = EntityMaster.from_csv(csv_file)
    assert master.resolve("ITC Limited") == "ITC"
    assert master.resolve("Tata Consultancy Services") == "TCS"
    assert master.resolve("INE154A01025") == "ITC"


def test_document_normalizer_symbol_normalization_and_causality():
    normalizer = DocumentNormalizer()
    now_utc = datetime(2026, 10, 12, 12, 0, tzinfo=timezone.utc)
    pub_utc = datetime(2026, 10, 12, 10, 0, tzinfo=timezone.utc)

    # Document with exchange-annotated symbols
    doc = normalizer.normalize_record(
        source_id="exchange-feed",
        external_id="ann-001",
        title="<b>Quarterly Dividend Announcement</b>",
        raw_content="<p>ITC board recommends dividend.</p>",
        published_at=pub_utc,
        observed_at=now_utc,
        symbols=("ITC.NS", "NSE:RELIANCE"),
    )
    # Symbols are normalized to canonical uppercase tickers without exchange suffix
    assert doc.symbols == ("ITC", "RELIANCE")
    assert doc.entities == ()
    # Strict causality preserved
    assert doc.published_at <= doc.observed_at
    assert doc.available_at >= doc.observed_at
    assert doc.processed_at >= doc.observed_at

