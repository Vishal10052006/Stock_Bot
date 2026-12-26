"""Tests for the 3D Daily Workflow Tracking Read Model, API, and Desktop UI."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import pytest

from desktop.application import DesktopApplication, JarvisDesktopApplication, UnifiedDesktopApplication
from desktop.server import create_desktop_server
from desktop.workflow_read_model import build_daily_workflow_state

IST = ZoneInfo("Asia/Kolkata")


def _write_json(path: Path, payload: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")


@pytest.fixture
def populated_runtime(tmp_path: Path):
    rt = tmp_path / ".stock_bot_runtime"
    pdir = tmp_path / "paper" / "sessions"
    snap_path = rt / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json"

    now_iso = "2026-11-25T11:30:00+05:30"
    from monitoring.receipts import NodeReceipt, ReceiptStore

    rstore = ReceiptStore(runtime_dir=rt)
    rstore.append(
        NodeReceipt(
            node_id="data_collecting",
            run_id="RUN-DC-1",
            trigger="fixture",
            state="RUNNING",
            started_at="2026-11-25T09:00:00+05:30",
            last_heartbeat="2026-11-25T09:04:50+05:30",
            expected_every=None,
            stage="collecting",
            progress=0.5,
            reason="Active collector fixture",
        )
    )
    rstore.append(
        NodeReceipt(
            node_id="self_learning",
            run_id="RUN-SL-1",
            trigger="fixture",
            state="RUNNING",
            started_at="2026-11-25T19:59:00+05:30",
            last_heartbeat="2026-11-25T19:59:50+05:30",
            expected_every=None,
            stage="learning",
            progress=0.5,
            reason="Active self-learning fixture",
        )
    )
    _write_json(
        rt / "daily_observation_status.json",
        {
            "status": "ACTIVE",
            "pid": 4321,
            "is_locked": True,
            "last_heartbeat": now_iso,
        },
    )
    _write_json(
        rt / "daily_observation_telemetry.json",
        {
            "connection_state": "CONNECTED",
            "lifecycle_state": "ACTIVE_OBSERVATION",
            "tick_count": 1540,
            "received_bars": 28,
            "expected_bars": 375,
        },
    )
    _write_json(
        rt / "research" / "checkpoints.json",
        {
            "livemint-markets": {
                "consecutive_failures": 0,
                "total_documents_ingested": 1200,
                "last_attempt_at": now_iso,
            },
            "google-news-reliance": {
                "consecutive_failures": 0,
                "total_documents_ingested": 800,
                "last_attempt_at": now_iso,
            },
        },
    )
    _write_jsonl(
        rt / "research" / "research_events.jsonl",
        [
            {
                "event_id": "EV-1",
                "symbol": "RELIANCE",
                "available_at": now_iso,
                "importance": 0.85,
                "attributes": {
                    "title": "Reliance expands green energy capex guidance",
                    "source_id": "livemint-markets",
                    "category": "GUIDANCE_OUTLOOK",
                    "sentiment_label": "POSITIVE",
                },
            }
        ],
    )
    _write_jsonl(
        rt / "outcome_detection" / "learning_experiences.jsonl",
        [
            {
                "experience_id": "EXP-TCS-1",
                "symbol": "TCS",
                "market_regime": "RANGE_BOUND",
                "outcome": "SL_BREACHED",
                "learning_eligibility": "ELIGIBLE",
                "responsible_component": "ANALYSIS_ENGINE",
                "failure_categories": ["MARKET_REGIME_MISMATCH"],
                "original_prediction_error": {"what_went_wrong": "Momentum stalled in range-bound session"},
                "actual_market_movement": {"entry_reference": 3500.0, "observed_price": 3480.0},
                "timestamp": now_iso,
            }
        ],
    )
    _write_jsonl(
        rt / "registered_hypotheses.jsonl",
        [
            {
                "hypothesis_id": "HYP-2026-VWAP-SLOPE",
                "research_question": "Does 15m VWAP slope filter improve win rate?",
                "baseline_version": "phase9-logistic-v1",
                "candidate_version": "phase9-xgb-v2",
                "test_design": "WALK_FORWARD",
                "status": "REJECTED",
                "decision_reasons": ["Expectancy did not beat baseline"],
            }
        ],
    )
    _write_json(
        pdir / "scheduler_state.json",
        {
            "sessions": {
                "SESSION-20261125-STAGE-B": {
                    "lifecycle_state": "ACTIVE_OBSERVATION",
                    "preflight_passed": True,
                    "preflight_blockers": [],
                    "received_bars": 28,
                    "expected_bars": 375,
                }
            }
        },
    )
    _write_json(
        snap_path,
        {
            "timestamp": now_iso,
            "publisher": {"heartbeat": now_iso, "pid": 999},
            "market": {"symbol": "RELIANCE", "price": 1375.5},
            "prediction": {
                "predicted_class": "LONG_SUCCESS",
                "model_version": "phase9-logistic-v1",
                "calibration_version": "isotonic-v1",
                "probabilities": {"LONG_SUCCESS": 0.62, "SHORT_SUCCESS": 0.14, "NO_EDGE": 0.24},
            },
            "final_trade_setup": {"symbol": "RELIANCE", "status": "VALID_SETUP"},
            "risk": {"status": "APPROVED", "kill_switch": "INACTIVE"},
            "views": {
                "scanner": {
                    "rows": [{"symbol": "RELIANCE"}],
                    "summary": {"total_scanned": 6, "valid_opportunities": 1},
                }
            },
            "maahi": {
                "subsystems": {
                    "live_market_feed": {"status": "HEALTHY", "latency_ms": 11.4, "last_successful_update": now_iso},
                    "universe_scanner": {"status": "HEALTHY"},
                    "candle_aggregator": {"status": "LIVE", "timeframe": "5m", "last_valid_candle": now_iso},
                    "screen_intelligence": {"status": "READY"},
                    "news_monitoring": {"overview": {"overall_health": "HEALTHY"}, "diagnostics": {"overall_status": "CLEAR"}},
                }
            },
        },
    )
    return rt, pdir, snap_path


def test_workflow_phase_windows_and_subparts(populated_runtime) -> None:
    rt, pdir, snap_path = populated_runtime

    # 1. 09:05 IST -> Data Collecting active & Working (Green) via NodeReceipt
    dc = build_daily_workflow_state(
        runtime_root=rt,
        paper_dir=pdir,
        snapshot_path=snap_path,
        now=datetime(2026, 11, 25, 9, 5, tzinfo=IST),
    )
    assert dc["current_phase_id"] == "data_collecting"
    assert dc["data_collecting_working"] is True
    assert dc["data_collecting_sign"] == "RUNNING"
    node1 = next(n for n in dc["nodes"] if n["id"] == "data_collecting")
    assert node1["badge_tone"] == "green"
    assert len(node1["subparts"]) == 4

    # 2. 11:30 IST -> Active Market Session is NOT_INSTRUMENTED (never fake green from clock)
    am = build_daily_workflow_state(
        runtime_root=rt,
        paper_dir=pdir,
        snapshot_path=snap_path,
        now=datetime(2026, 11, 25, 11, 30, tzinfo=IST),
    )
    assert am["current_phase_id"] == "active_market"
    node2 = next(n for n in am["nodes"] if n["id"] == "active_market")
    assert node2["effective_state"] == "NOT_INSTRUMENTED"
    assert node2["is_active"] is False
    assert len(node2["subparts"]) == 8
    assert node2["indicators"]["symbols_scanned"] == 6
    assert node2["indicators"]["valid_setups"] == 1

    # 3. 15:45 IST -> Post-Market Processing is NOT_INSTRUMENTED (never fake green from clock)
    pm = build_daily_workflow_state(
        runtime_root=rt,
        paper_dir=pdir,
        snapshot_path=snap_path,
        now=datetime(2026, 11, 25, 15, 45, tzinfo=IST),
    )
    assert pm["current_phase_id"] == "post_market"
    node3 = next(n for n in pm["nodes"] if n["id"] == "post_market")
    assert node3["effective_state"] == "NOT_INSTRUMENTED"
    assert node3["is_active"] is False

    # 4. 20:00 IST -> Self-Learning Phase shows both trade setup & internet learning
    sl = build_daily_workflow_state(
        runtime_root=rt,
        paper_dir=pdir,
        snapshot_path=snap_path,
        now=datetime(2026, 11, 25, 20, 0, tzinfo=IST),
    )
    assert sl["current_phase_id"] == "self_learning"
    node4 = next(n for n in sl["nodes"] if n["id"] == "self_learning")
    assert node4["is_active"] is True
    assert node4["learning_from_trade_setups"]["total_experiences"] == 1
    assert node4["learning_from_trade_setups"]["top_failure_categories"][0]["category"] == "MARKET_REGIME_MISMATCH"
    assert node4["learning_from_internet"]["total_documents_ingested"] == 2000
    assert node4["learning_from_internet"]["total_extracted_events"] == 1
    assert node4["learning_from_internet"]["recent_insights"][0]["symbol"] == "RELIANCE"
    assert dc["power_off_advisory"]["safe_to_off"] is False
    assert dc["power_off_advisory"]["verdict"] == "DO NOT OFF"
    assert am["power_off_advisory"]["safe_to_off"] is False
    assert pm["power_off_advisory"]["safe_to_off"] is False
    assert sl["power_off_advisory"]["safe_to_off"] is True
    assert sl["power_off_advisory"]["verdict"] == "SAFE TO OFF"


def test_data_collecting_not_working_when_collectors_offline(tmp_path: Path) -> None:
    empty_rt = tmp_path / "empty_rt"
    empty_pdir = tmp_path / "empty_pdir"
    state = build_daily_workflow_state(
        runtime_root=empty_rt,
        paper_dir=empty_pdir,
        snapshot_path=tmp_path / "missing_snap.json",
        now=datetime(2026, 11, 25, 9, 5, tzinfo=IST),
    )
    assert state["data_collecting_working"] is False
    assert state["data_collecting_sign"] == "SCHEDULED"
    node1 = next(n for n in state["nodes"] if n["id"] == "data_collecting")
    assert node1["badge_tone"] == "grey"


def test_sim_time_does_not_stale_live_collectors_and_telemetry_hb_keeps_preflight_online(
    populated_runtime, monkeypatch
) -> None:
    rt, pdir, snap_path = populated_runtime
    # Live wall clock is 09:18:50 IST; obs_status heartbeat froze at 09:14:59 before ACTIVE_OBSERVATION,
    # while daily_observation_telemetry + checkpoints + snapshot updated at 09:18:40 IST.
    real_now = datetime(2026, 11, 26, 9, 18, 50, tzinfo=IST)

    class _FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return real_now.astimezone(tz) if tz else real_now.replace(tzinfo=None)

    _write_json(
        rt / "daily_observation_status.json",
        {
            "status": "ACTIVE",
            "pid": 12745,
            "is_locked": True,
            "last_heartbeat": "2026-11-26T09:14:59+05:30",
        },
    )
    _write_json(
        rt / "daily_observation_telemetry.json",
        {
            "pid": 12745,
            "connection_state": "CONNECTED",
            "lifecycle_state": "ACTIVE_OBSERVATION",
            "last_transport_heartbeat": "2026-11-26T09:18:45+05:30",
            "last_tick_timestamp": "2026-11-26T09:18:45+05:30",
            "tick_count": 2634,
            "received_bars": 0,
            "expected_bars": 825,
            "updated_at": "2026-11-26T09:18:45+05:30",
        },
    )
    _write_json(
        rt / "research" / "checkpoints.json",
        {
            "livemint-markets": {
                "consecutive_failures": 0,
                "total_documents_ingested": 31271,
                "last_attempt_at": "2026-11-26T09:18:20+05:30",
            },
        },
    )
    snap_existing = json.loads(snap_path.read_text(encoding="utf-8"))
    snap_existing["timestamp"] = "2026-11-26T09:18:40+05:30"
    snap_existing["publisher"]["heartbeat"] = "2026-11-26T09:18:40+05:30"
    _write_json(snap_path, snap_existing)

    monkeypatch.delenv("UPSTOX_ACCESS_TOKEN", raising=False)
    monkeypatch.setattr("desktop.workflow_read_model.datetime", _FixedDatetime)
    preview = build_daily_workflow_state(
        runtime_root=rt,
        paper_dir=pdir,
        snapshot_path=snap_path,
        sim_time="11:30",
    )
    assert preview["current_phase_id"] == "active_market"
    assert preview["data_collecting_working"] is True
    assert preview["data_collecting_sign"] == "RUNNING"
    n1_subs = {sp["id"]: sp for sp in preview["nodes"][0]["subparts"]}
    assert n1_subs["observation_preflight"]["status"] == "WORKING"
    assert n1_subs["internet_news_collector"]["status"] == "WORKING"
    assert n1_subs["market_feed_warmup"]["status"] == "WORKING"
    assert "OK (Feed Connected)" in n1_subs["pre_open_orchestrator"]["detail"]


def test_legacy_desktop_apps_and_workflow_http_endpoint(tmp_path: Path, monkeypatch) -> None:
    # Freeze clock to a trading weekday (Friday 2026-12-18 09:05 IST) so test passes on weekends
    from datetime import datetime
    from zoneinfo import ZoneInfo
    import desktop.workflow_read_model as wrm

    frozen_ist = datetime(2026, 12, 18, 9, 5, 0, tzinfo=ZoneInfo("Asia/Kolkata"))
    monkeypatch.setattr(
        wrm,
        "_resolve_now_ist",
        lambda now=None, sim_time=None: (frozen_ist, frozen_ist, True),
    )

    # Ensure base and Jarvis desktop view counts remain untouched
    assert len(DesktopApplication().snapshot().views) == 11
    assert len(JarvisDesktopApplication().snapshot().views) == 13
    assert "workflow" in UnifiedDesktopApplication().snapshot().views

    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=UnifiedDesktopApplication(),
        snapshot_path=tmp_path / "missing_snap.json",
    )
    port = server.server_address[1]
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/workflow?sim_time=09:05") as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["current_phase_id"] == "data_collecting"
            assert data["live_broker_locked"] is True
            assert len(data["nodes"]) == 7
            assert len(data["flow_links"]) == 4
            assert "edge_status" in data
            assert "backtest_monitor" in data
            assert "model_telemetry" in data

        with urlopen(f"http://127.0.0.1:{port}/") as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "renderWorkflow" in html
            assert "wf-card-3d" in html
            assert "wf-path-flow" in html
            assert "drawWorkflowConnectors" in html
            assert "LIVE BROKER: LOCKED" in html
            assert "Quant Monitor (v2)" in html
            assert '["quant-monitor","Quant Monitor (v2)"]' in html
            assert "http://127.0.0.1:8767" in html
            assert "Open in New Tab" in html
            assert "quant-monitor-active" in html
            assert "qm-offline-banner" in html

        with urlopen(f"http://127.0.0.1:{port}/api/paper") as resp:
            assert resp.status == 200
            paper_json = json.loads(resp.read().decode("utf-8"))
            assert "status" in paper_json
    finally:
        server.shutdown()
        server.server_close()


def test_workflow_live_lob_tick_counter_and_publisher_receipt(tmp_path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    from monitoring.receipts import ReceiptStore
    from scripts.publish_live_review_snapshot import (
        _emit_publisher_data_collecting_receipt,
        _read_lob_capture_telemetry,
    )

    rt = tmp_path / ".stock_bot_runtime"
    lob_dir = tmp_path / "data" / "lob_logs" / "2026-12-24"
    lob_dir.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"timestamp_ms": list(range(150))}), lob_dir / "RELIANCE.parquet")

    _write_json(
        rt / "daily_observation_status.json",
        {
            "status": "ACTIVE",
            "pid": 888,
            "is_locked": True,
            "last_heartbeat": "2026-12-24T10:15:00+05:30",
        },
    )
    _write_json(
        rt / "daily_observation_telemetry.json",
        {
            "pid": 888,
            "connection_state": "CONNECTED",
            "lifecycle_state": "ACTIVE_OBSERVATION",
            "tick_count": 0,
            "raw_accepted_tick_count": 0,
            "last_transport_heartbeat": "2026-12-24T10:15:00+05:30",
            "updated_at": "2026-12-24T10:15:00+05:30",
        },
    )
    _write_json(
        rt / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json",
        {"publisher": {"heartbeat": "2026-12-24T10:00:00+05:30", "pid": 999}},  # stale publisher (>180s)
    )

    lob_stats = _read_lob_capture_telemetry("2026-12-24", runtime_dir=rt, lob_root=tmp_path / "data" / "lob_logs")
    assert lob_stats["connection_state"] == "CONNECTED"
    assert lob_stats["lob_row_count"] == 150
    assert lob_stats["tick_count"] == 150
    _emit_publisher_data_collecting_receipt(lob_stats, runtime_dir=rt)

    store = ReceiptStore(runtime_dir=rt)
    latest, err = store.latest("data_collecting")
    assert err is None and latest is not None and latest.state == "RUNNING"
    assert latest.outputs["counters"]["tick_count"] == 150

    state = build_daily_workflow_state(
        runtime_root=rt,
        paper_dir=tmp_path / "paper" / "sessions",
        snapshot_path=rt / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json",
        now=datetime(2026, 12, 24, 10, 15, 20, tzinfo=IST),
    )
    n1_subs = {sp["id"]: sp for sp in state["nodes"][0]["subparts"]}
    assert n1_subs["market_feed_warmup"]["status"] == "WORKING"
    assert "Conn: CONNECTED · 150 ticks" in n1_subs["market_feed_warmup"]["metric"]


def test_desktop_and_monitor_inline_js_syntax_valid(tmp_path: Path) -> None:
    import re
    import shutil
    import subprocess

    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("node not installed")

    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=UnifiedDesktopApplication(),
        snapshot_path=tmp_path / "missing_snap.json",
    )
    port = server.server_address[1]
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            assert resp.status == 200
            desktop_html = resp.read().decode("utf-8")
    finally:
        server.shutdown()
        server.server_close()

    assert "branches:" in desktop_html and "function fitWorkflowScale()" in desktop_html
    monitor_html = Path("monitoring_ui/static/index.html").read_text(encoding="utf-8")

    script_re = re.compile(r"<script\b(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)
    for label, html_text in (("desktop/index.html", desktop_html), ("monitoring_ui/static/index.html", monitor_html)):
        blocks = script_re.findall(html_text)
        assert blocks, f"Expected inline <script> block in {label}"
        for idx, code in enumerate(blocks):
            js_file = tmp_path / f"{label.replace('/', '_')}_{idx}.js"
            js_file.write_text(code, encoding="utf-8")
            proc = subprocess.run([node_bin, "--check", str(js_file)], capture_output=True, text=True, check=False)
            assert proc.returncode == 0, f"JS syntax error in {label} block {idx}:\n{proc.stderr}"
