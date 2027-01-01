"""Autonomous post-trade monitoring and intelligence engine.

Continuously evaluates open paper positions against incoming market ticks,
candles, news risk updates, and regime transitions without silently mutating
risk limits or stop-loss geometry.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from trading.autonomous.models import (
    MonitoringStatus,
    PositionMonitoringAssessment,
)
from trading.paper.review_bridge import PaperPosition, StrategyDirection


class AutonomousPositionMonitor:
    """Evaluates active paper positions and issues continuous risk/thesis assessments."""

    def __init__(self) -> None:
        self._history: list[dict[str, Any]] = []

    def evaluate_position(
        self,
        position: PaperPosition,
        current_price: float,
        *,
        market_regime: str = "TRENDING",
        news_status: str = "CLEAR",
        market_session: str = "OPEN",
        candle: Mapping[str, Any] | None = None,
        now: datetime | None = None,
    ) -> PositionMonitoringAssessment:
        """Run post-trade intelligence assessment on an open paper position."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        fill_price = position.fill_price
        stop_price = position.stop_price
        target_price = position.target_price
        quantity = position.quantity
        is_long = position.direction is StrategyDirection.LONG

        # Calculate P&L
        if is_long:
            unrealized_pnl = round((current_price - fill_price) * quantity, 2)
            stop_distance = round(current_price - stop_price, 2)
            total_target_distance = target_price - fill_price
            current_progress = current_price - fill_price
        else:
            unrealized_pnl = round((fill_price - current_price) * quantity, 2)
            stop_distance = round(stop_price - current_price, 2)
            total_target_distance = fill_price - target_price
            current_progress = fill_price - current_price

        target_progress_pct = 0.0
        if total_target_distance > 0:
            target_progress_pct = round(max(0.0, (current_progress / total_target_distance) * 100.0), 1)

        # Check conditions
        reasons: list[str] = []
        status = MonitoringStatus.HOLD
        recommended_action = "HOLD"

        # 1. Trigger Check: Stop Loss / Target Hit
        if is_long:
            if current_price <= stop_price:
                status = MonitoringStatus.EXIT
                recommended_action = "TRIGGER_STOP_LOSS_EXIT"
                reasons.append(f"Price ({current_price:.2f}) breached stop-loss ({stop_price:.2f})")
            elif current_price >= target_price:
                status = MonitoringStatus.EXIT
                recommended_action = "TRIGGER_TARGET_PROFIT_EXIT"
                reasons.append(f"Price ({current_price:.2f}) reached target ({target_price:.2f})")
        else:
            if current_price >= stop_price:
                status = MonitoringStatus.EXIT
                recommended_action = "TRIGGER_STOP_LOSS_EXIT"
                reasons.append(f"Price ({current_price:.2f}) breached stop-loss ({stop_price:.2f})")
            elif current_price <= target_price:
                status = MonitoringStatus.EXIT
                recommended_action = "TRIGGER_TARGET_PROFIT_EXIT"
                reasons.append(f"Price ({current_price:.2f}) reached target ({target_price:.2f})")

        # 2. News Risk Gate Check
        news_upper = news_status.upper()
        if "BLOCK" in news_upper or "HIGH_IMPACT" in news_upper:
            if status != MonitoringStatus.EXIT:
                status = MonitoringStatus.RISK_WARNING
                recommended_action = "EVALUATE_EARLY_EXIT"
            reasons.append(f"M3 News Risk Gate escalated to {news_upper}")
        elif "WARN" in news_upper or "SHOCK" in news_upper:
            if status == MonitoringStatus.HOLD:
                status = MonitoringStatus.RISK_WARNING
                recommended_action = "TIGHTEN_SURVEILLANCE"
            reasons.append(f"Active news risk warning: {news_upper}")

        # 3. Market Regime Shift Check
        pos_regime = (position.regime or "").upper()
        curr_regime = market_regime.upper()
        if pos_regime and curr_regime and pos_regime != "UNKNOWN" and curr_regime != "UNKNOWN":
            if "TREND" in pos_regime and "HIGH_VOLATILITY" in curr_regime:
                if status == MonitoringStatus.HOLD:
                    status = MonitoringStatus.RISK_WARNING
                    recommended_action = "REDUCE_EXPOSURE"
                reasons.append(f"Regime transitioned from {pos_regime} to {curr_regime}")
            elif "TREND" in pos_regime and "RANGE" in curr_regime:
                reasons.append("Regime shifted to RANGE_BOUND; directional momentum slowing")

        # 4. Session Cutoff Surpassing
        if "CLOSED" in market_session.upper() or "POST" in market_session.upper():
            status = MonitoringStatus.EXIT
            recommended_action = "SQUARE_OFF_SESSION_CLOSE"
            reasons.append(f"Market session is {market_session}")

        if not reasons:
            reasons.append(f"Position healthy, moving towards target ({target_progress_pct:.1f}% reached)")

        assessment_id = f"ASM-{position.symbol}-{ts.strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"
        assessment = PositionMonitoringAssessment(
            assessment_id=assessment_id,
            trade_id=position.trade_id,
            symbol=position.symbol,
            current_price=round(current_price, 2),
            entry_price=round(fill_price, 2),
            unrealized_pnl=unrealized_pnl,
            realized_pnl=0.0,
            stop_distance=stop_distance,
            target_progress_pct=target_progress_pct,
            market_regime=curr_regime,
            news_risk=news_upper,
            status=status,
            reasons=tuple(reasons),
            recommended_action=recommended_action,
            evaluated_at=ts.isoformat(),
        )

        self._history.append(assessment.as_dict())
        return assessment

    def get_history(self) -> list[dict[str, Any]]:
        return list(self._history)
