"""Evidence timeline and audit log for Screen Observer.

Maintains a bounded, thread-safe sequence of screen-related events (captures,
reconciliations, discrepancies, contradictions, state changes) for operator
review, debugging, and post-trade audit.

Safeguard: Never stores raw desktop screenshots or unredacted sensitive input in logs.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import json
from pathlib import Path
import threading
from typing import Any
import uuid
import pandas as pd


@dataclass(frozen=True, slots=True)
class ScreenTimelineEvent:
    """An immutable audit event representing an observation or operational change."""

    event_id: str
    timestamp: pd.Timestamp
    event_type: str
    severity: str  # "INFO", "WARNING", "CRITICAL"
    symbol: str | None
    timeframe: str | None
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        ts = pd.Timestamp(self.timestamp)
        if ts.tzinfo is None:
            ts = ts.tz_localize("UTC")
        object.__setattr__(self, "timestamp", ts)
        object.__setattr__(self, "details", dict(self.details))

    def as_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp.isoformat(),
            "event_type": self.event_type,
            "severity": self.severity,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "message": self.message,
            "details": dict(self.details),
        }


class ScreenEvidenceTimeline:
    """Bounded, thread-safe audit event timeline with deduplication and file persistence."""

    def __init__(
        self,
        *,
        max_events: int = 200,
        dedup_window_seconds: float = 3.0,
        persist_path: Path | str | None = None,
    ) -> None:
        if max_events <= 0:
            raise ValueError("max_events must be positive")
        self.max_events = max_events
        self.dedup_window_seconds = dedup_window_seconds
        self.persist_path = Path(persist_path) if persist_path else None
        self._events: deque[ScreenTimelineEvent] = deque(maxlen=max_events)
        self._lock = threading.Lock()
        self._last_event_signature: str | None = None
        self._last_event_time: pd.Timestamp | None = None

        if self.persist_path and self.persist_path.exists():
            self._load_persisted()

    def record_event(
        self,
        event_type: str,
        message: str,
        *,
        severity: str = "INFO",
        symbol: str | None = None,
        timeframe: str | None = None,
        details: dict[str, Any] | None = None,
        timestamp: pd.Timestamp | None = None,
    ) -> ScreenTimelineEvent | None:
        """Record an event with deduplication against recent identical events."""
        now = timestamp or pd.Timestamp.now(tz="UTC")
        if now.tzinfo is None:
            now = now.tz_localize("UTC")

        sig = f"{event_type}:{severity}:{symbol}:{timeframe}:{message}"
        details_dict = details or {}

        with self._lock:
            # Check deduplication
            if self._last_event_signature == sig and self._last_event_time is not None:
                elapsed = (now - self._last_event_time).total_seconds()
                if 0 <= elapsed < self.dedup_window_seconds:
                    return None  # Suppress duplicate

            event = ScreenTimelineEvent(
                event_id=f"EVT-{uuid.uuid4().hex[:8].upper()}",
                timestamp=now,
                event_type=event_type,
                severity=severity,
                symbol=symbol,
                timeframe=timeframe,
                message=message,
                details=details_dict,
            )

            self._events.append(event)
            self._last_event_signature = sig
            self._last_event_time = now

            if self.persist_path:
                self._append_to_file(event)

            return event

    def get_recent_events(self, limit: int = 50) -> list[ScreenTimelineEvent]:
        """Return the most recent events, sorted newest first."""
        with self._lock:
            events_copy = list(self._events)
        return list(reversed(events_copy))[:limit]

    def to_dict_list(self, limit: int = 50) -> list[dict[str, Any]]:
        """Return serialized list of recent events."""
        return [e.as_dict() for e in self.get_recent_events(limit)]

    def clear(self) -> None:
        """Clear in-memory buffer."""
        with self._lock:
            self._events.clear()
            self._last_event_signature = None
            self._last_event_time = None

    def _append_to_file(self, event: ScreenTimelineEvent) -> None:
        try:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.persist_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event.as_dict()) + "\n")
        except OSError:
            pass

    def _load_persisted(self) -> None:
        try:
            with open(self.persist_path, "r", encoding="utf-8") as f:
                lines = f.readlines()
                for line in lines[-self.max_events :]:
                    data = json.loads(line)
                    ev = ScreenTimelineEvent(
                        event_id=data["event_id"],
                        timestamp=pd.Timestamp(data["timestamp"]),
                        event_type=data["event_type"],
                        severity=data["severity"],
                        symbol=data.get("symbol"),
                        timeframe=data.get("timeframe"),
                        message=data["message"],
                        details=data.get("details", {}),
                    )
                    self._events.append(ev)
        except (OSError, json.JSONDecodeError):
            pass

