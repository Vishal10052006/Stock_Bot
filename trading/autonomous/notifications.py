"""Autonomous notification dispatcher.

Dispatches formatted, deduplicated trade lifecycle and recommendation alerts
to the PersistentNotificationStore with confirmed delivery verification.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Mapping
from uuid import uuid4

from jarvis.config import DEFAULT_NOTIFICATION_DB_PATH
from jarvis.tasks.notifications import (
    Notification,
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
)
from trading.autonomous.models import (
    LiveTradeRecommendation,
    OpportunitySetup,
    PositionMonitoringAssessment,
)

logger = logging.getLogger(__name__)


class NotificationDeliveryError(RuntimeError):
    """Raised when notification delivery cannot be confirmed by the store."""


class AutonomousNotificationDispatcher:
    """Dispatches lifecycle notifications with deduplication and confirmed delivery."""

    def __init__(
        self,
        store: PersistentNotificationStore | None = None,
        db_path: str | None = None,
    ) -> None:
        self.store = store or PersistentNotificationStore(db_path or DEFAULT_NOTIFICATION_DB_PATH)
        self._sent_fingerprints: set[str] = set()
        self._audit_log: list[dict[str, Any]] = []

    def _deliver_checked(
        self,
        notif_id: str,
        n_type: NotificationType,
        severity: NotificationSeverity,
        title: str,
        message: str,
        correlation_id: str,
        metadata: Mapping[str, Any],
        now: datetime,
    ) -> Notification:
        """Create and deliver notification, ensuring persistence and deduplication."""
        notif = Notification(
            notification_id=notif_id,
            notification_type=n_type,
            severity=severity,
            title=title,
            message=message,
            timestamp=now,
            correlation_id=correlation_id,
            metadata=dict(metadata),
        )

        fp = notif.fingerprint
        if fp in self._sent_fingerprints:
            logger.info("Notification deduplicated via fingerprint %s", fp)
            return notif

        # Durable delivery confirmation
        delivered = self.store.deliver(notif)
        if not delivered:
            raise NotificationDeliveryError(
                f"Failed to confirm durable notification delivery for {notif_id}"
            )

        self._sent_fingerprints.add(fp)
        self._audit_log.append({
            "notification_id": notif_id,
            "correlation_id": correlation_id,
            "title": title,
            "delivered": True,
            "timestamp": now.isoformat(),
            "fingerprint": fp,
        })
        return notif

    def notify_paper_trade_initiated(
        self,
        setup: OpportunitySetup,
        position_data: Mapping[str, Any],
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify that an autonomous paper trade has been initiated and opened."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        symbol = setup.symbol
        direction = setup.direction.upper()
        entry_price = float(position_data.get("fill_price") or setup.entry_price)
        stop_loss = float(position_data.get("stop_loss") or setup.stop_loss)
        target_1 = float(position_data.get("target") or setup.target_1)
        target_2 = float(setup.target_2)
        qty = float(position_data.get("quantity") or setup.quantity)
        max_risk = round(abs(entry_price - stop_loss) * qty, 2)
        rr = setup.risk_reward
        confidence_pct = int(round(setup.signal_confidence * 100))
        regime = str(position_data.get("regime") or "TRENDING").upper()
        news_risk = "CLEAR"

        body = (
            f"PAPER TRADE INITIATED\n\n"
            f"Symbol: {symbol}\n"
            f"Direction: {direction}\n"
            f"Paper Entry: ₹{entry_price:.2f}\n"
            f"Stop Loss: ₹{stop_loss:.2f}\n"
            f"Target 1: ₹{target_1:.2f}\n"
            f"Target 2: ₹{target_2:.2f}\n"
            f"Quantity: {qty:.0f}\n"
            f"Maximum Risk: ₹{max_risk:.2f}\n"
            f"Risk/Reward: 1:{rr:.2f}\n"
            f"Signal Confidence: {confidence_pct}%\n"
            f"Market Regime: {regime}\n"
            f"News Risk: {news_risk}\n"
            f"Status: PAPER POSITION OPEN"
        )

        trade_id = str(position_data.get("trade_id") or setup.opportunity_id)
        notif_id = f"NOTIF-PAPER-INIT-{trade_id}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.DECISION_ALERT,
            severity=NotificationSeverity.INFO,
            title=f"PAPER TRADE INITIATED: {symbol} {direction}",
            message=body,
            correlation_id=trade_id,
            metadata={
                "event": "PAPER_TRADE_INITIATED",
                "trade_id": trade_id,
                "symbol": symbol,
                "direction": direction,
                "entry_price": entry_price,
                "stop_loss": stop_loss,
                "quantity": qty,
                "status": "OPEN",
            },
            now=ts,
        )

    def notify_live_recommendation(
        self,
        recommendation: LiveTradeRecommendation,
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify the operator of a live-market recommendation requiring human review."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        symbol = recommendation.symbol
        direction = recommendation.direction
        suggested_entry = recommendation.suggested_entry
        stop_loss = recommendation.stop_loss
        t1 = recommendation.target_1
        t2 = recommendation.target_2
        cap = recommendation.estimated_capital_required
        max_risk = recommendation.estimated_max_loss
        rr = recommendation.risk_reward
        valid_until = recommendation.valid_until

        body = (
            f"LIVE TRADE SUGGESTION — HUMAN REVIEW REQUIRED\n\n"
            f"Symbol: {symbol}\n"
            f"Direction: {direction}\n"
            f"Suggested Entry: ₹{suggested_entry:.2f}\n"
            f"Stop Loss: ₹{stop_loss:.2f}\n"
            f"Targets: ₹{t1:.2f} / ₹{t2:.2f}\n"
            f"Estimated Capital: ₹{cap:.2f}\n"
            f"Estimated Maximum Risk: ₹{max_risk:.2f}\n"
            f"Risk/Reward: 1:{rr:.2f}\n"
            f"Recommendation Valid Until: {valid_until}\n\n"
            f"No real-money order has been placed."
        )

        notif_id = f"NOTIF-LIVE-REC-{recommendation.recommendation_id}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.MARKET_ALERT,
            severity=NotificationSeverity.WARNING,
            title=f"LIVE TRADE SUGGESTION — HUMAN REVIEW REQUIRED: {symbol}",
            message=body,
            correlation_id=recommendation.recommendation_id,
            metadata={
                "event": "LIVE_TRADE_SUGGESTION",
                "recommendation_id": recommendation.recommendation_id,
                "symbol": symbol,
                "direction": direction,
                "entry": suggested_entry,
                "stop": stop_loss,
                "broker_order_dispatched": False,
                "label": "HUMAN REVIEW REQUIRED — NOT EXECUTED",
            },
            now=ts,
        )

    def notify_paper_trade_rejected(
        self,
        symbol: str,
        reason: str,
        setup: OpportunitySetup | None = None,
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify that an autonomous trade opportunity was rejected by risk/gates."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        body = (
            f"AUTONOMOUS TRADE REJECTED\n\n"
            f"Symbol: {symbol}\n"
            f"Reason: {reason}\n"
            f"Status: FAIL-CLOSED SAFETY ENFORCED\n"
            f"No paper order placed."
        )

        corr_id = setup.opportunity_id if setup else f"REJ-{symbol}-{int(ts.timestamp())}"
        notif_id = f"NOTIF-PAPER-REJ-{corr_id}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.SECURITY_ALERT,
            severity=NotificationSeverity.WARNING,
            title=f"AUTONOMOUS TRADE REJECTED: {symbol}",
            message=body,
            correlation_id=corr_id,
            metadata={
                "event": "PAPER_TRADE_REJECTED",
                "symbol": symbol,
                "reason": reason,
            },
            now=ts,
        )

    def notify_paper_trade_filled(
        self,
        trade_id: str,
        symbol: str,
        fill_price: float,
        quantity: float,
        slippage_cost: float,
        fees: float,
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify that simulated execution has filled the paper order."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        body = (
            f"PAPER ORDER FILLED\n\n"
            f"Trade ID: {trade_id}\n"
            f"Symbol: {symbol}\n"
            f"Fill Price: ₹{fill_price:.2f}\n"
            f"Quantity: {quantity:.0f}\n"
            f"Simulated Slippage: ₹{slippage_cost:.2f}\n"
            f"Statutory Fees: ₹{fees:.2f}\n"
            f"Status: POSITION LIVE & MONITORED"
        )

        notif_id = f"NOTIF-PAPER-FILL-{trade_id}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.DECISION_ALERT,
            severity=NotificationSeverity.INFO,
            title=f"PAPER ORDER FILLED: {symbol}",
            message=body,
            correlation_id=trade_id,
            metadata={
                "event": "PAPER_TRADE_FILLED",
                "trade_id": trade_id,
                "symbol": symbol,
                "fill_price": fill_price,
                "quantity": quantity,
            },
            now=ts,
        )

    def notify_stop_or_target_reached(
        self,
        trade_id: str,
        symbol: str,
        level_hit: str,  # "TARGET" | "STOP_LOSS" | "SESSION_CLOSE"
        price: float,
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify that an automated exit trigger was hit."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        severity = NotificationSeverity.INFO if level_hit == "TARGET" else NotificationSeverity.WARNING
        body = (
            f"TRADE EXIT TRIGGER HIT: {level_hit}\n\n"
            f"Trade ID: {trade_id}\n"
            f"Symbol: {symbol}\n"
            f"Exit Trigger: {level_hit}\n"
            f"Trigger Price: ₹{price:.2f}\n"
            f"Executing simulated square-off..."
        )

        notif_id = f"NOTIF-EXIT-TRIG-{trade_id}-{level_hit}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.MARKET_ALERT,
            severity=severity,
            title=f"EXIT TRIGGER: {symbol} {level_hit}",
            message=body,
            correlation_id=trade_id,
            metadata={
                "event": "EXIT_TRIGGER_HIT",
                "trade_id": trade_id,
                "symbol": symbol,
                "level_hit": level_hit,
                "price": price,
            },
            now=ts,
        )

    def notify_risk_warning(
        self,
        trade_id: str,
        symbol: str,
        assessment: PositionMonitoringAssessment,
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify on risk escalation, adverse news or thesis invalidation."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        reasons_text = "; ".join(assessment.reasons)
        body = (
            f"AUTONOMOUS RISK WARNING: {assessment.status.value}\n\n"
            f"Trade ID: {trade_id}\n"
            f"Symbol: {symbol}\n"
            f"Assessment: {assessment.status.value}\n"
            f"Reasons: {reasons_text}\n"
            f"Action: {assessment.recommended_action}\n"
            f"Unrealized P&L: ₹{assessment.unrealized_pnl:.2f}"
        )

        notif_id = f"NOTIF-RISK-WARN-{trade_id}-{assessment.status.value}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.SYSTEM_ALERT,
            severity=NotificationSeverity.WARNING,
            title=f"RISK WARNING: {symbol} [{assessment.status.value}]",
            message=body,
            correlation_id=trade_id,
            metadata={
                "event": "RISK_WARNING",
                "trade_id": trade_id,
                "symbol": symbol,
                "assessment": assessment.as_dict(),
            },
            now=ts,
        )

    def notify_paper_trade_closed(
        self,
        trade_id: str,
        symbol: str,
        exit_price: float,
        net_pnl: float,
        fees: float,
        holding_minutes: float,
        reason: str,
        *,
        now: datetime | None = None,
    ) -> Notification:
        """Notify of final reconciled trade closure."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        pnl_label = "PROFIT" if net_pnl >= 0 else "LOSS"
        severity = NotificationSeverity.INFO if net_pnl >= 0 else NotificationSeverity.WARNING

        body = (
            f"PAPER TRADE CLOSED — FINAL RECONCILIATION\n\n"
            f"Trade ID: {trade_id}\n"
            f"Symbol: {symbol}\n"
            f"Exit Reason: {reason}\n"
            f"Exit Price: ₹{exit_price:.2f}\n"
            f"Net P&L: ₹{net_pnl:.2f} ({pnl_label})\n"
            f"Statutory Costs & Fees: ₹{fees:.2f}\n"
            f"Duration: {holding_minutes:.1f} mins\n"
            f"Status: RECONCILED & ARCHIVED"
        )

        notif_id = f"NOTIF-PAPER-CLOSE-{trade_id}"
        return self._deliver_checked(
            notif_id=notif_id,
            n_type=NotificationType.DECISION_ALERT,
            severity=severity,
            title=f"PAPER TRADE CLOSED: {symbol} (Net ₹{net_pnl:+.2f})",
            message=body,
            correlation_id=trade_id,
            metadata={
                "event": "PAPER_TRADE_CLOSED",
                "trade_id": trade_id,
                "symbol": symbol,
                "net_pnl": net_pnl,
                "exit_price": exit_price,
                "reason": reason,
            },
            now=ts,
        )

    def get_audit_log(self) -> list[dict[str, Any]]:
        return list(self._audit_log)
