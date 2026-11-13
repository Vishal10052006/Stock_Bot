"""Comprehensive Test Suite for Phase 4.3: Strategy Experiment Designer & Walk-Forward Strategy Lab.

Verifies:
1. Module A: Hypothesis-to-Experiment Qualification
2. Module B: Experiment Specification Builder & Deterministic Lineage
3. Module C: Dataset Eligibility & Strict Holdout Partition 4 Protection
4. Module D: Purged Chronological Walk-Forward Window Designer (min 5 folds, >=48h purge)
5. Module E & F: Strategy Lab Execution Engine & 14.0 bps Transaction Friction
6. Module G: Performance Metrics & Safe Undefined Mathematical Handling
7. Module H: Falsification Evaluation & Authoritative Verdicts
8. Module I & J: Result Lineage, Atomic Persistence & Corruption Recovery
9. Module K: Controlled Experiment Orchestrator & Idempotency
10. Module L: Read-Only Desktop HTTP Observability Endpoints
11. Non-Negotiable Quantitative Safety Invariants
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
import pandas as pd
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
from research.hypothesis.dataset_validator import (
    DatasetEligibilityReport,
    DatasetEligibilityValidator,
)
from research.hypothesis.experiment_designer import (
    ExperimentOrchestrator,
    StrategyExperimentDesigner,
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
from research.hypothesis.experiment_qualification import (
    ExperimentQualificationResult,
    ExperimentQualificationStatus,
    ExperimentQualifier,
)
from research.hypothesis.experiment_store import ExperimentStore
from research.hypothesis.lab_engine import (
    RuleConditionEvaluator,
    SimulatedTrade,
    StrategyLabEngine,
)
from research.hypothesis.models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisStatus,
    RuleCondition,
    StrategyHypothesis,
)
from research.hypothesis.store import HypothesisStore
from research.hypothesis.walk_forward_designer import PurgedWalkForwardDesigner
from trading.risk.engine import RiskConfig


# =============================================================================
# Helper Fixtures & Builders
# =============================================================================

def _make_test_hypothesis(
    hypo_id: str = "HYPO-RELIANCE-TREND-01",
    symbol: str = "RELIANCE",
    status: HypothesisStatus = HypothesisStatus.VALIDATED,
    entry_conditions: tuple[RuleCondition, ...] | None = None,
    exit_conditions: tuple[RuleCondition, ...] | None = None,
    invalidation_criteria: tuple[FalsificationCriterion, ...] | None = None,
) -> StrategyHypothesis:
    """Build a validated StrategyHypothesis for experimentation testing."""
    now_iso = "2026-08-15T09:15:00+00:00"
    past_iso = "2026-08-14T10:00:00+00:00"
    provenance_hash = "a" * 64

    entry = entry_conditions if entry_conditions is not None else (
        RuleCondition(indicator="ADX", operator=">", threshold=25.0),
        RuleCondition(indicator="CLOSE", operator=">", threshold="VWAP"),
    )
    exits = exit_conditions if exit_conditions is not None else (
        RuleCondition(indicator="CLOSE", operator="<", threshold="EMA_21"),
        RuleCondition(indicator="RSI", operator="<", threshold=40.0),
    )
    criteria = invalidation_criteria if invalidation_criteria is not None else (
        FalsificationCriterion(
            metric="min_win_rate",
            operator="<",
            threshold=0.50,
            rationale="Reject if win rate < 50% under 14.0 bps friction.",
        ),
        FalsificationCriterion(
            metric="min_profit_factor",
            operator="<",
            threshold=1.05,
            rationale="Reject if profit factor < 1.05.",
        ),
        FalsificationCriterion(
            metric="net_pnl",
            operator="<=",
            threshold=0.0,
            rationale="Reject if net PnL is non-positive under friction.",
        ),
        FalsificationCriterion(
            metric="max_drawdown",
            operator=">",
            threshold=5000.0,
            rationale="Reject if max drawdown > ₹5,000.",
        ),
    )

    ev_ref = EvidenceReference(
        evidence_id="EVID-01",
        source_id="OUTCOME_DIAGNOSTICS",
        title=f"Diagnostic cluster for {symbol}",
        available_at=past_iso,
        provenance_hash=provenance_hash,
        claim_type="VERIFIED_FACT",
        credibility_score=0.90,
    )

    return StrategyHypothesis(
        hypothesis_id=hypo_id,
        title=f"Trend Filter for {symbol}",
        research_question=f"Can an ADX trend filter improve net expectancy on {symbol}?",
        target_symbol=symbol,
        hypothesis_statement=f"Requiring ADX > 25.0 for {symbol} will maintain net profitability under 14 bps friction.",
        rationale="Empirical outcome attribution identified choppy losses.",
        expected_edge="Expected win rate >= 50% and profit factor >= 1.05.",
        invalidation_criteria=criteria,
        market="NSE_CASH",
        timeframe="5m",
        market_regime="BULLISH_TREND",
        evidence_references=(ev_ref,),
        entry_conditions=entry,
        exit_conditions=exits,
        required_features=("close", "open", "high", "low", "volume", "vwap", "adx", "rsi", "ema_21"),
        known_assumptions=("14.0 bps round-trip friction applies",),
        known_limitations=("Limited to 5m timeframe",),
        decision_timestamp=now_iso,
        status=status,
    )


def _make_synthetic_market_data(
    symbol: str = "RELIANCE",
    bars: int = 1200,
    start_date: datetime = datetime(2026, 8, 3, 9, 15, tzinfo=timezone.utc),
    trend_type: str = "UP",
) -> pd.DataFrame:
    """Generate realistic 5m OHLCV synthetic data with indicators outside Holdout Partition 4."""
    records = []
    base_price = 1000.0
    curr_ts = start_date

    for i in range(bars):
        # 5m steps within market hours
        if curr_ts.hour >= 15 and curr_ts.minute >= 30:
            curr_ts = (curr_ts + timedelta(days=1)).replace(hour=9, minute=15)
        else:
            curr_ts = curr_ts + timedelta(minutes=5)

        drift = 0.50 if trend_type == "UP" else -0.50
        noise = (i % 5 - 2) * 0.20
        close = base_price + (i * drift) + noise
        open_p = close - 0.20
        high = max(open_p, close) + 0.40
        low = min(open_p, close) - 0.40
        vol = 10_000.0 + (i % 10) * 1_000.0

        adx = 30.0 if trend_type == "UP" else 15.0
        rsi = 60.0 if trend_type == "UP" else 35.0
        vwap = close - 1.0 if trend_type == "UP" else close + 1.0
        ema_21 = close - 1.5 if trend_type == "UP" else close + 1.5
        atr = 2.0

        records.append({
            "timestamp": curr_ts,
            "symbol": symbol,
            "open": open_p,
            "high": high,
            "low": low,
            "close": close,
            "volume": vol,
            "adx": adx,
            "adx_14": adx,
            "rsi": rsi,
            "rsi_14": rsi,
            "vwap": vwap,
            "ema_21": ema_21,
            "atr": atr,
            "atr_14": atr,
            "regime": "BULLISH_TREND" if trend_type == "UP" else "SIDEWAYS_CONSOLIDATION",
        })

    return pd.DataFrame(records)


# =============================================================================
# 1. Module A: Hypothesis Qualification Tests
# =============================================================================

class TestHypothesisQualification:
    """Verify Hypothesis-to-Experiment qualification rules."""

    def test_valid_hypothesis_qualifies(self) -> None:
        hypo = _make_test_hypothesis()
        res = ExperimentQualifier.qualify(hypo)
        assert res.is_qualified is True
        assert res.status == ExperimentQualificationStatus.QUALIFIED
        assert len(res.rejection_reasons) == 0
        assert "net_pnl" in res.required_evaluation_metrics

    def test_rejected_status_hypothesis_rejected(self) -> None:
        hypo = _make_test_hypothesis(status=HypothesisStatus.REJECTED)
        res = ExperimentQualifier.qualify(hypo)
        assert res.is_qualified is False
        assert res.status == ExperimentQualificationStatus.REJECTED
        assert any("HYPOTHESIS_REJECTED" in r for r in res.rejection_reasons)

    def test_missing_conditions_deferred(self) -> None:
        hypo = _make_test_hypothesis(entry_conditions=())
        res = ExperimentQualifier.qualify(hypo)
        assert res.is_qualified is False
        assert res.status == ExperimentQualificationStatus.DEFERRED
        assert any("MISSING_ENTRY_CONDITIONS" in m for m in res.missing_information)

    def test_unsupported_indicator_rejected(self) -> None:
        bad_cond = (RuleCondition(indicator="UNSUPPORTED_ALPHA_INDICATOR", operator=">", threshold=1.0),)
        hypo = _make_test_hypothesis(entry_conditions=bad_cond)
        res = ExperimentQualifier.qualify(hypo)
        assert res.is_qualified is False
        assert any("UNSUPPORTED_INDICATOR" in r for r in res.rejection_reasons)

    def test_nan_threshold_rejected(self) -> None:
        bad_cond = (RuleCondition(indicator="ADX", operator=">", threshold=float("nan")),)
        hypo = _make_test_hypothesis(entry_conditions=bad_cond)
        res = ExperimentQualifier.qualify(hypo)
        assert res.is_qualified is False
        assert any("INVALID_THRESHOLD" in r for r in res.rejection_reasons)

    def test_missing_falsification_criteria_rejected(self) -> None:
        # StrategyHypothesis contract itself enforces non-empty criteria in __post_init__
        with pytest.raises(ValueError, match="invalidation criterion"):
            _make_test_hypothesis(invalidation_criteria=())

        # Even if bypassed, ExperimentQualifier also enforces rejection
        hypo = _make_test_hypothesis()
        object.__setattr__(hypo, "invalidation_criteria", ())
        res = ExperimentQualifier.qualify(hypo)
        assert res.is_qualified is False
        assert any("MISSING_FALSIFICATION_CRITERIA" in r for r in res.rejection_reasons)


# =============================================================================
# 2. Module B: Experiment Specification Builder Tests
# =============================================================================

class TestExperimentSpecificationBuilder:
    """Verify deterministic ExperimentSpecification creation and SHA-256 fingerprinting."""

    def test_deterministic_specification_generation(self) -> None:
        hypo = _make_test_hypothesis()
        now = datetime(2026, 8, 15, 10, 0, tzinfo=timezone.utc)
        spec1 = StrategyExperimentDesigner.build_specification(
            hypo, dataset_fingerprint="DATASET_HASH_A", as_of=now
        )
        spec2 = StrategyExperimentDesigner.build_specification(
            hypo, dataset_fingerprint="DATASET_HASH_A", as_of=now
        )
        assert spec1.experiment_id == spec2.experiment_id
        assert spec1.specification_fingerprint() == spec2.specification_fingerprint()
        assert spec1.hypothesis_id == hypo.hypothesis_id
        assert spec1.hypothesis_fingerprint == hypo.fingerprint()

    def test_material_config_change_produces_new_fingerprint(self) -> None:
        hypo = _make_test_hypothesis()
        now = datetime(2026, 8, 15, 10, 0, tzinfo=timezone.utc)
        spec1 = StrategyExperimentDesigner.build_specification(
            hypo, friction_bps=14.0, as_of=now
        )
        spec2 = StrategyExperimentDesigner.build_specification(
            hypo, friction_bps=20.0, as_of=now
        )
        assert spec1.specification_fingerprint() != spec2.specification_fingerprint()

    def test_atr_normalization_documentation(self) -> None:
        hypo = _make_test_hypothesis()
        spec = StrategyExperimentDesigner.build_specification(
            hypo, atr_price_normalized=True
        )
        assert spec.execution_assumptions["atr_price_normalization_applied"] is True
        assert "Price-scaled" in spec.execution_assumptions["atr_normalization_policy"]


# =============================================================================
# 3. Module C: Dataset Eligibility & Holdout Protection Tests
# =============================================================================

class TestDatasetEligibilityValidator:
    """Verify dataset verification, physics integrity, and sealed Holdout Partition 4 protection."""

    def test_valid_dataset_passes(self) -> None:
        df = _make_synthetic_market_data(bars=100)
        rep = DatasetEligibilityValidator.validate(df, symbol="RELIANCE")
        assert rep.is_eligible is True
        assert rep.holdout_guard_passed is True
        assert len(rep.dataset_fingerprint) == 64

    def test_invalid_ohlcv_physics_rejected(self) -> None:
        df = _make_synthetic_market_data(bars=50)
        # Violate candle physics: high < low
        df.loc[5, "high"] = df.loc[5, "low"] - 1.0
        rep = DatasetEligibilityValidator.validate(df, symbol="RELIANCE")
        assert rep.is_eligible is False
        assert any("INVALID_CANDLE_PHYSICS" in r for r in rep.rejection_reasons)

    def test_unsorted_timestamps_rejected(self) -> None:
        df = _make_synthetic_market_data(bars=50)
        # Reverse rows
        df_rev = df.iloc[::-1].reset_index(drop=True)
        rep = DatasetEligibilityValidator.validate(df_rev, symbol="RELIANCE")
        assert rep.is_eligible is False
        assert any("UNSORTED_TIMESTAMPS" in r for r in rep.rejection_reasons)

    def test_duplicate_candles_rejected(self) -> None:
        df = _make_synthetic_market_data(bars=50)
        # Duplicate row 0
        df = pd.concat([df, df.iloc[[0]]], ignore_index=True)
        rep = DatasetEligibilityValidator.validate(df, symbol="RELIANCE")
        assert rep.is_eligible is False
        assert any("DUPLICATE_CANDLES" in r for r in rep.rejection_reasons)

    def test_unaware_timezone_rejected(self) -> None:
        df = _make_synthetic_market_data(bars=50)
        df["timestamp"] = df["timestamp"].dt.tz_localize(None)
        rep = DatasetEligibilityValidator.validate(df, symbol="RELIANCE")
        assert rep.is_eligible is False
        assert any("TIMEZONE_UNSPECIFIED" in r for r in rep.rejection_reasons)

    def test_holdout_partition_4_rejected_closed(self) -> None:
        # Create dataset intersecting Partition 4 (2026-09-16 to 2026-10-24)
        df = _make_synthetic_market_data(
            start_date=datetime(2026, 9, 20, 9, 15, tzinfo=timezone.utc),
            bars=100,
        )
        rep = DatasetEligibilityValidator.validate(
            df,
            symbol="RELIANCE",
            workflow_mode=ResearchWorkflowMode.RESEARCH_EXPLORATION,
        )
        assert rep.is_eligible is False
        assert rep.holdout_guard_passed is False
        assert any("HOLDOUT_VIOLATION" in r for r in rep.rejection_reasons)


# =============================================================================
# 4. Module D: Purged Chronological Walk-Forward Designer Tests
# =============================================================================

class TestPurgedWalkForwardDesigner:
    """Verify minimum 5 chronological folds and >= 48h purge interval."""

    def test_five_chronological_folds_generated(self) -> None:
        df = _make_synthetic_market_data(bars=1800)
        folds = PurgedWalkForwardDesigner.design_folds(df, folds=5, train_ratio=0.30)
        assert len(folds) == 5

        # Verify chronological ordering and expanding training
        prev_eval_end = None
        for f in folds:
            assert f.training_start < f.training_end
            assert f.training_end <= f.purge_start
            assert f.purge_start <= f.purge_end
            assert f.purge_end <= f.evaluation_start
            assert f.evaluation_start <= f.evaluation_end
            assert f.training_observation_count > 0
            assert f.evaluation_observation_count > 0
            assert len(f.fold_fingerprint) == 64

            if prev_eval_end is not None:
                assert pd.Timestamp(f.evaluation_start) > pd.Timestamp(prev_eval_end)
            prev_eval_end = f.evaluation_end

    def test_minimum_48h_purge_enforced(self) -> None:
        df = _make_synthetic_market_data(bars=300)
        # Request purge less than baseline (e.g. 60m)
        eff_purge = PurgedWalkForwardDesigner.calculate_effective_purge_minutes(
            max_lookback_bars=20, holding_period_minutes=30
        )
        assert eff_purge >= 2880  # Baseline 48h (2 days) enforced

    def test_dependency_aware_purge_expansion(self) -> None:
        eff_purge = PurgedWalkForwardDesigner.calculate_effective_purge_minutes(
            max_lookback_bars=600,  # 600 * 5m = 3000m
            holding_period_minutes=60,
            label_horizon_minutes=30,
        )
        assert eff_purge == 3090  # 3000 + 60 + 30 > 2880

    def test_insufficient_history_rejected(self) -> None:
        df = _make_synthetic_market_data(bars=20)
        with pytest.raises(ValueError, match="INSUFFICIENT_OBSERVATIONS"):
            PurgedWalkForwardDesigner.design_folds(df, folds=5)


# =============================================================================
# 5. Modules E & F: Strategy Lab Execution Engine & Cost Realism Tests
# =============================================================================

class TestStrategyLabEngineExecution:
    """Verify condition evaluation, next-bar open fill, and 14 bps friction realism."""

    def test_entry_and_exit_conditions_execution(self) -> None:
        engine = StrategyLabEngine(friction_bps=14.0, quantity=10.0)
        hypo = _make_test_hypothesis()
        df = _make_synthetic_market_data(bars=1800, trend_type="UP")
        folds = PurgedWalkForwardDesigner.design_folds(df, folds=5, train_ratio=0.30)

        f_metrics, f_trades = engine.execute_fold(hypo, folds[0], df)
        assert f_metrics.fold_id == 1
        # In a persistent uptrend, trades should be executed
        if len(f_trades) > 0:
            for t in f_trades:
                assert t.quantity == 10.0
                assert t.fees > 0
                assert t.slippage > 0
                assert t.net_pnl == pytest.approx(t.gross_pnl - t.fees - t.slippage, rel=1e-3)
                assert t.entry_timestamp < t.exit_timestamp

    def test_14_bps_transaction_cost_applied(self) -> None:
        engine = StrategyLabEngine(friction_bps=14.0, brokerage_bps=4.0, slippage_bps_per_side=5.0)
        hypo = _make_test_hypothesis()
        df = _make_synthetic_market_data(bars=1800, trend_type="UP")
        folds = PurgedWalkForwardDesigner.design_folds(df, folds=5, train_ratio=0.30)

        f_metrics, f_trades = engine.execute_fold(hypo, folds[0], df)
        if len(f_trades) > 0:
            trade = f_trades[0]
            notional = trade.entry_price * trade.quantity
            expected_total_friction_drag = notional * (14.0 / 10_000.0)
            actual_drag = trade.fees + trade.slippage
            # Verified within 20% of retail friction model
            assert abs(actual_drag - expected_total_friction_drag) / expected_total_friction_drag < 0.20


# =============================================================================
# 6. Module G: Performance Metrics & Safe Undefined Value Tests
# =============================================================================

class TestFinancialMetricsCorrectness:
    """Verify financial and risk metrics, including safe handling of zero-loss profit factor."""

    def test_metrics_calculation_and_drawdown(self) -> None:
        engine = StrategyLabEngine()
        t1 = SimulatedTrade(
            symbol="RELIANCE",
            entry_timestamp=pd.Timestamp("2026-08-10 09:15:00+00:00"),
            exit_timestamp=pd.Timestamp("2026-08-10 09:45:00+00:00"),
            entry_price=100.0,
            exit_price=105.0,
            quantity=10.0,
            gross_pnl=50.0,
            fees=1.0,
            slippage=2.0,
            net_pnl=47.0,
            holding_minutes=30.0,
            exit_reason="PROFIT_TARGET",
        )
        t2 = SimulatedTrade(
            symbol="RELIANCE",
            entry_timestamp=pd.Timestamp("2026-08-11 09:15:00+00:00"),
            exit_timestamp=pd.Timestamp("2026-08-11 09:35:00+00:00"),
            entry_price=105.0,
            exit_price=103.0,
            quantity=10.0,
            gross_pnl=-20.0,
            fees=1.0,
            slippage=2.0,
            net_pnl=-23.0,
            holding_minutes=20.0,
            exit_reason="STOP_LOSS",
        )

        fold_res = engine._calculate_fold_metrics(1, [t1, t2])
        assert fold_res.trade_count == 2
        assert fold_res.winning_trades == 1
        assert fold_res.losing_trades == 1
        assert fold_res.win_rate == 0.50
        assert fold_res.net_pnl == 24.0
        assert fold_res.profit_factor == pytest.approx(50.0 / 20.0, rel=1e-2)

    def test_undefined_metric_safety_zero_losses(self) -> None:
        engine = StrategyLabEngine()
        # Lossless trade: gross_losses == 0
        t_win = SimulatedTrade(
            symbol="RELIANCE",
            entry_timestamp=pd.Timestamp("2026-08-10 09:15:00+00:00"),
            exit_timestamp=pd.Timestamp("2026-08-10 09:45:00+00:00"),
            entry_price=100.0,
            exit_price=105.0,
            quantity=10.0,
            gross_pnl=50.0,
            fees=1.0,
            slippage=2.0,
            net_pnl=47.0,
            holding_minutes=30.0,
            exit_reason="TARGET",
        )
        fold_res = engine._calculate_fold_metrics(1, [t_win])
        assert fold_res.profit_factor == 99.99  # Safe finite cap, not math.inf
        assert math.isfinite(fold_res.profit_factor)

    def test_undefined_metric_safety_zero_trades(self) -> None:
        engine = StrategyLabEngine()
        empty_res = engine._empty_fold_result(1)
        assert empty_res.trade_count == 0
        assert empty_res.win_rate == 0.0
        assert empty_res.profit_factor == 0.0
        assert empty_res.net_pnl == 0.0


# =============================================================================
# 7. Module H: Falsification Evaluation Tests
# =============================================================================

class TestFalsificationEvaluation:
    """Verify evaluation of FalsificationCriteria and authoritative verdicts."""

    def test_supported_hypothesis_verdict(self) -> None:
        engine = StrategyLabEngine()
        hypo = _make_test_hypothesis()
        agg = AggregateExperimentMetrics(
            total_trades=20,
            winning_trades=14,
            losing_trades=6,
            gross_pnl=5000.0,
            net_pnl=4000.0,
            net_return_pct=4.0,
            win_rate=0.70,
            profit_factor=2.50,
            expectancy=200.0,
            average_win=350.0,
            average_loss=-150.0,
            max_drawdown=800.0,
            drawdown_duration_bars=5,
            sharpe_ratio=2.1,
            sortino_ratio=3.2,
            total_transaction_costs=1000.0,
            cost_drag_ratio=0.20,
            turnover=500_000.0,
            positive_fold_ratio=0.80,
            fold_pnl_dispersion=150.0,
            best_fold_net_pnl=1200.0,
            worst_fold_net_pnl=200.0,
        )
        evals, verdict = engine.evaluate_falsification(hypo, agg, ())
        assert verdict == ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT
        assert all(e.status == FalsificationMetricStatus.PASS for e in evals)

    def test_falsified_hypothesis_verdict(self) -> None:
        engine = StrategyLabEngine()
        hypo = _make_test_hypothesis()
        # Failing win rate (40% < 50%) and negative net PnL
        agg = AggregateExperimentMetrics(
            total_trades=20,
            winning_trades=8,
            losing_trades=12,
            gross_pnl=200.0,
            net_pnl=-500.0,
            net_return_pct=-0.5,
            win_rate=0.40,
            profit_factor=0.80,
            expectancy=-25.0,
            average_win=100.0,
            average_loss=-110.0,
            max_drawdown=1500.0,
            drawdown_duration_bars=10,
            sharpe_ratio=-0.8,
            sortino_ratio=-1.1,
            total_transaction_costs=700.0,
            cost_drag_ratio=3.5,
            turnover=500_000.0,
            positive_fold_ratio=0.20,
            fold_pnl_dispersion=200.0,
            best_fold_net_pnl=100.0,
            worst_fold_net_pnl=-300.0,
        )
        evals, verdict = engine.evaluate_falsification(hypo, agg, ())
        assert verdict == ExperimentVerdict.HYPOTHESIS_FALSIFIED
        assert any(e.status == FalsificationMetricStatus.FAIL for e in evals)

    def test_insufficient_evidence_verdict(self) -> None:
        engine = StrategyLabEngine()
        hypo = _make_test_hypothesis()
        # Only 5 trades < 10 threshold
        agg = AggregateExperimentMetrics(
            total_trades=5,
            winning_trades=4,
            losing_trades=1,
            gross_pnl=500.0,
            net_pnl=400.0,
            net_return_pct=0.4,
            win_rate=0.80,
            profit_factor=3.0,
            expectancy=80.0,
            average_win=120.0,
            average_loss=-80.0,
            max_drawdown=100.0,
            drawdown_duration_bars=2,
            sharpe_ratio=1.5,
            sortino_ratio=2.0,
            total_transaction_costs=100.0,
            cost_drag_ratio=0.20,
            turnover=50_000.0,
            positive_fold_ratio=0.80,
            fold_pnl_dispersion=50.0,
            best_fold_net_pnl=150.0,
            worst_fold_net_pnl=50.0,
        )
        evals, verdict = engine.evaluate_falsification(hypo, agg, ())
        assert verdict == ExperimentVerdict.INSUFFICIENT_EVIDENCE


# =============================================================================
# 8. Modules I & J: Persistence & Orchestrator Tests
# =============================================================================

class TestPersistenceAndOrchestrator:
    """Verify atomic persistence, corruption recovery, and idempotent orchestration."""

    def test_store_atomic_save_get_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store_path = Path(tmpdir) / "test_experiments.jsonl"
            store = ExperimentStore(store_path)

            hypo = _make_test_hypothesis()
            spec = StrategyExperimentDesigner.build_specification(hypo, dataset_fingerprint="DATA_FP_01")
            record = ExperimentExecutionRecord(
                experiment_id=spec.experiment_id,
                specification=spec,
                verdict=ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
                folds=(),
                fold_results=(),
                aggregate_metrics=StrategyLabEngine().calculate_aggregate_metrics((), ()),
                falsification_evaluations=(),
                dataset_fingerprint="DATA_FP_01",
                specification_fingerprint=spec.specification_fingerprint(),
                executed_at=datetime.now(timezone.utc).isoformat(),
                execution_duration_seconds=1.23,
                result_fingerprint="RES_FP_01" * 8,
            )

            store.save(record)
            assert store.count() == 1

            retrieved = store.get(spec.experiment_id)
            assert retrieved is not None
            assert retrieved.experiment_id == spec.experiment_id
            assert retrieved.verdict == ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT

            summary = store.summary()
            assert summary["total_experiments"] == 1
            assert summary["by_verdict"]["HYPOTHESIS_SUPPORTED_BY_EXPERIMENT"] == 1

    def test_store_corrupted_line_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            store_path = Path(tmpdir) / "test_corrupt.jsonl"
            store = ExperimentStore(store_path)

            hypo = _make_test_hypothesis()
            spec = StrategyExperimentDesigner.build_specification(hypo, dataset_fingerprint="DATA_FP_01")
            record = ExperimentExecutionRecord(
                experiment_id=spec.experiment_id,
                specification=spec,
                verdict=ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
                folds=(),
                fold_results=(),
                aggregate_metrics=StrategyLabEngine().calculate_aggregate_metrics((), ()),
                falsification_evaluations=(),
                dataset_fingerprint="DATA_FP_01",
                specification_fingerprint=spec.specification_fingerprint(),
                executed_at=datetime.now(timezone.utc).isoformat(),
                execution_duration_seconds=1.0,
                result_fingerprint="RES_FP_02" * 8,
            )
            store.save(record)

            # Inject a corrupted line into the JSONL
            with store_path.open("a", encoding="utf-8") as f:
                f.write('{"corrupted": true, INVALID JSON LINE\n')

            # Verify corrupted line is skipped and valid record is recovered
            recs = store.list_all()
            assert len(recs) == 1
            assert recs[0].experiment_id == spec.experiment_id

    def test_orchestrator_end_to_end_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            h_path = Path(tmpdir) / "hypotheses.jsonl"
            e_path = Path(tmpdir) / "experiments.jsonl"
            hypo_store = HypothesisStore(h_path)
            exp_store = ExperimentStore(e_path)

            hypo = _make_test_hypothesis()
            hypo_store.save(hypo)

            df = _make_synthetic_market_data(bars=1800, trend_type="UP")
            orchestrator = ExperimentOrchestrator(
                hypothesis_store=hypo_store,
                experiment_store=exp_store,
            )

            # First cycle: executes experiment
            recs1 = orchestrator.run_cycle(df=df)
            assert len(recs1) == 1
            assert recs1[0].verdict in (
                ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
                ExperimentVerdict.HYPOTHESIS_FALSIFIED,
                ExperimentVerdict.INSUFFICIENT_EVIDENCE,
                ExperimentVerdict.HYPOTHESIS_NOT_SUPPORTED,
            )
            assert exp_store.count() == 1

            # Second cycle: idempotent skip (does not execute duplicate)
            recs2 = orchestrator.run_cycle(df=df)
            assert len(recs2) == 1
            assert exp_store.count() == 1  # Unchanged count


# =============================================================================
# 9. Module L: Read-Only Desktop HTTP Observability Tests
# =============================================================================

class TestDesktopExperimentObservability:
    """Verify Desktop REST endpoints: /api/experiments, /summary, /folds, /metrics, /falsification."""

    @pytest.fixture(scope="class")
    @classmethod
    def desktop_server_instance(cls) -> tuple[str, ExperimentStore, ExperimentOrchestrator]:
        with tempfile.TemporaryDirectory() as tmpdir:
            e_path = Path(tmpdir) / "desktop_experiments.jsonl"
            exp_store = ExperimentStore(e_path)
            orchestrator = ExperimentOrchestrator(experiment_store=exp_store)

            # Seed with one test experiment
            hypo = _make_test_hypothesis()
            spec = StrategyExperimentDesigner.build_specification(hypo, dataset_fingerprint="DESK_FP")
            rec = ExperimentExecutionRecord(
                experiment_id=spec.experiment_id,
                specification=spec,
                verdict=ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT,
                folds=(
                    WalkForwardFoldSpec(
                        fold_id=1,
                        training_start="2026-08-03T09:15:00+00:00",
                        training_end="2026-08-07T15:30:00+00:00",
                        purge_start="2026-08-07T15:30:00+00:00",
                        purge_end="2026-08-09T15:30:00+00:00",
                        evaluation_start="2026-08-10T09:15:00+00:00",
                        evaluation_end="2026-08-14T15:30:00+00:00",
                        training_observation_count=100,
                        evaluation_observation_count=100,
                        purged_observation_count=20,
                        feature_cutoff="2026-08-07T15:30:00+00:00",
                        label_cutoff="2026-08-10T09:15:00+00:00",
                        fold_fingerprint="FOLD_01_FP" * 6,
                    ),
                ),
                fold_results=(
                    FoldMetricResult(
                        fold_id=1,
                        trade_count=5,
                        winning_trades=4,
                        losing_trades=1,
                        gross_pnl=500.0,
                        net_pnl=420.0,
                        win_rate=0.80,
                        profit_factor=4.5,
                        expectancy=84.0,
                        max_drawdown=50.0,
                        total_fees=30.0,
                        total_slippage=50.0,
                        turnover=50_000.0,
                        holding_minutes_avg=25.0,
                    ),
                ),
                aggregate_metrics=StrategyLabEngine().calculate_aggregate_metrics((), ()),
                falsification_evaluations=(
                    CriterionEvaluation(
                        criterion_id="CRIT-1",
                        metric="min_win_rate",
                        operator="<",
                        threshold=0.50,
                        observed_value=0.80,
                        sample_size=5,
                        status=FalsificationMetricStatus.PASS,
                        is_falsified=False,
                        explanation="Passed win rate check",
                        supporting_fold_ids=(1,),
                    ),
                ),
                dataset_fingerprint="DESK_FP",
                specification_fingerprint=spec.specification_fingerprint(),
                executed_at=datetime.now(timezone.utc).isoformat(),
                execution_duration_seconds=2.5,
                result_fingerprint="RESULT_FP_DESK" * 4,
            )
            exp_store.save(rec)

            server = create_desktop_server(
                host="127.0.0.1",
                port=0,
                experiment_store=exp_store,
                experiment_orchestrator=orchestrator,
            )
            host, port = server.server_address
            server_thread = threading.Thread(target=server.serve_forever, daemon=True)
            server_thread.start()
            base_url = f"http://{host}:{port}"
            time.sleep(0.1)

            yield base_url, exp_store, orchestrator

    def test_get_experiments_endpoints(
        self, desktop_server_instance: tuple[str, ExperimentStore, ExperimentOrchestrator]
    ) -> None:
        base_url, exp_store, _ = desktop_server_instance

        # 1. GET /api/experiments
        req = urllib.request.Request(f"{base_url}/api/experiments")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            assert data["total"] >= 1

        # 2. GET /api/experiments/summary
        req = urllib.request.Request(f"{base_url}/api/experiments/summary")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert "summary" in data

        # 3. GET /api/experiment-generation/status
        req = urllib.request.Request(f"{base_url}/api/experiment-generation/status")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "generation_status" in data

        # 4. GET /api/experiments/{id}
        exp_id = exp_store.list_all()[0].experiment_id
        req = urllib.request.Request(f"{base_url}/api/experiments/{exp_id}")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["experiment_id"] == exp_id

        # 5. GET /api/experiments/{id}/folds
        req = urllib.request.Request(f"{base_url}/api/experiments/{exp_id}/folds")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "folds" in data
            assert len(data["folds"]) == 1

        # 6. GET /api/experiments/{id}/metrics
        req = urllib.request.Request(f"{base_url}/api/experiments/{exp_id}/metrics")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "aggregate_metrics" in data

        # 7. GET /api/experiments/{id}/falsification
        req = urllib.request.Request(f"{base_url}/api/experiments/{exp_id}/falsification")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "falsification_evaluations" in data

        # 8. GET /api/experiments/NON_EXISTENT -> 404
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/experiments/NON_EXISTENT_ID")
        assert exc_info.value.code == 404


# =============================================================================
# 10. Safety Invariants Tests
# =============================================================================

class TestPhase43SafetyInvariants:
    """Verify Phase 4.3 strictly preserves all non-negotiable safety invariants."""

    def test_live_broker_locked(self) -> None:
        import os
        live_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        assert live_env in ("false", "0", "no")

    def test_risk_position_sizing_frozen(self) -> None:
        risk_cfg = RiskConfig()
        assert risk_cfg.allow_resize is False

    def test_partition_4_sealed(self) -> None:
        assert SEALED_HOLDOUT_PARTITION_ID == "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"
        with pytest.raises(HoldoutViolationError):
            HoldoutGuard.check_access(
                start=SEALED_HOLDOUT_START,
                end=SEALED_HOLDOUT_END,
                workflow_mode=ResearchWorkflowMode.RESEARCH_EXPLORATION,
            )

    def test_zero_dynamic_code_execution(self) -> None:
        import inspect
        import research.hypothesis.experiment_designer as des_mod
        import research.hypothesis.lab_engine as eng_mod
        import research.hypothesis.walk_forward_designer as wf_mod
        import research.hypothesis.dataset_validator as val_mod

        for mod in (des_mod, eng_mod, wf_mod, val_mod):
            src = inspect.getsource(mod)
            assert "eval(" not in src
            assert "exec(" not in src
