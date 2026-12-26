"""Unified Stage 5 Upstox BrokerAdapter (Secondary Live/Sandbox Target, paper_trading=True default)."""

from __future__ import annotations

from datetime import datetime
import os
from typing import Any

from engine.events import ExecutionReport, WireOrderRequest
from engine.rms import TokenBucketRateLimiter


class UpstoxLiveBrokerAdapter:
    """Fail-closed Upstox adapter enforcing 8 OPS cap, LIMIT/SL orders only, and static IP tracking."""

    def __init__(
        self,
        *,
        paper_trading: bool = True,
        egress_ip: str | None = None,
        max_ops: float = 8.0,
    ) -> None:
        self._paper_trading = bool(paper_trading)
        self._egress_ip = egress_ip or os.environ.get("HOST_PUBLIC_IP", "127.0.0.1")
        self._limiter = TokenBucketRateLimiter(max_ops)
        self._paper_orders: dict[str, ExecutionReport] = {}

    @property
    def paper_trading(self) -> bool:
        return self._paper_trading

    @property
    def egress_ip(self) -> str:
        return self._egress_ip

    def submit_order(self, req: WireOrderRequest) -> ExecutionReport:
        if req.order_type not in {"LIMIT", "SL"}:
            raise ValueError("NSE/MSD/67753: UpstoxLiveBrokerAdapter forbids plain MARKET orders")
        if not self._limiter.allow("NSE_EQ", req.event_ts):
            raise RuntimeError("UpstoxLiveBrokerAdapter exceeded 8 OPS rate limit")
        if not self._paper_trading:
            raise RuntimeError("Upstox live order submission is locked; use paper_trading=True or sandbox")

        rep = ExecutionReport(
            client_order_id=req.client_order_id,
            broker_order_id=f"UPSTOX-PAPER-{req.client_order_id[-8:]}",
            status="OPEN",
            cum_qty=0.0,
            avg_price=req.limit_price,
            event_ts=req.event_ts,
            egress_ip=self._egress_ip,
        )
        self._paper_orders[req.client_order_id] = rep
        return rep

    def cancel_order(self, client_order_id: str, event_ts: datetime) -> ExecutionReport:
        existing = self._paper_orders.get(client_order_id)
        return ExecutionReport(
            client_order_id=client_order_id,
            broker_order_id=existing.broker_order_id if existing else "",
            status="CANCELLED",
            cum_qty=existing.cum_qty if existing else 0.0,
            avg_price=existing.avg_price if existing else 0.0,
            event_ts=event_ts,
            egress_ip=self._egress_ip,
        )

    def get_orderbook(self) -> list[ExecutionReport]:
        return list(self._paper_orders.values())

    def get_positions(self) -> dict[str, float]:
        return {}

    def get_tradebook(self) -> list[dict[str, Any]]:
        return []
