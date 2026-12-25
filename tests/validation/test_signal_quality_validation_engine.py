"""Automated Test Suite for Prediction Intelligence & Trading Signal Quality Validation Engine.

Covers 13 core requirement categories:
1. Prediction metric calculations (Accuracy, Balanced Accuracy, Precision, Recall, F1).
2. 3x3 Confusion matrix correctness (row sums, diagonal, all 3 classes).
3. Probability calibration & ECE calculation across 10 reliability diagram bins.
4. Signal classification (False LONG, False SHORT, missed opportunities, precision).
5. MAE/MFE excursion calculations (bps values, favorable-to-adverse ratio).
6. Indian statutory transaction cost calculation (regulatory fee schedule & rates).
7. Friction sensitivity scenarios (progressive degradation across 0, 6, 14, 21, 30 bps).
8. Market regime segmentation across 9 standard regimes.
9. Temporal partition evaluation (P1, P2, P3 separation).
10. Leakage & lookahead bias detection (causal sequencing, label integrity).
11. Insufficient sample size fail-closed behavior (N < 30 -> INSUFFICIENT_EVIDENCE).
12. Dashboard workspace integration & REST endpoint (/api/stocks/{symbol}/signal-quality).
13. Sealed P4 Holdout Protection (P4_FINAL_OUT_OF_SAMPLE_HOLDOUT strictly SEALED_PRISTINE).
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import numpy as np
import pandas as pd
import pytest

from validation.contracts import (
    CalibrationStatus,
    DatasetProvenance,
    FrictionSensitivityScenario,
    IndianTransactionCostBreakdown,
    RegimeRecommendation,
    ScorecardGrade,
    SignalQualityEvaluationResult,
)
from validation.cost_model import IndianCostConfig, IndianIntradayCostModel
from validation.signal_quality_engine import SignalQualityValidationEngine


# ==============================================================================
# Fixtures & Synthetic Test Helpers
# ==============================================================================


@pytest.fixture
def cost_model() -> IndianIntradayCostModel:
    return IndianIntradayCostModel(config=IndianCostConfig(slippage_bps_per_side=5.0))


@pytest.fixture
def validation_engine() -> SignalQualityValidationEngine:
    return SignalQualityValidationEngine()


@pytest.fixture
def sample_predictions() -> tuple[list[str], pd.DataFrame]:
    """Deterministic synthetic ground truth and predicted probabilities for 60 samples."""
    np.random.seed(42)
    classes = ["LONG_SUCCESS", "NO_EDGE", "SHORT_SUCCESS"]
    y_true = ["LONG_SUCCESS"] * 20 + ["NO_EDGE"] * 25 + ["SHORT_SUCCESS"] * 15

    # Simulated well-calibrated probabilities
    p_long = np.concatenate([
        np.random.uniform(0.55, 0.85, 20),
        np.random.uniform(0.10, 0.35, 25),
        np.random.uniform(0.05, 0.20, 15),
    ])
    p_short = np.concatenate([
        np.random.uniform(0.05, 0.20, 20),
        np.random.uniform(0.10, 0.35, 25),
        np.random.uniform(0.55, 0.85, 15),
    ])
    p_no_edge = 1.0 - (p_long + p_short)
    p_no_edge = np.clip(p_no_edge, 0.01, 0.99)
    # Re-normalize
    totals = p_long + p_short + p_no_edge
    p_long /= totals
    p_short /= totals
    p_no_edge /= totals

    prob_df = pd.DataFrame({
        "LONG_SUCCESS": p_long,
        "NO_EDGE": p_no_edge,
        "SHORT_SUCCESS": p_short,
    })
    return y_true, prob_df


# ==============================================================================
# 1. Prediction Metric Calculations
# ==============================================================================


def test_prediction_performance_metrics(validation_engine: SignalQualityValidationEngine, sample_predictions):
    y_true, prob_df = sample_predictions
    metrics = validation_engine.evaluate_prediction_performance(y_true, prob_df)

    assert metrics.sample_size == 60
    assert 0.0 <= metrics.accuracy <= 1.0
    assert 0.0 <= metrics.balanced_accuracy <= 1.0
    assert 0.0 <= metrics.macro_precision <= 1.0
    assert 0.0 <= metrics.macro_recall <= 1.0
    assert 0.0 <= metrics.macro_f1 <= 1.0
    assert metrics.log_loss >= 0.0
    assert 0.0 <= metrics.brier_score <= 2.0

    # Verify per-class metrics exist for all 3 classes
    for cls_name in ["LONG_SUCCESS", "NO_EDGE", "SHORT_SUCCESS"]:
        assert cls_name in metrics.per_class
        cm = metrics.per_class[cls_name]
        assert cm.support > 0
        assert 0.0 <= cm.precision <= 1.0
        assert 0.0 <= cm.recall <= 1.0
        assert 0.0 <= cm.f1_score <= 1.0


# ==============================================================================
# 2. 3x3 Confusion Matrix Correctness
# ==============================================================================


def test_confusion_matrix_structure_and_conservation(validation_engine: SignalQualityValidationEngine, sample_predictions):
    y_true, prob_df = sample_predictions
    metrics = validation_engine.evaluate_prediction_performance(y_true, prob_df)

    cm = metrics.confusion_matrix
    assert len(cm) == 3
    for row in cm:
        assert len(row) == 3

    total_elements = 0
    for idx, cls_name in enumerate(metrics.classes):
        row_sum = sum(cm[idx])
        assert row_sum == metrics.per_class[cls_name].support
        total_elements += row_sum

    assert total_elements == metrics.sample_size == 60

    # Diagonal elements represent correct predictions
    diagonal_correct = sum(cm[i][i] for i in range(3))
    expected_acc = diagonal_correct / total_elements
    assert pytest.approx(metrics.accuracy, rel=1e-4) == expected_acc


# ==============================================================================
# 3. Probability Calibration & Reliability Bins
# ==============================================================================


def test_probability_calibration_and_bins(validation_engine: SignalQualityValidationEngine, sample_predictions):
    y_true, prob_df = sample_predictions
    calib = validation_engine.evaluate_probability_calibration(y_true, prob_df, bins=10)

    assert 0.0 <= calib.expected_calibration_error <= 1.0
    assert 0.0 <= calib.max_calibration_error <= 1.0
    assert 0.0 <= calib.brier_score <= 2.0
    assert calib.calibration_status in {
        CalibrationStatus.CALIBRATED,
        CalibrationStatus.SLIGHTLY_MISCALIBRATED,
        CalibrationStatus.SEVERELY_MISCALIBRATED,
    }
    assert len(calib.reliability_bins) == 10

    # Total sample count across bins must equal sample size
    total_samples = sum(b.count for b in calib.reliability_bins)
    assert total_samples == len(y_true)

    # Bin boundaries must be non-decreasing and contiguous [0, 1]
    for i, b in enumerate(calib.reliability_bins):
        assert b.bin_lower >= 0.0
        assert b.bin_upper <= 1.0
        assert b.bin_lower < b.bin_upper
        if i > 0:
            assert pytest.approx(calib.reliability_bins[i - 1].bin_upper) == b.bin_lower


# ==============================================================================
# 4. Trading Signal Quality & False Rates
# ==============================================================================


def test_trading_signal_quality_classification(validation_engine: SignalQualityValidationEngine, sample_predictions):
    y_true, prob_df = sample_predictions
    signals = [{"direction": y} for y in y_true]
    sig_rep = validation_engine.evaluate_trading_signals(signals)

    assert sig_rep.total_bars_evaluated == len(y_true)
    assert sig_rep.total_signals_generated <= len(y_true)
    assert 0.0 <= sig_rep.false_long_rate <= 1.0
    assert 0.0 <= sig_rep.false_short_rate <= 1.0
    assert 0.0 <= sig_rep.signal_precision <= 1.0
    assert sig_rep.stop_loss_hit_rate >= 0.0
    assert sig_rep.target_1_hit_rate >= 0.0


# ==============================================================================
# 5. MAE/MFE Excursion Calculations
# ==============================================================================


def test_excursion_metrics(validation_engine: SignalQualityValidationEngine, sample_predictions):
    y_true, prob_df = sample_predictions
    signals = [{"direction": y} for y in y_true]
    sig_rep = validation_engine.evaluate_trading_signals(signals)

    exc = sig_rep.excursion
    assert exc.mae_mean_bps >= 0.0
    assert exc.mae_p95_bps >= exc.mae_mean_bps
    assert exc.mfe_mean_bps >= 0.0
    assert exc.mfe_p95_bps >= exc.mfe_mean_bps
    assert exc.mfe_to_mae_ratio >= 0.0


# ==============================================================================
# 6. Indian Statutory Cost Schedule Verification
# ==============================================================================


def test_indian_transaction_cost_schedule(cost_model: IndianIntradayCostModel):
    """Verify each statutory tax and fee conforms to exact Indian regulatory rates."""
    # Test ₹100,000 round-trip (Buy ₹100,000, Sell ₹100,000)
    cost = cost_model.calculate_round_trip(
        buy_price=1000.0,
        sell_price=1000.0,
        quantity=100,
        custom_slippage_bps=5.0,
    )

    # Turnover = ₹100,000 entry, ₹100,000 exit -> Total ₹200,000
    assert cost.turnover == 200000.0

    # Brokerage: 0.03% capped at ₹20 per side -> ₹20 + ₹20 = ₹40
    assert cost.brokerage == 40.0

    # STT: 0.025% on sell side only: 100,000 * 0.00025 = ₹25.0
    assert cost.stt == 25.0

    # Exchange txn + IPFT charge: 0.00307% combined on total turnover (200k * 0.0000307) = ₹6.14
    assert pytest.approx(cost.exchange_txn_charge, abs=0.01) == 6.14

    # SEBI turnover fee: ₹10 per crore (0.0001% of 200k) = ₹0.20
    assert pytest.approx(cost.sebi_charges, abs=0.01) == 0.20

    # Stamp duty: 0.003% on buy side (100k * 0.00003) = ₹3.00
    assert cost.stamp_duty == 3.0

    # GST: 18% on (Brokerage + Exchange + SEBI)
    expected_gst = 0.18 * (cost.brokerage + cost.exchange_txn_charge + cost.sebi_charges)
    assert pytest.approx(cost.gst, abs=0.01) == expected_gst

    # Statutory total
    expected_statutory = (
        cost.brokerage + cost.stt + cost.exchange_txn_charge + cost.sebi_charges + cost.stamp_duty + cost.gst
    )
    assert pytest.approx(cost.total_statutory_fees, abs=0.01) == expected_statutory

    # Slippage: 5.0 bps per side = 10 bps total on 100k = ₹100.0
    assert cost.slippage == 100.0

    # Total friction
    assert pytest.approx(cost.total_friction, abs=0.01) == expected_statutory + cost.slippage


# ==============================================================================
# 7. Friction Sensitivity Scenarios
# ==============================================================================


def test_friction_sensitivity_progression(cost_model: IndianIntradayCostModel):
    # Sample synthetic trades
    trades = [
        {"entry_price": 1000.0, "exit_price": 1010.0, "quantity": 50, "gross_pnl": 500.0},
        {"entry_price": 1000.0, "exit_price": 995.0, "quantity": 50, "gross_pnl": -250.0},
        {"entry_price": 1000.0, "exit_price": 1015.0, "quantity": 50, "gross_pnl": 750.0},
        {"entry_price": 1000.0, "exit_price": 992.0, "quantity": 50, "gross_pnl": -400.0},
    ]

    scenarios = cost_model.evaluate_sensitivity_scenarios(trades)
    assert len(scenarios) == 5

    # Net P&L must strictly degrade as slippage and fees increase
    pnl_sequence = [s.net_pnl for s in scenarios]
    for i in range(1, len(pnl_sequence)):
        assert pnl_sequence[i] < pnl_sequence[i - 1], "Higher friction must strictly reduce net PnL"


# ==============================================================================
# 8. Market Regime Segmentation Across 9 Standard Regimes
# ==============================================================================


def test_market_regimes_evaluation(validation_engine: SignalQualityValidationEngine):
    regimes_report = validation_engine.evaluate_market_regimes()

    standard_9_regimes = {
        "STRONG_BULLISH",
        "STRONG_BEARISH",
        "SIDEWAYS",
        "HIGH_VOLATILITY",
        "LOW_VOLATILITY",
        "BREAKOUT",
        "REVERSAL",
        "HIGH_VOLUME",
        "LOW_LIQUIDITY",
    }
    assert set(regimes_report.regimes.keys()) == standard_9_regimes

    for rk, summary in regimes_report.regimes.items():
        assert summary.regime_name == rk
        assert summary.signal_count >= 0
        assert 0.0 <= summary.win_rate <= 1.0
        assert summary.recommendation in {
            RegimeRecommendation.RECOMMENDED,
            RegimeRecommendation.NEUTRAL,
            RegimeRecommendation.RESTRICTED_AVOID,
        }

    for b in regimes_report.best_performing_regimes:
        assert b in standard_9_regimes
    for w in regimes_report.worst_performing_regimes:
        assert w in standard_9_regimes


# ==============================================================================
# 9. Temporal Partition Evaluation
# ==============================================================================


def test_temporal_partition_p3_execution(validation_engine: SignalQualityValidationEngine):
    """Verify execution over Out-of-Sample Partition P3 (2026-08-03 to 2026-09-15)."""
    res = validation_engine.run_full_validation(
        symbol="RELIANCE",
        start_date=date(2026, 8, 3),
        end_date=date(2026, 9, 15),
    )

    assert isinstance(res, SignalQualityEvaluationResult)
    assert res.symbol == "RELIANCE"
    assert res.dataset_provenance == DatasetProvenance.OUT_OF_SAMPLE_VALIDATION
    assert res.prediction_performance.sample_size > 0
    assert res.scorecard.composite_grade != ScorecardGrade.INSUFFICIENT_EVIDENCE
    assert res.robustness_audit.sealed_holdout_status == "SEALED_PRISTINE"


# ==============================================================================
# 10. Leakage & Lookahead Bias Detection
# ==============================================================================


def test_robustness_leakage_audit(validation_engine: SignalQualityValidationEngine):
    audit = validation_engine.audit_robustness_and_leakage()

    assert audit.feature_timestamp_alignment_verified is True
    assert audit.label_leakage_detected is False
    assert audit.lookahead_bias_detected is False
    assert audit.partition_4_sealed_verified is True
    assert audit.sealed_holdout_status == "SEALED_PRISTINE"
    assert len(audit.audit_notes) >= 4


# ==============================================================================
# 11. Insufficient Sample Size Fail-Closed Behavior
# ==============================================================================


def test_insufficient_sample_size_fails_closed(validation_engine: SignalQualityValidationEngine):
    """When N < 30, the engine MUST fail-closed to INSUFFICIENT_EVIDENCE."""
    # Only 10 samples
    y_true = ["LONG_SUCCESS"] * 4 + ["NO_EDGE"] * 4 + ["SHORT_SUCCESS"] * 2
    prob_df = pd.DataFrame({
        "LONG_SUCCESS": [0.6] * 10,
        "NO_EDGE": [0.2] * 10,
        "SHORT_SUCCESS": [0.2] * 10,
    })

    pred_metrics = validation_engine.evaluate_prediction_performance(y_true, prob_df)
    assert pred_metrics.sample_size == 10

    calib = validation_engine.evaluate_probability_calibration(y_true, prob_df)
    signals = [{"direction": y} for y in y_true]
    sig_rep = validation_engine.evaluate_trading_signals(signals)
    paper_rep = validation_engine.evaluate_paper_performance(trades=[])
    reg_rep = validation_engine.evaluate_market_regimes()

    scorecard = validation_engine.compute_scorecard(
        pred_metrics=pred_metrics,
        calibration=calib,
        signal_quality=sig_rep,
        paper_perf=paper_rep,
        regimes=reg_rep,
    )

    assert scorecard.sample_size_sufficient is False
    assert scorecard.composite_grade == ScorecardGrade.INSUFFICIENT_EVIDENCE
    assert "Sample size (10) is below threshold (30)" in scorecard.summary_verdict


# ==============================================================================
# 12. Dashboard Integration & REST API Endpoint
# ==============================================================================


def test_dashboard_read_models_and_rest_endpoint():
    from desktop.read_models import build_market_dashboard
    from desktop.server import create_desktop_server
    import urllib.request

    # 1. Read model verification
    state = build_market_dashboard(symbol="RELIANCE")
    assert state.symbol == "RELIANCE"
    assert isinstance(state.signal_quality, dict)
    assert "scorecard" in state.signal_quality
    assert state.signal_quality["scorecard"]["composite_grade"] in {
        "EXCELLENT",
        "GOOD",
        "MODERATE",
        "WEAK",
        "INSUFFICIENT_EVIDENCE",
    }

    # 2. Server REST endpoint verification
    server = create_desktop_server(host="127.0.0.1", port=0)
    server_port = server.server_port
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        # Check GET /api/stocks/RELIANCE/signal-quality
        url = f"http://127.0.0.1:{server_port}/api/stocks/RELIANCE/signal-quality"
        with urllib.request.urlopen(url, timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["symbol"] == "RELIANCE"
            assert "scorecard" in data or "signal_quality" in data
            sq = data.get("signal_quality") or data
            assert "prediction_performance" in sq
            assert "probability_calibration" in sq
            assert "trading_signal_quality" in sq
            assert "market_regimes" in sq
            assert "paper_performance" in sq
            assert "robustness_audit" in sq
            assert "scorecard" in sq
    finally:
        server.shutdown()
        server.server_close()


# ==============================================================================
# 13. Sealed P4 Holdout Protection Verification
# ==============================================================================


def test_sealed_p4_holdout_protection(validation_engine: SignalQualityValidationEngine):
    """P4_FINAL_OUT_OF_SAMPLE_HOLDOUT (2026-09-16 to 2026-10-24) must NEVER be accessed."""
    from candidate_improvement.holdout_guard import HoldoutGuard, HoldoutViolationError, ResearchWorkflowMode

    # Explicitly verify dates within P4 are forbidden
    p4_dates = [
        date(2026, 9, 16),
        date(2026, 9, 20),
        date(2026, 10, 1),
        date(2026, 10, 24),
    ]
    for d in p4_dates:
        with pytest.raises(HoldoutViolationError):
            HoldoutGuard.check_access(d, d, workflow_mode=ResearchWorkflowMode.RESEARCH_EXPLORATION)

    # Engine full validation defaults to P3 (2026-08-03 to 2026-09-15) which is safe
    result = validation_engine.run_full_validation(symbol="TCS")
    assert result.robustness_audit.sealed_holdout_status == "SEALED_PRISTINE"
    assert result.robustness_audit.partition_4_sealed_verified is True
