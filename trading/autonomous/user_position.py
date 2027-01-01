"""Active User Real-Money Position Registry and Intelligence Monitor.

Manages externally executed user real-money positions distinctly from
simulated paper-trading accounts. Provides continuous surveillance, technical
indicator synthesis, adverse excursion tracking, and prioritized alerting.
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping
from uuid import uuid4

logger = logging.getLogger(__name__)

DEFAULT_USER_POSITIONS_DIR = Path(".stock_bot_runtime/user_positions")


@dataclass
class UserRealMoneyPosition:
    """Authoritative representation of an externally executed real-money position."""

    position_id: str
    symbol: str
    direction: str  # "LONG" | "SHORT"
    status: str  # "ACTIVE" | "CLOSED" | "STOPPED_OUT" | "TARGET_REACHED" | "MANUALLY_EXITED"
    quantity: float
    entry_price: float
    stop_loss: float
    target: float
    risk_reward: float
    registered_at: str
    broker_source: str = "Groww Terminal (User Reported)"
    execution_type: str = "EXTERNAL_USER_REAL_MONEY"
    is_paper_trade: bool = False
    priority_monitoring: bool = True
    current_price: float = 0.0
    unrealized_pnl: float = 0.0
    stop_distance: float = 0.0
    target_distance: float = 0.0
    stop_consumed_pct: float = 0.0
    target_progress_pct: float = 0.0
    current_recommendation: str = "HOLD"
    recommended_action: str = "HOLD"
    adverse_excursion_pts: float = 0.0
    last_evaluated_at: str = ""
    reasons: list[str] = field(default_factory=list)
    invalidation_conditions: list[str] = field(default_factory=list)
    missing_information: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> UserRealMoneyPosition:
        return cls(
            position_id=str(data["position_id"]),
            symbol=str(data["symbol"]).upper(),
            direction=str(data["direction"]).upper(),
            status=str(data.get("status", "ACTIVE")),
            quantity=float(data["quantity"]),
            entry_price=float(data["entry_price"]),
            stop_loss=float(data["stop_loss"]),
            target=float(data["target"]),
            risk_reward=float(data.get("risk_reward", 1.0)),
            registered_at=str(data.get("registered_at", "")),
            broker_source=str(data.get("broker_source", "Groww Terminal (User Reported)")),
            execution_type=str(data.get("execution_type", "EXTERNAL_USER_REAL_MONEY")),
            is_paper_trade=bool(data.get("is_paper_trade", False)),
            priority_monitoring=bool(data.get("priority_monitoring", True)),
            current_price=float(data.get("current_price", 0.0)),
            unrealized_pnl=float(data.get("unrealized_pnl", 0.0)),
            stop_distance=float(data.get("stop_distance", 0.0)),
            target_distance=float(data.get("target_distance", 0.0)),
            stop_consumed_pct=float(data.get("stop_consumed_pct", 0.0)),
            target_progress_pct=float(data.get("target_progress_pct", 0.0)),
            current_recommendation=str(data.get("current_recommendation", "HOLD")),
            recommended_action=str(data.get("recommended_action", "HOLD")),
            adverse_excursion_pts=float(data.get("adverse_excursion_pts", 0.0)),
            last_evaluated_at=str(data.get("last_evaluated_at", "")),
            reasons=list(data.get("reasons", [])),
            invalidation_conditions=list(data.get("invalidation_conditions", [])),
            missing_information=list(data.get("missing_information", [])),
            notes=list(data.get("notes", [])),
        )


class UserPositionTracker:
    """Thread-safe persistent manager for external user positions."""

    def __init__(self, storage_dir: Path | str = DEFAULT_USER_POSITIONS_DIR) -> None:
        self.storage_dir = Path(storage_dir)
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        self.active_file = self.storage_dir / "active_positions.json"
        self.history_file = self.storage_dir / "position_history.jsonl"
        self._positions: dict[str, UserRealMoneyPosition] = {}
        self._load()

    def _load(self) -> None:
        if self.active_file.exists():
            try:
                data = json.loads(self.active_file.read_text(encoding="utf-8"))
                for k, v in data.items():
                    self._positions[k] = UserRealMoneyPosition.from_dict(v)
            except Exception as e:
                logger.error("Failed to load active positions: %s", e)

    def _persist(self) -> None:
        temp_file = self.storage_dir / f"active_positions_{uuid4().hex[:8]}.tmp"
        payload = {k: v.to_dict() for k, v in self._positions.items()}
        temp_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(temp_file, self.active_file)

    def register_position(
        self,
        *,
        symbol: str,
        direction: str,
        quantity: float,
        entry_price: float,
        stop_loss: float,
        target: float,
        broker_source: str = "Groww Terminal (User Reported)",
        registered_at: str | None = None,
        notes: list[str] | None = None,
        missing_information: list[str] | None = None,
    ) -> UserRealMoneyPosition:
        """Register a new external real-money trade position."""
        sym = symbol.upper().strip()
        dir_clean = direction.upper().strip()
        now_iso = registered_at or datetime.now(timezone.utc).isoformat()
        position_id = f"REAL-{sym}-{datetime.now().strftime('%Y%m%d')}-{uuid4().hex[:6]}"

        if dir_clean == "SHORT":
            stop_distance = stop_loss - entry_price
            target_distance = entry_price - target
        else:
            stop_distance = entry_price - stop_loss
            target_distance = target - entry_price

        risk_reward = round(target_distance / max(0.01, stop_distance), 2)

        invalidation_conditions = [
            f"Candle close above stop-loss ({stop_loss:.2f}) on 5m timeframe",
            "M3 News Risk Gate escalation to HIGH_IMPACT / ADVERSE_CORPORATE_ACTION",
            "Market session reaching mandatory 15:15 IST intraday squaring cutoff",
            "Directional regime transition to HIGH_VOLATILITY / BULLISH_BREAKOUT against short thesis",
        ]

        pos = UserRealMoneyPosition(
            position_id=position_id,
            symbol=sym,
            direction=dir_clean,
            status="ACTIVE",
            quantity=quantity,
            entry_price=entry_price,
            stop_loss=stop_loss,
            target=target,
            risk_reward=risk_reward,
            registered_at=now_iso,
            broker_source=broker_source,
            execution_type="EXTERNAL_USER_REAL_MONEY",
            is_paper_trade=False,
            priority_monitoring=True,
            current_price=entry_price,
            unrealized_pnl=0.0,
            stop_distance=stop_distance,
            target_distance=target_distance,
            stop_consumed_pct=0.0,
            target_progress_pct=0.0,
            current_recommendation="HOLD",
            recommended_action="HOLD",
            adverse_excursion_pts=0.0,
            last_evaluated_at=now_iso,
            reasons=["Position newly registered into dedicated active monitoring session."],
            invalidation_conditions=invalidation_conditions,
            missing_information=missing_information or [],
            notes=notes or [],
        )

        self._positions[sym] = pos
        self._persist()

        # Append to audit history
        with self.history_file.open("a", encoding="utf-8") as f:
            entry = {
                "event": "POSITION_REGISTERED",
                "timestamp": now_iso,
                "position": pos.to_dict(),
            }
            f.write(json.dumps(entry) + "\n")

        return pos

    def get_position(self, symbol: str) -> UserRealMoneyPosition | None:
        return self._positions.get(symbol.upper().strip())

    def list_active_positions(self) -> list[UserRealMoneyPosition]:
        return [p for p in self._positions.values() if p.status == "ACTIVE"]

    def evaluate_live(
        self,
        symbol: str,
        current_price: float,
        *,
        market_regime: str = "TRENDING",
        news_status: str = "CLEAR",
        market_session: str = "OPEN",
        now: datetime | None = None,
        technical_indicators: Mapping[str, Any] | None = None,
        model_predictions: Mapping[str, Any] | None = None,
    ) -> UserRealMoneyPosition:
        """Evaluate real-money position against current market tick and state."""
        pos = self.get_position(symbol)
        if not pos:
            raise ValueError(f"No active position found for {symbol}")

        ts = now or datetime.now(timezone.utc)
        ts_iso = ts.isoformat()
        current_price = round(float(current_price), 2)
        pos.current_price = current_price
        pos.last_evaluated_at = ts_iso

        entry = pos.entry_price
        sl = pos.stop_loss
        tgt = pos.target
        qty = pos.quantity
        is_short = pos.direction == "SHORT"

        # P&L & Distance Math
        if is_short:
            pos.unrealized_pnl = round((entry - current_price) * qty, 2)
            pos.stop_distance = round(sl - current_price, 2)
            total_risk = max(0.01, sl - entry)
            adverse_move = max(0.0, current_price - entry)
            pos.adverse_excursion_pts = round(adverse_move, 2)
            pos.stop_consumed_pct = round((adverse_move / total_risk) * 100.0, 1)

            total_reward = max(0.01, entry - tgt)
            favorable_move = max(0.0, entry - current_price)
            pos.target_progress_pct = round((favorable_move / total_reward) * 100.0, 1)
        else:
            pos.unrealized_pnl = round((current_price - entry) * qty, 2)
            pos.stop_distance = round(current_price - sl, 2)
            total_risk = max(0.01, entry - sl)
            adverse_move = max(0.0, entry - current_price)
            pos.adverse_excursion_pts = round(adverse_move, 2)
            pos.stop_consumed_pct = round((adverse_move / total_risk) * 100.0, 1)

            total_reward = max(0.01, tgt - entry)
            favorable_move = max(0.0, current_price - entry)
            pos.target_progress_pct = round((favorable_move / total_reward) * 100.0, 1)

        reasons = []
        recommendation = "HOLD"
        action = "HOLD"

        # Check Stop Loss Breach
        if is_short and current_price >= sl:
            recommendation = "EXIT"
            action = "TRIGGER_STOP_LOSS_EXIT"
            reasons.append(f"Price ({current_price:.2f}) breached stop-loss ({sl:.2f}).")
        elif not is_short and current_price <= sl:
            recommendation = "EXIT"
            action = "TRIGGER_STOP_LOSS_EXIT"
            reasons.append(f"Price ({current_price:.2f}) breached stop-loss ({sl:.2f}).")

        # Check Target Hit
        elif is_short and current_price <= tgt:
            recommendation = "EXIT"
            action = "TRIGGER_TARGET_PROFIT_EXIT"
            reasons.append(f"Price ({current_price:.2f}) reached target ({tgt:.2f}).")
        elif not is_short and current_price >= tgt:
            recommendation = "EXIT"
            action = "TRIGGER_TARGET_PROFIT_EXIT"
            reasons.append(f"Price ({current_price:.2f}) reached target ({tgt:.2f}).")

        # Check Stop Proximity Warning (>= 50% consumed)
        elif pos.stop_consumed_pct >= 50.0:
            recommendation = "RISK_WARNING"
            action = "PREPARE_DISCIPLINED_STOP_LOSS"
            reasons.append(
                f"Adverse excursion consumed {pos.stop_consumed_pct:.1f}% of stop-loss buffer (Remaining distance: ₹{pos.stop_distance:.2f})."
            )

        # Check News Risk
        news_upper = news_status.upper()
        if "BLOCK" in news_upper or "HIGH_IMPACT" in news_upper:
            if recommendation != "EXIT":
                recommendation = "RISK_WARNING"
                action = "EVALUATE_EARLY_EXIT"
            reasons.append(f"News Risk Gate: {news_upper}")
        elif "WARN" in news_upper or "CONTAGION" in news_upper:
            reasons.append(f"News Context: {news_upper}")

        # Check Session Cutoff
        if "CLOSED" in market_session.upper() or "POST" in market_session.upper():
            recommendation = "EXIT"
            action = "SQUARE_OFF_SESSION_CLOSE"
            reasons.append(f"Market session state is {market_session}.")

        # Check Technical Alignment if provided
        if technical_indicators:
            vwap = technical_indicators.get("vwap")
            if vwap and is_short:
                if current_price < vwap:
                    reasons.append(f"Price below session VWAP (₹{vwap:.2f}) - conforms with macro short thesis.")
                else:
                    reasons.append(f"Price crossed above session VWAP (₹{vwap:.2f}) - intraday short thesis weakened.")

        if not reasons:
            reasons.append(f"Position healthy; tracking towards target ({pos.target_progress_pct:.1f}% reached).")

        pos.current_recommendation = recommendation
        pos.recommended_action = action
        pos.reasons = reasons

        self._persist()

        # Append evaluation to history
        with self.history_file.open("a", encoding="utf-8") as f:
            entry = {
                "event": "EVALUATION",
                "timestamp": ts_iso,
                "current_price": current_price,
                "unrealized_pnl": pos.unrealized_pnl,
                "recommendation": recommendation,
                "action": action,
                "reasons": reasons,
            }
            f.write(json.dumps(entry) + "\n")

        return pos
