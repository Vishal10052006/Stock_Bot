"""NSE equity-segment trading calendar."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from types import MappingProxyType
from typing import Mapping
from zoneinfo import ZoneInfo

from market.data.historical.calendar import (
    MarketSessionCalendar,
    TradingSession,
)


NSE_REGULAR_OPEN = time(9, 15)
NSE_REGULAR_CLOSE = time(15, 30)
NSE_MARKET_GUARD_START_IST = time(8, 55)
NSE_MARKET_GUARD_END_IST = time(15, 40)
_IST_ZONE = ZoneInfo("Asia/Kolkata")


def is_nse_market_guard_active(
    now_ist: datetime | None = None,
    *,
    start_ist: time = NSE_MARKET_GUARD_START_IST,
    end_ist: time = NSE_MARKET_GUARD_END_IST,
    calendar: "NSETradingCalendar | None" = None,
) -> tuple[bool, str]:
    """Return ``(active, reason)`` when compute-heavy jobs must pause for live NSE capture.

    Active from ``08:55`` (inclusive) to ``15:40`` (exclusive) ``Asia/Kolkata`` on
    NSE trading days so CPU, RAM, and disk I/O stay isolated for live capture.
    """
    current = now_ist or datetime.now(_IST_ZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=_IST_ZONE)
    else:
        current = current.astimezone(_IST_ZONE)

    cal = calendar or NSETradingCalendar()
    session_date = current.date()
    if not cal.is_trading_day(session_date):
        return False, "NON_TRADING_DAY"

    local_time = current.timetz().replace(tzinfo=None)
    if start_ist <= local_time < end_ist:
        return True, f"NSE_MARKET_HOURS_GUARD_{session_date.isoformat()}"
    return False, "OUTSIDE_MARKET_HOURS"


# NSE 2026 regular-session holidays represented by this calendar.
NSE_2026_TRADING_HOLIDAYS = frozenset(
    {
        date(2026, 1, 15),
        date(2026, 1, 26),
        date(2026, 3, 3),
        date(2026, 3, 26),
        date(2026, 3, 31),
        date(2026, 4, 3),
        date(2026, 4, 14),
        date(2026, 5, 1),
        date(2026, 5, 28),
        date(2026, 6, 26),
        date(2026, 9, 14),
        date(2026, 10, 2),
        date(2026, 10, 20),
        date(2026, 11, 10),
        date(2026, 11, 24),
        date(2026, 12, 25),
    }
)


# Special-session dates for which timings are not represented here.
# We deliberately do not fabricate their opening/closing times.
NSE_2026_PENDING_SPECIAL_SESSIONS = frozenset(
    {
        date(2026, 11, 8),
    }
)

# Authoritative holiday names for NSE 2026 calendar
NSE_2026_HOLIDAY_NAMES: Mapping[date, str] = MappingProxyType(
    {
        date(2026, 1, 15): "Makar Sankranti",
        date(2026, 1, 26): "Republic Day",
        date(2026, 3, 3): "Holi",
        date(2026, 3, 26): "Id-Ul-Fitr (Ramzan Id)",
        date(2026, 3, 31): "Shri Mahavir Jayanti",
        date(2026, 4, 3): "Good Friday",
        date(2026, 4, 14): "Dr. Baba Saheb Ambedkar Jayanti",
        date(2026, 5, 1): "Maharashtra Day",
        date(2026, 5, 28): "Bakri Id",
        date(2026, 6, 26): "Moharram",
        date(2026, 9, 14): "Ganesh Chaturthi",
        date(2026, 10, 2): "Mahatma Gandhi Jayanti",
        date(2026, 10, 20): "Dussehra",
        date(2026, 11, 10): "Diwali-Balipratipada",
        date(2026, 11, 24): "Gurunanak Jayanti",
        date(2026, 12, 25): "Christmas",
    }
)

# Special / Muhurat sessions for NSE 2026 calendar
NSE_2026_SPECIAL_SESSIONS: Mapping[date, str] = MappingProxyType(
    {
        date(2026, 11, 8): "Diwali Laxmi Pujan (Muhurat Trading)",
    }
)


@dataclass(frozen=True, slots=True)
class NSETradingCalendar(MarketSessionCalendar):
    """Trading calendar for the NSE equity segment."""

    timezone: tzinfo = field(
        default_factory=lambda: ZoneInfo("Asia/Kolkata")
    )

    special_sessions: Mapping[date, TradingSession] = field(
        default_factory=dict
    )

    holidays: frozenset[date] = field(
        default=NSE_2026_TRADING_HOLIDAYS
    )

    pending_special_sessions: frozenset[date] = field(
        default=NSE_2026_PENDING_SPECIAL_SESSIONS
    )

    def __post_init__(self) -> None:
        """Validate and freeze calendar configuration."""

        if self.timezone is None:
            raise ValueError(
                "NSE calendar timezone must not be None"
            )

        object.__setattr__(
            self,
            "special_sessions",
            MappingProxyType(dict(self.special_sessions)),
        )

        overlap = (
            set(self.special_sessions)
            & set(self.holidays)
        )

        if overlap:
            raise ValueError(
                "special session cannot overlap an NSE holiday: "
                f"{sorted(overlap)}"
            )

        normalized_pending = (
            set(self.pending_special_sessions)
            - set(self.special_sessions)
        )

        object.__setattr__(
            self,
            "pending_special_sessions",
            frozenset(normalized_pending),
        )

    def is_trading_day(self, session_date: date) -> bool:
        """Return whether the date is potentially tradable."""
        if hasattr(session_date, "date") and callable(session_date.date):
            session_date = session_date.date()

        if session_date in self.special_sessions:
            return True

        if session_date in self.pending_special_sessions:
            return True

        if session_date in self.holidays:
            return False

        return session_date.weekday() < 5

    def get_session(
        self,
        session_date: date,
    ) -> TradingSession | None:
        """Return the session for an NSE trading date."""
        if hasattr(session_date, "date") and callable(session_date.date):
            session_date = session_date.date()

        if session_date in self.special_sessions:
            return self.special_sessions[session_date]

        if session_date in self.pending_special_sessions:
            return None

        if not self.is_trading_day(session_date):
            return None

        return TradingSession(
            session_date=session_date,
            open_time=NSE_REGULAR_OPEN,
            close_time=NSE_REGULAR_CLOSE,
        )

    def expected_timestamps(
        self,
        session_date: date,
        interval: timedelta,
    ) -> tuple[datetime, ...]:
        """Return expected candle-start timestamps for an NSE session."""

        if interval <= timedelta(0):
            raise ValueError(
                "interval must be greater than zero"
            )

        session = self.get_session(session_date)

        if session is None:
            return ()

        current = datetime.combine(
            session_date,
            session.open_time,
            tzinfo=self.timezone,
        )

        close = datetime.combine(
            session_date,
            session.close_time,
            tzinfo=self.timezone,
        )

        timestamps: list[datetime] = []

        while current < close:
            timestamps.append(current)
            current += interval

        return tuple(timestamps)

    def get_holiday_name(self, session_date: date) -> str | None:
        """Return the official holiday name if session_date is an NSE holiday."""
        if hasattr(session_date, "date") and callable(session_date.date):
            session_date = session_date.date()
        return NSE_2026_HOLIDAY_NAMES.get(session_date)

    def is_special_muhurat_session(self, session_date: date) -> bool:
        """Return whether session_date is an extraordinary Muhurat special session."""
        if hasattr(session_date, "date") and callable(session_date.date):
            session_date = session_date.date()
        return session_date in NSE_2026_SPECIAL_SESSIONS

    def is_regular_full_session(self, session_date: date) -> bool:
        """
        Return whether session_date is a standard regular 09:15-15:30 full trading session.
        Excludes weekends, exchange holidays, and extraordinary special/muhurat sessions.
        """
        if hasattr(session_date, "date") and callable(session_date.date):
            session_date = session_date.date()
        if session_date.weekday() >= 5:
            return False
        if session_date in self.holidays:
            return False
        if session_date in self.pending_special_sessions:
            return False
        if session_date in NSE_2026_SPECIAL_SESSIONS:
            return False
        return True

    def count_completed_trading_sessions(
        self,
        start_date: date,
        end_date: date,
        include_muhurat: bool = False,
    ) -> int:
        """
        Count the number of trading sessions strictly between start_date and end_date (inclusive of end_date).
        By default, excludes extraordinary Muhurat sessions from the multi-day holding period protocol.
        """
        if start_date >= end_date:
            return 0

        count = 0
        current = start_date + timedelta(days=1)
        while current <= end_date:
            if include_muhurat:
                if self.is_trading_day(current):
                    count += 1
            else:
                if self.is_regular_full_session(current):
                    count += 1
            current += timedelta(days=1)
        return count

    def get_trading_days(
        self,
        start_date: date,
        end_date: date,
        include_muhurat: bool = False,
    ) -> list[date]:
        """Return list of trading days between start_date and end_date (inclusive of both)."""
        days: list[date] = []
        current = start_date
        while current <= end_date:
            if include_muhurat:
                if self.is_trading_day(current):
                    days.append(current)
            else:
                if self.is_regular_full_session(current):
                    days.append(current)
            current += timedelta(days=1)
        return days

    def get_horizon_session(
        self,
        start_date: date,
        horizon_days: int = 5,
        include_muhurat: bool = False,
    ) -> date:
        """
        Advance from start_date until exactly horizon_days full trading sessions have occurred.
        Returns the date of that horizon session.
        """
        current = start_date + timedelta(days=1)
        accumulated = 0
        while True:
            is_valid = self.is_trading_day(current) if include_muhurat else self.is_regular_full_session(current)
            if is_valid:
                accumulated += 1
                if accumulated == horizon_days:
                    return current
            current += timedelta(days=1)
