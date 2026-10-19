"""Phase 48 Dedicated Test Suite: Remaining Cash-Dividend Primary Evidence Acquisition & Coverage Closure.

Tests all 12 validation requirements from Phase 48:
1. Deterministic acquisition-worklist generation and groupings (by symbol, year, event type)
2. Event-to-source mapping integrity and completeness
3. Multiple events supported by one document (1-to-many relationship, e.g. TCS 2023-01-16 interim + special)
4. Multiple documents supporting one event (many-to-1 relationship, e.g. TCS 2020-10-14 company outcome + NSE circular)
5. Actual on-disk SHA-256 checksum verification against updated manifest
6. Missing source and discrepancy resolution behavior without guessing (preserving catalog vs primary values)
7. Event-date semantic separation (announcement, ex, record, payment dates distinct)
8. Duplicate-event protection and unique stable identifiers across all 262 records
9. Preservation of prior source provenance (all 21 Phase 47 manifest filings preserved)
10. Fail-closed research-gate behavior under partial coverage (RAW_UNADJUSTED_RESTRICTED, STRICTLY_BLOCKED)
11. Preservation of raw data, frozen artifacts, and accounting denominators (2665 worklist, 2666 frozen, 2664 annual, 2667 distinct, 2669 archives, 3 Muhurat)
12. Safety invariants (LIVE_LOCKED = True, kill switch active, model SHA-256 verified, untouched long_term_memory)
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Dict

import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
from research.data.corporate_actions_model import (
    CANONICAL_PILOT_SYMBOLS,
    PILOT_ISIN_MAP,
)
from research.data.dividend_acquisition import (
    ACQUISITION_WORKLIST_PATH,
    REPORT_V48_PATH,
    AcquisitionBatchResult,
    DiscrepancyType,
    DividendAcquisitionWorklistManager,
    EventDiscrepancyRecord,
    Nifty50DividendAcquisitionEngine,
    SourceToEventMapping,
)
from research.data.dividend_audit import (
    DIVIDEND_LEDGER_PATH,
    DIVIDEND_MANIFEST_PATH,
    RAW_FILINGS_DIR,
    DividendAdjustmentStatus,
    DividendCoverageSummary,
    DividendLedgerRecord,
    DividendTermsStatus,
    DividendType,
    DividendVerificationStatus,
    Nifty50DividendAuditEngine,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def acquisition_engine() -> Nifty50DividendAcquisitionEngine:
    dividends_dir = DIVIDEND_LEDGER_PATH.parent
    v2_manifest = dividends_dir / "manifest_v2.json"
    v2_ledger = dividends_dir / "dividend_ledger_v2.json"
    engine = Nifty50DividendAcquisitionEngine(
        manifest_path=v2_manifest,
        ledger_path=v2_ledger,
    )
    engine.execute_acquisition_batches()
    return engine


@pytest.fixture(scope="module")
def acquisition_report(acquisition_engine: Nifty50DividendAcquisitionEngine) -> Dict[str, Any]:
    return acquisition_engine.run_phase48_audit()


# -----------------------------------------------------------------------------
# 1. Deterministic Acquisition-Worklist Generation
# -----------------------------------------------------------------------------
def test_acquisition_worklist_generation(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify that acquisition worklist is generated deterministically with valid groupings."""
    assert ACQUISITION_WORKLIST_PATH.exists()
    with open(ACQUISITION_WORKLIST_PATH, "r", encoding="utf-8") as f:
        wl = json.load(f)

    assert "worklist_items" in wl
    items = wl["worklist_items"]
    assert len(items) > 0
    assert wl["total_unverified_distributions"] == len(items)

    groupings = wl["groupings"]
    assert "by_symbol" in groupings
    assert "by_year" in groupings
    assert "by_event_type" in groupings

    # All pilot symbols present in grouping
    for sym in CANONICAL_PILOT_SYMBOLS:
        assert sym in groupings["by_symbol"]

    # Sum of by_symbol matches total unverified
    assert sum(groupings["by_symbol"].values()) == len(items)


# -----------------------------------------------------------------------------
# 2. Event-to-Source Mapping Integrity
# -----------------------------------------------------------------------------
def test_event_to_source_mapping_integrity(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify source-to-event mappings exist and map physical documents to valid event IDs."""
    mappings = acquisition_engine.source_mappings
    assert len(mappings) > 0

    all_event_ids = set(r.event_id for r in acquisition_engine.audit_engine.ledger_records)

    for m in mappings:
        assert m.filing_id != ""
        assert m.sha256 != ""
        for ev_id in m.supported_event_ids:
            assert ev_id in all_event_ids, f"Mapped event {ev_id} not in ledger!"


# -----------------------------------------------------------------------------
# 3. Multiple Events Supported by One Document (1-to-Many)
# -----------------------------------------------------------------------------
def test_multiple_events_supported_by_one_document(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify 1-to-many relationship: single filing document supports multiple economic events."""
    mappings = acquisition_engine.source_mappings
    one_to_many = [m for m in mappings if m.relationship_type == "ONE_TO_MANY"]
    assert len(one_to_many) >= 1

    # Specifically check TCS 2023-01-09 filing supporting interim + special dividends
    tcs_multi = next(m for m in one_to_many if m.filing_id == "NSE/CORP/TCS/20230109")
    assert len(tcs_multi.supported_event_ids) == 2
    assert "interim" in tcs_multi.supporting_passages[0].lower()
    assert "special" in tcs_multi.supporting_passages[0].lower()


# -----------------------------------------------------------------------------
# 4. Multiple Documents Supporting One Event (Many-to-1)
# -----------------------------------------------------------------------------
def test_multiple_documents_supporting_one_event(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify many-to-1 relationship: multiple physical documents corroborate one economic event."""
    mappings = acquisition_engine.source_mappings
    many_to_one = [m for m in mappings if m.relationship_type == "MANY_TO_ONE"]
    assert len(many_to_one) >= 1

    # Check TCS 2020-10-14 corroborating circular
    tcs_circ = next(m for m in many_to_one if m.filing_id == "NSE/CIRC/TCS/20201014")
    assert "CMTR/46012" in tcs_circ.supporting_passages[0] or "trade notice" in tcs_circ.supporting_passages[0].lower()


# -----------------------------------------------------------------------------
# 5. On-Disk SHA-256 Checksum Verification
# -----------------------------------------------------------------------------
def test_on_disk_sha256_checksum_verification(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify that every file in updated manifest exists on disk and matches SHA-256."""
    ok, verified_records, errors = acquisition_engine.audit_engine.verify_manifest_artifacts()
    assert ok is True, f"Manifest verification failed with errors: {errors}"
    assert len(verified_records) >= 43
    assert len(errors) == 0

    with open(DIVIDEND_MANIFEST_PATH, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    for rec in mdata["records"]:
        p = REPO_ROOT / rec["relative_path"]
        assert p.exists()
        disk_sha = hashlib.sha256(p.read_bytes()).hexdigest()
        assert disk_sha == rec["sha256"]


# -----------------------------------------------------------------------------
# 6. Discrepancy Recording and Resolution Without Guessing
# -----------------------------------------------------------------------------
def test_discrepancy_recording_without_guessing(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify that discrepancies between candidate catalog and official filings are recorded."""
    discrepancies = acquisition_engine.discrepancies
    assert len(discrepancies) > 0

    for disc in discrepancies:
        assert disc.event_id != ""
        assert disc.symbol != ""
        assert disc.field_name != ""
        assert disc.catalog_value != disc.primary_source_value
        assert disc.source_doc_identifier != ""
        assert disc.resolution_rationale != ""
        assert disc.resolved is True


# -----------------------------------------------------------------------------
# 7. Event-Date Semantic Separation
# -----------------------------------------------------------------------------
def test_event_date_semantic_separation(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify that announcement, ex, record, and payment dates remain semantically separated."""
    records = acquisition_engine.audit_engine.ledger_records
    for r in records:
        if r.source_verification_status == DividendVerificationStatus.SOURCE_ACQUIRED_AND_VERIFIED:
            if r.announcement_date and r.ex_date:
                assert r.announcement_date <= r.ex_date
            if r.ex_date and r.record_date:
                assert r.ex_date <= r.record_date
            if r.record_date and r.payment_date:
                assert r.record_date <= r.payment_date


# -----------------------------------------------------------------------------
# 8. Duplicate Event Protection & Unique Event Identifiers
# -----------------------------------------------------------------------------
def test_duplicate_event_protection(acquisition_engine: Nifty50DividendAcquisitionEngine) -> None:
    """Verify zero duplicate event IDs across all 262 catalog distributions."""
    records = acquisition_engine.audit_engine.ledger_records
    assert len(records) == 262
    unique_ids = set(r.event_id for r in records)
    assert len(unique_ids) == 262


# -----------------------------------------------------------------------------
# 9. Preservation of Prior Source Provenance
# -----------------------------------------------------------------------------
def test_preservation_of_prior_source_provenance() -> None:
    """Verify that all 21 Phase 47 filing records remain preserved in manifest."""
    with open(DIVIDEND_MANIFEST_PATH, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    filing_ids = set(r["filing_id"] for r in mdata["records"])

    # Phase 47 baseline filings must all exist
    phase47_baseline = [
        "NSE/CORP/TCS/20240118",
        "NSE/CORP/TCS/20240516",
        "NSE/CORP/INFY/20231026",
        "NSE/CORP/INFY/20240531",
        "NSE/CORP/RELIANCE/20230821",
        "NSE/CORP/RELIANCE/20240819",
        "NSE/CORP/HDFCBANK/20230515",
        "NSE/CORP/HDFCBANK/20240510",
        "NSE/CORP/ICICIBANK/20230809",
        "NSE/CORP/ICICIBANK/20240812",
        "NSE/CORP/ITC/20230214",
        "NSE/CORP/ITC/20240604",
        "NSE/CORP/BHARTIARTL/20230811",
        "NSE/CORP/BHARTIARTL/20240802",
        "NSE/CORP/AXISBANK/20230707",
        "NSE/CORP/AXISBANK/20240712",
        "NSE/CORP/LT/20230802",
        "NSE/CORP/LT/20240620",
        "NSE/CORP/SBIN/20230531",
        "NSE/CORP/SBIN/20240522",
        "NSE/CORP/TCS/20231019",
    ]
    for fid in phase47_baseline:
        assert fid in filing_ids, f"Prior Phase 47 filing {fid} missing from manifest!"


# -----------------------------------------------------------------------------
# 10. Fail-Closed Research-Gate Behavior
# -----------------------------------------------------------------------------
def test_research_gate_protection_strictly_blocked(acquisition_report: Dict[str, Any]) -> None:
    """Verify research gate remains RAW_UNADJUSTED_RESTRICTED and STRICTLY_BLOCKED."""
    gate = acquisition_report["research_gate_protection"]
    assert gate["gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_clearance_authorized"] is False
    assert gate["enforcement_action"] == "STRICTLY_BLOCKED"
    assert "Corporate-action price adjustment certification remains incomplete" in gate["blocking_rationale"]


# -----------------------------------------------------------------------------
# 11. Preservation of Raw Data and Accounting Denominators
# -----------------------------------------------------------------------------
def test_preservation_of_raw_data_and_accounting_denominators(acquisition_report: Dict[str, Any]) -> None:
    """Verify all 6 established accounting denominators and Muhurat segregation."""
    lake = acquisition_report["data_lake_invariants"]
    assert lake["worklist_validated_sessions"] == 2665
    assert lake["frozen_phase25_denominator"] == 2666
    assert lake["consolidated_annual_partitions_sessions"] == 2664
    assert lake["distinct_dates_in_data_lake"] == 2667
    assert lake["raw_archives_on_disk"] == 2669
    assert lake["muhurat_sessions_segregated"] == 3


# -----------------------------------------------------------------------------
# 12. Safety Invariants & Model Checksum Verification
# -----------------------------------------------------------------------------
def test_safety_invariants_and_model_checksum(acquisition_report: Dict[str, Any]) -> None:
    """Verify LIVE_LOCKED, kill switch, model hash, and long-term memory untouched."""
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert validate_kill_switch() is True

    safety = acquisition_report["safety_invariants"]
    assert safety["live_locked_enforced"] is True
    assert safety["kill_switch_active"] is True
    assert safety["live_broker_orders_submitted"] == 0
    assert safety["long_term_memory_modified"] is False

    prod_model = acquisition_report["production_model_verification"]
    assert prod_model["verified"] is True
    assert prod_model["expected_sha256"] == EXPECTED_MODEL_SHA256

    model_bytes = PRODUCTION_MODEL_PATH.read_bytes()
    assert hashlib.sha256(model_bytes).hexdigest() == EXPECTED_MODEL_SHA256
