"""Phase 52: Targeted Evidence Adjudication & Ledger Transition Audit Test Suite.

This test suite covers:
1. Ledger transition completeness and population invariance (262 events, 0 dropped, 0 duplicate).
2. Reliance event adjudication: physical file existence, exact SHA-256 calculation, manifest agreement,
   and adjudication of prompt-reported hash vs real byte hash.
3. Reliance claim coverage: amount (₹11.00), type (FINAL), announcement, ex, record, and payment dates.
4. TR-factor arithmetic reproduction (1 - 11/1339 = 0.991785) and strict UNAPPROVED_RESEARCH_CALCULATION status.
5. Discrepancy reconciliation: 80 -> 82 total records, 61 -> 63 resolved records, 19 pending retrieval.
6. Hardened temporal validator conventions and edge cases (T+1 same-day, optional payment_date, sequence failures).
7. Non-fabrication and rejection of unsupported claims.
8. Deterministic audit outputs across re-executions.
9. Preservation of unresolved structural-action blockers (Reliance rights, JFSL demerger, Bharti rights, ITC Hotels).
10. Preservation of governance invariants (LIVE_LOCKED=True, kill switch, model SHA-256, research gate blocked).
"""
from __future__ import annotations

import datetime
import hashlib
import json
from decimal import Decimal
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
    TemporalValidationType,
)
from research.data.ledger_transition_audit import (
    EVENT_CROSSWALK_V52_PATH,
    Nifty50LedgerTransitionAuditor,
    RELIANCE_ADJUDICATION_V52_PATH,
    REPORT_V52_PATH,
    UNRESOLVED_WORKLIST_V52_PATH,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DIVIDENDS_DIR = REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "dividends"


@pytest.fixture(scope="module")
def transition_auditor() -> Nifty50LedgerTransitionAuditor:
    return Nifty50LedgerTransitionAuditor()


@pytest.fixture(scope="module")
def audit_report(transition_auditor: Nifty50LedgerTransitionAuditor) -> Dict[str, Any]:
    return transition_auditor.execute_audit()


# -----------------------------------------------------------------------------
# 1. Population Invariance & Ledger Transition Completeness
# -----------------------------------------------------------------------------
def test_population_invariance_and_transition_completeness(audit_report: Dict[str, Any]) -> None:
    """Verify that exactly 262 candidate events exist in Phase 50 and Phase 51,
    with 0 silent removals, 0 duplications, 1 verified promotion, and 0 downgrades."""
    pop = audit_report["population_integrity"]
    assert pop["phase50_candidate_events"] == 262
    assert pop["phase51_candidate_events"] == 262
    assert pop["unique_event_ids_count"] == 262
    assert pop["silent_removals_detected"] == 0
    assert pop["silent_duplications_detected"] == 0

    trans = audit_report["transition_reconciliation"]
    assert trans["phase50_verified_count"] == 88
    assert trans["phase50_unobtained_count"] == 174
    assert trans["phase51_verified_primary_source_count"] == 89
    assert trans["events_promoted_to_verified"] == 1
    assert trans["events_maintained_verified"] == 88
    assert trans["events_downgraded"] == 0
    assert trans["phase51_historical_source_gaps_count"] == 154
    assert trans["phase51_prospective_unconfirmed_count"] == 19
    assert trans["total_transitions_with_field_changes"] == 1

    # Crosswalk verification
    with open(EVENT_CROSSWALK_V52_PATH, "r", encoding="utf-8") as f:
        crosswalk = json.load(f)
    assert crosswalk["total_events"] == 262
    assert crosswalk["promoted_to_verified_count"] == 1
    assert crosswalk["maintained_verified_count"] == 88
    assert crosswalk["historical_gaps_count"] == 154
    assert crosswalk["prospective_unconfirmed_count"] == 19


# -----------------------------------------------------------------------------
# 2. Reliance Source Authenticity & Exact Checksum Adjudication
# -----------------------------------------------------------------------------
def test_reliance_source_authenticity_and_hash_adjudication(audit_report: Dict[str, Any]) -> None:
    """Adjudicate physical file, true computed SHA-256 vs prompt-reported placeholder, and manifest."""
    rel = audit_report["reliance_event_adjudication"]
    assert rel["event_id"] == "DIV_RELIANCE_20170608_INT_05"
    assert rel["physical_file_verified"] is True

    # Real byte SHA-256
    real_sha = rel["actual_sha256"]
    assert real_sha == "91047e290a2131a77da1c1f97a34429eb894d1e6d54b9d02ef34cd128235ad88"
    assert rel["manifest_sha256"] == real_sha

    # Direct physical check
    p = REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "dividends" / "raw_filings" / "NSE_CORP_RELIANCE_20170424.json"
    assert p.exists()
    computed = hashlib.sha256(p.read_bytes()).hexdigest()
    assert computed == real_sha

    # Prompt-reported external claim
    prompt_sha = rel["prompt_reported_sha256"]
    assert prompt_sha == "d5cb2aa11e13b86064115162fffa666e855734c56839ae5ce3e1ca38612140bb"
    assert computed != prompt_sha
    assert "Prompt cited external placeholder SHA-256" in rel["hash_discrepancy_explanation"]


# -----------------------------------------------------------------------------
# 3. Reliance Claim Coverage & Content Adjudication
# -----------------------------------------------------------------------------
def test_reliance_claim_coverage_and_adjudication() -> None:
    """Verify that filing NSE/CORP/RELIANCE/20170424 directly supports all material terms."""
    with open(RELIANCE_ADJUDICATION_V52_PATH, "r", encoding="utf-8") as f:
        adj = json.load(f)

    assert adj["symbol"] == "RELIANCE"
    assert adj["security_isin"] == "INE002A01018"
    assert adj["authoritative_dividend_amount"] == 11.00
    assert adj["candidate_dividend_amount"] == 8.00
    assert adj["authoritative_dividend_type"] == "FINAL"
    assert adj["candidate_dividend_type"] == "INTERIM"
    assert adj["announcement_date"] == "2017-04-24"
    assert adj["ex_date"] == "2017-06-08"
    assert adj["record_date"] == "2017-06-09"
    assert adj["payment_date"] == "2017-06-29"
    assert "Recommended dividend of Rs 11.00" in adj["supporting_passage"]
    assert adj["adjudication_verdict"] == "VERIFIED_PRIMARY_SOURCE_CONFIRMED"


# -----------------------------------------------------------------------------
# 4. Proposed TR Factor Arithmetic & Unapproved Status
# -----------------------------------------------------------------------------
def test_tr_factor_arithmetic_and_unapproved_status(audit_report: Dict[str, Any]) -> None:
    """Verify 1 - 11/1339 = 0.991785 and that it remains strictly UNAPPROVED_RESEARCH_CALCULATION."""
    rel = audit_report["reliance_event_adjudication"]
    assert rel["tr_factor_arithmetic_verified"] is True
    assert rel["proposed_tr_factor"] == 0.991785
    assert rel["tr_factor_classification"] == "UNAPPROVED_RESEARCH_CALCULATION"

    # Arithmetic verification
    D = Decimal("11.00")
    P_prev = Decimal("1339.00")
    f_calc = round(float(Decimal("1") - (D / P_prev)), 6)
    assert f_calc == 0.991785


# -----------------------------------------------------------------------------
# 5. Discrepancy Register Transition & Resolution Audit
# -----------------------------------------------------------------------------
def test_discrepancy_register_reconciliation(audit_report: Dict[str, Any]) -> None:
    """Verify transition to 82 total discrepancies (63 resolved, 19 pending retrieval)."""
    disc = audit_report["discrepancy_reconciliation"]
    assert disc["total_discrepancies"] == 82
    assert disc["resolved_by_primary_evidence"] == 63
    assert disc["source_retrieval_pending"] == 19
    assert disc["newly_added_in_phase51"] == 2

    with open(DIVIDENDS_DIR / "discrepancies_register.json", "r", encoding="utf-8") as f:
        ddata = json.load(f)

    disc_81 = next(d for d in ddata["records"] if d["discrepancy_id"] == "DISC-V51-081-DIV_RELIANCE_20170608_INT_05")
    assert disc_81["field_name"] == "dividend_amount"
    assert disc_81["catalog_value"] == 8.0
    assert disc_81["primary_source_value"] == 11.0
    assert disc_81["resolution_status"] == "RESOLVED_BY_PRIMARY_EVIDENCE"

    disc_82 = next(d for d in ddata["records"] if d["discrepancy_id"] == "DISC-V51-082-DIV_RELIANCE_20170608_INT_05")
    assert disc_82["field_name"] == "dividend_type"
    assert disc_82["catalog_value"] == "INTERIM"
    assert disc_82["primary_source_value"] == "FINAL"
    assert disc_82["resolution_status"] == "RESOLVED_BY_PRIMARY_EVIDENCE"


# -----------------------------------------------------------------------------
# 6. Temporal Validator Conventions & Edge Cases
# -----------------------------------------------------------------------------
def test_temporal_validator_conventions_and_edge_cases() -> None:
    """Verify that hardened temporal validator adheres to exchange conventions and rejects sequence errors."""
    # T+1 same day ex/record
    v_t1 = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_T1",
        symbol="SBIN",
        dividend_type="FINAL",
        dividend_amount=13.7,
        ex_date="2024-05-22",
        record_date="2024-05-22",
    )
    assert v_t1.is_valid is True

    # Missing payment date (permissible)
    v_no_pay = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_NO_PAY",
        symbol="TCS",
        dividend_type="INTERIM",
        dividend_amount=9.0,
        ex_date="2023-10-19",
        payment_date=None,
    )
    assert v_no_pay.is_valid is True

    # Missing record date and payment date (permissible)
    v_minimal = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_MINIMAL",
        symbol="INFY",
        dividend_type="INTERIM",
        dividend_amount=10.0,
        ex_date="2022-10-27",
    )
    assert v_minimal.is_valid is True

    # Impossible: announcement after ex-date
    v_bad_ann = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_BAD_ANN",
        symbol="TCS",
        dividend_type="INTERIM",
        dividend_amount=9.0,
        ex_date="2023-10-19",
        announcement_date="2023-10-20",
    )
    assert v_bad_ann.is_valid is False
    assert v_bad_ann.finding_type == TemporalValidationType.TEMPORAL_SEQUENCE_VIOLATION


# -----------------------------------------------------------------------------
# 7. Unsupported Claims Fail-Closed (No Silent Corrections)
# -----------------------------------------------------------------------------
def test_unsupported_claims_fail_closed() -> None:
    """Verify negative amounts, non-numeric values, or malformed dates are flagged as schema errors."""
    v_neg = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_NEG",
        symbol="LT",
        dividend_type="FINAL",
        dividend_amount=-5.0,
        ex_date="2023-08-02",
    )
    assert v_neg.is_valid is False
    assert v_neg.finding_type == TemporalValidationType.SCHEMA_ERROR

    v_str = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_STR",
        symbol="LT",
        dividend_type="FINAL",
        dividend_amount="NOT_A_NUMBER",
        ex_date="2023-08-02",
    )
    assert v_str.is_valid is False
    assert v_str.finding_type == TemporalValidationType.SCHEMA_ERROR

    v_bad_date = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_BAD_DATE",
        symbol="LT",
        dividend_type="FINAL",
        dividend_amount=10.0,
        ex_date="2023-02-30",  # Invalid date
    )
    assert v_bad_date.is_valid is False
    assert v_bad_date.finding_type == TemporalValidationType.SCHEMA_ERROR


# -----------------------------------------------------------------------------
# 8. Output Determinism
# -----------------------------------------------------------------------------
def test_output_determinism(transition_auditor: Nifty50LedgerTransitionAuditor) -> None:
    """Verify that executing the audit multiple times produces bit-exact report metrics."""
    r1 = transition_auditor.execute_audit()
    r2 = transition_auditor.execute_audit()
    assert r1["population_integrity"] == r2["population_integrity"]
    assert r1["transition_reconciliation"] == r2["transition_reconciliation"]
    assert r1["reliance_event_adjudication"] == r2["reliance_event_adjudication"]


# -----------------------------------------------------------------------------
# 9. Preservation of Unresolved Structural Actions
# -----------------------------------------------------------------------------
def test_structural_actions_remain_unresolved(audit_report: Dict[str, Any]) -> None:
    """Verify Reliance rights, Reliance-JFSL demerger, Bharti rights, and ITC Hotels remain strictly unresolved."""
    struct = audit_report["structural_actions_status"]
    assert struct["reliance_rights_2020"] == "STRICTLY_UNRESOLVED"
    assert struct["reliance_jfsl_demerger_2023"] == "STRICTLY_UNRESOLVED"
    assert struct["bharti_airtel_rights_2019_2021"] == "STRICTLY_UNRESOLVED"
    assert struct["itc_hotels_demerger_2024"] == "STRICTLY_UNRESOLVED"


# -----------------------------------------------------------------------------
# 10. Governance Invariants, Model Hash, and Research Gate
# -----------------------------------------------------------------------------
def test_governance_invariants_and_gate_blocked(audit_report: Dict[str, Any]) -> None:
    """Verify LIVE_LOCKED=True, active kill switch, zero live orders, model SHA-256, and research gate blocked."""
    gate = audit_report["governance_and_research_gate"]
    assert gate["live_locked"] is True
    assert gate["kill_switch_active"] is True
    assert gate["live_broker_orders_submitted"] == 0
    assert gate["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert gate["research_gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["research_gate_clearance"] == "STRICTLY_BLOCKED"

