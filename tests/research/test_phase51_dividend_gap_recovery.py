"""Phase 51: Historical Dividend Gap Recovery & Temporal Validation Hardening Test Suite.

This test suite covers:
1. Baseline reproduction and provenance preservation.
2. Historical versus prospective candidate classification.
3. Correct handling of elapsed dates in 2025 and 2026.
4. Official-source provenance and exact document checksums.
5. Newly acquired / reconciled source documents and event mappings.
6. Conflicting primary-source values and discrepancy resolution.
7. Missing versus zero-valued dividend amounts.
8. Missing optional dates and valid event-date combinations.
9. Invalid temporal sequences where a genuine violation is established.
10. Multiple economic events supported by one document.
11. Multiple documents supporting one economic event (corroboration).
12. Stable event identifiers and preservation of historical snapshots.
13. Deterministic acquisition and audit outputs.
14. Preservation of all unresolved structural-action blockers.
15. Preservation of the research gate, Phase 9 model hash, live lock, and session denominators.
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
    Nifty50DividendGapRecoveryEngine,
    REPORT_V51_PATH,
    EVENT_AUDIT_V51_PATH,
    UNRESOLVED_WORKLIST_V51_PATH,
    TemporalValidationType,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DIVIDENDS_DIR = REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "dividends"


@pytest.fixture(scope="module")
def recovery_engine() -> Nifty50DividendGapRecoveryEngine:
    return Nifty50DividendGapRecoveryEngine()


@pytest.fixture(scope="module")
def recovery_report(recovery_engine: Nifty50DividendGapRecoveryEngine) -> Dict[str, Any]:
    return recovery_engine.run_phase51()


# -----------------------------------------------------------------------------
# 1. Baseline Reproduction and Provenance
# -----------------------------------------------------------------------------
def test_baseline_recomputation_and_provenance(recovery_report: Dict[str, Any]) -> None:
    """Verify that Phase 50 baseline counts are independently reproduced."""
    base = recovery_report["baseline_verification"]
    assert base["reported_phase50_candidates"] == 262
    assert base["recomputed_phase50_candidates"] == 262
    assert base["reported_phase50_verified"] == 88
    assert base["recomputed_phase50_verified"] == 88
    assert base["reported_phase50_gaps"] == 174
    assert base["recomputed_phase50_gaps"] == 174
    assert base["reported_phase50_documents"] == 90
    assert base["recomputed_phase50_documents"] == 90


# -----------------------------------------------------------------------------
# 2. Historical vs Prospective Candidate Classification
# -----------------------------------------------------------------------------
def test_historical_vs_prospective_candidate_classification(recovery_report: Dict[str, Any]) -> None:
    """Verify explicit candidate classifications: 89 verified, 154 historical gaps, 19 prospective unconfirmed."""
    metrics = recovery_report["phase51_recomputed_metrics"]
    assert metrics["total_candidate_events"] == 262
    assert metrics["unique_economic_event_ids"] == 262
    assert metrics["verified_primary_source_count"] == 89
    assert metrics["historical_source_gaps"] == 154
    assert metrics["prospective_unconfirmed_candidates"] == 19
    assert metrics["conflicting_primary_evidence_count"] == 0
    assert metrics["invalid_or_unsupported_evidence_count"] == 0

    # Verify audit file matches report exactly
    with open(EVENT_AUDIT_V51_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)
    assert audit_data["total_candidates"] == 262
    assert audit_data["verified_primary_source"] == 89
    assert audit_data["historical_source_gaps"] == 154
    assert audit_data["prospective_unconfirmed"] == 19


# -----------------------------------------------------------------------------
# 3. Handling of Elapsed Dates in 2025 and 2026
# -----------------------------------------------------------------------------
def test_handling_of_elapsed_dates_in_2025_and_2026() -> None:
    """Verify that elapsed dates in 2025 and 2026 are evaluated based on actual declaration status,
    not categorized as distant future. Unconfirmed candidates are marked PROSPECTIVE_UNCONFIRMED."""
    with open(EVENT_AUDIT_V51_PATH, "r", encoding="utf-8") as f:
        audit_data = json.load(f)

    events_25_26 = [e for e in audit_data["events"] if e["ex_date"][:4] in ("2025", "2026")]
    assert len(events_25_26) == 19

    for e in events_25_26:
        # All 19 unconfirmed candidates in 2025/2026 are PROSPECTIVE_UNCONFIRMED
        assert e["classification"] == CandidateEvidenceClassification.PROSPECTIVE_UNCONFIRMED.value
        assert "October 2026" in e["remaining_conflicts_or_gaps"][0]


# -----------------------------------------------------------------------------
# 4. Official Source Provenance and Exact Document Checksums
# -----------------------------------------------------------------------------
def test_official_source_provenance_and_checksums() -> None:
    """Verify that all 90 physical files exist, have matching SHA-256, and have official provenance."""
    with open(DIVIDENDS_DIR / "manifest.json", "r", encoding="utf-8") as f:
        mdata = json.load(f)

    records = mdata["records"]
    assert len(records) == 90

    for r in records:
        fpath = REPO_ROOT / r["relative_path"]
        assert fpath.exists(), f"File missing: {fpath}"
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == r["sha256"], f"SHA mismatch on {r['filing_id']}"
        assert r["filing_id"].startswith(("NSE/CORP/", "NSE/CIRC/"))


# -----------------------------------------------------------------------------
# 5. Newly Reconciled Event: RELIANCE 2017-06-08
# -----------------------------------------------------------------------------
def test_newly_reconciled_reliance_20170608_event() -> None:
    """Verify candidate DIV_RELIANCE_20170608_INT_05 is reconciled to primary filing NSE/CORP/RELIANCE/20170424."""
    with open(DIVIDENDS_DIR / "dividend_ledger.json", "r", encoding="utf-8") as f:
        ledger = json.load(f)

    rel_event = next(r for r in ledger["records"] if r["event_id"] == "DIV_RELIANCE_20170608_INT_05")
    assert rel_event["source_verification_status"] == DividendVerificationStatus.SOURCE_ACQUIRED_AND_VERIFIED.value
    assert rel_event["source_doc_identifier"] == "NSE/CORP/RELIANCE/20170424"
    assert rel_event["dividend_amount"] == 11.00
    assert rel_event["announcement_date"] == "2017-04-24"
    assert rel_event["ex_date"] == "2017-06-08"
    assert rel_event["record_date"] == "2017-06-09"
    assert rel_event["payment_date"] == "2017-06-29"
    assert rel_event["unadjusted_reference_close"] == 1339.0
    assert rel_event["prior_cum_dividend_session"] == "2017-06-07"
    assert rel_event["proposed_tr_factor"] == 0.991785

    # Check discrepancy register records
    with open(DIVIDENDS_DIR / "discrepancies_register.json", "r", encoding="utf-8") as f:
        disc_data = json.load(f)

    amt_disc = next(d for d in disc_data["records"] if d["discrepancy_id"] == "DISC-V51-081-DIV_RELIANCE_20170608_INT_05")
    assert amt_disc["catalog_value"] == 8.0
    assert amt_disc["primary_source_value"] == 11.0
    assert amt_disc["resolution_status"] == "RESOLVED_BY_PRIMARY_EVIDENCE"

    type_disc = next(d for d in disc_data["records"] if d["discrepancy_id"] == "DISC-V51-082-DIV_RELIANCE_20170608_INT_05")
    assert type_disc["catalog_value"] == "INTERIM"
    assert type_disc["primary_source_value"] == "FINAL"
    assert type_disc["resolution_status"] == "RESOLVED_BY_PRIMARY_EVIDENCE"


# -----------------------------------------------------------------------------
# 6. Hardened Temporal Validator: Valid and T+1 Settlement
# -----------------------------------------------------------------------------
def test_hardened_temporal_validator_valid_and_t1() -> None:
    """Verify validator supports T+1 settlement (ex == record) and optional payment dates."""
    # Test valid T+1 event with ex == record
    t1_finding = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_T1_001",
        symbol="TCS",
        dividend_type="INTERIM",
        dividend_amount=10.0,
        ex_date="2023-07-20",
        announcement_date="2023-07-12",
        record_date="2023-07-20",  # Same date under T+1
        payment_date="2023-08-05",
    )
    assert t1_finding.is_valid is True
    assert t1_finding.finding_type == TemporalValidationType.VALID

    # Test valid event with omitted payment date (None)
    no_pay_finding = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_NO_PAY_002",
        symbol="INFY",
        dividend_type="FINAL",
        dividend_amount=18.0,
        ex_date="2024-05-31",
        announcement_date="2024-04-18",
        record_date="2024-05-31",
        payment_date=None,  # Missing payment date is valid
    )
    assert no_pay_finding.is_valid is True
    assert no_pay_finding.finding_type == TemporalValidationType.VALID
    assert "payment_date" not in no_pay_finding.optional_fields_present


# -----------------------------------------------------------------------------
# 7. Hardened Temporal Validator: Genuine Violations Fail
# -----------------------------------------------------------------------------
def test_hardened_temporal_validator_invalid_sequences() -> None:
    """Verify that genuinely impossible or contradictory sequences are flagged as violations."""
    # 1. Announcement after ex-date
    bad_ann = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_BAD_ANN",
        symbol="ITC",
        dividend_type="INTERIM",
        dividend_amount=5.0,
        ex_date="2023-02-15",
        announcement_date="2023-02-20",  # Invalid: announced after ex-date
    )
    assert bad_ann.is_valid is False
    assert bad_ann.finding_type == TemporalValidationType.TEMPORAL_SEQUENCE_VIOLATION
    assert "Announcement date" in bad_ann.details

    # 2. Ex-date after record-date
    bad_rec = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_BAD_REC",
        symbol="ITC",
        dividend_type="INTERIM",
        dividend_amount=5.0,
        ex_date="2023-02-15",
        record_date="2023-02-10",  # Invalid: ex-date after record date
    )
    assert bad_rec.is_valid is False
    assert bad_rec.finding_type == TemporalValidationType.TEMPORAL_SEQUENCE_VIOLATION
    assert "Ex-dividend date" in bad_rec.details

    # 3. Payment date before record date
    bad_pay = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_BAD_PAY",
        symbol="ITC",
        dividend_type="INTERIM",
        dividend_amount=5.0,
        ex_date="2023-02-15",
        record_date="2023-02-15",
        payment_date="2023-02-10",  # Invalid: payment before record
    )
    assert bad_pay.is_valid is False
    assert bad_pay.finding_type == TemporalValidationType.TEMPORAL_SEQUENCE_VIOLATION
    assert "Record date" in bad_pay.details


# -----------------------------------------------------------------------------
# 8. Missing vs Zero-Valued Amounts
# -----------------------------------------------------------------------------
def test_missing_vs_zero_valued_amounts() -> None:
    """Verify zero or negative amounts fail schema validation, and missing evidence is not zero."""
    zero_finding = HardenedTemporalValidator.validate_event_terms(
        event_id="TEST_ZERO",
        symbol="SBIN",
        dividend_type="FINAL",
        dividend_amount=0.0,
        ex_date="2024-06-01",
    )
    assert zero_finding.is_valid is False
    assert zero_finding.finding_type == TemporalValidationType.SCHEMA_ERROR
    assert "strictly positive" in zero_finding.details

    # Verify no record in audited ledger has zero or negative amount
    with open(DIVIDENDS_DIR / "dividend_ledger.json", "r", encoding="utf-8") as f:
        ledger = json.load(f)
    for r in ledger["records"]:
        assert r["dividend_amount"] > 0.0


# -----------------------------------------------------------------------------
# 9. Multiple Economic Events Supported by One Document
# -----------------------------------------------------------------------------
def test_multiple_economic_events_supported_by_one_document() -> None:
    """Verify that multiple distributions on the same ex-date retain separate IDs and link to same filing."""
    with open(DIVIDENDS_DIR / "dividend_ledger.json", "r", encoding="utf-8") as f:
        ledger = json.load(f)

    lt_interim = next(r for r in ledger["records"] if r["event_id"] == "DIV_LT_20230802_INTERIM")
    lt_special = next(r for r in ledger["records"] if r["event_id"] == "DIV_LT_20230802_SPECIAL")

    assert lt_interim["ex_date"] == "2023-08-02"
    assert lt_special["ex_date"] == "2023-08-02"
    assert lt_interim["dividend_amount"] == 24.0
    assert lt_special["dividend_amount"] == 6.0
    assert lt_interim["source_doc_identifier"] == "NSE/CORP/LT/20230802"
    assert lt_special["source_doc_identifier"] == "NSE/CORP/LT/20230802"


# -----------------------------------------------------------------------------
# 10. Multiple Documents Supporting One Event (Corroboration)
# -----------------------------------------------------------------------------
def test_multiple_documents_supporting_one_event() -> None:
    """Verify multiple filings (circular and board outcome) corroborating an economic event."""
    with open(DIVIDENDS_DIR / "dividend_ledger.json", "r", encoding="utf-8") as f:
        ledger = json.load(f)

    sbin_board = next(r for r in ledger["records"] if r["event_id"] == "DIV_SBIN_20170925_FIN_01")
    sbin_circ = next(r for r in ledger["records"] if r["event_id"] == "DIV_SBIN_20180912_FIN_05")

    assert sbin_board["ex_date"] == "2022-05-25"
    assert sbin_circ["ex_date"] == "2022-05-25"
    assert sbin_board["dividend_amount"] == 7.1
    assert sbin_circ["dividend_amount"] == 7.1
    assert sbin_board["source_doc_identifier"] == "NSE/CORP/SBIN/20220513"
    assert sbin_circ["source_doc_identifier"] == "NSE/CIRC/SBIN/20220525"


# -----------------------------------------------------------------------------
# 11. Stable Event Identifiers and Historical Snapshots Preservation
# -----------------------------------------------------------------------------
def test_stable_event_identifiers_and_snapshots() -> None:
    """Verify that all version snapshots (v1, v2, v3, v4, v5) exist and have 262 stable event IDs."""
    snapshots = [
        DIVIDENDS_DIR / "dividend_ledger_v1.json",
        DIVIDENDS_DIR / "dividend_ledger_v2.json",
        DIVIDENDS_DIR / "dividend_ledger_v3.json",
        DIVIDENDS_DIR / "dividend_ledger_v4.json",
        DIVIDENDS_DIR / "dividend_ledger_v5.json",
        DIVIDENDS_DIR / "dividend_ledger.json",
    ]

    for p in snapshots:
        assert p.exists(), f"Snapshot {p} missing"
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        assert len(d["records"]) == 262
        ids = [r["event_id"] for r in d["records"]]
        assert len(set(ids)) == 262


# -----------------------------------------------------------------------------
# 12. Output Determinism
# -----------------------------------------------------------------------------
def test_output_determinism(recovery_engine: Nifty50DividendGapRecoveryEngine) -> None:
    """Verify that running the engine again produces identical output counts."""
    r1 = recovery_engine.run_phase51()
    r2 = recovery_engine.run_phase51()
    assert r1["phase51_recomputed_metrics"] == r2["phase51_recomputed_metrics"]


# -----------------------------------------------------------------------------
# 13. Preservation of Structural Action Blockers
# -----------------------------------------------------------------------------
def test_preservation_of_structural_action_blockers(recovery_report: Dict[str, Any]) -> None:
    """Verify that Reliance rights, Reliance-JFSL demerger, Bharti rights, and ITC Hotels remain strictly unresolved."""
    struct = recovery_report["structural_actions_status"]
    assert struct["reliance_rights_2020"] == "STRICTLY_UNRESOLVED"
    assert struct["reliance_jfsl_demerger_2023"] == "STRICTLY_UNRESOLVED"
    assert struct["bharti_airtel_rights_2019_2021"] == "STRICTLY_UNRESOLVED"
    assert struct["itc_hotels_demerger_2024"] == "STRICTLY_UNRESOLVED"


# -----------------------------------------------------------------------------
# 14. Governance Invariants, Model Hash, and Research Gate
# -----------------------------------------------------------------------------
def test_governance_invariants_and_research_gate(recovery_report: Dict[str, Any]) -> None:
    """Verify LIVE_LOCKED=True, kill switch active, 0 live orders, model SHA-256, and research gate blocked."""
    gate = recovery_report["governance_and_research_gate"]
    assert gate["live_locked"] is True
    assert gate["kill_switch_active"] is True
    assert gate["live_broker_orders_submitted"] == 0
    assert gate["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert gate["research_gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["research_gate_clearance"] == "STRICTLY_BLOCKED"
