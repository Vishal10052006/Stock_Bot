"""Comprehensive Test Suite for Phase 4.4: Deflated Sharpe Ratio (DSR) & False Discovery Rate (FDR) Multiple Testing Defense Engine.

Verifies:
1. Module A: Experiment Trial-History Collection, Full Accounting, and Duplicate Detection
2. Module B: Pre-declared Multiple-Testing Family Construction & Lineage
3. Module C: Return Series Validation, Moment Computation, and Autocorrelation Adjustments
4. Module D: Probabilistic Sharpe Ratio (PSR) Closed-Form Implementation & Non-Normal Moments
5. Module E: Deflated Sharpe Ratio (DSR), Extreme Value Bounds, and Trial Scaling Sensitivity
6. Module F: Strategy Return Correlation Matrix & Frobenius Effective Independent Trials
7. Module G: False Discovery Rate (FDR) Control: Benjamini-Hochberg and Benjamini-Yekutieli
8. Module H: Unified Statistical Assessment Engine & Authoritative Verdicts
9. Module I: Atomic Persistence, Deduplication, and Store Corruption Recovery
10. Module J: Read-Only Desktop HTTP Observability Endpoints
11. Non-Negotiable Quantitative Safety Invariants (Partition 4 sealed, live broker locked, risk frozen)
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import tempfile
import threading
import time
from typing import Any
import urllib.error
import urllib.request

import numpy as np
import pytest

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_END,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
)
from desktop.server import create_desktop_server
from research.hypothesis.correlation import (
    CorrelationMatrixReport,
    StrategyReturnCorrelation,
)
from research.hypothesis.dsr import (
    DeflatedSharpeRatio,
    DSRResult,
    ProbabilisticSharpeRatio,
    PSRResult,
)
from research.hypothesis.experiment_models import (
    AggregateExperimentMetrics,
    CriterionEvaluation,
    ExperimentExecutionRecord,
    ExperimentSpecification,
    ExperimentVerdict,
    FalsificationMetricStatus,
    FoldMetricResult,
    WalkForwardFoldSpec,
    compute_result_fingerprint,
)
from research.hypothesis.experiment_store import ExperimentStore
from research.hypothesis.fdr import (
    FDREngine,
    FDRFamilyReport,
    FDRTrialResult,
)
from research.hypothesis.return_series import (
    ReturnMoments,
    ReturnObservationType,
    ReturnSeriesValidationReport,
    ReturnSeriesValidator,
)
from research.hypothesis.statistical_assessment import (
    StatisticalAssessmentEngine,
    StatisticalAssessmentRecord,
    StatisticalAssessmentStore,
    StatisticalVerdict,
)
from research.hypothesis.trial_history import (
    MultipleTestingFamily,
    MultipleTestingFamilyBuilder,
    StrategyTrialRecord,
    TrialExecutionStatus,
    TrialHistoryCollector,
)
from trading.risk.engine import RiskConfig


# =============================================================================
# Helper Fixtures & Builders
# =============================================================================

def _make_dummy_experiment(
    exp_id: str,
    hypo_id: str = "HYPO-RELIANCE-01",
    symbol: str = "RELIANCE",
    sharpe: float = 1.5,
    total_trades: int = 50,
    net_pnl: float = 15000.0,
    verdict: ExperimentVerdict = ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
    fold_count: int = 5,
) -> ExperimentExecutionRecord:
    """Create a mock ExperimentExecutionRecord for testing."""
    now_iso = "2026-08-15T09:15:00+00:00"
    spec = ExperimentSpecification(
        experiment_id=exp_id,
        hypothesis_id=hypo_id,
        hypothesis_version="1.0.0",
        hypothesis_fingerprint="a" * 64,
        experiment_version="1.0.0",
        symbol_universe=(symbol,),
        timeframe="5m",
        feature_requirements=(),
        entry_conditions=(),
        exit_conditions=(),
        cost_model_version="COST_v1_14bps",
        execution_assumptions={"market_regime": "TRENDING"},
        partition_policy="PURGED_EXPANDING_WALK_FORWARD",
        walk_forward_policy={"folds": fold_count},
        purge_policy="PURGED_48H_MINIMUM",
        embargo_policy="EMBARGO_NONE",
        evaluation_metrics=("sharpe_ratio", "net_pnl"),
        falsification_criteria=(),
        dataset_fingerprint="data_" + "b" * 60,
        random_seed=42,
        created_at=now_iso,
    )
    spec_fp = spec.specification_fingerprint()

    folds: list[WalkForwardFoldSpec] = []
    fold_results: list[FoldMetricResult] = []
    trades_per_fold = total_trades // fold_count
    wins_per_fold = int(0.55 * trades_per_fold)
    losses_per_fold = max(0, trades_per_fold - wins_per_fold)

    for f_idx in range(1, fold_count + 1):
        fold_spec = WalkForwardFoldSpec(
            fold_id=f_idx,
            training_start="2026-01-01T09:15:00+00:00",
            training_end="2026-01-20T15:30:00+00:00",
            purge_start="2026-01-20T15:30:00+00:00",
            purge_end="2026-01-22T15:30:00+00:00",
            evaluation_start="2026-01-23T09:15:00+00:00",
            evaluation_end="2026-01-30T15:30:00+00:00",
            training_observation_count=100,
            evaluation_observation_count=50,
            purged_observation_count=10,
            feature_cutoff="2026-01-20T15:30:00+00:00",
            label_cutoff="2026-01-20T15:30:00+00:00",
            fold_fingerprint=f"fold_{f_idx}_fp",
        )
        folds.append(fold_spec)
        fold_res = FoldMetricResult(
            fold_id=f_idx,
            trade_count=trades_per_fold,
            winning_trades=wins_per_fold,
            losing_trades=losses_per_fold,
            gross_pnl=25000.0 / fold_count,
            net_pnl=net_pnl / fold_count,
            win_rate=0.55,
            profit_factor=1.8,
            expectancy=net_pnl / max(1, total_trades),
            max_drawdown=0.08,
            total_fees=30.0,
            total_slippage=50.0,
            turnover=50_000.0,
            holding_minutes_avg=25.0,
        )
        fold_results.append(fold_res)

    total_wins = int(0.55 * total_trades)
    total_losses = max(0, total_trades - total_wins)
    agg = AggregateExperimentMetrics(
        total_trades=total_trades,
        winning_trades=total_wins,
        losing_trades=total_losses,
        gross_pnl=25000.0,
        net_pnl=net_pnl,
        net_return_pct=0.15,
        win_rate=0.55,
        profit_factor=1.8,
        expectancy=net_pnl / max(1, total_trades),
        average_win=350.0,
        average_loss=-150.0,
        max_drawdown=0.08,
        drawdown_duration_bars=5,
        sharpe_ratio=sharpe,
        sortino_ratio=2.1,
        total_transaction_costs=1500.0,
        cost_drag_ratio=0.10,
        turnover=500_000.0,
        positive_fold_ratio=1.0,
        fold_pnl_dispersion=50.0,
        best_fold_net_pnl=net_pnl / fold_count,
        worst_fold_net_pnl=net_pnl / fold_count,
    )
    result_fp = compute_result_fingerprint(
        specification_fingerprint=spec_fp,
        dataset_fingerprint="data_" + "b" * 60,
        fold_fingerprints=[f.fold_fingerprint for f in folds],
        aggregate_metrics=agg,
        verdict=verdict,
    )

    return ExperimentExecutionRecord(
        experiment_id=exp_id,
        specification=spec,
        verdict=verdict,
        folds=tuple(folds),
        fold_results=tuple(fold_results),
        aggregate_metrics=agg,
        falsification_evaluations=(),
        dataset_fingerprint="data_" + "b" * 60,
        specification_fingerprint=spec_fp,
        executed_at=now_iso,
        execution_duration_seconds=1.25,
        result_fingerprint=result_fp,
    )


# =============================================================================
# 1. Module A: Trial History Collection & Duplicate Accounting
# =============================================================================

class TestTrialHistoryCollection:
    def test_trial_record_from_experiment(self):
        exp = _make_dummy_experiment(
            exp_id="EXP-REL-01",
            hypo_id="HYPO-REL-01",
            symbol="RELIANCE",
            sharpe=1.65,
            total_trades=42,
            net_pnl=12500.0,
        )
        rec = StrategyTrialRecord.from_experiment_record(exp)
        assert rec.trial_id == "TRIAL-EXP-REL-01"
        assert rec.hypothesis_id == "HYPO-REL-01"
        assert rec.symbol_universe == ("RELIANCE",)
        assert rec.timeframe == "5m"
        assert rec.sharpe_ratio == 1.65
        assert rec.trade_count == 42
        assert rec.net_pnl == 12500.0
        assert rec.execution_status == TrialExecutionStatus.EXECUTED_VALID
        assert len(rec.trial_fingerprint) == 64

    def test_trial_execution_status_mapping(self):
        exp_falsified = _make_dummy_experiment("EXP-F", verdict=ExperimentVerdict.HYPOTHESIS_FALSIFIED)
        rec_falsified = StrategyTrialRecord.from_experiment_record(exp_falsified)
        assert rec_falsified.execution_status == TrialExecutionStatus.FALSIFIED

        exp_insuf = _make_dummy_experiment("EXP-I", verdict=ExperimentVerdict.INSUFFICIENT_EVIDENCE)
        rec_insuf = StrategyTrialRecord.from_experiment_record(exp_insuf)
        assert rec_insuf.execution_status == TrialExecutionStatus.INSUFFICIENT_DATA

        exp_inv = _make_dummy_experiment("EXP-INV", verdict=ExperimentVerdict.EXPERIMENT_INVALID)
        rec_inv = StrategyTrialRecord.from_experiment_record(exp_inv)
        assert rec_inv.execution_status == TrialExecutionStatus.EXECUTED_INVALID

    def test_trial_history_collector_preserves_all_outcomes_and_detects_duplicates(self, tmp_path):
        store_path = tmp_path / "exp_store.jsonl"
        store = ExperimentStore(store_path)

        exp1 = _make_dummy_experiment("EXP-01", hypo_id="HYPO-A", sharpe=1.2, total_trades=30)
        exp2 = _make_dummy_experiment("EXP-02", hypo_id="HYPO-B", sharpe=-0.5, total_trades=20, verdict=ExperimentVerdict.HYPOTHESIS_FALSIFIED)
        exp3 = _make_dummy_experiment("EXP-03", hypo_id="HYPO-C", sharpe=0.0, total_trades=0, verdict=ExperimentVerdict.INSUFFICIENT_EVIDENCE)
        exp4 = ExperimentExecutionRecord(
            experiment_id="EXP-04",
            specification=exp1.specification,
            verdict=exp1.verdict,
            folds=exp1.folds,
            fold_results=exp1.fold_results,
            aggregate_metrics=exp1.aggregate_metrics,
            falsification_evaluations=exp1.falsification_evaluations,
            dataset_fingerprint=exp1.dataset_fingerprint,
            specification_fingerprint=exp1.specification_fingerprint,
            executed_at=exp1.executed_at,
            execution_duration_seconds=exp1.execution_duration_seconds,
            result_fingerprint=exp1.result_fingerprint,
        )

        store.save(exp1)
        store.save(exp2)
        store.save(exp3)
        store.save(exp4)

        collector = TrialHistoryCollector(experiment_store=store)
        trials = collector.collect_all_trials()

        assert len(trials) == 4
        statuses = {t.trial_id: t.execution_status for t in trials}
        assert statuses["TRIAL-EXP-01"] == TrialExecutionStatus.EXECUTED_VALID
        assert statuses["TRIAL-EXP-02"] == TrialExecutionStatus.FALSIFIED
        assert statuses["TRIAL-EXP-03"] == TrialExecutionStatus.INSUFFICIENT_DATA
        assert statuses["TRIAL-EXP-04"] == TrialExecutionStatus.DUPLICATE_CONFIGURATION


# =============================================================================
# 2. Module B: Multiple-Testing Family Construction & Lineage
# =============================================================================

class TestMultipleTestingFamily:
    def test_family_builder_predeclared(self, tmp_path):
        store_path = tmp_path / "exp_store.jsonl"
        store = ExperimentStore(store_path)

        exp1 = _make_dummy_experiment("EXP-REL-1", symbol="RELIANCE", sharpe=1.4)
        exp2 = _make_dummy_experiment("EXP-REL-2", symbol="RELIANCE", sharpe=0.8)
        exp3 = _make_dummy_experiment("EXP-TCS-1", symbol="TCS", sharpe=2.1)

        store.save(exp1)
        store.save(exp2)
        store.save(exp3)

        collector = TrialHistoryCollector(experiment_store=store)
        rel_trials = collector.get_trials_by_symbol("RELIANCE")
        assert len(rel_trials) == 2

        family = MultipleTestingFamilyBuilder.build_family(
            family_id="FAMILY-RELIANCE-5M",
            name="Reliance 5-Minute Intraday Trend Family",
            trials=rel_trials,
            inclusion_criteria={"symbol": "RELIANCE", "timeframe": "5m"},
        )

        assert family.family_id == "FAMILY-RELIANCE-5M"
        assert family.total_trials == 2
        assert set(family.trial_ids) == {"TRIAL-EXP-REL-1", "TRIAL-EXP-REL-2"}
        assert len(family.family_fingerprint) == 64

        d = family.to_dict()
        assert d["family_id"] == "FAMILY-RELIANCE-5M"
        assert d["total_trials"] == 2
        assert "family_fingerprint" in d


# =============================================================================
# 3. Module C: Return Series Validation and Moments
# =============================================================================

class TestReturnSeriesValidationAndMoments:
    def test_valid_gaussian_returns(self):
        np.random.seed(42)
        returns = np.random.normal(loc=0.001, scale=0.02, size=100).tolist()
        report = ReturnSeriesValidator.validate(
            returns,
            observation_type=ReturnObservationType.PERIODIC_BAR_RETURN,
        )

        assert report.is_valid is True
        assert report.moments is not None
        assert report.sample_size == 100
        assert math.isclose(report.moments.mean, np.mean(returns), abs_tol=1e-5)
        assert math.isclose(report.moments.variance, np.var(returns, ddof=1), abs_tol=1e-5)
        assert math.isclose(report.moments.std_dev, np.std(returns, ddof=1), abs_tol=1e-5)
        assert 2.0 < report.moments.kurtosis_pearson < 4.0
        assert math.isclose(report.moments.kurtosis_excess, report.moments.kurtosis_pearson - 3.0, abs_tol=1e-9)

    def test_rejection_insufficient_sample_size(self):
        returns = [0.01, -0.02, 0.03, -0.01]
        report = ReturnSeriesValidator.validate(returns)
        assert report.is_valid is False
        assert any("INSUFFICIENT_SAMPLE_SIZE" in r for r in report.rejection_reasons)

    def test_rejection_zero_variance(self):
        returns = [0.01, 0.01, 0.01, 0.01, 0.01]
        report = ReturnSeriesValidator.validate(returns)
        assert report.is_valid is False
        assert any("ZERO_VARIANCE" in r for r in report.rejection_reasons)

    def test_rejection_non_finite_values(self):
        returns_nan = [0.01, -0.02, float("nan"), 0.04, 0.02]
        report = ReturnSeriesValidator.validate(returns_nan)
        assert report.is_valid is False
        assert any("NON_FINITE_RETURNS" in r for r in report.rejection_reasons)

        returns_inf = [0.01, -0.02, float("inf"), 0.04, 0.02]
        report_inf = ReturnSeriesValidator.validate(returns_inf)
        assert report_inf.is_valid is False
        assert any("NON_FINITE_RETURNS" in r for r in report_inf.rejection_reasons)

    def test_lag1_autocorrelation_and_effective_sample_size(self):
        x = np.linspace(0, 10, 50)
        returns = (np.sin(x) * 0.01 + 0.001).tolist()
        moments = ReturnSeriesValidator.compute_moments(returns)
        assert moments.autocorrelation_lag1 > 0.0
        assert moments.effective_sample_size < moments.sample_size


# =============================================================================
# 4. Module D: Probabilistic Sharpe Ratio (PSR)
# =============================================================================

class TestProbabilisticSharpeRatio:
    def test_psr_known_analytical_benchmark(self):
        psr_res = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=1.0,
            benchmark_sharpe=1.0,
            sample_size=100,
            skewness=0.0,
            kurtosis_pearson=3.0,
        )
        assert math.isclose(psr_res.psr_probability, 0.50, abs_tol=1e-5)
        assert math.isclose(psr_res.z_stat, 0.0, abs_tol=1e-5)

    def test_psr_above_benchmark_increases_confidence(self):
        psr_res = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=2.0,
            benchmark_sharpe=0.0,
            sample_size=100,
            skewness=0.0,
            kurtosis_pearson=3.0,
        )
        assert psr_res.psr_probability > 0.999
        assert psr_res.z_stat > 10.0

    def test_psr_sensitivity_to_negative_skewness(self):
        psr_symmetric = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=0.3,
            benchmark_sharpe=0.0,
            sample_size=50,
            skewness=0.0,
            kurtosis_pearson=3.0,
        )
        psr_neg_skew = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=0.3,
            benchmark_sharpe=0.0,
            sample_size=50,
            skewness=-1.5,
            kurtosis_pearson=3.0,
        )
        assert psr_neg_skew.z_stat < psr_symmetric.z_stat
        assert psr_neg_skew.psr_probability < psr_symmetric.psr_probability

    def test_psr_invalid_inputs_safety(self):
        psr_inv = ProbabilisticSharpeRatio.calculate(observed_sharpe=1.0, sample_size=1)
        assert psr_inv.validation_status.startswith("INVALID")
        assert psr_inv.is_statistically_significant is False


# =============================================================================
# 5. Module E: Deflated Sharpe Ratio (DSR) & Extreme Value Bounds
# =============================================================================

class TestDeflatedSharpeRatio:
    def test_dsr_single_trial_equals_psr_against_zero(self):
        dsr_res = DeflatedSharpeRatio.calculate(
            observed_sharpe=1.2,
            sample_size=60,
            skewness=0.0,
            kurtosis_pearson=3.0,
            raw_trials_count=1,
            effective_trials_count=1.0,
        )
        psr_ref = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=1.2,
            benchmark_sharpe=0.0,
            sample_size=60,
            skewness=0.0,
            kurtosis_pearson=3.0,
        )
        assert math.isclose(dsr_res.expected_max_sharpe, 0.0, abs_tol=1e-5)
        assert math.isclose(dsr_res.dsr_probability, psr_ref.psr_probability, abs_tol=1e-5)

    def test_dsr_multiple_trials_penalizes_significance(self):
        dsr_single = DeflatedSharpeRatio.calculate(
            observed_sharpe=0.4,
            sample_size=100,
            skewness=0.0,
            kurtosis_pearson=3.0,
            raw_trials_count=1,
            effective_trials_count=1.0,
        )
        dsr_multi = DeflatedSharpeRatio.calculate(
            observed_sharpe=0.4,
            sample_size=100,
            skewness=0.0,
            kurtosis_pearson=3.0,
            raw_trials_count=50,
            effective_trials_count=50.0,
        )
        assert dsr_multi.expected_max_sharpe > 0.20
        assert dsr_multi.dsr_probability < dsr_single.dsr_probability

    def test_dsr_sensitivity_table_generated(self):
        dsr_res = DeflatedSharpeRatio.calculate(
            observed_sharpe=1.5,
            sample_size=100,
            raw_trials_count=10,
            effective_trials_count=10.0,
        )
        assert len(dsr_res.sensitivity_table) == 5
        vals = list(dsr_res.sensitivity_table.values())
        for i in range(len(vals) - 1):
            assert vals[i] >= vals[i + 1]


# =============================================================================
# 6. Module F: Correlation Matrix & Frobenius Effective Independent Trials
# =============================================================================

class TestStrategyReturnCorrelation:
    def test_uncorrelated_strategies_frobenius_rank(self):
        np.random.seed(123)
        M = 5
        series_dict = {f"STRAT_{i}": np.random.normal(0, 1, 1000).tolist() for i in range(M)}
        report = StrategyReturnCorrelation.analyze(series_dict)

        assert report.dimension == M
        for i in range(M):
            assert math.isclose(report.pearson_matrix[i][i], 1.0, abs_tol=1e-5)
        assert math.isclose(report.effective_trials_frobenius, M, abs_tol=0.4)

    def test_perfectly_correlated_strategies_frobenius_rank(self):
        base = np.random.normal(0, 1, 100).tolist()
        series_dict = {f"STRAT_{i}": list(base) for i in range(4)}
        report = StrategyReturnCorrelation.analyze(series_dict)

        assert report.dimension == 4
        assert math.isclose(report.effective_trials_frobenius, 1.0, abs_tol=1e-4)

    def test_single_series_handling(self):
        series_dict = {"STRAT_0": [0.01, -0.02, 0.03, -0.01, 0.02]}
        report = StrategyReturnCorrelation.analyze(series_dict)
        assert report.dimension == 1
        assert report.effective_trials_frobenius == 1.0


# =============================================================================
# 7. Module G: False Discovery Rate (FDR) Control
# =============================================================================

class TestFDRControl:
    def test_fdr_bh_and_by_procedure(self):
        p_values = {
            "TRIAL-1": 0.0001,
            "TRIAL-2": 0.005,
            "TRIAL-3": 0.08,
            "TRIAL-4": 0.40,
            "TRIAL-5": 0.85,
        }
        report = FDREngine.evaluate_family(
            family_id="FAM-TEST-01",
            trial_p_values=p_values,
            target_q_value=0.05,
        )

        assert report.total_tests == 5
        assert len(report.trial_results) == 5
        assert math.isclose(report.harmonic_penalty, 1.0 + 1/2 + 1/3 + 1/4 + 1/5, abs_tol=1e-4)

        res_by_id = {r.trial_id: r for r in report.trial_results}
        assert res_by_id["TRIAL-1"].bh_rejected is True
        assert res_by_id["TRIAL-2"].bh_rejected is True
        assert res_by_id["TRIAL-4"].bh_rejected is False
        assert res_by_id["TRIAL-5"].bh_rejected is False

        sorted_q = [r.bh_q_value for r in sorted(report.trial_results, key=lambda x: x.raw_p_value)]
        for i in range(len(sorted_q) - 1):
            assert sorted_q[i] <= sorted_q[i + 1]


# =============================================================================
# 8. Module H: End-to-End Statistical Assessment & Verdicts
# =============================================================================

class TestStatisticalAssessmentEngine:
    def test_assessment_robust_verdict(self, tmp_path):
        np.random.seed(99)
        returns = np.random.normal(loc=0.008, scale=0.02, size=100).tolist()
        exp = _make_dummy_experiment("EXP-ROBUST", sharpe=2.8, total_trades=100)

        exp_store = ExperimentStore(tmp_path / "exp.jsonl")
        exp_store.save(exp)
        ass_store = StatisticalAssessmentStore(tmp_path / "ass.jsonl")

        engine = StatisticalAssessmentEngine(experiment_store=exp_store, assessment_store=ass_store)
        collector = TrialHistoryCollector(experiment_store=exp_store)
        trial = collector.get_trial_by_id("TRIAL-EXP-ROBUST")
        assert trial is not None

        family = MultipleTestingFamilyBuilder.build_family(
            family_id="FAM-ROBUST",
            name="Robust Test Family",
            trials=[trial],
        )

        assessments, corr_rep, fdr_rep = engine.assess_family(
            family,
            trial_returns_map={"TRIAL-EXP-ROBUST": returns},
        )

        assert len(assessments) == 1
        record = assessments[0]
        assert record.verdict == StatisticalVerdict.STATISTICALLY_ROBUST
        assert record.psr_result.psr_probability > 0.95
        assert record.dsr_result.dsr_probability > 0.95
        assert record.fdr_trial_result.bh_rejected is True
        assert len(record.assessment_fingerprint) == 64

    def test_assessment_multiple_testing_sensitive_verdict(self, tmp_path):
        returns = np.random.normal(loc=0.001, scale=0.02, size=30).tolist()
        exp_main = _make_dummy_experiment("EXP-MAIN", sharpe=0.7, total_trades=30)

        exp_store = ExperimentStore(tmp_path / "exp.jsonl")
        exp_store.save(exp_main)
        for i in range(1, 50):
            exp_other = _make_dummy_experiment(f"EXP-OTHER-{i}", sharpe=0.5, total_trades=20)
            exp_store.save(exp_other)

        ass_store = StatisticalAssessmentStore(tmp_path / "ass.jsonl")
        engine = StatisticalAssessmentEngine(experiment_store=exp_store, assessment_store=ass_store)
        collector = TrialHistoryCollector(experiment_store=exp_store)
        all_trials = collector.collect_all_trials()

        family = MultipleTestingFamilyBuilder.build_family(
            family_id="FAM-LARGE",
            name="Large Trial Family",
            trials=all_trials,
        )

        assessments, corr_rep, fdr_rep = engine.assess_family(
            family,
            trial_returns_map={"TRIAL-EXP-MAIN": returns},
        )

        main_rec = next(a for a in assessments if a.trial_id == "TRIAL-EXP-MAIN")
        assert main_rec.verdict in {
            StatisticalVerdict.MULTIPLE_TESTING_SENSITIVE,
            StatisticalVerdict.FDR_NOT_REJECTED,
            StatisticalVerdict.STATISTICALLY_WEAK,
        }

    def test_assessment_insufficient_data_verdict(self, tmp_path):
        returns = [0.01, -0.01, 0.02]
        exp = _make_dummy_experiment("EXP-TINY", sharpe=1.0, total_trades=3)

        exp_store = ExperimentStore(tmp_path / "exp.jsonl")
        exp_store.save(exp)
        ass_store = StatisticalAssessmentStore(tmp_path / "ass.jsonl")

        engine = StatisticalAssessmentEngine(experiment_store=exp_store, assessment_store=ass_store)
        collector = TrialHistoryCollector(experiment_store=exp_store)
        trial = collector.get_trial_by_id("TRIAL-EXP-TINY")

        family = MultipleTestingFamilyBuilder.build_family(
            family_id="FAM-TINY",
            name="Tiny Sample Family",
            trials=[trial],
        )

        assessments, _, _ = engine.assess_family(
            family,
            trial_returns_map={"TRIAL-EXP-TINY": returns},
        )
        assert assessments[0].verdict == StatisticalVerdict.INSUFFICIENT_DATA


# =============================================================================
# 9. Module I: Atomic Store Persistence & Corruption Recovery
# =============================================================================

class TestStatisticalAssessmentStore:
    def test_atomic_persistence_and_retrieval(self, tmp_path):
        store_path = tmp_path / "assessments.jsonl"
        store = StatisticalAssessmentStore(store_path)

        exp = _make_dummy_experiment("EXP-A")
        exp_store = ExperimentStore(tmp_path / "exp.jsonl")
        exp_store.save(exp)

        returns = np.random.normal(0.005, 0.02, 50).tolist()
        collector = TrialHistoryCollector(exp_store)
        trial = collector.get_trial_by_id("TRIAL-EXP-A")
        family = MultipleTestingFamilyBuilder.build_family("FAM-A", "Family A", [trial])

        engine = StatisticalAssessmentEngine(experiment_store=exp_store, assessment_store=store)
        assessments, _, _ = engine.assess_family(family, trial_returns_map={"TRIAL-EXP-A": returns})
        record = assessments[0]

        store.save(record)
        assert store.count() == 1

        fetched = store.get(record.assessment_id)
        assert fetched is not None
        assert fetched.assessment_id == record.assessment_id
        assert fetched.experiment_id == "EXP-A"

        fetched_by_exp = store.get_by_experiment_id("EXP-A")
        assert fetched_by_exp is not None
        assert fetched_by_exp.assessment_id == record.assessment_id

    def test_corruption_recovery(self, tmp_path):
        store_path = tmp_path / "corrupt.jsonl"
        store = StatisticalAssessmentStore(store_path)

        exp1 = _make_dummy_experiment("EXP-1")
        exp2 = _make_dummy_experiment("EXP-2")
        exp_store = ExperimentStore(tmp_path / "exp.jsonl")
        exp_store.save(exp1)
        exp_store.save(exp2)

        collector = TrialHistoryCollector(exp_store)
        family = MultipleTestingFamilyBuilder.build_family("FAM-RECOVERY", "Recovery Family", collector.collect_all_trials())
        engine = StatisticalAssessmentEngine(experiment_store=exp_store, assessment_store=store)

        assessments, _, _ = engine.assess_family(family, trial_returns_map={
            "TRIAL-EXP-1": np.random.normal(0.005, 0.02, 50).tolist(),
            "TRIAL-EXP-2": np.random.normal(0.006, 0.02, 50).tolist(),
        })

        rec1, rec2 = assessments[0], assessments[1]
        store.save(rec1)

        with open(store_path, "a", encoding="utf-8") as f:
            f.write("\n{CORRUPTED_JSON_NOT_VALID\n")
            f.write('{"incomplete": true\n')

        store.save(rec2)

        new_store = StatisticalAssessmentStore(store_path)
        all_records = new_store.list_all()
        assert len(all_records) == 2
        assert {r.experiment_id for r in all_records} == {"EXP-1", "EXP-2"}


# =============================================================================
# 10. Module J: Read-Only Desktop HTTP Observability Endpoints
# =============================================================================

class TestDesktopObservabilityEndpoints:
    @pytest.fixture
    def test_server(self, tmp_path):
        ass_path = tmp_path / "assessments.jsonl"
        ass_store = StatisticalAssessmentStore(ass_path)

        exp_path = tmp_path / "exp_store.jsonl"
        exp_store = ExperimentStore(exp_path)

        exp = _make_dummy_experiment("EXP-HTTP-01", symbol="INFY", sharpe=2.2, total_trades=60)
        exp_store.save(exp)

        returns = np.random.normal(0.005, 0.02, 60).tolist()
        collector = TrialHistoryCollector(exp_store)
        trial = collector.get_trial_by_id("TRIAL-EXP-HTTP-01")
        family = MultipleTestingFamilyBuilder.build_family("FAM-INFY", "Infosys Family", [trial])

        engine = StatisticalAssessmentEngine(experiment_store=exp_store, assessment_store=ass_store)
        assessments, _, _ = engine.assess_family(family, trial_returns_map={"TRIAL-EXP-HTTP-01": returns})
        record = assessments[0]
        ass_store.save(record)

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            experiment_store=exp_store,
            assessment_store=ass_store,
        )
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        time.sleep(0.1)

        yield f"http://127.0.0.1:{port}", record, exp

        server.shutdown()
        server.server_close()

    def test_api_statistics_summary(self, test_server):
        base_url, record, _ = test_server
        req = urllib.request.Request(f"{base_url}/api/statistics/summary")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            # DEF-4.4-01 contract: summary exists, top-level total_assessments matches summary
            assert "summary" in data
            assert data["total_assessments"] == data["summary"]["total_assessments"]
            assert data["total_assessments"] >= 1
            assert "verdict_breakdown" in data
            assert data["verdict_breakdown"] == data["summary"]["by_verdict"]

    def test_api_statistics_assessments_list_and_get(self, test_server):
        base_url, record, _ = test_server
        req = urllib.request.Request(f"{base_url}/api/statistics/assessments")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            # DEF-4.4-01 contract: count and total both exist and match
            assert "count" in data
            assert "total" in data
            assert data["count"] == data["total"]
            assert data["total"] >= 1
            assert data["authority"] == "OBSERVATION_ONLY"
            assert isinstance(data["assessments"], list)

        # Specific get existing
        req_item = urllib.request.Request(f"{base_url}/api/statistics/assessments/{record.assessment_id}")
        with urllib.request.urlopen(req_item) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["assessment_id"] == record.assessment_id
            assert data["live_broker_locked"] is True
            assert "assessment" in data

        # Specific get missing returns 404
        req_missing = urllib.request.Request(f"{base_url}/api/statistics/assessments/STAT-NONEXISTENT")
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_missing)
        assert exc_info.value.code == 404

    def test_api_statistics_lineage(self, test_server):
        base_url, record, _ = test_server
        req = urllib.request.Request(f"{base_url}/api/statistics/assessments/{record.assessment_id}/lineage")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            # DEF-4.4-01 contract: top-level lineage fields exist
            assert data["assessment_id"] == record.assessment_id
            assert data["trial_id"] == record.trial_id
            assert data["experiment_id"] == "EXP-HTTP-01"
            assert data["assessment_fingerprint"] == record.assessment_fingerprint
            # DEF-4.4-01 contract: nested lineage and data.lineage match top-level
            assert "lineage" in data
            assert "data" in data and "lineage" in data["data"]
            assert data["lineage"]["assessment_id"] == record.assessment_id
            assert data["data"]["lineage"]["assessment_id"] == record.assessment_id
            assert data["lineage"]["assessment_fingerprint"] == record.assessment_fingerprint
            assert data["data"]["lineage"]["assessment_fingerprint"] == record.assessment_fingerprint

        # Missing lineage returns 404
        req_missing = urllib.request.Request(f"{base_url}/api/statistics/assessments/STAT-NONEXISTENT/lineage")
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_missing)
        assert exc_info.value.code == 404

    def test_api_statistics_dsr_and_fdr(self, test_server):
        base_url, record, exp = test_server
        req_dsr = urllib.request.Request(f"{base_url}/api/statistics/dsr/{exp.experiment_id}")
        with urllib.request.urlopen(req_dsr) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["experiment_id"] == exp.experiment_id
            assert "dsr_result" in data

        req_fdr = urllib.request.Request(f"{base_url}/api/statistics/fdr/FAM-INFY")
        with urllib.request.urlopen(req_fdr) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode())
            assert data["family_id"] == "FAM-INFY"
            assert data["bh_rejected_count"] >= 1


# =============================================================================
# 11. Quantitative Safety Invariants
# =============================================================================

class TestQuantitativeSafetyInvariants:
    def test_holdout_partition_4_protection(self):
        assert SEALED_HOLDOUT_PARTITION_ID == "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"
        with pytest.raises(HoldoutViolationError):
            HoldoutGuard.check_access(
                start=SEALED_HOLDOUT_START,
                end=SEALED_HOLDOUT_END,
                workflow_mode=ResearchWorkflowMode.RESEARCH_EXPLORATION,
            )

    def test_risk_configuration_frozen(self):
        risk_cfg = RiskConfig(allow_resize=False)
        assert risk_cfg.allow_resize is False

    def test_no_eval_or_exec_in_phase4_4(self):
        import inspect
        import research.hypothesis.dsr as dsr_mod
        import research.hypothesis.fdr as fdr_mod
        import research.hypothesis.correlation as corr_mod
        import research.hypothesis.return_series as ret_mod
        import research.hypothesis.trial_history as trial_mod
        import research.hypothesis.statistical_assessment as stat_mod

        for mod in (dsr_mod, fdr_mod, corr_mod, ret_mod, trial_mod, stat_mod):
            source = inspect.getsource(mod)
            assert "eval(" not in source
            assert "exec(" not in source
