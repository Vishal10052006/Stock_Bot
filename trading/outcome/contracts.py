"""Contracts and Data Models for Trade Setup Outcome Detection Engine.

Defines immutable contracts for recommendation outcome tracking, price-event detection,
and post-breach empirical investigation.

Strict Invariants:
1. Recommendation outcomes (SL_BREACHED, TARGET_HIT) are strictly separated from actual user trades.
2. An unexecuted recommendation is NEVER classified as a realized financial loss.
3. LIVE BROKER REMAINS LOCKED (STOCK_BOT NEVER submits automated broker orders).
4. Original recommendation trigger levels are immutable.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping


class RecommendationOutcomeStatus(str, Enum):
    """Authoritative lifecycle status of a tracked recommendation."""

    ACTIVE = "ACTIVE"
    WAITING = "WAITING"
    TARGET_1_HIT = "TARGET 1 HIT"
    TARGET_2_HIT = "TARGET 2 HIT"
    TARGET_3_HIT = "TARGET 3 HIT"
    SL_BREACHED = "SL BREACHED"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


class OutcomeEventType(str, Enum):
    """Categorical price events during recommendation tracking."""

    TARGET_1_REACHED = "TARGET_1_REACHED"
    TARGET_2_REACHED = "TARGET_2_REACHED"
    TARGET_3_REACHED = "TARGET_3_REACHED"
    SL_BREACHED = "SL_BREACHED"
    GAP_BREACH = "GAP_BREACH"
    AMBIGUOUS_BAR = "AMBIGUOUS_BAR"
    INVALIDATED = "INVALIDATED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True, slots=True)
class OutcomeEventRecord:
    """Immutable, append-only market event recorded during outcome tracking."""

    event_id: str
    decision_id: str
    trade_id: str | None
    symbol: str
    event_type: OutcomeEventType
    original_trigger_level: float
    observed_market_price: float
    exchange_timestamp: str
    received_timestamp: str
    data_source: str
    event_fingerprint: str = ""
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.event_fingerprint:
            payload = {
                "decision_id": self.decision_id,
                "symbol": self.symbol,
                "event_type": self.event_type.value,
                "trigger_level": round(self.original_trigger_level, 4),
                "observed_price": round(self.observed_market_price, 4),
                "exchange_ts": self.exchange_timestamp,
            }
            calc_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "event_fingerprint", calc_hash)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["event_type"] = self.event_type.value
        d["metadata"] = dict(self.metadata)
        return d


@dataclass(frozen=True, slots=True)
class RegisteredRecommendation:
    """Authoritative, immutable registration of an actionable trade recommendation."""

    decision_id: str
    symbol: str
    direction: str  # "LONG" or "SHORT"
    generated_at: str
    entry_zone: str
    entry_reference: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float | None
    validity_window: str
    strategy_version: str
    prediction_reference: str
    risk_reference: str
    original_decision_fingerprint: str = ""
    monitoring_status: RecommendationOutcomeStatus = RecommendationOutcomeStatus.ACTIVE
    last_trigger_price: float | None = None
    last_event_timestamp: str | None = None
    last_exchange_timestamp: str | None = None
    target_1_hit: bool = False
    target_2_hit: bool = False
    target_3_hit: bool = False
    sl_breached: bool = False
    ambiguous_flag: bool = False
    failure_report: Mapping[str, Any] | None = None
    live_broker_locked: bool = True

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL: live_broker_locked must ALWAYS be True.")
        if not self.original_decision_fingerprint:
            payload = {
                "decision_id": self.decision_id,
                "symbol": self.symbol,
                "direction": self.direction,
                "entry": round(self.entry_reference, 4),
                "stop_loss": round(self.stop_loss, 4),
                "target_1": round(self.target_1, 4),
                "target_2": round(self.target_2, 4),
                "generated_at": self.generated_at,
                "strategy": self.strategy_version,
            }
            calc_hash = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "original_decision_fingerprint", calc_hash)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["monitoring_status"] = self.monitoring_status.value
        if self.failure_report:
            d["failure_report"] = dict(self.failure_report)
        return d
