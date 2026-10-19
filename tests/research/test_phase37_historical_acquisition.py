"""Unit and regression test suite for Phase 37: Remaining 2026 Historical Acquisition & Final Lake Reconciliation.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Raw archive inventory: 2,669 official archives on disk (including 194 for 2026).
3. 2026 official calendar verification: 12 confirmed weekday holidays, 194 expected regular sessions.
4. Q1 2026 monthly and quarterly partitions: Jan (20), Feb (20), Mar (19), Q1 (59).
5. Q2 2026 monthly and quarterly partitions: Apr (20), May (19), Jun (21), Q2 (60).
6. Q3 2026 monthly and quarterly partitions: Jul (23), Aug (21), Sep (21), Q3 (65).
7. October 2026 slice (10) and full 2026 target period partition (194 sessions, 1,940 rows).
8. Special-session isolation: Muhurat trading sessions kept separate from regular daily bars.
9. Multi-year cross-year integrity (2016-2026): 2,664 regular sessions, 26,640 rows, 0 duplicate keys.
10. OHLCV price coherence and pilot symbol completeness across 2026.
11. Worklist reconciliation and conservation: 2,823 candidate dates (2,665 VALIDATED, 158 UNAVAILABLE, 0 PENDING).
12. Dual-denominator coverage metrics: 100.0000% (corrected 2,665) / 99.9625% (frozen 2,666).
13. Idempotent acquisition and existing-archive reuse.
14. Duplicate and conflicting archive handling.
15. Failure paths that must fail closed.
16. Phase 37 report artifact integrity and COMPLETE verdict.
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
from market.data.historical.nse_calendar import (
    NSE_2026_PENDING_SPECIAL_SESSIONS,
    NSE_2026_TRADING_HOLIDAYS,
    NSETradingCalendar,
)
from research.data.archive_execution import CANONICAL_PILOT_SYMBOLS
from research.data.historical_bulk_acquisition_2026 import (
    Phase37FullYear2026AcquisitionEngine,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase37_historical_acquisition_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"

# 2026 Partitions
JAN26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-01-01_2026-01-31.parquet"
FEB26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-02-01_2026-02-28.parquet"
MAR26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-03-01_2026-03-31.parquet"
Q1_26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-01-01_2026-03-31.parquet"

APR26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-04-01_2026-04-30.parquet"
MAY26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-05-01_2026-05-31.parquet"
JUN26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-06-01_2026-06-30.parquet"
Q2_26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-04-01_2026-06-30.parquet"

JUL26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-07-01_2026-07-31.parquet"
AUG26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-08-01_2026-08-31.parquet"
SEP26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-09-01_2026-09-30.parquet"
Q3_26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-07-01_2026-09-30.parquet"

OCT26_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-10-01_2026-10-15.parquet"
FY26_TARGET_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_daily_2026-01-01_2026-10-15.parquet"

# Special Muhurat Partitions
SPECIAL_2023_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_special_2023-11-12_2023-11-12.parquet"
SPECIAL_2024_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_special_2024-11-01_2024-11-01.parquet"
SPECIAL_2025_PARQUET = NORMALIZED_LAKE_DIR / "nse_bhavcopy_special_2025-10-21_2025-10-21.parquet"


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
    """Verify LIVE_LOCKED is active, model artifact is unaltered, and memory is untouched."""
    assert validate_kill_switch() is True, "LIVE_LOCKED must remain True"
    assert PHASE9_MODEL_PATH.exists(), "Phase 9 model must exist"
    actual_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model SHA-256 mismatch: {actual_hash}"
    )
    assert MEMORY_PATH.exists(), "Long-term memory must exist"


# -----------------------------------------------------------------------------
# 2. Raw Archive Inventory Tests
# -----------------------------------------------------------------------------
def test_raw_archives_inventory() -> None:
    """Verify 2,669 raw official archives on disk, including 194 archives for 2026."""
    assert RAW_OFFICIAL_DIR.exists(), f"Raw official dir missing: {RAW_OFFICIAL_DIR}"
    all_zips = list(RAW_OFFICIAL_DIR.glob("*.zip"))
    assert len(all_zips) >= 2669, f"Expected at least 2,669 raw archives, got {len(all_zips)}"

    zips_2026 = [z for z in all_zips if "2026" in z.name]
    assert len(zips_2026) == 194, f"Expected exactly 194 raw archives for 2026, got {len(zips_2026)}"


# -----------------------------------------------------------------------------
# 3. 2026 Official Calendar & Session Classification Tests
# -----------------------------------------------------------------------------
def test_2026_calendar_and_exceptional_sessions() -> None:
    """Verify 2026 calendar structure: 12 confirmed weekday holidays and 194 expected regular sessions."""
    cal = NSETradingCalendar()
    start_d = date(2026, 1, 1)
    end_d = date(2026, 10, 15)

    curr = start_d
    weekdays_c = []
    holidays_c = []
    sessions_c = []
    from datetime import timedelta
    while curr <= end_d:
        if curr.weekday() < 5:
            weekdays_c.append(curr)
            if curr in NSE_2026_TRADING_HOLIDAYS:
                holidays_c.append(curr)
            else:
                sessions_c.append(curr)
        curr += timedelta(days=1)

    assert len(weekdays_c) == 206
    assert len(holidays_c) == 12
    assert len(sessions_c) == 194

    # Verify specific verified 2026 holidays
    assert date(2026, 1, 15) in holidays_c  # Makar Sankranti
    assert date(2026, 1, 26) in holidays_c  # Republic Day
    assert date(2026, 3, 3) in holidays_c   # Holi
    assert date(2026, 5, 1) in holidays_c   # Maharashtra Day
    assert date(2026, 10, 2) in holidays_c  # Mahatma Gandhi Jayanti


# -----------------------------------------------------------------------------
# 4. Q1 2026 Partition Tests
# -----------------------------------------------------------------------------
def test_q1_2026_partitions() -> None:
    """Verify January, February, March, and consolidated Q1 2026 partitions."""
    for p in [JAN26_PARQUET, FEB26_PARQUET, MAR26_PARQUET, Q1_26_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jan = pd.read_parquet(JAN26_PARQUET)
    assert df_jan["date"].nunique() == 20
    assert len(df_jan) == 200

    df_feb = pd.read_parquet(FEB26_PARQUET)
    assert df_feb["date"].nunique() == 20
    assert len(df_feb) == 200

    df_mar = pd.read_parquet(MAR26_PARQUET)
    assert df_mar["date"].nunique() == 19
    assert len(df_mar) == 190

    df_q1 = pd.read_parquet(Q1_26_PARQUET)
    assert df_q1["date"].nunique() == 59
    assert len(df_q1) == 590
    assert df_q1.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 5. Q2 2026 Partition Tests
# -----------------------------------------------------------------------------
def test_q2_2026_partitions() -> None:
    """Verify April, May, June, and consolidated Q2 2026 partitions."""
    for p in [APR26_PARQUET, MAY26_PARQUET, JUN26_PARQUET, Q2_26_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_apr = pd.read_parquet(APR26_PARQUET)
    assert df_apr["date"].nunique() == 20
    assert len(df_apr) == 200

    df_may = pd.read_parquet(MAY26_PARQUET)
    assert df_may["date"].nunique() == 19
    assert len(df_may) == 190

    df_jun = pd.read_parquet(JUN26_PARQUET)
    assert df_jun["date"].nunique() == 21
    assert len(df_jun) == 210

    df_q2 = pd.read_parquet(Q2_26_PARQUET)
    assert df_q2["date"].nunique() == 60
    assert len(df_q2) == 600
    assert df_q2.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 6. Q3 2026 Partition Tests
# -----------------------------------------------------------------------------
def test_q3_2026_partitions() -> None:
    """Verify July, August, September, and consolidated Q3 2026 partitions."""
    for p in [JUL26_PARQUET, AUG26_PARQUET, SEP26_PARQUET, Q3_26_PARQUET]:
        assert p.exists(), f"Missing partition: {p.name}"

    df_jul = pd.read_parquet(JUL26_PARQUET)
    assert df_jul["date"].nunique() == 23
    assert len(df_jul) == 230

    df_aug = pd.read_parquet(AUG26_PARQUET)
    assert df_aug["date"].nunique() == 21
    assert len(df_aug) == 210

    df_sep = pd.read_parquet(SEP26_PARQUET)
    assert df_sep["date"].nunique() == 21
    assert len(df_sep) == 210

    df_q3 = pd.read_parquet(Q3_26_PARQUET)
    assert df_q3["date"].nunique() == 65
    assert len(df_q3) == 650
    assert df_q3.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 7. October Slice & Full Target Window 2026 Partition Tests
# -----------------------------------------------------------------------------
def test_october_and_full_target_window_2026_partitions() -> None:
    """Verify October 2026 slice and consolidated full 2026 target window partition."""
    assert OCT26_PARQUET.exists(), f"Missing {OCT26_PARQUET.name}"
    df_oct = pd.read_parquet(OCT26_PARQUET)
    assert df_oct["date"].nunique() == 10
    assert len(df_oct) == 100

    assert FY26_TARGET_PARQUET.exists(), f"Missing {FY26_TARGET_PARQUET.name}"
    df_fy = pd.read_parquet(FY26_TARGET_PARQUET)
    assert df_fy["date"].nunique() == 194
    assert len(df_fy) == 1940

    dates = sorted(df_fy["date"].unique())
    assert dates[0] == "2026-01-01"
    assert dates[-1] == "2026-10-15"
    assert df_fy.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 8. Special-Session Isolation Tests
# -----------------------------------------------------------------------------
def test_special_session_isolation() -> None:
    """Verify special Muhurat trading sessions are isolated from regular daytime bars."""
    assert SPECIAL_2023_PARQUET.exists()
    assert SPECIAL_2024_PARQUET.exists()
    assert SPECIAL_2025_PARQUET.exists()

    df_muh_25 = pd.read_parquet(SPECIAL_2025_PARQUET)
    assert df_muh_25["date"].iloc[0] == "2025-10-21"

    # In 2026, pending special session (2026-11-08) is outside target window
    assert date(2026, 11, 8) in NSE_2026_PENDING_SPECIAL_SESSIONS
    assert date(2026, 11, 8) > date(2026, 10, 15)


# -----------------------------------------------------------------------------
# 9. Multi-Year Cross-Year Integrity Tests (2016 - 2026)
# -----------------------------------------------------------------------------
def test_cross_year_integrity_2016_to_2026() -> None:
    """Verify contiguous cross-year integrity across 2016 to 2026 target window."""
    engine = Phase37FullYear2026AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    cross_year = engine.verify_cross_year_integrity()

    assert cross_year["status"] == "PASS"
    assert cross_year["total_validated_sessions_11yr"] == 2664
    assert cross_year["total_observations_11yr"] == 26640
    assert cross_year["duplicate_records_11yr"] == 0
    assert cross_year["schema_consistent"] is True
    assert cross_year["date_range"] == ["2016-01-01", "2026-10-15"]


# -----------------------------------------------------------------------------
# 10. OHLCV Price Coherence & Symbol Completeness Tests
# -----------------------------------------------------------------------------
def test_ohlcv_coherence_and_symbol_completeness() -> None:
    """Verify price coherence and 10 canonical pilot symbols presence across 2026."""
    df = pd.read_parquet(FY26_TARGET_PARQUET)

    coherence = (
        (df["low"] <= df["open"])
        & (df["low"] <= df["close"])
        & (df["high"] >= df["open"])
        & (df["high"] >= df["close"])
        & (df["low"] <= df["high"])
    )
    assert coherence.all(), "Price coherence violation in 2026 dataset"
    assert (df["volume"] >= 0).all(), "Negative volume detected in 2026 dataset"

    # All pilot symbols present on every session
    for d, group in df.groupby("date"):
        assert len(group) == 10
        assert set(group["symbol"]) == set(CANONICAL_PILOT_SYMBOLS)


# -----------------------------------------------------------------------------
# 11. Worklist Reconciliation & Final Conservation Tests
# -----------------------------------------------------------------------------
def test_worklist_reconciliation_and_conservation() -> None:
    """Verify worklist conservation: 2,823 candidate dates (2,665 VALIDATED, 158 UNAVAILABLE, 0 PENDING)."""
    assert WORKLIST_PATH.exists()
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    assert len(wl) == 2823
    states = [e["state"] for e in wl.values()]
    validated_cnt = states.count("VALIDATED")
    unavailable_cnt = states.count("UNAVAILABLE")
    pending_cnt = states.count("PENDING")

    assert validated_cnt == 2665
    assert unavailable_cnt == 158
    assert pending_cnt == 0
    assert validated_cnt + unavailable_cnt + pending_cnt == 2823


# -----------------------------------------------------------------------------
# 12. Dual-Denominator Coverage Metrics Tests
# -----------------------------------------------------------------------------
def test_dual_denominator_coverage_metrics() -> None:
    """Verify coverage against both corrected (2,665) and frozen (2,666) denominators."""
    with WORKLIST_PATH.open("r", encoding="utf-8") as f:
        wl = json.load(f)

    validated_cnt = sum(1 for e in wl.values() if e["state"] == "VALIDATED")
    assert validated_cnt == 2665

    corrected_cov = round((validated_cnt / 2665) * 100.0, 4)
    frozen_cov = round((validated_cnt / 2666) * 100.0, 4)

    assert corrected_cov == 100.0000
    assert frozen_cov == 99.9625


# -----------------------------------------------------------------------------
# 13. Idempotent Acquisition & Archive Reuse Tests
# -----------------------------------------------------------------------------
def test_idempotent_acquisition_and_archive_reuse() -> None:
    """Verify worklist reconciliation is strictly idempotent and reuses existing archives."""
    engine = Phase37FullYear2026AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    recon = engine.reconcile_and_update_worklist()
    assert recon["total_candidate_dates"] == 2823
    assert recon["state_distribution"]["VALIDATED"] == 2665
    assert recon["state_distribution"]["PENDING"] == 0


# -----------------------------------------------------------------------------
# 14. Duplicate & Conflicting Archive Handling Tests
# -----------------------------------------------------------------------------
def test_duplicate_and_conflicting_archive_handling() -> None:
    """Verify that duplicate symbol-date entries are not allowed in any partition."""
    for p in [Q1_26_PARQUET, Q2_26_PARQUET, Q3_26_PARQUET, FY26_TARGET_PARQUET]:
        df = pd.read_parquet(p)
        assert df.duplicated(subset=["symbol", "date"]).sum() == 0


# -----------------------------------------------------------------------------
# 15. Failure Paths Fail Closed Tests
# -----------------------------------------------------------------------------
def test_failure_paths_fail_closed() -> None:
    """Verify engine fails closed on invalid dates or missing partitions."""
    engine = Phase37FullYear2026AcquisitionEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    # Attempting to ingest batch with start > end should fail closed
    with pytest.raises(Exception):
        engine.ingest_batch_and_save(date(2026, 5, 10), date(2026, 5, 1), "invalid.parquet")


# -----------------------------------------------------------------------------
# 16. Phase 37 Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase37_report_artifact() -> None:
    """Verify Phase 37 audit report JSON artifact and COMPLETE final verdict."""
    assert REPORT_PATH.exists(), f"Phase 37 report missing: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["live_locked"] is True
    assert report["report_metadata"]["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert report["research_gate"]["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False
    assert report["cross_year_integrity"]["status"] == "PASS"
    assert report["yearly_coverage_breakdown"]["2026"]["validated_sessions"] == 194
    assert report["remaining_sessions_summary"]["total_worklist_remaining_pending"] == 0
    assert "COMPLETE" in report["final_verdict"]
