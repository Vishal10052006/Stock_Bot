"""Regression test suite for Live Shadow Production Cutover & Deployment Signoff Gate (SB-PAPER-04.1)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pytest
import tempfile
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

from trading.paper.paper_journal import JournalEventType, PaperJournalWriter
from trading.paper.shadow_production_gate import (
    EXPECTED_CHAMPION_HASH,
    EXPECTED_MEMORY_HASH,
    IndividualGateCriteria,
    ShadowProductionGate,
    ShadowProductionGateStatus,
    ShadowProductionSignoffReport,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowTelemetryEngine,
    TelemetryEventType,
)
from scripts.trading.run_shadow_production_gate import run_production_gate_cli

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
    """Create a fully compliant mock session directory structure for gate testing."""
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


def test_shadow_production_gate_full_pass():
    """Verify clean multi-session live shadow campaign achieves PASS readiness and allowed=False."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        output_dir = base_dir / "out"

        # Session 1: 09:15 to 15:30 IST (6.25h)
        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_01", start_dt=t1_open, end_dt=t1_close)

        # Session 2: 09:15 to 15:30 IST (6.25h) -> Total = 12.5h >= 12.0h
        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        s2 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_02", start_dt=t2_open, end_dt=t2_close)

        gate = ShadowProductionGate(min_soak_hours=12.0)
        report = gate.evaluate(
            session_dirs=[s1, s2],
            operator_approval=True,
            output_dir=output_dir,
        )

        assert report.status == ShadowProductionGateStatus.PASS
        assert report.ready is True
        # Non-negotiable security invariant: live routing remains locked
        assert report.allowed is False
        assert report.live_locked is True
        assert report.passed_sessions == 2
        assert report.failed_sessions == 0
        assert report.cumulative_soak_hours >= 12.0
        assert len(report.fingerprint) == 64

        # Verify artifacts written
        assert (output_dir / "shadow_production_signoff.json").is_file()
        assert (output_dir / "shadow_production_signoff.md").is_file()

        # Check markdown content
        md_content = (output_dir / "shadow_production_signoff.md").read_text(encoding="utf-8")
        assert "Production Cutover Readiness:** **`CERTIFIED`" in md_content
        assert "Phase 26 Deployment Authorization:** **`BLOCKED`" in md_content


def test_shadow_production_gate_insufficient_soak():
    """Verify insufficient soak hours results in PARTIAL status and not ready."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        # Short session: 09:15 to 10:15 IST (1.0h < 12.0h)
        t_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t_close = datetime(2026, 10, 19, 10, 15, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_SHORT_01", start_dt=t_open, end_dt=t_close)

        gate = ShadowProductionGate(min_soak_hours=12.0)
        report = gate.evaluate(
            session_dirs=[s1],
            operator_approval=True,
            output_dir=base_dir / "out",
        )

        assert report.status == ShadowProductionGateStatus.PARTIAL
        assert report.ready is False
        assert report.allowed is False
        assert "paper_evidence_sufficient" in report.failed_gates


def test_shadow_production_gate_missing_operator_approval():
    """Verify missing operator approval blocks readiness."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_01", start_dt=t1_open, end_dt=t1_close)
        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        s2 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_02", start_dt=t2_open, end_dt=t2_close)

        gate = ShadowProductionGate(min_soak_hours=12.0)
        report = gate.evaluate(
            session_dirs=[s1, s2],
            operator_approval=False,  # Operator rejected or withheld
            output_dir=base_dir / "out",
        )

        assert report.ready is False
        assert report.operator_approval is False
        assert "operator_approval" in report.failed_gates


def test_shadow_production_gate_fail_closed_live_broker_enabled():
    """Verify gate fails closed if STOCK_BOT_LIVE_BROKER_ENABLED is true."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_01", start_dt=t1_open, end_dt=t1_close)

        with patch.dict(os.environ, {"STOCK_BOT_LIVE_BROKER_ENABLED": "true"}):
            gate = ShadowProductionGate(min_soak_hours=1.0)
            report = gate.evaluate(
                session_dirs=[s1],
                operator_approval=True,
                output_dir=base_dir / "out",
            )

            assert report.status == ShadowProductionGateStatus.FAIL
            assert report.ready is False
            assert report.live_locked is False
            assert report.allowed is False
            assert "broker_sandbox_validated" in report.failed_gates


def test_shadow_production_gate_fail_closed_unclosed_positions():
    """Verify gate fails closed if any session leaves unclosed open positions."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        # Session left 1 open position at close
        s1 = _create_mock_session_dir(
            sessions_dir,
            "SHADOW_DIRTY_01",
            start_dt=t1_open,
            end_dt=t1_close,
            open_positions=1,
        )

        gate = ShadowProductionGate(min_soak_hours=1.0)
        report = gate.evaluate(
            session_dirs=[s1],
            operator_approval=True,
            output_dir=base_dir / "out",
        )

        assert report.status == ShadowProductionGateStatus.FAIL
        assert report.ready is False
        assert any(c.name == "zero_open_positions" and not c.passed for c in report.individual_criteria)


def test_shadow_production_gate_fail_closed_emergency_alerts():
    """Verify gate fails closed if emergency alerts are recorded in telemetry."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(
            sessions_dir,
            "SHADOW_EMERGENCY_01",
            start_dt=t1_open,
            end_dt=t1_close,
            emergency_alerts=1,
        )

        gate = ShadowProductionGate(min_soak_hours=1.0)
        report = gate.evaluate(
            session_dirs=[s1],
            operator_approval=True,
            output_dir=base_dir / "out",
        )

        assert report.status == ShadowProductionGateStatus.FAIL
        assert report.ready is False
        assert any(c.name == "monitoring_and_telemetry" and not c.passed for c in report.individual_criteria)


def test_shadow_production_gate_deterministic_fingerprint():
    """Verify evaluating identical data produces byte-for-byte identical audit fingerprints."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_DET_01", start_dt=t1_open, end_dt=t1_close)

        fixed_time = datetime(2026, 10, 20, 16, 0, 0, tzinfo=timezone.utc)
        gate1 = ShadowProductionGate(min_soak_hours=5.0, clock=lambda: fixed_time)
        gate2 = ShadowProductionGate(min_soak_hours=5.0, clock=lambda: fixed_time)

        rep1 = gate1.evaluate(session_dirs=[s1], operator_approval=True, output_dir=base_dir / "out1")
        rep2 = gate2.evaluate(session_dirs=[s1], operator_approval=True, output_dir=base_dir / "out1")

        assert rep1.fingerprint == rep2.fingerprint
        assert len(rep1.fingerprint) == 64


def test_shadow_production_gate_cli_runner():
    """Verify CLI runner behaves correctly with strict checks."""
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dir = Path(tmpdir)
        sessions_dir = base_dir / "sessions"
        out_json = base_dir / "gate.json"
        out_md = base_dir / "gate.md"

        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_CLI_01", start_dt=t1_open, end_dt=t1_close)
        t2_open = datetime(2026, 10, 20, 9, 15, tzinfo=IST)
        t2_close = datetime(2026, 10, 20, 15, 30, tzinfo=IST)
        s2 = _create_mock_session_dir(sessions_dir, "SHADOW_CLI_02", start_dt=t2_open, end_dt=t2_close)

        # Test passing CLI with operator approval and strict mode
        rc_pass = run_production_gate_cli([
            str(s1),
            str(s2),
            "--operator-approval",
            "--min-soak-hours", "12.0",
            "--output", str(out_json),
            "--report-md", str(out_md),
            "--strict",
        ])
        assert rc_pass == 0
        assert out_json.is_file()
        assert out_md.is_file()

        # Test failure under strict mode when operator approval is missing
        rc_fail = run_production_gate_cli([
            str(s1),
            str(s2),
            "--min-soak-hours", "12.0",
            "--strict",
        ])
        assert rc_fail == 1


def test_shadow_production_gate_fail_closed_model_tampering():
    """Verify gate fails closed if champion model weights hash does not match."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        models_dir = fake_repo / "data" / "models" / "phase9"
        models_dir.mkdir(parents=True, exist_ok=True)
        # Corrupted model weights
        (models_dir / "phase9_logistic_v1.pkl").write_bytes(b"tampered_weights")

        sessions_dir = fake_repo / "sessions"
        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_01", start_dt=t1_open, end_dt=t1_close)

        gate = ShadowProductionGate(repo_root=fake_repo, min_soak_hours=1.0)
        report = gate.evaluate(
            session_dirs=[s1],
            operator_approval=True,
            output_dir=fake_repo / "out",
        )

        assert report.ready is False
        assert any(c.name == "champion_model" and not c.passed for c in report.individual_criteria)


def test_shadow_production_gate_fail_closed_memory_tampering():
    """Verify gate fails closed if memory/long_term_memory.json is altered."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fake_repo = Path(tmpdir)
        mem_dir = fake_repo / "memory"
        mem_dir.mkdir(parents=True, exist_ok=True)
        (mem_dir / "long_term_memory.json").write_text("{\"tampered\": true}", encoding="utf-8")

        sessions_dir = fake_repo / "sessions"
        t1_open = datetime(2026, 10, 19, 9, 15, tzinfo=IST)
        t1_close = datetime(2026, 10, 19, 15, 30, tzinfo=IST)
        s1 = _create_mock_session_dir(sessions_dir, "SHADOW_PASS_01", start_dt=t1_open, end_dt=t1_close)

        gate = ShadowProductionGate(repo_root=fake_repo, min_soak_hours=1.0)
        report = gate.evaluate(
            session_dirs=[s1],
            operator_approval=True,
            output_dir=fake_repo / "out",
        )

        assert report.ready is False
        assert any(c.name == "protected_memory" and not c.passed for c in report.individual_criteria)

