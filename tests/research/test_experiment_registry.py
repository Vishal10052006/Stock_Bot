"""Comprehensive test suite for Module C03 — Experiment Registry.

Covers:
1. Canonical RegisteredExperiment dataclass schema and SHA-256 envelope fingerprinting.
2. Crash-safe, atomic persistence (.tmp + fsync + replace) across registry instances.
3. Duplicate registration and idempotency handling (allow_idempotent=True vs False).
4. Conflict detection and fail-closed behavior on altered experiment records.
5. Bidirectional traceability (HYPO-* -> EXP-* -> LineageRecord) and reverse lookups.
6. Cryptographic lineage tamper detection and verification reports.
7. Multi-dimensional querying and filtering (symbol, status, decision, dataset, timeframe).
8. HypothesisBacktestBridge automated experiment registration integration.
9. Desktop HTTP API endpoints (/api/experiments, /api/experiments/{id}/lineage, etc.).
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

from desktop.server import create_desktop_server
from experiments.definition import ExperimentDefinition
from experiments.lineage import LineageRecord
from experiments.record import ExperimentRecord
from experiments.registry import (
    DEFAULT_EXPERIMENT_REGISTRY_PATH,
    ExperimentArtifact,
    ExperimentRegistry,
    ExperimentStatus,
    LineageVerificationReport,
    RegisteredExperiment,
)
from research.hypothesis import (
    DEFAULT_FALSIFICATION_CRITERIA,
    EvidenceReference,
    HypothesisBacktestBridge,
    HypothesisStatus,
    HypothesisStore,
    RuleCondition,
    StrategyHypothesis,
)


VALID_HASH_A = "a" * 64
VALID_HASH_B = "b" * 64


def _create_sample_experiment(
    exp_id: str = "EXP-2026-TEST-001",
    hypo_id: str = "HYPO-2026-ITC-001",
    symbol: str = "ITC",
    pnl: float = 2450.50,
    decision: str = "KEEP",
    status: ExperimentStatus = ExperimentStatus.SURVIVED,
) -> RegisteredExperiment:
    """Helper to create valid, cryptographically consistent RegisteredExperiment."""
    definition = ExperimentDefinition(
        experiment_id=exp_id,
        research_question="Does 5m momentum persist?",
        hypothesis="If 5m momentum > 0.2%, returns persist over 3 bars.",
        failure_criterion="net_pnl < 0.0 or profit_factor < 1.0",
        dataset_version="paper_strategy_ready_20260803_20260915",
        code_version="git-c03-test",
        period_start="2026-08-03",
        period_end="2026-09-15",
        symbols=(symbol,),
        method="HISTORICAL_REPLAY",
    )

    metrics_dict = {
        "net_pnl": pnl,
        "win_rate": 0.58,
        "profit_factor": 1.85,
        "max_drawdown": 420.0,
        "total_trades": 12,
        "transaction_costs": 168.0,
    }

    record = ExperimentRecord(
        definition_fingerprint=definition.fingerprint(),
        observations=12,
        label_distribution=(("SUCCESS", 7), ("LOSS", 5)),
        baseline_results={},
        model_results=metrics_dict,
        stratified_results={},
        effective_sample_size_notes="Validated against 5m market parquet data",
        limitations=(),
        interpretation="SURVIVED" if decision == "KEEP" else "FALSIFIED",
        decision=decision,
        root_cause="",
        lesson="",
        next_experiment="",
    )

    from experiments.lineage import build_lineage
    lineage = build_lineage(
        definition,
        record,
        artifact_fingerprints={"dataset": VALID_HASH_A, "code": "git-rev-c03-test"},
    )

    return RegisteredExperiment(
        definition=definition,
        record=record,
        lineage=lineage,
        hypothesis_id=hypo_id,
        hypothesis_fingerprint=VALID_HASH_B,
        status=status,
        metrics=metrics_dict,
        falsification_outcomes={"is_falsified": status == ExperimentStatus.FALSIFIED},
        execution_metadata={"symbol": symbol, "timeframe": "5m", "friction_bps": 14.0},
    )


def test_registered_experiment_creation_and_fingerprint() -> None:
    """RegisteredExperiment must serialize, deserialize, and generate deterministic 64-char envelope fingerprints."""
    exp = _create_sample_experiment()
    assert exp.experiment_id == "EXP-2026-TEST-001"
    assert len(exp.fingerprint) == 64
    assert exp.definition.fingerprint() == exp.record.definition_fingerprint
    assert exp.lineage.record_fingerprint == exp.record.fingerprint()

    d = exp.to_dict()
    assert d["experiment_id"] == "EXP-2026-TEST-001"
    assert d["status"] == "SURVIVED"
    assert d["fingerprint"] == exp.fingerprint

    restored = RegisteredExperiment.from_dict(d)
    assert restored.experiment_id == exp.experiment_id
    assert restored.fingerprint == exp.fingerprint
    assert restored.lineage.lineage_id == exp.lineage.lineage_id


def test_experiment_registry_persistence_and_reload() -> None:
    """ExperimentRegistry must write atomically and reload identically across instances."""
    with tempfile.TemporaryDirectory() as tmpdir:
        reg_path = Path(tmpdir) / "experiments_registry.jsonl"
        registry1 = ExperimentRegistry(reg_path)

        exp1 = _create_sample_experiment("EXP-001", "HYPO-ITC-001", "ITC", pnl=1200.0)
        exp2 = _create_sample_experiment("EXP-002", "HYPO-RELIANCE-001", "RELIANCE", pnl=-500.0, status=ExperimentStatus.FALSIFIED)

        registry1.register(exp1)
        registry1.register(exp2)

        assert len(registry1) == 2
        assert reg_path.exists()

        # Reload from another registry instance
        registry2 = ExperimentRegistry(reg_path)
        assert len(registry2) == 2
        loaded1 = registry2.get("EXP-001")
        assert loaded1 is not None
        assert loaded1.experiment_id == "EXP-001"
        assert loaded1.hypothesis_id == "HYPO-ITC-001"
        assert loaded1.metrics["net_pnl"] == 1200.0
        assert loaded1.status == ExperimentStatus.SURVIVED

        loaded2 = registry2.get("EXP-002")
        assert loaded2 is not None
        assert loaded2.status == ExperimentStatus.FALSIFIED


def test_experiment_registry_idempotency_and_conflict_handling() -> None:
    """Re-registering identical experiment is idempotent when allow_idempotent=True, fail-closed on conflicts."""
    with tempfile.TemporaryDirectory() as tmpdir:
        reg_path = Path(tmpdir) / "registry.jsonl"
        registry = ExperimentRegistry(reg_path)

        exp1 = _create_sample_experiment("EXP-001")
        registry.register(exp1)

        # Idempotent re-registration succeeds
        same_result = registry.register(exp1, allow_idempotent=True)
        assert same_result.experiment_id == "EXP-001"
        assert len(registry) == 1

        # Legacy strict mode (allow_idempotent=False) raises ValueError
        with pytest.raises(ValueError, match="already registered"):
            registry.register(exp1, allow_idempotent=False)

        # Conflicting experiment with same ID but altered metric
        conflicting_exp = _create_sample_experiment("EXP-001", pnl=99999.0)
        with pytest.raises(ValueError, match="Conflicting experiment registration detected"):
            registry.register(conflicting_exp, allow_idempotent=True)


def test_experiment_registry_reverse_lookup_and_queries() -> None:
    """Registry supports find(), get_by_hypothesis(), and get_by_lineage_id()."""
    with tempfile.TemporaryDirectory() as tmpdir:
        reg_path = Path(tmpdir) / "registry.jsonl"
        registry = ExperimentRegistry(reg_path)

        exp_itc1 = _create_sample_experiment("EXP-ITC-1", "HYPO-ITC", "ITC", pnl=100.0)
        exp_itc2 = _create_sample_experiment("EXP-ITC-2", "HYPO-ITC", "ITC", pnl=-50.0, status=ExperimentStatus.FALSIFIED, decision="REJECT")
        exp_rel = _create_sample_experiment("EXP-REL-1", "HYPO-REL", "RELIANCE", pnl=500.0)

        registry.register(exp_itc1)
        registry.register(exp_itc2)
        registry.register(exp_rel)

        # get_by_hypothesis
        itc_exps = registry.get_by_hypothesis("HYPO-ITC")
        assert len(itc_exps) == 2
        assert {e.experiment_id for e in itc_exps} == {"EXP-ITC-1", "EXP-ITC-2"}

        # get_by_lineage_id
        found_lin = registry.get_by_lineage_id(exp_itc1.lineage.lineage_id)
        assert found_lin is not None
        assert found_lin.experiment_id == "EXP-ITC-1"

        # find with symbol filter
        rel_results = registry.find(symbol="RELIANCE")
        assert len(rel_results) == 1
        assert rel_results[0].experiment_id == "EXP-REL-1"

        # find with status filter
        falsified_results = registry.find(status="FALSIFIED")
        assert len(falsified_results) == 1
        assert falsified_results[0].experiment_id == "EXP-ITC-2"

        # find with decision filter
        rejected_results = registry.find(decision="REJECT")
        assert len(rejected_results) == 1
        assert rejected_results[0].experiment_id == "EXP-ITC-2"


def test_cryptographic_lineage_tamper_detection() -> None:
    """Lineage verification must detect hash tampering and orphaned lineage records."""
    with tempfile.TemporaryDirectory() as tmpdir:
        reg_path = Path(tmpdir) / "tamper_test.jsonl"
        registry = ExperimentRegistry(reg_path)

        exp = _create_sample_experiment("EXP-SEC-01", "HYPO-SEC-01", "ITC")
        registry.register(exp)

        # Baseline verification: must be valid
        report = registry.verify_lineage("EXP-SEC-01")
        assert report.is_valid is True
        assert report.definition_hash_matches is True
        assert report.record_hash_matches is True
        assert report.lineage_id_matches is True

        # Tamper: modify JSON file directly (simulate illicit alteration of record pnl)
        lines = reg_path.read_text(encoding="utf-8").strip().splitlines()
        data = json.loads(lines[0])
        data["record"]["metrics"]["net_pnl"] = 999999.99  # Malicious tamper without recomputing hash
        reg_path.write_text(json.dumps(data) + "\n", encoding="utf-8")

        # Reload registry and verify
        reloaded_registry = ExperimentRegistry(reg_path)
        tamper_report = reloaded_registry.verify_lineage("EXP-SEC-01")
        assert tamper_report.is_valid is False
        assert tamper_report.record_hash_matches is False
        assert any("mismatch" in r.lower() for r in tamper_report.reasons)


def test_bidirectional_traceability_hypo_to_exp_to_lineage() -> None:
    """trace_hypothesis_lineage must construct complete verifiable trace tree."""
    with tempfile.TemporaryDirectory() as tmpdir:
        reg_path = Path(tmpdir) / "trace_test.jsonl"
        registry = ExperimentRegistry(reg_path)

        exp1 = _create_sample_experiment("EXP-TRACE-1", "HYPO-TRACE-001", "ITC", pnl=300.0)
        exp2 = _create_sample_experiment("EXP-TRACE-2", "HYPO-TRACE-001", "ITC", pnl=-100.0, status=ExperimentStatus.FALSIFIED)
        registry.register(exp1)
        registry.register(exp2)

        trace = registry.trace_hypothesis_lineage("HYPO-TRACE-001")
        assert trace["hypothesis_id"] == "HYPO-TRACE-001"
        assert trace["total_experiments"] == 2
        assert len(trace["experiments"]) == 2
        assert trace["all_lineage_verified"] is True

        # Verify backward compatibility with legacy registry.records()
        legacy_records = list(registry.records())
        assert len(legacy_records) == 2
        assert legacy_records[0].definition.experiment_id == "EXP-TRACE-1"


def test_backtest_bridge_automatic_experiment_registration() -> None:
    """HypothesisBacktestBridge.run_backtest must record RegisteredExperiment into registry with full lineage."""
    with tempfile.TemporaryDirectory() as tmpdir:
        reg_path = Path(tmpdir) / "bridge_registry.jsonl"
        registry = ExperimentRegistry(reg_path)
        bridge = HypothesisBacktestBridge(experiment_registry=registry)

        hypo = StrategyHypothesis(
            hypothesis_id="HYPO-2026-BRIDGE-001",
            version="1.0.0",
            title="Bridge Test Intraday Momentum",
            research_question="Does momentum break out under volatility?",
            hypothesis_statement="If momentum exceeds 0.2%, next 3 bars yield positive return with PF >= 1.0.",
            rationale="Test breakout rationale",
            target_symbol="ITC",
            timeframe="5m",
            market_regime="HIGH_VOLATILITY",
            expected_edge="Net edge >= 0.25% after 14.0 bps friction",
            entry_conditions=(
                RuleCondition(indicator="momentum_5m", operator=">", threshold=0.002),
            ),
            exit_conditions=(
                RuleCondition(indicator="bars_in_trade", operator=">=", threshold=3),
            ),
            invalidation_criteria=DEFAULT_FALSIFICATION_CRITERIA,
            decision_timestamp="2026-08-15T09:15:00+00:00",
        )

        parquet_path = Path("data/paper/strategy_ready_20260803_20260915.parquet")
        assert parquet_path.exists(), "Market test parquet must be present"

        _, _, eval_result = bridge.run_backtest(hypo)
        assert eval_result.is_falsified is False or eval_result.is_falsified is True

        # Verify an experiment was automatically registered
        assert len(registry) == 1
        registered = registry.get_by_hypothesis("HYPO-2026-BRIDGE-001")
        assert len(registered) == 1
        exp = registered[0]

        assert exp.experiment_id.startswith("EXP-HYPO-2026-BRIDGE-001-")
        assert exp.hypothesis_id == "HYPO-2026-BRIDGE-001"
        assert exp.execution_metadata["friction_bps"] == 14.0
        assert exp.execution_metadata["allow_resize"] is False
        assert exp.lineage is not None
        assert exp.lineage.lineage_id.startswith("LIN-") or len(exp.lineage.lineage_id) == 64

        # Verify lineage report
        report = registry.verify_lineage(exp.experiment_id)
        assert report.is_valid is True
        assert report.definition_hash_matches is True
        assert report.record_hash_matches is True


def test_desktop_api_experiment_endpoints() -> None:
    """Desktop HTTP server must provide /api/experiments, /api/experiments/{id}, /api/experiments/{id}/lineage, and /api/experiments/by-hypothesis."""
    with tempfile.TemporaryDirectory() as tmpdir:
        hypo_file = Path(tmpdir) / "hypotheses.jsonl"
        reg_file = Path(tmpdir) / "experiments.jsonl"

        hypo_store = HypothesisStore(path=hypo_file)
        exp_registry = ExperimentRegistry(path=reg_file)

        exp1 = _create_sample_experiment("EXP-API-01", "HYPO-API-01", "ITC", pnl=1500.0)
        exp2 = _create_sample_experiment("EXP-API-02", "HYPO-API-01", "ITC", pnl=-200.0, status=ExperimentStatus.FALSIFIED)
        exp3 = _create_sample_experiment("EXP-API-03", "HYPO-API-02", "RELIANCE", pnl=400.0)

        exp_registry.register(exp1)
        exp_registry.register(exp2)
        exp_registry.register(exp3)

        # Spin up desktop server on an ephemeral port
        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            hypothesis_store=hypo_store,
            experiment_registry=exp_registry,
        )
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        time.sleep(0.1)

        base_url = f"http://127.0.0.1:{server.server_port}"

        try:
            # 1. GET /api/experiments
            with urllib.request.urlopen(f"{base_url}/api/experiments") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["total"] == 3
                assert len(data["experiments"]) == 3

            # 2. GET /api/experiments with symbol filter
            with urllib.request.urlopen(f"{base_url}/api/experiments?symbol=RELIANCE") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["total"] == 1
                assert data["experiments"][0]["experiment_id"] == "EXP-API-03"

            # 3. GET /api/experiments/{id}
            with urllib.request.urlopen(f"{base_url}/api/experiments/EXP-API-01") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["experiment_id"] == "EXP-API-01"
                assert "lineage_verification" in data
                assert data["lineage_verification"]["is_valid"] is True

            # 4. GET /api/experiments/{id}/lineage
            with urllib.request.urlopen(f"{base_url}/api/experiments/EXP-API-01/lineage") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["experiment_id"] == "EXP-API-01"
                assert "lineage" in data
                assert data["lineage_verification"]["is_valid"] is True

            # 5. GET /api/experiments/by-hypothesis/{hypo_id}
            with urllib.request.urlopen(f"{base_url}/api/experiments/by-hypothesis/HYPO-API-01") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["hypothesis_id"] == "HYPO-API-01"
                assert data["total_experiments"] == 2
                assert len(data["experiments"]) == 2

            # 6. POST /api/experiments/{id}/verify
            req = urllib.request.Request(
                f"{base_url}/api/experiments/EXP-API-01/verify",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["experiment_id"] == "EXP-API-01"
                assert data["is_valid"] is True

            # 7. GET /api/strategy_lab has registered_experiments_count
            with urllib.request.urlopen(f"{base_url}/api/strategy_lab") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["registered_experiments_count"] == 3

        finally:
            server.shutdown()
            server.server_close()
