"""Immutable Event Contracts for the 5-Stage Execution Pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import math
from typing import Mapping


def _check_finite_pos(val: float, name: str) -> None:
    if not math.isfinite(float(val)) or val <= 0:
        raise ValueError(f"{name} must be finite and > 0, got {val!r}")


@dataclass(frozen=True, slots=True)
class MarketTick:
    symbol: str
    event_ts: datetime
    seq_no: int
    ltp: float
    bid: float = 0.0
    ask: float = 0.0
    bid_qty: float = 0.0
    ask_qty: float = 0.0
    volume: float = 0.0
    india_vix: float | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if self.event_ts.tzinfo is None:
            raise ValueError("event_ts must be timezone-aware")
        if self.seq_no < 0:
            raise ValueError("seq_no must be >= 0")
        _check_finite_pos(self.ltp, "ltp")


@dataclass(frozen=True, slots=True)
class CandleBar:
    symbol: str
    event_ts: datetime
    interval_minutes: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    seq_no: int = 0
    india_vix: float | None = None

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if self.event_ts.tzinfo is None:
            raise ValueError("event_ts must be timezone-aware")
        for col, val in (("open", self.open), ("high", self.high), ("low", self.low), ("close", self.close)):
            _check_finite_pos(val, col)
        if self.low > self.high:
            raise ValueError("low must be <= high")
        if not math.isfinite(self.volume) or self.volume < 0:
            raise ValueError("volume must be finite and >= 0")


@dataclass(frozen=True, slots=True)
class OrderIntent:
    intent_id: str
    symbol: str
    side: str          # "BUY" | "SELL"
    quantity: float
    reference_price: float
    stop_price: float | None
    target_price: float | None
    purpose: str       # "ENTRY" | "EXIT" | "FLATTEN"
    event_ts: datetime
    sector: str = "UNKNOWN"
    surveillance_segment: str = "GROUP_I"
    best_bid: float = 0.0
    best_ask: float = 0.0
    upper_band: float | None = None
    lower_band: float | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)
    top5_depth_qty: float | None = None
    adv_14d: float | None = None
    lob_missing: bool = False
    size_multiplier: float = 1.0

    def __post_init__(self) -> None:
        if not self.intent_id.strip():
            raise ValueError("intent_id must not be empty")
        if self.side not in {"BUY", "SELL"}:
            raise ValueError(f"Invalid side: {self.side!r}")
        if self.purpose not in {"ENTRY", "EXIT", "FLATTEN"}:
            raise ValueError(f"Invalid purpose: {self.purpose!r}")
        _check_finite_pos(self.quantity, "quantity")
        _check_finite_pos(self.reference_price, "reference_price")


@dataclass(frozen=True, slots=True)
class RiskApproved:
    intent: OrderIntent
    approved_quantity: float
    margin_reserved_inr: float
    event_ts: datetime
    reason: str = "APPROVED"
    size_multiplier: float = 1.0


@dataclass(frozen=True, slots=True)
class RiskRejected:
    intent: OrderIntent
    reason_code: str
    reason: str
    event_ts: datetime


@dataclass(frozen=True, slots=True)
class WireOrderRequest:
    client_order_id: str
    symbol: str
    side: str
    quantity: float
    order_type: str        # "LIMIT" | "SL" (no plain MARKET on NSE)
    limit_price: float
    trigger_price: float | None
    purpose: str
    event_ts: datetime
    egress_ip: str = ""


@dataclass(frozen=True, slots=True)
class ExecutionReport:
    client_order_id: str
    broker_order_id: str
    status: str            # CREATED, PENDING_ACK, OPEN, PARTIAL_FILL, FILLED, CANCELLED, REJECTED
    cum_qty: float
    avg_price: float
    event_ts: datetime
    reason: str = ""
    egress_ip: str = ""


@dataclass(frozen=True, slots=True)
class FillUpdate:
    client_order_id: str
    exec_id: str
    symbol: str
    side: str
    fill_qty: float
    cum_qty: float
    fill_price: float
    event_ts: datetime
    purpose: str = "ENTRY"


@dataclass(frozen=True, slots=True)
class SystemTimerEvent:
    event_ts: datetime
    timer_kind: str        # "WATCHDOG" | "EOD_FLATTEN" | "RECONCILE"
