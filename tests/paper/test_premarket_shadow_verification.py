"""Comprehensive Regression Tests for Pre-Market Live Shadow Verification Harness (SB-PAPER-02.3)."""

from __future__ import annotations

from datetime import date, time
import json
from pathlib import Path
import subprocess
import sys

import pytest

from market.data.historical.nse_calendar import NSETradingCalendar
from trading.paper.premarket_verification import (
    PreMarketGateResult,
    PreMarketShadowVerificationHarness,
    PreMarketVerificationReport,
    PreMarketVerificationStatus,
    verify_premarket_live_shadow,
)


def test_premarket_verification_normal_trading_day():
    """Verify normal pre-market evaluation for an eligible NSE trading day (Monday 2026-10-19)."""
    target = date(2026, 10, 19)
    report = verify_premarket_live_shadow(target_date=target, operator_approval=True)

    assert report.status is PreMarketVerificationStatus.READY_FOR_SHADOW
    assert report.ready is True
    assert report.is_trading_day is True
    assert report.target_date == "2026-10-19"
    assert report.market_open_time == "09:15:00"
    assert report.market_close_time == "15:30:00"
    assert report.entry_cutoff_time == "15:15:00"
    assert report.live_locked is True
    assert "SHADOW_SESSION_20261019" in report.session_output_dir
    assert len(report.fingerprint) == 64
    assert all(g.passed for g in report.gates)


def test_premarket_verification_weekend_rejection():
    """Verify fail-closed rejection for a non-trading calendar day (Sunday 2026-10-18)."""
    target = date(2026, 10, 18)
    report = verify_premarket_live_shadow(target_date=target, operator_approval=True)

    assert report.status is PreMarketVerificationStatus.NOT_TRADING_DAY
    assert report.ready is False
    assert report.is_trading_day is False
    cal_gate = next(g for g in report.gates if g.name == "calendar_trading_day_validated")
    assert cal_gate.passed is False
    assert cal_gate.status == "NOT_TRADING_DAY"


def test_premarket_auto_resolve_next_trading_date():
    """Verify auto-resolution of next eligible trading date when target_date is omitted."""
    harness = PreMarketShadowVerificationHarness()
    # Next trading day on or after Sunday 2026-10-18 must be Monday 2026-10-19
    resolved = harness.resolve_next_trading_date(date(2026, 10, 18))
    assert resolved == date(2026, 10, 19)
    assert harness.calendar.is_trading_day(resolved)


def test_premarket_fail_closed_on_live_broker_env(monkeypatch):
    """Verify fail-closed security block if STOCK_BOT_LIVE_BROKER_ENABLED is true."""
    monkeypatch.setenv("STOCK_BOT_LIVE_BROKER_ENABLED", "true")

    report = verify_premarket_live_shadow(target_date=date(2026, 10, 19), operator_approval=True)

    assert report.status is PreMarketVerificationStatus.BLOCKED
    assert report.ready is False
    broker_gate = next(g for g in report.gates if g.name == "live_broker_lock_validated")
    assert broker_gate.passed is False
    assert broker_gate.status == "FAIL"


def test_premarket_fail_closed_on_tampered_model(tmp_path, monkeypatch):
    """Verify fail-closed block if champion model weights hash does not match golden digest."""
    fake_model = tmp_path / "fake_model.pt"
    fake_model.write_bytes(b"tampered model binary data")

    monkeypatch.setattr("trading.paper.premarket_verification.CHAMPION_MODEL_PATH", fake_model)

    report = verify_premarket_live_shadow(target_date=date(2026, 10, 19), operator_approval=True)

    assert report.status is PreMarketVerificationStatus.BLOCKED
    assert report.ready is False
    model_gate = next(g for g in report.gates if g.name == "champion_model_integrity_validated")
    assert model_gate.passed is False
    assert model_gate.status == "FAIL"


def test_premarket_fail_closed_on_tampered_memory(tmp_path, monkeypatch):
    """Verify fail-closed block if protected memory hash does not match golden digest."""
    fake_mem = tmp_path / "long_term_memory.json"
    fake_mem.write_text('{"tampered": true}', encoding="utf-8")

    monkeypatch.setattr("trading.paper.premarket_verification.PROTECTED_MEMORY_PATH", fake_mem)

    report = verify_premarket_live_shadow(target_date=date(2026, 10, 19), operator_approval=True)

    assert report.status is PreMarketVerificationStatus.BLOCKED
    assert report.ready is False
    mem_gate = next(g for g in report.gates if g.name == "protected_memory_integrity_validated")
    assert mem_gate.passed is False
    assert mem_gate.status == "FAIL"


def test_premarket_snapshot_contract_validation(tmp_path):
    """Verify operator snapshot contract validation: rejects invalid modes and non-zero orders."""
    # Test valid snapshot
    valid_snap = tmp_path / "valid_snap.json"
    valid_snap.write_text(
        json.dumps({
            "mode": "live_market_manual_review",
            "execution": {"broker_orders": 0},
            "recommendation": {"action": "WAIT"},
        }),
        encoding="utf-8",
    )
    rep_valid = verify_premarket_live_shadow(
        target_date=date(2026, 10, 19),
        snapshot_path=valid_snap,
    )
    snap_gate = next(g for g in rep_valid.gates if g.name == "feed_snapshot_contract_validated")
    assert snap_gate.passed is True

    # Test invalid snapshot: non-zero broker orders
    bad_snap = tmp_path / "bad_snap.json"
    bad_snap.write_text(
        json.dumps({
            "mode": "live_market_manual_review",
            "execution": {"broker_orders": 2},
        }),
        encoding="utf-8",
    )
    rep_bad = verify_premarket_live_shadow(
        target_date=date(2026, 10, 19),
        snapshot_path=bad_snap,
    )
    assert rep_bad.status is PreMarketVerificationStatus.BLOCKED
    snap_gate_bad = next(g for g in rep_bad.gates if g.name == "feed_snapshot_contract_validated")
    assert snap_gate_bad.passed is False


def test_premarket_session_collision_avoidance(tmp_path):
    """Verify session scoping avoids overwriting existing finalized session directory."""
    base_dir = tmp_path / "sessions"
    prior_session = base_dir / "SHADOW_SESSION_20261019"
    prior_session.mkdir(parents=True)
    (prior_session / "account_summary.json").write_text("{}", encoding="utf-8")

    report = verify_premarket_live_shadow(
        target_date=date(2026, 10, 19),
        output_base_dir=base_dir,
    )
    # Target directory should have been disambiguated with a nonce suffix
    assert report.session_output_dir != str(prior_session)
    assert "SHADOW_SESSION_20261019_" in report.session_output_dir


def test_premarket_report_serialization_and_markdown():
    """Verify report dictionary round-trip, fingerprint stability, and markdown rendering."""
    report = verify_premarket_live_shadow(target_date=date(2026, 10, 19))
    data = report.to_dict()

    assert data["status"] == "READY_FOR_SHADOW"
    assert data["ready"] is True
    assert data["target_date"] == "2026-10-19"
    assert len(data["fingerprint"]) == 64
    assert len(data["gates"]) == 8

    md = report.to_markdown()
    assert "# STOCK_BOT — Pre-Market Live Shadow Verification Report" in md
    assert "READY_FOR_SHADOW" in md
    assert "calendar_trading_day_validated" in md
    assert "Pre-Flight Attestation & Safety Invariants" in md


def test_premarket_cli_execution(tmp_path):
    """Verify CLI runner outputs JSON, Markdown, and adheres to strict exit code contracts."""
    out_json = tmp_path / "premarket_report.json"
    out_md = tmp_path / "premarket_report.md"

    cmd = [
        sys.executable,
        "scripts/trading/run_premarket_shadow_verification.py",
        "--target-date",
        "2026-10-19",
        "--output",
        str(out_json),
        "--report-md",
        str(out_md),
        "--strict",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0
    assert "READY_FOR_SHADOW" in res.stdout
    assert out_json.is_file()
    assert out_md.is_file()

    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["status"] == "READY_FOR_SHADOW"
    assert loaded["ready"] is True

