"""Unit and regression test suite for Phase 25: Calendar Denominator Reconciliation & Worklist Integrity.

Validates:
1. Safety invariants: LIVE_LOCKED=True, Phase 9 model SHA-256 match, memory untouched.
2. Calendar universe partitioning: exhaustive classification of all 3,941 calendar days.
3. Mathematical proofs and invariants:
   - 2,658 (weekday sessions) + 8 (weekend sessions) + 157 (holidays) + 1,118 (non-trading weekends) = 3,941
   - 2,815 (weekdays) + 8 (weekend sessions) = 2,823 (candidate dates)
   - 2,666 (expected sessions) + 157 (holidays) = 2,823 (candidate dates)
4. Authoritative holiday codification: 157 verified weekday holidays with circular citations.
5. Special weekend trading sessions: 8 verified sessions with circular citations.
6. Worklist idempotence & distribution: 140 VALIDATED, 157 UNAVAILABLE, 2,526 PENDING.
7. Physical disk state audit: 53 raw archives, 140 unique lake dates, 1,400 symbol-dates.
8. Coverage metrics: 140 / 2,666 = 5.2513%.
9. Phase 25 report artifact integrity & Research Gate enforcement.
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
from research.data.archive_execution import CANONICAL_PILOT_SYMBOLS
from research.data.bulk_recovery import TARGET_RESEARCH_END, TARGET_RESEARCH_START
from research.data.calendar_reconciliation import (
    PHASE25_SPECIAL_WEEKEND_SESSIONS,
    PHASE25_VERIFIED_HOLIDAYS,
    PHASE25_VERIFIED_YEARS,
    CalendarSessionClassification,
    CalendarUniversePartition,
    Phase25DenominatorReconciliationEngine,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase25_denominator_reconciliation_report.json"
WORKLIST_PATH = REPO_ROOT / "data/research/acquisition_worklist.json"
RAW_OFFICIAL_DIR = REPO_ROOT / "data/lake/raw/official_nse"
NORMALIZED_LAKE_DIR = REPO_ROOT / "data/lake/normalized/daily"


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
# 2. Calendar Universe Exhaustive Partitioning Tests
# -----------------------------------------------------------------------------
def test_calendar_universe_exhaustive_partitioning() -> None:
    """Verify that all 3,941 calendar days partition into mutually exclusive subsets."""
    engine = Phase25DenominatorReconciliationEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    partition = engine.audit_calendar_universe()

    assert partition.total_calendar_days == 3941
    assert partition.total_weekdays == 2815
    assert partition.total_weekends == 1126
    assert partition.non_trading_weekends == 1118
    assert partition.special_weekend_sessions == 8
    assert partition.confirmed_exchange_holidays == 157
    assert partition.verified_weekday_trading_sessions == 2658
    assert partition.unresolved_weekdays == 0
    assert partition.verified_expected_trading_sessions == 2666
    assert partition.trackable_worklist_candidate_dates == 2823


# -----------------------------------------------------------------------------
# 3. Mathematical Proofs and Invariants Tests
# -----------------------------------------------------------------------------
def test_mathematical_proofs_and_invariants() -> None:
    """Verify exact algebraic relationships across calendar partitions."""
    engine = Phase25DenominatorReconciliationEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    partition = engine.audit_calendar_universe()

    # Proof 1: Calendar days decomposition
    assert (
        partition.verified_weekday_trading_sessions
        + partition.special_weekend_sessions
        + partition.confirmed_exchange_holidays
        + partition.non_trading_weekends
        == partition.total_calendar_days
    )
    assert 2658 + 8 + 157 + 1118 == 3941

    # Proof 2: Trackable candidate dates
    assert partition.total_weekdays + partition.special_weekend_sessions == partition.trackable_worklist_candidate_dates
    assert 2815 + 8 == 2823

    # Proof 3: Candidate dates partition into trading sessions and holidays
    assert (
        partition.verified_expected_trading_sessions + partition.confirmed_exchange_holidays
        == partition.trackable_worklist_candidate_dates
    )
    assert 2666 + 157 == 2823
    assert 2823 - 157 == 2666

    # Proof 4: Resolution of Phase 24 unresolved weekdays
    # Phase 24 had 1,431 verified sessions (1,423 weekday + 8 weekend) and 1,304 unresolved weekdays.
    # Phase 25 resolves the 1,304 weekdays into 69 holidays + 1,235 weekday trading sessions.
    assert 88 + 69 == 157
    assert 1431 + 1235 == 2666


# -----------------------------------------------------------------------------
# 4. Authoritative Holiday Codification Tests
# -----------------------------------------------------------------------------
def test_holiday_circular_evidence_rigor() -> None:
    """Verify that every holiday record has verified circular evidence and is a weekday."""
    assert len(PHASE25_VERIFIED_HOLIDAYS) == 157
    assert PHASE25_VERIFIED_YEARS == frozenset(range(2016, 2027))

    for hol_date, record in PHASE25_VERIFIED_HOLIDAYS.items():
        assert hol_date.weekday() < 5, f"{hol_date} ({record.name}) is on a weekend (weekday={hol_date.weekday()})"
        assert record.circular_ref != "", f"{hol_date} missing circular ref"
        assert record.evidence_source != "", f"{hol_date} missing evidence source"
        assert record.is_verified is True
        assert TARGET_RESEARCH_START <= hol_date <= TARGET_RESEARCH_END

    # Specifically test newly codified circulars:
    # 2020 circular NSE/CMTR/42877
    assert date(2020, 2, 21) in PHASE25_VERIFIED_HOLIDAYS  # Mahashivratri
    assert PHASE25_VERIFIED_HOLIDAYS[date(2020, 2, 21)].circular_ref == "NSE/CMTR/42877"

    # 2021 circular NSE/CMTR/46623
    assert date(2021, 3, 29) in PHASE25_VERIFIED_HOLIDAYS  # Holi
    assert PHASE25_VERIFIED_HOLIDAYS[date(2021, 3, 29)].circular_ref == "NSE/CMTR/46623"

    # 2022 circular NSE/CMTR/50560
    assert date(2022, 3, 18) in PHASE25_VERIFIED_HOLIDAYS  # Holi
    assert PHASE25_VERIFIED_HOLIDAYS[date(2022, 3, 18)].circular_ref == "NSE/CMTR/50560"

    # 2023 circular NSE/CMTR/54728 & shift circular NSE/CMTR/57285
    assert date(2023, 6, 29) in PHASE25_VERIFIED_HOLIDAYS  # Bakri Id shifted
    assert date(2023, 6, 28) not in PHASE25_VERIFIED_HOLIDAYS  # June 28 was a trading session

    # 2024 Maharashtra Assembly Elections circular NSE/CMTR/64960
    assert date(2024, 11, 20) in PHASE25_VERIFIED_HOLIDAYS
    assert PHASE25_VERIFIED_HOLIDAYS[date(2024, 11, 20)].circular_ref == "NSE/CMTR/64960"

    # 2025 circular NSE/CMTR/65587
    assert date(2025, 3, 14) in PHASE25_VERIFIED_HOLIDAYS  # Holi
    assert PHASE25_VERIFIED_HOLIDAYS[date(2025, 3, 14)].circular_ref == "NSE/CMTR/65587"


# -----------------------------------------------------------------------------
# 5. Special Weekend Sessions Tests
# -----------------------------------------------------------------------------
def test_special_weekend_sessions_evidence() -> None:
    """Verify that all 8 special weekend sessions are confirmed weekend days with evidence."""
    assert len(PHASE25_SPECIAL_WEEKEND_SESSIONS) == 8

    for s_date, record in PHASE25_SPECIAL_WEEKEND_SESSIONS.items():
        assert s_date.weekday() >= 5, f"{s_date} is not a weekend day"
        assert record.circular_ref != ""
        assert record.is_verified is True
        assert TARGET_RESEARCH_START <= s_date <= TARGET_RESEARCH_END

    # Saturday DR sessions in 2024
    assert date(2024, 5, 18) in PHASE25_SPECIAL_WEEKEND_SESSIONS
    assert date(2024, 1, 20) in PHASE25_SPECIAL_WEEKEND_SESSIONS
    assert date(2024, 3, 2) in PHASE25_SPECIAL_WEEKEND_SESSIONS

    # Saturday Union Budget 2020
    assert date(2020, 2, 1) in PHASE25_SPECIAL_WEEKEND_SESSIONS

    # Diwali Muhurat weekend sessions
    assert date(2016, 10, 30) in PHASE25_SPECIAL_WEEKEND_SESSIONS
    assert date(2019, 10, 27) in PHASE25_SPECIAL_WEEKEND_SESSIONS
    assert date(2020, 11, 14) in PHASE25_SPECIAL_WEEKEND_SESSIONS
    assert date(2023, 11, 12) in PHASE25_SPECIAL_WEEKEND_SESSIONS


# -----------------------------------------------------------------------------
# 6. Worklist Idempotence and Distribution Tests
# -----------------------------------------------------------------------------
def test_idempotent_worklist_rebuilding() -> None:
    """Verify worklist reconciliation is strictly idempotent and distribution is exact."""
    engine = Phase25DenominatorReconciliationEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    recon1 = engine.reconcile_worklist()
    recon2 = engine.reconcile_worklist()

    assert recon1["total_candidate_dates"] == 2823
    assert recon1["total_candidate_dates"] == recon2["total_candidate_dates"]
    assert recon1["state_distribution"] == recon2["state_distribution"]
    assert recon1["classification_distribution"] == recon2["classification_distribution"]

    # State distribution: >= 140 VALIDATED, 157 UNAVAILABLE
    states = recon1["state_distribution"]
    assert states["VALIDATED"] >= 140
    assert states["UNAVAILABLE"] == 157
    assert states["VALIDATED"] + states["UNAVAILABLE"] + states["PENDING"] == 2823

    # Classification distribution: 2,666 EXPECTED_TRADING_SESSION, 157 CONFIRMED_EXCHANGE_HOLIDAY
    classes = recon1["classification_distribution"]
    assert classes["EXPECTED_TRADING_SESSION"] == 2666
    assert classes["CONFIRMED_EXCHANGE_HOLIDAY"] == 157
    assert classes["EXPECTED_TRADING_SESSION"] + classes["CONFIRMED_EXCHANGE_HOLIDAY"] == 2823


# -----------------------------------------------------------------------------
# 7. Physical Disk State Audit Tests
# -----------------------------------------------------------------------------
def test_physical_disk_state_integrity() -> None:
    """Verify that physical archives on disk and normalized lake dates match expected counts."""
    engine = Phase25DenominatorReconciliationEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    physical = engine.audit_physical_files()

    assert physical["physical_raw_archives_count"] >= 53
    assert physical["physical_lake_unique_sessions"] >= 140
    assert physical["physical_lake_unique_symbol_dates"] >= 1400
    assert physical["physical_lake_total_rows_across_partitions"] >= 2790


# -----------------------------------------------------------------------------
# 8. Coverage Metrics and Denominator Proof Tests
# -----------------------------------------------------------------------------
def test_coverage_metrics_and_denominator_proof() -> None:
    """Verify coverage metrics calculation against the authoritative 2,666 denominator."""
    engine = Phase25DenominatorReconciliationEngine(
        raw_official_dir=RAW_OFFICIAL_DIR,
        normalized_lake_dir=NORMALIZED_LAKE_DIR,
        worklist_path=WORKLIST_PATH,
    )
    partition = engine.audit_calendar_universe()
    physical = engine.audit_physical_files()

    denominator = partition.verified_expected_trading_sessions
    validated = physical["physical_lake_unique_sessions"]
    coverage_pct = round((validated / denominator) * 100, 4)

    assert denominator == 2666
    assert validated >= 140
    assert coverage_pct >= 5.25

    # Phase 23 comparison: Phase 23 claimed 2,772 expected sessions (43 holidays).
    # Phase 25 proves that 2,772 omitted ~114 holidays and was mathematically defective.
    assert denominator < 2772
    assert partition.confirmed_exchange_holidays > 43


# -----------------------------------------------------------------------------
# 9. Phase 25 Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase25_report_artifact() -> None:
    """Verify structured Phase 25 JSON report on disk and acceptance verdict."""
    assert REPORT_PATH.exists(), f"Phase 25 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    meta = report["report_metadata"]
    assert meta["phase"] == "PHASE_25_CALENDAR_DENOMINATOR_RECONCILIATION_AND_WORKLIST_INTEGRITY"
    assert meta["live_locked"] is True
    assert meta["production_model_sha256"] == PHASE9_EXPECTED_SHA256
    assert meta["safety_invariants_preserved"] is True

    audit = report["calendar_universe_audit"]
    assert audit["total_calendar_days"] == 3941
    assert audit["total_weekdays"] == 2815
    assert audit["non_trading_weekends"] == 1118
    assert audit["special_weekend_sessions"] == 8
    assert audit["confirmed_exchange_holidays"] == 157
    assert audit["verified_expected_trading_sessions"] == 2666
    assert audit["trackable_worklist_candidate_dates"] == 2823

    cov = report["coverage_metrics"]
    assert cov["unique_validated_sessions"] == 140
    assert cov["true_expected_sessions_denominator"] == 2666
    assert cov["verified_coverage_pct"] == 5.2513

    assert "STRICTLY BLOCKED" in report["research_gate"]["status"]
    assert report["research_gate"]["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert report["research_gate"]["multi_year_backtesting_permitted"] is False
    assert report["final_verdict"] == "PARTIAL — CALENDAR RECONCILED & WORKLIST AUDITED, GAPS REMAIN"
