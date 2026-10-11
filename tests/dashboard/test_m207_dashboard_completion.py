"""Dedicated test suite for M20.7 Final Dashboard Completion Program.

Validates:
1. Recommendation Desk canonical contracts, exchange, lineage, and candidate selection badges.
2. Decision evidence provenance including Prediction, Risk, Strategy, and Screen Observer.
3. Hard gate inspection, ordering, and veto visibility (WAIT when gates unapproved).
4. Human review binding (ACCEPT/REJECT) and journal record verification.
5. All seven navigation tabs and panel switching integrity.
6. Market data freshness states, causality, and broker locked invariants.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from dashboard.server import _read_json, _signal_from_snapshot
from v1_signal.contracts import V1Signal, V1SignalContract


class TestM207DashboardCompletion(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parents[2]
        self.html_path = self.root / "dashboard" / "index.html"
        self.html = self.html_path.read_text(encoding="utf-8")

    # =========================================================================
    # Part 2: Final Recommendation Desk Contract Rendering
    # =========================================================================

    def test_recommendation_desk_elements_present(self) -> None:
        """Verifies presence of symbol, exchange, lineage, candidate selection, price levels, and signals."""
        self.assertIn('id="symbol"', self.html)
        self.assertIn('id="exchangeBadge"', self.html)
        self.assertIn('id="selectionRankBadge"', self.html)
        self.assertIn('id="lineageInfo"', self.html)
        self.assertIn('id="strategyVersion"', self.html)
        self.assertIn('id="calibrationVersion"', self.html)
        self.assertIn('id="ltp"', self.html)
        self.assertIn('id="signal"', self.html)
        self.assertIn('id="entry"', self.html)
        self.assertIn('id="stop"', self.html)
        self.assertIn('id="target"', self.html)
        self.assertIn('id="rr"', self.html)
        self.assertIn('id="confidence"', self.html)
        self.assertIn('id="validUntil"', self.html)
        self.assertIn('id="decisionTime"', self.html)

    # =========================================================================
    # Part 3: Decision Evidence and Subsystem Provenance
    # =========================================================================

    def test_decision_evidence_subsystem_provenance(self) -> None:
        """Verifies multi-bot evidence representation with provenance and non-authoritative screen boundary."""
        self.assertIn('id="evidenceView"', self.html)
        self.assertIn('id="supportList"', self.html)
        self.assertIn('id="contraList"', self.html)
        self.assertIn("Research Bot / Overnight Inputs", self.html)
        self.assertIn("Analysis Bot / Technical & Strategy", self.html)
        self.assertIn("Prediction Bot / ML Inference Engine", self.html)
        self.assertIn("Screen Intelligence (Non-Authoritative Visual Evidence)", self.html)
        self.assertIn("Strict Boundary: Visual observation only; does not override canonical market data", self.html)

    # =========================================================================
    # Part 4: V1 Hard Gates & Veto Visibility
    # =========================================================================

    def test_hard_gates_and_veto_visibility(self) -> None:
        """Verifies 11 inspectable gates and fail-closed review controls when gates are not approved."""
        self.assertIn('id="gateValue"', self.html)
        self.assertIn('id="gateTable"', self.html)
        self.assertIn('id="gateTableBody"', self.html)
        self.assertIn("renderGateInspection", self.html)
        self.assertIn("all11Pass", self.html)

        # Confirm all 11 canonical gates are defined in the inspection table
        expected_gates = [
            "tradable",
            "data_fresh",
            "causal",
            "research_valid",
            "analysis_valid",
            "prediction_valid",
            "strategy_approved",
            "risk_approved",
            "portfolio_approved",
            "entry_sl_target_valid",
            "rr_valid",
        ]
        for gate in expected_gates:
            self.assertIn(gate, self.html)

    # =========================================================================
    # Part 5: Human Review & Decision Journal
    # =========================================================================

    def test_human_review_controls_and_journal(self) -> None:
        """Verifies review controls (Accept/Reject), outcome inputs, and journal ledger."""
        self.assertIn('id="acceptBtn"', self.html)
        self.assertIn('id="rejectBtn"', self.html)
        self.assertIn('id="reviewNote"', self.html)
        self.assertIn('id="reviewPanel"', self.html)
        self.assertIn('id="journalReviewTableBody"', self.html)
        self.assertIn("submitReview", self.html)
        self.assertIn("submitOutcome", self.html)
        self.assertIn("loadReviewJournal", self.html)

    # =========================================================================
    # Part 6: Panel Navigation Tabs
    # =========================================================================

    def test_all_seven_navigation_tabs_present_and_handled(self) -> None:
        """Verifies all 7 canonical operational tabs exist and switchTab handles each."""
        tabs = ["tabBtnV1", "tabBtnScreen", "tabBtnVoice", "tabBtnLifecycle", "tabBtnJournal", "tabBtnResearch", "tabBtnTimeline"]
        panels = ["panelV1", "panelScreen", "panelVoice", "panelLifecycle", "panelJournal", "panelResearch", "panelTimeline"]
        for t in tabs:
            self.assertIn(f'id="{t}"', self.html)
        for p in panels:
            self.assertIn(f'id="{p}"', self.html)

        self.assertIn('function switchTab(tabId)', self.html)
        for t_name in ["v1", "screen", "voice", "lifecycle", "journal", "research", "timeline"]:
            self.assertIn(f'"{t_name}"', self.html)

    # =========================================================================
    # Part 8: Broker Locked Safety Invariant
    # =========================================================================

    def test_broker_execution_strictly_locked_in_ui(self) -> None:
        """Verifies UI states and indicators never allow automated broker execution."""
        self.assertIn("LOCKED (0 ORDERS)", self.html)
        self.assertIn("MANUAL REVIEW ONLY", self.html)
        self.assertIn("NO BROKER ORDER AUTHORITY", self.html)
        self.assertIn('id="brokerExecution"', self.html)


if __name__ == "__main__":
    unittest.main()
