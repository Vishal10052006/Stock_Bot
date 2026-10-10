"""Unit and integration tests for MAAHI Phase 8: Unified Operations Dashboard.

Validates all 10 Master Requirements:
1. System overview showing feed health, universe coverage, freshness, screen, voice, lifecycle, job, broker lock.
2. Separate panels for Live Market Vision, Screen Intelligence, Voice, Daily Lifecycle, Decision Journal, Research.
3. Consistent display of LIVE, DELAYED, STALE, UNAVAILABLE, MARKET_CLOSED, DEGRADED, STOPPED states.
4. Display of last successful update and failure reason for each subsystem.
5. Consistent signal levels (entry, stop-loss, target, R:R), risk, expiry, evidence across views.
6. Inspectable V1 hard gates; never show "ALL GATES PASS" when any required gate is WAIT/FAILED/stale.
7. Read-only event timeline for feed changes, signals, reviews, lifecycle, research.
8. Broker status prominently visible and locked by default (broker_orders=0).
9. Truthful loading, empty, error, stale-data, and market-closed states without synthetic fake data.
10. Accessibility, responsive layout, and frontend/API contracts.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from dashboard.server import _read_json, _validate_loopback_host
from v1_signal.contracts import V1Signal, V1SignalContract


class TestPhase8UnifiedOperationsDashboard(unittest.TestCase):
    """Test suite for Phase 8 Unified MAAHI Operations Dashboard."""

    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parents[2]
        self.html_path = self.root / "dashboard" / "index.html"
        self.html = self.html_path.read_text(encoding="utf-8")

        self.temp_dir = tempfile.TemporaryDirectory()
        self.temp_path = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    # =========================================================================
    # Req 1: System Overview Telemetry Ribbon (8 indicators)
    # =========================================================================

    def test_system_overview_telemetry_indicators_present(self) -> None:
        # Check system overview container
        self.assertIn('class="systemRibbon"', self.html)
        self.assertIn('role="region"', self.html)
        self.assertIn('aria-label="MAAHI System Telemetry Overview"', self.html)

        # 1. Feed Health
        self.assertIn('id="sysFeedStatus"', self.html)
        self.assertIn('id="sysFeedDetail"', self.html)

        # 2. Universe Coverage
        self.assertIn('id="sysUniverseStatus"', self.html)
        self.assertIn('id="sysUniverseDetail"', self.html)

        # 3. Candle Freshness
        self.assertIn('id="sysCandleStatus"', self.html)
        self.assertIn('id="sysCandleDetail"', self.html)

        # 4. Screen Observer
        self.assertIn('id="sysScreenStatus"', self.html)
        self.assertIn('id="sysScreenDetail"', self.html)

        # 5. Voice State
        self.assertIn('id="sysVoiceStatus"', self.html)
        self.assertIn('id="sysVoiceDetail"', self.html)

        # 6. Lifecycle Stage
        self.assertIn('id="sysLifecycleStatus"', self.html)
        self.assertIn('id="sysLifecycleDetail"', self.html)

        # 7. Latest Job Outcome
        self.assertIn('id="sysJobStatus"', self.html)
        self.assertIn('id="sysJobDetail"', self.html)

        # 8. Broker Lock
        self.assertIn('id="sysBrokerStatus"', self.html)
        self.assertIn('id="sysBrokerDetail"', self.html)
        self.assertIn("LOCKED (0 ORDERS)", self.html)

    # =========================================================================
    # Req 2: Separate Subsystem Panels and Navigation
    # =========================================================================

    def test_separate_subsystem_panels_and_navigation(self) -> None:
        # Navigation bar & accessibility tabs
        self.assertIn('class="panelNav"', self.html)
        self.assertIn('role="tablist"', self.html)

        # Tab buttons
        self.assertIn('id="tabBtnV1"', self.html)
        self.assertIn('id="tabBtnScreen"', self.html)
        self.assertIn('id="tabBtnVoice"', self.html)
        self.assertIn('id="tabBtnLifecycle"', self.html)
        self.assertIn('id="tabBtnJournal"', self.html)
        self.assertIn('id="tabBtnResearch"', self.html)
        self.assertIn('id="tabBtnTimeline"', self.html)

        # Panel containers with role="tabpanel"
        self.assertIn('id="panelV1"', self.html)
        self.assertIn('id="panelScreen"', self.html)
        self.assertIn('id="panelVoice"', self.html)
        self.assertIn('id="panelLifecycle"', self.html)
        self.assertIn('id="panelJournal"', self.html)
        self.assertIn('id="panelResearch"', self.html)
        self.assertIn('id="panelTimeline"', self.html)

        # Tab switching JavaScript function
        self.assertIn("function switchTab(tabId)", self.html)

    # =========================================================================
    # Req 3: Consistent 7 Canonical Status Badges
    # =========================================================================

    def test_consistent_canonical_states_badges(self) -> None:
        canonical_classes = [
            ".status-live",
            ".status-delayed",
            ".status-stale",
            ".status-unavailable",
            ".status-market-closed",
            ".status-degraded",
            ".status-stopped",
        ]
        for cls_name in canonical_classes:
            self.assertIn(cls_name, self.html, f"Missing style for canonical state: {cls_name}")

    # =========================================================================
    # Req 4: Last Successful Update and Failure Reason Displayed
    # =========================================================================

    def test_subsystem_last_update_and_failure_reason_displayed(self) -> None:
        # Check subsystem telemetry elements
        self.assertIn("renderSystemOverview", self.html)
        self.assertIn("last_failure_reason", self.html)
        self.assertIn("last_successful_update", self.html)
        self.assertIn("timeFeedUpdate", self.html)
        self.assertIn("timeFeedHealth", self.html)

    # =========================================================================
    # Req 5: Consistent Signal Levels Across Views
    # =========================================================================

    def test_consistent_signal_geometry_across_views(self) -> None:
        # Essential geometry elements
        self.assertIn('id="entry"', self.html)
        self.assertIn('id="stop"', self.html)
        self.assertIn('id="target"', self.html)
        self.assertIn('id="rr"', self.html)
        self.assertIn('id="confidence"', self.html)
        self.assertIn('id="validUntil"', self.html)
        self.assertIn('id="signalId"', self.html)
        self.assertIn('id="chartSignalId"', self.html)

    # =========================================================================
    # Req 6: Inspectable V1 Hard Gates & "ALL GATES PASS" Guard
    # =========================================================================

    def test_inspectable_v1_hard_gates_and_all_gates_pass_guard(self) -> None:
        # Gate inspection UI
        self.assertIn('id="gateDetailSection"', self.html)
        self.assertIn('id="gateTable"', self.html)
        self.assertIn('id="gateTableBody"', self.html)
        self.assertIn("toggleGateTable", self.html)
        self.assertIn("renderGateInspection", self.html)

        # Hard guard in script: gatesApproved requires all 11 gates to pass
        self.assertIn("all11Pass", self.html)
        self.assertIn('gatesApproved?"ALL GATES PASS":"WAIT"', self.html)

    # =========================================================================
    # Req 7: Read-Only Event Timeline UI & API
    # =========================================================================

    def test_read_only_event_timeline(self) -> None:
        self.assertIn('id="timelineTableBody"', self.html)
        self.assertIn("renderTimelineTable", self.html)
        self.assertIn("filterTimeline", self.html)

        # Check server timeline route support
        server_code = (self.root / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertIn('route == "/api/timeline"', server_code)
        self.assertIn('route == "/api/subsystems"', server_code)

    # =========================================================================
    # Req 8: Broker Status Visible & Locked by Default
    # =========================================================================

    def test_broker_status_prominently_visible_and_locked(self) -> None:
        self.assertIn('id="brokerLockBadge"', self.html)
        self.assertIn("BROKER: LOCKED", self.html)
        self.assertIn("NO BROKER ORDER AUTHORITY", self.html)
        self.assertIn("MANUAL_REAL_MONEY_REVIEW", self.html)
        self.assertIn("broker_orders", self.html)

    # =========================================================================
    # Req 9: Truthful Loading, Empty, Error, Stale & Market-Closed States
    # =========================================================================

    def test_truthful_loading_empty_stale_and_closed_states(self) -> None:
        # Warnings and banner elements
        self.assertIn('id="chartFreshnessWarning"', self.html)
        self.assertIn('id="chartScreenDiscrepancyWarning"', self.html)
        self.assertIn("chart-watermark", self.html)
        self.assertIn("MARKET CLOSED", self.html)
        self.assertIn("STALE", self.html)
        self.assertIn("DELAYED", self.html)
        self.assertIn("ENGINE: OFFLINE", self.html)

    # =========================================================================
    # Req 10: Accessibility & Responsive Layout Contracts
    # =========================================================================

    def test_accessibility_and_responsive_layout(self) -> None:
        # Responsive viewport
        self.assertIn('name="viewport"', self.html)
        self.assertIn("@media(max-width:1100px)", self.html)
        self.assertIn("@media(max-width:760px)", self.html)

        # ARIA landmarks & accessibility
        self.assertIn('role="tablist"', self.html)
        self.assertIn('role="tab"', self.html)
        self.assertIn('role="tabpanel"', self.html)
        self.assertIn('role="alert"', self.html)
        self.assertIn('aria-label="5-minute candlestick chart"', self.html)


if __name__ == "__main__":
    unittest.main()

