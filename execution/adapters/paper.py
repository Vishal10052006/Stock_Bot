"""Deterministic broker adapter for execution-engine tests and paper mode.

This adapter intentionally performs no network I/O. It models order
acknowledgement/fills while preserving the same Execution Engine contract that a
real broker adapter must satisfy.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
import math

import pandas as pd

from execution.engine import (
    Fill,
    OrderRequest,
    OrderSide,
    OrderSnapshot,
    OrderStatus,
    PositionSnapshot,
)


@dataclass(frozen=True, slots=True)
class PaperAdapterConfig:
    """Deterministic paper assumptions."""

    slippage_bps: float = 5.0
    fee_bps: float = 2.0
    partial_fill_ratio: float = 1.0
    entry_order_style: str = "TAKER_MARKET"  # "TAKER_MARKET" or "PASSIVE_LIMIT_MICROPRICE"
    passive_fill_timeout_sec: float = 5.0

    def __post_init__(self) -> None:
        if (
            not math.isfinite(self.slippage_bps)
            or not math.isfinite(self.fee_bps)
            or self.slippage_bps < 0
            or self.fee_bps < 0
        ):
            raise ValueError("slippage_bps and fee_bps must be finite and non-negative")
        if not 0.0 < self.partial_fill_ratio <= 1.0:
            raise ValueError("partial_fill_ratio must be in (0, 1]")
        if self.entry_order_style not in {"TAKER_MARKET", "PASSIVE_LIMIT_MICROPRICE"}:
            raise ValueError("entry_order_style must be TAKER_MARKET or PASSIVE_LIMIT_MICROPRICE")


@dataclass
class ExecutionStyleStats:
    """Tracks fill rate, post-fill markout (10s/60s), and net slippage bps by order style."""

    style: str
    submitted: int = 0
    filled: int = 0
    slippage_bps_list: list[float] = None  # type: ignore[assignment]
    markout_10s_bps_list: list[float] = None  # type: ignore[assignment]
    markout_60s_bps_list: list[float] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.slippage_bps_list is None:
            self.slippage_bps_list = []
        if self.markout_10s_bps_list is None:
            self.markout_10s_bps_list = []
        if self.markout_60s_bps_list is None:
            self.markout_60s_bps_list = []

    @property
    def fill_rate(self) -> float:
        return (self.filled / self.submitted) if self.submitted > 0 else 0.0

    @property
    def avg_net_slippage_bps(self) -> float:
        return (sum(self.slippage_bps_list) / len(self.slippage_bps_list)) if self.slippage_bps_list else 0.0

    @property
    def avg_markout_10s_bps(self) -> float:
        return (sum(self.markout_10s_bps_list) / len(self.markout_10s_bps_list)) if self.markout_10s_bps_list else 0.0

    @property
    def avg_markout_60s_bps(self) -> float:
        return (sum(self.markout_60s_bps_list) / len(self.markout_60s_bps_list)) if self.markout_60s_bps_list else 0.0

    def to_dict(self) -> dict[str, float | int | str]:
        return {
            "style": self.style,
            "submitted": self.submitted,
            "filled": self.filled,
            "fill_rate": round(self.fill_rate, 4),
            "avg_net_slippage_bps": round(self.avg_net_slippage_bps, 3),
            "avg_markout_10s_bps": round(self.avg_markout_10s_bps, 3),
            "avg_markout_60s_bps": round(self.avg_markout_60s_bps, 3),
        }


class PaperBrokerAdapter:
    """In-memory paper broker with deterministic fills."""

    def __init__(
        self,
        config: PaperAdapterConfig | None = None,
        *,
        price_provider: Callable[[OrderRequest], float] | None = None,
    ) -> None:
        self.config = config or PaperAdapterConfig()
        self.price_provider = price_provider
        self._orders: dict[str, OrderSnapshot] = {}
        self._requests: dict[str, OrderRequest] = {}
        self._positions: dict[str, PositionSnapshot] = {}
        self._sequence = 0
        self.benchmark_stats: dict[str, ExecutionStyleStats] = {
            "TAKER_MARKET": ExecutionStyleStats("TAKER_MARKET"),
            "PASSIVE_LIMIT_MICROPRICE": ExecutionStyleStats("PASSIVE_LIMIT_MICROPRICE"),
        }

    def simulate_passive_limit_entry(
        self,
        order: OrderRequest,
        *,
        microprice: float,
        future_prices_and_volumes: list[tuple[float, float]] | None = None,
        queue_ahead_qty: float = 0.0,
        tick_size: float = 0.05,
        adverse_selection_bps: float = 0.0,
    ) -> OrderSnapshot:
        """Simulate a PASSIVE_LIMIT_MICROPRICE entry with strict cross-through rule & timeout.

        A passive BUY limit at ``P_lim`` ONLY fills if subsequent price strictly crosses
        below ``P_lim - tick_size`` (never touch-only fill). Vice versa for SELL.
        """
        stats = self.benchmark_stats["PASSIVE_LIMIT_MICROPRICE"]
        stats.submitted += 1
        limit_px = float(order.limit_price) if order.limit_price is not None else float(microprice)
        tick = max(0.0, float(tick_size))
        filled_px: float | None = None
        for px, _vol in (future_prices_and_volumes or ()):
            if order.side is OrderSide.BUY:
                if px <= limit_px - tick and (tick > 0 or px < limit_px):
                    filled_px = limit_px * (1.0 + max(0.0, float(adverse_selection_bps)) / 10_000.0)
                    break
            else:
                if px >= limit_px + tick and (tick > 0 or px > limit_px):
                    filled_px = limit_px * (1.0 - max(0.0, float(adverse_selection_bps)) / 10_000.0)
                    break

        self._sequence += 1
        if filled_px is None:
            snapshot = OrderSnapshot(
                broker_order_id=f"PAPER-{self._sequence:08d}",
                client_order_id=order.client_order_id,
                status=OrderStatus.EXPIRED,
                requested_quantity=order.quantity,
                filled_quantity=0.0,
                average_fill_price=None,
                reason=f"Passive limit expired after {self.config.passive_fill_timeout_sec}s.",
                updated_at=self._now(),
                fills=(),
            )
            self._orders[order.client_order_id] = snapshot
            self._requests[order.client_order_id] = order
            return snapshot

        fee = filled_px * order.quantity * self.config.fee_bps / 10_000.0
        fill = Fill(
            fill_id=f"PF-{self._sequence:08d}",
            client_order_id=order.client_order_id,
            quantity=order.quantity,
            price=filled_px,
            fee=fee,
            timestamp=self._now(),
        )
        stats.filled += 1
        slip_bps = (
            ((filled_px - microprice) / max(microprice, 1e-8)) * 10000.0
            if order.side is OrderSide.BUY
            else ((microprice - filled_px) / max(microprice, 1e-8)) * 10000.0
        )
        stats.slippage_bps_list.append(slip_bps)
        snapshot = OrderSnapshot(
            broker_order_id=f"PAPER-{self._sequence:08d}",
            client_order_id=order.client_order_id,
            status=OrderStatus.FILLED,
            requested_quantity=order.quantity,
            filled_quantity=order.quantity,
            average_fill_price=filled_px,
            reason="Passive limit microprice fill.",
            updated_at=fill.timestamp,
            fills=(fill,),
        )
        self._orders[order.client_order_id] = snapshot
        self._requests[order.client_order_id] = order
        self._apply_fill(order, fill)
        return snapshot

    def record_post_fill_markout(
        self,
        *,
        style: str,
        side: OrderSide,
        fill_price: float,
        price_10s: float | None = None,
        price_60s: float | None = None,
    ) -> None:
        stats = self.benchmark_stats.get(style)
        if stats is None or fill_price <= 0:
            return
        sign = 1.0 if side is OrderSide.BUY else -1.0
        if price_10s is not None and price_10s > 0:
            stats.markout_10s_bps_list.append(sign * ((price_10s - fill_price) / fill_price) * 10000.0)
        if price_60s is not None and price_60s > 0:
            stats.markout_60s_bps_list.append(sign * ((price_60s - fill_price) / fill_price) * 10000.0)

    def _now(self) -> pd.Timestamp:
        return pd.Timestamp(datetime.now(timezone.utc))

    def submit(self, order: OrderRequest) -> OrderSnapshot:
        if order.client_order_id in self._orders:
            return self._orders[order.client_order_id]

        self._sequence += 1
        price = (
            float(self.price_provider(order))
            if self.price_provider is not None
            else (
                float(order.limit_price)
                if order.limit_price is not None
                else 100.0
            )
        )
        if not math.isfinite(price) or price <= 0:
            raise ValueError("paper execution price must be positive and finite")

        ratio = self.config.partial_fill_ratio
        filled_quantity = order.quantity * ratio
        if ratio < 1.0:
            filled_quantity = float(int(filled_quantity))
            if filled_quantity <= 0:
                filled_quantity = min(order.quantity, 1.0)

        adverse = self.config.slippage_bps / 10_000.0
        if order.side is OrderSide.BUY:
            fill_price = price * (1.0 + adverse)
        else:
            fill_price = price * (1.0 - adverse)

        fee = fill_price * filled_quantity * self.config.fee_bps / 10_000.0
        fill = Fill(
            fill_id=f"PF-{self._sequence:08d}",
            client_order_id=order.client_order_id,
            quantity=filled_quantity,
            price=fill_price,
            fee=fee,
            timestamp=self._now(),
        )

        status = (
            OrderStatus.FILLED
            if filled_quantity >= order.quantity
            else OrderStatus.PARTIALLY_FILLED
        )
        snapshot = OrderSnapshot(
            broker_order_id=f"PAPER-{self._sequence:08d}",
            client_order_id=order.client_order_id,
            status=status,
            requested_quantity=order.quantity,
            filled_quantity=filled_quantity,
            average_fill_price=fill_price,
            reason="Deterministic paper fill.",
            updated_at=fill.timestamp,
            fills=(fill,),
        )
        self._orders[order.client_order_id] = snapshot
        self._requests[order.client_order_id] = order
        self._apply_fill(order, fill)
        taker_stats = self.benchmark_stats["TAKER_MARKET"]
        taker_stats.submitted += 1
        taker_stats.filled += 1
        taker_stats.slippage_bps_list.append(float(self.config.slippage_bps))
        return snapshot

    def fill_remaining(self, client_order_id: str, *, after_cancel: bool = False) -> OrderSnapshot:
        """Advance a paper order with its outstanding quantity.

        ``after_cancel=True`` models a broker race where cancellation loses
        to a fill that was already accepted by the broker.
        """
        prior = self._orders.get(client_order_id)
        order = self._requests.get(client_order_id)
        if prior is None or order is None:
            raise KeyError(f"paper order not found: {client_order_id}")
        allowed = {OrderStatus.PARTIALLY_FILLED}
        if after_cancel:
            allowed.add(OrderStatus.CANCELLED)
        if prior.status is OrderStatus.FILLED:
            return prior
        if prior.status not in allowed:
            raise ValueError(f"cannot complete partially filled order in state {prior.status.value}")

        remaining = prior.requested_quantity - prior.filled_quantity
        if remaining <= 0:
            return prior
        self._sequence += 1
        price = float(self.price_provider(order)) if self.price_provider is not None else (float(order.limit_price) if order.limit_price is not None else 100.0)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("paper execution price must be positive and finite")
        adverse = self.config.slippage_bps / 10_000.0
        fill_price = price * (1.0 + adverse if order.side is OrderSide.BUY else 1.0 - adverse)
        fee = fill_price * remaining * self.config.fee_bps / 10_000.0
        fill = Fill(fill_id=f"PF-{self._sequence:08d}", client_order_id=order.client_order_id, quantity=remaining, price=fill_price, fee=fee, timestamp=self._now())
        total = prior.filled_quantity + remaining
        snapshot = OrderSnapshot(
            broker_order_id=prior.broker_order_id, client_order_id=prior.client_order_id,
            status=OrderStatus.FILLED, requested_quantity=prior.requested_quantity,
            filled_quantity=total,
            average_fill_price=((prior.filled_quantity * float(prior.average_fill_price) + remaining * fill_price) / total),
            reason=("Deterministic completion after cancellation race." if after_cancel else "Deterministic completion of outstanding paper quantity."),
            updated_at=fill.timestamp, fills=prior.fills + (fill,),
        )
        self._orders[client_order_id] = snapshot
        self._apply_fill(order, fill)
        return snapshot
    def get_order(self, client_order_id: str) -> OrderSnapshot | None:
        return self._orders.get(client_order_id)

    def cancel(self, client_order_id: str) -> OrderSnapshot:
        prior = self._orders.get(client_order_id)
        if prior is None:
            raise KeyError(f"paper order not found: {client_order_id}")
        if prior.status in {OrderStatus.FILLED, OrderStatus.CANCELLED}:
            return prior
        snapshot = OrderSnapshot(
            broker_order_id=prior.broker_order_id,
            client_order_id=prior.client_order_id,
            status=OrderStatus.CANCELLED,
            requested_quantity=prior.requested_quantity,
            filled_quantity=prior.filled_quantity,
            average_fill_price=prior.average_fill_price,
            reason="Paper order cancelled.",
            updated_at=self._now(),
            fills=prior.fills,
        )
        self._orders[client_order_id] = snapshot
        return snapshot

    def positions(self) -> tuple[PositionSnapshot, ...]:
        # Return both long and short net positions. A negative quantity
        # is a valid short position and must not be silently discarded.
        return tuple(
            position
            for position in self._positions.values()
            if position.quantity != 0
        )

    def _apply_fill(self, order: OrderRequest, fill: Fill) -> None:
        """Update a signed net position from one fill.

        Positive quantity represents LONG exposure and negative quantity
        represents SHORT exposure. Reversals close existing exposure first
        and then open the residual quantity in the new direction.
        """
        symbol = order.symbol
        current = self._positions.get(symbol)
        current_qty = current.quantity if current is not None else 0.0
        signed_fill = fill.quantity if order.side is OrderSide.BUY else -fill.quantity

        if current_qty == 0.0:
            self._positions[symbol] = PositionSnapshot(
                symbol=symbol,
                quantity=signed_fill,
                average_price=fill.price,
            )
            return

        same_direction = (current_qty > 0 and signed_fill > 0) or (
            current_qty < 0 and signed_fill < 0
        )

        if same_direction:
            new_qty = current_qty + signed_fill
            weighted_price = (
                abs(current_qty) * current.average_price
                + abs(signed_fill) * fill.price
            ) / abs(new_qty)
            self._positions[symbol] = PositionSnapshot(
                symbol=symbol,
                quantity=new_qty,
                average_price=weighted_price,
            )
            return

        # Opposite-side fill closes existing exposure first.
        close_qty = min(abs(current_qty), abs(signed_fill))
        residual = abs(signed_fill) - close_qty
        if residual > 0:
            self._positions[symbol] = PositionSnapshot(
                symbol=symbol,
                quantity=residual if signed_fill > 0 else -residual,
                average_price=fill.price,
            )
        elif abs(current_qty) == close_qty:
            self._positions.pop(symbol, None)
        else:
            # A smaller opposite-side fill partially closes the existing
            # position. Reduce the signed quantity by the actual fill and
            # preserve the existing average entry price.
            remaining_qty = current_qty + signed_fill
            self._positions[symbol] = PositionSnapshot(
                symbol=symbol,
                quantity=remaining_qty,
                average_price=current.average_price,
            )




__all__ = ["ExecutionStyleStats", "PaperAdapterConfig", "PaperBrokerAdapter"]