"""Deterministic historical trade execution simulation and cost modeling for Module M5.

Models order fills, spread, slippage, and fees without ever contacting a live broker.
Guarantees execution timing causality (no impossible fills before signal generation).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping, Sequence
import pandas as pd

from market.candles.models import Candle
from trading.decision.contracts import CanonicalDecisionRecord, DecisionStatus
from trading.replay.contracts import SimulatedFill, SimulatedTrade


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


@dataclass
class _OpenPosition:
    trade_id: str
    symbol: str
    direction: str  # BUY or SELL
    entry_time: datetime
    entry_price: float
    entry_base_price: float
    quantity: float
    stop_loss: float | None
    target: float | None
    entry_fees: float
    entry_slippage: float
    max_holding_minutes: float


class ExecutionSimulator:
    """Deterministic trade simulation engine with realistic slippage and transaction costs."""

    def __init__(
        self,
        initial_capital: float = 500_000.0,
        slippage_bps: float = 5.0,
        fee_bps: float = 2.0,
        max_holding_minutes: float = 60.0,
        fixed_allocation_per_trade: float = 50_000.0,
    ) -> None:
        self.initial_capital = initial_capital
        self.slippage_bps = slippage_bps
        self.fee_bps = fee_bps
        self.max_holding_minutes = max_holding_minutes
        self.fixed_allocation_per_trade = fixed_allocation_per_trade

        self.cash = initial_capital
        self._open_positions: dict[str, _OpenPosition] = {}
        self._completed_trades: list[SimulatedTrade] = []
        self._fills: list[SimulatedFill] = []
        self._trade_counter = 0

    @property
    def completed_trades(self) -> tuple[SimulatedTrade, ...]:
        return tuple(self._completed_trades)

    @property
    def fills(self) -> tuple[SimulatedFill, ...]:
        return tuple(self._fills)

    @property
    def open_positions_count(self) -> int:
        return len(self._open_positions)

    def current_equity(self, current_prices: Mapping[str, float]) -> float:
        """Calculate total account equity = cash + market value of open positions."""
        equity = self.cash
        for sym, pos in self._open_positions.items():
            mark = current_prices.get(sym, pos.entry_price)
            if pos.direction == "BUY":
                unrealized = (mark - pos.entry_price) * pos.quantity
            else:
                unrealized = (pos.entry_price - mark) * pos.quantity
            equity += unrealized
        return equity

    def update_positions_on_candle(
        self,
        candle: Candle,
        current_time: datetime,
    ) -> list[SimulatedTrade]:
        """Check open positions against current bar high/low/close for exits."""
        symbol = candle.symbol.upper()
        if symbol not in self._open_positions:
            return []

        pos = self._open_positions[symbol]
        cur_utc = _require_aware(current_time, "current_time")
        exited_trades: list[SimulatedTrade] = []

        exit_price: float | None = None
        exit_reason: str | None = None

        holding_minutes = (cur_utc - pos.entry_time).total_seconds() / 60.0

        if pos.direction == "BUY":
            # Check stop loss
            if pos.stop_loss is not None and candle.low <= pos.stop_loss:
                exit_price = pos.stop_loss
                exit_reason = "STOP_LOSS"
            # Check target
            elif pos.target is not None and candle.high >= pos.target:
                exit_price = pos.target
                exit_reason = "TARGET"
            # Check time expiry
            elif holding_minutes >= pos.max_holding_minutes:
                exit_price = candle.close
                exit_reason = "TIME_EXPIRY"
        else:  # SELL
            if pos.stop_loss is not None and candle.high >= pos.stop_loss:
                exit_price = pos.stop_loss
                exit_reason = "STOP_LOSS"
            elif pos.target is not None and candle.low <= pos.target:
                exit_price = pos.target
                exit_reason = "TARGET"
            elif holding_minutes >= pos.max_holding_minutes:
                exit_price = candle.close
                exit_reason = "TIME_EXPIRY"

        if exit_price is not None and exit_reason is not None:
            # Apply exit slippage and fees
            slippage_cost = exit_price * (self.slippage_bps / 10_000.0)
            if pos.direction == "BUY":
                realized_exit = exit_price - slippage_cost
            else:
                realized_exit = exit_price + slippage_cost

            exit_fee = realized_exit * pos.quantity * (self.fee_bps / 10_000.0)

            # Record exit fill
            exit_fill_id = f"FILL-X-{pos.trade_id}"
            exit_fill = SimulatedFill(
                fill_id=exit_fill_id,
                order_id=pos.trade_id,
                symbol=pos.symbol,
                timestamp=cur_utc,
                direction="SELL" if pos.direction == "BUY" else "BUY",
                quantity=pos.quantity,
                price=realized_exit,
                slippage=slippage_cost * pos.quantity,
                fees=exit_fee,
                net_notional=realized_exit * pos.quantity,
            )
            self._fills.append(exit_fill)

            # PnL accounting
            if pos.direction == "BUY":
                gross_pnl = (exit_price - pos.entry_base_price) * pos.quantity
            else:
                gross_pnl = (pos.entry_base_price - exit_price) * pos.quantity

            total_slippage = pos.entry_slippage + (slippage_cost * pos.quantity)
            total_fees = pos.entry_fees + exit_fee
            net_pnl = gross_pnl - total_slippage - total_fees

            return_pct = (net_pnl / (pos.entry_price * pos.quantity)) * 100.0 if pos.entry_price > 0 else 0.0

            # Update cash balance
            self.cash += (pos.entry_price * pos.quantity) + net_pnl

            trade = SimulatedTrade(
                trade_id=pos.trade_id,
                symbol=pos.symbol,
                direction=pos.direction,
                entry_time=pos.entry_time,
                entry_price=pos.entry_price,
                exit_time=cur_utc,
                exit_price=realized_exit,
                quantity=pos.quantity,
                gross_pnl=gross_pnl,
                net_pnl=net_pnl,
                total_fees=pos.entry_fees + exit_fee,
                total_slippage=pos.entry_slippage + (slippage_cost * pos.quantity),
                return_pct=return_pct,
                holding_period_minutes=holding_minutes,
                exit_reason=exit_reason,
            )
            self._completed_trades.append(trade)
            exited_trades.append(trade)
            del self._open_positions[symbol]

        return exited_trades

    def process_decision(
        self,
        decision: CanonicalDecisionRecord,
        current_candle: Candle,
    ) -> SimulatedFill | None:
        """If decision is eligible for execution and capacity exists, simulate entry fill."""
        if decision.decision_status != DecisionStatus.ELIGIBLE_FOR_REVIEW:
            return None

        symbol = decision.symbol.upper()
        if symbol in self._open_positions:
            return None  # Symbol already open

        # Determine signal direction and parameters
        strat = decision.strategy_assessment or {}
        direction = str(strat.get("direction", "BUY")).upper()
        if direction not in {"BUY", "SELL", "LONG", "SHORT"}:
            return None
        direction_norm = "BUY" if direction in {"BUY", "LONG"} else "SELL"

        base_price = current_candle.close
        if base_price <= 0:
            return None

        # Sizing: use fixed allocation bounded by cash
        capital_to_use = min(self.cash * 0.95, self.fixed_allocation_per_trade)
        if capital_to_use < base_price:
            return None

        quantity = float(int(capital_to_use / base_price))
        if quantity <= 0:
            return None

        # Apply entry slippage and fee
        slippage_per_share = base_price * (self.slippage_bps / 10_000.0)
        entry_price = base_price + slippage_per_share if direction_norm == "BUY" else base_price - slippage_per_share
        entry_fee = entry_price * quantity * (self.fee_bps / 10_000.0)
        entry_slippage = slippage_per_share * quantity

        self._trade_counter += 1
        trade_id = f"TRD-{symbol}-{self._trade_counter}"
        fill_id = f"FILL-E-{trade_id}"
        entry_time = _require_aware(decision.decision_time, "decision_time")

        fill = SimulatedFill(
            fill_id=fill_id,
            order_id=trade_id,
            symbol=symbol,
            timestamp=entry_time,
            direction=direction_norm,
            quantity=quantity,
            price=entry_price,
            slippage=entry_slippage,
            fees=entry_fee,
            net_notional=entry_price * quantity,
        )
        self._fills.append(fill)

        # Deduct initial cost
        self.cash -= (entry_price * quantity) + entry_fee

        sl = strat.get("sl", strat.get("stop_loss", strat.get("stop_price")))
        target = strat.get("target", strat.get("target_price"))

        self._open_positions[symbol] = _OpenPosition(
            trade_id=trade_id,
            symbol=symbol,
            direction=direction_norm,
            entry_time=entry_time,
            entry_price=entry_price,
            entry_base_price=base_price,
            quantity=quantity,
            stop_loss=float(sl) if sl is not None else None,
            target=float(target) if target is not None else None,
            entry_fees=entry_fee,
            entry_slippage=entry_slippage,
            max_holding_minutes=self.max_holding_minutes,
        )

        return fill
