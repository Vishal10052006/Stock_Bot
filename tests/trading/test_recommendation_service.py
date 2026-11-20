"""Unit tests for the Live Recommendation Engine and Storage."""

from datetime import datetime, timezone
import pytest

from trading.recommendation.models import (
    PredictionSnapshot,
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.recommendation.service import LiveRecommendationService
from trading.recommendation.store import RecommendationStore


@pytest.fixture
def service():
    return LiveRecommendationService(reference_capital=100_000.0, risk_per_trade_pct=0.01)


@pytest.fixture
def temp_store(tmp_path):
    return RecommendationStore(storage_dir=tmp_path / "recommendations")


def test_live_recommendation_buy_happy_path(service):
    market_data = {
        "ltp": 500.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "regime_confidence": 0.85,
        "atr": 5.0,
        "vwap": 498.0,
        "ema_20": 495.0,
        "rsi": 58.0,
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.72,
        "calibrated_probability": 0.68,
        "is_calibrated": True,
        "expected_return": 0.012,
        "directional_edge": "LONG",
        "prediction_uncertainty": 0.008,
        "model_name": "EnsemblePredictor",
        "model_version": "v2.0-calibrated",
    }
    risk_ctx = {
        "kill_switch_state": "INACTIVE",
        "daily_loss_pct": 0.005,
    }

    rec = service.evaluate_live_opportunity(
        symbol="RELIANCE",
        market_data=market_data,
        prediction_data=pred_data,
        risk_context=risk_ctx,
    )

    assert rec.symbol == "RELIANCE"
    assert rec.exchange == "NSE"
    assert rec.recommended_direction == RecommendationDirection.BUY
    assert rec.entry_price == 500.0
    assert rec.entry_zone_low == 499.5
    assert rec.entry_zone_high == 500.5
    assert rec.stop_loss_price < 500.0
    assert rec.target_1 > 500.0
    assert rec.target_2 > rec.target_1
    assert rec.target_3 is not None  # since TREND in regime
    assert rec.expected_risk_reward >= 1.5
    assert rec.directional_probability == 0.68
    assert rec.probability_calibrated is True
    assert rec.prediction_uncertainty == 0.008
    assert len(rec.supporting_evidence) >= 5
    assert len(rec.invalidation_conditions) >= 4
    assert rec.risk_assessment_status == "APPROVE"
    assert rec.risk_reason_code == "APPROVED"
    assert rec.suggested_quantity > 0
    assert rec.broker_orders_dispatched == 0
    assert rec.live_broker_locked is True
    assert len(rec.immutable_hash) == 64


def test_live_recommendation_short_happy_path(service):
    market_data = {
        "ltp": 1200.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BEARISH",
        "regime_confidence": 0.80,
        "atr": 12.0,
        "vwap": 1210.0,
        "ema_20": 1220.0,
        "rsi": 42.0,
        "news_risk_status": "CLEAR",
    }
    pred_data = {
        "raw_probability": 0.65,
        "calibrated_probability": 0.62,
        "is_calibrated": True,
        "expected_return": -0.015,
        "directional_edge": "SHORT",
        "prediction_uncertainty": 0.009,
    }

    rec = service.evaluate_live_opportunity(
        symbol="INFY",
        market_data=market_data,
        prediction_data=pred_data,
    )

    assert rec.recommended_direction == RecommendationDirection.SHORT
    assert rec.stop_loss_price > 1200.0
    assert rec.target_1 < 1200.0
    assert rec.target_2 < rec.target_1


def test_stale_market_data_returns_no_trade(service):
    market_data = {
        "ltp": 500.0,
        "freshness_state": "STALE",
    }
    rec = service.evaluate_live_opportunity("ITC", market_data=market_data)
    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Stale or disconnected" in rec.supporting_evidence[0]


def test_m3_news_risk_blocked_returns_no_trade(service):
    market_data = {
        "ltp": 500.0,
        "freshness_state": "LIVE_VERIFIED",
        "news_risk_status": "BLOCKED_EVENT_RISK",
    }
    rec = service.evaluate_live_opportunity("HDFCBANK", market_data=market_data)
    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "News Risk Gate" in rec.supporting_evidence[0]


def test_weak_prediction_probability_returns_no_trade(service):
    market_data = {
        "ltp": 500.0,
        "freshness_state": "LIVE_VERIFIED",
    }
    pred_data = {
        "raw_probability": 0.51,  # below 0.55 hurdle
        "directional_edge": "LONG",
    }
    rec = service.evaluate_live_opportunity("TCS", market_data=market_data, prediction_data=pred_data)
    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Insufficient directional edge" in rec.supporting_evidence[0]


def test_active_kill_switch_returns_no_trade(service):
    market_data = {
        "ltp": 500.0,
        "freshness_state": "LIVE_VERIFIED",
    }
    pred_data = {
        "raw_probability": 0.75,
        "directional_edge": "LONG",
    }
    risk_ctx = {
        "kill_switch_state": "ACTIVE",
    }
    rec = service.evaluate_live_opportunity(
        "SBIN",
        market_data=market_data,
        prediction_data=pred_data,
        risk_context=risk_ctx,
    )
    assert rec.recommended_direction == RecommendationDirection.NO_TRADE
    assert "Kill Switch" in rec.supporting_evidence[0]


def test_recommendation_store_lifecycle(temp_store, service):
    market_data = {
        "ltp": 250.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "atr": 3.0,
    }
    pred_data = {
        "raw_probability": 0.70,
        "directional_edge": "LONG",
        "expected_return": 0.01,
    }
    rec = service.evaluate_live_opportunity("ITC", market_data=market_data, prediction_data=pred_data)

    temp_store.save(rec)

    # Retrieval by ID
    loaded = temp_store.get_by_id(rec.recommendation_id)
    assert loaded is not None
    assert loaded.symbol == "ITC"
    assert loaded.recommended_direction == RecommendationDirection.BUY
    assert loaded.immutable_hash == rec.immutable_hash

    # Filtered list
    all_recs = temp_store.list_filtered(symbol="ITC")
    assert len(all_recs) == 1

    # Update status
    updated = temp_store.update_status(rec.recommendation_id, RecommendationStatus.EXECUTED_BY_USER)
    assert updated is True
    reloaded = temp_store.get_by_id(rec.recommendation_id)
    assert reloaded.status == RecommendationStatus.EXECUTED_BY_USER


def test_recommendation_record_contradicting_evidence_and_data_quality():
    """Verify Section 1 & Section 9 contract fields: contradicting_evidence and data_quality_status."""
    service = LiveRecommendationService()
    market_data = {
        "ltp": 250.0,
        "freshness_state": "LIVE_VERIFIED",
        "market_regime": "TRENDING_BULLISH",
        "atr": 3.0,
    }
    pred_data = {
        "raw_probability": 0.70,
        "directional_edge": "LONG",
        "expected_return": 0.01,
    }
    rec = service.evaluate_live_opportunity("ITC", market_data=market_data, prediction_data=pred_data)
    assert hasattr(rec, "contradicting_evidence")
    assert hasattr(rec, "data_quality_status")
    assert rec.data_quality_status == "LIVE_VERIFIED"
    assert isinstance(rec.contradicting_evidence, tuple)

    # Test NO_TRADE record with stale data
    no_trade = service.evaluate_live_opportunity(
        "ITC",
        market_data={"ltp": 250.0, "freshness_state": "STALE"},
    )
    assert no_trade.recommended_direction == RecommendationDirection.NO_TRADE
    assert no_trade.data_quality_status == "STALE"

