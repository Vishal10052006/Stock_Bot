"""Conventional, mathematically valid equity-based drawdown engine.

Implements rigorous peak-to-trough drawdown calculation on equity curves,
compounded trade returns, and portfolio capital sequences.

Guarantees:
1. Strict equity-curve formulation: DD_t = (Peak_t - Equity_t) / Peak_t.
2. Never silently caps, truncates, or normalizes invalid or negative equity results.
3. Detects and reports complete capital loss (100% drawdown / ruin) and negative equity.
4. Distinguishes cumulative return drops (arithmetic points) from conventional equity drawdown.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Sequence


class InvalidEquityError(ValueError):
    """Raised when equity curve contains non-finite or negative values under strict cash constraints."""


@dataclass(frozen=True, slots=True)
class DrawdownResult:
    """Rigorous audit result for equity curve drawdown."""

    max_drawdown_pct: float  # e.g., 20.5 for 20.5%
    max_drawdown_fraction: float  # e.g., 0.205
    peak_equity: float
    trough_equity: float
    peak_index: int
    trough_index: int
    drawdown_series: tuple[float, ...]  # Fraction drawdown at each step
    equity_series: tuple[float, ...]
    has_negative_equity: bool
    is_ruined: bool  # Equity dropped to 0 or below


def calculate_equity_drawdown(
    equity_curve: Sequence[float],
    *,
    allow_negative_equity: bool = False,
) -> DrawdownResult:
    """Calculate conventional peak-to-trough percentage drawdown on an equity curve.

    Args:
        equity_curve: Chronological sequence of equity values [E_0, E_1, ..., E_T].
        allow_negative_equity: If False, raises InvalidEquityError when equity < 0.
            If True, calculates raw mathematical drawdown without silent capping.

    Returns:
        DrawdownResult containing exact max drawdown, peak/trough, and series.

    Raises:
        ValueError: If equity curve is empty or initial equity <= 0.
        InvalidEquityError: If negative equity is detected and allow_negative_equity=False.
    """
    if not equity_curve:
        raise ValueError("Equity curve must not be empty.")

    eq_list = [float(e) for e in equity_curve]

    for idx, eq in enumerate(eq_list):
        if not math.isfinite(eq):
            raise ValueError(f"Non-finite equity value encountered at index {idx}: {eq}")

    initial_equity = eq_list[0]
    if initial_equity <= 0:
        raise ValueError(
            f"Initial equity must be strictly positive and finite. Got {initial_equity}."
        )

    running_peak = initial_equity
    peak_idx = 0
    max_dd_fraction = 0.0
    max_peak = initial_equity
    max_trough = initial_equity
    best_peak_idx = 0
    best_trough_idx = 0

    dd_series: list[float] = []
    has_negative = False
    is_ruined = False

    for idx, eq in enumerate(eq_list):
        if eq < 0:
            has_negative = True
            if not allow_negative_equity:
                raise InvalidEquityError(
                    f"Negative equity ({eq}) encountered at step {idx}. "
                    f"Portfolio is insolvent. Never silently cap or normalize negative equity."
                )

        if eq <= 0:
            is_ruined = True

        if eq > running_peak:
            running_peak = eq
            peak_idx = idx

        if running_peak <= 0:
            raise ValueError(
                f"Peak equity at step {idx} is non-positive ({running_peak}), invalidating drawdown ratio."
            )

        # Conventional Peak-to-Trough Drawdown: (Peak - Equity) / Peak
        # Do NOT silently cap at 1.0! If equity is negative, dd exceeds 1.0 (> 100%).
        current_dd = (running_peak - eq) / running_peak
        dd_series.append(current_dd)

        if current_dd > max_dd_fraction:
            max_dd_fraction = current_dd
            max_peak = running_peak
            max_trough = eq
            best_peak_idx = peak_idx
            best_trough_idx = idx

    if max_dd_fraction == 0.0:
        max_peak = running_peak
        max_trough = running_peak
        best_peak_idx = peak_idx
        best_trough_idx = peak_idx

    return DrawdownResult(
        max_drawdown_pct=round(max_dd_fraction * 100.0, 4),
        max_drawdown_fraction=max_dd_fraction,
        peak_equity=max_peak,
        trough_equity=max_trough,
        peak_index=best_peak_idx,
        trough_index=best_trough_idx,
        drawdown_series=tuple(dd_series),
        equity_series=tuple(eq_list),
        has_negative_equity=has_negative,
        is_ruined=is_ruined,
    )


def calculate_compounded_drawdown(
    returns: Sequence[float],
    *,
    initial_equity: float = 100_000.0,
    allow_negative_equity: bool = False,
) -> DrawdownResult:
    """Calculate conventional drawdown on compounded trade returns: E_t = E_{t-1} * (1 + r_t).

    Args:
        returns: Sequence of decimal trade returns (e.g., +0.02 for +2%, -0.01 for -1%).
        initial_equity: Starting capital (> 0).
        allow_negative_equity: Whether to allow negative equity without raising InvalidEquityError.
    """
    if initial_equity <= 0 or not math.isfinite(initial_equity):
        raise ValueError(f"Initial equity must be positive and finite. Got {initial_equity}.")

    equity_curve = [initial_equity]
    current_equity = initial_equity

    for r in returns:
        r_flt = float(r)
        if not math.isfinite(r_flt):
            raise ValueError(f"Non-finite return encountered: {r}")
        current_equity = current_equity * (1.0 + r_flt)
        equity_curve.append(current_equity)

    return calculate_equity_drawdown(
        equity_curve,
        allow_negative_equity=allow_negative_equity,
    )


def calculate_cash_drawdown(
    cash_pnls: Sequence[float],
    *,
    initial_equity: float = 100_000.0,
    allow_negative_equity: bool = False,
) -> DrawdownResult:
    """Calculate conventional drawdown on fixed-cash / rupee P&L: E_t = E_{t-1} + PnL_t."""
    if initial_equity <= 0 or not math.isfinite(initial_equity):
        raise ValueError(f"Initial equity must be positive and finite. Got {initial_equity}.")

    equity_curve = [initial_equity]
    current_equity = initial_equity

    for pnl in cash_pnls:
        pnl_flt = float(pnl)
        if not math.isfinite(pnl_flt):
            raise ValueError(f"Non-finite PnL encountered: {pnl}")
        current_equity = current_equity + pnl_flt
        equity_curve.append(current_equity)

    return calculate_equity_drawdown(
        equity_curve,
        allow_negative_equity=allow_negative_equity,
    )
