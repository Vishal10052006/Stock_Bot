"""Unit and regression test suite for Phase 23: Resumable Historical Bulk Ingestion & Coverage Expansion.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw official archive inventory: confirms 43 official archives across 2016, 2023, and 2024.
3. Priority 1 January 2016 partition: confirms 11 sessions (110 rows), price coherence, and raw unadjusted status.
4. Priority 2 May 2024 early partition: confirms 12 sessions (120 rows) from 2024-05-02 to 2024-05-17.
5. Complete May 2024 monthly partition: confirms contiguous 21 sessions (210 rows) with zero gaps.
6. Machine-readable acquisition worklist: confirms 2,800+ tracked sessions and holiday classifications.
7. Resumable coverage accounting: verifies deduplication across overlapping files (reporting 130 unique sessions).
8. Report artifact integrity: verifies JSON schema, metrics, and final PARTIAL verdict.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from market.data.historical.nse_calendar import NSETradingCalendar
from research.data.archive_execution import (
    CANONICAL_PILOT_SYMBOLS,
    Phase21ArchiveExecutionEngine,
)
from research.data.bulk_recovery import (
    Phase22BulkRecoveryEngine,
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
)
from research.data.resumable_bulk import (
    Phase23ResumableIngestionEngine,
    SessionAcquisitionState,
    WorklistSessionEntry,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase23_resumable_ingestion_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

JAN16_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2016-01-01_2016-01-15.parquet"
MAY17_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-02_2024-05-17.parquet"
MAY_FULL_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-02_2024-05-31.parquet"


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
    """Verify LIVE_LOCKED is active and model artifact is unaltered."""
    assert validate_kill_switch() is True, "LIVE_LOCKED must be True"
    assert PHASE9_MODEL_PATH.exists(), "Phase 9 model must exist"
    actual_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model SHA-256 mismatch: {actual_hash}"
    )
    assert MEMORY_PATH.exists(), "Long-term memory must exist"


# -----------------------------------------------------------------------------
# 2. Raw Official Archive Inventory Tests
# -----------------------------------------------------------------------------
def test_raw_official_archives_inventory() -> None:
    """Verify 43 official archives on disk across 2016, 2023, and 2024."""
    assert RAW_OFFICIAL_DIR.exists(), f"Raw official dir missing: {RAW_OFFICIAL_DIR}"
    p21_engine = Phase21ArchiveExecutionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
    )
    records = p21_engine.inspect_raw_official_archives()
    assert len(records) >= 43, f"Expected at least 43 raw archives, found {len(records)}"

    legacy_recs = [r for r in records if r.format == "LEGACY_CM"]
    udiff_recs = [r for r in records if r.format == "UDIFF_CM"]
    assert len(legacy_recs) >= 38, f"Expected >= 38 Legacy archives, got {len(legacy_recs)}"
    assert len(udiff_recs) >= 5, f"Expected >= 5 UDiFF archives, got {len(udiff_recs)}"

    for r in records:
        assert r.instruments_observed > 1300, f"Low instrument count in {r.original_filename}"
        assert r.byte_size > 50000, f"Suspiciously small archive {r.original_filename}"


# -----------------------------------------------------------------------------
# 3. Priority 1 January 2016 Partition Tests
# -----------------------------------------------------------------------------
def test_priority1_january_2016_partition() -> None:
    """Verify January 2016 partition has 110 rows (11 sessions x 10 symbols) and price coherence."""
    assert JAN16_PARQUET.exists(), f"Jan 2016 parquet missing: {JAN16_PARQUET}"
    df = pd.read_parquet(JAN16_PARQUET)

    assert len(df) == 110
    assert df["date"].nunique() == 11
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2016-01-01"
    assert str(df["date"].max()) == "2016-01-15"

    # Price coherence
    assert (df["high"] >= df["low"]).all()
    assert (df["high"] >= df["open"]).all()
    assert (df["high"] >= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["low"] > 0).all()
    assert (df["volume"] > 0).all()

    # Raw vs Adjusted separation
    assert (df["raw_close"] == df["close"]).all()
    assert (df["adjustment_factor"] == 1.0).all()


# -----------------------------------------------------------------------------
# 4. Priority 2 May 2024 Early Partition Tests
# -----------------------------------------------------------------------------
def test_priority2_may_2024_early_partition() -> None:
    """Verify May 2-17 partition has 120 rows (12 sessions x 10 symbols)."""
    assert MAY17_PARQUET.exists(), f"May 2-17 parquet missing: {MAY17_PARQUET}"
    df = pd.read_parquet(MAY17_PARQUET)

    assert len(df) == 120
    assert df["date"].nunique() == 12
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2024-05-02"
    assert str(df["date"].max()) == "2024-05-17"

    assert (df["high"] >= df["low"]).all()
    assert (df["low"] > 0).all()
    assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 5. Complete May 2024 Monthly Partition Tests
# -----------------------------------------------------------------------------
def test_complete_may_2024_monthly_partition() -> None:
    """Verify full May 2024 partition has 210 rows (21 sessions x 10 symbols) with zero internal gaps."""
    assert MAY_FULL_PARQUET.exists(), f"Full May parquet missing: {MAY_FULL_PARQUET}"
    df = pd.read_parquet(MAY_FULL_PARQUET)

    assert len(df) >= 210
    assert df["date"].nunique() >= 21
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2024-05-02"
    assert str(df["date"].max()) == "2024-05-31"

    # Zero duplicate entries
    dups = df.duplicated(subset=["symbol", "date"]).sum()
    assert dups == 0, f"Found {dups} duplicates in full May partition"

    # Manifest check
    manifest_p = MAY_FULL_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists()
    with manifest_p.open("r", encoding="utf-8") as f:
        m = json.load(f)
    assert m["total_row_count"] >= 210
    assert m["session_count"] >= 21
    assert m["corporate_actions_status"] == "RAW_UNADJUSTED_RESTRICTED"


# -----------------------------------------------------------------------------
# 6. Complete Acquisition Worklist Tests
# -----------------------------------------------------------------------------
def test_complete_acquisition_worklist() -> None:
    """Verify machine-readable worklist covers the entire 2016-2026 period."""
    assert WORKLIST_PATH.exists(), f"Worklist missing: {WORKLIST_PATH}"
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        worklist = json.load(f)

    assert len(worklist) > 2800, f"Expected > 2800 worklist entries, got {len(worklist)}"
    assert "2016-01-01" in worklist
    assert "2026-10-15" in worklist

    # Verified holidays
    assert worklist["2024-05-01"]["state"] == SessionAcquisitionState.UNAVAILABLE.value
    assert worklist["2024-05-20"]["state"] == SessionAcquisitionState.UNAVAILABLE.value

    # Validated sessions
    assert worklist["2016-01-01"]["state"] == SessionAcquisitionState.VALIDATED.value
    assert worklist["2024-05-02"]["state"] == SessionAcquisitionState.VALIDATED.value


# -----------------------------------------------------------------------------
# 7. Resumable Coverage Accounting Tests
# -----------------------------------------------------------------------------
def test_resumable_coverage_accounting() -> None:
    """Verify deduplication accounts for 130 unique sessions and 1,300 observations."""
    engine = Phase23ResumableIngestionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cov = engine.reconcile_coverage()

    assert cov["expected_trading_sessions"] > 2600
    assert cov["unique_validated_sessions"] >= 130
    assert cov["unique_symbol_date_observations"] >= 1300
    assert cov["coverage_percentage"] >= 4.5
    assert cov["format_breakdown"]["legacy_format"]["validated"] >= 38
    assert cov["format_breakdown"]["udiff_format"]["validated"] >= 92


# -----------------------------------------------------------------------------
# 8. Report Artifact Integrity and Acceptance Verdict Tests
# -----------------------------------------------------------------------------
def test_phase23_report_artifact() -> None:
    """Verify structured Phase 23 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 23 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_23_RESUMABLE_HISTORICAL_BULK_INGESTION"
    assert report["report_metadata"]["live_locked"] is True
    assert report["session_accounting"]["unique_symbol_date_observations"] == 1300
    assert report["session_accounting"]["post_phase23_unique_sessions"] == 130
    assert report["session_accounting"]["net_new_sessions_acquired"] == 23
    assert report["session_accounting"]["cumulative_coverage_percentage"] >= 4.5
    assert report["final_verdict"] == "PARTIAL — BULK INGESTION PROGRESSED, GAPS REMAIN"
    assert "STRICTLY BLOCKED" in report["research_gate"]["status"]
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False

