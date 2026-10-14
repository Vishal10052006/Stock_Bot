"""Phase 12 historical backtesting engine tests."""

from __future__ import annotations

import pandas as pd
import pytest

from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from paper.runtime import PaperTradingConfig, PaperTradingRuntime
from trading.strategy.models import StrategyDirection


def _row(
    timestamp: str,
    *,
    symbol: str = "ITC",
    open: float | None = None,
    close: float = 100.0,
    high: float | None = None,
    low: float | None = None,
    regime: str = "TREND_UP",
    regime_probability: float = 0.90,
    vwap_distance_pct: float = 1.0,
    rvol_20: float = 1.5,
    higher_high: bool = True,
    higher_low: bool = True,
    lower_low: bool = False,
    lower_high: bool = False,
    atr_14: float = 2.0,
    support_20: float | None = None,
    resistance_20: float | None = None,
    volume: float = 10_000_000.0,
) -> dict:
    if open is None:
        open = close
    if high is None:
        high = max(open, close)
    if low is None:
        low = min(open, close)
    if support_20 is None:
        support_20 = close - 2.0
    if resistance_20 is None:
        resistance_20 = close + 2.0

    return {
        "timestamp": timestamp,
        "symbol": symbol,
        "open": open,
        "close": close,
        "high": high,
        "low": low,
        "regime": regime,
        "regime_probability": regime_probability,
        "vwap_distance_pct": vwap_distance_pct,
        "rvol_20": rvol_20,
        "higher_high": higher_high,
        "higher_low": higher_low,
        "lower_low": lower_low,
        "lower_high": lower_high,
        "atr_14": atr_14,
        "support_20": support_20,
        "resistance_20": resistance_20,
        "volume": volume,
    }


def test_empty_dataframe_returns_empty_result() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame())
    assert result.steps == ()
    assert result.outcomes == ()


def test_rows_are_processed_chronologically_without_mutating_input() -> None:
    rows = pd.DataFrame([
        _row("2026-01-01 09:25:00+05:30", close=101.0),
        _row("2026-01-01 09:15:00+05:30", close=100.0),
    ])
    original = rows.copy(deep=True)

    result = HistoricalBacktestEngine().run(rows)

    assert [step.timestamp for step in result.steps] == sorted(
        step.timestamp for step in result.steps
    )
    pd.testing.assert_frame_equal(rows, original)


def test_actionable_signal_creates_paper_order() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=101.0),
        _row("2026-01-01 09:25:00+05:30", open=101.0, close=101.0),
    ]))
    assert len(result.orders) == 1
    assert result.orders[0].status.value == "FILLED"
    assert result.orders[0].timestamp == pd.Timestamp("2026-01-01 09:20:00+05:30")


def test_no_trade_does_not_create_order() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", regime="RANGE"),
    ]))
    assert result.orders == ()


def test_final_historical_observation_cannot_open_new_trade() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", regime="RANGE"),
        _row("2026-01-01 09:20:00+05:30", regime="TREND_UP"),
    ]))
    assert len(result.orders) == 0


def test_trade_is_closed_at_end_of_historical_data() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=101.0),
        _row("2026-01-01 09:25:00+05:30", open=101.0, close=102.0),
    ]))
    assert result.completed_trades == 1
    assert result.outcomes[0].exit_time == pd.Timestamp(
        "2026-01-01 09:25:00+05:30"
    )


def test_max_holding_time_closes_trade() -> None:
    result = HistoricalBacktestEngine(
        config=BacktestConfig(max_holding_minutes=60.0),
    ).run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=101.0),
        _row("2026-01-01 10:20:00+05:30", open=101.0, close=102.0),
    ]))
    assert result.completed_trades == 1
    assert result.outcomes[0].holding_minutes == 60.0


def test_invalid_price_is_rejected() -> None:
    with pytest.raises(ValueError, match="prices.*positive"):
        HistoricalBacktestEngine().run(pd.DataFrame([
            _row("2026-01-01 09:15:00+05:30", close=0.0),
        ]))


def test_missing_required_strategy_column_is_rejected() -> None:
    rows = pd.DataFrame([_row("2026-01-01 09:15:00+05:30")]).drop(
        columns=["rvol_20"]
    )
    with pytest.raises(ValueError, match="missing required columns"):
        HistoricalBacktestEngine().run(rows)


def test_intraday_trade_does_not_carry_to_next_session() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=101.0),
        _row("2026-01-01 15:25:00+05:30", open=101.0, close=101.0),
        _row("2026-01-02 09:15:00+05:30", open=99.0, close=99.0),
    ]))
    assert result.completed_trades == 1
    assert result.outcomes[0].exit_time == pd.Timestamp(
        "2026-01-01 15:25:00+05:30"
    )


def test_last_available_session_bar_is_not_an_entry_bar() -> None:
    result = HistoricalBacktestEngine().run(pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 15:25:00+05:30", close=101.0),
    ]))
    # 09:15 signal cannot enter on 15:25 (final session bar), and 15:25 cannot queue for tomorrow
    assert len(result.orders) == 0


def test_duplicate_symbol_timestamp_rows_are_rejected() -> None:
    row = _row("2026-01-01 09:15:00+05:30")
    with pytest.raises(ValueError, match="duplicate"):
        HistoricalBacktestEngine().run(pd.DataFrame([row, row]))


# --- TASK 1.4.3B DEDICATED CAUSAL & OHLC CONTRACT TESTS ---


def test_signal_on_candle_k_does_not_fill_at_candle_k() -> None:
    """A signal on candle k cannot fill at candle k open or close."""
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", open=98.0, close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=102.0, close=103.0),
        _row("2026-01-01 09:25:00+05:30", open=103.0, close=103.0),
    ])
    result = HistoricalBacktestEngine().run(rows)

    # Step 0 (candle k) must have NO executed order
    assert result.steps[0].order is None
    assert len(result.orders) == 1

    # Order must execute on candle k+1 (step 1)
    executed_order = result.orders[0]
    assert executed_order.timestamp == pd.Timestamp("2026-01-01 09:20:00+05:30")
    # Must NOT fill at candle k open (98.0) or candle k close (100.0)
    assert executed_order.fill_price != 98.0
    assert executed_order.fill_price != 100.0
    assert executed_order.fill_price >= 102.0  # candle k+1 open is 102.0


def test_execution_occurs_at_candle_k_plus_1_open_with_directional_slippage() -> None:
    """Execution occurs at candle k+1 open price with directional slippage (BUY adds slippage)."""
    runtime = PaperTradingRuntime(
        config=PaperTradingConfig(
            slippage_bps=10.0,  # 0.10%
            fee_bps=0.0,
        )
    )
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=105.0, close=105.0),
        _row("2026-01-01 09:25:00+05:30", open=105.0, close=105.0),
    ])
    result = HistoricalBacktestEngine(runtime=runtime).run(rows)

    assert len(result.orders) == 1
    # For a BUY (LONG), fill price = open * (1 + 0.001) = 105.0 * 1.001 = 105.105
    assert result.orders[0].fill_price == pytest.approx(105.105)


def test_next_candle_open_is_used_as_reference_fill_on_gap() -> None:
    """When candle k+1 gaps up, reference fill is candle k+1 open, not candle k close."""
    runtime = PaperTradingRuntime(
        config=PaperTradingConfig(slippage_bps=0.0, fee_bps=0.0)
    )
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=110.0, close=110.0),
        _row("2026-01-01 09:25:00+05:30", open=110.0, close=110.0),
    ])
    result = HistoricalBacktestEngine(runtime=runtime).run(rows)

    assert len(result.orders) == 1
    # With 0 slippage, fill price is strictly the gap open (110.0), not previous close (100.0)
    assert result.orders[0].fill_price == 110.0


def test_pending_order_expires_across_overnight_boundary() -> None:
    """Pending order queued on day 1 must expire and not execute on day 2."""
    rows = pd.DataFrame([
        _row("2026-01-01 15:20:00+05:30", close=100.0),
        _row("2026-01-02 09:15:00+05:30", open=100.0, close=100.0, regime="RANGE"),
        _row("2026-01-02 09:20:00+05:30", open=100.0, close=100.0, regime="RANGE"),
    ])
    result = HistoricalBacktestEngine().run(rows)

    # Signal from 15:20 on day 1 must NOT execute on day 2
    assert len(result.orders) == 0
    assert result.completed_trades == 0


def test_execution_timestamp_matches_order_and_step_timestamp() -> None:
    """Executed order timestamp must match step timestamp and candle k+1 open timestamp."""
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=101.0),
        _row("2026-01-01 09:25:00+05:30", open=101.0, close=101.0),
    ])
    result = HistoricalBacktestEngine().run(rows)

    k_plus_1_ts = pd.Timestamp("2026-01-01 09:20:00+05:30")
    assert result.orders[0].timestamp == k_plus_1_ts
    assert result.steps[1].timestamp == k_plus_1_ts
    assert result.steps[1].order is not None
    assert result.steps[1].order.timestamp == k_plus_1_ts


def test_real_ohlc_used_for_intrabar_target_exit() -> None:
    """Intrabar high triggers target exit even if candle close is below target."""
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        # Target was set around 102.0. High hits 104.0, close falls back to 101.0.
        _row(
            "2026-01-01 09:20:00+05:30",
            open=100.0,
            close=101.0,
            high=104.0,
            low=100.0,
        ),
        _row("2026-01-01 09:25:00+05:30", open=101.0, close=101.0),
    ])
    result = HistoricalBacktestEngine().run(rows)

    # Intrabar high hit target, triggering partial exit of half position
    assert result.completed_trades >= 1
    assert result.outcomes[0].quantity == 125.0
    assert result.outcomes[0].exit_price >= 101.5


def test_missing_or_invalid_ohlc_fails_closed() -> None:
    """Missing or inverted OHLC columns fail closed with ValueError."""
    # Missing 'open'
    df_no_open = pd.DataFrame([_row("2026-01-01 09:15:00+05:30")]).drop(columns=["open"])
    with pytest.raises(ValueError, match="missing required columns.*open"):
        HistoricalBacktestEngine().run(df_no_open)

    # High < Low
    df_bad_hl = pd.DataFrame([_row("2026-01-01 09:15:00+05:30", high=95.0, low=105.0)])
    with pytest.raises(ValueError, match="high prices must be >= low prices"):
        HistoricalBacktestEngine().run(df_bad_hl)

    # High < Open
    df_bad_ho = pd.DataFrame([_row("2026-01-01 09:15:00+05:30", open=110.0, high=105.0, close=100.0)])
    with pytest.raises(ValueError, match="high prices must be >= max"):
        HistoricalBacktestEngine().run(df_bad_ho)


def test_stop_precedence_when_both_stop_and_target_touched_in_same_candle() -> None:
    """When both stop and target levels are breached in the same candle, stop takes precedence."""
    rows = pd.DataFrame([
        _row("2026-01-01 09:15:00+05:30", close=100.0),
        # Open at 100.0. High 104.0 reaches target (102.0). Low 97.0 breaches stop (98.0).
        _row(
            "2026-01-01 09:20:00+05:30",
            open=100.0,
            close=99.0,
            high=104.0,
            low=97.0,
        ),
        _row("2026-01-01 09:25:00+05:30", open=99.0, close=99.0),
    ])
    result = HistoricalBacktestEngine().run(rows)

    assert result.completed_trades == 1
    # Full position stopped out, NOT partial target
    assert result.outcomes[0].quantity == 250.0
    assert result.outcomes[0].exit_price < 100.0
    assert result.outcomes[0].gross_pnl < 0


def test_risk_authorization_rejection_prevents_queuing_and_execution() -> None:
    """When risk rejects an order (e.g. low regime probability), no order is queued or executed."""
    rows = pd.DataFrame([
        # Regime probability below strategy threshold -> no actionable signal
        _row("2026-01-01 09:15:00+05:30", regime_probability=0.40),
        _row("2026-01-01 09:20:00+05:30", open=100.0, close=100.0),
        _row("2026-01-01 09:25:00+05:30", open=100.0, close=100.0),
    ])
    result = HistoricalBacktestEngine().run(rows)

    assert len(result.orders) == 0
    assert result.completed_trades == 0
