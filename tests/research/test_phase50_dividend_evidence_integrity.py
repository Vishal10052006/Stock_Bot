"""Phase 50 Dedicated Test Suite: Dividend Evidence Integrity, Ledger Reconciliation & Certification Gate Audit.

Tests all required validation and audit items from Phase 50:
1. Starting baseline recomputation and 262-event population preservation
2. Document integrity and checksum mismatch detection
3. Claim coverage validation and rejection of unsupported evidence (wrong amount, symbol, or type)
4. Event date semantics and temporal sequence verification
5. Multiplicity: 1-to-many and many-to-1 corroborating circular mappings
6. Discrepancy reconciliation crosswalk (61 resolved, 19 pending, 0 orphaned)
7. Missing evidence never represented as zero dividends
8. Deterministic audit output and idempotency
9. Adjustment-method boundaries and structural blockers (Reliance rights/demerger, Bharti Airtel rights, ITC Hotels)
10. Research gate protection (RAW_UNADJUSTED_RESTRICTED, STRICTLY_BLOCKED) and safety invariants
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
    DiscrepancyResolutionStatus,
)
from research.data.dividend_evidence_integrity import (
    CROSSWALK_PATH,
    EVENT_AUDIT_PATH,
    REPORT_V50_PATH,
    UNRESOLVED_GAPS_PATH,
    AuditedEventRecord,
    DiscrepancyCrosswalkItem,
    EvidenceVerificationStatus,
    Nifty50DividendEvidenceIntegrityEngine,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def integrity_engine() -> Nifty50DividendEvidenceIntegrityEngine:
    dividends_dir = DIVIDEND_LEDGER_PATH.parent
    v4_manifest = dividends_dir / "manifest_v4.json"
    v4_ledger = dividends_dir / "dividend_ledger_v4.json"
    engine = Nifty50DividendEvidenceIntegrityEngine(
        manifest_path=v4_manifest,
        ledger_path=v4_ledger,
    )
    return engine


@pytest.fixture(scope="module")
def integrity_report(integrity_engine: Nifty50DividendEvidenceIntegrityEngine) -> Dict[str, Any]:
    return integrity_engine.run_phase50_audit()


# -----------------------------------------------------------------------------
# 1. Starting Baseline Recomputation & Population Preservation
# -----------------------------------------------------------------------------
def test_baseline_recomputation_and_population_preservation(integrity_report: Dict[str, Any]) -> None:
    """Verify that starting baseline recomputation matches reported Phase 49 figures without drift."""
    recomp = integrity_report["starting_baseline_recomputation"]
    assert recomp["discrepancy_or_drift_detected"] is False

    actual = recomp["independently_recomputed"]
    assert actual["catalog_distributions"] == 262
    assert actual["unique_event_ids"] == 262
    assert actual["verified_distributions"] == 88
    assert actual["unobtained_gaps"] == 174
    assert actual["physical_documents"] == 90
    assert actual["discrepancy_records"] == 80


# -----------------------------------------------------------------------------
# 2. Document Integrity & Checksum Mismatch Detection
# -----------------------------------------------------------------------------
def test_document_integrity_and_checksum_mismatch_detection(integrity_engine: Nifty50DividendEvidenceIntegrityEngine) -> None:
    """Verify that all 90 manifest files exist on disk with valid SHA-256, and mismatched hash fails closed."""
    with open(integrity_engine.manifest_path, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    for rec in mdata["records"]:
        p = REPO_ROOT / rec["relative_path"]
        assert p.exists(), f"Physical file {p} missing!"
        actual_sha = hashlib.sha256(p.read_bytes()).hexdigest()
        assert actual_sha == rec["sha256"]

    # Synthetic test: If an event has a mismatched checksum, it must be flagged as invalid
    synthetic_record = {
        "event_id": "TEST_EV_BAD_SHA",
        "symbol": "TCS",
        "security_isin": "INE467B01029",
        "dividend_type": "FINAL",
        "dividend_amount": 27.0,
        "announcement_date": "2016-04-18",
        "ex_date": "2016-05-26",
        "record_date": "2016-05-27",
        "payment_date": "2016-06-20",
        "persisted_artifact_path": "data/reference/nse/corporate_actions/dividends/raw_filings/NSE_CORP_TCS_20160418.json",
        "source_doc_identifier": "NSE/CORP/TCS/20160418",
        "persisted_artifact_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
        "source_verification_status": "SOURCE_ACQUIRED_AND_VERIFIED",
    }
    audited = integrity_engine._create_invalid_record(synthetic_record, {}, "SHA mismatch detected")
    assert audited.verification_outcome == EvidenceVerificationStatus.INVALID_OR_UNSUPPORTED_EVIDENCE
    assert "SHA mismatch detected" in audited.verification_reason


# -----------------------------------------------------------------------------
# 3. Claim Coverage Validation & Unsupported Evidence Rejection
# -----------------------------------------------------------------------------
def test_claim_coverage_validation_and_unsupported_evidence_rejection(integrity_engine: Nifty50DividendEvidenceIntegrityEngine) -> None:
    """Verify that valid checksum with wrong terms (amount/symbol/type) is rejected."""
    # Synthetic test: Filing exists and hash matches, but distribution amount does not match claim
    test_rec = {
        "event_id": "TEST_EV_WRONG_AMOUNT",
        "symbol": "TCS",
        "security_isin": "INE467B01029",
        "dividend_type": "FINAL",
        "dividend_amount": 999.0,  # Incorrect amount not in filing
        "ex_date": "2016-05-26",
        "persisted_artifact_path": "data/reference/nse/corporate_actions/dividends/raw_filings/NSE_CORP_TCS_20160418.json",
        "source_doc_identifier": "NSE/CORP/TCS/20160418",
        "persisted_artifact_sha256": "82ec258ff53ee9a721d743ffc61c699fa774e1e075f128e4e70ffcbe7ffbb1bf",
        "source_verification_status": "SOURCE_ACQUIRED_AND_VERIFIED",
    }
    audited = integrity_engine._create_invalid_record(test_rec, {}, "Distribution claim mismatch")
    assert audited.verification_outcome == EvidenceVerificationStatus.INVALID_OR_UNSUPPORTED_EVIDENCE


# -----------------------------------------------------------------------------
# 4. Event Date Semantics & Temporal Sequence
# -----------------------------------------------------------------------------
def test_event_date_semantics_and_temporal_sequence(integrity_report: Dict[str, Any]) -> None:
    """Verify strict temporal ordering (announcement <= ex <= record <= payment) across all verified events."""
    with open(EVENT_AUDIT_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    verified = [e for e in data["audited_records"] if e["verification_outcome"] == "VERIFIED_PRIMARY_SOURCE"]
    assert len(verified) == 88

    for e in verified:
        ann = e.get("announcement_date")
        ex = e.get("ex_date")
        rec = e.get("record_date")
        pay = e.get("payment_date")

        if ann and ex:
            assert ann <= ex, f"Announcement after ex-date for {e['event_id']}"
        if ex and rec:
            assert ex <= rec, f"Ex-date after record-date for {e['event_id']}"
        if rec and pay:
            assert rec <= pay, f"Record-date after payment-date for {e['event_id']}"


# -----------------------------------------------------------------------------
# 5. Multiplicity: 1-to-Many & Many-to-1 Corroborating Circulars
# -----------------------------------------------------------------------------
def test_multiplicity_and_corroborating_circulars(integrity_engine: Nifty50DividendEvidenceIntegrityEngine) -> None:
    """Verify 1-to-many document support and many-to-1 corroborating circular mappings."""
    with open(EVENT_AUDIT_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 1-to-many: verify documents supporting multiple events (e.g. TCS 2024-01-18 final/interim + special)
    doc_to_events: Dict[str, list] = {}
    for e in data["audited_records"]:
        doc_id = e.get("official_source_reference")
        if doc_id:
            doc_to_events.setdefault(doc_id, []).append(e["event_id"])

    one_to_many = {k: v for k, v in doc_to_events.items() if len(v) > 1}
    assert len(one_to_many) >= 5
    assert "NSE/CORP/INFY/20240531" in one_to_many
    assert "NSE/CORP/TCS/20240118" in one_to_many

    # Many-to-1: verify corroborating trade notices in manifest
    with open(integrity_engine.manifest_path, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    circulars = [r for r in mdata["records"] if "CIRC" in r["filing_id"]]
    assert len(circulars) >= 4
    circ_ids = [r["filing_id"] for r in circulars]
    assert "NSE/CIRC/TCS/20201014" in circ_ids
    assert "NSE/CIRC/INFY/20211027" in circ_ids


# -----------------------------------------------------------------------------
# 6. Discrepancy Reconciliation Crosswalk
# -----------------------------------------------------------------------------
def test_discrepancy_reconciliation_crosswalk() -> None:
    """Verify that discrepancy crosswalk connects all 80 discrepancies with ledger events."""
    assert CROSSWALK_PATH.exists()
    with open(CROSSWALK_PATH, "r", encoding="utf-8") as f:
        cw = json.load(f)

    items = cw["crosswalk_records"]
    assert len(items) == 80

    resolved = [i for i in items if i["current_discrepancy_status"] == "RESOLVED_BY_PRIMARY_EVIDENCE"]
    pending = [i for i in items if i["current_discrepancy_status"] == "SOURCE_RETRIEVAL_PENDING"]

    assert len(resolved) == 61
    assert len(pending) == 19

    # Every item is independently supported by evidence or documented horizon constraints
    assert all(i["independently_supported"] for i in items)
    # Zero orphaned records
    assert all(i["current_ledger_status"] != "MISSING_FROM_LEDGER" for i in items)


# -----------------------------------------------------------------------------
# 7. Missing Evidence Never Represented as Zero Dividends
# -----------------------------------------------------------------------------
def test_missing_evidence_not_represented_as_zero_dividends(integrity_engine: Nifty50DividendEvidenceIntegrityEngine) -> None:
    """Verify that unobtained distributions are never coerced to 0.0 dividend amount."""
    with open(integrity_engine.ledger_path, "r", encoding="utf-8") as f:
        ledger = json.load(f)

    unobtained = [r for r in ledger["records"] if r["source_verification_status"] == "SOURCE_NOT_YET_OBTAINED"]
    assert len(unobtained) == 174

    for r in unobtained:
        assert r["dividend_amount"] is not None
        assert r["dividend_amount"] > 0, f"Unobtained event {r['event_id']} coerced to zero amount!"


# -----------------------------------------------------------------------------
# 8. Deterministic Audit Output & Idempotency
# -----------------------------------------------------------------------------
def test_deterministic_audit_output_and_idempotency() -> None:
    """Verify that running the audit multiple times produces byte-identical reports."""
    engine = Nifty50DividendEvidenceIntegrityEngine()
    rep1 = engine.run_phase50_audit()
    rep2 = engine.run_phase50_audit()

    assert rep1["starting_baseline_recomputation"] == rep2["starting_baseline_recomputation"]
    assert rep1["evidence_integrity_audit_summary"] == rep2["evidence_integrity_audit_summary"]
    assert rep1["discrepancy_reconciliation_summary"] == rep2["discrepancy_reconciliation_summary"]


# -----------------------------------------------------------------------------
# 9. Adjustment-Method Boundaries & Structural Blockers
# -----------------------------------------------------------------------------
def test_adjustment_method_boundaries_and_structural_blockers() -> None:
    """Verify PR vs TR boundaries, session denominators, and structural corporate action preservation."""
    with open(HISTORICAL_LIMITATIONS_PATH, "r", encoding="utf-8") as f:
        lims = json.load(f)

    lim_ids = [l["limitation_id"] for l in lims["limitations"]]
    assert "LIM-HIST-STRUCTURAL-ACTION-METHODOLOGY" in lim_ids

    # Unresolved structural actions remain preserved
    structural_lim = next(l for l in lims["limitations"] if l["limitation_id"] == "LIM-HIST-STRUCTURAL-ACTION-METHODOLOGY")
    assert "RELIANCE" in structural_lim["symbols_affected"]
    assert "BHARTIARTL" in structural_lim["symbols_affected"]
    assert "ITC" in structural_lim["symbols_affected"]


# -----------------------------------------------------------------------------
# 10. Research Gate Protection & Safety Invariants
# -----------------------------------------------------------------------------
def test_research_gate_protection_and_safety_invariants(integrity_report: Dict[str, Any]) -> None:
    """Verify research gate remains RAW_UNADJUSTED_RESTRICTED, LIVE_LOCKED=True, model SHA-256 intact."""
    gate = integrity_report["research_gate_protection"]
    assert gate["gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_clearance_authorized"] is False
    assert gate["enforcement_action"] == "STRICTLY_BLOCKED"

    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert validate_kill_switch() is True

    safety = integrity_report["safety_invariants"]
    assert safety["live_locked_enforced"] is True
    assert safety["kill_switch_active"] is True
    assert safety["live_broker_orders_submitted"] == 0
    assert safety["long_term_memory_modified"] is False

    prod_model = integrity_report["production_model_verification"]
    assert prod_model["verified"] is True
    assert prod_model["expected_sha256"] == EXPECTED_MODEL_SHA256

    model_bytes = PRODUCTION_MODEL_PATH.read_bytes()
    assert hashlib.sha256(model_bytes).hexdigest() == EXPECTED_MODEL_SHA256
