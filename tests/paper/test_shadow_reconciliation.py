"""Regression test suite for Live Shadow Session Post-Market Reconciliation & Campaign Audit (SB-PAPER-03.4)."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import pytest
import tempfile
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from trading.paper.paper_journal import JournalEventType, PaperJournalWriter
from trading.paper.shadow_session_controller import (
    ShadowSessionConfig,
    ShadowSessionController,
    ShadowSessionState,
)
from trading.paper.shadow_reconciliation import (
    ReconciliationCheckType,
    ReconciliationVerdict,
    ShadowCampaignReconciler,
    ShadowCampaignReconciliationReport,
    ShadowSessionReconciler,
    ShadowSessionReconciliationReport,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowTelemetryEngine,
    TelemetryEventType,
)
from scripts.trading.run_shadow_reconciliation import run_reconciliation_cli

IST = ZoneInfo("Asia/Kolkata")


def _create_mock_session_dir(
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
    """Create a fully compliant mock session directory structure for reconciliation testing."""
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
        cycles_processed=1,
        virtual_equity=final_equity,
        realized_pnl=realized_pnl,
    )
    if emergency_alerts > 0:
        for i in range(emergency_alerts):
            engine.emit_alert(
                code="CRITICAL_FAILURE",
                severity=AlertSeverity.EMERGENCY,
                source_component="Test",
                message="Emergency test alert",
            )
    if critical_alerts > 0:
        for i in range(critical_alerts):
            engine.emit_alert(
                code="FEED_ERROR",
                severity=AlertSeverity.CRITICAL,
                source_component="Test",
                message="Critical feed alert",
            )
    engine.generate_summary()

    return sess_dir


def test_full_session_reconciliation_pass():
    """Verify clean full-window trading session reconciles to PASS verdict."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        # Full NSE window: 09:15 to 15:30 IST
        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)

        sess_dir = _create_mock_session_dir(
            base_dir,
            "FULL_PASS_SESSION",
            start_dt=t_open,
            end_dt=t_close,
            initial_equity=100_000.0,
            final_equity=101_200.0,
            realized_pnl=1_200.0,
            open_positions=0,
            emergency_alerts=0,
            critical_alerts=0,
            cadence_gaps=1,
        )

        reconciler = ShadowSessionReconciler(session_dir=sess_dir, allow_partial=True)
        report = reconciler.reconcile()

        assert report.verdict is ReconciliationVerdict.PASS
        assert report.is_partial is False
        assert report.open_positions_remaining == 0
        assert report.net_realized_pnl == 1_200.0
        assert report.live_locked is True
        assert (sess_dir / "shadow_reconciliation_report.json").is_file()
        assert (sess_dir / "shadow_reconciliation_report.md").is_file()


def test_partial_window_session_reconciliation():
    """Verify incomplete window trading session reconciles to PARTIAL verdict."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        # Partial morning start: 10:45 to 15:30 IST (missing open)
        t_start = datetime(2026, 10, 19, 10, 45, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)

        sess_dir = _create_mock_session_dir(
            base_dir,
            "PARTIAL_SESSION",
            start_dt=t_start,
            end_dt=t_close,
        )

        # 1. When allow_partial=True -> PARTIAL
        reconciler_allow = ShadowSessionReconciler(session_dir=sess_dir, allow_partial=True)
        rep_allow = reconciler_allow.reconcile()
        assert rep_allow.verdict is ReconciliationVerdict.PARTIAL
        assert rep_allow.is_partial is True

        # 2. When allow_partial=False -> FAIL
        reconciler_strict = ShadowSessionReconciler(session_dir=sess_dir, allow_partial=False)
        rep_strict = reconciler_strict.reconcile()
        assert rep_strict.verdict is ReconciliationVerdict.FAIL


def test_fail_closed_on_live_broker_env_variable():
    """Verify live broker enabled environment flag immediately causes FAIL verdict."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)

        sess_dir = _create_mock_session_dir(base_dir, "LIVE_BROKER_FAIL", start_dt=t_open, end_dt=t_close)

        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            reconciler = ShadowSessionReconciler(session_dir=sess_dir)
            rep = reconciler.reconcile()
            assert rep.verdict is ReconciliationVerdict.FAIL
            assert any(not c.passed and c.check_type == ReconciliationCheckType.BROKER_EXECUTION_LOCKED for c in rep.checks)


def test_fail_closed_on_unclosed_open_positions():
    """Verify remaining unclosed positions at session close cause FAIL verdict."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)

        sess_dir = _create_mock_session_dir(
            base_dir,
            "UNCLOSED_POS_FAIL",
            start_dt=t_open,
            end_dt=t_close,
            open_positions=2,  # 2 unclosed positions remaining!
        )

        reconciler = ShadowSessionReconciler(session_dir=sess_dir)
        rep = reconciler.reconcile()
        assert rep.verdict is ReconciliationVerdict.FAIL
        assert any(not c.passed and c.check_type == ReconciliationCheckType.POSITIONS_SQUARED_OFF for c in rep.checks)


def test_fail_closed_on_emergency_alerts_or_circuit_breaker():
    """Verify emergency alerts or blocked watcher cause FAIL verdict."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)

        sess_dir = _create_mock_session_dir(
            base_dir,
            "EMERGENCY_FAIL",
            start_dt=t_open,
            end_dt=t_close,
            emergency_alerts=1,
            watcher_blocked=True,
        )

        reconciler = ShadowSessionReconciler(session_dir=sess_dir)
        rep = reconciler.reconcile()
        assert rep.verdict is ReconciliationVerdict.FAIL
        assert rep.emergency_alerts >= 1


def test_multi_day_shadow_campaign_aggregation():
    """Verify multi-session campaign aggregation computes correct cumulative metrics."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        t_open1 = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close1 = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        t_open2 = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t_close2 = datetime(2026, 10, 20, 15, 30, tzinfo=IST)

        dir1 = _create_mock_session_dir(
            base_dir, "SESSION_DAY1",
            start_dt=t_open1, end_dt=t_close1,
            realized_pnl=1_000.0,
        )
        dir2 = _create_mock_session_dir(
            base_dir, "SESSION_DAY2",
            start_dt=t_open2, end_dt=t_close2,
            realized_pnl=1_500.0,
        )

        campaign = ShadowCampaignReconciler(
            session_dirs=[dir1, dir2],
            campaign_id="OCT_TEST_CAMPAIGN",
        )
        camp_rep = campaign.reconcile_campaign()

        assert camp_rep.campaign_id == "OCT_TEST_CAMPAIGN"
        assert camp_rep.sessions_count == 2
        assert camp_rep.passed_sessions == 2
        assert camp_rep.failed_sessions == 0
        assert camp_rep.overall_verdict is ReconciliationVerdict.PASS
        assert camp_rep.cumulative_realized_pnl == 2_500.0
        assert camp_rep.cumulative_soak_hours >= 12.0


def test_controller_auto_reconciliation_integration():
    """Verify ShadowSessionController triggers post-market reconciliation on finalize_session()."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        clock_dt = datetime(2026, 10, 19, 4, 1, 0, tzinfo=timezone.utc)

        cfg = ShadowSessionConfig(
            target_date=date(2026, 10, 19),
            session_id="AUTO_RECONCILE_SESSION",
            base_output_dir=base_dir,
            require_live_market=False,
            enable_telemetry=True,
        )
        controller = ShadowSessionController(
            config=cfg,
            clock=lambda: clock_dt,
        )
        sess_dir = controller.initialize_session()
        controller.finalize_session()

        # Check reconciliation report was generated automatically
        assert (sess_dir / "shadow_reconciliation_report.json").is_file()
        assert (sess_dir / "shadow_reconciliation_report.md").is_file()

        rep_data = json.loads((sess_dir / "shadow_reconciliation_report.json").read_text(encoding="utf-8"))
        assert rep_data["session_id"] == "AUTO_RECONCILE_SESSION"
        assert rep_data["verdict"] in ("PASS", "PARTIAL")


def test_reconciliation_cli_runner():
    """Verify CLI runner handles single session and campaign reconciliation cleanly."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)

        sess_dir = _create_mock_session_dir(
            base_dir,
            "CLI_SESSION",
            start_dt=t_open,
            end_dt=t_close,
        )

        out_json = base_dir / "reconciliation.json"
        out_md = base_dir / "reconciliation.md"

        # 1. Single session CLI
        exit_code = run_reconciliation_cli([
            "--session-dir", str(sess_dir),
            "--output", str(out_json),
            "--report-md", str(out_md),
            "--strict",
        ])
        assert exit_code == 0
        assert out_json.is_file()
        assert out_md.is_file()

        # 2. Campaign CLI
        camp_json = base_dir / "camp.json"
        camp_code = run_reconciliation_cli([
            "--sessions-base-dir", str(base_dir),
            "--output", str(camp_json),
            "--strict",
        ])
        assert camp_code == 0
        assert camp_json.is_file()
