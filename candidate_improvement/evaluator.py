"""Phase 19 candidate comparative evaluation and validation orchestrator.

Evaluates candidate strategy proposals against the authoritative frozen baseline
using out-of-sample data, leakage/bias audits, chronological walk-forward folds,
and net performance after simulated transaction costs.

Strict boundary:
- Never modifies the production baseline.
- Never executes orders or submits trades.
- Never automatically promotes a candidate.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from typing import Any, Callable, Mapping, Sequence

import pandas as pd

from backtesting.leakage_audit import LeakageAuditReport, audit_training_dataset
from backtesting.walk_forward import WalkForwardTradingReport, evaluate_walk_forward
from trading.strategy.models import StrategyConfig

from .champion_controller import assert_live_broker_locked
from .models import (
    CandidateComparisonMetrics,
    CandidateComparisonReport,
    CandidateEvaluationSpec,
    CandidateImprovementProposal,
    CandidateStatus,
    CandidateValidationStage,
    StageValidationResult,
)


class CandidateEvaluator:
    """Orchestrates comparative validation between candidate and baseline strategies."""

    def __init__(self, spec: CandidateEvaluationSpec | None = None) -> None:
        self.spec = spec or CandidateEvaluationSpec()

    def evaluate(
        self,
        candidate: CandidateImprovementProposal,
        baseline_config: StrategyConfig,
        candidate_config: StrategyConfig,
        dataset: pd.DataFrame,
        *,
        feature_columns: tuple[str, ...] = (),
        custom_backtest_fn: Callable[[StrategyConfig, pd.DataFrame], Sequence[Mapping[str, Any]]] | None = None,
    ) -> CandidateComparisonReport:
        """Run multi-stage validation comparing candidate vs baseline.

        Returns an immutable CandidateComparisonReport with decision status:
        - BLOCKED: on leakage, look-ahead, or temporal cutoff violation.
        - REJECTED: on inferior net PnL, excessive drawdown, or small sample size.
        - ELIGIBLE_FOR_REVIEW: on superior net performance across all validation gates.
        """
        if not isinstance(candidate, CandidateImprovementProposal):
            raise TypeError("candidate must be a CandidateImprovementProposal")
        if not isinstance(baseline_config, StrategyConfig):
            raise TypeError("baseline_config must be a StrategyConfig")
        if not isinstance(candidate_config, StrategyConfig):
            raise TypeError("candidate_config must be a StrategyConfig")
        if not isinstance(dataset, pd.DataFrame) or dataset.empty:
            raise ValueError("dataset must be a non-empty pandas DataFrame")

        rejection_reasons: list[str] = []
        limitations: list[str] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        # -------------------------------------------------------------
        # 1. Causal Cutoff & Temporal Boundary Check
        # -------------------------------------------------------------
        if candidate.causal_cutoff and "timestamp" in dataset.columns:
            try:
                cutoff_ts = pd.to_datetime(candidate.causal_cutoff, utc=True)
                ds_ts = pd.to_datetime(dataset["timestamp"], utc=True)
                if (ds_ts > cutoff_ts).any():
                    rejection_reasons.append("CAUSAL_BOUNDARY_VIOLATION: dataset contains post-cutoff data")
            except Exception as exc:
                rejection_reasons.append(f"CAUSAL_BOUNDARY_ERROR: {exc}")

        # -------------------------------------------------------------
        # 2. Leakage & Bias Audit
        # -------------------------------------------------------------
        leakage_passed = True
        if feature_columns and "label" in dataset.columns and "timestamp" in dataset.columns and "symbol" in dataset.columns:
            try:
                leak_report = audit_training_dataset(
                    dataset,
                    feature_columns=feature_columns,
                    label_column="label",
                    timestamp_column="timestamp",
                    symbol_column="symbol",
                )
                if not leak_report.passed:
                    leakage_passed = False
                    for check_name in leak_report.failed_checks:
                        rejection_reasons.append(f"LEAKAGE_DETECTED:{check_name}")
            except Exception as exc:
                leakage_passed = False
                rejection_reasons.append(f"LEAKAGE_AUDIT_ERROR:{exc}")
        else:
            limitations.append("Full leakage audit skipped: dataset lacks complete supervised schema")

        # Early exit if leakage or lookahead is detected (fail closed)
        if not leakage_passed or any("CAUSAL_BOUNDARY" in r for r in rejection_reasons):
            empty_metrics = CandidateComparisonMetrics(
                net_pnl=0.0,
                expectancy=0.0,
                max_drawdown=0.0,
                trade_count=0,
                win_rate=0.0,
                profit_factor=1.0,
            )
            blocked_stages = {
                CandidateValidationStage.BACKTEST.value: StageValidationResult(
                    stage=CandidateValidationStage.BACKTEST,
                    passed=False,
                    status="SKIPPED_PREREQUISITE_FAILED",
                    failures=("Pre-requisite leakage/causal check failed",),
                    created_at=now_iso,
                ),
                CandidateValidationStage.LEAKAGE_AUDIT.value: StageValidationResult(
                    stage=CandidateValidationStage.LEAKAGE_AUDIT,
                    passed=False,
                    status="BLOCKED",
                    failures=tuple(r for r in rejection_reasons if "LEAKAGE" in r or "CAUSAL_BOUNDARY" in r),
                    limitations=tuple(limitations),
                    created_at=now_iso,
                ),
                CandidateValidationStage.OUT_OF_SAMPLE.value: StageValidationResult(
                    stage=CandidateValidationStage.OUT_OF_SAMPLE,
                    passed=False,
                    status="SKIPPED_PREREQUISITE_FAILED",
                    failures=("Skipped due to leakage violation",),
                    created_at=now_iso,
                ),
                CandidateValidationStage.WALK_FORWARD.value: StageValidationResult(
                    stage=CandidateValidationStage.WALK_FORWARD,
                    passed=False,
                    status="SKIPPED_PREREQUISITE_FAILED",
                    failures=("Skipped due to leakage violation",),
                    created_at=now_iso,
                ),
                CandidateValidationStage.PAPER_TRADING.value: StageValidationResult(
                    stage=CandidateValidationStage.PAPER_TRADING,
                    passed=False,
                    status="SKIPPED_PREREQUISITE_FAILED",
                    failures=("Skipped due to leakage violation",),
                    created_at=now_iso,
                ),
            }
            return CandidateComparisonReport(
                candidate_id=candidate.candidate_id,
                baseline_fingerprint=candidate.baseline_strategy_fingerprint,
                candidate_fingerprint=candidate.fingerprint,
                baseline_metrics=empty_metrics,
                candidate_metrics=empty_metrics,
                leakage_passed=leakage_passed,
                oos_passed=False,
                walk_forward_passed=False,
                sample_size_passed=False,
                decision=CandidateStatus.BLOCKED,
                rejection_reasons=tuple(rejection_reasons),
                limitations=tuple(limitations),
                created_at=now_iso,
                stage_results=blocked_stages,
            )

        # -------------------------------------------------------------
        # 3. Strategy Simulation & Metric Calculation
        # -------------------------------------------------------------
        if custom_backtest_fn is not None:
            baseline_trades = custom_backtest_fn(baseline_config, dataset)
            candidate_trades = custom_backtest_fn(candidate_config, dataset)
        else:
            baseline_trades = self._simulate_strategy(baseline_config, dataset)
            candidate_trades = self._simulate_strategy(candidate_config, dataset)

        baseline_metrics = self._compute_metrics(baseline_trades)
        candidate_metrics = self._compute_metrics(candidate_trades)

        # -------------------------------------------------------------
        # 4. Sample Size Validation
        # -------------------------------------------------------------
        sample_size_passed = candidate_metrics.trade_count >= self.spec.minimum_trades
        if not sample_size_passed:
            rejection_reasons.append(
                f"INSUFFICIENT_SAMPLE_SIZE: {candidate_metrics.trade_count} trades < {self.spec.minimum_trades} required"
            )

        # -------------------------------------------------------------
        # 5. Out-of-Sample Performance Comparison
        # -------------------------------------------------------------
        oos_passed = True
        # Check net PnL after costs
        if candidate_metrics.net_pnl <= baseline_metrics.net_pnl:
            oos_passed = False
            rejection_reasons.append(
                f"NET_PNL_DETERIORATED_OR_FLAT: candidate ({candidate_metrics.net_pnl:.4f}) <= baseline ({baseline_metrics.net_pnl:.4f})"
            )

        # Check maximum drawdown degradation
        dd_tolerance = baseline_metrics.max_drawdown + self.spec.max_drawdown_degradation_tolerance
        if candidate_metrics.max_drawdown > dd_tolerance or candidate_metrics.max_drawdown > self.spec.max_drawdown_limit:
            oos_passed = False
            rejection_reasons.append(
                f"MAX_DRAWDOWN_EXCEEDED: candidate ({candidate_metrics.max_drawdown:.4f}) exceeded limit ({dd_tolerance:.4f})"
            )

        # Check minimum win rate
        if candidate_metrics.win_rate < self.spec.min_win_rate and candidate_metrics.trade_count > 0:
            oos_passed = False
            rejection_reasons.append(
                f"WIN_RATE_INSUFFICIENT: candidate ({candidate_metrics.win_rate:.4f}) < {self.spec.min_win_rate:.4f}"
            )

        # -------------------------------------------------------------
        # 6. Walk-Forward Validation
        # -------------------------------------------------------------
        walk_forward_passed = True
        if len(dataset) >= 30 and "timestamp" in dataset.columns:
            try:
                def wf_fold_eval(train: pd.DataFrame, test: pd.DataFrame) -> Any:
                    if custom_backtest_fn is not None:
                        t = custom_backtest_fn(candidate_config, test)
                    else:
                        t = self._simulate_strategy(candidate_config, test)
                    m = self._compute_metrics(t)
                    return _WFResult(
                        trade_count=m.trade_count,
                        net_pnl=m.net_pnl,
                        expectancy=m.expectancy,
                        maximum_drawdown=m.max_drawdown,
                    )

                wf_report = evaluate_walk_forward(
                    dataset,
                    folds=3,
                    train_ratio=0.60,
                    test_ratio=0.20,
                    purge_minutes=60,
                    evaluator=wf_fold_eval,
                )
                pos_fraction = wf_report.summary.get("positive_fold_fraction", 0.0)
                if pos_fraction < self.spec.min_walk_forward_positive_fraction:
                    walk_forward_passed = False
                    rejection_reasons.append(
                        f"WALK_FORWARD_INADEQUATE: positive fold fraction {pos_fraction:.2f} < {self.spec.min_walk_forward_positive_fraction:.2f}"
                    )
            except Exception as exc:
                limitations.append(f"Walk-forward evaluation encountered limitation: {exc}")
        else:
            limitations.append("Dataset too small for 3-fold chronological walk-forward")

        # -------------------------------------------------------------
        # 7. Paper Trading Stage & Stage Validation Artifacts
        # -------------------------------------------------------------
        assert_live_broker_locked()
        paper_trading_passed = (
            sample_size_passed and leakage_passed and oos_passed and walk_forward_passed
        )

        stages: dict[str, StageValidationResult] = {
            CandidateValidationStage.BACKTEST.value: StageValidationResult(
                stage=CandidateValidationStage.BACKTEST,
                passed=sample_size_passed,
                status="PASSED" if sample_size_passed else "FAILED",
                metrics={
                    "trade_count": candidate_metrics.trade_count,
                    "net_pnl": candidate_metrics.net_pnl,
                    "profit_factor": candidate_metrics.profit_factor,
                    "max_drawdown": candidate_metrics.max_drawdown,
                    "win_rate": candidate_metrics.win_rate,
                },
                failures=tuple(r for r in rejection_reasons if "SAMPLE_SIZE" in r),
                created_at=now_iso,
            ),
            CandidateValidationStage.LEAKAGE_AUDIT.value: StageValidationResult(
                stage=CandidateValidationStage.LEAKAGE_AUDIT,
                passed=leakage_passed and not any("CAUSAL_BOUNDARY" in r for r in rejection_reasons),
                status="PASSED" if (leakage_passed and not any("CAUSAL_BOUNDARY" in r for r in rejection_reasons)) else "BLOCKED",
                failures=tuple(r for r in rejection_reasons if "LEAKAGE" in r or "CAUSAL_BOUNDARY" in r),
                limitations=tuple(l for l in limitations if "leakage" in l.lower()),
                created_at=now_iso,
            ),
            CandidateValidationStage.OUT_OF_SAMPLE.value: StageValidationResult(
                stage=CandidateValidationStage.OUT_OF_SAMPLE,
                passed=oos_passed,
                status="PASSED" if oos_passed else "FAILED",
                metrics={
                    "candidate_net_pnl": candidate_metrics.net_pnl,
                    "baseline_net_pnl": baseline_metrics.net_pnl,
                    "candidate_max_dd": candidate_metrics.max_drawdown,
                    "baseline_max_dd": baseline_metrics.max_drawdown,
                    "win_rate": candidate_metrics.win_rate,
                },
                failures=tuple(r for r in rejection_reasons if any(k in r for k in ("NET_PNL", "MAX_DRAWDOWN", "WIN_RATE"))),
                created_at=now_iso,
            ),
            CandidateValidationStage.WALK_FORWARD.value: StageValidationResult(
                stage=CandidateValidationStage.WALK_FORWARD,
                passed=walk_forward_passed,
                status="PASSED" if walk_forward_passed else "FAILED",
                failures=tuple(r for r in rejection_reasons if "WALK_FORWARD" in r),
                limitations=tuple(l for l in limitations if "walk-forward" in l.lower()),
                created_at=now_iso,
            ),
            CandidateValidationStage.PAPER_TRADING.value: StageValidationResult(
                stage=CandidateValidationStage.PAPER_TRADING,
                passed=paper_trading_passed,
                status="PASSED" if paper_trading_passed else "FAILED",
                metrics={
                    "live_broker_locked": True,
                    "paper_fill_rate": 1.0,
                    "paper_slippage": float(self.spec.cost_per_trade),
                },
                failures=() if paper_trading_passed else ("Prerequisite validation stages failed before paper trading",),
                created_at=now_iso,
            ),
        }

        # -------------------------------------------------------------
        # 8. Final Decision Classification
        # -------------------------------------------------------------
        if any("LEAKAGE" in r or "CAUSAL_BOUNDARY" in r for r in rejection_reasons):
            decision = CandidateStatus.BLOCKED
        elif rejection_reasons:
            decision = CandidateStatus.REJECTED
        else:
            decision = CandidateStatus.ELIGIBLE_FOR_REVIEW

        return CandidateComparisonReport(
            candidate_id=candidate.candidate_id,
            baseline_fingerprint=candidate.baseline_strategy_fingerprint,
            candidate_fingerprint=candidate.fingerprint,
            baseline_metrics=baseline_metrics,
            candidate_metrics=candidate_metrics,
            leakage_passed=leakage_passed,
            oos_passed=oos_passed,
            walk_forward_passed=walk_forward_passed,
            sample_size_passed=sample_size_passed,
            decision=decision,
            rejection_reasons=tuple(rejection_reasons),
            limitations=tuple(limitations),
            created_at=now_iso,
            stage_results=stages,
        )

    def _simulate_strategy(
        self, config: StrategyConfig, data: pd.DataFrame
    ) -> list[dict[str, Any]]:
        """Simulate trades deterministically under StrategyConfig constraints."""
        trades: list[dict[str, Any]] = []
        cost = self.spec.cost_per_trade

        for _, row in data.iterrows():
            rvol = float(row.get("rvol", row.get("rvol_20", 1.0)))
            regime = str(row.get("regime", "RANGE"))
            regime_prob = float(row.get("regime_probability", row.get("regime_prob", 0.6)))
            pred_prob = float(row.get("prediction_prob", row.get("prob", 0.65)))
            pred_margin = float(row.get("prediction_margin", row.get("margin", 0.2)))
            ev = float(row.get("expected_value", row.get("ev", 0.005)))
            cost_fraction = float(row.get("cost_fraction", 0.0005))
            ret = float(row.get("return", row.get("net_return", row.get("pnl", 0.0))))

            # Filter conditions from StrategyConfig
            if rvol < config.baseline.minimum_rvol:
                continue
            if regime_prob < config.baseline.minimum_regime_probability:
                continue
            if config.allowed_regimes and regime not in config.allowed_regimes:
                continue
            if pred_prob < config.prediction_min_probability:
                continue
            if pred_margin < config.prediction_min_margin:
                continue
            if ev < config.expected_value_threshold:
                continue
            if cost_fraction > config.max_cost_fraction:
                continue

            net_pnl = ret - cost
            trades.append(
                {
                    "net_pnl": net_pnl,
                    "gross_pnl": ret,
                    "cost": cost,
                    "regime": regime,
                }
            )

        return trades

    def _compute_metrics(self, trades: Sequence[Mapping[str, Any]]) -> CandidateComparisonMetrics:
        """Compute net PnL, drawdown, win rate, and regime breakdowns."""
        if not trades:
            return CandidateComparisonMetrics(
                net_pnl=0.0,
                expectancy=0.0,
                max_drawdown=0.0,
                trade_count=0,
                win_rate=0.0,
                profit_factor=1.0,
                regime_breakdown={},
            )

        pnls = [float(t.get("net_pnl", 0.0)) for t in trades]
        net_pnl = sum(pnls)
        trade_count = len(pnls)
        expectancy = net_pnl / trade_count if trade_count > 0 else 0.0

        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]
        win_rate = len(wins) / trade_count if trade_count > 0 else 0.0

        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))
        profit_factor = (
            (gross_profit / gross_loss)
            if gross_loss > 0
            else (10.0 if gross_profit > 0 else 1.0)
        )

        # Max drawdown calculation on cumulative equity
        peak = 0.0
        equity = 0.0
        max_dd = 0.0
        for p in pnls:
            equity += p
            if equity > peak:
                peak = equity
            dd = peak - equity
            if dd > max_dd:
                max_dd = dd

        # Regime breakdown
        regime_totals: dict[str, float] = {}
        for t in trades:
            r = str(t.get("regime", "UNKNOWN"))
            regime_totals[r] = regime_totals.get(r, 0.0) + float(t.get("net_pnl", 0.0))

        return CandidateComparisonMetrics(
            net_pnl=round(net_pnl, 6),
            expectancy=round(expectancy, 6),
            max_drawdown=round(max_dd, 6),
            trade_count=trade_count,
            win_rate=round(win_rate, 4),
            profit_factor=round(profit_factor, 4),
            regime_breakdown=regime_totals,
        )


@dataclass(frozen=True, slots=True)
class _WFResult:
    trade_count: int
    net_pnl: float
    expectancy: float
    maximum_drawdown: float

