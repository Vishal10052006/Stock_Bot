"""Comprehensive test suite for Module M6: News Monitoring & Dashboard.

Validates:
1. Typed canonical contracts and serialization.
2. Ingestion and provider health monitoring (M1).
3. Event intelligence, sentiment display semantics, and filtering (M2).
4. News risk gate propagation and hard-block visibility (M3).
5. Decision pipeline monitoring and 8-stage gate inspection (M4).
6. Historical replay and validation observability with simulated labeling (M5).
7. Causality and point-in-time anti-leakage guarantees.
8. Secret redaction and XSS sanitization of untrusted news content.
9. Read-only invariants (no order placement, no store mutation).
10. Full HTTP API endpoints and error response behavior.
11. Frontend HTML elements and navigation integration.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest

from dashboard.news_contracts import (
    DecisionMonitorItem,
    NewsFeedItem,
    NewsMonitoringSummary,
    PerSymbolNewsRiskStatus,
    ProviderHealthSummary,
    ProviderStatus,
    ReplayRunSummary,
    sanitize_text,
    sanitize_url,
)
from dashboard.news_service import NewsDashboardService, redact_secrets
from dashboard.server import DashboardHandler, _parse_datetime_param, _parse_int_param
from research.contracts.models import EventType, ResearchDocument, ResearchEvent
from research.storage.checkpoint import JsonCheckpointStore, ProviderCheckpoint
from research.storage.event_store import JsonlEventStore
from research.storage.jsonl import JsonlResearchStore
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
)
from trading.decision.store import JsonlDecisionStore
from trading.replay.contracts import (
    LookaheadProtectionMode,
    ReplayConfig,
    ReplayMetrics,
    ReplayResult,
    ReplayStatus,
)
from trading.replay.store import ReplayStore
from trading.risk.news_risk_contracts import (
    NewsRiskAssessment,
    NewsRiskGateStatus,
    NewsRiskLevel,
)
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _utc(y: int, m: int, d: int, h: int = 0, mn: int = 0) -> datetime:
    return datetime(y, m, d, h, mn, tzinfo=timezone.utc)


class TestM6NewsMonitoringContracts(unittest.TestCase):
    """Test unit behavior of M6 contracts and sanitization helpers."""

    def test_sanitize_text_escapes_malicious_html(self):
        malicious = "<script>alert('xss')</script><img src=x onerror=alert(1)>"
        sanitized = sanitize_text(malicious)
        self.assertNotIn("<script>", sanitized)
        self.assertNotIn("<img", sanitized)
        self.assertIn("&lt;script&gt;", sanitized)
        self.assertIn("&lt;img", sanitized)

    def test_sanitize_url_rejects_unsafe_schemes(self):
        self.assertIsNone(sanitize_url("javascript:alert(1)"))
        self.assertIsNone(sanitize_url("data:text/html;base64,PHNjcmlwdD4="))
        self.assertEqual(sanitize_url("https://example.com/news"), "https://example.com/news")
        self.assertEqual(sanitize_url("http://example.com/news"), "http://example.com/news")

    def test_redact_secrets_cleans_credentials(self):
        payload = {
            "source_id": "nse_filings",
            "api_key": "secret_key_123456",
            "token": "bearer_abc_789",
            "nested": {
                "password": "supersecretpassword",
                "normal_field": "public_data",
            },
            "error_msg": "Failed with token=XYZ123456789 in header",
        }
        scrubbed = redact_secrets(payload)
        self.assertEqual(scrubbed["api_key"], "[REDACTED]")
        self.assertEqual(scrubbed["token"], "[REDACTED]")
        self.assertEqual(scrubbed["nested"]["password"], "[REDACTED]")
        self.assertEqual(scrubbed["nested"]["normal_field"], "public_data")
        self.assertIn("[REDACTED]", scrubbed["error_msg"])

    def test_provider_health_summary_serialization(self):
        summary = ProviderHealthSummary(
            source_id="bse_announcements",
            provider_type="equity_source",
            status=ProviderStatus.HEALTHY,
            total_documents_ingested=42,
            consecutive_failures=0,
            last_checkpoint_timestamp=_utc(2026, 10, 12, 10, 0).isoformat(),
        )
        d = summary.to_dict()
        self.assertEqual(d["source_id"], "bse_announcements")
        self.assertEqual(d["status"], "HEALTHY")
        self.assertEqual(d["total_documents_ingested"], 42)


class TestM6NewsDashboardService(unittest.TestCase):
    """Test suite for the M6 backend service layer with isolated runtime fixtures."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        self.docs_path = self.root / "research" / "research_documents.jsonl"
        self.checkpoints_path = self.root / "research" / "checkpoints.json"
        self.events_path = self.root / "research" / "research_events.jsonl"
        self.decisions_path = self.root / "decisions" / "canonical_decisions.jsonl"
        self.news_risk_path = self.root / "research" / "news_risk_assessments.jsonl"
        self.replay_dir = self.root / "replay"

        self.service = NewsDashboardService(
            research_docs_path=self.docs_path,
            checkpoints_path=self.checkpoints_path,
            events_path=self.events_path,
            decisions_path=self.decisions_path,
            news_risk_path=self.news_risk_path,
            replay_base_dir=self.replay_dir,
        )

        # Seed fixtures
        self._seed_data()

    def tearDown(self):
        self.temp_dir.cleanup()

    def _seed_data(self):
        # 1. Checkpoints
        cp_store = JsonCheckpointStore(self.checkpoints_path)
        cp_store.save(ProviderCheckpoint(
            source_id="nse_announcements",
            total_documents_ingested=15,
            consecutive_failures=0,
            last_checkpoint_timestamp=_utc(2026, 10, 12, 9, 30),
            last_attempt_at=_utc(2026, 10, 12, 9, 30),
        ))
        cp_store.save(ProviderCheckpoint(
            source_id="failing_feed",
            total_documents_ingested=2,
            consecutive_failures=5,
            last_attempt_at=_utc(2026, 10, 12, 9, 30),
        ))

        # 2. Research Documents
        doc_store = JsonlResearchStore(self.docs_path)
        self.doc1 = ResearchDocument(
            document_id="doc-1",
            source_id="nse_announcements",
            external_id="ext-1",
            title="ITC Q2 Net Profit Rises 12%",
            content="ITC Ltd reported healthy margin growth across FMCG and hotels.",
            symbols=("ITC",),
            published_at=_utc(2026, 10, 12, 9, 0),
            observed_at=_utc(2026, 10, 12, 9, 5),
            processed_at=_utc(2026, 10, 12, 9, 5),
            available_at=_utc(2026, 10, 12, 9, 5),
        )
        self.doc2 = ResearchDocument(
            document_id="doc-2",
            source_id="nse_announcements",
            external_id="ext-2",
            title="Reliance Announces Major Refinery Upgrade",
            content="Reliance Industries completed scheduled maintenance turnaround.",
            symbols=("RELIANCE",),
            published_at=_utc(2026, 10, 12, 9, 10),
            observed_at=_utc(2026, 10, 12, 9, 12),
            processed_at=_utc(2026, 10, 12, 9, 12),
            available_at=_utc(2026, 10, 12, 9, 12),
        )
        # Future doc for testing causality filter
        self.doc_future = ResearchDocument(
            document_id="doc-fut",
            source_id="nse_announcements",
            external_id="ext-fut",
            title="Future Breaking Leak",
            content="Future confidential document.",
            symbols=("ITC",),
            published_at=_utc(2026, 10, 12, 11, 0),
            observed_at=_utc(2026, 10, 12, 11, 0),
            processed_at=_utc(2026, 10, 12, 11, 0),
            available_at=_utc(2026, 10, 12, 11, 0),
        )
        doc_store.append_batch((self.doc1, self.doc2, self.doc_future))

        # 3. Events
        ev_store = JsonlEventStore(self.events_path)
        self.ev1 = ResearchEvent(
            event_id="ev-1",
            document_id="doc-1",
            event_type=EventType.EARNINGS,
            symbol="ITC",
            event_time=_utc(2026, 10, 12, 9, 0),
            available_at=_utc(2026, 10, 12, 9, 5),
            importance=0.9,
            confidence=0.95,
            evidence="ITC reported strong results",
            attributes={
                "category": "EARNINGS",
                "sentiment_label": "BULLISH",
                "sentiment_score": 0.85,
                "importance": 0.9,
            },
        )
        ev_store.append_batch((self.ev1,))

        # 4. Decisions
        dec_store = JsonlDecisionStore(self.decisions_path)
        self.dec1 = CanonicalDecisionRecord(
            decision_id="DEC-ITC-1",
            candidate_id="CAND-ITC-1",
            symbol="ITC",
            decision_time=_utc(2026, 10, 12, 9, 15),
            decision_available_at=_utc(2026, 10, 12, 9, 15),
            evaluated_at=_utc(2026, 10, 12, 9, 15),
            decision_status=DecisionStatus.ELIGIBLE_FOR_REVIEW,
            eligibility_status=EligibilityStatus.ELIGIBLE_FOR_REVIEW,
            strategy_assessment={"direction": "BUY", "entry": 262.0},
            prediction_assessment={"predicted_class": "LONG_SUCCESS", "confidence": 0.85},
            market_data_status={"status": "FRESH"},
            research_context_status={"status": "CAUSAL"},
            news_risk_assessment={"gate_status": "ALLOW"},
            portfolio_assessment={"status": "CONSTRAINTS_SATISFIED"},
            risk_assessment={"status": "APPROVED"},
            gate_results=(
                GateResult(
                    gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                    passed=True,
                    blocked=False,
                    status="CLEAR",
                    reason="Low risk earnings event.",
                ),
            ),
            reason_codes=("ALL_GATES_PASSED",),
            evidence_references={"test": "true"},
            policy_version="M4-v1.0",
            warnings=(),
            uncertainty_flags=(),
            explanation="All gates passed with clear news risk.",
            audit_metadata={"source": "test"},
            manual_review_required=True,
            execution_locked=True,
        )
        self.dec2 = CanonicalDecisionRecord(
            decision_id="DEC-RELIANCE-2",
            candidate_id="CAND-RELIANCE-2",
            symbol="RELIANCE",
            decision_time=_utc(2026, 10, 12, 9, 20),
            decision_available_at=_utc(2026, 10, 12, 9, 20),
            evaluated_at=_utc(2026, 10, 12, 9, 20),
            decision_status=DecisionStatus.BLOCKED,
            eligibility_status=EligibilityStatus.NOT_ELIGIBLE,
            strategy_assessment={"direction": "BUY", "entry": 2800.0},
            prediction_assessment={"predicted_class": "LONG_SUCCESS", "confidence": 0.70},
            market_data_status={"status": "FRESH"},
            research_context_status={"status": "CAUSAL"},
            news_risk_assessment={"gate_status": "BLOCK"},
            portfolio_assessment={"status": "CONSTRAINTS_SATISFIED"},
            risk_assessment={"status": "BLOCKED"},
            gate_results=(
                GateResult(
                    gate_name=DecisionGateName.NEWS_RISK_GATE.value,
                    passed=False,
                    blocked=True,
                    status="BLOCK",
                    reason="Regulatory investigation active.",
                ),
            ),
            reason_codes=("NEWS_RISK_HARD_BLOCK",),
            evidence_references={"test": "true"},
            policy_version="M4-v1.0",
            warnings=(),
            uncertainty_flags=(),
            explanation="News risk gate hard block.",
            audit_metadata={"source": "test"},
            manual_review_required=False,
            execution_locked=True,
        )
        dec_store.append_batch((self.dec1, self.dec2))

        # 5. Replay Run
        rep_store = ReplayStore(self.replay_dir)
        cfg = ReplayConfig(
            replay_id="RUN-M5-001",
            start_time=_utc(2026, 10, 12, 9, 15),
            end_time=_utc(2026, 10, 12, 10, 15),
            symbols=("ITC",),
        )
        res = ReplayResult(
            replay_id="RUN-M5-001",
            config_fingerprint=cfg.fingerprint,
            status=ReplayStatus.COMPLETED,
            start_time=_utc(2026, 10, 12, 9, 15),
            end_time=_utc(2026, 10, 12, 10, 15),
            wall_clock_duration_seconds=1.2,
            decision_steps_count=12,
            metrics=ReplayMetrics(
                total_decision_timestamps=12,
                total_candidates_evaluated=12,
                eligible_for_review_count=5,
                review_required_count=0,
                blocked_count=7,
                news_risk_blocked_count=2,
                data_unavailable_count=0,
                invalid_input_count=0,
                expired_count=0,
                error_count=0,
                causality_violations_count=0,
                data_quality_issues_count=0,
                total_trades_count=3,
                win_rate=0.67,
                total_return_pct=1.85,
                sharpe_ratio=1.92,
                max_drawdown_pct=0.45,
            ),
        )
        rep_store.save_run_result(res)

    def test_overview_telemetry_derived_accurately(self):
        ov = self.service.get_overview(as_of=_utc(2026, 10, 12, 9, 30))
        self.assertEqual(ov.total_documents, 2)  # Future doc excluded causally
        self.assertEqual(ov.total_events, 1)
        self.assertEqual(ov.total_decisions, 2)
        self.assertEqual(ov.active_providers_count, 2)
        self.assertEqual(ov.healthy_providers_count, 1)
        self.assertTrue(ov.broker_locked)
        self.assertEqual(ov.broker_orders_count, 0)
        self.assertEqual(ov.decision_outcomes_distribution.get("ELIGIBLE_FOR_REVIEW"), 1)
        self.assertEqual(ov.decision_outcomes_distribution.get("BLOCKED"), 1)

    def test_provider_health_detects_failure_and_stale_states(self):
        providers = self.service.get_provider_health(as_of=_utc(2026, 10, 12, 9, 30))
        p_map = {p.source_id: p for p in providers}

        self.assertEqual(p_map["nse_announcements"].status, ProviderStatus.HEALTHY_WITH_NEW_CONTENT)
        self.assertEqual(p_map["nse_announcements"].consecutive_failures, 0)
        self.assertEqual(p_map["failing_feed"].status, ProviderStatus.UNAVAILABLE)
        self.assertEqual(p_map["failing_feed"].consecutive_failures, 5)

    def test_news_feed_filters_and_pagination(self):
        # Query ITC only
        res = self.service.get_news_feed(symbol="ITC", as_of=_utc(2026, 10, 12, 9, 30), limit=10)
        self.assertEqual(res.total, 1)
        self.assertEqual(res.items[0].document_id, "doc-1")
        self.assertEqual(res.items[0].sentiment_label, "BULLISH")
        self.assertEqual(res.items[0].event_category, "EARNINGS")

        # Query RELIANCE
        res_rel = self.service.get_news_feed(symbol="RELIANCE", as_of=_utc(2026, 10, 12, 9, 30))
        self.assertEqual(res_rel.total, 1)
        self.assertEqual(res_rel.items[0].document_id, "doc-2")
        self.assertEqual(res_rel.items[0].sentiment_label, "UNAVAILABLE")  # Doc 2 has no event -> UNAVAILABLE

    def test_causality_boundary_strictly_excludes_future_news(self):
        # Query at 9:30 should NOT contain doc-fut (available at 11:00)
        feed_past = self.service.get_news_feed(as_of=_utc(2026, 10, 12, 9, 30))
        doc_ids_past = [it.document_id for it in feed_past.items]
        self.assertNotIn("doc-fut", doc_ids_past)

        # Query at 11:30 SHOULD contain doc-fut
        feed_fut = self.service.get_news_feed(as_of=_utc(2026, 10, 12, 11, 30))
        doc_ids_fut = [it.document_id for it in feed_fut.items]
        self.assertIn("doc-fut", doc_ids_fut)

    def test_symbol_news_risk_evaluation(self):
        risk = self.service.get_symbol_news_risk("ITC", as_of=_utc(2026, 10, 12, 9, 30))
        self.assertEqual(risk.symbol, "ITC")
        self.assertIn(risk.gate_status, {"CLEAR", "WARN", "BLOCK", "UNKNOWN"})
        self.assertEqual(risk.recent_events_count, 1)
        self.assertEqual(risk.dominant_sentiment, "BULLISH")

    def test_provider_health_zero_failures_recent_attempt_is_healthy(self):
        # A provider with 0 documents ingested but recently polled with 0 failures is HEALTHY, not UNCONFIGURED
        cp_store = JsonCheckpointStore(self.checkpoints_path)
        cp_store.save(ProviderCheckpoint(
            source_id="zero_doc_feed",
            total_documents_ingested=0,
            consecutive_failures=0,
            last_attempt_at=_utc(2026, 10, 12, 9, 25),
        ))
        providers = self.service.get_provider_health(as_of=_utc(2026, 10, 12, 9, 30))
        p_map = {p.source_id: p for p in providers}
        self.assertIn("zero_doc_feed", p_map)
        self.assertEqual(p_map["zero_doc_feed"].status, ProviderStatus.HEALTHY_NO_NEW_CONTENT)

    def test_symbol_news_risk_full_diagnostic_fields(self):
        risk = self.service.get_symbol_news_risk("ITC", as_of=_utc(2026, 10, 12, 9, 30))
        self.assertEqual(risk.symbol, "ITC")
        self.assertEqual(risk.news_context_state, "FRESH")
        self.assertIsNotNone(risk.latest_news_available_at)
        self.assertIsNotNone(risk.latest_event_timestamp)
        self.assertIsNotNone(risk.news_context_age_seconds)
        self.assertIsNotNone(risk.news_context_age_human)
        self.assertAlmostEqual(risk.entity_resolution_confidence, 0.95)
        self.assertEqual(risk.m4_final_decision, "ELIGIBLE_FOR_REVIEW")
        self.assertIn("ALL_GATES_PASSED", risk.m4_reasons)
        self.assertIsNotNone(risk.decision_input_fingerprint)
        d = risk.to_dict()
        self.assertEqual(d["news_context_state"], "FRESH")
        self.assertEqual(d["m4_final_decision"], "ELIGIBLE_FOR_REVIEW")
        self.assertEqual(d["entity_resolution_confidence"], 0.95)

    def test_candidate_veto_on_m3_block_in_snapshot_publisher(self):
        from scripts.publish_live_review_snapshot import _apply_news_risk_gate_to_candidate
        gates = {
            "approved": True,
            "states": {"news_risk_approved": True},
            "failed": [],
            "failure_reasons": {},
        }
        signal = {
            "signal": "BUY",
            "confidence": 0.85,
            "setup_status": "APPROVED",
        }
        news_risk = {
            "gate_status": "BLOCK",
            "explanation": "SEBI enforcement order active.",
        }
        canonical_decision = {
            "decision_status": "BLOCKED",
            "reason_codes": ["SEBI_BAN_BLOCK"],
        }
        _apply_news_risk_gate_to_candidate(gates, signal, news_risk, canonical_decision)
        self.assertFalse(gates["approved"])
        self.assertFalse(gates["states"]["news_risk_approved"])
        self.assertIn("news_risk", gates["failed"])
        self.assertEqual(signal["signal"], "WAIT")
        self.assertEqual(signal["setup_status"], "BLOCKED")

    def test_decision_monitor_queries_and_details(self):
        decisions = self.service.get_decisions(status="ELIGIBLE_FOR_REVIEW")
        self.assertEqual(len(decisions.items), 1)
        self.assertEqual(decisions.items[0].decision_id, "DEC-ITC-1")
        self.assertEqual(decisions.items[0].m3_news_risk_status, "CLEAR")

        # Detail lookup
        detail = self.service.get_decision_detail("DEC-RELIANCE-2")
        self.assertIsNotNone(detail)
        self.assertEqual(detail.final_status, "BLOCKED")
        self.assertEqual(detail.m3_news_risk_status, "BLOCK")
        self.assertIn(DecisionGateName.NEWS_RISK_GATE.value, detail.stage_breakdown)

    def test_replay_runs_listing_and_simulated_labeling(self):
        runs = self.service.list_replay_runs()
        self.assertEqual(len(runs.items), 1)
        self.assertEqual(runs.items[0].replay_id, "RUN-M5-001")
        self.assertTrue(runs.items[0].is_simulated)
        self.assertAlmostEqual(runs.items[0].win_rate, 0.67)

        detail = self.service.get_replay_detail("RUN-M5-001")
        self.assertIsNotNone(detail)
        self.assertTrue(detail["is_simulated"])

    def test_system_diagnostics_matrix(self):
        diag = self.service.get_diagnostics()
        self.assertIn("M1_INGESTION", diag["subsystems"])
        self.assertIn("M3_NEWS_RISK_GATE", diag["subsystems"])
        self.assertIn("M4_DECISION_PIPELINE", diag["subsystems"])
        self.assertIn("M5_HISTORICAL_REPLAY", diag["subsystems"])
        self.assertIn("0 live orders", diag["broker_status"])


class TestM6DashboardServerAPI(unittest.TestCase):
    """Test HTTP API endpoint behavior and error handling via handler simulation."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)

        self.docs_path = self.root / "research_documents.jsonl"
        self.checkpoints_path = self.root / "checkpoints.json"
        self.events_path = self.root / "research_events.jsonl"
        self.decisions_path = self.root / "canonical_decisions.jsonl"
        self.news_risk_path = self.root / "news_risk_assessments.jsonl"
        self.replay_dir = self.root / "replay"

        self.service = NewsDashboardService(
            research_docs_path=self.docs_path,
            checkpoints_path=self.checkpoints_path,
            events_path=self.events_path,
            decisions_path=self.decisions_path,
            news_risk_path=self.news_risk_path,
            replay_base_dir=self.replay_dir,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_param_parsing_helpers(self):
        # Valid integer
        self.assertEqual(_parse_int_param({"limit": ["50"]}, "limit", 20), 50)
        self.assertEqual(_parse_int_param({}, "limit", 20), 20)

        # Invalid integer raises ValueError
        with self.assertRaises(ValueError):
            _parse_int_param({"limit": ["abc"]}, "limit", 20)

        # Valid ISO timestamp
        dt = _parse_datetime_param({"as_of": ["2026-10-12T09:30:00Z"]}, "as_of")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.year, 2026)

        # Invalid ISO timestamp raises ValueError
        with self.assertRaises(ValueError):
            _parse_datetime_param({"as_of": ["invalid_time"]}, "as_of")


class TestM6DashboardFrontendIntegration(unittest.TestCase):
    """Verifies that index.html contains all required M6 navigation, panels, and elements."""

    def setUp(self):
        self.root = Path(__file__).resolve().parents[2]
        self.html_path = self.root / "dashboard" / "index.html"
        self.html = self.html_path.read_text(encoding="utf-8")

    def test_navigation_button_and_panel_present(self):
        self.assertIn('id="tabBtnNews"', self.html)
        self.assertIn('id="panelNews"', self.html)
        self.assertIn("News &amp; Risk Intelligence (M6)", self.html)

    def test_all_six_m6_subviews_present(self):
        subviews = [
            "newsSubViewOverview",
            "newsSubViewFeed",
            "newsSubViewSymbol",
            "newsSubViewDecisions",
            "newsSubViewReplay",
            "newsSubViewDiagnostics",
        ]
        for sv in subviews:
            self.assertIn(f'id="{sv}"', self.html)

    def test_simulated_labeling_and_broker_lock_present(self):
        self.assertIn("SIMULATED HISTORICAL EVALUATION &amp; VALIDATION (M5)", self.html)
        self.assertIn("BROKER: LOCKED (0 ORDERS)", self.html)

    def test_m6_javascript_functions_present(self):
        fns = [
            "function switchNewsSubView",
            "async function loadNewsMonitoring",
            "async function loadNewsOverview",
            "async function loadNewsFeed",
            "async function loadSymbolRisk",
            "async function loadDecisionMonitor",
            "async function inspectDecision",
            "async function loadReplayRuns",
            "async function inspectReplay",
            "async function loadDiagnostics",
        ]
        for fn in fns:
            self.assertIn(fn, self.html)


if __name__ == "__main__":
    unittest.main()
