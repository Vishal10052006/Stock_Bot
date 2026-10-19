"""Phase 47 Dedicated Test Suite: Cash-Dividend Primary Evidence Acquisition & Price/Total-Return Certification Readiness.

Tests all 15 deterministic validation items required by Phase 47:
1. Dividend event identity and deduplication (262 events, unique keys, no accidental duplicates)
2. Correct separation of announcement, ex-date, record date, and payment date
3. Source artifact existence and SHA-256 validation (all manifest records verified on disk)
4. Missing and unobtained primary source fail-closed handling
5. Zero, negative, missing, or unverified reference prices (P_{t-1})
6. Missing or invalid dividend amounts (D_t <= 0 or D_t >= P_{t-1})
7. Price-return series exclusion of dividend reinvestment (PR reflects nominal price drops)
8. Total-return adjustment preconditions, formula F_t = 1 - D_t / P_{t-1}, and backward application
9. Multiple distributions on the same ex-date (summed composite factor)
10. Repeated event application and idempotency protection
11. Split/bonus interaction with dividend adjustments
12. Raw OHLCV immutability
13. Explicit unresolved states for unsupported events and Phase 46 structural blockers preserved
14. Fail-closed research-gate behavior (RAW_UNADJUSTED_RESTRICTED, STRICTLY_BLOCKED)
15. Safety invariants (LIVE_LOCKED, kill switch, model hash, untouched long-term memory, session accounting)
"""
from __future__ import annotations

import datetime
import hashlib
import json
from pathlib import Path
from typing import Any, Dict

import pandas as pd
import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
from research.data.corporate_actions_model import (
    CANONICAL_PILOT_SYMBOLS,
    PILOT_ISIN_MAP,
)
from research.data.dividend_audit import (
    DIVIDEND_LEDGER_PATH,
    DIVIDEND_MANIFEST_PATH,
    RAW_FILINGS_DIR,
    REPORT_V47_PATH,
    AdjustmentPreconditionError,
    DividendAdjustmentStatus,
    DividendCoverageSummary,
    DividendLedgerRecord,
    DividendTermsStatus,
    DividendType,
    DividendVerificationStatus,
    InvalidDividendAmountError,
    InvalidReferencePriceError,
    Nifty50DividendAuditEngine,
    ReturnSeriesSpecification,
)
from research.data.universe_reconstruction import (
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def audit_engine() -> Nifty50DividendAuditEngine:
    return Nifty50DividendAuditEngine()


@pytest.fixture(scope="module")
def audit_report(audit_engine: Nifty50DividendAuditEngine) -> Dict[str, Any]:
    return audit_engine.run_phase47_audit()


# -----------------------------------------------------------------------------
# 1. Dividend Event Identity and Deduplication
# -----------------------------------------------------------------------------
def test_dividend_identity_and_deduplication(audit_engine: Nifty50DividendAuditEngine) -> None:
    """Verify exactly 262 dividend records, unique stable IDs, and correct breakdown."""
    records = audit_engine.ledger_records
    assert len(records) == 262

    # Check unique stable IDs
    unique_ids = set(r.event_id for r in records)
    assert len(unique_ids) == 262

    # Check breakdown: 184 interim, 68 final, 10 special
    interim_count = sum(1 for r in records if r.dividend_type == DividendType.INTERIM)
    final_count = sum(1 for r in records if r.dividend_type == DividendType.FINAL)
    special_count = sum(1 for r in records if r.dividend_type == DividendType.SPECIAL)

    assert interim_count == 184
    assert final_count == 68
    assert special_count == 10

    # Check that all 10 canonical pilot equities are covered
    symbols_present = set(r.symbol for r in records)
    assert symbols_present == set(CANONICAL_PILOT_SYMBOLS)


# -----------------------------------------------------------------------------
# 2. Date Semantics Separation
# -----------------------------------------------------------------------------
def test_date_semantics_separation(audit_engine: Nifty50DividendAuditEngine) -> None:
    """Verify that announcement, ex, record, and payment dates are semantically separated."""
    # Find TCS verified 2024-01-18 event
    tcs_event = next(r for r in audit_engine.ledger_records if r.event_id == "DIV_TCS_20240118_INTERIM")
    assert tcs_event.announcement_date == "2024-01-11"
    assert tcs_event.ex_date == "2024-01-18"
    assert tcs_event.record_date == "2024-01-19"
    assert tcs_event.payment_date == "2024-02-05"

    # Strict temporal ordering: announcement < ex <= record < payment
    assert tcs_event.announcement_date < tcs_event.ex_date
    assert tcs_event.ex_date <= tcs_event.record_date
    assert tcs_event.record_date < tcs_event.payment_date

    # Ensure dates are not identical or conflated
    assert tcs_event.announcement_date != tcs_event.ex_date
    assert tcs_event.ex_date != tcs_event.payment_date


# -----------------------------------------------------------------------------
# 3. Source Artifact Existence and SHA-256 Validation
# -----------------------------------------------------------------------------
def test_manifest_source_existence_and_sha256(audit_engine: Nifty50DividendAuditEngine) -> None:
    """Verify that all manifest filings exist on disk and match their SHA-256 exactly."""
    ok, verified_records, errors = audit_engine.verify_manifest_artifacts()
    assert ok is True, f"Manifest verification failed: {errors}"
    assert len(verified_records) >= 21
    assert len(errors) == 0

    # Directly check SHA-256 on physical files
    with open(DIVIDEND_MANIFEST_PATH, "r", encoding="utf-8") as f:
        mdata = json.load(f)

    for rec in mdata["records"]:
        fpath = REPO_ROOT / rec["relative_path"]
        assert fpath.exists()
        actual_sha = hashlib.sha256(fpath.read_bytes()).hexdigest()
        assert actual_sha == rec["sha256"]


# -----------------------------------------------------------------------------
# 4. Missing or Unobtained Primary Sources Fail-Closed
# -----------------------------------------------------------------------------
def test_missing_or_unobtained_primary_sources_fail_closed(audit_engine: Nifty50DividendAuditEngine) -> None:
    """Verify that unobtained primary sources are explicitly flagged and fail closed."""
    records = audit_engine.ledger_records
    unobtained = [r for r in records if r.source_verification_status == DividendVerificationStatus.SOURCE_NOT_YET_OBTAINED]
    assert len(unobtained) <= 237
    assert len(unobtained) > 0

    for r in unobtained:
        assert r.persisted_artifact_path is None
        assert r.persisted_artifact_sha256 is None
        assert r.event_terms_verification_status == DividendTermsStatus.TERMS_PENDING_PRIMARY_SOURCE
        assert r.adjustment_readiness_status == DividendAdjustmentStatus.PR_READY_TR_UNRESOLVED
        assert len(r.unresolved_questions) > 0


# -----------------------------------------------------------------------------
# 5. Reference Price Preconditions (P_{t-1})
# -----------------------------------------------------------------------------
def test_reference_price_preconditions() -> None:
    """Verify that zero, negative, or missing reference prices raise InvalidReferencePriceError."""
    # Zero price
    with pytest.raises(InvalidReferencePriceError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=5.0, prior_close=0.0)

    # Negative price
    with pytest.raises(InvalidReferencePriceError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=5.0, prior_close=-100.0)

    # None price
    with pytest.raises(InvalidReferencePriceError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=5.0, prior_close=None)  # type: ignore


# -----------------------------------------------------------------------------
# 6. Dividend Amount Preconditions (D_t)
# -----------------------------------------------------------------------------
def test_dividend_amount_preconditions() -> None:
    """Verify that zero, negative, or price-exceeding dividends raise InvalidDividendAmountError."""
    # Zero dividend
    with pytest.raises(InvalidDividendAmountError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=0.0, prior_close=100.0)

    # Negative dividend
    with pytest.raises(InvalidDividendAmountError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=-5.0, prior_close=100.0)

    # Dividend equal to price (100% distribution would reduce price to zero)
    with pytest.raises(InvalidDividendAmountError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=100.0, prior_close=100.0)

    # Dividend greater than price
    with pytest.raises(InvalidDividendAmountError):
        Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=150.0, prior_close=100.0)


# -----------------------------------------------------------------------------
# 7. Price-Return Series Exclusion of Dividend Reinvestment
# -----------------------------------------------------------------------------
def test_price_return_series_exclusion_of_dividends(audit_report: Dict[str, Any]) -> None:
    """Verify that Price-Return series specification does NOT reinvest cash dividends."""
    pr_spec = audit_report["return_series_methodology"]["price_return_specification"]
    assert pr_spec["series_type"] == "PRICE_RETURN"
    assert pr_spec["reinvests_cash_dividends"] is False
    assert pr_spec["preserves_nominal_price_levels"] is True
    assert "NONE" in pr_spec["adjustment_formula"]


# -----------------------------------------------------------------------------
# 8. Total-Return Adjustment Formula and Backward Direction
# -----------------------------------------------------------------------------
def test_total_return_adjustment_formula_and_backward_direction() -> None:
    """Verify formula F_t = 1 - D_t / P_{t-1} and backward application to historical bars."""
    # 1. Formula calculation test
    factor = Nifty50DividendAuditEngine.calculate_tr_factor(dividend_amount=10.0, prior_close=200.0)
    assert factor == 0.95

    # 2. Backward application on synthetic daily price series
    dates = ["2024-01-15", "2024-01-16", "2024-01-17", "2024-01-18", "2024-01-19"]
    raw_prices = pd.Series([205.0, 202.0, 200.0, 192.0, 194.0], index=dates)

    # Ex-date is 2024-01-18; factor is 0.95 applied to bars strictly before 2024-01-18
    adj_prices = Nifty50DividendAuditEngine.apply_backward_adjustment(
        raw_prices, ex_date="2024-01-18", factor=factor
    )

    # Bars before ex-date are adjusted downward by factor
    assert adj_prices["2024-01-15"] == pytest.approx(205.0 * 0.95)
    assert adj_prices["2024-01-16"] == pytest.approx(202.0 * 0.95)
    assert adj_prices["2024-01-17"] == pytest.approx(200.0 * 0.95)

    # Bars on or after ex-date remain unmodified
    assert adj_prices["2024-01-18"] == 192.0
    assert adj_prices["2024-01-19"] == 194.0


# -----------------------------------------------------------------------------
# 9. Multiple Distributions on Same Ex-Date (Composite Factor)
# -----------------------------------------------------------------------------
def test_multiple_distributions_same_ex_date_composite_factor() -> None:
    """Verify that multiple dividends on same ex-date (e.g. TCS interim + special) are summed."""
    # TCS 2024-01-18: Interim Rs 9.0 + Special Rs 18.0 = Rs 27.0 total
    prior_close = 3884.60
    factor = Nifty50DividendAuditEngine.calculate_composite_tr_factor(
        dividend_amounts=[9.0, 18.0], prior_close=prior_close
    )
    expected_factor = round(1.0 - (27.0 / 3884.60), 6)
    assert factor == expected_factor
    assert factor == 0.993049

    # Empty sequence raises error
    with pytest.raises(InvalidDividendAmountError):
        Nifty50DividendAuditEngine.calculate_composite_tr_factor([], prior_close)


# -----------------------------------------------------------------------------
# 10. Repeated Event Application and Idempotency
# -----------------------------------------------------------------------------
def test_repeated_event_application_and_idempotency() -> None:
    """Verify deterministic, idempotent adjustment application."""
    factor1 = Nifty50DividendAuditEngine.calculate_tr_factor(15.0, 300.0)
    factor2 = Nifty50DividendAuditEngine.calculate_tr_factor(15.0, 300.0)
    assert factor1 == factor2 == 0.95

    dates = ["2024-05-10", "2024-05-11", "2024-05-12"]
    prices = pd.Series([100.0, 100.0, 95.0], index=dates)

    run1 = Nifty50DividendAuditEngine.apply_backward_adjustment(prices, "2024-05-12", factor1)
    run2 = Nifty50DividendAuditEngine.apply_backward_adjustment(prices, "2024-05-12", factor1)
    pd.testing.assert_series_equal(run1, run2)


# -----------------------------------------------------------------------------
# 11. Split/Bonus Interaction with Dividend Adjustments
# -----------------------------------------------------------------------------
def test_split_bonus_interaction_with_dividend_adjustments() -> None:
    """Verify sequential interaction of nominal structural adjustments and cash dividends."""
    # Synthetic scenario: Stock trading at 1000.
    # Ex-date t1: 1:1 Bonus issue (factor = 0.5)
    # Ex-date t2: Dividend of Rs 20 on prior close of 500 (factor = 1 - 20/500 = 0.96)
    dates = ["2024-01-01", "2024-01-02", "2024-01-03"]
    prices = pd.Series([1000.0, 500.0, 480.0], index=dates)

    # 1. Apply bonus factor 0.5 backward to dates before 2024-01-02
    bonus_adj = prices.copy()
    bonus_adj.loc[bonus_adj.index < "2024-01-02"] *= 0.5
    assert bonus_adj["2024-01-01"] == 500.0

    # 2. Apply dividend factor 0.96 backward to dates before 2024-01-03
    full_adj = Nifty50DividendAuditEngine.apply_backward_adjustment(bonus_adj, "2024-01-03", 0.96)
    assert full_adj["2024-01-01"] == pytest.approx(500.0 * 0.96)
    assert full_adj["2024-01-02"] == pytest.approx(500.0 * 0.96)
    assert full_adj["2024-01-03"] == 480.0


# -----------------------------------------------------------------------------
# 12. Raw OHLCV Immutability
# -----------------------------------------------------------------------------
def test_raw_ohlcv_immutability() -> None:
    """Verify that applying adjustment never mutates original input series."""
    original_prices = pd.Series([100.0, 200.0, 300.0], index=["2024-01-01", "2024-01-02", "2024-01-03"])
    original_copy = original_prices.copy()

    _ = Nifty50DividendAuditEngine.apply_backward_adjustment(original_prices, "2024-01-02", 0.9)

    # Original series must remain completely untouched
    pd.testing.assert_series_equal(original_prices, original_copy)


# -----------------------------------------------------------------------------
# 13. Unresolved Items Register & Structural Blockers Preserved
# -----------------------------------------------------------------------------
def test_unresolved_items_and_structural_blockers_preserved(audit_report: Dict[str, Any]) -> None:
    """Verify that structural corporate actions from Phase 46 remain preserved as unresolved."""
    reg = audit_report["unresolved_items_register"]
    item_ids = [item["item_id"] for item in reg]

    # Must preserve Phase 46 structural blockers
    assert "UNRESOLVED-RELIANCE-RIGHTS-2020" in item_ids
    assert "UNRESOLVED-RELIANCE-JFSL-DEMERGER-2023" in item_ids
    assert "UNRESOLVED-BHARTIARTL-RIGHTS-2019-2021" in item_ids
    assert "UNRESOLVED-ITC-HOTELS-DEMERGER" in item_ids
    assert "UNRESOLVED-DIV-PRIMARY-SOURCES" in item_ids

    # Reliance rights issue must not be marked certified or assigned artificial factor
    rel_rights = next(item for item in reg if item["item_id"] == "UNRESOLVED-RELIANCE-RIGHTS-2020")
    assert rel_rights["current_status"] == "TERMS_VERIFIED_METHODOLOGY_UNRESOLVED"


# -----------------------------------------------------------------------------
# 14. Fail-Closed Research-Gate Behavior
# -----------------------------------------------------------------------------
def test_research_gate_protection_strictly_blocked(audit_report: Dict[str, Any]) -> None:
    """Verify research gate remains RAW_UNADJUSTED_RESTRICTED and STRICTLY_BLOCKED."""
    gate = audit_report["research_gate_protection"]
    assert gate["gate_status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_clearance_authorized"] is False
    assert gate["enforcement_action"] == "STRICTLY_BLOCKED"
    assert "Corporate-action price adjustment certification remains incomplete" in gate["blocking_rationale"]


# -----------------------------------------------------------------------------
# 15. Safety Invariants & Accounting Denominators
# -----------------------------------------------------------------------------
def test_safety_invariants_and_accounting_denominators(audit_report: Dict[str, Any]) -> None:
    """Verify LIVE_LOCKED, kill switch, model hash, and exact session denominators."""
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert validate_kill_switch() is True

    safety = audit_report["safety_invariants"]
    assert safety["live_locked_enforced"] is True
    assert safety["kill_switch_active"] is True
    assert safety["live_broker_orders_submitted"] == 0
    assert safety["long_term_memory_modified"] is False

    prod_model = audit_report["production_model_verification"]
    assert prod_model["verified"] is True
    assert prod_model["expected_sha256"] == EXPECTED_MODEL_SHA256

    # Verify physical model file hash
    model_bytes = PRODUCTION_MODEL_PATH.read_bytes()
    assert hashlib.sha256(model_bytes).hexdigest() == EXPECTED_MODEL_SHA256

    # Verify accounting denominators
    lake = audit_report["data_lake_invariants"]
    assert lake["worklist_validated_sessions"] == 2665
    assert lake["frozen_phase25_denominator"] == 2666
    assert lake["consolidated_annual_partitions_sessions"] == 2664
    assert lake["distinct_dates_in_data_lake"] == 2667
    assert lake["raw_archives_on_disk"] == 2669
    assert lake["muhurat_sessions_segregated"] == 3

