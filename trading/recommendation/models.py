"""Authoritative Trade Recommendation and Prediction Snapshot contracts.

Defines immutable data models for live market recommendations, causal prediction
snapshots, and user advisory signals.

CRITICAL INVARIANT:
These models represent advisory recommendations for manual execution by the human
trader. STOCK_BOT NEVER submits automated broker orders.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping


class RecommendationDirection(str, Enum):
    """Permitted recommendation directions."""

    BUY = "BUY"
    SHORT = "SHORT"
    NO_TRADE = "NO_TRADE"


class RecommendationStatus(str, Enum):
    """Lifecycle status of a generated recommendation."""

    ACTIVE = "ACTIVE"
    EXPIRED = "EXPIRED"
    INVALIDATED = "INVALIDATED"
    EXECUTED_BY_USER = "EXECUTED_BY_USER"
    DISMISSED = "DISMISSED"
    RESEARCH_ONLY = "RESEARCH_ONLY"


@dataclass(frozen=True, slots=True)
class PredictionSnapshot:
    """Immutable record of the model prediction at decision time."""

    model_name: str
    model_version: str
    horizon: str
    raw_probability: float
    calibrated_probability: float | None
    is_calibrated: bool
    expected_return: float
    directional_edge: str  # "LONG", "SHORT", "NO_EDGE"
    prediction_uncertainty: float
    features_hash: str
    decision_timestamp: str

    def __post_init__(self) -> None:
        if not (0.0 <= self.raw_probability <= 1.0):
            raise ValueError("raw_probability must be in [0.0, 1.0]")
        if self.calibrated_probability is not None and not (0.0 <= self.calibrated_probability <= 1.0):
            raise ValueError("calibrated_probability must be in [0.0, 1.0]")
        if self.prediction_uncertainty < 0.0:
            raise ValueError("prediction_uncertainty must be non-negative")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class RecommendationRecord:
    """Immutable, comprehensive live market trade recommendation.

    Integrates Prediction -> Strategy -> Risk -> Live Sizing into one auditable
    user-facing advisory record.
    """

    recommendation_id: str
    symbol: str
    exchange: str
    decision_timestamp: str
    market_timeframe: str
    recommended_direction: RecommendationDirection
    entry_price: float
    entry_zone_low: float
    entry_zone_high: float
    stop_loss_price: float
    target_1: float
    target_2: float
    target_3: float | None
    expected_risk_reward: float
    expected_return: float
    directional_probability: float | None
    probability_calibrated: bool
    prediction_uncertainty: float
    strategy_name: str
    strategy_version: str
    model_name: str
    model_version: str
    market_regime: str
    regime_confidence: float
    supporting_evidence: tuple[str, ...]
    invalidation_conditions: tuple[str, ...]
    expiry_time: str
    risk_assessment_status: str  # "APPROVED", "RESIZED", "REJECTED"
    risk_reason_code: str
    suggested_quantity: float | None
    reference_capital: float
    estimated_capital_required: float | None
    estimated_max_loss: float | None
    estimated_charges: float
    estimated_slippage_bps: float
    contradicting_evidence: tuple[str, ...] = ()
    data_quality_status: str = "LIVE_VERIFIED"
    prediction_snapshot: PredictionSnapshot | None = None
    status: RecommendationStatus = RecommendationStatus.ACTIVE
    edge_status: str = "UNVALIDATED"
    validation_run_id: str | None = None
    valid_as_of: str | None = None
    immutable_hash: str = ""
    label: str = "HUMAN REVIEW REQUIRED — NOT EXECUTED. NO AUTOMATED BROKER ORDERS."
    live_broker_locked: bool = True
    broker_orders_dispatched: int = 0

    def __post_init__(self) -> None:
        if self.broker_orders_dispatched != 0:
            raise ValueError("CRITICAL: broker_orders_dispatched must ALWAYS be 0 for recommendations.")
        if not self.live_broker_locked:
            raise ValueError("CRITICAL: live_broker_locked must ALWAYS be True.")
        if not self.immutable_hash:
            calculated_hash = self._compute_integrity_hash()
            object.__setattr__(self, "immutable_hash", calculated_hash)

    def _compute_integrity_hash(self) -> str:
        payload = {
            "rec_id": self.recommendation_id,
            "sym": self.symbol,
            "dir": self.recommended_direction.value,
            "entry": self.entry_price,
            "sl": self.stop_loss_price,
            "t1": self.target_1,
            "t2": self.target_2,
            "ts": self.decision_timestamp,
            "strategy": f"{self.strategy_name}@{self.strategy_version}",
            "model": f"{self.model_name}@{self.model_version}",
        }
        raw_bytes = json.dumps(payload, sort_keys=True).encode("utf-8")
        return hashlib.sha256(raw_bytes).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["recommended_direction"] = self.recommended_direction.value
        d["status"] = self.status.value
        if self.prediction_snapshot:
            d["prediction_snapshot"] = self.prediction_snapshot.to_dict()
        return d
