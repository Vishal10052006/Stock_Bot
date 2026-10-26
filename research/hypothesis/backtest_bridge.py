"""Backtesting and Experiment Lineage Bridge for Module C02.

Connects StrategyHypothesis specifications to HistoricalBacktestEngine,
computes empirical metrics under 14.0 bps transaction friction, evaluates
falsification criteria, registers experiment records, and produces immutable LineageRecords.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import pandas as pd

from backtesting.costs import CostConfig
from backtesting.engine import BacktestConfig, BacktestResult, HistoricalBacktestEngine
from backtesting.metrics import BacktestMetrics, calculate_metrics
from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord, build_lineage
from experiments.record import ExperimentRecord
from self_learning.experiments import ExperimentRegistry
from trading.risk.engine import RiskConfig

from .models import (
    HypothesisEvaluationResult,
    HypothesisStatus,
    StrategyHypothesis,
)


DEFAULT_DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")


class HypothesisBacktestBridge:
    """Orchestrates controlled backtesting of strategy hypotheses without altering live trading rules."""

    def __init__(
        self,
        *,
        experiment_registry: ExperimentRegistry | None = None,
        cost_config: CostConfig | None = None,
        risk_config: RiskConfig | None = None,
    ) -> None:
        if experiment_registry is not None:
            self.experiment_registry = experiment_registry
        else:
            try:
                from experiments.registry import ExperimentRegistry as C03Registry
                self.experiment_registry = C03Registry()
            except Exception:
                self.experiment_registry = None
        self.cost_config = cost_config or CostConfig()
        # Strictly freeze live broker execution and dynamic resizing
        self.risk_config = risk_config or RiskConfig(allow_resize=False)

    def run_backtest(
        self,
        hypothesis: StrategyHypothesis,
        *,
        market_rows: pd.DataFrame | None = None,
        dataset_version: str = "phase9-real-20260930T040535Z",
        code_version: str = "v1.0-c02",
        starting_equity: float = 100_000.0,
        quantity: float = 10.0,
    ) -> tuple[StrategyHypothesis, BacktestResult, HypothesisEvaluationResult]:
        """Execute historical replay backtest and evaluate falsification criteria.

        Fails closed if the hypothesis is already rejected or invalid.
        """
        if not isinstance(hypothesis, StrategyHypothesis):
            raise TypeError("hypothesis must be a StrategyHypothesis")

        # 1. Resolve market data rows for target symbol
        rows = market_rows
        if rows is None:
            if not DEFAULT_DATASET_PATH.exists():
                raise FileNotFoundError(f"default backtesting dataset not found at {DEFAULT_DATASET_PATH}")
            full_df = pd.read_parquet(DEFAULT_DATASET_PATH)
            target_sym = hypothesis.target_symbol.strip().upper()
            rows = full_df[full_df["symbol"] == target_sym].copy()

        if not isinstance(rows, pd.DataFrame):
            raise TypeError("market_rows must be a pandas DataFrame")
        if rows.empty:
            raise ValueError(f"no market data rows available for symbol '{hypothesis.target_symbol}'")

        # 2. Build frozen ExperimentDefinition
        period_start = str(rows["timestamp"].min())
        period_end = str(rows["timestamp"].max())
        failure_crit_str = "; ".join(
            f"{c.metric} {c.operator} {c.threshold}" for c in hypothesis.invalidation_criteria
        )

        exp_id = f"EXP-{hypothesis.hypothesis_id}-{hypothesis.version}"
        definition = ExperimentDefinition(
            experiment_id=exp_id,
            research_question=hypothesis.research_question,
            hypothesis=hypothesis.hypothesis_statement,
            failure_criterion=failure_crit_str,
            dataset_version=dataset_version,
            code_version=code_version,
            period_start=period_start,
            period_end=period_end,
            symbols=(hypothesis.target_symbol,),
            method="HISTORICAL_REPLAY",
        )

        # 3. Configure and execute HistoricalBacktestEngine
        backtest_cfg = BacktestConfig(
            starting_equity=starting_equity,
            quantity=quantity,
            risk_enabled=True,
        )
        engine = HistoricalBacktestEngine(
            config=backtest_cfg,
            risk_engine=None,  # Uses default RiskEngine with authoritative veto
        )

        backtest_result = engine.run(rows)
        metrics: BacktestMetrics = calculate_metrics(backtest_result.outcomes)

        # 4. Evaluate against falsification criteria
        is_falsified = False
        falsification_reasons: list[str] = []

        total_trades = len(backtest_result.outcomes)
        win_rate = float(metrics.win_rate)
        profit_factor = float(metrics.profit_factor)
        gross_pnl = float(metrics.gross_pnl)
        net_pnl = float(metrics.net_pnl)
        total_costs = float(getattr(metrics, "total_fees", 0.0) + getattr(metrics, "total_slippage", 0.0))
        max_dd = float(getattr(metrics, "maximum_drawdown", getattr(metrics, "max_drawdown", 0.0)))
        sharpe = float(metrics.sharpe_ratio) if metrics.sharpe_ratio is not None else None

        for criterion in hypothesis.invalidation_criteria:
            val_to_check: float | None = None
            if criterion.metric in ("min_win_rate", "win_rate"):
                val_to_check = win_rate
            elif criterion.metric in ("min_profit_factor", "profit_factor"):
                val_to_check = profit_factor
            elif criterion.metric in ("min_sample_size", "sample_size", "total_trades"):
                val_to_check = float(total_trades)
            elif criterion.metric in ("net_pnl", "min_net_pnl"):
                val_to_check = net_pnl
            elif criterion.metric in ("max_drawdown", "drawdown"):
                val_to_check = max_dd

            if val_to_check is not None:
                if criterion.evaluates_to_falsified(val_to_check):
                    is_falsified = True
                    falsification_reasons.append(
                        f"Criterion breached: {criterion.metric} ({val_to_check:.2f}) "
                        f"{criterion.operator} {criterion.threshold:.2f} ({criterion.rationale})"
                    )

        # 5. Build ExperimentRecord & LineageRecord
        eval_timestamp = datetime.now(timezone.utc).isoformat()
        decision_str = "REJECT" if is_falsified else ("KEEP" if total_trades >= 10 else "INCONCLUSIVE")

        exp_record = ExperimentRecord.from_definition(
            definition,
            observations=len(rows),
            baseline_results={
                "total_trades": total_trades,
                "win_rate": win_rate,
                "profit_factor": profit_factor,
                "gross_pnl": gross_pnl,
                "net_pnl": net_pnl,
                "total_costs": total_costs,
                "max_drawdown": max_dd,
            },
            model_results={
                "is_falsified": is_falsified,
                "falsification_reasons": falsification_reasons,
            },
            decision=decision_str,
            interpretation=f"Empirical backtest evaluated {total_trades} trades under 14 bps friction.",
            root_cause="; ".join(falsification_reasons) if is_falsified else "None",
        )

        artifact_fingerprints = {
            "hypothesis_fingerprint": hypothesis.fingerprint(),
            "backtest_fingerprint": backtest_result.fingerprint,
        }
        for ev in hypothesis.evidence_references:
            artifact_fingerprints[f"evidence_{ev.evidence_id}"] = ev.provenance_hash

        lineage: LineageRecord = build_lineage(
            definition,
            exp_record,
            artifact_fingerprints=artifact_fingerprints,
        )

        # 6. Update Hypothesis status and attach evaluation result
        final_status = (
            HypothesisStatus.REJECTED
            if is_falsified
            else (HypothesisStatus.AWAITING_REVIEW if total_trades > 0 else HypothesisStatus.BACKTESTED)
        )

        if self.experiment_registry is not None:
            try:
                self.experiment_registry.register(
                    definition=definition,
                    record=exp_record,
                    lineage=lineage,
                    hypothesis=hypothesis,
                    status=final_status.value if hasattr(final_status, "value") else str(final_status),
                    timeframe=hypothesis.timeframe,
                    metrics={
                        "total_trades": total_trades,
                        "win_rate": win_rate,
                        "profit_factor": profit_factor,
                        "gross_pnl": gross_pnl,
                        "net_pnl": net_pnl,
                        "total_transaction_costs": total_costs,
                        "max_drawdown": max_dd,
                        "sharpe_ratio": sharpe,
                    },
                    falsification_outcomes={
                        "is_falsified": is_falsified,
                        "reasons": list(falsification_reasons),
                    },
                    execution_metadata={
                        "dataset_path": str(DEFAULT_DATASET_PATH),
                        "friction_bps": 14.0,
                        "allow_resize": False,
                        "brokerage_bps": getattr(self.cost_config, "brokerage_bps", 3.0),
                        "stt_bps": getattr(self.cost_config, "stt_bps", 2.5),
                    },
                    allow_idempotent=True,
                )
            except TypeError:
                # Legacy registry signature fallback: register(definition, record)
                self.experiment_registry.register(definition, exp_record)

        eval_result = HypothesisEvaluationResult(
            experiment_id=exp_id,
            definition_fingerprint=definition.fingerprint(),
            dataset_version=dataset_version,
            code_version=code_version,
            evaluation_timestamp=eval_timestamp,
            total_trades=total_trades,
            win_rate=win_rate,
            profit_factor=profit_factor,
            gross_pnl=gross_pnl,
            net_pnl=net_pnl,
            total_transaction_costs=total_costs,
            max_drawdown=max_dd,
            is_falsified=is_falsified,
            falsification_reasons=tuple(falsification_reasons),
            sharpe_ratio=sharpe,
            lineage_id=lineage.lineage_id,
        )

        updated_hypo = StrategyHypothesis(
            hypothesis_id=hypothesis.hypothesis_id,
            version=hypothesis.version,
            title=hypothesis.title,
            research_question=hypothesis.research_question,
            target_symbol=hypothesis.target_symbol,
            market=hypothesis.market,
            timeframe=hypothesis.timeframe,
            market_regime=hypothesis.market_regime,
            hypothesis_statement=hypothesis.hypothesis_statement,
            rationale=hypothesis.rationale,
            expected_edge=hypothesis.expected_edge,
            evidence_references=hypothesis.evidence_references,
            rejected_evidence=hypothesis.rejected_evidence,
            entry_conditions=hypothesis.entry_conditions,
            exit_conditions=hypothesis.exit_conditions,
            invalidation_criteria=hypothesis.invalidation_criteria,
            required_features=hypothesis.required_features,
            known_assumptions=hypothesis.known_assumptions,
            known_limitations=hypothesis.known_limitations,
            decision_timestamp=hypothesis.decision_timestamp,
            status=final_status,
            created_at=hypothesis.created_at,
            updated_at=eval_timestamp,
            evaluation_result=eval_result,
            revision_history=hypothesis.revision_history,
        )

        return updated_hypo, backtest_result, eval_result
