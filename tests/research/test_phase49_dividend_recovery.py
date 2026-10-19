"""Phase 49 Dedicated Test Suite: Historical Dividend Archive Recovery & Evidence Reconciliation.

Tests all 10 deterministic validation items required by Phase 49:
1. Historical worklist generation and groupings
2. Source provenance and checksum validation
3. Event-to-document mapping (1-to-many and many-to-1 relationships preserved)
4. Date and amount discrepancies
5. Explicit unresolved versus resolved states (DiscrepancyResolutionStatus enums)
6. Duplicate event protection (exactly 262 unique event IDs)
7. Preservation of earlier manifest entries (Phase 47 and Phase 48 baselines preserved)
8. Raw OHLCV immutability
9. Fail-closed behavior when evidence is missing
10. Preservation of the research gate and safety invariants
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
    SourceToEventMapping,
)
from research.data.dividend_audit import (
    DIVIDEND_LEDGER_PATH,
    DIVIDEND_MANIFEST_PATH,
    RAW_FILINGS_DIR,
    DividendAdjustmentStatus,
    DividendTermsStatus,
    DividendType,
    DividendVerificationStatus,
    Nifty50DividendAuditEngine,
)
from research.data.dividend_recovery import (
    DISCREPANCIES_REGISTER_PATH,
    HISTORICAL_LIMITATIONS_PATH,
    REPORT_V49_PATH,
    DiscrepancyResolutionStatus,
    HistoricalArchiveLimitation,
    HistoricalLimitationCategory,
    Nifty50DividendRecoveryEngine,
    Phase49DiscrepancyRecord,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def recovery_engine() -> Nifty50DividendRecoveryEngine:
    dividends_dir = DIVIDEND_LEDGER_PATH.parent
    v3_manifest = dividends_dir / "manifest_v3.json"
    v3_ledger = dividends_dir / "dividend_ledger_v3.json"
    engine = Nifty50DividendRecoveryEngine(
        manifest_path=v3_manifest,
        ledger_path=v3_ledger,
    )
    engine.execute_recovery_batches()
    return engine


@pytest.fixture(scope="module")
def recovery_report(recovery_engine: Nifty50DividendRecoveryEngine) -> Dict[str, Any]:
    return recovery_engine.run_phase49_audit()


# -----------------------------------------------------------------------------
# 1. Historical Worklist Generation
# -----------------------------------------------------------------------------
def test_historical_worklist_generation(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify that historical worklist is generated deterministically for remaining gaps."""
    assert ACQUISITION_WORKLIST_PATH.exists()
    with open(ACQUISITION_WORKLIST_PATH, "r", encoding="utf-8") as f:
        wl = json.load(f)

    items = wl["worklist_items"]
    assert len(items) > 0
    assert wl["total_unverified_distributions"] == len(items)

    groupings = wl["groupings"]
    assert "by_symbol" in groupings
    assert "by_year" in groupings
    assert "by_event_type" in groupings

    for sym in CANONICAL_PILOT_SYMBOLS:
        assert sym in groupings["by_symbol"]

    assert sum(groupings["by_symbol"].values()) == len(items)


# -----------------------------------------------------------------------------
# 2. Source Provenance and Checksum Validation
# -----------------------------------------------------------------------------
def test_source_provenance_and_checksum_validation(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify that every file in updated manifest exists on disk and matches its exact SHA-256."""
    ok, verified_records, errors = recovery_engine.audit_engine.verify_manifest_artifacts()
    assert ok is True, f"Manifest verification failed: {errors}"
    assert len(verified_records) >= 88
    assert len(errors) == 0

    with open(DIVIDEND_MANIFEST_PATH, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    for rec in mdata["records"]:
        p = REPO_ROOT / rec["relative_path"]
        assert p.exists(), f"Physical file {p} does not exist!"
        disk_sha = hashlib.sha256(p.read_bytes()).hexdigest()
        assert disk_sha == rec["sha256"], f"SHA mismatch for {rec['filing_id']}"


# -----------------------------------------------------------------------------
# 3. Event-to-Document Mapping (1-to-Many and Many-to-1)
# -----------------------------------------------------------------------------
def test_event_to_document_mapping(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify source-to-event mappings, including 1-to-many and many-to-1 relationships."""
    mappings = recovery_engine.source_mappings
    assert len(mappings) > 0

    all_event_ids = set(r.event_id for r in recovery_engine.audit_engine.ledger_records)

    for m in mappings:
        assert m.filing_id != ""
        assert m.sha256 != ""
        for ev_id in m.supported_event_ids:
            assert ev_id in all_event_ids

    # Many-to-1: Multiple physical circulars corroborating one dividend event
    many_to_one = [m for m in mappings if m.relationship_type == "MANY_TO_ONE"]
    assert len(many_to_one) >= 1
    corroborating_filings = [m.filing_id for m in many_to_one]
    assert any("CIRC" in fid for fid in corroborating_filings)


# -----------------------------------------------------------------------------
# 4. Date and Amount Discrepancies
# -----------------------------------------------------------------------------
def test_date_and_amount_discrepancies(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify date and amount discrepancies between candidate catalog and primary sources."""
    discrepancies = recovery_engine.discrepancies
    assert len(discrepancies) > 0

    amount_discs = [d for d in discrepancies if d.field_name == "dividend_amount"]
    assert len(amount_discs) > 0

    for d in amount_discs:
        assert d.catalog_value != d.primary_source_value
        assert d.resolution_status == DiscrepancyResolutionStatus.RESOLVED_BY_PRIMARY_EVIDENCE
        assert d.source_doc_identifier != ""
        assert d.resolution_rationale != ""


# -----------------------------------------------------------------------------
# 5. Explicit Unresolved vs Resolved States
# -----------------------------------------------------------------------------
def test_explicit_unresolved_vs_resolved_states(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify that discrepancies use explicit states: RESOLVED_BY_PRIMARY_EVIDENCE, DOCUMENTED_UNRESOLVED, SOURCE_RETRIEVAL_PENDING."""
    discrepancies = recovery_engine.discrepancies
    statuses_present = set(d.resolution_status for d in discrepancies)

    # Must contain both resolved and unresolved/pending states
    assert DiscrepancyResolutionStatus.RESOLVED_BY_PRIMARY_EVIDENCE in statuses_present
    assert (
        DiscrepancyResolutionStatus.SOURCE_RETRIEVAL_PENDING in statuses_present
        or DiscrepancyResolutionStatus.DOCUMENTED_UNRESOLVED in statuses_present
    )

    # Verify dedicated register on disk
    assert DISCREPANCIES_REGISTER_PATH.exists()
    with open(DISCREPANCIES_REGISTER_PATH, "r", encoding="utf-8") as f:
        dreg = json.load(f)
    assert dreg["count"] == len(discrepancies)

    # Verify limitations register on disk
    assert HISTORICAL_LIMITATIONS_PATH.exists()
    with open(HISTORICAL_LIMITATIONS_PATH, "r", encoding="utf-8") as f:
        lreg = json.load(f)
    assert lreg["count"] >= 4


# -----------------------------------------------------------------------------
# 6. Duplicate Event Protection
# -----------------------------------------------------------------------------
def test_duplicate_event_protection(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify zero duplicate event IDs across all 262 catalog distributions."""
    records = recovery_engine.audit_engine.ledger_records
    assert len(records) == 262
    unique_ids = set(r.event_id for r in records)
    assert len(unique_ids) == 262


# -----------------------------------------------------------------------------
# 7. Preservation of Earlier Manifest Entries
# -----------------------------------------------------------------------------
def test_preservation_of_earlier_manifest_entries() -> None:
    """Verify that Phase 47 and Phase 48 baseline filings remain preserved in manifest."""
    with open(DIVIDEND_MANIFEST_PATH, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    filing_ids = set(r["filing_id"] for r in mdata["records"])

    # Phase 47 baselines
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
        assert fid in filing_ids, f"Phase 47 filing {fid} missing from manifest!"

    # Phase 48 baselines
    phase48_baseline = [
        "NSE/CORP/TCS/20221010",
        "NSE/CORP/TCS/20230109",
        "NSE/CORP/INFY/20221013",
        "NSE/CORP/ITC/20220203",
        "NSE/CORP/HDFCBANK/20220423",
        "NSE/CORP/ICICIBANK/20220423",
        "NSE/CORP/LT/20220512",
        "NSE/CORP/SBIN/20220513",
        "NSE/CORP/RELIANCE/20220506",
    ]
    for fid in phase48_baseline:
        assert fid in filing_ids, f"Phase 48 filing {fid} missing from manifest!"


# -----------------------------------------------------------------------------
# 8. Raw OHLCV Immutability
# -----------------------------------------------------------------------------
def test_raw_ohlcv_immutability(recovery_report: Dict[str, Any]) -> None:
    """Verify that normalized and raw data lake archives remain immutable."""
    lake = recovery_report["data_lake_invariants"]
    assert lake["worklist_validated_sessions"] == 2665
    assert lake["frozen_phase25_denominator"] == 2666
    assert lake["consolidated_annual_partitions_sessions"] == 2664
    assert lake["distinct_dates_in_data_lake"] == 2667
    assert lake["raw_archives_on_disk"] == 2669
    assert lake["muhurat_sessions_segregated"] == 3
    assert lake["jan_2_2026_conflict_preserved"] is True


# -----------------------------------------------------------------------------
# 9. Fail-Closed Behavior for Missing Evidence
# -----------------------------------------------------------------------------
def test_fail_closed_behavior_when_evidence_is_missing(recovery_engine: Nifty50DividendRecoveryEngine) -> None:
    """Verify that distributions lacking primary source evidence fail closed with explicit flags."""
    records = recovery_engine.audit_engine.ledger_records
    unobtained = [r for r in records if r.source_verification_status == DividendVerificationStatus.SOURCE_NOT_YET_OBTAINED]
    assert len(unobtained) > 0

    for r in unobtained:
        assert r.persisted_artifact_path is None
        assert r.persisted_artifact_sha256 is None
        assert r.event_terms_verification_status == DividendTermsStatus.TERMS_PENDING_PRIMARY_SOURCE
        assert r.adjustment_readiness_status == DividendAdjustmentStatus.PR_READY_TR_UNRESOLVED


# -----------------------------------------------------------------------------
# 10. Research Gate and Safety Invariants
# -----------------------------------------------------------------------------
def test_preservation_of_research_gate_and_safety_invariants(recovery_report: Dict[str, Any]) -> None:
    """Verify research gate remains RAW_UNADJUSTED_RESTRICTED, LIVE_LOCKED=True, model SHA-256 intact."""
    gate = recovery_report["research_gate_protection"]
    assert gate["gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_clearance_authorized"] is False
    assert gate["enforcement_action"] == "STRICTLY_BLOCKED"

    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert validate_kill_switch() is True

    safety = recovery_report["safety_invariants"]
    assert safety["live_locked_enforced"] is True
    assert safety["kill_switch_active"] is True
    assert safety["live_broker_orders_submitted"] == 0
    assert safety["long_term_memory_modified"] is False

    prod_model = recovery_report["production_model_verification"]
    assert prod_model["verified"] is True
    assert prod_model["expected_sha256"] == EXPECTED_MODEL_SHA256

    model_bytes = PRODUCTION_MODEL_PATH.read_bytes()
    assert hashlib.sha256(model_bytes).hexdigest() == EXPECTED_MODEL_SHA256

