"""Regression test suite for Live Shadow Soak Campaign Resume & Recovery Harness (SB-PAPER-05.2)."""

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
)
from trading.paper.shadow_campaign_execution import ShadowSessionPlan
from trading.paper.shadow_campaign_recovery import (
    CampaignRecoveryError,
    CampaignRecoveryReport,
    CampaignRecoveryStatus,
    RecoveryActionType,
    SessionRecoveryAction,
    ShadowCampaignRecoveryHarness,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowTelemetryEngine,
    TelemetryEventType,
)
from scripts.trading.run_shadow_campaign_recovery import run_campaign_recovery_cli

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
    watcher_blocked: bool = False,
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
        "status": "CRITICAL_BLOCKED" if watcher_blocked else "HEALTHY",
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


def _create_interrupted_session(base_dir: Path, session_id: str) -> Path:
    """Create a session directory with journal entries but no finalization."""
    sess_dir = base_dir / session_id
    journals_dir = sess_dir / "journals"
    journals_dir.mkdir(parents=True, exist_ok=True)

    j_path = journals_dir / f"{session_id}.jsonl"
    writer = PaperJournalWriter(path=j_path, session_id=session_id)
    writer.append(
        JournalEventType.SESSION_INIT,
        {
            "initial_equity": 100_000.0,
            "fee_bps": 5.0,
            "slippage_bps": 2.0,
            "session_cutoff_time": "15:15",
            "market_timezone": "Asia/Kolkata",
            "target_date": "2026-10-21",
        },
        timestamp=datetime(2026, 10, 21, 9, 15, tzinfo=IST),
    )
    return sess_dir


# ── Test 1: Full recovery with all sessions already complete ───────────


def test_recovery_skip_all_completed():
    """Verify recovery skips all sessions that are already finalized and achieves RECOVERED status."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_dir = base_dir / "out"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)

        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261020", start_dt=t2_open, end_dt=t2_close)

        config = ShadowCampaignConfig(
            campaign_id="CAMP_RECOVERY_SKIP",
            base_dir=sessions_dir,
            min_soak_hours=12.0,
            operator_approval=True,
            output_dir=out_dir,
        )
        harness = ShadowCampaignRecoveryHarness(config=config, max_retries=2)
        plans = [
            ShadowSessionPlan(target_date="2026-10-19"),
            ShadowSessionPlan(target_date="2026-10-20"),
        ]
        report = harness.recover_campaign(plans)

        assert report.status == CampaignRecoveryStatus.RECOVERED
        assert report.allowed is False
        assert report.skipped_completed == 2
        assert report.retried_sessions == 0
        assert report.newly_executed == 0
        assert report.still_failed == 0
        assert report.cumulative_soak_hours > 0.0
        assert len(report.fingerprint) == 64

        # Verify artifacts persisted
        assert (out_dir / "shadow_campaign_recovery_report.json").is_file()
        assert (out_dir / "shadow_campaign_recovery_report.md").is_file()


# ── Test 2: Dry-run mode produces plan without execution ───────────────


def test_recovery_dry_run():
    """Verify dry-run mode generates recovery plan without executing any sessions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_dir = base_dir / "out"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)
        # Session 2 does not exist → EXECUTE_NEW

        config = ShadowCampaignConfig(
            campaign_id="CAMP_DRY_RUN",
            base_dir=sessions_dir,
            operator_approval=True,
            output_dir=out_dir,
        )
        harness = ShadowCampaignRecoveryHarness(config=config, max_retries=2)
        plans = [
            ShadowSessionPlan(target_date="2026-10-19"),
            ShadowSessionPlan(target_date="2026-10-20"),
        ]
        report = harness.recover_campaign(plans, dry_run=True)

        assert report.status == CampaignRecoveryStatus.DRY_RUN
        assert report.dry_run is True
        assert report.allowed is False
        assert report.skipped_completed == 1
        assert report.newly_executed == 1  # Planned but not executed
        assert len(report.fingerprint) == 64

        # Verify session 2 dir was NOT created (dry run)
        assert not (sessions_dir / "SHADOW_SESSION_20261020").is_dir()


# ── Test 3: Recovery retries interrupted session ───────────────────────


def test_recovery_retry_interrupted_session():
    """Verify recovery detects interrupted sessions and marks them for retry."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_dir = base_dir / "out"

        _create_interrupted_session(sessions_dir, "SHADOW_SESSION_20261021")

        config = ShadowCampaignConfig(
            campaign_id="CAMP_RETRY_INTERRUPTED",
            base_dir=sessions_dir,
            operator_approval=True,
            output_dir=out_dir,
        )
        harness = ShadowCampaignRecoveryHarness(config=config, max_retries=2)
        plans = [ShadowSessionPlan(target_date="2026-10-21")]
        plan_actions = harness.build_recovery_plan(plans)

        assert len(plan_actions) == 1
        assert plan_actions[0].action == RecoveryActionType.RETRY_FAILED
        assert plan_actions[0].prior_status == "INTERRUPTED"
        assert plan_actions[0].prior_attempts < plan_actions[0].max_retries


# ── Test 4: Retry exhaustion prevents infinite retry loops ─────────────


def test_recovery_retry_exhausted():
    """Verify sessions with exhausted retry budget are skipped as SKIP_RETRY_EXHAUSTED."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_dir = base_dir / "out"

        # Create interrupted session with 3 prior attempts (exceeds max_retries=2)
        sess_dir = _create_interrupted_session(sessions_dir, "SHADOW_SESSION_20261021")
        (sess_dir / ".recovery_attempts").write_text("3", encoding="utf-8")

        config = ShadowCampaignConfig(
            campaign_id="CAMP_EXHAUSTED",
            base_dir=sessions_dir,
            operator_approval=True,
            output_dir=out_dir,
        )
        harness = ShadowCampaignRecoveryHarness(config=config, max_retries=2)
        plans = [ShadowSessionPlan(target_date="2026-10-21")]
        report = harness.recover_campaign(plans)

        assert report.still_failed > 0
        assert report.status in (
            CampaignRecoveryStatus.FAILED,
            CampaignRecoveryStatus.PARTIALLY_RECOVERED,
        )
        # Verify the action is marked as exhausted
        exhausted = [a for a in report.session_actions if a.action == RecoveryActionType.SKIP_RETRY_EXHAUSTED]
        assert len(exhausted) == 1
        assert exhausted[0].prior_attempts >= 2


# ── Test 5: Mixed recovery (completed + new sessions) ─────────────────


def test_recovery_mixed_completed_and_new():
    """Verify recovery correctly handles a mix of completed and brand-new sessions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_dir = base_dir / "out"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)
        # Session 2 does not exist → EXECUTE_NEW

        config = ShadowCampaignConfig(
            campaign_id="CAMP_MIXED",
            base_dir=sessions_dir,
            operator_approval=True,
            output_dir=out_dir,
        )
        harness = ShadowCampaignRecoveryHarness(config=config, max_retries=2)
        plans = [
            ShadowSessionPlan(target_date="2026-10-19"),
            ShadowSessionPlan(target_date="2026-10-20"),
        ]
        plan_actions = harness.build_recovery_plan(plans)

        assert len(plan_actions) == 2
        actions_by_id = {a.session_id: a for a in plan_actions}
        assert actions_by_id["SHADOW_SESSION_20261019"].action == RecoveryActionType.SKIP_COMPLETED
        assert actions_by_id["SHADOW_SESSION_20261020"].action == RecoveryActionType.EXECUTE_NEW


# ── Test 6: Safety invariant — live broker lock ────────────────────────


def test_recovery_fail_closed_live_broker_env():
    """Verify recovery harness fails closed immediately if STOCK_BOT_LIVE_BROKER_ENABLED is true."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=base_dir / "out")
            harness = ShadowCampaignRecoveryHarness(config=config)
            plans = [ShadowSessionPlan(target_date="2026-10-19")]
            with pytest.raises(CampaignRecoveryError, match="Safety Invariant Violation"):
                harness.recover_campaign(plans)


# ── Test 7: Safety invariant — memory tampering ───────────────────────


def test_recovery_fail_closed_memory_tampering():
    """Verify recovery fails closed if protected memory hash is corrupted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        mem_dir = fake_repo / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "long_term_memory.json").write_text("{\"corrupted\": true}", encoding="utf-8")

        sessions_dir = fake_repo / "sessions"
        config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=fake_repo / "out")
        harness = ShadowCampaignRecoveryHarness(config=config, repo_root=fake_repo)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]

        with pytest.raises(CampaignRecoveryError, match="Protected memory hash mismatch"):
            harness.recover_campaign(plans)


# ── Test 8: Safety invariant — model tampering ────────────────────────


def test_recovery_fail_closed_model_tampering():
    """Verify recovery fails closed if champion model weights are corrupted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        models_dir = fake_repo / "data" / "models" / "phase9"
        models_dir.mkdir(parents=True, exist_ok=True)
        (models_dir / "phase9_logistic_v1.pkl").write_bytes(b"tampered_weights")

        sessions_dir = fake_repo / "sessions"
        config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=fake_repo / "out")
        harness = ShadowCampaignRecoveryHarness(config=config, repo_root=fake_repo)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]

        with pytest.raises(CampaignRecoveryError, match="Champion model weights mismatch"):
            harness.recover_campaign(plans)


# ── Test 9: Deterministic fingerprint ─────────────────────────────────


def test_recovery_deterministic_fingerprint():
    """Verify deterministic recovery report fingerprint reproducibility."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)

        fixed_time = datetime(2026, 10, 20, 18, 0, 0, tzinfo=timezone.utc)
        config = ShadowCampaignConfig(
            base_dir=sessions_dir,
            min_soak_hours=5.0,
            operator_approval=True,
        )

        h1 = ShadowCampaignRecoveryHarness(config=config, clock=lambda: fixed_time)
        h2 = ShadowCampaignRecoveryHarness(config=config, clock=lambda: fixed_time)

        plans = [ShadowSessionPlan(target_date="2026-10-19")]
        rep1 = h1.recover_campaign(plans)
        rep2 = h2.recover_campaign(plans)

        assert rep1.fingerprint == rep2.fingerprint
        assert len(rep1.fingerprint) == 64


# ── Test 10: CLI runner ───────────────────────────────────────────────


def test_recovery_cli_runner():
    """Verify CLI runner behavior with dry-run and strict modes."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_json = base_dir / "recovery.json"
        out_md = base_dir / "recovery.md"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)
        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261020", start_dt=t2_open, end_dt=t2_close)

        # Dry-run pass
        rc_dry = run_campaign_recovery_cli([
            "--target-dates", "2026-10-19", "2026-10-20",
            "--sessions-base-dir", str(sessions_dir),
            "--dry-run",
            "--output", str(out_json),
            "--report-md", str(out_md),
        ])
        assert rc_dry == 0
        assert out_json.is_file()
        assert out_md.is_file()

        # Strict mode — dry run not RECOVERED → strict fails
        rc_strict = run_campaign_recovery_cli([
            "--target-dates", "2026-10-19", "2026-10-20",
            "--sessions-base-dir", str(sessions_dir),
            "--dry-run",
            "--strict",
        ])
        assert rc_strict == 1  # DRY_RUN is not RECOVERED

        # Strict mode — full recovery should pass
        rc_full = run_campaign_recovery_cli([
            "--target-dates", "2026-10-19", "2026-10-20",
            "--sessions-base-dir", str(sessions_dir),
            "--operator-approval",
            "--strict",
        ])
        assert rc_full == 0


# ── Test 11: allowed=False invariant ──────────────────────────────────


def test_recovery_allowed_false_invariant():
    """Verify allowed=False is strictly preserved across all recovery report paths."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        config = ShadowCampaignConfig(
            base_dir=sessions_dir,
            output_dir=base_dir / "out",
        )
        harness = ShadowCampaignRecoveryHarness(config=config)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]

        # Dry run report
        report = harness.recover_campaign(plans, dry_run=True)
        assert report.allowed is False

        rep_dict = report.to_dict()
        assert rep_dict["allowed"] is False

        md = report.to_markdown()
        assert "allowed=False" in md


# ── Test 12: Idempotency — re-running recovery on same data ──────────


def test_recovery_idempotency():
    """Verify running recovery twice on the same data produces consistent results."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)

        fixed_time = datetime(2026, 10, 20, 18, 0, 0, tzinfo=timezone.utc)
        config = ShadowCampaignConfig(
            base_dir=sessions_dir,
            operator_approval=True,
            output_dir=base_dir / "out",
        )

        harness = ShadowCampaignRecoveryHarness(config=config, clock=lambda: fixed_time)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]

        rep1 = harness.recover_campaign(plans)
        rep2 = harness.recover_campaign(plans)

        assert rep1.status == rep2.status == CampaignRecoveryStatus.RECOVERED
        assert rep1.skipped_completed == rep2.skipped_completed
        assert rep1.still_failed == rep2.still_failed
