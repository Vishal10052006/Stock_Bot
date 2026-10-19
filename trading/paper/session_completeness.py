"""Session Completeness Verification (SB-PAPER-01.3.7.4.7C).

Provides authoritative, fail-closed validation to establish whether a snapshot
represents an authentic, fully completed intraday trading session before allowing
replay finalization, forced square-off, or multi-session equity rollover.

Core Safety Invariant:
    A missing final candle must NEVER be treated as proof that a session completed.
    A snapshot is incomplete if interrupted, truncated, or possessing contradictory/missing
    completion metadata.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Mapping

IST = timezone(timedelta(hours=5, minutes=30))

# Recognized terminal market/session statuses indicating complete end-of-day
ALLOWED_TERMINAL_STATUSES = frozenset({
    "POST_MARKET_CLOSED",
    "SESSION_CLOSED",
    "CLOSED",
    "MARKET_CLOSED",
})

# Statuses indicating that recording was stopped while market was still active
ACTIVE_INTERRUPTED_STATUSES = frozenset({
    "LIVE_OPEN",
    "PRE_MARKET",
    "OPEN",
    "INTRADAY",
    "RUNNING",
    "LIVE",
})


@dataclass(frozen=True)
class SessionCompletenessEvaluation:
    """Detailed evaluation result for session completeness."""

    is_complete: bool
    reason: str
    bars_processed: int
    total_bars_available: int
    expected_bars: int | None
    first_candle_time: str | None
    last_candle_time: str | None
    expected_final_candle_time: str | None
    terminal_status: str | None
    metadata_consistent: bool

    def to_dict(self) -> dict[str, Any]:
        """Convert evaluation to serializable dictionary."""
        return {
            "is_complete": self.is_complete,
            "reason": self.reason,
            "bars_processed": self.bars_processed,
            "total_bars_available": self.total_bars_available,
            "expected_bars": self.expected_bars,
            "first_candle_time": self.first_candle_time,
            "last_candle_time": self.last_candle_time,
            "expected_final_candle_time": self.expected_final_candle_time,
            "terminal_status": self.terminal_status,
            "metadata_consistent": self.metadata_consistent,
        }


def parse_time_of_day(time_str: str) -> time:
    """Parse HH:MM or HH:MM:SS string into a datetime.time object."""
    parts = [int(p) for p in time_str.strip().split(":")]
    if len(parts) == 2:
        return time(parts[0], parts[1])
    if len(parts) == 3:
        return time(parts[0], parts[1], parts[2])
    raise ValueError(f"Invalid time format: {time_str!r}, expected HH:MM or HH:MM:SS")


def evaluate_session_completeness(
    *,
    raw_snapshot: Mapping[str, Any],
    first_candle_ts: datetime | None,
    last_candle_ts: datetime | None,
    total_bars: int,
    bars_processed: int,
    max_bars: int | None = None,
    session_open: str = "09:15",
    session_close: str = "15:30",
    timeframe_minutes: int = 5,
    expected_bar_count: int | None = 75,
    require_terminal_status: bool = True,
) -> SessionCompletenessEvaluation:
    """Evaluate whether a replay run represents an authentic complete trading day.

    Fail-closed: Returns is_complete=False if any evidence of interruption,
    candle truncation, missing final candle, or contradictory metadata is detected.
    """
    first_candle_str = first_candle_ts.isoformat() if first_candle_ts else None
    last_candle_str = last_candle_ts.isoformat() if last_candle_ts else None

    # Calculate expected final candle start time
    close_time = parse_time_of_day(session_close)
    tf_delta = timedelta(minutes=timeframe_minutes)
    dummy_dt = datetime.combine(date.min, close_time)
    expected_final_time = (dummy_dt - tf_delta).time()
    expected_final_str = expected_final_time.strftime("%H:%M:%S")

    # 1. User Execution Limit check
    if max_bars is not None and bars_processed < total_bars:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason="USER_REQUESTED_MAX_BARS",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=True,
        )

    # 2. Bar stream checks
    if total_bars == 0 or bars_processed == 0 or first_candle_ts is None or last_candle_ts is None:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason="EMPTY_SESSION_NO_BARS",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=False,
        )

    if bars_processed < total_bars:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=f"STREAM_PROCESSING_INCOMPLETE: processed {bars_processed}/{total_bars} bars",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=False,
        )

    # 3. Temporal Bounds: Final candle check
    last_bar_ist = last_candle_ts.astimezone(IST)
    if last_bar_ist.time() < expected_final_time:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=(
                f"MISSING_FINAL_CANDLE: snapshot ends at {last_bar_ist.strftime('%H:%M:%S')} IST, "
                f"before expected final candle at {expected_final_str} IST"
            ),
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=False,
        )

    # 4. Temporal Bounds: First candle check
    open_time = parse_time_of_day(session_open)
    first_bar_ist = first_candle_ts.astimezone(IST)
    if first_bar_ist.time() > open_time:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=(
                f"TRUNCATED_SESSION_START: snapshot starts at {first_bar_ist.strftime('%H:%M:%S')} IST, "
                f"after expected session open at {session_open}"
            ),
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=False,
        )

    # 5. Expected Bar Count check
    if expected_bar_count is not None and total_bars != expected_bar_count:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=(
                f"INSUFFICIENT_BARS: snapshot has {total_bars} bars, "
                f"expected {expected_bar_count} for full session"
            ),
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=False,
        )

    # 6. Metadata and Terminal Status Inspection
    market = raw_snapshot.get("market") if isinstance(raw_snapshot, Mapping) else {}
    metadata = raw_snapshot.get("metadata") if isinstance(raw_snapshot, Mapping) else {}

    market_status = (
        str(market.get("status", "")).strip().upper()
        if isinstance(market, Mapping)
        else ""
    )
    session_state = (
        metadata.get("session_state")
        if isinstance(metadata, Mapping)
        else None
    )
    session_state_status = (
        str(session_state.get("status", "")).strip().upper()
        if isinstance(session_state, Mapping)
        else ""
    )

    # Check 6A: Missing metadata
    if require_terminal_status and not market_status and not session_state_status:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason="MISSING_SESSION_METADATA: neither market.status nor metadata.session_state.status present",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=None,
            metadata_consistent=False,
        )

    # Check 6B: Active / Non-terminal states present
    if (
        market_status in ACTIVE_INTERRUPTED_STATUSES
        or session_state_status in ACTIVE_INTERRUPTED_STATUSES
    ):
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=(
                f"ACTIVE_SESSION_INTERRUPTED: snapshot was recorded while market was active "
                f"(market.status={market_status!r}, session_state.status={session_state_status!r})"
            ),
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=session_state_status or market_status,
            metadata_consistent=False,
        )

    # Check 6C: Contradictory metadata between market and session_state
    if market_status and session_state_status and market_status != session_state_status:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=(
                f"CONTRADICTORY_METADATA: market.status={market_status!r} conflicts with "
                f"metadata.session_state.status={session_state_status!r}"
            ),
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=session_state_status or market_status,
            metadata_consistent=False,
        )

    # Check 6D: Allowed terminal status
    effective_terminal_status = session_state_status or market_status
    if require_terminal_status and effective_terminal_status not in ALLOWED_TERMINAL_STATUSES:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=f"INVALID_TERMINAL_STATUS: unrecognized status {effective_terminal_status!r}",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=effective_terminal_status,
            metadata_consistent=False,
        )

    # Check 6E: Session Date Consistency
    candle_date_str = last_bar_ist.strftime("%Y-%m-%d")
    market_date = str(market.get("session_date", "")).strip() if isinstance(market, Mapping) else ""
    session_date = str(session_state.get("session_date", "")).strip() if isinstance(session_state, Mapping) else ""

    if market_date and market_date != candle_date_str:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=f"STALE_METADATA_DATE: market.session_date {market_date} != candle date {candle_date_str}",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=effective_terminal_status,
            metadata_consistent=False,
        )

    if session_date and session_date != candle_date_str:
        return SessionCompletenessEvaluation(
            is_complete=False,
            reason=f"STALE_METADATA_DATE: session_state.session_date {session_date} != candle date {candle_date_str}",
            bars_processed=bars_processed,
            total_bars_available=total_bars,
            expected_bars=expected_bar_count,
            first_candle_time=first_candle_str,
            last_candle_time=last_candle_str,
            expected_final_candle_time=expected_final_str,
            terminal_status=effective_terminal_status,
            metadata_consistent=False,
        )

    # All criteria verified cleanly
    return SessionCompletenessEvaluation(
        is_complete=True,
        reason="COMPLETE_FULL_DAY",
        bars_processed=bars_processed,
        total_bars_available=total_bars,
        expected_bars=expected_bar_count,
        first_candle_time=first_candle_str,
        last_candle_time=last_candle_str,
        expected_final_candle_time=expected_final_str,
        terminal_status=effective_terminal_status,
        metadata_consistent=True,
    )
