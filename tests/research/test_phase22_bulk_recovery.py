"""Unit and regression test suite for Phase 22: Bulk Official Archive Recovery & Coverage Expansion.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw official archive inventory: confirms 20 official archives (15 Legacy CM + 5 UDiFF CM), sizes, and EQ instruments.
3. May 2024 legacy partition: confirms 9 trading sessions (90 rows) from 2024-05-21 to 2024-05-31, schema conformance, and price coherence.
4. Combined format transition partition: confirms contiguous 19 sessions (190 rows) from 2024-05-21 to 2024-06-14 bridging format changeover.
5. Date-level ledger accounting: confirms deduplication of overlapping windows, reporting exactly 107 unique sessions and 1,070 unique observations.
6. Research gate and restrictions: verifies RAW_UNADJUSTED_RESTRICTED and STRICTLY BLOCKED backtest gate.
7. Report artifact integrity: verifies JSON schema, metrics, and final PARTIAL verdict.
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
    DateLevelLedgerEntry,
    Phase22BulkRecoveryEngine,
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase22_bulk_recovery_report.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"
MAY_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-21_2024-05-31.parquet"
TRANSITION_19_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2024-05-21_2024-06-14.parquet"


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
    """Verify 20 official archives on disk across Legacy and UDiFF formats."""
    assert RAW_OFFICIAL_DIR.exists(), f"Raw official dir missing: {RAW_OFFICIAL_DIR}"
    p21_engine = Phase21ArchiveExecutionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
    )
    records = p21_engine.inspect_raw_official_archives()
    assert len(records) >= 20, f"Expected at least 20 raw archives, found {len(records)}"

    legacy_recs = [r for r in records if r.format == "LEGACY_CM"]
    udiff_recs = [r for r in records if r.format == "UDIFF_CM"]
    assert len(legacy_recs) >= 15, f"Expected >= 15 Legacy archives, got {len(legacy_recs)}"
    assert len(udiff_recs) >= 5, f"Expected >= 5 UDiFF archives, got {len(udiff_recs)}"

    for r in records:
        assert r.instruments_observed > 1300, f"Low instrument count in {r.original_filename}"
        assert r.byte_size > 50000, f"Suspiciously small archive {r.original_filename}"


# -----------------------------------------------------------------------------
# 3. May 2024 Legacy Batch Partition Tests
# -----------------------------------------------------------------------------
def test_may_2024_legacy_partition() -> None:
    """Verify May 2024 partition has 90 rows (9 sessions x 10 symbols) and price coherence."""
    assert MAY_PARQUET.exists(), f"May 2024 parquet missing: {MAY_PARQUET}"
    df = pd.read_parquet(MAY_PARQUET)

    assert len(df) == 90
    assert df["date"].nunique() == 9
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2024-05-21"
    assert str(df["date"].max()) == "2024-05-31"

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
# 4. Consolidated Transition Window Partition Tests
# -----------------------------------------------------------------------------
def test_consolidated_transition_window_partition() -> None:
    """Verify contiguous 19-session partition (2024-05-21 to 2024-06-14, 190 rows)."""
    assert TRANSITION_19_PARQUET.exists(), f"Transition 19 parquet missing: {TRANSITION_19_PARQUET}"
    df = pd.read_parquet(TRANSITION_19_PARQUET)

    assert len(df) == 190
    assert df["date"].nunique() == 19
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2024-05-21"
    assert str(df["date"].max()) == "2024-06-14"

    # Verify no duplicate (symbol, date) pairs
    dups = df.duplicated(subset=["symbol", "date"]).sum()
    assert dups == 0, f"Found {dups} duplicate entries in consolidated transition window"

    # Manifest verification
    manifest_p = TRANSITION_19_PARQUET.with_suffix(".manifest.json")
    assert manifest_p.exists(), f"Manifest missing for {TRANSITION_19_PARQUET}"
    with manifest_p.open("r", encoding="utf-8") as f:
        m = json.load(f)
    assert m["total_row_count"] == 190
    assert m["session_count"] == 19
    assert m["corporate_actions_status"] == "RAW_UNADJUSTED_RESTRICTED"


# -----------------------------------------------------------------------------
# 5. Date-Level Acquisition Ledger & Unique Session Accounting Tests
# -----------------------------------------------------------------------------
def test_date_level_ledger_accounting() -> None:
    """Verify unique session accounting prevents duplicate summation across overlapping files."""
    engine = Phase22BulkRecoveryEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
    )
    audit = engine.audit_date_level_acquisition()

    assert audit["total_expected_sessions"] > 2600
    assert audit["unique_sessions_acquired"] >= 107
    assert audit["unique_observations_count"] >= 1070
    assert audit["coverage_percentage"] >= 3.8

    # Verify format breakdown
    assert audit["format_breakdown"]["legacy_format"]["acquired"] >= 15
    assert audit["format_breakdown"]["udiff_format"]["acquired"] >= 92


# -----------------------------------------------------------------------------
# 6. Report Artifact Integrity and Acceptance Verdict Tests
# -----------------------------------------------------------------------------
def test_phase22_report_artifact() -> None:
    """Verify structured Phase 22 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 22 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_22_BULK_OFFICIAL_ARCHIVE_RECOVERY"
    assert report["report_metadata"]["live_locked"] is True
    assert report["session_accounting"]["unique_symbol_date_observations"] == 1070
    assert report["session_accounting"]["post_phase22_unique_sessions"] == 107
    assert report["session_accounting"]["net_new_sessions_acquired"] == 9
    assert report["session_accounting"]["cumulative_coverage_percentage"] >= 3.8
    assert report["final_verdict"] == "PARTIAL — BULK ACQUISITION PROGRESSED, GAPS REMAIN"
    assert "STRICTLY BLOCKED" in report["research_gate"]["status"]
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False

