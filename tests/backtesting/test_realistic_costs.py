"""Phase 1 tests for realistic Upstox NSE intraday equity cost model."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd
import pytest

from backtesting.costs import (
    CostConfig,
    TransactionCostModel,
    load_cost_config,
    round_paise,
)
from backtesting.engine import BacktestConfig, FillTimingMode, HistoricalBacktestEngine
from backtesting.reports import build_report
from paper.runtime import PaperTradingConfig, PaperTradingRuntime


def test_upstox_config_loads_and_validates() -> None:
    cfg = load_cost_config()
    assert cfg.mode == "nse_intraday"
    assert cfg.config_id == "nse_intraday_equity_upstox_v1"
    assert cfg.brokerage_rate == pytest.approx(0.001)
    assert cfg.brokerage_cap_per_order == pytest.approx(20.0)
    assert cfg.stt_rate_sell == pytest.approx(0.00025)
    assert cfg.exchange_txn_rate == pytest.approx(0.000030699)
    assert cfg.sebi_rate == pytest.approx(0.000001)
    assert cfg.ipft_rate == pytest.approx(0.000000001)
    assert cfg.stamp_duty_rate_buy == pytest.approx(0.00003)
    assert cfg.gst_rate == pytest.approx(0.18)
    assert cfg.gst_on_ipft is True
    assert cfg.unverified_fields == ()


@pytest.mark.parametrize(
    ("price", "qty", "expected_buy", "expected_sell"),
    [
        # 1. Tiny trade: 50 * 10 = 500. 0.1% brokerage = 0.50 (< 20 cap)
        (
            50.0,
            10.0,
            {
                "brokerage": 0.50,
                "exchange_transaction": 0.02,  # 500 * 0.000030699 = 0.01535 -> 0.02
                "sebi": 0.00,                  # 500 * 0.000001 = 0.0005 -> 0.00
                "ipft": 0.00,                  # 500 * 0.000000001 = 0.0000005 -> 0.00
                "stt": 0.00,
                "stamp_duty": 0.02,            # 500 * 0.00003 = 0.015 -> 0.02
                "gst": 0.09,                   # (0.50 + 0.02) * 0.18 = 0.0936 -> 0.09
            },
            {
                "brokerage": 0.50,
                "exchange_transaction": 0.02,
                "sebi": 0.00,
                "ipft": 0.00,
                "stt": 0.13,                   # 500 * 0.00025 = 0.125 -> 0.13
                "stamp_duty": 0.00,
                "gst": 0.09,
            },
        ),
        # 2. Medium trade: 200 * 100 = 20,000. 0.1% brokerage = 20.00 (exact cap)
        (
            200.0,
            100.0,
            {
                "brokerage": 20.00,
                "exchange_transaction": 0.61,  # 20000 * 0.000030699 = 0.61398 -> 0.61
                "sebi": 0.02,                  # 20000 * 0.000001 = 0.02
                "ipft": 0.00,                  # 20000 * 0.000000001 = 0.00002 -> 0.00
                "stt": 0.00,
                "stamp_duty": 0.60,            # 20000 * 0.00003 = 0.60
                "gst": 3.71,                   # (20 + 0.61 + 0.02) * 0.18 = 3.7134 -> 3.71
            },
            {
                "brokerage": 20.00,
                "exchange_transaction": 0.61,
                "sebi": 0.02,
                "ipft": 0.00,
                "stt": 5.00,                   # 20000 * 0.00025 = 5.00
                "stamp_duty": 0.00,
                "gst": 3.71,
            },
        ),
        # 3. Large trade: 2000 * 100 = 200,000. 0.1% = 200 -> capped at 20.00
        (
            2000.0,
            100.0,
            {
                "brokerage": 20.00,
                "exchange_transaction": 6.14,  # 200000 * 0.000030699 = 6.1398 -> 6.14
                "sebi": 0.20,                  # 200000 * 0.000001 = 0.20
                "ipft": 0.00,                  # 200000 * 0.000000001 = 0.0002 -> 0.00
                "stt": 0.00,
                "stamp_duty": 6.00,            # 200000 * 0.00003 = 6.00
                "gst": 4.74,                   # (20 + 6.14 + 0.20) * 0.18 = 4.7412 -> 4.74
            },
            {
                "brokerage": 20.00,
                "exchange_transaction": 6.14,
                "sebi": 0.20,
                "ipft": 0.00,
                "stt": 50.00,                  # 200000 * 0.00025 = 50.00
                "stamp_duty": 0.00,
                "gst": 4.74,
            },
        ),
    ],
)
def test_hand_computed_buy_sell_round_trip(
    price: float,
    qty: float,
    expected_buy: dict[str, float],
    expected_sell: dict[str, float],
) -> None:
    model = TransactionCostModel(CostConfig.nse_intraday_upstox())

    buy = model.calculate(price=price, quantity=qty, side="BUY")
    for k, v in expected_buy.items():
        assert getattr(buy, k) == pytest.approx(v)
    assert buy.total == pytest.approx(sum(expected_buy.values()))

    sell = model.calculate(price=price, quantity=qty, side="SELL")
    for k, v in expected_sell.items():
        assert getattr(sell, k) == pytest.approx(v)
    assert sell.total == pytest.approx(sum(expected_sell.values()))


def test_gst_excludes_stt_and_stamp_duty() -> None:
    cfg = CostConfig.nse_intraday_upstox()
    model = TransactionCostModel(cfg)
    sell = model.calculate(price=1000.0, quantity=500.0, side="SELL")
    expected_taxable = (
        sell.brokerage
        + sell.exchange_transaction
        + sell.sebi
        + (sell.ipft if cfg.gst_on_ipft else 0.0)
    )
    assert sell.gst == pytest.approx(round_paise(expected_taxable * 0.18))
    assert sell.stt > 0.0
    assert sell.stamp_duty == 0.0


def test_paise_round_half_up() -> None:
    assert round_paise(1.005) == 1.01
    assert round_paise(1.004) == 1.00
    assert round_paise(0.125) == 0.13


def test_partial_exit_charges_per_order_and_populates_breakdown() -> None:
    def _row(ts: str, *, close: float, high: float, low: float) -> dict:
        return {
            "timestamp": ts,
            "symbol": "ITC",
            "close": close,
            "high": high,
            "low": low,
            "volume": 10_000_000.0,
            "regime": "TREND_UP",
            "regime_probability": 0.90,
            "vwap_distance_pct": 1.0,
            "rvol_20": 1.5,
            "higher_high": True,
            "higher_low": True,
            "lower_low": False,
            "lower_high": False,
            "atr_14": 2.0,
            "support_20": close - 2.0,
            "resistance_20": close + 2.0,
        }

    result = HistoricalBacktestEngine(
        config=BacktestConfig.realistic(fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE)
    ).run(
        pd.DataFrame(
            [
                _row("2026-01-01 09:15:00+05:30", close=100.0, high=100.0, low=100.0),
                _row("2026-01-01 09:20:00+05:30", close=103.0, high=104.0, low=103.0),
                _row("2026-01-01 09:25:00+05:30", close=103.0, high=103.0, low=102.5),
            ]
        )
    )

    assert result.completed_trades == 2
    for outcome in result.outcomes:
        assert outcome.cost_breakdown is not None
        assert outcome.cost_breakdown["stt"] > 0.0
        assert outcome.cost_breakdown["stamp_duty"] > 0.0
        assert outcome.fees == pytest.approx(outcome.cost_breakdown["total"])
        assert outcome.net_pnl == pytest.approx(
            outcome.gross_pnl - outcome.fees - outcome.slippage_cost
        )

    # Entry brokerage: min(20, 0.1% * 25012.5) = 20.00 -> 10.00 per half
    # Each partial exit (qty 125 at ~103): turnover ~12868 -> 0.1% = 12.87 (< 20 cap)
    assert result.outcomes[0].cost_breakdown["brokerage"] > 20.0
    assert result.outcomes[1].cost_breakdown["brokerage"] > 20.0

    report = build_report(result).to_dict()
    assert report["cost_breakdown"]["total"] == pytest.approx(report["total_fees"])


def test_legacy_cost_config_reproduces_old_numbers() -> None:
    legacy = TransactionCostModel(CostConfig.legacy(brokerage_bps=5.0))
    res = legacy.calculate(price=100.0, quantity=250.0)
    assert res.total == pytest.approx(12.5)

    runtime = PaperTradingRuntime(
        config=PaperTradingConfig(slippage_bps=10.0, fee_bps=5.0)
    )
    assert runtime.config.fee_bps == 5.0


def test_unverified_rate_logs_loud_warning(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    base = json.loads(
        Path("config/costs/nse_intraday_equity_upstox.json").read_text(encoding="utf-8")
    )
    base["charges"]["sebi"]["verified"] = False
    bad_file = tmp_path / "unverified.json"
    bad_file.write_text(json.dumps(base), encoding="utf-8")

    with caplog.at_level(logging.WARNING):
        cfg = load_cost_config(bad_file)
        assert cfg.unverified_fields == ("sebi",)
        TransactionCostModel(cfg).calculate(price=100.0, quantity=10.0, side="BUY")

    assert any("UNVERIFIED" in rec.message and "sebi" in rec.message for rec in caplog.records)


def test_short_round_trip_applies_stt_on_entry_sell_and_stamp_on_exit_buy() -> None:
    """Verify SHORT round trip: entry is SELL (STT, no stamp), exit is BUY (stamp, no STT)."""
    model = TransactionCostModel(CostConfig.nse_intraday_upstox())

    # Entry: SHORT -> SELL 100 @ 2000 = 200,000
    entry_sell = model.calculate(price=2000.0, quantity=100.0, side="SELL")
    assert entry_sell.side == "SELL"
    assert entry_sell.stt == pytest.approx(50.00)
    assert entry_sell.stamp_duty == 0.0
    assert entry_sell.brokerage == pytest.approx(20.00)
    assert entry_sell.total == pytest.approx(81.08)

    # Exit: cover SHORT -> BUY 100 @ 1990 = 199,000
    exit_buy = model.calculate(price=1990.0, quantity=100.0, side="BUY")
    assert exit_buy.side == "BUY"
    assert exit_buy.stt == 0.0
    assert exit_buy.stamp_duty == pytest.approx(5.97)  # 199000 * 0.00003 = 5.97
    assert exit_buy.brokerage == pytest.approx(20.00)
    assert exit_buy.exchange_transaction == pytest.approx(6.11)  # 199000 * 0.000030699 = 6.1091 -> 6.11
    assert exit_buy.sebi == pytest.approx(0.20)
    assert exit_buy.ipft == pytest.approx(0.00)
    assert exit_buy.gst == pytest.approx(4.74)  # (20 + 6.11 + 0.20) * 0.18 = 4.7358 -> 4.74
    assert exit_buy.total == pytest.approx(37.02)

    # Engine SHORT round-trip test
    df = pd.DataFrame(
        [
            {
                "timestamp": "2026-01-01 10:00:00+05:30",
                "symbol": "ITC",
                "open": 2000.0,
                "high": 2002.0,
                "low": 1998.0,
                "close": 2000.0,
                "volume": 1_000_000.0,
                "regime": "TREND_DOWN",
                "regime_probability": 0.90,
                "vwap_distance_pct": -1.0,
                "rvol_20": 1.5,
                "higher_high": False,
                "higher_low": False,
                "lower_low": True,
                "lower_high": True,
                "atr_14": 20.0,
                "support_20": 1950.0,
                "resistance_20": 2050.0,
            },
            {
                "timestamp": "2026-01-01 10:05:00+05:30",
                "symbol": "ITC",
                "open": 1990.0,
                "high": 1992.0,
                "low": 1988.0,
                "close": 1990.0,
                "volume": 1_000_000.0,
                "regime": "RANGE",
                "regime_probability": 0.90,
                "vwap_distance_pct": 0.0,
                "rvol_20": 1.0,
                "higher_high": False,
                "higher_low": False,
                "lower_low": False,
                "lower_high": False,
                "atr_14": 20.0,
                "support_20": 1950.0,
                "resistance_20": 2050.0,
            },
        ]
    )
    res = HistoricalBacktestEngine(config=BacktestConfig.realistic(starting_equity=500_000.0, fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE)).run(df)
    assert len(res.outcomes) == 1
    out = res.outcomes[0]
    assert out.direction.value == "SHORT"
    assert out.cost_breakdown is not None
    assert out.cost_breakdown["stt"] > 0.0
    assert out.cost_breakdown["stamp_duty"] > 0.0
    assert out.fees == pytest.approx(out.cost_breakdown["total"])
