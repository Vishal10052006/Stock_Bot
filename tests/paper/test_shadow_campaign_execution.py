"""Regression test suite for Live Shadow Soak Campaign Execution Engine & Dispatcher (SB-PAPER-05.1)."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import pytest
import tempfile
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from trading.paper.paper_journal import JournalEventType, PaperJournalWriter
from trading.paper.shadow_campaign_orchestrator import (
    CampaignOrchestratorStatus,
    CampaignSessionStatus,
    ShadowCampaignConfig,
)
from trading.paper.shadow_campaign_execution import (
    CampaignExecutionError,
    ShadowCampaignExecutionEngine,
    ShadowCampaignExecutionReport,
    ShadowSessionPlan,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowTelemetryEngine,
    TelemetryEventType,
)
from scripts.trading.run_shadow_campaign_execution import run_campaign_execution_cli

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
    emergency_alerts: int = 0,
    critical_alerts: int = 0,
    cadence_gaps: int = 2,
    watcher_blocked: bool = False,
) -> Path:
    """Create a fully compliant mock session directory structure for execution testing."""
    sess_dir = base_dir / session_id
    journals_dir = sess_dir / "journals"
    virtual_dir = sess_dir / "virtual_sessions" / session_id
    telemetry_dir = sess_dir / "telemetry"

    journals_dir.mkdir(parents=True, exist_ok=True)
    virtual_dir.mkdir(parents=True, exist_ok=True)
    telemetry_dir.mkdir(parents=True, exist_ok=True)

    # 1. Journal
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

    # 2. Virtual account summary
    acc_summary = {
        "session_id": session_id,
        "initial_equity": initial_equity,
        "final_equity": final_equity,
        "realized_pnl": realized_pnl,
        "open_positions_count": open_positions,
    }
    (virtual_dir / "account_summary.json").write_text(json.dumps(acc_summary), encoding="utf-8")

    # 3. Cadence monitoring report
    cadence_rep = {
        "session_id": session_id,
        "status": "CRITICAL_BLOCKED" if watcher_blocked else "HEALTHY",
        "cadence_gaps_detected": cadence_gaps,
        "missing_snapshots_count": 0,
        "stale_snapshots_count": 0,
    }
    (sess_dir / "cadence_monitoring_report.json").write_text(json.dumps(cadence_rep), encoding="utf-8")

    # 4. Telemetry logs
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
    if emergency_alerts > 0:
        for _ in range(emergency_alerts):
            engine.emit_alert(
                code="CRITICAL_FAILURE",
                severity=AlertSeverity.EMERGENCY,
                source_component="Test",
                message="Emergency test alert",
            )
    if critical_alerts > 0:
        for _ in range(critical_alerts):
            engine.emit_alert(
                code="FEED_ERROR",
                severity=AlertSeverity.CRITICAL,
                source_component="Test",
                message="Critical feed alert",
            )
    engine.generate_summary()

    return sess_dir


def test_campaign_execution_full_pass():
    """Verify executing multi-session campaign achieves CUTOVER_READY status and allowed=False."""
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
            campaign_id="CAMP_EXEC_PASS",
            base_dir=sessions_dir,
            min_soak_hours=12.0,
            operator_approval=True,
            output_dir=out_dir,
        )
        engine = ShadowCampaignExecutionEngine(config=config)
        plans = [
            ShadowSessionPlan(target_date="2026-10-19"),
            ShadowSessionPlan(target_date="2026-10-20"),
        ]
        report = engine.execute_campaign(plans)

        assert report.status == CampaignOrchestratorStatus.CUTOVER_READY
        assert report.cutover_ready is True
        # Non-negotiable security invariant: live execution remains strictly locked
        assert report.allowed is False
        assert report.live_locked is True
        assert report.passed_sessions == 2
        assert report.failed_sessions == 0
        assert report.cumulative_soak_hours >= 12.0
        assert len(report.fingerprint) == 64

        # Verify artifacts
        assert (out_dir / "shadow_campaign_execution_report.json").is_file()
        assert (out_dir / "shadow_campaign_execution_report.md").is_file()


def test_campaign_execution_insufficient_soak():
    """Verify campaign with insufficient soak duration fails cutover certification."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 10, 15, tzinfo=IST)  # Only 1.0h
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t_open, end_dt=t_close)

        config = ShadowCampaignConfig(
            campaign_id="CAMP_EXEC_SHORT",
            base_dir=sessions_dir,
            min_soak_hours=12.0,
            operator_approval=True,
            output_dir=base_dir / "out",
        )
        engine = ShadowCampaignExecutionEngine(config=config)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]
        report = engine.execute_campaign(plans)

        assert report.status == CampaignOrchestratorStatus.BLOCKED
        assert report.cutover_ready is False
        assert report.allowed is False


def test_campaign_execution_missing_operator_approval():
    """Verify missing operator approval blocks campaign cutover."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)
        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261020", start_dt=t2_open, end_dt=t2_close)

        config = ShadowCampaignConfig(
            campaign_id="CAMP_EXEC_NO_APPROVAL",
            base_dir=sessions_dir,
            min_soak_hours=12.0,
            operator_approval=False,  # Human signoff withheld
            output_dir=base_dir / "out",
        )
        engine = ShadowCampaignExecutionEngine(config=config)
        plans = [
            ShadowSessionPlan(target_date="2026-10-19"),
            ShadowSessionPlan(target_date="2026-10-20"),
        ]
        report = engine.execute_campaign(plans)

        assert report.status == CampaignOrchestratorStatus.BLOCKED
        assert report.cutover_ready is False
        assert report.operator_approval is False


def test_campaign_execution_fail_closed_live_broker_env():
    """Verify execution engine fails closed immediately if STOCK_BOT_LIVE_BROKER_ENABLED is true."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=base_dir / "out")
            engine = ShadowCampaignExecutionEngine(config=config)
            plans = [ShadowSessionPlan(target_date="2026-10-19")]
            with pytest.raises(CampaignExecutionError, match="Safety Invariant Violation"):
                engine.execute_campaign(plans)


def test_campaign_execution_fail_closed_memory_tampering():
    """Verify execution engine fails closed if protected memory hash is corrupted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        mem_dir = fake_repo / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "long_term_memory.json").write_text("{\"corrupted\": true}", encoding="utf-8")

        sessions_dir = fake_repo / "sessions"
        config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=fake_repo / "out")
        engine = ShadowCampaignExecutionEngine(config=config, repo_root=fake_repo)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]

        with pytest.raises(CampaignExecutionError, match="Protected memory hash mismatch"):
            engine.execute_campaign(plans)


def test_campaign_execution_fail_closed_model_tampering():
    """Verify execution engine fails closed if champion model weights are corrupted."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        models_dir = fake_repo / "data" / "models" / "phase9"
        models_dir.mkdir(parents=True, exist_ok=True)
        (models_dir / "phase9_logistic_v1.pkl").write_bytes(b"tampered_weights")

        sessions_dir = fake_repo / "sessions"
        config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=fake_repo / "out")
        engine = ShadowCampaignExecutionEngine(config=config, repo_root=fake_repo)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]

        with pytest.raises(CampaignExecutionError, match="Champion model weights mismatch"):
            engine.execute_campaign(plans)


def test_campaign_execution_fail_closed_premarket_weekend():
    """Verify attempting to run a session on a weekend fails closed at pre-market verification."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        # 2026-10-18 is Sunday (weekend)
        config = ShadowCampaignConfig(base_dir=sessions_dir, output_dir=base_dir / "out")
        engine = ShadowCampaignExecutionEngine(config=config)
        summary = engine.execute_session(ShadowSessionPlan(target_date="2026-10-18"))

        assert summary.status == CampaignSessionStatus.ABORTED
        assert summary.premarket_verified is False
        assert summary.reconciliation_verdict == "PREMARKET_FAILED"


def test_campaign_execution_deterministic_fingerprint():
    """Verify deterministic campaign execution audit fingerprint reproducibility."""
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

        eng1 = ShadowCampaignExecutionEngine(config=config, clock=lambda: fixed_time)
        eng2 = ShadowCampaignExecutionEngine(config=config, clock=lambda: fixed_time)

        plans = [ShadowSessionPlan(target_date="2026-10-19")]
        rep1 = eng1.execute_campaign(plans)
        rep2 = eng2.execute_campaign(plans)

        assert rep1.fingerprint == rep2.fingerprint
        assert len(rep1.fingerprint) == 64


def test_campaign_execution_cli_runner():
    """Verify CLI runner behavior with strict mode."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_json = base_dir / "exec.json"
        out_md = base_dir / "exec.md"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261019", start_dt=t1_open, end_dt=t1_close)
        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        _create_mock_finalized_session(sessions_dir, "SHADOW_SESSION_20261020", start_dt=t2_open, end_dt=t2_close)

        # Passing run with operator approval and strict mode
        rc_pass = run_campaign_execution_cli([
            "--target-dates", "2026-10-19", "2026-10-20",
            "--sessions-base-dir", str(sessions_dir),
            "--operator-approval",
            "--min-soak-hours", "12.0",
            "--output", str(out_json),
            "--report-md", str(out_md),
            "--strict",
        ])
        assert rc_pass == 0
        assert out_json.is_file()
        assert out_md.is_file()

        # Failing run without operator approval under strict mode
        rc_fail = run_campaign_execution_cli([
            "--target-dates", "2026-10-19", "2026-10-20",
            "--sessions-base-dir", str(sessions_dir),
            "--min-soak-hours", "12.0",
            "--strict",
        ])
        assert rc_fail == 1


def test_campaign_execution_fail_closed_unclosed_positions():
    """Verify execution engine fails closed if any session leaves unclosed open positions at close."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        # Session left 1 open position at close
        _create_mock_finalized_session(
            sessions_dir,
            "SHADOW_SESSION_20261019",
            start_dt=t1_open,
            end_dt=t1_close,
            open_positions=1,
        )

        config = ShadowCampaignConfig(
            base_dir=sessions_dir,
            min_soak_hours=1.0,
            operator_approval=True,
            output_dir=base_dir / "out",
        )
        engine = ShadowCampaignExecutionEngine(config=config)
        plans = [ShadowSessionPlan(target_date="2026-10-19")]
        report = engine.execute_campaign(plans)

        assert report.status == CampaignOrchestratorStatus.FAILED
        assert report.cutover_ready is False

