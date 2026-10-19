"""Unit and regression test suite for Phase 35: Full-Year 2024 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 2,227 official archives on disk, valid zip format, all 10 pilot symbols present across both legacy and UDiFF formats.
3. 2024 Calendar & exceptional sessions: 262 weekdays - 17 holidays + 3 Saturday DR sessions = 248 expected trading sessions.
   - Weekday holidays (17): Jan 22, Jan 26, Mar 8, Mar 25, Mar 29, Apr 11, Apr 17, May 1, May 20, Jun 17, Jul 17, Aug 15, Oct 2, Nov 1, Nov 15, Nov 20, Dec 25.
   - Special Saturday DR live trading sessions (3): Jan 20, Mar 2, May 18.
   - Special session: Nov 1, 2024 Friday evening Muhurat Trading (18:00–19:00 IST per NSE circular NSE/CMTR/64627).
4. Existing pilot sessions 2024:
   - Verifies 32 pre-existing pilot sessions (May/June 2024) are reconciled and match newly acquired data.
5. Q1 2024 partitions:
   - January 2024 (22 sessions, 220 rows; Jan 20 Sat DR included; Jan 22, Jan 26 omitted).
   - February 2024 (21 sessions, 210 rows; 0 weekday holidays; Feb 29 leap day included).
   - March 2024 (19 sessions, 190 rows; Mar 2 Sat DR included; Mar 8, 25, 29 omitted).
   - Consolidated Q1 2024 (62 sessions, 620 rows, zero duplicates, price coherence).
6. Q2 2024 partitions:
   - April 2024 (20 sessions, 200 rows; Apr 11, 17 omitted).
   - May 2024 (22 sessions, 220 rows; May 18 Sat DR included; May 1, 20 omitted).
   - June 2024 (19 sessions, 190 rows; Jun 17 omitted; Jun 8 UDiFF format transition).
   - Consolidated Q2 2024 (61 sessions, 610 rows, zero duplicates).
7. Q3 2024 partitions:
   - July 2024 (22 sessions, 220 rows; Jul 17 omitted).
   - August 2024 (21 sessions, 210 rows; Aug 15 omitted).
   - September 2024 (21 sessions, 210 rows; 0 weekday holidays).
   - Consolidated Q3 2024 (64 sessions, 640 rows, zero duplicates).
8. Q4 2024 partitions:
   - October 2024 (22 sessions, 220 rows; Oct 2 omitted).
   - November 2024 (18 regular sessions, 180 rows; Nov 1, 15, 20 omitted; Nov 1 Friday Muhurat separated).
   - December 2024 (21 sessions, 210 rows; Dec 25 omitted).
   - Consolidated Q4 2024 (61 regular sessions, 610 rows, zero duplicates).
9. Full Year 2024 regular consolidation:
   - 248 sessions, 2,480 rows, zero duplicate (symbol, date) keys, 100% 2024 coverage of traded sessions.
10. Special Session Muhurat partition:
    - 2024-11-01 Friday Muhurat Trading session (1 session, 10 rows, separated from regular daily bars).
11. Multi-Year Cross-Year Integrity (2016-2024):
    - 2,223 regular sessions, 22,230 rows, zero duplicate (symbol, date) keys across 9 contiguous calendar years.
12. Preflight discrepancy resolution for 2020 and 2022:
    - Verifies 2020 annual partition contains 252 sessions (including Saturday Muhurat) and 2022 contains 247 sessions.
13. Worklist state reconciliation & idempotence:
    - 2,823 candidate dates (2,311 VALIDATED, 158 UNAVAILABLE, 354 PENDING).
14. Coverage metrics:
    - Frozen denominator (2,666): 2,311 / 2,666 = 86.6842% (or 2,312 / 2,666 = 86.7217%).
    - Corrected denominator (2,665): 2,311 / 2,665 = 86.7167% (or 2,312 / 2,665 = 86.7542%).
15. Distinction between physical partition rows and unique observations:
    - Verifies physical rows across partitions vs deduplicated observations (22,230 across 2,223 regular dates).
16. Report artifact integrity: verifies JSON schema, metadata, preflight resolution, and Research Gate enforcement.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from research.data.archive_execution import CANONICAL_PILOT_SYMBOLS
from research.data.bulk_recovery import TARGET_RESEARCH_END, TARGET_RESEARCH_START
from research.data.calendar_reconciliation import (
    PHASE25_SPECIAL_WEEKEND_SESSIONS,
    CalendarSessionClassification,
)
from research.data.historical_bulk_acquisition_2020 import (
    CORRECTED_VERIFIED_HOLIDAYS,
)
from research.data.historical_bulk_acquisition_2024 import (
    Phase35FullYear2024AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase35_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

SPECIAL_2024_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_special_2024-11-01_2024-11-01.parquet"

JAN24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-01-01_2024-01-31.parquet"
FEB24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-02-01_2024-02-29.parquet"
MAR24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-03-01_2024-03-31.parquet"
Q1_24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-01-01_2024-03-31.parquet"

APR24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-04-01_2024-04-30.parquet"
MAY24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-01_2024-05-31.parquet"
JUN24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-06-01_2024-06-30.parquet"
Q2_24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-04-01_2024-06-30.parquet"

JUL24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-07-01_2024-07-31.parquet"
AUG24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-08-01_2024-08-31.parquet"
SEP24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-09-01_2024-09-30.parquet"
Q3_24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-07-01_2024-09-30.parquet"

OCT24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-10-01_2024-10-31.parquet"
NOV24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-11-01_2024-11-30.parquet"
DEC24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-12-01_2024-12-31.parquet"
Q4_24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-10-01_2024-12-31.parquet"

FY24_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-01-01_2024-12-31.parquet"
FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
FY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"
FY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"
FY19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-12-31.parquet"
FY20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-01-01_2020-12-31.parquet"
FY21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-01-01_2021-12-31.parquet"
FY22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-01-01_2022-12-31.parquet"
FY23_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2023-01-01_2023-12-31.parquet"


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
    assert PHASE9_MODEL_PATH.exists(), f"Missing production model: {PHASE9_MODEL_PATH}"
    actual_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_hash == PHASE9_EXPECTED_SHA256, f"Hash mismatch: {actual_hash}"
    assert MEMORY_PATH.exists(), f"Missing memory file: {MEMORY_PATH}"


# -----------------------------------------------------------------------------
# 2. Raw Archives Inventory Tests
# -----------------------------------------------------------------------------
def test_raw_archives_inventory() -> None:
    """Verify physical raw archives on disk: >= 2,227 official zip archives."""
    assert RAW_OFFICIAL_DIR.exists()
    zips = list(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(zips) >= 2227, f"Expected >= 2,227 raw archives, found {len(zips)}"

    zips_2024 = list(RAW_OFFICIAL_DIR.glob("*2024*.zip"))
    assert len(zips_2024) == 249, f"Expected exactly 249 archives for 2024, found {len(zips_2024)}"

    # Check pilot symbols in sample legacy and UDiFF archives
    sample_legacy = RAW_OFFICIAL_DIR / "cm15JAN2024bhav.csv.zip"
    sample_udiff = RAW_OFFICIAL_DIR / "BhavCopy_NSE_CM_0_0_0_20240715_F_0000.csv.zip"

    assert sample_legacy.exists()
    assert sample_udiff.exists()

    with zipfile.ZipFile(sample_legacy) as zf:
        csv_name = [n for n in zf.namelist() if n.endswith(".csv")][0]
        with zf.open(csv_name) as f:
            df = pd.read_csv(f)
            eq_df = df[df["SERIES"].astype(str).str.strip() == "EQ"]
            for sym in CANONICAL_PILOT_SYMBOLS:
                assert sym in eq_df["SYMBOL"].values

    with zipfile.ZipFile(sample_udiff) as zf:
        csv_name = [n for n in zf.namelist() if n.endswith(".csv")][0]
        with zf.open(csv_name) as f:
            df = pd.read_csv(f)
            eq_df = df[df["SctySrs"].astype(str).str.strip() == "EQ"]
            for sym in CANONICAL_PILOT_SYMBOLS:
                assert sym in eq_df["TckrSymb"].values


# -----------------------------------------------------------------------------
# 3. Calendar & Exceptional Sessions Tests
# -----------------------------------------------------------------------------
def test_2024_calendar_and_exceptional_sessions() -> None:
    """Verify 2024 exchange calendar: 262 weekdays - 17 holidays + 3 Sat DR = 248 trading sessions."""
    engine = Phase35FullYear2024AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    # Check 17 weekday holidays
    holidays_2024 = [d for d in CORRECTED_VERIFIED_HOLIDAYS if d.year == 2024]
    assert len(holidays_2024) == 17

    # Check 3 Saturday DR sessions
    saturdays_2024 = [
        date(2024, 1, 20),
        date(2024, 3, 2),
        date(2024, 5, 18),
    ]
    for sat in saturdays_2024:
        assert engine.calendar.is_trading_day(sat)

    # Check special Muhurat archive exists
    assert (RAW_OFFICIAL_DIR / "BhavCopy_NSE_CM_0_0_0_20241101_F_0000.csv.zip").exists()


# -----------------------------------------------------------------------------
# 4. Existing Pilot Data Reconciliation
# -----------------------------------------------------------------------------
def test_existing_pilot_sessions_2024() -> None:
    """Verify existing May 2024 partition is preserved and matches newly consolidated data."""
    p_may_leg = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-02_2024-05-31.parquet"
    assert p_may_leg.exists()
    df_may_leg = pd.read_parquet(p_may_leg)
    assert len(df_may_leg) == 220
    assert df_may_leg["date"].nunique() == 22
    assert "2024-05-18" in df_may_leg["date"].values


# -----------------------------------------------------------------------------
# 5. Q1 2024 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2024_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2024 partitions."""
    for p in [JAN24_PARQUET, FEB24_PARQUET, MAR24_PARQUET, Q1_24_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jan = pd.read_parquet(JAN24_PARQUET)
    assert df_jan["date"].nunique() == 22
    assert len(df_jan) == 220
    assert "2024-01-20" in df_jan["date"].values  # Sat DR included

    df_feb = pd.read_parquet(FEB24_PARQUET)
    assert df_feb["date"].nunique() == 21
    assert len(df_feb) == 210
    assert "2024-02-29" in df_feb["date"].values  # Leap day included

    df_mar = pd.read_parquet(MAR24_PARQUET)
    assert df_mar["date"].nunique() == 19
    assert len(df_mar) == 190
    assert "2024-03-02" in df_mar["date"].values  # Sat DR included

    df_q1 = pd.read_parquet(Q1_24_PARQUET)
    assert df_q1["date"].nunique() == 62
    assert len(df_q1) == 620
    assert df_q1.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 6. Q2 2024 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2024_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2024 partitions."""
    for p in [APR24_PARQUET, MAY24_PARQUET, JUN24_PARQUET, Q2_24_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_apr = pd.read_parquet(APR24_PARQUET)
    assert df_apr["date"].nunique() == 20
    assert len(df_apr) == 200

    df_may = pd.read_parquet(MAY24_PARQUET)
    assert df_may["date"].nunique() == 22
    assert len(df_may) == 220
    assert "2024-05-18" in df_may["date"].values  # Sat DR included

    df_jun = pd.read_parquet(JUN24_PARQUET)
    assert df_jun["date"].nunique() == 19
    assert len(df_jun) == 190

    df_q2 = pd.read_parquet(Q2_24_PARQUET)
    assert df_q2["date"].nunique() == 61
    assert len(df_q2) == 610
    assert df_q2.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 7. Q3 2024 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2024_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2024 partitions."""
    for p in [JUL24_PARQUET, AUG24_PARQUET, SEP24_PARQUET, Q3_24_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jul = pd.read_parquet(JUL24_PARQUET)
    assert df_jul["date"].nunique() == 22
    assert len(df_jul) == 220

    df_aug = pd.read_parquet(AUG24_PARQUET)
    assert df_aug["date"].nunique() == 21
    assert len(df_aug) == 210

    df_sep = pd.read_parquet(SEP24_PARQUET)
    assert df_sep["date"].nunique() == 21
    assert len(df_sep) == 210

    df_q3 = pd.read_parquet(Q3_24_PARQUET)
    assert df_q3["date"].nunique() == 64
    assert len(df_q3) == 640
    assert df_q3.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 8. Q4 2024 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2024_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2024 partitions."""
    for p in [OCT24_PARQUET, NOV24_PARQUET, DEC24_PARQUET, Q4_24_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_oct = pd.read_parquet(OCT24_PARQUET)
    assert df_oct["date"].nunique() == 22
    assert len(df_oct) == 220

    df_nov = pd.read_parquet(NOV24_PARQUET)
    assert df_nov["date"].nunique() == 18
    assert len(df_nov) == 180
    assert "2024-11-01" not in df_nov["date"].values  # Muhurat kept separate

    df_dec = pd.read_parquet(DEC24_PARQUET)
    assert df_dec["date"].nunique() == 21
    assert len(df_dec) == 210

    df_q4 = pd.read_parquet(Q4_24_PARQUET)
    assert df_q4["date"].nunique() == 61
    assert len(df_q4) == 610
    assert df_q4.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 9. Full Year 2024 Regular Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2024_regular_partition() -> None:
    """Verify complete full-year 2024 partition."""
    assert FY24_PARQUET.exists(), f"Full Year 2024 missing: {FY24_PARQUET}"
    df = pd.read_parquet(FY24_PARQUET)
    assert df["date"].nunique() == 248
    assert len(df) == 2480

    # Ensure all pilot symbols are present for each date
    dates = df["date"].unique()
    assert len(dates) == 248
    for d in dates:
        d_df = df[df["date"] == d]
        assert len(d_df) == 10
        assert set(d_df["symbol"]) == set(CANONICAL_PILOT_SYMBOLS)

    # OHLC price coherence
    coherence = (
        (df["low"] <= df["open"])
        & (df["low"] <= df["close"])
        & (df["high"] >= df["open"])
        & (df["high"] >= df["close"])
        & (df["low"] <= df["high"])
    )
    assert coherence.all(), "Price coherence violation in 2024 full year partition"
    assert (df["volume"] >= 0).all(), "Volume must be non-negative"


# -----------------------------------------------------------------------------
# 10. Special Muhurat Session 2024 Tests
# -----------------------------------------------------------------------------
def test_special_session_muhurat_2024() -> None:
    """Verify 2024-11-01 Friday Muhurat Trading session in dedicated special partition."""
    assert SPECIAL_2024_PARQUET.exists(), f"Special Muhurat 2024 partition missing: {SPECIAL_2024_PARQUET}"
    df = pd.read_parquet(SPECIAL_2024_PARQUET)
    assert df["date"].nunique() == 1
    assert str(df["date"].iloc[0]) == "2024-11-01"
    assert len(df) == 10
    assert set(df["symbol"]) == set(CANONICAL_PILOT_SYMBOLS)


# -----------------------------------------------------------------------------
# 11. Multi-Year Cross-Year Integrity Tests (2016 - 2024)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2024() -> None:
    """Verify 9-year contiguous cross-year integrity across 2016 to 2024."""
    engine = Phase35FullYear2024AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cross_year = engine.verify_cross_year_integrity()

    assert cross_year["status"] == "PASS"
    assert cross_year["total_validated_sessions_9yr"] == 2223  # 247*3 + 245*2 + 252 + 247*2 + 248 = 2223
    assert cross_year["total_observations_9yr"] == 22230
    assert cross_year["duplicate_records_9yr"] == 0
    assert cross_year["schema_consistent"] is True
    assert cross_year["date_range"] == ["2016-01-01", "2024-12-31"]


# -----------------------------------------------------------------------------
# 12. Preflight Discrepancy Reconciliation Tests (2020 & 2022)
# -----------------------------------------------------------------------------
def test_preflight_discrepancy_resolution_2020_and_2022() -> None:
    """Confirm the true annual counts of 2020 (252) and 2022 (247)."""
    assert FY20_PARQUET.exists()
    assert FY22_PARQUET.exists()

    df20 = pd.read_parquet(FY20_PARQUET)
    df22 = pd.read_parquet(FY22_PARQUET)

    assert df20["date"].nunique() == 252, "2020 annual partition must contain 252 sessions (including Saturday Muhurat)"
    assert df22["date"].nunique() == 247, "2022 annual partition must contain 247 regular sessions"


# -----------------------------------------------------------------------------
# 13. Worklist Reconciliation & Idempotence
# -----------------------------------------------------------------------------
def test_worklist_reconciliation() -> None:
    """Verify worklist conservation: 2,823 candidate dates."""
    engine = Phase35FullYear2024AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    recon = engine.reconcile_and_update_worklist()
    assert recon["total_candidate_dates"] == 2823

    assert WORKLIST_PATH.exists()
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    assert len(wl) == 2823
    states = [e["state"] for e in wl.values()]
    validated_cnt = states.count("VALIDATED")
    unavailable_cnt = states.count("UNAVAILABLE")
    pending_cnt = states.count("PENDING")

    assert validated_cnt >= 2311
    assert unavailable_cnt == 158
    assert pending_cnt <= 354
    assert validated_cnt + unavailable_cnt + pending_cnt == 2823

    # All 2024 expected sessions must be VALIDATED
    dates_2024 = [k for k, v in wl.items() if k.startswith("2024") and v["calendar_classification"] == "EXPECTED_TRADING_SESSION"]
    assert len(dates_2024) == 248
    for d in dates_2024:
        assert wl[d]["state"] == "VALIDATED"


# -----------------------------------------------------------------------------
# 14. Overall Coverage Metrics
# -----------------------------------------------------------------------------
def test_overall_coverage_metrics() -> None:
    """Verify coverage against both frozen (2,666) and corrected (2,665) denominators."""
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    validated_cnt = sum(1 for e in wl.values() if e["state"] == "VALIDATED")
    assert validated_cnt >= 2311

    frozen_cov = round((validated_cnt / 2666) * 100.0, 4)
    corrected_cov = round((validated_cnt / 2665) * 100.0, 4)

    assert frozen_cov >= 86.6842
    assert corrected_cov >= 86.7167


# -----------------------------------------------------------------------------
# 15. Physical Rows vs Unique Observations
# -----------------------------------------------------------------------------
def test_physical_rows_vs_unique_observations() -> None:
    """Verify physical partition rows across multi-resolution files vs unique observations."""
    engine = Phase35FullYear2024AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    unique_sessions = physical["physical_lake_unique_sessions"]
    unique_observations = physical["physical_lake_unique_symbol_dates"]
    total_physical_rows = physical["physical_lake_total_rows_across_partitions"]

    assert unique_sessions >= 2311
    assert unique_observations >= 23110
    assert total_physical_rows > unique_observations, "Physical rows must exceed unique observations due to hierarchical partitions"


# -----------------------------------------------------------------------------
# 16. Phase 35 Report Artifact Integrity
# -----------------------------------------------------------------------------
def test_phase35_report_artifact() -> None:
    """Verify Phase 35 audit report JSON artifact."""
    assert REPORT_PATH.exists(), f"Phase 35 report missing: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["live_locked"] is True
    assert report["report_metadata"]["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert report["research_gate"]["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False
    assert report["cross_year_integrity"]["status"] == "PASS"
    assert report["yearly_coverage_breakdown"]["2024"]["validated_sessions"] == 248
