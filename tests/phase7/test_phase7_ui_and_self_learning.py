"""Phase 7 FastAPI Monitoring UI & Self-Learning (ADWIN + Shadow) Tests.

Tests:
- requirements-phase7.txt & legacy dashboard/server.py deprecation notice + desktop compatibility
- FastAPI GET /, GET /api/v2/state, GET /api/v2/candles/{symbol}, POST overrides & kill switch
- WebSocket /ws/telemetry live snapshot & heartbeat frames
- AdwinDriftMonitor (river ADWIN delta=0.002): dormant below 200 trades, detects shift >= 200,
  enabled_by_default=False lock never auto-retrains
- ShadowChallengerEvaluator: rejects win-rate-only without WF net expectancy gain,
  blocks live routing, writes SHA-256 comparison receipt, auto_promote fails closed
  without verified receipt
"""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pytest

from execution.navia_executor import NaviaExecutor
from execution.oms_store import SqliteOmsStore
from learning.adwin_monitor import AdwinDriftMonitor
from learning.shadow_challenger import (
    ShadowChallengerEvaluator,
    ShadowExecutionViolationError,
    ShadowModelMetrics,
    UnverifiedPromotionError,
)
from monitoring_ui.app import create_app
from prediction_engine.config import ScalpingConfig
from prediction_engine.models import ScalpingSignal
from trading.scalping_manager import ScalpingLifecycleManager

IST = ZoneInfo("Asia/Kolkata")


def _make_test_app(tmp_path: Path):
    scfg = ScalpingConfig(
        paper_trading=True,
        capital_inr=20_000.0,
        min_ev_bps=-100.0,
        state_dir=tmp_path / "scalping_state",
    )
    ex = NaviaExecutor(config=scfg, rms_db_path=tmp_path / "rms.db")
    mgr = ScalpingLifecycleManager(
        executor=ex,
        config=scfg,
        notifier=lambda _: None,
        oms_store=SqliteOmsStore(tmp_path / "oms.db"),
    )
    adwin = AdwinDriftMonitor(enabled_by_default=False, min_trades_for_activation=200)
    shadow = ShadowChallengerEvaluator(log_path=tmp_path / "promotion_comparisons.jsonl")
    app = create_app(
        manager=mgr,
        adwin_monitor=adwin,
        shadow_evaluator=shadow,
        paper_cert_path=tmp_path / "paper_cert.jsonl",
        compliance_log_path=tmp_path / "comp.jsonl",
        shadow_log_path=tmp_path / "promotion_comparisons.jsonl",
    )
    return app, mgr, adwin, shadow


def test_phase7_requirements_and_legacy_dashboard_deprecation() -> None:
    req_text = Path("requirements-phase7.txt").read_text(encoding="utf-8")
    for pkg in ("fastapi==", "river==", "starlette==", "uvicorn=="):
        assert pkg in req_text

    dash_src = Path("dashboard/server.py").read_text(encoding="utf-8")
    assert "monitoring_ui/app.py" in dash_src

    # Existing desktop/server.py imports from dashboard.server must remain intact
    from desktop.server import DesktopHandler  # noqa: F401
    from dashboard.server import record_outcome, record_review  # noqa: F401

    assert callable(record_outcome) and callable(record_review)


def test_fastapi_ui_state_candles_ws_and_control_overrides(tmp_path: Path) -> None:
    app, mgr, _adwin, _shadow = _make_test_app(tmp_path)
    client = TestClient(app)

    # 1. Index HTML serves dark/light responsive UI + LightweightCharts v5 + IST + frame-ancestors
    r_idx = client.get("/")
    assert r_idx.status_code == 200
    assert "LightweightCharts" in r_idx.text
    assert 'name="color-scheme"' in r_idx.text
    assert "IST_OFFSET_SEC = 19800" in r_idx.text
    assert "Asia/Kolkata" in r_idx.text
    assert "x-frame-options" not in {k.lower() for k in r_idx.headers.keys()}
    csp = r_idx.headers.get("content-security-policy", "")
    assert "frame-ancestors 'self' http://127.0.0.1:8766 http://localhost:8766" in csp

    # 2. /api/v2/state reports unified telemetry & Mar 1, 2026 cost truth
    r_state = client.get("/api/v2/state")
    assert r_state.status_code == 200
    payload = r_state.json()
    assert payload["safety"]["paper_trading"] is True
    assert payload["safety"]["holdout_untouched"] is True
    assert payload["pnl"]["cost_profile"] == "navia_intraday_equity"
    assert payload["pnl"]["explicit_round_trip_bps"] == pytest.approx(3.54812, abs=0.05)
    assert payload["self_learning"]["adwin"]["status"] == "DORMANT_INSUFFICIENT_TRADES"
    assert payload["risk_and_compliance"]["paper_certification"]["progress_label"] == "0 / 20"

    # 3. /api/v2/candles/{symbol} joins real 5m OHLCV + causal VWAP bands + IST chart offset
    r_candles = client.get("/api/v2/candles/RELIANCE?limit=50")
    assert r_candles.status_code == 200
    cdata = r_candles.json()
    assert cdata["symbol"] == "RELIANCE"
    assert cdata["timezone"] == "Asia/Kolkata"
    assert cdata["ist_offset_seconds"] == 19800
    assert cdata["count"] == 50
    first_bar = cdata["candles"][0]
    assert isinstance(first_bar["time"], int)
    assert first_bar["display_time_ist"] == first_bar["time"] + 19800
    # Verify display_time_ist UTC wall-clock matches time_ist (IST +05:30)
    from datetime import timezone as _tz
    dt_disp = datetime.fromtimestamp(first_bar["display_time_ist"], tz=_tz.utc)
    dt_ist = datetime.fromisoformat(first_bar["time_ist"])
    assert (dt_disp.hour, dt_disp.minute) == (dt_ist.hour, dt_ist.minute)
    assert first_bar["vwap"] is not None
    assert "vwap_upper_2s" in first_bar

    # 3b. Verify systemd monitor UI unit & unified start_all.sh launcher wiring
    unit_text = Path("systemd/stock-bot-monitor-ui.service").read_text(encoding="utf-8")
    assert "monitoring_ui.app:app --host 127.0.0.1 --port 8767" in unit_text
    assert "MemoryMax=512M" in unit_text
    assert "STOCK_BOT_LIVE_BROKER_ENABLED=false" in unit_text
    assert "OMP_NUM_THREADS=1" in unit_text
    start_sh = Path("start_all.sh").read_text(encoding="utf-8")
    assert "monitoring_ui.app:app" in start_sh and "MONITOR_PORT" in start_sh

    # 4. Control overrides: HOLD -> runner mode, EXIT NOW -> close, KILL SWITCH -> flatten & halt
    t_ms = int(datetime(2026, 12, 24, 10, 15, tzinfo=IST).timestamp() * 1000)
    tr1 = mgr.on_signal(
        ScalpingSignal(
            symbol="RELIANCE",
            timestamp_ms=t_ms,
            side="BUY",
            meta_prob=0.80,
            stage1_conf=0.75,
            ltp=1000.0,
            bid1=999.8,
            ask1=1000.2,
            atr_pct=0.004,
            regime_blocked=False,
            block_reason=None,
            reasons=("UI_TEST",),
            latency_ms=1.0,
            vwap=995.0,
        )
    )
    assert tr1 is not None

    r_hold = client.post("/api/v2/control/hold", json={"trade_id": tr1.trade_id})
    assert r_hold.status_code == 200
    assert r_hold.json()["trade"]["runner_mode"] is True

    r_exit = client.post("/api/v2/control/exit_now", json={"trade_id": tr1.trade_id})
    assert r_exit.status_code == 200
    assert len(mgr.active_trades) == 0

    tr2 = mgr.on_signal(
        ScalpingSignal(
            symbol="TCS",
            timestamp_ms=t_ms + 60_000,
            side="BUY",
            meta_prob=0.80,
            stage1_conf=0.75,
            ltp=3500.0,
            bid1=3499.5,
            ask1=3500.5,
            atr_pct=0.004,
            regime_blocked=False,
            block_reason=None,
            reasons=("UI_TEST_2",),
            latency_ms=1.0,
            vwap=3490.0,
        )
    )
    assert tr2 is not None

    r_kill = client.post("/api/v2/control/kill_switch", json={"reason": "OPERATOR_TEST"})
    assert r_kill.status_code == 200
    assert r_kill.json()["kill_switch_active"] is True
    assert r_kill.json()["flattened_count"] == 1
    assert len(mgr.active_trades) == 0

    # 5. WebSocket telemetry endpoint streams live state JSON
    with client.websocket_connect("/ws/telemetry") as ws:
        msg1 = ws.receive_json()
        assert msg1["type"] == "state_snapshot"
        assert "pnl" in msg1["data"]
        ws.send_text("ping")
        msg2 = ws.receive_json()
        assert msg2["type"] == "state_snapshot"


def test_adwin_dormant_below_200_trades_and_detects_shift_above_200(tmp_path: Path) -> None:
    mon = AdwinDriftMonitor(
        delta=0.002,
        min_trades_for_activation=200,
        log_path=tmp_path / "adwin.jsonl",
    )
    assert mon.enabled_by_default is False
    assert mon.auto_retrain_enabled is False

    # Below 200 trades -> strictly DORMANT even if values jump sharply
    for i in range(199):
        val = 10.0 if i < 120 else -30.0
        obs = mon.update(val, trade_id=f"T-{i}")
        assert obs.status == "DORMANT_INSUFFICIENT_TRADES"
        assert obs.drift_detected is False
        assert obs.auto_retrain_triggered is False

    # Fresh monitor reaching >= 200 stationary observations then genuine shift triggers advisory drift
    mon2 = AdwinDriftMonitor(delta=0.002, min_trades_for_activation=200)
    for _ in range(210):
        obs_ok = mon2.update(1.0)
    assert obs_ok.status == "MONITORING_ACTIVE"

    detected = False
    for _ in range(60):
        obs_shift = mon2.update(50.0)
        assert obs_shift.auto_retrain_triggered is False  # enabled_by_default=False lock holds
        if obs_shift.drift_detected:
            detected = True
            assert obs_shift.status == "DRIFT_DETECTED_ADVISORY"
            break
    assert detected is True


def test_shadow_challenger_wf_expectancy_gate_and_unverified_promotion_block(tmp_path: Path) -> None:
    log_path = tmp_path / "promotion_comparisons.jsonl"
    evaluator = ShadowChallengerEvaluator(log_path=log_path)

    # Shadow cannot ever route live or paper orders
    with pytest.raises(ShadowExecutionViolationError):
        evaluator.record_shadow_prediction(
            challenger_id="CHAL-1",
            symbol="RELIANCE",
            probability=0.75,
            allow_live_routing=True,
        )
    pred = evaluator.record_shadow_prediction(challenger_id="CHAL-1", symbol="RELIANCE", probability=0.75)
    assert pred["order_routed"] is False and pred["execution_mode"] == "SHADOW"

    # Unverified auto_promote must fail closed
    with pytest.raises(UnverifiedPromotionError):
        evaluator.auto_promote(challenger_id="CHAL-1", receipt_hash="deadbeef")

    incumbent = ShadowModelMetrics(
        model_id="INCUMBENT-V1",
        wf_net_expectancy_bps=12.0,
        wf_positive_fold_fraction=0.70,
        win_rate=0.52,
        profit_factor=1.55,
        oos_trades=320,
    )

    # Challenger improves win rate (68% vs 52%) WITHOUT WF net expectancy gain -> REJECTED
    win_rate_only = ShadowModelMetrics(
        model_id="CHAL-WINRATE-TRAP",
        wf_net_expectancy_bps=11.5,
        wf_positive_fold_fraction=0.75,
        win_rate=0.68,
        profit_factor=1.40,
        oos_trades=320,
    )
    rej = evaluator.evaluate_challenger_promotion(incumbent=incumbent, challenger=win_rate_only)
    assert rej.approved is False
    assert rej.reason == "WIN_RATE_ONLY_WITHOUT_WF_EXPECTANCY_GAIN"
    with pytest.raises(UnverifiedPromotionError):
        evaluator.auto_promote(challenger_id="CHAL-WINRATE-TRAP", receipt_hash=rej.receipt_hash)

    # Valid challenger improving WF net expectancy + stability + PF -> APPROVED with receipt
    better = ShadowModelMetrics(
        model_id="CHAL-WF-BETTER",
        wf_net_expectancy_bps=18.5,
        wf_positive_fold_fraction=0.80,
        win_rate=0.58,
        profit_factor=1.82,
        oos_trades=350,
    )
    ok_rec = evaluator.evaluate_challenger_promotion(incumbent=incumbent, challenger=better)
    assert ok_rec.approved is True
    assert ok_rec.wf_expectancy_gain_bps == pytest.approx(6.5)

    # Re-verify logged JSONL receipt passes auto_promote governance gate cleanly
    lines = [json.loads(ln) for ln in log_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 2
    promo = evaluator.auto_promote(challenger_id="CHAL-WF-BETTER", receipt_hash=ok_rec.receipt_hash)
    assert promo["verified"] is True
    assert promo["order_routed"] is False
