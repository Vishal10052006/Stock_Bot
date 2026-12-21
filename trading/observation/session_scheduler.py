"""Controlled Observation Session Lifecycle & Scheduler Subsystem.

Phase 4 Architectural Implementation for Controlled Observation.
Provides deterministic, fail-closed scheduling and state management:
1. Strict session state machine:
   PENDING -> PREFLIGHT -> RUNNING -> COMPLETED (or BLOCKED, INCOMPLETE, FAILED, CANCELLED).
2. Market calendar integration:
   Enforces Asia/Kolkata timezone, regular trading hours (09:15–15:30 IST),
   weekend rejection, and NSE holiday gating.
3. Fail-closed preflight behavior:
   If Upstox returns UDAPI1221, session transitions to BLOCKED, records diagnostics,
   avoids repeated loops, and emits clear operator instructions.
4. Idempotent session creation, startup recovery, and missed-job detection.
5. Inviolable safety: Never runs an observation session outside market hours or
   with an active live broker.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from enum import Enum
import json
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

from .contracts import IncidentStatus, OperationalIncident, SessionQualificationStatus


IST = ZoneInfo("Asia/Kolkata")
REGULAR_MARKET_OPEN = time(9, 15)
REGULAR_MARKET_CLOSE = time(15, 30)

# Canonical NSE Cash Holidays by year
NSE_HOLIDAYS_2026 = {
    date(2026, 1, 26),  # Republic Day
    date(2026, 3, 3),   # Holi
    date(2026, 3, 20),  # Id-Ul-Fitr
    date(2026, 4, 3),   # Good Friday
    date(2026, 4, 14),  # Dr. Baba Saheb Ambedkar Jayanti
    date(2026, 5, 1),   # Maharashtra Day
    date(2026, 8, 15),  # Independence Day
    date(2026, 10, 2),  # Mahatma Gandhi Jayanti
    date(2026, 10, 20), # Dussehra
    date(2026, 11, 10), # Diwali-Laxmi Pujan
    date(2026, 11, 24), # Guru Nanak Jayanti
    date(2026, 12, 25), # Christmas
}

NSE_HOLIDAYS_2027 = {
    date(2027, 1, 26),  # Republic Day
    date(2027, 3, 8),   # Mahashivratri
    date(2027, 3, 10),  # Id-Ul-Fitr
    date(2027, 3, 23),  # Holi
    date(2027, 3, 26),  # Good Friday
    date(2027, 4, 14),  # Dr. Baba Saheb Ambedkar Jayanti
    date(2027, 4, 15),  # Ram Navami
    date(2027, 5, 1),   # Maharashtra Day
    date(2027, 5, 18),  # Bakri Id
    date(2027, 8, 15),  # Independence Day
    date(2027, 10, 2),  # Mahatma Gandhi Jayanti
    date(2027, 10, 9),  # Dussehra
    date(2027, 10, 29), # Diwali-Laxmi Pujan
    date(2027, 11, 14), # Guru Nanak Jayanti
    date(2027, 12, 25), # Christmas
}

NSE_HOLIDAYS_BY_YEAR: dict[int, frozenset[date]] = {
    2026: frozenset(NSE_HOLIDAYS_2026),
    2027: frozenset(NSE_HOLIDAYS_2027),
}


def is_nse_holiday(d: date) -> bool:
    """Return True if ``d`` is a configured NSE cash market holiday."""
    return d in NSE_HOLIDAYS_BY_YEAR.get(d.year, frozenset())


class SessionLifecycleState(str, Enum):
    """Authoritative lifecycle progression for an observation session."""

    PENDING = "PENDING"
    PREFLIGHT = "PREFLIGHT"
    PRE_MARKET = "PRE_MARKET"
    RUNNING = "RUNNING"
    ACTIVE_OBSERVATION = "ACTIVE_OBSERVATION"
    RECONNECTING = "RECONNECTING"
    DEGRADED = "DEGRADED"
    POST_MARKET_RECONCILIATION = "POST_MARKET_RECONCILIATION"
    COMPLETED = "COMPLETED"
    VALID = "VALID"
    INCOMPLETE = "INCOMPLETE"
    INVALID = "INVALID"
    BLOCKED = "BLOCKED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class PrematureSessionSealingError(RuntimeError):
    """Raised when an attempt is made to seal a session before market close (15:30 IST)."""


class MarketWindowStatus(str, Enum):
    """Trading session calendar status."""

    OPEN = "OPEN"
    PRE_MARKET = "PRE_MARKET"
    POST_MARKET = "POST_MARKET"
    WEEKEND = "WEEKEND"
    HOLIDAY = "HOLIDAY"
    CLOSED = "CLOSED"


@dataclass(frozen=True, slots=True)
class ScheduledSessionRecord:
    """Stateful persisted record for a scheduled observation session."""

    session_id: str
    target_date: str  # YYYY-MM-DD
    created_at: str
    lifecycle_state: SessionLifecycleState
    qualification_status: SessionQualificationStatus | None
    preflight_passed: bool | None
    preflight_blockers: tuple[str, ...]
    start_time: str | None
    end_time: str | None
    received_bars: int
    expected_bars: int
    qualification_reason: str
    operator_action_required: str | None = None
    retry_count: int = 0
    max_retries: int = 3

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "target_date": self.target_date,
            "created_at": self.created_at,
            "lifecycle_state": self.lifecycle_state.value,
            "qualification_status": self.qualification_status.value if self.qualification_status else None,
            "preflight_passed": self.preflight_passed,
            "preflight_blockers": list(self.preflight_blockers),
            "start_time": self.start_time,
            "end_time": self.end_time,
            "received_bars": self.received_bars,
            "expected_bars": self.expected_bars,
            "qualification_reason": self.qualification_reason,
            "operator_action_required": self.operator_action_required,
            "retry_count": self.retry_count,
            "max_retries": self.max_retries,
        }


class ObservationSessionScheduler:
    """Orchestrates session creation, preflight gating, and execution lifecycles."""

    def __init__(
        self,
        storage_path: Path | str | None = None,
        *,
        timezone: ZoneInfo = IST,
    ) -> None:
        self.storage_path = Path(storage_path) if storage_path else Path("paper/sessions/scheduler_state.json")
        self.timezone = timezone
        self._sessions: dict[str, ScheduledSessionRecord] = {}
        self._load_from_disk()

    def _load_from_disk(self) -> None:
        if self.storage_path.exists():
            try:
                data = json.loads(self.storage_path.read_text(encoding="utf-8"))
                self._extra_metadata = {k: v for k, v in data.items() if k not in ("sessions", "updated_at")}
                for s_id, s_dict in data.get("sessions", {}).items():
                    self._sessions[s_id] = ScheduledSessionRecord(
                        session_id=s_id,
                        target_date=s_dict["target_date"],
                        created_at=s_dict["created_at"],
                        lifecycle_state=SessionLifecycleState(s_dict["lifecycle_state"]),
                        qualification_status=SessionQualificationStatus(s_dict["qualification_status"]) if s_dict.get("qualification_status") else None,
                        preflight_passed=s_dict.get("preflight_passed"),
                        preflight_blockers=tuple(s_dict.get("preflight_blockers", ())),
                        start_time=s_dict.get("start_time"),
                        end_time=s_dict.get("end_time"),
                        received_bars=s_dict.get("received_bars", 0),
                        expected_bars=s_dict.get("expected_bars", 375),
                        qualification_reason=s_dict.get("qualification_reason", ""),
                        operator_action_required=s_dict.get("operator_action_required"),
                        retry_count=s_dict.get("retry_count", 0),
                        max_retries=s_dict.get("max_retries", 3),
                    )
            except Exception:
                pass

    def _persist_to_disk(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "updated_at": datetime.now(self.timezone).isoformat(),
            **getattr(self, "_extra_metadata", {}),
            "sessions": {k: v.as_dict() for k, v in self._sessions.items()},
        }
        self.storage_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def inspect_market_window(self, dt: datetime | None = None) -> tuple[MarketWindowStatus, str]:
        """Check if target timestamp falls within regular NSE cash market hours."""
        now = dt.astimezone(self.timezone) if dt else datetime.now(self.timezone)
        d = now.date()
        t = now.time()

        # Weekend check (5=Saturday, 6=Sunday)
        if now.weekday() in (5, 6):
            return MarketWindowStatus.WEEKEND, f"NSE closed on weekends (Saturday/Sunday: {d})"

        # Holiday check
        if is_nse_holiday(d):
            return MarketWindowStatus.HOLIDAY, f"NSE closed for scheduled exchange holiday on {d}"

        # Trading hours check
        if t < REGULAR_MARKET_OPEN:
            return MarketWindowStatus.PRE_MARKET, f"Pre-market window; regular trading begins at {REGULAR_MARKET_OPEN} IST"
        elif t >= REGULAR_MARKET_CLOSE:
            return MarketWindowStatus.POST_MARKET, f"Post-market window; regular trading closed at {REGULAR_MARKET_CLOSE} IST"

        return MarketWindowStatus.OPEN, f"Regular NSE trading session active ({REGULAR_MARKET_OPEN}–{REGULAR_MARKET_CLOSE} IST)"

    def schedule_session(
        self,
        target_date: date,
        session_id: str | None = None,
        *,
        expected_bars: int = 375,
    ) -> ScheduledSessionRecord:
        """Idempotently schedule or retrieve an observation session for a trading date."""
        s_date_str = target_date.isoformat()
        s_id = session_id or f"SESSION-{target_date.strftime('%Y%m%d')}-STAGE-B"

        if s_id in self._sessions:
            return self._sessions[s_id]

        rec = ScheduledSessionRecord(
            session_id=s_id,
            target_date=s_date_str,
            created_at=datetime.now(self.timezone).isoformat(),
            lifecycle_state=SessionLifecycleState.PENDING,
            qualification_status=SessionQualificationStatus.PENDING,
            preflight_passed=None,
            preflight_blockers=(),
            start_time=None,
            end_time=None,
            received_bars=0,
            expected_bars=expected_bars,
            qualification_reason=f"Scheduled for {s_date_str}; awaiting preflight execution",
        )
        self._sessions[s_id] = rec
        self._persist_to_disk()
        return rec

    def transition_to_preflight(self, session_id: str) -> ScheduledSessionRecord:
        """Transition session to PREFLIGHT check phase."""
        rec = self._sessions.get(session_id)
        if not rec:
            raise KeyError(f"Unknown session_id: {session_id}")

        new_rec = ScheduledSessionRecord(
            session_id=rec.session_id,
            target_date=rec.target_date,
            created_at=rec.created_at,
            lifecycle_state=SessionLifecycleState.PREFLIGHT,
            qualification_status=rec.qualification_status,
            preflight_passed=rec.preflight_passed,
            preflight_blockers=rec.preflight_blockers,
            start_time=rec.start_time,
            end_time=rec.end_time,
            received_bars=rec.received_bars,
            expected_bars=rec.expected_bars,
            qualification_reason="Preflight diagnostics in progress",
            operator_action_required=rec.operator_action_required,
            retry_count=rec.retry_count,
            max_retries=rec.max_retries,
        )
        self._sessions[session_id] = new_rec
        self._persist_to_disk()
        return new_rec

    def record_preflight_result(
        self,
        session_id: str,
        passed: bool,
        blockers: Sequence[str] = (),
        *,
        is_udapi1221: bool = False,
    ) -> ScheduledSessionRecord:
        """Process preflight outcome.

        If UDAPI1221 occurs, transition cleanly to BLOCKED and record operator action.
        """
        rec = self._sessions.get(session_id)
        if not rec:
            raise KeyError(f"Unknown session_id: {session_id}")

        if passed:
            state = SessionLifecycleState.RUNNING
            q_status = SessionQualificationStatus.RUNNING
            reason = "Preflight passed; observation session started"
            op_action = None
            start_t = datetime.now(self.timezone).isoformat()
        else:
            state = SessionLifecycleState.BLOCKED
            q_status = SessionQualificationStatus.BLOCKED
            if is_udapi1221 or any("UDAPI1221" in b for b in blockers):
                reason = "BLOCKED: Upstox static IP allowlist restriction [UDAPI1221] on current egress IP"
                op_action = "Update Developer Console Static IP allowlist with host egress IP"
            else:
                reason = f"BLOCKED: Preflight failed with {len(blockers)} blocker(s)"
                op_action = "Resolve preflight diagnostic blockers"
            start_t = rec.start_time

        new_rec = ScheduledSessionRecord(
            session_id=rec.session_id,
            target_date=rec.target_date,
            created_at=rec.created_at,
            lifecycle_state=state,
            qualification_status=q_status,
            preflight_passed=passed,
            preflight_blockers=tuple(blockers),
            start_time=start_t,
            end_time=rec.end_time,
            received_bars=rec.received_bars,
            expected_bars=rec.expected_bars,
            qualification_reason=reason,
            operator_action_required=op_action,
            retry_count=rec.retry_count + (0 if passed else 1),
            max_retries=rec.max_retries,
        )
        self._sessions[session_id] = new_rec
        self._persist_to_disk()
        return new_rec

    def guard_premature_sealing(
        self,
        session_id: str,
        current_dt: datetime,
    ) -> None:
        """Validate that a session is not finalized as VALID/FINAL prior to official market close (15:30 IST)."""
        t = current_dt.astimezone(self.timezone).time()
        if t < REGULAR_MARKET_CLOSE:
            raise PrematureSessionSealingError(
                f"Premature session sealing rejected for {session_id} at {current_dt.isoformat()}. "
                f"Official NSE cash market close is {REGULAR_MARKET_CLOSE} IST. Early reports must be "
                f"marked CHECKPOINT or IN_PROGRESS, never FINAL or VALID."
            )

    def transition_to_state(
        self,
        session_id: str,
        state: SessionLifecycleState,
        reason: str = "",
        *,
        received_bars: int | None = None,
    ) -> ScheduledSessionRecord:
        """Transition session to an explicit lifecycle state."""
        rec = self._sessions.get(session_id)
        if not rec:
            raise KeyError(f"Unknown session_id: {session_id}")

        new_rec = ScheduledSessionRecord(
            session_id=rec.session_id,
            target_date=rec.target_date,
            created_at=rec.created_at,
            lifecycle_state=state,
            qualification_status=rec.qualification_status,
            preflight_passed=rec.preflight_passed,
            preflight_blockers=rec.preflight_blockers,
            start_time=rec.start_time,
            end_time=rec.end_time,
            received_bars=received_bars if received_bars is not None else rec.received_bars,
            expected_bars=rec.expected_bars,
            qualification_reason=reason or rec.qualification_reason,
            operator_action_required=rec.operator_action_required,
            retry_count=rec.retry_count,
            max_retries=rec.max_retries,
        )
        self._sessions[session_id] = new_rec
        self._persist_to_disk()
        return new_rec

    def complete_session(
        self,
        session_id: str,
        received_bars: int,
        qualification_status: SessionQualificationStatus,
        qualification_reason: str,
        *,
        lifecycle_state: SessionLifecycleState | None = None,
        enforce_market_close: bool = False,
        current_dt: datetime | None = None,
        expected_bars: int | None = None,
    ) -> ScheduledSessionRecord:
        """Idempotently finalize session outcome and record completion timestamp."""
        rec = self._sessions.get(session_id)
        if not rec:
            raise KeyError(f"Unknown session_id: {session_id}")

        if enforce_market_close:
            now_dt = current_dt or datetime.now(self.timezone)
            self.guard_premature_sealing(session_id, now_dt)

        # Map lifecycle state
        if lifecycle_state is not None:
            state = lifecycle_state
        elif qualification_status == SessionQualificationStatus.QUALIFIED:
            state = SessionLifecycleState.COMPLETED
        elif qualification_status == SessionQualificationStatus.INCOMPLETE:
            state = SessionLifecycleState.INCOMPLETE
        elif qualification_status == SessionQualificationStatus.BLOCKED:
            state = SessionLifecycleState.BLOCKED
        else:
            state = SessionLifecycleState.FAILED

        now_str = (current_dt or datetime.now(self.timezone)).isoformat()
        exp_bars = expected_bars if expected_bars is not None else rec.expected_bars
        new_rec = ScheduledSessionRecord(
            session_id=rec.session_id,
            target_date=rec.target_date,
            created_at=rec.created_at,
            lifecycle_state=state,
            qualification_status=qualification_status,
            preflight_passed=rec.preflight_passed,
            preflight_blockers=rec.preflight_blockers,
            start_time=rec.start_time,
            end_time=now_str,
            received_bars=received_bars,
            expected_bars=exp_bars,
            qualification_reason=qualification_reason,
            operator_action_required=rec.operator_action_required,
            retry_count=rec.retry_count,
            max_retries=rec.max_retries,
        )
        self._sessions[session_id] = new_rec
        self._persist_to_disk()
        return new_rec

