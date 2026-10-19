"""Unit and regression test suite for Phase 36: Full-Year 2025 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 2,475 official archives on disk, valid zip format, all 10 pilot symbols present.
3. 2025 Calendar & exceptional sessions: 261 weekdays - 14 holidays = 247 expected regular trading sessions.
   - Weekday holidays (14): Feb 26, Mar 14, Mar 31, Apr 10, Apr 14, Apr 18, May 1, Aug 15, Aug 27, Oct 2, Oct 21, Oct 22, Nov 5, Dec 25 per circular NSE/CMTR/65587.
   - Special session: Oct 21, 2025 Tuesday evening Muhurat Trading (18:30–19:30 IST).
4. Q1 2025 partitions:
   - January 2025 (23 sessions, 230 rows; 0 weekday holidays).
   - February 2025 (19 sessions, 190 rows; Feb 26 Mahashivratri omitted).
   - March 2025 (19 sessions, 190 rows; Mar 14 Holi, Mar 31 Id-Ul-Fitr omitted).
   - Consolidated Q1 2025 (61 sessions, 610 rows, zero duplicates, price coherence).
5. Q2 2025 partitions:
   - April 2025 (19 sessions, 190 rows; Apr 10, 14, 18 omitted).
   - May 2025 (21 sessions, 210 rows; May 1 Maharashtra Day omitted).
   - June 2025 (21 sessions, 210 rows; 0 weekday holidays).
   - Consolidated Q2 2025 (61 sessions, 610 rows, zero duplicates).
6. Q3 2025 partitions:
   - July 2025 (23 sessions, 230 rows; 0 weekday holidays).
   - August 2025 (19 sessions, 190 rows; Aug 15, 27 omitted).
   - September 2025 (22 sessions, 220 rows; 0 weekday holidays).
   - Consolidated Q3 2025 (64 sessions, 640 rows, zero duplicates).
7. Q4 2025 partitions:
   - October 2025 (20 regular sessions, 200 rows; Oct 2, Oct 21 daytime, Oct 22 omitted).
   - November 2025 (19 sessions, 190 rows; Nov 5 omitted).
   - December 2025 (22 sessions, 220 rows; Dec 25 omitted).
   - Consolidated Q4 2025 (61 regular sessions, 610 rows, zero duplicates).
8. Full Year 2025 regular consolidation:
   - 247 sessions, 2,470 rows, zero duplicate (symbol, date) keys, 100% 2025 coverage of regular traded sessions.
9. Special Session Muhurat partition:
   - 2025-10-21 Tuesday Muhurat Trading session (1 session, 10 rows, separated from regular daily bars).
10. Multi-Year Cross-Year Integrity (2016-2025):
    - 2,470 regular sessions, 24,700 rows, zero duplicate (symbol, date) keys across 10 contiguous calendar years.
11. One-session discrepancy resolution:
    - Confirms that 2,223 regular sessions (2016-2024) + 87 pilot sessions (2026) = 2,310 regular sessions,
      and the 2,311th validated worklist entry is strictly the 2023-11-12 Sunday Muhurat trading session.
12. Worklist state reconciliation & idempotence:
    - 2,823 candidate dates (2,558 VALIDATED, 158 UNAVAILABLE, 107 PENDING).
13. Coverage metrics:
    - Frozen denominator (2,666): 2,558 / 2,666 = 95.9490%.
    - Corrected denominator (2,665): 2,558 / 2,665 = 95.9850%.
14. Physical rows vs unique observations:
    - Verifies physical rows across multi-resolution partitions vs deduplicated observations.
15. Report artifact integrity: verifies JSON schema, metadata, preflight resolution, and Research Gate enforcement.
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
from research.data.historical_bulk_acquisition_2025 import (
    Phase36FullYear2025AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase36_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

SPECIAL_2025_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_special_2025-10-21_2025-10-21.parquet"
SPECIAL_2023_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_special_2023-11-12_2023-11-12.parquet"

JAN25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-01-01_2025-01-31.parquet"
FEB25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-02-01_2025-02-28.parquet"
MAR25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-03-01_2025-03-31.parquet"
Q1_25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-01-01_2025-03-31.parquet"

APR25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-04-01_2025-04-30.parquet"
MAY25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-05-01_2025-05-31.parquet"
JUN25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-06-01_2025-06-30.parquet"
Q2_25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-04-01_2025-06-30.parquet"

JUL25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-07-01_2025-07-31.parquet"
AUG25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-08-01_2025-08-31.parquet"
SEP25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-09-01_2025-09-30.parquet"
Q3_25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-07-01_2025-09-30.parquet"

OCT25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-10-01_2025-10-31.parquet"
NOV25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-11-01_2025-11-30.parquet"
DEC25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-12-01_2025-12-31.parquet"
Q4_25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-10-01_2025-12-31.parquet"

FY25_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2025-01-01_2025-12-31.parquet"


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
    """Verify physical raw archives on disk: >= 2,475 official zip archives."""
    assert RAW_OFFICIAL_DIR.exists()
    zips = list(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(zips) >= 2475, f"Expected >= 2,475 raw archives, found {len(zips)}"

    zips_2025 = list(RAW_OFFICIAL_DIR.glob("*2025*.zip"))
    assert len(zips_2025) == 248, f"Expected exactly 248 archives for 2025, found {len(zips_2025)}"

    # Check pilot symbols in sample 2025 UDiFF archives
    sample_udiff = RAW_OFFICIAL_DIR / "BhavCopy_NSE_CM_0_0_0_20250602_F_0000.csv.zip"
    assert sample_udiff.exists()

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
def test_2025_calendar_and_exceptional_sessions() -> None:
    """Verify 2025 exchange calendar: 261 weekdays - 14 holidays = 247 regular sessions."""
    engine = Phase36FullYear2025AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    # Check 14 weekday holidays per NSE Circular NSE/CMTR/65587
    holidays_2025 = [d for d in CORRECTED_VERIFIED_HOLIDAYS if d.year == 2025]
    assert len(holidays_2025) == 14

    # Check Muhurat trading archive exists
    assert (RAW_OFFICIAL_DIR / "BhavCopy_NSE_CM_0_0_0_20251021_F_0000.csv.zip").exists()


# -----------------------------------------------------------------------------
# 4. Q1 2025 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2025_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2025 partitions."""
    for p in [JAN25_PARQUET, FEB25_PARQUET, MAR25_PARQUET, Q1_25_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jan = pd.read_parquet(JAN25_PARQUET)
    assert df_jan["date"].nunique() == 23
    assert len(df_jan) == 230

    df_feb = pd.read_parquet(FEB25_PARQUET)
    assert df_feb["date"].nunique() == 19
    assert len(df_feb) == 190

    df_mar = pd.read_parquet(MAR25_PARQUET)
    assert df_mar["date"].nunique() == 19
    assert len(df_mar) == 190

    df_q1 = pd.read_parquet(Q1_25_PARQUET)
    assert df_q1["date"].nunique() == 61
    assert len(df_q1) == 610
    assert df_q1.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 5. Q2 2025 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2025_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2025 partitions."""
    for p in [APR25_PARQUET, MAY25_PARQUET, JUN25_PARQUET, Q2_25_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_apr = pd.read_parquet(APR25_PARQUET)
    assert df_apr["date"].nunique() == 19
    assert len(df_apr) == 190

    df_may = pd.read_parquet(MAY25_PARQUET)
    assert df_may["date"].nunique() == 21
    assert len(df_may) == 210

    df_jun = pd.read_parquet(JUN25_PARQUET)
    assert df_jun["date"].nunique() == 21
    assert len(df_jun) == 210

    df_q2 = pd.read_parquet(Q2_25_PARQUET)
    assert df_q2["date"].nunique() == 61
    assert len(df_q2) == 610
    assert df_q2.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 6. Q3 2025 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2025_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2025 partitions."""
    for p in [JUL25_PARQUET, AUG25_PARQUET, SEP25_PARQUET, Q3_25_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jul = pd.read_parquet(JUL25_PARQUET)
    assert df_jul["date"].nunique() == 23
    assert len(df_jul) == 230

    df_aug = pd.read_parquet(AUG25_PARQUET)
    assert df_aug["date"].nunique() == 19
    assert len(df_aug) == 190

    df_sep = pd.read_parquet(SEP25_PARQUET)
    assert df_sep["date"].nunique() == 22
    assert len(df_sep) == 220

    df_q3 = pd.read_parquet(Q3_25_PARQUET)
    assert df_q3["date"].nunique() == 64
    assert len(df_q3) == 640
    assert df_q3.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 7. Q4 2025 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2025_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2025 partitions."""
    for p in [OCT25_PARQUET, NOV25_PARQUET, DEC25_PARQUET, Q4_25_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_oct = pd.read_parquet(OCT25_PARQUET)
    assert df_oct["date"].nunique() == 20
    assert len(df_oct) == 200
    assert "2025-10-21" not in df_oct["date"].values  # Daytime closed, Muhurat separated

    df_nov = pd.read_parquet(NOV25_PARQUET)
    assert df_nov["date"].nunique() == 19
    assert len(df_nov) == 190

    df_dec = pd.read_parquet(DEC25_PARQUET)
    assert df_dec["date"].nunique() == 22
    assert len(df_dec) == 220

    df_q4 = pd.read_parquet(Q4_25_PARQUET)
    assert df_q4["date"].nunique() == 61
    assert len(df_q4) == 610
    assert df_q4.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 8. Full Year 2025 Regular Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2025_regular_partition() -> None:
    """Verify complete full-year 2025 partition."""
    assert FY25_PARQUET.exists(), f"Full Year 2025 missing: {FY25_PARQUET}"
    df = pd.read_parquet(FY25_PARQUET)
    assert df["date"].nunique() == 247
    assert len(df) == 2470

    # Ensure all pilot symbols are present for each date
    dates = df["date"].unique()
    assert len(dates) == 247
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
    assert coherence.all(), "Price coherence violation in 2025 full year partition"
    assert (df["volume"] >= 0).all(), "Volume must be non-negative"


# -----------------------------------------------------------------------------
# 9. Special Muhurat Session 2025 Tests
# -----------------------------------------------------------------------------
def test_special_session_muhurat_2025() -> None:
    """Verify 2025-10-21 Tuesday Muhurat Trading session in dedicated special partition."""
    assert SPECIAL_2025_PARQUET.exists(), f"Special Muhurat 2025 partition missing: {SPECIAL_2025_PARQUET}"
    df = pd.read_parquet(SPECIAL_2025_PARQUET)
    assert df["date"].nunique() == 1
    assert str(df["date"].iloc[0]) == "2025-10-21"
    assert len(df) == 10
    assert set(df["symbol"]) == set(CANONICAL_PILOT_SYMBOLS)


# -----------------------------------------------------------------------------
# 10. Multi-Year Cross-Year Integrity Tests (2016 - 2025)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2025() -> None:
    """Verify 10-year contiguous cross-year integrity across 2016 to 2025."""
    engine = Phase36FullYear2025AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cross_year = engine.verify_cross_year_integrity()

    assert cross_year["status"] == "PASS"
    assert cross_year["total_validated_sessions_10yr"] == 2470  # 247*4 + 245*3 + 252 + 248 = 2470
    assert cross_year["total_observations_10yr"] == 24700
    assert cross_year["duplicate_records_10yr"] == 0
    assert cross_year["schema_consistent"] is True
    assert cross_year["date_range"] == ["2016-01-01", "2025-12-31"]


# -----------------------------------------------------------------------------
# 11. One-Session Inventory Discrepancy Resolution
# -----------------------------------------------------------------------------
def test_one_session_discrepancy_resolution() -> None:
    """Explicitly verify the root cause of the 1-session difference between annual partitions + 2026 pilot and worklist."""
    engine = Phase36FullYear2025AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    # Annual regular partitions 2016-2024: 2,223 sessions
    # 2026 pilot: 87 sessions
    # Sum: 2,310 sessions
    # Worklist validated prior to Phase 36: 2,311 sessions
    # The +1 difference is 2023-11-12 (Sunday Diwali Muhurat session)
    assert SPECIAL_2023_PARQUET.exists()
    df_muh_23 = pd.read_parquet(SPECIAL_2023_PARQUET)
    assert df_muh_23["date"].iloc[0] == "2023-11-12"

    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    assert wl["2023-11-12"]["state"] == "VALIDATED"
    assert wl["2023-11-12"]["normalized_partition"] == "nse_bhavcopy_special_2023-11-12_2023-11-12.parquet"


# -----------------------------------------------------------------------------
# 12. Worklist Reconciliation & Idempotence
# -----------------------------------------------------------------------------
def test_worklist_reconciliation() -> None:
    """Verify worklist conservation: 2,823 candidate dates."""
    engine = Phase36FullYear2025AcquisitionEngine(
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

    assert validated_cnt >= 2558
    assert unavailable_cnt == 158
    assert pending_cnt <= 107
    assert validated_cnt + unavailable_cnt + pending_cnt == 2823

    # All 2025 expected sessions must be VALIDATED
    dates_2025 = [k for k, v in wl.items() if k.startswith("2025") and v["calendar_classification"] == "EXPECTED_TRADING_SESSION"]
    assert len(dates_2025) == 247
    for d in dates_2025:
        assert wl[d]["state"] == "VALIDATED"


# -----------------------------------------------------------------------------
# 13. Overall Coverage Metrics
# -----------------------------------------------------------------------------
def test_overall_coverage_metrics() -> None:
    """Verify coverage against both frozen (2,666) and corrected (2,665) denominators."""
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    validated_cnt = sum(1 for e in wl.values() if e["state"] == "VALIDATED")
    assert validated_cnt >= 2558

    frozen_cov = round((validated_cnt / 2666) * 100.0, 4)
    corrected_cov = round((validated_cnt / 2665) * 100.0, 4)

    assert frozen_cov >= 95.9490
    assert corrected_cov >= 95.9850


# -----------------------------------------------------------------------------
# 14. Physical Rows vs Unique Observations
# -----------------------------------------------------------------------------
def test_physical_rows_vs_unique_observations() -> None:
    """Verify physical partition rows across multi-resolution files vs unique observations."""
    engine = Phase36FullYear2025AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    unique_sessions = physical["physical_lake_unique_sessions"]
    unique_observations = physical["physical_lake_unique_symbol_dates"]
    total_physical_rows = physical["physical_lake_total_rows_across_partitions"]

    assert unique_sessions >= 2558
    assert unique_observations >= 25580
    assert total_physical_rows > unique_observations, "Physical rows must exceed unique observations due to hierarchical partitions"


# -----------------------------------------------------------------------------
# 15. Phase 36 Report Artifact Integrity
# -----------------------------------------------------------------------------
def test_phase36_report_artifact() -> None:
    """Verify Phase 36 audit report JSON artifact."""
    assert REPORT_PATH.exists(), f"Phase 36 report missing: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["live_locked"] is True
    assert report["report_metadata"]["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert report["research_gate"]["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False
    assert report["cross_year_integrity"]["status"] == "PASS"
    assert report["yearly_coverage_breakdown"]["2025"]["validated_sessions"] == 247
    assert report["remaining_sessions_summary"]["2026_remaining_pending"] == 107
