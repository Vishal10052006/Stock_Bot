"""Dedicated Unit & Regression Test Suite for Phase 44: Historical Constituency Gap Resolution & Daily Roster Certification."""
import datetime
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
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
    IndexReconstitutionEvent,
    Nifty50CoverageAndIntegrityAuditor,
    PointInTimeMembershipInterval,
    PointInTimeMembershipLookupAPI,
    PointInTimeUniverseLedger,
    ReconstitutionActionType,
    UniverseEvidenceStatus,
)
from research.data.nifty50_constituency_reconstruction import (
    LEDGER_V2_PATH,
    Nifty50FullConstituencyReconstructor,
)
from research.data.constituency_gap_resolution import (
    BASELINE_FILE,
    LEDGER_V1_PATH,
    LEDGER_V3_PATH,
    REPORT_V3_PATH,
    DailyRosterAssessment,
    DailyRosterCertificationStatus,
    Nifty50GapResolutionAndCertificationEngine,
    ResolvedEvidenceGap,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def engine() -> Nifty50GapResolutionAndCertificationEngine:
    return Nifty50GapResolutionAndCertificationEngine()


@pytest.fixture(scope="module")
def gap_report(engine: Nifty50GapResolutionAndCertificationEngine) -> dict:
    return engine.run_phase44_gap_resolution_and_certification()


# -----------------------------------------------------------------------------
# 1. Evidence-Gap Resolution and Unresolved-Source Behavior
# -----------------------------------------------------------------------------
def test_evidence_gap_resolution_and_unresolved_source_behavior(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify that gaps A, B, C, D are reconciled and gap E is retained as unresolved."""
    gaps = {g.gap_id: g for g in engine.resolved_gaps}

    # Gap A: VEDL / Cairn
    assert "GAP-A-VEDL-CAIRN" in gaps
    gap_a = gaps["GAP-A-VEDL-CAIRN"]
    assert gap_a.is_fully_resolved is True
    assert gap_a.resolution_status == "VERIFIED_AND_RECONCILED"
    assert "2017-05-26" in gap_a.reconciled_effective_dates
    assert "NSE/IND/PRS/2017-04-27" in gap_a.authoritative_source_references

    # Gap B: GRASIM restructuring
    assert "GAP-B-GRASIM-RESTRUCTURING" in gaps
    gap_b = gaps["GAP-B-GRASIM-RESTRUCTURING"]
    assert gap_b.is_fully_resolved is True
    assert gap_b.resolution_status == "VERIFIED_AND_RECONCILED"
    assert "2017-05-26" in gap_b.reconciled_effective_dates
    assert "2018-04-02" in gap_b.reconciled_effective_dates

    # Gap C: Tata Motors DVR
    assert "GAP-C-TATAMTRDVR-DUAL-CLASS" in gaps
    gap_c = gaps["GAP-C-TATAMTRDVR-DUAL-CLASS"]
    assert gap_c.is_fully_resolved is True
    assert gap_c.resolution_status == "VERIFIED_AND_RECONCILED"
    assert "2017-09-29" in gap_c.reconciled_effective_dates

    # Gap D: Bosch removal omission
    assert "GAP-D-BOSCHLTD-REMOVAL-OMISSION" in gaps
    gap_d = gaps["GAP-D-BOSCHLTD-REMOVAL-OMISSION"]
    assert gap_d.is_fully_resolved is True
    assert "2018-04-02" in gap_d.reconciled_effective_dates

    # Gap E: 2025 periodic review notices pending
    assert "GAP-E-YEAR-2025-CIRCULARS-PENDING" in gaps
    gap_e = gaps["GAP-E-YEAR-2025-CIRCULARS-PENDING"]
    assert gap_e.is_fully_resolved is False
    assert gap_e.resolution_status == "SOURCE_NOT_YET_OBTAINED"


# -----------------------------------------------------------------------------
# 2. Admission and Removal Effective-Date Boundaries
# -----------------------------------------------------------------------------
def test_admission_and_removal_effective_date_boundaries(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify half-open interval boundaries [effective_from, effective_to) for reconciled events."""
    intervals = engine.ledger.all_intervals()

    # Grasim: Active [2016-01-01, 2017-05-26) and [2018-04-02, 2026-10-15)
    grasim_intervals = [i for i in intervals if i.symbol == "GRASIM"]
    assert len(grasim_intervals) == 2
    int1, int2 = sorted(grasim_intervals, key=lambda x: x.effective_from)
    assert int1.effective_from == datetime.date(2016, 1, 1)
    assert int1.effective_to == datetime.date(2017, 5, 26)
    assert int2.effective_from == datetime.date(2018, 4, 2)
    assert int2.effective_to == TARGET_RESEARCH_END

    # Day before Grasim exclusion: active
    assert int1.contains(datetime.date(2017, 5, 25)) is True
    # Day of Grasim exclusion: inactive
    assert int1.contains(datetime.date(2017, 5, 26)) is False
    assert int2.contains(datetime.date(2017, 5, 26)) is False

    # Day before Grasim re-admission: inactive
    assert int1.contains(datetime.date(2018, 4, 1)) is False
    assert int2.contains(datetime.date(2018, 4, 1)) is False
    # Day of Grasim re-admission: active
    assert int2.contains(datetime.date(2018, 4, 2)) is True

    # Vedanta: Re-entry [2017-05-26, 2020-09-25)
    vedl_intervals = [i for i in intervals if i.symbol == "VEDL"]
    assert len(vedl_intervals) == 2  # Baseline [2016-01-01, 2016-04-01) and [2017-05-26, 2020-09-25)
    v1, v2 = sorted(vedl_intervals, key=lambda x: x.effective_from)
    assert v2.effective_from == datetime.date(2017, 5, 26)
    assert v2.effective_to == datetime.date(2020, 9, 25)
    assert v2.contains(datetime.date(2017, 5, 26)) is True
    assert v2.contains(datetime.date(2020, 9, 24)) is True
    assert v2.contains(datetime.date(2020, 9, 25)) is False

    # Tata Motors DVR: Active [2016-04-01, 2017-09-29)
    dvr_intervals = [i for i in intervals if i.symbol == "TATAMTRDVR"]
    assert len(dvr_intervals) == 1
    dvr = dvr_intervals[0]
    assert dvr.effective_from == datetime.date(2016, 4, 1)
    assert dvr.effective_to == datetime.date(2017, 9, 29)
    assert dvr.contains(datetime.date(2017, 9, 28)) is True
    assert dvr.contains(datetime.date(2017, 9, 29)) is False


# -----------------------------------------------------------------------------
# 3. Complete Versus Partial Daily-Roster Certification
# -----------------------------------------------------------------------------
def test_complete_versus_partial_daily_roster_certification(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify that dates in 2016-2024 (pre-09-30) are certified, and post-2024-09-30 are partial."""
    # Verified date in 2017
    a1 = engine.assess_date_level_roster_certification(datetime.date(2017, 6, 15))
    assert a1.certification_status == DailyRosterCertificationStatus.VERIFIED_COMPLETE
    assert a1.active_constituents_count == 51

    # Verified date in 2021
    a2 = engine.assess_date_level_roster_certification(datetime.date(2021, 6, 15))
    assert a2.certification_status == DailyRosterCertificationStatus.VERIFIED_COMPLETE
    assert a2.active_constituents_count == 50

    # Date in uncertified horizon (2025)
    a3 = engine.assess_date_level_roster_certification(datetime.date(2025, 6, 15))
    assert a3.certification_status == DailyRosterCertificationStatus.PARTIAL_EVIDENCE
    assert "2025 semi-annual notices remain SOURCE_NOT_YET_OBTAINED" in a3.notes

    # Out of scope date
    a4 = engine.assess_date_level_roster_certification(datetime.date(2015, 12, 31))
    assert a4.certification_status == DailyRosterCertificationStatus.SOURCE_NOT_YET_OBTAINED


# -----------------------------------------------------------------------------
# 4. Distinct Companies Versus Listed Securities
# -----------------------------------------------------------------------------
def test_distinct_companies_versus_listed_securities(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify distinction between securities count and distinct corporate entities."""
    # During dual-class period (2017-06-15): 51 securities representing 50 companies
    a_dvr = engine.assess_date_level_roster_certification(datetime.date(2017, 6, 15))
    assert a_dvr.active_constituents_count == 51
    assert a_dvr.distinct_companies_count == 50
    assert a_dvr.has_dual_class_security is True

    # Standard period (2019-06-15): 50 securities representing 50 companies
    a_std = engine.assess_date_level_roster_certification(datetime.date(2019, 6, 15))
    assert a_std.active_constituents_count == 50
    assert a_std.distinct_companies_count == 50
    assert a_std.has_dual_class_security is False


# -----------------------------------------------------------------------------
# 5. Dual-Class Constituent Handling
# -----------------------------------------------------------------------------
def test_dual_class_constituent_handling(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify TATAMTRDVR presence strictly bounded to 2016-04-01 through 2017-09-29."""
    # Before 2016-04-01
    assert engine.assess_date_level_roster_certification(datetime.date(2016, 3, 31)).has_dual_class_security is False
    # On start date
    assert engine.assess_date_level_roster_certification(datetime.date(2016, 4, 1)).has_dual_class_security is True
    # Day before end
    assert engine.assess_date_level_roster_certification(datetime.date(2017, 9, 28)).has_dual_class_security is True
    # On end date
    assert engine.assess_date_level_roster_certification(datetime.date(2017, 9, 29)).has_dual_class_security is False


# -----------------------------------------------------------------------------
# 6. Duplicate Events and Overlapping Intervals
# -----------------------------------------------------------------------------
def test_duplicate_events_and_overlapping_intervals(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify zero overlapping intervals across all 77 intervals in Ledger V3."""
    intervals = engine.ledger.all_intervals()
    assert len(intervals) == 77

    by_isin = {}
    for i in intervals:
        by_isin.setdefault(i.isin, []).append(i)

    for isin, isin_list in by_isin.items():
        sorted_ints = sorted(isin_list, key=lambda x: x.effective_from)
        for idx in range(len(sorted_ints) - 1):
            curr = sorted_ints[idx]
            nxt = sorted_ints[idx + 1]
            assert curr.effective_to <= nxt.effective_from, (
                f"Overlap detected for ISIN {isin}: [{curr.effective_from}, {curr.effective_to}) "
                f"overlaps [{nxt.effective_from}, {nxt.effective_to})"
            )


# -----------------------------------------------------------------------------
# 7. Symbol and ISIN Mapping Integrity
# -----------------------------------------------------------------------------
def test_symbol_and_isin_mapping_integrity(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify valid 12-char Indian ISINs and canonical pilot mappings."""
    intervals = engine.ledger.all_intervals()
    for i in intervals:
        assert len(i.isin) == 12, f"Invalid ISIN length: {i.isin}"
        assert i.isin.startswith("IN"), f"ISIN must start with 'IN': {i.isin}"

    for sym in CANONICAL_PILOT_SYMBOLS:
        sym_intervals = engine.ledger.get_intervals_for_symbol(sym)
        assert len(sym_intervals) >= 1
        for si in sym_intervals:
            assert si.isin == PILOT_ISIN_MAP[sym]


# -----------------------------------------------------------------------------
# 8. Conflicting Evidence Preservation
# -----------------------------------------------------------------------------
def test_conflicting_evidence_preservation() -> None:
    """Verify original source artifacts remain unmodified and their hashes match manifest."""
    assert RECONSTITUTION_MANIFEST.exists()
    with open(RECONSTITUTION_MANIFEST, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    for rec in mdata["records"]:
        fpath = REPO_ROOT / rec["relative_path"]
        assert fpath.exists(), f"Source file missing: {fpath}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == rec["sha256"], f"SHA mismatch on {rec['filename']}"


# -----------------------------------------------------------------------------
# 9. Prevention of Retroactive Membership Leakage
# -----------------------------------------------------------------------------
def test_prevention_of_retroactive_membership_leakage(engine: Nifty50GapResolutionAndCertificationEngine) -> None:
    """Verify admissions are not active retroactively and removals not active post-effective date."""
    intervals = engine.ledger.all_intervals()

    def is_active(sym: str, dt: datetime.date) -> bool:
        return any(i.symbol == sym and i.contains(dt) for i in intervals)

    # TITAN admitted 2018-04-02: must not be active in 2017
    assert is_active("TITAN", datetime.date(2017, 1, 15)) is False
    assert is_active("TITAN", datetime.date(2018, 4, 2)) is True

    # YESBANK excluded 2020-03-27: must not be active in 2021
    assert is_active("YESBANK", datetime.date(2020, 3, 26)) is True
    assert is_active("YESBANK", datetime.date(2020, 3, 27)) is False
    assert is_active("YESBANK", datetime.date(2021, 1, 15)) is False


# -----------------------------------------------------------------------------
# 10. Deterministic Reconstruction
# -----------------------------------------------------------------------------
def test_deterministic_reconstruction() -> None:
    """Verify that multiple engine runs produce identical intervals and event sets."""
    e1 = Nifty50GapResolutionAndCertificationEngine()
    e2 = Nifty50GapResolutionAndCertificationEngine()

    i1 = [(i.symbol, i.isin, i.effective_from, i.effective_to) for i in e1.ledger.all_intervals()]
    i2 = [(i.symbol, i.isin, i.effective_from, i.effective_to) for i in e2.ledger.all_intervals()]
    assert i1 == i2
    assert len(e1.ledger.all_events()) == len(e2.ledger.all_events())


# -----------------------------------------------------------------------------
# 11. Manifest Checksum Verification
# -----------------------------------------------------------------------------
def test_manifest_checksum_verification() -> None:
    """Verify that manifest.json contains at least 20 verified records."""
    with open(RECONSTITUTION_MANIFEST, "r", encoding="utf-8") as f:
        mdata = json.load(f)
    assert mdata["count"] >= 20
    assert len(mdata["records"]) >= 20


# -----------------------------------------------------------------------------
# 12. Compatibility with Phase 42 and Phase 43 Artifacts
# -----------------------------------------------------------------------------
def test_compatibility_with_phase42_and_phase43_artifacts() -> None:
    """Verify backward compatibility: V1 and V2 ledgers exist and pass their checks."""
    assert LEDGER_V1_PATH.exists()
    assert LEDGER_V2_PATH.exists()
    assert LEDGER_V3_PATH.exists()

    # V1 Auditor passes
    auditor_v1 = Nifty50CoverageAndIntegrityAuditor()
    rep_v1 = auditor_v1.run_phase42_audit()
    assert rep_v1["point_in_time_ledger_summary"]["pilot_10_continuous_membership_verified"] is True

    recon_v2 = Nifty50FullConstituencyReconstructor()
    rep_v2 = recon_v2.run_phase43_reconstruction()
    assert rep_v2["ledger_v2_summary"]["total_intervals_count"] in (76, 77, 81)


# -----------------------------------------------------------------------------
# 13. Session-Denominator and Muhurat Invariants
# -----------------------------------------------------------------------------
def test_session_denominator_and_muhurat_invariants(gap_report: dict) -> None:
    """Verify session counts, Muhurat separation, and Jan 2, 2026 resolution."""
    s = gap_report["known_data_conflict_audit"]["session_denominators"]
    assert s["consolidated_annual_partitions_sessions"] == 2664
    assert s["worklist_validated_sessions"] == 2665
    assert s["authoritative_denominator"] == 2665
    assert s["distinct_dates_in_data_lake"] == 2667
    assert s["raw_archives_on_disk"] == 2669
    assert s["frozen_phase25_denominator"] == 2666

    m = gap_report["known_data_conflict_audit"]["muhurat_sessions"]
    assert m["muhurat_sessions_count"] == 3
    assert m["segregation_status"] == "STRICTLY_SEGREGATED_FROM_REGULAR_DENOMINATOR"

    p = gap_report["known_data_conflict_audit"]["january_2_2026_partition_conflict"]
    assert p["authoritative_reliance_close"] == 1592.30
    assert p["legacy_reliance_close"] == 2901.50
    assert p["legacy_file_preserved_unchanged"] is True


# -----------------------------------------------------------------------------
# 14. Continued Research-Gate Blocking
# -----------------------------------------------------------------------------
def test_continued_research_gate_blocking(gap_report: dict) -> None:
    """Verify that the research gate remains strictly BLOCKED."""
    rg = gap_report["research_gate"]
    assert rg["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert rg["gate_status"] == "STRICTLY BLOCKED"
    assert rg["multi_year_backtesting_permitted"] is False
    assert rg["model_promotion_permitted"] is False
    assert "PARTIAL" in gap_report["final_verdict"]


# -----------------------------------------------------------------------------
# 15. Live-Lock, Phase 9 Model Hash, and Protected-Memory Invariants
# -----------------------------------------------------------------------------
def test_safety_invariants(gap_report: dict) -> None:
    """Verify LIVE_LOCKED = True, production model SHA-256 matches, and memory is untouched."""
    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert gap_report["report_metadata"]["live_locked"] is True

    assert PRODUCTION_MODEL_PATH.exists()
    actual_hash = hashlib.sha256(PRODUCTION_MODEL_PATH.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_MODEL_SHA256
    assert gap_report["report_metadata"]["production_model_verified"] is True

    res = subprocess.run(["git", "diff", "memory/long_term_memory.json"], capture_output=True, text=True, check=True)
    assert res.stdout.strip() == "", "memory/long_term_memory.json was modified!"
