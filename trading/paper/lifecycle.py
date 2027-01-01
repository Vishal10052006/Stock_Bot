"""AB-36 paper trade lifecycle and outcome capture.

Keeps trade outcome accounting separate from the execution runtime.  The
lifecycle consumes already-filled paper orders and causal market marks; it
does not place orders or modify risk authorization.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math

import pandas as pd

from paper.runtime import PaperOrder, PaperOrderStatus
from trading.strategy.models import StrategyDirection


class TradeLifecycleStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


@dataclass(frozen=True, slots=True)
class TradeOutcome:
    """Immutable outcome record for one completed paper trade."""

    symbol: str
    direction: StrategyDirection
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fees: float
    slippage_cost: float
    net_pnl: float
    holding_minutes: float
    mae: float
    mfe: float
    status: TradeLifecycleStatus = TradeLifecycleStatus.CLOSED
    cost_breakdown: dict[str, float] | None = None
    stop_price: float | None = None
    risk_inr: float | None = None
    realized_r: float | None = None

    def __post_init__(self) -> None:
        if self.entry_time.tzinfo is None or self.exit_time.tzinfo is None:
            raise ValueError("trade timestamps must be timezone-aware")
        if self.exit_time < self.entry_time:
            raise ValueError("exit_time must not precede entry_time")
        numeric_fields = (
            ("entry_price", self.entry_price),
            ("exit_price", self.exit_price),
            ("quantity", self.quantity),
            ("gross_pnl", self.gross_pnl),
            ("fees", self.fees),
            ("slippage_cost", self.slippage_cost),
            ("net_pnl", self.net_pnl),
            ("holding_minutes", self.holding_minutes),
            ("mae", self.mae),
            ("mfe", self.mfe),
        )
        for name, value in numeric_fields:
            if not math.isfinite(float(value)):
                raise ValueError(f"{name} must be finite")
        if self.entry_price <= 0 or self.exit_price <= 0:
            raise ValueError("trade prices must be positive")
        if self.quantity <= 0:
            raise ValueError("trade quantity must be positive")
        if self.fees < 0 or self.slippage_cost < 0:
            raise ValueError("fees and slippage_cost must be non-negative")
        if self.mae > 0 or self.mfe < 0:
            raise ValueError("MAE must be <= 0 and MFE must be >= 0")
        if self.stop_price is not None:
            if not math.isfinite(float(self.stop_price)) or float(self.stop_price) <= 0:
                raise ValueError("stop_price must be positive and finite")
        if self.risk_inr is not None:
            if not math.isfinite(float(self.risk_inr)) or float(self.risk_inr) < 0:
                raise ValueError("risk_inr must be finite and non-negative")
        if self.realized_r is not None and not math.isfinite(float(self.realized_r)):
            raise ValueError("realized_r must be finite")


class PaperTradeLifecycle:
    """Track one open trade per symbol and close it into an outcome record."""

    def __init__(self) -> None:
        self._open: dict[str, dict[str, object]] = {}
        self._outcomes: list[TradeOutcome] = []

    @property
    def outcomes(self) -> tuple[TradeOutcome, ...]:
        """Return completed outcomes in chronological close order."""
        return tuple(self._outcomes)

    def open(self, order: PaperOrder, *, stop_price: float | None = None) -> None:
        """Open a lifecycle record from a filled paper order."""
        if not isinstance(order, PaperOrder):
            raise TypeError("order must be a PaperOrder")
        if order.status is not PaperOrderStatus.FILLED:
            raise ValueError("only FILLED paper orders can open a trade")

        symbol = order.symbol.upper()
        if symbol in self._open:
            raise ValueError(f"trade already open for {symbol}")

        clean_stop: float | None = None
        risk_per_unit: float | None = None
        if stop_price is not None:
            sp = float(stop_price)
            if not math.isfinite(sp) or sp <= 0:
                raise ValueError("stop_price must be positive and finite")
            clean_stop = sp
            raw_risk = (
                float(order.fill_price) - sp
                if order.direction is StrategyDirection.LONG
                else sp - float(order.fill_price)
            )
            if raw_risk <= 0:
                raw_risk = (
                    float(order.requested_price) - sp
                    if order.direction is StrategyDirection.LONG
                    else sp - float(order.requested_price)
                )
            if math.isfinite(raw_risk) and raw_risk > 0:
                risk_per_unit = float(raw_risk)

        self._open[symbol] = {
            "order": order,
            "quantity": order.quantity,
            "entry_fees": order.fees,
            "entry_slippage_cost": order.slippage_cost,
            "entry_cost_breakdown": (
                dict(order.cost_breakdown)
                if getattr(order, "cost_breakdown", None) is not None
                else None
            ),
            "mae": 0.0,
            "mfe": 0.0,
            "stop_price": clean_stop,
            "risk_per_unit": risk_per_unit,
        }

    def mark(self, symbol: str, *, timestamp: pd.Timestamp, price: float) -> None:
        """Update MAE/MFE using a causal market price mark."""
        symbol = symbol.upper()
        if symbol not in self._open:
            raise KeyError(f"no open trade for {symbol}")
        if not math.isfinite(float(price)) or price <= 0:
            raise ValueError("mark price must be positive and finite")

        timestamp = pd.Timestamp(timestamp)
        if timestamp.tzinfo is None:
            raise ValueError("mark timestamp must be timezone-aware")

        record = self._open[symbol]
        order = record["order"]
        assert isinstance(order, PaperOrder)
        quantity = float(record["quantity"])
        if timestamp < order.timestamp:
            raise ValueError("mark timestamp must not precede entry")

        signed_move = (
            price - order.fill_price
            if order.direction is StrategyDirection.LONG
            else order.fill_price - price
        )
        record["mae"] = min(float(record["mae"]), signed_move * quantity)
        record["mfe"] = max(float(record["mfe"]), signed_move * quantity)

    def close_partial(
        self,
        symbol: str,
        *,
        timestamp: pd.Timestamp,
        price: float,
        quantity: float,
        exit_fees: float = 0.0,
        exit_slippage_cost: float = 0.0,
        reference_price: float | None = None,
        exit_cost_breakdown: dict[str, float | str] | None = None,
    ) -> TradeOutcome:
        """Close part or all of an open trade without losing lifecycle state.\n\n        ``price`` is the actual execution price. ``reference_price`` is the\n        decision/reference market price used to compute gross P&L before\n        explicit execution slippage. Keeping these distinct prevents\n        execution slippage from being embedded in gross P&L and then deducted\n        a second time from net P&L.\n        """
        symbol = symbol.upper()
        if symbol not in self._open:
            raise KeyError(f"no open trade for {symbol}")
        if (
            not math.isfinite(float(price))
            or not math.isfinite(float(quantity))
            or price <= 0
            or quantity <= 0
        ):
            raise ValueError("price and quantity must be positive and finite")
        if (
            not math.isfinite(float(exit_fees))
            or not math.isfinite(float(exit_slippage_cost))
            or exit_fees < 0
            or exit_slippage_cost < 0
        ):
            raise ValueError("exit costs must be finite and non-negative")

        if reference_price is None:
            reference_price = price
        elif (
            not math.isfinite(float(reference_price))
            or reference_price <= 0
        ):
            raise ValueError("reference_price must be positive and finite")

        if exit_slippage_cost > 0 and reference_price == price:
            raise ValueError(
                "reference_price must differ from execution price when "
                "exit_slippage_cost is non-zero"
            )

        timestamp = pd.Timestamp(timestamp)
        if timestamp.tzinfo is None:
            raise ValueError("exit timestamp must be timezone-aware")

        record = self._open[symbol]
        order = record["order"]
        assert isinstance(order, PaperOrder)
        current_quantity = float(record["quantity"])
        if quantity > current_quantity + 1e-12:
            raise ValueError("partial close quantity exceeds open quantity")
        if timestamp < order.timestamp:
            raise ValueError("exit timestamp must not precede entry")

        signed_unit_pnl = (
            reference_price - order.requested_price
            if order.direction is StrategyDirection.LONG
            else order.requested_price - reference_price
        )
        gross_pnl = signed_unit_pnl * quantity
        entry_fee_share = float(record["entry_fees"]) * quantity / current_quantity
        entry_slippage_share = float(record["entry_slippage_cost"]) * quantity / current_quantity
        share_ratio = quantity / current_quantity

        combined_breakdown: dict[str, float] | None = None
        entry_bd = record.get("entry_cost_breakdown")
        if entry_bd is not None or exit_cost_breakdown is not None:
            combined_breakdown = {}
            fee_keys = (
                "brokerage",
                "exchange_transaction",
                "stt",
                "gst",
                "sebi",
                "ipft",
                "stamp_duty",
            )
            for key in fee_keys:
                entry_val = float(entry_bd.get(key, 0.0)) * share_ratio if isinstance(entry_bd, dict) else 0.0
                exit_val = float(exit_cost_breakdown.get(key, 0.0)) if isinstance(exit_cost_breakdown, dict) else 0.0
                combined_breakdown[key] = entry_val + exit_val
            combined_breakdown["total"] = sum(combined_breakdown.values())

        net_pnl_val = gross_pnl - entry_fee_share - exit_fees - entry_slippage_share - exit_slippage_cost
        risk_per_unit = record.get("risk_per_unit")
        stop_price_val = record.get("stop_price")
        partial_risk_inr: float | None = None
        partial_realized_r: float | None = None
        if risk_per_unit is not None and float(risk_per_unit) > 0:
            partial_risk_inr = float(risk_per_unit) * float(quantity)
            partial_realized_r = float(net_pnl_val) / partial_risk_inr

        outcome = TradeOutcome(
            symbol=symbol,
            direction=order.direction,
            entry_time=order.timestamp,
            exit_time=timestamp,
            entry_price=order.fill_price,
            exit_price=price,
            quantity=quantity,
            gross_pnl=gross_pnl,
            fees=entry_fee_share + exit_fees,
            slippage_cost=entry_slippage_share + exit_slippage_cost,
            net_pnl=net_pnl_val,
            holding_minutes=(timestamp - order.timestamp).total_seconds() / 60.0,
            mae=float(record["mae"]),
            mfe=float(record["mfe"]),
            cost_breakdown=combined_breakdown,
            stop_price=(float(stop_price_val) if stop_price_val is not None else None),
            risk_inr=partial_risk_inr,
            realized_r=partial_realized_r,
        )
        self._outcomes.append(outcome)

        remaining = current_quantity - quantity
        if remaining <= 1e-12:
            self._open.pop(symbol)
        else:
            record["quantity"] = remaining
            record["entry_fees"] = float(record["entry_fees"]) - entry_fee_share
            record["entry_slippage_cost"] = float(record["entry_slippage_cost"]) - entry_slippage_share
            if isinstance(entry_bd, dict):
                for key in (
                    "brokerage",
                    "exchange_transaction",
                    "stt",
                    "gst",
                    "sebi",
                    "ipft",
                    "stamp_duty",
                ):
                    if key in entry_bd:
                        entry_bd[key] = float(entry_bd[key]) * (1.0 - share_ratio)
            record["mae"] = 0.0
            record["mfe"] = 0.0

        return outcome

    def close(
        self,
        symbol: str,
        *,
        timestamp: pd.Timestamp,
        price: float,
        exit_fees: float = 0.0,
        exit_slippage_cost: float = 0.0,
        reference_price: float | None = None,
        exit_cost_breakdown: dict[str, float | str] | None = None,
    ) -> TradeOutcome:
        """Close an open trade and create its immutable outcome record."""
        symbol = symbol.upper()
        if symbol not in self._open:
            raise KeyError(f"no open trade for {symbol}")
        if price <= 0:
            raise ValueError("exit price must be positive")
        if exit_fees < 0:
            raise ValueError("exit_fees must be non-negative")
        if exit_slippage_cost < 0:
            raise ValueError("exit_slippage_cost must be non-negative")

        timestamp = pd.Timestamp(timestamp)
        if timestamp.tzinfo is None:
            raise ValueError("exit timestamp must be timezone-aware")

        record = self._open[symbol]
        order = record["order"]
        assert isinstance(order, PaperOrder)

        return self.close_partial(
            symbol,
            timestamp=timestamp,
            price=price,
            quantity=float(record["quantity"]),
            exit_fees=exit_fees,
            exit_slippage_cost=exit_slippage_cost,
            reference_price=reference_price,
            exit_cost_breakdown=exit_cost_breakdown,
        )
