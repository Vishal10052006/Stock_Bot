"""Step 4 tests: Multi-Strategy Paper Arena, Restart Recovery & Promotion Engine."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

import pytest

from learning import (
    ArenaPromotionPolicy,
    ManualApprovalRequiredError,
    compute_slot_r_metrics,
    evaluate_arena_promotion,
)
from market.data.historical.nse_calendar import NSETradingCalendar
from paper import MaxChallengersReachedError, PaperArena, PaperArenaConfig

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


def _make_synthetic_trades(
    days: list[date],
    *,
    slot_id: str,
    strategy_id: str,
    trades_per_day: int,
    r_pattern: list[float],
    risk_inr: float = 100.0,
    planned_rr: float = 1.5,
    gap_invalidated: bool = False,
) -> list[dict[str, object]]:
    out: list[dict[str, object]] = []
    idx = 0
    for d in days:
        for t in range(trades_per_day):
            r_val = float(r_pattern[idx % len(r_pattern)])
            pnl = r_val * risk_inr
            entry_dt = datetime(d.year, d.month, d.day, 9, 30, tzinfo=IST) + timedelta(minutes=t * 15)
            exit_dt = entry_dt + timedelta(minutes=10)
            pos_id = f"{slot_id}:SYM{t}:{entry_dt.isoformat()}"
            out.append(
                {
                    "trade_id": f"{pos_id}:FULL",
                    "position_id": pos_id,
                    "slot_id": slot_id,
                    "run_id": "RUN-TEST",
                    "strategy_id": strategy_id,
                    "strategy_version": "v1.0",
                    "cost_version": "nse_navia_2026_03_01",
                    "code_commit": "testsha",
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
                    "planned_rr": planned_rr,
                    "exit_reason": "GAP_MISSED_STOP_INVALIDATED" if gap_invalidated else ("TARGET_PROFIT" if r_val > 0 else "STOP_LOSS"),
                    "gap_invalidated": 1 if gap_invalidated else 0,
                }
            )
            idx += 1
    return out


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


def test_subaccount_caps_sizing_limits_squareoff_and_suspends(tmp_path: Path) -> None:
    arena = PaperArena(tmp_path / "arena.db")
    snap = arena.get_arena_snapshot(now_ist=datetime(2026, 1, 5, 9, 20, tzinfo=IST))
    assert snap["champion"]["display_name"] == "Old Guard"
    assert snap["coin_toss"]["is_benchmark_only"] is True
    assert snap["paper_only"] is True
    assert snap["use_ml"] is False
    assert snap["max_active_challengers"] == 3

    with pytest.raises(ValueError, match="use_ml=True"):
        arena.register_challenger("M1_ORB_WIDE", use_ml=True)
    with pytest.raises(ValueError, match="Coin Toss"):
        arena.register_challenger("COIN_TOSS")

    c1 = arena.register_challenger("M1_ORB_WIDE", slot_id="SLOT-C1")
    c2 = arena.register_challenger("M1_VWAP_MR_RANGE", slot_id="SLOT-C2")
    c3 = arena.register_challenger("M1_GAP_AND_GO", slot_id="SLOT-C3")
    assert c1["display_name"] == "Morning Falcon"
    assert c2["display_name"] == "Anchor Pulse"
    assert c3["display_name"] == "Gap Runner"
    with pytest.raises(MaxChallengersReachedError, match="MAX_ACTIVE_CHALLENGERS_REACHED"):
        arena.register_challenger("M1_PDH_PDL_SWEEP", slot_id="SLOT-C4")

    # 0.5% risk sizing on Rs 20,000 (= Rs 100 risk budget, stop_dist = 10 -> qty = 10)
    t0 = datetime(2026, 1, 5, 9, 30, tzinfo=IST)
    r1 = arena.open_position("SLOT-C1", symbol="RELIANCE", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1015.0)
    assert r1["opened"] is True
    assert r1["quantity"] == 10.0

    # Max 3 open positions enforced per slot independently
    assert arena.open_position("SLOT-C1", symbol="TCS", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1015.0)["opened"] is True
    assert arena.open_position("SLOT-C1", symbol="INFY", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1015.0)["opened"] is True
    r4 = arena.open_position("SLOT-C1", symbol="HDFCBANK", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1015.0)
    assert r4["opened"] is False and r4["reason"] == "MAX_OPEN_POSITIONS"
    # Isolated: SLOT-C2 can still open independently
    assert arena.open_position("SLOT-C2", symbol="HDFCBANK", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1015.0)["opened"] is True

    # Mandatory 15:15 IST square-off closes open positions cleanly
    eod_res = arena.process_bar(symbol="RELIANCE", timestamp=datetime(2026, 1, 5, 15, 15, tzinfo=IST), bar_open=1002.0, bar_high=1003.0, bar_low=1001.0, bar_close=1002.0)
    assert len(eod_res["closed"]) == 1
    assert eod_res["closed"][0]["exit_reason"] == "EOD_1515_SQUAREOFF"
    arena.process_bar(symbol="TCS", timestamp=datetime(2026, 1, 5, 15, 15, tzinfo=IST), bar_open=1002.0, bar_high=1003.0, bar_low=1001.0, bar_close=1002.0)
    arena.process_bar(symbol="INFY", timestamp=datetime(2026, 1, 5, 15, 15, tzinfo=IST), bar_open=1002.0, bar_high=1003.0, bar_low=1001.0, bar_close=1002.0)

    # Max 5 trades/day enforced on SLOT-C1 (3 already opened + closed above; 2 more allowed, 6th blocked)
    for idx, sym in enumerate(("SBIN", "ICICIBANK")):
        ts = datetime(2026, 1, 5, 10, idx * 5, tzinfo=IST)
        res = arena.open_position("SLOT-C1", symbol=sym, direction="LONG", timestamp=ts, requested_price=500.0, stop_price=495.0, target_price=510.0)
        assert res["opened"] is True
        arena.process_bar(symbol=sym, timestamp=ts + timedelta(minutes=5), bar_open=502.0, bar_high=503.0, bar_low=501.0, bar_close=502.0)
    blocked_6th = arena.open_position("SLOT-C1", symbol="AXISBANK", direction="LONG", timestamp=datetime(2026, 1, 5, 10, 30, tzinfo=IST), requested_price=500.0, stop_price=495.0, target_price=510.0)
    assert blocked_6th["opened"] is False and blocked_6th["reason"] == "MAX_TRADES_PER_DAY"

    # (a) Daily loss >= 1.5% (= Rs 300 on Rs 20,000) auto-suspends SLOT-C2 while COIN_TOSS stays ACTIVE
    arena_dl = PaperArena(tmp_path / "arena_dl.db")
    arena_dl.register_challenger("M1_ORB_WIDE", slot_id="SLOT-DL")
    dl_ts = datetime(2026, 1, 6, 9, 30, tzinfo=IST)
    arena_dl.open_position("SLOT-DL", symbol="RELIANCE", direction="LONG", timestamp=dl_ts, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    arena_dl.open_position("SLOT-COIN-TOSS", symbol="RELIANCE", direction="LONG", timestamp=dl_ts, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    # Gap down to 960 -> loss ~ Rs 400 (> 1.5% = Rs 300)
    arena_dl.process_bar(symbol="RELIANCE", timestamp=dl_ts + timedelta(minutes=5), bar_open=960.0, bar_high=961.0, bar_low=959.0, bar_close=960.0)
    snap_dl = arena_dl.get_arena_snapshot()
    assert snap_dl["challengers"][0]["status"] == "SUSPENDED"
    assert snap_dl["challengers"][0]["suspend_reason"] == "SUSPENDED_DAILY_LOSS_1.5PCT"
    assert snap_dl["coin_toss"]["status"] == "ACTIVE"
    blocked_dl = arena_dl.open_position("SLOT-DL", symbol="TCS", direction="LONG", timestamp=dl_ts + timedelta(minutes=10), requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    assert blocked_dl["opened"] is False and blocked_dl["reason"] == "SUSPENDED_DAILY_LOSS_1.5PCT"

    # (b) Drawdown >= 10% across days (single-day trigger overridden higher to isolate DD latch)
    arena_dd = PaperArena(
        tmp_path / "arena_dd.db",
        config=PaperArenaConfig(max_daily_loss_suspend_fraction=0.50, max_drawdown_suspend_fraction=0.10),
    )
    arena_dd.register_challenger("M1_VWAP_MR_RANGE", slot_id="SLOT-DD")
    dd_ts = datetime(2026, 1, 7, 9, 30, tzinfo=IST)
    arena_dd.open_position("SLOT-DD", symbol="RELIANCE", direction="LONG", timestamp=dd_ts, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    # Drop to 780 -> loss ~ Rs 2,200 (11% DD)
    arena_dd.process_bar(symbol="RELIANCE", timestamp=dd_ts + timedelta(minutes=5), bar_open=780.0, bar_high=781.0, bar_low=779.0, bar_close=780.0)
    snap_dd = arena_dd.get_arena_snapshot()
    assert snap_dd["challengers"][0]["status"] == "SUSPENDED"
    assert snap_dd["challengers"][0]["suspend_reason"] == "SUSPENDED_DRAWDOWN_10PCT"

    # (c) Rolling last 50 valid trades < 0 expectancy suspends even when daily loss & DD are tiny
    arena_l50 = PaperArena(
        tmp_path / "arena_l50.db",
        config=PaperArenaConfig(max_daily_loss_suspend_fraction=0.50, max_drawdown_suspend_fraction=0.50, last_n_suspend_trades=50),
    )
    arena_l50.register_challenger("M1_GAP_AND_GO", slot_id="SLOT-L50")
    days50 = _trading_days(date(2026, 1, 5), 49)
    seed_49 = _make_synthetic_trades(days50, slot_id="SLOT-L50", strategy_id="M1_GAP_AND_GO", trades_per_day=1, r_pattern=[-0.05], risk_inr=100.0)
    _insert_trades(tmp_path / "arena_l50.db", seed_49)
    ts50 = datetime(days50[-1].year, days50[-1].month, days50[-1].day, 10, 0, tzinfo=IST) + timedelta(days=3)
    while not NSETradingCalendar().is_trading_day(ts50.date()):
        ts50 += timedelta(days=1)
    arena_l50.open_position("SLOT-L50", symbol="RELIANCE", direction="LONG", timestamp=ts50, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    arena_l50.process_bar(symbol="RELIANCE", timestamp=ts50 + timedelta(minutes=5), bar_open=989.0, bar_high=990.0, bar_low=988.0, bar_close=989.0)
    snap_l50 = arena_l50.get_arena_snapshot()
    assert snap_l50["challengers"][0]["status"] == "SUSPENDED"
    assert snap_l50["challengers"][0]["suspend_reason"] == "SUSPENDED_LAST50_NEGATIVE_EXP"


def test_wal_restart_recovery_backup_and_gap_missed_stop_invalidation(tmp_path: Path) -> None:
    db = tmp_path / "arena_wal.db"
    arena1 = PaperArena(db)
    arena1.register_challenger("M1_ORB_WIDE", slot_id="SLOT-C1")

    t0 = datetime(2026, 1, 5, 9, 30, tzinfo=IST)
    o1 = arena1.open_position("SLOT-C1", symbol="RELIANCE", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    o2 = arena1.open_position("SLOT-C1", symbol="TCS", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    assert o1["opened"] and o2["opened"]

    # Daily SQLite online backup
    bkp = arena1.backup_arena_db(tmp_path / "backups", backup_date="2026-01-05")
    assert bkp.exists()
    with sqlite3.connect(bkp) as bconn:
        assert bconn.execute("SELECT COUNT(*) FROM arena_positions WHERE status = 'OPEN'").fetchone()[0] == 2

    # Restart onto same WAL DB: TCS gapped past stop during outage -> closed & flagged gap_invalidated=True
    arena2 = PaperArena(db)
    rec = arena2.recover_on_restart(
        recovery_bars={
            "TCS": {"open": 975.0, "high": 978.0, "low": 972.0},
            "RELIANCE": {"open": 1005.0, "high": 1008.0, "low": 1002.0},
        },
        timestamp=datetime(2026, 1, 5, 10, 0, tzinfo=IST),
    )
    assert rec["reloaded_open_positions"] == 2
    assert len(rec["invalidated_gap_stops"]) == 1
    assert rec["invalidated_gap_stops"][0]["symbol"] == "TCS"
    assert rec["invalidated_gap_stops"][0]["gap_invalidated"] is True

    # Re-running restart recovery produces zero duplicate trades; re-opening same slot+sym+ts blocked
    rec2 = arena2.recover_on_restart(
        recovery_bars={"TCS": {"open": 970.0, "high": 971.0, "low": 968.0}},
        timestamp=datetime(2026, 1, 5, 10, 5, tzinfo=IST),
    )
    assert rec2["reloaded_open_positions"] == 1
    assert len(rec2["invalidated_gap_stops"]) == 0
    dup = arena2.open_position("SLOT-C1", symbol="RELIANCE", direction="LONG", timestamp=t0, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    assert dup["opened"] is False and dup["reason"] == "DUPLICATE_ENTRY_BLOCKED"

    # Close RELIANCE normally; gap-invalidated TCS must be excluded from clean promotion metrics
    res = arena2.process_bar(symbol="RELIANCE", timestamp=datetime(2026, 1, 5, 10, 10, tzinfo=IST), bar_open=1020.0, bar_high=1022.0, bar_low=1018.0, bar_close=1021.0)
    assert len(res["closed"]) == 1 and res["closed"][0]["gap_invalidated"] is False
    snap = arena2.get_arena_snapshot()
    ch = snap["challengers"][0]
    assert ch["trades_completed"] == 1
    assert ch["gap_invalidated_count"] == 1

    # Also verify in-session feed gap (>10 min) hitting a stop flags gap_invalidated=True
    arena2.open_position("SLOT-C1", symbol="INFY", direction="LONG", timestamp=datetime(2026, 1, 5, 10, 15, tzinfo=IST), requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    arena2.process_bar(symbol="INFY", timestamp=datetime(2026, 1, 5, 10, 15, tzinfo=IST), bar_open=1000.0, bar_high=1001.0, bar_low=999.0, bar_close=1000.0)
    gap_res = arena2.process_bar(symbol="INFY", timestamp=datetime(2026, 1, 5, 10, 35, tzinfo=IST), bar_open=985.0, bar_high=988.0, bar_low=984.0, bar_close=986.0)
    assert gap_res["data_status"] == "STALE"
    assert len(gap_res["closed"]) == 1 and gap_res["closed"][0]["gap_invalidated"] is True


def test_stale_feed_holiday_outside_window_and_mid_session_startup(tmp_path: Path) -> None:
    arena = PaperArena(
        tmp_path / "arena_guards.db",
        startup_ts_ist=datetime(2026, 1, 5, 10, 30, tzinfo=IST),
    )
    arena.register_challenger("M1_ORB_WIDE", slot_id="SLOT-G")

    # Mid-session startup ignores pre-startup signal
    pre = arena.open_position("SLOT-G", symbol="RELIANCE", direction="LONG", timestamp=datetime(2026, 1, 5, 10, 15, tzinfo=IST), requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    assert pre["opened"] is False and pre["reason"] == "MID_SESSION_PRE_STARTUP_SKIP"

    # Official NSE holiday (Christmas 2026-12-25) blocks entries & bars
    hol_ts = datetime(2026, 12, 25, 10, 0, tzinfo=IST)
    hol_open = arena.open_position("SLOT-G", symbol="RELIANCE", direction="LONG", timestamp=hol_ts, requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    assert hol_open["opened"] is False and hol_open["reason"] == "MARKET_CLOSED_BLOCK"
    hol_bar = arena.process_bar(symbol="RELIANCE", timestamp=hol_ts, bar_open=1000.0, bar_high=1001.0, bar_low=999.0, bar_close=1000.0)
    assert hol_bar["market_status"] == "HOLIDAY_CLOSED"

    # Outside 09:15-15:15 IST blocked
    arena_no_start = PaperArena(tmp_path / "arena_win.db")
    arena_no_start.register_challenger("M1_ORB_WIDE", slot_id="SLOT-W")
    assert arena_no_start.open_position("SLOT-W", symbol="RELIANCE", direction="LONG", timestamp=datetime(2026, 1, 5, 9, 10, tzinfo=IST), requested_price=1000.0, stop_price=990.0, target_price=1020.0)["reason"] == "MARKET_CLOSED_BLOCK"
    assert arena_no_start.open_position("SLOT-W", symbol="RELIANCE", direction="LONG", timestamp=datetime(2026, 1, 5, 15, 15, tzinfo=IST), requested_price=1000.0, stop_price=990.0, target_price=1020.0)["reason"] == "MARKET_CLOSED_BLOCK"

    # Stale feed (> 2 consecutive 5m candles = > 10 min) blocks new entry
    ok_bar = arena_no_start.process_bar(symbol="RELIANCE", timestamp=datetime(2026, 1, 5, 9, 30, tzinfo=IST), bar_open=1000.0, bar_high=1001.0, bar_low=999.0, bar_close=1000.0)
    assert ok_bar["data_status"] == "OK"
    stale_entry = arena_no_start.open_position("SLOT-W", symbol="RELIANCE", direction="LONG", timestamp=datetime(2026, 1, 5, 9, 45, tzinfo=IST), requested_price=1000.0, stop_price=990.0, target_price=1020.0)
    assert stale_entry["opened"] is False and stale_entry["reason"] == "DATA_STALE_BLOCK"


def test_promotion_gate_thresholds_benchmark_and_matched_days() -> None:
    days35 = _trading_days(date(2026, 1, 5), 35)
    # 1. Coin Toss unconditionally rejected
    ev_ct = evaluate_arena_promotion([], [], [], challenger_id="COIN_TOSS", is_benchmark_only=True)
    assert ev_ct.status_badge == "REJECTED"
    assert ev_ct.eligible is False
    assert ev_ct.reason == "BENCHMARK_NEVER_PROMOTED"

    # 2. < 20 trades / < 10 days -> NOT_ENOUGH_DATA
    d5 = days35[:5]
    ev_small = evaluate_arena_promotion(
        _make_synthetic_trades(d5, slot_id="CH", strategy_id="Old", trades_per_day=2, r_pattern=[-0.2, 0.2]),
        _make_synthetic_trades(d5, slot_id="C1", strategy_id="M1_ORB_WIDE", trades_per_day=2, r_pattern=[1.0]),
        challenger_id="M1_ORB_WIDE",
    )
    assert ev_small.status_badge == "NOT_ENOUGH_DATA"
    assert ev_small.eligible is False

    # 3. 20 days (4 weeks), 80 trades -> TESTING with read_only_4w_preview=True
    d20 = days35[:20]
    ev_4w = evaluate_arena_promotion(
        _make_synthetic_trades(d20, slot_id="CH", strategy_id="Old", trades_per_day=4, r_pattern=[-0.2, 0.3]),
        _make_synthetic_trades(d20, slot_id="C1", strategy_id="M1_ORB_WIDE", trades_per_day=4, r_pattern=[1.2, -0.5, 1.0, 0.8]),
        challenger_id="M1_ORB_WIDE",
    )
    assert ev_4w.status_badge == "TESTING"
    assert ev_4w.eligible is False
    assert ev_4w.read_only_4w_preview is True
    assert ev_4w.bootstrap_win_prob is not None

    # 4. 30 days (6 weeks), 90 trades (< 100) -> TESTING
    d30 = days35[5:35]
    ev_90 = evaluate_arena_promotion(
        _make_synthetic_trades(d30, slot_id="CH", strategy_id="Old", trades_per_day=3, r_pattern=[-0.2, 0.3, 0.0]),
        _make_synthetic_trades(d30, slot_id="C1", strategy_id="M1_ORB_WIDE", trades_per_day=3, r_pattern=[1.2, -0.4, 1.0]),
        challenger_id="M1_ORB_WIDE",
    )
    assert ev_90.status_badge == "TESTING"
    assert ev_90.eligible is False

    # 5. Superior 6-week / 120-trade challenger passes; extra out-of-overlap & gap_invalidated trades ignored
    champ_trades = (
        _make_synthetic_trades(days35[:5], slot_id="CH", strategy_id="Old", trades_per_day=4, r_pattern=[5.0])  # outside overlap
        + _make_synthetic_trades(d30, slot_id="CH", strategy_id="Old", trades_per_day=4, r_pattern=[-0.8, 0.9, -0.4, 0.3])
    )
    chall_trades = (
        _make_synthetic_trades(d30, slot_id="C1", strategy_id="M1_ORB_WIDE", trades_per_day=4, r_pattern=[1.4, -0.6, 1.2, 0.4])
        + _make_synthetic_trades(d30[:2], slot_id="C1", strategy_id="M1_ORB_WIDE", trades_per_day=1, r_pattern=[-10.0], gap_invalidated=True)
    )
    coin_trades = _make_synthetic_trades(d30, slot_id="CT", strategy_id="COIN_TOSS", trades_per_day=4, r_pattern=[-0.9, 0.7, -0.8, 0.6])

    ev_pass = evaluate_arena_promotion(
        champ_trades,
        chall_trades,
        coin_trades,
        challenger_id="M1_ORB_WIDE",
        policy=ArenaPromotionPolicy(bootstrap_samples=1000, bootstrap_seed=42),
    )
    assert ev_pass.status_badge == "READY_TO_REPLACE"
    assert ev_pass.eligible is True
    assert ev_pass.matched_days == 30
    assert ev_pass.valid_trades == 120
    assert ev_pass.challenger_expectancy_r >= ev_pass.champion_expectancy_r + 0.05
    assert ev_pass.challenger_profit_factor >= 1.15
    assert ev_pass.challenger_max_dd_pct <= ev_pass.champion_max_dd_pct
    assert ev_pass.bootstrap_win_prob is not None and ev_pass.bootstrap_win_prob >= 0.95
    assert compute_slot_r_metrics(chall_trades).gap_invalidated_count == 2


def test_approve_replacement_28d_shadow_rollback_champion_store_and_snapshot(tmp_path: Path) -> None:
    db = tmp_path / "arena_promo.db"
    arena = PaperArena(db)
    arena.register_challenger("M1_ORB_WIDE", slot_id="SLOT-FALCON", strategy_version="v2")

    days30 = _trading_days(date(2026, 1, 5), 30)
    _insert_trades(db, _make_synthetic_trades(days30, slot_id="SLOT-CHAMPION-INIT", strategy_id="BaselineStrategy_v1.0", trades_per_day=4, r_pattern=[-0.8, 0.9, -0.4, 0.3]))
    _insert_trades(db, _make_synthetic_trades(days30, slot_id="SLOT-FALCON", strategy_id="M1_ORB_WIDE", trades_per_day=4, r_pattern=[1.4, -0.6, 1.2, 0.4]))
    _insert_trades(db, _make_synthetic_trades(days30, slot_id="SLOT-COIN-TOSS", strategy_id="COIN_TOSS", trades_per_day=4, r_pattern=[-0.9, 0.7, -0.8, 0.6]))

    now_dt = datetime(2026, 2, 20, 16, 0, tzinfo=IST)
    # Manual approval strictly enforced
    with pytest.raises(ManualApprovalRequiredError):
        arena.approve_replacement("SLOT-FALCON", now_ist=now_dt)
    with pytest.raises(ManualApprovalRequiredError):
        arena.approve_replacement("SLOT-FALCON", approved_by="owner", auto_promote=True, now_ist=now_dt)
    with pytest.raises(ValueError, match="BENCHMARK_NEVER_PROMOTED"):
        arena.approve_replacement("SLOT-COIN-TOSS", approved_by="owner", now_ist=now_dt)

    # Approve replacement -> promotes Challenger, retains old Champion for 28 days, writes ChampionStore
    promo = arena.approve_replacement("SLOT-FALCON", approved_by="owner", now_ist=now_dt)
    assert promo["status"] == "PROMOTED"
    assert promo["new_champion_slot_id"] == "SLOT-FALCON"
    assert promo["shadow_retained_slot_id"] == "SLOT-CHAMPION-INIT"
    expected_ret = (now_dt + timedelta(days=28)).isoformat()
    assert promo["shadow_retention_until"] == expected_ret
    assert arena.champion_store.current() == "M1_ORB_WIDE:v2:SLOT-FALCON"
    assert len(arena.champion_store.history()) == 2

    snap = arena.get_arena_snapshot(now_ist=now_dt)
    for key in ("market_status", "data_status", "champion", "challengers", "coin_toss", "shadow_retained"):
        assert key in snap
    champ_card = snap["champion"]
    for key in (
        "planned_rr",
        "realized_avg_win_r",
        "realized_avg_loss_r",
        "expectancy_r",
        "drawdown_pct",
        "weeks_completed",
        "trades_completed",
        "bootstrap_win_prob",
        "status_badge",
        "reason",
    ):
        assert key in champ_card
    assert champ_card["slot_id"] == "SLOT-FALCON"
    assert snap["shadow_retained"]["slot_id"] == "SLOT-CHAMPION-INIT"
    assert snap["shadow_retained"]["shadow_retention_until"] == expected_ret

    # Rollback requires explicit approval and restores previous Champion cleanly
    with pytest.raises(ManualApprovalRequiredError):
        arena.rollback_champion(now_ist=now_dt + timedelta(days=2))
    rb = arena.rollback_champion(approved_by="owner", reason="Live slippage regression", now_ist=now_dt + timedelta(days=2))
    assert rb["status"] == "ROLLED_BACK"
    assert rb["restored_champion_slot_id"] == "SLOT-CHAMPION-INIT"
    assert arena.champion_store.current() == "BaselineStrategy_v1.0:v1.0:SLOT-CHAMPION-INIT"
    assert len(arena.champion_store.history()) == 3
    snap_after = arena.get_arena_snapshot(now_ist=now_dt + timedelta(days=2))
    assert snap_after["champion"]["slot_id"] == "SLOT-CHAMPION-INIT"
    assert [h["action"] for h in snap_after["champion_history"][:3]] == ["ROLLBACK", "PROMOTE", "INIT"]
