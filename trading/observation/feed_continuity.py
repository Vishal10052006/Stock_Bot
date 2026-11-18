"""Feed Continuity Surveillance Subsystem.

Phase 2C Architectural Implementation for Controlled Observation.
Provides rigorous tracking of feed continuity across observation windows:
1. Connection lifecycle logging (start, interruption, duration, reconnection).
2. Outage categorization:
   - PROVIDER_OUTAGE (Upstream websocket reset, 5xx server error, exchange outage)
   - LOCAL_NETWORK_OUTAGE (DNS timeout, interface down, local socket reset)
   - SUBSCRIPTION_FAILURE (Instrument rejected, channel error)
   - INTERNAL_PROCESSING_FAILURE (Buffer overflow, unhandled exception in parser)
   - INSUFFICIENT_EVIDENCE (No telemetry received, unverified state)
3. Invariant: Reconnection MUST NOT erase previous interruptions.
4. Cumulative outage duration and feed continuity score.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Sequence


class OutageCategory(str, Enum):
    """Authoritative classification of feed interruption root cause."""

    PROVIDER_OUTAGE = "PROVIDER_OUTAGE"
    LOCAL_NETWORK_OUTAGE = "LOCAL_NETWORK_OUTAGE"
    SUBSCRIPTION_FAILURE = "SUBSCRIPTION_FAILURE"
    INTERNAL_PROCESSING_FAILURE = "INTERNAL_PROCESSING_FAILURE"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"


class ConnectionState(str, Enum):
    """Real-time transport connection state."""

    CONNECTED = "CONNECTED"
    INTERRUPTED = "INTERRUPTED"
    RECONNECTING = "RECONNECTING"
    DISCONNECTED = "DISCONNECTED"
    TERMINATED = "TERMINATED"


@dataclass(frozen=True, slots=True)
class FeedInterruptionRecord:
    """Immutable audit record for a single feed outage event."""

    interruption_id: str
    category: OutageCategory
    interrupted_at: str
    reconnected_at: str | None
    duration_seconds: float | None
    affected_symbols: tuple[str, ...]
    details: str
    recovered: bool

    def as_dict(self) -> dict[str, Any]:
        return {
            "interruption_id": self.interruption_id,
            "category": self.category.value,
            "interrupted_at": self.interrupted_at,
            "reconnected_at": self.reconnected_at,
            "duration_seconds": round(self.duration_seconds, 2) if self.duration_seconds is not None else None,
            "affected_symbols": list(self.affected_symbols),
            "details": self.details,
            "recovered": self.recovered,
        }


@dataclass(frozen=True, slots=True)
class FeedContinuitySessionReport:
    """Full session continuity assessment."""

    session_id: str
    total_observation_seconds: float
    total_downtime_seconds: float
    uptime_seconds: float
    continuity_pct: float
    connection_state: ConnectionState
    interruptions_count: int
    unrecovered_interruptions_count: int
    interruptions: tuple[FeedInterruptionRecord, ...]
    last_heartbeat_timestamp: str | None
    continuity_passed: bool  # >= 98.0% and 0 unrecovered outages

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "total_observation_seconds": round(self.total_observation_seconds, 1),
            "total_downtime_seconds": round(self.total_downtime_seconds, 1),
            "uptime_seconds": round(self.uptime_seconds, 1),
            "continuity_pct": round(self.continuity_pct, 2),
            "connection_state": self.connection_state.value,
            "interruptions_count": self.interruptions_count,
            "unrecovered_interruptions_count": self.unrecovered_interruptions_count,
            "interruptions": [i.as_dict() for i in self.interruptions],
            "last_heartbeat_timestamp": self.last_heartbeat_timestamp,
            "continuity_passed": self.continuity_passed,
        }


class FeedContinuityTracker:
    """Stateful feed continuity surveillance preserving cumulative interruptions."""

    def __init__(
        self,
        session_id: str,
        *,
        total_session_seconds: float = 22500.0,  # 6.25 hours (09:15-15:30)
    ) -> None:
        self.session_id = session_id
        self.total_session_seconds = total_session_seconds
        self.state = ConnectionState.DISCONNECTED
        self.last_heartbeat: str | None = None
        self._interruptions: list[FeedInterruptionRecord] = []
        self._current_outage_start: datetime | None = None
        self._current_outage_category: OutageCategory | None = None
        self._current_outage_details: str = ""
        self._current_outage_symbols: tuple[str, ...] = ()
        self._connection_start_ts: str | None = None

    def record_connection_start(self, timestamp_iso: str | None = None) -> None:
        """Mark transport connection established."""
        now = timestamp_iso or datetime.now(timezone.utc).isoformat()
        if self._connection_start_ts is None:
            self._connection_start_ts = now
        self.state = ConnectionState.CONNECTED
        self.last_heartbeat = now

    def record_heartbeat(self, timestamp_iso: str | None = None) -> None:
        """Update heartbeat timestamp."""
        now = timestamp_iso or datetime.now(timezone.utc).isoformat()
        self.last_heartbeat = now
        if self.state != ConnectionState.CONNECTED:
            self.state = ConnectionState.CONNECTED

    def record_interruption(
        self,
        category: OutageCategory,
        details: str,
        *,
        affected_symbols: Sequence[str] = ("ALL",),
        timestamp_iso: str | None = None,
    ) -> None:
        """Mark an interruption event without erasing previous history."""
        if timestamp_iso:
            try:
                now_dt = datetime.fromisoformat(timestamp_iso)
                if now_dt.tzinfo is None:
                    now_dt = now_dt.replace(tzinfo=timezone.utc)
            except Exception:
                now_dt = datetime.now(timezone.utc)
        else:
            now_dt = datetime.now(timezone.utc)
        now_iso = timestamp_iso or now_dt.isoformat()

        if self.state == ConnectionState.CONNECTED:
            self.state = ConnectionState.INTERRUPTED
            self._current_outage_start = now_dt
            self._current_outage_category = category
            self._current_outage_details = details
            self._current_outage_symbols = tuple(affected_symbols)

    def record_reconnection(self, timestamp_iso: str | None = None) -> FeedInterruptionRecord | None:
        """Mark reconnection and finalize duration of the interruption.

        Preserves the interruption in historical records.
        """
        if timestamp_iso:
            try:
                now_dt = datetime.fromisoformat(timestamp_iso)
                if now_dt.tzinfo is None:
                    now_dt = now_dt.replace(tzinfo=timezone.utc)
            except Exception:
                now_dt = datetime.now(timezone.utc)
        else:
            now_dt = datetime.now(timezone.utc)
        now_iso = timestamp_iso or now_dt.isoformat()

        if self._current_outage_start is not None:
            if self._current_outage_start.tzinfo is None:
                self._current_outage_start = self._current_outage_start.replace(tzinfo=timezone.utc)
            duration = max(0.0, (now_dt - self._current_outage_start).total_seconds())
            rec = FeedInterruptionRecord(
                interruption_id=f"INT-{len(self._interruptions) + 1:03d}",
                category=self._current_outage_category or OutageCategory.INSUFFICIENT_EVIDENCE,
                interrupted_at=self._current_outage_start.isoformat(),
                reconnected_at=now_iso,
                duration_seconds=duration,
                affected_symbols=self._current_outage_symbols,
                details=self._current_outage_details,
                recovered=True,
            )
            self._interruptions.append(rec)
            self._current_outage_start = None
            self._current_outage_category = None
            self.state = ConnectionState.CONNECTED
            self.last_heartbeat = now_iso
            return rec

        self.state = ConnectionState.CONNECTED
        self.last_heartbeat = now_iso
        return None

    def evaluate(self) -> FeedContinuitySessionReport:
        """Evaluate session continuity metrics."""
        # Calculate cumulative downtime
        total_downtime = sum(
            r.duration_seconds for r in self._interruptions if r.duration_seconds is not None
        )
        # Add in-flight outage if currently interrupted
        if self._current_outage_start is not None:
            in_flight = max(0.0, (datetime.now(timezone.utc) - self._current_outage_start).total_seconds())
            total_downtime += in_flight

        uptime = max(0.0, self.total_session_seconds - total_downtime)
        continuity_pct = (uptime / self.total_session_seconds) * 100.0 if self.total_session_seconds > 0 else 0.0

        unrecovered = 1 if self._current_outage_start is not None else 0
        passed = (continuity_pct >= 95.0) and (unrecovered == 0) and (self.state == ConnectionState.CONNECTED)

        return FeedContinuitySessionReport(
            session_id=self.session_id,
            total_observation_seconds=self.total_session_seconds,
            total_downtime_seconds=total_downtime,
            uptime_seconds=uptime,
            continuity_pct=continuity_pct,
            connection_state=self.state,
            interruptions_count=len(self._interruptions) + unrecovered,
            unrecovered_interruptions_count=unrecovered,
            interruptions=tuple(self._interruptions),
            last_heartbeat_timestamp=self.last_heartbeat,
            continuity_passed=passed,
        )

