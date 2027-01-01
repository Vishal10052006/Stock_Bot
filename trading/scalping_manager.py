"""Full-Auto Intraday Momentum Scalping Lifecycle Manager & Manual Override Engine.

Manages:
- Entry -> Hard SL + Auto-Target -> Exit (canceling opposite leg on fill)
- 15-minute Time-Stop and 15:15 IST Hard Square-Off
- Manual Overrides from Maahi Dashboard: HOLD (Runner Mode), EXIT NOW, KILL SWITCH
- Net-of-cost P&L, Session Audit Metrics, and Telegram notifications
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
import json
import os
import threading
import time
from typing import Any, Callable
import urllib.request
import uuid
from zoneinfo import ZoneInfo

import httpx
from engine.adapters.base import to_marketable_limit_price, to_stop_limit_prices
from engine.rms import PortfolioRiskState, PreTradeRMS, RMSConfig
from engine.watchdog import ExecutionRiskWatchdog
from execution.adapters.paper import PaperAdapterConfig, PaperBrokerAdapter
from execution.engine import ComplianceViolationError, ExecutionEngine
from execution.oms_store import SqliteOmsStore
from execution.navia_executor import (
    NaviaExecutionError,
    NaviaExecutor,
    NaviaKillSwitchActiveError,
    NaviaRateLimitError,
)
from prediction_engine.config import ScalpingConfig, get_scalping_config
from prediction_engine.features import is_blocked_ist_window
from prediction_engine.models import ScalpingSignal

IST = ZoneInfo("Asia/Kolkata")


def _send_telegram_async(text: str) -> None:
    """Fire-and-forget Telegram alert using existing .env configuration."""
    enabled = os.environ.get("STOCK_BOT_TELEGRAM_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not (enabled and token and chat_id):
        return

    def _post() -> None:
        try:
            url = f"https://api.telegram.org/bot{token}/sendMessage"
            payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
            req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=4.0):
                pass
        except Exception:
            pass

    threading.Thread(target=_post, name="scalping-telegram", daemon=True).start()


@dataclass
class ActiveScalpTrade:
    trade_id: str
    symbol: str
    side: str                  # "BUY" or "SHORT"
    qty: int
    entry_price: float
    live_ltp: float
    hard_sl: float
    target_price: float | None
    confidence: float
    entry_ts_ms: int
    time_stop_ts_ms: int
    atr_pct: float
    reasons: tuple[str, ...]
    sl_order_id: str
    target_order_id: str | None
    runner_mode: bool = False
    breakeven_armed: bool = False
    peak_price: float = 0.0
    last_sl_mod_price: float = 0.0
    sl_mod_count: int = 0

    def unrealized_pnl_net(self, cost_pct: float) -> float:
        gross = (
            (self.live_ltp - self.entry_price) * self.qty
            if self.side == "BUY"
            else (self.entry_price - self.live_ltp) * self.qty
        )
        costs = (self.entry_price + self.live_ltp) * 0.5 * self.qty * cost_pct
        return gross - costs

    def to_dict(self, now_ms: int, cost_pct: float) -> dict[str, Any]:
        rem_sec = max(0, int((self.time_stop_ts_ms - now_ms) / 1000))
        return {
            "trade_id": self.trade_id,
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "entry_price": round(self.entry_price, 2),
            "live_ltp": round(self.live_ltp, 2),
            "unrealized_pnl_net": round(self.unrealized_pnl_net(cost_pct), 2),
            "hard_sl": round(self.hard_sl, 2),
            "target_price": round(self.target_price, 2) if self.target_price is not None else None,
            "confidence_pct": round(self.confidence * 100.0, 1),
            "time_remaining_sec": rem_sec,
            "runner_mode": self.runner_mode,
            "breakeven_armed": self.breakeven_armed,
            "sl_mod_count": self.sl_mod_count,
            "reasons": list(self.reasons),
            "entry_ts_ms": self.entry_ts_ms,
        }


@dataclass(frozen=True, slots=True)
class ClosedScalpTrade:
    trade_id: str
    symbol: str
    side: str
    qty: int
    entry_price: float
    exit_price: float
    net_pnl_inr: float
    net_return_pct: float
    exit_reason: str
    confidence_pct: float
    reasons: tuple[str, ...]
    entry_ts_ms: int
    exit_ts_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "trade_id": self.trade_id,
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "entry_price": round(self.entry_price, 2),
            "exit_price": round(self.exit_price, 2),
            "net_pnl_inr": round(self.net_pnl_inr, 2),
            "net_return_pct": round(self.net_return_pct * 100.0, 3),
            "exit_reason": self.exit_reason,
            "confidence_pct": round(self.confidence_pct, 1),
            "reasons": list(self.reasons),
            "entry_ts_ms": self.entry_ts_ms,
            "exit_ts_ms": self.exit_ts_ms,
        }


class ScalpingLifecycleManager:
    """Orchestrates full-auto scalping trades and Maahi Dashboard manual overrides."""

    def __init__(
        self,
        executor: NaviaExecutor | None = None,
        config: ScalpingConfig | None = None,
        *,
        notifier: Callable[[str], None] | None = None,
        oms_store: SqliteOmsStore | None = None,
        rms: PreTradeRMS | None = None,
        execution_engine: ExecutionEngine | None = None,
        watchdog: ExecutionRiskWatchdog | None = None,
    ) -> None:
        self.config = config or get_scalping_config()
        self.oms_store = oms_store or SqliteOmsStore(self.config.state_dir / "scalping_oms.db")
        self.executor = executor or NaviaExecutor(config=self.config, rms=rms)
        if rms is not None:
            self.rms = rms
            self.executor.rms = rms
        elif hasattr(self.executor, "rms") and self.executor.rms is not None:
            self.rms = self.executor.rms
        else:
            self.rms = PreTradeRMS(
                RMSConfig.live_nse_equity(
                    max_ops_per_sec=float(self.config.max_orders_per_sec),
                    max_daily_loss_fraction=float(self.config.daily_loss_kill_pct),
                    max_mods_per_order=int(self.config.max_modifications_per_order),
                    no_plain_market_orders=bool(getattr(self.config, "forbid_plain_market_orders", True)),
                    require_lob_depth=False,
                ),
                db_path=self.config.state_dir / "scalping_rms_state.db",
            )
            self.executor.rms = self.rms
        self.execution_engine: ExecutionEngine = execution_engine or ExecutionEngine(
            PaperBrokerAdapter(
                config=PaperAdapterConfig(
                    entry_order_style=(
                        "PASSIVE_LIMIT_MICROPRICE"
                        if self.config.entry_order_style == "PASSIVE_LIMIT_MICROPRICE"
                        else "TAKER_MARKET"
                    )
                )
            ),
            oms_store=self.oms_store,
            forbid_plain_market_orders=bool(getattr(self.config, "forbid_plain_market_orders", True)),
        )
        self._notify = notifier or _send_telegram_async
        self._lock = threading.RLock()
        self._active_trades: dict[str, ActiveScalpTrade] = {}
        self._closed_trades: list[ClosedScalpTrade] = []
        self._last_tick_ms: int = int(time.time() * 1000)
        self._daily_trade_date: str | None = None
        self._daily_trade_count: int = 0
        self._symbol_last_trade_ms: dict[str, int] = {}
        self._nifty_ltp: float = 0.0
        self._nifty_vwap: float = 0.0
        self.watchdog: ExecutionRiskWatchdog = watchdog or ExecutionRiskWatchdog(
            manager=self,
            executor=self.executor,
            rms=self.rms,
            on_alert=self._notify,
        )

    @property
    def active_trades(self) -> dict[str, ActiveScalpTrade]:
        return self._active_trades

    def start_watchdog(self) -> None:
        self.watchdog.start()

    def stop_watchdog(self) -> None:
        self.watchdog.stop()

    def _compute_qty(self, price: float, sl_pct: float, *, meta_prob: float | None = None) -> int:
        if price <= 0 or sl_pct <= 0:
            return 0
        if meta_prob is not None:
            from trading.risk.position_sizing import calculate_confidence_scaled_position_size

            res = calculate_confidence_scaled_position_size(
                available_equity=self.config.capital_inr,
                risk_per_trade=self.config.risk_per_trade_pct,
                stop_distance=price * sl_pct,
                meta_prob=meta_prob,
                breakeven_prob=0.50,
                kelly_fraction=0.50,
            )
            qty = int(res.quantity)
            if qty <= 0 and self.config.capital_inr >= 50_000:
                qty = 1
        else:
            qty = self.rms.compute_fixed_fraction_qty(
                equity_inr=self.config.capital_inr,
                entry_price=price,
                stop_price=price * (1.0 - sl_pct),
                risk_fraction=self.config.risk_per_trade_pct,
            )
        max_notional_qty = int((self.config.capital_inr * 0.5) / price)
        if self.config.capital_inr < 50_000:
            # At Rs 20k micro-capital, allow exact 1-share granularity if margin supports it, 0 if blocked
            margin_ok = price * self.rms.config.peak_margin_fraction <= self.config.capital_inr
            if not margin_ok or qty <= 0:
                return 0
            return min(qty, max(1, max_notional_qty))
        return max(1, min(qty, max(1, max_notional_qty)))

    def update_nifty_state(self, ltp: float, vwap: float) -> None:
        with self._lock:
            if ltp > 0:
                self._nifty_ltp = float(ltp)
            if vwap > 0:
                self._nifty_vwap = float(vwap)

    def get_cooldown_map(self, now_ms: int | None = None) -> dict[str, int]:
        ts_now = now_ms if now_ms is not None else self._last_tick_ms
        cooldown_ms = self.config.per_symbol_cooldown_minutes * 60_000
        with self._lock:
            out: dict[str, int] = {}
            for sym, last_ms in self._symbol_last_trade_ms.items():
                rem = cooldown_ms - (ts_now - last_ms)
                if rem > 0:
                    out[sym] = int(rem // 1000)
            return out

    def on_signal(self, signal: ScalpingSignal) -> ActiveScalpTrade | None:
        """Process a ScalpingSignal; open a full-auto trade if eligible."""
        self.executor.update_quote(signal.symbol, signal.ltp, signal.bid1, signal.ask1)
        self._last_tick_ms = max(self._last_tick_ms, signal.timestamp_ms)

        if signal.side not in ("BUY", "SHORT") or signal.regime_blocked:
            return None
        blocked_win, _ = is_blocked_ist_window(signal.timestamp_ms)
        if blocked_win:
            return None
        if signal.meta_prob < self.config.meta_prob_threshold:
            return None

        dt_ist = datetime.fromtimestamp(signal.timestamp_ms / 1000.0, tz=IST)
        if (dt_ist.hour, dt_ist.minute) >= (self.config.square_off_hour_ist, self.config.square_off_minute_ist):
            return None

        with self._lock:
            # Nifty 50 & Stock Intraday VWAP Alignment Filter (no counter-trend scalps)
            if signal.vwap > 0:
                if signal.side == "BUY" and signal.ltp <= signal.vwap:
                    return None
                if signal.side == "SHORT" and signal.ltp >= signal.vwap:
                    return None
            if self._nifty_ltp > 0 and self._nifty_vwap > 0:
                if signal.side == "BUY" and self._nifty_ltp <= self._nifty_vwap:
                    return None
                if signal.side == "SHORT" and self._nifty_ltp >= self._nifty_vwap:
                    return None
            trade_date = dt_ist.strftime("%Y-%m-%d")
            if self._daily_trade_date != trade_date:
                self._daily_trade_date = trade_date
                self._daily_trade_count = 0
                self._symbol_last_trade_ms.clear()

            if self.executor.kill_switch_active:
                return None
            loss_streak = self.rms.get_loss_streak_status(dt_ist)
            if loss_streak.get("halted") or loss_streak.get("cooldown_active"):
                return None
            should_flat, _ = self.rms.should_flatten_all(dt_ist)
            if should_flat:
                return None
            if signal.bid1 > 0 and signal.ask1 > 0 and signal.ask1 < signal.bid1:
                return None
            if self._daily_trade_count >= self.config.max_trades_per_day:
                return None
            last_sym_ms = self._symbol_last_trade_ms.get(signal.symbol)
            cooldown_ms = self.config.per_symbol_cooldown_minutes * 60_000
            if last_sym_ms is not None and (signal.timestamp_ms - last_sym_ms) < cooldown_ms:
                return None
            if len(self._active_trades) >= self.config.max_open_positions:
                return None
            if any(t.symbol == signal.symbol for t in self._active_trades.values()):
                return None

            sl_pct, tp_pct = self.config.compute_atr_barriers(signal.atr_pct)
            spread_pct = (
                ((signal.ask1 - signal.bid1) / signal.ltp)
                if (signal.bid1 > 0 and signal.ask1 > signal.bid1 and signal.ltp > 0)
                else 0.0
            )
            spread_bps = spread_pct * 10_000.0
            spread_cap = float(getattr(self.config, "spread_bps_cap", self.rms.config.max_spread_bps))
            if spread_bps > spread_cap:
                return None
            rt_cost_bps = self.config.estimate_round_trip_cost_bps(spread_pct)
            ev_net_bps = self.config.compute_net_ev_bps(
                signal.meta_prob, sl_pct * 10000.0, tp_pct * 10000.0, rt_cost_bps
            )
            if ev_net_bps < self.config.min_ev_bps:
                return None

            entry_side = "BUY" if signal.side == "BUY" else "SELL"
            exit_side = "SELL" if signal.side == "BUY" else "BUY"
            ref_price = signal.ask1 if signal.side == "BUY" else signal.bid1
            qty = self._compute_qty(ref_price, sl_pct, meta_prob=signal.meta_prob)
            if qty <= 0:
                return None

            entry_limit_px = to_marketable_limit_price(
                side=entry_side,
                best_bid=signal.bid1,
                best_ask=signal.ask1,
                ref_price=ref_price,
            )
            entry_client_id = f"SCALP-{signal.symbol}-{signal.timestamp_ms}"
            self.oms_store.create_or_get(
                client_order_id=entry_client_id,
                symbol=signal.symbol,
                side=entry_side,
                quantity=float(qty),
                reserved_margin_inr=float(qty) * entry_limit_px * 0.20,
                event_ts=dt_ist,
            )
            try:
                entry_ord = self.executor.place_order(
                    symbol=signal.symbol,
                    side=entry_side,
                    qty=qty,
                    order_type="LIMIT",
                    price=entry_limit_px,
                    tag=f"MKTLIM_{entry_client_id}",
                    ts_ms=signal.timestamp_ms,
                )
                self.oms_store.apply_exchange_ack(
                    entry_client_id,
                    broker_order_id=entry_ord.order_id,
                    event_ts=dt_ist,
                )
            except (
                NaviaKillSwitchActiveError,
                NaviaRateLimitError,
                NaviaExecutionError,
                ComplianceViolationError,
                httpx.TimeoutException,
                httpx.HTTPError,
                RuntimeError,
            ):
                self.oms_store.apply_reject(entry_client_id, event_ts=dt_ist)
                return None

            fill_p = entry_ord.fill_price if entry_ord.fill_price > 0 else ref_price
            if signal.side == "BUY":
                hard_sl = fill_p * (1.0 - sl_pct)
                target_p = fill_p * (1.0 + tp_pct)
            else:
                hard_sl = fill_p * (1.0 + sl_pct)
                target_p = fill_p * (1.0 - tp_pct)

            sl_trig, sl_lim = to_stop_limit_prices(side=exit_side, trigger_price=hard_sl)
            try:
                sl_ord = self.executor.place_order(
                    symbol=signal.symbol,
                    side=exit_side,
                    qty=qty,
                    order_type="SL",
                    price=sl_lim,
                    trigger_price=sl_trig,
                    tag="SCALP_HARD_SL",
                    ts_ms=signal.timestamp_ms,
                    is_exit=True,
                )
            except (
                NaviaKillSwitchActiveError,
                NaviaRateLimitError,
                NaviaExecutionError,
                ComplianceViolationError,
                httpx.TimeoutException,
                httpx.HTTPError,
                RuntimeError,
            ) as exc:
                # Emergency marketable-limit flatten so zero naked positions survive
                emerg_px = to_marketable_limit_price(
                    side=exit_side,
                    best_bid=signal.bid1,
                    best_ask=signal.ask1,
                    ref_price=fill_p,
                )
                try:
                    self.executor.place_order(
                        symbol=signal.symbol,
                        side=exit_side,
                        qty=qty,
                        order_type="LIMIT",
                        price=emerg_px,
                        tag="SCALP_EMERGENCY_FLATTEN",
                        ts_ms=signal.timestamp_ms,
                        is_exit=True,
                    )
                except Exception:
                    pass
                self._notify(f"[CRITICAL] Hard SL failed for {signal.symbol}: {exc}; emergency flatten triggered")
                return None

            try:
                tgt_ord = self.executor.place_order(
                    symbol=signal.symbol,
                    side=exit_side,
                    qty=qty,
                    order_type="LIMIT",
                    price=target_p,
                    tag="SCALP_TARGET",
                    ts_ms=signal.timestamp_ms,
                    is_exit=True,
                )
                tgt_ord_id = tgt_ord.order_id
            except (
                NaviaKillSwitchActiveError,
                NaviaRateLimitError,
                NaviaExecutionError,
                ComplianceViolationError,
                httpx.TimeoutException,
                httpx.HTTPError,
                RuntimeError,
            ):
                tgt_ord_id = None

            trade_id = f"TRD-{uuid.uuid4().hex[:8].upper()}"
            trade = ActiveScalpTrade(
                trade_id=trade_id,
                symbol=signal.symbol,
                side=signal.side,
                qty=qty,
                entry_price=fill_p,
                live_ltp=fill_p,
                hard_sl=hard_sl,
                target_price=target_p,
                confidence=signal.meta_prob,
                entry_ts_ms=signal.timestamp_ms,
                time_stop_ts_ms=signal.timestamp_ms + self.config.time_stop_seconds * 1000,
                atr_pct=signal.atr_pct,
                reasons=signal.reasons,
                sl_order_id=sl_ord.order_id,
                target_order_id=tgt_ord_id,
                peak_price=fill_p,
                last_sl_mod_price=fill_p,
            )
            self._active_trades[trade_id] = trade
            self._daily_trade_count += 1
            self._symbol_last_trade_ms[signal.symbol] = signal.timestamp_ms
            self._notify(
                f"[{'PAPER' if self.executor.paper_trading else 'LIVE'}] {signal.side} {signal.symbol} "
                f"qty={qty} @ {fill_p:.2f} | SL={hard_sl:.2f} | TGT={target_p:.2f} | P={signal.meta_prob:.2f}"
            )
            return trade

    def on_tick(self, symbol: str, ltp: float, timestamp_ms: int, bid1: float = 0.0, ask1: float = 0.0) -> list[ClosedScalpTrade]:
        """Update live LTP, evaluate SL/Target/Trailing/Time-Stop/15:15 Square-Off."""
        sym = symbol.strip().upper()
        self.executor.update_quote(sym, ltp, bid1, ask1)
        self._last_tick_ms = max(self._last_tick_ms, timestamp_ms)

        closed: list[ClosedScalpTrade] = []
        dt_ist = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=IST)
        is_square_off_time = (dt_ist.hour, dt_ist.minute) >= (
            self.config.square_off_hour_ist,
            self.config.square_off_minute_ist,
        )

        with self._lock:
            total_unrealized = 0.0
            for t in list(self._active_trades.values()):
                if t.symbol == sym:
                    t.live_ltp = ltp
                total_unrealized += t.unrealized_pnl_net(self.config.total_roundtrip_cost_pct)

            if self.executor.check_daily_loss_kill_switch(total_unrealized):
                closed.extend(
                    self.trigger_kill_switch(
                        f"DAILY_LOSS_LIMIT_{self.rms.config.max_daily_loss_fraction * 100:.1f}PCT",
                        ts_ms=timestamp_ms,
                    )
                )
                return closed

            for trade_id, trade in list(self._active_trades.items()):
                if is_square_off_time:
                    closed.append(self._close_trade(trade, trade.live_ltp, "EOD_SQUARE_OFF_1515", timestamp_ms))
                    continue

                if trade.symbol != sym:
                    continue

                # 1. Check Hard SL
                sl_hit = (ltp <= trade.hard_sl) if trade.side == "BUY" else (ltp >= trade.hard_sl)
                if sl_hit:
                    if trade.target_order_id:
                        self.executor.cancel_order(trade.target_order_id, ts_ms=timestamp_ms)
                    self.executor.mark_order_filled(trade.sl_order_id, trade.hard_sl, ts_ms=timestamp_ms)
                    reason = "TRAILING_SL_HIT" if trade.runner_mode else "HARD_SL_HIT"
                    closed.append(self._close_trade(trade, trade.hard_sl, reason, timestamp_ms, place_market_exit=False))
                    continue

                # 2. Check Auto-Target (only when not in HOLD Runner Mode)
                if not trade.runner_mode and trade.target_price is not None:
                    tgt_hit = (ltp >= trade.target_price) if trade.side == "BUY" else (ltp <= trade.target_price)
                    if tgt_hit:
                        self.executor.cancel_order(trade.sl_order_id, ts_ms=timestamp_ms)
                        if trade.target_order_id:
                            self.executor.mark_order_filled(trade.target_order_id, trade.target_price, ts_ms=timestamp_ms)
                        closed.append(self._close_trade(trade, trade.target_price, "AUTO_TARGET_HIT", timestamp_ms, place_market_exit=False))
                        continue

                # 3. Step-based Trailing SL when HOLD (Runner Mode) is active
                if trade.runner_mode:
                    self._update_trailing_sl(trade, ltp, timestamp_ms)

                # 4. Check 15-minute Time-Stop
                if timestamp_ms >= trade.time_stop_ts_ms:
                    closed.append(self._close_trade(trade, ltp, "TIME_STOP_15M", timestamp_ms))

        return closed

    def on_timer(self, timestamp_ms: int) -> list[ClosedScalpTrade]:
        """Independent timer watchdog for 15-minute time-stop and 15:10-15:15 IST EOD flatten."""
        closed: list[ClosedScalpTrade] = []
        dt_ist = datetime.fromtimestamp(timestamp_ms / 1000.0, tz=IST)
        is_square_off_time = (dt_ist.hour, dt_ist.minute) >= (
            self.config.square_off_hour_ist,
            self.config.square_off_minute_ist,
        )
        with self._lock:
            for trade in list(self._active_trades.values()):
                if is_square_off_time:
                    closed.append(self._close_trade(trade, trade.live_ltp, "EOD_SQUARE_OFF_1515", timestamp_ms))
                elif timestamp_ms >= trade.time_stop_ts_ms:
                    closed.append(self._close_trade(trade, trade.live_ltp, "TIME_STOP_15M", timestamp_ms))
        return closed

    def _update_trailing_sl(self, trade: ActiveScalpTrade, ltp: float, ts_ms: int) -> None:
        """Move SL to breakeven at +0.30%, then trail by 0.15% steps. Never deletes Hard SL."""
        if trade.side == "BUY":
            if ltp > trade.peak_price:
                trade.peak_price = ltp
            gain_pct = (trade.peak_price - trade.entry_price) / trade.entry_price
            move_since_mod = (ltp - trade.last_sl_mod_price) / trade.last_sl_mod_price
        else:
            if trade.peak_price <= 0 or ltp < trade.peak_price:
                trade.peak_price = ltp
            gain_pct = (trade.entry_price - trade.peak_price) / trade.entry_price
            move_since_mod = (trade.last_sl_mod_price - ltp) / trade.last_sl_mod_price

        min_move = max(self.config.min_sl_mod_move_pct, self.config.min_sl_mod_atr_mult * trade.atr_pct)
        if gain_pct < self.config.runner_breakeven_trigger_pct:
            return

        if not trade.breakeven_armed:
            candidate_sl = trade.entry_price
        else:
            if move_since_mod < min_move:
                return
            steps = int((gain_pct - self.config.runner_breakeven_trigger_pct) / self.config.runner_trail_step_pct)
            trail_offset = max(0.0, steps * self.config.runner_trail_step_pct)
            candidate_sl = (
                trade.entry_price * (1.0 + trail_offset)
                if trade.side == "BUY"
                else trade.entry_price * (1.0 - trail_offset)
            )

        improves_sl = (
            (candidate_sl > trade.hard_sl) if trade.side == "BUY" else (candidate_sl < trade.hard_sl)
        )
        if not improves_sl and trade.breakeven_armed:
            return

        if trade.sl_mod_count >= self.config.max_modifications_per_order:
            return

        try:
            self.executor.modify_order(
                trade.sl_order_id,
                new_price=candidate_sl,
                new_trigger_price=candidate_sl,
                ts_ms=ts_ms,
            )
            trade.hard_sl = candidate_sl
            trade.breakeven_armed = True
            trade.last_sl_mod_price = ltp
            trade.sl_mod_count += 1
        except (
            NaviaRateLimitError,
            NaviaExecutionError,
            httpx.TimeoutException,
            httpx.HTTPError,
            RuntimeError,
        ):
            pass

    def _close_trade(
        self,
        trade: ActiveScalpTrade,
        exit_price: float,
        exit_reason: str,
        ts_ms: int,
        *,
        place_market_exit: bool = True,
    ) -> ClosedScalpTrade:
        if place_market_exit:
            try:
                self.executor.cancel_order(trade.sl_order_id, ts_ms=ts_ms)
                if trade.target_order_id:
                    self.executor.cancel_order(trade.target_order_id, ts_ms=ts_ms)
            except (
                NaviaRateLimitError,
                NaviaExecutionError,
                httpx.TimeoutException,
                httpx.HTTPError,
                RuntimeError,
            ):
                pass
            exit_side = "SELL" if trade.side == "BUY" else "BUY"
            exit_lim_px = to_marketable_limit_price(
                side=exit_side,
                best_bid=exit_price,
                best_ask=exit_price,
                ref_price=exit_price,
            )
            try:
                ord_exit = self.executor.place_order(
                    symbol=trade.symbol,
                    side=exit_side,
                    qty=trade.qty,
                    order_type="LIMIT",
                    price=exit_lim_px,
                    tag=f"MKTLIM_SCALP_EXIT_{exit_reason}",
                    ts_ms=ts_ms,
                    is_exit=True,
                )
                if ord_exit.fill_price > 0:
                    exit_price = ord_exit.fill_price
            except (
                NaviaRateLimitError,
                NaviaExecutionError,
                ComplianceViolationError,
                httpx.TimeoutException,
                httpx.HTTPError,
                RuntimeError,
            ):
                pass

        gross = (
            (exit_price - trade.entry_price) * trade.qty
            if trade.side == "BUY"
            else (trade.entry_price - exit_price) * trade.qty
        )
        costs = (trade.entry_price + exit_price) * 0.5 * trade.qty * self.config.total_roundtrip_cost_pct
        net_pnl = gross - costs
        notional = trade.entry_price * trade.qty
        net_ret = (net_pnl / notional) if notional > 0 else 0.0

        if hasattr(self.executor, "record_closed_pnl"):
            self.executor.record_closed_pnl(net_pnl, ts_ms=ts_ms)
        else:
            self.executor.realized_pnl_inr += net_pnl
        self._active_trades.pop(trade.trade_id, None)

        closed = ClosedScalpTrade(
            trade_id=trade.trade_id,
            symbol=trade.symbol,
            side=trade.side,
            qty=trade.qty,
            entry_price=trade.entry_price,
            exit_price=exit_price,
            net_pnl_inr=net_pnl,
            net_return_pct=net_ret,
            exit_reason=exit_reason,
            confidence_pct=trade.confidence * 100.0,
            reasons=trade.reasons,
            entry_ts_ms=trade.entry_ts_ms,
            exit_ts_ms=ts_ms,
        )
        self._closed_trades.append(closed)
        self._notify(
            f"EXIT {trade.symbol} ({exit_reason}) @ {exit_price:.2f} | Net P&L: {net_pnl:+.2f} INR"
        )
        return closed

    # --- Maahi Dashboard Manual Override Controls ---

    def override_hold(self, trade_id: str, *, ts_ms: int | None = None) -> dict[str, Any]:
        """HOLD (Runner Mode): Cancel fixed Target, convert Hard SL to step-based Trailing SL."""
        now_ms = ts_ms if ts_ms is not None else self._last_tick_ms
        with self._lock:
            trade = self._active_trades.get(trade_id)
            if trade is None:
                return {"ok": False, "error": f"Active trade {trade_id} not found"}
            if trade.target_order_id:
                self.executor.cancel_order(trade.target_order_id, ts_ms=now_ms)
                trade.target_order_id = None
            trade.target_price = None
            trade.runner_mode = True
            self._update_trailing_sl(trade, trade.live_ltp, now_ms)
            self._notify(f"OVERRIDE HOLD (Runner Mode) on {trade.symbol} | Hard SL={trade.hard_sl:.2f}")
            return {"ok": True, "trade": trade.to_dict(now_ms, self.config.total_roundtrip_cost_pct)}

    def override_exit_now(self, trade_id: str, *, ts_ms: int | None = None) -> dict[str, Any]:
        """EXIT NOW: Cancel pending SL/Target legs and immediately square off position."""
        now_ms = ts_ms if ts_ms is not None else self._last_tick_ms
        with self._lock:
            trade = self._active_trades.get(trade_id)
            if trade is None:
                return {"ok": False, "error": f"Active trade {trade_id} not found"}
            closed = self._close_trade(trade, trade.live_ltp, "MANUAL_EXIT_NOW", now_ms)
            return {"ok": True, "closed_trade": closed.to_dict()}

    def trigger_kill_switch(self, reason: str = "MANUAL_KILL_SWITCH", *, ts_ms: int | None = None) -> list[ClosedScalpTrade]:
        """KILL SWITCH: Flatten all open positions immediately and halt new entries."""
        now_ms = ts_ms if ts_ms is not None else self._last_tick_ms
        with self._lock:
            self.executor.activate_kill_switch(reason)
            closed_list: list[ClosedScalpTrade] = []
            for trade in list(self._active_trades.values()):
                closed_list.append(self._close_trade(trade, trade.live_ltp, f"KILL_SWITCH:{reason}", now_ms))
            self._notify(f"KILL SWITCH ACTIVATED ({reason}) — Flattened {len(closed_list)} position(s)")
            return closed_list

    def get_dashboard_state(self, *, now_ms: int | None = None) -> dict[str, Any]:
        """Return full Maahi Dashboard Active Execution & Override Panel payload."""
        ts_now = now_ms if now_ms is not None else int(time.time() * 1000)
        with self._lock:
            active_list = [
                t.to_dict(ts_now, self.config.total_roundtrip_cost_pct)
                for t in self._active_trades.values()
            ]
            closed_list = [c.to_dict() for c in reversed(self._closed_trades)]
            total_closed = len(self._closed_trades)
            wins = sum(1 for c in self._closed_trades if c.net_pnl_inr > 0)
            win_rate = (wins / total_closed) if total_closed > 0 else 0.0
            net_expectancy_inr = (
                sum(c.net_pnl_inr for c in self._closed_trades) / total_closed
                if total_closed > 0
                else 0.0
            )
            gross_win = sum(c.net_pnl_inr for c in self._closed_trades if c.net_pnl_inr > 0)
            gross_loss = abs(sum(c.net_pnl_inr for c in self._closed_trades if c.net_pnl_inr < 0))
            profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (99.9 if gross_win > 0 else 0.0)

            gross_exposure = sum(t.entry_price * t.qty for t in self._active_trades.values())
            dt_now = datetime.fromtimestamp(ts_now / 1000.0, tz=IST)
            risk_state = PortfolioRiskState(
                equity_inr=self.config.capital_inr,
                day_start_equity_inr=self.config.capital_inr,
                week_start_equity_inr=self.config.capital_inr,
                peak_equity_inr=self.config.capital_inr,
                available_margin_inr=self.config.capital_inr,
                daily_pnl_inr=self.executor.realized_pnl_inr,
                weekly_pnl_inr=self.executor.realized_pnl_inr,
                open_positions=len(self._active_trades),
            )
            rms_util = self.rms.get_risk_utilization(risk_state, now_ts=dt_now)
            rms_util["gross_exposure_inr"] = round(gross_exposure, 2)
            return {
                "guardrails": self.executor.get_guardrail_status(),
                "active_trades": active_list,
                "closed_trades": closed_list,
                "watchdog": self.watchdog.status.to_dict(),
                "loss_streak": self.rms.get_loss_streak_status(dt_now),
                "rms_utilization": rms_util,
                "audit": {
                    "wins": wins,
                    "total_trades": total_closed,
                    "win_rate_pct": round(win_rate * 100.0, 1),
                    "win_rate_label": f"{wins}/{total_closed} - {win_rate * 100.0:.0f}%",
                    "net_expectancy_inr": round(net_expectancy_inr, 2),
                    "profit_factor": round(profit_factor, 2),
                    "realized_pnl_inr": round(self.executor.realized_pnl_inr, 2),
                    "unrealized_pnl_inr": round(sum(t["unrealized_pnl_net"] for t in active_list), 2),
                },
            }


_GLOBAL_SCALPING_MANAGER: ScalpingLifecycleManager | None = None
_GLOBAL_SCALP_LOCK = threading.Lock()


def get_global_scalping_manager() -> ScalpingLifecycleManager:
    """Return process-wide singleton ScalpingLifecycleManager."""
    global _GLOBAL_SCALPING_MANAGER
    with _GLOBAL_SCALP_LOCK:
        if _GLOBAL_SCALPING_MANAGER is None:
            _GLOBAL_SCALPING_MANAGER = ScalpingLifecycleManager()
        return _GLOBAL_SCALPING_MANAGER
