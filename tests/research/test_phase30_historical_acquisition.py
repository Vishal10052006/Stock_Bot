"""Unit and regression test suite for Phase 30: Full-Year 2019 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 1,017 official archives on disk, valid zip format, EQ count > 1300.
3. Q1 2019 partitions:
   - January 2019 (23 sessions, 230 rows; Jan 26 Saturday holiday non-trading).
   - February 2019 (20 sessions, 200 rows; 0 weekday holidays observed).
   - March 2019 (19 sessions, 190 rows; Mar 4 Mahashivratri, Mar 21 Holi omitted).
   - Consolidated Q1 2019 (62 sessions, 620 rows, zero duplicates, perfect OHLC price coherence).
4. Q2 2019 partitions:
   - April 2019 (19 sessions, 190 rows; Apr 17 Mahavir Jayanti, Apr 19 Good Friday, Apr 29 Lok Sabha Elections omitted).
   - May 2019 (22 sessions, 220 rows; May 1 Maharashtra Day holiday omitted).
   - June 2019 (19 sessions, 190 rows; Jun 5 Id-Ul-Fitr holiday omitted).
   - Consolidated Q2 2019 (60 sessions, 600 rows, zero duplicates).
5. Q3 2019 partitions:
   - July 2019 (23 sessions, 230 rows; 0 holidays).
   - August 2019 (20 sessions, 200 rows; Aug 12 Bakri Id, Aug 15 Independence Day omitted).
   - September 2019 (19 sessions, 190 rows; Sep 2 Ganesh Chaturthi, Sep 10 Muharram omitted).
   - Consolidated Q3 2019 (62 sessions, 620 rows, zero duplicates).
6. Q4 2019 partitions:
   - October 2019 (20 sessions, 200 rows; Oct 2, Oct 8, Oct 21, Oct 28 holidays omitted; includes Oct 27 Sunday Muhurat).
   - November 2019 (20 sessions, 200 rows; Nov 12 Gurunanak Jayanti omitted).
   - December 2019 (21 sessions, 210 rows; Dec 25 Christmas holiday omitted).
   - Consolidated Q4 2019 (61 sessions, 610 rows, zero duplicates).
7. Full Year 2019 consolidation:
   - 245 sessions, 2,450 rows, zero duplicate (symbol, date) keys, 100% 2019 coverage of traded sessions.
8. Multi-Year Cross-Year Integrity (2016-2019):
   - 984 sessions, 9,840 rows, zero duplicate (symbol, date) keys across 4 contiguous calendar years.
9. Worklist state reconciliation: 2,823 candidate dates (>= 1,104 VALIDATED, 157 UNAVAILABLE, 1,562 PENDING).
10. Coverage metrics: >= 1,104 validated sessions / 2,666 expected sessions = 41.41%.
11. Report artifact integrity: verifies JSON schema, metadata, preflight discrepancy on 2019-04-29, and Research Gate enforcement.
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
from research.data.historical_bulk_acquisition_2019 import (
    Phase30FullYear2019AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase30_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-01-31.parquet"
FEB19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-02-01_2019-02-28.parquet"
MAR19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-03-01_2019-03-29.parquet"
Q1_19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-03-29.parquet"

APR19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-04-01_2019-04-30.parquet"
MAY19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-05-02_2019-05-31.parquet"
JUN19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-06-03_2019-06-28.parquet"
Q2_19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-04-01_2019-06-28.parquet"

JUL19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-07-01_2019-07-31.parquet"
AUG19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-08-01_2019-08-30.parquet"
SEP19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-09-03_2019-09-30.parquet"
Q3_19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-07-01_2019-09-30.parquet"

OCT19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-10-01_2019-10-31.parquet"
NOV19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-11-01_2019-11-29.parquet"
DEC19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-12-02_2019-12-31.parquet"
Q4_19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-10-01_2019-12-31.parquet"

FY19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2019-01-01_2019-12-31.parquet"
FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
FY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"
FY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"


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
    assert actual_hash == PHASE9_EXPECTED_SHA256, f"Production model SHA-256 mismatch: {actual_hash}"
    assert MEMORY_PATH.exists(), "Long-term memory must exist"


# -----------------------------------------------------------------------------
# 2. Raw Official Archives Inventory Tests
# -----------------------------------------------------------------------------
def test_raw_archives_inventory() -> None:
    """Verify that >= 1,017 official archives exist on disk, are valid zips, and contain CSV data."""
    assert RAW_OFFICIAL_DIR.exists()
    archives = sorted(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(archives) >= 1017, f"Expected at least 1,017 archives, found {len(archives)}"

    # Check sample archive structure
    sample = archives[0]
    with zipfile.ZipFile(sample) as z:
        csv_files = [n for n in z.namelist() if n.lower().endswith(".csv")]
        assert len(csv_files) >= 1
        with z.open(csv_files[0]) as f:
            df = pd.read_csv(f)
            col = "SERIES" if "SERIES" in df.columns else "SctySrs"
            assert col in df.columns
            eq_count = (df[col].astype(str).str.strip() == "EQ").sum()
            assert eq_count > 1300


# -----------------------------------------------------------------------------
# 3. Q1 2019 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2019_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2019 partitions."""
    for p, exp_sessions, exp_rows in [
        (JAN19_PARQUET, 23, 230),
        (FEB19_PARQUET, 20, 200),
        (MAR19_PARQUET, 19, 190),
        (Q1_19_PARQUET, 62, 620),
    ]:
        assert p.exists(), f"Missing partition: {p}"
        df = pd.read_parquet(p)
        assert len(df) == exp_rows
        assert df["date"].nunique() == exp_sessions
        assert df["symbol"].nunique() == 10
        assert df.duplicated(subset=["date", "symbol"]).sum() == 0
        # OHLC coherence
        assert (df["high"] >= df["low"]).all()
        assert (df["high"] >= df["open"]).all()
        assert (df["high"] >= df["close"]).all()
        assert (df["low"] <= df["open"]).all()
        assert (df["low"] <= df["close"]).all()
        assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 4. Q2 2019 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2019_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2019 partitions."""
    for p, exp_sessions, exp_rows in [
        (APR19_PARQUET, 19, 190),
        (MAY19_PARQUET, 22, 220),
        (JUN19_PARQUET, 19, 190),
        (Q2_19_PARQUET, 60, 600),
    ]:
        assert p.exists(), f"Missing partition: {p}"
        df = pd.read_parquet(p)
        assert len(df) == exp_rows
        assert df["date"].nunique() == exp_sessions
        assert df["symbol"].nunique() == 10
        assert df.duplicated(subset=["date", "symbol"]).sum() == 0
        assert (df["high"] >= df["low"]).all()
        assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 5. Q3 2019 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2019_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2019 partitions."""
    for p, exp_sessions, exp_rows in [
        (JUL19_PARQUET, 23, 230),
        (AUG19_PARQUET, 20, 200),
        (SEP19_PARQUET, 19, 190),
        (Q3_19_PARQUET, 62, 620),
    ]:
        assert p.exists(), f"Missing partition: {p}"
        df = pd.read_parquet(p)
        assert len(df) == exp_rows
        assert df["date"].nunique() == exp_sessions
        assert df["symbol"].nunique() == 10
        assert df.duplicated(subset=["date", "symbol"]).sum() == 0
        assert (df["high"] >= df["low"]).all()
        assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 6. Q4 2019 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2019_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2019 partitions."""
    for p, exp_sessions, exp_rows in [
        (OCT19_PARQUET, 20, 200),
        (NOV19_PARQUET, 20, 200),
        (DEC19_PARQUET, 21, 210),
        (Q4_19_PARQUET, 61, 610),
    ]:
        assert p.exists(), f"Missing partition: {p}"
        df = pd.read_parquet(p)
        assert len(df) == exp_rows
        assert df["date"].nunique() == exp_sessions
        assert df["symbol"].nunique() == 10
        assert df.duplicated(subset=["date", "symbol"]).sum() == 0
        assert (df["high"] >= df["low"]).all()
        assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 7. Full Year 2019 Consolidation Tests
# -----------------------------------------------------------------------------
def test_full_year_2019_partition() -> None:
    """Verify complete contiguous full year 2019 partition."""
    assert FY19_PARQUET.exists(), f"Missing full year partition: {FY19_PARQUET}"
    df = pd.read_parquet(FY19_PARQUET)
    assert len(df) == 2450, f"Expected 2450 rows for FY 2019, got {len(df)}"
    assert df["date"].nunique() == 245, f"Expected 245 sessions for FY 2019, got {df['date'].nunique()}"
    assert df["symbol"].nunique() == 10
    assert df.duplicated(subset=["date", "symbol"]).sum() == 0

    # Date range
    min_date = str(df["date"].min())
    max_date = str(df["date"].max())
    assert min_date == "2019-01-01"
    assert max_date == "2019-12-31"

    # Manifest check
    manifest_p = FY19_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists()
    with manifest_p.open("r", encoding="utf-8") as f:
        m = json.load(f)
    assert m["total_row_count"] == 2450
    assert m["validation_status"] == "VALIDATED"
    assert m["corporate_actions_status"] == "RAW_UNADJUSTED_RESTRICTED"


# -----------------------------------------------------------------------------
# 8. Cross-Year Multi-Year Data Lake Integrity Tests (2016-2019)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2019() -> None:
    """Verify multi-year contiguous cross-year integrity across 2016, 2017, 2018, and 2019."""
    assert FY16_PARQUET.exists()
    assert FY17_PARQUET.exists()
    assert FY18_PARQUET.exists()
    assert FY19_PARQUET.exists()

    engine = Phase30FullYear2019AcquisitionEngine()
    summary = engine.verify_cross_year_integrity()

    assert summary["status"] == "PASS"
    assert summary["total_validated_sessions_4yr"] == 984  # 247 + 247 + 245 + 245
    assert summary["total_observations_4yr"] == 9840       # 2,470 + 2,470 + 2,450 + 2,450
    assert summary["duplicate_records_4yr"] == 0
    assert summary["schema_consistent"] is True
    assert summary["date_range"] == ["2016-01-01", "2019-12-31"]


# -----------------------------------------------------------------------------
# 9. Worklist State Reconciliation Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation() -> None:
    """Verify acquisition_worklist.json accounting and idempotent state transitions."""
    assert WORKLIST_PATH.exists()
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    assert len(wl) == 2823, f"Expected 2823 candidate dates, got {len(wl)}"

    state_counts: dict[str, int] = {}
    for entry in wl.values():
        st = entry["state"]
        state_counts[st] = state_counts.get(st, 0) + 1

    assert state_counts.get("VALIDATED", 0) >= 1104, (
        f"Expected at least 1,104 VALIDATED sessions, got {state_counts.get('VALIDATED', 0)}"
    )
    assert state_counts.get("UNAVAILABLE", 0) in (157, 158), (
        f"Expected 157 (legacy) or 158 (corrected) UNAVAILABLE holiday dates, got {state_counts.get('UNAVAILABLE', 0)}"
    )
    assert state_counts.get("PENDING", 0) <= 1562, (
        f"Expected at most 1562 PENDING dates, got {state_counts.get('PENDING', 0)}"
    )
    assert sum(state_counts.values()) == 2823


# -----------------------------------------------------------------------------
# 10. Overall Historical Coverage Metrics
# -----------------------------------------------------------------------------
def test_overall_coverage_metrics() -> None:
    """Verify cumulative coverage against the Phase 25 denominator of 2,666 sessions."""
    assert WORKLIST_PATH.exists()
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    validated = sum(1 for e in wl.values() if e["state"] == "VALIDATED")
    denominator = 2666
    coverage_pct = (validated / denominator) * 100.0

    assert validated >= 1104, f"Expected at least 1,104 validated sessions, got {validated}"
    assert coverage_pct >= 41.41, f"Coverage {coverage_pct:.4f}% is below expected threshold 41.41%"


# -----------------------------------------------------------------------------
# 11. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase30_report_artifact() -> None:
    """Verify Phase 30 report artifact conforms to schema and safety rules."""
    assert REPORT_PATH.exists(), f"Missing report: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        rep = json.load(f)

    meta = rep["report_metadata"]
    assert meta["live_locked"] is True
    assert meta["safety_invariants_preserved"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256

    acct = rep["session_accounting"]
    assert acct["authoritative_expected_sessions_denominator"] == 2666
    assert acct["pre_phase30_unique_validated_sessions"] == 859
    assert acct["post_phase30_unique_validated_sessions"] >= 1104
    assert acct["net_new_sessions_acquired"] >= 245
    assert acct["coverage_percentage"] >= 41.41

    # Preflight discrepancy audit in report
    disc = rep["preflight_discrepancy_audit"]
    assert disc["discrepancy_detected"] is True
    assert disc["affected_date"] == "2019-04-29"

    # Cross-year integrity in report
    cy = rep["cross_year_integrity"]
    assert cy["total_validated_sessions_4yr"] == 984
    assert cy["total_observations_4yr"] == 9840
    assert cy["duplicate_records_4yr"] == 0
    assert cy["status"] == "PASS"

    gate = rep["research_gate"]
    assert gate["multi_year_backtesting_permitted"] is False
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"

    assert rep["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
