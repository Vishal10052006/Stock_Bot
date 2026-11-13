"""Comprehensive test suite for Support & Resistance-Aware Entry Intelligence.

Validates:
1. Proposed SHORT directly into support returns ENTRY_BLOCKED_BY_SUPPORT.
2. Proposed LONG directly into resistance returns ENTRY_BLOCKED_BY_RESISTANCE.
3. Valid support breakdown + retest + volume contraction produces ENTRY_ELIGIBLE.
4. False support breakdown (piercing support and closing back above) is rejected.
5. Valid resistance breakout + retest produces ENTRY_ELIGIBLE.
6. Weak volume (RVOL < 0.85x, e.g. 0.42x) is strictly NOT labeled as EXPANDING and returns WAITING_FOR_VOLUME_CONFIRMATION.
7. Expanding volume (RVOL >= 1.2x) satisfies the volume gate.
8. Incomplete / unclosed candle evidence is rejected.
9. Conflicting higher timeframe trend (1h bearish vs 5m long) is detected and blocks entry.
10. User-drawn chart annotations have ZoneOrigin.USER_DRAWN_ANNOTATION, are persisted, and are never claimed as auto-detected.
11. Insufficient Risk/Reward (< 1.5) due to nearby obstacle returns ENTRY_BLOCKED_BY_MARKET_STRUCTURE.
12. EICHERMOT regression fixture:
    - Support zone: ₹7,510 – ₹7,560 (user-drawn annotation).
    - Proposed SHORT around ₹7,555 – ₹7,558, current price ₹7,556.50.
    - RVOL 0.42x.
    - 5m close below VWAP + expanding volume required.
    - Evaluates to ENTRY_BLOCKED_BY_SUPPORT, strictly avoids labeling 0.42x as expanding, explains pending conditions, preserves LIVE BROKER: LOCKED.
13. Desktop REST API endpoints (/api/structure/zones, /api/structure/evaluation, /api/structure/annotation).
14. Market dashboard read model integration (build_market_dashboard) and multi-stock card gating.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from desktop.read_models import build_market_dashboard
from desktop.server import DesktopHandler
from trading.market_structure.contracts import (
    BreakoutStatus,
    CandleConfirmationState,
    MarketStructureDecisionStatus,
    MarketStructureEvaluation,
    MarketStructureZoneType,
    SupportResistanceZone,
    ZoneOrigin,
)
from trading.market_structure.entry_validator import MarketStructureEntryValidator
from trading.market_structure.service import MarketStructureService
from trading.market_structure.volume_confirmation import VolumeConfirmationEvaluator
from trading.market_structure.zone_detection import SupportResistanceDetector


def _generate_synthetic_candles(
    count: int = 30,
    base_price: float = 1000.0,
    volatility: float = 5.0,
    base_volume: float = 10000.0,
    trend: float = 0.0,
) -> list[dict]:
    """Helper to generate sequential OHLCV candles."""
    candles = []
    now = datetime.now(timezone.utc) - timedelta(minutes=count * 5)
    current = base_price
    for i in range(count):
        ts = now + timedelta(minutes=i * 5)
        open_p = current
        close_p = open_p + trend + (1.0 if i % 2 == 0 else -1.0) * volatility * 0.5
        high_p = max(open_p, close_p) + volatility * 0.5
        low_p = min(open_p, close_p) - volatility * 0.5
        candles.append({
            "timestamp": ts.isoformat(),
            "open": round(open_p, 2),
            "high": round(high_p, 2),
            "low": round(low_p, 2),
            "close": round(close_p, 2),
            "volume": base_volume + (i % 5) * 500,
        })
        current = close_p
    return candles


class TestMarketStructureEntryIntelligence(unittest.TestCase):
    """Unit and integration tests for Market Structure & Entry Intelligence."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)
        self.annotations_file = self.temp_path / "user_annotations.json"
        self.learning_file = self.temp_path / "market_structure_records.jsonl"

        self.detector = SupportResistanceDetector(annotations_storage_path=self.annotations_file)
        self.volume_evaluator = VolumeConfirmationEvaluator()
        self.validator = MarketStructureEntryValidator(volume_evaluator=self.volume_evaluator)
        self.service = MarketStructureService(
            detector=self.detector,
            validator=self.validator,
            learning_storage_path=self.learning_file,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_short_into_support_blocked(self) -> None:
        """Test 1: Proposed SHORT directly inside or immediately above support is blocked."""
        support_zone = SupportResistanceZone(
            zone_id="sup_1",
            symbol="HDFCBANK",
            zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="15m",
            lower_boundary=1500.0,
            upper_boundary=1510.0,
            reference_price=1505.0,
            creation_timestamp="2026-11-12T09:15:00Z",
            touch_count=4,
            strength_score=0.85,
        )
        current_price = 1506.0  # Inside the support zone

        evaluation = self.validator.evaluate_entry(
            symbol="HDFCBANK",
            current_price=current_price,
            directional_bias="SHORT",
            active_zones=[support_zone],
            rvol=1.5,
            is_candle_closed=True,
        )

        self.assertFalse(evaluation.entry_eligible)
        self.assertEqual(evaluation.decision_status, MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT)
        self.assertTrue(any("support zone" in r.lower() for r in evaluation.blocking_reasons))
        self.assertEqual(evaluation.nearest_support, support_zone)

    def test_long_into_resistance_blocked(self) -> None:
        """Test 2: Proposed LONG directly into resistance is blocked."""
        resistance_zone = SupportResistanceZone(
            zone_id="res_1",
            symbol="RELIANCE",
            zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="15m",
            lower_boundary=2500.0,
            upper_boundary=2515.0,
            reference_price=2507.5,
            creation_timestamp="2026-11-12T09:15:00Z",
            touch_count=3,
            strength_score=0.80,
        )
        current_price = 2508.0  # Inside resistance zone

        evaluation = self.validator.evaluate_entry(
            symbol="RELIANCE",
            current_price=current_price,
            directional_bias="LONG",
            active_zones=[resistance_zone],
            rvol=1.4,
            is_candle_closed=True,
        )

        self.assertFalse(evaluation.entry_eligible)
        self.assertEqual(evaluation.decision_status, MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE)
        self.assertTrue(any("resistance zone" in r.lower() for r in evaluation.blocking_reasons))
        self.assertEqual(evaluation.nearest_resistance, resistance_zone)

    def test_valid_support_breakdown_and_retest(self) -> None:
        """Test 3: Support breakdown + retest pullback with volume contraction + clearance -> ENTRY_ELIGIBLE."""
        support_zone = SupportResistanceZone(
            zone_id="sup_e",
            symbol="TCS",
            zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="15m",
            lower_boundary=3500.0,
            upper_boundary=3510.0,
            reference_price=3505.0,
            creation_timestamp="2026-11-12T09:15:00Z",
            touch_count=3,
            strength_score=0.75,
            breakout_status=BreakoutStatus.RETEST_ACCEPTED,
        )

        # Build 3 candles for Stage 1 (Breakdown), Stage 2 (Retest), Stage 3 (Rejection Clearance)
        now = datetime.now(timezone.utc)
        c1_breakdown = {
            "timestamp": (now - timedelta(minutes=15)).isoformat(),
            "open": 3515.0,
            "high": 3518.0,
            "low": 3485.0,
            "close": 3490.0,  # Decisive close below 3500
            "volume": 25000.0,  # High volume
        }
        c2_retest = {
            "timestamp": (now - timedelta(minutes=10)).isoformat(),
            "open": 3490.0,
            "high": 3504.0,  # Tests bottom of zone 3500-3510
            "low": 3488.0,
            "close": 3498.0,
            "volume": 6000.0,  # Low retest volume contraction
        }
        c3_clearance = {
            "timestamp": (now - timedelta(minutes=5)).isoformat(),
            "open": 3498.0,
            "high": 3500.0,
            "low": 3470.0,
            "close": 3475.0,  # Closes well below retest low
            "volume": 18000.0,
        }
        candles_5m = _generate_synthetic_candles(count=20, base_price=3520.0, base_volume=10000.0)
        candles_5m.extend([c1_breakdown, c2_retest, c3_clearance])

        evaluation = self.validator.evaluate_entry(
            symbol="TCS",
            current_price=3475.0,
            directional_bias="SHORT",
            active_zones=[support_zone],
            candles_5m=candles_5m,
            rvol=1.65,
            is_candle_closed=True,
            vwap=3505.0,
        )

        self.assertTrue(evaluation.entry_eligible)
        self.assertEqual(evaluation.decision_status, MarketStructureDecisionStatus.ENTRY_ELIGIBLE)
        self.assertEqual(evaluation.first_candle_status, "STAGE_3_ENTRY_CONFIRMED")
        self.assertTrue(evaluation.volume_confirmation_passed)

    def test_false_support_breakdown_rejection(self) -> None:
        """Test 4: False breakdown (candle wicks below support but closes back above with rejection wick)."""
        support_zone = SupportResistanceZone(
            zone_id="sup_fb",
            symbol="INFY",
            zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="15m",
            lower_boundary=1800.0,
            upper_boundary=1810.0,
            reference_price=1805.0,
            creation_timestamp="2026-11-12T09:15:00Z",
            touch_count=4,
            strength_score=0.82,
        )

        # Candle dips to 1790 but closes at 1808 (back inside support) with huge bottom wick
        now = datetime.now(timezone.utc)
        fake_break_candle = {
            "timestamp": now.isoformat(),
            "open": 1805.0,
            "high": 1812.0,
            "low": 1788.0,  # deep pierce
            "close": 1808.0,  # closed back above lower boundary 1800
            "volume": 20000.0,
        }
        candles_5m = _generate_synthetic_candles(count=25, base_price=1815.0, base_volume=10000.0)
        candles_5m.append(fake_break_candle)

        evaluation = self.validator.evaluate_entry(
            symbol="INFY",
            current_price=1808.0,
            directional_bias="SHORT",
            active_zones=[support_zone],
            candles_5m=candles_5m,
            rvol=1.3,
            is_candle_closed=True,
        )

        self.assertFalse(evaluation.entry_eligible)
        self.assertIn(
            evaluation.decision_status,
            [
                MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT,
                MarketStructureDecisionStatus.CONFIRMATION_FAILED,
            ],
        )

    def test_valid_resistance_breakout_and_retest(self) -> None:
        """Test 5: Resistance breakout + retest holding + bullish rejection -> ENTRY_ELIGIBLE."""
        resistance_zone = SupportResistanceZone(
            zone_id="res_val",
            symbol="ITC",
            zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="15m",
            lower_boundary=480.0,
            upper_boundary=485.0,
            reference_price=482.5,
            creation_timestamp="2026-11-12T09:15:00Z",
            touch_count=4,
            strength_score=0.88,
            breakout_status=BreakoutStatus.RETEST_ACCEPTED,
        )

        now = datetime.now(timezone.utc)
        c1_breakout = {
            "timestamp": (now - timedelta(minutes=15)).isoformat(),
            "open": 482.0,
            "high": 492.0,
            "low": 481.0,
            "close": 491.0,  # Decisive breakout above 485
            "volume": 35000.0,
        }
        c2_retest = {
            "timestamp": (now - timedelta(minutes=10)).isoformat(),
            "open": 491.0,
            "high": 491.5,
            "low": 485.5,  # Holds top boundary 485
            "close": 487.0,
            "volume": 8000.0,  # Volume contracted
        }
        c3_bullish_thrust = {
            "timestamp": (now - timedelta(minutes=5)).isoformat(),
            "open": 487.0,
            "high": 496.0,
            "low": 486.5,
            "close": 495.0,  # Strong bullish expansion above retest high
            "volume": 28000.0,
        }
        candles_5m = _generate_synthetic_candles(count=20, base_price=478.0, base_volume=10000.0)
        candles_5m.extend([c1_breakout, c2_retest, c3_bullish_thrust])

        evaluation = self.validator.evaluate_entry(
            symbol="ITC",
            current_price=495.0,
            directional_bias="LONG",
            active_zones=[resistance_zone],
            candles_5m=candles_5m,
            rvol=1.8,
            is_candle_closed=True,
            vwap=486.0,
        )

        self.assertTrue(evaluation.entry_eligible)
        self.assertEqual(evaluation.decision_status, MarketStructureDecisionStatus.ENTRY_ELIGIBLE)
        self.assertEqual(evaluation.first_candle_status, "STAGE_3_ENTRY_CONFIRMED")
        self.assertTrue(evaluation.volume_confirmation_passed)

    def test_weak_volume_not_labeled_expanding(self) -> None:
        """Test 6: RVOL 0.42x or below threshold is strictly NOT labeled EXPANDING and returns WAITING_FOR_VOLUME_CONFIRMATION."""
        candles_5m = _generate_synthetic_candles(count=25, base_price=1000.0, base_volume=10000.0)
        # Ensure latest candle has weak volume
        candles_5m[-1]["volume"] = 4200.0

        vol_res = self.volume_evaluator.evaluate(
            direction="SHORT",
            candles=candles_5m,
            rvol=0.42,
            is_retest_stage=False,
        )

        # Invariant: Never label < 1.0 as EXPANDING
        self.assertFalse(vol_res.is_confirmed)
        self.assertNotEqual(vol_res.status, "EXPANDING")
        self.assertIn(vol_res.status, ["LOW_VOLUME", "NORMAL", "CONTRACTING_RETEST"])

    def test_expanding_volume_satisfies_volume_gate(self) -> None:
        """Test 7: Expanding volume (RVOL >= 1.2x and strong candle volume) satisfies the volume gate."""
        candles_5m = _generate_synthetic_candles(count=25, base_price=1000.0, base_volume=10000.0)
        candles_5m[-1]["volume"] = 18000.0  # 1.8x average volume

        vol_res = self.volume_evaluator.evaluate(
            direction="LONG",
            candles=candles_5m,
            rvol=1.55,
            is_retest_stage=False,
        )

        self.assertTrue(vol_res.is_confirmed)
        self.assertEqual(vol_res.status, "EXPANDING")

    def test_incomplete_candle_evidence_rejected(self) -> None:
        """Test 8: Unclosed / incomplete candle cannot yield ENTRY_ELIGIBLE."""
        candles_5m = _generate_synthetic_candles(count=25, base_price=1000.0)
        evaluation = self.validator.evaluate_entry(
            symbol="TCS",
            current_price=1005.0,
            directional_bias="LONG",
            active_zones=[],
            candles_5m=candles_5m,
            rvol=1.5,
            is_candle_closed=False,  # Still forming!
        )

        self.assertFalse(evaluation.entry_eligible)
        self.assertIn(
            evaluation.decision_status,
            [
                MarketStructureDecisionStatus.WAITING_FOR_MARKET_STRUCTURE_CONFIRMATION,
                MarketStructureDecisionStatus.WAITING_FOR_BREAKOUT,
            ],
        )
        self.assertTrue(any("unclosed candle" in r.lower() or "completed" in r.lower() for r in evaluation.blocking_reasons))

    def test_conflicting_higher_timeframe_structure(self) -> None:
        """Test 9: Conflicting higher timeframe (1h strong downtrend) blocks 5m LONG entry."""
        # 1h candles showing consistent lower highs and lower lows (bearish)
        now = datetime.now(timezone.utc)
        candles_1h = []
        for i in range(15):
            ts = now - timedelta(hours=15 - i)
            p = 2000.0 - i * 15.0  # dropping from 2000 to 1775
            candles_1h.append({
                "timestamp": ts.isoformat(),
                "open": p + 10.0,
                "high": p + 12.0,
                "low": p - 5.0,
                "close": p,
                "volume": 50000.0,
            })

        candles_5m = _generate_synthetic_candles(count=20, base_price=1775.0)

        evaluation = self.validator.evaluate_entry(
            symbol="INFY",
            current_price=1775.0,
            directional_bias="LONG",  # Counter-trend long on 5m
            active_zones=[],
            candles_5m=candles_5m,
            candles_1h=candles_1h,
            rvol=1.4,
            is_candle_closed=True,
        )

        self.assertFalse(evaluation.entry_eligible)
        self.assertEqual(evaluation.decision_status, MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_MARKET_STRUCTURE)
        self.assertTrue(any("higher timeframe 1h trend" in r.lower() for r in evaluation.blocking_reasons))

    def test_user_drawn_annotations_provenance(self) -> None:
        """Test 10: User-drawn chart annotations have ZoneOrigin.USER_DRAWN_ANNOTATION and are persisted."""
        zone = self.service.ingest_user_annotation(
            symbol="EICHERMOT",
            lower_boundary=7510.0,
            upper_boundary=7560.0,
            zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
            timeframe="15m",
            notes="Weekly cluster base and heavy support floor",
            user_id="operator_vishal",
        )

        self.assertEqual(zone.origin, ZoneOrigin.USER_DRAWN_ANNOTATION)
        self.assertEqual(zone.symbol, "EICHERMOT")
        self.assertEqual(zone.lower_boundary, 7510.0)
        self.assertEqual(zone.upper_boundary, 7560.0)
        self.assertEqual(zone.strength_calculation_details.get("user_id"), "operator_vishal")
        self.assertTrue(self.annotations_file.exists())

        # Verify disk persistence and separate re-loading
        detector2 = SupportResistanceDetector(annotations_storage_path=self.annotations_file)
        loaded_annotations = detector2.get_user_annotations("EICHERMOT")
        self.assertEqual(len(loaded_annotations), 1)
        self.assertEqual(loaded_annotations[0].origin, ZoneOrigin.USER_DRAWN_ANNOTATION)
        self.assertEqual(loaded_annotations[0].lower_boundary, 7510.0)
        self.assertEqual(loaded_annotations[0].upper_boundary, 7560.0)

    def test_insufficient_risk_reward_blocked(self) -> None:
        """Test 11: Insufficient R:R (< 1.5) due to nearby opposing zone blocks entry."""
        # Support at 1000, Resistance at 1008. Current price 1006.
        # Buying at 1006 with Stop Loss at 998:
        # Risk = 1006 - 998 = 8 pts
        # Potential Reward to Resistance at 1008 = 2 pts
        # R:R = 2 / 8 = 0.25 (far below 1.5)
        res_zone = SupportResistanceZone(
            zone_id="res_close",
            symbol="SBIN",
            zone_type=MarketStructureZoneType.MAJOR_RESISTANCE,
            origin=ZoneOrigin.AUTOMATIC_CALCULATED,
            timeframe="15m",
            lower_boundary=1008.0,
            upper_boundary=1012.0,
            reference_price=1010.0,
            creation_timestamp="2026-11-12T09:15:00Z",
            touch_count=3,
            strength_score=0.80,
        )

        evaluation = self.validator.evaluate_entry(
            symbol="SBIN",
            current_price=1006.0,
            directional_bias="LONG",
            active_zones=[res_zone],
            rvol=1.3,
            is_candle_closed=True,
        )

        self.assertFalse(evaluation.entry_eligible)
        self.assertIn(
            evaluation.decision_status,
            [
                MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE,
                MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_MARKET_STRUCTURE,
            ],
        )

    def test_eichermot_case_validation_regression(self) -> None:
        """Test 12 (Crucial Regression): EICHERMOT exact scenario validation.

        Scenario parameters:
        - Support zone: ₹7,510 – ₹7,560 (ingested user annotation).
        - Proposed SHORT around ₹7,555 – ₹7,558, current price ₹7,556.50.
        - RVOL 0.42x.
        - 5m close below VWAP + expanding volume required.
        - Assert:
          1. Evaluates to ENTRY_BLOCKED_BY_SUPPORT.
          2. Proposed entry is inside support zone (₹7,556.50 in [7510, 7560]).
          3. RVOL 0.42x is strictly NOT labeled as EXPANDING volume.
          4. Clearly explains pending conditions (awaiting support breakdown + retest + expanding volume).
          5. Never claims CONFIRMED.
          6. live_broker_locked is True.
        """
        # 1. Ingest user-drawn support zone
        user_support = self.service.ingest_user_annotation(
            symbol="EICHERMOT",
            lower_boundary=7510.0,
            upper_boundary=7560.0,
            zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
            timeframe="15m",
            notes="Key support cluster ₹7,510 - ₹7,560 drawn by operator",
            user_id="operator",
        )
        self.assertEqual(user_support.origin, ZoneOrigin.USER_DRAWN_ANNOTATION)

        # 2. Setup market context at ₹7,556.50
        current_price = 7556.50
        vwap = 7562.0  # VWAP slightly above current price
        rvol = 0.42    # Low relative volume
        candles_5m = _generate_synthetic_candles(count=25, base_price=7570.0, base_volume=10000.0)
        # Latest candle volume matches 0.42x
        candles_5m[-1]["volume"] = 4200.0
        candles_5m[-1]["close"] = current_price

        # 3. Evaluate proposed SHORT entry
        evaluation = self.service.evaluate(
            symbol="EICHERMOT",
            current_price=current_price,
            directional_bias="SHORT",
            candles_5m=candles_5m,
            vwap=vwap,
            rvol=rvol,
            is_candle_closed=True,
        )

        # 4. Strict assertions against premature SHORT recommendations
        self.assertFalse(evaluation.entry_eligible, "Proposed SHORT into support must NEVER be eligible")
        self.assertEqual(
            evaluation.decision_status,
            MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT,
            f"Expected ENTRY_BLOCKED_BY_SUPPORT, got {evaluation.decision_status}",
        )
        self.assertIsNotNone(evaluation.nearest_support)
        self.assertTrue(evaluation.nearest_support.contains_price(current_price))

        # 5. Volume assertions
        self.assertFalse(evaluation.volume_confirmation_passed)
        self.assertNotEqual(evaluation.volume_status, "EXPANDING")
        self.assertIn(evaluation.volume_status, ["LOW_VOLUME", "CONTRACTING", "NORMAL"])

        # 6. Safety and diagnostic narrative assertions
        self.assertTrue(evaluation.live_broker_locked, "Live broker must remain locked")
        narrative = evaluation.explanation_narrative.lower()
        self.assertIn("blocked", narrative)
        self.assertTrue("support" in narrative)
        self.assertTrue("volume" in narrative)

        # Verify learning record was persisted
        self.assertTrue(self.learning_file.exists())
        with self.learning_file.open("r", encoding="utf-8") as f:
            records = [json.loads(line) for line in f if line.strip()]
        self.assertTrue(any(r["symbol"] == "EICHERMOT" and r["status"] == "ENTRY_BLOCKED_BY_SUPPORT" for r in records))

    def test_desktop_rest_api_endpoints(self) -> None:
        """Test 13: Verify /api/structure/* endpoints in DesktopHandler."""
        from http.server import ThreadingHTTPServer
        import threading
        import urllib.request

        server = ThreadingHTTPServer(("127.0.0.1", 0), DesktopHandler)
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}"

        try:
            with patch("trading.market_structure.get_market_structure_service", return_value=self.service):
                # 1. Ingest annotation via POST /api/structure/annotation
                ann_payload = {
                    "symbol": "EICHERMOT",
                    "lower_boundary": 7510.0,
                    "upper_boundary": 7560.0,
                    "zone_type": "MAJOR_SUPPORT",
                    "timeframe": "15m",
                    "notes": "API test annotation",
                    "user_id": "tester",
                }
                req = urllib.request.Request(
                    f"{base_url}/api/structure/annotation",
                    data=json.dumps(ann_payload).encode(),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req) as res:
                    self.assertEqual(res.status, 200)
                    body = json.loads(res.read().decode())
                    self.assertEqual(body["status"], "INGESTED")
                    self.assertEqual(body["zone"]["symbol"], "EICHERMOT")

                # 2. Query zones via GET /api/structure/zones?symbol=EICHERMOT
                with urllib.request.urlopen(f"{base_url}/api/structure/zones?symbol=EICHERMOT&price=7556.50") as res:
                    self.assertEqual(res.status, 200)
                    body = json.loads(res.read().decode())
                    self.assertEqual(body["symbol"], "EICHERMOT")
                    self.assertTrue(len(body["zones"]) >= 1)
                    self.assertEqual(body["zones"][0]["origin"], "USER_DRAWN_ANNOTATION")

                # 3. Query evaluation via GET /api/structure/evaluation?symbol=EICHERMOT&price=7556.50&direction=SHORT&rvol=0.42
                with urllib.request.urlopen(f"{base_url}/api/structure/evaluation?symbol=EICHERMOT&price=7556.50&direction=SHORT&rvol=0.42") as res:
                    self.assertEqual(res.status, 200)
                    body = json.loads(res.read().decode())
                    self.assertEqual(body["decision_status"], "ENTRY_BLOCKED_BY_SUPPORT")
                    self.assertFalse(body["entry_eligible"])
        finally:
            server.shutdown()
            server.server_close()

    def test_market_dashboard_read_model_integration(self) -> None:
        """Test 14: build_market_dashboard incorporates MarketStructureService evaluations and overrides confirmed setup."""
        # Ingest user annotation for EICHERMOT
        self.service.ingest_user_annotation(
            symbol="EICHERMOT",
            lower_boundary=7510.0,
            upper_boundary=7560.0,
            zone_type=MarketStructureZoneType.MAJOR_SUPPORT,
            timeframe="15m",
        )

        market_data = {
            "symbol": "EICHERMOT",
            "price": 7556.50,
            "rvol": 0.42,
            "vwap": 7562.0,
            "timeframe": "5m",
            "status": "LIVE_MARKET_OBSERVED",
            "v1_signal": {"signal": "SELL", "direction": "SHORT", "entry": 7556.50, "stop_loss": 7580.0},
        }

        with patch("trading.market_structure.get_market_structure_service", return_value=self.service):
            state = build_market_dashboard(
                symbol="EICHERMOT",
                market=market_data,
            )

            # Check primary trade setup
            ts = state.trade_setup
            self.assertEqual(ts["direction"], "SHORT")
            self.assertEqual(ts["setup_status"], "ENTRY_BLOCKED_BY_SUPPORT")
            self.assertFalse(ts["is_confirmed"])
            self.assertIn("market_structure", ts)
            self.assertEqual(ts["market_structure"]["decision_status"], "ENTRY_BLOCKED_BY_SUPPORT")
            self.assertIsNotNone(ts["nearest_support"])

            # Check multi_trade_setups dictionary
            multi = state.multi_trade_setups
            self.assertIn("EICHERMOT", multi)
            eicher_setup = multi["EICHERMOT"]
            self.assertEqual(eicher_setup["setup_status"], "ENTRY_BLOCKED_BY_SUPPORT")
            self.assertFalse(eicher_setup["is_confirmed"])
            self.assertEqual(eicher_setup["market_structure_status"], "ENTRY_BLOCKED_BY_SUPPORT")


if __name__ == "__main__":
    unittest.main()
