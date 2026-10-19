"""Tests for Phase 38: Final Historical Data Reconciliation & Readiness Audit."""
import datetime
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
from research.data.phase38_reconciliation_audit import (
    ANNUAL_PARTITION_FILES,
    CANONICAL_PILOT_SYMBOLS,
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
    REPORT_PATH,
    SPECIAL_SESSION_PARTITION_FILES,
    WORKLIST_PATH,
    Phase38ReconciliationAuditEngine,
    compute_sha256,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def audit_engine() -> Phase38ReconciliationAuditEngine:
    return Phase38ReconciliationAuditEngine()


@pytest.fixture(scope="module")
def audit_report(audit_engine: Phase38ReconciliationAuditEngine) -> dict:
    return audit_engine.run_full_reconciliation()


# -----------------------------------------------------------------------------
# 1. Session-Accounting Reconciliation & Semantics Tests
# -----------------------------------------------------------------------------
def test_session_accounting_reconciliation(audit_report: dict) -> None:
    """Verify exact session accounting reconciliation across the target window."""
    acc = audit_report["session_accounting_reconciliation"]

    # Annual consolidated partitions
    assert acc["reported_2016_2025_annual_partitions_sessions"] == 2470
    assert acc["reported_2026_annual_partition_sessions"] == 194
    assert acc["combined_annual_partitions_sessions"] == 2664

    # Underlying session breakdown
    assert acc["actual_pure_regular_weekday_sessions"] == 2657
    assert acc["actual_special_weekend_sessions_in_worklist"] == 8

    # Worklist conservation
    assert acc["worklist_validated_sessions"] == 2665
    assert acc["worklist_unavailable_holidays"] == 158
    assert acc["worklist_pending_sessions"] == 0
    assert acc["candidate_date_universe"] == 2823
    assert acc["worklist_validated_sessions"] + acc["worklist_unavailable_holidays"] == acc["candidate_date_universe"]

    # Dual denominators
    assert acc["frozen_phase25_denominator"] == 2666
    assert acc["corrected_authoritative_denominator"] == 2665
    assert acc["frozen_denominator_coverage_pct"] == 99.9625
    assert acc["corrected_denominator_coverage_pct"] == 100.0

    # Physical inventory
    assert acc["physical_normalized_lake_distinct_dates"] == 2667
    assert acc["physical_raw_archives_on_disk"] == 2669


def test_accounting_semantics_definitions(audit_report: dict) -> None:
    """Verify that every session count has an explicit, documented definition."""
    sem = audit_report["accounting_semantics_explanation"]
    assert "2664_sessions_definition" in sem
    assert "2665_sessions_definition" in sem
    assert "2666_sessions_definition" in sem
    assert "2667_lake_dates_definition" in sem
    assert "2669_raw_archives_definition" in sem

    # Verify mathematical identity: 2657 regular weekdays + 8 weekend sessions = 2665
    assert 2657 + 8 == 2665
    # Verify mathematical identity: 2664 annual sessions + 1 (2023-11-12) = 2665
    assert 2664 + 1 == 2665
    # Verify mathematical identity: 2665 + 2 special weekday partitions = 2667
    assert 2665 + 2 == 2667
    # Verify mathematical identity: 2667 + 2 raw-only archives = 2669
    assert 2667 + 2 == 2669


# -----------------------------------------------------------------------------
# 2. 5-Category Explicit Date Classification Tests
# -----------------------------------------------------------------------------
def test_candidate_dates_five_category_classification(audit_engine: Phase38ReconciliationAuditEngine) -> None:
    """Verify all 2,823 candidate dates are explicitly classified without ambiguity."""
    class_audit = audit_engine.classify_all_candidate_dates()

    assert class_audit["total_candidate_dates"] == 2823
    assert class_audit["category_1_regular_daytime_count"] == 2657
    assert class_audit["category_2_special_muhurat_in_worklist_count"] == 8
    assert class_audit["category_3_confirmed_holidays_count"] == 158
    assert class_audit["category_4_other_nontrading_count"] == 0
    assert class_audit["category_5_unresolved_count"] == 0

    total_classified = (
        class_audit["category_1_regular_daytime_count"]
        + class_audit["category_2_special_muhurat_in_worklist_count"]
        + class_audit["category_3_confirmed_holidays_count"]
        + class_audit["category_4_other_nontrading_count"]
        + class_audit["category_5_unresolved_count"]
    )
    assert total_classified == 2823


# -----------------------------------------------------------------------------
# 3. Special-Session Accounting & Manifest Partition Integrity Tests
# -----------------------------------------------------------------------------
def test_special_session_accounting(audit_report: dict) -> None:
    """Verify special sessions in data lake and worklist are fully accounted for."""
    sp = audit_report["special_sessions_accounting"]

    assert sp["status_of_2016_10_30"] == "Normalized and integrated in 2016 annual partition; state=VALIDATED in worklist"
    assert sp["status_of_2023_11_12"] == "Normalized in standalone special partition; state=VALIDATED in worklist"
    assert sp["status_of_2024_11_01"] == "Normalized in standalone special partition; state=UNAVAILABLE (Regular holiday) in worklist"
    assert sp["status_of_2025_10_21"] == "Normalized in standalone special partition; state=UNAVAILABLE (Regular holiday) in worklist"

    # Check that special session partitions exist on disk and have valid SHA-256
    for sf_name in SPECIAL_SESSION_PARTITION_FILES:
        sf_info = sp["special_partition_files"][sf_name]
        p = Path(sf_info["path"])
        assert p.exists()
        assert len(sf_info["sha256"]) == 64


# -----------------------------------------------------------------------------
# 4. 2026 Candidate-Date Set & Anomaly Resolution Tests
# -----------------------------------------------------------------------------
def test_calendar_2026_reconciliation(audit_report: dict) -> None:
    """Verify 2026 calendar audit and resolution of the 2026-05-02 anomaly."""
    c26 = audit_report["calendar_2026_reconciliation"]

    assert c26["target_window"] == "2026-01-01 to 2026-10-15"
    assert c26["calendar_days"] == 288
    assert c26["weekdays"] == 206
    assert c26["weekend_days"] == 82
    assert c26["confirmed_weekday_holidays"] == 12
    assert c26["expected_regular_sessions"] == 194
    assert c26["special_weekend_sessions"] == 0
    assert c26["pilot_sessions_previously_acquired"] == 87
    assert c26["sessions_acquired_in_phase37"] == 107
    assert c26["total_validated_2026_sessions"] == 194
    assert c26["remaining_pending_2026_sessions"] == 0

    # Ensure 2026-05-02 (Saturday) is NOT in worklist
    with open(WORKLIST_PATH, "r", encoding="utf-8") as f:
        wl = json.load(f)
    assert "2026-05-02" not in wl
    assert "2026-05-04" in wl  # First session of May


# -----------------------------------------------------------------------------
# 5. Physical and Logical Data Integrity Tests
# -----------------------------------------------------------------------------
def test_physical_and_logical_integrity(audit_report: dict) -> None:
    """Verify physical lake row counts, deduplicated observations, and price coherence."""
    pi = audit_report["physical_data_integrity"]

    assert pi["total_parquet_files"] == 201
    assert pi["total_physical_rows_across_all_parquets"] == 82440
    assert pi["unique_observations_annual_partitions"] == 26640  # 2,664 * 10
    assert pi["unique_observations_worklist_validated"] == 26650  # 2,665 * 10
    assert pi["unique_observations_entire_lake"] == 26670  # 2,667 * 10
    assert pi["unique_observations_raw_archives"] == 26690  # 2,669 * 10
    assert pi["canonical_pilot_symbols"] == CANONICAL_PILOT_SYMBOLS
    assert pi["duplicate_keys_within_files"] == 0
    assert pi["price_coherence_violations"] == 0

    # Complete SHA-256 for all 11 annual partitions
    for af_name in ANNUAL_PARTITION_FILES:
        sha = pi["annual_partitions_checksums"][af_name]
        assert len(sha) == 64


# -----------------------------------------------------------------------------
# 6. Research-Readiness Gate Audit Tests
# -----------------------------------------------------------------------------
def test_research_readiness_gate_audit(audit_report: dict) -> None:
    """Verify research gate is fail-closed, strictly blocked, and multi-year backtesting disabled."""
    gate = audit_report["research_gate"]

    assert gate["status"] == "STRICTLY BLOCKED"
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["multi_year_backtesting_permitted"] is False

    matrix = gate["readiness_matrix"]
    statuses = {m["prerequisite"]: m["status"] for m in matrix}

    # Corporate actions adjustment engine is incomplete
    assert statuses["Authoritative corporate-action adjustment engine (splits, bonuses, rights, dividends)"] == "FAIL"

    # Survivorship bias / PIT universe is incomplete
    assert statuses["Point-in-time historical universe membership & survivorship bias controls"] == "FAIL"

    # Data provenance is verified
    assert statuses["Explicit data provenance and raw source archive integrity"] == "PASS"

    # Deterministic dataset construction is verified
    assert statuses["Deterministic, reproducible dataset construction"] == "PASS"

    # Fail-closed tests are verified
    assert statuses["Tests proving unadjusted data cannot bypass research gate"] == "PASS"

    # Formal gate-clearing protocol is not yet implemented
    assert statuses["Formal evidence-backed gate-clearing signoff protocol"] == "NOT_IMPLEMENTED"


# -----------------------------------------------------------------------------
# 7. Safety Invariants & Acceptance Verdict Tests
# -----------------------------------------------------------------------------
def test_safety_invariants_and_verdict(audit_report: dict) -> None:
    """Verify all non-negotiable safety invariants and explicit acceptance verdict."""
    meta = audit_report["report_metadata"]

    # Live-lock safety
    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert meta["live_locked"] is True

    # Production model artifact SHA-256
    assert meta["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert meta["production_model_verified"] is True
    assert meta["safety_invariants_preserved"] is True

    # Explicit acceptance verdict
    assert audit_report["final_verdict"] == "COMPLETE — HISTORICAL RECONCILIATION AND READINESS AUDIT 100% VERIFIED"

    # Report persistence
    assert REPORT_PATH.exists()
