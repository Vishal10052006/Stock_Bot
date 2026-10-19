"""Unit and regression test suite for Phase 28: Full-Year 2017 Historical Bulk Acquisition & Data Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 527 official archives on disk, valid zip format, EQ count > 1400.
3. Q1 2017 partitions:
   - January 2017 (21 sessions, 210 rows; Jan 26 Republic Day holiday omitted).
   - February 2017 (19 sessions, 190 rows; Feb 24 Mahashivratri holiday omitted).
   - March 2017 (22 sessions, 220 rows; Mar 13 Holi holiday omitted).
   - Consolidated Q1 2017 (62 sessions, 620 rows, zero duplicates, perfect OHLC price coherence).
4. Q2 2017 partitions:
   - April 2017 (18 sessions, 180 rows; Apr 4 Ram Navami and Apr 14 Good Friday/Ambedkar Jayanti omitted).
   - May 2017 (22 sessions, 220 rows; May 1 Maharashtra Day holiday omitted).
   - June 2017 (21 sessions, 210 rows; Jun 26 Id-Ul-Fitr holiday omitted).
   - Consolidated Q2 2017 (61 sessions, 610 rows, zero duplicates).
5. Q3 2017 partitions:
   - July 2017 (21 sessions, 210 rows; 0 holidays).
   - August 2017 (21 sessions, 210 rows; Aug 15 Independence Day and Aug 25 Ganesh Chaturthi omitted).
   - September 2017 (21 sessions, 210 rows; 0 weekday holidays).
   - Consolidated Q3 2017 (63 sessions, 630 rows, zero duplicates).
6. Q4 2017 partitions:
   - October 2017 (19 sessions, 190 rows; Oct 2, Oct 19, Oct 20 holidays omitted).
   - November 2017 (22 sessions, 220 rows; 0 holidays).
   - December 2017 (20 sessions, 200 rows; Dec 25 Christmas holiday omitted).
   - Consolidated Q4 2017 (61 sessions, 610 rows, zero duplicates).
7. Full Year 2017 consolidation:
   - 247 sessions, 2,470 rows, zero duplicate (symbol, date) keys, 100% 2017 coverage.
8. Worklist state reconciliation: 2,823 candidate dates (>= 614 VALIDATED, 157 UNAVAILABLE).
9. Coverage metrics: >= 614 validated sessions / 2,666 expected sessions = 23.0308%.
10. Report artifact integrity: verifies JSON schema, metadata, and Research Gate enforcement.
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
from research.data.historical_bulk_acquisition_2017 import (
    Phase28FullYear2017AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase28_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-02_2017-01-31.parquet"
FEB17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-02-01_2017-02-28.parquet"
MAR17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-03-01_2017-03-31.parquet"
Q1_17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-01-02_2017-03-31.parquet"

APR17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-04-03_2017-04-28.parquet"
MAY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-05-02_2017-05-31.parquet"
JUN17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-06-01_2017-06-30.parquet"
Q2_17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-04-03_2017-06-30.parquet"

JUL17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-07-03_2017-07-31.parquet"
AUG17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-08-01_2017-08-31.parquet"
SEP17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-09-01_2017-09-29.parquet"
Q3_17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-07-03_2017-09-29.parquet"

OCT17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-10-03_2017-10-31.parquet"
NOV17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-11-01_2017-11-30.parquet"
DEC17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-12-01_2017-12-29.parquet"
Q4_17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2017-10-03_2017-12-29.parquet"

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
    """Verify that >= 527 official archives exist on disk, are valid zips, and contain CSV data."""
    assert RAW_OFFICIAL_DIR.exists()
    archives = sorted(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(archives) >= 527, f"Expected at least 527 archives, found {len(archives)}"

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
# 3. Q1 2017 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2017_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2017 partitions."""
    for p, exp_sessions, exp_rows in [
        (JAN17_PARQUET, 21, 210),
        (FEB17_PARQUET, 19, 190),
        (MAR17_PARQUET, 22, 220),
        (Q1_17_PARQUET, 62, 620),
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

    # Holidays omitted
    jan_dates = set(pd.read_parquet(JAN17_PARQUET)["date"].unique())
    assert "2017-01-26" not in jan_dates  # Republic Day
    feb_dates = set(pd.read_parquet(FEB17_PARQUET)["date"].unique())
    assert "2017-02-24" not in feb_dates  # Mahashivratri
    mar_dates = set(pd.read_parquet(MAR17_PARQUET)["date"].unique())
    assert "2017-03-13" not in mar_dates  # Holi


# -----------------------------------------------------------------------------
# 4. Q2 2017 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2017_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2017 partitions."""
    for p, exp_sessions, exp_rows in [
        (APR17_PARQUET, 18, 180),
        (MAY17_PARQUET, 22, 220),
        (JUN17_PARQUET, 21, 210),
        (Q2_17_PARQUET, 61, 610),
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

    # Holidays omitted
    apr_dates = set(pd.read_parquet(APR17_PARQUET)["date"].unique())
    assert "2017-04-04" not in apr_dates  # Ram Navami
    assert "2017-04-14" not in apr_dates  # Good Friday / Ambedkar Jayanti
    may_dates = set(pd.read_parquet(MAY17_PARQUET)["date"].unique())
    assert "2017-05-01" not in may_dates  # Maharashtra Day
    jun_dates = set(pd.read_parquet(JUN17_PARQUET)["date"].unique())
    assert "2017-06-26" not in jun_dates  # Id-Ul-Fitr


# -----------------------------------------------------------------------------
# 5. Q3 2017 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2017_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2017 partitions."""
    for p, exp_sessions, exp_rows in [
        (JUL17_PARQUET, 21, 210),
        (AUG17_PARQUET, 21, 210),
        (SEP17_PARQUET, 21, 210),
        (Q3_17_PARQUET, 63, 630),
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

    # Holidays omitted
    aug_dates = set(pd.read_parquet(AUG17_PARQUET)["date"].unique())
    assert "2017-08-15" not in aug_dates  # Independence Day
    assert "2017-08-25" not in aug_dates  # Ganesh Chaturthi


# -----------------------------------------------------------------------------
# 6. Q4 2017 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2017_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2017 partitions."""
    for p, exp_sessions, exp_rows in [
        (OCT17_PARQUET, 19, 190),
        (NOV17_PARQUET, 22, 220),
        (DEC17_PARQUET, 20, 200),
        (Q4_17_PARQUET, 61, 610),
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

    # October check: holidays omitted
    oct_dates = set(pd.read_parquet(OCT17_PARQUET)["date"].unique())
    assert "2017-10-02" not in oct_dates  # Gandhi Jayanti
    assert "2017-10-19" not in oct_dates  # Diwali Laxmi Pujan (Regular closed)
    assert "2017-10-20" not in oct_dates  # Diwali Balipratipada
    dec_dates = set(pd.read_parquet(DEC17_PARQUET)["date"].unique())
    assert "2017-12-25" not in dec_dates  # Christmas


# -----------------------------------------------------------------------------
# 7. Full Year 2017 Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2017_partition() -> None:
    """Verify consolidated Full Year 2017 partition (247 sessions, 2,470 rows, 100% 2017 coverage)."""
    assert FY17_PARQUET.exists(), f"Missing {FY17_PARQUET}"
    df = pd.read_parquet(FY17_PARQUET)

    assert len(df) == 2470
    assert df["date"].nunique() == 247
    assert df["symbol"].nunique() == 10
    assert df.duplicated(subset=["date", "symbol"]).sum() == 0

    assert df["date"].min() == "2017-01-02"
    assert df["date"].max() == "2017-12-29"

    # Manifest check
    manifest_p = FY17_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists()
    with manifest_p.open("r", encoding="utf-8") as f:
        manifest = json.load(f)
    assert manifest["total_row_count"] == 2470
    assert manifest["symbol_count"] == 10
    assert manifest["validation_status"] == "VALIDATED"


# -----------------------------------------------------------------------------
# 8. Worklist Idempotence and Distribution Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation_and_idempotence() -> None:
    """Verify worklist reconciliation correctly tracks >= 614 validated sessions."""
    engine = Phase28FullYear2017AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    recon1 = engine.reconcile_and_update_worklist()
    recon2 = engine.reconcile_and_update_worklist()

    assert recon1["total_candidate_dates"] == 2823
    assert recon1["total_candidate_dates"] == recon2["total_candidate_dates"]
    assert recon1["state_distribution"] == recon2["state_distribution"]

    states = recon1["state_distribution"]
    assert states["VALIDATED"] >= 614
    assert states["UNAVAILABLE"] == 157
    assert states["VALIDATED"] + states["UNAVAILABLE"] + states["PENDING"] == 2823


# -----------------------------------------------------------------------------
# 9. Coverage Metrics Tests
# -----------------------------------------------------------------------------
def test_coverage_metrics() -> None:
    """Verify coverage progression against authoritative 2,666 denominator."""
    engine = Phase28FullYear2017AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    validated_sessions = physical["physical_lake_unique_sessions"]
    expected_denominator = 2666
    coverage_pct = round((validated_sessions / expected_denominator) * 100, 4)

    assert validated_sessions >= 614
    assert physical["physical_lake_unique_symbol_dates"] >= 6140
    assert coverage_pct >= 23.0308


# -----------------------------------------------------------------------------
# 10. Phase 28 Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase28_report_artifact() -> None:
    """Verify structured Phase 28 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 28 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    meta = report["report_metadata"]
    assert meta["phase"] == "PHASE_28_FULL_YEAR_2017_HISTORICAL_ACQUISITION_AND_DATA_INTEGRITY"
    assert meta["live_locked"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert meta["safety_invariants_preserved"] is True

    acct = report["session_accounting"]
    assert acct["authoritative_expected_sessions_denominator"] == 2666
    assert acct["pre_phase28_unique_validated_sessions"] == 367
    assert acct["post_phase28_unique_validated_sessions"] >= 614
    assert acct["net_new_sessions_acquired"] >= 247
    assert acct["post_phase28_symbol_date_observations"] >= 6140
    assert acct["net_new_symbol_date_observations"] >= 2470
    assert acct["coverage_percentage"] >= 23.0308

    inv = report["physical_lake_inventory"]
    assert inv["physical_raw_archives_on_disk"] >= 527
    assert inv["physical_lake_unique_sessions"] >= 614
    assert inv["physical_lake_unique_symbol_dates"] >= 6140

    gate = report["research_gate"]
    assert "STRICTLY BLOCKED" in gate["status"]
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["multi_year_backtesting_permitted"] is False
    assert report["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
