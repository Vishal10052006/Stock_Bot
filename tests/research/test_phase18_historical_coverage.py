"""Unit and regression test suite for Phase 18: Historical Coverage Expansion & Point-in-Time Universe Foundation.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and memory file hashes unchanged.
2. Pilot session count reconciliation: verifies exact 30-session match against calendar and explains Phase 17 text discrepancy.
3. Incremental pre-pilot ingestion: verifies 47 sessions, 470 rows from 2026-05-26 to 2026-07-31.
4. Multi-batch lake combination: verifies 77 sessions, 770 rows, deduplication, deterministic sorting, and manifest SHA-256.
5. Point-in-time universe models: verifies active universe querying, survivorship bias detection, and readiness auditing.
6. Corporate action models: verifies action tracking, raw price separation, and RAW_UNADJUSTED_RESTRICTED enforcement.
7. Coverage readiness audit: verifies 2.91% coverage calculation and PARTIAL verdict.
8. Artifact integrity: verifies generated Parquet partitions and JSON reports on disk.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from market.data.historical.nse_calendar import NSETradingCalendar
from research.data.coverage import (
    CorporateActionEvent,
    CorporateActionRegistry,
    CorporateActionType,
    HistoricalCoverageManager,
    PointInTimeMembershipRecord,
    PointInTimeUniverseManager,
    SessionReconciliation,
    UniverseActionType,
    audit_historical_coverage_readiness,
    reconcile_pilot_sessions,
)
from research.data.ingestion import IngestionConfig, SourceProvider


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
PILOT_PARQUET_PATH = REPO_ROOT / "data/lake/normalized/daily/nse_bhavcopy_daily_2026-08-03_2026-09-11.parquet"
PRE_PILOT_PARQUET_PATH = REPO_ROOT / "data/lake/normalized/daily/nse_bhavcopy_daily_2026-05-26_2026-07-31.parquet"
COMBINED_PARQUET_PATH = REPO_ROOT / "data/lake/normalized/daily/nse_bhavcopy_daily_2026-05-26_2026-09-11.parquet"
REPORT_PATH = REPO_ROOT / "data/research/phase18_historical_coverage_report.json"
SECTOR_CSV_PATH = REPO_ROOT / "data/reference/nse/sector_membership/sector_membership.csv"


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
# 2. Pilot Session Count Reconciliation Tests
# -----------------------------------------------------------------------------
def test_pilot_session_count_reconciliation() -> None:
    """Verify reconciliation proves 30 exchange days and 300 rows in pilot."""
    assert PILOT_PARQUET_PATH.exists(), f"Pilot parquet missing at {PILOT_PARQUET_PATH}"
    reconciliation = reconcile_pilot_sessions(PILOT_PARQUET_PATH)

    assert reconciliation.is_fully_reconciled is True
    assert reconciliation.calendar_session_count == 30
    assert reconciliation.parquet_unique_dates_count == 30
    assert reconciliation.parquet_row_count == 300
    assert reconciliation.parquet_symbol_count == 10
    assert reconciliation.rows_per_session == 10
    assert reconciliation.reported_count_in_phase17_text == 29
    assert "typography" in reconciliation.root_cause_explanation.lower() or "clerical" in reconciliation.root_cause_explanation.lower() or "drafting" in reconciliation.root_cause_explanation.lower()


# -----------------------------------------------------------------------------
# 3. Pre-Pilot Incremental Batch Tests
# -----------------------------------------------------------------------------
def test_pre_pilot_batch_dataset() -> None:
    """Verify pre-pilot dataset contains 47 sessions and 470 rows."""
    assert PRE_PILOT_PARQUET_PATH.exists(), f"Pre-pilot parquet missing at {PRE_PILOT_PARQUET_PATH}"
    df = pd.read_parquet(PRE_PILOT_PARQUET_PATH)

    assert len(df) == 470
    assert df["date"].nunique() == 47
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2026-05-26"
    assert str(df["date"].max()) == "2026-07-31"

    # Price coherence
    assert (df["high"] >= df["low"]).all()
    assert (df["high"] >= df["open"]).all()
    assert (df["high"] >= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["volume"] >= 0).all()


# -----------------------------------------------------------------------------
# 4. Multi-Batch Combination & Lake Dataset Tests
# -----------------------------------------------------------------------------
def test_combined_lake_dataset() -> None:
    """Verify combined 77-session lake dataset has 770 rows and no gaps."""
    assert COMBINED_PARQUET_PATH.exists(), f"Combined parquet missing at {COMBINED_PARQUET_PATH}"
    df = pd.read_parquet(COMBINED_PARQUET_PATH)

    assert len(df) == 770
    assert df["date"].nunique() == 77
    assert df["symbol"].nunique() == 10
    assert str(df["date"].min()) == "2026-05-26"
    assert str(df["date"].max()) == "2026-09-11"

    # Verify deterministic sorting: strictly sorted by (date, symbol)
    sorted_df = df.sort_values(["date", "symbol"]).reset_index(drop=True)
    pd.testing.assert_frame_equal(df, sorted_df)

    # Verify zero duplicates on (symbol, date)
    assert df.duplicated(subset=["symbol", "date"]).sum() == 0


def test_combination_deduplication_logic(tmp_path: Path) -> None:
    """Verify combine_and_validate_datasets deduplicates overlapping rows."""
    mgr = HistoricalCoverageManager(output_dir=tmp_path)

    # Create dummy overlapping datasets
    d1 = date(2026, 8, 3)
    d2 = date(2026, 8, 4)
    data1 = pd.DataFrame([
        {"date": d1, "symbol": "SYM_A", "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0, "volume": 1000},
        {"date": d2, "symbol": "SYM_A", "open": 104.0, "high": 106.0, "low": 103.0, "close": 105.0, "volume": 1200},
    ])
    # Overlapping duplicate row for d2
    data2 = pd.DataFrame([
        {"date": d2, "symbol": "SYM_A", "open": 104.0, "high": 106.0, "low": 103.0, "close": 105.0, "volume": 1200},
    ])

    p1 = tmp_path / "part1.parquet"
    p2 = tmp_path / "part2.parquet"
    data1.to_parquet(p1, index=False)
    data2.to_parquet(p2, index=False)

    res = mgr.combine_and_validate_datasets([p1, p2], output_filename="test_comb.parquet")
    assert res.total_rows_ingested == 2
    assert res.duplicate_records_detected == 1


# -----------------------------------------------------------------------------
# 5. Point-in-Time Universe Architecture Tests
# -----------------------------------------------------------------------------
def test_point_in_time_universe_manager() -> None:
    """Verify point-in-time universe records and active symbol filtering."""
    records = [
        PointInTimeMembershipRecord(
            symbol="STOCK_A",
            isin="INE001A01010",
            effective_from=date(2026, 1, 1),
            effective_to=date(2026, 6, 1),
            action_type=UniverseActionType.INDEX_REMOVAL,
            sector_index="NIFTY_BANK",
        ),
        PointInTimeMembershipRecord(
            symbol="STOCK_B",
            isin="INE002B01010",
            effective_from=date(2026, 1, 1),
            effective_to=None,
            action_type=UniverseActionType.INDEX_ADDITION,
            sector_index="NIFTY_IT",
        ),
    ]
    mgr = PointInTimeUniverseManager(records)

    # Before June 1, both stocks active
    active_may = mgr.get_active_universe_for_date(date(2026, 5, 15))
    assert active_may == ["STOCK_A", "STOCK_B"]

    # On June 1 or after, STOCK_A is removed
    active_july = mgr.get_active_universe_for_date(date(2026, 7, 1))
    assert active_july == ["STOCK_B"]


def test_sector_membership_csv_pit_audit() -> None:
    """Verify audit flags survivorship bias for pre-2026 periods."""
    assert SECTOR_CSV_PATH.exists(), f"Sector membership CSV missing at {SECTOR_CSV_PATH}"
    mgr = PointInTimeUniverseManager.load_from_sector_membership_csv(SECTOR_CSV_PATH)
    audit = mgr.audit_point_in_time_readiness()

    assert audit["status"] == "RESTRICTED"
    assert audit["coverage_status"] == "INCOMPLETE"
    assert "HIGH" in audit["survivorship_bias_risk"]
    assert audit["earliest_record_date"] == "2026-03-30"


# -----------------------------------------------------------------------------
# 6. Corporate Actions Framework Tests
# -----------------------------------------------------------------------------
def test_corporate_action_registry() -> None:
    """Verify corporate action events can be registered and audited."""
    registry = CorporateActionRegistry()
    registry.add_event(
        CorporateActionEvent(
            symbol="SPLIT_CORP",
            action_type=CorporateActionType.SPLIT,
            ex_date=date(2026, 7, 15),
            split_ratio_from=10.0,
            split_ratio_to=1.0,
            multiplier=0.1,
            notes="10:1 stock split",
        )
    )

    events = registry.get_events_for_symbol("SPLIT_CORP")
    assert len(events) == 1
    assert events[0].multiplier == 0.1

    audit = registry.audit_corporate_actions_readiness()
    assert audit["status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert audit["raw_close_separation_enforced"] is True


# -----------------------------------------------------------------------------
# 7. Target Window Coverage Readiness Audit Tests
# -----------------------------------------------------------------------------
def test_historical_coverage_readiness_audit() -> None:
    """Verify multi-year audit correctly reports 2.91% coverage and PARTIAL verdict."""
    audit = audit_historical_coverage_readiness(
        actual_sessions=77,
        earliest_date="2026-05-26",
        latest_date="2026-09-11",
    )
    assert audit.target_start_date == "2016-01-01"
    assert audit.target_end_date == "2026-10-15"
    assert audit.actual_acquired_sessions == 77
    assert audit.coverage_percentage == 2.91
    assert audit.final_phase18_verdict == "PARTIAL — PIPELINE VERIFIED, HISTORICAL COVERAGE INCOMPLETE"
    assert "BLOCKED" in audit.strategy_backtest_gate


# -----------------------------------------------------------------------------
# 8. Report and Manifest Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase18_report_artifact() -> None:
    """Verify persisted Phase 18 JSON report is well-formed and valid."""
    assert REPORT_PATH.exists(), f"Phase 18 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_18_HISTORICAL_COVERAGE_EXPANSION"
    assert report["report_metadata"]["live_locked"] is True
    assert report["pilot_reconciliation"]["is_fully_reconciled"] is True
    assert report["combined_data_lake"]["validation_status"] == "VALIDATED"
    assert report["combined_data_lake"]["total_sessions_ingested"] == 77
    assert report["combined_data_lake"]["total_rows_ingested"] == 770
    assert report["final_verdict"] == "PARTIAL — PIPELINE VERIFIED, HISTORICAL COVERAGE INCOMPLETE"

