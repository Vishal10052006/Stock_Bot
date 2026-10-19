"""Regression test suite for End-to-End Campaign Acceptance Verification & Certification Gate (SB-PAPER-05.3)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pytest
import tempfile
from unittest.mock import patch
from zoneinfo import ZoneInfo

from trading.paper.paper_journal import JournalEventType, PaperJournalWriter
from trading.paper.shadow_campaign_orchestrator import (
    CampaignOrchestratorStatus,
    CampaignSessionStatus,
    ShadowCampaignConfig,
    ShadowSessionExecutionSummary,
)
from trading.paper.shadow_campaign_execution import (
    ShadowCampaignExecutionEngine,
    ShadowCampaignExecutionReport,
    ShadowSessionPlan,
)
from trading.paper.shadow_campaign_recovery import (
    CampaignRecoveryReport,
    CampaignRecoveryStatus,
    ShadowCampaignRecoveryHarness,
)
from trading.paper.shadow_campaign_acceptance import (
    AcceptanceCriterion,
    AcceptanceCriterionStatus,
    AcceptanceStatus,
    CampaignAcceptanceError,
    CampaignAcceptanceReport,
    ShadowCampaignAcceptanceGate,
    UpstreamFingerprint,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowTelemetryEngine,
    TelemetryEventType,
)
from scripts.trading.run_shadow_campaign_acceptance import run_campaign_acceptance_cli

IST = ZoneInfo("Asia/Kolkata")


def _create_mock_finalized_session(
    base_dir: Path,
    session_id: str,
    *,
    start_dt: datetime,
    end_dt: datetime,
    initial_equity: float = 100_000.0,
    final_equity: float = 100_500.0,
    realized_pnl: float = 500.0,
    open_positions: int = 0,
    cadence_gaps: int = 2,
) -> Path:
    """Create a fully compliant mock session directory structure."""
    sess_dir = base_dir / session_id
    journals_dir = sess_dir / "journals"
    virtual_dir = sess_dir / "virtual_sessions" / session_id
    telemetry_dir = sess_dir / "telemetry"

    journals_dir.mkdir(parents=True, exist_ok=True)
    virtual_dir.mkdir(parents=True, exist_ok=True)
    telemetry_dir.mkdir(parents=True, exist_ok=True)

    j_path = journals_dir / f"{session_id}.jsonl"
    writer = PaperJournalWriter(path=j_path, session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": initial_equity,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "target_date": start_dt.strftime("%Y-%m-%d"),
        },
        timestamp=start_dt,
    )
    writer.append(
        JournalEventType.SESSION_FINALIZE,
        {
            "final_equity": final_equity,
            "realized_pnl": realized_pnl,
            "unrealized_pnl": 0.0,
            "gross_exposure": 0.0,
            "open_positions": open_positions,
            "completed_trades": 1,
        },
        timestamp=end_dt,
    )

    acc_summary = {
        "session_id": session_id,
        "initial_equity": initial_equity,
        "final_equity": final_equity,
        "realized_pnl": realized_pnl,
        "open_positions_count": open_positions,
    }
    (virtual_dir / "account_summary.json").write_text(json.dumps(acc_summary), encoding="utf-8")

    cadence_rep = {
        "session_id": session_id,
        "status": "HEALTHY",
        "cadence_gaps_detected": cadence_gaps,
        "missing_snapshots_count": 0,
        "stale_snapshots_count": 0,
    }
    (sess_dir / "cadence_monitoring_report.json").write_text(json.dumps(cadence_rep), encoding="utf-8")

    engine = ShadowTelemetryEngine(session_id=session_id, output_dir=sess_dir)
    engine.emit_event(
        event_type=TelemetryEventType.SESSION_LIFECYCLE,
        component="Controller",
        action="INIT",
        status="OK",
    )
    engine.emit_heartbeat(
        state=HeartbeatState.HEALTHY,
        cycles_processed=600,
        virtual_equity=final_equity,
        realized_pnl=realized_pnl,
    )
    engine.generate_summary()

    return sess_dir


def _build_mock_execution_report(
    *,
    campaign_id: str = "CAMP_ACCEPT_TEST",
    status: CampaignOrchestratorStatus = CampaignOrchestratorStatus.CUTOVER_READY,
    cutover_ready: bool = True,
    soak_hours: float = 12.5,
    total_cycles: int = 1200,
    passed_sessions: int = 2,
    failed_sessions: int = 0,
    partial_sessions: int = 0,
    realized_pnl: float = 1000.0,
    operator_approval: bool = True,
) -> dict[str, Any]:
    """Build a mock execution report dict for acceptance testing."""
    summaries = []
    for i in range(passed_sessions):
        summaries.append({
            "session_id": f"SHADOW_SESSION_{i}",
            "target_date": f"2026-10-{19+i}",
            "status": CampaignSessionStatus.COMPLETED.value,
            "premarket_verified": True,
            "cycles_processed": total_cycles // max(passed_sessions, 1),
            "soak_hours": soak_hours / max(passed_sessions, 1),
            "realized_pnl": realized_pnl / max(passed_sessions, 1),
            "open_positions_remaining": 0,
            "reconciliation_verdict": "PASS",
            "error_message": None,
        })

    payload = {
        "allowed": False,
        "campaign_id": campaign_id,
        "code_version": "SB-PAPER-05.1",
        "cumulative_realized_pnl": realized_pnl,
        "cumulative_soak_hours": soak_hours,
        "cutover_ready": cutover_ready,
        "evaluated_at": "2026-10-20T18:00:00+00:00",
        "failed_sessions": failed_sessions,
        "live_locked": True,
        "operator_approval": operator_approval,
        "output_dir": "/tmp/test",
        "passed_sessions": passed_sessions,
        "partial_sessions": partial_sessions,
        "session_summaries": summaries,
        "signoff_report": None,
        "status": status.value,
        "total_cycles_processed": total_cycles,
        "total_sessions_executed": passed_sessions + failed_sessions + partial_sessions,
        "total_sessions_planned": passed_sessions + failed_sessions + partial_sessions,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


def _build_mock_signoff_report(
    *,
    ready: bool = True,
    live_locked: bool = True,
    allowed: bool = False,
) -> dict[str, Any]:
    """Build a mock production gate signoff report dict."""
    payload = {
        "allowed": allowed,
        "champion_model_hash": "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32",
        "champion_model_version": "phase9-logistic-v1",
        "checklist": {"gate_1": True, "gate_2": True},
        "code_version": "SB-PAPER-04.1",
        "cumulative_realized_pnl": 1000.0,
        "cumulative_soak_hours": 12.5,
        "deployment_decision": "AUTHORIZED" if ready else "BLOCKED",
        "evaluated_at": "2026-10-20T18:00:00+00:00",
        "failed_gates": [],
        "failed_sessions": 0,
        "individual_criteria": [],
        "live_locked": live_locked,
        "operator_approval": True,
        "output_dir": "/tmp/test",
        "passed_sessions": 2,
        "partial_sessions": 0,
        "protected_memory_hash": "bf8544974573d438bf462f4ecbffb7f5aca5ea30df308ff3cd4b27ded4e2ae39",
        "readiness_ready": ready,
        "reconciliation_reports": [],
        "status": "PASS" if ready else "BLOCKED",
        "total_cycles_processed": 1200,
        "total_sessions_evaluated": 2,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


def _build_mock_recovery_report(
    *,
    status: str = "RECOVERED",
    still_failed: int = 0,
    quarantined: int = 0,
    allowed: bool = False,
) -> dict[str, Any]:
    """Build a mock recovery report dict."""
    payload = {
        "allowed": allowed,
        "campaign_id": "CAMP_ACCEPT_TEST",
        "code_version": "SB-PAPER-05.2",
        "cumulative_realized_pnl": 1000.0,
        "cumulative_soak_hours": 12.5,
        "dry_run": False,
        "evaluated_at": "2026-10-20T18:00:00+00:00",
        "execution_report": None,
        "live_locked": True,
        "newly_executed": 0,
        "output_dir": "/tmp/test",
        "quarantined": quarantined,
        "retried_sessions": 0,
        "retry_exhausted": 0,
        "session_actions": [],
        "skipped_completed": 2,
        "status": status,
        "still_failed": still_failed,
        "total_cycles_processed": 1200,
        "total_sessions": 2,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return payload


import hashlib
from typing import Any


# ── Test 1: Full acceptance pass ───────────────────────────────────────


def test_acceptance_full_pass():
    """Verify full acceptance with all upstream reports passing and operator approval."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_dir = base_dir / "out"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_0", start_dt=t1_open, end_dt=t1_close)

        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_1", start_dt=t2_open, end_dt=t2_close)

        config = ShadowCampaignConfig(
            campaign_id="CAMP_ACCEPT_PASS",
            min_soak_hours=12.0,
            operator_approval=True,
            output_dir=out_dir,
        )

        exec_report = _build_mock_execution_report()
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            signoff_report=signoff_report,
            session_dirs=[sessions_dir / "SHADOW_SESSION_0", sessions_dir / "SHADOW_SESSION_1"],
            operator_approval=True,
            output_dir=out_dir,
        )

        assert report.status in (AcceptanceStatus.ACCEPTED, AcceptanceStatus.CONDITIONALLY_ACCEPTED)
        assert report.accepted is True
        assert report.allowed is False
        assert report.live_locked is True
        assert len(report.fingerprint) == 64
        assert len(report.upstream_fingerprints) >= 2  # exec + signoff at minimum

        # Verify artifacts
        assert (out_dir / "shadow_campaign_acceptance_report.json").is_file()
        assert (out_dir / "shadow_campaign_acceptance_report.md").is_file()


# ── Test 2: Rejection on failed sessions ──────────────────────────────


def test_acceptance_rejected_failed_sessions():
    """Verify acceptance is rejected when execution report has failed sessions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_FAIL")

        exec_report = _build_mock_execution_report(failed_sessions=1, passed_sessions=1)
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            signoff_report=signoff_report,
            operator_approval=True,
            output_dir=out_dir,
        )

        assert report.status == AcceptanceStatus.REJECTED
        assert report.accepted is False
        assert report.allowed is False


# ── Test 3: Blocked without operator approval ─────────────────────────


def test_acceptance_blocked_no_operator_approval():
    """Verify acceptance is blocked when operator approval is missing."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_NO_APPROVAL")

        exec_report = _build_mock_execution_report()
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            signoff_report=signoff_report,
            operator_approval=False,
            output_dir=out_dir,
        )

        assert report.status == AcceptanceStatus.BLOCKED
        assert report.accepted is False
        assert report.operator_approval is False


# ── Test 4: Rejection without execution report ────────────────────────


def test_acceptance_rejected_no_execution_report():
    """Verify acceptance is rejected when no execution report is provided."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_NO_EXEC")

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=None,
            signoff_report=_build_mock_signoff_report(),
            operator_approval=True,
            output_dir=out_dir,
        )

        assert report.accepted is False
        assert report.allowed is False


# ── Test 5: Recovery report integration ───────────────────────────────


def test_acceptance_with_recovery_report():
    """Verify acceptance integrates recovery report in provenance chain."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_WITH_RECOVERY", min_soak_hours=5.0)

        exec_report = _build_mock_execution_report(soak_hours=6.0, total_cycles=500)
        recovery_report = _build_mock_recovery_report()
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            recovery_report=recovery_report,
            signoff_report=signoff_report,
            operator_approval=True,
            output_dir=out_dir,
        )

        assert report.recovery_performed is True
        assert report.accepted is True
        assert report.allowed is False
        # Should have exec + recovery + signoff = 3 upstream fingerprints
        assert len(report.upstream_fingerprints) >= 3

        # Recovery upstream should be present
        recovery_fps = [u for u in report.upstream_fingerprints if u.source == "CampaignRecoveryReport"]
        assert len(recovery_fps) == 1
        assert recovery_fps[0].valid is True


# ── Test 6: Rejection with incomplete recovery ────────────────────────


def test_acceptance_rejected_incomplete_recovery():
    """Verify acceptance is rejected when recovery has still-failed sessions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_RECOV_FAIL")

        exec_report = _build_mock_execution_report()
        recovery_report = _build_mock_recovery_report(
            status="PARTIALLY_RECOVERED", still_failed=1
        )
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            recovery_report=recovery_report,
            signoff_report=signoff_report,
            operator_approval=True,
            output_dir=out_dir,
        )

        assert report.accepted is False
        assert report.allowed is False


# ── Test 7: Fail-closed — live broker env ─────────────────────────────


def test_acceptance_fail_closed_live_broker_env():
    """Verify acceptance gate fails closed if STOCK_BOT_LIVE_BROKER_ENABLED is true."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_BROKER_FAIL")

        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            gate = ShadowCampaignAcceptanceGate(config=config)
            with pytest.raises(CampaignAcceptanceError, match="Safety Invariant Violation"):
                gate.verify(
                    execution_report=_build_mock_execution_report(),
                    operator_approval=True,
                    output_dir=out_dir,
                )


# ── Test 8: Fail-closed — memory tampering ────────────────────────────


def test_acceptance_fail_closed_memory_tampering():
    """Verify acceptance fails closed if protected memory hash is corrupted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        mem_dir = fake_repo / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "long_term_memory.json").write_text("{\"corrupted\": true}", encoding="utf-8")

        config = ShadowCampaignConfig(campaign_id="CAMP_MEM_FAIL")
        gate = ShadowCampaignAcceptanceGate(config=config, repo_root=fake_repo)

        with pytest.raises(CampaignAcceptanceError, match="Protected memory hash mismatch"):
            gate.verify(
                execution_report=_build_mock_execution_report(),
                operator_approval=True,
                output_dir=fake_repo / "out",
            )


# ── Test 9: Fail-closed — model tampering ─────────────────────────────


def test_acceptance_fail_closed_model_tampering():
    """Verify acceptance fails closed if champion model weights are corrupted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        models_dir = fake_repo / "data" / "models" / "phase9"
        models_dir.mkdir(parents=True, exist_ok=True)
        (models_dir / "phase9_logistic_v1.pkl").write_bytes(b"tampered_weights")

        config = ShadowCampaignConfig(campaign_id="CAMP_MODEL_FAIL")
        gate = ShadowCampaignAcceptanceGate(config=config, repo_root=fake_repo)

        with pytest.raises(CampaignAcceptanceError, match="Champion model weights mismatch"):
            gate.verify(
                execution_report=_build_mock_execution_report(),
                operator_approval=True,
                output_dir=fake_repo / "out",
            )


# ── Test 10: Deterministic fingerprint ─────────────────────────────────


def test_acceptance_deterministic_fingerprint():
    """Verify deterministic acceptance certificate fingerprint reproducibility."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        fixed_time = datetime(2026, 10, 20, 18, 0, 0, tzinfo=timezone.utc)
        config = ShadowCampaignConfig(
            campaign_id="CAMP_FP_TEST",
            min_soak_hours=5.0,
        )

        exec_report = _build_mock_execution_report(soak_hours=6.0)
        signoff_report = _build_mock_signoff_report()

        g1 = ShadowCampaignAcceptanceGate(config=config, clock=lambda: fixed_time)
        g2 = ShadowCampaignAcceptanceGate(config=config, clock=lambda: fixed_time)

        r1 = g1.verify(execution_report=exec_report, signoff_report=signoff_report, operator_approval=True, output_dir=out_dir)
        r2 = g2.verify(execution_report=exec_report, signoff_report=signoff_report, operator_approval=True, output_dir=out_dir)

        assert r1.fingerprint == r2.fingerprint
        assert len(r1.fingerprint) == 64


# ── Test 11: allowed=False invariant ───────────────────────────────────


def test_acceptance_allowed_false_invariant():
    """Verify allowed=False is strictly preserved across all acceptance paths."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_ALLOWED_CHECK")

        gate = ShadowCampaignAcceptanceGate(config=config)

        # Accepted path
        exec_report = _build_mock_execution_report(soak_hours=15.0)
        signoff_report = _build_mock_signoff_report()
        accepted_rep = gate.verify(
            execution_report=exec_report,
            signoff_report=signoff_report,
            operator_approval=True,
            output_dir=out_dir,
        )
        assert accepted_rep.allowed is False
        assert accepted_rep.to_dict()["allowed"] is False
        assert "allowed=False" in accepted_rep.to_markdown()

        # Rejected path
        rejected_rep = gate.verify(
            execution_report=None,
            operator_approval=True,
            output_dir=out_dir,
        )
        assert rejected_rep.allowed is False
        assert rejected_rep.to_dict()["allowed"] is False


# ── Test 12: CLI runner ────────────────────────────────────────────────


def test_acceptance_cli_runner():
    """Verify CLI runner behavior with JSON loading and strict mode."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        out_json = base_dir / "acceptance.json"
        out_md = base_dir / "acceptance.md"

        # Write mock reports to JSON files
        exec_path = base_dir / "exec_report.json"
        exec_path.write_text(json.dumps(_build_mock_execution_report(soak_hours=15.0)), encoding="utf-8")

        signoff_path = base_dir / "signoff_report.json"
        signoff_path.write_text(json.dumps(_build_mock_signoff_report()), encoding="utf-8")

        # Passing run with operator approval
        rc_pass = run_campaign_acceptance_cli([
            "--execution-report", str(exec_path),
            "--signoff-report", str(signoff_path),
            "--operator-approval",
            "--min-soak-hours", "12.0",
            "--output", str(out_json),
            "--report-md", str(out_md),
            "--strict",
        ])
        assert rc_pass == 0
        assert out_json.is_file()
        assert out_md.is_file()

        # Parse and verify
        loaded = json.loads(out_json.read_text(encoding="utf-8"))
        assert loaded["allowed"] is False
        assert loaded["code_version"] == "SB-PAPER-05.3"

        # Failing run without operator approval
        rc_fail = run_campaign_acceptance_cli([
            "--execution-report", str(exec_path),
            "--signoff-report", str(signoff_path),
            "--min-soak-hours", "12.0",
            "--strict",
        ])
        assert rc_fail == 1


# ── Test 13: Upstream fingerprint chain integrity ──────────────────────


def test_acceptance_upstream_fingerprint_chain():
    """Verify upstream fingerprint provenance chain correctly references all reports."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_CHAIN_TEST", min_soak_hours=5.0)

        exec_report = _build_mock_execution_report(soak_hours=6.0)
        recovery_report = _build_mock_recovery_report()
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            recovery_report=recovery_report,
            signoff_report=signoff_report,
            operator_approval=True,
            output_dir=out_dir,
        )

        # Check all upstream sources are represented
        sources = {u.source for u in report.upstream_fingerprints}
        assert "CampaignExecutionReport" in sources
        assert "CampaignRecoveryReport" in sources
        assert "ProductionGateSignoff" in sources

        # All fingerprints should be valid 64-char hex
        for u in report.upstream_fingerprints:
            assert len(u.fingerprint) == 64
            assert u.valid is True


# ── Test 14: Rejection on signoff not ready ────────────────────────────


def test_acceptance_rejected_signoff_not_ready():
    """Verify acceptance is rejected when production gate signoff reports not ready."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        config = ShadowCampaignConfig(campaign_id="CAMP_SIGNOFF_BLOCKED")

        exec_report = _build_mock_execution_report()
        signoff_report = _build_mock_signoff_report(ready=False)

        gate = ShadowCampaignAcceptanceGate(config=config)
        report = gate.verify(
            execution_report=exec_report,
            signoff_report=signoff_report,
            operator_approval=True,
            output_dir=out_dir,
        )

        assert report.accepted is False
        assert report.allowed is False


# ── Test 15: Idempotency ──────────────────────────────────────────────


def test_acceptance_idempotency():
    """Verify running acceptance twice on same data produces consistent results."""
    with tempfile.TemporaryDirectory() as tmpdir:
        out_dir = Path(tmpdir) / "out"
        fixed_time = datetime(2026, 10, 20, 18, 0, 0, tzinfo=timezone.utc)
        config = ShadowCampaignConfig(
            campaign_id="CAMP_IDEM_TEST",
            min_soak_hours=5.0,
        )

        exec_report = _build_mock_execution_report(soak_hours=6.0)
        signoff_report = _build_mock_signoff_report()

        gate = ShadowCampaignAcceptanceGate(config=config, clock=lambda: fixed_time)

        r1 = gate.verify(execution_report=exec_report, signoff_report=signoff_report, operator_approval=True, output_dir=out_dir)
        r2 = gate.verify(execution_report=exec_report, signoff_report=signoff_report, operator_approval=True, output_dir=out_dir)

        assert r1.status == r2.status
        assert r1.accepted == r2.accepted
        assert r1.fingerprint == r2.fingerprint
        assert r1.allowed is False
        assert r2.allowed is False

