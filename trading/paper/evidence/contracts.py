"""Paper Trading Evidence and Operational Reliability Contracts.

Authoritative schemas, event types, execution assumptions, and reconciliation
contracts for deterministic paper trading evidence capture.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence
from uuid import uuid4

from validation.contracts import IndianTransactionCostBreakdown
from validation.cost_model import IndianCostConfig, IndianIntradayCostModel


class PaperLifecycleState(str, Enum):
    """Deterministic paper trade lifecycle state sequence."""

    SIGNAL_GENERATED = "SIGNAL_GENERATED"
    RISK_APPROVED = "RISK_APPROVED"
    RISK_REJECTED = "RISK_REJECTED"
    PAPER_ORDER_CREATED = "PAPER_ORDER_CREATED"
    PAPER_ORDER_FILLED = "PAPER_ORDER_FILLED"
    PAPER_ORDER_PARTIALLY_FILLED = "PAPER_ORDER_PARTIALLY_FILLED"
    PAPER_ORDER_REJECTED = "PAPER_ORDER_REJECTED"
    POSITION_OPENED = "POSITION_OPENED"
    POSITION_UPDATED = "POSITION_UPDATED"
    EXIT_TRIGGERED = "EXIT_TRIGGERED"
    POSITION_CLOSED = "POSITION_CLOSED"
    TRADE_RECONCILED = "TRADE_RECONCILED"


class ReconciliationStatus(str, Enum):
    """Status of trade or portfolio accounting reconciliation."""

    RECONCILED = "RECONCILED"
    DISCREPANCY_DETECTED = "DISCREPANCY_DETECTED"
    FAIL_CLOSED = "FAIL_CLOSED"


class ReliabilityStatus(str, Enum):
    """Operational reliability metric health status."""

    PASS = "PASS"
    FAIL = "FAIL"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


@dataclass(frozen=True, slots=True)
class PaperLifecycleEvent:
    """Immutable audit trail event for every paper lifecycle transition."""

    event_id: str
    trade_id: str
    signal_id: str
    symbol: str
    timeframe: str
    state: PaperLifecycleState
    event_timestamp: str  # ISO 8601 UTC
    source_timestamp: str  # ISO 8601 UTC
    sequence_num: int
    price: float | None = None
    quantity: float | None = None
    decision_reason: str = ""
    risk_context: dict[str, Any] = field(default_factory=dict)
    data_provenance: str = "LIVE_5M_CANDLE_FEED"
    model_version: str = "phase9-logistic-v1"
    strategy_version: str = "STRAT-v1.0"
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "trade_id": self.trade_id,
            "signal_id": self.signal_id,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "state": self.state.value,
            "event_timestamp": self.event_timestamp,
            "source_timestamp": self.source_timestamp,
            "sequence_num": self.sequence_num,
            "price": self.price,
            "quantity": self.quantity,
            "decision_reason": self.decision_reason,
            "risk_context": dict(self.risk_context),
            "data_provenance": self.data_provenance,
            "model_version": self.model_version,
            "strategy_version": self.strategy_version,
            "metadata": dict(self.metadata),
        }


@dataclass(frozen=True, slots=True)
class ExecutionRealismConfig:
    """Configurable and versioned market simulation assumptions."""

    config_version: str = "EXEC_REALISM_v1.0"
    bid_ask_spread_bps: float = 2.0
    market_impact_bps: float = 1.0
    slippage_bps_per_side: float = 5.0
    simulated_latency_ms: float = 125.0
    gap_execution_policy: str = "WORST_PRICE"  # Gaps execute at open price
    same_bar_ambiguity_policy: str = "CONSERVATIVE_STOP_LOSS"  # Stop hit first
    max_order_turnover_cap: float = 1_000_000.0  # Liquidity cap for partial fills
    session_cutoff_time: str = "15:15"
    cost_config: IndianCostConfig = field(default_factory=IndianCostConfig)

    def as_dict(self) -> dict[str, Any]:
        return {
            "config_version": self.config_version,
            "bid_ask_spread_bps": self.bid_ask_spread_bps,
            "market_impact_bps": self.market_impact_bps,
            "slippage_bps_per_side": self.slippage_bps_per_side,
            "simulated_latency_ms": self.simulated_latency_ms,
            "gap_execution_policy": self.gap_execution_policy,
            "same_bar_ambiguity_policy": self.same_bar_ambiguity_policy,
            "max_order_turnover_cap": self.max_order_turnover_cap,
            "session_cutoff_time": self.session_cutoff_time,
            "brokerage_rate": self.cost_config.brokerage_rate,
            "brokerage_cap_per_order": self.cost_config.brokerage_cap_per_order,
            "stt_rate_sell": self.cost_config.stt_rate_sell,
            "exchange_txn_rate": self.cost_config.exchange_txn_rate,
            "gst_rate": self.cost_config.gst_rate,
            "sebi_rate": self.cost_config.sebi_rate,
            "stamp_duty_rate_buy": self.cost_config.stamp_duty_rate_buy,
        }


@dataclass(frozen=True, slots=True)
class TradeReconciliationRecord:
    """Comprehensive mathematical and financial reconciliation for one completed paper trade."""

    reconciliation_id: str
    trade_id: str
    signal_id: str
    symbol: str
    direction: str  # "LONG" or "SHORT"
    entry_time: str
    exit_time: str
    holding_duration_minutes: float
    entry_price: float
    exit_price: float
    requested_entry_price: float
    requested_exit_price: float
    quantity: float
    entry_turnover: float
    exit_turnover: float
    total_turnover: float
    gross_pnl: float
    # Granular Indian statutory fee schedule
    brokerage: float
    stt: float
    exchange_charges: float
    gst: float
    sebi_charges: float
    stamp_duty: float
    slippage_cost: float
    total_statutory_fees: float
    total_friction: float
    net_pnl: float
    # Excursion analytics
    mae_amount: float
    mae_bps: float
    mfe_amount: float
    mfe_bps: float
    # Risk/Reward analytics
    expected_risk_reward: float
    realized_risk_reward: float
    reconciliation_status: ReconciliationStatus
    discrepancies: tuple[str, ...] = ()
    reconciled_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        return {
            "reconciliation_id": self.reconciliation_id,
            "trade_id": self.trade_id,
            "signal_id": self.signal_id,
            "symbol": self.symbol,
            "direction": self.direction,
            "entry_time": self.entry_time,
            "exit_time": self.exit_time,
            "holding_duration_minutes": round(self.holding_duration_minutes, 2),
            "entry_price": round(self.entry_price, 4),
            "exit_price": round(self.exit_price, 4),
            "requested_entry_price": round(self.requested_entry_price, 4),
            "requested_exit_price": round(self.requested_exit_price, 4),
            "quantity": self.quantity,
            "entry_turnover": round(self.entry_turnover, 2),
            "exit_turnover": round(self.exit_turnover, 2),
            "total_turnover": round(self.total_turnover, 2),
            "gross_pnl": round(self.gross_pnl, 2),
            "brokerage": round(self.brokerage, 2),
            "stt": round(self.stt, 2),
            "exchange_charges": round(self.exchange_charges, 4),
            "gst": round(self.gst, 4),
            "sebi_charges": round(self.sebi_charges, 4),
            "stamp_duty": round(self.stamp_duty, 2),
            "slippage_cost": round(self.slippage_cost, 2),
            "total_statutory_fees": round(self.total_statutory_fees, 2),
            "total_friction": round(self.total_friction, 2),
            "net_pnl": round(self.net_pnl, 2),
            "mae_amount": round(self.mae_amount, 2),
            "mae_bps": round(self.mae_bps, 2),
            "mfe_amount": round(self.mfe_amount, 2),
            "mfe_bps": round(self.mfe_bps, 2),
            "expected_risk_reward": round(self.expected_risk_reward, 2),
            "realized_risk_reward": round(self.realized_risk_reward, 2),
            "reconciliation_status": self.reconciliation_status.value,
            "discrepancies": list(self.discrepancies),
            "reconciled_at": self.reconciled_at,
        }


@dataclass(frozen=True, slots=True)
class PortfolioReconciliationSummary:
    """Portfolio-level accounting reconciliation against individual paper trade totals."""

    session_id: str
    initial_capital: float
    current_cash: float
    total_gross_pnl: float
    total_brokerage: float
    total_stt: float
    total_exchange_charges: float
    total_gst: float
    total_sebi_charges: float
    total_stamp_duty: float
    total_slippage: float
    total_statutory_fees: float
    total_friction: float
    total_net_pnl: float
    realized_trades_count: int
    open_positions_count: int
    total_lifecycle_events: int
    is_fully_reconciled: bool
    accounting_discrepancies: tuple[str, ...] = ()
    reconciled_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "initial_capital": round(self.initial_capital, 2),
            "current_cash": round(self.current_cash, 2),
            "total_gross_pnl": round(self.total_gross_pnl, 2),
            "total_brokerage": round(self.total_brokerage, 2),
            "total_stt": round(self.total_stt, 2),
            "total_exchange_charges": round(self.total_exchange_charges, 4),
            "total_gst": round(self.total_gst, 4),
            "total_sebi_charges": round(self.total_sebi_charges, 4),
            "total_stamp_duty": round(self.total_stamp_duty, 2),
            "total_slippage": round(self.total_slippage, 2),
            "total_statutory_fees": round(self.total_statutory_fees, 2),
            "total_friction": round(self.total_friction, 2),
            "total_net_pnl": round(self.total_net_pnl, 2),
            "realized_trades_count": self.realized_trades_count,
            "open_positions_count": self.open_positions_count,
            "total_lifecycle_events": self.total_lifecycle_events,
            "is_fully_reconciled": self.is_fully_reconciled,
            "accounting_discrepancies": list(self.accounting_discrepancies),
            "reconciled_at": self.reconciled_at,
        }


@dataclass(frozen=True, slots=True)
class OperationalReliabilityMetric:
    """Quantitative evaluation record for one operational dimension."""

    dimension_id: int
    name: str
    category: str
    numerator: float
    denominator: float
    percentage: float
    measurement_window: str
    minimum_sample_requirement: int
    actual_result: str
    status: ReliabilityStatus
    failure_reason: str | None = None
    evidence_source: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "dimension_id": self.dimension_id,
            "name": self.name,
            "category": self.category,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "percentage": round(self.percentage, 2),
            "measurement_window": self.measurement_window,
            "minimum_sample_requirement": self.minimum_sample_requirement,
            "actual_result": self.actual_result,
            "status": self.status.value,
            "failure_reason": self.failure_reason,
            "evidence_source": self.evidence_source,
        }


@dataclass(frozen=True, slots=True)
class OperationalReliabilityScorecard:
    """10-dimension evidence-based operational reliability scorecard."""

    session_id: str
    metrics: dict[str, OperationalReliabilityMetric]
    passed_count: int
    failed_count: int
    insufficient_count: int
    composite_reliability_score: float  # 0.0 to 100.0
    overall_status: str  # "HEALTHY", "DEGRADED", "FAIL_CLOSED"
    evaluated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "metrics": {k: v.as_dict() for k, v in self.metrics.items()},
            "passed_count": self.passed_count,
            "failed_count": self.failed_count,
            "insufficient_count": self.insufficient_count,
            "composite_reliability_score": round(self.composite_reliability_score, 2),
            "overall_status": self.overall_status,
            "evaluated_at": self.evaluated_at,
        }


@dataclass(frozen=True, slots=True)
class DatasetSeparationManifest:
    """Auditable evidence that development, research, and observation domains remain segregated."""

    historical_backtest_window: dict[str, str] = field(
        default_factory=lambda: {"start": "2026-01-01", "end": "2026-08-02", "scope": "P1_P2_RESEARCH"}
    )
    oos_validation_window: dict[str, str] = field(
        default_factory=lambda: {"start": "2026-08-03", "end": "2026-09-15", "scope": "P3_MODEL_VALIDATION"}
    )
    sealed_holdout_window: dict[str, str] = field(
        default_factory=lambda: {"start": "2026-09-16", "end": "2026-10-24", "scope": "P4_SEALED_PRISTINE"}
    )
    paper_trading_scope: str = "LOCAL-REVIEW_SIMULATED_EXECUTION"
    live_observation_scope: str = "STAGE_B_BOUNDED_LIVE_OBSERVATION"
    blended_metric_prohibited: bool = True

    def as_dict(self) -> dict[str, Any]:
        return {
            "historical_backtest_window": self.historical_backtest_window,
            "oos_validation_window": self.oos_validation_window,
            "sealed_holdout_window": self.sealed_holdout_window,
            "paper_trading_scope": self.paper_trading_scope,
            "live_observation_scope": self.live_observation_scope,
            "blended_metric_prohibited": self.blended_metric_prohibited,
        }

