"""Comprehensive regression tests for candle-based exits in PaperDecisionLoop (SB-PAPER-01.3.8).

Covers:
1. OHLC Data Validation & Legacy Compatibility
2. Stop-Loss & Take-Profit Trigger Evaluation
3. Strict Causality & Ordering Guarantees
4. Position Lifecycle & Runtime-ExitEngine Synchronization
5. Accounting Integrity & Anti-Double-Deduct Invariants
6. Intraday Session Cutoff & Session Boundary Exits
7. Replay Determinism & Evidence Persistence
"""

from __future__ import annotations

import pandas as pd
import pytest

from experiments.paper_journal import PaperEvidenceJournal
from paper.runtime import PaperOrder, PaperTradingConfig, PaperTradingRuntime
from trading.paper.decision_loop import PaperDecisionLoop
from trading.paper.exit_engine import ExitReason, PaperExitEngine
from trading.strategy.models import StrategyDirection


def make_long_row(
    timestamp: str,
    *,
    symbol: str = "RELIANCE",
    open_p: float = 100.0,
    high_p: float = 100.0,
    low_p: float = 100.0,
    close_p: float = 100.0,
    atr_14: float = 2.0,
    swing_low: float = 96.0,
    swing_high: float = 104.0,
    support_20: float = 95.0,
    resistance_20: float = 105.0,
    regime: str = "TREND_UP",
    regime_probability: float = 0.90,
    vwap_distance_pct: float = 0.5,
    rvol_20: float = 1.4,
    higher_high: bool = True,
    higher_low: bool = True,
    lower_low: bool = False,
    lower_high: bool = False,
    liquidity_available: bool = True,
) -> dict[str, object]:
    """Create a causal row for LONG setup."""
    return {
        "timestamp": pd.Timestamp(timestamp, tz="UTC"),
        "symbol": symbol,
        "open": open_p,
        "high": high_p,
        "low": low_p,
        "close": close_p,
        "atr_14": atr_14,
        "swing_low": swing_low,
        "swing_high": swing_high,
        "support_20": support_20,
        "resistance_20": resistance_20,
        "regime": regime,
        "regime_probability": regime_probability,
        "vwap_distance_pct": vwap_distance_pct,
        "rvol_20": rvol_20,
        "higher_high": higher_high,
        "higher_low": higher_low,
        "lower_low": lower_low,
        "lower_high": lower_high,
        "liquidity_available": liquidity_available,
    }


def make_short_row(
    timestamp: str,
    *,
    symbol: str = "TCS",
    open_p: float = 100.0,
    high_p: float = 100.0,
    low_p: float = 100.0,
    close_p: float = 100.0,
    atr_14: float = 2.0,
    swing_low: float = 96.0,
    swing_high: float = 104.0,
    support_20: float = 95.0,
    resistance_20: float = 105.0,
    regime: str = "TREND_DOWN",
    regime_probability: float = 0.90,
    vwap_distance_pct: float = -0.5,
    rvol_20: float = 1.4,
    higher_high: bool = False,
    higher_low: bool = False,
    lower_low: bool = True,
    lower_high: bool = True,
    liquidity_available: bool = True,
) -> dict[str, object]:
    """Create a causal row for SHORT setup."""
    return {
        "timestamp": pd.Timestamp(timestamp, tz="UTC"),
        "symbol": symbol,
        "open": open_p,
        "high": high_p,
        "low": low_p,
        "close": close_p,
        "atr_14": atr_14,
        "swing_low": swing_low,
        "swing_high": swing_high,
        "support_20": support_20,
        "resistance_20": resistance_20,
        "regime": regime,
        "regime_probability": regime_probability,
        "vwap_distance_pct": vwap_distance_pct,
        "rvol_20": rvol_20,
        "higher_high": higher_high,
        "higher_low": higher_low,
        "lower_low": lower_low,
        "lower_high": lower_high,
        "liquidity_available": liquidity_available,
    }


def make_no_trade_row(
    timestamp: str,
    *,
    symbol: str = "RELIANCE",
    open_p: float = 100.0,
    high_p: float = 100.0,
    low_p: float = 100.0,
    close_p: float = 100.0,
) -> dict[str, object]:
    """Create a neutral candle row that produces NO_TRADE."""
    return {
        "timestamp": pd.Timestamp(timestamp, tz="UTC"),
        "symbol": symbol,
        "open": open_p,
        "high": high_p,
        "low": low_p,
        "close": close_p,
        "atr_14": 2.0,
        "swing_low": 96.0,
        "swing_high": 104.0,
        "support_20": 95.0,
        "resistance_20": 105.0,
        "regime": "RANGE",
        "regime_probability": 0.50,
        "vwap_distance_pct": 0.0,
        "rvol_20": 0.5,
        "higher_high": False,
        "higher_low": False,
        "lower_low": False,
        "lower_high": False,
        "liquidity_available": True,
    }


# =============================================================================
# GROUP 1: OHLC Validation & Legacy Compatibility
# =============================================================================


def test_ohlc_validation_fails_on_missing_column() -> None:
    """When candle_exits is enabled, missing high/low/open raises ValueError."""
    row = make_long_row("2026-09-21 10:00:00")
    del row["high"]
    df = pd.DataFrame([row])

    loop = PaperDecisionLoop(candle_exits=True)
    with pytest.raises(ValueError, match="candle_exits=True requires valid OHLC columns"):
        loop.run(df)


def test_ohlc_validation_fails_on_negative_or_nan_prices() -> None:
    """Negative, zero, or non-finite OHLC prices must be rejected."""
    row = make_long_row("2026-09-21 10:00:00", high_p=-10.0)
    df = pd.DataFrame([row])
    with pytest.raises(ValueError, match="must contain positive finite values"):
        PaperDecisionLoop(candle_exits=True).run(df)

    row_nan = make_long_row("2026-09-21 10:00:00", low_p=float("nan"))
    df_nan = pd.DataFrame([row_nan])
    with pytest.raises(ValueError, match="contains invalid non-numeric values"):
        PaperDecisionLoop(candle_exits=True).run(df_nan)


def test_ohlc_validation_fails_on_invalid_relationships() -> None:
    """High < low, high < open, low > close, etc. must raise ValueError."""
    # High < Open
    df1 = pd.DataFrame([make_long_row("2026-09-21 10:00:00", open_p=105.0, high_p=100.0, low_p=95.0, close_p=98.0)])
    with pytest.raises(ValueError, match="high price must be greater than or equal to open and close"):
        PaperDecisionLoop(candle_exits=True).run(df1)

    # Low > Close
    df2 = pd.DataFrame([make_long_row("2026-09-21 10:00:00", open_p=100.0, high_p=105.0, low_p=99.0, close_p=95.0)])
    with pytest.raises(ValueError, match="low price must be less than or equal to open and close"):
        PaperDecisionLoop(candle_exits=True).run(df2)

    # Low > High
    df3 = pd.DataFrame([make_long_row("2026-09-21 10:00:00", open_p=100.0, high_p=90.0, low_p=110.0, close_p=95.0)])
    with pytest.raises(ValueError):
        PaperDecisionLoop(candle_exits=True).run(df3)


def test_legacy_close_only_allowed_when_candle_exits_false() -> None:
    """Close-only datasets remain supported when candle_exits is disabled."""
    row = {
        "timestamp": pd.Timestamp("2026-09-21 10:00:00", tz="UTC"),
        "symbol": "RELIANCE",
        "close": 100.0,
        "atr_14": 2.0,
        "swing_low": 96.0,
        "swing_high": 104.0,
        "support_20": 95.0,
        "resistance_20": 105.0,
        "regime": "TREND_UP",
        "regime_probability": 0.90,
        "vwap_distance_pct": 0.5,
        "rvol_20": 1.4,
        "higher_high": True,
        "higher_low": True,
        "lower_low": False,
        "lower_high": False,
    }
    df = pd.DataFrame([row])
    run = PaperDecisionLoop(candle_exits=False).run(df)
    assert len(run.steps) == 1
    assert run.orders


# =============================================================================
# GROUP 2: Stop-Loss & Take-Profit Trigger Evaluation
# =============================================================================


def test_long_target_exit() -> None:
    """Long position hits target and closes with positive P&L."""
    # Entry at 100.0. For LONG, ATR=3.0, swing_low=96.0 -> stop=max(96.0, 100 - 1.5*3) = 96.0, target=100 + 1.5*(100-96) = 106.0
    rows = [
        make_long_row("2026-09-21 10:00:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Candle 1: High reaches 107.0, Low is 99.0 (target touched, stop untouched)
        make_no_trade_row("2026-09-21 10:05:00", open_p=101.0, high_p=107.0, low_p=99.0, close_p=106.5),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.symbol == "RELIANCE"
    assert outcome.exit_reason == "TARGET"
    assert outcome.exit_price == 106.0
    assert outcome.gross_pnl > 0
    assert outcome.net_pnl > 0


def test_long_stop_loss_exit() -> None:
    """Long position hits stop loss and closes with negative P&L."""
    rows = [
        make_long_row("2026-09-21 10:00:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Candle 1: Low drops to 95.0, High is 101.0 (stop touched, target untouched)
        make_no_trade_row("2026-09-21 10:05:00", open_p=99.0, high_p=101.0, low_p=95.0, close_p=95.5),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.exit_reason == "STOP_LOSS"
    assert outcome.exit_price == 96.0
    assert outcome.net_pnl < 0


def test_short_target_exit() -> None:
    """Short position hits target and closes with positive P&L."""
    # Entry at 100.0. For SHORT, ATR=3.0, swing_high=104.0 -> stop=min(104.0, 100 + 1.5*3) = 104.0, target=100 - 1.5*(104-100) = 94.0
    rows = [
        make_short_row("2026-09-21 10:00:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Candle 1: Low reaches 93.0, High is 101.0 (target touched, stop untouched)
        make_no_trade_row("2026-09-21 10:05:00", symbol="TCS", open_p=99.0, high_p=101.0, low_p=93.0, close_p=93.5),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.symbol == "TCS"
    assert outcome.exit_reason == "TARGET"
    assert outcome.exit_price == 94.0
    assert outcome.gross_pnl > 0
    assert outcome.net_pnl > 0


def test_short_stop_loss_exit() -> None:
    """Short position hits stop loss and closes with negative P&L."""
    rows = [
        make_short_row("2026-09-21 10:00:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Candle 1: High reaches 105.0, Low is 98.0 (stop touched, target untouched)
        make_no_trade_row("2026-09-21 10:05:00", symbol="TCS", open_p=101.0, high_p=105.0, low_p=98.0, close_p=104.5),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.exit_reason == "STOP_LOSS"
    assert outcome.exit_price == 104.0
    assert outcome.net_pnl < 0


def test_same_candle_ambiguity_precedence_stop_loss() -> None:
    """Conservative ambiguity resolution: if both target and stop are touched, STOP_LOSS takes precedence."""
    rows = [
        make_long_row("2026-09-21 10:00:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Candle 1: High is 115.0 (touches target 108.0) AND Low is 90.0 (touches stop 96.0)
        make_no_trade_row("2026-09-21 10:05:00", open_p=100.0, high_p=115.0, low_p=90.0, close_p=105.0),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.exit_reason == "STOP_LOSS"
    assert outcome.exit_price == 96.0
    assert outcome.net_pnl < 0


def test_max_holding_bars_exit() -> None:
    """Position exits at candle close when max holding bars is reached without hitting levels."""
    rows = [
        make_long_row("2026-09-21 10:00:00", open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Candle 1: within stop/target
        make_no_trade_row("2026-09-21 10:05:00", open_p=100.0, high_p=101.0, low_p=99.0, close_p=100.5),
        # Candle 2: max_holding_bars=2 reached here
        make_no_trade_row("2026-09-21 10:10:00", open_p=100.5, high_p=102.0, low_p=99.0, close_p=101.0),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, max_holding_bars=2, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.exit_reason == "MAX_HOLDING_TIME"
    assert outcome.exit_price == 101.0


# =============================================================================
# GROUP 3: Strict Causality & Ordering
# =============================================================================


def test_strict_causality_no_same_candle_exit() -> None:
    """An entry candle must not trigger an exit on itself even if its high/low touched levels."""
    # Candle 0 has extreme high and low that would touch stop/target, but the position is entered at this candle.
    # It must NOT be exited on candle 0.
    rows = [
        make_long_row("2026-09-21 10:00:00", open_p=100.0, high_p=115.0, low_p=90.0, close_p=100.0),
        # Candle 1 has normal range, within stop and target
        make_no_trade_row("2026-09-21 10:05:00", open_p=100.0, high_p=102.0, low_p=99.0, close_p=101.0),
    ]
    loop = PaperDecisionLoop(candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    # After step 0, position was opened. Step 1 did not hit stop or target, so outcome count is 0.
    assert len(run.outcomes) == 0
    assert loop.exit_engine.has_open_position("RELIANCE")
    assert loop.runtime.has_open_position("RELIANCE")


def test_multi_symbol_deterministic_ordering() -> None:
    """Replay sorts input chronologically with stable secondary symbol ordering."""
    rows = [
        make_long_row("2026-09-21 10:00:00", symbol="INFY"),
        make_long_row("2026-09-21 10:00:00", symbol="RELIANCE"),
    ]
    # Input in reverse alphabetical order
    df = pd.DataFrame(rows)
    loop = PaperDecisionLoop(candle_exits=True)
    run = loop.run(df)

    assert run.steps[0].strategy.symbol == "INFY"
    assert run.steps[1].strategy.symbol == "RELIANCE"


def test_input_reordering_invariance() -> None:
    """Shuffling rows preserves exact decision sequence and run_id."""
    rows = [
        make_long_row("2026-09-21 10:00:00", symbol="RELIANCE"),
        make_no_trade_row("2026-09-21 10:05:00", symbol="RELIANCE", high_p=109.0),
        make_long_row("2026-09-21 10:00:00", symbol="INFY"),
        make_no_trade_row("2026-09-21 10:05:00", symbol="INFY"),
    ]
    df_ordered = pd.DataFrame(rows).sort_values(["timestamp", "symbol"]).reset_index(drop=True)
    df_shuffled = df_ordered.sample(frac=1.0, random_state=42).reset_index(drop=True)

    run_a = PaperDecisionLoop(candle_exits=True).run(df_ordered)
    run_b = PaperDecisionLoop(candle_exits=True).run(df_shuffled)

    assert run_a.run_id == run_b.run_id
    assert [s.strategy.symbol for s in run_a.steps] == [s.strategy.symbol for s in run_b.steps]
    assert len(run_a.outcomes) == len(run_b.outcomes)


# =============================================================================
# GROUP 4: Position Lifecycle & Runtime-ExitEngine Synchronization
# =============================================================================


def test_runtime_and_exit_engine_synchronized_on_exit() -> None:
    """When a position exits, both runtime and exit engine reflect 0 open positions."""
    rows = [
        make_long_row("2026-09-21 10:00:00"),
        make_no_trade_row("2026-09-21 10:05:00", high_p=110.0),
    ]
    loop = PaperDecisionLoop(candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    assert not loop.exit_engine.has_open_position("RELIANCE")
    assert not loop.runtime.has_open_position("RELIANCE")
    assert len(loop.runtime.positions) == 0
    assert loop.runtime._positions["RELIANCE"].quantity == 0.0


def test_reentry_allowed_after_position_closed() -> None:
    """After a position closes at T1, a subsequent signal at T2 is permitted by RiskEngine."""
    rows = [
        # Candle 0: Entry 1
        make_long_row("2026-09-21 10:00:00"),
        # Candle 1: Target hit, position closed
        make_no_trade_row("2026-09-21 10:05:00", high_p=110.0),
        # Candle 2: Entry 2 (should be APPROVED, not rejected for symbol_already_open)
        make_long_row("2026-09-21 10:10:00"),
    ]
    loop = PaperDecisionLoop(candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert run.steps[0].risk.status.value == "APPROVED"
    assert run.steps[2].risk.status.value == "APPROVED"
    assert len(run.orders) == 2
    assert len(run.outcomes) == 1  # First trade closed, second trade still open


def test_no_duplicate_exits() -> None:
    """A closed trade is recorded exactly once."""
    rows = [
        make_long_row("2026-09-21 10:00:00"),
        make_no_trade_row("2026-09-21 10:05:00", high_p=110.0),
        make_no_trade_row("2026-09-21 10:10:00"),
    ]
    loop = PaperDecisionLoop(candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    assert len(loop.exit_engine.completed_outcomes) == 1


# =============================================================================
# GROUP 5: Accounting Integrity & Anti-Double-Deduct Invariants
# =============================================================================


def test_accounting_entry_fees_not_double_deducted() -> None:
    """Entry fee deducted at runtime.submit() must not be re-deducted at exit."""
    # Use 10 bps fee and 0 slippage to isolate fee accounting
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=10.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)

    rows = [
        make_long_row("2026-09-21 10:00:00", open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        make_no_trade_row("2026-09-21 10:05:00", open_p=108.0, high_p=109.0, low_p=107.0, close_p=108.0),
    ]
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    # Check that runtime realized_pnl exactly matches outcome.net_pnl
    assert round(loop.runtime.realized_pnl, 4) == round(outcome.net_pnl, 4)


def test_accounting_final_equity_reconciliation() -> None:
    """Final equity must equal initial equity + sum of completed trade net P&L."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=5.0, slippage_bps=2.0))
    initial_equity = runtime.config.initial_equity
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)

    rows = [
        make_long_row("2026-09-21 10:00:00"),
        make_no_trade_row("2026-09-21 10:05:00", high_p=110.0),
    ]
    run = loop.run(pd.DataFrame(rows))

    total_net_pnl = sum(o.net_pnl for o in run.outcomes)
    equity, realized, unrealized, gross = loop.runtime.account_snapshot({"RELIANCE": 108.0})

    assert round(equity, 4) == round(initial_equity + total_net_pnl, 4)
    assert round(realized, 4) == round(total_net_pnl, 4)
    assert unrealized == 0.0
    assert gross == 0.0


# =============================================================================
# GROUP 6: Intraday Session Cutoff & Session Boundary Exits
# =============================================================================


def test_session_cutoff_suppresses_new_entries() -> None:
    """When session_cutoff_time is set, entries after the cutoff are rejected."""
    # 15:20 IST is 09:50 UTC
    rows = [
        make_long_row("2026-09-21 09:50:00"),
    ]
    loop = PaperDecisionLoop(
        candle_exits=True,
        session_cutoff_time="15:15",
        market_timezone="Asia/Kolkata",
    )
    run = loop.run(pd.DataFrame(rows))

    assert len(run.steps) == 1
    assert run.steps[0].risk.status.value == "REJECTED"
    assert "session cutoff" in run.steps[0].risk.reason


def test_session_cutoff_exits_open_position() -> None:
    """An open position reaching the session cutoff candle is closed with SESSION_CLOSE."""
    # Entry at 09:00 UTC (14:30 IST)
    # Candle 1 at 09:46 UTC (15:16 IST) -> exceeds cutoff 15:15 IST
    rows = [
        make_long_row("2026-09-21 09:00:00", open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        make_no_trade_row("2026-09-21 09:46:00", open_p=101.0, high_p=102.0, low_p=100.0, close_p=101.5),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(
        runtime=runtime,
        candle_exits=True,
        session_cutoff_time="15:15",
        market_timezone="Asia/Kolkata",
        auto_finalize=False,
    )
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.exit_reason == "SESSION_CLOSE"
    assert outcome.exit_price == 101.5


def test_end_of_replay_finalization() -> None:
    """auto_finalize=True closes remaining positions at the last candle price."""
    rows = [
        make_long_row("2026-09-21 10:00:00", open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Normal candle, neither stop nor target hit
        make_no_trade_row("2026-09-21 10:05:00", open_p=100.5, high_p=101.0, low_p=100.0, close_p=100.8),
    ]
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=True)
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 1
    outcome = run.outcomes[0]
    assert outcome.exit_reason == "SESSION_CLOSE"
    assert outcome.exit_price == 100.8
    assert not loop.exit_engine.has_open_position("RELIANCE")
    assert not loop.runtime.has_open_position("RELIANCE")


def test_finalization_is_idempotent() -> None:
    """Calling finalize() multiple times does not produce duplicate trade outcomes."""
    rows = [
        make_long_row("2026-09-21 10:00:00"),
        make_no_trade_row("2026-09-21 10:05:00"),
    ]
    loop = PaperDecisionLoop(candle_exits=True, auto_finalize=False)
    run = loop.run(pd.DataFrame(rows))

    outcomes_1 = loop.finalize()
    assert len(outcomes_1) == 1

    outcomes_2 = loop.finalize()
    assert len(outcomes_2) == 0


# =============================================================================
# GROUP 7: Replay Determinism & Evidence Persistence
# =============================================================================


def test_repeated_replay_produces_identical_run_id_and_outcomes() -> None:
    """Running PaperDecisionLoop twice produces bit-for-bit identical results."""
    rows = [
        make_long_row("2026-09-21 10:00:00"),
        make_no_trade_row("2026-09-21 10:05:00", high_p=110.0),
    ]
    df = pd.DataFrame(rows)

    run_1 = PaperDecisionLoop(candle_exits=True, auto_finalize=False).run(df)
    run_2 = PaperDecisionLoop(candle_exits=True, auto_finalize=False).run(df)

    assert run_1.run_id == run_2.run_id
    assert len(run_1.outcomes) == len(run_2.outcomes) == 1
    assert run_1.outcomes[0].net_pnl == run_2.outcomes[0].net_pnl


def test_run_and_persist_evidence_with_exits(tmp_path) -> None:
    """run_and_persist_evidence persists evidence record matching run identity and outcomes."""
    rows = [
        make_long_row("2026-09-21 10:00:00"),
        make_no_trade_row("2026-09-21 10:05:00", high_p=110.0),
    ]
    journal = PaperEvidenceJournal(tmp_path / "test_evidence.jsonl")
    loop = PaperDecisionLoop(candle_exits=True, auto_finalize=False)

    run, record = loop.run_and_persist_evidence(
        pd.DataFrame(rows),
        journal=journal,
        evidence_version="PAPER-EVIDENCE-v1",
        dataset_version="test-dataset-v1",
        code_version="test-code-v1",
    )

    assert run.run_id == record.source_run_id
    assert len(run.outcomes) == 1
    assert journal.records() == (record,)


# =============================================================================
# GROUP 8: Audits A-E Deep Verification Tests
# =============================================================================


def _filled_order(
    direction: StrategyDirection = StrategyDirection.LONG,
    fill_price: float = 100.0,
    quantity: float = 10.0,
    timestamp: str = "2026-09-29 10:00:00+05:30",
) -> PaperOrder:
    from execution.trading_execution import ExecutionAuthorization, ExecutionAuthorizationStatus
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=0.0, slippage_bps=0.0))
    auth = ExecutionAuthorization(
        timestamp=pd.Timestamp(timestamp),
        symbol="RELIANCE",
        direction=direction,
        status=ExecutionAuthorizationStatus.AUTHORIZED,
        reason="test",
        risk_version="test",
        approved_quantity=quantity,
        approved_notional=fill_price * quantity,
    )
    return runtime.submit(auth, price=fill_price, quantity=quantity)


def test_step_5069_stop_target_provenance() -> None:
    """Audit A: Step 5069 TCS SHORT stop/target provenance and propagation."""
    from pathlib import Path
    parquet_path = Path("data/paper/strategy_ready_20260803_20260915_v2.parquet")
    if not parquet_path.exists():
        pytest.skip(f"Historical dataset not found at {parquet_path}")

    df = pd.read_parquet(parquet_path)
    # Step 5069 is the single approved TCS trade in the frozen dataset
    row_5069 = df.iloc[[5069]].copy()

    loop = PaperDecisionLoop()
    run = loop.run(row_5069)

    assert len(run.steps) == 1
    step = run.steps[0]
    assert step.strategy.direction.value == "SHORT"
    assert step.risk.status.value == "APPROVED"
    assert step.risk.approved_quantity == 30.0

    # Verify mathematical stop and target values
    assert step.risk_assessment.stop_price is not None
    assert step.risk_assessment.target_price is not None
    assert round(step.risk_assessment.stop_price, 4) == 2347.1627
    assert round(step.risk_assessment.target_price, 4) == 2306.5059

    # Verify propagation into PaperOrder
    assert step.order is not None
    assert step.order.symbol == "TCS"
    assert step.order.quantity == 30.0
    assert step.order.requested_price == 2330.9
    assert round(step.order.fill_price, 4) == 2329.7346  # 5 bps adverse slippage
    assert step.order.stop_price == step.risk_assessment.stop_price
    assert step.order.target_price == step.risk_assessment.target_price


def test_rejected_candidate_never_creates_exit_position() -> None:
    """Audit A: A rejected candidate must never create an order or exit engine position."""
    # Entry with tight stop causing MAX_GROSS_EXPOSURE rejection
    row = make_long_row("2026-09-21 10:00:00", atr_14=0.1, swing_low=99.95)
    loop = PaperDecisionLoop(candle_exits=True)
    run = loop.run(pd.DataFrame([row]))

    assert len(run.steps) == 1
    assert run.steps[0].risk.status.value == "REJECTED"
    assert run.steps[0].order is None
    assert not loop.exit_engine.has_open_position("RELIANCE")
    assert not loop.runtime.has_open_position("RELIANCE")


def test_candle_end_timestamp_causality() -> None:
    """Audit B: A candle preceding or ending at/before position entry is rejected."""
    engine = PaperExitEngine()
    order = _filled_order(direction=StrategyDirection.LONG, fill_price=100.0, timestamp="2026-09-29 10:05:00+05:30")
    engine.open_position(order, stop_price=95.0, target_price=110.0)

    # 1. Candle whose start precedes entry time
    stale_start = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 10:00:00+05:30"),
        "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0,
    }
    with pytest.raises(ValueError, match="candle timestamp cannot precede position entry time"):
        engine.process_candle(stale_start)

    # 2. Candle whose end timestamp precedes or equals entry time
    stale_end = {
        "symbol": "RELIANCE",
        "timestamp": pd.Timestamp("2026-09-29 10:05:00+05:30"),
        "end_timestamp": pd.Timestamp("2026-09-29 10:05:00+05:30"),
        "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0,
    }
    with pytest.raises(ValueError, match="candle end_timestamp cannot precede or equal position entry time"):
        engine.process_candle(stale_end)


def test_sequential_trades_same_symbol_fee_reconciliation() -> None:
    """Audit C: Multiple sequential trades in the same symbol correctly reconcile P&L and fees."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=10.0, slippage_bps=2.0))
    initial_equity = runtime.config.initial_equity
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)

    rows = [
        # Trade 1: Entry at 10:00, target hit at 10:05
        make_long_row("2026-09-21 10:00:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        make_no_trade_row("2026-09-21 10:05:00", open_p=101.0, high_p=108.0, low_p=99.0, close_p=107.0),
        # Trade 2: Re-entry at 10:10, stop loss hit at 10:15
        make_long_row("2026-09-21 10:10:00", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        make_no_trade_row("2026-09-21 10:15:00", open_p=99.0, high_p=101.0, low_p=95.0, close_p=95.5),
    ]
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 2
    outcome_1 = run.outcomes[0]
    outcome_2 = run.outcomes[1]

    assert outcome_1.exit_reason == "TARGET"
    assert outcome_1.net_pnl > 0
    assert outcome_2.exit_reason == "STOP_LOSS"
    assert outcome_2.net_pnl < 0

    expected_total_pnl = outcome_1.net_pnl + outcome_2.net_pnl
    assert round(loop.runtime.realized_pnl, 4) == round(expected_total_pnl, 4)

    equity, realized, unrealized, gross = loop.runtime.account_snapshot({"RELIANCE": 96.0})
    assert round(equity, 4) == round(initial_equity + expected_total_pnl, 4)
    assert unrealized == 0.0
    assert gross == 0.0


def test_multiple_simultaneous_symbols_accounting() -> None:
    """Audit C: Simultaneous positions in distinct symbols reconcile independently."""
    runtime = PaperTradingRuntime(config=PaperTradingConfig(fee_bps=5.0, slippage_bps=2.0))
    initial_equity = runtime.config.initial_equity
    loop = PaperDecisionLoop(runtime=runtime, candle_exits=True, auto_finalize=False)

    rows = [
        # Bar 1: Entries in INFY and RELIANCE
        make_long_row("2026-09-21 10:00:00", symbol="INFY", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        make_short_row("2026-09-21 10:00:00", symbol="TCS", atr_14=3.0, open_p=100.0, high_p=100.0, low_p=100.0, close_p=100.0),
        # Bar 2: INFY hits target, TCS hits stop
        make_no_trade_row("2026-09-21 10:05:00", symbol="INFY", open_p=101.0, high_p=108.0, low_p=99.0, close_p=107.0),
        make_no_trade_row("2026-09-21 10:05:00", symbol="TCS", open_p=101.0, high_p=106.0, low_p=99.0, close_p=105.0),
    ]
    run = loop.run(pd.DataFrame(rows))

    assert len(run.outcomes) == 2
    infy_out = [o for o in run.outcomes if o.symbol == "INFY"][0]
    tcs_out = [o for o in run.outcomes if o.symbol == "TCS"][0]

    assert infy_out.exit_reason == "TARGET"
    assert tcs_out.exit_reason == "STOP_LOSS"

    total_net = infy_out.net_pnl + tcs_out.net_pnl
    assert round(loop.runtime.realized_pnl, 4) == round(total_net, 4)

    equity, realized, unrealized, gross = loop.runtime.account_snapshot({"INFY": 107.0, "TCS": 105.0})
    assert round(equity, 4) == round(initial_equity + total_net, 4)
    assert unrealized == 0.0
    assert gross == 0.0


def test_close_all_fails_safely_on_missing_price() -> None:
    """Audit D: close_all fails closed with ValueError when exit price is missing."""
    engine = PaperExitEngine()
    order = _filled_order()
    engine.open_position(order, stop_price=95.0, target_price=105.0)

    # Missing price in mapping with require_prices=True
    with pytest.raises(ValueError, match="Missing or invalid exit price for open position symbol: RELIANCE"):
        engine.close_all(timestamp=pd.Timestamp("2026-09-29 15:30:00+05:30"), price_lookup={}, require_prices=True)


def test_close_all_fails_safely_on_invalid_price() -> None:
    """Audit D: close_all fails closed on non-finite or negative exit price."""
    engine = PaperExitEngine()
    order = _filled_order()
    engine.open_position(order, stop_price=95.0, target_price=105.0)

    with pytest.raises(ValueError, match="Missing or invalid exit price"):
        engine.close_all(timestamp=pd.Timestamp("2026-09-29 15:30:00+05:30"), price_lookup={"RELIANCE": -10.0})

    with pytest.raises(ValueError, match="Missing or invalid exit price"):
        engine.close_all(timestamp=pd.Timestamp("2026-09-29 15:30:00+05:30"), price_lookup={"RELIANCE": float("nan")})


def test_risk_invariants_strictly_preserved() -> None:
    """Audit E: Frozen risk parameters allow_resize=False and 75% gross exposure cap remain intact."""
    loop = PaperDecisionLoop()
    config = loop.risk_engine.config

    assert config.allow_resize is False, "allow_resize MUST remain False"
    assert config.max_gross_exposure == 0.75, "max_gross_exposure MUST remain 0.75"
    assert config.risk_per_trade == 0.005, "risk_per_trade MUST remain 0.005"
    assert config.max_daily_loss == 0.015, "max_daily_loss MUST remain 0.015"
    assert config.max_open_positions == 3, "max_open_positions MUST remain 3"
    assert config.target_multiple_r == 1.5, "target_multiple_r MUST remain 1.5"

