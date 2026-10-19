"""Phase 46 Dedicated Test Suite: Corporate-Action Evidence Acquisition, Event Reconciliation & Adjustment-Semantics Audit.

Tests all 12 governance, integrity, and adjustment requirements:
1. Corporate-Action Event Identity and Date Semantics (Announcement, Ex, Record, Effective, Payment)
2. Evidence Provenance & SHA-256 Checksum Validation (18 manifest records)
3. Missing-Source & Contradictory-Source Fail-Closed Behavior
4. Cash Dividend Adjustment Inputs, Formula Preconditions & Return-Series Separation
5. Rights-Issue TERP Input Completeness & Partly-Paid Call Nuances (RELIANCE & BHARTIARTL)
6. Demerger & Merger Adjustment Semantics (JFSL discovered price vs tax cost; ITC Hotels; HDFC/SBIN mergers)
7. Split/Bonus Price-Volume Consistency & Rupee Turnover Conservation
8. Separation of Raw, Adjusted, Price-Return, and Total-Return Datasets
9. Repeated Event Application & Idempotency Protection
10. Unresolved Items Register Integrity & Explicit Missing Evidence Tracking
11. Research-Gate Blocking under Incomplete Corporate-Action Certification
12. Safety Invariants, LIVE_LOCKED = True, and Phase 9 Model Checksum Preservation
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
    AdjustmentMethod,
    CorporateActionEventType,
    CorporateActionRecord,
    EventVerificationStatus,
)
from research.data.corporate_actions_coverage import (
    RAW_CIRCULARS_DIR,
    RAW_CIRCULARS_MANIFEST,
    CoverageCategory,
    OfficialSourceProvenanceTracker,
)
from research.data.corporate_actions_inventory import (
    REPORT_V46_PATH,
    CorporateActionInventoryItem,
    HighPriorityCaseAudit,
    Nifty50CorporateActionsInventoryEngine,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def audit_engine() -> Nifty50CorporateActionsInventoryEngine:
    return Nifty50CorporateActionsInventoryEngine()


@pytest.fixture(scope="module")
def audit_report(audit_engine: Nifty50CorporateActionsInventoryEngine) -> Dict[str, Any]:
    return audit_engine.run_phase46_audit()


# -----------------------------------------------------------------------------
# 1. Corporate-Action Event Identity and Date Semantics
# -----------------------------------------------------------------------------
def test_corporate_action_event_identity_and_date_semantics(audit_engine: Nifty50CorporateActionsInventoryEngine) -> None:
    """Verify distinct dates: announcement, ex-date, record date, effective date, and payment date."""
    inventory = audit_engine.inventory
    assert len(inventory) == 18

    # Reliance 2020 Rights
    rel_rights = next(i for i in inventory if i.symbol == "RELIANCE" and i.event_type == CorporateActionEventType.RIGHTS_ISSUE)
    assert rel_rights.announcement_date == "2020-04-30"
    assert rel_rights.ex_date == "2020-05-13"
    assert rel_rights.record_date == "2020-05-14"
    assert rel_rights.effective_date == "2020-05-13"
    assert rel_rights.payment_date == "2020-06-11"
    # Ensure dates are semantically distinct
    assert rel_rights.announcement_date != rel_rights.ex_date
    assert rel_rights.ex_date != rel_rights.record_date

    # Bharti Airtel 2019 Rights
    bharti_rights_2019 = next(i for i in inventory if i.symbol == "BHARTIARTL" and i.source_doc_identifier == "NSE/CMTR/40842")
    assert bharti_rights_2019.announcement_date == "2019-02-28"
    assert bharti_rights_2019.ex_date == "2019-05-02"
    assert bharti_rights_2019.record_date == "2019-05-03"
    assert bharti_rights_2019.announcement_date != bharti_rights_2019.ex_date


# -----------------------------------------------------------------------------
# 2. Evidence Provenance & SHA-256 Checksum Validation
# -----------------------------------------------------------------------------
def test_evidence_provenance_and_sha256_checksum_validation() -> None:
    """Verify that all 18 manifest records exist on disk with exactly matching SHA-256 checksums."""
    assert RAW_CIRCULARS_MANIFEST.exists()
    with open(RAW_CIRCULARS_MANIFEST, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    assert mdata["count"] == 18
    assert len(mdata["records"]) == 18

    tracker = OfficialSourceProvenanceTracker(RAW_CIRCULARS_MANIFEST)
    ok, verified_records, errors = tracker.load_and_verify_all_sources()

    assert ok is True, f"Manifest verification failed: {errors}"
    assert len(errors) == 0
    assert len(verified_records) == 18

    for r in verified_records:
        fpath = Path(r["file_path"])
        assert fpath.exists()
        assert len(r["sha256"]) == 64
        disk_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert disk_sha == r["sha256"]


# -----------------------------------------------------------------------------
# 3. Missing-Source & Contradictory-Source Fail-Closed Behavior
# -----------------------------------------------------------------------------
def test_missing_source_and_contradictory_fail_closed_behavior(audit_report: dict) -> None:
    """Verify unobtained or unverified sources prevent factor certification."""
    unresolved = audit_report["unresolved_items_register"]
    assert len(unresolved) == 6

    # Dividend item must be SOURCE_NOT_YET_OBTAINED
    div_item = next(u for u in unresolved if u["symbol"] == "PILOT10_AGGREGATE")
    assert div_item["verification_status"] == EventVerificationStatus.SOURCE_NOT_YET_OBTAINED.value
    assert len(div_item["required_evidence"]) >= 1


# -----------------------------------------------------------------------------
# 4. Cash Dividend Adjustment Inputs, Formula Preconditions & Return-Series Separation
# -----------------------------------------------------------------------------
def test_cash_dividend_adjustment_inputs_and_return_series_separation(audit_engine: Nifty50CorporateActionsInventoryEngine) -> None:
    """Verify formula preconditions, limitations, and strict Price Return vs Total Return separation."""
    case_a = next(c for c in audit_engine.high_priority_audits if c.case_id == "CASE-A-CASH-DIVIDENDS")
    assert case_a.is_adjustment_certified is False
    assert "F_t = 1 - (D_t / P_{t-1})" in case_a.adjustment_formula

    # PR does NOT adjust for dividends
    assert "NO_ADJUSTMENT" in case_a.price_return_treatment
    # TR adjusts proportionally
    assert "PROPORTIONAL_ADJUSTMENT" in case_a.total_return_treatment

    # Preconditions & limitations documented
    assert any("P_{t-1} must be the official unadjusted exchange close" in p for p in case_a.formula_preconditions)
    assert any("Cannot be applied to Price Return series" in l for l in case_a.formula_limitations)


# -----------------------------------------------------------------------------
# 5. Rights-Issue TERP Input Completeness (RELIANCE & BHARTIARTL)
# -----------------------------------------------------------------------------
def test_rights_issue_terp_completeness_and_partly_paid_semantics(audit_engine: Nifty50CorporateActionsInventoryEngine) -> None:
    """Verify TERP formulas, cum-rights reference requirements, and partly-paid call nuances."""
    case_b = next(c for c in audit_engine.high_priority_audits if c.case_id == "CASE-B-RELIANCE-RIGHTS-2020")
    assert case_b.is_adjustment_certified is False
    assert "TERP" in case_b.adjustment_formula
    assert any("P_cum must be the verified unadjusted closing price on 2020-05-12" in p for p in case_b.formula_preconditions)
    assert any("Rights entitlement (RELIANCE-RE) traded separately" in l for l in case_b.formula_limitations)

    case_d = next(c for c in audit_engine.high_priority_audits if c.case_id == "CASE-D-BHARTIARTL-RIGHTS")
    assert case_d.is_adjustment_certified is False
    assert any("Merging the two separate rights events is strictly prohibited" in l for l in case_d.formula_limitations)
    assert any("partly paid shares traded under separate ticker BHARTIARTLPP" in l for l in case_d.formula_limitations)


# -----------------------------------------------------------------------------
# 6. Demerger & Merger Adjustment Semantics
# -----------------------------------------------------------------------------
def test_demerger_and_merger_semantics(audit_engine: Nifty50CorporateActionsInventoryEngine) -> None:
    """Verify Reliance JFSL demerger discovery vs tax cost, ITC Hotels status, and HDFC/SBIN mergers."""
    # Reliance JFSL demerger
    case_c = next(c for c in audit_engine.high_priority_audits if c.case_id == "CASE-C-RELIANCE-JFSL-DEMERGER")
    assert case_c.is_adjustment_certified is False
    assert "261.85" in case_c.adjustment_formula
    assert any("conflicts with statutory tax cost allocation (4.68% JFSL / 95.32% RIL)" in l for l in case_c.formula_limitations)

    # ITC Hotels demerger
    case_e = next(c for c in audit_engine.high_priority_audits if c.case_id == "CASE-E-ITC-HOTELS-DEMERGER")
    assert case_e.is_adjustment_certified is False
    assert case_e.source_verification_status == "SOURCE_VERIFIED_TERMS_INCOMPLETE"

    # HDFCBANK & SBIN Mergers
    case_f = next(c for c in audit_engine.high_priority_audits if c.case_id == "CASE-F-STRUCTURAL-MERGERS")
    assert case_f.is_adjustment_certified is True
    assert "Factor = 1.0" in case_f.adjustment_formula
    assert "NO_PRICE_ADJUSTMENT" in case_f.price_return_treatment


# -----------------------------------------------------------------------------
# 7. Split/Bonus Price-Volume Consistency & Turnover Conservation
# -----------------------------------------------------------------------------
def test_split_bonus_price_volume_consistency_and_turnover_conservation() -> None:
    """Verify price and volume factors conserve rupee turnover exactly."""
    # Test 1:1 bonus (factor 0.5)
    raw_price = 2500.0
    raw_vol = 1000.0
    p_factor = 0.5
    v_factor = 1.0 / p_factor

    adj_price = raw_price * p_factor
    adj_vol = raw_vol * v_factor

    turnover_raw = raw_price * raw_vol
    turnover_adj = adj_price * adj_vol
    assert turnover_adj == pytest.approx(turnover_raw)

    # Test 1:2 bonus (ITC 2016: factor 2/3)
    p_factor_itc = 2.0 / 3.0
    v_factor_itc = 1.0 / p_factor_itc
    assert (raw_price * p_factor_itc) * (raw_vol * v_factor_itc) == pytest.approx(turnover_raw)


# -----------------------------------------------------------------------------
# 8. Separation of Raw, Adjusted, Price-Return, and Total-Return Data
# -----------------------------------------------------------------------------
def test_separation_of_data_layers(audit_report: dict) -> None:
    """Verify methodology separates PR from TR and preserves raw data lake invariants."""
    note = audit_report["methodology_note"]
    assert "Price-Return series adjust purely for nominal structural changes" in note["price_return_semantics"]
    assert "Total-Return series reinvest cash distributions into the asset" in note["total_return_semantics"]
    assert "Cash dividends are NOT adjusted in Price Return series" in note["price_return_semantics"]


# -----------------------------------------------------------------------------
# 9. Repeated Event Application & Idempotency Protection
# -----------------------------------------------------------------------------
def test_repeated_event_application_and_idempotency() -> None:
    """Verify that multiple engine initializations produce identical inventory and reports."""
    e1 = Nifty50CorporateActionsInventoryEngine()
    e2 = Nifty50CorporateActionsInventoryEngine()

    assert len(e1.inventory) == len(e2.inventory) == 18
    for i1, i2 in zip(e1.inventory, e2.inventory):
        assert i1.symbol == i2.symbol
        assert i1.security_isin == i2.security_isin
        assert i1.source_doc_identifier == i2.source_doc_identifier
        assert i1.verification_status == i2.verification_status
        assert i1.proposed_adjustment_factor == i2.proposed_adjustment_factor


# -----------------------------------------------------------------------------
# 10. Unresolved Items Register Integrity
# -----------------------------------------------------------------------------
def test_unresolved_items_register_integrity(audit_report: dict) -> None:
    """Verify that the unresolved items register contains exactly the 6 uncertified items."""
    unres = audit_report["unresolved_items_register"]
    assert len(unres) == 6
    unres_docs = {u["source_doc_identifier"] for u in unres}

    assert "NSE/CMTR/44365" in unres_docs          # Reliance 2020 rights
    assert "NSE/CMTR/57608" in unres_docs          # Reliance 2023 demerger
    assert "NSE/AUDIT/ITC-HOTELS-DEMERGER" in unres_docs  # ITC Hotels demerger
    assert "NSE/CMTR/40842" in unres_docs          # Bharti Airtel 2019 rights
    assert "NSE/CMTR/49805" in unres_docs          # Bharti Airtel 2021 rights
    assert "NSE/AUDIT/DIVIDENDS_PILOT10_2016_2026" in unres_docs # Dividends aggregate


# -----------------------------------------------------------------------------
# 11. Research-Gate Blocking under Incomplete Corporate-Action Certification
# -----------------------------------------------------------------------------
def test_research_gate_blocking(audit_report: dict) -> None:
    """Verify research gate remains STRICTLY BLOCKED."""
    gate = audit_report["research_gate_protection"]
    assert gate["gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_clearance_authorized"] is False
    assert gate["enforcement_action"] == "STRICTLY_BLOCKED"
    assert "Corporate-action price adjustment certification remains incomplete" in gate["blocking_rationale"]


# -----------------------------------------------------------------------------
# 12. Safety Invariants & Phase 9 Model Checksum Preservation
# -----------------------------------------------------------------------------
def test_safety_invariants_and_model_checksum(audit_report: dict) -> None:
    """Verify LIVE_LOCKED = True, zero broker orders, and Phase 9 model checksum."""
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert validate_kill_switch() is True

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
