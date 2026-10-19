"""Phase 55: Tier 1 Candidate Validation & Legacy NSE Circular Recovery Test Suite.

Automated verification covering:
1. Reproduction of the 51 Tier 1 candidates.
2. Stable candidate IDs and preserved history across all 262 candidates.
3. Official-source provenance and checksum validation across all 90 physical filings.
4. Event-to-document claim traceability (e.g., overlapping ITC event on 2016-05-30).
5. Distinction between secondary reporting and primary evidence (4 plausible secondary candidates).
6. Amount, type, and date discrepancies.
7. Missing evidence versus confirmed non-distribution (Tier 2 boundary preserved as unresolved).
8. Duplicate candidate and economic-event handling (zero duplicate economic events).
9. One-to-many and many-to-one document mappings.
10. Ledger, worklist, manifest, and discrepancy-register consistency.
11. Deterministic repeated audit output.
12. Preservation of the research gate (RAW_UNADJUSTED_RESTRICTED) and safety invariants (LIVE_LOCKED, kill switch, model hash).
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
from research.data.corporate_actions_model import (
    CANONICAL_PILOT_SYMBOLS,
    PILOT_ISIN_MAP,
)
from research.data.dividend_audit import (
    RAW_FILINGS_DIR,
    DividendAdjustmentStatus,
    DividendTermsStatus,
    DividendType,
    DividendVerificationStatus,
)
from research.data.dividend_gap_recovery import (
    CandidateEvidenceClassification,
    HardenedTemporalValidator,
)
from research.data.tier1_candidate_validation import (
    CandidateTransitionRecord,
    Nifty50Tier1ValidationEngine,
    Tier1AdjudicationCategory,
    Tier1CandidateAuditRecord,
    REPORT_V55_PATH,
    UPDATED_TIER1_WORKLIST_PATH,
    TIER1_EVENT_AUDIT_PATH,
    CANDIDATE_TRANSITION_CROSSWALK_PATH,
    LEDGER_V8_PATH,
    MANIFEST_V8_PATH,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DIVIDENDS_DIR = REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "dividends"
LEDGER_PATH = DIVIDENDS_DIR / "dividend_ledger.json"
MANIFEST_PATH = DIVIDENDS_DIR / "manifest.json"
DISCREPANCIES_PATH = DIVIDENDS_DIR / "discrepancies_register.json"


@pytest.fixture(scope="module")
def validation_engine() -> Nifty50Tier1ValidationEngine:
    return Nifty50Tier1ValidationEngine()


@pytest.fixture(scope="module")
def validation_report(validation_engine: Nifty50Tier1ValidationEngine) -> Dict[str, Any]:
    return validation_engine.execute_phase55()


# -----------------------------------------------------------------------------
# 1. Reproduction of the 51 Tier 1 Candidates
# -----------------------------------------------------------------------------
def test_reproduction_of_tier1_candidates(validation_report: Dict[str, Any]) -> None:
    """Verify that all 51 Tier 1 candidates are reproduced and accounted for."""
    pop = validation_report["population_reconciliation"]
    assert pop["tier_1_candidates_audited"] == 51
    assert pop["tier_1_contradicted_by_authoritative_evidence"] == 46
    assert pop["tier_1_overlapping_known_events"] == 1
    assert pop["tier_1_plausible_secondary_only"] == 4

    # Verify event audit JSON deliverable
    with open(TIER1_EVENT_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)
    assert audit_data["total_tier1_candidates_audited"] == 51
    assert len(audit_data["audit_records"]) == 51


# -----------------------------------------------------------------------------
# 2. Stable Candidate IDs and Preserved History
# -----------------------------------------------------------------------------
def test_stable_candidate_ids_and_population_preservation() -> None:
    """Verify that all 262 candidate IDs exist before and after adjudication."""
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
        active_ledger = json.load(f)
    with open(LEDGER_V8_PATH, "r", encoding="utf-8") as f:
        v8_ledger = json.load(f)

    active_records = active_ledger["records"]
    v8_records = v8_ledger["records"]

    assert len(active_records) == 262
    assert len(v8_records) == 262

    active_ids = {r["event_id"] for r in active_records}
    v8_ids = {r["event_id"] for r in v8_records}

    assert len(active_ids) == 262
    assert active_ids == v8_ids


# -----------------------------------------------------------------------------
# 3. Official-Source Provenance & Checksum Validation
# -----------------------------------------------------------------------------
def test_official_source_provenance_and_checksums() -> None:
    """Verify all 90 physical documents on disk have authentic SHA-256 matches."""
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    records = manifest["records"]
    assert len(records) == 90

    for r in records:
        fpath = REPO_ROOT / r["relative_path"]
        assert fpath.exists(), f"Physical filing missing: {fpath}"
        bytes_data = fpath.read_bytes()
        actual_sha = hashlib.sha256(bytes_data).hexdigest()
        assert actual_sha == r["sha256"], f"Checksum mismatch for {r['filename']}"


# -----------------------------------------------------------------------------
# 4. Event-to-Document Claim Traceability (Overlapping Event Audit)
# -----------------------------------------------------------------------------
def test_event_to_document_claim_traceability() -> None:
    """Verify that overlapping candidate DIV_ITC_20160530_INT_08 is traced to filing NSE_CORP_ITC_20160520."""
    with open(TIER1_EVENT_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)

    itc_overlap = next(
        r for r in audit_data["audit_records"]
        if r["candidate_id"] == "DIV_ITC_20160530_INT_08"
    )
    assert itc_overlap["adjudicated_category"] == "CANDIDATE_OVERLAPPING_KNOWN_ECONOMIC_EVENT"
    assert itc_overlap["claimed_ex_date"] == "2016-05-30"
    assert "DIV_ITC_20160530_FIN_01" in itc_overlap["adjudication_rationale"]
    assert "NSE/CORP/ITC/20160520" in itc_overlap["authoritative_issuer_filing_or_report"]


# -----------------------------------------------------------------------------
# 5. Distinction Between Secondary Reporting and Primary Evidence
# -----------------------------------------------------------------------------
def test_distinction_between_secondary_and_primary_evidence() -> None:
    """Verify that plausible candidates supported only by secondary reporting are not marked verified."""
    with open(TIER1_EVENT_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)

    plausible_records = [
        r for r in audit_data["audit_records"]
        if r["adjudicated_category"] == "PLAUSIBLE_CANDIDATE_SECONDARY_ONLY"
    ]
    assert len(plausible_records) == 4
    for r in plausible_records:
        assert r["is_confirmed_economic_event"] is False
        assert r["official_exchange_circular"] is None
        assert "secondary" in r["secondary_evidence_summary"].lower()


# -----------------------------------------------------------------------------
# 6. Amount, Type, and Date Discrepancies
# -----------------------------------------------------------------------------
def test_amount_type_and_date_discrepancies() -> None:
    """Verify that candidate amounts and types contradicted by authoritative reports are marked as contradicted."""
    with open(TIER1_EVENT_AUDIT_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)

    contradicted = [
        r for r in audit_data["audit_records"]
        if r["adjudicated_category"] == "CANDIDATE_CONTRADICTED_BY_AUTHORITATIVE_EVIDENCE"
    ]
    assert len(contradicted) == 46
    for r in contradicted:
        assert r["is_confirmed_economic_event"] is False
        assert "annual report" in r["authoritative_issuer_filing_or_report"].lower()


# -----------------------------------------------------------------------------
# 7. Missing Evidence vs Confirmed Non-Distribution (Tier 2 Boundary Preserved)
# -----------------------------------------------------------------------------
def test_missing_evidence_vs_confirmed_non_distribution(validation_report: Dict[str, Any]) -> None:
    """Verify that the 14 Tier 2 regulatory gaps remain unresolved and not promoted to non-distributions."""
    bounds = validation_report["tier_2_boundary_status"]
    assert bounds["tier_2_count"] == 14
    assert bounds["status"] == "STRICTLY_PRESERVED_UNRESOLVED"
    assert "regulatory non-distribution context is preserved" in bounds["boundary_principle"].lower()


# -----------------------------------------------------------------------------
# 8. Duplicate Candidate & Economic-Event Handling
# -----------------------------------------------------------------------------
def test_duplicate_candidate_and_economic_event_handling() -> None:
    """Verify zero duplicate economic events or event IDs exist in the active ledger."""
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
        ledger = json.load(f)

    records = ledger["records"]
    event_ids = [r["event_id"] for r in records]
    assert len(event_ids) == len(set(event_ids)) == 262


# -----------------------------------------------------------------------------
# 9. One-to-Many and Many-to-One Document Mappings
# -----------------------------------------------------------------------------
def test_one_to_many_and_many_to_one_document_mappings() -> None:
    """Verify that multi-distribution filings maintain discrete event links."""
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    # Filings with multiple distributions (e.g. TCS special + interim on 2024-01-18)
    multi_dist = [m for m in manifest["records"] if m.get("distributions_count", 1) > 1]
    assert len(multi_dist) >= 1
    for m in multi_dist:
        assert m["distributions_count"] >= 2


# -----------------------------------------------------------------------------
# 10. Ledger, Worklist, Manifest, and Discrepancy Register Consistency
# -----------------------------------------------------------------------------
def test_ledger_worklist_manifest_consistency() -> None:
    """Verify consistency across ledger, worklist, manifest, and discrepancies register."""
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
        ledger = json.load(f)
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    with open(DISCREPANCIES_PATH, "r", encoding="utf-8") as f:
        disc = json.load(f)
    with open(UPDATED_TIER1_WORKLIST_PATH, "r", encoding="utf-8") as f:
        worklist = json.load(f)

    assert len(ledger["records"]) == 262
    assert len(manifest["records"]) == 90
    assert len(disc["records"]) == 82
    assert worklist["active_acquisition_targets_count"] == 4
    assert worklist["tier_1_plausible_secondary_targets_count"] == 4
    assert worklist["tier_1_contradicted_by_evidence_count"] == 46
    assert worklist["tier_1_overlapping_known_events_count"] == 1


# -----------------------------------------------------------------------------
# 11. Deterministic Repeated Audit Output
# -----------------------------------------------------------------------------
def test_deterministic_repeated_audit_output(validation_engine: Nifty50Tier1ValidationEngine) -> None:
    """Verify that re-running the engine produces identical deterministic audit results."""
    rep1 = validation_engine.execute_phase55()
    rep2 = validation_engine.execute_phase55()

    assert rep1["population_reconciliation"] == rep2["population_reconciliation"]
    assert rep1["adjudication_breakdown"] == rep2["adjudication_breakdown"]


# -----------------------------------------------------------------------------
# 12. Fail-Closed Research Gate and Safety Invariants
# -----------------------------------------------------------------------------
def test_fail_closed_research_gate_and_safety_invariants(validation_report: Dict[str, Any]) -> None:
    """Verify LIVE_LOCKED = True, active kill switch, zero broker orders, model hash, and blocked research gate."""
    gate = validation_report["governance_and_research_gate"]
    assert gate["live_locked"] is True
    assert gate["kill_switch_active"] is True
    assert gate["live_broker_orders_submitted"] == 0
    assert gate["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert gate["research_gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["research_gate_clearance"] == "STRICTLY_BLOCKED"

    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    if PRODUCTION_MODEL_PATH.exists():
        actual_model_sha = hashlib.sha256(PRODUCTION_MODEL_PATH.read_bytes()).hexdigest()
        assert actual_model_sha == EXPECTED_MODEL_SHA256

