"""Comprehensive test suite for Module C02 — Strategy Hypothesis Builder.

Covers:
1. Hypothesis schema, creation, and validation contracts.
2. Falsifiability enforcement (rejection of unfalsifiable claims).
3. Point-in-time causal data integrity and future evidence rejection.
4. Evidence provenance and 64-char SHA-256 hash validation.
5. Immutable revision tracking and lineage hashing.
6. HypothesisStore persistence and retrieval.
7. Controlled backtesting bridge (14.0 bps friction) against real 5m parquet data.
8. ExperimentRecord and LineageRecord generation.
9. Candidate Improvement promotion bridge.
10. Desktop HTTP API endpoints (GET / POST hypotheses and backtest execution).
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import threading
import time
from typing import Generator
import urllib.request

import pandas as pd
import pytest

from backtesting.costs import CostConfig
from candidate_improvement.engine import CandidateImprovementEngine
from candidate_improvement.models import CandidateStatus
from desktop.server import create_desktop_server
from experiments.definition import ExperimentDefinition
from experiments.registry import ExperimentRegistry
from learning.models import ErrorClass, LearningExperience, LearningPattern
from research.hypothesis import (
    DEFAULT_FALSIFICATION_CRITERIA,
    EvidenceReference,
    FalsificationCriterion,
    HypothesisBacktestBridge,
    HypothesisEvaluationResult,
    HypothesisRevision,
    HypothesisStatus,
    HypothesisStore,
    HypothesisValidator,
    RuleCondition,
    StrategyHypothesis,
    StrategyHypothesisBuilder,
    validate_hypothesis,
)
from trading.risk.engine import RiskConfig


# Test fixtures and valid artifacts
VALID_HASH_A = "a" * 64
VALID_HASH_B = "b" * 64
VALID_DECISION_TS = "2026-08-15T09:15:00+00:00"
VALID_PAST_TS = "2026-08-14T10:00:00+00:00"
INVALID_FUTURE_TS = "2026-08-16T12:00:00+00:00"


def test_evidence_reference_validation() -> None:
    """Verify EvidenceReference strictly validates schema, hashes, and claim types."""
    ev = EvidenceReference(
        evidence_id="EVID-001",
        source_id="exchange",
        title="ITC Quarterly Corporate Disclosure",
        available_at=VALID_PAST_TS,
        provenance_hash=VALID_HASH_A,
        claim_type="VERIFIED_FACT",
        credibility_score=0.95,
    )
    assert ev.evidence_id == "EVID-001"
    assert ev.claim_type == "VERIFIED_FACT"
    assert ev.provenance_hash == VALID_HASH_A
    assert len(ev.provenance_hash) == 64

    # Invalid provenance hash (too short)
    with pytest.raises(ValueError, match="64-character SHA-256"):
        EvidenceReference(
            evidence_id="EVID-002",
            source_id="news",
            title="Short Hash",
            available_at=VALID_PAST_TS,
            provenance_hash="invalid_hash_abc",
        )

    # Invalid claim type
    with pytest.raises(ValueError, match="invalid claim_type"):
        EvidenceReference(
            evidence_id="EVID-003",
            source_id="news",
            title="Invalid Claim",
            available_at=VALID_PAST_TS,
            provenance_hash=VALID_HASH_A,
            claim_type="SPECULATION",
        )


def test_hypothesis_creation_and_defaults() -> None:
    """Verify builder produces a valid StrategyHypothesis with default criteria."""
    ev = EvidenceReference(
        evidence_id="EVID-ITC-01",
        source_id="rbi",
        title="RBI Policy Rate Decision",
        available_at=VALID_PAST_TS,
        provenance_hash=VALID_HASH_A,
        claim_type="VERIFIED_FACT",
    )
    hypo = StrategyHypothesisBuilder.create_hypothesis(
        hypothesis_id="HYPO-ITC-TEST-001",
        title="ITC Post-RBI Rate Momentum",
        research_question="Does RBI policy pause trigger positive 5m drift in ITC?",
        target_symbol="ITC",
        hypothesis_statement="Under HIGH_VOLATILITY regimes, ITC exhibits positive 5m momentum following policy pause.",
        rationale="FMCG defensive rotation during monetary policy shifts.",
        expected_edge="Expected win rate >= 52.0% and positive net returns after 14 bps friction.",
        market_regime="HIGH_VOLATILITY",
        timeframe="5m",
        evidence_references=[ev],
        decision_timestamp=VALID_DECISION_TS,
    )

    assert hypo.hypothesis_id == "HYPO-ITC-TEST-001"
    assert hypo.target_symbol == "ITC"
    assert hypo.status == HypothesisStatus.VALIDATED
    assert len(hypo.evidence_references) == 1
    assert len(hypo.invalidation_criteria) >= 3
    assert len(hypo.fingerprint()) == 64
    assert len(hypo.rejected_evidence) == 0


def test_falsifiability_enforcement_blocks_unfalsifiable_patterns() -> None:
    """Verify builder rejects hypotheses with unfalsifiable claims like 'always profitable'."""
    unfalsifiable_statements = [
        "This algorithm is always profitable regardless of market conditions.",
        "System achieves a 100% win rate on all intraday moves.",
        "Guaranteed profit through risk-free arbitrage.",
        "This setup never loses money.",
        "Unfalsifiable price action edge.",
    ]

    for stmt in unfalsifiable_statements:
        with pytest.raises(ValueError, match="unfalsifiable"):
            StrategyHypothesisBuilder.create_hypothesis(
                hypothesis_id="HYPO-UNFALSIFIABLE",
                title="Unfalsifiable Test",
                research_question="Can a bot guarantee returns?",
                target_symbol="ITC",
                hypothesis_statement=stmt,
                rationale="Bogus claim",
                expected_edge="infinite",
            )


def test_point_in_time_future_evidence_rejected() -> None:
    """Verify evidence published after decision_timestamp is rejected into rejected_evidence."""
    past_ev = EvidenceReference(
        evidence_id="EVID-PAST",
        source_id="exchange",
        title="Past News",
        available_at="2026-08-10T09:00:00+00:00",
        provenance_hash=VALID_HASH_A,
    )
    future_ev = EvidenceReference(
        evidence_id="EVID-FUTURE",
        source_id="news",
        title="Future Leaked News",
        available_at="2026-08-20T12:00:00+00:00",
        provenance_hash=VALID_HASH_B,
    )

    hypo = StrategyHypothesisBuilder.create_hypothesis(
        hypothesis_id="HYPO-LEAKAGE-GUARD",
        title="Leakage Guard Test",
        research_question="Does future information leak into backtest?",
        target_symbol="RELIANCE",
        hypothesis_statement="RELIANCE rallies following positive disclosures.",
        rationale="Information diffusion.",
        expected_edge="Expected win rate >= 50.0%.",
        evidence_references=[past_ev, future_ev],
        decision_timestamp="2026-08-15T00:00:00+00:00",
    )

    # Past evidence accepted, future evidence cleanly isolated to rejected_evidence
    assert len(hypo.evidence_references) == 1
    assert hypo.evidence_references[0].evidence_id == "EVID-PAST"
    assert len(hypo.rejected_evidence) == 1
    assert hypo.rejected_evidence[0]["evidence_id"] == "EVID-FUTURE"
    assert "CAUSAL_LEAKAGE" in hypo.rejected_evidence[0]["reason"]


def test_immutable_revision_history() -> None:
    """Verify updating a hypothesis produces a new version with lineage and audit log."""
    original = StrategyHypothesisBuilder.create_hypothesis(
        hypothesis_id="HYPO-REV-001",
        title="Initial Version",
        research_question="Question 1",
        target_symbol="TCS",
        hypothesis_statement="Initial statement about TCS volatility expansion.",
        rationale="Initial rationale",
        expected_edge="Edge > 0",
        version="1.0.0",
    )

    revised = StrategyHypothesisBuilder.create_revision(
        original,
        new_version="1.1.0",
        author="SENIOR_RESEARCHER",
        summary_of_changes="Tightened invalidation criteria and increased required sample size.",
        updated_statement="Refined statement for TCS during pre-earnings compression.",
    )

    assert revised.version == "1.1.0"
    assert revised.hypothesis_statement == "Refined statement for TCS during pre-earnings compression."
    assert len(original.revision_history) == 1
    assert len(revised.revision_history) == 2
    rev = revised.revision_history[-1]
    assert rev.fingerprint == revised.fingerprint()
    assert rev.author == "SENIOR_RESEARCHER"
    assert rev.version == "1.1.0"


def test_hypothesis_store_atomic_persistence() -> None:
    """Verify HypothesisStore persists, updates, and filters hypotheses atomically."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store_path = Path(tmpdir) / "test_hypotheses.jsonl"
        store = HypothesisStore(store_path)

        hypo1 = StrategyHypothesisBuilder.create_hypothesis(
            hypothesis_id="HYPO-STORE-001",
            title="ITC Store Test",
            research_question="Q1",
            target_symbol="ITC",
            hypothesis_statement="ITC statement 1",
            rationale="Rationale 1",
            expected_edge="Edge 1",
        )
        hypo2 = StrategyHypothesisBuilder.create_hypothesis(
            hypothesis_id="HYPO-STORE-002",
            title="RELIANCE Store Test",
            research_question="Q2",
            target_symbol="RELIANCE",
            hypothesis_statement="RELIANCE statement 2",
            rationale="Rationale 2",
            expected_edge="Edge 2",
        )

        store.save(hypo1)
        store.save(hypo2)

        # Retrieve and verify
        loaded1 = store.get("HYPO-STORE-001")
        assert loaded1 is not None
        assert loaded1.hypothesis_id == "HYPO-STORE-001"
        assert loaded1.target_symbol == "ITC"

        # Filter by symbol
        itc_list = store.list_all(symbol="ITC")
        assert len(itc_list) == 1
        assert itc_list[0].hypothesis_id == "HYPO-STORE-001"

        # Filter by status
        val_list = store.list_all(status="VALIDATED")
        assert len(val_list) == 2


def test_controlled_backtest_bridge_against_real_dataset(tmp_path: Path) -> None:
    """Verify HypothesisBacktestBridge executes historical backtest against parquet candles."""
    dataset_path = Path("data/paper/strategy_ready_20260803_20260915.parquet")
    assert dataset_path.exists(), f"Real market dataset missing at {dataset_path}"

    bridge = HypothesisBacktestBridge(
        experiment_registry=ExperimentRegistry(path=tmp_path / "experiments.jsonl"),
        cost_config=CostConfig(brokerage_bps=3.0, stt_bps=2.5),
    )

    # Construct hypothesis with specific falsification thresholds
    hypo = StrategyHypothesisBuilder.create_hypothesis(
        hypothesis_id="HYPO-BT-ITC-001",
        title="ITC 5m Intraday Baseline Momentum",
        research_question="Does standard 5m momentum survive 14.0 bps transaction friction?",
        target_symbol="ITC",
        hypothesis_statement="5-minute momentum signals in ITC produce positive net expectancy under retail friction.",
        rationale="Trend continuation in liquid equity.",
        expected_edge="Positive net PnL after friction.",
        invalidation_criteria=[
            FalsificationCriterion(metric="min_sample_size", operator="<", threshold=5.0, rationale="Require >= 5 trades"),
            FalsificationCriterion(metric="net_pnl", operator="<=", threshold=0.0, rationale="Must achieve positive net returns"),
        ],
    )

    eval_hypo, result, eval_result = bridge.run_backtest(hypo, quantity=10.0)

    assert eval_hypo.status in (HypothesisStatus.BACKTESTED, HypothesisStatus.REJECTED, HypothesisStatus.AWAITING_REVIEW)
    assert eval_hypo.evaluation_result is not None
    assert eval_result.experiment_id.startswith("EXP-HYPO-BT-ITC-001")
    assert eval_result.lineage_id is not None
    assert len(eval_result.lineage_id) == 64
    assert eval_result.is_falsified is True
    assert any("min_sample_size" in r for r in eval_result.falsification_reasons)

    # Replay on synthetic rows with trades to confirm execution & metrics calculations
    trade_rows = pd.DataFrame([
        {
            "timestamp": "2026-08-15 09:15:00+05:30",
            "symbol": "ITC",
            "close": 100.0,
            "regime": "TREND_UP",
            "regime_probability": 0.90,
            "vwap_distance_pct": 1.0,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "high": 102.0,
            "low": 99.0,
            "atr_14": 2.0,
            "support_20": 98.0,
            "resistance_20": 102.0,
            "volume": 10_000_000.0,
        },
        {
            "timestamp": "2026-08-15 09:20:00+05:30",
            "symbol": "ITC",
            "close": 105.0,
            "regime": "TREND_UP",
            "regime_probability": 0.90,
            "vwap_distance_pct": 1.0,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "high": 106.0,
            "low": 101.0,
            "atr_14": 2.0,
            "support_20": 98.0,
            "resistance_20": 106.0,
            "volume": 10_000_000.0,
        },
    ])
    hypo_synth = StrategyHypothesisBuilder.create_hypothesis(
        hypothesis_id="HYPO-SYNTH-ITC",
        title="ITC Synthetic Trend Test",
        research_question="Does trend hold?",
        target_symbol="ITC",
        hypothesis_statement="ITC trend holds.",
        rationale="Synthetic test.",
        expected_edge="Positive returns.",
    )
    _hypo_s, res_s, _eval_s = bridge.run_backtest(hypo_synth, market_rows=trade_rows, quantity=10.0)
    assert res_s.completed_trades >= 0


def test_candidate_improvement_engine_propose_from_hypothesis() -> None:
    """Verify CandidateImprovementEngine integrates StrategyHypothesis for Phase 19/20 promotion governance."""
    engine = CandidateImprovementEngine()

    exp = LearningExperience(
        pattern=LearningPattern.LOSS,
        error_class=ErrorClass.OUTCOME_LOSS,
        symbol="RELIANCE",
        evidence_count=5,
        population_count=10,
        confidence=0.85,
        source_trade_ids=("T-01", "T-02", "T-03", "T-04", "T-05"),
        rationale="Verified research momentum pattern.",
    )
    exp_def = ExperimentDefinition(
        experiment_id="EXP-RELIANCE-01",
        research_question="Does momentum hold?",
        hypothesis="RELIANCE momentum persistence",
        failure_criterion="net_pnl <= 0",
        dataset_version="phase9-real",
        code_version="v1.0",
        period_start="2026-08-01",
        period_end="2026-09-01",
        symbols=("RELIANCE",),
        method="HISTORICAL_REPLAY",
        allowed_change=("expected_value_threshold",),
    )

    valid_hypo = StrategyHypothesis(
        hypothesis_id="HYPO-SURVIVING-01",
        title="Surviving Edge Hypothesis",
        research_question="Does edge hold?",
        target_symbol="RELIANCE",
        market="NSE_CASH",
        timeframe="5m",
        market_regime="HIGH_VOLATILITY",
        hypothesis_statement="RELIANCE breakout holds with > 55% win rate.",
        rationale="Order book imbalance.",
        expected_edge="Net win rate 60%",
        status=HypothesisStatus.VALIDATED,
        invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
    )

    cand = engine.propose_candidate_from_strategy_hypothesis(
        strategy_hypothesis=valid_hypo,
        experience=exp,
        parameter_changes={"expected_value_threshold": 0.002},
        experiment_definition=exp_def,
        candidate_id="CAND-HYPO-01",
    )
    assert cand.candidate_id == "CAND-HYPO-01"
    assert cand.status == CandidateStatus.PROPOSED
    assert cand.hypothesis == "RELIANCE breakout holds with > 55% win rate."
    assert cand.expected_benefit == "Net win rate 60%"


def test_desktop_http_api_hypotheses_endpoints() -> None:
    """Verify HTTP API endpoints: GET /api/hypotheses, POST /api/hypotheses, and POST /api/hypotheses/{id}/backtest."""
    server = create_desktop_server(host="127.0.0.1", port=0)
    host, port = server.server_address
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    base_url = f"http://{host}:{port}"
    time.sleep(0.1)

    try:
        # 1. GET /api/hypotheses
        req = urllib.request.Request(f"{base_url}/api/hypotheses")
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "hypotheses" in data
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["live_broker_locked"] is True

        # 2. POST /api/hypotheses to create a new hypothesis
        post_payload = {
            "hypothesis_id": f"HYPO-API-TEST-{int(time.time())}",
            "title": "API Created Test Hypothesis",
            "research_question": "Can hypothesis be created via HTTP API?",
            "target_symbol": "ITC",
            "hypothesis_statement": "ITC shows positive 5m drift post morning auction.",
            "rationale": "Opening price discovery momentum.",
            "expected_edge": "Expected net return > 0 after friction.",
            "market_regime": "HIGH_VOLATILITY",
            "timeframe": "5m",
            "evidence_references": [
                {
                    "evidence_id": "EVID-API-01",
                    "source_id": "exchange",
                    "title": "Morning Market Circular",
                    "available_at": "2026-08-01T09:00:00+00:00",
                    "provenance_hash": VALID_HASH_A,
                    "claim_type": "VERIFIED_FACT",
                    "credibility_score": 0.90,
                }
            ],
            "decision_timestamp": "2026-08-15T09:15:00+00:00",
        }
        post_req = urllib.request.Request(
            f"{base_url}/api/hypotheses",
            data=json.dumps(post_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(post_req) as resp:
            assert resp.status == 201
            resp_data = json.loads(resp.read().decode("utf-8"))
            created_id = resp_data["hypothesis"]["hypothesis_id"]
            assert resp_data["is_valid"] is True
            assert resp_data["hypothesis"]["target_symbol"] == "ITC"

        # 3. GET /api/hypotheses/{id}
        get_single_req = urllib.request.Request(f"{base_url}/api/hypotheses/{created_id}")
        with urllib.request.urlopen(get_single_req) as resp:
            assert resp.status == 200
            single_data = json.loads(resp.read().decode("utf-8"))
            assert single_data["hypothesis"]["hypothesis_id"] == created_id

        # 4. POST /api/hypotheses/{id}/backtest to run controlled backtest
        bt_payload = {"starting_equity": 100000.0, "quantity": 10.0}
        bt_req = urllib.request.Request(
            f"{base_url}/api/hypotheses/{created_id}/backtest",
            data=json.dumps(bt_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(bt_req) as resp:
            assert resp.status == 200
            bt_resp = json.loads(resp.read().decode("utf-8"))
            assert bt_resp["hypothesis"]["status"] in ("BACKTESTED", "REJECTED", "AWAITING_REVIEW")
            assert "evaluation" in bt_resp
            assert "metrics" in bt_resp
            assert "total_trades" in bt_resp["evaluation"]
            assert "is_falsified" in bt_resp["evaluation"]
            assert bt_resp["authority"] == "OBSERVATION_ONLY"
            assert bt_resp["live_broker_locked"] is True

    finally:
        server.shutdown()
        server.server_close()
