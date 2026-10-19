"""Dedicated Unit & Regression Test Suite for Phase 43: Full Historical NIFTY 50 Constituency Reconstruction."""
import datetime
import hashlib
import json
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
    LEDGER_PATH,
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
    BASELINE_FILE,
    LEDGER_V2_PATH,
    REPORT_V2_PATH,
    ConstituencyCoverageMetric,
    EvidenceConflictResolution,
    EvidenceGapRecord,
    Nifty50FullConstituencyReconstructor,
    PointInTimeFullMembershipAPI,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def reconstructor() -> Nifty50FullConstituencyReconstructor:
    return Nifty50FullConstituencyReconstructor()


@pytest.fixture(scope="module")
def reconstruction_report(reconstructor: Nifty50FullConstituencyReconstructor) -> dict:
    return reconstructor.run_phase43_reconstruction()


# -----------------------------------------------------------------------------
# 1. Source Checksum and Provenance Validation
# -----------------------------------------------------------------------------
def test_source_checksum_and_provenance_validation() -> None:
    """Verify all 19 reconstitution source records match disk files and SHA-256."""
    assert RECONSTITUTION_MANIFEST.exists()
    with open(RECONSTITUTION_MANIFEST, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    records = manifest["records"]
    assert len(records) >= 19, f"Expected at least 19 records in manifest, found {len(records)}"

    for rec in records:
        fpath = REPO_ROOT / rec["relative_path"]
        assert fpath.exists(), f"Source file missing: {fpath}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == rec["sha256"], f"SHA-256 mismatch for {rec['filename']}"
        assert "doc_id" in rec
        assert "provenance" in rec
        assert "source_url" in rec


# -----------------------------------------------------------------------------
# 2. Reconstitution Effective-Date Semantics
# -----------------------------------------------------------------------------
def test_reconstitution_effective_date_semantics(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify announcement publication date precedes or equals effective date (no look-ahead)."""
    events = reconstructor.ledger.all_events()
    assert len(events) >= 100

    for ev in events:
        assert ev.announcement_date <= ev.effective_date, (
            f"Look-ahead violation in {ev.event_id}: pub {ev.announcement_date} > eff {ev.effective_date}"
        )
        assert ev.verification_status == UniverseEvidenceStatus.VERIFIED
        assert ev.action_type in (
            ReconstitutionActionType.INITIAL_CONSTITUENT,
            ReconstitutionActionType.ADDITION,
            ReconstitutionActionType.REMOVAL,
        )


# -----------------------------------------------------------------------------
# 3. Historical Admission and Removal Boundaries
# -----------------------------------------------------------------------------
def test_historical_admission_and_removal_boundaries(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify half-open interval boundaries [effective_from, effective_to) for admissions and exclusions."""
    api = reconstructor.lookup_api

    # BAJFINANCE: Admitted on 2017-09-29
    is_mem_before, _, _ = api.is_nifty50_member("BAJFINANCE", datetime.date(2017, 9, 28))
    is_mem_on, _, _ = api.is_nifty50_member("BAJFINANCE", datetime.date(2017, 9, 29))
    assert is_mem_before is False, "BAJFINANCE must not be active before admission date"
    assert is_mem_on is True, "BAJFINANCE must be active on admission date"

    # CAIRN: Baseline member, excluded on 2016-04-01
    is_mem_before_exc, _, _ = api.is_nifty50_member("CAIRN", datetime.date(2016, 3, 31))
    is_mem_on_exc, _, _ = api.is_nifty50_member("CAIRN", datetime.date(2016, 4, 1))
    assert is_mem_before_exc is True, "CAIRN must be active before exclusion date"
    assert is_mem_on_exc is False, "CAIRN must not be active on or after exclusion date"


# -----------------------------------------------------------------------------
# 4. Complete-Date 50-Member Count Validation
# -----------------------------------------------------------------------------
def test_complete_date_50_member_count_validation(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify active constituent count is exactly 50 at baseline and 51 during dual-class DVR period."""
    api = reconstructor.lookup_api

    # 2016-01-15: Baseline period (50 companies, 50 securities)
    syms_2016, count_2016, is_cert_2016, _ = api.get_active_constituents(datetime.date(2016, 1, 15))
    assert count_2016 == 50
    assert is_cert_2016 is True
    assert "TATAMTRDVR" not in syms_2016

    # 2017-06-15: Dual-class period (50 companies, 51 securities including TATAMTRDVR)
    syms_2017, count_2017, is_cert_2017, notes_2017 = api.get_active_constituents(datetime.date(2017, 6, 15))
    assert count_2017 == 51
    assert is_cert_2017 is True
    assert "TATAMTRDVR" in syms_2017
    assert "dual-class" in notes_2017


# -----------------------------------------------------------------------------
# 5. Missing-Date and Incomplete-Roster Handling
# -----------------------------------------------------------------------------
def test_missing_date_and_incomplete_roster_handling(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify fail-closed governance for out-of-scope dates and unverified symbols."""
    api = reconstructor.lookup_api

    # Date before horizon start
    is_mem, status, msg = api.is_nifty50_member("RELIANCE", datetime.date(2015, 12, 31))
    assert is_mem is False
    assert status == UniverseEvidenceStatus.OUT_OF_SCOPE

    # Date after horizon end
    is_mem_fut, status_fut, _ = api.is_nifty50_member("RELIANCE", datetime.date(2026, 10, 15))
    assert is_mem_fut is False
    assert status_fut == UniverseEvidenceStatus.OUT_OF_SCOPE

    # Unknown symbol
    is_mem_unk, status_unk, _ = api.is_nifty50_member("NONEXISTENT_STOCK", datetime.date(2020, 1, 1))
    assert is_mem_unk is False
    assert status_unk == UniverseEvidenceStatus.SOURCE_NOT_YET_OBTAINED


# -----------------------------------------------------------------------------
# 6. Conflicting Source Evidence
# -----------------------------------------------------------------------------
def test_conflicting_source_evidence(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify detection and resolution of the 2018-08-29 vs 2019-02-25 HINDPETRO conflict."""
    assert len(reconstructor.conflicts) >= 1
    hpcl_conflict = next((c for c in reconstructor.conflicts if c.symbol == "HINDPETRO"), None)
    assert hpcl_conflict is not None
    assert hpcl_conflict.is_resolved is True
    assert hpcl_conflict.authoritative_date == "2019-04-01"
    assert "NSE/IND/PRS/2018-08-29" in hpcl_conflict.conflicting_docs
    assert "NSE/IND/PRS/2019-02-25" in hpcl_conflict.conflicting_docs


# -----------------------------------------------------------------------------
# 7. Duplicate Constituent and Overlapping-Interval Detection
# -----------------------------------------------------------------------------
def test_duplicate_constituent_and_overlapping_interval_detection(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify that ledger intervals have zero overlapping ranges for any ISIN."""
    ledger = reconstructor.ledger
    intervals = ledger.all_intervals()

    by_isin = {}
    for i in intervals:
        by_isin.setdefault(i.isin, []).append(i)

    for isin, isin_intervals in by_isin.items():
        sorted_intervals = sorted(isin_intervals, key=lambda x: x.effective_from)
        for idx in range(len(sorted_intervals) - 1):
            curr = sorted_intervals[idx]
            nxt = sorted_intervals[idx + 1]
            assert curr.effective_to <= nxt.effective_from, (
                f"Overlap detected for ISIN {isin}: [{curr.effective_from}, {curr.effective_to}) "
                f"overlaps with [{nxt.effective_from}, {nxt.effective_to})"
            )

    # Adding an overlapping interval must raise ValueError
    with pytest.raises(ValueError, match="Overlapping interval detected"):
        test_ledger = PointInTimeUniverseLedger(index_id="NIFTY_50")
        test_ledger.add_interval(
            PointInTimeMembershipInterval(
                index_id="NIFTY_50",
                symbol="TEST",
                isin="INE000000001",
                effective_from=datetime.date(2020, 1, 1),
                effective_to=datetime.date(2022, 1, 1),
                verification_status=UniverseEvidenceStatus.VERIFIED,
                source_doc_ref="DOC1",
            )
        )
        test_ledger.add_interval(
            PointInTimeMembershipInterval(
                index_id="NIFTY_50",
                symbol="TEST",
                isin="INE000000001",
                effective_from=datetime.date(2021, 6, 1),
                effective_to=datetime.date(2023, 1, 1),
                verification_status=UniverseEvidenceStatus.VERIFIED,
                source_doc_ref="DOC2",
            )
        )


# -----------------------------------------------------------------------------
# 8. Symbol and ISIN Mapping Consistency
# -----------------------------------------------------------------------------
def test_symbol_and_isin_mapping_consistency(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify that all intervals have valid 12-character ISINs starting with 'IN'."""
    intervals = reconstructor.ledger.all_intervals()
    for i in intervals:
        assert len(i.isin) == 12, f"Invalid ISIN length for {i.symbol}: {i.isin}"
        assert i.isin.startswith("IN"), f"ISIN must start with 'IN': {i.isin}"

    # Verify all pilot symbols map to canonical pilot ISINs
    for sym in CANONICAL_PILOT_SYMBOLS:
        sym_intervals = reconstructor.ledger.get_intervals_for_symbol(sym)
        assert len(sym_intervals) >= 1
        for si in sym_intervals:
            assert si.isin == PILOT_ISIN_MAP[sym]


# -----------------------------------------------------------------------------
# 9. Prevention of Retroactive Membership Leakage
# -----------------------------------------------------------------------------
def test_prevention_of_retroactive_membership_leakage(reconstructor: Nifty50FullConstituencyReconstructor) -> None:
    """Verify later additions are not active before admission, and exclusions not active after removal."""
    api = reconstructor.lookup_api

    # ADANIENT added 2022-09-30: must not be active in 2018 or 2020
    is_mem_2018, _, _ = api.is_nifty50_member("ADANIENT", datetime.date(2018, 5, 10))
    is_mem_2020, _, _ = api.is_nifty50_member("ADANIENT", datetime.date(2020, 5, 10))
    assert is_mem_2018 is False
    assert is_mem_2020 is False

    # BEL added 2024-09-30: must not be active in 2022
    is_mem_bel, _, _ = api.is_nifty50_member("BEL", datetime.date(2022, 1, 15))
    assert is_mem_bel is False

    # BHEL excluded 2017-03-31: must not be active in 2019
    is_mem_bhel, _, _ = api.is_nifty50_member("BHEL", datetime.date(2019, 1, 15))
    assert is_mem_bhel is False


# -----------------------------------------------------------------------------
# 10. Deterministic Reconstruction from the Same Source Evidence
# -----------------------------------------------------------------------------
def test_deterministic_reconstruction() -> None:
    """Verify running reconstruction repeatedly yields identical intervals and hashes."""
    r1 = Nifty50FullConstituencyReconstructor()
    r2 = Nifty50FullConstituencyReconstructor()

    int1 = [(i.symbol, i.isin, i.effective_from, i.effective_to) for i in r1.ledger.all_intervals()]
    int2 = [(i.symbol, i.isin, i.effective_from, i.effective_to) for i in r2.ledger.all_intervals()]
    assert int1 == int2
    assert len(r1.ledger.all_events()) == len(r2.ledger.all_events())


# -----------------------------------------------------------------------------
# 11. Preservation of Phase 42 Ledger Compatibility
# -----------------------------------------------------------------------------
def test_preservation_of_phase42_ledger_compatibility() -> None:
    """Verify Phase 42 V1 ledger is preserved on disk and passes its auditor checks."""
    assert LEDGER_PATH.exists()
    assert LEDGER_V2_PATH.exists()

    # V1 auditor still operates correctly
    auditor_v1 = Nifty50CoverageAndIntegrityAuditor()
    report_v1 = auditor_v1.run_phase42_audit()
    assert report_v1["point_in_time_ledger_summary"]["pilot_10_continuous_membership_verified"] is True


# -----------------------------------------------------------------------------
# 12. Preservation of Session-Denominator and Muhurat Invariants
# -----------------------------------------------------------------------------
def test_preservation_of_session_denominator_and_muhurat_invariants(reconstruction_report: dict) -> None:
    """Verify official session accounting, Muhurat segregation, and Jan 2, 2026 conflict resolution."""
    integ = reconstruction_report["known_data_conflict_audit"]
    s = integ["session_denominators"]

    assert s["consolidated_annual_partitions_sessions"] == 2664
    assert s["worklist_validated_sessions"] == 2665
    assert s["authoritative_denominator"] == 2665
    assert s["distinct_dates_in_data_lake"] == 2667
    assert s["raw_archives_on_disk"] == 2669
    assert s["frozen_phase25_denominator"] == 2666
    assert s["april_29_2019_holiday_verified"] is True

    # Muhurat sessions strictly segregated
    m = integ["muhurat_sessions"]
    assert m["muhurat_sessions_count"] == 3
    assert m["segregation_status"] == "STRICTLY_SEGREGATED_FROM_REGULAR_DENOMINATOR"

    # January 2, 2026 legacy partition conflict
    p = integ["january_2_2026_partition_conflict"]
    assert p["authoritative_reliance_close"] == 1592.30
    assert p["legacy_reliance_close"] == 2901.50
    assert p["raw_archive_reliance_close"] == 1592.30
    assert p["legacy_file_preserved_unchanged"] is True


# -----------------------------------------------------------------------------
# 13. Continued Blocking of the Research-Readiness Gate
# -----------------------------------------------------------------------------
def test_continued_blocking_of_research_gate(reconstruction_report: dict) -> None:
    """Verify research gate remains strictly BLOCKED and does not permit backtesting."""
    rg = reconstruction_report["research_gate"]
    assert rg["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert rg["gate_status"] == "STRICTLY BLOCKED"
    assert rg["multi_year_backtesting_permitted"] is False
    assert rg["model_promotion_permitted"] is False
    assert len(rg["blocking_reasons"]) >= 3
    assert "PARTIAL" in reconstruction_report["final_verdict"]


# -----------------------------------------------------------------------------
# 14. Live-Lock, Production-Model Hash, and Protected-Memory Invariants
# -----------------------------------------------------------------------------
def test_safety_invariants(reconstruction_report: dict) -> None:
    """Verify LIVE_LOCKED = True, production model SHA-256 matches, and memory is untouched."""
    # LIVE_LOCKED
    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert reconstruction_report["report_metadata"]["live_locked"] is True

    # Production Model SHA-256
    assert PRODUCTION_MODEL_PATH.exists()
    actual_hash = hashlib.sha256(PRODUCTION_MODEL_PATH.read_bytes()).hexdigest()
    assert actual_hash == EXPECTED_MODEL_SHA256
    assert reconstruction_report["report_metadata"]["production_model_verified"] is True

    # Protected memory file
    import subprocess
    res = subprocess.run(["git", "diff", "memory/long_term_memory.json"], capture_output=True, text=True, check=True)
    assert res.stdout.strip() == "", "memory/long_term_memory.json was modified!"
