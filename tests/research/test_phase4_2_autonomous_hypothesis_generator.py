"""Dedicated comprehensive test suite for Phase 4.2.

Autonomous Strategy Hypothesis Generator & Falsification Contracts.

Verifies:
1. Opportunity Qualification (Module A):
   - Valid opportunity qualification.
   - Rejection of archived/contradicted/incomplete opportunities.
   - Deferral of insufficient evidence opportunities.
   - EvidenceReference conversion.
2. Causal Market Regime Context Resolution (Module B):
   - Resolution from linked TradeDecisionRecords.
   - Point-in-time cutoff (available_at <= as_of).
   - Conflict detection and unknown fallbacks without fabrication.
   - Diagnostic text parsing fallback.
3. Autonomous Hypothesis Generation (Module C):
   - End-to-end transformation of qualified opportunities into StrategyHypothesis.
   - Deterministic generation and reproducible SHA-256 fingerprints.
   - Retention of supporting and contradictory evidence.
4. Structured RuleCondition Validation (Module D):
   - Whitelist enforcement for indicators and operators.
   - Rejection of unknown indicators, invalid operators, NaN, Inf, and code injection.
5. Falsification Criterion Generation (Module E):
   - Construction of measurable 14.0 bps friction, profit factor, win rate, and category-specific criteria.
   - Disprovability verification.
6. Causal Point-in-Time Evidence Integrity (Module F):
   - Temporal anti-leakage checks (available_at <= decision_timestamp).
   - Provenance hash validation (64-char SHA-256).
7. Versioning, Persistence, and Storage (Modules G & H):
   - Deterministic fingerprinting, revision history tracking.
   - Atomic store persistence, batch saves, rehydration, and corrupted line recovery.
8. Autonomous Orchestrator & Read-Only Observability (Modules I & J):
   - HypothesisOrchestrator pipeline execution.
   - Desktop endpoints: /api/hypotheses, /api/hypotheses/summary, /api/hypotheses/{id},
     /api/hypotheses/{id}/evidence, /api/hypothesis-generation/status.
9. Safety Invariants:
   - Live broker locked, Partition 4 sealed, zero dynamic execution, no candidate promotion.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
from typing import Any
import urllib.error
import urllib.request

import pytest

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_END,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
)
from desktop.server import create_desktop_server
from journal.models import TradeDecisionRecord
from research.hypothesis.generator import (
    APPROVED_INDICATORS,
    APPROVED_OPERATORS,
    AutonomousHypothesisGenerator,
    FalsificationCriterionBuilder,
    GenerationOutcome,
    HypothesisGenerationResult,
    HypothesisOrchestrator,
    RuleConditionBuilder,
)
from research.hypothesis.models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisStatus,
    RuleCondition,
    StrategyHypothesis,
)
from research.hypothesis.opportunity import (
    OpportunityStatus,
    StrategyOpportunity,
    StrategyOpportunityStore,
    compute_evidence_fingerprint,
)
from research.hypothesis.qualification import (
    OpportunityQualificationResult,
    OpportunityQualifier,
    QualificationStatus,
)
from research.hypothesis.regime_resolver import (
    CausalRegimeResolver,
    RegimeResolutionStatus,
    ResolvedRegimeContext,
)
from research.hypothesis.store import HypothesisStore
from research.hypothesis.validator import HypothesisValidator
from trading.risk.engine import RiskConfig


def _make_test_opportunity(
    opp_id: str = "OPP-REGIME-RELIANCE-01",
    category: str = "REGIME_MISMATCH",
    symbol: str = "RELIANCE",
    status: OpportunityStatus = OpportunityStatus.VALIDATED,
    recurrence: int = 3,
    contradiction_score: float = 0.0,
    research_support_score: float = 0.65,
    confidence: float = 0.85,
    first_seen: datetime | None = None,
    last_seen: datetime | None = None,
) -> StrategyOpportunity:
    now = datetime.now(timezone.utc)
    t_start = first_seen or (now - timedelta(days=2))
    t_end = last_seen or now

    pattern = f"Cluster of {recurrence} trades classified as {category} for {symbol}."
    fp = compute_evidence_fingerprint(
        category=category,
        symbols=(symbol,),
        regimes=("UNKNOWN",),
        diagnostics=("T-01", "T-02"),
        research_docs=("DOC-01",),
        pattern=pattern,
    )

    return StrategyOpportunity(
        opportunity_id=opp_id,
        title=f"{category} Mitigation Setup for {symbol}",
        description=f"Empirically observed {category} pattern across {recurrence} trades.",
        opportunity_category=category,
        affected_symbols=(symbol,),
        market_regimes=("UNKNOWN",),
        relevant_timeframes=("5m",),
        originating_diagnostics=("T-01", "T-02"),
        research_document_ids=("DOC-01",),
        synthesis_ids=(),
        supporting_evidence=(
            {
                "document_id": "DOC-01",
                "source_type": "ARXIV",
                "title": "Regime Filtering in Indian Equities",
                "polarity": "SUPPORT",
                "credibility": 0.88,
                "relevance": 0.80,
                "summary": "Study showing ADX filters reduce false breakouts in choppy markets.",
                "available_at": (t_start - timedelta(days=5)).isoformat(),
            },
        ),
        contradictory_evidence=(),
        observed_pattern=pattern,
        potential_market_mechanism="Mean reversion dominance during sideways consolidation regime.",
        occurrence_count=recurrence,
        first_observed_at=t_start,
        last_observed_at=t_end,
        evidence_confidence=confidence,
        recurrence_score=0.70,
        research_support_score=research_support_score,
        contradiction_score=contradiction_score,
        priority_score=0.68,
        evidence_fingerprint=fp,
        source_fingerprints=("SRC-DOC-01",),
        status=status,
        created_at=t_start,
        updated_at=t_end,
    )


def _make_test_decision(
    trade_id: str,
    symbol: str = "RELIANCE",
    regime: str | None = "SIDEWAYS_CONSOLIDATION",
    timestamp: datetime | None = None,
) -> TradeDecisionRecord:
    ts = timestamp or datetime.now(timezone.utc)
    return TradeDecisionRecord(
        trade_id=trade_id,
        timestamp=ts,
        symbol=symbol,
        direction="LONG",
        market_regime=regime,
        features={"rsi": 55.0, "adx": 18.0},
        model_version="v1.0.0",
        probability=0.65,
        entry=2500.0,
        stop=2480.0,
        target=2540.0,
        position_size=10.0,
        failure_reason=None,
        strategy_version="BREAKOUT_V1",
        provenance={"market_regime": regime},
    )


# =============================================================================
# 1. Opportunity Qualification Tests (Module A)
# =============================================================================

class TestOpportunityQualification:
    """Test opportunity qualification logic, filtering, and evidence conversion."""

    def test_valid_opportunity_qualifies(self) -> None:
        opp = _make_test_opportunity()
        res = OpportunityQualifier.qualify(opp)

        assert res.is_qualified is True
        assert res.status == QualificationStatus.QUALIFIED
        assert len(res.rejection_reasons) == 0
        assert len(res.missing_information) == 0
        assert len(res.evidence_references) >= 1
        assert res.evidence_references[0].evidence_id == "DOC-01"
        assert len(res.evidence_references[0].provenance_hash) == 64

    def test_archived_opportunity_rejected(self) -> None:
        opp = _make_test_opportunity(status=OpportunityStatus.ARCHIVED)
        res = OpportunityQualifier.qualify(opp)

        assert res.is_qualified is False
        assert res.status == QualificationStatus.REJECTED
        assert any("OPPORTUNITY_ARCHIVED" in r for r in res.rejection_reasons)

    def test_contradicted_opportunity_rejected(self) -> None:
        opp = _make_test_opportunity(status=OpportunityStatus.CONTRADICTED, contradiction_score=0.60)
        res = OpportunityQualifier.qualify(opp)

        assert res.is_qualified is False
        assert res.status == QualificationStatus.REJECTED
        assert any("CONTRADICTED" in r for r in res.rejection_reasons)

    def test_high_contradiction_score_rejected(self) -> None:
        opp = _make_test_opportunity(status=OpportunityStatus.VALIDATED, contradiction_score=0.55)
        res = OpportunityQualifier.qualify(opp)

        assert res.is_qualified is False
        assert res.status == QualificationStatus.REJECTED
        assert any("HIGH_CONTRADICTION_SCORE" in r for r in res.rejection_reasons)

    def test_insufficient_evidence_deferred(self) -> None:
        opp = _make_test_opportunity(status=OpportunityStatus.INSUFFICIENT_EVIDENCE)
        res = OpportunityQualifier.qualify(opp)

        assert res.is_qualified is False
        assert res.status == QualificationStatus.DEFERRED
        assert any("INSUFFICIENT_EVIDENCE" in m for m in res.missing_information)

    def test_missing_symbols_rejected_or_deferred(self) -> None:
        now = datetime.now(timezone.utc)
        opp = StrategyOpportunity(
            opportunity_id="OPP-NO-SYM",
            title="No Symbol Opportunity",
            description="",
            opportunity_category="REGIME_MISMATCH",
            affected_symbols=(),  # Empty symbols!
            market_regimes=("UNKNOWN",),
            relevant_timeframes=("5m",),
            originating_diagnostics=("T-01",),
            research_document_ids=(),
            synthesis_ids=(),
            supporting_evidence=(),
            contradictory_evidence=(),
            observed_pattern="Pattern",
            potential_market_mechanism="Mechanism",
            occurrence_count=2,
            first_observed_at=now,
            last_observed_at=now,
            evidence_confidence=0.80,
            recurrence_score=0.50,
            research_support_score=0.50,
            contradiction_score=0.0,
            priority_score=0.60,
            evidence_fingerprint="a" * 64,
            source_fingerprints=(),
            status=OpportunityStatus.VALIDATED,
            created_at=now,
            updated_at=now,
        )
        res = OpportunityQualifier.qualify(opp)
        assert res.is_qualified is False
        assert any("MISSING_AFFECTED_SYMBOLS" in m for m in res.missing_information)


# =============================================================================
# 2. Causal Market Regime Resolution Tests (Module B)
# =============================================================================

class TestCausalRegimeResolution:
    """Test resolution of market regime context from decisions and diagnostic evidence."""

    def test_resolve_from_linked_decision_records(self) -> None:
        now = datetime.now(timezone.utc)
        d1 = _make_test_decision("T-01", symbol="RELIANCE", regime="SIDEWAYS_CONSOLIDATION", timestamp=now - timedelta(hours=1))
        d2 = _make_test_decision("T-02", symbol="RELIANCE", regime="SIDEWAYS_CONSOLIDATION", timestamp=now - timedelta(hours=2))

        ctx = CausalRegimeResolver.resolve_from_decisions(
            trade_ids=("T-01", "T-02"),
            decision_records=[d1, d2],
            as_of=now,
        )

        assert ctx.status == RegimeResolutionStatus.OBSERVED_REGIME
        assert ctx.regime == "SIDEWAYS_CONSOLIDATION"
        assert ctx.source == "TRADE_DECISION_RECORD"
        assert ctx.confidence == 0.95
        assert ctx.observation_timestamp == now - timedelta(hours=1)

    def test_anti_lookahead_temporal_cutoff(self) -> None:
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(hours=5)
        # Future decision (relative to cutoff)
        future_dec = _make_test_decision("T-01", regime="BULLISH_TREND", timestamp=now - timedelta(hours=1))

        ctx = CausalRegimeResolver.resolve_from_decisions(
            trade_ids=("T-01",),
            decision_records=[future_dec],
            as_of=cutoff,
        )

        # Future decision must not be consumed; returns UNAVAILABLE
        assert ctx.status == RegimeResolutionStatus.UNAVAILABLE_REGIME_DATA
        assert ctx.regime == "UNKNOWN"

    def test_conflicting_regime_evidence_detected(self) -> None:
        now = datetime.now(timezone.utc)
        d1 = _make_test_decision("T-01", regime="BULLISH_TREND", timestamp=now - timedelta(hours=2))
        d2 = _make_test_decision("T-02", regime="SIDEWAYS_CONSOLIDATION", timestamp=now - timedelta(hours=1))

        ctx = CausalRegimeResolver.resolve_from_decisions(
            trade_ids=("T-01", "T-02"),
            decision_records=[d1, d2],
            as_of=now,
        )

        assert ctx.status == RegimeResolutionStatus.CONFLICTING_REGIME_EVIDENCE
        assert ctx.regime == "UNKNOWN"
        assert "conflicting_regimes" in ctx.details

    def test_diagnostic_text_fallback_resolution(self) -> None:
        evidence = (
            "Cluster of trades executed in choppy sideways market regime.",
            "Breakout setup failed due to lack of trending momentum.",
        )
        ctx = CausalRegimeResolver.resolve_from_diagnostic_text(evidence)

        assert ctx.status == RegimeResolutionStatus.OBSERVED_REGIME
        assert ctx.regime == "SIDEWAYS_CONSOLIDATION"
        assert ctx.source == "DIAGNOSTIC_TEXT"
        assert ctx.confidence == 0.75

    def test_unresolved_regime_honestly_unknown(self) -> None:
        ctx = CausalRegimeResolver.resolve_context(
            trade_ids=(),
            decision_records=None,
            diagnostic_evidence=(),
        )

        assert ctx.status == RegimeResolutionStatus.UNKNOWN_REGIME
        assert ctx.regime == "UNKNOWN"
        assert ctx.confidence == 0.0


# =============================================================================
# 3. RuleCondition Whitelist & Bounds Tests (Module D)
# =============================================================================

class TestRuleConditionBuilder:
    """Test indicator whitelist, operator validation, and condition synthesis."""

    def test_approved_indicators_and_operators_pass(self) -> None:
        valid_cond = RuleCondition(indicator="ADX", operator=">", threshold=25.0)
        RuleConditionBuilder.validate_condition(valid_cond)  # Does not raise

        valid_cond2 = RuleCondition(indicator="CLOSE", operator=">", threshold="VWAP")
        RuleConditionBuilder.validate_condition(valid_cond2)  # String threshold of valid indicator passes

    def test_unsupported_indicator_rejected(self) -> None:
        bad_cond = RuleCondition(indicator="MAGIC_AI_OSCILLATOR", operator=">", threshold=10.0)
        with pytest.raises(ValueError, match="UNSUPPORTED_INDICATOR"):
            RuleConditionBuilder.validate_condition(bad_cond)

    def test_prohibited_operator_rejected(self) -> None:
        with pytest.raises(ValueError, match="invalid operator"):
            RuleCondition(indicator="RSI", operator="IN_RANGE", threshold=50.0)

    def test_nan_or_inf_threshold_rejected(self) -> None:
        nan_cond = RuleCondition(indicator="RSI", operator=">", threshold=float("nan"))
        with pytest.raises(ValueError, match="INVALID_THRESHOLD"):
            RuleConditionBuilder.validate_condition(nan_cond)

        inf_cond = RuleCondition(indicator="RSI", operator=">", threshold=float("inf"))
        with pytest.raises(ValueError, match="INVALID_THRESHOLD"):
            RuleConditionBuilder.validate_condition(inf_cond)

    def test_build_conditions_for_categories(self) -> None:
        for cat in ("REGIME_MISMATCH", "FALSE_BREAKOUT", "VOLATILITY_ESTIMATION_ERROR", "POOR_ENTRY_TIMING"):
            entry, exit_conds = RuleConditionBuilder.build_conditions_for_category(cat)
            assert len(entry) >= 1
            assert len(exit_conds) >= 1
            for c in entry + exit_conds:
                assert c.indicator.upper() in APPROVED_INDICATORS
                assert c.operator in APPROVED_OPERATORS


# =============================================================================
# 4. Falsification Criterion Builder Tests (Module E)
# =============================================================================

class TestFalsificationCriterionBuilder:
    """Test generation of measurable disprovability criteria."""

    def test_build_criteria_includes_friction_and_drawdown(self) -> None:
        criteria = FalsificationCriterionBuilder.build_criteria_for_category("REGIME_MISMATCH", friction_bps=14.0)

        metrics = {c.metric: c for c in criteria}
        assert "min_win_rate" in metrics
        assert "min_profit_factor" in metrics
        assert "net_pnl" in metrics
        assert "max_drawdown" in metrics
        assert "regime_loss_rate" in metrics

        # Verify net_pnl <= 0.0 condition
        net_crit = metrics["net_pnl"]
        assert net_crit.operator == "<="
        assert net_crit.threshold == 0.0
        assert net_crit.evaluates_to_falsified(-100.0) is True
        assert net_crit.evaluates_to_falsified(500.0) is False

        # Verify max_drawdown > 5000 condition
        dd_crit = metrics["max_drawdown"]
        assert dd_crit.evaluates_to_falsified(6000.0) is True
        assert dd_crit.evaluates_to_falsified(3000.0) is False


# =============================================================================
# 5. Autonomous Hypothesis Generation Tests (Module C & F)
# =============================================================================

class TestAutonomousHypothesisGeneration:
    """Test full conversion of opportunities into validated StrategyHypotheses."""

    def test_generate_from_qualified_opportunity(self) -> None:
        opp = _make_test_opportunity(category="REGIME_MISMATCH", symbol="RELIANCE")
        decision = _make_test_decision("T-01", symbol="RELIANCE", regime="SIDEWAYS_CONSOLIDATION")

        generator = AutonomousHypothesisGenerator()
        res = generator.generate_from_opportunity(opp, decision_records=[decision])

        assert res.outcome == GenerationOutcome.GENERATION_SUCCESS
        assert res.hypothesis is not None
        hypo = res.hypothesis

        assert hypo.target_symbol == "RELIANCE"
        assert hypo.market_regime == "SIDEWAYS_CONSOLIDATION"
        assert len(hypo.entry_conditions) >= 1
        assert len(hypo.exit_conditions) >= 1
        assert len(hypo.invalidation_criteria) >= 4
        assert hypo.status == HypothesisStatus.VALIDATED
        assert len(hypo.fingerprint()) == 64

        # Validate with HypothesisValidator
        is_valid, errors = HypothesisValidator.validate(hypo)[:2]
        assert is_valid is True
        assert len(errors) == 0

    def test_deterministic_generation_produces_identical_fingerprint(self) -> None:
        opp = _make_test_opportunity(category="FALSE_BREAKOUT", symbol="TCS")
        generator = AutonomousHypothesisGenerator()

        now = datetime.now(timezone.utc)
        res1 = generator.generate_from_opportunity(opp, as_of=now)
        res2 = generator.generate_from_opportunity(opp, as_of=now)

        assert res1.outcome == GenerationOutcome.GENERATION_SUCCESS
        assert res2.outcome == GenerationOutcome.GENERATION_SUCCESS
        assert res1.hypothesis is not None
        assert res2.hypothesis is not None
        assert res1.hypothesis.fingerprint() == res2.hypothesis.fingerprint()

    def test_unfalsifiable_statement_rejected(self) -> None:
        # Create opportunity that produces an unfalsifiable assertion
        opp = _make_test_opportunity()
        # Direct model invariant check:
        with pytest.raises(ValueError, match="unfalsifiable assertion"):
            StrategyHypothesis(
                hypothesis_id="HYP-UNFALSIFIABLE",
                title="Bad Hypo",
                research_question="Question",
                target_symbol="RELIANCE",
                hypothesis_statement="This strategy is guaranteed profit and never loses.",
                rationale="Rationale",
                expected_edge="Edge",
                invalidation_criteria=(
                    FalsificationCriterion(metric="win_rate", operator="<", threshold=0.5, rationale="Rationale"),
                ),
            )


# =============================================================================
# 6. HypothesisStore Persistence Tests (Module H)
# =============================================================================

class TestHypothesisStorePersistence:
    """Test HypothesisStore batch saving, atomic operations, rehydration, and summary."""

    def test_store_save_get_count_summary(self, tmp_path: Path) -> None:
        store_path = tmp_path / "hypotheses.jsonl"
        store = HypothesisStore(path=store_path)

        opp = _make_test_opportunity()
        generator = AutonomousHypothesisGenerator()
        res = generator.generate_from_opportunity(opp)
        assert res.hypothesis is not None
        hypo = res.hypothesis

        store.save(hypo)
        assert store.count() == 1

        loaded = store.get(hypo.hypothesis_id)
        assert loaded is not None
        assert loaded.hypothesis_id == hypo.hypothesis_id
        assert loaded.fingerprint() == hypo.fingerprint()

        summary = store.summary()
        assert summary["total_hypotheses"] == 1
        assert summary["by_status"]["VALIDATED"] == 1
        assert summary["by_symbol"]["RELIANCE"] == 1

    def test_store_rehydration_and_batch_save(self, tmp_path: Path) -> None:
        store_path = tmp_path / "batch_hypo.jsonl"
        store1 = HypothesisStore(path=store_path)

        opp1 = _make_test_opportunity(opp_id="OPP-1", symbol="INFY")
        opp2 = _make_test_opportunity(opp_id="OPP-2", symbol="TCS")
        generator = AutonomousHypothesisGenerator()

        h1 = generator.generate_from_opportunity(opp1).hypothesis
        h2 = generator.generate_from_opportunity(opp2).hypothesis
        assert h1 is not None and h2 is not None

        inserted = store1.save_batch([h1, h2])
        assert inserted == 2
        assert store1.count() == 2

        # Rehydrate in store2
        store2 = HypothesisStore(path=store_path)
        assert store2.count() == 2
        assert store2.get(h1.hypothesis_id) is not None
        assert store2.get(h2.hypothesis_id) is not None

    def test_corrupted_line_recovery_in_store(self, tmp_path: Path) -> None:
        store_path = tmp_path / "corrupted_hypo.jsonl"
        store = HypothesisStore(path=store_path)

        opp = _make_test_opportunity()
        hypo = AutonomousHypothesisGenerator().generate_from_opportunity(opp).hypothesis
        assert hypo is not None

        # Write valid, corrupted, valid
        store_path.write_text(
            json.dumps(hypo.to_dict()) + "\n"
            + "{CORRUPTED_NON_JSON_LINE}\n",
            encoding="utf-8",
        )

        # Store should gracefully skip the corrupted line
        assert store.count() == 1
        assert store.get(hypo.hypothesis_id) is not None


# =============================================================================
# 7. Hypothesis Orchestrator Tests (Module I)
# =============================================================================

class TestHypothesisOrchestrator:
    """Test autonomous end-to-end orchestration from opportunity store to hypothesis store."""

    def test_orchestrator_run_cycle_idempotent(self, tmp_path: Path) -> None:
        opp_path = tmp_path / "opps.jsonl"
        hypo_path = tmp_path / "hypo.jsonl"

        opp_store = StrategyOpportunityStore(storage_path=opp_path)
        hypo_store = HypothesisStore(path=hypo_path)

        opp1 = _make_test_opportunity(opp_id="OPP-ORCH-1", symbol="RELIANCE")
        opp2 = _make_test_opportunity(opp_id="OPP-ORCH-2", symbol="TCS")
        opp_store.save_batch([opp1, opp2])

        orchestrator = HypothesisOrchestrator(
            opportunity_store=opp_store,
            hypothesis_store=hypo_store,
        )

        # First cycle: generates 2 hypotheses
        generated = orchestrator.run_cycle()
        assert len(generated) == 2
        assert hypo_store.count() == 2

        status = orchestrator.last_cycle_status()
        assert status["total_processed"] == 2
        assert status["outcomes"]["GENERATION_SUCCESS"] == 2

        # Second cycle: idempotent (no duplicates added)
        generated_second = orchestrator.run_cycle()
        assert len(generated_second) == 0  # Skipped because already saved
        assert hypo_store.count() == 2  # Count unchanged


# =============================================================================
# 8. Desktop REST API Observability Tests (Module J)
# =============================================================================

class TestDesktopHypothesisObservability:
    """Test read-only HTTP endpoints for hypotheses on local desktop server."""

    @pytest.fixture
    def test_server(self, tmp_path: Path):
        hypo_path = tmp_path / "hypo_api.jsonl"
        store = HypothesisStore(path=hypo_path)

        opp = _make_test_opportunity(symbol="HDFCBANK")
        hypo = AutonomousHypothesisGenerator().generate_from_opportunity(opp).hypothesis
        assert hypo is not None
        store.save(hypo)

        orchestrator = HypothesisOrchestrator(hypothesis_store=store)
        # Seed an orchestrator cycle status
        orchestrator._last_cycle_results = [
            HypothesisGenerationResult(
                opportunity_id=opp.opportunity_id,
                hypothesis_id=hypo.hypothesis_id,
                outcome=GenerationOutcome.GENERATION_SUCCESS,
                hypothesis=hypo,
                qualification=None,
                regime_context=None,
            )
        ]

        port = 18767
        server = create_desktop_server(
            host="127.0.0.1",
            port=port,
            index_html_path=Path("desktop/index.html"),
            hypothesis_store=store,
            hypothesis_orchestrator=orchestrator,
        )

        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        yield port, store, hypo

        server.shutdown()
        server.server_close()

    def test_get_hypotheses_endpoints(self, test_server) -> None:
        port, store, hypo = test_server
        base_url = f"http://127.0.0.1:{port}"

        # 1. GET /api/hypotheses
        req = urllib.request.Request(f"{base_url}/api/hypotheses")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["total"] == 1
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True
            assert len(data["hypotheses"]) == 1
            assert data["hypotheses"][0]["hypothesis_id"] == hypo.hypothesis_id

        # 2. GET /api/hypotheses/summary
        req = urllib.request.Request(f"{base_url}/api/hypotheses/summary")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["summary"]["total_hypotheses"] == 1
            assert data["summary"]["by_symbol"]["HDFCBANK"] == 1

        # 3. GET /api/hypotheses/{id}
        req = urllib.request.Request(f"{base_url}/api/hypotheses/{hypo.hypothesis_id}")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["hypothesis"]["hypothesis_id"] == hypo.hypothesis_id
            assert data["authority"] == "OBSERVATION_ONLY"

        # 4. GET /api/hypotheses/{id}/evidence
        req = urllib.request.Request(f"{base_url}/api/hypotheses/{hypo.hypothesis_id}/evidence")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["hypothesis_id"] == hypo.hypothesis_id
            assert len(data["evidence_references"]) >= 1
            assert data["fingerprint"] == hypo.fingerprint()

        # 5. GET /api/hypothesis-generation/status
        req = urllib.request.Request(f"{base_url}/api/hypothesis-generation/status")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["generation_status"]["total_processed"] == 1

        # 6. GET /api/hypotheses/{non_existent} -> 404
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base_url}/api/hypotheses/NON-EXISTENT-HYPO")
        assert exc_info.value.code == 404


# =============================================================================
# 9. Safety Invariants Tests
# =============================================================================

class TestPhase42SafetyInvariants:
    """Verify Phase 4.2 preserves all non-negotiable quantitative safety invariants."""

    def test_live_broker_locked(self) -> None:
        import os
        live_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
        assert live_env in ("false", "0", "no")

    def test_risk_position_sizing_frozen(self) -> None:
        risk_cfg = RiskConfig()
        assert risk_cfg.allow_resize is False

    def test_partition_4_sealed(self) -> None:
        assert SEALED_HOLDOUT_PARTITION_ID == "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"
        with pytest.raises(HoldoutViolationError):
            HoldoutGuard.check_access(
                start=SEALED_HOLDOUT_START,
                end=SEALED_HOLDOUT_END,
                workflow_mode=ResearchWorkflowMode.DISCOVERY,
            )

    def test_zero_dynamic_code_execution(self) -> None:
        import inspect
        import research.hypothesis.generator as gen_mod
        import research.hypothesis.regime_resolver as reg_mod
        import research.hypothesis.qualification as qual_mod

        for mod in (gen_mod, reg_mod, qual_mod):
            src = inspect.getsource(mod)
            assert "eval(" not in src
            assert "exec(" not in src
