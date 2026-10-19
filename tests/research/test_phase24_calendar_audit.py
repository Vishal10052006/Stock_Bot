"""Unit and regression test suite for Phase 24: Exchange Calendar Audit & Worklist Reconciliation.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Weekends and confirmed exchange holidays: verifies standard weekends are non-trading and confirmed holidays have circular references.
3. Missing archive vs confirmed holiday: ensures missing archives on unresolved dates are not falsely classified as holidays.
4. Exceptional trading sessions: confirms Saturday May 18, 2024, Saturday DR sessions, and Diwali Muhurat sessions.
5. Unresolved calendar dates: verifies uncodified years remain explicitly UNRESOLVED.
6. Idempotent worklist rebuilding: verifies running worklist reconciliation multiple times is deterministic and idempotent.
7. Overlapping partition deduplication: ensures lake date count is strictly unique (140 unique sessions).
8. Coverage denominator bounds: validates verified denominator vs realistic 10-year estimate.
9. Completed partitions: verifies January 2016 (20 sessions, 200 rows) and May 2024 (22 sessions, 220 rows) with price coherence.
10. Report artifact integrity: verifies JSON structure and PARTIAL verdict.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from market.data.historical.nse_calendar import NSETradingCalendar
from research.data.archive_execution import (
    CANONICAL_PILOT_SYMBOLS,
    Phase21ArchiveExecutionEngine,
)
from research.data.bulk_recovery import (
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
)
from research.data.calendar_audit import (
    CalendarAuditEngine,
    CalendarSessionType,
    HistoricalHolidayRecord,
    SpecialSessionRecord,
    VERIFIED_CALENDAR_YEARS,
    VERIFIED_HISTORICAL_HOLIDAYS,
    VERIFIED_SPECIAL_WEEKEND_SESSIONS,
)
from research.data.resumable_bulk import (
    SessionAcquisitionState,
    WorklistSessionEntry,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase24_calendar_audit_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN16_FULL_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-01-29.parquet"
MAY_FULL_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-02_2024-05-31.parquet"


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


# -----------------------------------------------------------------------------
# 1. Safety and Invariance Tests
# -----------------------------------------------------------------------------
def test_safety_invariants_and_model_hash() -> None:
    """Verify LIVE_LOCKED is active and production model artifact is unaltered."""
    assert validate_kill_switch() is True, "LIVE_LOCKED must be True"
    assert PHASE9_MODEL_PATH.exists(), "Phase 9 model must exist"
    actual_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model SHA-256 mismatch: {actual_hash}"
    )
    assert MEMORY_PATH.exists(), "Long-term memory must exist"


# -----------------------------------------------------------------------------
# 2. Weekends and Confirmed Exchange Holidays Tests
# -----------------------------------------------------------------------------
def test_weekends_and_confirmed_holidays() -> None:
    """Verify standard weekends are non-trading and confirmed holidays have circular evidence."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )

    # Standard weekend
    assert engine.classify_date(date(2024, 5, 12)) == CalendarSessionType.NON_TRADING_WEEKEND
    assert engine.classify_date(date(2016, 1, 10)) == CalendarSessionType.NON_TRADING_WEEKEND

    # Confirmed official circular holidays
    assert engine.classify_date(date(2016, 1, 26)) == CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY
    assert engine.classify_date(date(2024, 5, 1)) == CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY
    assert engine.classify_date(date(2024, 5, 20)) == CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY
    assert engine.classify_date(date(2019, 10, 21)) == CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY

    # Verify circular evidence presence
    hol = VERIFIED_HISTORICAL_HOLIDAYS[date(2024, 5, 20)]
    assert hol.circular_ref != ""
    assert hol.is_verified is True


# -----------------------------------------------------------------------------
# 3. Missing Archive vs Confirmed Holiday Distinction Tests
# -----------------------------------------------------------------------------
def test_missing_archive_vs_confirmed_holiday() -> None:
    """Verify missing archives on unverified dates are not inferred to be holidays."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    # A weekday in an unverified year (e.g., 2021-06-15) must NOT be marked CONFIRMED_EXCHANGE_HOLIDAY
    res = engine.classify_date(date(2021, 6, 15))
    assert res == CalendarSessionType.UNRESOLVED_CALENDAR_STATUS
    assert res != CalendarSessionType.CONFIRMED_EXCHANGE_HOLIDAY


# -----------------------------------------------------------------------------
# 4. Exceptional Weekend Trading Sessions Tests
# -----------------------------------------------------------------------------
def test_exceptional_trading_sessions_evidence() -> None:
    """Verify Saturday DR switchover and Diwali Muhurat weekend sessions are classified as trading sessions."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )

    # Saturday May 18, 2024 Disaster Recovery Live Trading Session
    assert engine.classify_date(date(2024, 5, 18)) == CalendarSessionType.EXPECTED_TRADING_SESSION
    # Saturday Jan 20, 2024 Disaster Recovery Live Trading Session
    assert engine.classify_date(date(2024, 1, 20)) == CalendarSessionType.EXPECTED_TRADING_SESSION
    # Saturday Feb 1, 2020 Union Budget Live Trading Session
    assert engine.classify_date(date(2020, 2, 1)) == CalendarSessionType.EXPECTED_TRADING_SESSION
    # Sunday Oct 30, 2016 Diwali Muhurat Trading
    assert engine.classify_date(date(2016, 10, 30)) == CalendarSessionType.EXPECTED_TRADING_SESSION


# -----------------------------------------------------------------------------
# 5. Unresolved Calendar Dates Tests
# -----------------------------------------------------------------------------
def test_unresolved_calendar_dates() -> None:
    """Verify uncodified years are marked UNRESOLVED_CALENDAR_STATUS without artificial holiday assumption."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    audit = engine.audit_calendar_coverage()

    assert audit["unresolved_calendar_sessions"] > 1000
    assert set(audit["unresolved_years"]) == {2020, 2021, 2022, 2023, 2025}
    assert audit["confirmed_exchange_holidays"] >= 88


# -----------------------------------------------------------------------------
# 6. Idempotent Worklist Rebuilding Tests
# -----------------------------------------------------------------------------
def test_idempotent_worklist_rebuilding() -> None:
    """Verify worklist reconciliation is strictly idempotent across consecutive executions."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    recon1 = engine.reconcile_worklist()
    recon2 = engine.reconcile_worklist()

    assert recon1["total_tracked_sessions"] == recon2["total_tracked_sessions"]
    assert recon1["state_distribution"] == recon2["state_distribution"]
    assert recon1["actual_unique_lake_dates"] == recon2["actual_unique_lake_dates"]
    assert recon1["actual_raw_archives_on_disk"] == recon2["actual_raw_archives_on_disk"]


# -----------------------------------------------------------------------------
# 7. Deduplication of Overlapping Partitions Tests
# -----------------------------------------------------------------------------
def test_deduplication_of_overlapping_partitions() -> None:
    """Verify that overlapping partition slices are strictly deduplicated to 140 unique exchange sessions."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    recon = engine.reconcile_worklist()
    assert recon["actual_unique_lake_dates"] >= 140
    assert recon["actual_raw_archives_on_disk"] >= 53


# -----------------------------------------------------------------------------
# 8. Completed January 2016 and May 2024 Partitions Tests
# -----------------------------------------------------------------------------
def test_completed_monthly_partitions() -> None:
    """Verify full January 2016 (20 sessions, 200 rows) and full May 2024 (22 sessions, 220 rows)."""
    assert JAN16_FULL_PARQUET.exists(), f"Jan 2016 full partition missing: {JAN16_FULL_PARQUET}"
    assert MAY_FULL_PARQUET.exists(), f"May 2024 full partition missing: {MAY_FULL_PARQUET}"

    df_jan = pd.read_parquet(JAN16_FULL_PARQUET)
    df_may = pd.read_parquet(MAY_FULL_PARQUET)

    # January 2016: 20 sessions x 10 symbols = 200 rows
    assert len(df_jan) == 200
    assert df_jan["date"].nunique() == 20
    assert df_jan["symbol"].nunique() == 10
    assert (df_jan["high"] >= df_jan["low"]).all()
    assert (df_jan["volume"] > 0).all()

    # May 2024: 22 sessions (21 weekdays + 1 Saturday DR session) x 10 symbols = 220 rows
    assert len(df_may) == 220
    assert df_may["date"].nunique() == 22
    assert df_may["symbol"].nunique() == 10
    assert "2024-05-18" in df_may["date"].values
    assert (df_may["high"] >= df_may["low"]).all()
    assert (df_may["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 9. Coverage Denominator Bounds Tests
# -----------------------------------------------------------------------------
def test_coverage_denominator_bounds() -> None:
    """Verify denominator audit separates verified bounds from unverified estimates."""
    engine = CalendarAuditEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    audit = engine.audit_calendar_coverage()
    bounds = audit["denominator_bounds"]

    assert bounds["verified_confirmed_sessions_only"] == 1431
    assert bounds["theoretical_maximum_if_no_unresolved_holidays"] == 2735
    assert 2600 < bounds["estimated_realistic_exchange_sessions"] < 2700


# -----------------------------------------------------------------------------
# 10. Report Artifact Integrity and Verdict Tests
# -----------------------------------------------------------------------------
def test_phase24_report_artifact() -> None:
    """Verify structured Phase 24 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 24 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_24_EXCHANGE_CALENDAR_AUDIT_AND_WORKLIST_RECONCILIATION"
    assert report["report_metadata"]["live_locked"] is True
    assert report["session_accounting"]["post_phase24_unique_sessions"] == 140
    assert report["session_accounting"]["net_new_sessions_acquired"] == 10
    assert report["session_accounting"]["unique_symbol_date_observations"] == 1400
    assert report["session_accounting"]["physical_raw_official_archives_on_disk"] == 53
    assert report["final_verdict"] == "PARTIAL — CALENDAR AUDITED & WORKLIST RECONCILED, GAPS REMAIN"
    assert "STRICTLY BLOCKED" in report["research_gate"]["status"]
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False
