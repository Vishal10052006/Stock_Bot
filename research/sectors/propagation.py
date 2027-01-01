"""Canonical Sector Taxonomy and Propagation Engine for Indian Equities.

Maps equities to sectors, defines transmission mechanisms for macro and sector events,
and propagates events to peer stocks with explainable attenuation and transmission reasons.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Mapping, Sequence

from research.contracts.models import ResearchEvent


class SectorCategory(str, Enum):
    BANKING_FINANCE = "BANKING_FINANCE"
    IT_TECHNOLOGY = "IT_TECHNOLOGY"
    OIL_GAS_ENERGY = "OIL_GAS_ENERGY"
    AUTOMOTIVE = "AUTOMOTIVE"
    FMCG = "FMCG"
    METALS_MINING = "METALS_MINING"
    PHARMACEUTICALS = "PHARMACEUTICALS"
    INFRASTRUCTURE_CAPITAL_GOODS = "INFRASTRUCTURE_CAPITAL_GOODS"
    TELECOM = "TELECOM"
    POWER_UTILITIES = "POWER_UTILITIES"
    CHEMICALS_PAINTS = "CHEMICALS_PAINTS"
    AVIATION = "AVIATION"
    REALTY = "REALTY"
    BROADER_MARKET = "BROADER_MARKET"

    # Convenient aliases
    BANKING = "BANKING_FINANCE"
    IT = "IT_TECHNOLOGY"
    ENERGY = "OIL_GAS_ENERGY"
    AUTO = "AUTOMOTIVE"
    PAINTS = "CHEMICALS_PAINTS"


# Direct Symbol to Primary Sector Mapping
SYMBOL_SECTOR_MAP: dict[str, SectorCategory] = {
    # Banking & Financial Services
    "HDFCBANK": SectorCategory.BANKING_FINANCE,
    "ICICIBANK": SectorCategory.BANKING_FINANCE,
    "SBIN": SectorCategory.BANKING_FINANCE,
    "KOTAKBANK": SectorCategory.BANKING_FINANCE,
    "AXISBANK": SectorCategory.BANKING_FINANCE,
    "INDUSINDBK": SectorCategory.BANKING_FINANCE,
    "BAJFINANCE": SectorCategory.BANKING_FINANCE,
    "BAJAJFINSV": SectorCategory.BANKING_FINANCE,
    "CANBK": SectorCategory.BANKING_FINANCE,
    "PNB": SectorCategory.BANKING_FINANCE,
    "BANKBARODA": SectorCategory.BANKING_FINANCE,
    "SHRIRAMFIN": SectorCategory.BANKING_FINANCE,

    # IT & Technology
    "TCS": SectorCategory.IT_TECHNOLOGY,
    "INFY": SectorCategory.IT_TECHNOLOGY,
    "WIPRO": SectorCategory.IT_TECHNOLOGY,
    "HCLTECH": SectorCategory.IT_TECHNOLOGY,
    "TECHM": SectorCategory.IT_TECHNOLOGY,
    "LTIM": SectorCategory.IT_TECHNOLOGY,

    # Oil, Gas & Energy
    "RELIANCE": SectorCategory.OIL_GAS_ENERGY,
    "ONGC": SectorCategory.OIL_GAS_ENERGY,
    "BPCL": SectorCategory.OIL_GAS_ENERGY,
    "IOC": SectorCategory.OIL_GAS_ENERGY,

    # Automotive
    "EICHERMOT": SectorCategory.AUTOMOTIVE,
    "MARUTI": SectorCategory.AUTOMOTIVE,
    "TATAMOTORS": SectorCategory.AUTOMOTIVE,
    "M&M": SectorCategory.AUTOMOTIVE,
    "BAJAJ-AUTO": SectorCategory.AUTOMOTIVE,

    # FMCG & Consumer
    "ITC": SectorCategory.FMCG,
    "HINDUNILVR": SectorCategory.FMCG,
    "BRITANNIA": SectorCategory.FMCG,
    "NESTLEIND": SectorCategory.FMCG,
    "TATACONSUM": SectorCategory.FMCG,

    # Metals & Mining
    "TATASTEEL": SectorCategory.METALS_MINING,
    "JSWSTEEL": SectorCategory.METALS_MINING,
    "HINDALCO": SectorCategory.METALS_MINING,
    "VEDL": SectorCategory.METALS_MINING,
    "COALINDIA": SectorCategory.METALS_MINING,

    # Pharmaceuticals & Healthcare
    "SUNPHARMA": SectorCategory.PHARMACEUTICALS,
    "DRREDDY": SectorCategory.PHARMACEUTICALS,
    "CIPLA": SectorCategory.PHARMACEUTICALS,
    "DIVISLAB": SectorCategory.PHARMACEUTICALS,
    "APOLLOHOSP": SectorCategory.PHARMACEUTICALS,

    # Infrastructure, Capital Goods, Defence
    "LT": SectorCategory.INFRASTRUCTURE_CAPITAL_GOODS,
    "BEL": SectorCategory.INFRASTRUCTURE_CAPITAL_GOODS,

    # Power & Utilities
    "NTPC": SectorCategory.POWER_UTILITIES,
    "POWERGRID": SectorCategory.POWER_UTILITIES,

    # Telecom
    "BHARTIARTL": SectorCategory.TELECOM,

    # Paints & Chemicals
    "ASIANPAINT": SectorCategory.CHEMICALS_PAINTS,

    # Retail / Consumer Discretionary
    "TITAN": SectorCategory.FMCG,
    "TRENT": SectorCategory.FMCG,
}


@dataclass(frozen=True, slots=True)
class PropagatedEventEffect:
    """Explainable propagated news risk effect for a peer or sector-linked stock."""
    target_symbol: str
    origin_symbol: str | None
    sector: SectorCategory
    transmission_channel: str
    impact_direction: str  # POSITIVE, NEGATIVE, VOLATILITY, NEUTRAL
    attenuation_factor: float  # [0.1 to 1.0] multiplier on importance
    derived_importance: float
    explanation: str

    @property
    def source_symbol(self) -> str | None:
        return self.origin_symbol


class SectorPropagationEngine:
    """Evaluates cross-stock and sector transmission channels for market events."""

    def __init__(self, symbol_sector_map: Mapping[str, SectorCategory] | None = None) -> None:
        self.symbol_sector_map = dict(symbol_sector_map or SYMBOL_SECTOR_MAP)

    def get_symbol_sector(self, symbol: str) -> SectorCategory | None:
        return self.symbol_sector_map.get(symbol.strip().upper())

    get_sector = get_symbol_sector

    def get_sector_peers(self, symbol: str) -> tuple[str, ...]:
        norm_sym = symbol.strip().upper()
        sec = self.get_symbol_sector(norm_sym)
        if not sec:
            return ()
        return tuple(
            s for s, s_sec in self.symbol_sector_map.items()
            if s_sec == sec and s != norm_sym
        )

    get_peers = get_sector_peers

    def evaluate_cross_stock_impact(
        self,
        event: ResearchEvent,
        target_symbol: str,
    ) -> PropagatedEventEffect | None:
        """Check if an event originating on another stock or macro level affects target_symbol."""
        target = target_symbol.strip().upper()
        origin = event.symbol.strip().upper() if event.symbol else None
        target_sector = self.get_symbol_sector(target)

        # 1. Direct stock event: no propagation needed here, direct evaluation handles it
        if origin == target:
            return None

        # 2. Macro / Policy event (origin is None or event_type is MACRO / REGULATORY)
        cat = str(event.attributes.get("category", "")).upper()
        sub = str(event.attributes.get("subtype", "")).upper()
        ev_type_str = str(getattr(event, "event_type", "")).upper()
        ev_text = event.evidence.upper()

        is_macro_origin = origin in ("MACRO", None, "")
        is_macro_type = any(m in ev_type_str for m in ("MACRO", "COMMODITY", "POLICY", "REGULATORY"))
        is_macro_ev = any(k in ev_text for k in ("CRUDE", "BRENT", "REPO", "RBI", "INFLATION", "RUPEE", "INTEREST RATE"))

        if is_macro_origin or is_macro_type or is_macro_ev or cat == "MACRO_ECONOMICS" or sub in ("RBI_REPO_RATE", "INFLATION_CPI", "CRUDE_OIL", "CURRENCY_INR"):
            macro_res = self._evaluate_macro_transmission(event, target, target_sector)
            if macro_res is not None:
                return macro_res

        # 3. Sector-wide dynamics or regulatory rule applying to sector
        if cat in ("SECTOR_DYNAMICS", "REGULATORY_POLICY") and not origin:
            return self._evaluate_sector_wide_transmission(event, target, target_sector)

        # 4. Intra-sector peer event propagation (e.g. peer guidance, auditor resignation, leadership)
        if origin and target_sector and self.get_symbol_sector(origin) == target_sector:
            return self._evaluate_peer_transmission(event, target, origin, target_sector)

        # 5. Cross-sector dependency (e.g. Crude oil shock on Paints or Aviation)
        if origin and ("CRUDE" in ev_text or "OIL" in ev_text):
            if target_sector == SectorCategory.CHEMICALS_PAINTS:
                return PropagatedEventEffect(
                    target_symbol=target,
                    origin_symbol=origin,
                    sector=target_sector,
                    transmission_channel="COMMODITY_INPUT_COST",
                    impact_direction="NEGATIVE" if "SURGE" in ev_text or "SPIKE" in ev_text else "NEUTRAL",
                    attenuation_factor=0.80,
                    derived_importance=round(event.importance * 0.80, 3),
                    explanation=f"Crude oil input-cost transmission from {origin} to Asian Paints and paints sector ({target}).",
                )

        return None

    def _evaluate_macro_transmission(
        self,
        event: ResearchEvent,
        target: str,
        target_sector: SectorCategory | None,
    ) -> PropagatedEventEffect | None:
        sub = str(event.attributes.get("subtype", "")).upper()
        ev_text = event.evidence.upper()
        pol = str(event.attributes.get("policy", "")).upper()
        comm = str(event.attributes.get("commodity", "")).upper()

        if "REPO_RATE" in sub or "INTEREST_RATE" in ev_text or "REPO" in ev_text or "RATE_HIKE" in pol or "RATE HIKE" in ev_text:
            if target_sector == SectorCategory.BANKING_FINANCE:
                return PropagatedEventEffect(
                    target_symbol=target,
                    origin_symbol=None,
                    sector=target_sector,
                    transmission_channel="MACRO_RATE_CYCLE",
                    impact_direction="VOLATILITY",
                    attenuation_factor=0.80,
                    derived_importance=round(event.importance * 0.80, 3),
                    explanation=f"RBI interest rate policy adjustment directly impacts banking sector net interest margins ({target}).",
                )
            if target_sector in (SectorCategory.AUTOMOTIVE, SectorCategory.REALTY):
                return PropagatedEventEffect(
                    target_symbol=target,
                    origin_symbol=None,
                    sector=target_sector,
                    transmission_channel="MACRO_RATE_CYCLE",
                    impact_direction="NEGATIVE" if "HIKE" in ev_text or "HIKE" in pol else "POSITIVE" if "CUT" in ev_text else "VOLATILITY",
                    attenuation_factor=0.65,
                    derived_importance=round(event.importance * 0.65, 3),
                    explanation=f"Interest rate movement transmits to rate-sensitive auto/realty consumer loans ({target}).",
                )

        if "CRUDE_OIL" in sub or "CRUDE" in ev_text or "CRUDE" in comm or "BRENT" in ev_text:
            if target_sector == SectorCategory.OIL_GAS_ENERGY:
                return PropagatedEventEffect(
                    target_symbol=target,
                    origin_symbol=None,
                    sector=target_sector,
                    transmission_channel="ENERGY_COMMODITY_PRICING",
                    impact_direction="POSITIVE" if "SURGE" in ev_text or "HIGH" in ev_text else "NEGATIVE",
                    attenuation_factor=0.80,
                    derived_importance=round(event.importance * 0.80, 3),
                    explanation=f"Crude oil price shock directly influences upstream/downstream energy realizations ({target}).",
                )
            if target_sector == SectorCategory.CHEMICALS_PAINTS:
                return PropagatedEventEffect(
                    target_symbol=target,
                    origin_symbol=None,
                    sector=target_sector,
                    transmission_channel="COMMODITY_INPUT_COST",
                    impact_direction="NEGATIVE" if "SURGE" in ev_text or "HIGH" in ev_text or "SPIKE" in ev_text else "POSITIVE",
                    attenuation_factor=0.80,
                    derived_importance=round(event.importance * 0.80, 3),
                    explanation=f"Crude oil monomer price shifts impact raw material margins for Asian Paints and paints sector ({target}).",
                )

        if "CURRENCY_INR" in sub or "RUPEE" in ev_text:
            if target_sector == SectorCategory.IT_TECHNOLOGY:
                return PropagatedEventEffect(
                    target_symbol=target,
                    origin_symbol=None,
                    sector=target_sector,
                    transmission_channel="FX_EXPORT_REALIZATION",
                    impact_direction="POSITIVE" if "WEAK" in ev_text or "FALL" in ev_text else "NEGATIVE",
                    attenuation_factor=0.70,
                    derived_importance=round(event.importance * 0.70, 3),
                    explanation=f"USD/INR exchange rate movement impacts IT services export realizations ({target}).",
                )

        return None

    def _evaluate_sector_wide_transmission(
        self,
        event: ResearchEvent,
        target: str,
        target_sector: SectorCategory | None,
    ) -> PropagatedEventEffect | None:
        ev_text = event.evidence.upper()
        if not target_sector:
            return None

        # Check if text references sector
        sec_name = target_sector.value.replace("_", " ")
        if sec_name in ev_text or target_sector.name.lower() in ev_text.lower():
            return PropagatedEventEffect(
                target_symbol=target,
                origin_symbol=None,
                sector=target_sector,
                transmission_channel="SECTOR_REGULATORY_POLICY",
                impact_direction="NEGATIVE" if "BAN" in ev_text or "PENALTY" in ev_text or "RESTRICT" in ev_text else "VOLATILITY",
                attenuation_factor=0.70,
                derived_importance=round(event.importance * 0.70, 3),
                explanation=f"Sector-wide regulatory policy notice directly applies to {target_sector.value} peers ({target}).",
            )
        return None

    def _evaluate_peer_transmission(
        self,
        event: ResearchEvent,
        target: str,
        origin: str,
        target_sector: SectorCategory,
    ) -> PropagatedEventEffect | None:
        sub = str(event.attributes.get("subtype", "")).upper()
        cat = str(event.attributes.get("category", "")).upper()

        ev_text = event.evidence.upper()
        ev_type_str = str(getattr(event, "event_type", "")).upper()

        # Sector heavyweight guidance (e.g. TCS / INFY in IT)
        is_guidance = (
            sub in ("REVENUE_GUIDANCE", "MARGIN_GUIDANCE", "EARNINGS_RESULT")
            or "GUIDANCE" in ev_type_str
            or "GUIDANCE" in ev_text
            or "REVENUE" in ev_text
        )
        if is_guidance and origin in ("TCS", "INFY", "WIPRO", "HCLTECH"):
            return PropagatedEventEffect(
                target_symbol=target,
                origin_symbol=origin,
                sector=target_sector,
                transmission_channel="INTRA_SECTOR_PEER_CONTAGION",
                impact_direction="POSITIVE" if "BEAT" in sub or "RAISE" in ev_text else "NEGATIVE" if "CUT" in ev_text or "SLASH" in ev_text or "MISS" in sub else "VOLATILITY",
                attenuation_factor=0.70,
                derived_importance=round(event.importance * 0.70, 3),
                explanation=f"Bellwether {origin} guidance/earnings transmits read-through expectations across IT peers ({target}).",
            )

        # Severe governance or auditor fraud at a peer creates sector-wide scrutiny
        if sub in ("AUDITOR_RESIGNATION", "NCLT_INSOLVENCY", "SEBI_ORDER") and event.importance >= 0.85:
            return PropagatedEventEffect(
                target_symbol=target,
                origin_symbol=origin,
                sector=target_sector,
                transmission_channel="SECTOR_GOVERNANCE_CONTAGION",
                impact_direction="NEGATIVE",
                attenuation_factor=0.45,
                derived_importance=round(event.importance * 0.45, 3),
                explanation=f"Severe governance shock at peer {origin} induces heightened sector scrutiny ({target}).",
            )

        return None
