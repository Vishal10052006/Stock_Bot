"""Dedicated Unit & Regression Test Suite for Phase 40: Corporate-Action Acquisition, Reconciliation & Validation."""
import datetime
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from execution.production import validate_kill_switch
from execution.safety import SafetyBlock
from research.data.corporate_actions_model import (
    AdjustmentMethod,
    CorporateActionEventType,
    CorporateActionRecord,
    EventVerificationStatus,
)
from research.data.corporate_actions_reconciliation import (
    CANONICAL_PILOT_SYMBOLS,
    DERIVED_DIR,
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
    REPORT_PATH,
    WORKLIST_PATH,
    CorporateActionAdjustmentServiceV2,
    CorporateActionSyntheticFixtureHarness,
    OfficialCorporateActionRegistry,
    Phase40CorporateActionReconciliationEngine,
    RatioConventionSpec,
    ReturnSeriesType,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def reconciliation_engine() -> Phase40CorporateActionReconciliationEngine:
    return Phase40CorporateActionReconciliationEngine()


@pytest.fixture(scope="module")
def reconciliation_report(reconciliation_engine: Phase40CorporateActionReconciliationEngine) -> dict:
    return reconciliation_engine.run_phase40_audit()


# -----------------------------------------------------------------------------
# 1. Official Source-Record Parsing, Provenance & Schema Validation Tests
# -----------------------------------------------------------------------------
def test_official_records_parsing_and_provenance(reconciliation_engine: Phase40CorporateActionReconciliationEngine) -> None:
    """Verify official NSE corporate-action records have valid ISINs, circular references, and terms."""
    registry = reconciliation_engine.registry
    events = registry.all_events()

    # Minimum cataloged events
    assert len(events) >= 10

    reliance_events = registry.get_events_for_symbol("RELIANCE")
    assert len(reliance_events) >= 4

    bonus_2017 = next(e for e in reliance_events if e.event_id == "CA-NSE-RELIANCE-20170907-BONUS")
    assert bonus_2017.isin == "INE002A01018"
    assert bonus_2017.event_type == CorporateActionEventType.BONUS
    assert bonus_2017.source_doc_ref == "NSE/CMTR/35706"
    assert bonus_2017.verification_status == EventVerificationStatus.VERIFIED
    assert bonus_2017.adjustment_factor == 0.5
    assert bonus_2017.ratio_from == 1.0
    assert bonus_2017.ratio_to == 2.0


# -----------------------------------------------------------------------------
# 2. Ratio Convention Specification & Mathematical Proof Tests
# -----------------------------------------------------------------------------
def test_ratio_convention_specification() -> None:
    """Verify ratio_from and ratio_to definitions and turnover conservation identity."""
    # Split 2:1
    spec_split = RatioConventionSpec(
        event_type=CorporateActionEventType.SPLIT,
        ratio_from=1.0,
        ratio_to=2.0,
        description="2:1 Stock Split (1 old share becomes 2 new shares)",
    )
    assert spec_split.price_factor == 0.5
    assert spec_split.volume_factor == 2.0
    # Rupee turnover conservation
    raw_price = 1000.0
    raw_vol = 50000
    adj_price = raw_price * spec_split.price_factor
    adj_vol = raw_vol * spec_split.volume_factor
    assert adj_price * adj_vol == raw_price * raw_vol

    # Bonus 1:10 (ICICI Bank 2017)
    spec_bonus = RatioConventionSpec(
        event_type=CorporateActionEventType.BONUS,
        ratio_from=10.0,
        ratio_to=11.0,
        description="1:10 Bonus (10 shares held become 11 shares)",
    )
    assert round(spec_bonus.price_factor, 6) == round(10.0 / 11.0, 6)
    assert round(spec_bonus.volume_factor, 6) == round(11.0 / 10.0, 6)


# -----------------------------------------------------------------------------
# 3. Idempotent Ingestion & Duplicate / Conflict Handling Tests
# -----------------------------------------------------------------------------
def test_idempotent_ingestion_and_conflict_preservation() -> None:
    """Verify repeated ingestion is idempotent and divergent terms are preserved as conflicts."""
    registry = OfficialCorporateActionRegistry()
    initial_count = len(registry.all_events())

    # Re-register an existing identical record
    existing = registry.all_events()[0]
    assert registry.register_event(existing) is True
    assert len(registry.all_events()) == initial_count
    assert len(registry.get_conflicts()) == 0

    # Conflicting event with divergent ratio
    conflict_event = CorporateActionRecord(
        event_id=existing.event_id,
        isin=existing.isin,
        symbol=existing.symbol,
        event_type=existing.event_type,
        ex_date=existing.ex_date,
        effective_date=existing.effective_date,
        ratio_from=1.0,
        ratio_to=10.0,  # Divergent ratio
        adjustment_method=existing.adjustment_method,
        adjustment_factor=0.1,  # Divergent factor
        source="CONFLICT_SOURCE",
        verification_status=EventVerificationStatus.CONFLICTING_EVIDENCE,
    )

    assert registry.register_event(conflict_event) is False
    assert len(registry.get_conflicts()) == 1


# -----------------------------------------------------------------------------
# 4. Mathematical Validation Using Synthetic Fixtures Tests
# -----------------------------------------------------------------------------
def test_synthetic_fixtures_split_and_bonus_mathematics() -> None:
    """Verify split, bonus, and multi-event cumulative adjustment using synthetic fixtures."""
    registry = OfficialCorporateActionRegistry()

    # Isolated synthetic fixtures
    split_fixture = CorporateActionSyntheticFixtureHarness.create_synthetic_split_fixture(
        symbol="SYNTH_TCS",
        ratio_from=1.0,
        ratio_to=2.0,
        ex_date=datetime.date(2024, 6, 14),
    )
    bonus_fixture = CorporateActionSyntheticFixtureHarness.create_synthetic_bonus_fixture(
        symbol="SYNTH_TCS",
        ratio_from=1.0,
        ratio_to=2.0,
        ex_date=datetime.date(2024, 10, 15),
    )

    registry.register_event(split_fixture)
    registry.register_event(bonus_fixture)

    service = CorporateActionAdjustmentServiceV2(registry)
    trading_dates = [
        datetime.date(2024, 6, 10),  # Prior to both: cumulative factor = 0.5 * 0.5 = 0.25
        datetime.date(2024, 6, 14),  # On split ex-date, prior to bonus: factor = 0.5
        datetime.date(2024, 10, 15), # On bonus ex-date: factor = 1.0
        datetime.date(2024, 10, 20), # After both: factor = 1.0
    ]

    factor_df, _, _ = service.calculate_adjustment_factors_for_dates("SYNTH_TCS", trading_dates)

    f_map = dict(zip(factor_df["date"], factor_df["adjustment_factor"]))
    assert f_map[datetime.date(2024, 6, 10)] == 0.25
    assert f_map[datetime.date(2024, 6, 14)] == 0.5
    assert f_map[datetime.date(2024, 10, 15)] == 1.0
    assert f_map[datetime.date(2024, 10, 20)] == 1.0


# -----------------------------------------------------------------------------
# 5. Price Return vs Total Return Dividend Separation Tests
# -----------------------------------------------------------------------------
def test_price_return_versus_total_return_separation() -> None:
    """Verify cash dividend does not alter Price Return series, but scales Total Return series."""
    registry = OfficialCorporateActionRegistry()

    div_fixture = CorporateActionSyntheticFixtureHarness.create_synthetic_dividend_fixture(
        symbol="SYNTH_DIV_SYM",
        dividend_amount=20.0,
        ex_date=datetime.date(2024, 8, 15),
    )
    registry.register_event(div_fixture)

    service = CorporateActionAdjustmentServiceV2(registry)
    trading_dates = [
        datetime.date(2024, 8, 14),
        datetime.date(2024, 8, 15),
    ]
    ref_prices = {datetime.date(2024, 8, 15): 200.0}  # PrevClose was 200.0

    # 1. Price Return: factor must be 1.0 everywhere
    pr_df, _, _ = service.calculate_adjustment_factors_for_dates(
        "SYNTH_DIV_SYM", trading_dates, return_series=ReturnSeriesType.PRICE_RETURN
    )
    assert pr_df.loc[pr_df["date"] == datetime.date(2024, 8, 14), "adjustment_factor"].iloc[0] == 1.0
    assert pr_df.loc[pr_df["date"] == datetime.date(2024, 8, 15), "adjustment_factor"].iloc[0] == 1.0

    # 2. Total Return: factor prior to ex-date = 1 - (20.0 / 200.0) = 0.90
    tr_df, _, _ = service.calculate_adjustment_factors_for_dates(
        "SYNTH_DIV_SYM", trading_dates, return_series=ReturnSeriesType.TOTAL_RETURN, reference_prices=ref_prices
    )
    assert tr_df.loc[tr_df["date"] == datetime.date(2024, 8, 14), "adjustment_factor"].iloc[0] == 0.90
    assert tr_df.loc[tr_df["date"] == datetime.date(2024, 8, 15), "adjustment_factor"].iloc[0] == 1.0


# -----------------------------------------------------------------------------
# 6. Fail-Closed Handling on Unresolved / Complex Events Tests
# -----------------------------------------------------------------------------
def test_fail_closed_on_complex_rights_and_demergers(reconciliation_engine: Phase40CorporateActionReconciliationEngine) -> None:
    """Verify rights issues and demergers with UNRESOLVED_SEMANTICS fail closed."""
    service = reconciliation_engine.adjustment_service

    # Reliance has rights (2020-05-13) and demerger (2023-07-20) with UNRESOLVED_SEMANTICS
    dates = [datetime.date(2020, 5, 12), datetime.date(2020, 5, 13)]
    _, is_certified, block_reasons = service.calculate_adjustment_factors_for_dates("RELIANCE", dates)

    assert is_certified is False
    assert len(block_reasons) >= 2
    assert any("UNRESOLVED_SEMANTICS" in r for r in block_reasons)


# -----------------------------------------------------------------------------
# 7. Versioned Derived Dataset & Manifest Integrity Tests
# -----------------------------------------------------------------------------
def test_derived_adjusted_dataset_audit(reconciliation_report: dict) -> None:
    """Verify that derived dataset is isolated, versioned, and disclaimed as partial."""
    derived = reconciliation_report["derived_adjusted_dataset_audit"]

    derived_file = Path(derived["derived_file"])
    manifest_file = Path(derived["manifest_file"])

    assert derived_file.exists()
    assert manifest_file.exists()
    assert len(derived["derived_sha256"]) == 64
    assert derived["rows"] == 490

    # Check manifest disclaimers
    with open(manifest_file, "r", encoding="utf-8") as f:
        m = json.load(f)
    assert m["status"] == "PARTIAL_UNVERIFIED_DERIVED_DATASET"
    assert "NOT APPROVED FOR MULTI-YEAR RESEARCH" in m["disclaimer"]
    assert "RAW DATA LAKE PRESERVED UNCHANGED" in m["disclaimer"]
    assert m["adjustment_version"] == "CA_MODEL_V2"


# -----------------------------------------------------------------------------
# 8. Safety Invariants & Phase 38 Accounting Preservation Tests
# -----------------------------------------------------------------------------
def test_safety_invariants_and_phase38_accounting_preservation(reconciliation_report: dict) -> None:
    """Verify safety invariants, Phase 9 production artifact SHA-256, and Phase 38 counts."""
    meta = reconciliation_report["report_metadata"]
    p38 = reconciliation_report["phase38_reconciliation_preservation"]

    # Safety
    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert meta["live_locked"] is True
    assert meta["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert meta["production_model_verified"] is True
    assert meta["safety_invariants_preserved"] is True

    # Accounting conservation
    assert p38["annual_partitions_sessions"] == 2664
    assert p38["worklist_validated_sessions"] == 2665
    assert p38["normalized_lake_distinct_dates"] == 2667
    assert p38["raw_archives_on_disk"] == 2669
    assert p38["candidate_universe_dates"] == 2823
    assert p38["frozen_phase25_denominator"] == 2666
    assert p38["authoritative_denominator"] == 2665
    assert p38["accounting_semantics_preserved"] is True

    # Gate remains blocked
    assert reconciliation_report["research_gate"]["gate_status"] == "STRICTLY BLOCKED"
    assert reconciliation_report["research_gate"]["multi_year_backtesting_permitted"] is False

    # Final verdict
    assert reconciliation_report["final_verdict"] == "COMPLETE — CORPORATE ACTION RECONCILIATION & MATHEMATICAL VALIDATION VERIFIED"
