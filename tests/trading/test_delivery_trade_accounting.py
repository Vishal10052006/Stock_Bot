"""
tests/trading/test_delivery_trade_accounting.py

Unit tests for statutory Indian equity delivery fee schedule and accounting decomposition.
Verifies compliance with official SEBI, NSE, CDSL, and Upstox tariff schedules:
1. STT: 20 bps round trip (10 bps buy + 10 bps sell).
2. Stamp duty: 1.5 bps on buy turnover.
3. Exchange turnover: 0.69 bps round trip.
4. SEBI charges: 0.02 bps round trip.
5. GST: 18% on exchange turnover + SEBI charges (+ brokerage if any).
6. Non-DP statutory floor: ~22.3378 bps.
7. DP charge: ₹15.93 per scrip debit on exit (or ₹6.49 CDSL floor).
8. Strict separation of gross market return from execution slippage and statutory fees.
"""

from __future__ import annotations

import pytest

from trading.accounting.trade_accounting import (
    DeliveryFeeSchedule,
    compute_delivery_trade_accounting,
)


def test_delivery_fee_schedule_statutory_non_dp_floor():
    """Verify non-DP statutory floor equals 22.3378 bps."""
    sched = DeliveryFeeSchedule()

    # Breakdown:
    # STT: 10 + 10 = 20.0 bps
    # Stamp duty: 1.5 bps
    # Exchange: 0.69 bps
    # SEBI: 0.02 bps
    # GST: 18% of (0.69 + 0.02) = 0.18 * 0.71 = 0.1278 bps
    # Total non-DP: 20.0 + 1.5 + 0.69 + 0.02 + 0.1278 = 22.3378 bps
    expected_non_dp = 20.0 + 1.5 + 0.69 + 0.02 + (0.18 * 0.71)
    assert round(sched.statutory_non_dp_bps, 4) == round(expected_non_dp, 4)
    assert round(sched.statutory_non_dp_bps, 2) == 22.34


def test_delivery_fee_schedule_dp_charges_scale_inversely_with_capital():
    """Verify DP charges scale inversely with allocated scrip capital."""
    sched = DeliveryFeeSchedule(dp_charge_per_scrip_inr=15.93)

    # Scrip Capital = ₹50,000 (Two-stock portfolio from ₹100,000 reference capital)
    dp_bps_50k = sched.dp_bps_for_capital(50_000.0)
    assert round(dp_bps_50k, 3) == 3.186
    assert round(sched.total_cost_bps(50_000.0), 3) == round(22.3378 + 3.186, 3)

    # Scrip Capital = ₹10,000 (Ten-stock universe equal weight from ₹100,000 capital)
    dp_bps_10k = sched.dp_bps_for_capital(10_000.0)
    assert round(dp_bps_10k, 2) == 15.93
    assert round(sched.total_cost_bps(10_000.0), 3) == round(22.3378 + 15.93, 3)  # ~38.268 bps


def test_compute_delivery_trade_accounting_profitable_trade():
    """Verify delivery trade accounting decomposition for a profitable trade."""
    rec = compute_delivery_trade_accounting(
        symbol="RELIANCE",
        direction="BUY",
        timestamp_entry="2026-11-19T09:15:00+05:30",
        timestamp_exit="2026-11-26T15:30:00+05:30",
        benchmark_entry_price=2500.0,
        actual_entry_price=2501.0,  # +1.0 adverse slippage (4.0 bps)
        benchmark_exit_price=2600.0,  # +4.0% gross return
        actual_exit_price=2599.0,  # -1.0 adverse slippage (3.846 bps)
        capital_allocated=50_000.0,
    )

    # Gross return: (2600 - 2500) / 2500 = +4.00% = +400.0 bps
    assert round(rec.gross_market_return_pct * 100.0, 2) == 4.00
    assert round(rec.gross_market_return_bps, 1) == 400.0
    assert rec.gross_market_win is True

    # Slippage:
    # Entry: (2501 - 2500) / 2500 = 0.0004 = 4.0 bps
    # Exit: (2600 - 2599) / 2500 = 0.0004 = 4.0 bps
    # Total slippage: 8.0 bps
    assert round(rec.total_slippage_bps, 1) == 8.0

    # Statutory + Broker Fees:
    # Non-DP = ~22.34 bps + DP (₹15.93 / 50000) = 3.186 bps -> ~25.52 bps
    assert round(rec.dp_charge_bps, 3) == 3.186
    assert round(rec.total_statutory_and_broker_bps, 2) == 25.52

    # Total friction: 8.0 bps slippage + 25.52 bps statutory = ~33.52 bps
    assert round(rec.total_friction_bps, 2) == 33.52

    # Net P&L: 400.0 - 33.52 = +366.48 bps = +3.66%
    assert round(rec.net_realized_pnl_bps, 2) == round(400.0 - 33.5238, 2)
    assert rec.net_realized_win is True
