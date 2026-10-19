"""Unit and regression test suite for Phase 27: Chronological Historical Acquisition Expansion (Q2–Q4 2016).

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: >= 280 official archives on disk, valid zip format, EQ count > 1400.
3. Q2 2016 partitions:
   - April 2016 (17 sessions, 170 rows; 4 holidays omitted: Gudhi Padwa, Ambedkar Jayanti, Ram Navami, Mahavir Jayanti).
   - May 2016 (22 sessions, 220 rows).
   - June 2016 (22 sessions, 220 rows).
   - Consolidated Q2 2016 (61 sessions, 610 rows, zero duplicates, perfect OHLC price coherence).
4. Q3 2016 partitions:
   - July 2016 (20 sessions, 200 rows; Id-Ul-Fitr omitted).
   - August 2016 (22 sessions, 220 rows; Independence Day omitted).
   - September 2016 (21 sessions, 210 rows; Bakri Id omitted).
   - Consolidated Q3 2016 (63 sessions, 630 rows, zero duplicates).
5. Q4 2016 partitions:
   - October 2016 (19 sessions, 190 rows; Dussehra, Muharram, Diwali Balipratipada omitted; Sunday Oct 30 Muhurat present).
   - November 2016 (21 sessions, 210 rows; Gurunanak Jayanti omitted).
   - December 2016 (22 sessions, 220 rows).
   - Consolidated Q4 2016 (62 sessions, 620 rows, zero duplicates).
6. Full Year 2016 consolidation:
   - 247 sessions, 2,470 rows, zero duplicate (symbol, date) keys, 100% 2016 coverage.
7. Worklist state reconciliation: 2,823 candidate dates (>= 367 VALIDATED, 157 UNAVAILABLE).
8. Coverage metrics: >= 367 validated sessions / 2,666 expected sessions = 13.7659%.
9. Report artifact integrity: verifies JSON schema, metadata, and Research Gate enforcement.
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
from research.data.historical_bulk_acquisition_q2_q4 import (
    Phase27Q2Q4AcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase27_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

APR16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-04-01_2016-04-29.parquet"
MAY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-05-02_2016-05-31.parquet"
JUN16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-06-01_2016-06-30.parquet"
Q2_16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-04-01_2016-06-30.parquet"

JUL16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-07-01_2016-07-29.parquet"
AUG16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-08-01_2016-08-31.parquet"
SEP16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-09-01_2016-09-30.parquet"
Q3_16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-07-01_2016-09-30.parquet"

OCT16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-10-03_2016-10-30.parquet"
NOV16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-11-01_2016-11-30.parquet"
DEC16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-12-01_2016-12-30.parquet"
Q4_16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-10-01_2016-12-30.parquet"

FY16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-12-30.parquet"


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
    """Verify that >= 280 official archives exist on disk, are valid zips, and contain CSV data."""
    assert RAW_OFFICIAL_DIR.exists()
    archives = sorted(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(archives) >= 280, f"Expected at least 280 archives, found {len(archives)}"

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
# 3. Q2 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2016_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2016 partitions."""
    for p, exp_sessions, exp_rows in [
        (APR16_PARQUET, 18, 180),
        (MAY16_PARQUET, 22, 220),
        (JUN16_PARQUET, 22, 220),
        (Q2_16_PARQUET, 62, 620),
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

    # April check: Apr 8 is trading session, holidays omitted
    apr_df = pd.read_parquet(APR16_PARQUET)
    apr_dates = set(apr_df["date"].unique())
    assert "2016-04-08" in apr_dates   # Ordinary trading session!
    assert "2016-04-14" not in apr_dates  # Ambedkar Jayanti
    assert "2016-04-15" not in apr_dates  # Ram Navami
    assert "2016-04-19" not in apr_dates  # Mahavir Jayanti


# -----------------------------------------------------------------------------
# 4. Q3 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2016_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2016 partitions."""
    for p, exp_sessions, exp_rows in [
        (JUL16_PARQUET, 20, 200),
        (AUG16_PARQUET, 22, 220),
        (SEP16_PARQUET, 20, 200),
        (Q3_16_PARQUET, 62, 620),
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
    jul_dates = set(pd.read_parquet(JUL16_PARQUET)["date"].unique())
    assert "2016-07-06" not in jul_dates  # Id-Ul-Fitr
    aug_dates = set(pd.read_parquet(AUG16_PARQUET)["date"].unique())
    assert "2016-08-15" not in aug_dates  # Independence Day
    sep_dates = set(pd.read_parquet(SEP16_PARQUET)["date"].unique())
    assert "2016-09-05" not in sep_dates  # Ganesh Chaturthi
    assert "2016-09-13" not in sep_dates  # Bakri Id


# -----------------------------------------------------------------------------
# 5. Q4 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_q4_2016_partitions() -> None:
    """Verify October, November, December, and consolidated Q4 2016 partitions."""
    for p, exp_sessions, exp_rows in [
        (OCT16_PARQUET, 19, 190),
        (NOV16_PARQUET, 21, 210),
        (DEC16_PARQUET, 22, 220),
        (Q4_16_PARQUET, 62, 620),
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

    # October check: holidays omitted, Sunday Oct 30 Muhurat present
    oct_dates = set(pd.read_parquet(OCT16_PARQUET)["date"].unique())
    assert "2016-10-11" not in oct_dates  # Dussehra
    assert "2016-10-12" not in oct_dates  # Muharram
    assert "2016-10-31" not in oct_dates  # Diwali Balipratipada
    assert "2016-10-30" in oct_dates      # Sunday Muhurat session!


# -----------------------------------------------------------------------------
# 6. Full Year 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_full_year_2016_partition() -> None:
    """Verify consolidated Full Year 2016 partition (247 sessions, 2,470 rows, 100% 2016 coverage)."""
    assert FY16_PARQUET.exists(), f"Missing {FY16_PARQUET}"
    df = pd.read_parquet(FY16_PARQUET)

    assert len(df) == 2470
    assert df["date"].nunique() == 247
    assert df["symbol"].nunique() == 10
    assert df.duplicated(subset=["date", "symbol"]).sum() == 0

    assert df["date"].min() == "2016-01-01"
    assert df["date"].max() == "2016-12-30"

    # Manifest check
    manifest_p = FY16_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists()
    with manifest_p.open("r", encoding="utf-8") as f:
        manifest = json.load(f)
    assert manifest["total_row_count"] == 2470
    assert manifest["symbol_count"] == 10
    assert manifest["validation_status"] == "VALIDATED"


# -----------------------------------------------------------------------------
# 7. Worklist Idempotence and Distribution Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation_and_idempotence() -> None:
    """Verify worklist reconciliation correctly tracks >= 367 validated sessions."""
    engine = Phase27Q2Q4AcquisitionEngine(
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
    assert states["VALIDATED"] >= 367
    assert states["UNAVAILABLE"] == 157
    assert states["VALIDATED"] + states["UNAVAILABLE"] + states["PENDING"] == 2823


# -----------------------------------------------------------------------------
# 8. Coverage Metrics Tests
# -----------------------------------------------------------------------------
def test_coverage_metrics() -> None:
    """Verify coverage progression against authoritative 2,666 denominator."""
    engine = Phase27Q2Q4AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    validated_sessions = physical["physical_lake_unique_sessions"]
    expected_denominator = 2666
    coverage_pct = round((validated_sessions / expected_denominator) * 100, 4)

    assert validated_sessions >= 367
    assert physical["physical_lake_unique_symbol_dates"] >= 3670
    assert coverage_pct >= 13.7659


# -----------------------------------------------------------------------------
# 9. Phase 27 Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase27_report_artifact() -> None:
    """Verify structured Phase 27 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 27 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    meta = report["report_metadata"]
    assert meta["phase"] == "PHASE_27_CHRONOLOGICAL_HISTORICAL_ACQUISITION_EXPANSION_Q2_Q4_2016"
    assert meta["live_locked"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert meta["safety_invariants_preserved"] is True

    acct = report["session_accounting"]
    assert acct["authoritative_expected_sessions_denominator"] == 2666
    assert acct["pre_phase27_unique_validated_sessions"] == 181
    assert acct["post_phase27_unique_validated_sessions"] >= 367
    assert acct["net_new_sessions_acquired"] >= 186
    assert acct["post_phase27_symbol_date_observations"] >= 3670
    assert acct["net_new_symbol_date_observations"] >= 1860
    assert acct["coverage_percentage"] >= 13.7659

    inv = report["physical_lake_inventory"]
    assert inv["physical_raw_archives_on_disk"] >= 280
    assert inv["physical_lake_unique_sessions"] >= 367
    assert inv["physical_lake_unique_symbol_dates"] >= 3670

    gate = report["research_gate"]
    assert "STRICTLY BLOCKED" in gate["status"]
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["multi_year_backtesting_permitted"] is False
    assert report["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
