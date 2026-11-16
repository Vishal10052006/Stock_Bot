"""Authoritative Trade-Level Accounting and Friction Decomposition Module.

Strictly separates:
1. Benchmark entry price (pre-slippage).
2. Actual entry fill price (with adverse entry slippage).
3. Benchmark exit price (pre-slippage).
4. Actual exit fill price (with adverse exit slippage).
5. Gross market return (benchmark-to-benchmark, completely invariant to fees and costs).
6. Entry slippage.
7. Exit slippage.
8. Brokerage.
9. STT / CTT.
10. Exchange charges.
11. SEBI charges.
12. Stamp duty.
13. GST.
14. Net realized P&L.

Guarantees:
- Transaction cost assumptions never modify pre-cost market returns.
- Slippage price impact is strictly separated from statutory fees and commissions.
- Zero double-counting of slippage in net realized returns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    """Statutory and institutional brokerage schedule for Indian equity intraday."""

    brokerage_bps: float = 2.5
    stt_bps: float = 2.5  # 0.025% on sell turnover
    exchange_turnover_bps: float = 0.60  # NSE turnover charges
    sebi_charges_bps: float = 0.10  # SEBI regulatory fee
    stamp_duty_bps: float = 0.25  # Stamp duty (0.003% on buy side avg)
    gst_bps: float = 0.55  # 18% GST on brokerage and exchange turnover

    @property
    def total_statutory_and_brokerage_bps(self) -> float:
        return (
            self.brokerage_bps
            + self.stt_bps
            + self.exchange_turnover_bps
            + self.sebi_charges_bps
            + self.stamp_duty_bps
            + self.gst_bps
        )

    @property
    def total_statutory_and_brokerage_pct(self) -> float:
        return self.total_statutory_and_brokerage_bps / 10000.0


@dataclass(frozen=True, slots=True)
class TradeAccountingRecord:
    """Authoritative ledger entry for a single executed trade."""

    symbol: str
    direction: Literal["BUY", "SHORT"]
    timestamp_entry: str
    timestamp_exit: str
    
    # Prices
    benchmark_entry_price: float
    actual_entry_price: float
    benchmark_exit_price: float
    actual_exit_price: float

    # Market Return
    gross_market_return_pct: float
    gross_market_return_bps: float

    # Execution Friction Components
    entry_slippage_pct: float
    entry_slippage_bps: float
    exit_slippage_pct: float
    exit_slippage_bps: float
    total_slippage_pct: float
    total_slippage_bps: float

    # Fee Components
    brokerage_pct: float
    stt_pct: float
    exchange_charges_pct: float
    sebi_charges_pct: float
    stamp_duty_pct: float
    gst_pct: float
    total_statutory_fees_pct: float
    total_statutory_fees_bps: float

    # Total Friction & Net Return
    total_friction_pct: float
    total_friction_bps: float
    net_realized_pnl_pct: float
    net_realized_pnl_bps: float

    # Outcome Flags
    gross_market_win: bool
    net_realized_win: bool
    barrier_outcome: str  # e.g., "HIT_TARGET", "HIT_SL", "EXPIRED"


def compute_trade_accounting(
    symbol: str,
    direction: Literal["BUY", "SHORT"],
    timestamp_entry: str,
    timestamp_exit: str,
    benchmark_entry_price: float,
    actual_entry_price: float,
    benchmark_exit_price: float,
    actual_exit_price: float,
    barrier_outcome: str = "EXPIRED",
    fee_schedule: FeeSchedule | None = None,
) -> TradeAccountingRecord:
    """Calculate authoritative trade ledger separating market return from execution friction."""
    if benchmark_entry_price <= 0:
        raise ValueError(f"benchmark_entry_price must be positive, got {benchmark_entry_price}")
    if fee_schedule is None:
        fee_schedule = FeeSchedule()

    dir_sign = 1.0 if direction == "BUY" else -1.0

    # 1. Gross Market Return (Benchmark to Benchmark)
    gross_market_return_pct = dir_sign * (benchmark_exit_price - benchmark_entry_price) / benchmark_entry_price
    gross_market_return_bps = gross_market_return_pct * 10000.0

    # 2. Entry Slippage (Adverse deviation from benchmark entry)
    # BUY: actual > bench is adverse (+ penalty)
    # SHORT: actual < bench is adverse (+ penalty)
    if direction == "BUY":
        entry_slip_pct = max(0.0, (actual_entry_price - benchmark_entry_price) / benchmark_entry_price)
    else:
        entry_slip_pct = max(0.0, (benchmark_entry_price - actual_entry_price) / benchmark_entry_price)
    entry_slip_bps = entry_slip_pct * 10000.0

    # 3. Exit Slippage (Adverse deviation from benchmark exit)
    # BUY: actual exit < bench exit is adverse (+ penalty)
    # SHORT: actual exit > bench exit is adverse (+ penalty)
    if direction == "BUY":
        exit_slip_pct = max(0.0, (benchmark_exit_price - actual_exit_price) / benchmark_entry_price)
    else:
        exit_slip_pct = max(0.0, (actual_exit_price - benchmark_exit_price) / benchmark_entry_price)
    exit_slip_bps = exit_slip_pct * 10000.0

    total_slippage_pct = entry_slip_pct + exit_slip_pct
    total_slippage_bps = total_slippage_pct * 10000.0

    # 4. Statutory & Brokerage Fees
    b_pct = fee_schedule.brokerage_bps / 10000.0
    stt_pct = fee_schedule.stt_bps / 10000.0
    ex_pct = fee_schedule.exchange_turnover_bps / 10000.0
    sebi_pct = fee_schedule.sebi_charges_bps / 10000.0
    stamp_pct = fee_schedule.stamp_duty_bps / 10000.0
    gst_pct = fee_schedule.gst_bps / 10000.0

    total_statutory_pct = fee_schedule.total_statutory_and_brokerage_pct
    total_statutory_bps = fee_schedule.total_statutory_and_brokerage_bps

    # 5. Total Friction & Net Return
    total_friction_pct = total_slippage_pct + total_statutory_pct
    total_friction_bps = total_friction_pct * 10000.0

    net_realized_pnl_pct = gross_market_return_pct - total_friction_pct
    net_realized_pnl_bps = net_realized_pnl_pct * 10000.0

    gross_win = gross_market_return_pct > 0.0
    net_win = net_realized_pnl_pct > 0.0

    return TradeAccountingRecord(
        symbol=symbol,
        direction=direction,
        timestamp_entry=timestamp_entry,
        timestamp_exit=timestamp_exit,
        benchmark_entry_price=benchmark_entry_price,
        actual_entry_price=actual_entry_price,
        benchmark_exit_price=benchmark_exit_price,
        actual_exit_price=actual_exit_price,
        gross_market_return_pct=gross_market_return_pct,
        gross_market_return_bps=gross_market_return_bps,
        entry_slippage_pct=entry_slip_pct,
        entry_slippage_bps=entry_slip_bps,
        exit_slippage_pct=exit_slip_pct,
        exit_slippage_bps=exit_slip_bps,
        total_slippage_pct=total_slippage_pct,
        total_slippage_bps=total_slippage_bps,
        brokerage_pct=b_pct,
        stt_pct=stt_pct,
        exchange_charges_pct=ex_pct,
        sebi_charges_pct=sebi_pct,
        stamp_duty_pct=stamp_pct,
        gst_pct=gst_pct,
        total_statutory_fees_pct=total_statutory_pct,
        total_statutory_fees_bps=total_statutory_bps,
        total_friction_pct=total_friction_pct,
        total_friction_bps=total_friction_bps,
        net_realized_pnl_pct=net_realized_pnl_pct,
        net_realized_pnl_bps=net_realized_pnl_bps,
        gross_market_win=gross_win,
        net_realized_win=net_win,
        barrier_outcome=barrier_outcome,
    )
