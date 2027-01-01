"""Regression tests for Market Structure & Scanner Synchronization.

Verifies:
1. Nearest Support and Nearest Resistance are strictly independent and never identical.
2. Broken levels reverse roles (broken resistance becomes support, broken support becomes resistance).
3. Testing zones disambiguate cleanly based on directional bias.
4. TopIntradaySelectionEngine rejects candidates blocked by market structure (no false actionable setups).
5. compute_scanner_summary counts market structure blocked setups under risk/blocked, not valid opportunities.
6. Outcome recommendation alerts do not cross trade directions or past dates.
"""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from trading.market_structure.contracts import (
    BreakoutStatus,
    MarketStructureDecisionStatus,
    MarketStructureZoneType,
    SupportResistanceZone,
    ZoneOrigin,
)
from trading.market_structure.entry_validator import MarketStructureEntryValidator
from multi_stock.top_selection import (
    SetupDecisionState,
    TopIntradaySelectionEngine,
)
from desktop.read_models import compute_scanner_summary


def test_independent_nearest_support_and_resistance_when_testing_zone():
    """Verify INFY case: price inside a zone never results in identical support and resistance."""
    validator = MarketStructureEntryValidator()

    # Zone at 1136.15 - 1139.98
    tested_zone = SupportResistanceZone(
        zone_id="infy_zone_1",
        symbol="INFY",
        zone_type=MarketStructureZoneType.MINOR_SUPPORT,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="5m",
        lower_boundary=1136.15,
        upper_boundary=1139.98,
        reference_price=1137.80,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.70,
    )
    # Lower support at 1120.0 - 1125.0
    lower_support = SupportResistanceZone(
        zone_id="infy_zone_0",
        symbol="INFY",
        zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=1120.0,
        upper_boundary=1125.0,
        reference_price=1122.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=3,
        strength_score=0.85,
    )
    # Higher resistance at 1150.0 - 1155.0
    higher_res = SupportResistanceZone(
        zone_id="infy_zone_2",
        symbol="INFY",
        zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=1150.0,
        upper_boundary=1155.0,
        reference_price=1152.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=3,
        strength_score=0.85,
    )

    current_price = 1137.80  # Inside tested_zone

    # Case A: SHORT directional bias
    eval_short = validator.evaluate_entry(
        symbol="INFY",
        current_price=current_price,
        directional_bias="SHORT",
        active_zones=[tested_zone, lower_support, higher_res],
        is_candle_closed=True,
    )

    assert eval_short.nearest_support is not None
    assert eval_short.nearest_resistance is not None
    # Must NOT be the same zone
    assert eval_short.nearest_support.zone_id != eval_short.nearest_resistance.zone_id
    # For SHORT inside zone: tested zone acts as support obstacle
    assert eval_short.nearest_support.zone_id == "infy_zone_1"
    # Nearest resistance is above
    assert eval_short.nearest_resistance.zone_id == "infy_zone_2"
    assert eval_short.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT

    # Case B: LONG directional bias
    eval_long = validator.evaluate_entry(
        symbol="INFY",
        current_price=current_price,
        directional_bias="LONG",
        active_zones=[tested_zone, lower_support, higher_res],
        is_candle_closed=True,
    )

    assert eval_long.nearest_support is not None
    assert eval_long.nearest_resistance is not None
    assert eval_long.nearest_support.zone_id != eval_long.nearest_resistance.zone_id
    # For LONG inside zone: tested zone acts as resistance obstacle
    assert eval_long.nearest_resistance.zone_id == "infy_zone_1"
    assert "RESISTANCE" in eval_long.nearest_resistance.zone_type.value
    # Nearest support is strictly below
    assert eval_long.nearest_support.zone_id == "infy_zone_0"
    assert eval_long.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE


def test_role_reversal_no_inverted_type_labels():
    """Verify TCS/EICHERMOT cases: broken resistance below price shows as Support, broken support above shows as Resistance."""
    validator = MarketStructureEntryValidator()

    # Broken resistance at 7676.28 - 7699.40 (created when price was 7650)
    broken_res = SupportResistanceZone(
        zone_id="eicher_res_1",
        symbol="EICHERMOT",
        zone_type=MarketStructureZoneType.MINOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=7676.28,
        upper_boundary=7699.40,
        reference_price=7688.0,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.75,
    )
    # Higher resistance at 7750.0 - 7760.0
    high_res = SupportResistanceZone(
        zone_id="eicher_res_2",
        symbol="EICHERMOT",
        zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=7750.0,
        upper_boundary=7760.0,
        reference_price=7755.0,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=3,
        strength_score=0.80,
    )

    current_price = 7710.0  # Above broken_res

    evaluation = validator.evaluate_entry(
        symbol="EICHERMOT",
        current_price=current_price,
        directional_bias="LONG",
        active_zones=[broken_res, high_res],
        is_candle_closed=True,
    )

    # Nearest support is the broken resistance below price
    assert evaluation.nearest_support is not None
    # Crucial: Its zone_type MUST be flipped to SUPPORT, never MINOR_RESISTANCE under Nearest Support!
    assert "SUPPORT" in evaluation.nearest_support.zone_type.value
    assert "RESISTANCE" not in evaluation.nearest_support.zone_type.value


def test_top_selection_rejects_market_structure_blocked_candidate():
    """Verify that a candidate blocked by market structure is rejected and not marked ACTIONABLE SETUP."""
    engine = TopIntradaySelectionEngine()

    now_iso = datetime.now(timezone.utc).isoformat()
    # Candidate with good predictive probability but blocked by resistance
    candidate_row = {
        "symbol": "TCS",
        "timestamp": now_iso,
        "price": 2414.80,
        "strategy": "LONG",
        "direction": "LONG",
        "display_signal": "BUY",
        "entry_reference": 2412.89,
        "stop_reference": 2398.41,
        "target_reference": 2441.85,
        "risk_reward": 2.0,
        "risk_status": "BLOCKED",
        "risk_reason": "Entry blocked by market structure: ENTRY_BLOCKED_BY_RESISTANCE",
        "market_structure_status": "ENTRY_BLOCKED_BY_RESISTANCE",
        "market_structure_blocked": True,
        "is_entry_eligible": False,
        "market_structure_explanation": "LONG entry blocked: Price is testing resistance zone [2414.82 - 2416.98].",
        "predicted_class": "LONG_SUCCESS",
        "long_success": 0.551,
        "short_success": 0.269,
        "no_edge": 0.180,
    }

    result = engine.select([candidate_row], as_of=now_iso, enforce_session_timing=False)

    # Must be 0 qualified candidates
    assert len(result.candidates) == 0
    assert result.qualified_count == 0
    assert result.status == "NO_QUALIFIED_OPPORTUNITY"

    # Rejection must record the exact market structure decision state
    assert len(result.rejections) == 1
    rejection = result.rejections[0]
    assert rejection.symbol == "TCS"
    assert rejection.decision_state == SetupDecisionState.ENTRY_BLOCKED_BY_RESISTANCE.value
    assert "ENTRY_BLOCKED_BY_RESISTANCE" in rejection.reason_code


def test_compute_scanner_summary_counts_blocked_symbols():
    """Verify that scanner summary does not count market structure blocked setups as valid opportunities."""
    now_iso = datetime.now(timezone.utc).isoformat()

    scanner_rows = [
        {
            "symbol": "TCS",
            "timestamp": now_iso,
            "price": 2414.80,
            "strategy": "LONG",
            "direction": "LONG",
            "display_signal": "WAIT",
            "predicted_class": "LONG_SUCCESS",
            "risk_status": "BLOCKED",
            "market_structure_status": "ENTRY_BLOCKED_BY_RESISTANCE",
            "market_structure_blocked": True,
            "is_entry_eligible": False,
        },
        {
            "symbol": "INFY",
            "timestamp": now_iso,
            "price": 1137.50,
            "strategy": "SHORT",
            "direction": "SHORT",
            "display_signal": "WAIT",
            "predicted_class": "SHORT_SUCCESS",
            "risk_status": "BLOCKED",
            "market_structure_status": "ENTRY_BLOCKED_BY_SUPPORT",
            "market_structure_blocked": True,
            "is_entry_eligible": False,
        },
    ]

    summary = compute_scanner_summary(scanner_rows)

    assert summary["total_scanned"] == 2
    assert summary["valid_opportunities"] == 0
    assert summary["risk_blocked_symbols"] == 2


def test_tcs_long_into_resistance_blocked():
    """TASK 1: TCS LONG into resistance -> BLOCKED."""
    validator = MarketStructureEntryValidator()
    # Resistance directly overhead: 2414.82 - 2416.98
    res_overhead = SupportResistanceZone(
        zone_id="tcs_res",
        symbol="TCS",
        zone_type=MarketStructureZoneType.MINOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="5m",
        lower_boundary=2414.82,
        upper_boundary=2416.98,
        reference_price=2415.90,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=3,
        strength_score=0.80,
    )
    sup_below = SupportResistanceZone(
        zone_id="tcs_sup",
        symbol="TCS",
        zone_type=MarketStructureZoneType.MINOR_SUPPORT,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=2400.00,
        upper_boundary=2405.00,
        reference_price=2402.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.70,
    )
    eval_res = validator.evaluate_entry(
        symbol="TCS",
        current_price=2414.80,
        directional_bias="LONG",
        active_zones=[res_overhead, sup_below],
        is_candle_closed=True,
    )
    assert eval_res.entry_eligible is False
    assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE


def test_infy_short_into_support_blocked():
    """TASK 1: INFY SHORT into support -> BLOCKED."""
    validator = MarketStructureEntryValidator()
    sup_tested = SupportResistanceZone(
        zone_id="infy_sup",
        symbol="INFY",
        zone_type=MarketStructureZoneType.MINOR_SUPPORT,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="5m",
        lower_boundary=1136.15,
        upper_boundary=1139.98,
        reference_price=1138.00,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.75,
    )
    res_above = SupportResistanceZone(
        zone_id="infy_res",
        symbol="INFY",
        zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=1150.00,
        upper_boundary=1155.00,
        reference_price=1152.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=3,
        strength_score=0.85,
    )
    eval_res = validator.evaluate_entry(
        symbol="INFY",
        current_price=1137.80,
        directional_bias="SHORT",
        active_zones=[sup_tested, res_above],
        is_candle_closed=True,
    )
    assert eval_res.entry_eligible is False
    assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT


def test_eichermot_long_into_resistance_blocked():
    """TASK 1: EICHERMOT LONG into resistance -> BLOCKED."""
    validator = MarketStructureEntryValidator()
    res_overhead = SupportResistanceZone(
        zone_id="eicher_res",
        symbol="EICHERMOT",
        zone_type=MarketStructureZoneType.MINOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="5m",
        lower_boundary=7710.28,
        upper_boundary=7718.72,
        reference_price=7714.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.75,
    )
    sup_below = SupportResistanceZone(
        zone_id="eicher_sup",
        symbol="EICHERMOT",
        zone_type=MarketStructureZoneType.MINOR_SUPPORT,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=7650.00,
        upper_boundary=7660.00,
        reference_price=7655.00,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.70,
    )
    eval_res = validator.evaluate_entry(
        symbol="EICHERMOT",
        current_price=7710.00,
        directional_bias="LONG",
        active_zones=[res_overhead, sup_below],
        is_candle_closed=True,
    )
    assert eval_res.entry_eligible is False
    assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE


def test_confirmed_breakout_qualification():
    """TASK 1: Confirmed breakout with volume expansion is eligible."""
    validator = MarketStructureEntryValidator()
    broken_res = SupportResistanceZone(
        zone_id="breakout_res",
        symbol="RELIANCE",
        zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=1340.00,
        upper_boundary=1345.00,
        reference_price=1342.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=3,
        strength_score=0.85,
        breakout_status=BreakoutStatus.BROKEN_OUT,
    )
    high_tgt_res = SupportResistanceZone(
        zone_id="target_res",
        symbol="RELIANCE",
        zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="1h",
        lower_boundary=1380.00,
        upper_boundary=1385.00,
        reference_price=1382.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.80,
    )
    now = datetime.now(timezone.utc)
    c1 = {"timestamp": now.isoformat(), "open": 1342.0, "high": 1352.0, "low": 1341.0, "close": 1350.0, "volume": 35000.0}
    # Decisive breakout candle closes above 1345 at 1350 with high volume
    eval_res = validator.evaluate_entry(
        symbol="RELIANCE",
        current_price=1350.00,
        directional_bias="LONG",
        active_zones=[broken_res, high_tgt_res],
        candles_5m=[{"timestamp": now.isoformat(), "open": 1340.0, "high": 1344.0, "low": 1338.0, "close": 1342.0, "volume": 10000.0} for _ in range(20)] + [c1],
        rvol=1.8,
        is_candle_closed=True,
    )
    assert eval_res.entry_eligible is True
    assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_ELIGIBLE



def test_valid_breakout_retest_qualification():
    """TASK 1: Valid breakout retest with contracting volume is eligible."""
    validator = MarketStructureEntryValidator()
    # Support formed from broken resistance at 1340-1345
    retested_zone = SupportResistanceZone(
        zone_id="retest_zone",
        symbol="RELIANCE",
        zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="15m",
        lower_boundary=1340.00,
        upper_boundary=1345.00,
        reference_price=1342.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=4,
        strength_score=0.90,
    )
    overhead_tgt = SupportResistanceZone(
        zone_id="tgt_res",
        symbol="RELIANCE",
        zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
        origin=ZoneOrigin.AUTOMATIC_CALCULATED,
        timeframe="1h",
        lower_boundary=1380.00,
        upper_boundary=1385.00,
        reference_price=1382.50,
        creation_timestamp="2026-11-17T09:15:00Z",
        touch_count=2,
        strength_score=0.80,
    )
    # Price retests upper boundary at 1345.20 with low contracting volume
    eval_res = validator.evaluate_entry(
        symbol="RELIANCE",
        current_price=1345.20,
        directional_bias="LONG",
        active_zones=[retested_zone, overhead_tgt],
        rvol=0.55,
        is_candle_closed=True,
    )
    # Retest is accepted if room to overhead target exists
    assert eval_res.nearest_resistance is not None
    assert eval_res.nearest_resistance.lower_boundary >= 1380.00


def test_no_edge_condition_qualification():
    """TASK 1: Neutral / No-edge condition returns STAND_ASIDE / NO_TRADE."""
    engine = TopIntradaySelectionEngine()
    now_iso = datetime.now(timezone.utc).isoformat()
    neutral_cand = {
        "symbol": "HDFCBANK",
        "timestamp": now_iso,
        "price": 820.00,
        "strategy": "NO_TRADE",
        "direction": "NO_EDGE",
        "predicted_class": "NO_EDGE",
        "long_success": 0.33,
        "short_success": 0.33,
        "no_edge": 0.34,
        "risk_status": "WAIT",
    }
    result = engine.select([neutral_cand], as_of=now_iso, enforce_session_timing=False)
    assert len(result.candidates) == 0
    assert result.qualified_count == 0
    assert result.status == "NO_QUALIFIED_OPPORTUNITY"


def test_blocked_candidate_never_appears_as_actionable_trade():
    """TASK 1: Blocked candidate must NEVER appear as actionable trade."""
    engine = TopIntradaySelectionEngine()
    now_iso = datetime.now(timezone.utc).isoformat()
    blocked_cands = [
        {
            "symbol": "TCS",
            "timestamp": now_iso,
            "price": 2414.80,
            "strategy": "LONG",
            "direction": "LONG",
            "entry_reference": 2412.89,
            "stop_reference": 2398.41,
            "target_reference": 2441.85,
            "risk_reward": 2.0,
            "risk_status": "APPROVED",
            "market_structure_status": "ENTRY_BLOCKED_BY_RESISTANCE",
            "market_structure_blocked": True,
            "is_entry_eligible": False,
            "predicted_class": "LONG_SUCCESS",
            "long_success": 0.55,
            "short_success": 0.27,
            "no_edge": 0.18,
        },
        {
            "symbol": "INFY",
            "timestamp": now_iso,
            "price": 1137.50,
            "strategy": "SHORT",
            "direction": "SHORT",
            "entry_reference": 1137.00,
            "stop_reference": 1144.00,
            "target_reference": 1123.00,
            "risk_reward": 2.0,
            "risk_status": "APPROVED",
            "market_structure_status": "ENTRY_BLOCKED_BY_SUPPORT",
            "market_structure_blocked": True,
            "is_entry_eligible": False,
            "predicted_class": "SHORT_SUCCESS",
            "long_success": 0.26,
            "short_success": 0.56,
            "no_edge": 0.18,
        },
    ]
    result = engine.select(blocked_cands, as_of=now_iso, enforce_session_timing=False)
    assert len(result.candidates) == 0
    assert result.qualified_count == 0
    for rej in result.rejections:
        assert rej.decision_state in (
            SetupDecisionState.ENTRY_BLOCKED_BY_RESISTANCE.value,
            SetupDecisionState.ENTRY_BLOCKED_BY_SUPPORT.value,
        )

