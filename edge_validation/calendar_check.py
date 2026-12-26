"""Data and session-calendar integrity checks for Edge Gate validation.

Timestamp convention:
    All dataset timestamps are normalized to UTC and represent **bar-open**
    timestamps (e.g., 03:45:00+00:00 = 09:15:00+05:30 IST).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
import json
from pathlib import Path
from typing import Mapping

import pandas as pd

DEFAULT_SPECIAL_SESSIONS_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "special_sessions_allowlist.json"
)
DEFAULT_GAP_ALLOWLIST_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "intra_session_gaps_allowlist.json"
)


def load_intra_session_gaps_allowlist(path: str | Path | None = None) -> dict[str, dict[str, str]]:
    """Load explicit allowlist of known intra-session 5m gaps with reasons."""
    target = Path(path) if path is not None else DEFAULT_GAP_ALLOWLIST_PATH
    if not target.is_file():
        return {}
    payload = json.loads(target.read_text(encoding="utf-8"))
    dates = payload.get("dates", {})
    return {
        str(k): {
            "reason": str(v.get("reason", "")),
            "partition": str(v.get("partition", "")),
        }
        for k, v in dates.items()
    }


def load_special_sessions_allowlist(path: str | Path | None = None) -> dict[str, dict[str, str]]:
    """Load documented special trading sessions allowlist with reason and source."""
    target = Path(path) if path is not None else DEFAULT_SPECIAL_SESSIONS_PATH
    if not target.is_file():
        return {}
    payload = json.loads(target.read_text(encoding="utf-8"))
    sessions = payload.get("sessions", {})
    return {
        str(k): {
            "reason": str(v.get("reason", "")),
            "source": str(v.get("source", "")),
        }
        for k, v in sessions.items()
    }


@dataclass(frozen=True, slots=True)
class CalendarIntegrityReport:
    """Result of pre-validation market-data integrity checks."""

    passed: bool
    timestamp_convention: str
    row_count: int
    session_count: int
    gap_count: int
    incomplete_sessions: tuple[str, ...]
    reasons: tuple[str, ...]
    applied_special_sessions: tuple[dict[str, str], ...] = ()


def check_market_data_integrity(
    df: pd.DataFrame,
    *,
    bar_minutes: int = 5,
    min_session_end_ist: time = time(15, 20),
    allow_internal_gaps: bool = False,
    special_sessions: Mapping[str, Mapping[str, str]] | None = None,
    gap_allowlist: Mapping[str, Mapping[str, str]] | None = None,
) -> CalendarIntegrityReport:
    """Verify completed sessions, calendar continuity, volume, and UTC timestamps."""
    reasons: list[str] = []

    if not isinstance(df, pd.DataFrame) or df.empty:
        return CalendarIntegrityReport(
            passed=False,
            timestamp_convention="UTC_BAR_OPEN",
            row_count=0,
            session_count=0,
            gap_count=0,
            incomplete_sessions=(),
            reasons=("Dataset is empty or not a DataFrame.",),
        )

    for col in ("timestamp", "symbol", "close", "volume"):
        if col not in df.columns:
            reasons.append(f"Missing required column: {col}")

    if reasons:
        return CalendarIntegrityReport(
            passed=False,
            timestamp_convention="UTC_BAR_OPEN",
            row_count=len(df),
            session_count=0,
            gap_count=0,
            incomplete_sessions=(),
            reasons=tuple(reasons),
        )

    # 1. Single timestamp convention: timezone-aware -> UTC
    raw_ts = df["timestamp"]
    ts = pd.to_datetime(raw_ts, utc=False, errors="coerce")
    if ts.isna().any():
        reasons.append("Dataset contains invalid/unparseable timestamps.")
    elif getattr(ts.dt, "tz", None) is None:
        reasons.append("Timestamps must be timezone-aware (no naive timestamps allowed).")

    # 2. Volume present and finite >= 0
    vol = pd.to_numeric(df["volume"], errors="coerce")
    if vol.isna().any() or (vol < 0).any():
        reasons.append("Volume column contains missing or negative values.")

    if reasons:
        return CalendarIntegrityReport(
            passed=False,
            timestamp_convention="UTC_BAR_OPEN",
            row_count=len(df),
            session_count=0,
            gap_count=0,
            incomplete_sessions=(),
            reasons=tuple(reasons),
        )

    ts_utc = pd.to_datetime(raw_ts, utc=True)
    ts_ist = ts_utc.dt.tz_convert("Asia/Kolkata")
    working = pd.DataFrame(
        {
            "symbol": df["symbol"].astype(str).str.upper(),
            "ts_utc": ts_utc,
            "ist_date": ts_ist.dt.date,
            "ist_time": ts_ist.dt.time,
        }
    ).sort_values(["symbol", "ts_utc"], kind="stable")

    allowlist = (
        dict(special_sessions)
        if special_sessions is not None
        else load_special_sessions_allowlist()
    )
    sessions = working["ist_date"].unique()
    incomplete: list[str] = []
    applied_special: list[dict[str, str]] = []
    # Check completed sessions: latest session (and every session) must reach min_session_end_ist
    for day, grp in working.groupby("ist_date", sort=True):
        day_str = str(day)
        if grp["ist_time"].max() < min_session_end_ist:
            if day_str in allowlist:
                meta = allowlist[day_str]
                applied_special.append({
                    "date": day_str,
                    "reason": str(meta.get("reason", "")),
                    "source": str(meta.get("source", "")),
                })
            else:
                incomplete.append(day_str)

    if incomplete:
        reasons.append(
            f"Incomplete session(s) ending before {min_session_end_ist.strftime('%H:%M')} IST: {incomplete[:5]}"
        )

    # 3. Intra-session calendar gap check per symbol/day
    expected_delta = pd.Timedelta(minutes=bar_minutes)
    gaps_allow = (
        dict(gap_allowlist)
        if gap_allowlist is not None
        else load_intra_session_gaps_allowlist()
    )
    gap_count = 0
    unallowed_gap_count = 0
    for (_sym, day), grp in working.groupby(["symbol", "ist_date"], sort=False):
        diffs = grp["ts_utc"].diff().dropna()
        gaps = diffs[diffs > expected_delta]
        n_g = int(len(gaps))
        gap_count += n_g
        if n_g > 0 and str(day) not in gaps_allow:
            unallowed_gap_count += n_g

    if unallowed_gap_count > 0 and not allow_internal_gaps:
        reasons.append(f"Detected {unallowed_gap_count} unallowlisted intra-session {bar_minutes}m calendar gap(s).")

    return CalendarIntegrityReport(
        passed=(len(reasons) == 0),
        timestamp_convention="UTC_BAR_OPEN",
        row_count=len(df),
        session_count=int(len(sessions)),
        gap_count=gap_count,
        incomplete_sessions=tuple(incomplete),
        reasons=tuple(reasons),
        applied_special_sessions=tuple(applied_special),
    )
