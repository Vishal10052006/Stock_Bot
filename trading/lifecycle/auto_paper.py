"""Automatic Paper Trade Execution, SL/Target Monitoring & Intraday Square-Off."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from trading.lifecycle.service import TradeLifecycleService

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")


def is_setup_auto_paper_eligible(setup: Mapping[str, Any]) -> bool:
    """Return True when a setup is confirmed and eligible for automatic paper execution."""
    if not isinstance(setup, Mapping):
        return False
    if setup.get("telegram_approved") is False:
        return False
    direction = str(setup.get("direction") or setup.get("signal") or "").upper().strip()
    if direction not in ("LONG", "SHORT", "BUY", "SELL"):
        return False

    status = str(setup.get("setup_status") or setup.get("status") or "").upper()
    if any(tok in status for tok in ("BLOCKED", "REJECT", "NO_TRADE", "WAIT")):
        return False
    if not (
        "CONFIRMED" in status
        or "APPROVED" in status
        or "ELIGIBLE" in status
        or status == "VALID_SETUP"
    ):
        return False

    try:
        entry = float(setup.get("entry") or setup.get("entry_price") or 0.0)
        sl = float(setup.get("stop_loss") or 0.0)
        t1 = float(setup.get("target_1") or 0.0)
    except (TypeError, ValueError):
        return False

    return entry > 0 and sl > 0 and t1 > 0


def _extract_live_prices(market_dict: Mapping[str, Any]) -> dict[str, float]:
    prices: dict[str, float] = {}
    main_sym = str(market_dict.get("symbol") or "").upper().strip()
    if main_sym and market_dict.get("price") is not None:
        try:
            px = float(market_dict["price"])
            if px > 0:
                prices[main_sym] = px
        except (TypeError, ValueError):
            pass

    setups = market_dict.get("multi_trade_setups")
    if isinstance(setups, Mapping):
        for sym, st in setups.items():
            if not isinstance(st, Mapping):
                continue
            raw_px = st.get("price") or st.get("last_price")
            if raw_px is not None:
                try:
                    px = float(raw_px)
                    if px > 0:
                        prices[str(sym).upper().strip()] = px
                except (TypeError, ValueError):
                    pass
    return prices


def process_auto_paper_lifecycle(
    market_dict: Mapping[str, Any],
    lifecycle_service: TradeLifecycleService,
    *,
    auto_execute: bool | None = None,
    now_ist: datetime | None = None,
    square_off_hhmm: tuple[int, int] = (15, 15),
    fixed_quantity: int | None = None,
) -> dict[str, Any]:
    """Evaluate SL/Target exits, intraday square-off, and auto-paper entry (10 units) for confirmed setups."""
    if auto_execute is None:
        auto_execute = os.environ.get("STOCK_BOT_AUTO_PAPER_EXECUTE", "true").lower() not in (
            "0",
            "false",
            "no",
            "off",
        )
    if fixed_quantity is None:
        try:
            fixed_quantity = max(1, int(os.environ.get("STOCK_BOT_AUTO_PAPER_QTY", "10")))
        except ValueError:
            fixed_quantity = 10

    current_ist = now_ist or datetime.now(IST)
    now_iso = current_ist.astimezone(timezone.utc).isoformat()
    session_state = str(market_dict.get("session_state") or "UNKNOWN").upper().strip()
    live_prices = _extract_live_prices(market_dict)

    evaluated_count = 0
    squared_off_ids: list[str] = []
    auto_entered_ids: list[str] = []

    # 1. Evaluate SL / Target hits for all active paper trades
    for trade in lifecycle_service.get_active_trades():
        px = live_prices.get(trade.symbol)
        if px and px > 0:
            try:
                lifecycle_service.update_price_and_evaluate(trade.symbol, px, timestamp=now_iso)
                evaluated_count += 1
            except Exception as exc:
                logger.debug("Auto-paper price evaluation failed for %s: %s", trade.symbol, exc)

    # 2. Intraday square-off at >= 15:15 IST or when market session is CLOSED
    is_square_off_window = (
        session_state == "CLOSED"
        or (current_ist.hour, current_ist.minute) >= square_off_hhmm
    )
    if is_square_off_window:
        for trade in lifecycle_service.get_active_trades():
            px = live_prices.get(trade.symbol) or trade.actual_entry_price or trade.recommended_entry_price
            if px and px > 0:
                try:
                    lifecycle_service.manual_exit(
                        trade.trade_id,
                        float(px),
                        timestamp=now_iso,
                        reason="INTRADAY_SQUARE_OFF",
                    )
                    squared_off_ids.append(trade.trade_id)
                except Exception as exc:
                    logger.debug("Auto-square-off failed for %s: %s", trade.trade_id, exc)
        return {
            "evaluated": evaluated_count,
            "squared_off": squared_off_ids,
            "auto_entered": auto_entered_ids,
            "session_state": session_state,
        }

    # 3. Auto-execute paper trades when session is OPEN (>= 09:30 IST) and setup is ACCEPT-eligible
    is_open_session = session_state in ("OPEN", "LIVE_MARKET_OPEN", "LIVE", "ENTRY_WINDOW")
    past_open_settle = (current_ist.hour, current_ist.minute) >= (9, 30)
    if auto_execute and is_open_session and past_open_settle:
        active_trades = lifecycle_service.get_active_trades()
        active_symbols = {t.symbol for t in active_trades}
        active_decision_ids = {t.original_decision_id for t in active_trades if t.original_decision_id}

        setups = market_dict.get("multi_trade_setups")
        if isinstance(setups, Mapping):
            for sym, setup in setups.items():
                sym_u = str(sym).upper().strip()
                if sym_u in active_symbols:
                    continue
                if not is_setup_auto_paper_eligible(setup):
                    continue
                dec_id = str(setup.get("decision_id") or "")
                if dec_id and dec_id in active_decision_ids:
                    continue

                entry_px = float(setup.get("entry") or setup.get("entry_price") or 0.0)
                sl_px = float(setup.get("stop_loss") or 0.0)
                t1_px = float(setup.get("target_1") or 0.0)
                t2_px = float(setup.get("target_2") or t1_px)
                qty = int(fixed_quantity)

                raw_dir = str(setup.get("direction") or setup.get("signal") or "LONG").upper()
                norm_dir = "SHORT" if raw_dir in ("SHORT", "SELL") else "LONG"
                setup_payload = dict(setup)
                setup_payload["symbol"] = sym_u
                setup_payload["direction"] = norm_dir
                setup_payload["entry_price"] = entry_px

                try:
                    rec = lifecycle_service.accept_trade(
                        setup_payload,
                        {
                            "actual_entry_price": entry_px,
                            "quantity": qty,
                            "stop_loss": sl_px,
                            "target_1": t1_px,
                            "target_2": t2_px,
                            "is_broker_executed": False,
                            "broker_name": "PaperAuto",
                            "user_notes": "Auto-executed paper trade from confirmed setup",
                            "executed_at": now_iso,
                        },
                    )
                    active_symbols.add(sym_u)
                    auto_entered_ids.append(rec.trade_id)
                except Exception as exc:
                    logger.debug("Auto-paper entry skipped for %s: %s", sym_u, exc)

    return {
        "evaluated": evaluated_count,
        "squared_off": squared_off_ids,
        "auto_entered": auto_entered_ids,
        "session_state": session_state,
    }
