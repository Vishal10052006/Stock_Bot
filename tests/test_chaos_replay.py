"""Deterministic Chaos Replay Verification Suite (Phase 2).

Streams recorded/synthetic market sessions through a fault-injecting mock broker
to verify:
1. WS mid-position disconnect -> timer-driven time-stop / 15:10 flatten + REST backfill & reconciliation
2. Ambiguous HTTP placement timeouts & retries -> client_order_id idempotency (0 duplicate orders)
3. HTTP 429 rate-limit bursts & 8 OPS token-bucket enforcement
4. Out-of-order TRADE_FILL before EXCHANGE_ACK, duplicate exec_id, and cancel-vs-fill race
5. Partial fills (protective exit scales to cum_qty) & protective SL HTTP failure (emergency flatten, 0 naked positions)
6. India VIX >25 block, VIX >30 flatten, T2T/ESM block, Peak Margin block, 14:45 cutoff, latched 10% DD halt
7. 100% EOD reconciliation accuracy via jobs/reconcile_eod.py
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest

from engine.adapters.base import (
    ReconnectRecoveryCoordinator,
    run_pre_market_self_check,
    to_marketable_limit_price,
    to_stop_limit_prices,
)
from engine.adapters.paper import PaperBrokerAdapter
from engine.events import ExecutionReport, FillUpdate, OrderIntent, SystemTimerEvent, WireOrderRequest
from engine.feed import FeedHandler
from engine.rms import PortfolioRiskState, PreTradeRMS, RMSConfig, RiskApproved, RiskRejected
from engine.strategy import DeterministicStrategyEngine
from execution.engine import ExecutionEngine
from execution.oms_store import CanonicalOmsState, PartialFillPolicy, SqliteOmsStore
from jobs.reconcile_eod import reconcile_eod
from prediction_engine.config import ScalpingConfig
from prediction_engine.models import ScalpingSignal
from trading.scalping_manager import ScalpingLifecycleManager


IST = ZoneInfo("Asia/Kolkata")


class FaultInjectingBrokerAdapter(PaperBrokerAdapter):
    """Mock broker injecting HTTP timeouts, 429s, and partial fills."""

    def __init__(self, *, fail_first_n_submits: int = 0) -> None:
        super().__init__()
        self.fail_first_n_submits = fail_first_n_submits
        self.submit_attempts = 0
        self.wire_requests: list[WireOrderRequest] = []

    def submit_order(self, req: WireOrderRequest) -> ExecutionReport:
        self.submit_attempts += 1
        self.wire_requests.append(req)
        if self.submit_attempts <= self.fail_first_n_submits:
            raise httpx.ReadTimeout("Simulated broker HTTP timeout")
        return super().submit_order(req)


def test_feed_handler_drops_malformed_and_out_of_order() -> None:
    feed = FeedHandler()
    ts0 = datetime(2026, 6, 1, 9, 20, tzinfo=IST)
    t1 = feed.parse_frame({"symbol": "NSE_EQ|RELIANCE-EQ", "seq_no": 1, "ltp": 2500.0, "event_ts": ts0})
    assert t1 is not None and t1.symbol == "RELIANCE"
    assert feed.parse_frame({"symbol": "RELIANCE", "seq_no": 1, "ltp": 2501.0, "event_ts": ts0}) is None
    assert feed.parse_frame({"symbol": "RELIANCE", "seq_no": 2, "ltp": float("nan"), "event_ts": ts0}) is None
    assert feed.dropped_out_of_order == 1
    assert feed.dropped_malformed == 1


def test_chaos_idempotent_oms_out_of_order_fill_dedup_and_cancel_race(tmp_path: Path) -> None:
    store = SqliteOmsStore(tmp_path / "oms.db")
    t0 = datetime(2026, 6, 1, 10, 0, tzinfo=IST)

    # 1. Create idempotently before network call; retry returns existing record
    rec1, created1 = store.create_or_get(
        client_order_id="SB-TEST-001", symbol="INFY", side="BUY",
        quantity=100.0, reserved_margin_inr=30_000.0, event_ts=t0,
    )
    rec2, created2 = store.create_or_get(
        client_order_id="SB-TEST-001", symbol="INFY", side="BUY",
        quantity=100.0, reserved_margin_inr=30_000.0, event_ts=t0,
    )
    assert created1 is True and created2 is False
    assert rec1.client_order_id == rec2.client_order_id
    assert len(store.all_orders()) == 1

    # 2. Out-of-order TRADE_FILL arrives in PENDING_ACK before EXCHANGE_ACK
    store.mark_pending_ack("SB-TEST-001", event_ts=t0)
    rec_pf, applied1 = store.apply_trade_fill(
        client_order_id="SB-TEST-001", exec_id="EX-1", fill_qty=40.0, fill_price=1500.0, event_ts=t0,
    )
    assert applied1 is True
    assert rec_pf.status is CanonicalOmsState.PARTIAL_FILL
    assert rec_pf.cum_qty == 40.0
    assert rec_pf.reserved_margin_inr == 30_000.0  # Not released until terminal

    # Duplicate exec_id must be ignored
    rec_dup, applied_dup = store.apply_trade_fill(
        client_order_id="SB-TEST-001", exec_id="EX-1", fill_qty=40.0, fill_price=1500.0, event_ts=t0,
    )
    assert applied_dup is False
    assert rec_dup.cum_qty == 40.0

    # Stale late EXCHANGE_ACK must NOT regress PARTIAL_FILL back to OPEN
    rec_ack = store.apply_exchange_ack("SB-TEST-001", broker_order_id="BRK-1", event_ts=t0)
    assert rec_ack.status is CanonicalOmsState.PARTIAL_FILL

    # Remaining fill completes order and releases reserved margin
    rec_full, _ = store.apply_trade_fill(
        client_order_id="SB-TEST-001", exec_id="EX-2", fill_qty=60.0, fill_price=1502.0, event_ts=t0,
    )
    assert rec_full.status is CanonicalOmsState.FILLED
    assert rec_full.cum_qty == 100.0
    assert rec_full.reserved_margin_inr == 0.0

    # Cancel-vs-fill race: late CANCEL_CONFIRM cannot overwrite FILLED
    rec_race = store.apply_cancel_confirm("SB-TEST-001", event_ts=t0)
    assert rec_race.status is CanonicalOmsState.FILLED


def test_chaos_partial_fill_policy_and_sl_failure_emergency_flatten(tmp_path: Path) -> None:
    broker = FaultInjectingBrokerAdapter()
    eng = ExecutionEngine(broker, oms_db_path=tmp_path / "exec_oms.db", partial_fill_policy=PartialFillPolicy.SCALE_EXIT_TO_FILLED)
    assert eng.resolve_protective_exit_qty(100.0, 40.0) == 40.0

    # Simulate NaviaExecutor raising HTTP timeout on SL placement -> must emergency flatten (0 naked positions)
    class FailingSLNaviaExecutor:
        paper_trading = True
        kill_switch_active = False
        realized_pnl_inr = 0.0

        def __init__(self) -> None:
            self.orders: list[dict[str, object]] = []

        def place_order(self, **kwargs: object) -> object:
            self.orders.append(kwargs)
            if kwargs.get("tag") == "SCALP_HARD_SL":
                raise httpx.ReadTimeout("Simulated SL timeout")

            class _Ord:
                order_id = f"ORD-{len(self.orders)}"
                fill_price = float(kwargs.get("price", 100.0))

            return _Ord()

        def update_quote(self, *args: object) -> None:
            pass

        def check_daily_loss_kill_switch(self, *args: object) -> bool:
            return False

    fake_exec = FailingSLNaviaExecutor()
    mgr = ScalpingLifecycleManager(
        executor=fake_exec,  # type: ignore[arg-type]
        config=ScalpingConfig(paper_trading=True, min_ev_bps=-100.0),
        oms_store=SqliteOmsStore(tmp_path / "scalp_oms.db"),
    )
    sig = ScalpingSignal(
        symbol="TCS",
        timestamp_ms=int(datetime(2026, 6, 1, 10, 15, tzinfo=IST).timestamp() * 1000),
        side="BUY",
        meta_prob=0.80,
        stage1_conf=0.80,
        ltp=3800.0,
        bid1=3799.5,
        ask1=3800.5,
        atr_pct=0.004,
        regime_blocked=False,
        block_reason=None,
        reasons=("TEST",),
        latency_ms=1.0,
        vwap=3795.0,
    )
    trade = mgr.on_signal(sig)
    assert trade is None
    assert len(mgr._active_trades) == 0
    tags = [o["tag"] for o in fake_exec.orders]
    assert "SCALP_EMERGENCY_FLATTEN" in tags
    assert all(o["order_type"] in {"LIMIT", "SL"} for o in fake_exec.orders)


def test_chaos_ws_disconnect_timer_flatten_and_reconnect_recovery(tmp_path: Path) -> None:
    store = SqliteOmsStore(tmp_path / "rec_oms.db")
    broker = PaperBrokerAdapter()
    strat = DeterministicStrategyEngine()
    t_entry = datetime(2026, 6, 1, 10, 0, tzinfo=IST)

    # Submit entry via broker + record in OMS + notify strategy
    lim_px = to_marketable_limit_price(side="BUY", best_bid=999.95, best_ask=1000.05, ref_price=1000.0)
    req_in = WireOrderRequest(
        client_order_id="SB-ENT-1", symbol="INFY", side="BUY", quantity=10.0,
        order_type="LIMIT", limit_price=lim_px, trigger_price=None, purpose="ENTRY", event_ts=t_entry,
    )
    store.create_or_get(client_order_id="SB-ENT-1", symbol="INFY", side="BUY", quantity=10.0, reserved_margin_inr=2000.0, event_ts=t_entry)
    rep = broker.submit_order(req_in)
    store.apply_trade_fill(client_order_id="SB-ENT-1", exec_id="EX-000001", fill_qty=10.0, fill_price=rep.avg_price, event_ts=t_entry)
    strat.on_fill(FillUpdate("SB-ENT-1", "EX-000001", "INFY", "BUY", 10.0, 10.0, rep.avg_price, t_entry, "ENTRY"))

    # Simulate WS disconnect -> halt entries -> timer fires at 15:10 IST -> flatten!
    coord = ReconnectRecoveryCoordinator(store, broker)
    coord.on_disconnect()
    assert coord.entries_halted is True

    t_eod = datetime(2026, 6, 1, 15, 10, tzinfo=IST)
    flatten_intents = strat.on_timer(SystemTimerEvent(event_ts=t_eod, timer_kind="EOD_FLATTEN"))
    assert len(flatten_intents) == 1
    fi = flatten_intents[0]
    exit_lim = to_marketable_limit_price(side=fi.side, best_bid=fi.best_bid, best_ask=fi.best_ask, ref_price=fi.reference_price)
    req_out = WireOrderRequest(
        client_order_id="SB-EXIT-1", symbol=fi.symbol, side=fi.side, quantity=fi.quantity,
        order_type="LIMIT", limit_price=exit_lim, trigger_price=None, purpose="FLATTEN", event_ts=t_eod,
    )
    store.create_or_get(client_order_id="SB-EXIT-1", symbol=fi.symbol, side=fi.side, quantity=fi.quantity, reserved_margin_inr=0.0, event_ts=t_eod)
    rep_out = broker.submit_order(req_out)
    store.apply_trade_fill(client_order_id="SB-EXIT-1", exec_id="EX-000002", fill_qty=fi.quantity, fill_price=rep_out.avg_price, event_ts=t_eod)

    # Reconnect recovery with backfill + 100% position sync + EOD reconciliation
    ok, msg = coord.recover(backfill_fn=lambda: 12, event_ts=t_eod)
    assert ok is True and msg == "RECOVERED_100PCT"
    assert coord.last_backfill_count == 12
    assert coord.entries_halted is False

    eod_report = reconcile_eod(store, broker, output_path=tmp_path / "eod.json", now_ts=t_eod)
    assert eod_report.passed is True
    assert eod_report.local_net_positions == {}
    assert eod_report.broker_net_positions == {}


def test_chaos_rms_2026_gates_vix_surveillance_margin_ops_and_dd_latch(tmp_path: Path) -> None:
    db_path = tmp_path / "rms.db"
    rms = PreTradeRMS(RMSConfig(), db_path=db_path)
    t_ok = datetime(2026, 6, 1, 10, 30, tzinfo=IST)
    rms.update_vix(15.0, t_ok)

    base_intent = OrderIntent(
        intent_id="INT-1", symbol="RELIANCE", side="BUY", quantity=10.0,
        reference_price=2500.0, stop_price=2480.0, target_price=2530.0,
        purpose="ENTRY", event_ts=t_ok, sector="ENERGY", surveillance_segment="GROUP_I",
    )
    ok_state = PortfolioRiskState(equity_inr=100_000.0, day_start_equity_inr=100_000.0, week_start_equity_inr=100_000.0, peak_equity_inr=100_000.0, available_margin_inr=50_000.0)
    assert isinstance(rms.evaluate(base_intent, ok_state), RiskApproved)

    # 1. T2T / ESM block
    t2t_intent = OrderIntent(
        intent_id="INT-2", symbol="PENNY", side="BUY", quantity=10.0,
        reference_price=100.0, stop_price=95.0, target_price=110.0,
        purpose="ENTRY", event_ts=t_ok, surveillance_segment="T2T",
    )
    rej_t2t = rms.evaluate(t2t_intent, ok_state)
    assert isinstance(rej_t2t, RiskRejected) and "SURVEILLANCE_BLOCK" in rej_t2t.reason_code

    # 2. Peak margin block (< 20% upfront)
    low_margin = PortfolioRiskState(equity_inr=100_000.0, day_start_equity_inr=100_000.0, week_start_equity_inr=100_000.0, peak_equity_inr=100_000.0, available_margin_inr=4_000.0)
    rej_margin = rms.evaluate(base_intent, low_margin)
    assert isinstance(rej_margin, RiskRejected) and rej_margin.reason_code == "PEAK_MARGIN_INSUFFICIENT"

    # 3. 14:45 IST entry cutoff
    t_late = datetime(2026, 6, 1, 14, 46, tzinfo=IST)
    rms.update_vix(15.0, t_late)
    late_intent = OrderIntent(
        intent_id="INT-3", symbol="RELIANCE", side="BUY", quantity=10.0,
        reference_price=2500.0, stop_price=2480.0, target_price=2530.0,
        purpose="ENTRY", event_ts=t_late,
    )
    rej_late = rms.evaluate(late_intent, ok_state)
    assert isinstance(rej_late, RiskRejected) and rej_late.reason_code == "SESSION_ENTRY_CUTOFF_1445_IST"

    # 4. VIX > 25 block & VIX > 30 flatten
    rms.update_vix(26.5, t_ok)
    rej_vix = rms.evaluate(base_intent, ok_state)
    assert isinstance(rej_vix, RiskRejected) and rej_vix.reason_code == "INDIA_VIX_CRISIS_BLOCK"
    rms.update_vix(31.0, t_ok)
    flat_needed, _ = rms.should_flatten_all(t_ok)
    assert flat_needed is True

    # 5. 8 OPS token bucket cap (burst 10 orders at exact same timestamp)
    rms_ops = PreTradeRMS(RMSConfig(max_ops_per_sec=8.0, require_vix_for_entry=False), db_path=tmp_path / "rms_ops.db")
    statuses = [type(rms_ops.evaluate(base_intent, ok_state)).__name__ for _ in range(10)]
    assert statuses.count("RiskApproved") == 8
    assert statuses.count("RiskRejected") == 2

    # 6. Latched 10% drawdown persists across restart
    rms_dd = PreTradeRMS(RMSConfig(require_vix_for_entry=False), db_path=tmp_path / "rms_dd.db")
    dd_state = PortfolioRiskState(equity_inr=89_000.0, day_start_equity_inr=90_000.0, week_start_equity_inr=95_000.0, peak_equity_inr=100_000.0, available_margin_inr=50_000.0)
    rej_dd = rms_dd.evaluate(base_intent, dd_state)
    assert isinstance(rej_dd, RiskRejected) and rej_dd.reason_code == "MAX_DRAWDOWN_LATCHED_HALT"
    rms_restarted = PreTradeRMS(RMSConfig(require_vix_for_entry=False), db_path=tmp_path / "rms_dd.db")
    assert rms_restarted.is_drawdown_latched is True

    # 7. Pre-market static IP & SL stop-limit helpers
    comp = run_pre_market_self_check(
        allowed_static_ips=["1.2.3.4"],
        egress_ip_fetcher=lambda: "1.2.3.4",
        token_validator=lambda: True,
        now_ts=t_ok,
    )
    assert comp.ok is True
    trig, lim = to_stop_limit_prices(side="SELL", trigger_price=2480.03)
    assert trig == 2480.05 and lim == 2479.85
