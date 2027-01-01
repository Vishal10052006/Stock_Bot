"""Autonomous trading models, contracts, and configuration."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping


class OpportunityStatus(str, Enum):
    EVALUATING = "EVALUATING"
    ELIGIBLE = "ELIGIBLE"
    REJECTED = "REJECTED"
    EXECUTED = "EXECUTED"


class MonitoringStatus(str, Enum):
    HOLD = "HOLD"
    EXIT = "EXIT"
    RISK_WARNING = "RISK_WARNING"
    THESIS_INVALIDATED = "THESIS_INVALIDATED"


class RecommendationAction(str, Enum):
    PENDING_REVIEW = "PENDING_REVIEW"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    DISMISSED = "DISMISSED"


@dataclass(frozen=True, slots=True)
class OpportunitySetup:
    """Fully validated setup contract for an autonomous trade candidate."""

    opportunity_id: str
    symbol: str
    direction: str  # "LONG" | "SHORT"
    entry_price: float
    stop_loss: float
    target_1: float
    target_2: float
    risk_reward: float
    quantity: float
    max_capital_exposure: float
    max_permissible_loss: float
    model_version: str
    strategy_version: str
    signal_confidence: float
    supporting_evidence: Mapping[str, Any] = field(default_factory=dict)
    expiration_time: str = ""
    invalidation_conditions: tuple[str, ...] = field(default_factory=tuple)
    status: OpportunityStatus = OpportunityStatus.EVALUATING
    rejection_reason: str | None = None
    created_at: str = ""
    exchange: str = "NSE"

    def __post_init__(self) -> None:
        if not self.opportunity_id.strip():
            raise ValueError("opportunity_id must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")
        if self.direction.upper() not in ("LONG", "SHORT"):
            raise ValueError("direction must be LONG or SHORT")
        if self.entry_price <= 0 or not math.isfinite(self.entry_price):
            raise ValueError("entry_price must be positive and finite")
        if self.stop_loss <= 0 or not math.isfinite(self.stop_loss):
            raise ValueError("stop_loss must be positive and finite")
        if self.target_1 <= 0 or not math.isfinite(self.target_1):
            raise ValueError("target_1 must be positive and finite")

    def as_dict(self) -> dict[str, Any]:
        return {
            "opportunity_id": self.opportunity_id,
            "symbol": self.symbol,
            "exchange": self.exchange,
            "direction": self.direction,
            "entry_price": self.entry_price,
            "stop_loss": self.stop_loss,
            "target_1": self.target_1,
            "target_2": self.target_2,
            "risk_reward": self.risk_reward,
            "quantity": self.quantity,
            "max_capital_exposure": self.max_capital_exposure,
            "max_permissible_loss": self.max_permissible_loss,
            "model_version": self.model_version,
            "strategy_version": self.strategy_version,
            "signal_confidence": self.signal_confidence,
            "supporting_evidence": dict(self.supporting_evidence),
            "expiration_time": self.expiration_time,
            "invalidation_conditions": list(self.invalidation_conditions),
            "status": self.status.value,
            "rejection_reason": self.rejection_reason,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> OpportunitySetup:
        return cls(
            opportunity_id=str(data["opportunity_id"]),
            symbol=str(data["symbol"]).upper(),
            direction=str(data["direction"]).upper(),
            entry_price=float(data["entry_price"]),
            stop_loss=float(data["stop_loss"]),
            target_1=float(data["target_1"]),
            target_2=float(data.get("target_2", data["target_1"])),
            risk_reward=float(data.get("risk_reward", 1.0)),
            quantity=float(data.get("quantity", 1.0)),
            max_capital_exposure=float(data.get("max_capital_exposure", data["entry_price"] * data.get("quantity", 1.0))),
            max_permissible_loss=float(data.get("max_permissible_loss", abs(data["entry_price"] - data["stop_loss"]) * data.get("quantity", 1.0))),
            model_version=str(data.get("model_version", "M1-BASELINE")),
            strategy_version=str(data.get("strategy_version", "STRAT-V1.0")),
            signal_confidence=float(data.get("signal_confidence", 0.5)),
            supporting_evidence=dict(data.get("supporting_evidence", {})),
            expiration_time=str(data.get("expiration_time", "")),
            invalidation_conditions=tuple(data.get("invalidation_conditions", [])),
            status=OpportunityStatus(str(data.get("status", "EVALUATING"))),
            rejection_reason=data.get("rejection_reason"),
            created_at=str(data.get("created_at", "")),
            exchange=str(data.get("exchange", "NSE")),
        )


@dataclass(frozen=True, slots=True)
class LiveTradeRecommendation:
    """Human-approved live recommendation generated simultaneously with paper execution."""

    recommendation_id: str
    opportunity_id: str
    symbol: str
    direction: str  # "LONG" | "SHORT"
    suggested_entry: float
    entry_range_low: float
    entry_range_high: float
    stop_loss: float
    target_1: float
    target_2: float
    risk_reward: float
    suggested_quantity: float
    reference_capital: float
    estimated_capital_required: float
    estimated_max_loss: float
    estimated_charges: float
    estimated_slippage_bps: float
    signal_confidence: float
    news_risk_status: str
    market_regime: str
    data_freshness: str
    feed_provenance: str
    created_at: str
    valid_until: str
    invalidation_conditions: tuple[str, ...] = field(default_factory=tuple)
    label: str = "HUMAN REVIEW REQUIRED — NOT EXECUTED"
    human_action: RecommendationAction = RecommendationAction.PENDING_REVIEW
    acknowledged_at: str | None = None
    acknowledged_by: str | None = None
    exchange: str = "NSE"
    live_broker_locked: bool = True
    broker_orders_dispatched: int = 0

    def __post_init__(self) -> None:
        if self.broker_orders_dispatched != 0 or not self.live_broker_locked:
            raise ValueError("Safety Invariant Violated: Live broker orders are strictly prohibited")

    def as_dict(self) -> dict[str, Any]:
        return {
            "recommendation_id": self.recommendation_id,
            "opportunity_id": self.opportunity_id,
            "symbol": self.symbol,
            "exchange": self.exchange,
            "direction": self.direction,
            "suggested_entry": self.suggested_entry,
            "entry_range_low": self.entry_range_low,
            "entry_range_high": self.entry_range_high,
            "stop_loss": self.stop_loss,
            "target_1": self.target_1,
            "target_2": self.target_2,
            "risk_reward": self.risk_reward,
            "suggested_quantity": self.suggested_quantity,
            "reference_capital": self.reference_capital,
            "estimated_capital_required": self.estimated_capital_required,
            "estimated_max_loss": self.estimated_max_loss,
            "estimated_charges": self.estimated_charges,
            "estimated_slippage_bps": self.estimated_slippage_bps,
            "signal_confidence": self.signal_confidence,
            "news_risk_status": self.news_risk_status,
            "market_regime": self.market_regime,
            "data_freshness": self.data_freshness,
            "feed_provenance": self.feed_provenance,
            "created_at": self.created_at,
            "valid_until": self.valid_until,
            "invalidation_conditions": list(self.invalidation_conditions),
            "label": self.label,
            "human_action": self.human_action.value,
            "acknowledged_at": self.acknowledged_at,
            "acknowledged_by": self.acknowledged_by,
            "live_broker_locked": self.live_broker_locked,
            "broker_orders_dispatched": self.broker_orders_dispatched,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> LiveTradeRecommendation:
        return cls(
            recommendation_id=str(data["recommendation_id"]),
            opportunity_id=str(data["opportunity_id"]),
            symbol=str(data["symbol"]).upper(),
            direction=str(data["direction"]).upper(),
            suggested_entry=float(data["suggested_entry"]),
            entry_range_low=float(data.get("entry_range_low", data["suggested_entry"] * 0.9995)),
            entry_range_high=float(data.get("entry_range_high", data["suggested_entry"] * 1.0005)),
            stop_loss=float(data["stop_loss"]),
            target_1=float(data["target_1"]),
            target_2=float(data.get("target_2", data["target_1"])),
            risk_reward=float(data.get("risk_reward", 1.0)),
            suggested_quantity=float(data.get("suggested_quantity", 1.0)),
            reference_capital=float(data.get("reference_capital", 100000.0)),
            estimated_capital_required=float(data.get("estimated_capital_required", 0.0)),
            estimated_max_loss=float(data.get("estimated_max_loss", 0.0)),
            estimated_charges=float(data.get("estimated_charges", 0.0)),
            estimated_slippage_bps=float(data.get("estimated_slippage_bps", 2.0)),
            signal_confidence=float(data.get("signal_confidence", 0.5)),
            news_risk_status=str(data.get("news_risk_status", "CLEAR")),
            market_regime=str(data.get("market_regime", "UNKNOWN")),
            data_freshness=str(data.get("data_freshness", "VERIFIED_LIVE")),
            feed_provenance=str(data.get("feed_provenance", "UPSTOX_V3")),
            created_at=str(data.get("created_at", "")),
            valid_until=str(data.get("valid_until", "")),
            invalidation_conditions=tuple(data.get("invalidation_conditions", [])),
            label=str(data.get("label", "HUMAN REVIEW REQUIRED — NOT EXECUTED")),
            human_action=RecommendationAction(str(data.get("human_action", "PENDING_REVIEW"))),
            acknowledged_at=data.get("acknowledged_at"),
            acknowledged_by=data.get("acknowledged_by"),
            exchange=str(data.get("exchange", "NSE")),
            live_broker_locked=bool(data.get("live_broker_locked", True)),
            broker_orders_dispatched=int(data.get("broker_orders_dispatched", 0)),
        )


@dataclass(frozen=True, slots=True)
class PositionMonitoringAssessment:
    """Continuous evaluation outcome of an active paper position."""

    assessment_id: str
    trade_id: str
    symbol: str
    current_price: float
    entry_price: float
    unrealized_pnl: float
    realized_pnl: float
    stop_distance: float
    target_progress_pct: float
    market_regime: str
    news_risk: str
    status: MonitoringStatus
    reasons: tuple[str, ...] = field(default_factory=tuple)
    recommended_action: str = "HOLD"
    evaluated_at: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "assessment_id": self.assessment_id,
            "trade_id": self.trade_id,
            "symbol": self.symbol,
            "current_price": self.current_price,
            "entry_price": self.entry_price,
            "unrealized_pnl": self.unrealized_pnl,
            "realized_pnl": self.realized_pnl,
            "stop_distance": self.stop_distance,
            "target_progress_pct": self.target_progress_pct,
            "market_regime": self.market_regime,
            "news_risk": self.news_risk,
            "status": self.status.value,
            "reasons": list(self.reasons),
            "recommended_action": self.recommended_action,
            "evaluated_at": self.evaluated_at,
        }


@dataclass(frozen=True)
class AutonomousConfig:
    """Frozen risk and operational parameters for autonomous execution."""

    max_open_positions: int = 3
    max_daily_loss: float = 5000.0
    max_gross_exposure: float = 100000.0
    risk_per_trade: float = 0.01  # 1% equity risk
    reference_capital: float = 100000.0
    fee_bps: float = 5.0
    slippage_bps: float = 2.0
    session_cutoff_time: str = "15:15"
    supported_symbols: tuple[str, ...] = (
        "ITC",
        "RELIANCE",
        "HDFCBANK",
        "TCS",
        "EICHERMOT",
        "INFY",
    )
