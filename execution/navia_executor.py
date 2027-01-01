"""Navia Broker REST API & Paper Simulation Execution Adapter.

Enforces:
- PAPER_TRADING=True default (local Bid/Ask fill simulator)
- <= 8 orders/sec default headroom (below NSE 10 OPS unregistered cap) via PreTradeRMS
- <= 3,000 orders/day and max 25 modifications per order (Trailing SL)
- Hard Daily Loss Kill-Switch delegated to PreTradeRMS (-3.0% of capital default)
- Zero plain MARKET orders under SEBI/NSE 2026 marketable-limit protection
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any, Mapping
import uuid
from zoneinfo import ZoneInfo

import httpx

from engine.adapters.base import to_marketable_limit_price
from engine.rms import PreTradeRMS, RMSConfig
from execution.engine import ComplianceViolationError
from prediction_engine.config import ScalpingConfig

IST = ZoneInfo("Asia/Kolkata")


class NaviaRateLimitError(RuntimeError):
    """Raised when a Navia order rate limit or modification cap is reached."""


class NaviaKillSwitchActiveError(RuntimeError):
    """Raised when attempting to open a new position while kill-switch is active."""


class NaviaExecutionError(RuntimeError):
    """Raised when Navia REST execution encounters an HTTP/timeout failure."""


@dataclass
class BrokerOrder:
    order_id: str
    symbol: str
    side: str                  # "BUY" or "SELL"
    qty: int
    order_type: str            # "MARKET", "LIMIT", "SL-M"
    price: float
    trigger_price: float = 0.0
    status: str = "OPEN"       # "OPEN", "FILLED", "CANCELLED", "REJECTED"
    fill_price: float = 0.0
    mod_count: int = 0
    created_ts_ms: int = 0
    updated_ts_ms: int = 0
    tag: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "order_type": self.order_type,
            "price": self.price,
            "trigger_price": self.trigger_price,
            "status": self.status,
            "fill_price": self.fill_price,
            "mod_count": self.mod_count,
            "created_ts_ms": self.created_ts_ms,
            "updated_ts_ms": self.updated_ts_ms,
            "tag": self.tag,
        }


@dataclass
class PaperPosition:
    symbol: str
    side: str                  # "BUY" (long) or "SHORT"
    qty: int
    avg_price: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "qty": self.qty,
            "avg_price": self.avg_price,
        }


class NaviaExecutor:
    """Unified Paper/Live Navia execution adapter with strict rate-limit guardrails."""

    def __init__(
        self,
        config: ScalpingConfig | None = None,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        access_token: str | None = None,
        http_client: httpx.Client | None = None,
        rms: PreTradeRMS | None = None,
        rms_db_path: str | Path | None = None,
    ) -> None:
        self.config = config or ScalpingConfig()
        self.paper_trading: bool = bool(self.config.paper_trading)
        self.base_url = (base_url or os.environ.get("NAVIA_API_BASE_URL") or "https://api.navia.co.in/v1").rstrip("/")
        self._api_key = api_key or os.environ.get("NAVIA_API_KEY", "")
        self._access_token = access_token or os.environ.get("NAVIA_ACCESS_TOKEN", "")
        self._http = http_client
        default_rms_db = (
            Path(tempfile.gettempdir()) / f"stock_bot_navia_rms_{os.getpid()}_{id(self)}.db"
            if (self.paper_trading and rms_db_path is None and Path(self.config.state_dir) == Path(".stock_bot_runtime/scalping"))
            else (Path(rms_db_path) if rms_db_path is not None else (Path(self.config.state_dir) / "navia_rms_state.db"))
        )
        self.rms: PreTradeRMS = rms or PreTradeRMS(
            RMSConfig.live_nse_equity(
                max_ops_per_sec=float(self.config.max_orders_per_sec),
                max_daily_loss_fraction=float(self.config.daily_loss_kill_pct),
                max_mods_per_order=int(self.config.max_modifications_per_order),
                no_plain_market_orders=bool(getattr(self.config, "forbid_plain_market_orders", True)),
                require_lob_depth=False,
            ),
            db_path=default_rms_db,
        )

        self._lock = threading.RLock()
        self._order_timestamps: deque[float] = deque()
        self._daily_order_count: int = 0
        self._daily_date: str = datetime.now(IST).strftime("%Y-%m-%d")

        self._orders: dict[str, BrokerOrder] = {}
        self._positions: dict[str, PaperPosition] = {}
        self._live_quotes: dict[str, tuple[float, float, float]] = {}  # sym -> (ltp, bid1, ask1)

        self.kill_switch_active: bool = False
        self.kill_switch_reason: str | None = None
        self.realized_pnl_inr: float = 0.0
        self.entry_order_style: str = getattr(self.config, "entry_order_style", "MARKETABLE_LIMIT_PROTECTED")

    def update_quote(self, symbol: str, ltp: float, bid1: float = 0.0, ask1: float = 0.0) -> None:
        sym = symbol.strip().upper()
        b = bid1 if bid1 > 0 else ltp
        a = ask1 if ask1 > 0 else ltp
        with self._lock:
            self._live_quotes[sym] = (ltp, b, a)

    def _roll_day_if_needed(self) -> None:
        today = datetime.now(IST).strftime("%Y-%m-%d")
        if today != self._daily_date:
            self._daily_date = today
            self._daily_order_count = 0
            self.kill_switch_active = False
            self.kill_switch_reason = None
            self.realized_pnl_inr = 0.0

    def _check_and_record_rate_limit(self, ts_ms: int | None = None) -> None:
        self._roll_day_if_needed()
        event_ts = (
            datetime.fromtimestamp(ts_ms / 1000.0, tz=IST)
            if (self.paper_trading and ts_ms is not None)
            else datetime.now(IST)
        )
        now_epoch = event_ts.timestamp()
        while self._order_timestamps and (now_epoch - self._order_timestamps[0]) >= 1.0:
            self._order_timestamps.popleft()
        if not self._order_timestamps:
            # Keep PreTradeRMS token bucket aligned if caller/test clears expired window
            self.rms._rate_limiter._tokens["NAVIA_EQ"] = self.rms._rate_limiter.capacity
        if not self.rms._rate_limiter.allow("NAVIA_EQ", event_ts):
            raise NaviaRateLimitError(
                f"Navia per-second rate limit reached ({int(self.rms.config.max_ops_per_sec)} orders/sec via PreTradeRMS)"
            )
        if self._daily_order_count >= self.config.max_orders_per_day:
            raise NaviaRateLimitError(
                f"Navia daily order cap reached ({self.config.max_orders_per_day} orders/day)"
            )
        self._order_timestamps.append(now_epoch)
        self._daily_order_count += 1

    def check_daily_loss_kill_switch(self, unrealized_pnl_inr: float = 0.0) -> bool:
        """Delegate daily loss & drawdown kill-switch check to PreTradeRMS (default -3.0%)."""
        with self._lock:
            if self.rms.is_drawdown_latched:
                self.kill_switch_active = True
                self.kill_switch_reason = "RMS_MAX_DRAWDOWN_LATCHED"
                return True
            total_pnl = self.realized_pnl_inr + unrealized_pnl_inr
            daily_pct = float(self.rms.config.max_daily_loss_fraction)
            limit = -abs(self.config.capital_inr * daily_pct)
            if total_pnl <= limit and not self.kill_switch_active:
                self.kill_switch_active = True
                self.kill_switch_reason = (
                    f"RMS_DAILY_LOSS_LIMIT_BREACHED ({total_pnl:.2f} INR <= {limit:.2f} INR)"
                )
            return self.kill_switch_active

    def record_closed_pnl(self, pnl_inr: float, *, ts_ms: int | None = None) -> dict[str, Any]:
        """Record realized trade P&L into NaviaExecutor + PreTradeRMS consecutive-loss tracker."""
        event_ts = (
            datetime.fromtimestamp(ts_ms / 1000.0, tz=IST)
            if ts_ms is not None
            else datetime.now(IST)
        )
        with self._lock:
            self.realized_pnl_inr += float(pnl_inr)
            outcome = self.rms.record_trade_outcome(float(pnl_inr), event_ts)
            if outcome.get("halted"):
                self.kill_switch_active = True
                self.kill_switch_reason = "CONSECUTIVE_LOSS_SESSION_HALT"
            self.check_daily_loss_kill_switch(0.0)
            return outcome

    def activate_kill_switch(self, reason: str = "MANUAL_KILL_SWITCH") -> None:
        with self._lock:
            self.kill_switch_active = True
            self.kill_switch_reason = reason

    def _navia_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._access_token}",
            "X-API-Key": self._api_key,
            "Content-Type": "application/json",
        }

    def place_order(
        self,
        *,
        symbol: str,
        side: str,
        qty: int,
        order_type: str = "LIMIT",
        price: float = 0.0,
        trigger_price: float = 0.0,
        tag: str = "",
        ts_ms: int | None = None,
        is_exit: bool = False,
    ) -> BrokerOrder:
        """Place an order (Paper simulator when PAPER_TRADING=True, else Navia REST)."""
        sym = symbol.strip().upper()
        side_u = side.strip().upper()
        ot_u = str(order_type).strip().upper()
        now_ms = ts_ms if ts_ms is not None else int(time.time() * 1000)

        with self._lock:
            if self.kill_switch_active and not is_exit:
                raise NaviaKillSwitchActiveError(
                    f"Kill switch active ({self.kill_switch_reason}); new entries halted"
                )
            if getattr(self.config, "forbid_plain_market_orders", True) and ot_u == "MARKET":
                raise ComplianceViolationError(
                    "Plain MARKET orders are forbidden under SEBI/NSE 2026 policy; use LIMIT with marketable protection"
                )
            self._check_and_record_rate_limit(ts_ms=ts_ms)

            order_id = f"{'PAPER' if self.paper_trading else 'NAVIA'}-{uuid.uuid4().hex[:10].upper()}"

            if self.paper_trading:
                ltp, bid1, ask1 = self._live_quotes.get(sym, (price, price, price))
                ref_price = price if price > 0 else ltp
                tag_upper = tag.upper()
                is_tagged_marketable = (
                    "MKTLIM" in tag_upper
                    or "MARKETABLE" in tag_upper
                    or tag_upper == "SCALP_EMERGENCY_FLATTEN"
                    or tag_upper.startswith("SCALP_EXIT_")
                )
                crosses_quote = (
                    ask1 > bid1 > 0
                    and (
                        (side_u == "BUY" and price > 0 and price >= ask1)
                        or (side_u == "SELL" and price > 0 and price <= bid1)
                    )
                )
                if ot_u == "LIMIT" and (is_tagged_marketable or crosses_quote):
                    if price <= 0 and ref_price > 0:
                        price = to_marketable_limit_price(
                            side=side_u,
                            best_bid=bid1,
                            best_ask=ask1,
                            ref_price=ref_price,
                        )
                    fill_p = ask1 if side_u == "BUY" else bid1
                    if fill_p <= 0:
                        fill_p = ref_price
                    order = BrokerOrder(
                        order_id=order_id,
                        symbol=sym,
                        side=side_u,
                        qty=int(qty),
                        order_type=ot_u,
                        price=float(price if price > 0 else ref_price),
                        trigger_price=trigger_price,
                        status="FILLED",
                        fill_price=float(fill_p),
                        created_ts_ms=now_ms,
                        updated_ts_ms=now_ms,
                        tag=tag,
                    )
                elif ot_u == "MARKET":
                    fill_p = ask1 if side_u == "BUY" else bid1
                    if fill_p <= 0:
                        fill_p = ref_price
                    order = BrokerOrder(
                        order_id=order_id,
                        symbol=sym,
                        side=side_u,
                        qty=int(qty),
                        order_type=ot_u,
                        price=ref_price,
                        trigger_price=trigger_price,
                        status="FILLED",
                        fill_price=float(fill_p),
                        created_ts_ms=now_ms,
                        updated_ts_ms=now_ms,
                        tag=tag,
                    )
                else:
                    order = BrokerOrder(
                        order_id=order_id,
                        symbol=sym,
                        side=side_u,
                        qty=int(qty),
                        order_type=ot_u,
                        price=float(price),
                        trigger_price=float(trigger_price),
                        status="OPEN",
                        fill_price=0.0,
                        created_ts_ms=now_ms,
                        updated_ts_ms=now_ms,
                        tag=tag,
                    )
                self._orders[order_id] = order
                return order

            # Live Navia REST API call
            client = self._http or httpx.Client(timeout=5.0)
            try:
                resp = client.post(
                    f"{self.base_url}/orders/place",
                    headers=self._navia_headers(),
                    json={
                        "symbol": sym,
                        "side": side_u,
                        "qty": int(qty),
                        "order_type": ot_u,
                        "price": float(price),
                        "trigger_price": float(trigger_price),
                        "product": "MIS",
                        "tag": tag,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
            except (httpx.TimeoutException, httpx.HTTPError) as exc:
                raise NaviaExecutionError(f"Navia place_order HTTP error: {exc}") from exc
            broker_oid = str(data.get("order_id") or order_id)
            order = BrokerOrder(
                order_id=broker_oid,
                symbol=sym,
                side=side_u,
                qty=int(qty),
                order_type=ot_u,
                price=float(price),
                trigger_price=float(trigger_price),
                status=str(data.get("status") or ("FILLED" if ot_u == "MARKET" else "OPEN")),
                fill_price=float(data.get("fill_price") or price or 0.0),
                created_ts_ms=now_ms,
                updated_ts_ms=now_ms,
                tag=tag,
            )
            self._orders[broker_oid] = order
            return order

    def modify_order(
        self,
        order_id: str,
        *,
        new_price: float | None = None,
        new_trigger_price: float | None = None,
        ts_ms: int | None = None,
    ) -> BrokerOrder:
        """Modify an open order while strictly enforcing Navia's 25-modification cap."""
        now_ms = ts_ms if ts_ms is not None else int(time.time() * 1000)
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                raise KeyError(f"Unknown order_id: {order_id}")
            if order.status != "OPEN":
                return order
            if order.mod_count >= self.config.max_modifications_per_order:
                raise NaviaRateLimitError(
                    f"Order {order_id} reached max {self.config.max_modifications_per_order} modifications"
                )
            self._check_and_record_rate_limit(ts_ms=ts_ms)

            if not self.paper_trading:
                client = self._http or httpx.Client(timeout=5.0)
                try:
                    resp = client.put(
                        f"{self.base_url}/orders/{order_id}",
                        headers=self._navia_headers(),
                        json={
                            "price": float(new_price) if new_price is not None else order.price,
                            "trigger_price": (
                                float(new_trigger_price) if new_trigger_price is not None else order.trigger_price
                            ),
                        },
                    )
                    resp.raise_for_status()
                except (httpx.TimeoutException, httpx.HTTPError) as exc:
                    raise NaviaExecutionError(f"Navia modify_order HTTP error: {exc}") from exc

            if new_price is not None:
                order.price = float(new_price)
            if new_trigger_price is not None:
                order.trigger_price = float(new_trigger_price)
            order.mod_count += 1
            order.updated_ts_ms = now_ms
            return order

    def cancel_order(self, order_id: str, *, ts_ms: int | None = None) -> BrokerOrder | None:
        now_ms = ts_ms if ts_ms is not None else int(time.time() * 1000)
        with self._lock:
            order = self._orders.get(order_id)
            if order is None:
                return None
            if order.status != "OPEN":
                return order
            if not self.paper_trading:
                self._check_and_record_rate_limit(ts_ms=ts_ms)
                client = self._http or httpx.Client(timeout=5.0)
                try:
                    resp = client.delete(
                        f"{self.base_url}/orders/{order_id}",
                        headers=self._navia_headers(),
                    )
                    resp.raise_for_status()
                except (httpx.TimeoutException, httpx.HTTPError) as exc:
                    raise NaviaExecutionError(f"Navia cancel_order HTTP error: {exc}") from exc
            order.status = "CANCELLED"
            order.updated_ts_ms = now_ms
            return order

    def mark_order_filled(self, order_id: str, fill_price: float, *, ts_ms: int | None = None) -> BrokerOrder | None:
        now_ms = ts_ms if ts_ms is not None else int(time.time() * 1000)
        with self._lock:
            order = self._orders.get(order_id)
            if order is None or order.status != "OPEN":
                return order
            order.status = "FILLED"
            order.fill_price = float(fill_price)
            order.updated_ts_ms = now_ms
            return order

    def get_orderbook(self) -> list[dict[str, Any]]:
        if not self.paper_trading and self._http is not None:
            resp = self._http.get(f"{self.base_url}/orders", headers=self._navia_headers())
            resp.raise_for_status()
            return list(resp.json().get("orders", []))
        with self._lock:
            return [o.to_dict() for o in self._orders.values()]

    def get_positions(self) -> list[dict[str, Any]]:
        if not self.paper_trading and self._http is not None:
            resp = self._http.get(f"{self.base_url}/positions", headers=self._navia_headers())
            resp.raise_for_status()
            return list(resp.json().get("positions", []))
        with self._lock:
            return [p.to_dict() for p in self._positions.values()]

    def get_guardrail_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "paper_trading": self.paper_trading,
                "mode_label": "PAPER MODE" if self.paper_trading else "LIVE NAVIA",
                "daily_orders_used": self._daily_order_count,
                "daily_orders_limit": self.config.max_orders_per_day,
                "max_mods_per_order": self.config.max_modifications_per_order,
                "kill_switch_active": self.kill_switch_active,
                "kill_switch_reason": self.kill_switch_reason,
                "realized_pnl_inr": round(self.realized_pnl_inr, 2),
            }
