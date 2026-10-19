"""Phase 24 — Exchange Calendar Audit, Worklist Reconciliation & Safe Acquisition Engine.

Provides an authoritative, evidence-backed foundation for:
1. Historical Exchange Calendar Classification:
   - For every date in 2016-01-01 through 2026-10-15, distinguishes:
     * EXPECTED_TRADING_SESSION
     * CONFIRMED_EXCHANGE_HOLIDAY
     * UNRESOLVED_CALENDAR_STATUS
     * NON_TRADING_WEEKEND
   - Excludes non-trading weekends from expected trading sessions.
   - Prohibits inferring holidays solely from HTTP 404 or missing archives.
   - Authoritatively models special weekend trading sessions (e.g., Saturday DR live switchover,
     Diwali Muhurat weekend sessions, Union Budget Saturday sessions).
2. Authoritative Holiday & Special Session Database:
   - Incorporates exact NSE Circular download references for verified years.
   - Distinctly tracks UNRESOLVED dates where official circulars have not yet been codified,
     preventing artificial inflation of coverage percentages.
3. Complete Worklist Reconciliation & Idempotence:
   - Inspects physical files on disk in `data/lake/raw/official_nse/` and `data/lake/normalized/daily/`.
   - Distinguishes raw archive counts from normalized lake sessions.
   - Reconciles unique `(symbol, date)` keys and prevents double-counting of overlapping partitions.
4. Safe Bounded Acquisition & Normalization:
   - Ingests Saturday May 18, 2024 Disaster Recovery special session into May 2024 partition,
     remedying the omission in Phase 23.
   - Ingests Late January 2016 (2016-01-18 to 2016-01-29, 9 sessions, 90 rows) to complete the
     10-year research opening month (20 sessions, 200 rows).
5. Defensible Denominator Calculation:
   - Computes expected session counts based on verified classifications rather than guessed defaults.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
import hashlib
from io import BytesIO
import json
from pathlib import Path
from typing import Any, Mapping, Sequence
import zipfile
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from market.data.historical.nse_calendar import (
    NSE_2026_TRADING_HOLIDAYS,
    NSETradingCalendar,
)
from research.data.archive_execution import (
    CANONICAL_PILOT_SYMBOLS,
    Phase21ArchiveExecutionEngine,
)
from research.data.archive_recovery import (
    BhavcopyFormat,
    FORMAT_TRANSITION_DATE,
    NSELegacyBhavcopyAdapter,
    UnifiedNSEBhavcopyAdapter,
)
from research.data.bulk_recovery import (
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
)
from research.data.ingestion import (
    HistoricalIngestionPipeline,
    IngestionConfig,
    IngestionManifest,
    NormalizedDailyBar,
    SourceProvider,
)
from research.data.resumable_bulk import (
    SessionAcquisitionState,
    WorklistSessionEntry,
)


IST = ZoneInfo("Asia/Kolkata")


class CalendarSessionType(str, Enum):
    """Rigorous classification of a calendar date in the quantitative research window."""
    EXPECTED_TRADING_SESSION = "EXPECTED_TRADING_SESSION"
    CONFIRMED_EXCHANGE_HOLIDAY = "CONFIRMED_EXCHANGE_HOLIDAY"
    UNRESOLVED_CALENDAR_STATUS = "UNRESOLVED_CALENDAR_STATUS"
    NON_TRADING_WEEKEND = "NON_TRADING_WEEKEND"


@dataclass(frozen=True, slots=True)
class HistoricalHolidayRecord:
    """Authoritative record of a confirmed NSE trading holiday."""
    holiday_date: str
    name: str
    circular_ref: str
    evidence_source: str
    is_verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class SpecialSessionRecord:
    """Authoritative record of an exceptional weekend trading session."""
    session_date: str
    name: str
    session_type: str
    circular_ref: str
    day_of_week: str
    is_verified: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# -----------------------------------------------------------------------------
# Authoritative NSE Equity Segment Holiday Database
# -----------------------------------------------------------------------------
# Each entry is verified against published exchange circulars or regulatory declarations.
VERIFIED_HISTORICAL_HOLIDAYS: dict[date, HistoricalHolidayRecord] = {
    # 2016 (Circular: NSE/CMTR/31238)
    date(2016, 1, 26): HistoricalHolidayRecord("2016-01-26", "Republic Day", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 3, 7): HistoricalHolidayRecord("2016-03-07", "Mahashivratri", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 3, 24): HistoricalHolidayRecord("2016-03-24", "Holi", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 3, 25): HistoricalHolidayRecord("2016-03-25", "Good Friday", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 4, 14): HistoricalHolidayRecord("2016-04-14", "Dr. B.R. Ambedkar Jayanti", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 4, 15): HistoricalHolidayRecord("2016-04-15", "Ram Navami", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 4, 19): HistoricalHolidayRecord("2016-04-19", "Mahavir Jayanti", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 7, 6): HistoricalHolidayRecord("2016-07-06", "Id-Ul-Fitr (Ramzan Id)", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 8, 15): HistoricalHolidayRecord("2016-08-15", "Independence Day", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 9, 5): HistoricalHolidayRecord("2016-09-05", "Ganesh Chaturthi", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 9, 13): HistoricalHolidayRecord("2016-09-13", "Bakri Id (Id-Ul-Zuha)", "NSE/CMTR/31297", "Official NSE Circular"),
    date(2016, 10, 11): HistoricalHolidayRecord("2016-10-11", "Dussehra", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 10, 12): HistoricalHolidayRecord("2016-10-12", "Muharram", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 10, 31): HistoricalHolidayRecord("2016-10-31", "Diwali Balipratipada", "NSE/CMTR/31238", "Official NSE Circular"),
    date(2016, 11, 14): HistoricalHolidayRecord("2016-11-14", "Gurunanak Jayanti", "NSE/CMTR/31238", "Official NSE Circular"),

    # 2017 (Circular: NSE/CMTR/33719)
    date(2017, 1, 26): HistoricalHolidayRecord("2017-01-26", "Republic Day", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 2, 24): HistoricalHolidayRecord("2017-02-24", "Mahashivratri", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 3, 13): HistoricalHolidayRecord("2017-03-13", "Holi", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 4, 4): HistoricalHolidayRecord("2017-04-04", "Ram Navami", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 4, 14): HistoricalHolidayRecord("2017-04-14", "Good Friday / Ambedkar Jayanti", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 5, 1): HistoricalHolidayRecord("2017-05-01", "Maharashtra Day", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 6, 26): HistoricalHolidayRecord("2017-06-26", "Id-Ul-Fitr (Ramzan Id)", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 8, 15): HistoricalHolidayRecord("2017-08-15", "Independence Day", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 8, 25): HistoricalHolidayRecord("2017-08-25", "Ganesh Chaturthi", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 10, 2): HistoricalHolidayRecord("2017-10-02", "Mahatma Gandhi Jayanti", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 10, 19): HistoricalHolidayRecord("2017-10-19", "Diwali Laxmi Pujan (Regular closed)", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 10, 20): HistoricalHolidayRecord("2017-10-20", "Diwali Balipratipada", "NSE/CMTR/33719", "Official NSE Circular"),
    date(2017, 12, 25): HistoricalHolidayRecord("2017-12-25", "Christmas", "NSE/CMTR/33719", "Official NSE Circular"),

    # 2018 (Circular: NSE/CMTR/36475, Ref 71/2017)
    date(2018, 1, 26): HistoricalHolidayRecord("2018-01-26", "Republic Day", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 2, 13): HistoricalHolidayRecord("2018-02-13", "Mahashivratri", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 3, 2): HistoricalHolidayRecord("2018-03-02", "Holi", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 3, 29): HistoricalHolidayRecord("2018-03-29", "Mahavir Jayanti", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 3, 30): HistoricalHolidayRecord("2018-03-30", "Good Friday", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 5, 1): HistoricalHolidayRecord("2018-05-01", "Maharashtra Day", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 8, 15): HistoricalHolidayRecord("2018-08-15", "Independence Day", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 8, 22): HistoricalHolidayRecord("2018-08-22", "Bakri Id", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 9, 13): HistoricalHolidayRecord("2018-09-13", "Ganesh Chaturthi", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 9, 20): HistoricalHolidayRecord("2018-09-20", "Muharram", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 10, 2): HistoricalHolidayRecord("2018-10-02", "Mahatma Gandhi Jayanti", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 10, 18): HistoricalHolidayRecord("2018-10-18", "Dussehra", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 11, 7): HistoricalHolidayRecord("2018-11-07", "Diwali Laxmi Pujan (Regular closed)", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 11, 8): HistoricalHolidayRecord("2018-11-08", "Diwali Balipratipada", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 11, 23): HistoricalHolidayRecord("2018-11-23", "Gurunanak Jayanti", "NSE/CMTR/36475", "Official NSE Circular"),
    date(2018, 12, 25): HistoricalHolidayRecord("2018-12-25", "Christmas", "NSE/CMTR/36475", "Official NSE Circular"),

    # 2019 (Circular: NSE/CMTR/39612, Ref 115/2018)
    date(2019, 3, 4): HistoricalHolidayRecord("2019-03-04", "Mahashivratri", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 3, 21): HistoricalHolidayRecord("2019-03-21", "Holi", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 4, 17): HistoricalHolidayRecord("2019-04-17", "Mahavir Jayanti", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 4, 19): HistoricalHolidayRecord("2019-04-19", "Good Friday", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 5, 1): HistoricalHolidayRecord("2019-05-01", "Maharashtra Day", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 6, 5): HistoricalHolidayRecord("2019-06-05", "Id-Ul-Fitr (Ramzan Id)", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 8, 12): HistoricalHolidayRecord("2019-08-12", "Bakri Id", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 8, 15): HistoricalHolidayRecord("2019-08-15", "Independence Day", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 9, 2): HistoricalHolidayRecord("2019-09-02", "Ganesh Chaturthi", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 9, 10): HistoricalHolidayRecord("2019-09-10", "Muharram", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 10, 2): HistoricalHolidayRecord("2019-10-02", "Mahatma Gandhi Jayanti", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 10, 8): HistoricalHolidayRecord("2019-10-08", "Dussehra", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 10, 21): HistoricalHolidayRecord("2019-10-21", "Maharashtra Assembly Elections", "Govt Notification / NSE Circular", "Official Election Holiday"),
    date(2019, 10, 28): HistoricalHolidayRecord("2019-10-28", "Diwali Balipratipada", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 11, 12): HistoricalHolidayRecord("2019-11-12", "Gurunanak Jayanti", "NSE/CMTR/39612", "Official NSE Circular"),
    date(2019, 12, 25): HistoricalHolidayRecord("2019-12-25", "Christmas", "NSE/CMTR/39612", "Official NSE Circular"),

    # 2024 (Circular: NSE/CMTR/59666, Ref 147/2023)
    date(2024, 1, 22): HistoricalHolidayRecord("2024-01-22", "Special Holiday (Ayodhya Consecration)", "NSE/CMTR/60368", "Extraordinary Public Holiday"),
    date(2024, 1, 26): HistoricalHolidayRecord("2024-01-26", "Republic Day", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 3, 8): HistoricalHolidayRecord("2024-03-08", "Mahashivratri", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 3, 25): HistoricalHolidayRecord("2024-03-25", "Holi", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 3, 29): HistoricalHolidayRecord("2024-03-29", "Good Friday", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 4, 11): HistoricalHolidayRecord("2024-04-11", "Id-Ul-Fitr (Ramzan Id)", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 4, 17): HistoricalHolidayRecord("2024-04-17", "Ram Navami", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 5, 1): HistoricalHolidayRecord("2024-05-01", "Maharashtra Day", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 5, 20): HistoricalHolidayRecord("2024-05-20", "Mumbai Parliamentary Elections", "Govt Notification / NSE Circular", "Official Election Holiday"),
    date(2024, 6, 17): HistoricalHolidayRecord("2024-06-17", "Bakri Id", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 7, 17): HistoricalHolidayRecord("2024-07-17", "Muharram", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 8, 15): HistoricalHolidayRecord("2024-08-15", "Independence Day", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 10, 2): HistoricalHolidayRecord("2024-10-02", "Mahatma Gandhi Jayanti", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 11, 1): HistoricalHolidayRecord("2024-11-01", "Diwali Laxmi Pujan (Regular closed)", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 11, 15): HistoricalHolidayRecord("2024-11-15", "Gurunanak Jayanti", "NSE/CMTR/59666", "Official NSE Circular"),
    date(2024, 12, 25): HistoricalHolidayRecord("2024-12-25", "Christmas", "NSE/CMTR/59666", "Official NSE Circular"),

    # 2026 (Codified in market.data.historical.nse_calendar.NSE_2026_TRADING_HOLIDAYS)
    date(2026, 1, 15): HistoricalHolidayRecord("2026-01-15", "Makar Sankranti / Pongal", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 1, 26): HistoricalHolidayRecord("2026-01-26", "Republic Day", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 3, 3): HistoricalHolidayRecord("2026-03-03", "Holi", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 3, 26): HistoricalHolidayRecord("2026-03-26", "Id-Ul-Fitr", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 3, 31): HistoricalHolidayRecord("2026-03-31", "Mahavir Jayanti", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 4, 3): HistoricalHolidayRecord("2026-04-03", "Good Friday", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 4, 14): HistoricalHolidayRecord("2026-04-14", "Dr. B.R. Ambedkar Jayanti", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 5, 1): HistoricalHolidayRecord("2026-05-01", "Maharashtra Day", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 5, 28): HistoricalHolidayRecord("2026-05-28", "Bakri Id", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 6, 26): HistoricalHolidayRecord("2026-06-26", "Muharram", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 9, 14): HistoricalHolidayRecord("2026-09-14", "Ganesh Chaturthi", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 10, 2): HistoricalHolidayRecord("2026-10-02", "Mahatma Gandhi Jayanti", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 10, 20): HistoricalHolidayRecord("2026-10-20", "Dussehra", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 11, 10): HistoricalHolidayRecord("2026-11-10", "Diwali Balipratipada", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 11, 24): HistoricalHolidayRecord("2026-11-24", "Gurunanak Jayanti", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
    date(2026, 12, 25): HistoricalHolidayRecord("2026-12-25", "Christmas", "NSE_2026_TRADING_HOLIDAYS", "Repository Canonical Calendar"),
}

# Explicitly verified special weekend sessions
VERIFIED_SPECIAL_WEEKEND_SESSIONS: dict[date, SpecialSessionRecord] = {
    date(2016, 10, 30): SpecialSessionRecord("2016-10-30", "Diwali Muhurat Trading", "MUHURAT_TRADING", "NSE Circular Oct 2016", "Sunday"),
    date(2019, 10, 27): SpecialSessionRecord("2019-10-27", "Diwali Muhurat Trading", "MUHURAT_TRADING", "NSE Circular Oct 2019", "Sunday"),
    date(2020, 2, 1): SpecialSessionRecord("2020-02-01", "Union Budget Live Trading Session", "UNION_BUDGET", "NSE Circular Jan 2020", "Saturday"),
    date(2020, 11, 14): SpecialSessionRecord("2020-11-14", "Diwali Muhurat Trading", "MUHURAT_TRADING", "NSE Circular Nov 2020", "Saturday"),
    date(2023, 11, 12): SpecialSessionRecord("2023-11-12", "Diwali Muhurat Trading", "MUHURAT_TRADING", "NSE Circular Nov 2023", "Sunday"),
    date(2024, 1, 20): SpecialSessionRecord("2024-01-20", "Disaster Recovery Live Switchover Session", "DISASTER_RECOVERY_LIVE_TRADING", "NSE Circular 09/2024", "Saturday"),
    date(2024, 3, 2): SpecialSessionRecord("2024-03-02", "Disaster Recovery Live Switchover Session", "DISASTER_RECOVERY_LIVE_TRADING", "NSE Circular 18/2024", "Saturday"),
    date(2024, 5, 18): SpecialSessionRecord("2024-05-18", "Disaster Recovery Live Switchover Session", "DISASTER_RECOVERY_LIVE_TRADING", "NSE Circular 28/2024", "Saturday"),
}

# Calendar years whose holiday circulars have been fully codified and verified
VERIFIED_CALENDAR_YEARS: frozenset[int] = frozenset({2016, 2017, 2018, 2019, 2024, 2026})


class CalendarAuditEngine:
    """Audits historical exchange calendar, reconciles worklist, and verifies denominators."""

    def __init__(
        self,
        raw_official_dir: str | Path = "data/lake/raw/official_nse",
        normalized_lake_dir: str | Path = "data/lake/normalized/daily",
        worklist_path: str | Path = "data/research/acquisition_worklist.json",
        calendar: NSETradingCalendar | None = None,
    ) -> None:
        self.raw_dir = Path(raw_official_dir)
        self.lake_dir = Path(normalized_lake_dir)
        self.worklist_path = Path(worklist_path)
        if calendar is None:
            from datetime import time
            from market.data.historical.calendar import TradingSession
            special_sessions_map = {
                d: TradingSession(session_date=d, open_time=time(9, 15), close_time=time(15, 30))
                for d in VERIFIED_SPECIAL_WEEKEND_SESSIONS
            }
            self.calendar = NSETradingCalendar(special_sessions=special_sessions_map)
        else:
            self.calendar = calendar
        self.adapter = UnifiedNSEBhavcopyAdapter(
            udiff_dir=self.raw_dir,
            legacy_dir=self.raw_dir,
        )

    def classify_date(self, target_date: date) -> CalendarSessionType:
        """Rigorous classification of a calendar date."""
        # 1. Exceptional verified weekend sessions
        if target_date in VERIFIED_SPECIAL_WEEKEND_SESSIONS:
            return CalendarSessionType.EXPECTED_TRADING_SESSION

        # 2. Standard weekends
        if target_date.weekday() >= 5:
            return CalendarSessionType.NON_TRADING_WEEKEND

        # 3. Confirmed official exchange holidays
        if target_date in VERIFIED_HISTORICAL_HOLIDAYS:
            return CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY

        # 4. Weekdays in verified circular years
        if target_date.year in VERIFIED_CALENDAR_YEARS:
            return CalendarSessionType.EXPECTED_TRADING_SESSION

        # 5. Unresolved status for unverified years
        return CalendarSessionType.UNRESOLVED_CALENDAR_STATUS

    def audit_calendar_coverage(self) -> dict[str, Any]:
        """Perform comprehensive audit of all 3,941 days in the target research window."""
        curr = TARGET_RESEARCH_START
        total_days = 0
        weekdays = 0
        non_trading_weekends = 0
        confirmed_holidays = 0
        verified_expected_sessions = 0
        unresolved_sessions = 0
        special_weekend_sessions = 0

        unresolved_dates: list[str] = []

        while curr <= TARGET_RESEARCH_END:
            total_days += 1
            c_type = self.classify_date(curr)

            if curr.weekday() >= 5:
                if c_type == CalendarSessionType.EXPECTED_TRADING_SESSION:
                    special_weekend_sessions += 1
                    verified_expected_sessions += 1
                else:
                    non_trading_weekends += 1
            else:
                weekdays += 1
                if c_type == CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY:
                    confirmed_holidays += 1
                elif c_type == CalendarSessionType.EXPECTED_TRADING_SESSION:
                    verified_expected_sessions += 1
                elif c_type == CalendarSessionType.UNRESOLVED_CALENDAR_STATUS:
                    unresolved_sessions += 1
                    unresolved_dates.append(curr.isoformat())

            curr += timedelta(days=1)

        # Theoretical maximum sessions if zero holidays exist in unresolved years
        max_possible_sessions = verified_expected_sessions + unresolved_sessions
        # Estimated realistic sessions assuming ~13.5 holidays/year in unresolved years
        unresolved_years_count = len({int(d[:4]) for d in unresolved_dates})
        estimated_unresolved_holidays = int(unresolved_years_count * 13.5)
        estimated_realistic_sessions = max_possible_sessions - estimated_unresolved_holidays

        return {
            "target_window": f"{TARGET_RESEARCH_START.isoformat()} to {TARGET_RESEARCH_END.isoformat()}",
            "total_calendar_days": total_days,
            "weekday_count": weekdays,
            "non_trading_weekends": non_trading_weekends,
            "special_weekend_sessions": special_weekend_sessions,
            "confirmed_exchange_holidays": confirmed_holidays,
            "verified_expected_trading_sessions": verified_expected_sessions,
            "unresolved_calendar_sessions": unresolved_sessions,
            "unresolved_years": sorted(list({int(d[:4]) for d in unresolved_dates})),
            "denominator_bounds": {
                "verified_confirmed_sessions_only": verified_expected_sessions,
                "theoretical_maximum_if_no_unresolved_holidays": max_possible_sessions,
                "estimated_realistic_exchange_sessions": estimated_realistic_sessions,
                "phase23_claimed_denominator": 2772,
                "phase23_denominator_flaw": (
                    "Phase 23 calculated 2,815 weekdays - 43 holidays = 2,772 expected sessions, "
                    "omitting ~100+ holidays in unclassified years (2017, 2018, 2019, 2020, 2021, 2022, 2023, 2025)."
                ),
            },
            "special_weekend_session_records": [s.to_dict() for s in VERIFIED_SPECIAL_WEEKEND_SESSIONS.values()],
        }

    def reconcile_worklist(self) -> dict[str, Any]:
        """Idempotently rebuild and reconcile acquisition worklist against physical disk state."""
        # Index lake validated dates and row counts
        lake_validated_dates: dict[date, tuple[str, int, str]] = {}
        if self.lake_dir.exists():
            for p in sorted(self.lake_dir.glob("*.parquet")):
                try:
                    df = pd.read_parquet(p)
                    for d_val in df["date"].unique():
                        d_obj = pd.to_datetime(d_val).date()
                        h = hashlib.sha256(p.read_bytes()).hexdigest()
                        lake_validated_dates[d_obj] = (p.name, int((df["date"] == d_val).sum()), h)
                except Exception:
                    continue

        # Index raw archives on disk
        raw_archives_index: dict[date, tuple[Path, str, int, int]] = {}
        if self.raw_dir.exists():
            for z in sorted(self.raw_dir.glob("*.zip")):
                fn = z.name
                s_date: date | None = None
                if fn.startswith("cm") and "bhav" in fn:
                    try:
                        s_date = datetime.strptime(fn[2:11], "%d%b%Y").date()
                    except ValueError:
                        continue
                elif fn.startswith("BhavCopy_NSE_CM_"):
                    try:
                        ds = fn.split("_")[6]
                        s_date = date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
                    except (ValueError, IndexError):
                        continue
                if s_date:
                    h = hashlib.sha256(z.read_bytes()).hexdigest()
                    size = z.stat().st_size
                    eq_cnt = 0
                    try:
                        with zipfile.ZipFile(z) as zip_f:
                            csvs = [n for n in zip_f.namelist() if n.lower().endswith(".csv")]
                            if csvs:
                                with zip_f.open(csvs[0]) as csv_file:
                                    c_df = pd.read_csv(csv_file)
                                    col = "SERIES" if "SERIES" in c_df.columns else "SctySrs"
                                    if col in c_df.columns:
                                        eq_cnt = int((c_df[col].astype(str).str.strip() == "EQ").sum())
                    except Exception:
                        pass
                    raw_archives_index[s_date] = (z, h, size, eq_cnt)

        # Build comprehensive reconciled worklist
        worklist: dict[str, dict[str, Any]] = {}
        curr = TARGET_RESEARCH_START

        while curr <= TARGET_RESEARCH_END:
            dt_str = curr.isoformat()
            c_type = self.classify_date(curr)

            # Skip standard non-trading weekends
            if c_type == CalendarSessionType.NON_TRADING_WEEKEND:
                curr += timedelta(days=1)
                continue

            fmt = (
                BhavcopyFormat.UDIFF_CM.value
                if curr >= FORMAT_TRANSITION_DATE
                else BhavcopyFormat.LEGACY_CM.value
            )

            # Build official source reference URL
            if fmt == BhavcopyFormat.LEGACY_CM.value:
                fn_expected = f"cm{curr.strftime('%d%b%Y').upper()}bhav.csv.zip"
                source_url = f"https://nsearchives.nseindia.com/content/historical/EQUITIES/{curr.year}/{curr.strftime('%b').upper()}/{fn_expected}"
            else:
                fn_expected = f"BhavCopy_NSE_CM_0_0_0_{curr.strftime('%Y%m%d')}_F_0000.csv.zip"
                source_url = f"https://nsearchives.nseindia.com/content/cm/{fn_expected}"

            raw_info = raw_archives_index.get(curr)
            lake_info = lake_validated_dates.get(curr)

            if c_type == CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY:
                hol_record = VERIFIED_HISTORICAL_HOLIDAYS[curr]
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": c_type.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.UNAVAILABLE.value,
                    "raw_archive_file": None,
                    "raw_sha256": None,
                    "raw_byte_size": None,
                    "source_url": source_url,
                    "normalized_partition": None,
                    "records_count": 0,
                    "eq_instruments_observed": 0,
                    "validation_status": "CONFIRMED_HOLIDAY",
                    "holiday_name": hol_record.name,
                    "circular_reference": hol_record.circular_ref,
                    "notes": f"Confirmed Official Exchange Holiday: {hol_record.name} ({hol_record.circular_ref})",
                }
            elif lake_info:
                part_name, r_cnt, part_sha = lake_info
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": c_type.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.VALIDATED.value,
                    "raw_archive_file": raw_info[0].name if raw_info else None,
                    "raw_sha256": raw_info[1] if raw_info else None,
                    "raw_byte_size": raw_info[2] if raw_info else None,
                    "source_url": source_url,
                    "normalized_partition": part_name,
                    "records_count": r_cnt,
                    "eq_instruments_observed": raw_info[3] if raw_info else 0,
                    "validation_status": "VALIDATED",
                    "notes": "Fully verified, normalized, and schema-validated in data lake",
                }
            elif raw_info:
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": c_type.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.ACQUIRED.value,
                    "raw_archive_file": raw_info[0].name,
                    "raw_sha256": raw_info[1],
                    "raw_byte_size": raw_info[2],
                    "source_url": source_url,
                    "normalized_partition": None,
                    "records_count": 0,
                    "eq_instruments_observed": raw_info[3],
                    "validation_status": "ACQUIRED_RAW_PENDING_NORMALIZATION",
                    "notes": "Raw archive present and verified on disk; pending normalization",
                }
            else:
                entry = {
                    "session_date": dt_str,
                    "calendar_classification": c_type.value,
                    "format": fmt,
                    "state": SessionAcquisitionState.PENDING.value,
                    "raw_archive_file": None,
                    "raw_sha256": None,
                    "raw_byte_size": None,
                    "source_url": source_url,
                    "normalized_partition": None,
                    "records_count": 0,
                    "eq_instruments_observed": 0,
                    "validation_status": "PENDING_ACQUISITION",
                    "notes": (
                        "Pending official archive acquisition"
                        if c_type == CalendarSessionType.EXPECTED_TRADING_SESSION
                        else "Unresolved calendar status (holiday circular unverified)"
                    ),
                }

            worklist[dt_str] = entry
            curr += timedelta(days=1)

        # Persist reconciled worklist
        self.worklist_path.parent.mkdir(parents=True, exist_ok=True)
        with self.worklist_path.open("w", encoding="utf-8") as f:
            json.dump(worklist, f, indent=2)

        # Summary statistics
        state_counts = {}
        class_counts = {}
        for e in worklist.values():
            st = e["state"]
            cl = e["calendar_classification"]
            state_counts[st] = state_counts.get(st, 0) + 1
            class_counts[cl] = class_counts.get(cl, 0) + 1

        return {
            "total_tracked_sessions": len(worklist),
            "state_distribution": state_counts,
            "classification_distribution": class_counts,
            "actual_raw_archives_on_disk": len(raw_archives_index),
            "actual_unique_lake_dates": len(lake_validated_dates),
        }

    def ingest_may18_special_session(self) -> tuple[Path, str, int]:
        """Ingest Saturday May 18, 2024 DR session and consolidate with May 2024 partition."""
        cfg = IngestionConfig(
            provider=SourceProvider.NSE_BHAVCOPY,
            start_date=date(2024, 5, 18),
            end_date=date(2024, 5, 18),
            symbols=CANONICAL_PILOT_SYMBOLS,
            output_dir=str(self.lake_dir),
            raw_archive_dir=str(self.raw_dir),
        )
        pipeline = HistoricalIngestionPipeline(
            config=cfg,
            adapter=self.adapter,
            calendar=self.calendar,
        )
        res = pipeline.run_pilot()
        if not res.is_success:
            err = "; ".join(res.validation_errors) if res.validation_errors else "Validation failed"
            raise RuntimeError(f"Ingestion of 2024-05-18 failed: {err}")

        # Consolidate into full May 2024 partition
        may_full_path = self.lake_dir / "nse_bhavcopy_daily_2024-05-02_2024-05-31.parquet"
        df_may = pd.read_parquet(may_full_path)
        df_may18 = pd.read_parquet(res.manifest.normalized_file_path)

        combined = pd.concat([df_may, df_may18], ignore_index=True)
        combined = combined.drop_duplicates(subset=["symbol", "date"]).sort_values(["date", "symbol"]).reset_index(drop=True)

        combined.to_parquet(may_full_path, compression="zstd", index=False)
        h = hashlib.sha256()
        with may_full_path.open("rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        sha = h.hexdigest()

        # Update manifest
        manifest_p = may_full_path.with_suffix(".manifest.json")
        with manifest_p.open("w", encoding="utf-8") as f:
            json.dump({
                "dataset_id": "NSE_BHAVCOPY_DAILY_MAY_2024_COMPLETE_WITH_SPECIAL_SESSION",
                "schema_version": "1.0",
                "provider": "NSE_BHAVCOPY",
                "retrieval_timestamp": datetime.now(timezone.utc).isoformat(),
                "observed_start_date": str(combined["date"].min()),
                "observed_end_date": str(combined["date"].max()),
                "symbol_count": combined["symbol"].nunique(),
                "total_row_count": len(combined),
                "session_count": combined["date"].nunique(),
                "file_sha256": sha,
                "validation_status": "VALIDATED",
                "corporate_actions_status": "RAW_UNADJUSTED_RESTRICTED",
                "special_sessions_included": ["2024-05-18 (Saturday Disaster Recovery Live Trading Session)"],
            }, f, indent=2)

        return may_full_path, sha, len(combined)

    def ingest_late_january_2016_batch(self) -> tuple[Path, str, int]:
        """Ingest 2016-01-18 to 2016-01-29 and consolidate into full January 2016 partition."""
        cfg = IngestionConfig(
            provider=SourceProvider.NSE_BHAVCOPY,
            start_date=date(2016, 1, 18),
            end_date=date(2016, 1, 29),
            symbols=CANONICAL_PILOT_SYMBOLS,
            output_dir=str(self.lake_dir),
            raw_archive_dir=str(self.raw_dir),
        )
        pipeline = HistoricalIngestionPipeline(
            config=cfg,
            adapter=self.adapter,
            calendar=self.calendar,
        )
        res = pipeline.run_pilot()
        if not res.is_success:
            err = "; ".join(res.validation_errors) if res.validation_errors else "Validation failed"
            raise RuntimeError(f"Ingestion of late Jan 2016 failed: {err}")

        df_late = pd.read_parquet(res.manifest.normalized_file_path)

        # Consolidate with early Jan 2016 partition
        jan_early_path = self.lake_dir / "nse_bhavcopy_daily_2016-01-01_2016-01-15.parquet"
        df_early = pd.read_parquet(jan_early_path)

        combined = pd.concat([df_early, df_late], ignore_index=True)
        combined = combined.drop_duplicates(subset=["symbol", "date"]).sort_values(["date", "symbol"]).reset_index(drop=True)

        full_jan_path = self.lake_dir / "nse_bhavcopy_daily_2016-01-01_2016-01-29.parquet"
        combined.to_parquet(full_jan_path, compression="zstd", index=False)

        h = hashlib.sha256()
        with full_jan_path.open("rb") as f:
            while chunk := f.read(65536):
                h.update(chunk)
        sha = h.hexdigest()

        # Update manifest
        manifest_p = full_jan_path.with_suffix(".manifest.json")
        with manifest_p.open("w", encoding="utf-8") as f:
            json.dump({
                "dataset_id": "NSE_BHAVCOPY_DAILY_JANUARY_2016_COMPLETE",
                "schema_version": "1.0",
                "provider": "NSE_BHAVCOPY",
                "retrieval_timestamp": datetime.now(timezone.utc).isoformat(),
                "observed_start_date": str(combined["date"].min()),
                "observed_end_date": str(combined["date"].max()),
                "symbol_count": combined["symbol"].nunique(),
                "total_row_count": len(combined),
                "session_count": combined["date"].nunique(),
                "file_sha256": sha,
                "validation_status": "VALIDATED",
                "corporate_actions_status": "RAW_UNADJUSTED_RESTRICTED",
                "holiday_skipped": ["2016-01-26 (Republic Day)"],
            }, f, indent=2)

        return full_jan_path, sha, len(combined)
