"""Unit tests for conventional, mathematically valid equity-based drawdown calculations.

Tests cover all mandatory verification requirements:
1. No-loss equity curve (0% DD).
2. Monotonically declining equity.
3. Recovery after drawdown.
4. Complete capital loss (100% DD / ruin).
5. Invalid or negative equity (fail-closed, never silently cap or normalize).
6. Multiple consecutive losing trades.
"""

import pytest

from trading.risk.drawdown import (
    DrawdownResult,
    InvalidEquityError,
    calculate_cash_drawdown,
    calculate_compounded_drawdown,
    calculate_equity_drawdown,
)


def test_no_loss_equity_curve() -> None:
    """A strictly monotonically increasing equity curve must produce 0.0% drawdown."""
    equity_curve = [100.0, 105.0, 110.0, 115.0, 120.0]
    result = calculate_equity_drawdown(equity_curve)

    assert result.max_drawdown_pct == 0.0
    assert result.max_drawdown_fraction == 0.0
    assert result.peak_equity == 120.0
    assert result.trough_equity == 120.0
    assert not result.has_negative_equity
    assert not result.is_ruined
    assert all(dd == 0.0 for dd in result.drawdown_series)


def test_monotonically_declining_equity() -> None:
    """Monotonically declining equity must correctly compute peak-to-trough drop."""
    equity_curve = [100.0, 90.0, 80.0, 70.0]
    result = calculate_equity_drawdown(equity_curve)

    # Peak is 100, trough is 70 -> DD = (100 - 70) / 100 = 30.0%
    assert result.max_drawdown_pct == 30.0
    assert result.max_drawdown_fraction == pytest.approx(0.30)
    assert result.peak_equity == 100.0
    assert result.trough_equity == 70.0
    assert result.peak_index == 0
    assert result.trough_index == 3
    assert result.drawdown_series == (0.0, 0.1, 0.2, 0.3)


def test_recovery_after_drawdown() -> None:
    """Equity recovers to new high after a temporary drawdown; max DD must be preserved."""
    equity_curve = [100.0, 120.0, 96.0, 110.0, 130.0, 117.0]
    result = calculate_equity_drawdown(equity_curve)

    # First peak: 120.0, trough: 96.0 -> (120 - 96) / 120 = 24 / 120 = 20.0%
    # Second peak: 130.0, trough: 117.0 -> (130 - 117) / 130 = 13 / 130 = 10.0%
    # Max DD should be 20.0%
    assert result.max_drawdown_pct == 20.0
    assert result.max_drawdown_fraction == pytest.approx(0.20)
    assert result.peak_equity == 120.0
    assert result.trough_equity == 96.0
    assert result.peak_index == 1
    assert result.trough_index == 2
    assert result.drawdown_series[-1] == pytest.approx(0.10)


def test_complete_capital_loss() -> None:
    """Equity hitting 0.0 represents complete capital loss (100.0% drawdown / ruin)."""
    equity_curve = [100.0, 80.0, 50.0, 0.0]
    result = calculate_equity_drawdown(equity_curve)

    assert result.max_drawdown_pct == 100.0
    assert result.max_drawdown_fraction == 1.0
    assert result.peak_equity == 100.0
    assert result.trough_equity == 0.0
    assert result.is_ruined
    assert not result.has_negative_equity


def test_invalid_or_negative_equity_raises_under_strict_mode() -> None:
    """Negative equity must raise InvalidEquityError under strict mode (never silently capped)."""
    equity_curve = [100.0, 50.0, -10.0]
    with pytest.raises(InvalidEquityError, match="Negative equity"):
        calculate_equity_drawdown(equity_curve, allow_negative_equity=False)


def test_negative_equity_unclamped_when_allowed() -> None:
    """When allow_negative_equity=True, drawdown must exceed 100% and NEVER be silently capped."""
    equity_curve = [100.0, 50.0, -20.0]
    result = calculate_equity_drawdown(equity_curve, allow_negative_equity=True)

    # Peak: 100, Trough: -20 -> DD = (100 - (-20)) / 100 = 120.0 / 100 = 120.0%
    assert result.max_drawdown_pct == 120.0
    assert result.max_drawdown_fraction == pytest.approx(1.20)
    assert result.has_negative_equity
    assert result.is_ruined
    # Ensure it was NOT silently capped at 100.0%
    assert result.max_drawdown_pct > 100.0


def test_multiple_consecutive_losing_trades_compounded() -> None:
    """Multiple consecutive losing trades compound correctly."""
    # 5 consecutive 10% losses: (1 - 0.10)^5 = 0.9^5 = 0.59049
    returns = [-0.10, -0.10, -0.10, -0.10, -0.10]
    result = calculate_compounded_drawdown(returns, initial_equity=1000.0)

    expected_final_eq = 1000.0 * (0.9 ** 5)
    expected_dd_fraction = (1000.0 - expected_final_eq) / 1000.0
    expected_dd_pct = expected_dd_fraction * 100.0

    assert result.trough_equity == pytest.approx(expected_final_eq)
    assert result.max_drawdown_pct == pytest.approx(expected_dd_pct, abs=0.01)
    assert result.max_drawdown_fraction == pytest.approx(expected_dd_fraction, abs=1e-5)
    assert not result.is_ruined


def test_multiple_consecutive_losing_trades_cash() -> None:
    """Multiple consecutive losing trades under cash PnL."""
    cash_losses = [-500.0, -500.0, -500.0]
    result = calculate_cash_drawdown(cash_losses, initial_equity=2000.0)

    # Initial 2000, drops to 1500, 1000, 500 -> Max DD = (2000 - 500) / 2000 = 75.0%
    assert result.max_drawdown_pct == 75.0
    assert result.peak_equity == 2000.0
    assert result.trough_equity == 500.0


def test_empty_or_invalid_initial_equity() -> None:
    """Empty equity curve or non-positive starting equity must raise ValueError."""
    with pytest.raises(ValueError, match="must not be empty"):
        calculate_equity_drawdown([])

    with pytest.raises(ValueError, match="strictly positive"):
        calculate_equity_drawdown([0.0, 10.0])

    with pytest.raises(ValueError, match="strictly positive"):
        calculate_equity_drawdown([-50.0, 10.0])
