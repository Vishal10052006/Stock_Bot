"""Dual-Mode Intrabar & Passive Limit Fill Simulator.

Implements:
1. Dual-mode intrabar SL/TP resolution:
   - ``STOP_FIRST`` (pessimistic default): if both SL and TP fall inside [Low, High],
     stop-loss triggers first.
   - ``TARGET_FIRST`` (diagnostic only): take-profit triggers first on ambiguous bars.
2. Gap-through open fills: if bar open gaps past SL or TP, fill occurs at bar open
   (worst-case realistic execution) rather than optimistic limit/stop level.
3. Passive limit order realism: requires price to trade strictly through the limit
   level by at least 1 tick (``<= limit - tick`` for BUY, ``>= limit + tick`` for SELL);
   touch-equals-fill is never permitted.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math


class IntrabarOrder(str, Enum):
    STOP_FIRST = "STOP_FIRST"
    TARGET_FIRST = "TARGET_FIRST"


class ExitReason(str, Enum):
    STOP_LOSS = "STOP_LOSS"
    TARGET_PROFIT = "TARGET_PROFIT"
    TIME_STOP = "TIME_STOP"
    NONE = "NONE"


@dataclass(frozen=True, slots=True)
class IntrabarExitResult:
    triggered: bool
    reason: ExitReason
    exit_price: float
    ambiguous_bar: bool
    gapped_through: bool


def resolve_intrabar_exit(
    *,
    direction: str,
    bar_open: float,
    bar_high: float,
    bar_low: float,
    stop_price: float,
    target_price: float,
    mode: IntrabarOrder | str = IntrabarOrder.STOP_FIRST,
) -> IntrabarExitResult:
    """Resolve intrabar SL/TP hit with gap-through open and dual-mode tie-breaking."""
    dir_norm = direction.strip().upper()
    if dir_norm not in {"LONG", "SHORT"}:
        raise ValueError(f"Invalid direction: {direction!r}")
    mode_enum = IntrabarOrder(mode)

    for name, val in (
        ("bar_open", bar_open),
        ("bar_high", bar_high),
        ("bar_low", bar_low),
        ("stop_price", stop_price),
        ("target_price", target_price),
    ):
        if not math.isfinite(val) or val <= 0:
            raise ValueError(f"{name} must be finite and positive, got {val!r}")
    if bar_low > bar_high:
        raise ValueError(f"bar_low ({bar_low}) > bar_high ({bar_high})")

    if dir_norm == "LONG":
        stop_hit = bar_low <= stop_price
        target_hit = bar_high >= target_price
        gap_stop = bar_open <= stop_price
        gap_target = bar_open >= target_price
    else:
        stop_hit = bar_high >= stop_price
        target_hit = bar_low <= target_price
        gap_stop = bar_open >= stop_price
        gap_target = bar_open <= target_price

    ambiguous = bool(stop_hit and target_hit)
    if not stop_hit and not target_hit:
        return IntrabarExitResult(
            triggered=False,
            reason=ExitReason.NONE,
            exit_price=0.0,
            ambiguous_bar=False,
            gapped_through=False,
        )

    # Gap-through at open takes immediate precedence
    if gap_stop and not gap_target:
        return IntrabarExitResult(
            triggered=True,
            reason=ExitReason.STOP_LOSS,
            exit_price=float(bar_open),
            ambiguous_bar=ambiguous,
            gapped_through=True,
        )
    if gap_target and not gap_stop:
        return IntrabarExitResult(
            triggered=True,
            reason=ExitReason.TARGET_PROFIT,
            exit_price=float(bar_open),
            ambiguous_bar=ambiguous,
            gapped_through=True,
        )
    if gap_stop and gap_target:
        reason = (
            ExitReason.STOP_LOSS
            if mode_enum == IntrabarOrder.STOP_FIRST
            else ExitReason.TARGET_PROFIT
        )
        return IntrabarExitResult(
            triggered=True,
            reason=reason,
            exit_price=float(bar_open),
            ambiguous_bar=True,
            gapped_through=True,
        )

    if stop_hit and (not target_hit or mode_enum == IntrabarOrder.STOP_FIRST):
        return IntrabarExitResult(
            triggered=True,
            reason=ExitReason.STOP_LOSS,
            exit_price=float(stop_price),
            ambiguous_bar=ambiguous,
            gapped_through=False,
        )

    return IntrabarExitResult(
        triggered=True,
        reason=ExitReason.TARGET_PROFIT,
        exit_price=float(target_price),
        ambiguous_bar=ambiguous,
        gapped_through=False,
    )


@dataclass(frozen=True, slots=True)
class PassiveLimitFillResult:
    filled: bool
    fill_price: float | None
    traded_through_ticks: float


def simulate_passive_limit_fill(
    *,
    side: str,
    limit_price: float,
    bar_low: float,
    bar_high: float,
    tick_size: float = 0.05,
    bar_open: float | None = None,
) -> PassiveLimitFillResult:
    """Require price to trade strictly through limit_price by >= 1 tick (never touch-equals-fill)."""
    side_norm = side.strip().upper()
    if side_norm not in {"BUY", "SELL"}:
        raise ValueError(f"Invalid side: {side!r}")
    if not math.isfinite(limit_price) or limit_price <= 0:
        raise ValueError(f"limit_price must be finite and positive, got {limit_price!r}")
    if not math.isfinite(tick_size) or tick_size <= 0:
        raise ValueError(f"tick_size must be finite and positive, got {tick_size!r}")
    if not math.isfinite(bar_low) or not math.isfinite(bar_high) or bar_low > bar_high:
        raise ValueError(f"Invalid bar_low/bar_high: {bar_low}, {bar_high}")

    if side_norm == "BUY":
        if bar_low <= limit_price - tick_size + 1e-12:
            fill_px = min(limit_price, bar_open) if bar_open is not None and bar_open < limit_price else limit_price
            ticks = (limit_price - bar_low) / tick_size
            return PassiveLimitFillResult(filled=True, fill_price=float(fill_px), traded_through_ticks=float(ticks))
        return PassiveLimitFillResult(filled=False, fill_price=None, traded_through_ticks=0.0)

    if bar_high >= limit_price + tick_size - 1e-12:
        fill_px = max(limit_price, bar_open) if bar_open is not None and bar_open > limit_price else limit_price
        ticks = (bar_high - limit_price) / tick_size
        return PassiveLimitFillResult(filled=True, fill_price=float(fill_px), traded_through_ticks=float(ticks))
    return PassiveLimitFillResult(filled=False, fill_price=None, traded_through_ticks=0.0)
