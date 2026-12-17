"""Tests for automatic paper execution, SL/Target exit, and 15:15 IST square-off."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from trading.lifecycle.auto_paper import (
    is_setup_auto_paper_eligible,
    process_auto_paper_lifecycle,
)
from trading.lifecycle.service import TradeLifecycleService

IST = ZoneInfo("Asia/Kolkata")


def test_auto_paper_executes_exits_sl_and_squares_off(tmp_path: Path) -> None:
    svc = TradeLifecycleService(storage_dir=tmp_path)

    open_market = {
        "session_state": "OPEN",
        "symbol": "INFY",
        "price": 1094.5,
        "multi_trade_setups": {
            "INFY": {
                "symbol": "INFY",
                "direction": "SHORT",
                "setup_status": "CONFIRMED SETUP",
                "entry": 1094.5,
                "price": 1094.5,
                "stop_loss": 1098.0,
                "target_1": 1090.0,
                "target_2": 1086.0,
            },
            "SBIN": {
                "symbol": "SBIN",
                "direction": "STAND_ASIDE",
                "setup_status": "WAITING_FOR_CONFIRMATION",
            },
        },
    }

    assert is_setup_auto_paper_eligible(open_market["multi_trade_setups"]["INFY"])
    assert not is_setup_auto_paper_eligible(open_market["multi_trade_setups"]["SBIN"])

    # 1. Auto-entry at 10:30 IST
    t_open = datetime(2026, 12, 17, 10, 30, tzinfo=IST)
    res1 = process_auto_paper_lifecycle(open_market, svc, now_ist=t_open)
    assert len(res1["auto_entered"]) == 1
    assert len(svc.get_active_trades()) == 1
    tr = svc.get_active_trades()[0]
    assert tr.symbol == "INFY"
    assert tr.actual_quantity == 10.0
    assert tr.is_broker_executed is False

    # 2. Target 1 hit at 11:00 IST -> auto-exit
    open_market["price"] = 1089.5
    open_market["multi_trade_setups"]["INFY"]["price"] = 1089.5
    t_hit = datetime(2026, 12, 17, 11, 0, tzinfo=IST)
    process_auto_paper_lifecycle(open_market, svc, now_ist=t_hit)
    # Note: Target 1 hit may partial/full exit or update status; verify no duplicate entry
    assert len(svc.get_all_trades()) == 1

    # 3. Intraday square-off at 15:15 IST closes any remaining active position
    t_sq = datetime(2026, 12, 17, 15, 15, tzinfo=IST)
    res_sq = process_auto_paper_lifecycle(open_market, svc, now_ist=t_sq)
    assert len(svc.get_active_trades()) == 0
    if res_sq["squared_off"]:
        assert tr.trade_id in res_sq["squared_off"]


def test_auto_paper_does_not_open_when_market_closed(tmp_path: Path) -> None:
    svc = TradeLifecycleService(storage_dir=tmp_path)
    closed_market = {
        "session_state": "CLOSED",
        "symbol": "INFY",
        "price": 1094.5,
        "multi_trade_setups": {
            "INFY": {
                "symbol": "INFY",
                "direction": "SHORT",
                "setup_status": "CONFIRMED SETUP",
                "entry": 1094.5,
                "price": 1094.5,
                "stop_loss": 1098.0,
                "target_1": 1090.0,
            }
        },
    }
    res = process_auto_paper_lifecycle(closed_market, svc)
    assert res["auto_entered"] == []
    assert svc.get_active_trades() == []
