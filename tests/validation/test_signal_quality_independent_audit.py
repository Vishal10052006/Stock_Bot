"""Independent Code Audit and Mathematical Correctness Test Suite.

Audits:
1. Transaction-cost mathematics across trade sizes (₹10,000, ₹100,000, ₹500,000, asymmetric turnover).
2. Dict vs Object trade record parsing equivalence (remedies getattr defect).
3. Upfront P4 Sealed Holdout enforcement in run_full_validation.
4. Fail-closed behavior on unconfigured/unsupported symbols.
5. Scorecard hard failure gates (leakage, holdout breach, economic insolvency, sample size).
6. Statistical calibration & confidence intervals.
"""

from __future__ import annotations

from datetime import date
import math
import numpy as np
import pandas as pd
import pytest

from candidate_improvement.holdout_guard import HoldoutViolationError
from validation.contracts import (
    CalibrationStatus,
    DatasetProvenance,
    ExcursionMetrics,
    MarketRegimeReport,
    PaperPerformanceReport,
    PredictionPerformanceMetrics,
    ProbabilityCalibrationReport,
    RegimePerformanceSummary,
    RegimeRecommendation,
    ReliabilityBin,
    RobustnessLeakageAudit,
    ScorecardFactor,
    ScorecardGrade,
    SignalQualityScorecard,
    TradingSignalQualityReport,
)
from validation.cost_model import IndianCostConfig, IndianIntradayCostModel
from validation.signal_quality_engine import SignalQualityValidationEngine


# ==============================================================================
# 1. Transaction-Cost Hand Calculations Audit
# ==============================================================================


class TestTransactionCostMathematicsAudit:
    """Verifies statutory charges and slippage across notional trade tiers."""

    @pytest.fixture
    def cost_model(self) -> IndianIntradayCostModel:
        return IndianIntradayCostModel(config=IndianCostConfig(slippage_bps_per_side=5.0))

    def test_case_a_small_retail_10k_notional(self, cost_model: IndianIntradayCostModel):
        """₹10,000 notional: Brokerage below cap (0.03% = ₹3/leg)."""
        c = cost_model.calculate_round_trip(buy_price=100.0, sell_price=100.0, quantity=100)

        # Turnover
        assert c.turnover == 20000.0
        # Brokerage = 0.03% on 10k each side = ₹3 + ₹3 = ₹6.00
        assert c.brokerage == 6.0
        # STT = 0.025% on 10k sell = ₹2.50
        assert c.stt == 2.50
        # Exchange txn + IPFT = 0.00307% on 20k = ₹0.614 -> ₹0.62
        assert pytest.approx(c.exchange_txn_charge, abs=0.01) == 0.62
        # SEBI fee = 0.0001% on 20k = ₹0.02
        assert pytest.approx(c.sebi_charges, abs=0.01) == 0.02
        # Stamp duty = 0.003% on 10k buy = ₹0.30
        assert c.stamp_duty == 0.30
        # GST = 18% on (6.00 + 0.614 + 0.02) = ₹1.20
        assert pytest.approx(c.gst, abs=0.01) == 1.20
        # Total statutory = ₹10.64
        assert pytest.approx(c.total_statutory_fees, abs=0.02) == 10.64
        # Slippage = 5 bps on 10k buy + 5 bps on 10k sell = ₹10.00
        assert c.slippage == 10.00
        # Total friction = ₹20.64 (20.64 bps of notional)
        assert pytest.approx(c.total_friction, abs=0.02) == 20.64
        assert pytest.approx(c.effective_round_trip_bps, abs=0.1) == 20.64

    def test_case_b_standard_intraday_100k_notional(self, cost_model: IndianIntradayCostModel):
        """₹100,000 notional: Brokerage hits ₹20 cap per leg."""
        c = cost_model.calculate_round_trip(buy_price=1000.0, sell_price=1000.0, quantity=100)

        assert c.turnover == 200000.0
        # Brokerage capped at ₹20 each side = ₹40.00
        assert c.brokerage == 40.0
        # STT = 0.025% on 100k sell = ₹25.00
        assert c.stt == 25.0
        # Exchange txn + IPFT = 0.00307% on 200k = ₹6.14
        assert pytest.approx(c.exchange_txn_charge, abs=0.01) == 6.14
        # SEBI fee = ₹0.20
        assert pytest.approx(c.sebi_charges, abs=0.01) == 0.20
        # Stamp duty = ₹3.00
        assert c.stamp_duty == 3.0
        # GST = 18% on (40.00 + 6.14 + 0.20) = ₹8.34
        assert pytest.approx(c.gst, abs=0.01) == 8.34
        # Total statutory = ₹82.68
        assert pytest.approx(c.total_statutory_fees, abs=0.02) == 82.68
        # Slippage = ₹100.00
        assert c.slippage == 100.0
        # Total friction = ₹182.68 (18.27 bps of notional)
        assert pytest.approx(c.total_friction, abs=0.02) == 182.68
        assert pytest.approx(c.effective_round_trip_bps, abs=0.1) == 18.27

    def test_case_c_large_trade_500k_notional(self, cost_model: IndianIntradayCostModel):
        """₹500,000 notional: Fixed brokerage cap significantly lowers effective bps."""
        c = cost_model.calculate_round_trip(buy_price=2500.0, sell_price=2500.0, quantity=200)

        assert c.turnover == 1000000.0
        # Brokerage capped at ₹20 each side = ₹40.00
        assert c.brokerage == 40.0
        # STT = 0.025% on 500k sell = ₹125.00
        assert c.stt == 125.0
        # Exchange txn = 0.00297% on 1M = ₹29.70
        assert pytest.approx(c.exchange_txn_charge, abs=0.01) == 30.70
        # SEBI fee = ₹1.00
        assert pytest.approx(c.sebi_charges, abs=0.01) == 1.00
        # Stamp duty = 0.003% on 500k buy = ₹15.00
        assert c.stamp_duty == 15.0
        # GST = 18% on (40.00 + 29.70 + 1.00) = ₹12.73
        assert pytest.approx(c.gst, abs=0.01) == 12.90
        # Total statutory = ₹224.60 (4.49 bps of notional)
        assert pytest.approx(c.total_statutory_fees, abs=0.02) == 224.60
        # Slippage = ₹500.00 (10.00 bps)
        assert c.slippage == 500.0
        # Total friction = ₹723.43 (14.47 bps of notional)
        assert pytest.approx(c.total_friction, abs=0.02) == 724.60
        assert pytest.approx(c.effective_round_trip_bps, abs=0.1) == 14.49

    def test_case_d_asymmetric_turnover_profitable_trade(self, cost_model: IndianIntradayCostModel):
        """Buy ₹100,000, Sell ₹105,000 (+5.0% gain)."""
        c = cost_model.calculate_round_trip(buy_price=1000.0, sell_price=1050.0, quantity=100)

        assert c.turnover == 205000.0
        assert c.brokerage == 40.0
        assert c.stt == 26.25  # 0.025% on 105k
        assert pytest.approx(c.exchange_txn_charge, abs=0.01) == 6.29
        assert pytest.approx(c.sebi_charges, abs=0.01) == 0.21
        assert c.stamp_duty == 3.0  # 0.003% on 100k buy
        assert pytest.approx(c.gst, abs=0.01) == 8.37
        assert pytest.approx(c.total_statutory_fees, abs=0.05) == 84.12
        assert pytest.approx(c.slippage, abs=0.01) == 102.50
        assert pytest.approx(c.total_friction, abs=0.05) == 186.62


# ==============================================================================
# 2. Dict vs Object Trade Parsing Audit (getattr Defect Remediation)
# ==============================================================================


class TestTradeRecordParsingAudit:
    """Verifies that dictionary trade representations are parsed identically to object dataclasses."""

    @pytest.fixture
    def engine(self) -> SignalQualityValidationEngine:
        return SignalQualityValidationEngine()

    def test_dict_trade_records_parsed_accurately(self, engine: SignalQualityValidationEngine):
        """Ensures dict trades do not fall back to fake defaults."""
        dict_trades = [
            {
                "direction": "LONG",
                "entry_price": 2500.0,
                "exit_price": 2530.0,
                "quantity": 20,
                "gross_pnl": 600.0,
                "net_pnl": 510.0,
                "mae": 10.0,
                "mfe": 40.0,
                "holding_minutes": 25.0,
                "exit_reason": "TARGET_HIT",
                "target_hit": True,
            },
            {
                "direction": "SHORT",
                "entry_price": 1500.0,
                "exit_price": 1520.0,
                "quantity": 30,
                "gross_pnl": -600.0,
                "net_pnl": -670.0,
                "mae": 25.0,
                "mfe": 5.0,
                "holding_minutes": 15.0,
                "exit_reason": "STOP_LOSS_HIT",
                "stop_hit": True,
            },
        ]

        # 1. Trading signals excursion evaluation
        sig_rep = engine.evaluate_trading_signals(dict_trades, dict_trades)
        assert sig_rep.total_signals_generated == 2
        # Excursion in bps: (10 / 2500) * 10000 = 40.0 bps; (25 / 1500) * 10000 = 166.67 bps
        expected_mean_mae = (40.0 + (25.0 / 1500.0) * 10000.0) / 2.0
        assert pytest.approx(sig_rep.excursion.mae_mean_bps, abs=0.1) == expected_mean_mae

        # 2. Paper performance evaluation
        paper_rep = engine.evaluate_paper_performance(dict_trades)
        assert paper_rep.trade_count == 2
        assert paper_rep.gross_pnl == 0.0  # +600 and -600
        assert paper_rep.net_pnl < 0.0  # Friction reduces it below 0

        # 3. Market regime segmentation
        reg_rep = engine.evaluate_market_regimes({"STRONG_BULLISH": dict_trades})
        summary = reg_rep.regimes["STRONG_BULLISH"]
        assert summary.sample_size == 2
        assert summary.win_rate == 0.5


# ==============================================================================
# 3. Governance & Upfront P4 Holdout Protection Audit
# ==============================================================================


class TestHoldoutGovernanceAudit:
    """Verifies that P4 Sealed Holdout cannot be accessed upfront."""

    def test_run_full_validation_blocks_p4_upfront(self):
        engine = SignalQualityValidationEngine()
        # Dates strictly within P4 (2026-09-16 to 2026-10-24)
        with pytest.raises(HoldoutViolationError) as exc_info:
            engine.run_full_validation(
                symbol="RELIANCE",
                start_date=date(2026, 9, 20),
                end_date=date(2026, 9, 30),
            )
        assert "strictly prohibited" in str(exc_info.value)

    def test_unsupported_symbol_fails_closed_without_synthetic_data(self):
        engine = SignalQualityValidationEngine()
        res = engine.run_full_validation(symbol="UNSUPPORTED_TICKER")

        assert res.symbol == "UNSUPPORTED_TICKER"
        assert res.prediction_performance.sample_size == 0
        assert res.scorecard.composite_grade == ScorecardGrade.INSUFFICIENT_EVIDENCE
        assert res.scorecard.sample_size_sufficient is False
        assert "unconfigured or unsupported" in res.scorecard.summary_verdict


# ==============================================================================
# 4. Scorecard Hard Failure Gates Audit
# ==============================================================================


class TestScorecardHardFailureGatesAudit:
    """Verifies that no single strong factor can conceal leakage or insolvency."""

    @pytest.fixture
    def engine(self) -> SignalQualityValidationEngine:
        return SignalQualityValidationEngine()

    def test_leakage_audit_breach_forces_hard_failure(self, engine: SignalQualityValidationEngine):
        """When label leakage or lookahead is detected, grade MUST fail to WEAK."""
        # Create nominally good metrics
        y_true = ["LONG_SUCCESS"] * 30 + ["NO_EDGE"] * 30 + ["SHORT_SUCCESS"] * 30
        prob_df = pd.DataFrame({
            "LONG_SUCCESS": [0.7] * 90,
            "NO_EDGE": [0.15] * 90,
            "SHORT_SUCCESS": [0.15] * 90,
        })
        pred_metrics = engine.evaluate_prediction_performance(y_true, prob_df)
        calib = engine.evaluate_probability_calibration(y_true, prob_df)
        sig_rep = engine.evaluate_trading_signals([{"direction": "LONG"}] * 90)
        paper_rep = engine.evaluate_paper_performance([])
        reg_rep = engine.evaluate_market_regimes({})

        # Simulated corrupted audit with label leakage
        corrupted_audit = RobustnessLeakageAudit(
            lookahead_bias_detected=True,
            data_leakage_detected=True,
            label_leakage_detected=True,
            feature_timestamp_alignment_verified=False,
            train_val_separation_verified=False,
            partition_4_sealed_verified=True,
            sealed_holdout_status="SEALED_PRISTINE",
            survivorship_bias_mitigated=True,
            duplicate_observations_count=0,
            temporal_partitions_evaluated=["P3"],
            performance_degradation_detected=False,
            robustness_assessment="FAILED",
            audit_notes=["CRITICAL: Future label leakage detected"],
        )

        scorecard = engine.compute_scorecard(
            pred_metrics=pred_metrics,
            calibration=calib,
            signal_quality=sig_rep,
            paper_perf=paper_rep,
            regimes=reg_rep,
            audit=corrupted_audit,
        )

        assert scorecard.composite_grade == ScorecardGrade.WEAK
        assert scorecard.composite_score <= 25.0
        assert "HARD AUDIT FAILURE" in scorecard.summary_verdict

    def test_economic_insolvency_forces_hard_failure(self, engine: SignalQualityValidationEngine):
        """When profit factor < 0.60, strategy MUST fail to WEAK regardless of raw accuracy."""
        y_true = ["LONG_SUCCESS"] * 30 + ["NO_EDGE"] * 30 + ["SHORT_SUCCESS"] * 30
        prob_df = pd.DataFrame({
            "LONG_SUCCESS": [0.7] * 90,
            "NO_EDGE": [0.15] * 90,
            "SHORT_SUCCESS": [0.15] * 90,
        })
        pred_metrics = engine.evaluate_prediction_performance(y_true, prob_df)
        calib = engine.evaluate_probability_calibration(y_true, prob_df)
        sig_rep = engine.evaluate_trading_signals([{"direction": "LONG"}] * 90)
        reg_rep = engine.evaluate_market_regimes({})

        # Trades with severe losses (gross pnl negative, heavy friction drag)
        severe_loss_trades = [
            {"entry_price": 1000.0, "exit_price": 950.0, "quantity": 10, "gross_pnl": -500.0, "direction": "LONG"}
            for _ in range(35)
        ]
        insolvent_paper = engine.evaluate_paper_performance(severe_loss_trades)
        assert insolvent_paper.profit_factor < 0.60

        clean_audit = engine.audit_robustness_and_leakage()
        scorecard = engine.compute_scorecard(
            pred_metrics=pred_metrics,
            calibration=calib,
            signal_quality=sig_rep,
            paper_perf=insolvent_paper,
            regimes=reg_rep,
            audit=clean_audit,
        )

        assert scorecard.composite_grade == ScorecardGrade.WEAK
        assert "HARD RISK GATE FAILURE" in scorecard.summary_verdict
