"""Canonical contracts and data models for Module M5 — Historical Replay & Validation.

Defines immutable configuration, decision steps, simulated execution,
point-in-time causality violations, data quality issues, and evaluation metrics.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping, Sequence
import pandas as pd


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class ReplayStatus(str, Enum):
    INITIALIZED = "INITIALIZED"
    RUNNING = "RUNNING"
    PAUSED = "PAUSED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ABORTED = "ABORTED"


class MissingDataPolicy(str, Enum):
    FAIL_SAFE_SKIP = "FAIL_SAFE_SKIP"
    FAIL_SAFE_BLOCK = "FAIL_SAFE_BLOCK"
    ERROR = "ERROR"


class LookaheadProtectionMode(str, Enum):
    STRICT = "STRICT"
    AUDIT_ONLY = "AUDIT_ONLY"


@dataclass(frozen=True, slots=True)
class ReplayConfig:
    """Immutable configuration for historical replay and validation runs."""

    replay_id: str
    start_time: datetime
    end_time: datetime
    symbols: tuple[str, ...]
    dataset_id: str = "HISTORICAL_NSE_5M"
    research_source: str = "HISTORICAL_RESEARCH_ARCHIVE"
    decision_timeframe_minutes: int = 5
    feature_version: str = "v1.0"
    model_version: str = "phase9-logistic-v1"
    strategy_version: str = "STRAT-v1.0"
    risk_policy_version: str = "RISK-v1.0"
    news_risk_policy_version: str = "M3-NEWS-RISK-v1.0"
    decision_policy_version: str = "M4-DECISION-v1.0"
    initial_capital: float = 500_000.0
    slippage_bps: float = 5.0
    fee_bps: float = 2.0
    fill_delay_bars: int = 0  # 0 = close of decision bar + slippage, 1 = open of next bar
    max_holding_minutes: float = 60.0
    missing_data_policy: MissingDataPolicy = MissingDataPolicy.FAIL_SAFE_BLOCK
    lookahead_mode: LookaheadProtectionMode = LookaheadProtectionMode.STRICT
    news_risk_enabled: bool = True
    fail_safe_on_unknown: bool = True
    random_seed: int = 42
    metadata: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.replay_id.strip():
            raise ValueError("replay_id must not be empty")
        if not self.symbols:
            raise ValueError("symbols must not be empty")

        start_utc = _require_aware(self.start_time, "start_time")
        end_utc = _require_aware(self.end_time, "end_time")
        if end_utc <= start_utc:
            raise ValueError("end_time must be strictly after start_time")

        if self.initial_capital <= 0 or not math.isfinite(self.initial_capital):
            raise ValueError("initial_capital must be positive and finite")
        if self.slippage_bps < 0 or not math.isfinite(self.slippage_bps):
            raise ValueError("slippage_bps must be non-negative and finite")
        if self.fee_bps < 0 or not math.isfinite(self.fee_bps):
            raise ValueError("fee_bps must be non-negative and finite")
        if self.decision_timeframe_minutes <= 0:
            raise ValueError("decision_timeframe_minutes must be positive")

        norm_symbols = tuple(s.strip().upper() for s in self.symbols if s.strip())
        object.__setattr__(self, "symbols", norm_symbols)
        object.__setattr__(self, "start_time", start_utc)
        object.__setattr__(self, "end_time", end_utc)

    @property
    def fingerprint(self) -> str:
        """Deterministic SHA-256 fingerprint of the configuration."""
        d = {
            "replay_id": self.replay_id,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "symbols": sorted(self.symbols),
            "dataset_id": self.dataset_id,
            "research_source": self.research_source,
            "timeframe": self.decision_timeframe_minutes,
            "feature_version": self.feature_version,
            "model_version": self.model_version,
            "strategy_version": self.strategy_version,
            "risk_version": self.risk_policy_version,
            "news_risk_version": self.news_risk_policy_version,
            "decision_version": self.decision_policy_version,
            "initial_capital": self.initial_capital,
            "slippage_bps": self.slippage_bps,
            "fee_bps": self.fee_bps,
            "news_risk_enabled": self.news_risk_enabled,
            "fail_safe_on_unknown": self.fail_safe_on_unknown,
            "random_seed": self.random_seed,
        }
        serialized = json.dumps(d, sort_keys=True)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "replay_id": self.replay_id,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "symbols": list(self.symbols),
            "dataset_id": self.dataset_id,
            "research_source": self.research_source,
            "decision_timeframe_minutes": self.decision_timeframe_minutes,
            "feature_version": self.feature_version,
            "model_version": self.model_version,
            "strategy_version": self.strategy_version,
            "risk_policy_version": self.risk_policy_version,
            "news_risk_policy_version": self.news_risk_policy_version,
            "decision_policy_version": self.decision_policy_version,
            "initial_capital": self.initial_capital,
            "slippage_bps": self.slippage_bps,
            "fee_bps": self.fee_bps,
            "fill_delay_bars": self.fill_delay_bars,
            "max_holding_minutes": self.max_holding_minutes,
            "missing_data_policy": self.missing_data_policy.value,
            "lookahead_mode": self.lookahead_mode.value,
            "news_risk_enabled": self.news_risk_enabled,
            "fail_safe_on_unknown": self.fail_safe_on_unknown,
            "random_seed": self.random_seed,
            "metadata": dict(self.metadata),
            "fingerprint": self.fingerprint,
        }


@dataclass(frozen=True, slots=True)
class CausalityViolation:
    """Record of an attempt to access future information at historical time T."""

    timestamp: datetime
    data_type: str
    target_identifier: str
    item_timestamp: datetime
    lead_time_seconds: float
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "data_type": self.data_type,
            "target_identifier": self.target_identifier,
            "item_timestamp": self.item_timestamp.isoformat(),
            "lead_time_seconds": self.lead_time_seconds,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class DataQualityIssue:
    """Record of a data defect (gap, duplicate, missing candle, outlier) encountered during replay."""

    timestamp: datetime
    symbol: str
    issue_type: str
    severity: str
    description: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "symbol": self.symbol,
            "issue_type": self.issue_type,
            "severity": self.severity,
            "description": self.description,
        }


@dataclass(frozen=True, slots=True)
class SimulatedFill:
    """Simulated execution fill record."""

    fill_id: str
    order_id: str
    symbol: str
    timestamp: datetime
    direction: str  # BUY or SELL
    quantity: float
    price: float
    slippage: float
    fees: float
    net_notional: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "fill_id": self.fill_id,
            "order_id": self.order_id,
            "symbol": self.symbol,
            "timestamp": self.timestamp.isoformat(),
            "direction": self.direction,
            "quantity": self.quantity,
            "price": self.price,
            "slippage": self.slippage,
            "fees": self.fees,
            "net_notional": self.net_notional,
        }


@dataclass(frozen=True, slots=True)
class SimulatedTrade:
    """Completed round-trip simulated trade record."""

    trade_id: str
    symbol: str
    direction: str
    entry_time: datetime
    entry_price: float
    exit_time: datetime
    exit_price: float
    quantity: float
    gross_pnl: float
    net_pnl: float
    total_fees: float
    total_slippage: float
    return_pct: float
    holding_period_minutes: float
    exit_reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "symbol": self.symbol,
            "direction": self.direction,
            "entry_time": self.entry_time.isoformat(),
            "entry_price": self.entry_price,
            "exit_time": self.exit_time.isoformat(),
            "exit_price": self.exit_price,
            "quantity": self.quantity,
            "gross_pnl": self.gross_pnl,
            "net_pnl": self.net_pnl,
            "total_fees": self.total_fees,
            "total_slippage": self.total_slippage,
            "return_pct": self.return_pct,
            "holding_period_minutes": self.holding_period_minutes,
            "exit_reason": self.exit_reason,
        }


@dataclass(frozen=True, slots=True)
class ReplayDecisionStep:
    """Audit record for a single historical decision timestamp evaluation."""

    timestamp: datetime
    symbol: str
    decision_id: str
    decision_status: str
    eligibility_status: str
    news_risk_gate_status: str | None
    news_risk_score: float | None
    strategy_direction: str | None
    prediction_class: str | None
    prediction_confidence: float | None
    reason_codes: tuple[str, ...]
    gate_outcomes: Mapping[str, str]
    order_simulated: bool
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp.isoformat(),
            "symbol": self.symbol,
            "decision_id": self.decision_id,
            "decision_status": self.decision_status,
            "eligibility_status": self.eligibility_status,
            "news_risk_gate_status": self.news_risk_gate_status,
            "news_risk_score": self.news_risk_score,
            "strategy_direction": self.strategy_direction,
            "prediction_class": self.prediction_class,
            "prediction_confidence": self.prediction_confidence,
            "reason_codes": list(self.reason_codes),
            "gate_outcomes": dict(self.gate_outcomes),
            "order_simulated": self.order_simulated,
            "explanation": self.explanation,
        }


@dataclass(frozen=True, slots=True)
class ReplayMetrics:
    """Comprehensive decision and simulation metrics."""

    # Decision-level counts
    total_decision_timestamps: int
    total_candidates_evaluated: int
    eligible_for_review_count: int
    review_required_count: int
    blocked_count: int
    news_risk_blocked_count: int
    data_unavailable_count: int
    invalid_input_count: int
    expired_count: int
    error_count: int
    causality_violations_count: int
    data_quality_issues_count: int

    # Trade-level metrics
    total_trades_count: int = 0
    winning_trades_count: int = 0
    losing_trades_count: int = 0
    win_rate: float = 0.0
    total_gross_pnl: float = 0.0
    total_net_pnl: float = 0.0
    total_fees: float = 0.0
    total_slippage: float = 0.0
    profit_factor: float = 0.0
    max_drawdown: float = 0.0
    max_drawdown_pct: float = 0.0
    total_return_pct: float = 0.0
    sharpe_ratio: float = 0.0
    sortino_ratio: float = 0.0
    average_trade_pnl: float = 0.0
    average_holding_period_minutes: float = 0.0

    # News-risk metrics
    news_coverage_rate: float = 0.0
    news_block_rate: float = 0.0
    news_warning_rate: float = 0.0
    category_distribution: Mapping[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ReplayResult:
    """Authoritative outcome and validation summary of an M5 replay run."""

    replay_id: str
    config_fingerprint: str
    status: ReplayStatus
    start_time: datetime
    end_time: datetime
    wall_clock_duration_seconds: float
    decision_steps_count: int
    metrics: ReplayMetrics
    causality_violations: tuple[CausalityViolation, ...] = ()
    data_quality_issues: tuple[DataQualityIssue, ...] = ()
    warnings: tuple[str, ...] = ()
    failure_reason: str | None = None
    artifacts: Mapping[str, str] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return (
            self.status == ReplayStatus.COMPLETED
            and len(self.causality_violations) == 0
            and self.failure_reason is None
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "replay_id": self.replay_id,
            "config_fingerprint": self.config_fingerprint,
            "status": self.status.value,
            "start_time": self.start_time.isoformat(),
            "end_time": self.end_time.isoformat(),
            "wall_clock_duration_seconds": self.wall_clock_duration_seconds,
            "decision_steps_count": self.decision_steps_count,
            "passed": self.passed,
            "metrics": self.metrics.to_dict(),
            "causality_violations": [v.to_dict() for v in self.causality_violations],
            "data_quality_issues": [q.to_dict() for q in self.data_quality_issues],
            "warnings": list(self.warnings),
            "failure_reason": self.failure_reason,
            "artifacts": dict(self.artifacts),
        }
