"""Comprehensive tests for Maahi Proxy HUD Milestones M1-M6."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen

import pytest

from desktop.server import create_desktop_server
from maahi.hud import (
    DaySummaryAggregator,
    IncidentEngine,
    LearningGovernor,
    ReportsAggregator,
    ResearchTruthMonitor,
    WorkerHeartbeat,
    build_maahi_chat_response,
    write_heartbeat,
)
from maahi.hud.incident_engine import SecurityPolicyError


def test_m1_day_summary_and_chat_contract(tmp_path: Path):
    agg = DaySummaryAggregator(runtime_dir=tmp_path, snapshot_path=tmp_path / "missing.json")
    ds = agg.build_day_summary()
    assert ds["authority"] == "OBSERVATION_ONLY"
    assert ds["live_broker_locked"] is True
    assert ds["scans"] == "not available"
    assert "as_of" in ds
    assert isinstance(ds["errors"], list) and len(ds["errors"]) >= 1

    res = build_maahi_chat_response("daily report", runtime_dir=tmp_path, snapshot_path=tmp_path / "missing.json")
    assert set(res.keys()) == {"text", "cards", "sources", "as_of"}
    assert isinstance(res["cards"], list) and len(res["cards"]) >= 1


def test_m2_heartbeat_truth_verdicts(tmp_path: Path):
    now = datetime(2026, 12, 18, 6, 0, 0, tzinfo=timezone.utc)
    mon = ResearchTruthMonitor(
        runtime_dir=tmp_path,
        config={"heartbeat_ttl_seconds": 12.0, "progress_ttl_seconds": 20.0},
        now_fn=lambda: now,
        pid_alive_fn=lambda pid: pid == 1001,
    )

    # 1. Fresh heartbeat & fresh output -> VERIFIED_RUNNING
    v_ok = mon.evaluate_worker(
        WorkerHeartbeat("research_bot", 1001, (now - timedelta(seconds=3)).isoformat(), 5, (now - timedelta(seconds=5)).isoformat()).as_dict()
    )
    assert v_ok["verdict"] == "VERIFIED_RUNNING"

    # 2. Fresh heartbeat, stale output -> ALIVE_NO_PROGRESS
    v_idle = mon.evaluate_worker(
        WorkerHeartbeat("news_ingest", 1001, (now - timedelta(seconds=2)).isoformat(), 5, (now - timedelta(seconds=45)).isoformat()).as_dict()
    )
    assert v_idle["verdict"] == "ALIVE_NO_PROGRESS"

    # 3. Stale heartbeat -> STALLED (FALSE_ACTIVE)
    v_stale = mon.evaluate_worker(
        WorkerHeartbeat("scanner", 1001, (now - timedelta(seconds=30)).isoformat(), 5, (now - timedelta(seconds=30)).isoformat()).as_dict()
    )
    assert v_stale["verdict"] == "STALLED (FALSE_ACTIVE)"

    # 4. Dead PID -> STALLED (FALSE_ACTIVE) even if timestamp fresh
    v_dead = mon.evaluate_worker(
        WorkerHeartbeat("market_feed", 9999, now.isoformat(), 5, now.isoformat()).as_dict()
    )
    assert v_dead["verdict"] == "STALLED (FALSE_ACTIVE)"

    # Verify atomic write_heartbeat
    p = write_heartbeat(tmp_path, WorkerHeartbeat("research_bot", 1001, now.isoformat(), 7, now.isoformat()))
    assert p.exists()


def test_m3_incident_engine_tiers_limits_and_kill_switch(tmp_path: Path):
    ie = IncidentEngine(runtime_dir=tmp_path)

    # Non-allowlisted Tier 0 rejected
    with pytest.raises(SecurityPolicyError):
        ie.handle_tier0(
            incident_key="bad",
            detect="d",
            diagnose="g",
            action_name="modify_risk_limit",
            action_fn=lambda: None,
            verify_fn=lambda: True,
        )

    # Tier 2 protected paths rejected (including memory/long_term_memory.json)
    for protected in ("risk/limits.py", "strategies/alpha.py", "execution/broker.py", "memory/long_term_memory.json"):
        with pytest.raises(SecurityPolicyError):
            ie.propose_tier1_patch(
                incident_key=f"p_{protected}",
                target_file=protected,
                detect="drift",
                diagnose="drift",
                diff_preview="- a\n+ b",
            )

    # Failed verify escalates
    esc = ie.handle_tier0(
        incident_key="k1",
        detect="feed down",
        diagnose="ws closed",
        action_name="reconnect_feed",
        action_fn=lambda: None,
        verify_fn=lambda: False,
    )
    assert esc["outcome"] == "ESCALATED_VERIFY_FAILED"

    # Max 3 attempts/hour/incident enforced
    ie.handle_tier0(incident_key="k1", detect="d", diagnose="g", action_name="reconnect_feed", action_fn=lambda: None, verify_fn=lambda: True)
    ie.handle_tier0(incident_key="k1", detect="d", diagnose="g", action_name="reconnect_feed", action_fn=lambda: None, verify_fn=lambda: True)
    limited = ie.handle_tier0(incident_key="k1", detect="d", diagnose="g", action_name="reconnect_feed", action_fn=lambda: None, verify_fn=lambda: True)
    assert limited["outcome"] == "ESCALATED_RATE_LIMIT"

    # Kill switch disables auto-fix immediately
    ie.set_auto_fix_enabled(False)
    ks = ie.handle_tier0(incident_key="k2", detect="d", diagnose="g", action_name="restart_worker", action_fn=lambda: None, verify_fn=lambda: True)
    assert ks["outcome"] == "AWAITING_MANUAL_KILL_SWITCH_OFF"
    assert ie.audit_path.exists()


def test_m4_reports_real_artifacts_only():
    rep = ReportsAggregator(repo_root=Path.cwd()).build_all()
    assert rep["backtest"]["status"] == "NO BACKTEST RUN"
    assert rep["backtest"]["data_status"] == "NO DATA"
    assert rep["model"]["data_status"] == "REAL"
    assert rep["model"]["random_3class_log_loss"] == 1.0986
    assert rep["model"]["test_split"]["sample_count"] == 817
    assert rep["gates"]["live_trading"] == "LOCKED"


def test_m5_governed_learning_and_drift(tmp_path: Path):
    lg = LearningGovernor(runtime_dir=tmp_path)
    assert lg.auto_applied_trading_changes == 0

    drift = lg.evaluate_feature_drift({"rvol_20": 0.08, "market_volatility_20": 0.31})
    assert drift["review_required_count"] == 1
    assert drift["auto_applied_trading_changes"] == 0

    lrn = lg.record_lesson(
        lesson="Stale lock after reconnect",
        evidence={"incidents": 2},
        source_run_ids=["INC-1"],
        proposed_change="Clear stale lock on startup",
        status="VALIDATED",
        category="OPERATIONAL",
    )
    app = lg.approve_operational_lesson(lrn["lesson_id"])
    assert app["status"] == "APPROVED"
    assert lg.auto_applied_trading_changes == 0


def test_m1_to_m6_http_endpoints():
    srv = create_desktop_server(host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        ds = json.loads(urlopen(f"http://127.0.0.1:{port}/api/maahi/day_summary").read().decode())
        assert ds["authority"] == "OBSERVATION_ONLY"
        rt = json.loads(urlopen(f"http://127.0.0.1:{port}/api/maahi/research_truth").read().decode())
        assert len(rt["workers"]) >= 1
        rep = json.loads(urlopen(f"http://127.0.0.1:{port}/api/maahi/reports").read().decode())
        assert rep["gates"]["live_trading"] == "LOCKED"

        req = Request(
            f"http://127.0.0.1:{port}/api/maahi/chat",
            data=json.dumps({"message": "backtest report"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        chat = json.loads(urlopen(req).read().decode())
        assert "NO BACKTEST RUN" in chat["text"]
        assert "as_of" in chat and "sources" in chat
    finally:
        srv.shutdown()
        srv.server_close()
