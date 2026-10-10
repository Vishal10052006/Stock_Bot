"""Voice and speech copilot interface for Maahi."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class VoiceAlert:
    """Spoken speech notification emitted by Maahi."""

    alert_id: str
    message: str
    category: str
    priority: str
    created_at: str


class MaahiVoice:
    """Speech dialogue generation and alert manager for Maahi desk partner."""

    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self._history: list[VoiceAlert] = []
        self._last_spoken_signal: str | None = None

    def format_signal_announcement(self, signal: Mapping[str, Any]) -> str:
        """Construct natural spoken voice announcement for a newly generated signal."""
        action = signal.get("signal", "WAIT")
        symbol = signal.get("symbol", "the stock")
        entry = signal.get("entry")
        target = signal.get("target")
        stop = signal.get("stop_loss")
        rr = signal.get("risk_reward")

        if action in {"BUY", "SELL"}:
            direction = "BUY" if action == "BUY" else "SHORT SELL"
            parts = [
                f"Maahi here. Valid {direction} setup identified on {symbol}.",
            ]
            if entry is not None:
                parts.append(f"Entry level is ₹{float(entry):.2f}.")
            if target is not None:
                parts.append(f"Target is ₹{float(target):.2f}.")
            if stop is not None:
                parts.append(f"Stop loss is ₹{float(stop):.2f}.")
            if rr is not None:
                parts.append(f"Payoff is {float(rr):.2f} R.")
            return " ".join(parts)
        return f"Maahi monitoring {symbol}. No actionable setup authorized. Staying patient in WAIT mode."

    def format_target_hit(self, symbol: str, price: float, target: float) -> str:
        return f"Attention: Target reached on {symbol} at ₹{price:.2f}. Setup captured full projected reward."

    def format_stop_hit(self, symbol: str, price: float, stop: float) -> str:
        return f"Alert: Stop loss touched on {symbol} at ₹{price:.2f}. Capital protection gate active."

    def format_morning_brief(self, watchlist: list[str]) -> str:
        stocks = ", ".join(watchlist[:5]) if watchlist else "NSE top stocks"
        return f"Good morning! Maahi desk intelligence is online. Pre-market checks passed. Monitoring {stocks}."

    def create_alert(
        self,
        message: str,
        category: str = "SIGNAL",
        priority: str = "NORMAL",
    ) -> VoiceAlert:
        alert = VoiceAlert(
            alert_id=f"VOICE-{len(self._history) + 1}",
            message=message,
            category=category,
            priority=priority,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        self._history.append(alert)
        return alert

    def should_announce_signal(self, signal_id: str) -> bool:
        if not signal_id or signal_id == self._last_spoken_signal:
            return False
        self._last_spoken_signal = signal_id
        return True

