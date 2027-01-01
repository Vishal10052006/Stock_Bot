"""Deterministic Financial Event Extractor for Indian Equities.

Extracts canonical ResearchEvent records from normalized ResearchDocument instances.
Associates resolved symbols/entities, computes deterministic event IDs, extracts
explicit quantitative measures, and attaches explainable sentiment and importance.
"""
from __future__ import annotations

import re
from hashlib import sha256
from typing import Sequence

from research.contracts.models import EventType, ResearchDocument, ResearchEvent
from research.events.quantity_parser import parse_financial_quantities
from research.events.scoring import EventImportanceScorer
from research.events.taxonomy import (
    EventCategory,
    EventSubtype,
    category_to_event_type,
)
from research.sentiment.engine import FinancialSentimentEngine

# Category and Subtype rule patterns
_RULES = [
    # 1. Regulatory & Litigation
    (
        EventCategory.REGULATORY_POLICY,
        EventSubtype.SEBI_ORDER,
        re.compile(r"\b(sebi\s+(?:orders?|notice|ban|action|bar)|barred\s+by\s+sebi)\b", re.I),
        0.90,
    ),
    (
        EventCategory.REGULATORY_POLICY,
        EventSubtype.RBI_PENALTY,
        re.compile(r"\b(rbi\s+penal(?:ty|izes)|penalty\s+by\s+rbi)\b", re.I),
        0.85,
    ),
    (
        EventCategory.REGULATORY_POLICY,
        EventSubtype.SHOW_CAUSE,
        re.compile(r"\b(show[\s-]cause\s+notice)\b", re.I),
        0.80,
    ),
    (
        EventCategory.REGULATORY_POLICY,
        EventSubtype.STATUTORY_APPROVAL,
        re.compile(r"\b(cci\s+approval|rbi\s+approval|sebi\s+approval|gets?\s+approval|receives?\s+nod)\b", re.I),
        0.70,
    ),
    (
        EventCategory.LITIGATION_DISPUTES,
        EventSubtype.NCLT_INSOLVENCY,
        re.compile(r"\b(nclt|insolvency|bankruptcy\s+proceedings?)\b", re.I),
        0.85,
    ),
    (
        EventCategory.LITIGATION_DISPUTES,
        EventSubtype.TAX_DEMAND,
        re.compile(r"\b(tax\s+demand|gst\s+notice|it\s+demand|income\s+tax\s+demand)\b", re.I),
        0.75,
    ),
    (
        EventCategory.LITIGATION_DISPUTES,
        EventSubtype.COURT_ORDER,
        re.compile(r"\b(high\s+court|supreme\s+court|court\s+ruling|stay\s+order)\b", re.I),
        0.75,
    ),

    # 2. Management & Governance
    (
        EventCategory.MANAGEMENT_GOVERNANCE,
        EventSubtype.AUDITOR_RESIGNATION,
        re.compile(r"\b(auditor\s+resigns?|resignation\s+of\s+statutory\s+auditor)\b", re.I),
        0.85,
    ),
    (
        EventCategory.MANAGEMENT_GOVERNANCE,
        EventSubtype.MD_CEO_RESIGNATION,
        re.compile(r"\b(?:ceo|md|cfo|director)\s+(?:resigns?|steps\s+down|quits)\b|\bresignation\s+of\s+(?:ceo|md|cfo)\b", re.I),
        0.80,
    ),
    (
        EventCategory.MANAGEMENT_GOVERNANCE,
        EventSubtype.MD_CEO_APPOINTMENT,
        re.compile(r"\b(?:appoints?|names?|elevates?)\s+.*?\b(?:as\s+)?(?:ceo|md|cfo|director)\b|\bappointment\s+of\s+(?:ceo|md|cfo)\b", re.I),
        0.70,
    ),
    (
        EventCategory.MANAGEMENT_GOVERNANCE,
        EventSubtype.PROMOTER_PLEDGE,
        re.compile(r"\b(promoter\s+pledg(?:e|ing)|revocation\s+of\s+pledge)\b", re.I),
        0.70,
    ),

    # 3. Earnings
    (
        EventCategory.EARNINGS,
        EventSubtype.EARNINGS_BEAT,
        re.compile(r"\b(?:profit|pat|revenue|ebitda)\s+(?:beats?|surges?|jumps?|soars?)\b|\bbeats?\s+(?:street|estimates?)\b", re.I),
        0.85,
    ),
    (
        EventCategory.EARNINGS,
        EventSubtype.EARNINGS_MISS,
        re.compile(r"\b(?:profit|pat|revenue|ebitda)\s+(?:misses?|slumps?|plunges?|drops?)\b|\bmiss(?:es)?\s+(?:street|estimates?)\b", re.I),
        0.85,
    ),
    (
        EventCategory.EARNINGS,
        EventSubtype.EARNINGS_RESULT,
        re.compile(r"\b(q[1-4]\s+(?:results?|pat|profit|net\s+profit|earnings)|quarterly\s+results?|fy\d{2}\s+results?)\b", re.I),
        0.80,
    ),

    # 4. Dividends & Corporate Actions
    (
        EventCategory.DIVIDENDS_CORPORATE_ACTIONS,
        EventSubtype.DIVIDEND_INTERIM,
        re.compile(r"\b(interim\s+dividend)\b", re.I),
        0.75,
    ),
    (
        EventCategory.DIVIDENDS_CORPORATE_ACTIONS,
        EventSubtype.DIVIDEND_FINAL,
        re.compile(r"\b(final\s+dividend|special\s+dividend|dividend\s+of\s+rs)\b", re.I),
        0.75,
    ),
    (
        EventCategory.DIVIDENDS_CORPORATE_ACTIONS,
        EventSubtype.BONUS_ISSUE,
        re.compile(r"\b(bonus\s+issue|bonus\s+shares?|issue\s+of\s+bonus)\b", re.I),
        0.75,
    ),
    (
        EventCategory.DIVIDENDS_CORPORATE_ACTIONS,
        EventSubtype.STOCK_SPLIT,
        re.compile(r"\b(stock\s+split|split\s+of\s+shares?|sub[\s-]division\s+of\s+shares?)\b", re.I),
        0.75,
    ),
    (
        EventCategory.DIVIDENDS_CORPORATE_ACTIONS,
        EventSubtype.BUYBACK,
        re.compile(r"\b(share\s+buyback|buyback\s+of\s+shares?|board\s+approves\s+buyback)\b", re.I),
        0.80,
    ),

    # 5. Orders & Contracts
    (
        EventCategory.ORDERS_CONTRACTS,
        EventSubtype.DEFENCE_ORDER,
        re.compile(r"\b(defence\s+order|contract\s+from\s+ministry\s+of\s+defence)\b", re.I),
        0.80,
    ),
    (
        EventCategory.ORDERS_CONTRACTS,
        EventSubtype.EXPORT_ORDER,
        re.compile(r"\b(export\s+order|international\s+contract|overseas\s+deal)\b", re.I),
        0.75,
    ),
    (
        EventCategory.ORDERS_CONTRACTS,
        EventSubtype.ORDER_WIN,
        re.compile(r"\b(bagged\s+order|wins?\s+(?:order|contract|deal)|awarded\s+contract|receives?\s+order|work\s+order)\b", re.I),
        0.75,
    ),

    # 6. M&A & Restructuring
    (
        EventCategory.MERGERS_ACQUISITIONS,
        EventSubtype.DEMERGER,
        re.compile(r"\b(demerger|spin[\s-]off|demerge)\b", re.I),
        0.80,
    ),
    (
        EventCategory.MERGERS_ACQUISITIONS,
        EventSubtype.ACQUISITION,
        re.compile(r"\b(acquires?|acquisition|takeover|buys?\s+(?:\d+%\s+)?stake)\b", re.I),
        0.80,
    ),
    (
        EventCategory.MERGERS_ACQUISITIONS,
        EventSubtype.MERGER,
        re.compile(r"\b(merger|amalgamation|to\s+merge)\b", re.I),
        0.80,
    ),

    # 7. Guidance & Outlook
    (
        EventCategory.GUIDANCE_OUTLOOK,
        EventSubtype.CAPEX_PLAN,
        re.compile(r"\b(capex\s+plan|capacity\s+expansion|investment\s+of\s+rs)\b", re.I),
        0.70,
    ),
    (
        EventCategory.GUIDANCE_OUTLOOK,
        EventSubtype.REVENUE_GUIDANCE,
        re.compile(r"\b(revenue\s+guidance|growth\s+guidance|forecasts?|outlook)\b", re.I),
        0.70,
    ),

    # 8. Operational Disruptions
    (
        EventCategory.OPERATIONAL_DISRUPTIONS,
        EventSubtype.PLANT_SHUTDOWN,
        re.compile(r"\b(plant\s+shutdown|operations\s+halted|production\s+suspended|strike|lockout|fire\s+incident)\b", re.I),
        0.80,
    ),

    # 9. Macro & Sector
    (
        EventCategory.MACRO_ECONOMICS,
        EventSubtype.RBI_REPO_RATE,
        re.compile(r"\b(repo\s+rate|rbi\s+mpc|monetary\s+policy\s+committee|interest\s+rate\s+hike)\b", re.I),
        0.75,
    ),
    (
        EventCategory.MACRO_ECONOMICS,
        EventSubtype.INFLATION_CPI,
        re.compile(r"\b(cpi\s+inflation|retail\s+inflation|wpi\s+inflation)\b", re.I),
        0.70,
    ),
    (
        EventCategory.MACRO_ECONOMICS,
        EventSubtype.CRUDE_OIL,
        re.compile(r"\b(crude\s+oil|brent\s+crude|oil\s+prices?|energy\s+shock)\b", re.I),
        0.75,
    ),
    (
        EventCategory.MACRO_ECONOMICS,
        EventSubtype.CURRENCY_INR,
        re.compile(r"\b(rupee|usd[\s/-]?inr|inr\s+depreciation|currency\s+volatility)\b", re.I),
        0.70,
    ),
    (
        EventCategory.SECTOR_DYNAMICS,
        EventSubtype.AUTO_MONTHLY_SALES,
        re.compile(r"\b(monthly\s+auto\s+sales|vehicle\s+sales|tractor\s+sales)\b", re.I),
        0.65,
    ),

    # 10. Analyst
    (
        EventCategory.ANALYST_RATINGS,
        EventSubtype.ANALYST_UPGRADE,
        re.compile(r"\b(upgrades?\s+to\s+buy|rating\s+upgrade|target\s+raised)\b", re.I),
        0.60,
    ),
    (
        EventCategory.ANALYST_RATINGS,
        EventSubtype.ANALYST_DOWNGRADE,
        re.compile(r"\b(downgrades?\s+to\s+sell|rating\s+downgrade|target\s+slashed)\b", re.I),
        0.60,
    ),

    # 11. Rumor / Speculation
    (
        EventCategory.RUMOR_SPECULATION,
        EventSubtype.MARKET_RUMOR,
        re.compile(r"\b(sources\s+say|buzz\s+suggests|unconfirmed\s+report|market\s+speculation|rumours?|rumors?)\b", re.I),
        0.50,
    ),
]

_RUMOR_CHECK = re.compile(
    r"\b(sources\s+say|buzz\s+suggests|unconfirmed\s+reports?|market\s+speculation|rumours?|rumors?|media\s+reports?\s+claim)\b",
    re.IGNORECASE,
)


class FinancialEventExtractor:
    """Deterministic extractor converting ResearchDocuments into canonical ResearchEvents."""

    def __init__(self, sentiment_engine: FinancialSentimentEngine | None = None) -> None:
        self.sentiment_engine = sentiment_engine or FinancialSentimentEngine()

    def extract(self, document: ResearchDocument) -> tuple[ResearchEvent, ...]:
        """Extract structured financial events from a normalized ResearchDocument."""
        full_text = f"{document.title}\n{document.content}"
        quantities = parse_financial_quantities(full_text)
        sentiment_analysis = self.sentiment_engine.analyze_text(full_text)

        is_rumor = bool(_RUMOR_CHECK.search(full_text))

        events: list[ResearchEvent] = []
        matched_categories: set[EventCategory] = set()

        for category, subtype, pattern, rule_conf in _RULES:
            match = pattern.search(full_text)
            if match and category not in matched_categories:
                matched_categories.add(category)
                event_type = category_to_event_type(category)
                evidence = match.group(0)

                # Importance scoring
                importance = EventImportanceScorer.score(
                    category=category,
                    subtype=subtype,
                    quantities=quantities,
                    is_rumor=is_rumor,
                )

                # Symbol association: associate each document symbol (or None if no symbol)
                target_symbols = document.symbols if document.symbols else (None,)

                for sym in target_symbols:
                    # Deterministic hash ID
                    raw_id = f"{document.document_id}:{category.value}:{subtype.value}:{sym or 'ALL'}:{evidence[:30]}"
                    event_id = sha256(raw_id.encode("utf-8")).hexdigest()[:24]

                    event = ResearchEvent(
                        event_id=event_id,
                        document_id=document.document_id,
                        event_type=event_type,
                        symbol=sym,
                        event_time=document.published_at,
                        available_at=document.available_at,
                        importance=importance,
                        confidence=min(1.0, rule_conf if sym else rule_conf * 0.8),
                        evidence=evidence,
                        attributes={
                            "category": category.value,
                            "subtype": subtype.value,
                            "entities": list(document.entities),
                            "quantities": [q.to_dict() for q in quantities],
                            "sentiment_label": sentiment_analysis.label,
                            "sentiment_score": sentiment_analysis.score,
                            "sentiment_confidence": sentiment_analysis.confidence,
                            "novelty_score": 1.0,
                            "is_rumor": is_rumor,
                            "is_confirmed": not is_rumor,
                            "source_id": document.source_id,
                            "title": document.title,
                            "extraction_method": "deterministic_rule_v2",
                        },
                    )
                    events.append(event)

        # Fallback if no specific rule matched but document exists
        if not events:
            cat = EventCategory.UNCLASSIFIED
            sub = EventSubtype.UNCLASSIFIED
            event_type = EventType.OTHER
            importance = EventImportanceScorer.score(
                category=cat,
                subtype=sub,
                quantities=quantities,
                is_rumor=is_rumor,
            )
            target_symbols = document.symbols if document.symbols else (None,)
            for sym in target_symbols:
                raw_id = f"{document.document_id}:UNCLASSIFIED:{sym or 'ALL'}"
                event_id = sha256(raw_id.encode("utf-8")).hexdigest()[:24]
                event = ResearchEvent(
                    event_id=event_id,
                    document_id=document.document_id,
                    event_type=event_type,
                    symbol=sym,
                    event_time=document.published_at,
                    available_at=document.available_at,
                    importance=importance,
                    confidence=0.4,
                    evidence=document.title[:80],
                    attributes={
                        "category": cat.value,
                        "subtype": sub.value,
                        "entities": list(document.entities),
                        "quantities": [q.to_dict() for q in quantities],
                        "sentiment_label": sentiment_analysis.label,
                        "sentiment_score": sentiment_analysis.score,
                        "sentiment_confidence": sentiment_analysis.confidence,
                        "novelty_score": 1.0,
                        "is_rumor": is_rumor,
                        "is_confirmed": not is_rumor,
                        "source_id": document.source_id,
                        "title": document.title,
                        "extraction_method": "fallback_unclassified",
                    },
                )
                events.append(event)

        return tuple(events)

    def detect(self, document: ResearchDocument) -> tuple[ResearchEvent, ...]:
        """Drop-in adapter compatibility for legacy EventDetector callers."""
        return self.extract(document)

