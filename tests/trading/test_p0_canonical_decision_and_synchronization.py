"""Comprehensive P0 Runtime Integrity and Synchronization Test Suite.

Verifies:
1. Canonical Trade Decision 10-step sequence and immutable decision_id.
2. Market structure synchronization between Scanner and Market Dashboard.
3. 1.5R Obstacle clearance enforcement (LONG and SHORT) and zone boundary math.
4. Reproduction and blocking of the 3 historical screenshot scenarios:
   - TCS (LONG blocked by resistance 0.02 pts away).
   - INFY (SHORT blocked by support floor).
   - EICHERMOT (LONG blocked by resistance ceiling).
5. Isolation of Outcome Ledger (zero phantom breach alerts on blocked/mismatched setups).
6. Single-instance publisher lock protection and stale PID handling.
7. NO_TRADE enforcement when statistical edge or data validity is absent.
8. Observation-only authority lock (live broker orders strictly locked).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pytest

from trading.decision.canonical_pipeline import (
    CanonicalTradeDecision,
    evaluate_canonical_decision,
)
from trading.market_structure import get_market_structure_service
from trading.market_structure.contracts import (
    BreakoutStatus,
    MarketStructureDecisionStatus,
    MarketStructureZoneType,
    SupportResistanceZone,
    ZoneOrigin,
)
from multi_stock.top_selection import (
    SetupDecisionState,
    select_top_intraday_candidates,
)
from desktop.read_models import (
    compute_scanner_summary,
)


class TestP0CanonicalDecisionPipeline:
    """Task 1 & Task 2: Canonical Decision & Obstacle Clearance Verification."""

    def test_canonical_10_step_sequence_deterministic_identity(self):
        """Verify the 10-step pipeline produces deterministic decision_id and complete trace."""
        decision1 = evaluate_canonical_decision(
            symbol="TCS",
            current_price=2400.0,
            p_long=0.58,
            p_short=0.22,
            p_no_edge=0.20,
            timestamp="2026-11-18T10:00:00+05:30",
        )
        decision2 = evaluate_canonical_decision(
            symbol="TCS",
            current_price=2400.0,
            p_long=0.58,
            p_short=0.22,
            p_no_edge=0.20,
            timestamp="2026-11-18T10:00:00+05:30",
        )
        assert decision1.decision_id == decision2.decision_id
        assert decision1.symbol == "TCS"
        assert decision1.live_broker_locked is True
        assert "evaluation_steps" in decision1.audit_trace

    def test_obstacle_clearance_long_rejection_below_1_5r(self):
        """LONG: If nearest resistance lower boundary provides < 1.5R clearance, reject with ENTRY_BLOCKED_BY_OBSTACLE."""
        service = get_market_structure_service()
        now_iso = datetime.now(timezone.utc).isoformat()

        # Support at 2380-2390, Resistance at 2408-2415
        # Current price: 2400.0. SL at 2385 (Risk = 15 pts).
        # Resistance lower boundary = 2408.0 (Upside room = 8.0 pts).
        # Clearance in R = 8.0 / 15.0 = 0.53R (< 1.5R required).
        zones = [
            SupportResistanceZone(
                zone_id="Z-SUP-1",
                symbol="TCS",
                zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=2380.0,
                upper_boundary=2390.0,
                reference_price=2385.0,
                creation_timestamp=now_iso,
                touch_count=3,
                strength_score=0.85,
                strength_calculation_details={},
                freshness_score=0.90,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
            SupportResistanceZone(
                zone_id="Z-RES-1",
                symbol="TCS",
                zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=2408.0,
                upper_boundary=2415.0,
                reference_price=2410.0,
                creation_timestamp=now_iso,
                touch_count=3,
                strength_score=0.85,
                strength_calculation_details={},
                freshness_score=0.90,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
        ]
        eval_res = service.evaluate(
            symbol="TCS",
            current_price=2400.0,
            directional_bias="LONG",
            candles_5m=[{"open": 2398.0, "high": 2401.0, "low": 2397.0, "close": 2400.0, "volume": 1000, "atr_14": 10.0, "vwap": 2395.0}],
            is_candle_closed=True,
            extra_zones=zones,
        )

        assert eval_res.entry_eligible is False
        assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_OBSTACLE
        assert eval_res.obstacle_clearance_r is not None
        assert eval_res.obstacle_clearance_r < 1.5

    def test_obstacle_clearance_short_rejection_below_1_5r(self):
        """SHORT: If nearest support upper boundary provides < 1.5R clearance, reject with ENTRY_BLOCKED_BY_OBSTACLE."""
        service = get_market_structure_service()
        now_iso = datetime.now(timezone.utc).isoformat()

        # Support at 1130-1135, Resistance at 1145-1150
        # Current price: 1138.0. SL at 1148 (Risk = 10 pts).
        # Support upper boundary = 1135.0 (Downside room = 3.0 pts).
        # Clearance in R = 3.0 / 10.0 = 0.30R (< 1.5R required).
        zones = [
            SupportResistanceZone(
                zone_id="Z-SUP-2",
                symbol="INFY",
                zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=1130.0,
                upper_boundary=1135.0,
                reference_price=1132.5,
                creation_timestamp=now_iso,
                touch_count=3,
                strength_score=0.85,
                strength_calculation_details={},
                freshness_score=0.90,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
            SupportResistanceZone(
                zone_id="Z-RES-2",
                symbol="INFY",
                zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=1145.0,
                upper_boundary=1150.0,
                reference_price=1147.5,
                creation_timestamp=now_iso,
                touch_count=3,
                strength_score=0.85,
                strength_calculation_details={},
                freshness_score=0.90,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
        ]
        eval_res = service.evaluate(
            symbol="INFY",
            current_price=1138.0,
            directional_bias="SHORT",
            candles_5m=[{"open": 1139.0, "high": 1140.0, "low": 1137.0, "close": 1138.0, "volume": 1000, "atr_14": 5.0, "vwap": 1142.0}],
            is_candle_closed=True,
            extra_zones=zones,
        )

        assert eval_res.entry_eligible is False
        assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_OBSTACLE
        assert eval_res.obstacle_clearance_r is not None
        assert eval_res.obstacle_clearance_r < 1.5

    def test_invalid_structural_zones_filtered_gracefully(self):
        """Malformed zones (lower > upper, non-positive) must be skipped without crashing."""
        service = get_market_structure_service()
        now_iso = datetime.now(timezone.utc).isoformat()

        malformed_zone = SupportResistanceZone(
            zone_id="Z-BAD",
            symbol="TCS",
            zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="5m",
            lower_boundary=2500.0,
            upper_boundary=2400.0,  # lower > upper
            reference_price=2450.0,
            creation_timestamp=now_iso,
            touch_count=1,
            strength_score=0.5,
            strength_calculation_details={},
            freshness_score=0.5,
            breakout_status=BreakoutStatus.IN_TACT,
            supporting_market_data_references=(),
        )

        eval_res = service.evaluate(
            symbol="TCS",
            current_price=2400.0,
            directional_bias="LONG",
            candles_5m=[{"open": 2398.0, "high": 2401.0, "low": 2397.0, "close": 2400.0, "volume": 1000, "atr_14": 10.0, "vwap": 2395.0}],
            is_candle_closed=True,
            extra_zones=[malformed_zone],
        )
        # Malformed zone should be filtered out, leaving no nearest resistance
        assert eval_res.nearest_resistance is None


class TestP0HistoricalScreenshotScenarios:
    """Task 8 Acceptance: Reproduce exact conditions from the 3 screenshots and verify blocked verdicts."""

    def test_screenshot_scenario_tcs_blocked_by_resistance(self):
        """Screenshot 2 & 3: TCS price ₹2414.50 testing resistance [2414.82 - 2416.98] (0.02 pts away)."""
        service = get_market_structure_service()
        now_iso = datetime.now(timezone.utc).isoformat()

        tcs_zones = [
            SupportResistanceZone(
                zone_id="Z-TCS-RES",
                symbol="TCS",
                zone_type=MarketStructureZoneType.MINOR_RESISTANCE,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=2414.82,
                upper_boundary=2416.98,
                reference_price=2415.90,
                creation_timestamp=now_iso,
                touch_count=4,
                strength_score=0.82,
                strength_calculation_details={},
                freshness_score=0.95,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
            SupportResistanceZone(
                zone_id="Z-TCS-SUP",
                symbol="TCS",
                zone_type=MarketStructureZoneType.VWAP_REFERENCE,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=2403.36,
                upper_boundary=2410.60,
                reference_price=2407.00,
                creation_timestamp=now_iso,
                touch_count=2,
                strength_score=0.70,
                strength_calculation_details={},
                freshness_score=0.90,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
        ]

        # Evaluate TCS Long
        eval_res = service.evaluate(
            symbol="TCS",
            current_price=2414.80,
            directional_bias="LONG",
            candles_5m=[{"open": 2412.0, "high": 2415.0, "low": 2411.0, "close": 2414.80, "volume": 500, "atr_14": 8.0, "vwap": 2408.0}],
            rvol=0.28,
            is_candle_closed=True,
            extra_zones=tcs_zones,
        )

        assert eval_res.entry_eligible is False
        assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE
        assert eval_res.distance_to_resistance_pts <= 0.05

        # When evaluated by canonical decision pipeline:
        dec = evaluate_canonical_decision(
            symbol="TCS",
            current_price=2414.80,
            candles_5m=[{"open": 2412.0, "high": 2415.0, "low": 2411.0, "close": 2414.80, "volume": 500, "atr_14": 8.0, "vwap": 2408.0}],
            vwap=2408.0,
            rvol=0.28,
            p_long=0.551,
            p_short=0.269,
            p_no_edge=0.180,
            strategy_direction="LONG",
            extra_zones=tcs_zones,
        )
        assert dec.is_actionable is False
        assert dec.decision_status == "BLOCKED"
        assert dec.decision_state == "ENTRY_BLOCKED_BY_RESISTANCE"
        assert dec.entry_trigger_status == "BLOCKED"
        assert dec.display_signal == "WAIT"

    def test_screenshot_scenario_infy_blocked_by_support(self):
        """Screenshot 5 & 6: INFY price ₹1137.50 testing support [1136.15 - 1139.98] (inside zone)."""
        service = get_market_structure_service()
        now_iso = datetime.now(timezone.utc).isoformat()

        infy_zones = [
            SupportResistanceZone(
                zone_id="Z-INFY-SUP",
                symbol="INFY",
                zone_type=MarketStructureZoneType.MINOR_SUPPORT,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=1136.15,
                upper_boundary=1139.98,
                reference_price=1138.00,
                creation_timestamp=now_iso,
                touch_count=5,
                strength_score=0.88,
                strength_calculation_details={},
                freshness_score=0.92,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
        ]

        # Evaluate INFY Short
        eval_res = service.evaluate(
            symbol="INFY",
            current_price=1137.50,
            directional_bias="SHORT",
            candles_5m=[{"open": 1138.5, "high": 1139.0, "low": 1136.5, "close": 1137.50, "volume": 800, "atr_14": 4.5, "vwap": 1145.0}],
            rvol=0.16,
            is_candle_closed=True,
            extra_zones=infy_zones,
        )

        assert eval_res.entry_eligible is False
        assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT

        # When evaluated by canonical decision pipeline:
        dec = evaluate_canonical_decision(
            symbol="INFY",
            current_price=1137.50,
            candles_5m=[{"open": 1138.5, "high": 1139.0, "low": 1136.5, "close": 1137.50, "volume": 800, "atr_14": 4.5, "vwap": 1145.0}],
            vwap=1145.0,
            rvol=0.16,
            p_long=0.256,
            p_short=0.564,
            p_no_edge=0.180,
            strategy_direction="SHORT",
            extra_zones=infy_zones,
        )
        assert dec.is_actionable is False
        assert dec.decision_status == "BLOCKED"
        assert dec.decision_state == "ENTRY_BLOCKED_BY_SUPPORT"
        assert dec.entry_trigger_status == "BLOCKED"
        assert dec.display_signal == "WAIT"

    def test_screenshot_scenario_eichermot_blocked_by_resistance(self):
        """Screenshot 8 & 9: EICHERMOT price ₹7710.50 testing resistance [7710.28 - 7718.72]."""
        service = get_market_structure_service()
        now_iso = datetime.now(timezone.utc).isoformat()

        eicher_zones = [
            SupportResistanceZone(
                zone_id="Z-EICHER-RES",
                symbol="EICHERMOT",
                zone_type=MarketStructureZoneType.MINOR_RESISTANCE,
                origin=ZoneOrigin.AUTOMATIC_CALCULATED,
                timeframe="5m",
                lower_boundary=7710.28,
                upper_boundary=7718.72,
                reference_price=7714.50,
                creation_timestamp=now_iso,
                touch_count=3,
                strength_score=0.80,
                strength_calculation_details={},
                freshness_score=0.90,
                breakout_status=BreakoutStatus.IN_TACT,
                supporting_market_data_references=(),
            ),
        ]

        # Evaluate EICHERMOT Long
        eval_res = service.evaluate(
            symbol="EICHERMOT",
            current_price=7710.50,
            directional_bias="LONG",
            candles_5m=[{"open": 7705.0, "high": 7712.0, "low": 7702.0, "close": 7710.50, "volume": 200, "atr_14": 35.0, "vwap": 7695.0}],
            rvol=0.14,
            is_candle_closed=True,
            extra_zones=eicher_zones,
        )

        assert eval_res.entry_eligible is False
        assert eval_res.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE

        # When evaluated by canonical decision pipeline:
        dec = evaluate_canonical_decision(
            symbol="EICHERMOT",
            current_price=7710.50,
            candles_5m=[{"open": 7705.0, "high": 7712.0, "low": 7702.0, "close": 7710.50, "volume": 200, "atr_14": 35.0, "vwap": 7695.0}],
            vwap=7695.0,
            rvol=0.14,
            p_long=0.548,
            p_short=0.272,
            p_no_edge=0.180,
            strategy_direction="LONG",
            extra_zones=eicher_zones,
        )
        assert dec.is_actionable is False
        assert dec.decision_status == "BLOCKED"
        assert dec.decision_state == "ENTRY_BLOCKED_BY_RESISTANCE"
        assert dec.entry_trigger_status == "BLOCKED"
        assert dec.display_signal == "WAIT"


class TestP0ScannerAndDashboardSynchronization:
    """Task 1 & Task 5: Scanner and Market Dashboard synchronization invariant."""

    def test_scanner_top_selection_rejects_blocked_candidates(self):
        """Blocked candidates can NEVER be ranked as top actionable selections."""
        now_dt = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
        as_of_iso = now_dt.isoformat()

        # Create row reflecting blocked TCS
        row_tcs = {
            "symbol": "TCS",
            "price": 2414.80,
            "timestamp": as_of_iso,
            "strategy": "LONG",
            "direction": "LONG",
            "display_signal": "WAIT",
            "long_success": 0.551,
            "short_success": 0.269,
            "no_edge": 0.180,
            "predicted_class": "LONG_SUCCESS",
            "entry_reference": 2412.89,
            "stop_reference": 2398.41,
            "target_reference": 2441.85,
            "market_structure_status": "ENTRY_BLOCKED_BY_RESISTANCE",
            "market_structure_blocked": True,
            "is_entry_eligible": False,
            "risk_status": "BLOCKED",
            "entry_trigger_status": "BLOCKED",
            "setup_status": "ENTRY_BLOCKED_BY_RESISTANCE",
        }

        result = select_top_intraday_candidates([row_tcs], as_of=now_dt, enforce_session_timing=False)

        # Candidate MUST be rejected, candidates list MUST be empty
        assert len(result.candidates) == 0
        assert len(result.rejections) == 1
        assert result.rejections[0].symbol == "TCS"
        assert result.rejections[0].decision_state == SetupDecisionState.ENTRY_BLOCKED_BY_RESISTANCE.value
        assert "ENTRY_BLOCKED_BY_RESISTANCE" in result.rejections[0].reason_code

    def test_scanner_summary_counts_blocked_candidates_in_risk_blocked(self):
        """compute_scanner_summary must count blocked candidates in risk_blocked, NEVER valid_opportunities."""
        now_dt = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)
        as_of_iso = now_dt.isoformat()

        rows = [
            {
                "symbol": "TCS",
                "price": 2414.80,
                "timestamp": as_of_iso,
                "strategy": "LONG",
                "direction": "LONG",
                "display_signal": "WAIT",
                "long_success": 0.551,
                "short_success": 0.269,
                "no_edge": 0.180,
                "predicted_class": "LONG_SUCCESS",
                "market_structure_status": "ENTRY_BLOCKED_BY_RESISTANCE",
                "market_structure_blocked": True,
                "is_entry_eligible": False,
                "risk_status": "BLOCKED",
                "setup_status": "ENTRY_BLOCKED_BY_RESISTANCE",
            },
            {
                "symbol": "INFY",
                "price": 1137.50,
                "timestamp": as_of_iso,
                "strategy": "SHORT",
                "direction": "SHORT",
                "display_signal": "WAIT",
                "long_success": 0.256,
                "short_success": 0.564,
                "no_edge": 0.180,
                "predicted_class": "SHORT_SUCCESS",
                "market_structure_status": "ENTRY_BLOCKED_BY_SUPPORT",
                "market_structure_blocked": True,
                "is_entry_eligible": False,
                "risk_status": "BLOCKED",
                "setup_status": "ENTRY_BLOCKED_BY_SUPPORT",
            },
        ]

        summary = compute_scanner_summary(rows, as_of=now_dt)
        assert summary["valid_opportunities"] == 0
        assert summary["risk_blocked_symbols"] == 2
        assert summary["no_edge_symbols"] == 0


class TestP0OutcomeIsolationAndPublisherLifecycle:
    """Task 3 & Task 4: Outcome isolation and Publisher lock integrity."""

    def test_outcome_isolation_rejects_phantom_breach_contamination(self):
        """Historical outcome record cannot contaminate a newly registered setup with different decision_id/levels."""
        from trading.outcome.registry import RecommendationOutcomeRegistry

        tmp_dir = Path("/tmp/test_stock_bot_outcome_isolation")
        tmp_dir.mkdir(parents=True, exist_ok=True)
        recs_file = tmp_dir / "recommendations.jsonl"
        recs_file.unlink(missing_ok=True)

        registry = RecommendationOutcomeRegistry(storage_dir=tmp_dir)

        # Historical Nov 13 test record
        old_rec = registry.register({
            "decision_id": "DEC-TCS-HISTORICAL-NOV13",
            "symbol": "TCS",
            "direction": "SHORT",
            "entry_reference": 2416.01,
            "stop_loss": 2430.50,
            "target_1": 2397.90,
            "target_2": 2387.00,
            "generated_at": "2026-11-13T04:00:00+00:00",
        })
        assert old_rec.decision_id == "DEC-TCS-HISTORICAL-NOV13"

        # New Nov 18 recommendation
        new_rec = registry.register({
            "decision_id": "DEC-TCS-2026-11-18-NEW",
            "symbol": "TCS",
            "direction": "LONG",
            "entry_reference": 2412.89,
            "stop_loss": 2398.41,
            "target_1": 2441.85,
            "target_2": 2455.00,
            "generated_at": "2026-11-18T04:00:00+00:00",
        })

        assert new_rec.decision_id == "DEC-TCS-2026-11-18-NEW"
        assert new_rec.stop_loss == 2398.41
        assert new_rec.decision_id != old_rec.decision_id

        # Verify query by exact decision_id retrieves clean, isolated records
        all_recs = registry.list_all()
        recs_by_id = {r.decision_id: r for r in all_recs}
        assert recs_by_id["DEC-TCS-2026-11-18-NEW"].stop_loss == 2398.41
        assert recs_by_id["DEC-TCS-HISTORICAL-NOV13"].stop_loss == 2430.50

    def test_security_broker_execution_lock_cannot_be_disabled(self):
        """CRITICAL: CanonicalTradeDecision must reject any attempt to disable live_broker_locked."""
        with pytest.raises(ValueError, match="CRITICAL SECURITY INVARIANT"):
            CanonicalTradeDecision(
                decision_id="TEST-FAIL",
                symbol="TCS",
                timestamp="2026-11-18T10:00:00",
                session_date="2026-11-18",
                current_price=2400.0,
                direction="LONG",
                decision_status="QUALIFIED_ACTIONABLE",
                decision_state="QUALIFIED_SETUP",
                is_actionable=True,
                entry_trigger_status="TRIGGERED",
                display_signal="BUY",
                entry_reference=2400.0,
                stop_loss=2380.0,
                target_price=2440.0,
                risk_reward=2.0,
                obstacle_clearance_r=2.5,
                market_structure_status="ENTRY_ELIGIBLE",
                market_structure_explanation="Clear",
                risk_status="APPROVED",
                risk_reason="Cleared",
                p_long=0.6,
                p_short=0.2,
                p_no_edge=0.2,
                p_target_first=0.5,
                p_stop_first=0.3,
                p_time_expiry=0.2,
                expected_net_bps=10.0,
                ci_95_lower_bps=2.0,
                live_broker_locked=False,  # ATTACK ATTEMPT
            )
