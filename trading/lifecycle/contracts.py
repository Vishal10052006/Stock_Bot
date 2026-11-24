"""Contracts and Data Models for Trade Acceptance, Lifecycle Tracking & Post-Trade Intelligence.

Strict Governance Invariants:
1. ACCEPT TRADE records and monitors trades in the authoritative Trade Journal.
2. LIVE BROKER REMAINS LOCKED (STOCK_BOT NEVER submits automated broker orders).
3. Immutable historical audit trails: original recommendation parameters are preserved forever.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping


class TradeLifecycleStatus(str, Enum):
    """Authoritative lifecycle states of an accepted trade."""

    ACCEPTED = "ACCEPTED"
    OPEN = "OPEN"
    PARTIALLY_CLOSED = "PARTIALLY_CLOSED"
    TARGET_1_HIT = "TARGET_1_HIT"
    TARGET_2_HIT = "TARGET_2_HIT"
    TARGET_3_HIT = "TARGET_3_HIT"
    STOP_LOSS_HIT = "STOP_LOSS_HIT"
    MANUALLY_EXITED = "MANUALLY_EXITED"
    EXPIRED = "EXPIRED"
    CLOSED = "CLOSED"


class TradeOutcome(str, Enum):
    """Net financial outcome classification."""

    OPEN = "OPEN"
    WIN = "WIN"
    LOSS = "LOSS"
    BREAKEVEN = "BREAKEVEN"


class FailureRootCause(str, Enum):
    """16-Section Failure Investigation Root Cause Classifications."""

    STRATEGY_FAILURE = "STRATEGY_FAILURE"
    PREDICTION_FAILURE = "PREDICTION_FAILURE"
    ENTRY_TIMING_FAILURE = "ENTRY_TIMING_FAILURE"
    MARKET_REGIME_MISMATCH = "MARKET_REGIME_MISMATCH"
    EXECUTION_FAILURE = "EXECUTION_FAILURE"
    EXTERNAL_EVENT = "EXTERNAL_EVENT"
    DATA_QUALITY_FAILURE = "DATA_QUALITY_FAILURE"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True, slots=True)
class LifecycleEvent:
    """Immutable transition event in a trade's lifecycle."""

    event_id: str
    timestamp: str
    from_status: str
    to_status: str
    price: float
    reason: str
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "price": self.price,
            "reason": self.reason,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class PartialFillOrExit:
    """Record of partial fills or partial target profit-taking."""

    action: str  # "FILL" or "PARTIAL_EXIT"
    quantity: float
    price: float
    timestamp: str
    realized_pnl: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class NewsEvidenceItem:
    """Attributed news item captured during failure investigation."""

    headline: str
    source: str
    published_at: str
    url: str
    snippet: str
    relevance_score: float
    is_causal: bool
    sentiment: str = "NEUTRAL"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AcceptedTradeRecord:
    """Immutable, comprehensive Trade Journal entry for an accepted recommendation.

    Maintains immutable evidence of the original recommendation alongside actual execution
    and dynamic lifecycle telemetry.
    """

    trade_id: str
    symbol: str
    company_name: str
    direction: str  # "LONG" or "SHORT"
    original_decision_id: str
    strategy_version: str
    prediction_reference: str
    risk_reference: str
    recommended_entry: float
    actual_entry_price: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float | None
    actual_quantity: float
    accepted_at: str
    executed_at: str
    is_broker_executed: bool
    broker_name: str
    exchange: str
    market_regime_at_entry: str
    market_data_provenance: Mapping[str, Any]
    current_market_price: float
    current_trade_status: TradeLifecycleStatus
    exit_price: float | None = None
    exit_timestamp: str | None = None
    realized_pnl: float = 0.0
    brokerage_and_charges: float = 0.0
    net_pnl: float = 0.0
    outcome: TradeOutcome = TradeOutcome.OPEN
    decision_fingerprint: str = ""
    holding_duration_minutes: float = 0.0
    stop_loss_distance_pts: float = 0.0
    stop_loss_distance_pct: float = 0.0
    target_distance_pts: float = 0.0
    target_distance_pct: float = 0.0
    target_progress_pct: float = 0.0
    unrealized_pnl: float = 0.0
    ambiguous_candle_flag: bool = False
    lifecycle_events: tuple[LifecycleEvent, ...] = ()
    partial_exits: tuple[PartialFillOrExit, ...] = ()
    investigation_report: Mapping[str, Any] | None = None
    target_hit_report: Mapping[str, Any] | None = None
    user_notes: str = ""
    live_broker_locked: bool = True

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL: live_broker_locked must ALWAYS be True.")
        if not self.decision_fingerprint:
            calc_hash = self._compute_fingerprint()
            object.__setattr__(self, "decision_fingerprint", calc_hash)

    def _compute_fingerprint(self) -> str:
        payload = {
            "trade_id": self.trade_id,
            "symbol": self.symbol,
            "direction": self.direction,
            "decision_id": self.original_decision_id,
            "recommended_entry": self.recommended_entry,
            "actual_entry": self.actual_entry_price,
            "sl": self.stop_loss,
            "t1": self.target_1,
            "t2": self.target_2,
            "accepted_at": self.accepted_at,
            "strategy": self.strategy_version,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["current_trade_status"] = self.current_trade_status.value
        d["outcome"] = self.outcome.value
        d["lifecycle_events"] = [e.to_dict() for e in self.lifecycle_events]
        d["partial_exits"] = [p.to_dict() for p in self.partial_exits]
        if self.investigation_report:
            d["investigation_report"] = dict(self.investigation_report)
        if self.target_hit_report:
            d["target_hit_report"] = dict(self.target_hit_report)
        return d
