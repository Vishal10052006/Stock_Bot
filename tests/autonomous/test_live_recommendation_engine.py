"""Test suite for Independent Live Trade Recommendation Engine."""

from __future__ import annotations

import math
from datetime import datetime, timezone
import pytest

from trading.autonomous.models import (
    AutonomousConfig,
    OpportunitySetup,
    OpportunityStatus,
    RecommendationAction,
)
from trading.autonomous.recommendation import (
    StaleMarketDataError,
    build_live_recommendation,
)


def _sample_setup(symbol: str = "ITC") -> OpportunitySetup:
    return OpportunitySetup(
        opportunity_id="OPP-ITC-001",
        symbol=symbol,
        exchange="NSE",
        direction="LONG",
        entry_price=268.50,
        stop_loss=266.80,
        target_1=271.00,
        target_2=273.50,
        risk_reward=1.47,
        quantity=100.0,
        max_capital_exposure=26850.0,
        max_permissible_loss=170.0,
        model_version="M1-BASELINE",
        strategy_version="STRAT-V1.0",
        signal_confidence=0.78,
        status=OpportunityStatus.EXECUTED,
        created_at="2026-11-02T10:00:00+00:00",
    )


def test_independent_price_and_range_calculation():
    """Live recommendation entry is calculated from validated live quote, not paper fill."""
    setup = _sample_setup("ITC")
    # Live market quote differs slightly from paper setup reference
    market_data = {
        "live_price": 268.60,
        "data_freshness": "LIVE_VERIFIED",
        "feed_status": "UPSTOX_V3_LIVE",
        "news_status": "CLEAR",
        "market_regime": "TRENDING",
    }
    now = datetime(2026, 11, 2, 10, 5, 0, tzinfo=timezone.utc)
    rec = build_live_recommendation(setup, market_data, now=now)

    # Independent suggested entry matches current market mark, not setup entry
    assert rec.suggested_entry == 268.60
    assert rec.entry_range_low < rec.suggested_entry < rec.entry_range_high
    assert rec.stop_loss == 266.80
    assert rec.target_1 == 271.00
    assert rec.target_2 == 273.50
    assert rec.label == "HUMAN REVIEW REQUIRED — NOT EXECUTED"
    assert rec.human_action == RecommendationAction.PENDING_REVIEW


def test_stale_or_unavailable_market_data_aborts_actionable_generation():
    """Stale, delayed, disconnected or unavailable live data raises StaleMarketDataError."""
    setup = _sample_setup("RELIANCE")

    for bad_freshness in ("UNAVAILABLE", "STALE", "DELAYED", "DISCONNECTED", "UNKNOWN"):
        bad_market = {
            "live_price": 2500.0,
            "data_freshness": bad_freshness,
            "feed_status": "UNKNOWN",
        }
        with pytest.raises(StaleMarketDataError) as exc_info:
            build_live_recommendation(setup, bad_market)
        assert "data freshness is" in str(exc_info.value)


def test_zero_live_broker_order_invariants_enforced():
    """Live recommendation cannot be instantiated with live broker orders enabled."""
    setup = _sample_setup("TCS")
    market_data = {
        "live_price": 3850.0,
        "data_freshness": "VERIFIED_LIVE",
        "feed_status": "UPSTOX_V3_LIVE",
    }
    rec = build_live_recommendation(setup, market_data)

    assert rec.broker_orders_dispatched == 0
    assert rec.live_broker_locked is True

    # Invalidation conditions present
    assert len(rec.invalidation_conditions) >= 4
    assert any("stop loss" in cond.lower() for cond in rec.invalidation_conditions)
    assert any("entry range" in cond.lower() for cond in rec.invalidation_conditions)
    assert any("m3 news" in cond.lower() for cond in rec.invalidation_conditions)


def test_suggested_sizing_and_capital_estimation():
    """Position sizing adheres to reference capital and risk limits."""
    setup = _sample_setup("INFY")
    market_data = {
        "live_price": 1850.0,
        "data_freshness": "LIVE_VERIFIED",
        "feed_status": "UPSTOX_V3_LIVE",
    }
    conf = AutonomousConfig(
        reference_capital=100000.0,
        risk_per_trade=0.01,  # 1% = ₹1,000 risk
        max_gross_exposure=80000.0,
    )
    rec = build_live_recommendation(setup, market_data, config=conf)

    assert rec.reference_capital == 100000.0
    assert rec.suggested_quantity >= 1.0
    assert rec.estimated_capital_required <= 80000.0
    assert rec.estimated_charges > 0
    assert rec.estimated_slippage_bps == conf.slippage_bps
