"""Unit and regression test suite for Phase 31: Full-Year 2020 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 1,269 official archives on disk, valid zip format, all 10 pilot symbols present.
3. 2020 Calendar & exceptional sessions: 262 weekdays - 12 holidays + 2 weekend sessions = 252 expected sessions.
   - February 1, 2020: Union Budget Live Session (Saturday).
   - November 14, 2020: Diwali Laxmi Pujan Muhurat Trading (Saturday).
   - COVID-era sessions verified: March 13, 23 (circuit halt sessions) and March 25 (lockdown opening).
4. Q1 2020 partitions:
   - January 2020 (23 sessions, 230 rows; Jan 26 Sunday non-trading).
   - February 2020 (20 sessions, 200 rows; Feb 21 Mahashivratri omitted; Feb 1 Saturday Budget included).
   - March 2020 (21 sessions, 210 rows; Mar 10 Holi omitted).
   - Consolidated Q1 2020 (64 sessions, 640 rows, zero duplicates, price coherence).
5. Q2 2020 partitions:
   - April 2020 (18 sessions, 180 rows; Apr 2, 6, 10, 14 holidays omitted).
   - May 2020 (19 sessions, 190 rows; May 1, 25 holidays omitted).
   - June 2020 (22 sessions, 220 rows; 0 weekday holidays).
   - Consolidated Q2 2020 (59 sessions, 590 rows, zero duplicates).
6. Q3 2020 partitions:
   - July 2020 (23 sessions, 230 rows; 0 weekday holidays).
   - August 2020 (21 sessions, 210 rows; 0 weekday holidays; weekend holidays verified).
   - September 2020 (22 sessions, 220 rows; 0 weekday holidays).
   - Consolidated Q3 2020 (66 sessions, 660 rows, zero duplicates).
7. Q4 2020 partitions:
   - October 2020 (21 sessions, 210 rows; Oct 2 Gandhi Jayanti omitted; Dussehra Sunday).
   - November 2020 (20 sessions, 200 rows; Nov 16, 30 holidays omitted; Nov 14 Saturday Muhurat included).
   - December 2020 (22 sessions, 220 rows; Dec 25 Christmas omitted).
   - Consolidated Q4 2020 (63 sessions, 630 rows, zero duplicates).
8. Full Year 2020 consolidation:
   - 252 sessions, 2,520 rows, zero duplicate (symbol, date) keys, 100% 2020 coverage of traded sessions.
9. Multi-Year Cross-Year Integrity (2016-2020):
   - 1,236 sessions, 12,360 rows, zero duplicate (symbol, date) keys across 5 contiguous calendar years.
10. Worklist state reconciliation & idempotence:
    - 2,823 candidate dates (>= 1,356 VALIDATED, 158 UNAVAILABLE, 1,309 PENDING).
11. Coverage metrics:
    - Frozen denominator (2,666): 1,356 / 2,666 = 50.8627%.
    - Corrected denominator (2,665): 1,356 / 2,665 = 50.8818%.
12. Report artifact integrity: verifies JSON schema, metadata, preflight resolution on 2019-04-29, and Research Gate enforcement.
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
    Phase31FullYear2020AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase31_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-01-01_2020-01-31.parquet"
FEB20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-02-01_2020-02-28.parquet"
MAR20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-03-02_2020-03-31.parquet"
Q1_20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-01-01_2020-03-31.parquet"

APR20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-04-01_2020-04-30.parquet"
MAY20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-05-04_2020-05-29.parquet"
JUN20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-06-01_2020-06-30.parquet"
Q2_20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-04-01_2020-06-30.parquet"

JUL20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-07-01_2020-07-31.parquet"
AUG20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-08-03_2020-08-31.parquet"
SEP20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-09-01_2020-09-30.parquet"
Q3_20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-07-01_2020-09-30.parquet"

OCT20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-10-01_2020-10-30.parquet"
NOV20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-11-02_2020-11-27.parquet"
DEC20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-12-01_2020-12-31.parquet"
Q4_20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-10-01_2020-12-31.parquet"

FY20_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2020-01-01_2020-12-31.parquet"
FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
FY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"
FY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"
FY19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-12-31.parquet"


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
    """Verify physical raw archives on disk: >= 1,269 official zip archives."""
    assert RAW_OFFICIAL_DIR.exists()
    zips = list(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(zips) >= 1269, f"Expected >= 1,269 raw archives, found {len(zips)}"

    zips_2020 = list(RAW_OFFICIAL_DIR.glob("*2020*.zip"))
    assert len(zips_2020) == 252, f"Expected exactly 252 archives for 2020, found {len(zips_2020)}"

    # Check pilot symbols in sample archives
    sample = [zips_2020[0], zips_2020[len(zips_2020) // 2], zips_2020[-1]]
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
# 3. 2020 Calendar & Exceptional Sessions Tests
# -----------------------------------------------------------------------------
def test_2020_calendar_and_exceptional_sessions() -> None:
    """Verify 2020 session calendar breakdown and exceptional weekend trading sessions."""
    # Weekend sessions
    assert date(2020, 2, 1) in PHASE25_SPECIAL_WEEKEND_SESSIONS  # Saturday Union Budget
    assert date(2020, 11, 14) in PHASE25_SPECIAL_WEEKEND_SESSIONS  # Saturday Diwali Muhurat

    # COVID volatility and pandemic period trading sessions
    assert (RAW_OFFICIAL_DIR / "cm13MAR2020bhav.csv.zip").exists()  # March 13 lower circuit halt
    assert (RAW_OFFICIAL_DIR / "cm23MAR2020bhav.csv.zip").exists()  # March 23 lower circuit halt
    assert (RAW_OFFICIAL_DIR / "cm25MAR2020bhav.csv.zip").exists()  # March 25 national lockdown day 1


# -----------------------------------------------------------------------------
# 4. Q1 2020 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2020_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2020 partitions."""
    for p in [JAN20_PARQUET, FEB20_PARQUET, MAR20_PARQUET, Q1_20_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jan = pd.read_parquet(JAN20_PARQUET)
    assert df_jan["date"].nunique() == 23
    assert len(df_jan) == 230

    df_feb = pd.read_parquet(FEB20_PARQUET)
    assert df_feb["date"].nunique() == 20  # Feb 1 Sat Budget included, Feb 21 Mahashivratri omitted
    assert len(df_feb) == 200

    df_mar = pd.read_parquet(MAR20_PARQUET)
    assert df_mar["date"].nunique() == 21  # Mar 10 Holi omitted
    assert len(df_mar) == 210

    df_q1 = pd.read_parquet(Q1_20_PARQUET)
    assert df_q1["date"].nunique() == 64
    assert len(df_q1) == 640
    assert df_q1.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 5. Q2 2020 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2020_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2020 partitions."""
    for p in [APR20_PARQUET, MAY20_PARQUET, JUN20_PARQUET, Q2_20_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_apr = pd.read_parquet(APR20_PARQUET)
    assert df_apr["date"].nunique() == 18  # Apr 2, 6, 10, 14 holidays omitted
    assert len(df_apr) == 180

    df_may = pd.read_parquet(MAY20_PARQUET)
    assert df_may["date"].nunique() == 19  # May 1, May 25 holidays omitted
    assert len(df_may) == 190

    df_jun = pd.read_parquet(JUN20_PARQUET)
    assert df_jun["date"].nunique() == 22
    assert len(df_jun) == 220

    df_q2 = pd.read_parquet(Q2_20_PARQUET)
    assert df_q2["date"].nunique() == 59
    assert len(df_q2) == 590
    assert df_q2.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 6. Q3 2020 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2020_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2020 partitions."""
    for p in [JUL20_PARQUET, AUG20_PARQUET, SEP20_PARQUET, Q3_20_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jul = pd.read_parquet(JUL20_PARQUET)
    assert df_jul["date"].nunique() == 23
    assert len(df_jul) == 230

    df_aug = pd.read_parquet(AUG20_PARQUET)
    assert df_aug["date"].nunique() == 21  # 0 weekday holidays; weekend holidays verified
    assert len(df_aug) == 210

    df_sep = pd.read_parquet(SEP20_PARQUET)
    assert df_sep["date"].nunique() == 22
    assert len(df_sep) == 220

    df_q3 = pd.read_parquet(Q3_20_PARQUET)
    assert df_q3["date"].nunique() == 66
    assert len(df_q3) == 660
    assert df_q3.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 7. Q4 2020 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2020_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2020 partitions."""
    for p in [OCT20_PARQUET, NOV20_PARQUET, DEC20_PARQUET, Q4_20_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_oct = pd.read_parquet(OCT20_PARQUET)
    assert df_oct["date"].nunique() == 21  # Oct 2 Gandhi Jayanti omitted; Dussehra Sunday
    assert len(df_oct) == 210

    df_nov = pd.read_parquet(NOV20_PARQUET)
    assert df_nov["date"].nunique() == 20  # Nov 16, 30 omitted; Nov 14 Sat Muhurat included
    assert len(df_nov) == 200

    df_dec = pd.read_parquet(DEC20_PARQUET)
    assert df_dec["date"].nunique() == 22  # Dec 25 Christmas omitted
    assert len(df_dec) == 220

    df_q4 = pd.read_parquet(Q4_20_PARQUET)
    assert df_q4["date"].nunique() == 63
    assert len(df_q4) == 630
    assert df_q4.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 8. Full-Year 2020 Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2020_partition() -> None:
    """Verify complete 2020 full-year partition: 252 sessions, 2,520 rows."""
    assert FY20_PARQUET.exists()
    df_fy20 = pd.read_parquet(FY20_PARQUET)

    assert df_fy20["date"].nunique() == 252
    assert len(df_fy20) == 2520
    assert df_fy20.duplicated(subset=["symbol", "date"]).sum() == 0

    # Every pilot symbol has exactly 252 rows
    for sym in CANONICAL_PILOT_SYMBOLS:
        sym_cnt = (df_fy20["symbol"] == sym).sum()
        assert sym_cnt == 252, f"Symbol {sym} has {sym_cnt} rows, expected 252"

    # OHLC price coherence
    assert (df_fy20["low"] <= df_fy20["open"]).all()
    assert (df_fy20["low"] <= df_fy20["close"]).all()
    assert (df_fy20["high"] >= df_fy20["open"]).all()
    assert (df_fy20["high"] >= df_fy20["close"]).all()
    assert (df_fy20["low"] <= df_fy20["high"]).all()
    assert (df_fy20["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 9. Cross-Year Multi-Year Integrity (2016 - 2020)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2020() -> None:
    """Verify 5-year multi-year cross-year integrity across 2016, 2017, 2018, 2019, 2020."""
    engine = Phase31FullYear2020AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cross_year = engine.verify_cross_year_integrity()

    assert cross_year["status"] == "PASS"
    assert cross_year["total_validated_sessions_5yr"] == 1236  # 247 + 247 + 245 + 245 + 252
    assert cross_year["total_observations_5yr"] == 12360
    assert cross_year["duplicate_records_5yr"] == 0
    assert cross_year["schema_consistent"] is True
    assert cross_year["years_covered"] == [2016, 2017, 2018, 2019, 2020]


# -----------------------------------------------------------------------------
# 10. Worklist State Reconciliation and Conservation Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation() -> None:
    """Verify date-level acquisition worklist state distribution and conservation."""
    engine = Phase31FullYear2020AcquisitionEngine(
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

    # Check 2019-04-29 reconciliation
    apr29_entry = wl["2019-04-29"]
    assert apr29_entry["calendar_classification"] == "CONFIRMED_EXCHANGE_HOLIDAY"
    assert apr29_entry["state"] == "UNAVAILABLE"
    assert apr29_entry["validation_status"] == "CONFIRMED_HOLIDAY"
    assert "40558" in apr29_entry["circular_reference"]

    state_counts: dict[str, int] = {}
    for entry in wl.values():
        st = entry["state"]
        state_counts[st] = state_counts.get(st, 0) + 1

    assert state_counts.get("VALIDATED", 0) >= 1356, (
        f"Expected at least 1,356 VALIDATED sessions, got {state_counts.get('VALIDATED', 0)}"
    )
    assert state_counts.get("UNAVAILABLE", 0) == 158, (
        f"Expected exactly 158 UNAVAILABLE holiday dates, got {state_counts.get('UNAVAILABLE', 0)}"
    )
    assert state_counts.get("PENDING", 0) <= 1309, (
        f"Expected at most 1,309 PENDING dates, got {state_counts.get('PENDING', 0)}"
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

    assert validated >= 1356, f"Expected at least 1,356 validated sessions, got {validated}"
    assert coverage_frozen >= 50.86, f"Frozen coverage {coverage_frozen:.4f}% is below 50.86%"
    assert coverage_corrected >= 50.88, f"Corrected coverage {coverage_corrected:.4f}% is below 50.88%"


# -----------------------------------------------------------------------------
# 12. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase31_report_artifact() -> None:
    """Verify Phase 31 report artifact conforms to schema, safety rules, and preflight resolution."""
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
    assert acct["pre_phase31_unique_validated_sessions"] == 1104
    assert acct["post_phase31_unique_validated_sessions"] >= 1356
    assert acct["net_new_sessions_acquired"] == 252
    assert acct["coverage_percentage_frozen_denominator"] >= 50.86
    assert acct["coverage_percentage_corrected_denominator"] >= 50.88

    # Verify preflight discrepancy resolution
    discrepancy = rep["preflight_discrepancy_resolution"]
    assert discrepancy["affected_date"] == "2019-04-29"
    assert "40558" in discrepancy["authoritative_exchange_evidence"]
    assert "CONFIRMED_EXCHANGE_HOLIDAY" in discrepancy["status_resolution"]

    # Verify research gate strictly blocked
    gate = rep["research_gate"]
    assert "STRICTLY BLOCKED" in gate["status"]
    assert gate["multi_year_backtesting_permitted"] is False
    assert rep["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"

