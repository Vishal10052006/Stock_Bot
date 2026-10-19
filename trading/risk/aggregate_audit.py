"""Deterministic aggregate portfolio invariant auditor.

Audits continuous aggregate gross exposure, concurrent open positions,
daily filled trade limits, and single-order invariants across backtest steps.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backtesting.engine import BacktestResult


@dataclass(frozen=True, slots=True)
class AggregateAuditResult:
    """Immutable audit result evaluating portfolio-level and order-level invariants."""

    passed: bool
    peak_aggregate_gross_exposure: float
    max_gross_exposure_limit: float
    gross_exposure_violations: int
    peak_concurrent_open_positions: int
    max_open_positions_limit: int
    position_count_violations: int
    peak_daily_filled_trades: int
    max_trades_per_day_limit: int
    daily_trade_violations: int
    single_order_exposure_violations: int
    stop_risk_violations: int
    total_violations: int
    details: tuple[str, ...]


def audit_aggregate_portfolio_invariants(
    result: BacktestResult,
    *,
    max_gross_exposure_limit: float = 75_000.0,
    max_open_positions_limit: int = 3,
    max_trades_per_day_limit: int = 5,
    max_stop_risk_inr: float | None = None,
    risk_per_trade: float = 0.005,
    starting_equity: float = 100_000.0,
    slippage_bps: float = 5.0,
    tolerance: float = 1e-4,
) -> AggregateAuditResult:
    """Evaluate aggregate and per-trade invariants across simulation state transitions.

    Inspects:
    1. Instantaneous aggregate gross exposure at every execution step.
    2. Concurrent open positions at every execution step.
    3. Daily filled trade entries for each trading session.
    4. Individual order approved notionals.
    5. Individual order effective stop-loss dollar risks with dynamic equity and directional geometry.
    """
    gross_exposure_violations = 0
    position_count_violations = 0
    daily_trade_violations = 0
    single_order_exposure_violations = 0
    stop_risk_violations = 0

    peak_gross = 0.0
    peak_positions = 0
    peak_daily_trades = 0

    details: list[str] = []

    steps_by_order: dict[int, Any] = {
        id(s.order): s for s in result.steps if s.order is not None
    }
    steps_by_ts_sym: dict[tuple[Any, str], Any] = {
        (s.timestamp, s.symbol.upper()): s for s in result.steps
    }

    # 1. Step-level aggregate checks
    for step in result.steps:
        # Check aggregate open gross exposure recorded at this step
        step_gross = getattr(step, "gross_exposure", 0.0)
        if step_gross > peak_gross:
            peak_gross = step_gross

        if step_gross > max_gross_exposure_limit + tolerance:
            gross_exposure_violations += 1
            details.append(
                f"Aggregate gross exposure breach at {step.timestamp} ({step.symbol}): "
                f"₹{step_gross:.2f} > limit ₹{max_gross_exposure_limit:.2f}"
            )

        # Check concurrent open positions recorded at this step
        step_positions = getattr(step, "open_positions", 0)
        if step_positions > peak_positions:
            peak_positions = step_positions

        if step_positions > max_open_positions_limit:
            position_count_violations += 1
            details.append(
                f"Concurrent open positions breach at {step.timestamp} ({step.symbol}): "
                f"{step_positions} > limit {max_open_positions_limit}"
            )

        # 2. Individual decision invariants
        risk = step.risk
        if risk is not None and getattr(risk, "status", None) is not None:
            status_val = risk.status.value if hasattr(risk.status, "value") else str(risk.status)
            if status_val == "APPROVED":
                notional = getattr(risk, "approved_notional", 0.0)
                if notional > max_gross_exposure_limit + tolerance:
                    single_order_exposure_violations += 1
                    details.append(
                        f"Single-order notional breach at {step.timestamp} ({step.symbol}): "
                        f"₹{notional:.2f} > limit ₹{max_gross_exposure_limit:.2f}"
                    )

                if step.stop_price is not None:
                    qty = getattr(risk, "approved_quantity", 0.0)
                    stop_dist = abs(step.price - step.stop_price)
                    eff_risk = qty * stop_dist

                    step_equity = getattr(step, "equity", None)
                    if step_equity is not None and step_equity > 0:
                        decision_limit = step_equity * risk_per_trade
                    elif max_stop_risk_inr is not None:
                        decision_limit = max_stop_risk_inr
                    else:
                        decision_limit = starting_equity * risk_per_trade

                    if eff_risk > decision_limit + tolerance:
                        stop_risk_violations += 1
                        details.append(
                            f"Effective decision-time stop risk breach at {step.timestamp} ({step.symbol}): "
                            f"₹{eff_risk:.2f} > limit ₹{decision_limit:.2f}"
                        )

    # 3. Execution fill-time stop risk checks on filled orders
    filled_orders_checked = 0
    for order in result.orders:
        status_val = getattr(order.status, "value", str(order.status))
        if status_val == "FILLED":
            filled_orders_checked += 1
            stop_price = getattr(order, "stop_price", None)
            if stop_price is None or stop_price <= 0:
                stop_risk_violations += 1
                details.append(
                    f"Missing stop price evidence for filled order at {order.timestamp} ({order.symbol})"
                )
                continue

            direction = getattr(order, "direction", None)
            dir_name = getattr(direction, "name", str(direction)).upper()
            if dir_name not in {"LONG", "SHORT"}:
                stop_risk_violations += 1
                details.append(
                    f"Missing or invalid direction evidence for filled order at {order.timestamp} ({order.symbol}): {direction}"
                )
                continue

            # Directional fill-to-stop geometry verification
            if dir_name == "LONG" and order.fill_price <= stop_price:
                stop_risk_violations += 1
                details.append(
                    f"Invalid LONG stop geometry for order at {order.timestamp} ({order.symbol}): "
                    f"fill_price {order.fill_price:.2f} <= stop_price {stop_price:.2f}"
                )
                continue
            elif dir_name == "SHORT" and order.fill_price >= stop_price:
                stop_risk_violations += 1
                details.append(
                    f"Invalid SHORT stop geometry for order at {order.timestamp} ({order.symbol}): "
                    f"fill_price {order.fill_price:.2f} >= stop_price {stop_price:.2f}"
                )
                continue

            stop_dist = abs(order.fill_price - stop_price)
            eff_risk = order.quantity * stop_dist

            # Execution slippage allowance using requested open price convention
            req_price = getattr(order, "requested_price", None)
            if req_price is not None and req_price > 0:
                slippage_allowance = order.quantity * req_price * (slippage_bps / 10_000.0)
            else:
                slippage_allowance = getattr(order, "slippage_cost", order.quantity * order.fill_price * (slippage_bps / 10_000.0))

            step = steps_by_order.get(id(order)) or steps_by_ts_sym.get((order.timestamp, order.symbol.upper()))
            order_equity = getattr(step, "equity", None) if step is not None else None
            if order_equity is not None and order_equity > 0:
                per_trade_limit = order_equity * risk_per_trade
            elif max_stop_risk_inr is not None:
                per_trade_limit = max_stop_risk_inr
            else:
                per_trade_limit = starting_equity * risk_per_trade

            allowed_risk = per_trade_limit + slippage_allowance
            if eff_risk > allowed_risk + tolerance:
                stop_risk_violations += 1
                details.append(
                    f"Effective fill-time stop risk breach for order at {order.timestamp} ({order.symbol}): "
                    f"₹{eff_risk:.2f} > limit ₹{allowed_risk:.2f} "
                    f"(fill={order.fill_price:.2f}, stop={stop_price:.2f})"
                )

    # If orders list was empty but outcomes exist, verify outcomes
    if filled_orders_checked == 0 and result.outcomes:
        for outcome in result.outcomes:
            stop_price = getattr(outcome, "initial_stop_price", None) or getattr(outcome, "stop_price", None)
            if stop_price is None or stop_price <= 0:
                stop_risk_violations += 1
                details.append(
                    f"Missing stop price evidence for trade outcome at {outcome.entry_time} ({outcome.symbol})"
                )
                continue

            direction = getattr(outcome, "direction", None)
            dir_name = getattr(direction, "name", str(direction)).upper()
            if dir_name not in {"LONG", "SHORT"}:
                stop_risk_violations += 1
                details.append(
                    f"Missing or invalid direction evidence for trade outcome at {outcome.entry_time} ({outcome.symbol}): {direction}"
                )
                continue

            # Directional fill-to-stop geometry verification
            if dir_name == "LONG" and outcome.entry_price <= stop_price:
                stop_risk_violations += 1
                details.append(
                    f"Invalid LONG stop geometry for trade outcome at {outcome.entry_time} ({outcome.symbol}): "
                    f"entry_price {outcome.entry_price:.2f} <= stop_price {stop_price:.2f}"
                )
                continue
            elif dir_name == "SHORT" and outcome.entry_price >= stop_price:
                stop_risk_violations += 1
                details.append(
                    f"Invalid SHORT stop geometry for trade outcome at {outcome.entry_time} ({outcome.symbol}): "
                    f"entry_price {outcome.entry_price:.2f} >= stop_price {stop_price:.2f}"
                )
                continue

            stop_dist = abs(outcome.entry_price - stop_price)
            eff_risk = outcome.quantity * stop_dist

            rate = slippage_bps / 10_000.0
            req_price = outcome.entry_price / (1.0 + rate) if dir_name == "LONG" else outcome.entry_price / (1.0 - rate)
            slippage_allowance = outcome.quantity * req_price * rate

            step = steps_by_ts_sym.get((outcome.entry_time, outcome.symbol.upper()))
            outcome_equity = getattr(step, "equity", None) if step is not None else None
            if outcome_equity is not None and outcome_equity > 0:
                per_trade_limit = outcome_equity * risk_per_trade
            elif max_stop_risk_inr is not None:
                per_trade_limit = max_stop_risk_inr
            else:
                per_trade_limit = starting_equity * risk_per_trade

            allowed_risk = per_trade_limit + slippage_allowance
            if eff_risk > allowed_risk + tolerance:
                stop_risk_violations += 1
                details.append(
                    f"Effective fill-time stop risk breach for trade outcome at {outcome.entry_time} ({outcome.symbol}): "
                    f"₹{eff_risk:.2f} > limit ₹{allowed_risk:.2f} "
                    f"(entry={outcome.entry_price:.2f}, stop={stop_price:.2f})"
                )

    # 4. Daily filled trade entries check
    daily_counts: dict[object, int] = {}
    for order in result.orders:
        if order.status.value == "FILLED":
            day = order.timestamp.tz_convert("Asia/Kolkata").date()
            daily_counts[day] = daily_counts.get(day, 0) + 1

    for day, count in daily_counts.items():
        if count > peak_daily_trades:
            peak_daily_trades = count
        if count > max_trades_per_day_limit:
            daily_trade_violations += 1
            details.append(
                f"Daily filled entries breach on {day}: {count} > limit {max_trades_per_day_limit}"
            )

    total_violations = (
        gross_exposure_violations
        + position_count_violations
        + daily_trade_violations
        + single_order_exposure_violations
        + stop_risk_violations
    )

    passed = (total_violations == 0)

    return AggregateAuditResult(
        passed=passed,
        peak_aggregate_gross_exposure=peak_gross,
        max_gross_exposure_limit=max_gross_exposure_limit,
        gross_exposure_violations=gross_exposure_violations,
        peak_concurrent_open_positions=peak_positions,
        max_open_positions_limit=max_open_positions_limit,
        position_count_violations=position_count_violations,
        peak_daily_filled_trades=peak_daily_trades,
        max_trades_per_day_limit=max_trades_per_day_limit,
        daily_trade_violations=daily_trade_violations,
        single_order_exposure_violations=single_order_exposure_violations,
        stop_risk_violations=stop_risk_violations,
        total_violations=total_violations,
        details=tuple(details),
    )
