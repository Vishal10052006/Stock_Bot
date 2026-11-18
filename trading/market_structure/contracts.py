"""Contracts and schemas for Support & Resistance-Aware Entry Intelligence.

Defines schemas for:
- Support and resistance zones (major, minor, swing, session high/low, opening range, supply/demand, VWAP, MAs).
- Zone origins (automatic calculated vs user-drawn annotations).
- Breakout, breakdown, retest, and rejection statuses.
- Decision statuses (e.g. ENTRY_BLOCKED_BY_SUPPORT, WAITING_FOR_RETEST, WAITING_FOR_VOLUME_CONFIRMATION).
- Multi-timeframe market structure analysis.
- Full market structure evaluation results.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping, Sequence


class MarketStructureZoneType(str, Enum):
    """Categorization of market structure price boundaries."""

    MAJOR_SUPPORT = "MAJOR_SUPPORT"
    MINOR_SUPPORT = "MINOR_SUPPORT"
    MAJOR_RESISTANCE = "MAJOR_RESISTANCE"
    MINOR_RESISTANCE = "MINOR_RESISTANCE"
    SWING_HIGH = "SWING_HIGH"
    SWING_LOW = "SWING_LOW"
    PREVIOUS_SESSION_HIGH = "PREVIOUS_SESSION_HIGH"
    PREVIOUS_SESSION_LOW = "PREVIOUS_SESSION_LOW"
    OPENING_RANGE_HIGH = "OPENING_RANGE_HIGH"
    OPENING_RANGE_LOW = "OPENING_RANGE_LOW"
    SUPPLY_ZONE = "SUPPLY_ZONE"
    DEMAND_ZONE = "DEMAND_ZONE"
    VWAP_REFERENCE = "VWAP_REFERENCE"
    MOVING_AVERAGE_REFERENCE = "MOVING_AVERAGE_REFERENCE"
    USER_DRAWN_ZONE = "USER_DRAWN_ZONE"


class ZoneOrigin(str, Enum):
    """Source provenance of a support or resistance zone."""

    AUTOMATIC_CALCULATED = "AUTOMATIC_CALCULATED"
    USER_DRAWN_ANNOTATION = "USER_DRAWN_ANNOTATION"


class BreakoutStatus(str, Enum):
    """Lifecycle status of price interaction with a zone."""

    IN_TACT = "IN_TACT"
    TESTING = "TESTING"
    BREAKOUT_CANDIDATE = "BREAKOUT_CANDIDATE"
    BROKEN_OUT = "BROKEN_OUT"
    BREAKDOWN_CANDIDATE = "BREAKDOWN_CANDIDATE"
    BROKEN_DOWN = "BROKEN_DOWN"
    RETESTING = "RETESTING"
    RETEST_ACCEPTED = "RETEST_ACCEPTED"
    RETEST_FAILED = "RETEST_FAILED"
    FALSE_BREAKOUT = "FALSE_BREAKOUT"
    FALSE_BREAKDOWN = "FALSE_BREAKDOWN"


class MarketStructureDecisionStatus(str, Enum):
    """Explicit decision statuses reflecting market structure gates."""

    DIRECTIONAL_BIAS_ONLY = "DIRECTIONAL_BIAS_ONLY"
    WAITING_FOR_BREAKOUT = "WAITING_FOR_BREAKOUT"
    WAITING_FOR_BREAKDOWN = "WAITING_FOR_BREAKDOWN"
    WAITING_FOR_RETEST = "WAITING_FOR_RETEST"
    WAITING_FOR_VOLUME_CONFIRMATION = "WAITING_FOR_VOLUME_CONFIRMATION"
    WAITING_FOR_MARKET_STRUCTURE_CONFIRMATION = "WAITING_FOR_MARKET_STRUCTURE_CONFIRMATION"
    ENTRY_BLOCKED_BY_SUPPORT = "ENTRY_BLOCKED_BY_SUPPORT"
    ENTRY_BLOCKED_BY_RESISTANCE = "ENTRY_BLOCKED_BY_RESISTANCE"
    ENTRY_BLOCKED_BY_OBSTACLE = "ENTRY_BLOCKED_BY_OBSTACLE"
    ENTRY_BLOCKED_BY_MARKET_STRUCTURE = "ENTRY_BLOCKED_BY_MARKET_STRUCTURE"
    CONFIRMATION_FAILED = "CONFIRMATION_FAILED"
    ENTRY_ELIGIBLE = "ENTRY_ELIGIBLE"
    MISSED_ENTRY = "MISSED_ENTRY"
    SETUP_INVALIDATED = "SETUP_INVALIDATED"


@dataclass(frozen=True, slots=True)
class SupportResistanceZone:
    """Quantitative definition of a support, resistance, supply, or demand zone."""

    zone_id: str
    symbol: str
    zone_type: MarketStructureZoneType
    origin: ZoneOrigin
    timeframe: str  # "1D", "1h", "15m", "5m"
    lower_boundary: float
    upper_boundary: float
    reference_price: float
    creation_timestamp: str
    touch_count: int = 1
    strength_score: float = 0.5  # 0.0 to 1.0
    strength_calculation_details: Mapping[str, Any] = field(default_factory=dict)
    freshness_score: float = 1.0  # 1.0 = recent, decays over bars
    breakout_status: BreakoutStatus = BreakoutStatus.IN_TACT
    supporting_market_data_references: tuple[str, ...] = ()
    annotation_metadata: Mapping[str, Any] | None = None
    fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.fingerprint:
            payload = {
                "zone_id": self.zone_id,
                "symbol": self.symbol,
                "type": self.zone_type.value,
                "origin": self.origin.value,
                "lower": round(self.lower_boundary, 4),
                "upper": round(self.upper_boundary, 4),
                "tf": self.timeframe,
            }
            calc_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "fingerprint", calc_hash)

    def contains_price(self, price: float) -> bool:
        """Check if a price falls within this zone."""
        return self.lower_boundary <= price <= self.upper_boundary

    def distance_to_price(self, price: float) -> float:
        """Distance in price points from the zone boundary closest to price."""
        if price < self.lower_boundary:
            return self.lower_boundary - price
        elif price > self.upper_boundary:
            return price - self.upper_boundary
        return 0.0  # Inside zone

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["zone_type"] = self.zone_type.value
        d["origin"] = self.origin.value
        d["breakout_status"] = self.breakout_status.value
        d["strength_calculation_details"] = dict(self.strength_calculation_details)
        if self.annotation_metadata:
            d["annotation_metadata"] = dict(self.annotation_metadata)
        return d


@dataclass(frozen=True, slots=True)
class CandleConfirmationState:
    """State tracking candle-by-candle confirmation stages."""

    stage: str  # "STAGE_1_BREAKOUT", "STAGE_2_RETEST", "STAGE_3_ENTRY_CONFIRMED", "INCOMPLETE"
    candle_timestamp: str
    candle_close: float
    vwap: float
    is_candle_closed: bool
    is_direction_aligned: bool
    is_vwap_conforming: bool
    volume_ratio: float
    volume_expanding: bool
    rejection_wick_ratio: float
    is_retest_valid: bool
    details_text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class MarketStructureEvaluation:
    """Comprehensive evaluation of market structure, entry location, and confirmation."""

    symbol: str
    current_price: float
    directional_bias: str  # "LONG", "SHORT", "NEUTRAL"
    decision_status: MarketStructureDecisionStatus
    entry_eligible: bool
    nearest_support: SupportResistanceZone | None
    nearest_resistance: SupportResistanceZone | None
    distance_to_support_pts: float | None
    distance_to_resistance_pts: float | None
    distance_to_support_pct: float | None
    distance_to_resistance_pct: float | None
    risk_to_reward_ratio: float | None
    volume_confirmation_passed: bool
    volume_status: str
    relative_volume: float | None
    first_candle_status: str
    retest_candle_status: str
    higher_timeframe_alignment: Mapping[str, str]
    blocking_reasons: tuple[str, ...]
    explanation: str
    recommended_entry_zone: str
    structural_stop_loss: float | None
    structural_target: float | None
    active_zones: tuple[SupportResistanceZone, ...]
    user_drawn_zones: tuple[SupportResistanceZone, ...]
    evaluation_timestamp: str
    obstacle_clearance_r: float | None = None
    live_broker_locked: bool = True

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL: live_broker_locked must ALWAYS be True.")

    @property
    def explanation_narrative(self) -> str:
        return self.explanation

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["decision_status"] = self.decision_status.value
        d["nearest_support"] = self.nearest_support.to_dict() if self.nearest_support else None
        d["nearest_resistance"] = self.nearest_resistance.to_dict() if self.nearest_resistance else None
        d["active_zones"] = [z.to_dict() for z in self.active_zones]
        d["user_drawn_zones"] = [z.to_dict() for z in self.user_drawn_zones]
        d["higher_timeframe_alignment"] = dict(self.higher_timeframe_alignment)
        return d
