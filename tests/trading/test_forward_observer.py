"""Unit tests for RecommendationForwardObserver."""

from datetime import datetime, timezone
import pytest

from trading.recommendation.forward_observer import (
    ForwardOutcomeRecord,
    ForwardOutcomeStatus,
    ObservationSessionSummary,
    RecommendationForwardObserver,
)
from trading.recommendation.models import (
    PredictionSnapshot,
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.service import LiveRecommendationService


@pytest.fixture
def service() -> LiveRecommendationService:
    return LiveRecommendationService(reference_capital=100_000.0, risk_per_trade_pct=0.01)


@pytest.fixture
def sample_buy_recommendation(service: LiveRecommendationService) -> RecommendationRecord:
    market_data = {
        "ltp": 1000.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "regime_confidence": 0.85,
        "atr": 10.0,
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.72,
        "calibrated_probability": 0.70,
        "is_calibrated": True,
        "expected_return": 0.025,
        "directional_edge": "LONG",
        "prediction_uncertainty": 0.008,
        "model_name": "phase9-logistic-v1",
        "model_version": "v1.0",
    }
    risk_ctx = {
        "kill_switch_state": "INACTIVE",
        "daily_loss_pct": 0.005,
    }
    return service.evaluate_live_opportunity(
        symbol="RELIANCE",
        market_data=market_data,
        prediction_data=pred_data,
        risk_context=risk_ctx,
    )


@pytest.fixture
def sample_short_recommendation(service: LiveRecommendationService) -> RecommendationRecord:
    market_data = {
        "ltp": 2000.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BEARISH",
        "regime_confidence": 0.80,
        "atr": 20.0,
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.68,
        "calibrated_probability": 0.65,
        "is_calibrated": True,
        "expected_return": 0.025,
        "directional_edge": "SHORT",
        "prediction_uncertainty": 0.008,
        "model_name": "phase9-logistic-v1",
        "model_version": "v1.0",
    }
    risk_ctx = {
        "kill_switch_state": "INACTIVE",
        "daily_loss_pct": 0.005,
    }
    return service.evaluate_live_opportunity(
        symbol="TCS",
        market_data=market_data,
        prediction_data=pred_data,
        risk_context=risk_ctx,
    )


def test_buy_recommendation_entry_and_target_hit(sample_buy_recommendation: RecommendationRecord):
    observer = RecommendationForwardObserver(roundtrip_cost_bps=14.0, slippage_bps=2.0)
    entry_p = sample_buy_recommendation.entry_price
    t1_p = sample_buy_recommendation.target_1

    subsequent_candles = [
        {"timestamp": "2026-11-11T09:45:00+00:00", "open": entry_p + 2.0, "high": entry_p + 5.0, "low": entry_p - 2.0, "close": entry_p + 1.0},  # Touches entry
        {"timestamp": "2026-11-11T10:00:00+00:00", "open": entry_p + 1.0, "high": entry_p + 10.0, "low": entry_p - 1.0, "close": entry_p + 8.0},
        {"timestamp": "2026-11-11T10:15:00+00:00", "open": entry_p + 8.0, "high": t1_p + 5.0, "low": entry_p + 5.0, "close": t1_p},  # Hits Target 1
    ]

    outcome = observer.track_recommendation(sample_buy_recommendation, subsequent_candles)
    assert outcome.entry_reached is True
    assert outcome.entry_time == "2026-11-11T09:45:00+00:00"
    assert outcome.outcome_status == ForwardOutcomeStatus.FILLED_TARGET_1_HIT
    assert outcome.exit_price == t1_p
    assert outcome.gross_pnl_pct > 0.0
    assert outcome.net_pnl_pct > 0.0
    assert outcome.realized_r_multiple >= 1.5
    assert outcome.same_candle_dual_touch is False


def test_short_recommendation_entry_and_sl_hit(sample_short_recommendation: RecommendationRecord):
    observer = RecommendationForwardObserver()
    entry_p = sample_short_recommendation.entry_price
    sl_p = sample_short_recommendation.stop_loss_price

    subsequent_candles = [
        {"timestamp": "2026-11-11T09:45:00+00:00", "open": entry_p - 2.0, "high": entry_p + 3.0, "low": entry_p - 5.0, "close": entry_p},  # Touches entry
        {"timestamp": "2026-11-11T10:00:00+00:00", "open": entry_p, "high": sl_p + 5.0, "low": entry_p - 2.0, "close": sl_p},  # Breaches SL
    ]

    outcome = observer.track_recommendation(sample_short_recommendation, subsequent_candles)
    assert outcome.entry_reached is True
    assert outcome.outcome_status == ForwardOutcomeStatus.FILLED_SL_HIT
    assert outcome.exit_price == sl_p
    assert outcome.gross_pnl_pct < 0.0
    assert outcome.realized_r_multiple <= -1.0


def test_unfilled_recommendation_expires(sample_buy_recommendation: RecommendationRecord):
    observer = RecommendationForwardObserver()
    entry_p = sample_buy_recommendation.entry_price

    subsequent_candles = [
        {"timestamp": "2026-11-11T09:45:00+00:00", "open": entry_p + 10.0, "high": entry_p + 25.0, "low": entry_p + 5.0, "close": entry_p + 20.0},  # Never touches entry
        {"timestamp": "2026-11-11T10:00:00+00:00", "open": entry_p + 20.0, "high": entry_p + 30.0, "low": entry_p + 15.0, "close": entry_p + 28.0},
    ]

    outcome = observer.track_recommendation(sample_buy_recommendation, subsequent_candles)
    assert outcome.entry_reached is False
    assert outcome.outcome_status == ForwardOutcomeStatus.UNFILLED_EXPIRED
    assert outcome.gross_pnl_pct == 0.0
    assert outcome.net_pnl_pct == 0.0


def test_same_candle_dual_touch_ambiguity_handled_explicitly(sample_buy_recommendation: RecommendationRecord):
    observer = RecommendationForwardObserver()
    entry_p = sample_buy_recommendation.entry_price
    sl_p = sample_buy_recommendation.stop_loss_price
    t1_p = sample_buy_recommendation.target_1

    subsequent_candles = [
        {"timestamp": "2026-11-11T09:45:00+00:00", "open": entry_p, "high": entry_p + 2.0, "low": entry_p - 2.0, "close": entry_p},  # Entry filled
        {"timestamp": "2026-11-11T10:00:00+00:00", "open": entry_p, "high": t1_p + 5.0, "low": sl_p - 5.0, "close": entry_p},   # High touches Target 1 AND Low breaches SL!
    ]

    outcome = observer.track_recommendation(sample_buy_recommendation, subsequent_candles)
    assert outcome.entry_reached is True
    assert outcome.same_candle_dual_touch is True
    assert outcome.outcome_status == ForwardOutcomeStatus.SAME_CANDLE_DUAL_TOUCH
    assert "Ambiguous: Both Stop-Loss" in outcome.notes
    assert outcome.exit_price == sample_buy_recommendation.stop_loss_price  # Conservatively treated with capital preservation


def test_session_evaluation_and_report_generation(
    sample_buy_recommendation: RecommendationRecord,
    sample_short_recommendation: RecommendationRecord,
):
    observer = RecommendationForwardObserver()
    b_entry = sample_buy_recommendation.entry_price
    b_t1 = sample_buy_recommendation.target_1
    candles_win = [
        {"timestamp": "2026-11-11T09:45:00+00:00", "open": b_entry, "high": b_entry + 2.0, "low": b_entry - 2.0, "close": b_entry},
        {"timestamp": "2026-11-11T10:00:00+00:00", "open": b_entry, "high": b_t1 + 2.0, "low": b_entry, "close": b_t1},
    ]

    s_entry = sample_short_recommendation.entry_price
    s_sl = sample_short_recommendation.stop_loss_price
    candles_loss = [
        {"timestamp": "2026-11-11T09:45:00+00:00", "open": s_entry, "high": s_entry + 2.0, "low": s_entry - 2.0, "close": s_entry},
        {"timestamp": "2026-11-11T10:00:00+00:00", "open": s_entry, "high": s_sl + 5.0, "low": s_entry - 2.0, "close": s_sl},
    ]

    recs_with_candles = [
        (sample_buy_recommendation, candles_win),
        (sample_short_recommendation, candles_loss),
    ]

    records, summary = observer.evaluate_session(
        recs_with_candles,
        session_id="OBS-TEST-20261111",
        start_time="2026-11-11T09:30:00+00:00",
        end_time="2026-11-11T10:15:00+00:00",
        symbols_observed=["RELIANCE", "TCS"],
        data_rejections=0,
    )

    assert len(records) == 2
    assert summary.total_predictions == 2
    assert summary.buy_recommendations == 1
    assert summary.short_recommendations == 1
    assert summary.overall_trades_filled == 2
    assert summary.overall_wins == 1
    assert summary.overall_losses == 1
    assert summary.overall_win_rate == 0.50
    assert summary.live_broker_locked is True
    assert summary.broker_orders_dispatched == 0

    markdown = observer.render_markdown_report(summary)
    assert "# STOCK_BOT Live Market Observation & Prediction Validation Report" in markdown
    assert "OBS-TEST-20261111" in markdown
    assert "live_broker_locked=True" in markdown
    assert "broker_orders_dispatched=0" in markdown
