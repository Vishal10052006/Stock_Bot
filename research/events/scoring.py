"""Deterministic importance and novelty scoring for financial events.

Scores are explainable, bounded in [0.0, 1.0], and never predict future prices.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Sequence

from research.events.taxonomy import EventCategory, EventSubtype, FinancialQuantity

# Baseline category importance weights
_CATEGORY_IMPORTANCE_BASE = {
    EventCategory.REGULATORY_POLICY.value: 0.85,
    EventCategory.LITIGATION_DISPUTES.value: 0.80,
    EventCategory.MANAGEMENT_GOVERNANCE.value: 0.70,
    EventCategory.EARNINGS.value: 0.75,
    EventCategory.MERGERS_ACQUISITIONS.value: 0.75,
    EventCategory.GUIDANCE_OUTLOOK.value: 0.65,
    EventCategory.ORDERS_CONTRACTS.value: 0.65,
    EventCategory.DIVIDENDS_CORPORATE_ACTIONS.value: 0.60,
    EventCategory.OPERATIONAL_DISRUPTIONS.value: 0.70,
    EventCategory.MACRO_ECONOMICS.value: 0.60,
    EventCategory.SECTOR_DYNAMICS.value: 0.50,
    EventCategory.ANALYST_RATINGS.value: 0.35,
    EventCategory.RUMOR_SPECULATION.value: 0.25,
    EventCategory.UNCLASSIFIED.value: 0.20,
}

_SUBTYPE_IMPORTANCE_BOOST = {
    EventSubtype.SEBI_ORDER.value: 0.15,
    EventSubtype.REGULATORY_BAN.value: 0.15,
    EventSubtype.RBI_PENALTY.value: 0.10,
    EventSubtype.AUDITOR_RESIGNATION.value: 0.15,
    EventSubtype.NCLT_INSOLVENCY.value: 0.15,
    EventSubtype.EARNINGS_BEAT.value: 0.05,
    EventSubtype.EARNINGS_MISS.value: 0.05,
    EventSubtype.BUYBACK.value: 0.05,
    EventSubtype.PLANT_SHUTDOWN.value: 0.10,
    EventSubtype.MARKET_RUMOR.value: -0.10,
    EventSubtype.UNCONFIRMED_REPORT.value: -0.10,
}


class EventImportanceScorer:
    """Computes deterministic importance scores based on category and financial scale."""

    @staticmethod
    def score(
        *,
        category: EventCategory | str,
        subtype: EventSubtype | str | None = None,
        quantities: Sequence[FinancialQuantity] = (),
        is_rumor: bool = False,
    ) -> float:
        cat_key = category.value if isinstance(category, EventCategory) else str(category)
        base = _CATEGORY_IMPORTANCE_BASE.get(cat_key, 0.3)

        # Subtype adjustment
        sub_key = subtype.value if isinstance(subtype, EventSubtype) else str(subtype or "")
        boost = _SUBTYPE_IMPORTANCE_BOOST.get(sub_key, 0.0)

        # Scale boost from financial quantities
        scale_boost = 0.0
        for q in quantities:
            if q.unit == "crore":
                if q.value >= 5000.0:
                    scale_boost = max(scale_boost, 0.15)
                elif q.value >= 1000.0:
                    scale_boost = max(scale_boost, 0.10)
                elif q.value >= 250.0:
                    scale_boost = max(scale_boost, 0.05)
            elif q.unit == "%":
                if q.value >= 50.0:
                    scale_boost = max(scale_boost, 0.10)
                elif q.value >= 20.0:
                    scale_boost = max(scale_boost, 0.05)

        # Rumor discount
        rumor_penalty = 0.2 if is_rumor else 0.0

        final = base + boost + scale_boost - rumor_penalty
        return max(0.05, min(1.0, round(final, 3)))


class EventNoveltyScorer:
    """Computes deterministic novelty scores by comparing against historical events."""

    def __init__(self, lookback: timedelta = timedelta(days=3)) -> None:
        self.lookback = lookback

    def score(
        *,
        event_time: datetime,
        event_fingerprint: str,
        prior_fingerprints: Sequence[tuple[datetime, str]],
    ) -> float:
        """Score novelty where prior identical or related fingerprints decay novelty.
        
        prior_fingerprints: list of (timestamp, fingerprint) for the same symbol/topic.
        """
        matches = 0
        for prior_time, prior_fp in prior_fingerprints:
            if prior_time <= event_time and (prior_fp == event_fingerprint or event_fingerprint in prior_fp or prior_fp in event_fingerprint):
                matches += 1

        if matches == 0:
            return 1.0
        elif matches == 1:
            return 0.40
        elif matches == 2:
            return 0.20
        else:
            return 0.10

