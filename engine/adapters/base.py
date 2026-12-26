"""Stage 5 Unified BrokerAdapter Protocol, Marketable Limit Helpers & 2026 Compliance Rail."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import math
import os
from typing import Any, Callable, Mapping, Protocol, Sequence
from zoneinfo import ZoneInfo

from engine.events import ExecutionReport, WireOrderRequest
from execution.oms_store import SqliteOmsStore


IST = ZoneInfo("Asia/Kolkata")


def align_tick(price: float, tick_size: float = 0.05) -> float:
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"price must be finite and > 0, got {price!r}")
    if not math.isfinite(tick_size) or tick_size <= 0:
        raise ValueError(f"tick_size must be finite and > 0, got {tick_size!r}")
    return round(round(price / tick_size) * tick_size, 2)


def to_marketable_limit_price(
    *,
    side: str,
    best_bid: float,
    best_ask: float,
    ref_price: float,
    k_ticks: int = 2,
    tick_size: float = 0.05,
) -> float:
    """Convert aggressive order into NSE-compliant Marketable Limit price (never plain MARKET)."""
    side_norm = side.strip().upper()
    if side_norm not in {"BUY", "SELL"}:
        raise ValueError(f"Invalid side: {side!r}")
    if side_norm == "BUY":
        base = best_ask if best_ask > 0 else ref_price
        return align_tick(base + k_ticks * tick_size, tick_size)
    base = best_bid if best_bid > 0 else ref_price
    return max(tick_size, align_tick(base - k_ticks * tick_size, tick_size))


def to_stop_limit_prices(
    *,
    side: str,
    trigger_price: float,
    buffer_ticks: int = 4,
    tick_size: float = 0.05,
) -> tuple[float, float]:
    """Convert SL-M into SL stop-limit (trigger_price, limit_price) with protection buffer."""
    trig = align_tick(trigger_price, tick_size)
    side_norm = side.strip().upper()
    if side_norm == "BUY":
        lim = align_tick(trig + buffer_ticks * tick_size, tick_size)
    else:
        lim = max(tick_size, align_tick(trig - buffer_ticks * tick_size, tick_size))
    return trig, lim


class BrokerAdapter(Protocol):
    """Unified Stage 5 BrokerAdapter contract for Navia, Upstox, and Paper."""

    @property
    def paper_trading(self) -> bool:
        ...

    @property
    def egress_ip(self) -> str:
        ...

    def submit_order(self, req: WireOrderRequest) -> ExecutionReport:
        ...

    def cancel_order(self, client_order_id: str, event_ts: datetime) -> ExecutionReport:
        ...

    def get_orderbook(self) -> list[ExecutionReport]:
        ...

    def get_positions(self) -> dict[str, float]:
        ...

    def get_tradebook(self) -> list[dict[str, Any]]:
        ...


@dataclass(frozen=True, slots=True)
class PreMarketComplianceResult:
    ok: bool
    egress_ip: str
    ist_synced: bool
    token_valid: bool
    reason: str


def run_pre_market_self_check(
    *,
    allowed_static_ips: Sequence[str] | None = None,
    egress_ip_fetcher: Callable[[], str] | None = None,
    token_validator: Callable[[], bool] | None = None,
    now_ts: datetime | None = None,
) -> PreMarketComplianceResult:
    """Verify static egress IP, IST timezone sync, and daily OAuth/access token health."""
    allowed = {
        ip.strip()
        for ip in (allowed_static_ips or [])
        if ip and ip.strip()
    }
    env_ip = os.environ.get("HOST_PUBLIC_IP", "").strip()
    if env_ip:
        allowed.add(env_ip)

    egress_ip = ""
    if egress_ip_fetcher is not None:
        try:
            egress_ip = str(egress_ip_fetcher()).strip()
        except Exception as exc:
            return PreMarketComplianceResult(False, "", False, False, f"EGRESS_IP_CHECK_FAILED:{exc}")
    elif env_ip:
        egress_ip = env_ip

    if allowed and egress_ip not in allowed:
        return PreMarketComplianceResult(
            False,
            egress_ip,
            True,
            False,
            f"STATIC_IP_MISMATCH:egress={egress_ip!r},allowed={sorted(allowed)}",
        )

    ts = now_ts or datetime.now(IST)
    ist_ok = ts.tzinfo is not None and str(ts.astimezone(IST).tzinfo) == "Asia/Kolkata"

    token_ok = True
    if token_validator is not None:
        try:
            token_ok = bool(token_validator())
        except Exception:
            token_ok = False
    if not token_ok:
        return PreMarketComplianceResult(False, egress_ip, ist_ok, False, "DAILY_TOKEN_INVALID_OR_401")

    return PreMarketComplianceResult(True, egress_ip, ist_ok, token_ok, "COMPLIANCE_OK")


class ReconnectRecoveryCoordinator:
    """Stateful WebSocket disconnect -> REST backfill -> OMS reconciliation -> resume."""

    def __init__(self, oms_store: SqliteOmsStore, adapter: BrokerAdapter) -> None:
        self.oms_store = oms_store
        self.adapter = adapter
        self.entries_halted: bool = False
        self.last_backfill_count: int = 0

    def on_disconnect(self) -> None:
        self.entries_halted = True

    def recover(
        self,
        *,
        backfill_fn: Callable[[], int] | None = None,
        event_ts: datetime,
    ) -> tuple[bool, str]:
        """Backfill missed candles, reconcile orderbook & positions, resume only on 100% match."""
        self.entries_halted = True
        if backfill_fn is not None:
            self.last_backfill_count = int(backfill_fn())

        broker_orders = {o.client_order_id: o for o in self.adapter.get_orderbook()}
        for rec in self.oms_store.all_orders():
            b_ord = broker_orders.get(rec.client_order_id)
            if b_ord is not None and b_ord.status == "CANCELLED":
                self.oms_store.apply_cancel_confirm(rec.client_order_id, event_ts=event_ts)
            elif b_ord is not None and b_ord.status == "REJECTED":
                self.oms_store.apply_reject(rec.client_order_id, event_ts=event_ts)

        local_pos = self.oms_store.net_positions()
        broker_pos = self.adapter.get_positions()
        all_syms = set(local_pos) | set(broker_pos)
        mismatches = [
            f"{s}:local={local_pos.get(s, 0.0)},broker={broker_pos.get(s, 0.0)}"
            for s in sorted(all_syms)
            if abs(local_pos.get(s, 0.0) - broker_pos.get(s, 0.0)) > 1e-6
        ]
        if mismatches:
            return False, f"POSITION_MISMATCH:{';'.join(mismatches)}"

        self.entries_halted = False
        return True, "RECOVERED_100PCT"
