"""Focused Unit & Regression Test Suite for Prediction Reliability Improvements.

Verifies:
1. Economic edge hurdle rejection when net return after 14 bps friction is negative.
2. Factual, non-contradictory abstention reason string when directional_edge == NO_EDGE.
3. Entry timing protection: overbought RSI (>= 72.0) rejected for BUY; oversold (<= 28.0) rejected for SHORT.
4. Sector cluster concentration defense: rejects second stock in same sector cluster.
5. Historical reliability evaluator execution, metrics, and failure classifications.
6. Non-negotiable safety: Partition 4 (2026-09-16 to 2026-10-24) remains unaccessed and SEALED_PRISTINE.
"""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from analysis.prediction_reliability_auditor import (
    FailureClassification,
    HistoricalEvaluationRecord,
    PredictionReliabilityAuditor,
)
from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_END,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
)
from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.service import LiveRecommendationService
from trading.risk.contracts import RiskReasonCode


@pytest.fixture
def rec_service() -> LiveRecommendationService:
    return LiveRecommendationService(
        reference_capital=100_000.0,
        risk_per_trade_pct=0.01,
        min_risk_reward=1.5,
        fee_bps=5.0,
        slippage_bps=2.0,
    )


def test_economic_edge_hurdle_rejects_negative_expectancy(rec_service: LiveRecommendationService) -> None:
    """Verifies that opportunities with expected return below 14 bps friction are rejected with NO_TRADE."""
    market_data = {
        "ltp": 1000.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "atr": 10.0,
        "vwap": 998.0,
        "ema_20": 995.0,
        "rsi": 55.0,
        "news_risk_status": "CLEAR",
    }
    # Expected return is tiny (+0.0005 = +5 bps), which is below 12-14 bps friction
    pred_data = {
        "raw_probability": 0.65,
        "calibrated_probability": 0.62,
        "is_calibrated": True,
        "expected_return": 0.0005,  # 5 bps
        "directional_edge": "LONG",
        "prediction_uncertainty": 0.010,
    }
    risk_ctx = {"kill_switch_state": "INACTIVE", "daily_loss_pct": 0.0}

    rec = rec_service.evaluate_live_opportunity(
        symbol="RELIANCE",
        market_data=market_data,
        prediction_data=pred_data,
        risk_context=risk_ctx,
    )

    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Economic edge hurdle failed" in rec.supporting_evidence[0]
    assert "below cost hurdle" in rec.supporting_evidence[0]
    assert rec.risk_reason_code == RiskReasonCode.INVALID_REWARD_RISK.value


def test_no_edge_abstention_reason_is_clear_and_factual(rec_service: LiveRecommendationService) -> None:
    """Verifies that NO_EDGE abstention reasons no longer emit contradictory 'prob=1.00 < hurdle=0.55'."""
    market_data = {
        "ltp": 2500.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "SIDEWAYS",
        "atr": 25.0,
        "rsi": 50.0,
    }
    pred_data = {
        "raw_probability": 1.0,
        "calibrated_probability": 1.0,
        "is_calibrated": True,
        "directional_edge": "NO_EDGE",
        "expected_return": 0.0,
        "prediction_uncertainty": 0.010,
    }

    rec = rec_service.evaluate_live_opportunity(
        symbol="RELIANCE",
        market_data=market_data,
        prediction_data=pred_data,
    )

    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    # Must NOT state prob < hurdle when prob is 1.00
    assert "prob=1.00 < hurdle" not in rec.supporting_evidence[0]
    assert "No directional edge detected" in rec.supporting_evidence[0]


def test_overbought_rsi_rejected_for_buy_prevents_poor_timing(rec_service: LiveRecommendationService) -> None:
    """Verifies that buying at extreme overbought levels (RSI >= 72) is rejected to prevent 1-bar stop-outs."""
    market_data = {
        "ltp": 1500.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "atr": 15.0,
        "vwap": 1480.0,
        "ema_20": 1475.0,
        "rsi": 76.5,  # Overbought extension
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.70,
        "calibrated_probability": 0.68,
        "is_calibrated": True,
        "expected_return": 0.015,
        "directional_edge": "LONG",
        "prediction_uncertainty": 0.008,
    }

    rec = rec_service.evaluate_live_opportunity(
        symbol="INFY",
        market_data=market_data,
        prediction_data=pred_data,
    )

    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Entry timing risk" in rec.supporting_evidence[0]
    assert "overbought" in rec.supporting_evidence[0]


def test_oversold_rsi_rejected_for_short_prevents_poor_timing(rec_service: LiveRecommendationService) -> None:
    """Verifies that shorting at extreme oversold levels (RSI <= 28) is rejected to prevent immediate bounce stop-outs."""
    market_data = {
        "ltp": 1500.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BEARISH",
        "atr": 15.0,
        "vwap": 1520.0,
        "ema_20": 1530.0,
        "rsi": 24.0,  # Oversold extension
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.70,
        "calibrated_probability": 0.68,
        "is_calibrated": True,
        "expected_return": -0.015,
        "directional_edge": "SHORT",
        "prediction_uncertainty": 0.008,
    }

    rec = rec_service.evaluate_live_opportunity(
        symbol="INFY",
        market_data=market_data,
        prediction_data=pred_data,
    )

    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Entry timing risk" in rec.supporting_evidence[0]
    assert "oversold" in rec.supporting_evidence[0]


def test_sector_cluster_concentration_gating(rec_service: LiveRecommendationService) -> None:
    """Verifies that second banking recommendation is rejected when BANKING sector already active."""
    market_data = {
        "ltp": 1050.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "atr": 10.0,
        "vwap": 1045.0,
        "ema_20": 1040.0,
        "rsi": 58.0,
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.72,
        "calibrated_probability": 0.69,
        "is_calibrated": True,
        "expected_return": 0.018,
        "directional_edge": "LONG",
        "prediction_uncertainty": 0.008,
    }
    # Portfolio already holds an active BANKING trade
    risk_ctx = {
        "kill_switch_state": "INACTIVE",
        "daily_loss_pct": 0.0,
        "active_sectors": ["BANKING"],
    }

    rec = rec_service.evaluate_live_opportunity(
        symbol="ICICIBANK",  # Mapped to BANKING sector
        market_data=market_data,
        prediction_data=pred_data,
        risk_context=risk_ctx,
    )

    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Sector cluster limit reached" in rec.supporting_evidence[0]
    assert rec.risk_reason_code == RiskReasonCode.SECTOR_EXPOSURE_LIMIT.value


def test_prediction_reliability_auditor_dataset_and_metrics() -> None:
    """Verifies that the Historical Prediction Reliability Auditor computes full metrics without errors."""
    auditor = PredictionReliabilityAuditor()
    records = auditor.build_evaluation_dataset()
    assert len(records) > 0

    summary = auditor.generate_full_audit_summary()
    assert "total_records_evaluated" in summary
    assert summary["total_records_evaluated"] == len(records)
    assert "directional_metrics" in summary
    assert "trading_metrics" in summary
    assert "statistical_metrics" in summary
    assert "failure_classification" in summary
    assert "root_causes" in summary

    # Verify no Partition 4 leakage occurred in any evaluated record
    for r in records:
        ts = r.prediction_timestamp
        if ts:
            assert not ("2026-09-16" <= ts[:10] <= "2026-10-24"), f"Partition 4 leakage detected: {ts}"


def test_partition_4_sealed_pristine_guard() -> None:
    """Verifies that HoldoutGuard strictly prevents any research or tuning access to Partition 4."""
    with pytest.raises(HoldoutViolationError):
        HoldoutGuard.check_access(
            start=SEALED_HOLDOUT_START,
            end=SEALED_HOLDOUT_END,
            workflow_mode=ResearchWorkflowMode.PARAMETER_TUNING,
        )
