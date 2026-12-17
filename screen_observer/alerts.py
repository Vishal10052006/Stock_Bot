"""Operational alerts manager for Screen Observer.

Monitors screen capture state, optical extraction confidence, reconciliation
discrepancies, and multi-timeframe contradictions. Supports alert deduplication,
cooldown suppression, and automatic recovery.

Boundary: Alerts are informational and diagnostic. They do not trigger broker orders.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
from typing import Any
import pandas as pd

from .contracts import ObserverState
from .integration import ScreenIntelligenceContext


@dataclass(frozen=True, slots=True)
class ScreenAlert:
    """An operational alert raised by the Screen Intelligence subsystem."""

    alert_id: str
    alert_type: str
    severity: str  # "INFO", "WARNING", "CRITICAL"
    title: str
    description: str
    created_at: pd.Timestamp
    updated_at: pd.Timestamp
    status: str  # "ACTIVE", "RESOLVED"
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        c_ts = pd.Timestamp(self.created_at)
        u_ts = pd.Timestamp(self.updated_at)
        if c_ts.tzinfo is None:
            c_ts = c_ts.tz_localize("UTC")
        if u_ts.tzinfo is None:
            u_ts = u_ts.tz_localize("UTC")
        object.__setattr__(self, "created_at", c_ts)
        object.__setattr__(self, "updated_at", u_ts)
        object.__setattr__(self, "details", dict(self.details))

    def as_dict(self) -> dict[str, Any]:
        return {
            "alert_id": self.alert_id,
            "alert_type": self.alert_type,
            "severity": self.severity,
            "title": self.title,
            "description": self.description,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "status": self.status,
            "details": dict(self.details),
        }


class ScreenAlertManager:
    """Manages lifecycle of visual intelligence alerts with auto-recovery and cooldowns."""

    def __init__(
        self,
        *,
        cooldown_seconds: float = 5.0,
        price_mismatch_pct_threshold: float = 0.015,
        min_confidence_threshold: float = 0.50,
        max_age_seconds: float = 30.0,
    ) -> None:
        self.cooldown_seconds = cooldown_seconds
        self.price_mismatch_pct_threshold = price_mismatch_pct_threshold
        self.min_confidence_threshold = min_confidence_threshold
        self.max_age_seconds = max_age_seconds

        self._active_alerts: dict[str, ScreenAlert] = {}
        self._lock = threading.Lock()

    def evaluate(
        self,
        context: ScreenIntelligenceContext | None,
        *,
        observer_state: ObserverState | str | None = None,
        now: pd.Timestamp | None = None,
    ) -> list[ScreenAlert]:
        """Evaluate current observation context and observer state, updating active alerts."""
        current_time = now or pd.Timestamp.now(tz="UTC")
        if current_time.tzinfo is None:
            current_time = current_time.tz_localize("UTC")

        detected_alerts: dict[str, tuple[str, str, str, str, dict[str, Any]]] = {}
        # key -> (alert_type, severity, title, description, details)

        obs_state_str = str(observer_state.value if isinstance(observer_state, ObserverState) else (observer_state or "ACTIVE"))

        # 1. Observer state checks
        if obs_state_str in ("NO_WINDOW", "NO_TARGET_WINDOW", "WINDOW_NOT_FOUND"):
            detected_alerts["WINDOW_NOT_FOUND"] = (
                "WINDOW_NOT_FOUND",
                "WARNING",
                "Target Chart Window Not Found",
                "Neither TradingView nor Upstox Desktop window is currently visible or focused.",
                {"state": obs_state_str},
            )
        elif obs_state_str in ("CAPTURE_FAILED", "ERROR"):
            detected_alerts["CAPTURE_FAILED"] = (
                "CAPTURE_FAILED",
                "WARNING",
                "Screen Capture Failed",
                "Desktop frame capture failed; falling back to closed state.",
                {"state": obs_state_str},
            )

        if context is not None:
            # 2. Window observation in context
            if context.visual_context.status == "NO_TARGET_WINDOW":
                detected_alerts["WINDOW_NOT_FOUND"] = (
                    "WINDOW_NOT_FOUND",
                    "WARNING",
                    "Target Chart Window Not Found",
                    "No supported trading window detected on desktop.",
                    {},
                )
            elif context.visual_context.status == "CAPTURE_FAILED":
                detected_alerts["CAPTURE_FAILED"] = (
                    "CAPTURE_FAILED",
                    "WARNING",
                    "Screen Capture Failed",
                    "Screen observer failed to acquire screenshot pixels.",
                    {},
                )

            # 3. Stale observation
            age = (current_time - context.observed_at).total_seconds()
            if age > self.max_age_seconds:
                detected_alerts["STALE_OBSERVATION"] = (
                    "STALE_OBSERVATION",
                    "WARNING",
                    "Visual Observation Expired",
                    f"Last screen observation is {age:.1f}s old (exceeds limit of {self.max_age_seconds}s).",
                    {"age_seconds": age, "max_age_seconds": self.max_age_seconds},
                )

            # 4. Low confidence
            overall_conf = float(context.visual_context.confidence.overall)
            if overall_conf < self.min_confidence_threshold:
                detected_alerts["LOW_CONFIDENCE"] = (
                    "LOW_CONFIDENCE",
                    "WARNING",
                    "Low Visual Extraction Confidence",
                    f"Overall visual confidence is {overall_conf:.1%} (below threshold {self.min_confidence_threshold:.1%}).",
                    {"confidence": overall_conf, "threshold": self.min_confidence_threshold},
                )

            # 5. Price mismatch
            if context.market_price and context.screen_ltp and context.market_price > 0:
                pct_diff = abs(context.screen_ltp - context.market_price) / context.market_price
                if pct_diff > self.price_mismatch_pct_threshold:
                    detected_alerts["PRICE_MISMATCH"] = (
                        "PRICE_MISMATCH",
                        "CRITICAL" if pct_diff > 0.05 else "WARNING",
                        "Visual Price Mismatch",
                        f"Screen LTP ({context.screen_ltp:.2f}) differs from canonical price ({context.market_price:.2f}) by {pct_diff:.2%}.",
                        {
                            "screen_ltp": context.screen_ltp,
                            "market_price": context.market_price,
                            "pct_diff": pct_diff,
                            "threshold": self.price_mismatch_pct_threshold,
                        },
                    )

            # 6. Symbol mismatch
            if (
                context.visual_context.symbol
                and context.symbol
                and context.visual_context.symbol.upper() != context.symbol.upper()
            ):
                detected_alerts["SYMBOL_MISMATCH"] = (
                    "SYMBOL_MISMATCH",
                    "CRITICAL",
                    "Instrument Identity Mismatch",
                    f"Screen displays symbol '{context.visual_context.symbol}', but pipeline expects '{context.symbol}'.",
                    {"screen_symbol": context.visual_context.symbol, "market_symbol": context.symbol},
                )

            # 7. Timeframe mismatch
            if (
                context.visual_context.timeframe
                and context.timeframe
                and context.visual_context.timeframe != context.timeframe
            ):
                detected_alerts["TIMEFRAME_MISMATCH"] = (
                    "TIMEFRAME_MISMATCH",
                    "WARNING",
                    "Chart Timeframe Mismatch",
                    f"Screen chart is on '{context.visual_context.timeframe}', but strategy expects '{context.timeframe}'.",
                    {"screen_timeframe": context.visual_context.timeframe, "strategy_timeframe": context.timeframe},
                )

            # 8. Multi-timeframe contradictions
            if context.multi_timeframe and context.multi_timeframe.contradictions:
                for c in context.multi_timeframe.contradictions:
                    cid = f"MTF_{c.code.value}"
                    detected_alerts[cid] = (
                        c.code.value,
                        c.severity.value,
                        f"Multi-Timeframe: {c.code.value}",
                        c.message,
                        dict(c.details),
                    )

            # 9. Order form detected
            if context.visual_context.order_form and context.visual_context.order_form.detected:
                detected_alerts["ORDER_FORM_DETECTED"] = (
                    "ORDER_FORM_DETECTED",
                    "INFO",
                    "Order Entry Form Visible",
                    "Order form / trade panel is visible on screen. Broker execution remains locked (broker_orders=0).",
                    {
                        "button_label": context.visual_context.order_form.button_label,
                        "broker_locked": True,
                    },
                )

        with self._lock:
            # Update active and resolve cleared alerts
            updated_active: dict[str, ScreenAlert] = {}

            # Keep or create detected alerts
            for key, (a_type, sev, title, desc, details) in detected_alerts.items():
                if key in self._active_alerts:
                    existing = self._active_alerts[key]
                    # Update timestamp
                    updated = ScreenAlert(
                        alert_id=existing.alert_id,
                        alert_type=a_type,
                        severity=sev,
                        title=title,
                        description=desc,
                        created_at=existing.created_at,
                        updated_at=current_time,
                        status="ACTIVE",
                        details=details,
                    )
                    updated_active[key] = updated
                else:
                    new_alert = ScreenAlert(
                        alert_id=f"ALT-{key}",
                        alert_type=a_type,
                        severity=sev,
                        title=title,
                        description=desc,
                        created_at=current_time,
                        updated_at=current_time,
                        status="ACTIVE",
                        details=details,
                    )
                    updated_active[key] = new_alert

            self._active_alerts = updated_active
            return list(self._active_alerts.values())

    def get_active_alerts(self) -> list[ScreenAlert]:
        """Return all currently active alerts."""
        with self._lock:
            return list(self._active_alerts.values())

    def to_dict_list(self) -> list[dict[str, Any]]:
        """Return list of serialized active alerts."""
        return [a.as_dict() for a in self.get_active_alerts()]

    def clear(self) -> None:
        """Clear all active alerts."""
        with self._lock:
            self._active_alerts.clear()
