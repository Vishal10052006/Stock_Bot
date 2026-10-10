"""Tests for MaahiVoice speech interface."""

from __future__ import annotations

import unittest

from maahi.voice import MaahiVoice


class TestMaahiVoice(unittest.TestCase):
    def test_format_signal_announcement(self) -> None:
        voice = MaahiVoice()
        signal = {
            "signal": "BUY",
            "symbol": "ITC",
            "entry": 262.07,
            "target": 265.90,
            "stop_loss": 260.50,
            "risk_reward": 2.44,
        }
        text = voice.format_signal_announcement(signal)
        self.assertIn("Maahi here", text)
        self.assertIn("BUY", text)
        self.assertIn("ITC", text)
        self.assertIn("₹262.07", text)
        self.assertIn("₹265.90", text)

    def test_format_wait_announcement(self) -> None:
        voice = MaahiVoice()
        signal = {"signal": "WAIT", "symbol": "RELIANCE"}
        text = voice.format_signal_announcement(signal)
        self.assertIn("WAIT mode", text)

    def test_signal_deduplication(self) -> None:
        voice = MaahiVoice()
        self.assertTrue(voice.should_announce_signal("SIG-123"))
        self.assertFalse(voice.should_announce_signal("SIG-123"))
        self.assertTrue(voice.should_announce_signal("SIG-456"))

    def test_create_alert(self) -> None:
        voice = MaahiVoice()
        alert = voice.create_alert("Test alert message")
        self.assertEqual(alert.message, "Test alert message")
        self.assertEqual(alert.category, "SIGNAL")
        self.assertEqual(alert.priority, "NORMAL")

