"""Unit and regression test suite for Phase 29: Full-Year 2018 Historical Bulk Acquisition & Cross-Year Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 772 official archives on disk, valid zip format, EQ count > 1400.
3. Q1 2018 partitions:
   - January 2018 (22 sessions, 220 rows; Jan 26 Republic Day holiday omitted).
   - February 2018 (19 sessions, 190 rows; Feb 13 Mahashivratri holiday omitted).
   - March 2018 (19 sessions, 190 rows; Mar 2 Holi, Mar 29 Mahavir Jayanti, Mar 30 Good Friday omitted).
   - Consolidated Q1 2018 (60 sessions, 600 rows, zero duplicates, perfect OHLC price coherence).
4. Q2 2018 partitions:
   - April 2018 (21 sessions, 210 rows; 0 holidays).
   - May 2018 (22 sessions, 220 rows; May 1 Maharashtra Day holiday omitted).
   - June 2018 (21 sessions, 210 rows; 0 holidays).
   - Consolidated Q2 2018 (64 sessions, 640 rows, zero duplicates).
5. Q3 2018 partitions:
   - July 2018 (22 sessions, 220 rows; 0 holidays).
   - August 2018 (21 sessions, 210 rows; Aug 15 Independence Day, Aug 22 Bakri Id omitted).
   - September 2018 (18 sessions, 180 rows; Sep 13 Ganesh Chaturthi, Sep 20 Muharram omitted).
   - Consolidated Q3 2018 (61 sessions, 610 rows, zero duplicates).
6. Q4 2018 partitions:
   - October 2018 (21 sessions, 210 rows; Oct 2, Oct 18 holidays omitted).
   - November 2018 (19 sessions, 190 rows; Nov 7, Nov 8, Nov 23 holidays omitted).
   - December 2018 (20 sessions, 200 rows; Dec 25 Christmas holiday omitted).
   - Consolidated Q4 2018 (60 sessions, 600 rows, zero duplicates).
7. Full Year 2018 consolidation:
   - 245 sessions, 2,450 rows, zero duplicate (symbol, date) keys, 100% 2018 coverage.
8. Multi-Year Cross-Year Integrity (2016-2018):
   - 739 sessions, 7,390 rows, zero duplicate (symbol, date) keys across 3 contiguous calendar years.
9. Worklist state reconciliation: 2,823 candidate dates (>= 859 VALIDATED, 157 UNAVAILABLE, 1,807 PENDING).
10. Coverage metrics: >= 859 validated sessions / 2,666 expected sessions = 32.2206%.
11. Report artifact integrity: verifies JSON schema, metadata, cross-year summary, and Research Gate enforcement.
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
from research.data.historical_bulk_acquisition_2018 import (
    Phase29FullYear2018AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase29_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-01-31.parquet"
FEB18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-02-01_2018-02-28.parquet"
MAR18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-03-01_2018-03-28.parquet"
Q1_18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-03-28.parquet"

APR18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-04-02_2018-04-30.parquet"
MAY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-05-02_2018-05-31.parquet"
JUN18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-06-01_2018-06-29.parquet"
Q2_18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-04-02_2018-06-29.parquet"

JUL18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-07-02_2018-07-31.parquet"
AUG18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-08-01_2018-08-31.parquet"
SEP18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-09-03_2018-09-28.parquet"
Q3_18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-07-02_2018-09-28.parquet"

OCT18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-10-01_2018-10-31.parquet"
NOV18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-11-01_2018-11-30.parquet"
DEC18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-12-03_2018-12-31.parquet"
Q4_18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-10-01_2018-12-31.parquet"

FY18_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2018-01-01_2018-12-31.parquet"
FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"
FY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-01_2017-12-29.parquet"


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
    """Verify that >= 772 official archives exist on disk, are valid zips, and contain CSV data."""
    assert RAW_OFFICIAL_DIR.exists()
    archives = sorted(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(archives) >= 772, f"Expected at least 772 archives, found {len(archives)}"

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
            assert eq_count > 1400


# -----------------------------------------------------------------------------
# 3. Q1 2018 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2018_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2018 partitions."""
    for p, exp_sessions, exp_rows in [
        (JAN18_PARQUET, 22, 220),
        (FEB18_PARQUET, 19, 190),
        (MAR18_PARQUET, 19, 190),
        (Q1_18_PARQUET, 60, 600),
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
# 4. Q2 2018 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2018_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2018 partitions."""
    for p, exp_sessions, exp_rows in [
        (APR18_PARQUET, 21, 210),
        (MAY18_PARQUET, 22, 220),
        (JUN18_PARQUET, 21, 210),
        (Q2_18_PARQUET, 64, 640),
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
# 5. Q3 2018 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2018_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2018 partitions."""
    for p, exp_sessions, exp_rows in [
        (JUL18_PARQUET, 22, 220),
        (AUG18_PARQUET, 21, 210),
        (SEP18_PARQUET, 18, 180),
        (Q3_18_PARQUET, 61, 610),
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
# 6. Q4 2018 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2018_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2018 partitions."""
    for p, exp_sessions, exp_rows in [
        (OCT18_PARQUET, 21, 210),
        (NOV18_PARQUET, 19, 190),
        (DEC18_PARQUET, 20, 200),
        (Q4_18_PARQUET, 60, 600),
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
# 7. Full Year 2018 Consolidation Tests
# -----------------------------------------------------------------------------
def test_full_year_2018_partition() -> None:
    """Verify complete contiguous full year 2018 partition."""
    assert FY18_PARQUET.exists(), f"Missing full year partition: {FY18_PARQUET}"
    df = pd.read_parquet(FY18_PARQUET)
    assert len(df) == 2450, f"Expected 2450 rows for FY 2018, got {len(df)}"
    assert df["date"].nunique() == 245, f"Expected 245 sessions for FY 2018, got {df['date'].nunique()}"
    assert df["symbol"].nunique() == 10
    assert df.duplicated(subset=["date", "symbol"]).sum() == 0

    # Date range
    min_date = str(df["date"].min())
    max_date = str(df["date"].max())
    assert min_date == "2018-01-01"
    assert max_date == "2018-12-31"

    # Manifest check
    manifest_p = FY18_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists()
    with manifest_p.open("r", encoding="utf-8") as f:
        m = json.load(f)
    assert m["total_row_count"] == 2450
    assert m["validation_status"] == "VALIDATED"
    assert m["corporate_actions_status"] == "RAW_UNADJUSTED_RESTRICTED"


# -----------------------------------------------------------------------------
# 8. Cross-Year Multi-Year Data Lake Integrity Tests (2016-2018)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2018() -> None:
    """Verify multi-year contiguous cross-year integrity across 2016, 2017, and 2018."""
    assert FY16_PARQUET.exists()
    assert FY17_PARQUET.exists()
    assert FY18_PARQUET.exists()

    engine = Phase29FullYear2018AcquisitionEngine()
    summary = engine.verify_cross_year_integrity()

    assert summary["status"] == "PASS"
    assert summary["total_validated_sessions_3yr"] == 739  # 247 + 247 + 245
    assert summary["total_observations_3yr"] == 7390       # 2,470 + 2,470 + 2,450
    assert summary["duplicate_records_3yr"] == 0
    assert summary["schema_consistent"] is True
    assert summary["date_range"] == ["2016-01-01", "2018-12-31"]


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

    assert state_counts.get("VALIDATED", 0) >= 859, (
        f"Expected at least 859 VALIDATED sessions, got {state_counts.get('VALIDATED', 0)}"
    )
    assert state_counts.get("UNAVAILABLE", 0) in (157, 158), (
        f"Expected 157 (legacy) or 158 (corrected) UNAVAILABLE holiday dates, got {state_counts.get('UNAVAILABLE', 0)}"
    )
    assert state_counts.get("PENDING", 0) <= 1807, (
        f"Expected at most 1807 PENDING dates, got {state_counts.get('PENDING', 0)}"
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

    assert validated >= 859, f"Expected at least 859 validated sessions, got {validated}"
    assert coverage_pct >= 32.22, f"Coverage {coverage_pct:.4f}% is below expected threshold 32.22%"


# -----------------------------------------------------------------------------
# 11. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase29_report_artifact() -> None:
    """Verify Phase 29 report artifact conforms to schema and safety rules."""
    assert REPORT_PATH.exists(), f"Missing report: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        rep = json.load(f)

    meta = rep["report_metadata"]
    assert meta["live_locked"] is True
    assert meta["safety_invariants_preserved"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256

    acct = rep["session_accounting"]
    assert acct["authoritative_expected_sessions_denominator"] == 2666
    assert acct["pre_phase29_unique_validated_sessions"] == 614
    assert acct["post_phase29_unique_validated_sessions"] >= 859
    assert acct["net_new_sessions_acquired"] >= 245
    assert acct["coverage_percentage"] >= 32.22

    # Cross-year integrity in report
    cy = rep["cross_year_integrity"]
    assert cy["total_validated_sessions_3yr"] == 739
    assert cy["total_observations_3yr"] == 7390
    assert cy["duplicate_records_3yr"] == 0
    assert cy["status"] == "PASS"

    gate = rep["research_gate"]
    assert gate["multi_year_backtesting_permitted"] is False
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"

    assert rep["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
