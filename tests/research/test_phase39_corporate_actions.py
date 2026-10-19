"""Dedicated Unit & Regression Test Suite for Phase 39: Corporate-Action Source Audit & Adjustment Model."""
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
    EXPECTED_MODEL_SHA256,
    PRODUCTION_MODEL_PATH,
    REPORT_PATH,
    WORKLIST_PATH,
    AdjustmentMethod,
    CorporateActionAdjustmentService,
    CorporateActionEventType,
    CorporateActionRecord,
    EventVerificationStatus,
    Phase39CorporateActionAuditEngine,
    VersionedCorporateActionRegistry,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def audit_engine() -> Phase39CorporateActionAuditEngine:
    return Phase39CorporateActionAuditEngine()


@pytest.fixture(scope="module")
def audit_report(audit_engine: Phase39CorporateActionAuditEngine) -> dict:
    return audit_engine.run_phase39_audit()


# -----------------------------------------------------------------------------
# 1. Event-Schema Validation Tests
# -----------------------------------------------------------------------------
def test_corporate_action_record_schema_validation() -> None:
    """Verify CorporateActionRecord strict validation on fields, ratios, and temporal order."""
    # Valid record
    rec = CorporateActionRecord(
        event_id="CA-SYNTH-001",
        isin="INE002A01018",
        symbol="RELIANCE",
        event_type=CorporateActionEventType.SPLIT,
        ex_date=datetime.date(2020, 6, 15),
        effective_date=datetime.date(2020, 6, 15),
        source="SYNTHETIC_FIXTURE",
        verification_status=EventVerificationStatus.SYNTHETIC_TEST_FIXTURE,
        adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
        adjustment_factor=0.5,
        ratio_from=1.0,
        ratio_to=2.0,
    )
    assert rec.event_id == "CA-SYNTH-001"
    assert rec.adjustment_factor == 0.5

    # Invalid empty ID
    with pytest.raises(ValueError, match="event_id must be a non-empty string"):
        CorporateActionRecord(
            event_id="",
            isin="INE002A01018",
            symbol="RELIANCE",
            event_type=CorporateActionEventType.SPLIT,
            ex_date=datetime.date(2020, 6, 15),
            effective_date=datetime.date(2020, 6, 15),
            source="SYNTHETIC",
            verification_status=EventVerificationStatus.SYNTHETIC_TEST_FIXTURE,
            adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
            adjustment_factor=0.5,
            ratio_from=1.0,
            ratio_to=2.0,
        )

    # Invalid announcement date after ex-date
    with pytest.raises(ValueError, match="announcement_date .* cannot be after ex_date"):
        CorporateActionRecord(
            event_id="CA-INVALID-ANN",
            isin="INE002A01018",
            symbol="RELIANCE",
            event_type=CorporateActionEventType.SPLIT,
            announcement_date=datetime.date(2020, 6, 20),
            ex_date=datetime.date(2020, 6, 15),
            effective_date=datetime.date(2020, 6, 15),
            source="SYNTHETIC",
            verification_status=EventVerificationStatus.SYNTHETIC_TEST_FIXTURE,
            adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
            adjustment_factor=0.5,
            ratio_from=1.0,
            ratio_to=2.0,
        )

    # Invalid missing ratios for split
    with pytest.raises(ValueError, match="SPLIT requires both ratio_from and ratio_to"):
        CorporateActionRecord(
            event_id="CA-NO-RATIO",
            isin="INE002A01018",
            symbol="RELIANCE",
            event_type=CorporateActionEventType.SPLIT,
            ex_date=datetime.date(2020, 6, 15),
            effective_date=datetime.date(2020, 6, 15),
            source="SYNTHETIC",
            verification_status=EventVerificationStatus.SYNTHETIC_TEST_FIXTURE,
            adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
            adjustment_factor=0.5,
        )


# -----------------------------------------------------------------------------
# 2. Idempotent Ingestion & Duplicate / Conflict Handling Tests
# -----------------------------------------------------------------------------
def test_registry_idempotence_and_conflict_preservation() -> None:
    """Verify registry is idempotent on identical events and preserves conflicts without overwriting."""
    registry = VersionedCorporateActionRegistry()

    event1 = CorporateActionRecord(
        event_id="CA-SYNTH-101",
        isin="INE009A01021",
        symbol="INFY",
        event_type=CorporateActionEventType.BONUS,
        ex_date=datetime.date(2018, 9, 4),
        effective_date=datetime.date(2018, 9, 4),
        source="SYNTHETIC",
        verification_status=EventVerificationStatus.SYNTHETIC_TEST_FIXTURE,
        adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
        adjustment_factor=0.5,
        ratio_from=1.0,
        ratio_to=2.0,
    )

    # First registration
    assert registry.register_event(event1) is True
    assert len(registry.all_events()) == 1

    # Idempotent re-registration of identical event
    assert registry.register_event(event1) is True
    assert len(registry.all_events()) == 1
    assert len(registry.get_conflicts()) == 0

    # Conflicting event with same event_id but different adjustment factor
    event_conflict = CorporateActionRecord(
        event_id="CA-SYNTH-101",
        isin="INE009A01021",
        symbol="INFY",
        event_type=CorporateActionEventType.BONUS,
        ex_date=datetime.date(2018, 9, 4),
        effective_date=datetime.date(2018, 9, 4),
        source="SYNTHETIC_ALT",
        verification_status=EventVerificationStatus.CONFLICTING_EVIDENCE,
        adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
        adjustment_factor=0.333333,
        ratio_from=1.0,
        ratio_to=3.0,
    )

    assert registry.register_event(event_conflict) is False
    assert len(registry.all_events()) == 1
    # Check that conflict was recorded
    conflicts = registry.get_conflicts()
    assert len(conflicts) == 1
    assert conflicts[0]["event_id"] == "CA-SYNTH-101"
    assert conflicts[0]["conflicting_record"]["adjustment_factor"] == 0.333333


# -----------------------------------------------------------------------------
# 3. Adjustment Mathematics, Temporal Boundaries & OHLCV Immutability Tests
# -----------------------------------------------------------------------------
def test_adjustment_mathematics_and_raw_data_immutability() -> None:
    """Verify backward adjustment formulas, ex-date boundaries, and raw price preservation."""
    registry = VersionedCorporateActionRegistry()

    # Synthetic 2:1 stock split on 2024-06-14 (factor = 0.5)
    split_event = CorporateActionRecord(
        event_id="CA-SYNTH-SPLIT-2024",
        isin="INE467B01029",
        symbol="TCS",
        event_type=CorporateActionEventType.SPLIT,
        ex_date=datetime.date(2024, 6, 14),
        effective_date=datetime.date(2024, 6, 14),
        source="SYNTHETIC_FIXTURE",
        verification_status=EventVerificationStatus.SYNTHETIC_TEST_FIXTURE,
        adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
        adjustment_factor=0.5,
        ratio_from=1.0,
        ratio_to=2.0,
    )
    registry.register_event(split_event)

    service = CorporateActionAdjustmentService(registry)
    trading_dates = [
        datetime.date(2024, 6, 12),
        datetime.date(2024, 6, 13),
        datetime.date(2024, 6, 14),
        datetime.date(2024, 6, 17),
    ]

    factor_df, is_certified, block_reasons = service.calculate_adjustment_factors_for_dates("TCS", trading_dates)
    assert is_certified is True
    assert len(block_reasons) == 0

    # Prior to ex-date: factor = 0.5
    assert factor_df.loc[factor_df["date"] == datetime.date(2024, 6, 12), "adjustment_factor"].iloc[0] == 0.5
    assert factor_df.loc[factor_df["date"] == datetime.date(2024, 6, 13), "adjustment_factor"].iloc[0] == 0.5

    # On and after ex-date: factor = 1.0
    assert factor_df.loc[factor_df["date"] == datetime.date(2024, 6, 14), "adjustment_factor"].iloc[0] == 1.0
    assert factor_df.loc[factor_df["date"] == datetime.date(2024, 6, 17), "adjustment_factor"].iloc[0] == 1.0

    # Test OHLCV adjustment application
    raw_df = pd.DataFrame({
        "date": trading_dates,
        "symbol": ["TCS"] * 4,
        "open": [4000.0, 4050.0, 2025.0, 2050.0],
        "high": [4100.0, 4100.0, 2075.0, 2080.0],
        "low": [3980.0, 4010.0, 2010.0, 2040.0],
        "close": [4060.0, 4020.0, 2060.0, 2070.0],
        "volume": [100000, 120000, 240000, 220000],
    })

    adjusted_df = service.apply_adjustment_to_ohlcv(raw_df, factor_df)

    # 1. Raw columns remain untouched
    assert adjusted_df["close"].tolist() == [4060.0, 4020.0, 2060.0, 2070.0]
    assert adjusted_df["volume"].tolist() == [100000, 120000, 240000, 220000]

    # 2. Adjusted columns reflect backward multiplication
    assert adjusted_df["adj_close"].tolist() == [2030.0, 2010.0, 2060.0, 2070.0]

    # 3. Adjusted volume reflects division by factor (rupee value conservation)
    assert adjusted_df["adj_volume"].tolist() == [200000, 240000, 240000, 220000]

    # 4. OHLC price coherence preserved in adjusted view
    assert (adjusted_df["adj_low"] <= adjusted_df["adj_open"]).all()
    assert (adjusted_df["adj_open"] <= adjusted_df["adj_high"]).all()
    assert (adjusted_df["adj_low"] <= adjusted_df["adj_close"]).all()
    assert (adjusted_df["adj_close"] <= adjusted_df["adj_high"]).all()


# -----------------------------------------------------------------------------
# 4. Current Lake Price Fields Audit Tests
# -----------------------------------------------------------------------------
def test_current_lake_price_fields_are_placeholders(audit_engine: Phase39CorporateActionAuditEngine) -> None:
    """Verify that current normalized Parquet price fields are unadjusted raw placeholders."""
    insp = audit_engine.inspect_current_normalized_fields()
    assert insp["is_placeholder"] is True
    assert insp["unique_adjustment_factors"] == [1.0]
    assert insp["raw_close_minus_adj_close_max_diff"] == 0.0
    assert insp["unique_corporate_action_flags"] == [False]


# -----------------------------------------------------------------------------
# 5. Fail-Closed Research Gate Enforcement Tests
# -----------------------------------------------------------------------------
def test_fail_closed_on_unverified_corporate_actions() -> None:
    """Verify adjustment service and research gate fail closed when event coverage is incomplete."""
    registry = VersionedCorporateActionRegistry()

    # Register an unverified action
    unverified_event = CorporateActionRecord(
        event_id="CA-UNVERIFIED-01",
        isin="INE002A01018",
        symbol="RELIANCE",
        event_type=CorporateActionEventType.BONUS,
        ex_date=datetime.date(2017, 9, 7),
        effective_date=datetime.date(2017, 9, 7),
        source="UNVERIFIED_SOURCE",
        verification_status=EventVerificationStatus.SOURCE_NOT_YET_OBTAINED,
        adjustment_method=AdjustmentMethod.SPLIT_BONUS_RATIO,
        adjustment_factor=0.5,
        ratio_from=1.0,
        ratio_to=2.0,
    )
    registry.register_event(unverified_event)

    service = CorporateActionAdjustmentService(registry)
    _, is_certified, block_reasons = service.calculate_adjustment_factors_for_dates(
        "RELIANCE", [datetime.date(2017, 9, 6), datetime.date(2017, 9, 7)]
    )

    # Must fail certification
    assert is_certified is False
    assert len(block_reasons) > 0
    assert "unverified corporate action" in block_reasons[0]


def test_research_gate_remains_blocked(audit_report: dict) -> None:
    """Verify that research gate remains strictly blocked under RAW_UNADJUSTED_RESTRICTED."""
    gate = audit_report["research_gate"]
    assert gate["gate_code"] == "RAW_UNADJUSTED_RESTRICTED"
    assert gate["gate_status"] == "STRICTLY BLOCKED"
    assert gate["multi_year_backtesting_permitted"] is False
    assert gate["model_promotion_permitted"] is False


# -----------------------------------------------------------------------------
# 6. Preservation of Phase 38 Accounting & Safety Invariants Tests
# -----------------------------------------------------------------------------
def test_phase38_reconciliation_preservation(audit_report: dict) -> None:
    """Verify that Phase 38 accounting figures and denominators are strictly conserved."""
    p38 = audit_report["phase38_reconciliation_preservation"]

    assert p38["annual_partitions_sessions"] == 2664
    assert p38["worklist_validated_sessions"] == 2665
    assert p38["normalized_lake_distinct_dates"] == 2667
    assert p38["raw_archives_on_disk"] == 2669
    assert p38["candidate_universe_dates"] == 2823
    assert p38["frozen_phase25_denominator"] == 2666
    assert p38["authoritative_denominator"] == 2665
    assert p38["accounting_semantics_preserved"] is True


def test_safety_invariants_and_model_hash(audit_report: dict) -> None:
    """Verify non-negotiable safety invariants and Phase 9 production artifact SHA-256."""
    meta = audit_report["report_metadata"]

    assert validate_kill_switch() is True
    assert SafetyBlock.LIVE_LOCKED.value == "LIVE_LOCKED"
    assert meta["live_locked"] is True

    # Production model hash
    assert meta["production_model_sha256"] == EXPECTED_MODEL_SHA256
    assert meta["production_model_verified"] is True
    assert meta["safety_invariants_preserved"] is True

    # Report existence and verdict
    assert REPORT_PATH.exists()
    assert audit_report["final_verdict"] == "COMPLETE — CORPORATE ACTION DATA MODEL & GATE PROTECTION 100% ESTABLISHED"

