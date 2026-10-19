"""Phase 45 Test Suite: 2024–2026 NIFTY 50 Reconstitution Evidence Completion & Final Roster Audit.

Tests all 13 governance, integrity, and reconstruction requirements:
1. Reconstitution Notice Ingestion & Provenance (22 manifest records)
2. Effective Date & Boundary Semantics for 2025 Reconstitutions
3. 2026 February Review Zero-Change Semantics
4. Session Discrepancy Reconciliation (193 -> 194 in 2026; 2,665 total)
5. 100% Daily Roster Certification across all 2,665 Exchange Sessions
6. Listed Securities vs Distinct Companies (50/50 standard, 51/50 dual-class)
7. Non-Overlapping Intervals & ISIN Integrity
8. Prevention of Retroactive Membership Leakage
9. Deterministic Ledger Reconstruction
10. Backward Compatibility across V1, V2, V3, and V4 Ledgers
11. Data Lake Invariants & Muhurat Segregation
12. Fail-Closed Research Gate Enforcement (RAW_UNADJUSTED_RESTRICTED)
13. Repository Safety Invariants & Model Checksum Preservation
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
from typing import Dict, Any

import pytest

from research.data.corporate_actions_model import (
    CANONICAL_PILOT_SYMBOLS,
    PILOT_ISIN_MAP,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
    RECONSTITUTION_DIR,
    RECONSTITUTION_MANIFEST,
    RECONSTITUTION_RAW_DIR,
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
    PointInTimeMembershipInterval,
    PointInTimeUniverseLedger,
    UniverseEvidenceStatus,
)
from research.data.constituency_gap_resolution import (
    DailyRosterAssessment,
    DailyRosterCertificationStatus,
)
from research.data.final_roster_audit import (
    LEDGER_V1_PATH,
    LEDGER_V2_PATH,
    LEDGER_V3_PATH,
    LEDGER_V4_PATH,
    REPORT_V4_PATH,
    Nifty50FinalRosterAuditEngine,
    PointInTimeMembershipAPIV4,
    SessionDiscrepancyReconciliation,
)


@pytest.fixture(scope="module")
def audit_engine() -> Nifty50FinalRosterAuditEngine:
    return Nifty50FinalRosterAuditEngine()


@pytest.fixture(scope="module")
def audit_report(audit_engine: Nifty50FinalRosterAuditEngine) -> Dict[str, Any]:
    return audit_engine.run_phase45_final_roster_audit()


# -----------------------------------------------------------------------------
# 1. Reconstitution Notice Ingestion & Provenance
# -----------------------------------------------------------------------------
def test_reconstitution_notice_ingestion_and_manifest_provenance() -> None:
    """Verify that manifest contains exactly 22 verified records with valid hashes."""
    assert RECONSTITUTION_MANIFEST.exists()
    with open(RECONSTITUTION_MANIFEST, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    assert mdata["count"] == 22
    assert len(mdata["records"]) == 22

    # Check the two new 2025 records
    doc_ids = {r["doc_id"]: r for r in mdata["records"]}
    assert "NSE/IND/PRS/2025-02-20" in doc_ids
    assert "NSE/IND/PRS/2025-08-20" in doc_ids

    # Validate that every single file exists and matches on-disk SHA-256
    for rec in mdata["records"]:
        file_path = Path(rec["relative_path"])
        assert file_path.exists(), f"File {file_path} missing from disk"
        actual_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert actual_sha == rec["sha256"], f"SHA mismatch for {file_path}"


# -----------------------------------------------------------------------------
# 2. Effective Date & Boundary Semantics for 2025 Reviews
# -----------------------------------------------------------------------------
def test_effective_date_and_boundary_semantics_2025(audit_engine: Nifty50FinalRosterAuditEngine) -> None:
    """Verify boundary transitions on 2025-03-28 and 2025-09-30."""
    api = audit_engine.lookup_api

    # March 2025 Review: eff 2025-03-28 (+JIOFIN, +ZOMATO; -BPCL, -BRITANNIA)
    d_before_mar = datetime.date(2025, 3, 27)
    d_eff_mar = datetime.date(2025, 3, 28)

    # BPCL & BRITANNIA active before, inactive on/after
    is_bpcl_before, _, _ = api.is_nifty50_member("BPCL", d_before_mar)
    is_bpcl_eff, _, _ = api.is_nifty50_member("BPCL", d_eff_mar)
    assert is_bpcl_before is True
    assert is_bpcl_eff is False

    is_brit_before, _, _ = api.is_nifty50_member("BRITANNIA", d_before_mar)
    is_brit_eff, _, _ = api.is_nifty50_member("BRITANNIA", d_eff_mar)
    assert is_brit_before is True
    assert is_brit_eff is False

    # JIOFIN & ZOMATO inactive before, active on/after
    is_jio_before, _, _ = api.is_nifty50_member("JIOFIN", d_before_mar)
    is_jio_eff, _, _ = api.is_nifty50_member("JIOFIN", d_eff_mar)
    assert is_jio_before is False
    assert is_jio_eff is True

    is_zom_before, _, _ = api.is_nifty50_member("ZOMATO", d_before_mar)
    is_zom_eff, _, _ = api.is_nifty50_member("ZOMATO", d_eff_mar)
    assert is_zom_before is False
    assert is_zom_eff is True

    # September 2025 Review: eff 2025-09-30 (+INDIGO, +MAXHEALTH; -HEROMOTOCO, -INDUSINDBK)
    d_before_sep = datetime.date(2025, 9, 29)
    d_eff_sep = datetime.date(2025, 9, 30)

    is_hero_before, _, _ = api.is_nifty50_member("HEROMOTOCO", d_before_sep)
    is_hero_eff, _, _ = api.is_nifty50_member("HEROMOTOCO", d_eff_sep)
    assert is_hero_before is True
    assert is_hero_eff is False

    is_indus_before, _, _ = api.is_nifty50_member("INDUSINDBK", d_before_sep)
    is_indus_eff, _, _ = api.is_nifty50_member("INDUSINDBK", d_eff_sep)
    assert is_indus_before is True
    assert is_indus_eff is False

    is_indi_before, _, _ = api.is_nifty50_member("INDIGO", d_before_sep)
    is_indi_eff, _, _ = api.is_nifty50_member("INDIGO", d_eff_sep)
    assert is_indi_before is False
    assert is_indi_eff is True

    is_maxh_before, _, _ = api.is_nifty50_member("MAXHEALTH", d_before_sep)
    is_maxh_eff, _, _ = api.is_nifty50_member("MAXHEALTH", d_eff_sep)
    assert is_maxh_before is False
    assert is_maxh_eff is True


# -----------------------------------------------------------------------------
# 3. 2026 February Review Zero-Change Semantics
# -----------------------------------------------------------------------------
def test_2026_february_review_zero_change_semantics(audit_engine: Nifty50FinalRosterAuditEngine) -> None:
    """Verify that 2026-03-30 review produced zero roster changes."""
    api = audit_engine.lookup_api
    d_before = datetime.date(2026, 3, 27)
    d_eff = datetime.date(2026, 3, 30)

    syms_before, count_before, cert_before, _ = api.get_active_constituents(d_before)
    syms_eff, count_eff, cert_eff, _ = api.get_active_constituents(d_eff)

    assert count_before == 50
    assert count_eff == 50
    assert cert_before is True
    assert cert_eff is True
    assert set(syms_before) == set(syms_eff)


# -----------------------------------------------------------------------------
# 4. Session Discrepancy Reconciliation
# -----------------------------------------------------------------------------
def test_session_discrepancy_reconciliation(audit_report: dict) -> None:
    """Verify that the 193 vs 194 session count in 2026 is reconciled."""
    recon = audit_report["session_discrepancy_reconciliation"]
    assert recon["discrepancy_id"] == "DISCREPANCY-2026-SESSION-COUNT"
    assert recon["reported_phase44_count"] == 193
    assert recon["authoritative_worklist_count"] == 194
    assert recon["authoritative_lake_count"] == 194
    assert recon["is_fully_reconciled"] is True
    assert "cur <= TARGET_RESEARCH_END" in recon["reconciliation_resolution"]

    # In annual breakdown, 2026 exchange sessions must be exactly 194
    assert audit_report["annual_session_breakdown"]["2026"]["total_exchange_sessions"] == 194
    assert audit_report["annual_session_breakdown"]["2026"]["certified_exchange_sessions"] == 194


# -----------------------------------------------------------------------------
# 5. 100% Daily Roster Certification across all 2,665 Exchange Sessions
# -----------------------------------------------------------------------------
def test_100_percent_daily_roster_certification(audit_report: dict) -> None:
    """Verify that 100% of all 2,665 exchange sessions are certified complete."""
    cert = audit_report["daily_roster_certification_summary"]
    assert cert["total_exchange_sessions_assessed"] == 2665
    assert cert["certified_complete_exchange_sessions"] == 2665
    assert cert["partial_exchange_sessions"] == 0
    assert cert["exchange_sessions_certification_pct"] == 100.0
    assert cert["certification_outcome"] == "100_PERCENT_CERTIFIED"

    assert cert["total_calendar_days_assessed"] == 3941
    assert cert["certified_complete_calendar_days"] == 3941
    assert cert["partial_calendar_days"] == 0
    assert cert["calendar_days_certification_pct"] == 100.0


# -----------------------------------------------------------------------------
# 6. Listed Securities vs Distinct Companies
# -----------------------------------------------------------------------------
def test_listed_securities_versus_distinct_companies(audit_engine: Nifty50FinalRosterAuditEngine) -> None:
    """Verify 50/50 for standard periods and 51/50 for dual-class TATAMTRDVR period."""
    # Standard baseline
    a_base = audit_engine.assess_date_level_roster_certification(datetime.date(2016, 2, 1))
    assert a_base.active_constituents_count == 50
    assert a_base.distinct_companies_count == 50
    assert a_base.has_dual_class_security is False
    assert a_base.certification_status == DailyRosterCertificationStatus.VERIFIED_COMPLETE

    # Dual-class period: 2016-04-01 to 2017-09-28
    a_dvr = audit_engine.assess_date_level_roster_certification(datetime.date(2017, 1, 15))
    assert a_dvr.active_constituents_count == 51
    assert a_dvr.distinct_companies_count == 50
    assert a_dvr.has_dual_class_security is True
    assert a_dvr.certification_status == DailyRosterCertificationStatus.VERIFIED_COMPLETE

    # Post dual-class exclusion
    a_post_dvr = audit_engine.assess_date_level_roster_certification(datetime.date(2017, 10, 15))
    assert a_post_dvr.active_constituents_count == 50
    assert a_post_dvr.distinct_companies_count == 50
    assert a_post_dvr.has_dual_class_security is False
    assert a_post_dvr.certification_status == DailyRosterCertificationStatus.VERIFIED_COMPLETE

    # 2026 horizon end
    a_end = audit_engine.assess_date_level_roster_certification(datetime.date(2026, 10, 15))
    assert a_end.active_constituents_count == 50
    assert a_end.distinct_companies_count == 50
    assert a_end.certification_status == DailyRosterCertificationStatus.VERIFIED_COMPLETE


# -----------------------------------------------------------------------------
# 7. Non-Overlapping Intervals & ISIN Integrity
# -----------------------------------------------------------------------------
def test_non_overlapping_intervals_and_isin_integrity(audit_engine: Nifty50FinalRosterAuditEngine) -> None:
    """Verify that ledger intervals have zero overlapping ranges for any ISIN and valid formats."""
    intervals_by_isin: Dict[str, list] = {}
    for i in audit_engine.ledger.all_intervals():
        assert len(i.isin) == 12, f"Invalid ISIN length: {i.isin}"
        assert i.isin.startswith("IN"), f"ISIN must start with 'IN': {i.isin}"
        intervals_by_isin.setdefault(i.isin, []).append(i)

    for isin, intervals in intervals_by_isin.items():
        sorted_ints = sorted(intervals, key=lambda x: x.effective_from)
        for idx in range(len(sorted_ints) - 1):
            curr = sorted_ints[idx]
            nxt = sorted_ints[idx + 1]
            assert curr.effective_to <= nxt.effective_from, (
                f"Overlap detected for ISIN {isin}: [{curr.effective_from}, {curr.effective_to}) "
                f"overlaps with [{nxt.effective_from}, {nxt.effective_to})"
            )


# -----------------------------------------------------------------------------
# 8. Prevention of Retroactive Membership Leakage
# -----------------------------------------------------------------------------
def test_prevention_of_retroactive_membership_leakage(audit_engine: Nifty50FinalRosterAuditEngine) -> None:
    """Verify that securities are never active before admission or after removal."""
    api = audit_engine.lookup_api

    # JIOFIN added on 2025-03-28: must not be active in 2024
    is_mem, _, _ = api.is_nifty50_member("JIOFIN", datetime.date(2024, 12, 1))
    assert is_mem is False

    # ZOMATO added on 2025-03-28: must not be active in 2023
    is_mem, _, _ = api.is_nifty50_member("ZOMATO", datetime.date(2023, 6, 1))
    assert is_mem is False

    # INDIGO added on 2025-09-30: must not be active in early 2025
    is_mem, _, _ = api.is_nifty50_member("INDIGO", datetime.date(2025, 5, 1))
    assert is_mem is False

    # MAXHEALTH added on 2025-09-30: must not be active in 2024
    is_mem, _, _ = api.is_nifty50_member("MAXHEALTH", datetime.date(2024, 9, 1))
    assert is_mem is False

    # BPCL removed on 2025-03-28: must not be active in 2026
    is_mem, _, _ = api.is_nifty50_member("BPCL", datetime.date(2026, 1, 10))
    assert is_mem is False

    # HEROMOTOCO removed on 2025-09-30: must not be active in 2026
    is_mem, _, _ = api.is_nifty50_member("HEROMOTOCO", datetime.date(2026, 5, 1))
    assert is_mem is False


# -----------------------------------------------------------------------------
# 9. Deterministic Ledger Reconstruction
# -----------------------------------------------------------------------------
def test_deterministic_reconstruction() -> None:
    """Verify that consecutive engine instances produce identical intervals and JSON exports."""
    engine1 = Nifty50FinalRosterAuditEngine()
    engine2 = Nifty50FinalRosterAuditEngine()

    ints1 = engine1.ledger.all_intervals()
    ints2 = engine2.ledger.all_intervals()

    assert len(ints1) == len(ints2) == 81

    for i1, i2 in zip(ints1, ints2):
        assert i1.symbol == i2.symbol
        assert i1.isin == i2.isin
        assert i1.effective_from == i2.effective_from
        assert i1.effective_to == i2.effective_to
        assert i1.verification_status == i2.verification_status


# -----------------------------------------------------------------------------
# 10. Backward Compatibility across V1, V2, V3, and V4 Ledgers
# -----------------------------------------------------------------------------
def test_backward_compatibility_v1_v2_v3_v4() -> None:
    """Verify that all four versioned ledger artifacts exist on disk and have valid JSON."""
    for p in [LEDGER_V1_PATH, LEDGER_V2_PATH, LEDGER_V3_PATH, LEDGER_V4_PATH]:
        assert p.exists(), f"Ledger path missing: {p}"
        data = json.loads(p.read_text(encoding="utf-8"))
        assert "intervals" in data
        assert len(data["intervals"]) > 0

    data_v4 = json.loads(LEDGER_V4_PATH.read_text(encoding="utf-8"))
    assert len(data_v4["intervals"]) == 81


# -----------------------------------------------------------------------------
# 11. Data Lake Invariants & Muhurat Segregation
# -----------------------------------------------------------------------------
def test_data_lake_invariants_and_muhurat_segregation(audit_report: dict) -> None:
    """Verify repository denominators, Muhurat segregation, and Jan 2, 2026 resolution."""
    s = audit_report["known_data_conflict_audit"]["session_denominators"]
    assert s["consolidated_annual_partitions_sessions"] == 2664
    assert s["worklist_validated_sessions"] == 2665
    assert s["authoritative_denominator"] == 2665
    assert s["frozen_phase25_denominator"] == 2666
    assert s["distinct_dates_in_data_lake"] == 2667
    assert s["raw_archives_on_disk"] == 2669
    assert s["april_29_2019_holiday_verified"] is True

    m = audit_report["known_data_conflict_audit"]["muhurat_sessions"]
    assert m["muhurat_sessions_count"] == 3
    assert m["segregation_status"] == "STRICTLY_SEGREGATED_FROM_REGULAR_DENOMINATOR"

    p = audit_report["known_data_conflict_audit"]["january_2_2026_partition_conflict"]
    assert p["legacy_reliance_close"] == 2901.50
    assert p["authoritative_reliance_close"] == 1592.30
    assert p["raw_archive_reliance_close"] == 1592.30
    assert p["legacy_file_preserved_unchanged"] is True


# -----------------------------------------------------------------------------
# 12. Fail-Closed Research Gate Enforcement
# -----------------------------------------------------------------------------
def test_research_gate_enforcement(audit_report: dict) -> None:
    """Verify fail-closed research gate remains strictly blocked."""
    gate = audit_report["research_gate_protection"]
    assert gate["gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_clearance_authorized"] is False
    assert gate["enforcement_action"] == "STRICTLY_BLOCKED"
    assert "corporate-action price adjustment certification remains incomplete" in gate["blocking_rationale"]


# -----------------------------------------------------------------------------
# 13. Safety Invariants & Model Checksum Preservation
# -----------------------------------------------------------------------------
def test_safety_invariants_and_model_checksum(audit_report: dict) -> None:
    """Verify LIVE_LOCKED = True, zero broker orders, and Phase 9 model checksum."""
    safety = audit_report["safety_invariants"]
    assert safety["live_locked_enforced"] is True
    assert safety["live_broker_orders_submitted"] == 0
    assert safety["long_term_memory_modified"] is False

    prod_model = audit_report["production_model_verification"]
    assert prod_model["verified"] is True
    assert prod_model["expected_sha256"] == EXPECTED_MODEL_SHA256

    # Verify directly against physical file on disk
    model_bytes = PRODUCTION_MODEL_PATH.read_bytes()
    disk_sha = hashlib.sha256(model_bytes).hexdigest()
    assert disk_sha == EXPECTED_MODEL_SHA256

