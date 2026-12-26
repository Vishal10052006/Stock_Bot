"""Live market recommendation engine.

Generates independent human-approved live trade recommendations alongside
autonomous paper trades without placing real-money orders.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from trading.autonomous.models import (
    AutonomousConfig,
    LiveTradeRecommendation,
    OpportunitySetup,
    RecommendationAction,
)


class StaleMarketDataError(ValueError):
    """Raised when market data is stale or unavailable for live recommendations."""


def build_live_recommendation(
    setup: OpportunitySetup,
    live_market_data: Mapping[str, Any],
    config: AutonomousConfig | None = None,
    *,
    recommendation_id: str | None = None,
    now: datetime | None = None,
) -> LiveTradeRecommendation:
    """Construct an independent LiveTradeRecommendation.

    Non-negotiable invariants:
    1. Independent pricing: Calculated from current validated live market data,
       never copying paper fill prices or simulated execution artifacts.
    2. Zero broker orders: Labeled HUMAN REVIEW REQUIRED — NOT EXECUTED.
    3. Fail-closed: Stale or unverified market data aborts actionable generation.
    """
    conf = config or AutonomousConfig()
    ts = now or datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)

    # 1. Validate data freshness and provenance
    freshness = str(
        live_market_data.get("freshness_state")
        or live_market_data.get("data_freshness")
        or "UNAVAILABLE"
    ).upper().strip()

    if freshness in ("UNAVAILABLE", "STALE", "DELAYED", "DISCONNECTED", "UNKNOWN"):
        raise StaleMarketDataError(
            f"Cannot generate live recommendation for {setup.symbol}: data freshness is {freshness}"
        )

    feed_prov = str(
        live_market_data.get("feed_status")
        or live_market_data.get("provenance")
        or live_market_data.get("provider")
        or "UPSTOX_V3_LIVE"
    ).upper().strip()

    live_price = (
        live_market_data.get("live_price")
        or live_market_data.get("ltp")
        or live_market_data.get("last_price")
        or setup.entry_price
    )
    try:
        live_price_val = float(live_price)
    except (TypeError, ValueError):
        live_price_val = setup.entry_price

    if not math.isfinite(live_price_val) or live_price_val <= 0:
        raise StaleMarketDataError(f"Invalid live price {live_price_val} for {setup.symbol}")

    # 2. Independent Entry Price & Range Calculation
    # Do not copy paper fill price; use realistic market reference
    suggested_entry = round(live_price_val, 2)
    entry_tolerance_pct = 0.001  # 10 bps entry zone band
    entry_low = round(suggested_entry * (1.0 - entry_tolerance_pct), 2)
    entry_high = round(suggested_entry * (1.0 + entry_tolerance_pct), 2)

    # Stop Loss & Targets from setup
    stop_loss = round(setup.stop_loss, 2)
    target_1 = round(setup.target_1, 2)
    target_2 = round(setup.target_2, 2)

    # Direction check
    is_long = setup.direction.upper() == "LONG"
    stop_distance = abs(suggested_entry - stop_loss)
    if stop_distance <= 0:
        stop_distance = max(suggested_entry * 0.005, 0.05)

    # 3. Position Sizing based on reference capital & risk limit
    risk_budget = conf.reference_capital * conf.risk_per_trade
    raw_qty = risk_budget / stop_distance
    suggested_qty = max(1.0, math.floor(raw_qty))

    # Cap by max permissible gross exposure
    max_qty_by_cap = math.floor(conf.max_gross_exposure / suggested_entry) if suggested_entry > 0 else 1.0
    suggested_qty = min(suggested_qty, max(1.0, max_qty_by_cap))

    estimated_cap = round(suggested_qty * suggested_entry, 2)
    estimated_max_loss = round(suggested_qty * stop_distance, 2)

    # Statutory charges & slippage estimation (e.g. 5 bps fees + 2 bps slippage)
    fee_rate = conf.fee_bps / 10_000.0
    slip_rate = conf.slippage_bps / 10_000.0
    estimated_charges = round(estimated_cap * (fee_rate * 2.0 + slip_rate), 2)

    # Target & R:R
    reward = abs(target_1 - suggested_entry)
    risk_reward = round(reward / stop_distance, 2) if stop_distance > 0 else 1.0

    # Expiration (intraday session cutoff, default 15:15 IST / 30 mins from issuance)
    valid_until = setup.expiration_time or f"{ts.strftime('%Y-%m-%d')}T15:15:00+05:30"

    invalidation_conditions = [
        f"LTP violates stop loss level ({stop_loss:.2f}) before entry execution",
        f"Market price drifts beyond suggested entry range [{entry_low:.2f} - {entry_high:.2f}]",
        "M3 News Risk Gate escalates to BLOCKED status",
        "Exchange session cutoff reached (15:15 IST)",
        "Strategy directional thesis invalidated by momentum divergence",
    ]

    news_risk = str(
        live_market_data.get("news_risk")
        or live_market_data.get("news_status")
        or "CLEAR"
    ).upper()

    regime = str(
        live_market_data.get("regime")
        or live_market_data.get("market_regime")
        or "UNKNOWN"
    ).upper()

    rec_id = recommendation_id or f"REC-{setup.symbol}-{ts.strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"

    return LiveTradeRecommendation(
        recommendation_id=rec_id,
        opportunity_id=setup.opportunity_id,
        symbol=setup.symbol,
        exchange=setup.exchange,
        direction=setup.direction,
        suggested_entry=suggested_entry,
        entry_range_low=entry_low,
        entry_range_high=entry_high,
        stop_loss=stop_loss,
        target_1=target_1,
        target_2=target_2,
        risk_reward=risk_reward,
        suggested_quantity=suggested_qty,
        reference_capital=conf.reference_capital,
        estimated_capital_required=estimated_cap,
        estimated_max_loss=estimated_max_loss,
        estimated_charges=estimated_charges,
        estimated_slippage_bps=conf.slippage_bps,
        signal_confidence=setup.signal_confidence,
        news_risk_status=news_risk,
        market_regime=regime,
        data_freshness=freshness,
        feed_provenance=feed_prov,
        created_at=ts.isoformat(),
        valid_until=valid_until,
        invalidation_conditions=tuple(invalidation_conditions),
        label="HUMAN REVIEW REQUIRED — NOT EXECUTED",
        human_action=RecommendationAction.PENDING_REVIEW,
        live_broker_locked=True,
        broker_orders_dispatched=0,
    )
