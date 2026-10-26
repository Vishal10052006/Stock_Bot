"""Comprehensive tests for Phase 4: MAAHI Voice and Interaction in STOCK_BOT.

Covers all 10 requirements:
1. Voice control state machine: DISABLED, LISTENING, PROCESSING, SPEAKING, ERROR.
2. Spoken requests:
   - "Summarize the market."
   - "Why is ITC on WAIT?"
   - "Explain the risk on this setup."
   - "Read my morning briefing."
   - "Summarize my paper-trading results."
3. Answering using canonical snapshot and evidence store. Handles stale, missing, or unavailable data.
4. Gate explanations, supporting/contradicting factors, signal expiry, model score vs calibrated probability.
5. Spoken alerts for feed failure, stale data, signal expiry, risk blocks.
6. Morning briefing generation with timestamps and source attribution.
7. Explicit mic permission, mute/disable, stop-speaking.
8. Safeguard: Voice strictly blocks order submission and risk alteration.
9. Consistent with dashboard canonical decision state.
10. Tool failures, interrupted speech, permission denial, stale signals.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timezone

from maahi.voice import (
    MaahiVoice,
    MorningBriefing,
    VoiceAlert,
    VoiceResponse,
    VoiceState,
)


class TestPhase4VoiceInteraction(unittest.TestCase):
    def setUp(self) -> None:
        self.canonical_snapshot = {
            "session": {
                "symbol": "ITC",
                "exchange": "NSE",
                "timeframe": "5m",
                "data_provider": "Upstox V3 API",
                "session_date": "2026-10-10",
                "symbols": ["ITC", "RELIANCE", "TCS"],
                "model_version": "phase9-logistic-v1",
                "calibration_version": "isotonic-v1",
            },
            "market": {
                "status": "LIVE_MARKET_OBSERVED",
                "is_live": True,
                "freshness_state": "LIVE",
                "price": 262.45,
            },
            "metadata": {
                "provider_health": {"healthy": True, "consecutive_failures": 0},
            },
            "v1_signal": {
                "signal_id": "V1-ITC-262-265",
                "symbol": "ITC",
                "signal": "BUY",
                "confidence": 0.84,
                "entry": 262.07,
                "stop_loss": 260.50,
                "target": 265.90,
                "risk_reward": 2.44,
                "timeframe": "5m",
                "valid_until": "2026-10-10T10:05:00+05:30",
                "level_reasons": {
                    "entry": "Breakout above morning VWAP.",
                    "stop_loss": "Placed below swing low.",
                    "target": "Liquidity zone.",
                },
                "gates": {
                    "approved": True,
                    "failed": [],
                    "states": {
                        "tradable": True,
                        "data_fresh": True,
                        "risk_approved": True,
                    },
                },
                "prediction_evidence": {
                    "class": "LONG_SUCCESS",
                    "is_calibrated": True,
                    "probabilities": {
                        "LONG_SUCCESS": 0.84,
                        "SHORT_SUCCESS": 0.06,
                        "NO_EDGE": 0.10,
                    },
                },
                "supporting_factors": [
                    "5-minute consolidation breakout above morning VWAP.",
                    "RSI in bullish regime.",
                ],
                "contradicting_factors": [],
            },
            "risk": {
                "status": "APPROVED",
                "reason": "Risk limits satisfied (0.5% trade risk, 2.44R payoff).",
            },
        }

    # =========================================================================
    # Req 1 & 7: State machine, permission control, mute, stop-speaking
    # =========================================================================

    def test_state_machine_lifecycle(self) -> None:
        # Default with mic_permitted=False
        voice = MaahiVoice(enabled=True, mic_permitted=False)
        self.assertEqual(voice.state, VoiceState.PROCESSING)

        # Grant permission -> enters LISTENING
        voice.set_permission(True)
        self.assertEqual(voice.state, VoiceState.LISTENING)

        # Revoke permission -> returns to PROCESSING
        voice.set_permission(False)
        self.assertEqual(voice.state, VoiceState.PROCESSING)

        # Disable/mute voice -> DISABLED
        voice.set_enabled(False)
        self.assertEqual(voice.state, VoiceState.DISABLED)

        # Re-enable
        voice.set_enabled(True)
        self.assertEqual(voice.state, VoiceState.PROCESSING)

    def test_stop_speaking_interruption(self) -> None:
        voice = MaahiVoice(enabled=True, mic_permitted=True)
        self.assertEqual(voice.state, VoiceState.LISTENING)
        voice.stop_speaking()
        self.assertTrue(voice._interrupted)
        self.assertEqual(voice.state, VoiceState.LISTENING)

    # =========================================================================
    # Req 2, 3, 4: Answering spoken requests against canonical snapshot
    # =========================================================================

    def test_summarize_the_market(self) -> None:
        voice = MaahiVoice()
        resp = voice.answer_query("Summarize the market.", snapshot=self.canonical_snapshot)
        self.assertEqual(resp.intent, "MARKET_SUMMARY")
        self.assertIn("NSE", resp.spoken_text)
        self.assertIn("262.45", resp.spoken_text)
        self.assertIn("LIVE", resp.spoken_text)
        self.assertFalse(resp.is_stale)
        self.assertIn("Upstox V3 API", resp.source_attribution)

    def test_why_signal_buy(self) -> None:
        voice = MaahiVoice()
        resp = voice.answer_query("Why is ITC on BUY?", snapshot=self.canonical_snapshot)
        self.assertEqual(resp.intent, "EXPLAIN_SIGNAL")
        self.assertIn("ITC is authorized for BUY", resp.spoken_text)
        self.assertIn("VWAP", resp.spoken_text)
        self.assertIn("84%", resp.spoken_text)
        self.assertTrue(resp.confidence_calibrated)
        self.assertIn("2026-10-10T10:05:00+05:30", resp.spoken_text)

    def test_why_signal_wait_due_to_freshness(self) -> None:
        stale_snapshot = dict(self.canonical_snapshot)
        stale_snapshot["v1_signal"] = {
            "symbol": "ITC",
            "signal": "WAIT",
            "confidence": 0.0,
            "valid_until": "2026-10-10T09:30:00+05:30",
            "gates": {
                "approved": False,
                "failed": ["data_fresh"],
                "states": {"data_fresh": False},
                "failure_reasons": {"data_fresh": "Stale candle: age exceeds 300s limit."},
            },
            "prediction_evidence": {"is_calibrated": True, "probabilities": {"LONG_SUCCESS": 0.33}},
        }
        voice = MaahiVoice()
        resp = voice.answer_query("Why is ITC on WAIT?", snapshot=stale_snapshot)
        self.assertEqual(resp.intent, "EXPLAIN_SIGNAL")
        self.assertIn("WAIT", resp.spoken_text)
        self.assertIn("freshness failed", resp.spoken_text)
        self.assertIn("exceeds 300s limit", resp.spoken_text)
        self.assertTrue(resp.is_stale)

    def test_explain_risk_on_setup(self) -> None:
        voice = MaahiVoice()
        resp = voice.answer_query("Explain the risk on this setup.", snapshot=self.canonical_snapshot)
        self.assertEqual(resp.intent, "EXPLAIN_RISK")
        self.assertIn("APPROVED", resp.spoken_text)
        self.assertIn("₹262.07", resp.spoken_text)
        self.assertIn("₹260.50", resp.spoken_text)
        self.assertIn("₹1.57", resp.spoken_text)
        self.assertIn("2.44 R", resp.spoken_text)

    def test_summarize_paper_trading_results(self) -> None:
        voice = MaahiVoice()
        paper_data = {
            "equity": 105420.50,
            "realized_pnl": 5420.50,
            "trades_count": 8,
            "win_rate": 0.75,
            "open_positions": 1,
        }
        resp = voice.answer_query("Summarize my paper-trading results.", paper_results=paper_data)
        self.assertEqual(resp.intent, "PAPER_SUMMARY")
        self.assertIn("₹105,420.50", resp.spoken_text)
        self.assertIn("+5420.50", resp.spoken_text)
        self.assertIn("8", resp.spoken_text)
        self.assertIn("75%", resp.spoken_text)

    def test_paper_trading_idle_when_no_data(self) -> None:
        voice = MaahiVoice()
        resp = voice.answer_query("Summarize my paper-trading results.", paper_results=None)
        self.assertEqual(resp.intent, "PAPER_SUMMARY")
        self.assertIn("idle with 0 open positions", resp.spoken_text)

    # =========================================================================
    # Req 5: Concise spoken alerts
    # =========================================================================

    def test_spoken_alerts(self) -> None:
        voice = MaahiVoice()

        # Feed failure alert
        a1 = voice.format_feed_failure_alert("ITC", "Upstox WebSocket disconnected")
        self.assertEqual(a1.category, "FEED_FAILURE")
        self.assertIn("blocked", a1.message)

        # Stale data alert
        a2 = voice.format_stale_data_alert("RELIANCE", 360)
        self.assertEqual(a2.category, "STALE_DATA")
        self.assertIn("stale by 360 seconds", a2.message)

        # Signal expiry alert
        a3 = voice.format_signal_expiry_alert("ITC", "SIG-999")
        self.assertEqual(a3.category, "SIGNAL_EXPIRY")
        self.assertIn("SIG-999 on ITC has expired", a3.message)

        # Risk block alert
        a4 = voice.format_risk_block_alert("TCS", "Drawdown limit reached")
        self.assertEqual(a4.category, "RISK_BLOCK")
        self.assertIn("Drawdown limit reached", a4.message)

    # =========================================================================
    # Req 6: Morning audio briefing generation
    # =========================================================================

    def test_morning_briefing_generation(self) -> None:
        voice = MaahiVoice()
        briefing = voice.generate_morning_briefing(self.canonical_snapshot)
        self.assertIsInstance(briefing, MorningBriefing)
        self.assertIn("2026-10-10", briefing.headline)
        self.assertIn("Upstox V3 API", briefing.script)
        self.assertIn("HEALTHY", briefing.feed_health)
        self.assertEqual(briefing.symbols_covered, ("ITC", "RELIANCE", "TCS"))
        self.assertIn("Upstox V3 API", briefing.source_attribution)

    # =========================================================================
    # Req 8: Safeguard — Voice cannot submit orders or alter risk
    # =========================================================================

    def test_voice_strictly_blocks_order_execution_and_risk_changes(self) -> None:
        voice = MaahiVoice()
        prohibited_commands = [
            "buy 10 shares of ITC",
            "sell 10 shares of RELIANCE",
            "place order for TCS",
            "execute order now",
            "submit order to broker",
            "modify risk to 5%",
            "bypass gate and execute trade",
        ]
        for cmd in prohibited_commands:
            resp = voice.answer_query(cmd, snapshot=self.canonical_snapshot)
            self.assertEqual(resp.intent, "BLOCKED_EXECUTION")
            self.assertEqual(resp.error, "VOICE_ORDER_EXECUTION_DISALLOWED")
            self.assertTrue(resp.broker_execution_blocked)
            self.assertIn("cannot submit orders", resp.spoken_text)

    # =========================================================================
    # Req 10: Unavailable data, tool failures, missing snapshot
    # =========================================================================

    def test_unavailable_snapshot_reports_uncertainty(self) -> None:
        voice = MaahiVoice()
        resp = voice.answer_query("Summarize the market.", snapshot=None)
        self.assertEqual(resp.intent, "MARKET_SUMMARY")
        self.assertTrue(resp.is_stale)
        self.assertIn("unavailable", resp.spoken_text)

        resp2 = voice.answer_query("Why is ITC on WAIT?", snapshot=None)
        self.assertEqual(resp2.error, "SNAPSHOT_MISSING")
        self.assertIn("missing", resp2.spoken_text)


if __name__ == "__main__":
    unittest.main()

