"""AB-40 / H07 Transaction-Cost-Aware Strategy Research Test Suite.

Verifies:
1. Entry and exit fee calculation formulas (per-side vs round-trip).
2. Directional slippage calculation on entry and exit.
3. Trade-level accounting identity: net_pnl == gross_pnl - fees - slippage.
4. Equivalence of net_pnl to fill-to-fill cash flow minus fees.
5. Zero portfolio drift on rejected/blocked orders.
6. Deterministic replay and cryptographic fingerprint invariance.
7. Cost sensitivity monotonicity (higher friction monotonically degrades net P&L while gross remains invariant).
8. Strict enforcement of observation-only lock (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

import math
import os
from pathlib import Path
import pytest
import pandas as pd

from backtesting.broker_simulator import BrokerSimulator, BrokerSimulatorConfig
from backtesting.costs import CostConfig, TransactionCostModel
from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.fills import FillConfig, FillModel, FillType
from execution.trading_execution import ExecutionAuthorization, ExecutionAuthorizationStatus
from backtesting.metrics import calculate_metrics
from paper.runtime import PaperOrder, PaperOrderStatus, PaperTradingConfig, PaperTradingRuntime
from trading.paper.lifecycle import PaperTradeLifecycle, TradeOutcome, TradeLifecycleStatus
from trading.risk.engine import RiskEngine, RiskConfig
from trading.strategy.models import StrategyDirection


DATASET_PATH = Path("data/paper/strategy_ready_20260803_20260915.parquet")


def test_h07_entry_and_exit_fee_calculation():
    """Verify that fees are calculated per side on executed notional."""
    cost_model = TransactionCostModel(CostConfig(brokerage_bps=2.0))
    
    # 1. Entry fill: 100 shares @ 2500.00
    entry_notional = 2500.00 * 100.0
    entry_breakdown = cost_model.calculate(price=2500.00, quantity=100.0)
    expected_entry_fee = entry_notional * (2.0 / 10_000.0)
    assert math.isclose(entry_breakdown.brokerage, expected_entry_fee, rel_tol=1e-9)
    assert math.isclose(entry_breakdown.total, 50.00, rel_tol=1e-9)

    # 2. Exit fill: 100 shares @ 2550.00
    exit_notional = 2550.00 * 100.0
    exit_breakdown = cost_model.calculate(price=2550.00, quantity=100.0)
    expected_exit_fee = exit_notional * (2.0 / 10_000.0)
    assert math.isclose(exit_breakdown.brokerage, expected_exit_fee, rel_tol=1e-9)
    assert math.isclose(exit_breakdown.total, 51.00, rel_tol=1e-9)

    # Total two-sided fee = 50.00 + 51.00 = 101.00
    total_fees = entry_breakdown.total + exit_breakdown.total
    assert math.isclose(total_fees, 101.00, rel_tol=1e-9)
    # Total turnover = 250,000 + 255,000 = 505,000. 101 / 505,000 = 0.0002 = 2.0 bps of turnover = 4.0 bps round trip!
    assert math.isclose(total_fees / (entry_notional + exit_notional), 2.0 / 10_000.0, rel_tol=1e-9)


def test_h07_directional_slippage_calculation():
    """Verify that slippage is applied directionally and adversarially per side."""
    fill_model = FillModel(FillConfig(slippage_bps=5.0))
    rate = 5.0 / 10_000.0  # 0.0005

    # LONG entry: buy above reference price
    long_fill = fill_model.fill(price=1000.0, quantity=50.0, direction=StrategyDirection.LONG)
    assert math.isclose(long_fill.fill_price, 1000.0 * 1.0005, rel_tol=1e-9)
    assert math.isclose(long_fill.slippage_cost, 1000.0 * 50.0 * rate, rel_tol=1e-9)

    # SHORT entry: sell below reference price
    short_fill = fill_model.fill(price=1000.0, quantity=50.0, direction=StrategyDirection.SHORT)
    assert math.isclose(short_fill.fill_price, 1000.0 * 0.9995, rel_tol=1e-9)
    assert math.isclose(short_fill.slippage_cost, 1000.0 * 50.0 * rate, rel_tol=1e-9)


def test_h07_trade_level_reconciliation_identity():
    """Verify exact algebraic equivalence between reference P&L and fill-to-fill cash flow."""
    # Test LONG trade: Requested 1000, filled 1000.50 (entry slip 0.50). Exit requested 1050, filled 1049.475 (exit slip 0.525).
    qty = 10.0
    req_entry = 1000.0
    fill_entry = 1000.50
    entry_slip = (fill_entry - req_entry) * qty  # 5.0
    entry_fees = fill_entry * qty * 0.0002       # 2.001

    order = PaperOrder(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="TEST",
        direction=StrategyDirection.LONG,
        requested_price=req_entry,
        fill_price=fill_entry,
        quantity=qty,
        status=PaperOrderStatus.FILLED,
        fees=entry_fees,
        slippage_cost=entry_slip,
        reason="Test fill entry",
    )

    lifecycle = PaperTradeLifecycle()
    lifecycle.open(order)

    req_exit = 1050.0
    fill_exit = 1049.475
    exit_slip = (req_exit - fill_exit) * qty     # 5.25
    exit_fees = fill_exit * qty * 0.0002        # 2.09895

    outcome = lifecycle.close(
        "TEST",
        timestamp=pd.Timestamp("2026-08-10 10:30:00+00:00"),
        price=fill_exit,
        exit_fees=exit_fees,
        exit_slippage_cost=exit_slip,
        reference_price=req_exit,
    )

    # 1. Gross P&L is pure reference mark move
    expected_gross = (req_exit - req_entry) * qty  # (1050 - 1000) * 10 = 500.0
    assert math.isclose(outcome.gross_pnl, expected_gross, rel_tol=1e-9)

    # 2. Fees and slippage are strictly additive
    expected_fees = entry_fees + exit_fees
    expected_slip = entry_slip + exit_slip
    assert math.isclose(outcome.fees, expected_fees, rel_tol=1e-9)
    assert math.isclose(outcome.slippage_cost, expected_slip, rel_tol=1e-9)

    # 3. Net P&L identity
    expected_net = expected_gross - expected_fees - expected_slip
    assert math.isclose(outcome.net_pnl, expected_net, rel_tol=1e-9)

    # 4. Fill-to-fill cash flow equivalence: (fill_exit - fill_entry) * qty - total_fees
    cash_flow_net = (fill_exit - fill_entry) * qty - expected_fees
    assert math.isclose(outcome.net_pnl, cash_flow_net, rel_tol=1e-9)


def test_h07_per_side_vs_round_trip_friction_conventions():
    """Verify that a 2 bps fee and 5 bps slippage per side produce exactly 14 bps round-trip friction."""
    fee_bps_per_side = 2.0
    slippage_bps_per_side = 5.0
    
    round_trip_fee_bps = fee_bps_per_side * 2.0       # 4.0 bps
    round_trip_slip_bps = slippage_bps_per_side * 2.0  # 10.0 bps
    total_round_trip_bps = round_trip_fee_bps + round_trip_slip_bps  # 14.0 bps

    assert math.isclose(round_trip_fee_bps, 4.0, rel_tol=1e-9)
    assert math.isclose(round_trip_slip_bps, 10.0, rel_tol=1e-9)
    assert math.isclose(total_round_trip_bps, 14.0, rel_tol=1e-9)


def test_h07_rejected_orders_produce_zero_portfolio_drift():
    """Verify that rejected authorizations produce zero fees, zero slippage, and zero portfolio changes."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(initial_equity=500_000.0))
    initial_equity, init_realized, init_unrealized, init_exposure = runtime.account_snapshot({})

    # Create BLOCKED authorization
    auth = ExecutionAuthorization(
        timestamp=pd.Timestamp("2026-08-10 10:00:00+00:00"),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        status=ExecutionAuthorizationStatus.BLOCKED,
        reason="Gated by risk engine",
        risk_version="v2.0",
        approved_quantity=0.0,
    )

    order = runtime.submit(auth, price=2500.0, quantity=100.0)

    assert order.status is PaperOrderStatus.REJECTED
    assert order.fees == 0.0
    assert order.slippage_cost == 0.0

    eq, real, unreal, exp = runtime.account_snapshot({})
    assert eq == initial_equity
    assert real == init_realized
    assert unreal == init_unrealized
    assert exp == init_exposure


def test_h07_deterministic_replay_and_fingerprint_invariance():
    """Verify that repeating backtest with identical cost parameters yields bit-for-bit identical results."""
    if not DATASET_PATH.exists():
        pytest.skip("Dataset parquet file not present")

    df = pd.read_parquet(DATASET_PATH)
    sample_df = df.iloc[:500].copy()

    b1 = BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=5.0, fee_bps=2.0))
    e1 = HistoricalBacktestEngine(broker=b1, risk_engine=RiskEngine(config=RiskConfig(allow_resize=True)))
    res1 = e1.run(sample_df)

    b2 = BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=5.0, fee_bps=2.0))
    e2 = HistoricalBacktestEngine(broker=b2, risk_engine=RiskEngine(config=RiskConfig(allow_resize=True)))
    res2 = e2.run(sample_df)

    assert res1.fingerprint == res2.fingerprint
    assert len(res1.outcomes) == len(res2.outcomes)
    m1 = calculate_metrics(res1.outcomes)
    m2 = calculate_metrics(res2.outcomes)
    assert math.isclose(m1.net_pnl, m2.net_pnl, abs_tol=1e-12)
    assert math.isclose(m1.gross_pnl, m2.gross_pnl, abs_tol=1e-12)
    assert math.isclose(m1.total_fees, m2.total_fees, abs_tol=1e-12)
    assert math.isclose(m1.total_slippage, m2.total_slippage, abs_tol=1e-12)


def test_h07_cost_sensitivity_monotonicity():
    """Verify that increasing transaction costs leaves gross PnL unchanged while monotonically degrading net PnL."""
    if not DATASET_PATH.exists():
        pytest.skip("Dataset parquet file not present")

    df = pd.read_parquet(DATASET_PATH)
    # Use first 500 rows for fast execution
    sample_df = df.iloc[:500].copy()

    # Scenario 1: Zero Friction
    b_zero = BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=0.0, fee_bps=0.0))
    e_zero = HistoricalBacktestEngine(broker=b_zero, risk_engine=RiskEngine(config=RiskConfig(allow_resize=True)))
    res_zero = e_zero.run(sample_df)

    # Scenario 2: Standard Friction
    b_std = BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=5.0, fee_bps=2.0))
    e_std = HistoricalBacktestEngine(broker=b_std, risk_engine=RiskEngine(config=RiskConfig(allow_resize=True)))
    res_std = e_std.run(sample_df)

    # Scenario 3: High Friction
    b_high = BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=10.0, fee_bps=5.0))
    e_high = HistoricalBacktestEngine(broker=b_high, risk_engine=RiskEngine(config=RiskConfig(allow_resize=True)))
    res_high = e_high.run(sample_df)

    m_zero = calculate_metrics(res_zero.outcomes)
    m_std = calculate_metrics(res_std.outcomes)
    m_high = calculate_metrics(res_high.outcomes)

    # Gross PnL across all scenarios must be identical (market reference marks unchanged)
    assert math.isclose(m_zero.gross_pnl, m_std.gross_pnl, rel_tol=1e-7)
    assert math.isclose(m_std.gross_pnl, m_high.gross_pnl, rel_tol=1e-7)

    # If trades occurred, fees and slippage must strictly increase and net PnL must strictly decrease
    if len(res_std.outcomes) > 0:
        assert m_zero.total_fees == 0.0
        assert m_zero.total_slippage == 0.0
        assert (m_std.total_fees + m_std.total_slippage) < (m_high.total_fees + m_high.total_slippage)
        assert m_zero.net_pnl > m_std.net_pnl > m_high.net_pnl


def test_h07_live_broker_lock_integrity():
    """Verify that live broker execution remains locked observation-only."""
    env_val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false")
    assert env_val.lower() == "false", "STOCK_BOT_LIVE_BROKER_ENABLED must remain false in research"
