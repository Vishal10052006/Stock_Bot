"""Detects ACCEPT TRADE button activation transitions and dispatches alerts."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import RLock
import time
from typing import Any, Callable, Mapping

from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
)

_IST = timezone(timedelta(hours=5, minutes=30))
_ACTIONABLE_DIRS = frozenset({"LONG", "SHORT", "BUY", "SELL"})
_BLOCKED_TOKENS = ("BLOCKED", "REJECT", "NO_TRADE", "WAIT")
_CONFIRMED_TOKENS = ("CONFIRMED", "APPROVED", "ELIGIBLE")


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num


def is_accept_active(setup: Mapping[str, Any] | None) -> bool:
    """Return True when the setup satisfies the UI ACCEPT TRADE activation rules."""
    if not isinstance(setup, Mapping):
        return False

    direction = str(setup.get("direction") or setup.get("signal") or "STAND_ASIDE").strip().upper()
    if direction not in _ACTIONABLE_DIRS:
        return False

    setup_status = str(setup.get("setup_status") or "").strip().upper()
    is_blocked = (
        any(tok in setup_status for tok in _BLOCKED_TOKENS)
        or setup.get("market_structure_blocked") is True
        or setup.get("is_entry_eligible") is False
    )
    if is_blocked:
        return False

    is_confirmed = setup_status == "VALID_SETUP" or any(tok in setup_status for tok in _CONFIRMED_TOKENS)
    if not is_confirmed:
        return False

    entry = _to_float(setup.get("entry"))
    stop_loss = _to_float(setup.get("stop_loss"))
    return entry is not None and entry > 0 and stop_loss is not None and stop_loss > 0


def _format_price(val: Any) -> str:
    num = _to_float(val)
    if num is None or num <= 0:
        return "N/A"
    return f"₹{num:,.2f}"


def _format_ist_time(raw_ts: Any) -> str:
    if isinstance(raw_ts, str) and raw_ts.strip():
        try:
            dt = datetime.fromisoformat(raw_ts.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(_IST).strftime("%H:%M:%S IST")
        except ValueError:
            return raw_ts.strip()
    return datetime.now(_IST).strftime("%H:%M:%S IST")


class AcceptTradeNotifier:
    """Tracks per-symbol ACCEPT TRADE state and emits alerts on inactive -> active transitions."""

    def __init__(
        self,
        notification_manager: NotificationManager,
        *,
        cooldown_seconds: float = 300.0,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._notification_manager = notification_manager
        self._cooldown_seconds = float(cooldown_seconds)
        self._clock = clock or time.monotonic
        self._lock = RLock()
        self._active_symbols: dict[str, bool] = {}
        self._last_sent: dict[str, tuple[tuple[Any, ...], float]] = {}

    def process_market_state(self, market_state: Mapping[str, Any] | None) -> list[Notification]:
        """Inspect market dashboard state and emit notifications for newly active ACCEPT TRADE setups."""
        if not isinstance(market_state, Mapping):
            return []

        setups: dict[str, Mapping[str, Any]] = {}
        multi = market_state.get("multi_trade_setups")
        if isinstance(multi, Mapping):
            for sym, setup in multi.items():
                if isinstance(setup, Mapping):
                    setups[str(sym).upper()] = setup

        if not setups:
            primary_sym = str(market_state.get("symbol") or "").strip().upper()
            primary_setup = market_state.get("trade_setup")
            if primary_sym and isinstance(primary_setup, Mapping):
                setups[primary_sym] = primary_setup

        emitted: list[Notification] = []
        now = self._clock()

        with self._lock:
            for sym, setup in setups.items():
                active = is_accept_active(setup)
                was_active = self._active_symbols.get(sym, False)
                self._active_symbols[sym] = active

                if not active or was_active:
                    continue

                direction = str(setup.get("direction") or setup.get("signal") or "").strip().upper()
                status = str(setup.get("setup_status") or "CONFIRMED SETUP").strip()
                entry = _to_float(setup.get("entry"))
                stop_loss = _to_float(setup.get("stop_loss"))
                target_1 = _to_float(setup.get("target_1"))
                target_2 = _to_float(setup.get("target_2"))

                sig = (sym, direction, status, entry, stop_loss, target_1)
                prev = self._last_sent.get(sym)
                if prev is not None:
                    prev_sig, prev_ts = prev
                    if prev_sig == sig and (now - prev_ts) < self._cooldown_seconds:
                        continue

                entry_zone = str(setup.get("entry_zone") or "").strip() or _format_price(entry)
                time_str = _format_ist_time(
                    setup.get("candle_timestamp")
                    or market_state.get("observed_at")
                    or market_state.get("timestamp")
                )
                decision_id = str(setup.get("decision_id") or f"ACCEPT-{sym}")

                lines = [
                    f"Direction: {direction}",
                    f"Status: {status}",
                    f"Entry: {entry_zone}",
                    f"Stop Loss: {_format_price(stop_loss)}",
                ]
                if target_1 is not None and target_1 > 0:
                    t_line = f"Target 1: {_format_price(target_1)}"
                    if target_2 is not None and target_2 > 0:
                        t_line += f" | Target 2: {_format_price(target_2)}"
                    lines.append(t_line)
                lines.append(f"Time: {time_str}")

                notif = self._notification_manager.emit(
                    NotificationType.DECISION_ALERT,
                    NotificationSeverity.INFO,
                    title=f"ACCEPT TRADE ACTIVE: {sym}",
                    message="\n".join(lines),
                    correlation_id=f"accept_trade:{decision_id}:{direction}:{entry}:{stop_loss}",
                    metadata={
                        "telegram": True,
                        "event": "accept_trade_activated",
                        "symbol": sym,
                        "direction": direction,
                        "decision_id": decision_id,
                    },
                )
                self._last_sent[sym] = (sig, now)
                emitted.append(notif)

        return emitted
