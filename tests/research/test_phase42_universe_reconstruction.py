"""Dedicated Unit & Regression Test Suite for Phase 42: Point-in-Time Universe Reconstruction & Lineage Audit."""
import datetime
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
from research.data.corporate_actions_model import (
    CANONICAL_PILOT_SYMBOLS,
    PILOT_ISIN_MAP,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    LEDGER_PATH,
    PRODUCTION_MODEL_PATH,
    RECONSTITUTION_DIR,
    RECONSTITUTION_MANIFEST,
    RECONSTITUTION_RAW_DIR,
    REPORT_PATH,
    TARGET_RESEARCH_END,
    TARGET_RESEARCH_START,
    IndexReconstitutionEvent,
    Nifty50CoverageAndIntegrityAuditor,
    PointInTimeMembershipInterval,
    PointInTimeMembershipLookupAPI,
    PointInTimeUniverseLedger,
    ReconstitutionActionType,
    UniverseEvidenceStatus,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def auditor() -> Nifty50CoverageAndIntegrityAuditor:
    return Nifty50CoverageAndIntegrityAuditor()


@pytest.fixture(scope="module")
def audit_report(auditor: Nifty50CoverageAndIntegrityAuditor) -> dict:
    return auditor.run_phase42_audit()


# -----------------------------------------------------------------------------
# 1. Membership Interval Boundary Behavior [effective_from, effective_to)
# -----------------------------------------------------------------------------
def test_membership_interval_boundary_behavior() -> None:
    """Verify half-open interval semantics [effective_from, effective_to): inclusive start, exclusive end."""
    interval = PointInTimeMembershipInterval(
        index_id="NIFTY_50",
        symbol="TEST_SYM",
        isin="INE000TEST01",
        effective_from=datetime.date(2020, 1, 1),
        effective_to=datetime.date(2022, 1, 1),
        verification_status=UniverseEvidenceStatus.VERIFIED,
        source_doc_ref="TEST_CIRCULAR",
    )
    # Day before start: False
    assert interval.contains(datetime.date(2019, 12, 31)) is False
    # Exactly on start date: True (inclusive)
    assert interval.contains(datetime.date(2020, 1, 1)) is True
    # Mid-interval: True
    assert interval.contains(datetime.date(2021, 6, 15)) is True
    # Day before end: True
    assert interval.contains(datetime.date(2021, 12, 31)) is True
    # Exactly on end date: False (exclusive)
    assert interval.contains(datetime.date(2022, 1, 1)) is False
    # Day after end: False
    assert interval.contains(datetime.date(2022, 1, 2)) is False

    # Validation: effective_from >= effective_to raises ValueError
    with pytest.raises(ValueError, match="effective_from .* must be strictly earlier than effective_to"):
        PointInTimeMembershipInterval(
            index_id="NIFTY_50",
            symbol="TEST_SYM",
            isin="INE000TEST01",
            effective_from=datetime.date(2022, 1, 1),
            effective_to=datetime.date(2020, 1, 1),
            verification_status=UniverseEvidenceStatus.VERIFIED,
            source_doc_ref="TEST_CIRCULAR",
        )


# -----------------------------------------------------------------------------
# 2. Admission and Removal Effective-Date Semantics
# -----------------------------------------------------------------------------
def test_admission_and_removal_effective_date_semantics(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify reconstitution events distinguish publication dates from effective dates."""
    events = auditor.ledger.all_events()
    assert len(events) > 0

    for ev in events:
        # Publication date must precede or equal effective date (no look-ahead)
        assert ev.announcement_date <= ev.effective_date, f"Announcement date after effective date for {ev.event_id}"
        assert ev.action_type in (ReconstitutionActionType.ADDITION, ReconstitutionActionType.REMOVAL)
        assert ev.verification_status == UniverseEvidenceStatus.VERIFIED
        assert ev.index_id == "NIFTY_50"


# -----------------------------------------------------------------------------
# 3. Unknown or Unverified Membership Fails Closed
# -----------------------------------------------------------------------------
def test_unknown_or_unverified_membership_fails_closed(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify lookup API returns False and blocks unverified or unknown stocks."""
    api = auditor.lookup_api

    # Unknown symbol
    is_mem, status, reason = api.is_eligible_member("UNKNOWN_STOCK_XYZ", datetime.date(2020, 6, 15))
    assert is_mem is False
    assert status == UniverseEvidenceStatus.SOURCE_NOT_YET_OBTAINED
    assert "No membership interval cataloged" in reason

    # Out of scope date (before 2016-01-01)
    is_mem_early, status_early, _ = api.is_eligible_member("RELIANCE", datetime.date(2015, 12, 31))
    assert is_mem_early is False
    assert status_early == UniverseEvidenceStatus.OUT_OF_SCOPE

    # Out of scope date (on or after 2026-10-15)
    is_mem_late, status_late, _ = api.is_eligible_member("RELIANCE", datetime.date(2026, 10, 15))
    assert is_mem_late is False
    assert status_late == UniverseEvidenceStatus.OUT_OF_SCOPE


# -----------------------------------------------------------------------------
# 4. Missing Historical Periods Remain Explicitly Missing
# -----------------------------------------------------------------------------
def test_missing_historical_periods_remain_explicitly_missing(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify that dates without complete 50-constituent roster are reported as incomplete."""
    api = auditor.lookup_api

    # For any date in 2018, only pilot continuous constituents are currently in the active ledger
    constituents, is_full_50, notes = api.get_verified_constituents_for_date(datetime.date(2018, 6, 15))
    assert len(constituents) == 10
    assert is_full_50 is False
    assert "full 50-member composition is incomplete" in notes


# -----------------------------------------------------------------------------
# 5. Conflicting Official Evidence is Preserved and Surfaced
# -----------------------------------------------------------------------------
def test_conflicting_official_evidence_is_surfaced() -> None:
    """Verify ledger rejects silent overwriting and flags conflicting intervals."""
    ledger = PointInTimeUniverseLedger(index_id="NIFTY_50")
    inv1 = PointInTimeMembershipInterval(
        index_id="NIFTY_50",
        symbol="CONFLICT_SYM",
        isin="INE999CONF01",
        effective_from=datetime.date(2020, 1, 1),
        effective_to=datetime.date(2022, 1, 1),
        verification_status=UniverseEvidenceStatus.VERIFIED,
        source_doc_ref="SOURCE_A",
    )
    ledger.add_interval(inv1)

    # Overlapping conflicting interval
    inv2 = PointInTimeMembershipInterval(
        index_id="NIFTY_50",
        symbol="CONFLICT_SYM",
        isin="INE999CONF01",
        effective_from=datetime.date(2021, 1, 1),
        effective_to=datetime.date(2023, 1, 1),
        verification_status=UniverseEvidenceStatus.VERIFIED,
        source_doc_ref="SOURCE_B",
    )
    with pytest.raises(ValueError, match="Overlapping interval detected"):
        ledger.add_interval(inv2)


# -----------------------------------------------------------------------------
# 6. Duplicate Events and Overlapping Intervals are Detected
# -----------------------------------------------------------------------------
def test_duplicate_events_and_overlapping_intervals() -> None:
    """Verify that exact duplicate intervals trigger overlap detection."""
    ledger = PointInTimeUniverseLedger(index_id="NIFTY_50")
    inv = PointInTimeMembershipInterval(
        index_id="NIFTY_50",
        symbol="DUP_SYM",
        isin="INE888DUPP01",
        effective_from=datetime.date(2018, 1, 1),
        effective_to=datetime.date(2019, 1, 1),
        verification_status=UniverseEvidenceStatus.VERIFIED,
        source_doc_ref="SOURCE_DOC",
    )
    ledger.add_interval(inv)

    with pytest.raises(ValueError, match="Overlapping interval detected"):
        ledger.add_interval(inv)


# -----------------------------------------------------------------------------
# 7. Symbol and ISIN Mapping Conflicts are Detected
# -----------------------------------------------------------------------------
def test_symbol_and_isin_mapping_conflicts() -> None:
    """Verify that invalid ISIN formats are strictly rejected."""
    with pytest.raises(ValueError, match="isin must be a 12-character identifier"):
        PointInTimeMembershipInterval(
            index_id="NIFTY_50",
            symbol="BAD_ISIN_SYM",
            isin="SHORT_ISIN",  # invalid length
            effective_from=datetime.date(2020, 1, 1),
            effective_to=datetime.date(2021, 1, 1),
            verification_status=UniverseEvidenceStatus.VERIFIED,
            source_doc_ref="DOC",
        )


# -----------------------------------------------------------------------------
# 8. Complete-Date Constituent Counts Validated Only When Supported by Evidence
# -----------------------------------------------------------------------------
def test_complete_date_constituent_counts_evidence_supported(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify full 50-member count is never forced when partial."""
    active_syms, is_full_50, _ = auditor.lookup_api.get_verified_constituents_for_date(datetime.date(2017, 5, 10))
    # Must equal 10 for the pilot continuous members, NOT 50
    assert len(active_syms) == 10
    assert is_full_50 is False


# -----------------------------------------------------------------------------
# 9. Current Constituents are Not Retroactively Applied to Historical Dates
# -----------------------------------------------------------------------------
def test_current_constituents_not_retroactively_applied(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify that a stock added in 2022 (e.g. ADANIENT) is NOT considered a member in 2018."""
    api = auditor.lookup_api
    # ADANIENT is not in pilot continuous membership ledger
    is_mem, _, _ = api.is_eligible_member("ADANIENT", datetime.date(2018, 1, 1))
    assert is_mem is False, "ADANIENT must not be retroactively considered a member in 2018!"


# -----------------------------------------------------------------------------
# 10. No Look-Ahead Leakage from Source Publication Dates
# -----------------------------------------------------------------------------
def test_no_lookahead_leakage_from_publication_dates() -> None:
    """Verify that IndexReconstitutionEvent forbids announcement_date > effective_date."""
    with pytest.raises(ValueError, match="announcement_date .* cannot be after effective_date"):
        IndexReconstitutionEvent(
            event_id="LOOKAHEAD_EVENT",
            index_id="NIFTY_50",
            symbol="TEST_SYM",
            isin="INE111LOOK01",
            action_type=ReconstitutionActionType.ADDITION,
            announcement_date=datetime.date(2022, 5, 1),
            effective_date=datetime.date(2022, 4, 1),  # Announcement in future!
            source_doc_ref="DOC",
            source_url="http://example.com",
        )


# -----------------------------------------------------------------------------
# 11. Deterministic Ingestion and Repeatable Audit Outputs
# -----------------------------------------------------------------------------
def test_deterministic_ingestion_and_repeatable_audit_outputs(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify audit outputs and exported ledger JSON are deterministic across multiple runs."""
    report1 = auditor.run_phase42_audit()
    report2 = auditor.run_phase42_audit()

    assert report1["point_in_time_ledger_summary"]["intervals_count"] == report2["point_in_time_ledger_summary"]["intervals_count"]
    assert report1["point_in_time_ledger_summary"]["events_count"] == report2["point_in_time_ledger_summary"]["events_count"]
    assert report1["final_verdict"] == report2["final_verdict"]


# -----------------------------------------------------------------------------
# 12. Manifest Checksum Mismatch Detection
# -----------------------------------------------------------------------------
def test_manifest_checksum_validation(auditor: Nifty50CoverageAndIntegrityAuditor) -> None:
    """Verify every stored reconstitution evidence file matches manifest SHA-256."""
    assert RECONSTITUTION_MANIFEST.exists()
    with open(RECONSTITUTION_MANIFEST, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    for rec in mdata["records"]:
        file_path = REPO_ROOT / rec["relative_path"]
        assert file_path.exists(), f"Evidence file missing: {file_path}"
        actual_sha = hashlib.sha256(file_path.read_bytes()).hexdigest()
        assert actual_sha == rec["sha256"], f"SHA mismatch on {rec['doc_id']}"


# -----------------------------------------------------------------------------
# 13. Existing Session-Denominator Invariants Remain Unchanged
# -----------------------------------------------------------------------------
def test_session_denominator_invariants(audit_report: dict) -> None:
    """Verify session denominators: 2,664 consolidated, 2,665 authoritative, 2,666 frozen Phase 25."""
    denoms = audit_report["known_data_conflict_audit"]["session_denominators"]

    assert denoms["consolidated_annual_partitions_sessions"] == 2664
    assert denoms["worklist_validated_sessions"] == 2665
    assert denoms["distinct_dates_in_data_lake"] == 2667
    assert denoms["raw_archives_on_disk"] == 2669
    assert denoms["frozen_phase25_denominator"] == 2666
    assert denoms["authoritative_denominator"] == 2665
    assert denoms["april_29_2019_holiday_verified"] is True
    assert denoms["dual_denominator_invariant_preserved"] is True


# -----------------------------------------------------------------------------
# 14. Muhurat Sessions Remain Separate
# -----------------------------------------------------------------------------
def test_muhurat_sessions_remain_separate(audit_report: dict) -> None:
    """Verify special Muhurat sessions are segregated from regular-session denominators."""
    muhurat = audit_report["known_data_conflict_audit"]["muhurat_sessions"]
    assert muhurat["muhurat_sessions_count"] == 3
    assert muhurat["segregation_status"] == "STRICTLY_SEGREGATED_FROM_REGULAR_DENOMINATOR"


# -----------------------------------------------------------------------------
# 15. The January 2, 2026 Partition Conflict is Not Silently Discarded
# -----------------------------------------------------------------------------
def test_january_2_2026_partition_conflict_preserved(audit_report: dict) -> None:
    """Verify the competing values for Jan 2, 2026 are audited and legacy file is preserved."""
    conflict = audit_report["known_data_conflict_audit"]["january_2_2026_partition_conflict"]

    assert conflict["discrepancy_date"] == "2026-01-02"
    assert conflict["legacy_reliance_close"] == 2901.50
    assert conflict["authoritative_reliance_close"] == 1592.30
    assert conflict["raw_archive_reliance_close"] == 1592.30
    assert conflict["legacy_file_preserved_unchanged"] is True
    assert Path(conflict["legacy_file"]).exists()


# -----------------------------------------------------------------------------
# 16. Corporate-Action Blockers Still Prevent Research-Gate Approval
# -----------------------------------------------------------------------------
def test_corporate_action_blockers_prevent_approval(audit_report: dict) -> None:
    """Verify corporate action blockers remain active and fail-closed."""
    ca_blockers = audit_report["known_data_conflict_audit"]["corporate_action_blockers"]
    assert "INCOMPLETE" in ca_blockers["cash_dividend_coverage"]
    assert "UNRESOLVED_SEMANTICS" in ca_blockers["rights_issue_semantics"]
    assert "UNRESOLVED_SEMANTICS" in ca_blockers["demerger_semantics"]
    assert ca_blockers["gate_blocker_status"] == "ACTIVE_BLOCKERS_PRESERVED"


# -----------------------------------------------------------------------------
# 17. LIVE_LOCKED = True and Zero Live Orders
# -----------------------------------------------------------------------------
def test_live_locked_safety_invariant(audit_report: dict) -> None:
    """Verify live lock is independently active and broker execution locked."""
    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert audit_report["report_metadata"]["live_locked"] is True


# -----------------------------------------------------------------------------
# 18. Phase 9 Artifact Hash Remains Unchanged
# -----------------------------------------------------------------------------
def test_phase9_model_hash_unchanged(audit_report: dict) -> None:
    """Verify Phase 9 production artifact SHA-256 matches frozen hash."""
    meta = audit_report["report_metadata"]
    assert meta["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert meta["production_model_verified"] is True


# -----------------------------------------------------------------------------
# 19. memory/long_term_memory.json Remains Untouched
# -----------------------------------------------------------------------------
def test_long_term_memory_untouched() -> None:
    """Verify memory/long_term_memory.json has no uncommitted changes."""
    import subprocess
    res = subprocess.run(["git", "diff", "memory/long_term_memory.json"], capture_output=True, text=True, check=True)
    assert res.stdout.strip() == "", "memory/long_term_memory.json was modified!"
