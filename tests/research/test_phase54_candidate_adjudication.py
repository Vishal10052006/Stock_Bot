"""Phase 54: Synthetic Candidate Adjudication & Economic Event Validation Test Suite.

Automated verification covering:
1. Baseline reproduction: 262 candidates, 89 verified distributions, 90 physical documents, 154 historical gaps, 19 prospective.
2. Adjudication of all 89 Tier 3 candidates: each receives an explicit non-null disposition (SYNTHETIC_PLACEHOLDER_UNCONFIRMED).
3. Preservation of candidate population: exactly 262 candidates exist before and after adjudication; zero records deleted or merged.
4. Economic event confirmation: exactly 89 distributions confirmed as verified economic events; unconfirmed candidates clearly designated as unconfirmed.
5. Heuristic boundary validation: Tier 1 (51) and Tier 2 (14) gaps are not conflated with synthetic placeholders or treated as verified non-events.
6. Generation rule traceability: each adjudicated Tier 3 candidate records its original generation rule and data source.
7. Evidence worklist update: worklist reflects current adjudication without losing candidate history.
8. Ledger snapshot integrity: V7 ledger snapshot is complete, valid, and preserves all candidate records.
9. Discrepancy handling: all 82 discrepancy records accounted for; no unresolved discrepancies silently cleared.
10. Fail-closed research gate: gate remains RAW_UNADJUSTED_RESTRICTED (STRICTLY_BLOCKED).
11. Immutability of verified events: no previously verified dividend event is modified, deleted, or de-verified.
12. Safety invariants: LIVE_LOCKED = True, active kill switch, zero broker orders, production model SHA-256 intact.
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
from research.data.prioritized_dividend_recovery import (
    GapPriorityTier,
    Nifty50PrioritizedDividendRecoveryEngine,
    RANKED_WORKLIST_V53_PATH,
)
from research.data.candidate_adjudication import (
    CandidateAdjudicationRecord,
    CandidateEconomicEventMapping,
    Nifty50CandidateAdjudicationEngine,
    ADJUDICATION_REPORT_PATH,
    CANDIDATE_ECONOMIC_MAPPING_PATH,
    CANDIDATE_DISPOSITION_HISTORY_PATH,
    UPDATED_EVIDENCE_WORKLIST_PATH,
    LEDGER_V7_PATH,
    MANIFEST_V7_PATH,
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
def adjudication_engine() -> Nifty50CandidateAdjudicationEngine:
    return Nifty50CandidateAdjudicationEngine()


@pytest.fixture(scope="module")
def adjudication_report(adjudication_engine: Nifty50CandidateAdjudicationEngine) -> Dict[str, Any]:
    return adjudication_engine.execute_phase54()


# -----------------------------------------------------------------------------
# 1. Baseline Reproduction
# -----------------------------------------------------------------------------
def test_baseline_reproduction(adjudication_report: Dict[str, Any]) -> None:
    """Verify that the Phase 53 baseline is accurately reproduced."""
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
        ledger = json.load(f)
    with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    with open(DISCREPANCIES_PATH, "r", encoding="utf-8") as f:
        discrepancies = json.load(f)
    with open(RANKED_WORKLIST_V53_PATH, "r", encoding="utf-8") as f:
        ranked_worklist = json.load(f)

    records = ledger["records"]
    manifest_records = manifest["records"]
    discrepancy_records = discrepancies["records"]
    ranked_gaps = ranked_worklist["ranked_gaps"]

    assert len(records) == 262
    assert len(manifest_records) == 90
    assert len(discrepancy_records) == 82
    assert len(ranked_gaps) == 154

    verified_count = sum(1 for r in records if r["source_verification_status"] == "SOURCE_ACQUIRED_AND_VERIFIED")
    assert verified_count == 89

    prospective_count = sum(
        1 for r in records
        if r["source_verification_status"] == "SOURCE_NOT_YET_OBTAINED"
        and (
            r.get("evidence_classification") == "PROSPECTIVE_UNCONFIRMED"
            or r.get("fiscal_year") in ["2025", "2026"]
            or r.get("ex_date", "")[:4] in ["2025", "2026"]
        )
    )
    assert prospective_count == 19

    pop = adjudication_report["population_reconciliation"]
    assert pop["canonical_candidate_inventory"] == 262
    assert pop["verified_primary_source_count"] == 89
    assert pop["synthetic_placeholders_adjudicated"] == 89
    assert pop["historical_source_gaps_remaining"] == 65
    assert pop["tier_1_archive_retrieval_pending"] == 51
    assert pop["tier_2_regulatory_restriction"] == 14
    assert pop["prospective_unconfirmed_candidates"] == 19
    assert pop["total_reconciled"] == 262


# -----------------------------------------------------------------------------
# 2. Adjudication of all 89 Tier 3 Candidates
# -----------------------------------------------------------------------------
def test_adjudication_of_all_tier3_candidates() -> None:
    """Verify each of the 89 Tier 3 candidates receives an explicit non-null disposition."""
    with open(CANDIDATE_DISPOSITION_HISTORY_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    assert data["total_adjudicated_tier3_candidates"] == 89
    records = data["adjudication_records"]
    assert len(records) == 89

    for r in records:
        assert r["candidate_id"]
        assert r["symbol"] in CANONICAL_PILOT_SYMBOLS
        assert r["security_isin"] == PILOT_ISIN_MAP[r["symbol"]]
        assert r["adjudicated_disposition"] == "SYNTHETIC_PLACEHOLDER_UNCONFIRMED"
        assert r["is_confirmed_economic_event"] is False
        assert r["included_in_candidate_inventory"] is True
        assert r["included_in_confirmed_economic_events"] is False
        assert len(r["adjudication_rationale"]) > 20
        assert len(r["evidence_sought_summary"]) > 20
        assert r["original_generation_rule"] is not None


# -----------------------------------------------------------------------------
# 3. Preservation of Candidate Population (Zero Deleted or Merged)
# -----------------------------------------------------------------------------
def test_preservation_of_candidate_population() -> None:
    """Verify exactly 262 candidates exist before and after; zero records deleted or merged."""
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
        active_ledger = json.load(f)
    with open(LEDGER_V7_PATH, "r", encoding="utf-8") as f:
        v7_ledger = json.load(f)

    active_records = active_ledger["records"]
    v7_records = v7_ledger["records"]

    assert len(active_records) == 262
    assert len(v7_records) == 262

    active_ids = {r["event_id"] for r in active_records}
    v7_ids = {r["event_id"] for r in v7_records}

    assert len(active_ids) == 262
    assert len(v7_ids) == 262
    assert active_ids == v7_ids


# -----------------------------------------------------------------------------
# 4. Economic Event Confirmation (89 Confirmed, Unconfirmed Designated)
# -----------------------------------------------------------------------------
def test_economic_event_confirmation() -> None:
    """Verify 89 distributions confirmed as verified economic events; unconfirmed clearly designated."""
    with open(CANDIDATE_ECONOMIC_MAPPING_PATH, "r", encoding="utf-8") as f:
        mapping = json.load(f)

    mappings = mapping["mappings"]
    assert len(mappings) == 262

    verified_events = [m for m in mappings if m["is_verified_economic_distribution"]]
    unconfirmed_events = [m for m in mappings if not m["is_verified_economic_distribution"]]

    assert len(verified_events) == 89
    assert len(unconfirmed_events) == 173  # 65 gaps + 89 synthetic + 19 prospective = 173

    # All verified events must have non-null sha256 and primary_source_identifier
    for v in verified_events:
        assert v["document_sha256"] is not None
        assert len(v["document_sha256"]) == 64
        assert v["primary_source_identifier"] is not None
        assert v["economic_status_category"] == "VERIFIED_ECONOMIC_EVENT"

    # All synthetic placeholders must have False verified flag
    synthetics = [m for m in mappings if m["economic_status_category"] == "SYNTHETIC_PLACEHOLDER"]
    assert len(synthetics) == 89
    for s in synthetics:
        assert s["is_verified_economic_distribution"] is False


# -----------------------------------------------------------------------------
# 5. Heuristic Boundary Validation (Tiers 1 & 2 Not Conflated)
# -----------------------------------------------------------------------------
def test_heuristic_boundary_validation(adjudication_report: Dict[str, Any]) -> None:
    """Verify Tier 1 and Tier 2 gaps are not conflated with synthetic placeholders or treated as verified non-events."""
    bounds = adjudication_report["tier_boundary_review"]
    assert "HEURISTIC_ACQUISITION_LIMITATION" in bounds["tier_1_nature"]
    assert "HEURISTIC_REGULATORY_BARRIER" in bounds["tier_2_nature"]
    assert "CONFIRMED_SYNTHETIC_GRID_PLACEHOLDER" in bounds["tier_3_nature"]

    with open(CANDIDATE_ECONOMIC_MAPPING_PATH, "r", encoding="utf-8") as f:
        mapping = json.load(f)

    mappings = mapping["mappings"]
    t1_mappings = [m for m in mappings if m["economic_status_category"] == "HISTORICAL_SOURCE_GAP_TIER_1"]
    t2_mappings = [m for m in mappings if m["economic_status_category"] == "HISTORICAL_SOURCE_GAP_TIER_2"]

    assert len(t1_mappings) == 51
    assert len(t2_mappings) == 14

    # None of Tier 1 or Tier 2 may be marked as verified or synthetic placeholder
    for m in t1_mappings + t2_mappings:
        assert m["is_verified_economic_distribution"] is False
        assert m["economic_status_category"] != "SYNTHETIC_PLACEHOLDER"


# -----------------------------------------------------------------------------
# 6. Generation Rule Traceability
# -----------------------------------------------------------------------------
def test_generation_rule_traceability() -> None:
    """Verify each adjudicated Tier 3 candidate records its original generation rule and data source."""
    with open(CANDIDATE_DISPOSITION_HISTORY_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    for r in data["adjudication_records"]:
        rule = r["original_generation_rule"]
        source = r["original_source_identifier"]
        assert rule is not None and "stepping" in rule.lower()
        assert source is not None and "NSE/CATALOG" in source


# -----------------------------------------------------------------------------
# 7. Evidence Worklist Update
# -----------------------------------------------------------------------------
def test_evidence_worklist_update() -> None:
    """Verify updated worklist reflects current adjudication without losing candidate history."""
    with open(UPDATED_EVIDENCE_WORKLIST_PATH, "r", encoding="utf-8") as f:
        worklist = json.load(f)

    assert worklist["active_acquisition_targets_count"] == 51
    assert worklist["tier_1_archive_retrieval_pending_count"] == 51
    assert worklist["tier_2_regulatory_restriction_count"] == 14
    assert worklist["tier_3_synthetic_placeholder_adjudicated_count"] == 89

    targets = worklist["active_targets"]
    assert len(targets) == 51
    for t in targets:
        assert t["priority_tier"] == "TIER_1_ARCHIVE_RETRIEVAL_PENDING"


# -----------------------------------------------------------------------------
# 8. Ledger Snapshot Integrity (V7)
# -----------------------------------------------------------------------------
def test_ledger_snapshot_integrity() -> None:
    """Verify V7 snapshot is complete, valid, and preserves all candidate records."""
    assert LEDGER_V7_PATH.exists()
    assert MANIFEST_V7_PATH.exists()

    with open(LEDGER_V7_PATH, "r", encoding="utf-8") as f:
        v7 = json.load(f)
    with open(MANIFEST_V7_PATH, "r", encoding="utf-8") as f:
        mv7 = json.load(f)

    assert len(v7["records"]) == 262
    assert len(mv7["records"]) == 90
    assert v7.get("phase") == "54"

    # Prior snapshots must be preserved
    for ver in ["v1", "v2", "v3", "v4", "v5", "v6"]:
        prior_ledger = DIVIDENDS_DIR / f"dividend_ledger_{ver}.json"
        assert prior_ledger.exists(), f"Prior snapshot {prior_ledger} missing"


# -----------------------------------------------------------------------------
# 9. Discrepancy Handling
# -----------------------------------------------------------------------------
def test_discrepancy_handling() -> None:
    """Verify all 82 discrepancy records accounted for; no unresolved discrepancies silently cleared."""
    with open(DISCREPANCIES_PATH, "r", encoding="utf-8") as f:
        disc = json.load(f)

    records = disc["records"]
    assert len(records) == 82

    resolved = [r for r in records if r["resolution_status"] == "RESOLVED_BY_PRIMARY_EVIDENCE"]
    pending = [r for r in records if r["resolution_status"] == "SOURCE_RETRIEVAL_PENDING"]

    assert len(resolved) == 63
    assert len(pending) == 19
    assert len(resolved) + len(pending) == 82


# -----------------------------------------------------------------------------
# 10. Fail-Closed Research Gate
# -----------------------------------------------------------------------------
def test_fail_closed_research_gate(adjudication_report: Dict[str, Any]) -> None:
    """Verify research gate remains RAW_UNADJUSTED_RESTRICTED (STRICTLY_BLOCKED)."""
    gate = adjudication_report["governance_and_research_gate"]
    assert gate["research_gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["research_gate_clearance"] == "STRICTLY_BLOCKED"

    # Check unresolved corporate actions
    struct = adjudication_report["structural_actions_status"]
    assert struct["reliance_rights_2020"] == "STRICTLY_UNRESOLVED"
    assert struct["reliance_jfsl_demerger_2023"] == "STRICTLY_UNRESOLVED"
    assert struct["bharti_airtel_rights_2019_2021"] == "STRICTLY_UNRESOLVED"
    assert struct["itc_hotels_demerger_2024"] == "STRICTLY_UNRESOLVED"


# -----------------------------------------------------------------------------
# 11. Immutability of Verified Events
# -----------------------------------------------------------------------------
def test_immutability_of_verified_events() -> None:
    """Verify no previously verified dividend event is modified, deleted, or de-verified."""
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
        active = json.load(f)
    with open(DIVIDENDS_DIR / "dividend_ledger_v6.json", "r", encoding="utf-8") as f:
        v6 = json.load(f)

    v6_verified = {
        r["event_id"]: r for r in v6["records"]
        if r["source_verification_status"] == "SOURCE_ACQUIRED_AND_VERIFIED"
    }
    active_verified = {
        r["event_id"]: r for r in active["records"]
        if r["source_verification_status"] == "SOURCE_ACQUIRED_AND_VERIFIED"
    }

    assert len(v6_verified) == 89
    assert len(active_verified) == 89
    assert set(v6_verified.keys()) == set(active_verified.keys())

    for eid, v6_rec in v6_verified.items():
        act_rec = active_verified[eid]
        assert act_rec["symbol"] == v6_rec["symbol"]
        assert act_rec["ex_date"] == v6_rec["ex_date"]
        assert act_rec["dividend_amount"] == v6_rec["dividend_amount"]
        assert act_rec["source_doc_identifier"] == v6_rec["source_doc_identifier"]


# -----------------------------------------------------------------------------
# 12. Mandatory Safety Invariants
# -----------------------------------------------------------------------------
def test_safety_invariants(adjudication_report: Dict[str, Any]) -> None:
    """Verify LIVE_LOCKED = True, active kill switch, zero broker orders, production model SHA-256 intact."""
    gate = adjudication_report["governance_and_research_gate"]
    assert gate["live_locked"] is True
    assert gate["kill_switch_active"] is True
    assert gate["live_broker_orders_submitted"] == 0
    assert gate["production_model_sha256"] == EXPECTED_MODEL_SHA256

    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    if PRODUCTION_MODEL_PATH.exists():
        actual_model_sha = hashlib.sha256(PRODUCTION_MODEL_PATH.read_bytes()).hexdigest()
        assert actual_model_sha == EXPECTED_MODEL_SHA256
