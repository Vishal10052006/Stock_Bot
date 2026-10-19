"""Dedicated Unit & Regression Test Suite for Phase 41: Corporate-Action Coverage & Source Verification."""
import datetime
import hashlib
import json
from pathlib import Path

import pandas as pd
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
from research.data.corporate_actions_reconciliation import (
    DERIVED_DIR,
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
    CorporateActionSyntheticFixtureHarness,
    RatioConventionSpec,
    ReturnSeriesType,
)
from research.data.corporate_actions_coverage import (
    RAW_CIRCULARS_DIR,
    RAW_CIRCULARS_MANIFEST,
    REPORT_PATH,
    CorporateActionAdjustmentServiceV3,
    CoverageCategory,
    DerivedAdjustedDatasetGeneratorV2,
    OfficialSourceProvenanceTracker,
    Phase41CorporateActionAuditEngine,
    Phase41CorporateActionRegistry,
    Phase41CoverageMatrixBuilder,
    SymbolCategoryCoverage,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def audit_engine() -> Phase41CorporateActionAuditEngine:
    return Phase41CorporateActionAuditEngine()


@pytest.fixture(scope="module")
def audit_report(audit_engine: Phase41CorporateActionAuditEngine) -> dict:
    return audit_engine.run_phase41_audit()


# -----------------------------------------------------------------------------
# 1. Source-File Provenance & SHA-256 Validation Tests
# -----------------------------------------------------------------------------
def test_source_file_provenance_and_sha256_validation(audit_engine: Phase41CorporateActionAuditEngine) -> None:
    """Verify that every raw circular document exists on disk and matches recorded manifest SHA-256."""
    tracker = audit_engine.registry.source_tracker
    ok, verified_records, errors = tracker.load_and_verify_all_sources()

    assert ok is True, f"Primary source verification failed with errors: {errors}"
    assert len(errors) == 0
    assert len(verified_records) >= 14

    for rec in verified_records:
        file_path = Path(rec["file_path"])
        assert file_path.exists(), f"Source file does not exist: {file_path}"
        actual_bytes = file_path.read_bytes()
        actual_sha = hashlib.sha256(actual_bytes).hexdigest()
        assert actual_sha == rec["sha256"], f"SHA mismatch for {rec['circular_id']}"
        assert rec["symbol"] in CANONICAL_PILOT_SYMBOLS or rec["symbol"] == "PILOT10_AGGREGATE"
        assert len(actual_sha) == 64


# -----------------------------------------------------------------------------
# 2. Event Parsing & Source-to-Record Terms Reconciliation Tests
# -----------------------------------------------------------------------------
def test_event_parsing_and_terms_reconciliation(audit_engine: Phase41CorporateActionAuditEngine) -> None:
    """Verify parsed terms in registry match terms recorded in primary-source circular JSON."""
    registry = audit_engine.registry
    events = registry.all_events()

    # Verify HDFCBANK split terms against circular
    hdfc_split = next(e for e in events if e.event_id == "CA-NSE-HDFCBANK-20190919-SPLIT")
    assert hdfc_split.isin == "INE040A01034"
    assert hdfc_split.event_type == CorporateActionEventType.SPLIT
    assert hdfc_split.ratio_from == 1.0
    assert hdfc_split.ratio_to == 2.0
    assert hdfc_split.adjustment_factor == 0.5
    assert hdfc_split.source_doc_ref == "NSE/CMTR/42145"
    assert hdfc_split.source_file_sha256 is not None
    assert len(hdfc_split.source_file_sha256) == 64

    # Verify ITC 1:2 bonus terms
    itc_bonus = next(e for e in events if e.event_id == "CA-NSE-ITC-20160701-BONUS")
    assert itc_bonus.isin == "INE154A01025"
    assert itc_bonus.ratio_from == 2.0
    assert itc_bonus.ratio_to == 3.0
    assert round(itc_bonus.adjustment_factor, 6) == round(2.0 / 3.0, 6)
    assert itc_bonus.source_file_sha256 is not None


# -----------------------------------------------------------------------------
# 3. Duplicate and Conflicting Source Records Tests
# -----------------------------------------------------------------------------
def test_duplicate_and_conflicting_source_records() -> None:
    """Verify registry idempotency on duplicate ingestion and conflict preservation on divergent terms."""
    reg = Phase41CorporateActionRegistry(version="TEST_CA_V2")
    base_count = len(reg.all_events())

    # Idempotent re-registration of exact duplicate
    existing = reg.all_events()[0]
    assert reg.register_event(existing) is True
    assert len(reg.all_events()) == base_count
    assert len(reg.get_conflicts()) == 0

    # Conflicting record with different ratio_to
    conflict = CorporateActionRecord(
        event_id=existing.event_id,
        isin=existing.isin,
        symbol=existing.symbol,
        event_type=existing.event_type,
        ex_date=existing.ex_date,
        effective_date=existing.effective_date,
        ratio_from=1.0,
        ratio_to=10.0,
        adjustment_method=existing.adjustment_method,
        adjustment_factor=0.1,
        source="CONFLICT_FEED",
        verification_status=EventVerificationStatus.CONFLICTING_EVIDENCE,
    )
    assert reg.register_event(conflict) is False
    assert len(reg.get_conflicts()) == 1


# -----------------------------------------------------------------------------
# 4. Correct Symbol and ISIN Mapping Tests
# -----------------------------------------------------------------------------
def test_correct_symbol_and_isin_mapping(audit_engine: Phase41CorporateActionAuditEngine) -> None:
    """Verify all 10 canonical pilot symbols map strictly to verified 12-char Indian ISINs."""
    registry = audit_engine.registry
    events = registry.all_events()

    for e in events:
        assert e.symbol in CANONICAL_PILOT_SYMBOLS
        expected_isin = PILOT_ISIN_MAP[e.symbol]
        assert e.isin == expected_isin
        assert e.isin.startswith("INE")
        assert len(e.isin) == 12


# -----------------------------------------------------------------------------
# 5. Verified Absence vs Missing Source Coverage Tests
# -----------------------------------------------------------------------------
def test_verified_absence_versus_missing_source_coverage(audit_engine: Phase41CorporateActionAuditEngine) -> None:
    """Verify that verified absence is backed by capital history audits, while dividends are SOURCE_NOT_YET_OBTAINED."""
    matrix = audit_engine.matrix_builder.build_matrix()

    for sym in CANONICAL_PILOT_SYMBOLS:
        sym_entry = matrix[sym]
        dims = sym_entry["dimensions"]

        # All symbols have 7 dimensions
        assert set(dims.keys()) == {c.value for c in CoverageCategory}

        # Cash dividend across 2016-2026 must NOT be marked VERIFIED_ABSENCE or VERIFIED_EVENT
        # because circulars are not yet fully ingested
        assert dims["CASH_DIVIDEND"]["status"] == EventVerificationStatus.SOURCE_NOT_YET_OBTAINED.value

        # AXISBANK, LT, SBIN have verified absence for SPLIT and BONUS backed by audit
        if sym in ("AXISBANK", "LT", "SBIN"):
            assert dims["SPLIT"]["status"] == EventVerificationStatus.VERIFIED_ABSENCE.value
            assert dims["BONUS"]["status"] == EventVerificationStatus.VERIFIED_ABSENCE.value
            assert any("NSE/AUDIT" in str(ev) for ev in dims["SPLIT"]["evidence"])


# -----------------------------------------------------------------------------
# 6. Rights, Demerger, and Complex-Event Fail-Closed Behavior Tests
# -----------------------------------------------------------------------------
def test_complex_events_fail_closed_and_prevent_arbitrary_factor_one(audit_engine: Phase41CorporateActionAuditEngine) -> None:
    """Verify rights and demergers have adjustment_factor=None and fail closed without returning arbitrary 1.0."""
    registry = audit_engine.registry
    service = audit_engine.adjustment_service

    # Check that RELIANCE rights 2020 and demerger 2023 have adjustment_factor is None
    rel_events = registry.get_events_for_symbol("RELIANCE")
    rel_rights = next(e for e in rel_events if e.event_type == CorporateActionEventType.RIGHTS_ISSUE)
    assert rel_rights.adjustment_factor is None, "Rights issue adjustment factor must be None, NOT 1.0"
    assert rel_rights.verification_status == EventVerificationStatus.UNRESOLVED_SEMANTICS

    rel_demerger = next(e for e in rel_events if e.event_type == CorporateActionEventType.DEMERGER_SPINOFF)
    assert rel_demerger.adjustment_factor is None, "Demerger adjustment factor must be None, NOT 1.0"
    assert rel_demerger.verification_status == EventVerificationStatus.UNRESOLVED_SEMANTICS

    # Check adjustment service fail-closed behavior for RELIANCE
    trading_dates = [datetime.date(2020, 5, 12), datetime.date(2020, 5, 13)]
    factor_df, is_cert, block_reasons = service.calculate_adjustment_factors_for_dates("RELIANCE", trading_dates)

    assert is_cert is False
    assert len(block_reasons) >= 2
    # Confirm factors are None (not 1.0) to prevent misleading calculations
    assert all(f is None for f in factor_df["adjustment_factor"])

    # Check BHARTIARTL rights
    bharti_dates = [datetime.date(2019, 5, 1), datetime.date(2019, 5, 2)]
    bharti_df, bharti_cert, bharti_reasons = service.calculate_adjustment_factors_for_dates("BHARTIARTL", bharti_dates)
    assert bharti_cert is False
    assert any("UNRESOLVED_SEMANTICS" in r for r in bharti_reasons)


# -----------------------------------------------------------------------------
# 7. Price Return vs Total Return Separation Tests
# -----------------------------------------------------------------------------
def test_price_return_versus_total_return_separation() -> None:
    """Verify PR does not adjust for cash dividends, whereas TR requires reference prices and adjusts proportionally."""
    reg = Phase41CorporateActionRegistry(version="SYNTH_REG")

    div_fixture = CorporateActionSyntheticFixtureHarness.create_synthetic_dividend_fixture(
        symbol="SYNTH_TEST_DIV",
        dividend_amount=25.0,
        ex_date=datetime.date(2024, 9, 10),
    )
    reg.register_event(div_fixture)
    service = CorporateActionAdjustmentServiceV3(reg)

    dates = [datetime.date(2024, 9, 9), datetime.date(2024, 9, 10)]
    ref_prices = {datetime.date(2024, 9, 10): 250.0}

    # Price Return: factor is 1.0
    pr_df, _, _ = service.calculate_adjustment_factors_for_dates("SYNTH_TEST_DIV", dates, ReturnSeriesType.PRICE_RETURN)
    assert pr_df.loc[pr_df["date"] == datetime.date(2024, 9, 9), "adjustment_factor"].iloc[0] == 1.0
    assert pr_df.loc[pr_df["date"] == datetime.date(2024, 9, 10), "adjustment_factor"].iloc[0] == 1.0

    # Total Return: factor prior to ex-date = 1 - (25 / 250) = 0.90
    tr_df, _, _ = service.calculate_adjustment_factors_for_dates(
        "SYNTH_TEST_DIV", dates, ReturnSeriesType.TOTAL_RETURN, reference_prices=ref_prices
    )
    assert tr_df.loc[tr_df["date"] == datetime.date(2024, 9, 9), "adjustment_factor"].iloc[0] == 0.90
    assert tr_df.loc[tr_df["date"] == datetime.date(2024, 9, 10), "adjustment_factor"].iloc[0] == 1.0


# -----------------------------------------------------------------------------
# 8. Volume Transformation & Rupee Turnover Conservation Tests
# -----------------------------------------------------------------------------
def test_volume_transformation_and_turnover_conservation() -> None:
    """Verify volume factor equals 1 / price_factor and rupee turnover is strictly conserved."""
    spec_2_1 = RatioConventionSpec(
        event_type=CorporateActionEventType.SPLIT,
        ratio_from=1.0,
        ratio_to=2.0,
        description="2:1 Stock Split",
    )
    raw_p = 1200.0
    raw_v = 10000
    adj_p = raw_p * spec_2_1.price_factor
    adj_v = raw_v * spec_2_1.volume_factor

    assert adj_p == 600.0
    assert adj_v == 20000
    assert adj_p * adj_v == raw_p * raw_v


# -----------------------------------------------------------------------------
# 9. Derived Pilot Dataset V2 & Manifest Consistency Tests
# -----------------------------------------------------------------------------
def test_derived_pilot_v2_dataset_and_manifest(audit_report: dict) -> None:
    """Verify derived pilot v2 Parquet exists, matches manifest SHA-256, and preserves v1 artifact intact."""
    v2_info = audit_report["derived_v2_dataset"]
    v2_file = Path(v2_info["derived_v2_file"])
    v2_manifest = Path(v2_info["derived_v2_manifest"])

    assert v2_file.exists()
    assert v2_manifest.exists()
    actual_v2_sha = hashlib.sha256(v2_file.read_bytes()).hexdigest()
    assert actual_v2_sha == v2_info["derived_v2_sha256"]
    assert v2_info["derived_v2_rows"] == 4920

    with open(v2_manifest, "r", encoding="utf-8") as f:
        m = json.load(f)
    assert m["status"] == "PARTIAL_UNAPPROVED_DERIVED_DATASET"
    assert "STRICTLY NOT APPROVED FOR MULTI-YEAR RESEARCH" in m["disclaimer"]
    assert m["return_series_type"] == "PRICE_RETURN"
    assert len(m["source_events"]) >= 5

    # Check v1 preservation
    p40_info = audit_report["phase40_artifact_verification"]
    assert p40_info["derived_v1_preserved_unchanged"] is True
    assert p40_info["derived_v1_sha256"] == p40_info["derived_v1_expected_sha256"]


# -----------------------------------------------------------------------------
# 10. Research-Gate Protection & Safety Invariants Tests
# -----------------------------------------------------------------------------
def test_research_gate_protection_and_safety_invariants(audit_report: dict) -> None:
    """Verify gate remains BLOCKED, live lock active, and model SHA-256 preserved."""
    meta = audit_report["report_metadata"]
    gate = audit_report["research_gate"]

    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert meta["live_locked"] is True
    assert meta["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert meta["production_model_verified"] is True
    assert meta["safety_invariants_preserved"] is True

    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_status"] == "STRICTLY BLOCKED"
    assert gate["multi_year_backtesting_permitted"] is False
    assert gate["model_promotion_permitted"] is False
    assert len(gate["blocking_reasons"]) >= 3

    assert "PARTIAL — CORPORATE ACTION COVERAGE COMPLETED" in audit_report["final_verdict"]
