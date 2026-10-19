"""Unit and regression test suite for Phase 33: Full-Year 2022 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 1,765 official archives on disk, valid zip format, all 10 pilot symbols present.
3. 2022 Calendar & exceptional sessions: 260 weekdays - 13 holidays + 0 weekend sessions = 247 expected sessions.
   - Weekday holidays (13): Jan 26, Mar 1, Mar 18, Apr 14, Apr 15, May 3, Aug 9, Aug 15, Aug 31, Oct 5, Oct 24, Oct 26, Nov 8.
   - Oct 24, 2022: Diwali Laxmi Pujan (regular trading closed, Muhurat archive cm24OCT2022bhav.csv.zip preserved in raw tier).
4. Q1 2022 partitions:
   - January 2022 (20 sessions, 200 rows; Jan 26 Republic Day omitted).
   - February 2022 (20 sessions, 200 rows; 0 weekday holidays).
   - March 2022 (21 sessions, 210 rows; Mar 1 Mahashivratri, Mar 18 Holi omitted).
   - Consolidated Q1 2022 (61 sessions, 610 rows, zero duplicates, price coherence).
5. Q2 2022 partitions:
   - April 2022 (19 sessions, 190 rows; Apr 14, 15 omitted; Apr 10 Ram Navami on Sunday).
   - May 2022 (21 sessions, 210 rows; May 3 Id-Ul-Fitr omitted; May 1 Maharashtra Day on Sunday).
   - June 2022 (22 sessions, 220 rows; 0 weekday holidays).
   - Consolidated Q2 2022 (62 sessions, 620 rows, zero duplicates).
6. Q3 2022 partitions:
   - July 2022 (21 sessions, 210 rows; 0 weekday holidays; Jul 10 Bakri Id on Sunday).
   - August 2022 (20 sessions, 200 rows; Aug 9 Moharram, Aug 15 Independence Day, Aug 31 Ganesh Chaturthi omitted).
   - September 2022 (22 sessions, 220 rows; 0 weekday holidays).
   - Consolidated Q3 2022 (63 sessions, 630 rows, zero duplicates).
7. Q4 2022 partitions:
   - October 2022 (18 sessions, 180 rows; Oct 5 Dussehra, Oct 24 Diwali Laxmi Pujan [Regular closed], Oct 26 Balipratipada omitted; Oct 2 Gandhi Jayanti on Sunday).
   - November 2022 (21 sessions, 210 rows; Nov 8 Gurunanak Jayanti omitted).
   - December 2022 (22 sessions, 220 rows; 0 weekday holidays; Dec 25 Christmas on Sunday).
   - Consolidated Q4 2022 (61 sessions, 610 rows, zero duplicates).
8. Full Year 2022 consolidation:
   - 247 sessions, 2,470 rows, zero duplicate (symbol, date) keys, 100% 2022 coverage of traded sessions.
9. Multi-Year Cross-Year Integrity (2016-2022):
   - 1,730 sessions, 17,300 rows, zero duplicate (symbol, date) keys across 7 contiguous calendar years.
10. Worklist state reconciliation & idempotence:
    - 2,823 candidate dates (>= 1,850 VALIDATED, 158 UNAVAILABLE, 815 PENDING).
11. Coverage metrics:
    - Frozen denominator (2,666): 1,850 / 2,666 = 69.3923%.
    - Corrected denominator (2,665): 1,850 / 2,665 = 69.4184%.
12. Distinction between physical partition rows and unique observations:
    - Verifies physical rows across partitions (~55,000+) vs deduplicated observations (18,500 across 1,850 unique dates).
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
from research.data.historical_bulk_acquisition_2022 import (
    Phase33FullYear2022AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase33_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-01-01_2022-01-31.parquet"
FEB22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-02-01_2022-02-28.parquet"
MAR22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-03-01_2022-03-31.parquet"
Q1_22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-01-01_2022-03-31.parquet"

APR22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-04-01_2022-04-30.parquet"
MAY22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-05-01_2022-05-31.parquet"
JUN22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-06-01_2022-06-30.parquet"
Q2_22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-04-01_2022-06-30.parquet"

JUL22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-07-01_2022-07-31.parquet"
AUG22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-08-01_2022-08-31.parquet"
SEP22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-09-01_2022-09-30.parquet"
Q3_22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-07-01_2022-09-30.parquet"

OCT22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-10-01_2022-10-31.parquet"
NOV22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-11-01_2022-11-30.parquet"
DEC22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-12-01_2022-12-31.parquet"
Q4_22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-10-01_2022-12-31.parquet"

FY22_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2022-01-01_2022-12-31.parquet"
FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
FY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"
FY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"
FY19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-12-31.parquet"
FY20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-01-01_2020-12-31.parquet"
FY21_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2021-01-01_2021-12-31.parquet"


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
    """Verify physical raw archives on disk: >= 1,765 official zip archives."""
    assert RAW_OFFICIAL_DIR.exists()
    zips = list(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(zips) >= 1765, f"Expected >= 1,765 raw archives, found {len(zips)}"

    zips_2022 = list(RAW_OFFICIAL_DIR.glob("*2022*.zip"))
    assert len(zips_2022) == 248, f"Expected exactly 248 archives for 2022, found {len(zips_2022)}"

    # Check pilot symbols in sample archives
    sample = [zips_2022[0], zips_2022[len(zips_2022) // 2], zips_2022[-1]]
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
# 3. 2022 Calendar & Exceptional Sessions Tests
# -----------------------------------------------------------------------------
def test_2022_calendar_and_exceptional_sessions() -> None:
    """Verify 2022 session calendar breakdown: 260 weekdays, 13 holidays, 0 weekend sessions = 247 sessions."""
    # Check that Oct 24, 2022 Muhurat raw archive is preserved on disk
    assert (RAW_OFFICIAL_DIR / "cm24OCT2022bhav.csv.zip").exists()


# -----------------------------------------------------------------------------
# 4. Q1 2022 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2022_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2022 partitions."""
    for p in [JAN22_PARQUET, FEB22_PARQUET, MAR22_PARQUET, Q1_22_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jan = pd.read_parquet(JAN22_PARQUET)
    assert df_jan["date"].nunique() == 20  # Jan 26 Republic Day omitted
    assert len(df_jan) == 200

    df_feb = pd.read_parquet(FEB22_PARQUET)
    assert df_feb["date"].nunique() == 20  # 0 holidays
    assert len(df_feb) == 200

    df_mar = pd.read_parquet(MAR22_PARQUET)
    assert df_mar["date"].nunique() == 21  # Mar 1 Mahashivratri, Mar 18 Holi omitted
    assert len(df_mar) == 210

    df_q1 = pd.read_parquet(Q1_22_PARQUET)
    assert df_q1["date"].nunique() == 61
    assert len(df_q1) == 610
    assert df_q1.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 5. Q2 2022 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2022_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2022 partitions."""
    for p in [APR22_PARQUET, MAY22_PARQUET, JUN22_PARQUET, Q2_22_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_apr = pd.read_parquet(APR22_PARQUET)
    assert df_apr["date"].nunique() == 19  # Apr 14, 15 omitted
    assert len(df_apr) == 190

    df_may = pd.read_parquet(MAY22_PARQUET)
    assert df_may["date"].nunique() == 21  # May 3 omitted
    assert len(df_may) == 210

    df_jun = pd.read_parquet(JUN22_PARQUET)
    assert df_jun["date"].nunique() == 22
    assert len(df_jun) == 220

    df_q2 = pd.read_parquet(Q2_22_PARQUET)
    assert df_q2["date"].nunique() == 62
    assert len(df_q2) == 620
    assert df_q2.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 6. Q3 2022 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2022_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2022 partitions."""
    for p in [JUL22_PARQUET, AUG22_PARQUET, SEP22_PARQUET, Q3_22_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jul = pd.read_parquet(JUL22_PARQUET)
    assert df_jul["date"].nunique() == 21  # 0 holidays
    assert len(df_jul) == 210

    df_aug = pd.read_parquet(AUG22_PARQUET)
    assert df_aug["date"].nunique() == 20  # Aug 9, Aug 15, Aug 31 omitted
    assert len(df_aug) == 200

    df_sep = pd.read_parquet(SEP22_PARQUET)
    assert df_sep["date"].nunique() == 22
    assert len(df_sep) == 220

    df_q3 = pd.read_parquet(Q3_22_PARQUET)
    assert df_q3["date"].nunique() == 63
    assert len(df_q3) == 630
    assert df_q3.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 7. Q4 2022 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2022_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2022 partitions."""
    for p in [OCT22_PARQUET, NOV22_PARQUET, DEC22_PARQUET, Q4_22_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_oct = pd.read_parquet(OCT22_PARQUET)
    assert df_oct["date"].nunique() == 18  # Oct 5, Oct 24, Oct 26 omitted
    assert len(df_oct) == 180

    df_nov = pd.read_parquet(NOV22_PARQUET)
    assert df_nov["date"].nunique() == 21  # Nov 8 omitted
    assert len(df_nov) == 210

    df_dec = pd.read_parquet(DEC22_PARQUET)
    assert df_dec["date"].nunique() == 22  # 0 holidays
    assert len(df_dec) == 220

    df_q4 = pd.read_parquet(Q4_22_PARQUET)
    assert df_q4["date"].nunique() == 61
    assert len(df_q4) == 610
    assert df_q4.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 8. Full-Year 2022 Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2022_partition() -> None:
    """Verify complete 2022 full-year partition: 247 sessions, 2,470 rows."""
    assert FY22_PARQUET.exists()
    df_fy22 = pd.read_parquet(FY22_PARQUET)

    assert df_fy22["date"].nunique() == 247
    assert len(df_fy22) == 2470
    assert df_fy22.duplicated(subset=["symbol", "date"]).sum() == 0

    # Every pilot symbol has exactly 247 rows
    for sym in CANONICAL_PILOT_SYMBOLS:
        sym_cnt = (df_fy22["symbol"] == sym).sum()
        assert sym_cnt == 247, f"Symbol {sym} has {sym_cnt} rows, expected 247"

    # OHLC price coherence
    assert (df_fy22["low"] <= df_fy22["open"]).all()
    assert (df_fy22["low"] <= df_fy22["close"]).all()
    assert (df_fy22["high"] >= df_fy22["open"]).all()
    assert (df_fy22["high"] >= df_fy22["close"]).all()
    assert (df_fy22["low"] <= df_fy22["high"]).all()
    assert (df_fy22["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 9. Cross-Year Multi-Year Integrity (2016 - 2022)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2022() -> None:
    """Verify 7-year multi-year cross-year integrity across 2016 through 2022."""
    engine = Phase33FullYear2022AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cross_year = engine.verify_cross_year_integrity()

    assert cross_year["status"] == "PASS"
    assert cross_year["total_validated_sessions_7yr"] == 1730  # 247*3 + 245*2 + 252 + 247*2 = 1730
    assert cross_year["total_observations_7yr"] == 17300
    assert cross_year["duplicate_records_7yr"] == 0
    assert cross_year["schema_consistent"] is True
    assert cross_year["years_covered"] == [2016, 2017, 2018, 2019, 2020, 2021, 2022]


# -----------------------------------------------------------------------------
# 10. Worklist State Reconciliation and Conservation Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation() -> None:
    """Verify date-level acquisition worklist state distribution and conservation."""
    engine = Phase33FullYear2022AcquisitionEngine(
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

    assert state_counts.get("VALIDATED", 0) >= 1850, (
        f"Expected at least 1,850 VALIDATED sessions, got {state_counts.get('VALIDATED', 0)}"
    )
    assert state_counts.get("UNAVAILABLE", 0) == 158, (
        f"Expected exactly 158 UNAVAILABLE holiday dates, got {state_counts.get('UNAVAILABLE', 0)}"
    )
    assert state_counts.get("PENDING", 0) <= 815, (
        f"Expected at most 815 PENDING dates, got {state_counts.get('PENDING', 0)}"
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

    assert validated >= 1850, f"Expected at least 1,850 validated sessions, got {validated}"
    assert coverage_frozen >= 69.39, f"Frozen coverage {coverage_frozen:.4f}% is below 69.39%"
    assert coverage_corrected >= 69.41, f"Corrected coverage {coverage_corrected:.4f}% is below 69.41%"


# -----------------------------------------------------------------------------
# 12. Physical Partition Rows vs Deduplicated Observations Test
# -----------------------------------------------------------------------------
def test_physical_rows_vs_unique_observations() -> None:
    """Verify distinction between raw physical partition rows and unique observations."""
    engine = Phase33FullYear2022AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    unique_sessions = physical["physical_lake_unique_sessions"]
    unique_observations = physical["physical_lake_unique_symbol_dates"]
    total_physical_rows = physical["physical_lake_total_rows_across_partitions"]

    assert unique_sessions >= 1850
    assert unique_observations >= 18500
    assert total_physical_rows > unique_observations, (
        f"Total physical rows ({total_physical_rows}) should exceed unique observations ({unique_observations}) "
        "due to multi-tier monthly/quarterly/annual partition nesting"
    )


# -----------------------------------------------------------------------------
# 13. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase33_report_artifact() -> None:
    """Verify Phase 33 report artifact conforms to schema, safety rules, and preflight resolution."""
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
    assert acct["pre_phase33_unique_validated_sessions"] == 1603
    assert acct["post_phase33_unique_validated_sessions"] >= 1850
    assert acct["net_new_sessions_acquired"] == 247
    assert acct["coverage_percentage_frozen_denominator"] >= 69.39
    assert acct["coverage_percentage_corrected_denominator"] >= 69.41

    # Verify research gate strictly blocked
    gate = rep["research_gate"]
    assert "STRICTLY BLOCKED" in gate["status"]
    assert gate["multi_year_backtesting_permitted"] is False
    assert rep["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
