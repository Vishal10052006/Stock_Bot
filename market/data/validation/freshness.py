"""Strict fail-closed market-data and candle freshness validator.

This module determines whether market data and five-minute chart candles are
fresh for real-time manual review and execution gating. It enforces exchange
session boundaries, timeframe aggregation intervals, clock-skew boundaries,
and fail-closed safety states.

States:
- LIVE: Verified current-session data within the configured freshness threshold.
- DELAYED: Data is available and within the current session, but exceeds the
  live threshold while remaining within the delayed-data threshold.
- STALE: Data exceeds the permitted age or belongs to a prior session.
- UNAVAILABLE: Missing, malformed, non-positive, future beyond clock skew, or
  unverified data.
- MARKET_CLOSED: The exchange is closed and displayed data is the last valid
  session data.

Reference:
    ROADMAP_STOCK-BOT.pdf — Phase 3, Real-Time Data Pipeline & Freshness Gates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
import math
from typing import Any, Mapping
from zoneinfo import ZoneInfo

import pandas as pd

from market.candles.models import Candle
from market.data.historical.calendar import MarketSessionCalendar, TradingSession
from market.data.historical.nse_calendar import NSETradingCalendar

IST = ZoneInfo("Asia/Kolkata")
UTC = timezone.utc


class FreshnessState(str, Enum):
    """Authoritative five-state freshness classifier."""

    LIVE = "LIVE"
    DELAYED = "DELAYED"
    STALE = "STALE"
    UNAVAILABLE = "UNAVAILABLE"
    MARKET_CLOSED = "MARKET_CLOSED"


@dataclass(frozen=True, slots=True)
class FreshnessResult:
    """Immutable result of a market-data freshness evaluation."""

    state: FreshnessState
    valid: bool
    age_seconds: float | None
    reason: str
    session_status: str
    candle_timestamp: datetime | None = None
    candle_end_timestamp: datetime | None = None
    as_of: datetime | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def is_live(self) -> bool:
        """Return True only if the market data is verified live."""
        return self.state is FreshnessState.LIVE


class MarketDataFreshnessValidator:
    """Strict fail-closed freshness validator for market events and candles."""

    def __init__(
        self,
        *,
        calendar: MarketSessionCalendar | None = None,
        timeframe_minutes: int = 5,
        live_threshold_seconds: float = 300.0,
        delayed_threshold_seconds: float = 900.0,
        max_future_skew_seconds: float = 2.0,
    ) -> None:
        """Initialize thresholds and trading calendar.

        Parameters
        ----------
        calendar:
            Exchange session calendar (defaults to NSETradingCalendar).
        timeframe_minutes:
            Candle timeframe interval in minutes (default 5m).
        live_threshold_seconds:
            Maximum elapsed age in seconds to be classified as LIVE (default 300s).
        delayed_threshold_seconds:
            Maximum elapsed age in seconds to be classified as DELAYED (default 900s).
            Age exceeding this is classified as STALE.
        max_future_skew_seconds:
            Allowed forward clock skew in seconds (default 2.0s). Timestamps
            exceeding this boundary trigger UNAVAILABLE (fail closed).
        """
        if timeframe_minutes <= 0:
            raise ValueError("timeframe_minutes must be > 0")
        if live_threshold_seconds <= 0:
            raise ValueError("live_threshold_seconds must be > 0")
        if delayed_threshold_seconds < live_threshold_seconds:
            raise ValueError("delayed_threshold_seconds must be >= live_threshold_seconds")
        if max_future_skew_seconds < 0:
            raise ValueError("max_future_skew_seconds must be >= 0")

        self.calendar: MarketSessionCalendar = calendar or NSETradingCalendar()
        self.timeframe_minutes: int = timeframe_minutes
        self.live_threshold_seconds: float = float(live_threshold_seconds)
        self.delayed_threshold_seconds: float = float(delayed_threshold_seconds)
        self.max_future_skew_seconds: float = float(max_future_skew_seconds)

    @staticmethod
    def _to_utc_datetime(val: Any) -> datetime | None:
        """Convert arbitrary datetime representation to timezone-aware UTC datetime."""
        if val is None:
            return None

        if isinstance(val, pd.Timestamp):
            if pd.isna(val):
                return None
            if val.tzinfo is None:
                return None
            return val.to_pydatetime().astimezone(UTC)

        if isinstance(val, datetime):
            if val.tzinfo is None:
                return None
            return val.astimezone(UTC)

        if isinstance(val, (int, float)) and not isinstance(val, bool):
            if not math.isfinite(val) or val <= 0:
                return None
            if 1e9 <= val <= 3e9:
                return datetime.fromtimestamp(val, tz=UTC)
            elif 1e11 <= val <= 3e13:
                return datetime.fromtimestamp(val / 1000.0, tz=UTC)
            return None

        if isinstance(val, str):
            text = val.strip()
            if not text:
                return None
            if text.isdigit():
                try:
                    num = int(text)
                    if 1e9 <= num <= 3e9:
                        return datetime.fromtimestamp(num, tz=UTC)
                    elif 1e11 <= num <= 3e13:
                        return datetime.fromtimestamp(num / 1000.0, tz=UTC)
                except (ValueError, OverflowError):
                    pass
            try:
                # Handle ISO timestamps with Z or offset
                dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    return None
                return dt.astimezone(UTC)
            except (ValueError, TypeError):
                try:
                    ts = pd.Timestamp(text)
                    if pd.isna(ts) or ts.tzinfo is None:
                        return None
                    return ts.to_pydatetime().astimezone(UTC)
                except Exception:
                    return None

        return None

    def _derive_session_state(
        self,
        now_dt: datetime,
    ) -> tuple[bool, str, TradingSession | None]:
        """Derive the market session status from the trading calendar."""
        now_ist = now_dt.astimezone(IST)
        session_date = now_ist.date()

        is_trading_day = self.calendar.is_trading_day(session_date)
        if not is_trading_day:
            status = (
                "MARKET_CLOSED_WEEKEND"
                if session_date.weekday() >= 5
                else "MARKET_CLOSED_HOLIDAY"
            )
            return False, status, None

        session = self.calendar.get_session(session_date)
        if session is None:
            return False, "MARKET_SESSION_UNAVAILABLE", None

        curr_time = now_ist.time()
        if curr_time < session.open_time:
            return False, "PRE_MARKET", session
        if curr_time >= session.close_time:
            return False, "POST_MARKET_CLOSED", session

        return True, "LIVE_MARKET_OPEN", session

    def evaluate(
        self,
        *,
        candle: Candle | Mapping[str, Any] | datetime | pd.Timestamp | str | None = None,
        latest_event_timestamp: datetime | pd.Timestamp | str | None = None,
        timeframe_minutes: int | None = None,
        now: datetime | pd.Timestamp | None = None,
        source_provenance: str | None = None,
    ) -> FreshnessResult:
        """Evaluate market data freshness with strict fail-closed safety.

        Parameters
        ----------
        candle:
            Candle instance, mapping, or timestamp to evaluate.
        latest_event_timestamp:
            Optional latest source event/tick timestamp.
        timeframe_minutes:
            Optional timeframe override in minutes (default uses configured).
        now:
            Injected observation clock for deterministic testing (defaults to UTC now).
        source_provenance:
            Optional data provenance tag (e.g. 'UPSTOX_HISTORICAL_FALLBACK').
        """
        # 1. Resolve evaluation clock
        if now is None:
            now_dt = datetime.now(UTC)
        else:
            resolved_now = self._to_utc_datetime(now)
            if resolved_now is None:
                return FreshnessResult(
                    state=FreshnessState.UNAVAILABLE,
                    valid=False,
                    age_seconds=None,
                    reason="Injected evaluation clock timestamp 'now' is invalid or not timezone-aware.",
                    session_status="CLOCK_ERROR",
                )
            now_dt = resolved_now

        now_ist = now_dt.astimezone(IST)
        now_date = now_ist.date()

        # 2. Derive exchange session state
        is_session_open, session_status, session = self._derive_session_state(now_dt)

        # 3. Check for missing candle
        if candle is None or (isinstance(candle, Mapping) and not candle):
            return FreshnessResult(
                state=FreshnessState.UNAVAILABLE,
                valid=False,
                age_seconds=None,
                reason="Market data candle is missing or None.",
                session_status=session_status,
                as_of=now_dt,
            )

        # 4. Extract and normalize candle properties
        tf_minutes = timeframe_minutes or self.timeframe_minutes
        raw_start: Any = None
        raw_end: Any = None
        candle_provenance: str | None = source_provenance

        if isinstance(candle, Candle):
            candle_start_dt = candle.timestamp.astimezone(UTC)
            tf_minutes = candle.timeframe_minutes
            candle_end = getattr(candle, "end_timestamp", None)
            if candle_end is not None:
                candle_end_dt = candle_end.astimezone(UTC)
            else:
                candle_end_dt = candle_start_dt + timedelta(minutes=tf_minutes)
            raw_prices = (candle.open, candle.high, candle.low, candle.close)
            if any(not math.isfinite(p) or p <= 0 for p in raw_prices) or not math.isfinite(candle.volume) or candle.volume < 0:
                return FreshnessResult(
                    state=FreshnessState.UNAVAILABLE,
                    valid=False,
                    age_seconds=None,
                    reason="Candle contains invalid prices or volume.",
                    session_status=session_status,
                    as_of=now_dt,
                )
        elif isinstance(candle, Mapping):
            raw_start = (
                candle.get("start_time")
                or candle.get("timestamp")
                or candle.get("candle_start_time")
                or candle.get("time")
            )
            raw_end = candle.get("end_time") or candle.get("candle_end_time")
            if not candle_provenance:
                candle_provenance = candle.get("provenance")

            if raw_start is None or raw_start == "":
                return FreshnessResult(
                    state=FreshnessState.UNAVAILABLE,
                    valid=False,
                    age_seconds=None,
                    reason="Candle start timestamp is missing.",
                    session_status=session_status,
                    as_of=now_dt,
                )

            candle_start_dt = self._to_utc_datetime(raw_start)
            if candle_start_dt is None:
                return FreshnessResult(
                    state=FreshnessState.UNAVAILABLE,
                    valid=False,
                    age_seconds=None,
                    reason=f"Candle start timestamp '{raw_start}' is missing, malformed, or naive.",
                    session_status=session_status,
                    as_of=now_dt,
                )

            candle_end_dt = self._to_utc_datetime(raw_end)
            if candle_end_dt is None:
                candle_end_dt = candle_start_dt + timedelta(minutes=tf_minutes)

            # Price integrity check if present
            for price_key in ("open", "high", "low", "close"):
                if price_key in candle:
                    val = candle[price_key]
                    try:
                        f_val = float(val)
                        if not math.isfinite(f_val) or f_val <= 0:
                            return FreshnessResult(
                                state=FreshnessState.UNAVAILABLE,
                                valid=False,
                                age_seconds=None,
                                reason=f"Candle price '{price_key}' ({val}) is non-positive or non-finite.",
                                session_status=session_status,
                                candle_timestamp=candle_start_dt,
                                as_of=now_dt,
                            )
                    except (ValueError, TypeError):
                        return FreshnessResult(
                            state=FreshnessState.UNAVAILABLE,
                            valid=False,
                            age_seconds=None,
                            reason=f"Candle price '{price_key}' ({val}) is not numeric.",
                            session_status=session_status,
                            candle_timestamp=candle_start_dt,
                            as_of=now_dt,
                        )
        else:
            # Datetime, Timestamp, or str
            candle_start_dt = self._to_utc_datetime(candle)
            if candle_start_dt is None:
                return FreshnessResult(
                    state=FreshnessState.UNAVAILABLE,
                    valid=False,
                    age_seconds=None,
                    reason=f"Candle timestamp '{candle}' is missing, malformed, or naive.",
                    session_status=session_status,
                    as_of=now_dt,
                )
            candle_end_dt = candle_start_dt + timedelta(minutes=tf_minutes)

        # 5. Future timestamp validation (fail closed against forward clock skew)
        max_skew = timedelta(seconds=self.max_future_skew_seconds)
        if candle_start_dt > now_dt + max_skew:
            skew_sec = (candle_start_dt - now_dt).total_seconds()
            return FreshnessResult(
                state=FreshnessState.UNAVAILABLE,
                valid=False,
                age_seconds=None,
                reason=(
                    f"Candle timestamp ({candle_start_dt.isoformat()}) is in the future by "
                    f"{skew_sec:.1f}s, exceeding allowed clock skew ({self.max_future_skew_seconds:.1f}s)."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
            )

        # 6. Parse latest event timestamp if provided
        event_dt = self._to_utc_datetime(latest_event_timestamp)
        if latest_event_timestamp is not None and event_dt is None:
            return FreshnessResult(
                state=FreshnessState.UNAVAILABLE,
                valid=False,
                age_seconds=None,
                reason=f"Source event timestamp '{latest_event_timestamp}' is malformed or naive.",
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
            )

        if event_dt is not None and event_dt > now_dt + max_skew:
            skew_sec = (event_dt - now_dt).total_seconds()
            return FreshnessResult(
                state=FreshnessState.UNAVAILABLE,
                valid=False,
                age_seconds=None,
                reason=(
                    f"Source event timestamp ({event_dt.isoformat()}) is in the future by "
                    f"{skew_sec:.1f}s, exceeding allowed clock skew ({self.max_future_skew_seconds:.1f}s)."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
            )

        # 7. Check if market session is CLOSED (Requirement 2)
        if not is_session_open:
            age_sec = max(0.0, (now_dt - candle_start_dt).total_seconds())
            candle_ist = candle_start_dt.astimezone(IST)
            return FreshnessResult(
                state=FreshnessState.MARKET_CLOSED,
                valid=False,
                age_seconds=age_sec,
                reason=(
                    f"Market session is closed ({session_status}); displayed candle is the "
                    f"last valid session data from {candle_ist.strftime('%Y-%m-%d %H:%M:%S')} IST "
                    f"(age: {age_sec / 3600.0:.1f}h)."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
                details={
                    "session_date": str(now_date),
                    "is_trading_day": self.calendar.is_trading_day(now_date),
                },
            )

        # 8. Market is actively OPEN: Verify session consistency
        candle_ist = candle_start_dt.astimezone(IST)
        candle_date = candle_ist.date()

        # A candle from a previous calendar day during an open market is STALE
        if candle_date != now_date:
            age_sec = max(0.0, (now_dt - candle_start_dt).total_seconds())
            return FreshnessResult(
                state=FreshnessState.STALE,
                valid=False,
                age_seconds=age_sec,
                reason=(
                    f"Candle date ({candle_date}) is from a prior session while market is "
                    f"actively open today ({now_date}); age is {age_sec / 3600.0:.1f}h."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
            )

        # A candle that ended before today's session open is STALE
        if session is not None:
            session_open_ist = datetime.combine(now_date, session.open_time, tzinfo=IST)
            session_open_utc = session_open_ist.astimezone(UTC)
            if candle_end_dt < session_open_utc:
                age_sec = max(0.0, (now_dt - candle_start_dt).total_seconds())
                return FreshnessResult(
                    state=FreshnessState.STALE,
                    valid=False,
                    age_seconds=age_sec,
                    reason=(
                        f"Candle closed at {candle_end_dt.astimezone(IST).time()} before today's "
                        f"market open at {session.open_time}."
                    ),
                    session_status=session_status,
                    candle_timestamp=candle_start_dt,
                    candle_end_timestamp=candle_end_dt,
                    as_of=now_dt,
                )

        # 9. Reject historical fallback labels during open session (Requirement 3 & 4)
        if candle_provenance and "HISTORICAL" in candle_provenance.upper():
            age_sec = max(0.0, (now_dt - candle_start_dt).total_seconds())
            return FreshnessResult(
                state=FreshnessState.STALE,
                valid=False,
                age_seconds=age_sec,
                reason=(
                    f"Data provenance '{candle_provenance}' is historical fallback data, "
                    f"which cannot be classified as live market data during an open session."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
            )

        # 10. Compute effective freshness age (Requirement 4: Account for forming/completed candles)
        if event_dt is not None:
            # Source event timestamp takes precedence when available
            effective_age = max(0.0, (now_dt - event_dt).total_seconds())
        else:
            if candle_start_dt <= now_dt < candle_end_dt:
                # Active candle is forming in the current interval; not penalized as stale
                effective_age = 0.0
            else:
                # Completed candle: age measured from candle completion
                effective_age = max(0.0, (now_dt - candle_end_dt).total_seconds())

        # 11. Classify against documented freshness thresholds
        if effective_age <= self.live_threshold_seconds:
            return FreshnessResult(
                state=FreshnessState.LIVE,
                valid=True,
                age_seconds=effective_age,
                reason=(
                    f"Market data is live (age {effective_age:.1f}s <= "
                    f"threshold {self.live_threshold_seconds:.0f}s)."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
                details={
                    "is_forming": candle_start_dt <= now_dt < candle_end_dt,
                    "event_timestamp": event_dt.isoformat() if event_dt else None,
                },
            )

        if effective_age <= self.delayed_threshold_seconds:
            return FreshnessResult(
                state=FreshnessState.DELAYED,
                valid=False,
                age_seconds=effective_age,
                reason=(
                    f"Market data is delayed (age {effective_age:.1f}s exceeds live threshold "
                    f"{self.live_threshold_seconds:.0f}s but is <= delayed threshold "
                    f"{self.delayed_threshold_seconds:.0f}s)."
                ),
                session_status=session_status,
                candle_timestamp=candle_start_dt,
                candle_end_timestamp=candle_end_dt,
                as_of=now_dt,
                details={
                    "is_forming": candle_start_dt <= now_dt < candle_end_dt,
                    "event_timestamp": event_dt.isoformat() if event_dt else None,
                },
            )

        return FreshnessResult(
            state=FreshnessState.STALE,
            valid=False,
            age_seconds=effective_age,
            reason=(
                f"Market data is stale (age {effective_age:.1f}s exceeds maximum permitted "
                f"age {self.delayed_threshold_seconds:.0f}s)."
            ),
            session_status=session_status,
            candle_timestamp=candle_start_dt,
            candle_end_timestamp=candle_end_dt,
            as_of=now_dt,
            details={
                "is_forming": candle_start_dt <= now_dt < candle_end_dt,
                "event_timestamp": event_dt.isoformat() if event_dt else None,
            },
        )


__all__ = [
    "FreshnessResult",
    "FreshnessState",
    "MarketDataFreshnessValidator",
]

