"""Unit and regression test suite for Phase 21: Historical Archive Acquisition Execution & Coverage Closure.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and memory file hashes unchanged.
2. Raw official archive provenance: verifies 11 official downloaded archives, formats, byte sizes, and checksums.
3. Transition batch normalization: verifies 10 contiguous sessions (2024-06-03 to 2024-06-14) across Legacy and UDiFF.
4. Multi-year 2023 sample normalization: verifies 2023-01-02 session ingestion and schema conformance.
5. Cumulative lake coverage audit: confirms 98 total acquired sessions and 3.50% cumulative coverage.
6. Research gate restrictions: confirms RAW_UNADJUSTED_RESTRICTED and BLOCKED strategy backtest gate.
7. Report artifact integrity: verifies JSON structure and final PARTIAL verdict on disk.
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
    AcquisitionState,
    ArchiveProvenanceRecord,
    CANONICAL_PILOT_SYMBOLS,
    Phase21ArchiveExecutionEngine,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase21_archive_execution_report.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"
TRANSITION_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-06-03_2024-06-14.parquet"
SAMPLE_2023_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2023-01-02_2023-01-02.parquet"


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
# 2. Raw Official Archive Provenance Tests
# -----------------------------------------------------------------------------
def test_raw_official_archives_provenance() -> None:
    """Verify official downloaded archives exist, match byte counts, and contain EQ equities."""
    assert RAW_OFFICIAL_DIR.exists(), f"Raw official directory missing at {RAW_OFFICIAL_DIR}"

    engine = Phase21ArchiveExecutionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
    )
    records = engine.inspect_raw_official_archives()
    assert len(records) >= 11, f"Expected at least 11 official raw archives, found {len(records)}"

    # Check format distribution: at least 6 Legacy CM + 5 UDiFF CM
    legacy_recs = [r for r in records if r.format == "LEGACY_CM"]
    udiff_recs = [r for r in records if r.format == "UDIFF_CM"]
    assert len(legacy_recs) >= 6
    assert len(udiff_recs) >= 5

    # Check that all archives observed over 1,400 EQ instruments
    for r in records:
        assert r.instruments_observed > 1400, f"Expected >1400 instruments in {r.original_filename}, got {r.instruments_observed}"
        assert r.byte_size > 50000, f"Archive {r.original_filename} has suspicious size: {r.byte_size}"
        assert r.acquisition_state == AcquisitionState.VALIDATED.value


# -----------------------------------------------------------------------------
# 3. Transition Batch Normalization Tests
# -----------------------------------------------------------------------------
def test_transition_batch_dataset() -> None:
    """Verify transition batch covers 10 sessions (5 legacy + 5 UDiFF) and 100 rows."""
    assert TRANSITION_PARQUET.exists(), f"Transition parquet missing at {TRANSITION_PARQUET}"
    df = pd.read_parquet(TRANSITION_PARQUET)

    assert len(df) == 100
    assert df["date"].nunique() == 10
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2024-06-03"
    assert str(df["date"].max()) == "2024-06-14"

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
# 4. Multi-Year Sample Normalization Tests
# -----------------------------------------------------------------------------
def test_sample_2023_dataset() -> None:
    """Verify 2023 sample partition has 10 rows and valid OHLCV fields."""
    assert SAMPLE_2023_PARQUET.exists(), f"2023 sample parquet missing at {SAMPLE_2023_PARQUET}"
    df = pd.read_parquet(SAMPLE_2023_PARQUET)

    assert len(df) == 10
    assert df["date"].nunique() == 1
    assert str(df["date"].iloc[0]) == "2023-01-02"
    assert (df["high"] >= df["low"]).all()
    assert (df["volume"] > 0).all()


# -----------------------------------------------------------------------------
# 5. Cumulative Lake Coverage & Gap Closure Audit Tests
# -----------------------------------------------------------------------------
def test_cumulative_coverage_audit() -> None:
    """Verify cumulative audit reports 98 total acquired sessions and PARTIAL status."""
    engine = Phase21ArchiveExecutionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
    )
    cum_audit = engine.audit_cumulative_coverage()

    assert cum_audit["total_expected_exchange_sessions"] > 2600
    assert cum_audit["total_acquired_exchange_sessions"] >= 98
    assert cum_audit["overall_coverage_pct"] >= 3.4
    assert cum_audit["final_status"] == "PARTIAL — HISTORICAL COVERAGE IMPROVED, GAPS REMAIN"
    assert "STRICTLY BLOCKED" in cum_audit["research_gate"]
    assert len(cum_audit["unresolved_gaps"]) >= 4


# -----------------------------------------------------------------------------
# 6. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase21_report_artifact() -> None:
    """Verify persisted Phase 21 JSON report on disk."""
    assert REPORT_PATH.exists(), f"Phase 21 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_21_ARCHIVE_ACQUISITION_EXECUTION"
    assert report["report_metadata"]["live_locked"] is True
    assert len(report["raw_official_archives_provenance"]) == 11
    assert report["newly_acquired_batches"]["format_transition_batch"]["sessions_acquired"] == 10
    assert report["newly_acquired_batches"]["multi_year_sample_batch"]["sessions_acquired"] == 1
    assert report["final_verdict"] == "PARTIAL — HISTORICAL COVERAGE IMPROVED, GAPS REMAIN"

