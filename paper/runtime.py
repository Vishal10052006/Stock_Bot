"""AB-34 deterministic paper-trading runtime.

Converts an approved ExecutionAuthorization into a simulated paper order,
applies configurable slippage/fees, maintains position state, and journals
fills. No broker/network calls are made.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

import pandas as pd

from typing import TYPE_CHECKING

from execution.trading_execution import (
    ExecutionAuthorization,
    ExecutionAuthorizationStatus,
)
from trading.strategy.models import StrategyDirection

if TYPE_CHECKING:
    from trading.paper.lifecycle import TradeOutcome


class PaperOrderStatus(str, Enum):
    FILLED = "FILLED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class PaperTradingConfig:
    """Deterministic paper execution costs and initial account capital."""

    slippage_bps: float = 5.0
    fee_bps: float = 2.0
    initial_equity: float = 100_000.0

    def __post_init__(self) -> None:
        for name, value in (
            ("slippage_bps", self.slippage_bps),
            ("fee_bps", self.fee_bps),
            ("initial_equity", self.initial_equity),
        ):
            if not math.isfinite(float(value)):
                raise ValueError(f"{name} must be finite")
        if self.slippage_bps < 0 or self.fee_bps < 0:
            raise ValueError("slippage_bps and fee_bps must be non-negative")
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be positive")


@dataclass(frozen=True, slots=True)
class PaperOrder:
    """Immutable paper order intent/result."""

    timestamp: pd.Timestamp
    symbol: str
    direction: StrategyDirection
    requested_price: float
    fill_price: float
    quantity: float
    status: PaperOrderStatus
    fees: float
    slippage_cost: float
    reason: str
    stop_price: float | None = None
    target_price: float | None = None

    def __post_init__(self) -> None:
        if pd.Timestamp(self.timestamp).tzinfo is None:
            raise ValueError("paper order timestamp must be timezone-aware")
        if not self.symbol.strip():
            raise ValueError("paper order symbol must not be empty")
        if not math.isfinite(float(self.quantity)) or self.quantity <= 0:
            raise ValueError("quantity must be positive and finite")
        if (
            not math.isfinite(float(self.requested_price))
            or not math.isfinite(float(self.fill_price))
            or self.requested_price <= 0
            or self.fill_price <= 0
        ):
            raise ValueError("prices must be positive and finite")
        if not math.isfinite(float(self.fees)) or self.fees < 0:
            raise ValueError("fees must be finite and non-negative")
        if not math.isfinite(float(self.slippage_cost)) or self.slippage_cost < 0:
            raise ValueError("slippage_cost must be finite and non-negative")
        if self.stop_price is not None:
            if not math.isfinite(float(self.stop_price)) or self.stop_price <= 0:
                raise ValueError("stop_price must be positive and finite")
        if self.target_price is not None:
            if not math.isfinite(float(self.target_price)) or self.target_price <= 0:
                raise ValueError("target_price must be positive and finite")


@dataclass(frozen=True, slots=True)
class PaperPosition:
    """Current single-symbol paper position state."""

    symbol: str
    direction: StrategyDirection
    quantity: float
    average_price: float
    realized_pnl: float = 0.0

    def __post_init__(self) -> None:
        if not self.symbol.strip():
            raise ValueError("paper position symbol must not be empty")
        if self.direction is StrategyDirection.NO_TRADE:
            raise ValueError("paper position direction cannot be NO_TRADE")
        if not math.isfinite(float(self.quantity)) or self.quantity < 0:
            raise ValueError("position quantity must be finite and non-negative")
        if not math.isfinite(float(self.average_price)) or self.average_price < 0:
            raise ValueError("average_price must be finite and non-negative")
        if not math.isfinite(float(self.realized_pnl)):
            raise ValueError("realized_pnl must be finite")
        if self.quantity > 0 and self.average_price <= 0:
            raise ValueError("average_price must be positive for open positions")


class PaperTradingRuntime:
    """Stateful deterministic paper runtime for one symbol."""

    def __init__(
        self,
        *,
        config: PaperTradingConfig | None = None,
    ) -> None:
        self.config = config or PaperTradingConfig()
        self._positions: dict[str, PaperPosition] = {}
        self._journal: list[PaperOrder] = []
        self._realized_pnl: float = 0.0

    @property
    def journal(self) -> tuple[PaperOrder, ...]:
        """Return immutable trade journal snapshot."""
        return tuple(self._journal)

    @property
    def positions(self) -> tuple[PaperPosition, ...]:
        """Return currently open paper positions."""
        return tuple(
            position
            for position in self._positions.values()
            if position.quantity > 0
        )

    @property
    def realized_pnl(self) -> float:
        """Return cumulative realized P&L including execution fees."""
        return self._realized_pnl

    def account_snapshot(
        self,
        prices: dict[str, float],
    ) -> tuple[float, float, float, float]:
        """Return equity, realized P&L, unrealized P&L and gross exposure.

        Prices must be the latest validated decision-time prices known to
        the caller. No future market value is inferred.
        """
        unrealized = 0.0
        gross_exposure = 0.0

        for position in self.positions:
            symbol = position.symbol.upper()
            if symbol not in prices:
                raise ValueError(
                    f"missing mark price for open position {symbol}"
                )

            price = float(prices[symbol])
            if not math.isfinite(price) or price <= 0:
                raise ValueError(
                    f"mark price for {symbol} must be positive and finite"
                )

            if position.direction is StrategyDirection.LONG:
                unrealized += (
                    price - position.average_price
                ) * position.quantity
            else:
                unrealized += (
                    position.average_price - price
                ) * position.quantity

            gross_exposure += price * position.quantity

        equity = (
            self.config.initial_equity
            + self._realized_pnl
            + unrealized
        )

        return (
            equity,
            self._realized_pnl,
            unrealized,
            gross_exposure,
        )

    def position(self, symbol: str) -> PaperPosition | None:
        """Return current position for a symbol."""
        return self._positions.get(symbol.upper())

    def submit(
        self,
        authorization: ExecutionAuthorization,
        *,
        price: float,
        quantity: float | None = None,
        stop_price: float | None = None,
        target_price: float | None = None,
    ) -> PaperOrder:
        """Simulate a fill only when ExecutionAuthorization is approved."""
        if not isinstance(authorization, ExecutionAuthorization):
            raise TypeError("authorization must be an ExecutionAuthorization")
        price = float(price)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("price must be positive and finite")

        if authorization.status is ExecutionAuthorizationStatus.AUTHORIZED:
            if authorization.approved_quantity <= 0:
                raise ValueError("authorized execution must carry a positive quantity")
            if quantity is not None and float(quantity) != authorization.approved_quantity:
                raise ValueError(
                    "paper execution quantity must exactly equal authorization approved quantity"
                )
            quantity = authorization.approved_quantity
        elif quantity is None or quantity <= 0:
            raise ValueError("blocked paper orders require a positive requested quantity")

        symbol = authorization.symbol.upper()

        if authorization.status is not ExecutionAuthorizationStatus.AUTHORIZED:
            order = PaperOrder(
                timestamp=authorization.timestamp,
                symbol=symbol,
                direction=authorization.direction,
                requested_price=price,
                fill_price=price,
                quantity=quantity,
                status=PaperOrderStatus.REJECTED,
                fees=0.0,
                slippage_cost=0.0,
                reason="Paper order blocked because authorization is not approved.",
                stop_price=stop_price,
                target_price=target_price,
            )
            self._journal.append(order)
            return order

        direction_sign = (
            1.0 if authorization.direction is StrategyDirection.LONG else -1.0
        )
        slippage_rate = self.config.slippage_bps / 10_000.0
        fill_price = price * (1.0 + direction_sign * slippage_rate)

        notional = fill_price * quantity
        fees = notional * self.config.fee_bps / 10_000.0
        slippage_cost = abs(fill_price - price) * quantity

        # Entry fees immediately reduce account equity.
        self._realized_pnl -= fees

        current = self._positions.get(symbol)
        order_direction = authorization.direction

        if current is None or current.quantity == 0:
            position = PaperPosition(
                symbol=symbol,
                direction=order_direction,
                quantity=quantity,
                average_price=fill_price,
                realized_pnl=-fees,
            )
        elif current.direction is order_direction:
            new_quantity = current.quantity + quantity
            weighted_price = (
                current.average_price * current.quantity
                + fill_price * quantity
            ) / new_quantity
            position = PaperPosition(
                symbol=symbol,
                direction=current.direction,
                quantity=new_quantity,
                average_price=weighted_price,
                realized_pnl=current.realized_pnl - fees,
            )
        else:
            # An opposite-side order first closes the existing exposure.
            close_quantity = min(quantity, current.quantity)
            if current.direction is StrategyDirection.LONG:
                realized = (
                    fill_price - current.average_price
                ) * close_quantity
            else:
                realized = (
                    current.average_price - fill_price
                ) * close_quantity

            remaining_current = current.quantity - close_quantity
            remaining_order = quantity - close_quantity

            # Fees are charged once for the complete submitted order.
            self._realized_pnl += realized
            realized_pnl = current.realized_pnl + realized - fees

            if remaining_order > 0:
                # The excess opposite-side quantity opens a new position.
                position = PaperPosition(
                    symbol=symbol,
                    direction=order_direction,
                    quantity=remaining_order,
                    average_price=fill_price,
                    realized_pnl=realized_pnl,
                )
            elif remaining_current > 0:
                position = PaperPosition(
                    symbol=symbol,
                    direction=current.direction,
                    quantity=remaining_current,
                    average_price=current.average_price,
                    realized_pnl=realized_pnl,
                )
            else:
                position = PaperPosition(
                    symbol=symbol,
                    direction=current.direction,
                    quantity=0.0,
                    average_price=0.0,
                    realized_pnl=realized_pnl,
                )

        self._positions[symbol] = position

        order = PaperOrder(
            timestamp=authorization.timestamp,
            symbol=symbol,
            direction=authorization.direction,
            requested_price=price,
            fill_price=fill_price,
            quantity=quantity,
            status=PaperOrderStatus.FILLED,
            fees=fees,
            slippage_cost=slippage_cost,
            reason="Paper fill simulated deterministically.",
            stop_price=stop_price,
            target_price=target_price,
        )
        self._journal.append(order)
        return order

    def has_open_position(self, symbol: str) -> bool:
        """Return True if an open position with positive quantity exists for symbol."""
        position = self._positions.get(symbol.strip().upper())
        return position is not None and position.quantity > 0

    def apply_exit(self, outcome: TradeOutcome) -> None:
        """Apply an exit outcome from the exit engine to runtime positions and accounting."""
        if not hasattr(outcome, "symbol") or not hasattr(outcome, "net_pnl"):
            raise TypeError("outcome must be a TradeOutcome")
        symbol = str(outcome.symbol).strip().upper()
        current = self._positions.get(symbol)
        if current is None or current.quantity <= 0:
            return

        # Settle accounting:
        # On entry, runtime._realized_pnl deducted entry fees (recorded in current.realized_pnl as -entry_fees).
        # Adding (outcome.net_pnl - current.realized_pnl) brings cumulative realized P&L
        # to reflect the net trade P&L (since -entry_fees + net_pnl - (-entry_fees) == net_pnl).
        self._realized_pnl += float(outcome.net_pnl - current.realized_pnl)

        self._positions[symbol] = PaperPosition(
            symbol=symbol,
            direction=current.direction,
            quantity=0.0,
            average_price=0.0,
            realized_pnl=float(outcome.net_pnl),
        )

    def mark_to_market(self, symbol: str, price: float) -> float:
        """Return unrealized + realized PnL for the current paper position."""
        symbol = symbol.upper()
        position = self._positions.get(symbol)
        if position is None:
            return 0.0
        price = float(price)
        if not math.isfinite(price) or price <= 0:
            raise ValueError("mark price must be positive and finite")
        if position.direction is StrategyDirection.LONG:
            unrealized = (
                price - position.average_price
            ) * position.quantity
        else:
            unrealized = (
                position.average_price - price
            ) * position.quantity

        return position.realized_pnl + unrealized
