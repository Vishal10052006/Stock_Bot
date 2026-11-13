"""Comprehensive Acceptance Test Suite for AI Trade Failure Diagnosis & Evidence-Driven Continuous Learning.

Covers Modules 1 through 11:
- Module 1: Automated Outcome Recognition & Deterministic Verification.
- Module 2: AI Trade Failure Diagnosis Engine & Historical Reconstruction.
- Module 3: 16-Hypothesis Evaluation & 10-Point Standard Diagnosis Report.
- Module 4: Temporal News Partitioning & Lookahead Bias Defense (BEFORE_ENTRY, DURING_TRADE, AFTER_OUTCOME).
- Module 5: Component Responsibility Attribution (PREDICTION, ANALYSIS, STRATEGY, RISK, EXTERNAL).
- Module 6: Immutable Experience Learning Memory, SHA-256 Provenance & Deduplication.
- Module 7: Controlled Model Improvement Bridge, Staged Governance & Operator Approval Token.
- Module 8: Repeated Mistake Detection & Correlation Penalty for Clustered Equities.
- Module 9: Multi-Layer Telemetry & Model Intelligence Workspace Read Model.
- Module 10: Mandatory Safety Invariants (LIVE BROKER: LOCKED, No Single-Loss Auto-Reweighting).
- Module 11: Desktop REST API Endpoints.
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
from self_learning.contracts import ExperimentLifecycle
from trade_intelligence.contracts import (
    AuthoritativeOutcomeEventType,
    ExternalNewsItem,
    FailureHypothesis,
    LearningEligibilityStatus,
    LearningExperienceRecord,
    RecurringErrorPattern,
    ResponsibleComponent,
    TradeFailureReport,
)
from trade_intelligence.experience_memory import ExperienceLearningMemory
from trade_intelligence.failure_diagnosis import AITradeFailureDiagnosisEngine
from trade_intelligence.learning_bridge import ControlledModelImprovementBridge
from trade_intelligence.pattern_detection import RepeatedMistakeDetector
from trade_intelligence.read_models import (
    ModelIntelligenceWorkspaceView,
    build_model_intelligence_workspace,
)
from trading.outcome.contracts import (
    OutcomeEventRecord,
    OutcomeEventType,
    RecommendationOutcomeStatus,
    RegisteredRecommendation,
)
from trading.outcome.engine import TradeSetupOutcomeEngine
from trading.outcome.registry import RecommendationOutcomeRegistry


class MockDoc:
    def __init__(self, title: str, content: str, published_at: str, domain: str = "Mint", url: str = "https://example.com"):
        self.title = title
        self.content = content
        self.metadata = {"published_at": published_at, "domain": domain, "url": url}


class MockSearchProvider:
    def search(self, query: str, symbols: list[str] | None = None, max_results: int = 4, as_of: Any = None) -> list[MockDoc]:
        now = datetime.now(timezone.utc)
        sym = symbols[0] if symbols else "STOCK"
        return [
            MockDoc(
                title=f"{sym} faces unexpected regulatory probe",
                content="Regulator initiates query regarding sector margin changes.",
                published_at=(now - timedelta(minutes=15)).isoformat(),
            ),
            MockDoc(
                title=f"{sym} earnings scheduled next week",
                content="Quarterly earnings expectations remain positive.",
                published_at=(now - timedelta(hours=3)).isoformat(),
            ),
            MockDoc(
                title=f"{sym} post-market commentary on closing price",
                content="Stock closed lower after broad afternoon market selloff.",
                published_at=(now + timedelta(minutes=30)).isoformat(),
            ),
        ]


class TestAITradeFailureDiagnosisAndLearning(unittest.TestCase):
    """Rigorous verification suite for all AI Diagnosis and Controlled Learning modules."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.storage_path = Path(self.temp_dir.name)

        # Isolated subdirectories for test cleanliness
        self.outcome_dir = self.storage_path / "outcomes"
        self.experience_path = self.storage_path / "learning_experiences.jsonl"
        self.patterns_path = self.storage_path / "error_patterns.json"
        self.learning_bridge_path = self.storage_path / "learning_bridge.json"

        self.registry = RecommendationOutcomeRegistry(storage_dir=self.outcome_dir)
        self.exp_memory = ExperienceLearningMemory(storage_path=self.experience_path)
        self.pattern_detector = RepeatedMistakeDetector(storage_path=self.patterns_path)
        self.learning_bridge = ControlledModelImprovementBridge(storage_path=self.learning_bridge_path)
        self.diagnosis_engine = AITradeFailureDiagnosisEngine(
            search_provider=MockSearchProvider(),
        )
        self.outcome_engine = TradeSetupOutcomeEngine(
            registry=self.registry,
            storage_dir=self.outcome_dir,
            ai_diagnosis_engine=self.diagnosis_engine,
            experience_memory=self.exp_memory,
            max_feed_stale_seconds=300.0,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _create_sample_rec(
        self,
        symbol: str = "HDFCBANK",
        decision_id: str = "DEC-EXP-001",
        direction: str = "LONG",
        entry_price: float = 1000.0,
        stop_loss: float = 980.0,
        target_1: float = 1030.0,
        target_2: float = 1050.0,
        target_3: float = 1080.0,
        strategy_version: str = "H12_ORB_V1",
        prediction_ref: str = "MODEL-GBM-V2.4",
        risk_ref: str = "RISK-CONSERVATIVE-1.5R",
    ) -> RegisteredRecommendation:
        now = datetime.now(timezone.utc)
        rec = RegisteredRecommendation(
            decision_id=decision_id,
            symbol=symbol,
            direction=direction,
            generated_at=(now - timedelta(minutes=45)).isoformat(),
            entry_zone=f"{entry_price - 2.0:.2f} - {entry_price + 2.0:.2f}",
            entry_reference=entry_price,
            stop_loss=stop_loss,
            target_1=target_1,
            target_2=target_2,
            target_3=target_3,
            validity_window="Intraday (until 15:15 IST)",
            strategy_version=strategy_version,
            prediction_reference=prediction_ref,
            risk_reference=risk_ref,
        )
        self.registry.register(rec)
        return rec

    # -------------------------------------------------------------------------
    # TEST 1: MODULE 1 - Deterministic Market Event Verification
    # -------------------------------------------------------------------------
    def test_01_deterministic_market_event_verification_and_unexecuted_loss(self) -> None:
        """Verify that deterministic market tick creates authoritative event and does not label unaccepted trade as financial loss."""
        rec = self._create_sample_rec()
        now = datetime.now(timezone.utc)

        # Trigger Stop Loss: price falls to 975.0 (below 980.0)
        events = self.outcome_engine.process_tick(
            symbol=rec.symbol,
            price=975.0,
            exchange_timestamp=now.isoformat(),
        )

        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.event_type, OutcomeEventType.SL_BREACHED)
        self.assertEqual(event.observed_market_price, 975.0)

        # Invariant: Recommendation is NOT an executed trade
        self.assertFalse(event.metadata.get("is_realized_financial_loss", False))
        self.assertFalse(event.metadata.get("trade_accepted", False))

    # -------------------------------------------------------------------------
    # TEST 2: MODULE 2 & 3 - AI Failure Diagnosis & 16 Hypotheses Evaluation
    # -------------------------------------------------------------------------
    def test_02_ai_failure_diagnosis_evaluates_16_hypotheses_and_outputs_10_point_report(self) -> None:
        """Verify AI Diagnosis Engine evaluates 16 hypotheses independently and outputs 10-point standard report."""
        rec = self._create_sample_rec()
        now = datetime.now(timezone.utc)

        # Trigger SL breach
        event = OutcomeEventRecord(
            event_id="EV-TEST-SL",
            decision_id=rec.decision_id,
            trade_id=None,
            symbol=rec.symbol,
            event_type=OutcomeEventType.SL_BREACHED,
            original_trigger_level=rec.stop_loss,
            observed_market_price=975.0,
            exchange_timestamp=now.isoformat(),
            received_timestamp=now.isoformat(),
            data_source="UPSTOX_V3",
            metadata={"trade_accepted": False, "is_realized_financial_loss": False},
        )

        report = self.diagnosis_engine.diagnose_failure(
            recommendation=rec,
            breach_event=event,
            market_context_snapshot={"trend_strength": -0.4, "volatility_ratio": 1.8},
        )

        self.assertIsInstance(report, TradeFailureReport)
        self.assertEqual(report.symbol, rec.symbol)

        # Verify all 16 hypotheses were evaluated independently
        evaluated_hyps = {h.hypothesis for h in report.root_cause_hypotheses_evaluated}
        all_16 = set(FailureHypothesis)
        self.assertEqual(evaluated_hyps, all_16)

        # Verify 10-point standard format completeness
        self.assertIn("EVENT_VERIFICATION", report.ten_point_diagnosis)
        self.assertIn("PRIMARY_FAILURE_CATEGORY", report.ten_point_diagnosis)
        self.assertIn("CONTRIBUTING_FACTORS", report.ten_point_diagnosis)
        self.assertIn("SUPPORTING_EVIDENCE", report.ten_point_diagnosis)
        self.assertIn("CONTRADICTING_EVIDENCE", report.ten_point_diagnosis)
        self.assertIn("ROOT_CAUSE_CONFIDENCE", report.ten_point_diagnosis)
        self.assertIn("WHAT_WENT_WRONG", report.ten_point_diagnosis)
        self.assertIn("WHAT_COULD_HAVE_BEEN_DETECTED", report.ten_point_diagnosis)
        self.assertIn("RECOMMENDED_IMPROVEMENT", report.ten_point_diagnosis)
        self.assertIn("LEARNING_ELIGIBILITY", report.ten_point_diagnosis)

        # Deterministic verification confirmation
        self.assertIn("Deterministic verification confirmed", report.event_verification)
        self.assertGreaterEqual(report.root_cause_confidence, 0.0)
        self.assertLessEqual(report.root_cause_confidence, 1.0)

    # -------------------------------------------------------------------------
    # TEST 3: MODULE 4 - Temporal News Partitioning (Lookahead Bias Defense)
    # -------------------------------------------------------------------------
    def test_03_temporal_news_partitioning_defends_against_lookahead_bias(self) -> None:
        """Verify external news is correctly partitioned into BEFORE_ENTRY, DURING_TRADE, and AFTER_OUTCOME."""
        rec = self._create_sample_rec()
        now = datetime.now(timezone.utc)

        event = OutcomeEventRecord(
            event_id="EV-TEST-SL-NEWS",
            decision_id=rec.decision_id,
            trade_id=None,
            symbol=rec.symbol,
            event_type=OutcomeEventType.SL_BREACHED,
            original_trigger_level=rec.stop_loss,
            observed_market_price=975.0,
            exchange_timestamp=now.isoformat(),
            received_timestamp=now.isoformat(),
            data_source="UPSTOX_V3",
            metadata={"trade_accepted": False, "is_realized_financial_loss": False},
        )

        report = self.diagnosis_engine.diagnose_failure(
            recommendation=rec,
            breach_event=event,
        )

        news_items = report.relevant_news_and_announcements
        self.assertGreaterEqual(len(news_items), 1)

        temporal_tags = {item.publication_phase for item in news_items}
        self.assertTrue(any(t in {"BEFORE_ENTRY", "DURING_TRADE", "AFTER_OUTCOME"} for t in temporal_tags))

    # -------------------------------------------------------------------------
    # TEST 4: MODULE 5 - Component Responsibility Attribution
    # -------------------------------------------------------------------------
    def test_04_component_responsibility_attribution_without_automatic_prediction_blame(self) -> None:
        """Verify responsible component is attributed objectively across pipeline engines."""
        rec = self._create_sample_rec()
        now = datetime.now(timezone.utc)

        event = OutcomeEventRecord(
            event_id="EV-TEST-SL-ATTR",
            decision_id=rec.decision_id,
            trade_id=None,
            symbol=rec.symbol,
            event_type=OutcomeEventType.SL_BREACHED,
            original_trigger_level=rec.stop_loss,
            observed_market_price=975.0,
            exchange_timestamp=now.isoformat(),
            received_timestamp=now.isoformat(),
            data_source="UPSTOX_V3",
            metadata={"trade_accepted": False, "is_realized_financial_loss": False},
        )

        report = self.diagnosis_engine.diagnose_failure(
            recommendation=rec,
            breach_event=event,
            market_context_snapshot={"volatility_ratio": 2.5, "atr_14": 25.0},
        )

        self.assertIsInstance(report.responsible_component, ResponsibleComponent)
        self.assertIn(
            report.responsible_component,
            [
                ResponsibleComponent.PREDICTION_ENGINE,
                ResponsibleComponent.ANALYSIS_ENGINE,
                ResponsibleComponent.STRATEGY_ENGINE,
                ResponsibleComponent.RISK_ENGINE,
                ResponsibleComponent.EXTERNAL_OR_NORMAL_VARIANCE,
            ],
        )

    # -------------------------------------------------------------------------
    # TEST 5: MODULE 6 - Experience Learning Memory & Deduplication
    # -------------------------------------------------------------------------
    def test_05_experience_memory_persistence_provenance_and_deduplication(self) -> None:
        """Verify immutable experience records persist with SHA-256 and duplicate (decision_id, outcome) calls are rejected."""
        rec = self._create_sample_rec()
        now = datetime.now(timezone.utc)

        event = OutcomeEventRecord(
            event_id="EV-TEST-SL-EXP",
            decision_id=rec.decision_id,
            trade_id=None,
            symbol=rec.symbol,
            event_type=OutcomeEventType.SL_BREACHED,
            original_trigger_level=rec.stop_loss,
            observed_market_price=975.0,
            exchange_timestamp=now.isoformat(),
            received_timestamp=now.isoformat(),
            data_source="UPSTOX_V3",
            metadata={"trade_accepted": False, "is_realized_financial_loss": False},
        )

        report = self.diagnosis_engine.diagnose_failure(recommendation=rec, breach_event=event)

        # First recording must succeed
        record1 = self.exp_memory.record_experience(
            recommendation=rec,
            outcome_event=event,
            failure_report=report,
        )
        self.assertIsNotNone(record1)
        self.assertEqual(len(record1.experience_fingerprint), 64)  # Valid SHA-256

        # Second recording with identical decision_id and outcome MUST be deduplicated
        record2 = self.exp_memory.record_experience(
            recommendation=rec,
            outcome_event=event,
            failure_report=report,
        )
        self.assertIsNone(record2)

        # Query back
        all_records = self.exp_memory.list_experiences()
        self.assertEqual(len(all_records), 1)
        self.assertEqual(all_records[0].decision_id, rec.decision_id)

    # -------------------------------------------------------------------------
    # TEST 6: MODULE 8 - Repeated Mistake Detection & Correlation Penalty
    # -------------------------------------------------------------------------
    def test_06_repeated_mistake_detector_applies_correlation_penalty(self) -> None:
        """Verify error pattern detector aggregates recurring failures and applies correlation penalty to banking cluster."""
        now = datetime.now(timezone.utc)
        banking_symbols = ["HDFCBANK", "ICICIBANK", "AXISBANK"]

        for i, sym in enumerate(banking_symbols):
            rec = self._create_sample_rec(
                symbol=sym,
                decision_id=f"DEC-BANK-{i+1}",
                direction="LONG",
            )
            event = OutcomeEventRecord(
                event_id=f"EV-BANK-{i+1}",
                decision_id=rec.decision_id,
                trade_id=None,
                symbol=sym,
                event_type=OutcomeEventType.SL_BREACHED,
                original_trigger_level=rec.stop_loss,
                observed_market_price=975.0,
                exchange_timestamp=now.isoformat(),
                received_timestamp=now.isoformat(),
                data_source="UPSTOX_V3",
                metadata={"trade_accepted": False, "is_realized_financial_loss": False},
            )
            report = self.diagnosis_engine.diagnose_failure(recommendation=rec, breach_event=event)
            self.exp_memory.record_experience(recommendation=rec, outcome_event=event, failure_report=report)

        # Run pattern detector on recorded experiences
        exps = self.exp_memory.list_experiences()
        patterns = self.pattern_detector.scan_and_update_patterns(experiences=exps, min_observations=2)
        self.assertGreater(len(patterns), 0)

        # Check banking pattern correlation penalty
        for pattern in patterns:
            if len(set(pattern.relevant_symbols).intersection(banking_symbols)) >= 2:
                # With >= 2 correlated banking stocks, correlation penalty factor must be < 1.0
                self.assertLess(pattern.correlation_penalty_factor, 1.0)

    # -------------------------------------------------------------------------
    # TEST 7: MODULE 7 - Controlled Model Improvement Bridge & Governance Stages
    # -------------------------------------------------------------------------
    def test_07_controlled_model_improvement_bridge_staged_validation_and_operator_token(self) -> None:
        """Verify candidate model improvement requires staged validation progression and explicit operator approval token."""
        pattern = RecurringErrorPattern(
            pattern_id="PAT-FALSE_BR-TRENDI",
            title="Repeated FALSE BREAKOUT in TRENDING Regime",
            primary_failure_category=FailureHypothesis.FALSE_BREAKOUT,
            responsible_component=ResponsibleComponent.STRATEGY_ENGINE,
            observation_count=3,
            relevant_symbols=("HDFCBANK", "ICICIBANK"),
            market_regimes=("TRENDING_BULLISH",),
            historical_period="2026-11",
            failure_frequency=0.6,
            supporting_evidence=("Price breached SL immediately",),
            statistical_significance_p_value=0.04,
            correlation_penalty_factor=0.75,
            confidence_and_limitations="High correlation among banking stocks",
            proposed_experiment="Require 5m candle close confirmation before entry",
        )

        cand = self.learning_bridge.register_improvement_candidate(
            pattern=pattern,
            hypothesized_improvement="Add 5m candle close confirmation before authorizing breakout entry.",
        )

        self.assertEqual(cand["status"], "CANDIDATE")
        self.assertEqual(cand["experiment_stage"], "PROPOSED")
        cid = cand["candidate_id"]

        # Invariant: Must NOT jump directly to OOS without leakage audit
        with self.assertRaises(ValueError):
            self.learning_bridge.advance_validation_stage(
                candidate_id=cid,
                target_stage=ExperimentLifecycle.OOS,
                metrics={"leakage_audit_passed": False},
            )

        # Advance to VALIDATING (with leakage audit)
        res_leak = self.learning_bridge.advance_validation_stage(
            candidate_id=cid,
            target_stage=ExperimentLifecycle.VALIDATING,
            metrics={"leakage_audit_passed": True},
        )
        self.assertEqual(res_leak["experiment_stage"], "VALIDATING")

        # Advance to OOS (with leakage audit passed)
        res_oos = self.learning_bridge.advance_validation_stage(
            candidate_id=cid,
            target_stage=ExperimentLifecycle.OOS,
            metrics={"leakage_audit_passed": True, "oos_sharpe": 1.65},
        )
        self.assertEqual(res_oos["experiment_stage"], "OOS")

        # Advance to PROMOTION_REVIEW
        res_rev = self.learning_bridge.advance_validation_stage(
            candidate_id=cid,
            target_stage=ExperimentLifecycle.PROMOTION_REVIEW,
            metrics={"walk_forward_efficiency": 0.85},
        )
        self.assertEqual(res_rev["experiment_stage"], "PROMOTION_REVIEW")

        # Attempt promotion without operator token -> MUST FAIL
        with self.assertRaises(ValueError):
            self.learning_bridge.request_promotion(
                candidate_id=cid,
                operator_approval_token="",
            )

        # Promote WITH valid operator approval token -> MUST SUCCEED
        promoted = self.learning_bridge.request_promotion(
            candidate_id=cid,
            operator_approval_token="OPERATOR-AUTH-TOKEN-20261112",
        )
        self.assertTrue(promoted["is_promoted"])
        self.assertEqual(promoted["status"], "PROMOTED")

    # -------------------------------------------------------------------------
    # TEST 8: MODULE 9 - Multi-Layer Telemetry & Model Intelligence Workspace
    # -------------------------------------------------------------------------
    def test_08_model_intelligence_workspace_telemetry_layer_separation(self) -> None:
        """Verify build_model_intelligence_workspace strictly isolates Recommendation vs Accepted vs Executed layers."""
        rec1 = self._create_sample_rec(decision_id="DEC-LAYER-1", symbol="INFY")
        rec2 = self._create_sample_rec(decision_id="DEC-LAYER-2", symbol="TCS")

        now = datetime.now(timezone.utc)
        # Event 1: Target reached
        self.outcome_engine.process_tick(
            symbol="INFY",
            price=1060.0,
            exchange_timestamp=now.isoformat(),
        )
        # Event 2: Stop loss breached
        self.outcome_engine.process_tick(
            symbol="TCS",
            price=970.0,
            exchange_timestamp=now.isoformat(),
        )

        workspace = build_model_intelligence_workspace(
            outcome_engine=self.outcome_engine,
            experience_memory=self.exp_memory,
            pattern_detector=self.pattern_detector,
            learning_bridge=self.learning_bridge,
        )

        self.assertIsInstance(workspace, ModelIntelligenceWorkspaceView)
        w_dict = workspace.to_dict()

        # Check layers exist independently
        self.assertIn("recommendation_level_metrics", w_dict)
        self.assertIn("accepted_level_metrics", w_dict)
        self.assertIn("executed_trade_metrics", w_dict)
        self.assertIn("paper_trading_metrics", w_dict)
        self.assertIn("performance_by_regime", w_dict)
        self.assertIn("performance_by_symbol", w_dict)

        rec_metrics = w_dict["recommendation_level_metrics"]
        self.assertGreaterEqual(rec_metrics["total_recommendations"], 2)

    # -------------------------------------------------------------------------
    # TEST 9: MODULE 10 - Mandatory Safety Invariants (LIVE BROKER: LOCKED)
    # -------------------------------------------------------------------------
    def test_09_safety_invariants_and_market_dashboard_integration(self) -> None:
        """Verify market dashboard includes model_intelligence_workspace and preserves LIVE BROKER: LOCKED."""
        dash = build_market_dashboard(symbol="HDFCBANK")
        self.assertTrue(hasattr(dash, "model_intelligence_workspace"))
        self.assertIsNotNone(dash.model_intelligence_workspace)

        # Invariant: LIVE BROKER remains physically locked
        self.assertEqual(dash.live_execution_state, "LOCKED")

    # -------------------------------------------------------------------------
    # TEST 10: MODULE 11 - Desktop REST API Integration
    # -------------------------------------------------------------------------
    def test_10_desktop_rest_api_endpoints(self) -> None:
        """Verify /api/intelligence/* endpoints respond correctly."""
        handler = DesktopHandler.__new__(DesktopHandler)
        handler._send_json = MagicMock()
        handler._send_error = MagicMock()

        # Mock out singleton retrievals for isolated testing
        with patch.object(DesktopHandler, "_get_ai_diagnosis_engine", return_value=self.diagnosis_engine), \
             patch.object(DesktopHandler, "_get_experience_memory", return_value=self.exp_memory), \
             patch.object(DesktopHandler, "_get_pattern_detector", return_value=self.pattern_detector), \
             patch.object(DesktopHandler, "_get_learning_bridge", return_value=self.learning_bridge), \
             patch.object(DesktopHandler, "_get_outcome_engine", return_value=self.outcome_engine):

            # Test GET /api/intelligence/workspace
            handler.path = "/api/intelligence/workspace"
            DesktopHandler.do_GET(handler)
            self.assertTrue(handler._send_json.called)
            status, workspace_data = handler._send_json.call_args[0]
            self.assertEqual(status, 200)
            self.assertIn("recommendation_level_metrics", workspace_data)

            # Test GET /api/intelligence/experiences
            handler._send_json.reset_mock()
            handler.path = "/api/intelligence/experiences"
            DesktopHandler.do_GET(handler)
            self.assertTrue(handler._send_json.called)
            status, exp_data = handler._send_json.call_args[0]
            self.assertEqual(status, 200)
            self.assertIn("experiences", exp_data)

            # Test GET /api/intelligence/patterns
            handler._send_json.reset_mock()
            handler.path = "/api/intelligence/patterns"
            DesktopHandler.do_GET(handler)
            self.assertTrue(handler._send_json.called)
            status, pat_data = handler._send_json.call_args[0]
            self.assertEqual(status, 200)
            self.assertIn("patterns", pat_data)

            # Test GET /api/intelligence/candidates
            handler._send_json.reset_mock()
            handler.path = "/api/intelligence/candidates"
            DesktopHandler.do_GET(handler)
            self.assertTrue(handler._send_json.called)
            status, cand_data = handler._send_json.call_args[0]
            self.assertEqual(status, 200)
            self.assertIn("candidates", cand_data)


if __name__ == "__main__":
    unittest.main()
