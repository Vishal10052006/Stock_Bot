"""Comprehensive test suite for the Trade Setup Outcome Detection Engine.

Validates:
1. Recommendation registration with immutable levels and SHA-256 fingerprint.
2. LONG & SHORT Target 1, Target 2, Target 3 crossings without premature tracking termination.
3. LONG & SHORT Stop-loss breach detection preserving actual observed trigger price.
4. Gap-through-stop price detection.
5. Stale-feed protection (> 300s data age or is_stale=True).
6. Out-of-order monotonic exchange timestamp rejection.
7. Duplicate event prevention (Idempotency across restarts).
8. Ambiguous OHLC candle detection (both SL and Target reached in same candle).
9. Application restart & historical candle reconciliation.
10. Automatic failure investigation generation on SL breach with point-in-time public news.
11. Strict separation of recommendation state vs actual user trade execution.
12. REST API endpoints in DesktopHandler (/api/trading/outcome/*).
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
from trading.outcome.contracts import (
    OutcomeEventRecord,
    OutcomeEventType,
    RecommendationOutcomeStatus,
    RegisteredRecommendation,
)
from trading.outcome.engine import TradeSetupOutcomeEngine
from trading.outcome.investigation import RecommendationFailureInvestigator
from trading.outcome.registry import RecommendationOutcomeRegistry


class TestTradeSetupOutcomeDetectionEngine(unittest.TestCase):
    """Test suite verifying all invariants of the Trade Setup Outcome Detection Engine."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage_path = Path(self.temp_dir.name)
        self.registry = RecommendationOutcomeRegistry(storage_dir=self.storage_path)
        self.investigator = RecommendationFailureInvestigator()
        self.engine = TradeSetupOutcomeEngine(
            registry=self.registry,
            investigator=self.investigator,
            storage_dir=self.storage_path,
            max_feed_stale_seconds=300.0,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _create_sample_rec(
        self,
        decision_id: str = "DEC-TEST-001",
        symbol: str = "HDFCBANK",
        direction: str = "LONG",
        entry: float = 810.0,
        sl: float | None = None,
        t1: float | None = None,
        t2: float | None = None,
        t3: float | None = None,
    ) -> RegisteredRecommendation:
        if direction == "LONG":
            sl_val = sl if sl is not None else entry - 5.0
            t1_val = t1 if t1 is not None else entry + 5.0
            t2_val = t2 if t2 is not None else entry + 10.0
            t3_val = t3 if t3 is not None else entry + 15.0
        else:
            sl_val = sl if sl is not None else entry + 5.0
            t1_val = t1 if t1 is not None else entry - 5.0
            t2_val = t2 if t2 is not None else entry - 10.0
            t3_val = t3 if t3 is not None else entry - 15.0

        return RegisteredRecommendation(
            decision_id=decision_id,
            symbol=symbol,
            direction=direction,
            generated_at=datetime.now(timezone.utc).isoformat(),
            entry_zone=f"{entry:.2f} - {entry + 1.0:.2f}",
            entry_reference=entry,
            stop_loss=sl_val,
            target_1=t1_val,
            target_2=t2_val,
            target_3=t3_val,
            validity_window="Intraday (until 15:15 IST)",
            strategy_version="v2.5-breakout",
            prediction_reference="PRED-001",
            risk_reference="RISK-001",
        )

    def test_01_recommendation_registration_and_immutability(self) -> None:
        """Verify registration saves immutable levels and SHA-256 fingerprint."""
        rec = self._create_sample_rec()
        self.assertTrue(rec.live_broker_locked)
        self.assertTrue(len(rec.original_decision_fingerprint) == 64)

        registered = self.registry.register(rec)
        self.assertEqual(registered.decision_id, rec.decision_id)
        self.assertEqual(registered.stop_loss, 805.0)

        # Confirm retrieval from disk
        saved = self.registry.get(rec.decision_id)
        self.assertIsNotNone(saved)
        assert saved is not None
        self.assertEqual(saved.symbol, "HDFCBANK")
        self.assertEqual(saved.original_decision_fingerprint, rec.original_decision_fingerprint)

        # Invariant: live_broker_locked cannot be False
        with self.assertRaises(ValueError):
            RegisteredRecommendation(
                decision_id="DEC-FAIL",
                symbol="HDFCBANK",
                direction="LONG",
                generated_at=datetime.now(timezone.utc).isoformat(),
                entry_zone="810-811",
                entry_reference=810.0,
                stop_loss=805.0,
                target_1=815.0,
                target_2=820.0,
                target_3=825.0,
                validity_window="Intraday",
                strategy_version="v1",
                prediction_reference="P1",
                risk_reference="R1",
                live_broker_locked=False,
            )

    def test_02_long_target_crossings_without_premature_termination(self) -> None:
        """Verify sequential Target 1, 2, 3 hits for LONG without dropping active tracking."""
        rec = self._create_sample_rec(entry=810.0, sl=805.0, t1=815.0, t2=820.0, t3=825.0)
        self.registry.register(rec)

        now = datetime.now(timezone.utc)
        ts1 = now.isoformat()
        ts2 = (now + timedelta(seconds=10)).isoformat()
        ts3 = (now + timedelta(seconds=20)).isoformat()

        # Tick 1: Cross Target 1 (816.0 >= 815.0)
        ev1 = self.engine.process_tick("HDFCBANK", 816.0, ts1)
        self.assertEqual(len(ev1), 1)
        self.assertEqual(ev1[0].event_type, OutcomeEventType.TARGET_1_REACHED)

        active = self.registry.get(rec.decision_id)
        assert active is not None
        self.assertEqual(active.monitoring_status, RecommendationOutcomeStatus.TARGET_1_HIT)
        self.assertTrue(active.target_1_hit)
        self.assertFalse(active.target_2_hit)

        # Tick 2: Cross Target 2 (821.0 >= 820.0)
        ev2 = self.engine.process_tick("HDFCBANK", 821.0, ts2)
        self.assertEqual(len(ev2), 1)
        self.assertEqual(ev2[0].event_type, OutcomeEventType.TARGET_2_REACHED)

        active2 = self.registry.get(rec.decision_id)
        assert active2 is not None
        self.assertEqual(active2.monitoring_status, RecommendationOutcomeStatus.TARGET_2_HIT)
        self.assertTrue(active2.target_2_hit)
        self.assertFalse(active2.target_3_hit)

        # Tick 3: Cross Target 3 (826.0 >= 825.0)
        ev3 = self.engine.process_tick("HDFCBANK", 826.0, ts3)
        self.assertEqual(len(ev3), 1)
        self.assertEqual(ev3[0].event_type, OutcomeEventType.TARGET_3_REACHED)

        active3 = self.registry.get(rec.decision_id)
        assert active3 is not None
        self.assertEqual(active3.monitoring_status, RecommendationOutcomeStatus.TARGET_3_HIT)
        self.assertTrue(active3.target_3_hit)

    def test_03_short_target_and_stop_loss_breach(self) -> None:
        """Verify SHORT recommendation: target reached on downside, SL breached on upside."""
        rec = self._create_sample_rec(
            decision_id="DEC-SHORT-01",
            symbol="RELIANCE",
            direction="SHORT",
            entry=1340.0,
            sl=1355.0,
            t1=1330.0,
            t2=1320.0,
        )
        self.registry.register(rec)

        now = datetime.now(timezone.utc)
        ts1 = now.isoformat()
        ts2 = (now + timedelta(seconds=15)).isoformat()

        # Downward crossing: T1 reached at 1329.0
        ev1 = self.engine.process_tick("RELIANCE", 1329.0, ts1)
        self.assertEqual(len(ev1), 1)
        self.assertEqual(ev1[0].event_type, OutcomeEventType.TARGET_1_REACHED)

        # Reverse rally breaching SL at 1356.0
        ev2 = self.engine.process_tick("RELIANCE", 1356.0, ts2)
        self.assertEqual(len(ev2), 1)
        self.assertEqual(ev2[0].event_type, OutcomeEventType.SL_BREACHED)
        self.assertEqual(ev2[0].observed_market_price, 1356.0)

        updated = self.registry.get("DEC-SHORT-01")
        assert updated is not None
        self.assertEqual(updated.monitoring_status, RecommendationOutcomeStatus.SL_BREACHED)
        self.assertTrue(updated.sl_breached)
        self.assertIsNotNone(updated.failure_report)

    def test_04_gap_through_stop_loss_detection(self) -> None:
        """Verify gap-through stop detection preserves actual gap price and gap points."""
        rec = self._create_sample_rec(
            decision_id="DEC-GAP-01",
            symbol="INFY",
            direction="LONG",
            entry=1500.0,
            sl=1485.0,
            t1=1520.0,
        )
        self.registry.register(rec)

        # Market gaps directly down to 1475.0 (10 points through SL of 1485.0)
        now = datetime.now(timezone.utc)
        evs = self.engine.process_tick("INFY", 1475.0, now.isoformat())
        self.assertEqual(len(evs), 1)
        ev = evs[0]
        self.assertEqual(ev.event_type, OutcomeEventType.SL_BREACHED)
        self.assertEqual(ev.observed_market_price, 1475.0)
        self.assertEqual(ev.original_trigger_level, 1485.0)
        self.assertEqual(ev.metadata.get("gap_pts"), 10.0)

    def test_05_stale_feed_protection(self) -> None:
        """Verify ticks with data age > 300s or is_stale=True are cleanly dropped."""
        rec = self._create_sample_rec(decision_id="DEC-STALE-01", symbol="TCS", sl=3500.0)
        self.registry.register(rec)

        now = datetime.now(timezone.utc)

        # Case A: is_stale=True flag set
        evs_flagged = self.engine.process_tick("TCS", 3400.0, now.isoformat(), is_stale=True)
        self.assertEqual(len(evs_flagged), 0)

        # Case B: data age is 400 seconds old
        old_ts = (now - timedelta(seconds=400)).isoformat()
        evs_old = self.engine.process_tick("TCS", 3400.0, old_ts)
        self.assertEqual(len(evs_old), 0)

        # Status remains untouched (ACTIVE)
        active = self.registry.get("DEC-STALE-01")
        assert active is not None
        self.assertEqual(active.monitoring_status, RecommendationOutcomeStatus.ACTIVE)

    def test_06_out_of_order_exchange_timestamp_rejection(self) -> None:
        """Verify events arriving with an older exchange timestamp than last processed are rejected."""
        rec = self._create_sample_rec(decision_id="DEC-ORD-01", symbol="SBIN", entry=600.0, sl=590.0, t1=615.0)
        self.registry.register(rec)

        t_now = datetime.now(timezone.utc)
        ts_fresh = t_now.isoformat()
        ts_old = (t_now - timedelta(seconds=60)).isoformat()

        # Step 1: Process fresh tick
        self.engine.process_tick("SBIN", 605.0, ts_fresh)

        # Step 2: Try to process out-of-order older tick that would hit T1
        evs_late = self.engine.process_tick("SBIN", 620.0, ts_old)
        self.assertEqual(len(evs_late), 0)

        # Rec should still be ACTIVE, not TARGET_1_HIT
        current = self.registry.get("DEC-ORD-01")
        assert current is not None
        self.assertEqual(current.monitoring_status, RecommendationOutcomeStatus.ACTIVE)

    def test_07_duplicate_event_prevention_and_idempotency(self) -> None:
        """Verify identical ticks do not duplicate events, even across engine reboots."""
        rec = self._create_sample_rec(
            decision_id="DEC-IDEM-01",
            symbol="ICICIBANK",
            entry=1110.0,
            sl=1100.0,
            t1=1130.0,
            t2=1140.0,
            t3=1150.0,
        )
        self.registry.register(rec)

        now = datetime.now(timezone.utc)
        ts1 = now.isoformat()
        ts2 = (now + timedelta(seconds=2)).isoformat()

        # Hit T1
        evs1 = self.engine.process_tick("ICICIBANK", 1135.0, ts1)
        self.assertEqual(len(evs1), 1)

        # Send same price again
        evs2 = self.engine.process_tick("ICICIBANK", 1136.0, ts2)
        # Should not re-emit TARGET_1_REACHED
        self.assertEqual(len(evs2), 0)

        # Simulate Application Restart: Create new engine on same storage directory
        rebooted_engine = TradeSetupOutcomeEngine(
            storage_dir=self.storage_path,
        )
        ts3 = (now + timedelta(seconds=5)).isoformat()
        evs3 = rebooted_engine.process_tick("ICICIBANK", 1137.0, ts3)
        self.assertEqual(len(evs3), 0, "Duplicate event emitted after application reboot")

    def test_08_ambiguous_ohlc_candle_detection(self) -> None:
        """Verify candle touching both SL and Target triggers AMBIGUOUS_BAR flag without guessing path."""
        rec = self._create_sample_rec(
            decision_id="DEC-AMBIG-01",
            symbol="LT",
            direction="LONG",
            entry=3400.0,
            sl=3380.0,
            t1=3420.0,
        )
        self.registry.register(rec)

        now = datetime.now(timezone.utc)
        # Candle low=3370 (breaks SL 3380) AND high=3430 (reaches T1 3420)
        candle = {
            "symbol": "LT",
            "open": 3400.0,
            "high": 3430.0,
            "low": 3370.0,
            "close": 3390.0,
            "volume": 50000,
            "timestamp": now.isoformat(),
        }
        evs = self.engine.process_candle("LT", candle)
        self.assertTrue(len(evs) >= 1)
        event_types = [e.event_type for e in evs]
        self.assertIn(OutcomeEventType.AMBIGUOUS_BAR, event_types)

        updated = self.registry.get("DEC-AMBIG-01")
        assert updated is not None
        self.assertTrue(updated.ambiguous_flag)

    def test_09_historical_candle_reconciliation(self) -> None:
        """Verify missed candles are reconciled chronologically upon restart."""
        rec = self._create_sample_rec(
            decision_id="DEC-RECON-01",
            symbol="AXISBANK",
            direction="LONG",
            entry=1100.0,
            sl=1080.0,
            t1=1120.0,
        )
        self.registry.register(rec)

        now = datetime.now(timezone.utc)
        missed_candles = [
            {"symbol": "AXISBANK", "open": 1100.0, "high": 1105.0, "low": 1098.0, "close": 1102.0, "volume": 1000, "timestamp": (now - timedelta(minutes=15)).isoformat()},
            {"symbol": "AXISBANK", "open": 1102.0, "high": 1125.0, "low": 1101.0, "close": 1122.0, "volume": 2000, "timestamp": (now - timedelta(minutes=10)).isoformat()},
            {"symbol": "AXISBANK", "open": 1122.0, "high": 1128.0, "low": 1115.0, "close": 1126.0, "volume": 1500, "timestamp": (now - timedelta(minutes=5)).isoformat()},
        ]

        evs = self.engine.reconcile_historical_candles("AXISBANK", missed_candles)
        self.assertTrue(len(evs) >= 1)
        self.assertEqual(evs[0].event_type, OutcomeEventType.TARGET_1_REACHED)

        updated = self.registry.get("DEC-RECON-01")
        assert updated is not None
        self.assertTrue(updated.target_1_hit)

    def test_10_automatic_failure_investigation_on_sl_breach(self) -> None:
        """Verify automatic root-cause investigation is triggered on SL breach with point-in-time public news."""
        rec = self._create_sample_rec(
            decision_id="DEC-FAIL-INV-01",
            symbol="BHARTIARTL",
            direction="LONG",
            entry=1600.0,
            sl=1580.0,
            t1=1630.0,
        )
        self.registry.register(rec)

        now = datetime.now(timezone.utc)
        # Breach SL
        evs = self.engine.process_tick(
            "BHARTIARTL",
            1578.0,
            now.isoformat(),
            market_context={"market_regime": "BEARISH_TREND", "nifty_change_pct": -1.25, "sector_change_pct": -1.80},
        )
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0].event_type, OutcomeEventType.SL_BREACHED)

        updated = self.registry.get("DEC-FAIL-INV-01")
        assert updated is not None
        self.assertEqual(updated.monitoring_status, RecommendationOutcomeStatus.SL_BREACHED)
        self.assertIsNotNone(updated.failure_report)

        report = updated.failure_report
        assert report is not None
        self.assertEqual(report.get("is_realized_financial_loss"), False)
        self.assertEqual(report.get("live_broker_locked"), True)
        self.assertEqual(report.get("symbol"), "BHARTIARTL")
        self.assertEqual(report.get("observed_breach_price"), 1578.0)
        self.assertIn("news_intelligence", report)
        self.assertIn("audit_hash", report)

    def test_11_market_dashboard_view_model_integration(self) -> None:
        """Verify build_market_dashboard incorporates outcome recommendations and metrics."""
        # Register a recommendation in the default engine
        dash = build_market_dashboard(market={"symbol": "HDFCBANK", "price": 812.85})
        self.assertTrue(hasattr(dash, "outcome_recommendations"))
        self.assertTrue(hasattr(dash, "outcome_metrics"))
        self.assertTrue(dash.outcome_metrics.get("live_broker_locked"))
        self.assertTrue(dash.outcome_metrics.get("is_unexecuted_loss_separation_verified"))

    def test_12_separation_of_recommendation_and_actual_trade_state(self) -> None:
        """Verify recommendation breach never registers as a financial loss or executed broker order."""
        rec = self._create_sample_rec(
            decision_id="DEC-SEP-01",
            symbol="KOTAKBANK",
            entry=1800.0,
            sl=1750.0,
            t1=1850.0,
            t2=1900.0,
            t3=1950.0,
        )
        self.registry.register(rec)

        # Breach SL
        now = datetime.now(timezone.utc)
        self.engine.process_tick("KOTAKBANK", 1740.0, now.isoformat())

        rec_updated = self.registry.get("DEC-SEP-01")
        assert rec_updated is not None
        self.assertEqual(rec_updated.monitoring_status, RecommendationOutcomeStatus.SL_BREACHED)

        # Verify summary reports zero financial loss
        summary = self.engine.get_summary()
        self.assertEqual(summary.get("stop_loss_breached_count"), 1)
        self.assertEqual(summary.get("is_unexecuted_loss_separation_verified"), True)
        self.assertEqual(summary.get("live_broker_locked"), True)

    def test_13_desktop_rest_api_outcome_endpoints(self) -> None:
        """Verify REST API endpoints (/api/trading/outcome/*) in desktop server."""
        from desktop.application import UnifiedDesktopApplication
        from desktop.server import create_desktop_server
        import urllib.request
        import threading

        snap_path = self.storage_path / "runtime_snapshot.json"
        snap_path.write_text(json.dumps({"views": {}}), encoding="utf-8")

        app = UnifiedDesktopApplication()
        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            desktop_app=app,
            snapshot_path=snap_path,
        )
        port = server.server_port
        base_url = f"http://127.0.0.1:{port}"

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        try:
            # 1. GET /api/trading/outcome/summary
            with urllib.request.urlopen(f"{base_url}/api/trading/outcome/summary") as res:
                self.assertEqual(res.status, 200)
                data = json.loads(res.read().decode())
                self.assertIn("live_broker_locked", data)
                self.assertTrue(data.get("live_broker_locked"))
                self.assertTrue(data.get("is_unexecuted_loss_separation_verified"))

            # 2. POST /api/trading/outcome/register
            reg_payload = {
                "symbol": "SBIN",
                "direction": "LONG",
                "entry": 800.0,
                "stop_loss": 790.0,
                "target_1": 810.0,
                "target_2": 820.0,
            }
            req = urllib.request.Request(
                f"{base_url}/api/trading/outcome/register",
                data=json.dumps(reg_payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as res:
                self.assertEqual(res.status, 200)
                reg_data = json.loads(res.read().decode())
                self.assertEqual(reg_data.get("status"), "REGISTERED")
                dec_id = reg_data["recommendation"]["decision_id"]
                self.assertEqual(reg_data["recommendation"]["symbol"], "SBIN")

            # 3. GET /api/trading/outcome/recommendations
            with urllib.request.urlopen(f"{base_url}/api/trading/outcome/recommendations?symbol=SBIN") as res:
                self.assertEqual(res.status, 200)
                recs_data = json.loads(res.read().decode())
                self.assertTrue(any(r["decision_id"] == dec_id for r in recs_data.get("recommendations", [])))

            # 4. POST /api/trading/outcome/tick
            tick_payload = {
                "symbol": "SBIN",
                "price": 812.0,
                "exchange_timestamp": datetime.now(timezone.utc).isoformat(),
            }
            tick_req = urllib.request.Request(
                f"{base_url}/api/trading/outcome/tick",
                data=json.dumps(tick_payload).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(tick_req) as res:
                self.assertEqual(res.status, 200)
                tick_res = json.loads(res.read().decode())
                self.assertTrue(tick_res.get("count", 0) >= 1)

            # 5. GET /api/trading/outcome/events
            with urllib.request.urlopen(f"{base_url}/api/trading/outcome/events?symbol=SBIN") as res:
                self.assertEqual(res.status, 200)
                events_data = json.loads(res.read().decode())
                self.assertTrue(len(events_data.get("events", [])) >= 1)

        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
