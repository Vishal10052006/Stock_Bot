"""Step 5 tests: 10-second Arena UI, Queue/History/Alerts APIs & Manual Controls."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import pytest

from execution.navia_executor import NaviaExecutor
from execution.oms_store import SqliteOmsStore
from learning.adwin_monitor import AdwinDriftMonitor
from learning.shadow_challenger import ShadowChallengerEvaluator
from market.data.historical.nse_calendar import NSETradingCalendar
from monitoring_ui.app import create_app
from paper.arena import PaperArena
from prediction_engine.config import ScalpingConfig
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue
from trading.scalping_manager import ScalpingLifecycleManager

IST = ZoneInfo("Asia/Kolkata")


def _trading_days(start: date, count: int) -> list[date]:
    cal = NSETradingCalendar()
    days: list[date] = []
    cur = start
    while len(days) < count:
        if cal.is_trading_day(cur):
            days.append(cur)
        cur += timedelta(days=1)
    return days


def _make_trades(
    days: list[date],
    *,
    slot_id: str,
    strategy_id: str,
    trades_per_day: int,
    r_pattern: list[float],
    risk_inr: float = 100.0,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    idx = 0
    for d in days:
        for t in range(trades_per_day):
            r_val = float(r_pattern[idx % len(r_pattern)])
            pnl = r_val * risk_inr
            entry_dt = datetime(d.year, d.month, d.day, 9, 30, tzinfo=IST) + timedelta(minutes=t * 15)
            exit_dt = entry_dt + timedelta(minutes=10)
            pos_id = f"{slot_id}:SYM{t}:{entry_dt.isoformat()}"
            rows.append(
                {
                    "trade_id": f"{pos_id}:FULL",
                    "position_id": pos_id,
                    "slot_id": slot_id,
                    "run_id": "RUN-STEP5",
                    "strategy_id": strategy_id,
                    "strategy_version": "v1.0",
                    "cost_version": "nse_navia_2026_03_01",
                    "code_commit": "step5sha",
                    "symbol": f"SYM{t}",
                    "direction": "LONG",
                    "trading_date": d.isoformat(),
                    "entry_time": entry_dt.isoformat(),
                    "exit_time": exit_dt.isoformat(),
                    "entry_price": 1000.0,
                    "exit_price": 1000.0 + (r_val * 10.0),
                    "quantity": 10.0,
                    "gross_pnl": pnl,
                    "fees": 0.0,
                    "slippage_cost": 0.0,
                    "net_pnl": pnl,
                    "stop_price": 990.0,
                    "risk_inr": risk_inr,
                    "realized_r": r_val,
                    "planned_rr": 1.5,
                    "exit_reason": "TARGET_PROFIT" if r_val > 0 else "STOP_LOSS",
                    "gap_invalidated": 0,
                }
            )
            idx += 1
    return rows


def _insert_trades(db_path: Path, trades: list[dict[str, object]]) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO arena_trades(
                trade_id, position_id, slot_id, run_id, strategy_id, strategy_version,
                cost_version, code_commit, symbol, direction, trading_date, entry_time,
                exit_time, entry_price, exit_price, quantity, gross_pnl, fees,
                slippage_cost, net_pnl, stop_price, risk_inr, realized_r, planned_rr,
                exit_reason, gap_invalidated
            ) VALUES (
                :trade_id, :position_id, :slot_id, :run_id, :strategy_id, :strategy_version,
                :cost_version, :code_commit, :symbol, :direction, :trading_date, :entry_time,
                :exit_time, :entry_price, :exit_price, :quantity, :gross_pnl, :fees,
                :slippage_cost, :net_pnl, :stop_price, :risk_inr, :realized_r, :planned_rr,
                :exit_reason, :gap_invalidated
            )
            """,
            trades,
        )


def _make_step5_app(tmp_path: Path):
    scfg = ScalpingConfig(paper_trading=True, capital_inr=20_000.0, min_ev_bps=-100.0, state_dir=tmp_path / "scalp")
    ex = NaviaExecutor(config=scfg, rms_db_path=tmp_path / "rms.db")
    mgr = ScalpingLifecycleManager(executor=ex, config=scfg, notifier=lambda _: None, oms_store=SqliteOmsStore(tmp_path / "oms.db"))
    arena_db = tmp_path / "paper_arena.db"
    arena = PaperArena(arena_db)
    hstore = HypothesisStore(tmp_path / "hypothesis_registry.jsonl")
    vq = BoundedVariantQueue(tmp_path / "variant_queue.json", hypothesis_store=hstore)
    app = create_app(
        manager=mgr,
        adwin_monitor=AdwinDriftMonitor(enabled_by_default=False, min_trades_for_activation=200),
        shadow_evaluator=ShadowChallengerEvaluator(log_path=tmp_path / "shadow.jsonl"),
        arena=arena,
        arena_db_path=arena_db,
        variant_queue=vq,
        variant_queue_path=tmp_path / "variant_queue.json",
        hypothesis_store_path=tmp_path / "hypothesis_registry.jsonl",
        daily_obs_status_path=tmp_path / "daily_obs.json",
        paper_cert_path=tmp_path / "paper_cert.jsonl",
        compliance_log_path=tmp_path / "comp.jsonl",
        shadow_log_path=tmp_path / "shadow.jsonl",
    )
    return app, arena, arena_db, vq


def test_arena_api_matches_sqlite_exact_and_drilldown_endpoints(tmp_path: Path) -> None:
    app, arena, arena_db, _vq = _make_step5_app(tmp_path)
    arena.register_challenger("M1_ORB_WIDE", slot_id="SLOT-FALCON", strategy_version="v2")
    days30 = _trading_days(date(2026, 1, 5), 30)
    _insert_trades(arena_db, _make_trades(days30, slot_id="SLOT-CHAMPION-INIT", strategy_id="BaselineStrategy_v1.0", trades_per_day=4, r_pattern=[-0.8, 0.9, -0.4, 0.3]))
    _insert_trades(arena_db, _make_trades(days30, slot_id="SLOT-FALCON", strategy_id="M1_ORB_WIDE", trades_per_day=4, r_pattern=[1.4, -0.6, 1.2, 0.4]))
    _insert_trades(arena_db, _make_trades(days30, slot_id="SLOT-COIN-TOSS", strategy_id="COIN_TOSS", trades_per_day=4, r_pattern=[-0.9, 0.7, -0.8, 0.6]))

    client = TestClient(app)
    r_arena = client.get("/api/v2/arena")
    assert r_arena.status_code == 200
    a = r_arena.json()

    # Verify top banner fields
    assert a["system_status"] in {"RUNNING", "PAUSED"}
    assert a["market_status"] in {"OPEN", "CLOSED"}
    assert a["data_status"] in {"LIVE", "STALE", "OFFLINE"}
    assert a["login_status"] in {"OK", "EXPIRED", "UNKNOWN"}
    assert "Replacement ready for approval" in a["action_needed"]

    # Reconcile SQLite rows directly against /api/v2/arena challenger card
    with sqlite3.connect(arena_db) as conn:
        cnt, sum_net, sum_r, wins = conn.execute(
            "SELECT COUNT(*), SUM(net_pnl), SUM(realized_r), SUM(CASE WHEN realized_r > 0 THEN 1 ELSE 0 END) FROM arena_trades WHERE slot_id = 'SLOT-FALCON' AND gap_invalidated = 0"
        ).fetchone()
    falcon = a["challengers"][0]
    assert falcon["slot_id"] == "SLOT-FALCON"
    assert falcon["status_badge"] == "READY_TO_REPLACE"
    assert falcon["trades_completed"] == cnt
    assert falcon["net_pnl_inr"] == pytest.approx(sum_net, abs=1e-2)
    assert falcon["cumulative_r"] == pytest.approx(sum_r, abs=1e-3)
    assert falcon["win_rate_pct"] == pytest.approx((wins / cnt) * 100.0, abs=0.05)
    assert falcon["expectancy_r"] == pytest.approx(sum_r / cnt, abs=1e-4)
    assert falcon["four_week_preview"] is True
    for k in ("planned_rr", "realized_avg_win_r", "realized_avg_loss_r", "drawdown_pct", "profit_factor", "bootstrap_win_prob"):
        assert k in falcon

    # Drilldown, trades, queue, history, alerts all return 200 OK with expected schemas
    r_dd = client.get("/api/v2/arena/strategies/SLOT-FALCON")
    assert r_dd.status_code == 200
    dd = r_dd.json()
    assert len(dd["equity_curve"]) == cnt
    assert len(dd["trades"]) == cnt
    assert dd["cost_breakdown"]["net_pnl_inr"] == pytest.approx(sum_net, abs=1e-2)
    assert client.get("/api/v2/arena/strategies/DOES-NOT-EXIST").status_code == 404

    r_tr = client.get("/api/v2/arena/trades?slot_id=SLOT-FALCON&limit=25")
    assert r_tr.status_code == 200 and r_tr.json()["count"] == 25

    r_q = client.get("/api/v2/queue")
    assert r_q.status_code == 200 and r_q.json()["weekly_cap"] == 10

    r_enq_bad = client.post("/api/v2/queue/enqueue", json={"template_id": "COIN_TOSS"})
    assert r_enq_bad.status_code == 400
    r_enq_ml = client.post("/api/v2/queue/enqueue", json={"template_id": "M1_ORB_WIDE", "use_ml": True})
    assert r_enq_ml.status_code == 400
    r_enq_ok = client.post("/api/v2/queue/enqueue", json={"template_id": "M1_ORB_WIDE", "params": {"target_reward_risk": 2.0}})
    assert r_enq_ok.status_code == 200 and r_enq_ok.json()["job"]["source"] == "owner_idea"

    r_hist = client.get("/api/v2/history")
    assert r_hist.status_code == 200 and "champion_history" in r_hist.json()

    r_alerts = client.get("/api/v2/alerts")
    assert r_alerts.status_code == 200 and "alerts" in r_alerts.json()


def test_pause_resume_approve_rollback_and_html_csp(tmp_path: Path) -> None:
    app, arena, arena_db, vq = _make_step5_app(tmp_path)
    arena.register_challenger("M1_ORB_WIDE", slot_id="SLOT-FALCON", strategy_version="v2")
    days30 = _trading_days(date(2026, 1, 5), 30)
    _insert_trades(arena_db, _make_trades(days30, slot_id="SLOT-CHAMPION-INIT", strategy_id="BaselineStrategy_v1.0", trades_per_day=4, r_pattern=[-0.8, 0.9, -0.4, 0.3]))
    _insert_trades(arena_db, _make_trades(days30, slot_id="SLOT-FALCON", strategy_id="M1_ORB_WIDE", trades_per_day=4, r_pattern=[1.4, -0.6, 1.2, 0.4]))
    _insert_trades(arena_db, _make_trades(days30, slot_id="SLOT-COIN-TOSS", strategy_id="COIN_TOSS", trades_per_day=4, r_pattern=[-0.9, 0.7, -0.8, 0.6]))

    client = TestClient(app)

    # Pause / Resume persists to both BoundedVariantQueue and PaperArena
    rp = client.post("/api/v2/control/pause")
    assert rp.status_code == 200 and rp.json()["system_status"] == "PAUSED"
    assert vq.is_paused() is True
    assert arena.is_paused() is True
    blocked = arena.open_position(
        "SLOT-FALCON",
        symbol="RELIANCE",
        direction="LONG",
        timestamp=datetime(2026, 3, 2, 10, 0, tzinfo=IST),
        requested_price=1000.0,
        stop_price=990.0,
        target_price=1020.0,
    )
    assert blocked["opened"] is False and blocked["reason"] == "ARENA_PAUSED"

    rr = client.post("/api/v2/control/resume")
    assert rr.status_code == 200 and rr.json()["system_status"] == "RUNNING"
    assert vq.is_paused() is False
    assert arena.is_paused() is False

    # Approve rejects unconfirmed and Coin Toss
    assert client.post("/api/v2/arena/approve", json={"challenger_id": "SLOT-FALCON", "confirmed": False}).status_code == 400
    assert client.post("/api/v2/arena/approve", json={"challenger_id": "SLOT-COIN-TOSS", "confirmed": True}).status_code == 400

    # Approve promotes READY_TO_REPLACE challenger and retains old champion 28 days
    ok_app = client.post("/api/v2/arena/approve", json={"challenger_id": "SLOT-FALCON", "confirmed": True})
    assert ok_app.status_code == 200
    assert ok_app.json()["status"] == "PROMOTED"
    assert ok_app.json()["shadow_retained_slot_id"] == "SLOT-CHAMPION-INIT"

    # Rollback rejects unconfirmed, then restores previous champion cleanly
    assert client.post("/api/v2/arena/rollback", json={"confirmed": False}).status_code == 400
    ok_rb = client.post("/api/v2/arena/rollback", json={"confirmed": True, "reason": "Test rollback"})
    assert ok_rb.status_code == 200
    assert ok_rb.json()["restored_champion_slot_id"] == "SLOT-CHAMPION-INIT"

    # HTML serves 10-second header, cards, tabs, dialogs, IST clock, and frame-ancestors CSP
    r_html = client.get("/")
    assert r_html.status_code == 200
    html = r_html.text
    for marker in (
        "arena-status-banner",
        "arena-cards",
        'data-tab="overview"',
        'data-tab="queue"',
        'data-tab="history"',
        'data-tab="alerts"',
        'id="approve-dialog"',
        'id="rollback-dialog"',
        'id="strategy-dialog"',
        'id="kill-dialog"',
        "IST_OFFSET_SEC = 19800",
        "Asia/Kolkata",
        "LightweightCharts",
    ):
        assert marker in html
    csp = r_html.headers.get("content-security-policy", "")
    assert "frame-ancestors 'self' http://127.0.0.1:8766 http://localhost:8766" in csp
    assert "x-frame-options" not in {k.lower() for k in r_html.headers.keys()}


def test_no_sqlite_fd_leak_under_repeated_arena_and_state_polls(tmp_path: Path) -> None:
    import os

    app, _arena, _arena_db, _vq = _make_step5_app(tmp_path)
    client = TestClient(app)
    assert client.get("/api/v2/arena").status_code == 200
    assert client.get("/api/v2/state").status_code == 200
    fd_dir = Path("/proc/self/fd")
    start_fds = len(os.listdir(fd_dir)) if fd_dir.exists() else 0

    for _ in range(50):
        assert client.get("/api/v2/arena").status_code == 200
        assert client.get("/api/v2/state").status_code == 200

    if fd_dir.exists():
        end_fds = len(os.listdir(fd_dir))
        assert end_fds - start_fds < 100, f"SQLite FD leak detected: start={start_fds}, end={end_fds}"

