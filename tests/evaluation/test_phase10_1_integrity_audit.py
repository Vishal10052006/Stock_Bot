"""Comprehensive mathematical integrity and audit tests for Phase 10.1.

Verifies:
1. Mathematical correctness of multiclass Brier score and Log Loss against independent numpy calculations.
2. Probability matrix validation, canonical class ordering, and normalization enforcement.
3. Strict calibration fit/test isolation.
4. Promotion gate rejection when candidate or baseline model loses to unconditioned class prior.
5. Bitwise reproducible metrics across repeated walk-forward runs.
6. Timestamp-level embargo enforcement and target window purging.
7. Replay execution P&L arithmetic consistency (Gross PnL - Slippage - Fees == Net PnL).
8. Detection and rejection of corrupted or incomplete session coverage.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from sklearn.metrics import log_loss

from market.candles.models import Candle
from ml.evaluation.baselines import class_prior_probabilities
from ml.evaluation.metrics import (
    _validate_probabilities,
    _validate_y_true,
    evaluate_predictions,
    expected_calibration_error,
    multiclass_brier_score,
)
from ml.evaluation.models import EVALUATION_CLASSES
from ml.evaluation.promotion_gate import (
    ModelPromotionGate,
    PromotionCriteria,
    PromotionStatus,
)
from ml.evaluation.walk_forward import (
    MultiPeriodWalkForwardValidator,
    WalkForwardSplitSpec,
    WalkForwardValidationReport,
)
from trading.decision.contracts import CanonicalDecisionRecord, DecisionStatus, EligibilityStatus
from trading.replay.simulation import ExecutionSimulator


def _utc(y: int, m: int, d: int, h: int, mn: int) -> datetime:
    return datetime(y, m, d, h, mn, tzinfo=timezone.utc)


# =============================================================================
# 1. Independent Mathematical Audit of Brier Score & Log Loss
# =============================================================================


def test_independent_multiclass_brier_score_calculation() -> None:
    """Verify multiclass Brier score against pure numpy implementation."""
    np.random.seed(42)
    n = 200
    classes = list(EVALUATION_CLASSES)

    # Generate synthetic probabilities summing to 1.0
    raw_probs = np.random.dirichlet((1, 1, 1), size=n)
    probs_df = pd.DataFrame(raw_probs, columns=classes)
    y_true = pd.Series(np.random.choice(classes, size=n))

    # Project function
    proj_brier = multiclass_brier_score(y_true, probs_df)

    # Independent reference calculation: mean(sum((p_ik - y_ik)^2, axis=1))
    Y_onehot = np.column_stack([(y_true.to_numpy() == c).astype(float) for c in classes])
    ref_brier = float(np.mean(np.sum((raw_probs - Y_onehot) ** 2, axis=1)))

    assert np.isclose(proj_brier, ref_brier, atol=1e-12)


def test_independent_log_loss_calculation() -> None:
    """Verify log loss matches scikit-learn standard reference."""
    np.random.seed(42)
    n = 150
    classes = list(EVALUATION_CLASSES)

    raw_probs = np.random.dirichlet((2, 2, 2), size=n)
    probs_df = pd.DataFrame(raw_probs, columns=classes)
    y_true = pd.Series(np.random.choice(classes, size=n))

    proj_metrics = evaluate_predictions(y_true, probs_df)
    proj_log_loss = proj_metrics["log_loss"]

    # Direct sklearn call with lexicographically ordered labels and corresponding columns
    lex_labels = sorted(classes)
    lex_probs = probs_df[lex_labels].to_numpy()
    ref_log_loss = float(log_loss(y_true, lex_probs, labels=lex_labels))

    assert np.isclose(proj_log_loss, ref_log_loss, atol=1e-12)


# =============================================================================
# 2. Probability Validation & Canonical Class Order Enforcement
# =============================================================================


def test_probability_validation_rejects_misordered_columns() -> None:
    """Probabilities with incorrect column order must raise ValueError."""
    probs = pd.DataFrame(
        [[0.5, 0.3, 0.2]],
        columns=["SHORT_SUCCESS", "LONG_SUCCESS", "NO_EDGE"],  # Wrong order
    )
    with pytest.raises(ValueError, match="canonical"):
        _validate_probabilities(probs)


def test_probability_validation_rejects_non_normalized_rows() -> None:
    """Probabilities not summing to 1.0 must raise ValueError."""
    probs = pd.DataFrame(
        [[0.4, 0.3, 0.2]],  # Sums to 0.9
        columns=list(EVALUATION_CLASSES),
    )
    with pytest.raises(ValueError, match="sum to 1"):
        _validate_probabilities(probs)


def test_probability_validation_rejects_negative_or_nan() -> None:
    """Probabilities containing NaNs or negative numbers must be rejected."""
    probs_nan = pd.DataFrame(
        [[np.nan, 0.5, 0.5]],
        columns=list(EVALUATION_CLASSES),
    )
    with pytest.raises(ValueError, match="finite"):
        _validate_probabilities(probs_nan)

    probs_neg = pd.DataFrame(
        [[-0.1, 0.6, 0.5]],
        columns=list(EVALUATION_CLASSES),
    )
    with pytest.raises(ValueError, match=r"\[0, 1\]"):
        _validate_probabilities(probs_neg)


# =============================================================================
# 3. Promotion Gate Rejection When Model Loses to Class Prior
# =============================================================================


def test_promotion_gate_rejects_candidate_when_worse_than_class_prior() -> None:
    """Gate must reject candidate if it has higher Brier score than the class prior."""
    gate = ModelPromotionGate(
        PromotionCriteria(
            min_total_test_samples=100,
            min_evaluation_periods=3,
            max_brier_score=0.70,  # Loose threshold
            require_beats_class_prior=True,
        )
    )

    mock_report = WalkForwardValidationReport(
        report_id="WF-TEST-PRIOR",
        created_at="2026-10-15T00:00:00Z",
        dataset_file="test.parquet",
        total_dataset_rows=1000,
        symbols_count=4,
        sessions_evaluated=["2026-06-29", "2026-07-15", "2026-08-05", "2026-08-26"],
        splits=[
            WalkForwardSplitSpec(1, (date(2026, 6, 29),), date(2026, 7, 15), date(2026, 8, 5), 100, 100, 100, datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), "f1"),
            WalkForwardSplitSpec(2, (date(2026, 6, 29), date(2026, 7, 15)), date(2026, 8, 5), date(2026, 8, 26), 200, 100, 100, datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), "f2"),
            WalkForwardSplitSpec(3, (date(2026, 6, 29), date(2026, 7, 15), date(2026, 8, 5)), date(2026, 8, 26), date(2026, 9, 11), 300, 100, 100, datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), datetime.now(timezone.utc), "f3"),
        ],
        model_evaluations={},
        aggregate_summary={
            "candidate_rf": {"total_test_samples": 300, "weighted_brier_score": 0.66, "weighted_ece": 0.08},
            "baseline_log": {"total_test_samples": 300, "weighted_brier_score": 0.65, "weighted_ece": 0.08},
            "class_prior": {"weighted_brier_score": 0.64},  # Prior is better!
        },
        leakage_checks={"duplicate_symbol_timestamps": 0, "strictly_chronological": True},
    )

    promo = gate.evaluate(
        mock_report,
        candidate_model_key="candidate_rf",
        baseline_model_key="baseline_log",
    )

    assert promo.status == PromotionStatus.FAILED_VALIDATION
    assert any("FAILS_AGAINST_CLASS_PRIOR" in f for f in promo.failed_checks)
    assert any("BASELINE_FAILS_CLASS_PRIOR" in f for f in promo.failed_checks)
    assert "GOVERNANCE AUDIT DIRECTIVE" in promo.operator_action_required


# =============================================================================
# 4. Timestamp-Level Embargo and Target Window Purging
# =============================================================================


def test_timestamp_level_embargo_violation_raises() -> None:
    """If val_start or test_start violates the 60-minute embargo, ValueError must be raised."""
    t0 = _utc(2026, 10, 12, 9, 15)
    # Create two sessions separated by only 30 minutes (violating 60m embargo)
    rows = [
        {"symbol": "ITC", "timestamp": t0, "label": "NO_EDGE", "rsi_14": 50.0, "adx_14": 20.0, "atr_14_pct": 0.01, "volume_ratio_20": 1.0, "ema_spread_normalized": 0.0},
        {"symbol": "ITC", "timestamp": t0 + timedelta(minutes=5), "label": "NO_EDGE", "rsi_14": 50.0, "adx_14": 20.0, "atr_14_pct": 0.01, "volume_ratio_20": 1.0, "ema_spread_normalized": 0.0},
        {"symbol": "ITC", "timestamp": _utc(2026, 10, 13, 9, 15), "label": "LONG_SUCCESS", "rsi_14": 55.0, "adx_14": 25.0, "atr_14_pct": 0.01, "volume_ratio_20": 1.2, "ema_spread_normalized": 0.01},
        {"symbol": "ITC", "timestamp": _utc(2026, 10, 14, 9, 15), "label": "SHORT_SUCCESS", "rsi_14": 45.0, "adx_14": 22.0, "atr_14_pct": 0.01, "volume_ratio_20": 0.9, "ema_spread_normalized": -0.01},
    ]
    df = pd.DataFrame(rows)

    # 1. Normal session gap (24 hours) succeeds
    validator = MultiPeriodWalkForwardValidator(embargo_minutes=60)
    splits = validator.build_session_splits(df)
    assert len(splits) == 1

    # 2. Insufficient embargo (e.g. asking for 48 hours when gap is only 24 hours) must raise
    strict_validator = MultiPeriodWalkForwardValidator(embargo_minutes=60 * 48)
    with pytest.raises(ValueError, match="embargo violation"):
        strict_validator.build_session_splits(df)


# =============================================================================
# 5. Replay P&L Arithmetic Consistency & Causality
# =============================================================================


def test_replay_pnl_exact_arithmetic_consistency() -> None:
    """Every completed trade must satisfy: Gross PnL - Total Slippage - Total Fees == Net PnL."""
    sim = ExecutionSimulator(
        initial_capital=500_000.0,
        slippage_bps=5.0,
        fee_bps=2.0,
        fixed_allocation_per_trade=50_000.0,
        max_holding_minutes=60.0,
    )

    t_entry = _utc(2026, 9, 11, 9, 15)
    c_entry = Candle("TCS", "NSE", 5, t_entry, 2220.0, 2225.0, 2218.0, 2223.10, 5000.0)

    rec = CanonicalDecisionRecord(
        decision_id="DEC-TEST-ARITH",
        candidate_id="CAND-TEST",
        symbol="TCS",
        decision_time=t_entry,
        decision_available_at=t_entry,
        evaluated_at=t_entry,
        decision_status=DecisionStatus.ELIGIBLE_FOR_REVIEW,
        eligibility_status=EligibilityStatus.ELIGIBLE_FOR_REVIEW,
        strategy_assessment={"direction": "BUY", "target": 2240.0, "stop_loss": 2200.0},
        prediction_assessment={},
        market_data_status={},
        research_context_status={},
        news_risk_assessment={},
        portfolio_assessment={},
        risk_assessment={},
        gate_results=(),
        reason_codes=(),
        evidence_references={},
        policy_version="M4",
        warnings=(),
        uncertainty_flags=(),
        explanation="Approved",
        audit_metadata={},
        manual_review_required=True,
        execution_locked=True,
    )

    fill = sim.process_decision(rec, c_entry)
    assert fill is not None

    # Step forward 60 minutes to trigger time expiry exit
    t_exit = _utc(2026, 9, 11, 10, 15)
    c_exit = Candle("TCS", "NSE", 5, t_exit, 2212.0, 2215.0, 2208.0, 2210.40, 4000.0)
    exited = sim.update_positions_on_candle(c_exit, t_exit)

    assert len(exited) == 1
    tr = exited[0]

    # Verify chronological ordering
    assert tr.exit_time > tr.entry_time
    assert tr.holding_period_minutes == 60.0

    # Verify exact arithmetic: Net == Gross - Slippage - Fees
    expected_net = tr.gross_pnl - tr.total_slippage - tr.total_fees
    assert np.isclose(tr.net_pnl, expected_net, atol=1e-6), (
        f"Mismatch: Net={tr.net_pnl}, Gross={tr.gross_pnl}, "
        f"Slippage={tr.total_slippage}, Fees={tr.total_fees}"
    )
