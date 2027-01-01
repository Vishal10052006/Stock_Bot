"""Tests for Authoritative Trade Accounting and Zero Double-Counting Invariants.

Verifies:
1. Invariance of gross market return to statutory and brokerage fees.
2. Invariance of gross market return to execution slippage.
3. Exact linear reconciliation: net_realized_pnl == gross_market_return - total_friction.
4. Correct direction-dependent slippage penalties (BUY vs SHORT).
5. Detection of trades in the 'friction flip zone' (gross market win, net realized loss).
"""

from __future__ import annotations

import pytest

from trading.accounting import (
    FeeSchedule,
    compute_trade_accounting,
)


def test_gross_market_return_invariant_to_fees_buy():
    """Verify that gross market return for BUY is invariant to fee schedules."""
    bench_entry = 1000.0
    bench_exit = 1015.0  # +1.5% (+150 bps)
    actual_entry = 1000.75  # 7.5 bps entry slip
    actual_exit = 1014.25  # ~7.5 bps exit slip

    # Baseline fees: 6.5 bps
    fee_base = FeeSchedule(brokerage_bps=2.5, stt_bps=2.5, exchange_turnover_bps=0.6, sebi_charges_bps=0.1, stamp_duty_bps=0.25, gst_bps=0.55)
    rec_base = compute_trade_accounting(
        symbol="INFY",
        direction="BUY",
        timestamp_entry="2026-07-15 09:20:00",
        timestamp_exit="2026-07-15 10:20:00",
        benchmark_entry_price=bench_entry,
        actual_entry_price=actual_entry,
        benchmark_exit_price=bench_exit,
        actual_exit_price=actual_exit,
        fee_schedule=fee_base,
    )

    # 10x fee schedule (65 bps fees)
    fee_10x = FeeSchedule(brokerage_bps=25.0, stt_bps=25.0, exchange_turnover_bps=6.0, sebi_charges_bps=1.0, stamp_duty_bps=2.5, gst_bps=5.5)
    rec_10x = compute_trade_accounting(
        symbol="INFY",
        direction="BUY",
        timestamp_entry="2026-07-15 09:20:00",
        timestamp_exit="2026-07-15 10:20:00",
        benchmark_entry_price=bench_entry,
        actual_entry_price=actual_entry,
        benchmark_exit_price=bench_exit,
        actual_exit_price=actual_exit,
        fee_schedule=fee_10x,
    )

    # Gross return must be exactly identical
    assert rec_base.gross_market_return_pct == pytest.approx(0.015, abs=1e-9)
    assert rec_10x.gross_market_return_pct == pytest.approx(0.015, abs=1e-9)
    assert rec_base.gross_market_return_bps == pytest.approx(150.0, abs=1e-6)
    assert rec_10x.gross_market_return_bps == pytest.approx(150.0, abs=1e-6)

    # Net returns differ by the fee difference
    fee_diff_bps = fee_10x.total_statutory_and_brokerage_bps - fee_base.total_statutory_and_brokerage_bps
    assert (rec_base.net_realized_pnl_bps - rec_10x.net_realized_pnl_bps) == pytest.approx(fee_diff_bps, abs=1e-6)


def test_gross_market_return_invariant_to_slippage_short():
    """Verify that gross market return for SHORT is invariant to slippage."""
    bench_entry = 500.0
    bench_exit = 492.5  # Market drops 1.5% (+150 bps short gain)

    # Scenario 1: Zero slippage
    rec_zero_slip = compute_trade_accounting(
        symbol="TCS",
        direction="SHORT",
        timestamp_entry="2026-08-05 09:30:00",
        timestamp_exit="2026-08-05 10:15:00",
        benchmark_entry_price=bench_entry,
        actual_entry_price=bench_entry,
        benchmark_exit_price=bench_exit,
        actual_exit_price=bench_exit,
    )

    # Scenario 2: Heavy slippage (20 bps total)
    actual_entry_slipped = 499.5  # Adverse short fill (lower than benchmark)
    actual_exit_slipped = 493.0   # Adverse short exit (higher than benchmark)
    rec_heavy_slip = compute_trade_accounting(
        symbol="TCS",
        direction="SHORT",
        timestamp_entry="2026-08-05 09:30:00",
        timestamp_exit="2026-08-05 10:15:00",
        benchmark_entry_price=bench_entry,
        actual_entry_price=actual_entry_slipped,
        benchmark_exit_price=bench_exit,
        actual_exit_price=actual_exit_slipped,
    )

    # Gross return must be exactly +150.0 bps for both
    assert rec_zero_slip.gross_market_return_bps == pytest.approx(150.0, abs=1e-6)
    assert rec_heavy_slip.gross_market_return_bps == pytest.approx(150.0, abs=1e-6)
    assert rec_zero_slip.gross_market_win is True
    assert rec_heavy_slip.gross_market_win is True


def test_linear_reconciliation_zero_double_counting():
    """Verify exact linear identity: net_realized_pnl == gross_market_return - total_friction."""
    rec = compute_trade_accounting(
        symbol="RELIANCE",
        direction="BUY",
        timestamp_entry="2026-08-26 10:00:00",
        timestamp_exit="2026-08-26 11:00:00",
        benchmark_entry_price=2500.00,
        actual_entry_price=2501.25,  # 5 bps entry slip
        benchmark_exit_price=2512.50,  # +50 bps gross
        actual_exit_price=2511.25,  # 5 bps exit slip
    )

    expected_friction = rec.total_slippage_pct + rec.total_statutory_fees_pct
    assert rec.total_friction_pct == pytest.approx(expected_friction, abs=1e-9)

    expected_net = rec.gross_market_return_pct - rec.total_friction_pct
    assert rec.net_realized_pnl_pct == pytest.approx(expected_net, abs=1e-9)


def test_friction_flip_zone():
    """Verify that a trade in the friction flip zone (e.g. +8 bps gross) is identified as gross win, net loss."""
    rec = compute_trade_accounting(
        symbol="SBIN",
        direction="BUY",
        timestamp_entry="2026-09-11 11:00:00",
        timestamp_exit="2026-09-11 11:45:00",
        benchmark_entry_price=800.00,
        actual_entry_price=800.32,  # 4 bps slip
        benchmark_exit_price=800.64,  # +8 bps gross gain
        actual_exit_price=800.32,  # 4 bps exit slip
    )

    # Gross return is +8.0 bps
    assert rec.gross_market_return_bps == pytest.approx(8.0, abs=1e-4)
    assert rec.gross_market_win is True

    # Total friction is 4 bps entry + 4 bps exit + 6.5 bps fees = 14.5 bps
    assert rec.total_friction_bps == pytest.approx(14.5, abs=1e-4)

    # Net return is 8.0 - 14.5 = -6.5 bps
    assert rec.net_realized_pnl_bps == pytest.approx(-6.5, abs=1e-4)
    assert rec.net_realized_win is False  # Flipped to net loss!
