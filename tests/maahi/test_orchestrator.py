"""Tests for M20.1 MaahiOrchestrator."""

from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from maahi.orchestrator import MaahiOrchestrator


class TestMaahiOrchestrator(unittest.TestCase):
    def test_preflight_check(self) -> None:
        orchestrator = MaahiOrchestrator()
        result = orchestrator.preflight_check()
        self.assertIn("status", result)
        self.assertIn("checks", result)
        self.assertIn("live_broker_locked", result["checks"])
        self.assertTrue(result["checks"]["live_broker_locked"])

    def test_health_report(self) -> None:
        orchestrator = MaahiOrchestrator()
        report = orchestrator.health_report()
        self.assertEqual(report["runtime"], "MAAHI_JARVIS_RUNTIME")
        self.assertEqual(report["version"], "M20.1-v1")
        self.assertEqual(report["broker_orders"], 0)
        self.assertTrue(report["live_broker_lock"])
        self.assertTrue(len(report["components"]) >= 3)

    @patch("subprocess.Popen")
    def test_start_and_stop(self, mock_popen) -> None:
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        orchestrator = MaahiOrchestrator()
        report = orchestrator.start()
        self.assertTrue(report["healthy"])
        self.assertEqual(report["status"], "OPERATIONAL")

        orchestrator.stop()
        self.assertFalse(orchestrator._running)
        mock_proc.terminate.assert_called()

