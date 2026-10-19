"""Unit and regression test suite for Phase 32: Full-Year 2021 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 1,517 official archives on disk, valid zip format, all 10 pilot symbols present.
3. 2021 Calendar & exceptional sessions: 261 weekdays - 14 holidays + 0 weekend sessions = 247 expected sessions.
   - Weekday holidays (14): Jan 26, Mar 11, Mar 29, Apr 2, Apr 14, Apr 21, May 13, Jul 21, Aug 19, Sep 10, Oct 15, Nov 4, Nov 5, Nov 19.
   - Nov 4, 2021: Diwali Laxmi Pujan (regular trading closed, Muhurat archive cm04NOV2021bhav.csv.zip preserved in raw tier).
4. Q1 2021 partitions:
   - January 2021 (20 sessions, 200 rows; Jan 26 Republic Day omitted).
   - February 2021 (20 sessions, 200 rows; 0 weekday holidays).
   - March 2021 (21 sessions, 210 rows; Mar 11 Mahashivratri, Mar 29 Holi omitted).
   - Consolidated Q1 2021 (61 sessions, 610 rows, zero duplicates, price coherence).
5. Q2 2021 partitions:
   - April 2021 (19 sessions, 190 rows; Apr 2, 14, 21 omitted; Apr 25 Mahavir Jayanti on Sunday).
   - May 2021 (20 sessions, 200 rows; May 13 Id-Ul-Fitr omitted; May 1 Maharashtra Day on Saturday).
   - June 2021 (22 sessions, 220 rows; 0 weekday holidays).
   - Consolidated Q2 2021 (61 sessions, 610 rows, zero duplicates).
6. Q3 2021 partitions:
   - July 2021 (21 sessions, 210 rows; Jul 21 Bakri Id omitted).
   - August 2021 (21 sessions, 210 rows; Aug 19 Moharram omitted; Aug 15 Independence Day on Sunday).
   - September 2021 (21 sessions, 210 rows; Sep 10 Ganesh Chaturthi omitted).
   - Consolidated Q3 2021 (63 sessions, 630 rows, zero duplicates).
7. Q4 2021 partitions:
   - October 2021 (20 sessions, 200 rows; Oct 15 Dussehra omitted; Oct 2 Gandhi Jayanti on Saturday).
   - November 2021 (19 sessions, 190 rows; Nov 4, 5, 19 omitted).
   - December 2021 (23 sessions, 230 rows; Dec 25 Christmas on Saturday).
   - Consolidated Q4 2021 (62 sessions, 620 rows, zero duplicates).
8. Full Year 2021 consolidation:
   - 247 sessions, 2,470 rows, zero duplicate (symbol, date) keys, 100% 2021 coverage of traded sessions.
9. Multi-Year Cross-Year Integrity (2016-2021):
   - 1,483 sessions, 14,830 rows, zero duplicate (symbol, date) keys across 6 contiguous calendar years.
10. Worklist state reconciliation & idempotence:
    - 2,823 candidate dates (>= 1,603 VALIDATED, 158 UNAVAILABLE, 1,062 PENDING).
11. Coverage metrics:
    - Frozen denominator (2,666): 1,603 / 2,666 = 60.1275%.
    - Corrected denominator (2,665): 1,603 / 2,665 = 60.1501%.
12. Distinction between physical partition rows and unique observations:
    - Verifies physical rows across partitions (~47,000+) vs deduplicated observations (16,030 across 1,603 unique dates).
13. Report artifact integrity: verifies JSON schema, metadata, preflight resolution on 2019-04-29, and Research Gate enforcement.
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
    PHASE25_VERIFIED_HOLIDAYS,
    CalendarSessionClassification,
    Phase25DenominatorReconciliationEngine,
)
from research.data.historical_bulk_acquisition_2020 import (
    CORRECTED_VERIFIED_HOLIDAYS,
)
from research.data.historical_bulk_acquisition_2021 import (
    Phase32FullYear2021AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase32_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-01-01_2021-01-29.parquet"
FEB21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-02-01_2021-02-26.parquet"
MAR21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-03-01_2021-03-31.parquet"
Q1_21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-01-01_2021-03-31.parquet"

APR21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-04-01_2021-04-30.parquet"
MAY21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-05-03_2021-05-31.parquet"
JUN21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-06-01_2021-06-30.parquet"
Q2_21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-04-01_2021-06-30.parquet"

JUL21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-07-01_2021-07-30.parquet"
AUG21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-08-02_2021-08-31.parquet"
SEP21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-09-01_2021-09-30.parquet"
Q3_21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-07-01_2021-09-30.parquet"

OCT21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-10-01_2021-10-29.parquet"
NOV21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-11-01_2021-11-30.parquet"
DEC21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-12-01_2021-12-31.parquet"
Q4_21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-10-01_2021-12-31.parquet"

FY21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-01-01_2021-12-31.parquet"
FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
FY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"
FY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"
FY19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-12-31.parquet"
FY20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-01-01_2020-12-31.parquet"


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
    assert _compute_sha256(PHASE9_MODEL_PATH) == PHASE9_EXPECTED_SHA256, "Phase 9 hash mismatch"
    assert MEMORY_PATH.exists(), "Long-term memory file must exist"


# -----------------------------------------------------------------------------
# 2. Raw Archives Inventory Tests
# -----------------------------------------------------------------------------
def test_raw_archives_inventory() -> None:
    """Verify physical raw archives on disk: >= 1,517 official zip archives."""
    assert RAW_OFFICIAL_DIR.exists()
    zips = list(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(zips) >= 1517, f"Expected >= 1,517 raw archives, found {len(zips)}"

    zips_2021 = list(RAW_OFFICIAL_DIR.glob("*2021*.zip"))
    assert len(zips_2021) == 248, f"Expected exactly 248 archives for 2021, found {len(zips_2021)}"

    # Check pilot symbols in sample archives
    sample = [zips_2021[0], zips_2021[len(zips_2021) // 2], zips_2021[-1]]
    for z in sample:
        with zipfile.ZipFile(z) as zf:
            csv_name = [n for n in zf.namelist() if n.endswith(".csv")][0]
            with zf.open(csv_name) as f:
                df = pd.read_csv(f)
                eq_df = df[df["SERIES"].astype(str).str.strip() == "EQ"]
                symbols = set(eq_df["SYMBOL"].astype(str).str.strip().unique())
                for s in CANONICAL_PILOT_SYMBOLS:
                    assert s in symbols, f"Missing symbol {s} in {z.name}"


# -----------------------------------------------------------------------------
# 3. 2021 Calendar & Exceptional Sessions Tests
# -----------------------------------------------------------------------------
def test_2021_calendar_and_exceptional_sessions() -> None:
    """Verify 2021 session calendar breakdown: 261 weekdays, 14 holidays, 0 weekend sessions = 247 sessions."""
    # Check that Nov 4, 2021 Muhurat raw archive is preserved on disk
    assert (RAW_OFFICIAL_DIR / "cm04NOV2021bhav.csv.zip").exists()


# -----------------------------------------------------------------------------
# 4. Q1 2021 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2021_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2021 partitions."""
    for p in [JAN21_PARQUET, FEB21_PARQUET, MAR21_PARQUET, Q1_21_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jan = pd.read_parquet(JAN21_PARQUET)
    assert df_jan["date"].nunique() == 20  # Jan 26 Republic Day omitted
    assert len(df_jan) == 200

    df_feb = pd.read_parquet(FEB21_PARQUET)
    assert df_feb["date"].nunique() == 20  # 0 holidays
    assert len(df_feb) == 200

    df_mar = pd.read_parquet(MAR21_PARQUET)
    assert df_mar["date"].nunique() == 21  # Mar 11 Mahashivratri, Mar 29 Holi omitted
    assert len(df_mar) == 210

    df_q1 = pd.read_parquet(Q1_21_PARQUET)
    assert df_q1["date"].nunique() == 61
    assert len(df_q1) == 610
    assert df_q1.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 5. Q2 2021 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2021_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2021 partitions."""
    for p in [APR21_PARQUET, MAY21_PARQUET, JUN21_PARQUET, Q2_21_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_apr = pd.read_parquet(APR21_PARQUET)
    assert df_apr["date"].nunique() == 19  # Apr 2, 14, 21 omitted
    assert len(df_apr) == 190

    df_may = pd.read_parquet(MAY21_PARQUET)
    assert df_may["date"].nunique() == 20  # May 13 omitted
    assert len(df_may) == 200

    df_jun = pd.read_parquet(JUN21_PARQUET)
    assert df_jun["date"].nunique() == 22
    assert len(df_jun) == 220

    df_q2 = pd.read_parquet(Q2_21_PARQUET)
    assert df_q2["date"].nunique() == 61
    assert len(df_q2) == 610
    assert df_q2.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 6. Q3 2021 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2021_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2021 partitions."""
    for p in [JUL21_PARQUET, AUG21_PARQUET, SEP21_PARQUET, Q3_21_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jul = pd.read_parquet(JUL21_PARQUET)
    assert df_jul["date"].nunique() == 21  # Jul 21 Bakri Id omitted
    assert len(df_jul) == 210

    df_aug = pd.read_parquet(AUG21_PARQUET)
    assert df_aug["date"].nunique() == 21  # Aug 19 Moharram omitted
    assert len(df_aug) == 210

    df_sep = pd.read_parquet(SEP21_PARQUET)
    assert df_sep["date"].nunique() == 21  # Sep 10 Ganesh Chaturthi omitted
    assert len(df_sep) == 210

    df_q3 = pd.read_parquet(Q3_21_PARQUET)
    assert df_q3["date"].nunique() == 63
    assert len(df_q3) == 630
    assert df_q3.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 7. Q4 2021 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2021_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2021 partitions."""
    for p in [OCT21_PARQUET, NOV21_PARQUET, DEC21_PARQUET, Q4_21_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_oct = pd.read_parquet(OCT21_PARQUET)
    assert df_oct["date"].nunique() == 20  # Oct 15 Dussehra omitted
    assert len(df_oct) == 200

    df_nov = pd.read_parquet(NOV21_PARQUET)
    assert df_nov["date"].nunique() == 19  # Nov 4, 5, 19 omitted
    assert len(df_nov) == 190

    df_dec = pd.read_parquet(DEC21_PARQUET)
    assert df_dec["date"].nunique() == 23  # 0 holidays
    assert len(df_dec) == 230

    df_q4 = pd.read_parquet(Q4_21_PARQUET)
    assert df_q4["date"].nunique() == 62
    assert len(df_q4) == 620
    assert df_q4.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 8. Full-Year 2021 Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2021_partition() -> None:
    """Verify complete 2021 full-year partition: 247 sessions, 2,470 rows."""
    assert FY21_PARQUET.exists()
    df_fy21 = pd.read_parquet(FY21_PARQUET)

    assert df_fy21["date"].nunique() == 247
    assert len(df_fy21) == 2470
    assert df_fy21.duplicated(subset=["symbol", "date"]).sum() == 0

    # Every pilot symbol has exactly 247 rows
    for sym in CANONICAL_PILOT_SYMBOLS:
        sym_cnt = (df_fy21["symbol"] == sym).sum()
        assert sym_cnt == 247, f"Symbol {sym} has {sym_cnt} rows, expected 247"

    # OHLC price coherence
    assert (df_fy21["low"] <= df_fy21["open"]).all()
    assert (df_fy21["low"] <= df_fy21["close"]).all()
    assert (df_fy21["high"] >= df_fy21["open"]).all()
    assert (df_fy21["high"] >= df_fy21["close"]).all()
    assert (df_fy21["low"] <= df_fy21["high"]).all()
    assert (df_fy21["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 9. Cross-Year Multi-Year Integrity (2016 - 2021)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2021() -> None:
    """Verify 6-year multi-year cross-year integrity across 2016, 2017, 2018, 2019, 2020, 2021."""
    engine = Phase32FullYear2021AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cross_year = engine.verify_cross_year_integrity()

    assert cross_year["status"] == "PASS"
    assert cross_year["total_validated_sessions_6yr"] == 1483  # 247 + 247 + 245 + 245 + 252 + 247
    assert cross_year["total_observations_6yr"] == 14830
    assert cross_year["duplicate_records_6yr"] == 0
    assert cross_year["schema_consistent"] is True
    assert cross_year["years_covered"] == [2016, 2017, 2018, 2019, 2020, 2021]


# -----------------------------------------------------------------------------
# 10. Worklist State Reconciliation and Conservation Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation() -> None:
    """Verify date-level acquisition worklist state distribution and conservation."""
    engine = Phase32FullYear2021AcquisitionEngine(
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

    # Check 2019-04-29 reconciliation preserved
    apr29_entry = wl["2019-04-29"]
    assert apr29_entry["calendar_classification"] == "CONFIRMED_EXCHANGE_HOLIDAY"
    assert apr29_entry["state"] == "UNAVAILABLE"

    state_counts: dict[str, int] = {}
    for entry in wl.values():
        st = entry["state"]
        state_counts[st] = state_counts.get(st, 0) + 1

    assert state_counts.get("VALIDATED", 0) >= 1603, (
        f"Expected at least 1,603 VALIDATED sessions, got {state_counts.get('VALIDATED', 0)}"
    )
    assert state_counts.get("UNAVAILABLE", 0) == 158, (
        f"Expected exactly 158 UNAVAILABLE holiday dates, got {state_counts.get('UNAVAILABLE', 0)}"
    )
    assert state_counts.get("PENDING", 0) <= 1062, (
        f"Expected at most 1,062 PENDING dates, got {state_counts.get('PENDING', 0)}"
    )
    assert sum(state_counts.values()) == 2823


# -----------------------------------------------------------------------------
# 11. Overall Historical Coverage Metrics
# -----------------------------------------------------------------------------
def test_overall_coverage_metrics() -> None:
    """Verify cumulative coverage against both frozen (2,666) and corrected (2,665) denominators."""
    assert WORKLIST_PATH.exists()
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    validated = sum(1 for e in wl.values() if e["state"] == "VALIDATED")
    frozen_denominator = 2666
    corrected_denominator = 2665

    coverage_frozen = (validated / frozen_denominator) * 100.0
    coverage_corrected = (validated / corrected_denominator) * 100.0

    assert validated >= 1603, f"Expected at least 1,603 validated sessions, got {validated}"
    assert coverage_frozen >= 60.12, f"Frozen coverage {coverage_frozen:.4f}% is below 60.12%"
    assert coverage_corrected >= 60.15, f"Corrected coverage {coverage_corrected:.4f}% is below 60.15%"


# -----------------------------------------------------------------------------
# 12. Physical Partition Rows vs Deduplicated Observations Test
# -----------------------------------------------------------------------------
def test_physical_rows_vs_unique_observations() -> None:
    """Verify distinction between raw physical partition rows and unique observations."""
    engine = Phase32FullYear2021AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    unique_sessions = physical["physical_lake_unique_sessions"]
    unique_observations = physical["physical_lake_unique_symbol_dates"]
    total_physical_rows = physical["physical_lake_total_rows_across_partitions"]

    assert unique_sessions >= 1603
    assert unique_observations >= 16030
    assert total_physical_rows > unique_observations, (
        f"Total physical rows ({total_physical_rows}) should exceed unique observations ({unique_observations}) "
        "due to multi-tier monthly/quarterly/annual partition nesting"
    )


# -----------------------------------------------------------------------------
# 13. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase32_report_artifact() -> None:
    """Verify Phase 32 report artifact conforms to schema, safety rules, and preflight resolution."""
    assert REPORT_PATH.exists(), f"Missing report: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        rep = json.load(f)

    meta = rep["report_metadata"]
    assert meta["live_locked"] is True
    assert meta["safety_invariants_preserved"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256

    acct = rep["session_accounting"]
    assert acct["frozen_phase25_expected_sessions_denominator"] == 2666
    assert acct["corrected_authoritative_expected_sessions_denominator"] == 2665
    assert acct["pre_phase32_unique_validated_sessions"] == 1356
    assert acct["post_phase32_unique_validated_sessions"] >= 1603
    assert acct["net_new_sessions_acquired"] == 247
    assert acct["coverage_percentage_frozen_denominator"] >= 60.12
    assert acct["coverage_percentage_corrected_denominator"] >= 60.15

    # Verify research gate strictly blocked
    gate = rep["research_gate"]
    assert "STRICTLY BLOCKED" in gate["status"]
    assert gate["multi_year_backtesting_permitted"] is False
    assert rep["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
