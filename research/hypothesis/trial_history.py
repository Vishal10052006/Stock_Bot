"""Trial History Collector & Multiple Testing Family Builder (Phase 4.4 Modules A & B).

Collects and classifies the complete historical record of strategy experimentation trials
from Phase 4.3 ExperimentStore, preserving all outcomes (successful, failed, falsified, invalid),
and constructs deterministic statistical test families without post-hoc selection bias.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
from typing import Any, Mapping, Sequence

from .experiment_models import ExperimentExecutionRecord, ExperimentVerdict
from .experiment_store import ExperimentStore


class TrialExecutionStatus(str, Enum):
    """Categorical status of an experiment trial in the multiple testing ledger."""

    EXECUTED_VALID = "EXECUTED_VALID"
    EXECUTED_INVALID = "EXECUTED_INVALID"
    FAILED_EXECUTION = "FAILED_EXECUTION"
    FALSIFIED = "FALSIFIED"
    DUPLICATE_CONFIGURATION = "DUPLICATE_CONFIGURATION"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    REGISTERED_NOT_EXECUTED = "REGISTERED_NOT_EXECUTED"


@dataclass(frozen=True, slots=True)
class StrategyTrialRecord:
    """Immutable record of a single quantitative strategy trial in a multiple testing family."""

    trial_id: str
    experiment_id: str
    experiment_version: str
    hypothesis_id: str
    hypothesis_version: str
    hypothesis_fingerprint: str
    specification_fingerprint: str
    dataset_fingerprint: str
    symbol_universe: tuple[str, ...]
    timeframe: str
    market_regime: str
    execution_status: TrialExecutionStatus
    verdict: ExperimentVerdict
    trade_count: int
    net_pnl: float
    sharpe_ratio: float
    sortino_ratio: float
    win_rate: float
    profit_factor: float
    max_drawdown: float
    executed_at: str
    result_fingerprint: str
    cost_model_version: str
    rejection_reasons: tuple[str, ...] = ()
    has_valid_return_series: bool = False
    observation_count: int = 0
    trial_fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "trial_id": self.trial_id,
            "experiment_id": self.experiment_id,
            "experiment_version": self.experiment_version,
            "hypothesis_id": self.hypothesis_id,
            "hypothesis_version": self.hypothesis_version,
            "hypothesis_fingerprint": self.hypothesis_fingerprint,
            "specification_fingerprint": self.specification_fingerprint,
            "dataset_fingerprint": self.dataset_fingerprint,
            "symbol_universe": list(self.symbol_universe),
            "timeframe": self.timeframe,
            "market_regime": self.market_regime,
            "execution_status": self.execution_status.value,
            "verdict": self.verdict.value,
            "trade_count": self.trade_count,
            "net_pnl": self.net_pnl,
            "sharpe_ratio": self.sharpe_ratio,
            "sortino_ratio": self.sortino_ratio,
            "win_rate": self.win_rate,
            "profit_factor": self.profit_factor,
            "max_drawdown": self.max_drawdown,
            "executed_at": self.executed_at,
            "result_fingerprint": self.result_fingerprint,
            "cost_model_version": self.cost_model_version,
            "rejection_reasons": list(self.rejection_reasons),
            "has_valid_return_series": self.has_valid_return_series,
            "observation_count": self.observation_count,
            "trial_fingerprint": self.trial_fingerprint,
        }

    @classmethod
    def from_experiment_record(cls, record: ExperimentExecutionRecord) -> StrategyTrialRecord:
        """Construct a StrategyTrialRecord from an immutable Phase 4.3 ExperimentExecutionRecord."""
        spec = record.specification
        agg = record.aggregate_metrics

        # Determine trial execution status
        if record.verdict == ExperimentVerdict.EXPERIMENT_INVALID:
            status = TrialExecutionStatus.EXECUTED_INVALID
        elif record.verdict == ExperimentVerdict.HYPOTHESIS_FALSIFIED:
            status = TrialExecutionStatus.FALSIFIED
        elif record.verdict == ExperimentVerdict.INSUFFICIENT_EVIDENCE:
            status = TrialExecutionStatus.INSUFFICIENT_DATA
        elif agg.total_trades > 0 and len(record.folds) > 0:
            status = TrialExecutionStatus.EXECUTED_VALID
        else:
            status = TrialExecutionStatus.FAILED_EXECUTION

        has_returns = agg.total_trades > 0 and len(record.fold_results) > 0
        obs_count = agg.total_trades

        trial_id = f"TRIAL-{record.experiment_id}"
        fingerprint_payload = {
            "trial_id": trial_id,
            "spec_hash": record.specification_fingerprint,
            "res_hash": record.result_fingerprint,
            "status": status.value,
            "verdict": record.verdict.value,
            "sharpe": round(agg.sharpe_ratio, 4),
            "net_pnl": round(agg.net_pnl, 2),
        }
        trial_fp = hashlib.sha256(
            json.dumps(fingerprint_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        return cls(
            trial_id=trial_id,
            experiment_id=record.experiment_id,
            experiment_version=spec.experiment_version,
            hypothesis_id=spec.hypothesis_id,
            hypothesis_version=spec.hypothesis_version,
            hypothesis_fingerprint=spec.hypothesis_fingerprint,
            specification_fingerprint=record.specification_fingerprint,
            dataset_fingerprint=record.dataset_fingerprint,
            symbol_universe=spec.symbol_universe,
            timeframe=spec.timeframe,
            market_regime=str(spec.execution_assumptions.get("market_regime", "UNKNOWN")),
            execution_status=status,
            verdict=record.verdict,
            trade_count=agg.total_trades,
            net_pnl=round(agg.net_pnl, 2),
            sharpe_ratio=round(agg.sharpe_ratio, 4),
            sortino_ratio=round(agg.sortino_ratio, 4),
            win_rate=round(agg.win_rate, 4),
            profit_factor=round(agg.profit_factor, 4),
            max_drawdown=round(agg.max_drawdown, 2),
            executed_at=record.executed_at,
            result_fingerprint=record.result_fingerprint,
            cost_model_version=spec.cost_model_version,
            rejection_reasons=record.rejection_reasons,
            has_valid_return_series=has_returns,
            observation_count=obs_count,
            trial_fingerprint=trial_fp,
        )


@dataclass(frozen=True, slots=True)
class MultipleTestingFamily:
    """Pre-declared, reproducible collection of hypothesis testing trials subject to joint defense."""

    family_id: str
    name: str
    description: str
    inclusion_criteria: Mapping[str, Any]
    exclusion_criteria: Mapping[str, Any]
    trial_ids: tuple[str, ...]
    trials: tuple[StrategyTrialRecord, ...]
    total_trials: int
    valid_trials_count: int
    invalid_trials_count: int
    falsified_trials_count: int
    missing_returns_count: int
    family_fingerprint: str
    version: str = "1.0.0"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "family_id": self.family_id,
            "name": self.name,
            "description": self.description,
            "inclusion_criteria": dict(self.inclusion_criteria),
            "exclusion_criteria": dict(self.exclusion_criteria),
            "trial_ids": list(self.trial_ids),
            "trials": [t.to_dict() for t in self.trials],
            "total_trials": self.total_trials,
            "valid_trials_count": self.valid_trials_count,
            "invalid_trials_count": self.invalid_trials_count,
            "falsified_trials_count": self.falsified_trials_count,
            "missing_returns_count": self.missing_returns_count,
            "family_fingerprint": self.family_fingerprint,
            "version": self.version,
            "created_at": self.created_at,
        }


class TrialHistoryCollector:
    """Reads Phase 4.3 experiment records and produces complete, deduplicated trial ledgers."""

    def __init__(self, experiment_store: ExperimentStore | None = None) -> None:
        self.experiment_store = experiment_store or ExperimentStore()

    def collect_all_trials(self) -> tuple[StrategyTrialRecord, ...]:
        """Collect and classify all executed trials from the underlying experiment store."""
        records = self.experiment_store.list_all()
        trials: list[StrategyTrialRecord] = []
        seen_specs: set[str] = set()

        for rec in records:
            trial = StrategyTrialRecord.from_experiment_record(rec)
            # Detect duplicate configuration trials
            if rec.specification_fingerprint in seen_specs:
                object.__setattr__(trial, "execution_status", TrialExecutionStatus.DUPLICATE_CONFIGURATION)
            else:
                seen_specs.add(rec.specification_fingerprint)
            trials.append(trial)

        return tuple(trials)

    def get_trial_by_id(self, trial_id: str) -> StrategyTrialRecord | None:
        """Retrieve a single trial record by trial ID."""
        for trial in self.collect_all_trials():
            if trial.trial_id == trial_id.strip():
                return trial
        return None

    def get_trials_by_symbol(self, symbol: str) -> tuple[StrategyTrialRecord, ...]:
        """Filter collected trials by target symbol."""
        norm_sym = symbol.strip().upper()
        return tuple(t for t in self.collect_all_trials() if norm_sym in [s.upper() for s in t.symbol_universe])

    def get_trials_by_hypothesis(self, hypothesis_id: str) -> tuple[StrategyTrialRecord, ...]:
        """Filter collected trials by originating hypothesis ID."""
        norm_h = hypothesis_id.strip()
        return tuple(t for t in self.collect_all_trials() if t.hypothesis_id == norm_h)


class MultipleTestingFamilyBuilder:
    """Constructs explicit, reproducible statistical test families without post-hoc selection bias."""

    @classmethod
    def build_family(
        cls,
        family_id: str,
        name: str,
        trials: Sequence[StrategyTrialRecord],
        *,
        description: str = "",
        inclusion_criteria: Mapping[str, Any] | None = None,
        exclusion_criteria: Mapping[str, Any] | None = None,
        as_of: datetime | None = None,
    ) -> MultipleTestingFamily:
        """Construct an immutable MultipleTestingFamily with deterministic fingerprinting."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()
        inc = dict(inclusion_criteria or {})
        exc = dict(exclusion_criteria or {})

        trial_tuple = tuple(trials)
        trial_ids = tuple(t.trial_id for t in trial_tuple)

        valid_count = sum(1 for t in trial_tuple if t.execution_status == TrialExecutionStatus.EXECUTED_VALID)
        invalid_count = sum(1 for t in trial_tuple if t.execution_status in (
            TrialExecutionStatus.EXECUTED_INVALID,
            TrialExecutionStatus.FAILED_EXECUTION,
            TrialExecutionStatus.DUPLICATE_CONFIGURATION,
        ))
        falsified_count = sum(1 for t in trial_tuple if t.execution_status == TrialExecutionStatus.FALSIFIED)
        missing_count = sum(1 for t in trial_tuple if not t.has_valid_return_series or t.observation_count <= 0)

        family_payload = {
            "family_id": family_id,
            "inclusion": inc,
            "exclusion": exc,
            "trial_fingerprints": sorted(t.trial_fingerprint for t in trial_tuple),
            "total_trials": len(trial_tuple),
            "valid_count": valid_count,
        }
        fam_fp = hashlib.sha256(
            json.dumps(family_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        return MultipleTestingFamily(
            family_id=family_id,
            name=name,
            description=description,
            inclusion_criteria=inc,
            exclusion_criteria=exc,
            trial_ids=trial_ids,
            trials=trial_tuple,
            total_trials=len(trial_tuple),
            valid_trials_count=valid_count,
            invalid_trials_count=invalid_count,
            falsified_trials_count=falsified_count,
            missing_returns_count=missing_count,
            family_fingerprint=fam_fp,
            version="1.0.0",
            created_at=now_iso,
        )

    @classmethod
    def build_symbol_family(
        cls,
        symbol: str,
        trials: Sequence[StrategyTrialRecord],
        *,
        timeframe: str = "5m",
    ) -> MultipleTestingFamily:
        """Convenience factory: Group all trials for a target symbol and timeframe."""
        norm_sym = symbol.strip().upper()
        matching = [
            t for t in trials
            if norm_sym in [s.upper() for s in t.symbol_universe] and t.timeframe == timeframe
        ]
        return cls.build_family(
            family_id=f"FAM-{norm_sym}-{timeframe.upper()}",
            name=f"Multiple Testing Family: {norm_sym} ({timeframe})",
            description=f"Exhaustive testing family for symbol {norm_sym} on {timeframe} timeframe.",
            trials=matching,
            inclusion_criteria={"symbol": norm_sym, "timeframe": timeframe},
        )
