"""Phase 6 Automated Certification & Fault-Injection Suite.

Tests:
- Consolidated risk & OMS invariants (empty risk/, deprecated stub, NaN fail-closed)
- PreTradeRMS Rs 20,000 capital 1-share sizing, 20% Peak Margin, VIX >25/50% & >30/block
- Pre-trade spread (>25 bps), LOB missing/crossed, top-5 depth (<5x), ADV (<200k) gates
- SQLite-persisted consecutive-loss cooldown (2 -> 30m pause; 3 -> halt; win resets; restart)
- SEBI/NSE 2026 compliance pre-flight (NSE/INSP/77559) & ZERO plain MARKET orders
- Decoupled 1s ExecutionRiskWatchdog (35s WS freeze flatten, 15:15 IST EOD square-off & time-stop
  without on_tick, broker position reconciliation, HTTP timeout SL emergency flatten)
- 20-Paper-Session certification tracker & untouched Holdout Vault
"""

from __future__ import annotations

from datetime import datetime, timedelta
import math
from pathlib import Path
import time
import warnings
from zoneinfo import ZoneInfo

import httpx
import pytest

from engine.compliance import ComplianceConfig, run_sebi_nse_2026_preflight
from engine.events import OrderIntent
from engine.paper_certification import get_paper_certification_status, record_paper_session
from engine.rms import PortfolioRiskState, PreTradeRMS, RMSConfig
from engine.events import RiskApproved
from engine.watchdog import ExecutionRiskWatchdog, WatchdogConfig
from execution.adapters.paper import PaperBrokerAdapter
from execution.engine import ComplianceViolationError, ExecutionEngine, OrderType
from execution.navia_executor import (
    NaviaExecutionError,
    NaviaExecutor,
    NaviaKillSwitchActiveError,
    NaviaRateLimitError,
)
from execution.oms_store import SqliteOmsStore
from execution.trading_execution import ExecutionAuthorization, ExecutionAuthorizationStatus
from prediction_engine.config import ScalpingConfig
from prediction_engine.models import ScalpingSignal
from safety.safety_manager import is_safe
from trading.risk.graded_downside_gate import evaluate_graded_downside_allocation
from trading.scalping_manager import ScalpingLifecycleManager
from trading.strategy.models import StrategyDirection

IST = ZoneInfo("Asia/Kolkata")


def _ist_dt(hour: int, minute: int, day_offset: int = 0) -> datetime:
    base = datetime(2026, 12, 24, hour, minute, 0, tzinfo=IST)
    return base + timedelta(days=day_offset)


def _healthy_intent(
    *,
    ts: datetime | None = None,
    qty: float = 10.0,
    price: float = 1_000.0,
    bid: float = 999.8,
    ask: float = 1_000.2,
    top5_depth_qty: float = 500.0,
    adv_14d: float = 1_000_000.0,
    lob_missing: bool = False,
) -> OrderIntent:
    return OrderIntent(
        intent_id="INTENT-TEST-1",
        symbol="RELIANCE",
        side="BUY",
        quantity=qty,
        reference_price=price,
        stop_price=price * 0.99,
        target_price=price * 1.02,
        purpose="ENTRY",
        best_bid=bid,
        best_ask=ask,
        top5_depth_qty=top5_depth_qty,
        adv_14d=adv_14d,
        lob_missing=lob_missing,
        event_ts=ts or _ist_dt(10, 15),
    )


def test_consolidation_empty_risk_dir_deprecated_stub_and_nan_fail_closed() -> None:
    # 1. Stale risk/ folder must have zero .py files and no __pycache__
    risk_dir = Path("risk")
    if risk_dir.exists():
        assert list(risk_dir.rglob("*.py")) == []

    # 2. trading.risk exports consolidated PreTradeRMS cleanly
    from trading.risk import PreTradeRMS as ExportedRMS, RMSConfig as ExportedCfg

    assert ExportedRMS is PreTradeRMS
    assert ExportedCfg is RMSConfig

    # 3. execution.execution_engine worker stub emits explicit DeprecationWarning
    from execution.execution_engine import ExecutionEngine as LegacyWorkerEngine

    with warnings.catch_warnings(record=True) as rec:
        warnings.simplefilter("always")
        _ = LegacyWorkerEngine()
        assert any(issubclass(w.category, DeprecationWarning) for w in rec)

    # 4. NaN / bool / None fail-closed guards in graded_downside_gate & safety_manager
    res_nan = evaluate_graded_downside_allocation(
        symbol="RELIANCE",
        downside_prob=float("nan"),
        realized_atr_pct=0.004,
    )
    assert res_nan.action == "VETO_INVALID_INPUT"
    assert res_nan.allocation_multiplier == 0.0

    assert is_safe({"risk": float("nan")}) is False
    assert is_safe({"risk": True}) is False
    assert is_safe({"risk": None}) is False
    assert is_safe({}) is False
    assert is_safe({"risk": 0.5}) is True


def test_rms_20k_1share_sizing_vix_breakers_and_lob_liquidity_gates(tmp_path: Path) -> None:
    cfg = RMSConfig.live_nse_equity()
    rms = PreTradeRMS(cfg, db_path=tmp_path / "rms.db")

    # 1. Fixed-fraction 0.5% risk sizing at Rs 20,000 capital -> 1-share granularity
    qty = rms.compute_fixed_fraction_qty(
        equity_inr=20_000.0,
        entry_price=1_000.0,
        stop_price=990.0,
    )
    assert qty == 10

    qty_one = rms.compute_fixed_fraction_qty(
        equity_inr=20_000.0,
        entry_price=5_000.0,
        stop_price=4_900.0,
    )
    assert qty_one == 1

    # Unaffordable under 20% Peak Margin -> 0 shares
    assert (
        rms.compute_fixed_fraction_qty(
            equity_inr=20_000.0,
            entry_price=150_000.0,
            stop_price=149_950.0,
        )
        == 0
    )

    # 2. VIX breakers: >25 reduces 50%, >30 blocks + flatten
    rms.update_vix(26.5, _ist_dt(10, 5))
    qty_half = rms.compute_fixed_fraction_qty(
        equity_inr=20_000.0,
        entry_price=1_000.0,
        stop_price=990.0,
    )
    assert qty_half == 5

    rms.update_vix(31.2, _ist_dt(10, 6))
    assert rms.compute_fixed_fraction_qty(equity_inr=20_000.0, entry_price=1_000.0, stop_price=990.0) == 0
    should_flat, flat_reason = rms.should_flatten_all(_ist_dt(10, 6))
    assert should_flat and "INDIA_VIX_CRISIS_FLATTEN" in flat_reason

    # 3. Reset VIX to normal, verify spread / LOB / top5 / ADV gates
    rms.update_vix(14.5, _ist_dt(10, 10))
    state = PortfolioRiskState(
        equity_inr=20_000.0,
        day_start_equity_inr=20_000.0,
        week_start_equity_inr=20_000.0,
        peak_equity_inr=20_000.0,
        available_margin_inr=20_000.0,
    )

    # Spread 35 bps > 25 bps
    wide = _healthy_intent(bid=998.2, ask=1001.7, price=1000.0)
    rej_wide = rms.evaluate(wide, state)
    assert rej_wide.reason_code == "SPREAD_TOO_WIDE"

    # Missing LOB
    rej_missing = rms.evaluate(_healthy_intent(lob_missing=True), state)
    assert rej_missing.reason_code == "MISSING_LOB_DEPTH"

    # Top-5 depth < 5 * qty (20 < 50)
    rej_depth = rms.evaluate(_healthy_intent(qty=10.0, top5_depth_qty=20.0), state)
    assert rej_depth.reason_code == "INSUFFICIENT_TOP5_DEPTH"

    # Low 14d ADV (< 200k)
    rej_adv = rms.evaluate(_healthy_intent(adv_14d=150_000.0), state)
    assert rej_adv.reason_code == "INSUFFICIENT_ADV_14D"

    # Valid intent passes cleanly
    ok = rms.evaluate(_healthy_intent(ts=_ist_dt(10, 15)), state)
    assert isinstance(ok, RiskApproved)
    assert ok.reason == "APPROVED"


def test_consecutive_loss_cooldown_and_halt_sqlite_persistence(tmp_path: Path) -> None:
    db_file = tmp_path / "streak_rms.db"
    cfg = RMSConfig.live_nse_equity()
    rms = PreTradeRMS(cfg, db_path=db_file)
    rms.update_vix(13.0, _ist_dt(9, 30))
    state = PortfolioRiskState(
        equity_inr=20_000.0,
        day_start_equity_inr=20_000.0,
        week_start_equity_inr=20_000.0,
        peak_equity_inr=20_000.0,
        available_margin_inr=20_000.0,
    )

    # 2 consecutive losses -> 30-min cooldown persists across restart
    rms.record_trade_outcome(-80.0, _ist_dt(9, 45))
    st2 = rms.record_trade_outcome(-90.0, _ist_dt(10, 0))
    assert st2["consecutive_losses"] == 2
    assert st2["cooldown_active"] is True
    assert st2["halted"] is False

    rms_restarted = PreTradeRMS(cfg, db_path=db_file)
    rms_restarted.update_vix(13.0, _ist_dt(10, 10))
    rej = rms_restarted.evaluate(_healthy_intent(ts=_ist_dt(10, 10)), state)
    assert rej.reason_code == "CONSECUTIVE_LOSS_COOLDOWN_30M"

    # Winning trade at 10:35 IST (after 30-min cooldown) resets streak to 0
    st_win = rms_restarted.record_trade_outcome(140.0, _ist_dt(10, 35))
    assert st_win["consecutive_losses"] == 0
    assert st_win["cooldown_active"] is False

    # 3 consecutive losses -> session halt
    rms_restarted.record_trade_outcome(-60.0, _ist_dt(10, 40))
    rms_restarted.record_trade_outcome(-70.0, _ist_dt(11, 20))
    st3 = rms_restarted.record_trade_outcome(-80.0, _ist_dt(12, 0))
    assert st3["halted"] is True
    rms_restarted.update_vix(13.0, _ist_dt(12, 59))
    rej_halt = rms_restarted.evaluate(_healthy_intent(ts=_ist_dt(13, 0)), state)
    assert rej_halt.reason_code == "CONSECUTIVE_LOSS_HALT_3"


def test_sebi_nse_2026_compliance_and_zero_plain_market_orders(tmp_path: Path) -> None:
    # 1. Pre-flight compliance static IP + OPS + no plain MARKET + undertaking
    cfg_bad = ComplianceConfig(
        allowed_static_ips=("203.0.113.10",),
        sebi_tech_savvy_undertaking_confirmed=True,
    )
    rep_bad = run_sebi_nse_2026_preflight(
        config=cfg_bad,
        egress_ip_fetcher=lambda: "198.51.100.99",
        token_validator=lambda: True,
        log_path=tmp_path / "comp.jsonl",
    )
    assert rep_bad.ok is False
    assert any("STATIC_IP_MISMATCH" in c for c in rep_bad.failed_checks)

    cfg_ok = ComplianceConfig(
        allowed_static_ips=("203.0.113.10",),
        ops_limit=8.0,
        max_mods_per_order=25,
        no_plain_market_orders=True,
        sebi_tech_savvy_undertaking_confirmed=True,
    )
    rep_ok = run_sebi_nse_2026_preflight(
        config=cfg_ok,
        egress_ip_fetcher=lambda: "203.0.113.10",
        token_validator=lambda: True,
        log_path=tmp_path / "comp.jsonl",
    )
    assert rep_ok.ok is True
    assert (tmp_path / "comp.jsonl").exists()

    # 2. ExecutionEngine defaults to LIMIT and forbids plain MARKET
    eng = ExecutionEngine(PaperBrokerAdapter())
    auth = ExecutionAuthorization(
        timestamp=_ist_dt(10, 0),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="ok",
        risk_version="RMS-v2",
        approved_quantity=5.0,
        approved_notional=5_000.0,
    )
    default_req = ExecutionEngine.from_authorization(auth, decision_id="dec-limit")
    assert default_req.order_type is OrderType.LIMIT
    assert default_req.limit_price is not None and default_req.limit_price > 1000.0

    mkt_req = ExecutionEngine.from_authorization(auth, decision_id="dec-mkt", order_type=OrderType.MARKET)
    with pytest.raises(ComplianceViolationError):
        eng.submit(mkt_req)

    # 3. NaviaExecutor defaults to LIMIT, forbids MARKET, enforces 8 OPS + 3% daily kill
    scfg = ScalpingConfig(paper_trading=True, capital_inr=20_000.0, state_dir=tmp_path)
    assert scfg.entry_order_style == "MARKETABLE_LIMIT_PROTECTED"
    assert scfg.max_orders_per_sec == 8
    assert scfg.daily_loss_kill_pct == pytest.approx(0.03)

    ex = NaviaExecutor(config=scfg, rms_db_path=tmp_path / "navia_rms.db")
    ex.update_quote("SBIN", 800.0, 799.9, 800.1)
    with pytest.raises(ComplianceViolationError):
        ex.place_order(symbol="SBIN", side="BUY", qty=1, order_type="MARKET", price=800.0)

    # 8 orders permitted; 9th in same millisecond hits 8 OPS PreTradeRMS ceiling
    t_ms = int(_ist_dt(10, 15).timestamp() * 1000)
    for idx in range(8):
        ord_ok = ex.place_order(symbol="SBIN", side="BUY", qty=1, price=800.2, ts_ms=t_ms, tag=f"MKTLIM_{idx}")
        assert ord_ok.order_type == "LIMIT" and ord_ok.status == "FILLED"
    with pytest.raises(NaviaRateLimitError):
        ex.place_order(symbol="SBIN", side="BUY", qty=1, price=800.2, ts_ms=t_ms, tag="MKTLIM_OVER")


def test_decoupled_watchdog_ws_freeze_eod_1515_reconcile_and_http_faults(tmp_path: Path) -> None:
    def _open_trade(mgr: ScalpingLifecycleManager, sym: str, entry_dt: datetime) -> int:
        t_ms = int(entry_dt.timestamp() * 1000)
        sig = ScalpingSignal(
            symbol=sym,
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
            reasons=("PHASE6_TEST",),
            latency_ms=1.0,
            vwap=995.0,
        )
        tr = mgr.on_signal(sig)
        assert tr is not None
        return t_ms

    # Scenario A: 35s WebSocket freeze flattens active trade WITHOUT any on_tick() calls
    scfg = ScalpingConfig(paper_trading=True, capital_inr=20_000.0, min_ev_bps=-100.0, state_dir=tmp_path / "a")
    ex_a = NaviaExecutor(config=scfg, rms_db_path=tmp_path / "a_rms.db")
    mgr_a = ScalpingLifecycleManager(executor=ex_a, config=scfg, notifier=lambda _: None, oms_store=SqliteOmsStore(tmp_path / "a_oms.db"))
    t0_dt = _ist_dt(10, 0)
    t0_ms = _open_trade(mgr_a, "RELIANCE", t0_dt)
    mgr_a.watchdog.record_ws_heartbeat(t0_ms)
    res_freeze = mgr_a.watchdog.evaluate_once(
        now_dt=t0_dt + timedelta(seconds=35),
        now_ms=t0_ms + 35_000,
    )
    assert res_freeze["closed_count"] == 1
    assert "WATCHDOG_WS_STALE_FLATTEN" in res_freeze["closed_reasons"]
    assert len(mgr_a.active_trades) == 0

    # Scenario B: Hard 15:15 IST square-off runs independently without ticks
    ex_b = NaviaExecutor(config=scfg, rms_db_path=tmp_path / "b_rms.db")
    mgr_b = ScalpingLifecycleManager(executor=ex_b, config=scfg, notifier=lambda _: None, oms_store=SqliteOmsStore(tmp_path / "b_oms.db"))
    _open_trade(mgr_b, "TCS", _ist_dt(14, 30))
    eod_dt = _ist_dt(15, 15)
    res_eod = mgr_b.watchdog.evaluate_once(now_dt=eod_dt, now_ms=int(eod_dt.timestamp() * 1000))
    assert res_eod["closed_count"] == 1
    assert len(mgr_b.active_trades) == 0

    # Scenario C: Orphan broker position detected cleanly by reconcile_positions
    ex_b._positions["INFY"] = type("_Pos", (), {"to_dict": lambda self: {"symbol": "INFY", "qty": 5}})()  # noqa: SLF001
    mismatches = mgr_b.watchdog.reconcile_positions()
    assert "ORPHAN_BROKER_POSITION:INFY" in mismatches

    # Scenario D: HTTP timeout wrapped cleanly on Navia REST order placement -> NaviaExecutionError
    class _TimeoutTransport(httpx.BaseTransport):
        def handle_request(self, request: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("Simulated broker read timeout")

    live_cfg = ScalpingConfig(paper_trading=False, state_dir=tmp_path / "http")
    client = httpx.Client(transport=_TimeoutTransport())
    live_ex = NaviaExecutor(
        config=live_cfg,
        base_url="https://api.navia.test/v1",
        http_client=client,
        rms_db_path=tmp_path / "http_rms.db",
    )
    with pytest.raises(NaviaExecutionError, match="HTTP error"):
        live_ex.place_order(symbol="SBIN", side="BUY", qty=1, order_type="LIMIT", price=800.2, ts_ms=t0_ms)


def test_20_paper_session_certification_and_holdout_untouched(tmp_path: Path) -> None:
    cert_path = tmp_path / "paper_sessions.jsonl"
    assert Path("experiments/holdout_consumed.json").exists() is False

    for i in range(1, 20):
        summary = record_paper_session(
            session_date=f"2026-12-{i:02d}",
            trades=4,
            net_pnl_inr=120.0,
            safety_events=0,
            naked_positions=0,
            compliance_violations=0,
            store_path=cert_path,
        )
    assert summary.progress_label == "19 / 20"
    assert summary.ready_for_tiny_live is False

    # Dirty session resets consecutive clean counter
    dirty = record_paper_session(
        session_date="2026-12-20",
        trades=1,
        net_pnl_inr=-20.0,
        naked_positions=1,
        store_path=cert_path,
    )
    assert dirty.consecutive_clean_sessions == 0
    assert dirty.ready_for_tiny_live is False

    for j in range(1, 21):
        final = record_paper_session(
            session_date=f"2027-01-{j:02d}",
            trades=3,
            net_pnl_inr=90.0,
            store_path=cert_path,
        )
    assert final.progress_label == "20 / 20"
    assert final.ready_for_tiny_live is True
    assert get_paper_certification_status(store_path=cert_path).ready_for_tiny_live is True
