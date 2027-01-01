"""Paper BrokerAdapter implementing the unified Stage 5 contract."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from engine.events import ExecutionReport, WireOrderRequest


class PaperBrokerAdapter:
    """Deterministic in-memory Paper BrokerAdapter (paper_trading=True)."""

    def __init__(self, *, egress_ip: str = "127.0.0.1") -> None:
        self._egress_ip = egress_ip
        self._orders: dict[str, ExecutionReport] = {}
        self._positions: dict[str, float] = {}
        self._tradebook: list[dict[str, Any]] = []
        self._seq: int = 0

    @property
    def paper_trading(self) -> bool:
        return True

    @property
    def egress_ip(self) -> str:
        return self._egress_ip

    def submit_order(self, req: WireOrderRequest) -> ExecutionReport:
        if req.order_type == "MARKET":
            raise ValueError("NSE/MSD/67753: plain MARKET orders are forbidden; use LIMIT or SL")
        if req.client_order_id in self._orders:
            return self._orders[req.client_order_id]

        self._seq += 1
        broker_id = f"PAPER-{self._seq:06d}"
        fill_px = req.limit_price
        signed_qty = req.quantity if req.side == "BUY" else -req.quantity
        self._positions[req.symbol] = self._positions.get(req.symbol, 0.0) + signed_qty
        if abs(self._positions[req.symbol]) <= 1e-9:
            self._positions.pop(req.symbol, None)

        exec_id = f"EX-{self._seq:06d}"
        self._tradebook.append(
            {
                "client_order_id": req.client_order_id,
                "exec_id": exec_id,
                "symbol": req.symbol,
                "side": req.side,
                "qty": req.quantity,
                "price": fill_px,
                "event_ts": req.event_ts.isoformat(),
            }
        )
        rep = ExecutionReport(
            client_order_id=req.client_order_id,
            broker_order_id=broker_id,
            status="FILLED",
            cum_qty=req.quantity,
            avg_price=fill_px,
            event_ts=req.event_ts,
            egress_ip=self._egress_ip,
        )
        self._orders[req.client_order_id] = rep
        return rep

    def cancel_order(self, client_order_id: str, event_ts: datetime) -> ExecutionReport:
        existing = self._orders.get(client_order_id)
        if existing is not None and existing.status == "FILLED":
            return existing
        rep = ExecutionReport(
            client_order_id=client_order_id,
            broker_order_id=existing.broker_order_id if existing else "",
            status="CANCELLED",
            cum_qty=existing.cum_qty if existing else 0.0,
            avg_price=existing.avg_price if existing else 0.0,
            event_ts=event_ts,
            egress_ip=self._egress_ip,
        )
        self._orders[client_order_id] = rep
        return rep

    def get_orderbook(self) -> list[ExecutionReport]:
        return list(self._orders.values())

    def get_positions(self) -> dict[str, float]:
        return dict(self._positions)

    def get_tradebook(self) -> list[dict[str, Any]]:
        return list(self._tradebook)
