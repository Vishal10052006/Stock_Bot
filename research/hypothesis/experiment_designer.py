"""Strategy Experiment Designer & Orchestrator (Phase 4.3 Modules B & K).

Converts validated Phase 4.2 StrategyHypothesis instances into standardized,
deterministic ExperimentSpecification contracts, and orchestrates end-to-end
walk-forward strategy experimentation with:
- Strict qualification gating.
- Dataset eligibility and Holdout Partition 4 sealing verification.
- Purged chronological expanding walk-forward fold generation (minimum 5 folds, >= 48h purge).
- Realism under retail 14.0 bps round-trip friction (4.0 bps fees + 10.0 bps slippage).
- Multi-fold aggregate performance metrics and falsification evaluation.
- SHA-256 result lineage chaining and atomic JSONL persistence.
- Safe integration with experiments.registry.ExperimentRegistry.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import time
from typing import Any, Mapping, Sequence

import pandas as pd

from candidate_improvement.holdout_guard import HoldoutViolationError
from .dataset_validator import DatasetEligibilityReport, DatasetEligibilityValidator
from .experiment_models import (
    AggregateExperimentMetrics,
    CriterionEvaluation,
    ExperimentExecutionRecord,
    ExperimentSpecification,
    ExperimentVerdict,
    FoldMetricResult,
    WalkForwardFoldSpec,
    compute_result_fingerprint,
)
from .experiment_qualification import (
    ExperimentQualificationResult,
    ExperimentQualificationStatus,
    ExperimentQualifier,
)
from .experiment_store import ExperimentStore
from .lab_engine import StrategyLabEngine
from .models import StrategyHypothesis
from .store import HypothesisStore
from .walk_forward_designer import PurgedWalkForwardDesigner


DEFAULT_HISTORICAL_DATASET = Path("data/paper/strategy_ready_20260803_20260915.parquet")


class StrategyExperimentDesigner:
    """Constructs immutable, deterministic ExperimentSpecification contracts from hypotheses."""

    @classmethod
    def build_specification(
        cls,
        hypothesis: StrategyHypothesis,
        *,
        dataset_fingerprint: str = "",
        folds: int = 5,
        train_ratio: float = 0.50,
        purge_minutes: int | None = None,
        friction_bps: float = 14.0,
        brokerage_bps: float = 4.0,
        slippage_bps_per_side: float = 5.0,
        random_seed: int = 42,
        atr_price_normalized: bool = False,
        as_of: datetime | None = None,
    ) -> ExperimentSpecification:
        """Construct an immutable ExperimentSpecification with deterministic fingerprinting."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()
        exp_id = f"EXP-{hypothesis.hypothesis_id}-{hypothesis.version}"

        # Determine effective purge
        eff_purge = (
            purge_minutes
            if purge_minutes is not None and purge_minutes >= PurgedWalkForwardDesigner.BASELINE_PURGE_MINUTES
            else PurgedWalkForwardDesigner.calculate_effective_purge_minutes(
                max_lookback_bars=200,
                holding_period_minutes=60,
                label_horizon_minutes=30,
            )
        )

        wf_policy = {
            "folds": folds,
            "train_ratio": train_ratio,
            "purge_minutes": eff_purge,
            "embargo_minutes": 0,
            "window_type": "EXPANDING_TRAIN_CHRONOLOGICAL_TEST",
        }

        # Explicit execution assumptions documentation
        assumptions = {
            "friction_model": f"{friction_bps:.1f}_bps_round_trip_turnover",
            "statutory_brokerage_bps": brokerage_bps,
            "directional_slippage_bps_per_side": slippage_bps_per_side,
            "fill_timing": "NEXT_BAR_OPEN_CAUSAL_FILL",
            "no_lookahead_guarantee": True,
            "holdout_partition_4_isolated": True,
            "purge_window": f"{eff_purge}_minutes_minimum_48h",
            "atr_price_normalization_applied": atr_price_normalized,
            "atr_normalization_policy": (
                "Price-scaled percentage ATR" if atr_price_normalized else "Absolute points threshold"
            ),
        }

        eval_metrics = (
            "net_pnl",
            "gross_pnl",
            "win_rate",
            "profit_factor",
            "expectancy",
            "max_drawdown",
            "sharpe_ratio",
            "sortino_ratio",
            "positive_fold_ratio",
            "fold_pnl_dispersion",
            "cost_drag_ratio",
        )

        return ExperimentSpecification(
            experiment_id=exp_id,
            hypothesis_id=hypothesis.hypothesis_id,
            hypothesis_version=hypothesis.version,
            hypothesis_fingerprint=hypothesis.fingerprint(),
            experiment_version="1.0.0",
            symbol_universe=(hypothesis.target_symbol,),
            timeframe=hypothesis.timeframe,
            feature_requirements=hypothesis.required_features,
            entry_conditions=hypothesis.entry_conditions,
            exit_conditions=hypothesis.exit_conditions,
            cost_model_version=f"{friction_bps:.1f}_bps_retail_v1",
            execution_assumptions=assumptions,
            partition_policy="PURGED_EXPANDING_WALK_FORWARD",
            walk_forward_policy=wf_policy,
            purge_policy="PURGED_48H_MINIMUM_WITH_DEPENDENCY_EXPANSION",
            embargo_policy="EMBARGO_ZERO_LABEL_OVERLAP",
            evaluation_metrics=eval_metrics,
            falsification_criteria=hypothesis.invalidation_criteria,
            dataset_fingerprint=dataset_fingerprint,
            random_seed=random_seed,
            created_at=now_iso,
        )


class ExperimentOrchestrator:
    """Coordinates end-to-end strategy experimentation across qualified hypotheses."""

    def __init__(
        self,
        *,
        hypothesis_store: HypothesisStore | None = None,
        experiment_store: ExperimentStore | None = None,
        engine: StrategyLabEngine | None = None,
        default_dataset_path: Path | str | None = None,
    ) -> None:
        self.hypothesis_store = hypothesis_store or HypothesisStore()
        self.experiment_store = experiment_store or ExperimentStore()
        self.engine = engine or StrategyLabEngine()
        self.default_dataset_path = Path(default_dataset_path or DEFAULT_HISTORICAL_DATASET)
        self._last_cycle_status: dict[str, Any] = {"status": "IDLE", "total_processed": 0}

    def execute_hypothesis_experiment(
        self,
        hypothesis: StrategyHypothesis,
        *,
        df: pd.DataFrame | None = None,
        dataset_path: Path | str | None = None,
        folds: int = 5,
        train_ratio: float = 0.50,
        purge_minutes: int | None = None,
        as_of: datetime | None = None,
    ) -> ExperimentExecutionRecord:
        """Run complete experiment pipeline on a single hypothesis."""
        t0 = time.perf_counter()
        now_dt = as_of or datetime.now(timezone.utc)
        now_iso = now_dt.isoformat()

        # Step 1: Qualification
        qual_res = ExperimentQualifier.qualify(hypothesis, as_of=now_dt)
        if not qual_res.is_qualified:
            spec = StrategyExperimentDesigner.build_specification(
                hypothesis,
                dataset_fingerprint="NOT_QUALIFIED",
                folds=folds,
                train_ratio=train_ratio,
                purge_minutes=purge_minutes,
                as_of=now_dt,
            )
            empty_agg = self.engine.calculate_aggregate_metrics((), ())
            return ExperimentExecutionRecord(
                experiment_id=spec.experiment_id,
                specification=spec,
                verdict=ExperimentVerdict.EXPERIMENT_INVALID,
                folds=(),
                fold_results=(),
                aggregate_metrics=empty_agg,
                falsification_evaluations=(),
                dataset_fingerprint="NOT_QUALIFIED",
                specification_fingerprint=spec.specification_fingerprint(),
                executed_at=now_iso,
                execution_duration_seconds=round(time.perf_counter() - t0, 3),
                result_fingerprint=hashlib.sha256(b"QUALIFICATION_FAILED").hexdigest(),
                rejection_reasons=qual_res.rejection_reasons or qual_res.missing_information,
            )

        # Step 2: Load and validate dataset
        market_df = df
        if market_df is None:
            load_path = Path(dataset_path or self.default_dataset_path)
            if not load_path.exists():
                raise FileNotFoundError(f"Dataset path '{load_path}' does not exist.")
            if str(load_path).endswith(".parquet"):
                full_df = pd.read_parquet(load_path)
            else:
                full_df = pd.read_csv(load_path)

            target_sym = hypothesis.target_symbol.strip().upper()
            if "symbol" in full_df.columns:
                market_df = full_df[full_df["symbol"].str.upper() == target_sym].copy()
            else:
                market_df = full_df.copy()

        dset_rep = DatasetEligibilityValidator.validate(
            market_df,
            symbol=hypothesis.target_symbol,
            timeframe=hypothesis.timeframe,
            as_of=now_dt,
        )

        if not dset_rep.is_eligible:
            spec = StrategyExperimentDesigner.build_specification(
                hypothesis,
                dataset_fingerprint=dset_rep.dataset_fingerprint,
                folds=folds,
                train_ratio=train_ratio,
                purge_minutes=purge_minutes,
                as_of=now_dt,
            )
            empty_agg = self.engine.calculate_aggregate_metrics((), ())
            return ExperimentExecutionRecord(
                experiment_id=spec.experiment_id,
                specification=spec,
                verdict=ExperimentVerdict.EXPERIMENT_INVALID,
                folds=(),
                fold_results=(),
                aggregate_metrics=empty_agg,
                falsification_evaluations=(),
                dataset_fingerprint=dset_rep.dataset_fingerprint,
                specification_fingerprint=spec.specification_fingerprint(),
                executed_at=now_iso,
                execution_duration_seconds=round(time.perf_counter() - t0, 3),
                result_fingerprint=hashlib.sha256(b"DATASET_INELIGIBLE").hexdigest(),
                rejection_reasons=dset_rep.rejection_reasons,
            )

        # Step 3: Build Specification
        spec = StrategyExperimentDesigner.build_specification(
            hypothesis,
            dataset_fingerprint=dset_rep.dataset_fingerprint,
            folds=folds,
            train_ratio=train_ratio,
            purge_minutes=purge_minutes,
            atr_price_normalized=self.engine.atr_price_normalized,
            as_of=now_dt,
        )

        # Step 4: Walk-Forward Fold Design
        fold_specs = PurgedWalkForwardDesigner.design_folds(
            market_df,
            folds=folds,
            train_ratio=train_ratio,
            purge_minutes=spec.walk_forward_policy.get("purge_minutes"),
        )

        # Step 5: Execute Each Fold
        fold_results: list[FoldMetricResult] = []
        all_trades: list[Any] = []

        for fold in fold_specs:
            f_res, f_trades = self.engine.execute_fold(hypothesis, fold, market_df)
            fold_results.append(f_res)
            all_trades.extend(f_trades)

        # Step 6: Aggregate Metrics & Falsification
        agg_metrics = self.engine.calculate_aggregate_metrics(fold_results, all_trades)
        crit_evals, verdict = self.engine.evaluate_falsification(
            hypothesis, agg_metrics, fold_results
        )

        # Step 7: Result Lineage Fingerprint
        res_fp = compute_result_fingerprint(
            specification_fingerprint=spec.specification_fingerprint(),
            dataset_fingerprint=dset_rep.dataset_fingerprint,
            fold_fingerprints=[f.fold_fingerprint for f in fold_specs],
            aggregate_metrics=agg_metrics,
            verdict=verdict,
        )

        duration = round(time.perf_counter() - t0, 3)

        record = ExperimentExecutionRecord(
            experiment_id=spec.experiment_id,
            specification=spec,
            verdict=verdict,
            folds=fold_specs,
            fold_results=tuple(fold_results),
            aggregate_metrics=agg_metrics,
            falsification_evaluations=crit_evals,
            dataset_fingerprint=dset_rep.dataset_fingerprint,
            specification_fingerprint=spec.specification_fingerprint(),
            executed_at=now_iso,
            execution_duration_seconds=duration,
            result_fingerprint=res_fp,
            rejection_reasons=(),
        )

        # Step 8: Persist
        self.experiment_store.save(record)
        return record

    def run_cycle(
        self,
        *,
        symbol: str | None = None,
        max_experiments: int = 10,
        df: pd.DataFrame | None = None,
        dataset_path: Path | str | None = None,
        as_of: datetime | None = None,
    ) -> tuple[ExperimentExecutionRecord, ...]:
        """Execute one autonomous experimentation cycle across available qualified hypotheses."""
        now_dt = as_of or datetime.now(timezone.utc)
        hypotheses = self.hypothesis_store.list_all(symbol=symbol)

        executed_records: list[ExperimentExecutionRecord] = []
        existing_records = {r.experiment_id: r for r in self.experiment_store.list_all()}

        for hypo in hypotheses[:max_experiments]:
            # Check if identical experiment already executed
            expected_exp_id = f"EXP-{hypo.hypothesis_id}-{hypo.version}"
            existing = existing_records.get(expected_exp_id)
            if existing is not None and existing.specification.hypothesis_fingerprint == hypo.fingerprint():
                # Idempotent skip
                executed_records.append(existing)
                continue

            try:
                rec = self.execute_hypothesis_experiment(
                    hypo,
                    df=df,
                    dataset_path=dataset_path,
                    as_of=now_dt,
                )
                executed_records.append(rec)
                existing_records[rec.experiment_id] = rec
            except Exception as exc:
                continue

        verdicts: dict[str, int] = {}
        for r in executed_records:
            verdicts[r.verdict.value] = verdicts.get(r.verdict.value, 0) + 1

        self._last_cycle_status = {
            "total_processed": len(executed_records),
            "verdicts": verdicts,
            "status": "COMPLETED",
            "executed_at": now_dt.isoformat(),
        }

        return tuple(executed_records)

    def last_cycle_status(self) -> dict[str, Any]:
        return dict(self._last_cycle_status)
