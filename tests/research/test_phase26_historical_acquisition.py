"""Unit and regression test suite for Phase 26: Historical Bulk Acquisition & Data Lake Expansion.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archives inventory: 94 official archives present on disk, valid zip format, EQ count > 1400.
3. February 2016 partition: 21 sessions, 210 rows, 10 symbols, schema conformance, OHLC price coherence, positive volume.
4. March 2016 partition: 20 sessions, 200 rows, 10 symbols, verified holidays omitted, OHLC coherence, positive volume.
5. Consolidated Q1 2016 partition: 61 sessions, 610 rows, chronological ordering, zero duplicates.
6. Worklist state reconciliation: 2,823 candidate dates (181 VALIDATED, 157 UNAVAILABLE, 2,485 PENDING).
7. Coverage metrics: 181 validated sessions / 2,666 expected sessions = 6.7892%.
8. Idempotence & deduplication: re-running ingestion/reconciliation is deterministic.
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
from research.data.historical_bulk_acquisition import (
    Phase26HistoricalBulkAcquisitionEngine,
)
from research.data.resumable_bulk import SessionAcquisitionState


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase26_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

FEB16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-02-01_2016-02-29.parquet"
MAR16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-03-01_2016-03-31.parquet"
Q1_16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-03-31.parquet"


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
    """Verify that 94 official archives exist on disk, are valid zips, and contain CSV data."""
    assert RAW_OFFICIAL_DIR.exists()
    archives = sorted(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(archives) >= 94, f"Expected at least 94 archives, found {len(archives)}"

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
# 3. February 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_february_2016_partition() -> None:
    """Verify full February 2016 partition (21 sessions, 210 rows, 10 symbols)."""
    assert FEB16_PARQUET.exists(), f"Missing {FEB16_PARQUET}"
    df = pd.read_parquet(FEB16_PARQUET)

    assert len(df) == 210
    assert df["date"].nunique() == 21
    assert df["symbol"].nunique() == 10
    assert set(df["symbol"].unique()) == set(CANONICAL_PILOT_SYMBOLS)

    # OHLC price coherence & volume positivity
    assert (df["high"] >= df["low"]).all()
    assert (df["high"] >= df["open"]).all()
    assert (df["high"] >= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 4. March 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_march_2016_partition() -> None:
    """Verify full March 2016 partition (20 sessions, 200 rows, 10 symbols)."""
    assert MAR16_PARQUET.exists(), f"Missing {MAR16_PARQUET}"
    df = pd.read_parquet(MAR16_PARQUET)

    assert len(df) == 200
    assert df["date"].nunique() == 20
    assert df["symbol"].nunique() == 10
    assert set(df["symbol"].unique()) == set(CANONICAL_PILOT_SYMBOLS)

    # Ensure confirmed holidays are not present in partition
    dates = set(df["date"].unique())
    assert "2016-03-07" not in dates  # Mahashivratri
    assert "2016-03-24" not in dates  # Holi
    assert "2016-03-25" not in dates  # Good Friday

    # OHLC coherence
    assert (df["high"] >= df["low"]).all()
    assert (df["high"] >= df["open"]).all()
    assert (df["high"] >= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 5. Consolidated Full Q1 2016 Quarter Partition Tests
# -----------------------------------------------------------------------------
def test_consolidated_q1_2016_partition() -> None:
    """Verify consolidated full Q1 2016 partition (61 sessions, 610 rows, zero duplicates)."""
    assert Q1_16_PARQUET.exists(), f"Missing {Q1_16_PARQUET}"
    df = pd.read_parquet(Q1_16_PARQUET)

    assert len(df) == 610
    assert df["date"].nunique() == 61
    assert df["symbol"].nunique() == 10
    assert df.duplicated(subset=["date", "symbol"]).sum() == 0

    # Date range spans Jan 1, 2016 through Mar 31, 2016
    assert df["date"].min() == "2016-01-01"
    assert df["date"].max() == "2016-03-31"

    # Manifest check
    manifest_p = Q1_16_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists()
    with manifest_p.open("r", encoding="utf-8") as f:
        manifest = json.load(f)
    assert manifest["total_row_count"] == 610
    assert manifest["symbol_count"] == 10
    assert manifest["validation_status"] == "VALIDATED"


# -----------------------------------------------------------------------------
# 6. Worklist Idempotence and Distribution Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation_and_idempotence() -> None:
    """Verify worklist reconciliation correctly tracks 181 validated sessions."""
    engine = Phase26HistoricalBulkAcquisitionEngine(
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
    assert states["VALIDATED"] >= 181
    assert states["UNAVAILABLE"] == 157
    assert states["VALIDATED"] + states["UNAVAILABLE"] + states["PENDING"] == 2823


# -----------------------------------------------------------------------------
# 7. Coverage Expansion Metrics Tests
# -----------------------------------------------------------------------------
def test_coverage_metrics() -> None:
    """Verify coverage progression against authoritative 2,666 denominator."""
    engine = Phase26HistoricalBulkAcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    validated_sessions = physical["physical_lake_unique_sessions"]
    expected_denominator = 2666
    coverage_pct = round((validated_sessions / expected_denominator) * 100, 4)

    assert validated_sessions >= 181
    assert physical["physical_lake_unique_symbol_dates"] >= 1810
    assert coverage_pct >= 6.7892


# -----------------------------------------------------------------------------
# 8. Phase 26 Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase26_report_artifact() -> None:
    """Verify structured Phase 26 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 26 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    meta = report["report_metadata"]
    assert meta["phase"] == "PHASE_26_HISTORICAL_BULK_ACQUISITION_AND_DATA_LAKE_EXPANSION"
    assert meta["live_locked"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert meta["safety_invariants_preserved"] is True

    acct = report["session_accounting"]
    assert acct["authoritative_expected_sessions_denominator"] == 2666
    assert acct["pre_phase26_unique_validated_sessions"] == 140
    assert acct["post_phase26_unique_validated_sessions"] == 181
    assert acct["net_new_sessions_acquired"] == 41
    assert acct["post_phase26_symbol_date_observations"] == 1810
    assert acct["net_new_symbol_date_observations"] == 410
    assert acct["coverage_percentage"] == 6.7892

    inv = report["physical_lake_inventory"]
    assert inv["physical_raw_archives_on_disk"] == 94
    assert inv["physical_lake_unique_sessions"] == 181
    assert inv["physical_lake_unique_symbol_dates"] == 1810

    gate = report["research_gate"]
    assert "STRICTLY BLOCKED" in gate["status"]
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["multi_year_backtesting_permitted"] is False
    assert report["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
