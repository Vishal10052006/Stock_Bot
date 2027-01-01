"""Unified Stage 5 Navia BrokerAdapter (Primary Live Target, paper_trading=True default)."""

from __future__ import annotations

from datetime import datetime
import os
import time
from typing import Any

import httpx

from engine.events import ExecutionReport, WireOrderRequest
from engine.rms import TokenBucketRateLimiter


class NaviaBrokerAdapter:
    """Hardened Navia REST adapter with pooled httpx.Client, client_order_id, 429 backoff, and 8 OPS cap."""

    def __init__(
        self,
        *,
        paper_trading: bool = True,
        base_url: str | None = None,
        api_key: str | None = None,
        access_token: str | None = None,
        egress_ip: str | None = None,
        max_ops: float = 8.0,
        timeout_seconds: float = 5.0,
        max_retries: int = 3,
    ) -> None:
        self._paper_trading = bool(paper_trading)
        self._base_url = (base_url or os.environ.get("NAVIA_API_BASE_URL", "https://api.navia.co.in/v1")).rstrip("/")
        self._api_key = api_key or os.environ.get("NAVIA_API_KEY", "")
        self._access_token = access_token or os.environ.get("NAVIA_ACCESS_TOKEN", "")
        self._egress_ip = egress_ip or os.environ.get("HOST_PUBLIC_IP", "127.0.0.1")
        self._limiter = TokenBucketRateLimiter(max_ops)
        self._max_retries = max(1, int(timeout_seconds and max_retries))
        self._client = httpx.Client(
            base_url=self._base_url,
            timeout=timeout_seconds,
            headers={
                "Authorization": f"Bearer {self._access_token}",
                "X-API-Key": self._api_key,
                "Content-Type": "application/json",
            },
        )
        self._paper_orders: dict[str, ExecutionReport] = {}

    @property
    def paper_trading(self) -> bool:
        return self._paper_trading

    @property
    def egress_ip(self) -> str:
        return self._egress_ip

    def close(self) -> None:
        self._client.close()

    def _request_with_backoff(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        delay = 0.25
        for attempt in range(self._max_retries):
            try:
                resp = self._client.request(method, path, **kwargs)
                if resp.status_code == 429 and attempt < self._max_retries - 1:
                    time.sleep(delay)
                    delay *= 2.0
                    continue
                if resp.status_code == 401:
                    raise PermissionError("Navia 401 Unauthorized: daily OAuth token expired/invalid")
                resp.raise_for_status()
                return dict(resp.json())
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if attempt >= self._max_retries - 1:
                    raise RuntimeError(f"Navia transport failure after {self._max_retries} attempts: {exc}") from exc
                time.sleep(delay)
                delay *= 2.0
        raise RuntimeError("Navia request failed")

    def submit_order(self, req: WireOrderRequest) -> ExecutionReport:
        if req.order_type not in {"LIMIT", "SL"}:
            raise ValueError("NSE/MSD/67753: NaviaBrokerAdapter forbids plain MARKET orders; use LIMIT or SL")
        if not self._limiter.allow("NSE_EQ", req.event_ts):
            raise RuntimeError("NaviaBrokerAdapter exceeded 8 OPS rate limit")

        if self._paper_trading:
            rep = ExecutionReport(
                client_order_id=req.client_order_id,
                broker_order_id=f"NAVIA-PAPER-{req.client_order_id[-8:]}",
                status="OPEN",
                cum_qty=0.0,
                avg_price=req.limit_price,
                event_ts=req.event_ts,
                egress_ip=self._egress_ip,
            )
            self._paper_orders[req.client_order_id] = rep
            return rep

        payload: dict[str, Any] = {
            "client_order_id": req.client_order_id,
            "symbol": req.symbol,
            "side": req.side,
            "qty": req.quantity,
            "order_type": req.order_type,
            "price": req.limit_price,
            "product": "MIS",
            "tag": req.client_order_id,
        }
        if req.trigger_price is not None:
            payload["trigger_price"] = req.trigger_price

        data = self._request_with_backoff("POST", "/orders/place", json=payload)
        return ExecutionReport(
            client_order_id=req.client_order_id,
            broker_order_id=str(data.get("order_id", "")),
            status=str(data.get("status", "PENDING_ACK")).upper(),
            cum_qty=float(data.get("filled_qty", 0.0) or 0.0),
            avg_price=float(data.get("avg_price", req.limit_price) or req.limit_price),
            event_ts=req.event_ts,
            egress_ip=self._egress_ip,
        )

    def cancel_order(self, client_order_id: str, event_ts: datetime) -> ExecutionReport:
        if self._paper_trading:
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
        data = self._request_with_backoff("DELETE", f"/orders/{client_order_id}")
        return ExecutionReport(
            client_order_id=client_order_id,
            broker_order_id=str(data.get("order_id", "")),
            status=str(data.get("status", "CANCELLED")).upper(),
            cum_qty=float(data.get("filled_qty", 0.0) or 0.0),
            avg_price=float(data.get("avg_price", 0.0) or 0.0),
            event_ts=event_ts,
            egress_ip=self._egress_ip,
        )

    def get_orderbook(self) -> list[ExecutionReport]:
        if self._paper_trading:
            return list(self._paper_orders.values())
        data = self._request_with_backoff("GET", "/orders")
        rows = data.get("orders", []) if isinstance(data, dict) else []
        out: list[ExecutionReport] = []
        for r in rows:
            out.append(
                ExecutionReport(
                    client_order_id=str(r.get("client_order_id") or r.get("tag") or ""),
                    broker_order_id=str(r.get("order_id", "")),
                    status=str(r.get("status", "OPEN")).upper(),
                    cum_qty=float(r.get("filled_qty", 0.0) or 0.0),
                    avg_price=float(r.get("avg_price", 0.0) or 0.0),
                    event_ts=datetime.now().astimezone(),
                    egress_ip=self._egress_ip,
                )
            )
        return out

    def get_positions(self) -> dict[str, float]:
        if self._paper_trading:
            return {}
        data = self._request_with_backoff("GET", "/positions")
        rows = data.get("positions", []) if isinstance(data, dict) else []
        return {str(r["symbol"]).upper(): float(r["net_qty"]) for r in rows if abs(float(r.get("net_qty", 0.0))) > 1e-9}

    def get_tradebook(self) -> list[dict[str, Any]]:
        if self._paper_trading:
            return []
        data = self._request_with_backoff("GET", "/trades")
        return list(data.get("trades", [])) if isinstance(data, dict) else []
