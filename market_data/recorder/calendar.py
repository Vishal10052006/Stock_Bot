"""Runtime NSE trading calendar & holiday checker for the Phase 1 recorder.

Guarantees:
- Uses Upstox's ``GET /v2/market/holidays`` endpoint at runtime (verified in
  ``upstox_client.api.market_holidays_and_timings_api``) when network/API is
  available, falling back deterministically to ``NSETradingCalendar``.
- Explicitly logs a warning when ``target_date.year >= 2027`` and falling back
  to the static 2026 holiday set (which expires 2027-01-01).

Does not guarantee:
- Special Muhurat session exact hours without an explicit exchange timing call.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import logging
from typing import Any
from zoneinfo import ZoneInfo

import requests

from market.data.historical.nse_calendar import NSETradingCalendar

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")
UPSTOX_HOLIDAYS_URL = "https://api.upstox.com/v2/market/holidays"


@dataclass(frozen=True, slots=True)
class TradingDayCheck:
    """Result of checking whether a date is an active NSE equity trading day."""

    target_date: date
    is_trading_day: bool
    is_holiday: bool
    holiday_description: str | None
    source: str  # "upstox_api" | "static_fallback" | "weekend"
    warning: str | None = None


def fetch_upstox_nse_holidays(
    *,
    timeout_seconds: float = 5.0,
    holidays_url: str = UPSTOX_HOLIDAYS_URL,
    http_get: Any = None,
) -> dict[date, str]:
    """Query Upstox ``/v2/market/holidays`` and return ``{date: description}`` for NSE closures."""
    getter = http_get or requests.get
    resp = getter(
        holidays_url,
        headers={"Accept": "application/json", "User-Agent": "Stock-Bot/1.0"},
        timeout=timeout_seconds,
    )
    if getattr(resp, "status_code", 200) >= 400 or not getattr(resp, "ok", True):
        raise RuntimeError(
            f"Upstox holidays HTTP {getattr(resp, 'status_code', 'unknown')}"
        )
    payload = resp.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Upstox holidays payload missing 'data' list")

    nse_holidays: dict[date, str] = {}
    for entry in rows:
        if not isinstance(entry, dict):
            continue
        raw_date = str(entry.get("date", "")).strip()
        if not raw_date:
            continue
        parsed_date = date.fromisoformat(raw_date[:10])
        closed = [str(x).strip().upper() for x in (entry.get("closed_exchanges") or [])]
        holiday_type = str(entry.get("holiday_type", "")).strip().upper()
        if "NSE" in closed or holiday_type == "TRADING_HOLIDAY":
            nse_holidays[parsed_date] = str(entry.get("description") or "NSE Holiday")
    return nse_holidays


def check_nse_trading_day(
    target_date: date | None = None,
    *,
    use_upstox_api: bool = True,
    timeout_seconds: float = 5.0,
    holidays_url: str = UPSTOX_HOLIDAYS_URL,
    http_get: Any = None,
    fallback_calendar: NSETradingCalendar | None = None,
) -> TradingDayCheck:
    """Determine if ``target_date`` (IST) is an active NSE trading day."""
    day = target_date or datetime.now(IST).date()
    if day.weekday() >= 5:
        return TradingDayCheck(
            target_date=day,
            is_trading_day=False,
            is_holiday=False,
            holiday_description="Weekend",
            source="weekend",
        )

    if use_upstox_api:
        try:
            api_holidays = fetch_upstox_nse_holidays(
                timeout_seconds=timeout_seconds,
                holidays_url=holidays_url,
                http_get=http_get,
            )
            desc = api_holidays.get(day)
            return TradingDayCheck(
                target_date=day,
                is_trading_day=(desc is None),
                is_holiday=(desc is not None),
                holiday_description=desc,
                source="upstox_api",
            )
        except Exception as exc:
            logger.warning(
                "Upstox holidays endpoint unavailable (%s); falling back to static NSETradingCalendar",
                exc,
            )

    cal = fallback_calendar or NSETradingCalendar()
    is_regular = cal.is_regular_full_session(day)
    is_holiday = day in cal.holidays
    desc = cal.get_holiday_name(day)
    warning: str | None = None
    if day.year >= 2027:
        warning = (
            f"NSE_2026_TRADING_HOLIDAYS expired on 2027-01-01; static fallback lacks {day.year} holidays"
        )
        logger.warning(warning)

    return TradingDayCheck(
        target_date=day,
        is_trading_day=is_regular,
        is_holiday=is_holiday,
        holiday_description=desc,
        source="static_fallback",
        warning=warning,
    )
