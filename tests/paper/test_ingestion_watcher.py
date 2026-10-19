"""Comprehensive regression tests for Real-Time Ingestion Watcher & Cadence Drift Monitor (SB-PAPER-03.2)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

import pytest

from trading.paper.ingestion_watcher import (
    CadenceAnomalySeverity,
    CadenceAnomalyType,
    CadenceMonitoringReport,
    IngestionWatcherConfig,
    IngestionWatcherStatus,
    RealTimeIngestionWatcher,
)
from trading.paper.shadow_session_controller import (
    ShadowCycleStatus,
    ShadowSessionConfig,
    ShadowSessionController,
    ShadowSessionState,
)


def _build_snapshot(
    dt: datetime,
    symbol: str = "TCS",
    candle_age_s: float = 15.0,
    broker_orders: int = 0,
    price: float = 2420.0,
) -> dict:
    valid_until = (dt + timedelta(minutes=15)).isoformat()
    return {
        "mode": "live_market_manual_review",
        "authority": "OBSERVATION_ONLY",
        "timestamp": dt.isoformat(),
        "execution": {"broker_orders": broker_orders, "simulated": True},
        "session": {"symbol": symbol, "exchange": "NSE", "session_date": dt.strftime("%Y-%m-%d")},
        "market": {
            "status": "LIVE_MARKET_OBSERVED",
            "symbol": symbol,
            "decision_time": dt.isoformat(),
            "candle_age_seconds": candle_age_s,
            "price": price,
        },
        "views": {
            "daily_shortlist": {"active": [], "history": []},
            "charts": {
                symbol: [
                    {
                        "open": price - 5.0,
                        "high": price + 5.0,
                        "low": price - 10.0,
                        "close": price,
                        "volume": 1000,
                        "timestamp": dt.isoformat(),
                    }
                ]
            },
            "charts_meta": {
                symbol: {
                    "freshness_state": "LIVE",
                    "candle_age_seconds": candle_age_s,
                    "is_forming": False,
                }
            },
        },
    }


def test_watcher_normal_cadence_healthy():
    """Verify normal 300s cadence produces healthy status with zero anomalies."""
    base_t = datetime(2026, 10, 19, 3, 45, 0, tzinfo=timezone.utc)
    current_time = base_t
    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(expected_cadence_seconds=300.0),
        clock=lambda: current_time,
    )

    for i in range(3):
        t = base_t + timedelta(seconds=i * 300)
        current_time = t + timedelta(seconds=5)  # 5s ingestion latency
        snap = _build_snapshot(t)
        res = watcher.inspect(snap)
        assert res.valid is True
        assert res.is_duplicate is False
        assert res.is_out_of_order is False
        assert len(res.anomalies) == 0

    assert watcher.status is IngestionWatcherStatus.HEALTHY
    assert watcher.valid_snapshots_count == 3
    assert watcher.critical_anomalies_count == 0

    report = watcher.generate_report(session_id="NORMAL_CADENCE")
    assert report.status is IngestionWatcherStatus.HEALTHY
    assert report.cadence_drift_count == 0
    assert report.missing_update_count == 0
    assert len(report.fingerprint) == 64


def test_watcher_cadence_drift_detection():
    """Verify intervals deviating > tolerance (+20%) trigger CADENCE_DRIFT warning."""
    base_t = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    current_time = base_t
    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(expected_cadence_seconds=300.0, drift_tolerance_pct=0.20),
        clock=lambda: current_time,
    )

    # First snapshot: establishing baseline
    snap1 = _build_snapshot(base_t)
    res1 = watcher.inspect(snap1)
    assert res1.valid is True

    # Second snapshot: arrives 380s later (+80s drift, > 60s tolerance)
    t2 = base_t + timedelta(seconds=380)
    current_time = t2
    snap2 = _build_snapshot(t2)
    res2 = watcher.inspect(snap2)

    assert res2.valid is True
    assert any(a.anomaly_type is CadenceAnomalyType.CADENCE_DRIFT for a in res2.anomalies)
    assert watcher.cadence_drift_count == 1
    assert watcher.status is IngestionWatcherStatus.DEGRADED


def test_watcher_missing_update_detection():
    """Verify gap >= 2x cadence (600s) triggers MISSING_UPDATE critical anomaly."""
    base_t = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    current_time = base_t
    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(expected_cadence_seconds=300.0, fail_closed_on_critical=False),
        clock=lambda: current_time,
    )

    snap1 = _build_snapshot(base_t)
    watcher.inspect(snap1)

    # Arrives 650s later (> 2x 300s)
    t2 = base_t + timedelta(seconds=650)
    current_time = t2
    snap2 = _build_snapshot(t2)
    res2 = watcher.inspect(snap2)

    assert any(a.anomaly_type is CadenceAnomalyType.MISSING_UPDATE for a in res2.anomalies)
    assert watcher.missing_update_count == 1
    assert watcher.critical_anomalies_count == 1


def test_watcher_delayed_arrival_detection():
    """Verify snapshot arrival latency exceeding threshold triggers DELAYED_UPDATE."""
    base_t = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    # Clock is 120s ahead of snapshot timestamp (latency = 120s > 60s)
    clock_time = base_t + timedelta(seconds=120)

    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(max_acceptable_delay_seconds=60.0),
        clock=lambda: clock_time,
    )

    snap = _build_snapshot(base_t)
    res = watcher.inspect(snap)

    assert any(a.anomaly_type is CadenceAnomalyType.DELAYED_UPDATE for a in res.anomalies)


def test_watcher_stale_candle_age_detection():
    """Verify candle_age_seconds exceeding max_candle_age triggers STALE_DATA."""
    base_t = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(max_candle_age_seconds=300.0, fail_closed_on_critical=False),
        clock=lambda: base_t,
    )

    snap = _build_snapshot(base_t, candle_age_s=350.0)
    res = watcher.inspect(snap)

    assert res.is_stale is True
    assert any(a.anomaly_type is CadenceAnomalyType.STALE_DATA for a in res.anomalies)
    assert watcher.stale_count == 1


def test_watcher_out_of_order_rejection():
    """Verify out-of-order snapshot timestamp is rejected fail-closed."""
    base_t = datetime(2026, 10, 19, 4, 10, 0, tzinfo=timezone.utc)
    current_time = base_t
    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(allow_out_of_order=False),
        clock=lambda: current_time,
    )

    # Snapshot 1 at 04:10
    snap1 = _build_snapshot(base_t)
    res1 = watcher.inspect(snap1)
    assert res1.valid is True

    # Snapshot 2 arrives with earlier timestamp 04:05 (time reversal)
    t_earlier = base_t - timedelta(minutes=5)
    current_time = base_t + timedelta(seconds=5)
    snap_earlier = _build_snapshot(t_earlier)
    res_earlier = watcher.inspect(snap_earlier)

    assert res_earlier.valid is False
    assert res_earlier.is_out_of_order is True
    assert watcher.out_of_order_count == 1
    assert any(a.anomaly_type is CadenceAnomalyType.OUT_OF_ORDER for a in res_earlier.anomalies)


def test_watcher_duplicate_filtering():
    """Verify repeating snapshot with same content or timestamp is flagged as duplicate."""
    base_t = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    watcher = RealTimeIngestionWatcher(clock=lambda: base_t)

    snap = _build_snapshot(base_t)
    res1 = watcher.inspect(snap)
    assert res1.valid is True
    assert res1.is_duplicate is False

    res2 = watcher.inspect(snap)
    assert res2.is_duplicate is True
    assert res2.valid is False
    assert watcher.duplicate_count == 1


def test_watcher_circuit_breaker_transitions_to_blocked():
    """Verify consecutive critical anomalies trigger CRITICAL_BLOCKED status."""
    base_t = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    current_time = base_t
    watcher = RealTimeIngestionWatcher(
        config=IngestionWatcherConfig(
            expected_cadence_seconds=300.0,
            max_consecutive_critical_anomalies=2,
            fail_closed_on_critical=False,
        ),
        clock=lambda: current_time,
    )

    snap1 = _build_snapshot(base_t)
    watcher.inspect(snap1)

    # 1st critical anomaly: missing update (700s gap)
    t2 = base_t + timedelta(seconds=700)
    current_time = t2
    watcher.inspect(_build_snapshot(t2, price=2430.0))

    # 2nd critical anomaly: another missing update (800s gap)
    t3 = t2 + timedelta(seconds=800)
    current_time = t3
    watcher.inspect(_build_snapshot(t3, price=2440.0))

    assert watcher.status is IngestionWatcherStatus.CRITICAL_BLOCKED


def test_shadow_controller_watcher_integration(tmp_path):
    """Verify ShadowSessionController integrates Watcher and persists cadence report."""
    base_dir = tmp_path / "sessions"
    cfg = ShadowSessionConfig(
        target_date=datetime(2026, 10, 19).date(),
        base_output_dir=base_dir,
        session_id="CONTROLLER_WATCHER_TEST",
        require_live_market=False,
        max_future_skew_seconds=-1,
    )
    t1 = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 19, 4, 5, 0, tzinfo=timezone.utc)
    curr_t = t1

    controller = ShadowSessionController(config=cfg, clock=lambda: curr_t)
    controller.initialize_session()

    # Ingest 1st snapshot
    snap1 = _build_snapshot(t1)
    res1 = controller.ingest_snapshot(snap1)
    assert res1.status is ShadowCycleStatus.SUCCESS

    # Ingest 2nd snapshot (5 min later, normal cadence)
    curr_t = t2
    snap2 = _build_snapshot(t2, price=2425.0)
    res2 = controller.ingest_snapshot(snap2)
    assert res2.status is ShadowCycleStatus.SUCCESS

    # Finalize session
    report = controller.finalize_session()
    assert report.state is ShadowSessionState.FINALIZED

    # Verify cadence report artifacts exist
    sess_dir = base_dir / "CONTROLLER_WATCHER_TEST"
    assert (sess_dir / "cadence_monitoring_report.json").is_file()
    assert (sess_dir / "cadence_monitoring_report.md").is_file()

    cadence_data = json.loads((sess_dir / "cadence_monitoring_report.json").read_text(encoding="utf-8"))
    assert cadence_data["status"] == "HEALTHY"
    assert cadence_data["valid_snapshots_count"] == 2
    assert cadence_data["average_interval_seconds"] == 300.0


def test_cadence_drift_monitor_cli(tmp_path):
    """Verify run_cadence_drift_monitor CLI processes snapshots and writes outputs."""
    snap_dir = tmp_path / "snapshots"
    snap_dir.mkdir(parents=True)

    t1 = datetime(2026, 10, 19, 4, 0, 0, tzinfo=timezone.utc)
    t2 = datetime(2026, 10, 19, 4, 5, 0, tzinfo=timezone.utc)

    (snap_dir / "snap_1.json").write_text(json.dumps(_build_snapshot(t1, price=100.0)), encoding="utf-8")
    (snap_dir / "snap_2.json").write_text(json.dumps(_build_snapshot(t2, price=102.0)), encoding="utf-8")

    out_json = tmp_path / "cadence_report.json"
    out_md = tmp_path / "cadence_report.md"

    cmd = [
        sys.executable,
        "scripts/trading/run_cadence_drift_monitor.py",
        "--snapshot-dir",
        str(snap_dir),
        "--expected-cadence",
        "300.0",
        "--output",
        str(out_json),
        "--report-md",
        str(out_md),
        "--strict",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0
    assert "STOCK_BOT CADENCE & FEED INTEGRITY MONITOR" in res.stdout
    assert out_json.is_file()
    assert out_md.is_file()

    loaded = json.loads(out_json.read_text(encoding="utf-8"))
    assert loaded["valid_snapshots_count"] == 2
    assert loaded["status"] in ("HEALTHY", "DEGRADED")
