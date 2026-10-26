"""Canonical financial event taxonomy and quantitative contracts for Indian equities.

Covers 14 primary categories, granular subtypes, and structured financial quantities.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Mapping

from research.contracts.models import EventType


class EventCategory(str, Enum):
    EARNINGS = "EARNINGS"
    DIVIDENDS_CORPORATE_ACTIONS = "DIVIDENDS_CORPORATE_ACTIONS"
    GUIDANCE_OUTLOOK = "GUIDANCE_OUTLOOK"
    MERGERS_ACQUISITIONS = "MERGERS_ACQUISITIONS"
    REGULATORY_POLICY = "REGULATORY_POLICY"
    LITIGATION_DISPUTES = "LITIGATION_DISPUTES"
    MANAGEMENT_GOVERNANCE = "MANAGEMENT_GOVERNANCE"
    ORDERS_CONTRACTS = "ORDERS_CONTRACTS"
    OPERATIONAL_DISRUPTIONS = "OPERATIONAL_DISRUPTIONS"
    MACRO_ECONOMICS = "MACRO_ECONOMICS"
    SECTOR_DYNAMICS = "SECTOR_DYNAMICS"
    ANALYST_RATINGS = "ANALYST_RATINGS"
    RUMOR_SPECULATION = "RUMOR_SPECULATION"
    UNCLASSIFIED = "UNCLASSIFIED"


class EventSubtype(str, Enum):
    # Earnings
    EARNINGS_RESULT = "EARNINGS_RESULT"
    EARNINGS_BEAT = "EARNINGS_BEAT"
    EARNINGS_MISS = "EARNINGS_MISS"
    EARNINGS_PREVIEW = "EARNINGS_PREVIEW"
    CONCALL = "CONCALL"

    # Dividends & Corporate Actions
    DIVIDEND_INTERIM = "DIVIDEND_INTERIM"
    DIVIDEND_FINAL = "DIVIDEND_FINAL"
    DIVIDEND_SPECIAL = "DIVIDEND_SPECIAL"
    BONUS_ISSUE = "BONUS_ISSUE"
    STOCK_SPLIT = "STOCK_SPLIT"
    BUYBACK = "BUYBACK"
    RIGHTS_ISSUE = "RIGHTS_ISSUE"

    # Guidance & Outlook
    REVENUE_GUIDANCE = "REVENUE_GUIDANCE"
    MARGIN_GUIDANCE = "MARGIN_GUIDANCE"
    CAPEX_PLAN = "CAPEX_PLAN"
    CAPACITY_EXPANSION = "CAPACITY_EXPANSION"

    # M&A & Restructuring
    MERGER = "MERGER"
    ACQUISITION = "ACQUISITION"
    DEMERGER = "DEMERGER"
    STAKE_SALE = "STAKE_SALE"
    JOINT_VENTURE = "JOINT_VENTURE"

    # Regulatory & Policy
    SEBI_ORDER = "SEBI_ORDER"
    RBI_PENALTY = "RBI_PENALTY"
    REGULATORY_BAN = "REGULATORY_BAN"
    SHOW_CAUSE = "SHOW_CAUSE"
    STATUTORY_APPROVAL = "STATUTORY_APPROVAL"
    POLICY_CHANGE = "POLICY_CHANGE"

    # Litigation & Legal
    COURT_ORDER = "COURT_ORDER"
    NCLT_INSOLVENCY = "NCLT_INSOLVENCY"
    TAX_DEMAND = "TAX_DEMAND"
    DISPUTE = "DISPUTE"

    # Management & Governance
    MD_CEO_APPOINTMENT = "MD_CEO_APPOINTMENT"
    MD_CEO_RESIGNATION = "MD_CEO_RESIGNATION"
    AUDITOR_RESIGNATION = "AUDITOR_RESIGNATION"
    PROMOTER_PLEDGE = "PROMOTER_PLEDGE"
    BOARD_CHANGE = "BOARD_CHANGE"

    # Orders & Contracts
    ORDER_WIN = "ORDER_WIN"
    CONTRACT_AWARD = "CONTRACT_AWARD"
    EXPORT_ORDER = "EXPORT_ORDER"
    DEFENCE_ORDER = "DEFENCE_ORDER"

    # Operational & Disruptions
    PLANT_SHUTDOWN = "PLANT_SHUTDOWN"
    FIRE_ACCIDENT = "FIRE_ACCIDENT"
    LABOR_STRIKE = "LABOR_STRIKE"
    NATURAL_DISASTER = "NATURAL_DISASTER"

    # Macro
    RBI_REPO_RATE = "RBI_REPO_RATE"
    INFLATION_CPI = "INFLATION_CPI"
    GDP_GROWTH = "GDP_GROWTH"
    CRUDE_OIL = "CRUDE_OIL"
    CURRENCY_INR = "CURRENCY_INR"

    # Sector
    SECTOR_POLICY = "SECTOR_POLICY"
    AUTO_MONTHLY_SALES = "AUTO_MONTHLY_SALES"
    TELECOM_AGR = "TELECOM_AGR"
    BANK_CREDIT_GROWTH = "BANK_CREDIT_GROWTH"

    # Analyst
    ANALYST_UPGRADE = "ANALYST_UPGRADE"
    ANALYST_DOWNGRADE = "ANALYST_DOWNGRADE"
    TARGET_PRICE_REVISION = "TARGET_PRICE_REVISION"
    INITIATION = "INITIATION"

    # Rumor & Speculation
    MARKET_RUMOR = "MARKET_RUMOR"
    UNCONFIRMED_REPORT = "UNCONFIRMED_REPORT"

    # Unclassified
    GENERAL_UPDATE = "GENERAL_UPDATE"
    UNCLASSIFIED = "UNCLASSIFIED"


@dataclass(frozen=True, slots=True)
class FinancialQuantity:
    """Explicit quantitative financial measure extracted from evidence."""

    metric: str
    value: float
    unit: str
    currency: str = "INR"
    period: str | None = None
    is_estimate: bool = False
    direction: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> FinancialQuantity:
        return cls(
            metric=str(data["metric"]),
            value=float(data["value"]),
            unit=str(data["unit"]),
            currency=str(data.get("currency", "INR")),
            period=str(data["period"]) if data.get("period") is not None else None,
            is_estimate=bool(data.get("is_estimate", False)),
            direction=str(data["direction"]) if data.get("direction") is not None else None,
        )


def category_to_event_type(category: EventCategory | str) -> EventType:
    """Map canonical EventCategory to core EventType enum."""
    val = category.value if isinstance(category, EventCategory) else str(category)
    mapping = {
        EventCategory.EARNINGS.value: EventType.EARNINGS,
        EventCategory.DIVIDENDS_CORPORATE_ACTIONS.value: EventType.CORPORATE_ACTION,
        EventCategory.GUIDANCE_OUTLOOK.value: EventType.GUIDANCE,
        EventCategory.MERGERS_ACQUISITIONS.value: EventType.CORPORATE_ACTION,
        EventCategory.REGULATORY_POLICY.value: EventType.REGULATORY,
        EventCategory.LITIGATION_DISPUTES.value: EventType.LITIGATION,
        EventCategory.MANAGEMENT_GOVERNANCE.value: EventType.MANAGEMENT,
        EventCategory.ORDERS_CONTRACTS.value: EventType.ORDER_CONTRACT,
        EventCategory.OPERATIONAL_DISRUPTIONS.value: EventType.DISRUPTION,
        EventCategory.MACRO_ECONOMICS.value: EventType.MACRO,
        EventCategory.SECTOR_DYNAMICS.value: EventType.SECTOR,
        EventCategory.ANALYST_RATINGS.value: EventType.ANALYST_RATING,
        EventCategory.RUMOR_SPECULATION.value: EventType.RUMOR,
        EventCategory.UNCLASSIFIED.value: EventType.UNCLASSIFIED,
    }
    return mapping.get(val, EventType.OTHER)

