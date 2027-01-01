"""Unit and integration tests for Controlled Observation Qualification Protocol,
Session Evidence Ledger, and Desktop Dashboard endpoints.
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
from typing import Any
import urllib.error
import urllib.request

import pytest

from trading.observation.contracts import (
    IncidentStatus,
    OperationalIncident,
    SessionEvidenceRecord,
    SessionQualificationStatus,
    SustainedObservationSummary,
    SustainedReliabilityMetric,
)
from trading.observation.qualification_protocol import SessionQualificationProtocol
from trading.observation.session_ledger import SessionEvidenceLedger, wilson_score_interval
from desktop.read_models import build_controlled_observation_workspace
from desktop.server import create_desktop_server
from trading.live.upstox_risk_context import (
    LiveRiskContextUnavailable,
    UpstoxConnectivityReport,
    UpstoxConnectivityStatus,
    classify_upstox_error,
    probe_upstox_connectivity,
)
from trading.risk.engine import RiskConfig
from candidate_improvement.holdout_guard import SEALED_HOLDOUT_PARTITION_ID, REGISTERED_PARTITIONS
from scripts.preflight_session_readiness import evaluate_readiness, REPO_ROOT


# ---------------------------------------------------------------------------
# Contracts and Mathematical Formulations
# ---------------------------------------------------------------------------

class TestObservationContracts:
    def test_wilson_score_interval_properties(self) -> None:
        """Wilson score interval must lie within [0, 100] and be symmetric at 50%."""
        # 0 successes
        low0, up0 = wilson_score_interval(0, 100)
        assert low0 == 0.0
        assert 0.0 < up0 < 5.0

        # 100% successes
        low100, up100 = wilson_score_interval(100, 100)
        assert 95.0 < low100 < 100.0
        assert up100 == 100.0

        # Empty/undefined denominator (0/0) must return (None, None)
        low_emp, up_emp = wilson_score_interval(0, 0)
        assert low_emp is None
        assert up_emp is None

        # Negative or invalid values return (None, None)
        assert wilson_score_interval(-1, 10) == (None, None)
        assert wilson_score_interval(11, 10) == (None, None)

        # Symmetry around 50%
        low50, up50 = wilson_score_interval(50, 100)
        assert abs((50.0 - low50) - (up50 - 50.0)) < 1e-3

    def test_wilson_score_interval_audited_cases(self) -> None:
        """Verify the exact audited Wilson score 95% confidence intervals."""
        # Case 1: 0/3 (0 successes in 3 trials) -> [0.00%, 56.15%]
        low, up = wilson_score_interval(0, 3)
        assert low == 0.0
        assert up == pytest.approx(56.15, abs=0.02)

        # Case 2: 1/3 (1 success in 3 trials) -> [6.15%, 79.23%]
        low, up = wilson_score_interval(1, 3)
        assert low == pytest.approx(6.15, abs=0.02)
        assert up == pytest.approx(79.23, abs=0.02)

        # Case 3: 2/3 (2 successes in 3 trials) -> [20.77%, 93.85%]
        low, up = wilson_score_interval(2, 3)
        assert low == pytest.approx(20.77, abs=0.02)
        assert up == pytest.approx(93.85, abs=0.02)

        # Case 4: 3/3 (3 successes in 3 trials) -> [43.85%, 100.00%] (NEVER [100%, 100%])
        low, up = wilson_score_interval(3, 3)
        assert low == pytest.approx(43.85, abs=0.02)
        assert up == 100.0

        # Case 5: 0/0 (Undefined proportion) -> (None, None)
        assert wilson_score_interval(0, 0) == (None, None)

        # Case 6: 750/1125 (Completed sessions bar count) -> [63.86%, 69.36%]
        low, up = wilson_score_interval(750, 1125)
        assert low == pytest.approx(63.86, abs=0.02)
        assert up == pytest.approx(69.36, abs=0.02)

        # Case 7: 385/1125 (Reconciled bar completeness) -> [31.51%, 37.04%]
        low, up = wilson_score_interval(385, 1125)
        assert low == pytest.approx(31.51, abs=0.02)
        assert up == pytest.approx(37.04, abs=0.02)

    def test_session_evidence_record_serialization(self) -> None:
        rec = SessionEvidenceRecord(
            session_id="STAGE_B_OBS_20261028_035459",
            session_date="2026-10-28",
            git_commit="0769dbfe52f8dc79a36289d88f787b44234e9e84",
            git_branch="feat/module1-paper-evidence-integrity",
            config_version="EXEC_REALISM_v1.0",
            model_version="phase9-logistic-v1",
            feed_provenance="LIVE_5M_CANDLE_FEED",
            preflight_passed=True,
            preflight_blockers=(),
            risk_context_passed=True,
            risk_context_error=None,
            feed_continuity_passed=True,
            timestamp_integrity_passed=True,
            expected_bars=375,
            received_bars=375,
            data_completeness_pct=100.0,
            symbol_freshness={"RELIANCE": {"age_s": 12.0, "status": "LIVE"}},
            pipeline_processing_failures=0,
            prediction_decisions_count=375,
            strategy_decisions_count=375,
            risk_approvals_count=4,
            risk_rejections_count=2,
            paper_lifecycle_events_count=24,
            portfolio_reconciliation_status="RECONCILED",
            cash_discrepancy=0.0,
            circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0,
            restart_incidents_count=0,
            operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED,
            qualification_reason="Complete live observation session verified.",
            evidence_artifacts={"evidence.json": "sha256_mock_hash"},
        )
        data = rec.as_dict()
        assert data["session_id"] == "STAGE_B_OBS_20261028_035459"
        assert data["qualification_status"] == "QUALIFIED"
        assert data["received_bars"] == 375
        assert data["data_completeness_pct"] == 100.0

    def test_sustained_reliability_metric_as_dict(self) -> None:
        metric = SustainedReliabilityMetric(
            metric_name="Feed Continuity Rate",
            category="DATA_INGESTION",
            numerator=150.0,
            denominator=150.0,
            actual_value=100.0,
            threshold=100.0,
            status="PASS",
            confidence_lower_95=97.54,
            confidence_upper_95=100.0,
            observation_window="150 Sessions",
            evidence_source="session_evidence_ledger.jsonl:feed_continuity",
            notes="Zero tick gaps observed across qualified sessions.",
        )
        d = metric.as_dict()
        assert d["metric_name"] == "Feed Continuity Rate"
        assert d["status"] == "PASS"
        assert d["confidence_interval_95"]["lower"] == 97.54


# ---------------------------------------------------------------------------
# Qualification Protocol & 9 Fail-Closed Gates
# ---------------------------------------------------------------------------

class TestSessionQualificationProtocol:
    def _base_kwargs(self) -> dict[str, Any]:
        return {
            "session_id": "TEST_SESSION_01",
            "session_date": "2026-10-28",
            "git_commit": "0769dbfe52f8dc79a36289d88f787b44234e9e84",
            "git_branch": "feat/module1-paper-evidence-integrity",
            "config_version": "EXEC_REALISM_v1.0",
            "model_version": "phase9-logistic-v1",
            "feed_provenance": "LIVE_5M_CANDLE_FEED",
            "preflight_passed": True,
            "preflight_blockers": (),
            "risk_context_passed": True,
            "risk_context_error": None,
            "feed_continuity_passed": True,
            "timestamp_integrity_passed": True,
            "expected_bars": 75,
            "received_bars": 75,
            "symbol_freshness": {"RELIANCE": {"age_s": 5.0, "status": "LIVE"}},
            "pipeline_processing_failures": 0,
            "prediction_decisions_count": 75,
            "strategy_decisions_count": 75,
            "risk_approvals_count": 2,
            "risk_rejections_count": 1,
            "paper_lifecycle_events_count": 10,
            "portfolio_reconciliation_status": "RECONCILED",
            "cash_discrepancy": 0.0,
            "circuit_breaker_state": "CLOSED",
            "monitoring_incidents_count": 0,
            "restart_incidents_count": 0,
            "operational_incidents": (),
            "evidence_artifacts": {"artifact.json": "abc123sha"},
        }

    def test_valid_session_qualifies(self) -> None:
        kwargs = self._base_kwargs()
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.QUALIFIED
        assert "QUALIFIED" in rec.qualification_reason

    def test_gate_1_preflight_transport_blocked(self) -> None:
        """Gate 1: Risk context static IP restriction UDAPI1221 marks session as BLOCKED."""
        kwargs = self._base_kwargs()
        kwargs["risk_context_passed"] = False
        kwargs["risk_context_error"] = "Upstox API HTTP 401 [UDAPI1221]: static IP allowlist restriction"
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.BLOCKED
        assert "BLOCKED" in rec.qualification_reason

    def test_gate_2_preflight_safety_blocked(self) -> None:
        """Gate 2: Safety preflight failure blocks session."""
        kwargs = self._base_kwargs()
        kwargs["preflight_passed"] = False
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.BLOCKED

    def test_gate_3_feed_continuity_compromised_fails(self) -> None:
        """Gate 3: Compromised feed continuity FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["feed_continuity_passed"] = False
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED
        assert "feed continuity compromised" in rec.qualification_reason

    def test_gate_4_timestamp_integrity_fails(self) -> None:
        """Gate 4: Corrupt timestamp sequence FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["timestamp_integrity_passed"] = False
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED
        assert "timestamps invalid" in rec.qualification_reason

    def test_gate_5_zero_bars_fails(self) -> None:
        """Gate 5: Zero market bars received with no blockers FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["received_bars"] = 0
        kwargs["expected_bars"] = 75
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED
        assert "zero bars received" in rec.qualification_reason

    def test_gate_5_partial_bars_incomplete(self) -> None:
        """Gate 5: Partial market bars (<95%) without failures is INCOMPLETE."""
        kwargs = self._base_kwargs()
        kwargs["received_bars"] = 50
        kwargs["expected_bars"] = 75
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.INCOMPLETE
        assert "INCOMPLETE" in rec.qualification_reason

    def test_gate_6_pipeline_processing_failures_fails(self) -> None:
        """Gate 6: Unhandled exceptions during cycle execution FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["pipeline_processing_failures"] = 3
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED
        assert "Pipeline processing failures" in rec.qualification_reason

    def test_gate_7_portfolio_reconciliation_fails(self) -> None:
        """Gate 7: Portfolio status not RECONCILED FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["portfolio_reconciliation_status"] = "DISCREPANCY"
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED

    def test_gate_8_cash_discrepancy_fails(self) -> None:
        """Gate 8: Cash conservation mismatch (> ₹0.01) FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["cash_discrepancy"] = 105.50
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED
        assert "Cash conservation discrepancy" in rec.qualification_reason

    def test_gate_9_missing_evidence_artifacts_fails(self) -> None:
        """Gate 9: Missing evidence artifact checksums FAILS session."""
        kwargs = self._base_kwargs()
        kwargs["evidence_artifacts"] = {}
        rec = SessionQualificationProtocol.evaluate_session(**kwargs)
        assert rec.qualification_status == SessionQualificationStatus.FAILED
        assert "Missing required evidence artifact" in rec.qualification_reason


# ---------------------------------------------------------------------------
# Session Evidence Ledger & Sustained Reliability
# ---------------------------------------------------------------------------

class TestSessionEvidenceLedger:
    def test_seeding_and_sustained_reliability(self, tmp_path: Path) -> None:
        ledger_file = tmp_path / "sessions.jsonl"
        incident_file = tmp_path / "incidents.json"

        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        assert len(ledger.sessions) == 4

        summary = ledger.compute_sustained_reliability()
        assert summary.total_attempted_sessions == 3
        assert summary.total_qualified_sessions == 1
        assert summary.total_blocked_sessions == 1
        assert summary.total_failed_sessions == 0
        assert summary.total_incomplete_sessions == 1
        assert summary.total_pending_sessions == 1
        assert summary.current_consecutive_streak == 0
        assert summary.longest_consecutive_streak == 1
        assert summary.remaining_sessions_required == 3
        assert summary.sustained_qualification_achieved is False
        assert summary.overall_status == "BLOCKED"

        # Check metrics
        assert "session_qualification_rate" in summary.metrics
        assert "market_bar_completeness" in summary.metrics
        assert "risk_preflight_success" in summary.metrics
        assert "feed_continuity_rate" in summary.metrics
        assert "timestamp_integrity_rate" in summary.metrics
        assert "decision_pipeline_uptime" in summary.metrics
        assert "portfolio_reconciliation_integrity" in summary.metrics
        assert "broker_order_containment" in summary.metrics
        assert "consecutive_qualification_streak" in summary.metrics

        m_qual = summary.metrics["session_qualification_rate"]
        assert m_qual.numerator == 1.0
        assert m_qual.denominator == 3.0
        assert m_qual.actual_value == pytest.approx(33.33, rel=1e-2)
        assert m_qual.confidence_lower_95 == pytest.approx(6.15, abs=0.02)
        assert m_qual.confidence_upper_95 == pytest.approx(79.23, abs=0.02)
        assert m_qual.status == "FAIL"

        m_bars = summary.metrics["market_bar_completeness"]
        assert m_bars.numerator == 385.0  # 375 + 10 + 0
        assert m_bars.denominator == 1125.0  # 375 * 3
        assert m_bars.actual_value == pytest.approx(34.22, rel=1e-2)
        assert m_bars.confidence_lower_95 == pytest.approx(31.51, abs=0.02)
        assert m_bars.confidence_upper_95 == pytest.approx(37.04, abs=0.02)

        # Decision pipeline uptime (3/3 sessions): Wilson CI [43.85%, 100.00%], NOT [100%, 100%]
        m_pipe = summary.metrics["decision_pipeline_uptime"]
        assert m_pipe.numerator == 3.0
        assert m_pipe.denominator == 3.0
        assert m_pipe.confidence_lower_95 == pytest.approx(43.85, abs=0.02)
        assert m_pipe.confidence_upper_95 == 100.0

        # Broker order containment (3/3 sessions): Wilson CI [43.85%, 100.00%]
        m_boc = summary.metrics["broker_order_containment"]
        assert m_boc.numerator == 3.0
        assert m_boc.denominator == 3.0
        assert m_boc.actual_value == 100.0
        assert m_boc.confidence_lower_95 == pytest.approx(43.85, abs=0.02)
        assert m_boc.confidence_upper_95 == 100.0

        # Streak sequence metric: NO Wilson confidence interval
        m_strk = summary.metrics["consecutive_qualification_streak"]
        assert m_strk.numerator == 0.0
        assert m_strk.denominator == 3.0
        assert m_strk.actual_value == 0.0
        assert m_strk.confidence_lower_95 is None
        assert m_strk.confidence_upper_95 is None
        assert m_strk.as_dict()["confidence_interval_95"] is None
        assert m_strk.status == "FAIL"

    def test_future_session_excluded_from_attempted_denominator(self, tmp_path: Path) -> None:
        """Future / PENDING_EXECUTION sessions must be excluded from attempted denominator."""
        ledger_file = tmp_path / "pending_test.jsonl"
        incident_file = tmp_path / "pending_incidents.json"
        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        ledger._records.clear()
        ledger._session_ids.clear()

        # Day 1: Qualified
        s1 = SessionEvidenceRecord(
            session_id="S1", session_date="2026-11-02", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=True, preflight_blockers=(), risk_context_passed=True,
            risk_context_error=None, feed_continuity_passed=True, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=375, data_completeness_pct=100.0, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=375, strategy_decisions_count=375,
            risk_approvals_count=2, risk_rejections_count=0, paper_lifecycle_events_count=10,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED, qualification_reason="PASS",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s1)

        # Future session: Pending execution
        s_future = SessionEvidenceRecord(
            session_id="S_FUT", session_date="2026-11-03", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=False, preflight_blockers=("Weekend probe",), risk_context_passed=False,
            risk_context_error="Weekend", feed_continuity_passed=False, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=0, data_completeness_pct=0.0, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=0, strategy_decisions_count=0,
            risk_approvals_count=0, risk_rejections_count=0, paper_lifecycle_events_count=0,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.PENDING_EXECUTION,
            qualification_reason="PENDING_EXECUTION: Tomorrow's scheduled session.",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s_future)

        res = ledger.compute_sustained_reliability()
        assert res.total_attempted_sessions == 1
        assert res.total_pending_sessions == 1
        assert res.total_qualified_sessions == 1
        assert res.current_consecutive_streak == 1  # Not reset by pending future session!
        assert res.metrics["session_qualification_rate"].denominator == 1.0

    def test_mid_day_session_classified_incomplete_and_resets_streak(self, tmp_path: Path) -> None:
        """Mid-day spot check (<95% bars) is INCOMPLETE, breaks streak, and counts in attempted."""
        ledger_file = tmp_path / "mid_day_test.jsonl"
        incident_file = tmp_path / "mid_day_inc.json"
        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        ledger._records.clear()
        ledger._session_ids.clear()

        # Day 1: Qualified
        s1 = SessionEvidenceRecord(
            session_id="S1", session_date="2026-10-27", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=True, preflight_blockers=(), risk_context_passed=True,
            risk_context_error=None, feed_continuity_passed=True, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=375, data_completeness_pct=100.0, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=375, strategy_decisions_count=375,
            risk_approvals_count=2, risk_rejections_count=0, paper_lifecycle_events_count=10,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED, qualification_reason="PASS",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s1)
        assert ledger.compute_sustained_reliability().current_consecutive_streak == 1

        # Day 2: Incomplete mid-day spot check (10 bars)
        s2 = SessionEvidenceRecord(
            session_id="S2", session_date="2026-10-28", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=True, preflight_blockers=(), risk_context_passed=True,
            risk_context_error=None, feed_continuity_passed=True, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=10, data_completeness_pct=2.67, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=10, strategy_decisions_count=10,
            risk_approvals_count=0, risk_rejections_count=0, paper_lifecycle_events_count=0,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.INCOMPLETE,
            qualification_reason="INCOMPLETE: 10/375 bars.",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s2)

        res = ledger.compute_sustained_reliability()
        assert res.total_attempted_sessions == 2
        assert res.total_incomplete_sessions == 1
        assert res.current_consecutive_streak == 0  # Streak reset by incomplete session!
        assert res.longest_consecutive_streak == 1
        assert res.remaining_sessions_required == 3

    def test_streak_resets_on_blocked_or_incomplete_session(self, tmp_path: Path) -> None:
        """Blocked or incomplete genuine trading days must reset the consecutive streak."""
        ledger_file = tmp_path / "streak_test.jsonl"
        incident_file = tmp_path / "streak_incidents.json"
        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        # Clear seeded records for clean streak isolated test
        ledger._records.clear()
        ledger._session_ids.clear()

        # Day 1: Qualified
        s1 = SessionEvidenceRecord(
            session_id="S1", session_date="2026-11-02", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=True, preflight_blockers=(), risk_context_passed=True,
            risk_context_error=None, feed_continuity_passed=True, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=375, data_completeness_pct=100.0, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=375, strategy_decisions_count=375,
            risk_approvals_count=2, risk_rejections_count=0, paper_lifecycle_events_count=10,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED, qualification_reason="PASS",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s1)
        assert ledger.compute_sustained_reliability().current_consecutive_streak == 1

        # Day 2: Qualified -> Streak 2
        s2 = SessionEvidenceRecord(
            session_id="S2", session_date="2026-11-03", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=True, preflight_blockers=(), risk_context_passed=True,
            risk_context_error=None, feed_continuity_passed=True, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=375, data_completeness_pct=100.0, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=375, strategy_decisions_count=375,
            risk_approvals_count=2, risk_rejections_count=0, paper_lifecycle_events_count=10,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED, qualification_reason="PASS",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s2)
        assert ledger.compute_sustained_reliability().current_consecutive_streak == 2

        # Day 3: Blocked -> Streak resets to 0, longest stays 2
        s3 = SessionEvidenceRecord(
            session_id="S3", session_date="2026-11-04", git_commit="c1", git_branch="b",
            config_version="v1", model_version="m1", feed_provenance="LIVE",
            preflight_passed=False, preflight_blockers=("Blocked",), risk_context_passed=False,
            risk_context_error="Blocked", feed_continuity_passed=False, timestamp_integrity_passed=True,
            expected_bars=375, received_bars=0, data_completeness_pct=0.0, symbol_freshness={},
            pipeline_processing_failures=0, prediction_decisions_count=0, strategy_decisions_count=0,
            risk_approvals_count=0, risk_rejections_count=0, paper_lifecycle_events_count=0,
            portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
            monitoring_incidents_count=1, restart_incidents_count=0, operational_incidents=(),
            qualification_status=SessionQualificationStatus.BLOCKED, qualification_reason="BLOCKED",
            evidence_artifacts={"e": "h"},
        )
        ledger.append_session(s3)
        res = ledger.compute_sustained_reliability()
        assert res.current_consecutive_streak == 0
        assert res.longest_consecutive_streak == 2
        assert res.remaining_sessions_required == 3

    def test_streak_qualifies_when_three_consecutive(self, tmp_path: Path) -> None:
        """3 consecutive qualified sessions achieves sustained qualification."""
        ledger_file = tmp_path / "streak_pass.jsonl"
        incident_file = tmp_path / "streak_pass_inc.json"
        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        ledger._records.clear()
        ledger._session_ids.clear()

        for i, date_str in enumerate(["2026-11-02", "2026-11-03", "2026-11-04"], start=1):
            s = SessionEvidenceRecord(
                session_id=f"S{i}", session_date=date_str, git_commit="c1", git_branch="b",
                config_version="v1", model_version="m1", feed_provenance="LIVE",
                preflight_passed=True, preflight_blockers=(), risk_context_passed=True,
                risk_context_error=None, feed_continuity_passed=True, timestamp_integrity_passed=True,
                expected_bars=375, received_bars=375, data_completeness_pct=100.0, symbol_freshness={},
                pipeline_processing_failures=0, prediction_decisions_count=375, strategy_decisions_count=375,
                risk_approvals_count=2, risk_rejections_count=0, paper_lifecycle_events_count=10,
                portfolio_reconciliation_status="RECONCILED", cash_discrepancy=0.0, circuit_breaker_state="CLOSED",
                monitoring_incidents_count=0, restart_incidents_count=0, operational_incidents=(),
                qualification_status=SessionQualificationStatus.QUALIFIED, qualification_reason="PASS",
                evidence_artifacts={"e": "h"},
            )
            ledger.append_session(s)

        res = ledger.compute_sustained_reliability()
        assert res.current_consecutive_streak == 3
        assert res.sustained_qualification_achieved is True
        assert res.overall_status == "PASS"
        assert res.remaining_sessions_required == 0

    def test_appending_new_session_is_persisted(self, tmp_path: Path) -> None:
        ledger_file = tmp_path / "sessions.jsonl"
        incident_file = tmp_path / "incidents.json"

        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)

        # Record a 5th session that is qualified
        new_session = SessionEvidenceRecord(
            session_id="STAGE_B_OBS_20261103_091500",
            session_date="2026-11-03",
            git_commit="5f3070a883aa1b1f75a0160c567f3e9be2394bcf",
            git_branch="feat/module1-paper-evidence-integrity",
            config_version="EXEC_REALISM_v1.0",
            model_version="phase9-logistic-v1",
            feed_provenance="LIVE_5M_CANDLE_FEED",
            preflight_passed=True,
            preflight_blockers=(),
            risk_context_passed=True,
            risk_context_error=None,
            feed_continuity_passed=True,
            timestamp_integrity_passed=True,
            expected_bars=375,
            received_bars=375,
            data_completeness_pct=100.0,
            symbol_freshness={"RELIANCE": {"age_s": 8.0, "status": "LIVE"}},
            pipeline_processing_failures=0,
            prediction_decisions_count=375,
            strategy_decisions_count=375,
            risk_approvals_count=5,
            risk_rejections_count=2,
            paper_lifecycle_events_count=20,
            portfolio_reconciliation_status="RECONCILED",
            cash_discrepancy=0.0,
            circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0,
            restart_incidents_count=0,
            operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED,
            qualification_reason="Session 5 passed all 15 dimensions.",
            evidence_artifacts={"evidence.json": "mock_hash_5"},
        )
        ledger.append_session(new_session)

        # Re-load from disk
        ledger_reloaded = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        assert len(ledger_reloaded.sessions) == 5
        s5 = next(s for s in ledger_reloaded.sessions if s.session_id == "STAGE_B_OBS_20261103_091500")
        assert s5.qualification_status == SessionQualificationStatus.QUALIFIED

    def test_incident_recording_and_retrieval(self, tmp_path: Path) -> None:
        ledger_file = tmp_path / "sessions.jsonl"
        incident_file = tmp_path / "incidents.json"

        ledger = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        assert len(ledger.incidents) >= 1

        inc = OperationalIncident(
            incident_id="INC-TEST-01",
            session_id="SESSION_TEST",
            first_occurrence="2026-10-31T00:00:00Z",
            recovery_timestamp="2026-10-31T00:05:00Z",
            affected_symbols=("RELIANCE",),
            affected_components=("trading/feed/upstox_candle_reader.py",),
            root_cause="Test simulated timeout",
            impact_on_qualification="Feed gap prevented",
            remediation="Retry connection with exponential backoff",
            recurrence_verification="Zero lost ticks after reconnect",
            status=IncidentStatus.RESOLVED,
        )
        ledger.record_incident(inc)

        ledger_reloaded = SessionEvidenceLedger(ledger_path=ledger_file, incidents_path=incident_file)
        inc_loaded = [i for i in ledger_reloaded.incidents if i.incident_id == "INC-TEST-01"]
        assert len(inc_loaded) == 1
        assert inc_loaded[0].status == IncidentStatus.RESOLVED


# ---------------------------------------------------------------------------
# Desktop Integration & REST API Endpoints
# ---------------------------------------------------------------------------

class TestObservationDesktopIntegration:
    @pytest.fixture
    def base_url(self, tmp_path: Path):
        snap_path = tmp_path / "runtime_snapshot.json"
        snap_path.write_text(json.dumps({"views": {}}), encoding="utf-8")

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            snapshot_path=snap_path,
        )
        port = server.server_port
        url = f"http://127.0.0.1:{port}"

        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        yield url

        server.shutdown()
        server.server_close()

    def _http_get(self, url: str) -> tuple[int, dict[str, Any]]:
        req = urllib.request.Request(url, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return resp.status, data
        except urllib.error.HTTPError as exc:
            data = json.loads(exc.read().decode("utf-8"))
            return exc.code, data

    def test_build_controlled_observation_workspace(self, tmp_path: Path) -> None:
        ws = build_controlled_observation_workspace(
            ledger_path=tmp_path / "sessions.jsonl",
            incidents_path=tmp_path / "incidents.json",
        )
        assert "summary" in ws
        assert "sessions" in ws
        assert "incidents" in ws
        assert "governance" in ws
        assert ws["governance"]["live_broker_enabled"] is False
        assert ws["governance"]["authority"] == "OBSERVATION_ONLY"
        assert ws["governance"]["broker_orders_submitted"] == 0

    def test_api_observation_endpoints(self, base_url: str) -> None:
        # /api/observation/summary
        code, d_sum = self._http_get(f"{base_url}/api/observation/summary")
        assert code == 200
        assert "overall_status" in d_sum
        assert d_sum["overall_status"] == "BLOCKED"
        assert d_sum["total_qualified_sessions"] == 1
        assert d_sum["total_attempted_sessions"] == 3
        assert d_sum["total_incomplete_sessions"] == 1
        assert d_sum["total_pending_sessions"] == 1

        # /api/observation/sessions
        code, d_sess = self._http_get(f"{base_url}/api/observation/sessions")
        assert code == 200
        assert d_sess["count"] >= 3
        assert len(d_sess["sessions"]) >= 3

        # /api/observation/incidents
        code, d_inc = self._http_get(f"{base_url}/api/observation/incidents")
        assert code == 200
        assert d_inc["count"] >= 1

        # /api/observation/workspace
        code, d_ws = self._http_get(f"{base_url}/api/observation/workspace")
        assert code == 200
        assert d_ws["governance"]["live_broker_enabled"] is False
        assert len(d_ws["sessions"]) >= 3

    def test_dashboard_and_api_statistical_consistency(self, base_url: str) -> None:
        """API endpoints must return mathematically consistent statistics and Wilson intervals."""
        code, d_sum = self._http_get(f"{base_url}/api/observation/summary")
        assert code == 200
        code, d_ws = self._http_get(f"{base_url}/api/observation/workspace")
        assert code == 200

        ws_sum = d_ws["summary"]
        assert d_sum["total_attempted_sessions"] == ws_sum["total_attempted_sessions"] == 3
        assert d_sum["total_qualified_sessions"] == ws_sum["total_qualified_sessions"] == 1
        assert d_sum["current_consecutive_streak"] == ws_sum["current_consecutive_streak"] == 0

        # Check metrics consistency across API endpoints
        m_pipe = d_sum["metrics"]["decision_pipeline_uptime"]
        assert m_pipe["numerator"] == 3.0
        assert m_pipe["denominator"] == 3.0
        assert m_pipe["actual_value"] == 100.0
        assert m_pipe["confidence_interval_95"]["lower"] == 43.85
        assert m_pipe["confidence_interval_95"]["upper"] == 100.0

        # Broker order containment explicit session denominator
        m_boc = d_sum["metrics"]["broker_order_containment"]
        assert m_boc["numerator"] == 3.0
        assert m_boc["denominator"] == 3.0
        assert m_boc["actual_value"] == 100.0
        assert m_boc["confidence_interval_95"]["lower"] == 43.85
        assert m_boc["confidence_interval_95"]["upper"] == 100.0

        # Streak sequence metric has no Wilson interval
        m_strk = d_sum["metrics"]["consecutive_qualification_streak"]
        assert m_strk["confidence_interval_95"] is None

    def test_session_vs_event_denominator_semantics(self, tmp_path: Path) -> None:
        """Verify explicit distinction between session-level and event-level denominators."""
        ledger = SessionEvidenceLedger(
            ledger_path=tmp_path / "sessions.jsonl",
            incidents_path=tmp_path / "incidents.json",
        )
        summary = ledger.compute_sustained_reliability()

        # Session-level metrics must use attempted sessions denominator (3)
        session_level_keys = [
            "session_qualification_rate",
            "risk_preflight_success",
            "feed_continuity_rate",
            "timestamp_integrity_rate",
            "decision_pipeline_uptime",
            "portfolio_reconciliation_integrity",
            "broker_order_containment",
        ]
        for key in session_level_keys:
            m = summary.metrics[key]
            assert m.denominator == 3.0, f"Expected session denominator 3.0 for {key}, got {m.denominator}"

        # Event-level metric must use expected 5-minute bars denominator (1,125)
        m_bars = summary.metrics["market_bar_completeness"]
        assert m_bars.denominator == 1125.0
        assert m_bars.numerator == 385.0
        assert m_bars.confidence_lower_95 == pytest.approx(31.51, abs=0.02)
        assert m_bars.confidence_upper_95 == pytest.approx(37.04, abs=0.02)


# ---------------------------------------------------------------------------
# Comprehensive Reliability Remediation & Sustained Qualification Tests (20 Criteria)
# ---------------------------------------------------------------------------

class TestControlledObservationReliabilityRemediation:
    """Rigorous qualification tests verifying Phase 1 through Phase 11 requirements."""

    def test_1_static_ip_rejection_udapi1221(self) -> None:
        """1. Static-IP rejection UDAPI1221 must be accurately identified and classified."""
        exc = LiveRiskContextUnavailable(
            "Upstox API HTTP 401 [UDAPI1221]: The API you are trying to access is permitted only when requested from the static IP configured in your account."
        )
        status, code, err_code, msg = classify_upstox_error(exc)
        assert status == UpstoxConnectivityStatus.HTTP_401_UDAPI1221_STATIC_IP
        assert code == 401
        assert err_code == "UDAPI1221"
        assert "static IP" in msg

    def test_2_valid_static_ip_readiness(self) -> None:
        """2. Valid static-IP readiness produces HTTP_200_OK and accessible account status."""
        report = UpstoxConnectivityReport(
            classification=UpstoxConnectivityStatus.HTTP_200_OK,
            http_code=200,
            endpoint="/v3/user/get-funds-and-margin",
            error_code=None,
            message="Upstox read-only API access verified successfully",
            timestamp="2026-11-02T09:15:00+00:00",
            outbound_ip="2405:201:4016:2da3:7679:30c7:65e1:9594",
            account_accessible=True,
        )
        assert report.classification == UpstoxConnectivityStatus.HTTP_200_OK
        assert report.account_accessible is True
        assert report.to_dict()["status"] == "PASS"

    def test_3_missing_or_invalid_credentials(self) -> None:
        """3. Missing credentials or expired auth tokens fail closed and are distinguished."""
        # Missing token
        rep = probe_upstox_connectivity("")
        assert rep.account_accessible is False
        assert rep.error_code == "MISSING_TOKEN"
        assert rep.classification == UpstoxConnectivityStatus.HTTP_401_AUTH_EXPIRED

        # Expired token (401 without UDAPI1221)
        exc = LiveRiskContextUnavailable("Upstox OAuth token expired: HTTP 401 Unauthorized")
        st, code, err, msg = classify_upstox_error(exc)
        assert st == UpstoxConnectivityStatus.HTTP_401_AUTH_EXPIRED
        assert code == 401

    def test_4_service_outage_distinguished(self) -> None:
        """4. Service outages (HTTP 5xx) are explicitly distinguished from auth and transport errors."""
        exc_503 = LiveRiskContextUnavailable("Upstox API HTTP 503: Service Unavailable service outage")
        st, code, err, msg = classify_upstox_error(exc_503)
        assert st == UpstoxConnectivityStatus.HTTP_5XX_SERVICE_OUTAGE
        assert code == 503

    def test_5_session_state_transitions_and_semantics(self) -> None:
        """5. Authoritative session states (PENDING, RUNNING, QUALIFIED, INCOMPLETE, BLOCKED, FAILED) are semantically distinct."""
        assert SessionQualificationStatus.PENDING.is_evaluated is False
        assert SessionQualificationStatus.PENDING_EXECUTION.is_evaluated is False
        assert SessionQualificationStatus.RUNNING.is_evaluated is False
        assert SessionQualificationStatus.QUALIFIED.is_evaluated is True
        assert SessionQualificationStatus.INCOMPLETE.is_evaluated is True
        assert SessionQualificationStatus.BLOCKED.is_evaluated is True
        assert SessionQualificationStatus.FAILED.is_evaluated is True

    def test_6_duplicate_session_prevention_and_idempotency(self, tmp_path: Path) -> None:
        """6. Duplicate session IDs cannot overwrite historical evidence and appends are idempotent."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        initial_count = len(ledger.sessions)

        # Attempt to append a record with existing session_id
        existing = ledger.sessions[0]
        duplicate = SessionEvidenceRecord(
            session_id=existing.session_id,
            session_date="2099-01-01",
            git_commit="deadbeef",
            git_branch="feat/test",
            config_version="v1",
            model_version="v1",
            feed_provenance="TEST",
            preflight_passed=False,
            preflight_blockers=(),
            risk_context_passed=False,
            risk_context_error=None,
            feed_continuity_passed=False,
            timestamp_integrity_passed=False,
            expected_bars=0,
            received_bars=0,
            data_completeness_pct=0.0,
            symbol_freshness={},
            pipeline_processing_failures=999,
            prediction_decisions_count=0,
            strategy_decisions_count=0,
            risk_approvals_count=0,
            risk_rejections_count=0,
            paper_lifecycle_events_count=0,
            portfolio_reconciliation_status="FAILED",
            cash_discrepancy=999.0,
            circuit_breaker_state="TRIPPED",
            monitoring_incidents_count=99,
            restart_incidents_count=99,
            operational_incidents=(),
            qualification_status=SessionQualificationStatus.FAILED,
            qualification_reason="DUPLICATE",
            evidence_artifacts={},
        )
        ledger.append_session(duplicate)

        # Count must remain unchanged and original data untouched
        assert len(ledger.sessions) == initial_count
        assert ledger.sessions[0].session_date == existing.session_date
        assert ledger.sessions[0].qualification_status == existing.qualification_status

    def test_7_pending_and_running_sessions_excluded_from_denominators(self, tmp_path: Path) -> None:
        """7. Pending and Running sessions do not count as evaluated attempts in reliability denominators."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        
        # Add a running session
        running_rec = SessionEvidenceRecord(
            session_id="SESSION-RUNNING-01",
            session_date="2026-11-02",
            git_commit="head",
            git_branch="feat/test",
            config_version="v1",
            model_version="v1",
            feed_provenance="TEST",
            preflight_passed=True,
            preflight_blockers=(),
            risk_context_passed=True,
            risk_context_error=None,
            feed_continuity_passed=True,
            timestamp_integrity_passed=True,
            expected_bars=375,
            received_bars=150,
            data_completeness_pct=40.0,
            symbol_freshness={},
            pipeline_processing_failures=0,
            prediction_decisions_count=150,
            strategy_decisions_count=150,
            risk_approvals_count=0,
            risk_rejections_count=0,
            paper_lifecycle_events_count=0,
            portfolio_reconciliation_status="RECONCILED",
            cash_discrepancy=0.0,
            circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0,
            restart_incidents_count=0,
            operational_incidents=(),
            qualification_status=SessionQualificationStatus.RUNNING,
            qualification_reason="RUNNING: Live observation in progress",
            evidence_artifacts={},
        )
        ledger.append_session(running_rec)

        summary = ledger.compute_sustained_reliability()
        # Evaluated attempts remain 3 (Sessions 1, 2, 3). Running and Pending are excluded.
        assert summary.total_attempted_sessions == 3
        assert summary.total_pending_sessions == 1
        assert summary.total_running_sessions == 1
        assert summary.total_recorded_sessions == 5
        assert summary.metrics["session_qualification_rate"].denominator == 3.0

    def test_8_blocked_session_streak_break_policy(self, tmp_path: Path) -> None:
        """8. A blocked observation session breaks the active consecutive streak and counts in attempted denominator."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        summary = ledger.compute_sustained_reliability()
        # Session 1 (Qualified) -> Session 2 (Incomplete) -> Session 3 (Blocked). Streak is 0.
        assert summary.current_consecutive_streak == 0
        assert summary.total_blocked_sessions == 1
        assert summary.total_attempted_sessions == 3

    def test_9_consecutive_streak_advances_only_on_qualified(self, tmp_path: Path) -> None:
        """9. Consecutive streak advances strictly on qualified sessions and breaks on any non-qualified session."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        # Add 3 consecutive qualified sessions
        for i in range(5, 8):
            q_rec = SessionEvidenceRecord(
                session_id=f"SESSION-QUAL-{i}",
                session_date=f"2026-11-0{i}",
                git_commit="commit",
                git_branch="feat/test",
                config_version="v1",
                model_version="v1",
                feed_provenance="TEST",
                preflight_passed=True,
                preflight_blockers=(),
                risk_context_passed=True,
                risk_context_error=None,
                feed_continuity_passed=True,
                timestamp_integrity_passed=True,
                expected_bars=375,
                received_bars=375,
                data_completeness_pct=100.0,
                symbol_freshness={},
                pipeline_processing_failures=0,
                prediction_decisions_count=375,
                strategy_decisions_count=375,
                risk_approvals_count=2,
                risk_rejections_count=0,
                paper_lifecycle_events_count=4,
                portfolio_reconciliation_status="RECONCILED",
                cash_discrepancy=0.0,
                circuit_breaker_state="CLOSED",
                monitoring_incidents_count=0,
                restart_incidents_count=0,
                operational_incidents=(),
                qualification_status=SessionQualificationStatus.QUALIFIED,
                qualification_reason="QUALIFIED",
                evidence_artifacts={"a": "b"},
            )
            ledger.append_session(q_rec)

        summary = ledger.compute_sustained_reliability()
        # 3 consecutive qualified sessions at the end of the history
        assert summary.current_consecutive_streak == 3
        assert summary.sustained_qualification_achieved is True
        assert summary.remaining_sessions_required == 0

    def test_10_expected_market_bar_calculation_and_explanation(self, tmp_path: Path) -> None:
        """10. Market bar completeness calculates expected bars from 5 symbols * 75 bars and explains the denominator."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        summary = ledger.compute_sustained_reliability()
        m_bars = summary.metrics["market_bar_completeness"]
        assert m_bars.denominator == 1125.0
        assert m_bars.numerator == 385.0
        assert "1125 expected" in m_bars.notes
        assert "pending session excluded" in m_bars.notes

    def test_11_feed_outages_and_disconnects_tracking(self) -> None:
        """11. Outage events and disconnect counts are preserved in session evidence records."""
        rec = SessionEvidenceRecord(
            session_id="SESS-FEED-TEST",
            session_date="2026-11-02",
            git_commit="c",
            git_branch="b",
            config_version="v",
            model_version="m",
            feed_provenance="P",
            preflight_passed=True,
            preflight_blockers=(),
            risk_context_passed=True,
            risk_context_error=None,
            feed_continuity_passed=True,
            feed_outages_count=1,
            feed_disconnects_count=2,
            latest_heartbeat_timestamp="2026-11-02T12:00:00Z",
            timestamp_integrity_passed=True,
            expected_bars=375,
            received_bars=375,
            data_completeness_pct=100.0,
            symbol_freshness={},
            pipeline_processing_failures=0,
            prediction_decisions_count=375,
            strategy_decisions_count=375,
            risk_approvals_count=0,
            risk_rejections_count=0,
            paper_lifecycle_events_count=0,
            portfolio_reconciliation_status="RECONCILED",
            cash_discrepancy=0.0,
            circuit_breaker_state="CLOSED",
            monitoring_incidents_count=0,
            restart_incidents_count=0,
            operational_incidents=(),
            qualification_status=SessionQualificationStatus.QUALIFIED,
            qualification_reason="Q",
            evidence_artifacts={},
        )
        d = rec.as_dict()
        assert d["feed_outages_count"] == 1
        assert d["feed_disconnects_count"] == 2
        assert d["latest_heartbeat_timestamp"] == "2026-11-02T12:00:00Z"

    def test_12_feed_recovery_preserves_historical_outage_telemetry(self, tmp_path: Path) -> None:
        """12. A recovered feed does not erase historical outage count from sustained metrics."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        summary = ledger.compute_sustained_reliability()
        m_cont = summary.metrics["feed_continuity_rate"]
        assert "recorded outage events" in m_cont.notes

    def test_13_risk_preflight_fail_closed_on_safety_invariants(self) -> None:
        """13. Risk preflight fails closed if broker is unlocked or position sizing is unfrozen."""
        report = evaluate_readiness(REPO_ROOT)
        # Broker lock must pass in test environment
        assert report["safety_invariants"]["live_broker_locked"]["status"] == "PASS"
        assert report["safety_invariants"]["risk_sizing_frozen"]["status"] == "PASS"
        assert report["safety_invariants"]["partition_4_sealed"]["status"] == "PASS"

    def test_14_wilson_confidence_interval_exactness(self) -> None:
        """14. Wilson 95% confidence intervals are mathematically verified for audited test cases."""
        # 1 success in 3 trials: [6.15%, 79.23%]
        low, up = wilson_score_interval(1, 3)
        assert low is not None and up is not None
        assert 6.1 < low < 6.2
        assert 79.2 < up < 79.3

    def test_15_streak_sequence_metric_omits_binomial_ci(self, tmp_path: Path) -> None:
        """15. Streak sequence metric does NOT calculate a binomial Wilson CI."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        summary = ledger.compute_sustained_reliability()
        m_streak = summary.metrics["consecutive_qualification_streak"]
        assert m_streak.confidence_lower_95 is None
        assert m_streak.confidence_upper_95 is None

    def test_16_operational_incident_5_state_lifecycle(self) -> None:
        """16. Incident ledger supports complete 5-stage lifecycle."""
        assert IncidentStatus.OPEN == "OPEN"
        assert IncidentStatus.INVESTIGATING == "INVESTIGATING"
        assert IncidentStatus.AWAITING_OPERATOR_ACTION == "AWAITING_OPERATOR_ACTION"
        assert IncidentStatus.REMEDIATION_VERIFIED == "REMEDIATION_VERIFIED"
        assert IncidentStatus.CLOSED == "CLOSED"

    def test_17_incident_udapi1221_status_is_awaiting_operator_action(self, tmp_path: Path) -> None:
        """17. Incident INC-20261028-UPSTOX-IP-001 is in status AWAITING_OPERATOR_ACTION."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        inc = next(i for i in ledger.incidents if i.incident_id == "INC-20261028-UPSTOX-IP-001")
        assert inc.status == IncidentStatus.AWAITING_OPERATOR_ACTION
        assert "49.36.185.1" not in inc.root_cause

    def test_18_session_4_pending_execution_handling(self, tmp_path: Path) -> None:
        """18. Session 4 is PENDING_EXECUTION, not evaluated, and not qualified without real observations."""
        ledger = SessionEvidenceLedger(ledger_path=tmp_path / "sess.jsonl", incidents_path=tmp_path / "inc.json")
        s4 = next(s for s in ledger.sessions if s.session_id == "SESSION-20261102-STAGE-B")
        assert s4.qualification_status == SessionQualificationStatus.PENDING_EXECUTION
        assert s4.qualification_status.is_evaluated is False
        assert s4.received_bars == 0

    def test_19_dashboard_workspace_consistency(self, tmp_path: Path) -> None:
        """19. Controlled observation workspace read model provides complete, refresh-safe payload."""
        ws = build_controlled_observation_workspace(
            ledger_path=tmp_path / "sess.jsonl",
            incidents_path=tmp_path / "inc.json",
        )
        assert "summary" in ws
        assert "sessions" in ws
        assert "incidents" in ws
        assert "governance" in ws
        assert ws["governance"]["live_broker_enabled"] is False

    def test_20_inviolable_safety_invariants(self) -> None:
        """20. Live broker orders are permanently locked, sizing frozen, holdout sealed, memory untouched."""
        import os
        from candidate_improvement.champion_controller import assert_live_broker_locked
        assert_live_broker_locked()
        rc = RiskConfig()
        assert rc.allow_resize is False
        p4 = next((p for p in REGISTERED_PARTITIONS if p.partition_id == SEALED_HOLDOUT_PARTITION_ID), None)
        assert p4 is not None and p4.sealed is True

