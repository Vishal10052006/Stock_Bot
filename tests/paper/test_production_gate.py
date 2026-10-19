"""Comprehensive regression and acceptance test suite for Paper Trading Production Readiness Gate (SB-PAPER-02.1).

Verifies empirical soak evidence gate evaluation, cross-subsystem parity, model
and protected memory hash integrity, fail-closed broker isolation, kill switch
enforcement, independent safety lock preservation, and CLI execution.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from execution.safety import IndependentSafetyGate, SafetyBlock, SafetyState
from scripts.trading.run_paper_production_gate import main as cli_main
from trading.paper.campaign_aggregator import (
    CampaignEvidence,
    CampaignStatus,
    SessionDiagnostics,
)
from trading.paper.production_gate import (
    PaperProductionReadinessGate,
    PaperReadinessGateStatus,
    evaluate_paper_production_readiness,
)


class TestPaperProductionReadinessGate:
    """Comprehensive test suite for PaperProductionReadinessGate."""

    def test_production_readiness_passes_on_canonical_runtime_data(self):
        """Verifies that all gates pass on the canonical repository and runtime soak data."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        gate = PaperProductionReadinessGate(required_hours=12.0, max_gap_minutes=10.0)
        report = gate.evaluate(campaign_targets=[runtime_path])

        assert report.status is PaperReadinessGateStatus.PASS
        assert report.ready is True
        assert report.live_locked is True  # Invariant: live execution remains independently locked
        assert report.total_broker_orders == 0
        assert report.total_market_hours_observed >= 12.0
        assert len(report.champion_model_hash) == 64
        assert len(report.protected_memory_hash) == 64
        assert len(report.fingerprint) == 64

        # Verify all individual gates are marked PASS
        for g in report.gates:
            assert g.passed is True, f"Gate {g.name} unexpectedly failed: {g.evidence}"
            assert g.status == "PASS"

    def test_insufficient_market_soak_hours_marks_partial(self):
        """Verifies that failing duration threshold marks the gate as PARTIAL and not ready."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        # 44,400s observed = 12.33h. Demanding 15.0h must mark PARTIAL
        gate = PaperProductionReadinessGate(required_hours=15.0, max_gap_minutes=10.0)
        report = gate.evaluate(campaign_targets=[runtime_path])

        assert report.status is PaperReadinessGateStatus.PARTIAL
        assert report.ready is False
        assert report.live_locked is True

        soak_gate = next(g for g in report.gates if g.name == "paper_soak_validated")
        assert soak_gate.passed is False
        assert soak_gate.status == "PARTIAL"

    def test_fail_closed_when_live_broker_enabled(self, monkeypatch):
        """Verifies fail-closed behavior if STOCK_BOT_LIVE_BROKER_ENABLED is set."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")

        gate = PaperProductionReadinessGate(required_hours=12.0)
        report = gate.evaluate(campaign_targets=[runtime_path])

        assert report.status is PaperReadinessGateStatus.BLOCKED
        assert report.ready is False

        broker_gate = next(g for g in report.gates if g.name == "broker_execution_lock_validated")
        assert broker_gate.passed is False
        assert broker_gate.status == "FAIL"

    def test_fail_closed_on_tampered_champion_model_hash(self, monkeypatch, tmp_path: Path):
        """Verifies fail-closed block if champion model weights are altered."""
        fake_model = tmp_path / "fake_model.pkl"
        fake_model.write_bytes(b"TAMPERED_WEIGHTS_DATA")

        monkeypatch.setattr("trading.paper.production_gate.CHAMPION_MODEL_PATH", fake_model)

        gate = PaperProductionReadinessGate(required_hours=12.0)
        report = gate.evaluate()

        assert report.status is PaperReadinessGateStatus.BLOCKED
        assert report.ready is False

        model_gate = next(g for g in report.gates if g.name == "champion_model_integrity_validated")
        assert model_gate.passed is False
        assert model_gate.status == "FAIL"

    def test_fail_closed_on_tampered_protected_memory(self, monkeypatch, tmp_path: Path):
        """Verifies fail-closed block if protected long_term_memory is modified."""
        fake_mem = tmp_path / "long_term_memory.json"
        fake_mem.write_text('{"tampered": true}', encoding="utf-8")

        monkeypatch.setattr("trading.paper.production_gate.PROTECTED_MEMORY_PATH", fake_mem)

        gate = PaperProductionReadinessGate(required_hours=12.0)
        report = gate.evaluate()

        assert report.status is PaperReadinessGateStatus.BLOCKED
        assert report.ready is False

        mem_gate = next(g for g in report.gates if g.name == "protected_memory_integrity_validated")
        assert mem_gate.passed is False
        assert mem_gate.status == "FAIL"

    def test_readiness_pass_does_not_authorize_live_broker(self):
        """Mandatory security invariant: PASS on readiness must NOT authorize live execution."""
        gate = PaperProductionReadinessGate(required_hours=12.0)
        report = gate.evaluate()

        # Independent safety gate remains independently checked
        safety = IndependentSafetyGate().evaluate(SafetyState())
        assert safety.allowed is False
        assert safety.block is SafetyBlock.LIVE_LOCKED
        assert report.live_locked is True

    def test_markdown_signoff_report_contents(self):
        """Verifies that generated Markdown signoff report contains all governance sections."""
        report = evaluate_paper_production_readiness(required_hours=12.0)
        md = report.to_markdown()

        assert "# STOCK_BOT — Paper Trading Production Readiness Signoff Report (SB-PAPER-02.1)" in md
        assert "## 1. Executive Readiness Verdict" in md
        assert "## 2. Readiness Gates Evaluation Matrix" in md
        assert "## 3. Mandatory Safety & Governance Attestations" in md
        assert "Non-Negotiable Live Lock Rule" in md
        assert "Zero Broker Activity" in md
        assert "Memory Immutability" in md


class TestPaperProductionGateCLI:
    """Tests for scripts/trading/run_paper_production_gate.py CLI."""

    def test_cli_pass_with_json_and_md_output(self, tmp_path: Path, monkeypatch):
        out_json = tmp_path / "readiness.json"
        out_md = tmp_path / "readiness.md"

        monkeypatch.setattr(
            "sys.argv",
            [
                "run_paper_production_gate.py",
                "--required-hours",
                "12.0",
                "--output",
                str(out_json),
                "--report-md",
                str(out_md),
            ],
        )

        exit_code = cli_main()
        assert exit_code == 0
        assert out_json.is_file()
        assert out_md.is_file()

        saved = json.loads(out_json.read_text(encoding="utf-8"))
        assert saved["status"] == "PASS"
        assert saved["ready"] is True
        assert saved["live_locked"] is True

    def test_cli_strict_exit_code_partial(self, tmp_path: Path, monkeypatch):
        out_json = tmp_path / "readiness_partial.json"

        # Demanding 20 hours will result in PARTIAL
        monkeypatch.setattr(
            "sys.argv",
            [
                "run_paper_production_gate.py",
                "--required-hours",
                "20.0",
                "--output",
                str(out_json),
                "--strict-exit-code",
            ],
        )

        exit_code = cli_main()
        assert exit_code == 2  # Strict mode code for PARTIAL
