"""Comprehensive regression test suite for Controlled Shadow Deployment Gate (SB-PAPER-02.2).

Verifies the Phase 26 deployment governance boundary, checklist evaluation,
operator sign-off enforcement, live-lock override rejection, permanent live
lock preservation, and CLI execution.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from execution.deployment import assert_live_locked
from scripts.trading.run_controlled_deployment_gate import main as cli_main
from trading.paper.deployment_governance import (
    ControlledDeploymentReport,
    ControlledShadowDeploymentHarness,
    GovernanceVerdict,
    evaluate_shadow_deployment_governance,
)
from trading.paper.production_gate import (
    IndividualGateResult,
    PaperProductionReadinessReport,
    PaperReadinessGateStatus,
)


class TestControlledShadowDeploymentGovernance:
    """Comprehensive regression tests for Controlled Shadow Deployment Harness."""

    def test_governed_deployment_passes_all_prereqs_with_operator_approval(self):
        """Verifies that all 8 checklist gates pass when operator signoff is supplied, but live execution remains BLOCKED."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        harness = ControlledShadowDeploymentHarness(required_hours=12.0)
        report = harness.evaluate(
            campaign_targets=[runtime_path],
            operator_approval=True,
            live_lock_override=False,
        )

        assert report.verdict is GovernanceVerdict.GOVERNED_BLOCKED
        assert report.allowed is False  # Core safety invariant
        assert report.status == "BLOCKED"
        assert report.reason == "Controlled deployment is not authorized; repository live lock remains active."
        assert report.failed_gates == ("live_execution_locked",)
        assert len(report.fingerprint) == 64

        # All 8 prerequisite checklist items must be True
        for gate_name, status in report.checklist.items():
            assert status is True, f"Checklist gate {gate_name} unexpectedly failed"

    def test_missing_operator_approval_blocks_checklist(self):
        """Verifies that without operator approval, the deployment checklist fails closed."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        harness = ControlledShadowDeploymentHarness(required_hours=12.0)
        report = harness.evaluate(
            campaign_targets=[runtime_path],
            operator_approval=False,
        )

        assert report.verdict is GovernanceVerdict.CHECKLIST_FAILED
        assert report.allowed is False
        assert report.status == "BLOCKED"
        assert report.checklist["operator_approval"] is False
        assert "operator_approval" in report.failed_gates
        assert "live_execution_locked" in report.failed_gates

    def test_insufficient_soak_hours_fails_checklist(self):
        """Verifies that insufficient market duration marks paper_evidence_sufficient as False."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        # Demand 24 hours (only 12.33h available in runtime soak)
        harness = ControlledShadowDeploymentHarness(required_hours=24.0)
        report = harness.evaluate(
            campaign_targets=[runtime_path],
            operator_approval=True,
        )

        assert report.verdict is GovernanceVerdict.CHECKLIST_FAILED
        assert report.checklist["paper_evidence_sufficient"] is False
        assert "paper_evidence_sufficient" in report.failed_gates

    def test_readiness_failure_propagates_to_deployment_gate(self, monkeypatch, tmp_path: Path):
        """Verifies that tampered model hash fails readiness and blocks deployment checklist."""
        fake_model = tmp_path / "fake_model.pkl"
        fake_model.write_bytes(b"TAMPERED_WEIGHTS_DATA")

        monkeypatch.setattr("trading.paper.production_gate.CHAMPION_MODEL_PATH", fake_model)

        harness = ControlledShadowDeploymentHarness(required_hours=12.0)
        report = harness.evaluate(operator_approval=True)

        assert report.verdict is GovernanceVerdict.CHECKLIST_FAILED
        assert report.checklist["readiness_ready"] is False
        assert "readiness_ready" in report.failed_gates

    def test_live_lock_override_strictly_rejected(self):
        """Verifies that attempting live_lock_override=True registers live_lock_override_forbidden."""
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        harness = ControlledShadowDeploymentHarness(required_hours=12.0)
        report = harness.evaluate(
            campaign_targets=[runtime_path],
            operator_approval=True,
            live_lock_override=True,  # Forbidden!
        )

        assert report.verdict is GovernanceVerdict.CHECKLIST_FAILED
        assert "live_lock_override_forbidden" in report.failed_gates
        assert report.allowed is False

    def test_assert_live_locked_raises_runtime_error(self):
        """Verifies Phase 26 assert_live_locked() invariant enforcement."""
        with pytest.raises(RuntimeError, match="live execution is intentionally locked"):
            assert_live_locked()

    def test_deterministic_fingerprint_reproducibility(self):
        """Verifies that evaluation produces deterministic SHA-256 fingerprints for identical inputs."""
        fixed_time = datetime(2026, 10, 18, 12, 0, 0, tzinfo=timezone.utc)
        runtime_path = REPO_ROOT / ".stock_bot_runtime" / "paper_soak_20261015_20261016"
        if not runtime_path.exists():
            pytest.skip("Runtime soak data not present in environment")

        harness = ControlledShadowDeploymentHarness(required_hours=12.0)
        rep1 = harness.evaluate(
            campaign_targets=[runtime_path],
            operator_approval=True,
            evaluated_at=fixed_time,
        )
        rep2 = harness.evaluate(
            campaign_targets=[runtime_path],
            operator_approval=True,
            evaluated_at=fixed_time,
        )

        assert rep1.fingerprint == rep2.fingerprint
        assert len(rep1.fingerprint) == 64

    def test_markdown_governance_report_formatting(self):
        """Verifies Markdown governance audit report formatting and section completeness."""
        report = evaluate_shadow_deployment_governance(operator_approval=True)
        md = report.to_markdown()

        assert "# STOCK_BOT — Controlled Shadow Deployment Governance Report (SB-PAPER-02.2)" in md
        assert "## 1. Executive Governance Decision" in md
        assert "## 2. Deployment Checklist Evaluation Matrix" in md
        assert "## 3. Registered Blocking Gates" in md
        assert "## 4. Attestation of Non-Negotiable Live Lock" in md
        assert "PERMANENTLY BLOCKED BY LIVE LOCK" in md
        assert "`live_execution_locked`" in md


class TestControlledDeploymentCLI:
    """Tests for scripts/trading/run_controlled_deployment_gate.py CLI."""

    def test_cli_governed_pass_with_json_and_md_output(self, tmp_path: Path, monkeypatch):
        out_json = tmp_path / "gov_decision.json"
        out_md = tmp_path / "gov_decision.md"

        monkeypatch.setattr(
            "sys.argv",
            [
                "run_controlled_deployment_gate.py",
                "--operator-approval",
                "--required-hours",
                "12.0",
                "--output",
                str(out_json),
                "--report-md",
                str(out_md),
                "--strict",
            ],
        )

        exit_code = cli_main()
        assert exit_code == 0
        assert out_json.is_file()
        assert out_md.is_file()

        saved = json.loads(out_json.read_text(encoding="utf-8"))
        assert saved["verdict"] == "GOVERNED_BLOCKED"
        assert saved["allowed"] is False
        assert saved["status"] == "BLOCKED"
        assert saved["checklist"]["operator_approval"] is True

    def test_cli_failure_exit_code_without_operator_approval(self, tmp_path: Path, monkeypatch):
        out_json = tmp_path / "gov_failed.json"

        monkeypatch.setattr(
            "sys.argv",
            [
                "run_controlled_deployment_gate.py",
                "--output",
                str(out_json),
                "--strict",
            ],
        )

        exit_code = cli_main()
        assert exit_code == 1  # Fails due to missing operator approval
        assert out_json.is_file()
        saved = json.loads(out_json.read_text(encoding="utf-8"))
        assert saved["verdict"] == "CHECKLIST_FAILED"

