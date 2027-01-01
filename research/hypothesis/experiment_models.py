"""Canonical Data Contracts for Strategy Experimentation & Walk-Forward Strategy Lab (Phase 4.3).

Provides immutable, frozen data models for:
- Experiment specifications and deterministic SHA-256 fingerprinting.
- Purged chronological walk-forward fold definitions and fold-level metrics.
- Comprehensive aggregate financial and risk metrics (with safe undefined handling).
- Falsification criterion evaluation and auditable experiment verdicts.
- SHA-256 result lineage tracking and execution records.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

from .models import FalsificationCriterion, RuleCondition


class ExperimentVerdict(str, Enum):
    """Authoritative outcome classification of an executed strategy experiment."""

    HYPOTHESIS_SUPPORTED_BY_EXPERIMENT = "HYPOTHESIS_SUPPORTED_BY_EXPERIMENT"
    HYPOTHESIS_NOT_SUPPORTED = "HYPOTHESIS_NOT_SUPPORTED"
    HYPOTHESIS_FALSIFIED = "HYPOTHESIS_FALSIFIED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    EXPERIMENT_INVALID = "EXPERIMENT_INVALID"


class FalsificationMetricStatus(str, Enum):
    """Status of evaluating an individual falsification criterion."""

    PASS = "PASS"
    FAIL = "FAIL"
    UNDEFINED = "UNDEFINED"


@dataclass(frozen=True, slots=True)
class CriterionEvaluation:
    """Evaluation result for one individual FalsificationCriterion."""

    criterion_id: str
    metric: str
    operator: str
    threshold: float
    observed_value: float | None
    sample_size: int
    status: FalsificationMetricStatus
    is_falsified: bool
    explanation: str
    supporting_fold_ids: tuple[int, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "criterion_id": self.criterion_id,
            "metric": self.metric,
            "operator": self.operator,
            "threshold": self.threshold,
            "observed_value": self.observed_value,
            "sample_size": self.sample_size,
            "status": self.status.value,
            "is_falsified": self.is_falsified,
            "explanation": self.explanation,
            "supporting_fold_ids": list(self.supporting_fold_ids),
        }


@dataclass(frozen=True, slots=True)
class WalkForwardFoldSpec:
    """Immutable boundary and metadata specification for one chronological walk-forward fold."""

    fold_id: int
    training_start: str
    training_end: str
    purge_start: str
    purge_end: str
    evaluation_start: str
    evaluation_end: str
    training_observation_count: int
    evaluation_observation_count: int
    purged_observation_count: int
    feature_cutoff: str
    label_cutoff: str
    fold_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class FoldMetricResult:
    """Empirical performance metrics measured on a single evaluation fold."""

    fold_id: int
    trade_count: int
    winning_trades: int
    losing_trades: int
    gross_pnl: float
    net_pnl: float
    win_rate: float
    profit_factor: float
    expectancy: float
    max_drawdown: float
    total_fees: float
    total_slippage: float
    turnover: float
    holding_minutes_avg: float
    mae_avg: float | None = None
    mfe_avg: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AggregateExperimentMetrics:
    """Multi-fold aggregate financial, risk, and stability performance metrics."""

    total_trades: int
    winning_trades: int
    losing_trades: int
    gross_pnl: float
    net_pnl: float
    net_return_pct: float
    win_rate: float
    profit_factor: float
    expectancy: float
    average_win: float
    average_loss: float
    max_drawdown: float
    drawdown_duration_bars: int
    sharpe_ratio: float
    sortino_ratio: float
    total_transaction_costs: float
    cost_drag_ratio: float
    turnover: float
    positive_fold_ratio: float
    fold_pnl_dispersion: float
    best_fold_net_pnl: float
    worst_fold_net_pnl: float
    regime_breakdown: Mapping[str, Any] = field(default_factory=dict)
    symbol_breakdown: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        res = asdict(self)
        res["regime_breakdown"] = dict(self.regime_breakdown)
        res["symbol_breakdown"] = dict(self.symbol_breakdown)
        return res


@dataclass(frozen=True, slots=True)
class ExperimentSpecification:
    """Frozen, deterministic configuration for a quantitative strategy experiment."""

    experiment_id: str
    hypothesis_id: str
    hypothesis_version: str
    hypothesis_fingerprint: str
    experiment_version: str
    symbol_universe: tuple[str, ...]
    timeframe: str
    feature_requirements: tuple[str, ...]
    entry_conditions: tuple[RuleCondition, ...]
    exit_conditions: tuple[RuleCondition, ...]
    cost_model_version: str
    execution_assumptions: Mapping[str, Any]
    partition_policy: str
    walk_forward_policy: Mapping[str, Any]
    purge_policy: str
    embargo_policy: str
    evaluation_metrics: tuple[str, ...]
    falsification_criteria: tuple[FalsificationCriterion, ...]
    dataset_fingerprint: str
    random_seed: int
    created_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "hypothesis_id": self.hypothesis_id,
            "hypothesis_version": self.hypothesis_version,
            "hypothesis_fingerprint": self.hypothesis_fingerprint,
            "experiment_version": self.experiment_version,
            "symbol_universe": list(self.symbol_universe),
            "timeframe": self.timeframe,
            "feature_requirements": list(self.feature_requirements),
            "entry_conditions": [c.to_dict() for c in self.entry_conditions],
            "exit_conditions": [c.to_dict() for c in self.exit_conditions],
            "cost_model_version": self.cost_model_version,
            "execution_assumptions": dict(self.execution_assumptions),
            "partition_policy": self.partition_policy,
            "walk_forward_policy": dict(self.walk_forward_policy),
            "purge_policy": self.purge_policy,
            "embargo_policy": self.embargo_policy,
            "evaluation_metrics": list(self.evaluation_metrics),
            "falsification_criteria": [c.to_dict() for c in self.falsification_criteria],
            "dataset_fingerprint": self.dataset_fingerprint,
            "random_seed": self.random_seed,
            "created_at": self.created_at,
        }

    def canonical_json(self) -> str:
        """Serialize deterministically for cryptographic fingerprinting."""
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), default=str)

    def specification_fingerprint(self) -> str:
        """Stable SHA-256 fingerprint over all material configuration items."""
        return hashlib.sha256(self.canonical_json().encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class ExperimentExecutionRecord:
    """Immutable audit artifact capturing the complete execution, metrics, and lineage of an experiment."""

    experiment_id: str
    specification: ExperimentSpecification
    verdict: ExperimentVerdict
    folds: tuple[WalkForwardFoldSpec, ...]
    fold_results: tuple[FoldMetricResult, ...]
    aggregate_metrics: AggregateExperimentMetrics
    falsification_evaluations: tuple[CriterionEvaluation, ...]
    dataset_fingerprint: str
    specification_fingerprint: str
    executed_at: str
    execution_duration_seconds: float
    result_fingerprint: str
    rejection_reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "experiment_id": self.experiment_id,
            "specification": self.specification.to_dict(),
            "verdict": self.verdict.value,
            "folds": [f.to_dict() for f in self.folds],
            "fold_results": [r.to_dict() for r in self.fold_results],
            "aggregate_metrics": self.aggregate_metrics.to_dict(),
            "falsification_evaluations": [e.to_dict() for e in self.falsification_evaluations],
            "dataset_fingerprint": self.dataset_fingerprint,
            "specification_fingerprint": self.specification_fingerprint,
            "executed_at": self.executed_at,
            "execution_duration_seconds": self.execution_duration_seconds,
            "result_fingerprint": self.result_fingerprint,
            "rejection_reasons": list(self.rejection_reasons),
        }

    def canonical_json(self) -> str:
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), default=str)


def compute_result_fingerprint(
    specification_fingerprint: str,
    dataset_fingerprint: str,
    fold_fingerprints: Sequence[str],
    aggregate_metrics: AggregateExperimentMetrics,
    verdict: ExperimentVerdict,
) -> str:
    """Compute a deterministic SHA-256 result fingerprint binding specification, data, folds, metrics, and verdict."""
    payload = {
        "spec_hash": specification_fingerprint,
        "data_hash": dataset_fingerprint,
        "folds": list(fold_fingerprints),
        "total_trades": aggregate_metrics.total_trades,
        "net_pnl": round(aggregate_metrics.net_pnl, 4),
        "win_rate": round(aggregate_metrics.win_rate, 4),
        "profit_factor": round(aggregate_metrics.profit_factor, 4),
        "max_drawdown": round(aggregate_metrics.max_drawdown, 4),
        "verdict": verdict.value,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
