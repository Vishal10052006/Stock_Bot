"""
tests/trading/test_decision_support_system.py

Comprehensive End-to-End Decision Support System Validation Suite.
Directly verifies that STOCK_BOT answers all seven mandatory product questions:

1. Which stocks are worth considering?
2. What is the predicted direction and expected return?
3. How reliable is the prediction?
4. What is the downside risk?
5. What is the suggested entry, invalidation, and exit framework?
6. Is the opportunity attractive after realistic transaction costs?
7. When should the system recommend NO TRADE?

Enforces:
- Zero automated broker orders (broker_orders_dispatched == 0).
- Physical live broker lock (live_broker_locked == True).
- 11-instrument universe support.
- Realistic statutory delivery fee decomposition.
"""

from __future__ import annotations

import datetime
from zoneinfo import ZoneInfo
import pytest

from trading.accounting.trade_accounting import (
    DeliveryFeeSchedule,
    compute_delivery_trade_accounting,
)
from trading.observation.universe import FULL_11_INSTRUMENT_UNIVERSE
from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.service import LiveRecommendationService

IST = ZoneInfo("Asia/Kolkata")


@pytest.fixture
def recommendation_service() -> LiveRecommendationService:
    """Fixture providing initialized recommendation service with standard parameters."""
    return LiveRecommendationService(
        reference_capital=100_000.0,
        risk_per_trade_pct=0.01,  # 1% risk per trade (₹1,000 max loss)
        min_risk_reward=1.5,
        fee_bps=25.5,  # Statutory delivery fee estimate for ₹50k scrip
        slippage_bps=5.0,
    )


# ==============================================================================
# TEST 1: CORE PRODUCT QUESTIONS 1-5 (VALID OPPORTUNITY GENERATION)
# ==============================================================================
def test_decision_support_answers_questions_1_to_5_for_valid_opportunity(recommendation_service):
    """
    Verify system answers Questions 1 to 5 for a high-quality trading setup:
    1. Which stock? (RELIANCE)
    2. Direction & Return? (BUY, +2.5% expected return)
    3. Reliability? (Calibrated probability, uncertainty)
    4. Downside risk? (ATR-cushioned stop loss, downside probability)
    5. Entry, Invalidation & Exit framework? (Entry zone, multi-targets, invalidation conditions)
    """
    now = datetime.datetime(2026, 11, 23, 9, 30, 0, tzinfo=IST)

    market_data = {
        "ltp": 2500.0,
        "freshness_state": "LIVE_VERIFIED",
        "news_risk_status": "CLEAR",
        "market_regime": "TRENDING_BULLISH",
        "regime_confidence": 0.85,
        "atr": 25.0,
        "vwap": 2495.0,
        "ema_20": 2490.0,
        "ema_50": 2470.0,
        "rsi": 58.0,  # Healthy momentum, not exhausted
    }

    prediction_data = {
        "model_name": "C1_Ridge_Regressor",
        "model_version": "v2.5-prod",
        "horizon": "5d",
        "directional_edge": "LONG",
        "raw_probability": 0.65,
        "calibrated_probability": 0.63,
        "is_calibrated": True,
        "expected_return": 0.025,  # +2.50% expected return
        "prediction_uncertainty": 0.008,  # Low uncertainty (< 0.025)
    }

    rec: RecommendationRecord = recommendation_service.evaluate_live_opportunity(
        symbol="RELIANCE",
        market_data=market_data,
        prediction_data=prediction_data,
        now=now,
    )

    # Question 1: Which stock?
    assert rec.symbol == "RELIANCE"
    assert rec.symbol in FULL_11_INSTRUMENT_UNIVERSE

    # Question 2: Predicted direction and expected return?
    assert rec.recommended_direction == RecommendationDirection.BUY
    assert rec.expected_return == 0.025

    # Question 3: How reliable is the prediction?
    assert rec.probability_calibrated is True
    assert rec.directional_probability == 0.63
    assert rec.prediction_uncertainty == 0.008

    # Question 4: What is the downside risk?
    # Max loss strictly capped at 1% of reference capital (₹1,000)
    assert rec.estimated_max_loss <= 1000.0
    assert rec.stop_loss_price < rec.entry_price

    # Question 5: Suggested entry, invalidation, and exit framework?
    assert rec.entry_zone_low <= rec.entry_price <= rec.entry_zone_high
    assert rec.target_1 > rec.entry_price
    assert rec.target_2 > rec.target_1
    assert rec.expected_risk_reward >= 1.5
    assert len(rec.invalidation_conditions) > 0

    # Safety Invariant: NEVER submit automated orders
    assert rec.live_broker_locked is True
    assert rec.broker_orders_dispatched == 0
    assert "HUMAN REVIEW REQUIRED" in rec.label


# ==============================================================================
# TEST 2: CORE PRODUCT QUESTION 6 (REALISTIC TRANSACTION COST ATTRACTIVENESS)
# ==============================================================================
def test_decision_support_answers_question_6_after_realistic_transaction_costs():
    """
    Verify system answers Question 6:
    Is the expected opportunity attractive after realistic delivery transaction costs?
    Decomposes STT (20 bps), Stamp duty (1.5 bps), Exchange (0.69 bps), SEBI (0.02 bps),
    GST (18%), and DP charge (₹15.93 per scrip debit).
    """
    fee_sched = DeliveryFeeSchedule()
    capital_allocated = 50_000.0  # ₹50,000 for top-1 of top-2 portfolio

    # Expected gross move: +2.50% (+250.0 bps)
    entry_price = 2500.0
    expected_exit = 2562.50  # +2.5%

    accounting = compute_delivery_trade_accounting(
        symbol="RELIANCE",
        direction="BUY",
        timestamp_entry="2026-11-23T09:30:00+05:30",
        timestamp_exit="2026-11-26T15:30:00+05:30",
        benchmark_entry_price=entry_price,
        actual_entry_price=2500.50,  # 2.0 bps adverse entry slippage
        benchmark_exit_price=expected_exit,
        actual_exit_price=2562.00,  # ~2.0 bps adverse exit slippage
        capital_allocated=capital_allocated,
        fee_schedule=fee_sched,
    )

    # Statutory Non-DP Floor is 22.34 bps
    assert round(fee_sched.statutory_non_dp_bps, 2) == 22.34

    # DP charge is ₹15.93 / ₹50,000 = 3.186 bps
    assert round(accounting.dp_charge_bps, 3) == 3.186

    # Total statutory + broker cost is ~25.52 bps
    assert round(accounting.total_statutory_and_broker_bps, 2) == 25.52

    # Slippage is ~4.0 bps total
    assert round(accounting.total_slippage_bps, 1) == 4.0

    # Net Realized P&L is +250.0 - 29.52 = +220.48 bps (+2.20%)
    assert accounting.net_realized_pnl_bps > 0
    assert round(accounting.net_realized_pnl_pct * 100.0, 2) == 2.20
    assert accounting.net_realized_win is True


# ==============================================================================
# TEST 3: CORE PRODUCT QUESTION 7 (NO TRADE CONDITIONAL INTERLOCKS)
# ==============================================================================
@pytest.mark.parametrize(
    "condition_name,override_market,override_pred,expected_reason_substr",
    [
        (
            "Stale Market Data",
            {"freshness_state": "STALE"},
            {},
            "Stale or disconnected market feed",
        ),
        (
            "High Impact News Risk Gate",
            {"news_risk_status": "BLOCK_HIGH_IMPACT_NEWS"},
            {},
            "M3 News Risk Gate active",
        ),
        (
            "RSI Breakout Chase Exhaustion",
            {"rsi": 75.0},
            {"directional_edge": "LONG", "raw_probability": 0.65},
            "Entry timing risk: Symbol overbought",
        ),
        (
            "No Directional Edge Detected",
            {},
            {"directional_edge": "NO_EDGE", "raw_probability": 0.50},
            "No directional edge detected",
        ),
        (
            "Directional Probability Below Hurdle",
            {},
            {"directional_edge": "LONG", "raw_probability": 0.52},  # < 0.55 hurdle
            "Insufficient directional edge",
        ),
        (
            "High Prediction Uncertainty",
            {},
            {"directional_edge": "LONG", "raw_probability": 0.65, "prediction_uncertainty": 0.035},  # > 0.025
            "Prediction uncertainty",
        ),
    ],
)
def test_decision_support_answers_question_7_recommends_no_trade(
    recommendation_service,
    condition_name,
    override_market,
    override_pred,
    expected_reason_substr,
):
    """
    Verify system answers Question 7:
    When should the system recommend NO TRADE?
    Guarantees fail-closed behavior on data stale, news gate, exhaustion, or low edge.
    """
    now = datetime.datetime(2026, 11, 23, 10, 0, 0, tzinfo=IST)

    base_market = {
        "ltp": 1500.0,
        "freshness_state": "LIVE_VERIFIED",
        "news_risk_status": "CLEAR",
        "market_regime": "SIDEWAYS_CONSOLIDATION",
        "regime_confidence": 0.70,
        "atr": 15.0,
        "vwap": 1500.0,
        "ema_20": 1500.0,
        "ema_50": 1495.0,
        "rsi": 50.0,
    }
    base_market.update(override_market)

    base_pred = {
        "model_name": "C1_Ridge_Regressor",
        "model_version": "v2.5-prod",
        "horizon": "5d",
        "directional_edge": "LONG",
        "raw_probability": 0.62,
        "is_calibrated": False,
        "expected_return": 0.018,
        "prediction_uncertainty": 0.010,
    }
    base_pred.update(override_pred)

    rec = recommendation_service.evaluate_live_opportunity(
        symbol="TCS",
        market_data=base_market,
        prediction_data=base_pred,
        now=now,
    )

    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert any(expected_reason_substr in s for s in rec.supporting_evidence) or expected_reason_substr in rec.risk_reason_code
    assert rec.suggested_quantity == 0.0
    assert rec.estimated_capital_required == 0.0
    assert rec.broker_orders_dispatched == 0
    assert rec.live_broker_locked is True


# ==============================================================================
# TEST 4: 11-INSTRUMENT UNIVERSE EVALUATION BREADTH
# ==============================================================================
def test_decision_support_evaluates_across_full_11_universe(recommendation_service):
    """Verify decision-support evaluates all 11 instruments deterministically."""
    now = datetime.datetime(2026, 11, 23, 11, 0, 0, tzinfo=IST)

    for sym in FULL_11_INSTRUMENT_UNIVERSE:
        market_data = {
            "ltp": 1000.0,
            "freshness_state": "LIVE_VERIFIED",
            "news_risk_status": "CLEAR",
            "market_regime": "SIDEWAYS",
            "atr": 10.0,
            "vwap": 1000.0,
            "ema_20": 1000.0,
            "ema_50": 995.0,
            "rsi": 50.0,
        }
        # In sideways market with no model edge, all instruments cleanly produce NO_TRADE
        pred_data = {
            "model_name": "EnsemblePredictor",
            "model_version": "v2.5",
            "directional_edge": "NO_EDGE",
            "raw_probability": 0.50,
            "is_calibrated": True,
            "expected_return": 0.0,
            "prediction_uncertainty": 0.01,
        }

        rec = recommendation_service.evaluate_live_opportunity(
            symbol=sym,
            market_data=market_data,
            prediction_data=pred_data,
            now=now,
        )

        assert rec.symbol == sym
        assert rec.recommended_direction == RecommendationDirection.NO_TRADE
        assert rec.broker_orders_dispatched == 0
        assert rec.live_broker_locked is True
