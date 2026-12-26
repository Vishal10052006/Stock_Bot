"""Phase 1 tests for D4 unified cost engine, slippage model, break-even, and reconciliation."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pandas as pd
import pytest

from backtesting.costs import (
    CostConfig,
    TransactionCostModel,
    breakeven_gross_bps,
    round_trip_cost_bps,
    round_trip_cost_breakdown,
)
from backtesting.engine import BacktestConfig, FillTimingMode, HistoricalBacktestEngine
from backtesting.reports import build_report
from backtesting.slippage import (
    build_slippage_table_from_depth,
    expected_slippage_bps,
    walk_order_book_5l,
)
from core.costs import (
    BrokerPreset,
    CostModel2026,
    StatutorySchedule2026,
    load_cost_schedule_payload,
)
from scripts.reconcile_costs import reconcile_costs_csv

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEDULE_PATH = REPO_ROOT / "config" / "costs" / "nse_intraday_equity_upstox.json"


def test_single_source_of_truth_parity_and_no_hardcoded_rates(tmp_path: Path) -> None:
    """Both core.costs and backtesting.costs must derive rates strictly from one JSON file."""
    payload = load_cost_schedule_payload()
    stat = StatutorySchedule2026()
    cfg = CostConfig.for_profile("navia_intraday_equity", rounding_mode="no_rounding")

    assert stat.stt_sell_rate == pytest.approx(cfg.stt_rate_sell)
    assert stat.exchange_txn_rate == pytest.approx(cfg.exchange_txn_rate)
    assert stat.ipft_rate == pytest.approx(cfg.ipft_rate)
    assert stat.sebi_fee_rate == pytest.approx(cfg.sebi_rate)
    assert stat.stamp_duty_buy_rate == pytest.approx(cfg.stamp_duty_rate_buy)
    assert stat.gst_rate == pytest.approx(cfg.gst_rate)
    assert stat.gst_on_ipft is cfg.gst_on_ipft is True

    # Mutate an isolated schedule copy and verify both models move identically
    alt = json.loads(SCHEDULE_PATH.read_text(encoding="utf-8"))
    alt["charges"]["stt"]["value"] = 0.00050
    alt_path = tmp_path / "alt_costs.json"
    alt_path.write_text(json.dumps(alt), encoding="utf-8")

    m_core = CostModel2026(BrokerPreset.NAVIA_INTRADAY_EQUITY, schedule_path=alt_path)
    bps_alt = round_trip_cost_bps(100_000.0, "BUY", "navia_intraday_equity", schedule_path=alt_path)
    assert m_core.explicit_round_trip_bps(notional_inr=100_000.0) == pytest.approx(bps_alt, rel=1e-9)

    # AST scan: ensure statutory literals (0.00025, 0.0000297, 0.000030699, etc.) are not duplicated in code
    forbidden_literals = {0.00025, 0.0000297, 0.0000307, 0.000030699, 0.000000001, 0.00003, 0.000001, 0.18}
    for rel_path in ("core/costs.py", "backtesting/costs.py"):
        tree = ast.parse((REPO_ROOT / rel_path).read_text(encoding="utf-8"))
        found = {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, float) and node.value in forbidden_literals
        }
        assert found == set(), f"Hardcoded statutory literal(s) {found} found in {rel_path}"

    # Upstox intraday comparison profile uses official 0.10% / ₹20 equity intraday brokerage; IPFT is verified
    upstox_cmp = CostConfig.for_profile("upstox_intraday_equity")
    assert upstox_cmp.brokerage_rate == pytest.approx(0.001, abs=1e-12)
    assert "profile.upstox_intraday_equity" not in upstox_cmp.unverified_fields
    assert "ipft" not in payload["charges"] or payload["charges"]["ipft"]["verified"] is True


@pytest.mark.parametrize("notional", [10_000.0, 25_000.0, 100_000.0, 250_000.0, 500_000.0])
@pytest.mark.parametrize("side_first", ["BUY", "SELL"])
def test_navia_round_trip_about_3_55_bps_regression(notional: float, side_first: str) -> None:
    bps = round_trip_cost_bps(notional, side_first=side_first, profile="navia_intraday_equity")
    assert bps == pytest.approx(3.55, abs=0.05)

    summary = round_trip_cost_breakdown(notional, side_first=side_first, profile="navia_intraday_equity")
    assert summary.brokerage_bps == pytest.approx(0.0)
    assert summary.entry_leg.brokerage == 0.0
    assert summary.exit_leg.brokerage == 0.0
    assert summary.gst_on_ipft is True

    # Flag toggling gst_on_ipft changes GST strictly by 18% of 2-leg IPFT
    summary_no_ipft_gst = round_trip_cost_breakdown(
        notional,
        side_first=side_first,
        profile="navia_intraday_equity",
        gst_on_ipft=False,
    )
    expected_delta = 0.18 * (summary.entry_leg.ipft + summary.exit_leg.ipft)
    assert (summary.total_inr - summary_no_ipft_gst.total_inr) == pytest.approx(expected_delta, abs=1e-9)


def test_breakeven_gross_bps_and_backtest_report_printing(capsys: pytest.CaptureFixture[str]) -> None:
    rt = round_trip_cost_bps(100_000.0, "BUY", "navia_intraday_equity")
    be = breakeven_gross_bps("navia_intraday_equity", slippage_bps_per_leg=4.0)
    assert be == pytest.approx(rt + 8.0, rel=1e-9)

    df = pd.DataFrame(
        [
            {
                "timestamp": "2026-03-10 09:15:00+05:30",
                "symbol": "ITC",
                "close": 400.0,
                "high": 401.0,
                "low": 399.0,
                "volume": 1_000_000.0,
                "regime": "TREND_UP",
                "regime_probability": 0.9,
                "vwap_distance_pct": 1.0,
                "rvol_20": 1.5,
                "higher_high": True,
                "higher_low": True,
                "lower_low": False,
                "lower_high": False,
                "atr_14": 4.0,
                "support_20": 395.0,
                "resistance_20": 405.0,
            },
            {
                "timestamp": "2026-03-10 09:20:00+05:30",
                "symbol": "ITC",
                "close": 405.0,
                "high": 406.0,
                "low": 404.0,
                "volume": 1_000_000.0,
                "regime": "RANGE",
                "regime_probability": 0.9,
                "vwap_distance_pct": 0.0,
                "rvol_20": 1.0,
                "higher_high": False,
                "higher_low": False,
                "lower_low": False,
                "lower_high": False,
                "atr_14": 4.0,
                "support_20": 395.0,
                "resistance_20": 405.0,
            },
        ]
    )
    res = HistoricalBacktestEngine(
        config=BacktestConfig.realistic(fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE)
    ).run(df)
    report = build_report(res)
    out = capsys.readouterr().out
    assert "breakeven_gross_bps=" in out
    assert "breakeven_gross_bps" in report.to_dict()["cost_summary"]


def test_depth_walk_and_empirical_vs_fallback_slippage(tmp_path: Path) -> None:
    bids = [(99.95, 200.0), (99.90, 300.0), (99.85, 400.0), (99.80, 500.0), (99.75, 600.0)]
    asks = [(100.05, 100.0), (100.10, 200.0), (100.20, 300.0), (100.30, 400.0), (100.40, 500.0)]

    small_buy = walk_order_book_5l(bids, asks, notional=5_000.0, side="BUY")
    assert small_buy.exceeds_depth is False
    assert small_buy.slippage_bps == pytest.approx(5.0, abs=1e-6)  # half spread on 99.95 / 100.05

    huge_buy = walk_order_book_5l(bids, asks, notional=500_000.0, side="BUY")
    assert huge_buy.exceeds_depth is True
    assert huge_buy.slippage_bps > 40.0  # punitive extrapolation beyond level 5

    # Fallback mode when < 5 recorded sessions
    fb = expected_slippage_bps(
        "RELIANCE",
        "12:00-12:30",
        100_000.0,
        "BUY",
        depth_table_path=tmp_path / "missing.parquet",
        tier="high",
    )
    assert fb.source == "CONSERVATIVE_FALLBACK_LIQUIDITY_TIER"
    assert fb.latency_penalty_bps == 0.0
    assert "UNSET" in (fb.warning or "")
    assert float(fb) == pytest.approx(4.0)

    # Build 5 sessions of depth rows and verify empirical table activates
    rows = []
    for day_idx in range(1, 6):
        ts_ns = int(pd.Timestamp(f"2026-03-{10 + day_idx:02d} 12:05:00+05:30").value)
        for lvl, (bp, bq) in enumerate(bids, start=1):
            rows.append(
                {"symbol": "RELIANCE", "level": lvl, "side": "BID", "price": bp, "qty": bq, "recv_ts_wall_ns": ts_ns, "seq": day_idx, "is_snapshot": False}
            )
        for lvl, (ap, aq) in enumerate(asks, start=1):
            rows.append(
                {"symbol": "RELIANCE", "level": lvl, "side": "ASK", "price": ap, "qty": aq, "recv_ts_wall_ns": ts_ns, "seq": day_idx, "is_snapshot": False}
            )
    parquet_p = tmp_path / "slippage_depth.parquet"
    build_slippage_table_from_depth(pd.DataFrame(rows), output_path=parquet_p)

    emp = expected_slippage_bps("RELIANCE", "12:00-12:30", 100_000.0, "BUY", depth_table_path=parquet_p)
    assert emp.source == "RECORDED_DEPTH"
    assert emp.session_count == 5
    assert emp.p90_slippage_bps >= float(emp)


def test_reconcile_costs_fixture_passes_and_catches_1_paisa_diff(tmp_path: Path) -> None:
    fixture = REPO_ROOT / "tests" / "fixtures" / "phase1" / "contract_notes_sample.csv"
    rep = reconcile_costs_csv(fixture)
    assert rep.passed is True
    assert rep.trade_count == 4
    assert rep.max_abs_diff_inr == pytest.approx(0.0)

    # Introduce 1-paisa mismatch on STT and ensure reconcile flags it
    bad_df = pd.read_csv(fixture)
    bad_df.loc[1, "actual_stt"] = float(bad_df.loc[1, "actual_stt"]) + 0.01
    bad_csv = tmp_path / "bad_notes.csv"
    bad_df.to_csv(bad_csv, index=False)

    bad_rep = reconcile_costs_csv(bad_csv)
    assert bad_rep.passed is False
    assert bad_rep.max_abs_diff_inr == pytest.approx(0.01)
    assert any(m["component"] == "stt" for m in bad_rep.flagged_mismatches)


def test_march_2026_multi_notional_presets_stt_rounding_and_slippage_bridge() -> None:
    from core.costs import (
        BrokerPreset,
        CostModel2026,
        LiquidityTier,
        estimate_all_in_round_trip_with_slippage,
    )

    expected_statutory = {
        BrokerPreset.NAVIA_ZERO: {
            25_000.0: (8.8703, 3.54812),
            50_000.0: (17.7406, 3.54812),
            100_000.0: (35.4812, 3.54812),
            200_000.0: (70.9624, 3.54812),
        },
        BrokerPreset.ZERODHA_DISCOUNT: {
            25_000.0: (26.5703, 10.62812),
            50_000.0: (53.1406, 10.62812),
            100_000.0: (82.6812, 8.26812),
            200_000.0: (118.1624, 5.90812),
        },
        BrokerPreset.UPSTOX_STANDARD: {
            25_000.0: (56.0703, 22.42812),
            50_000.0: (64.9406, 12.98812),
            100_000.0: (82.6812, 8.26812),
            200_000.0: (118.1624, 5.90812),
        },
    }

    for preset, notionals in expected_statutory.items():
        model = CostModel2026(preset, LiquidityTier.NIFTY50)
        for notional, (exp_inr, exp_bps) in notionals.items():
            rt = model.round_trip_cost(
                entry_price=notional,
                exit_price=notional,
                quantity=1.0,
                round_to_paise=False,
            )
            assert rt.explicit_inr == pytest.approx(exp_inr, abs=1e-6)
            assert rt.explicit_bps == pytest.approx(exp_bps, abs=1e-6)

            est = estimate_all_in_round_trip_with_slippage(
                notional_inr=notional,
                preset=preset,
                slippage_tier="high",
            )
            assert est["slippage_source"] == "CONSERVATIVE_FALLBACK_LIQUIDITY_TIER"
            assert est["gst_on_ipft"] is True
            assert est["explicit_inr"] == pytest.approx(exp_inr, abs=1e-6)
            assert est["all_in_bps"] == pytest.approx(est["breakeven_gross_bps"], abs=1e-9)

    # Contract-note STT rupee rounding mode check at Rs 25,000 (25k * 0.00025 = 6.25 -> Rs 6.00)
    navia = CostModel2026(BrokerPreset.NAVIA_ZERO, LiquidityTier.NIFTY50)
    rt_stt = navia.round_trip_cost(
        entry_price=25_000.0,
        exit_price=25_000.0,
        quantity=1.0,
        round_to_paise=True,
        round_stt_to_rupee=True,
    )
    assert rt_stt.exit_leg.stt_inr == pytest.approx(6.00)
    assert rt_stt.explicit_inr == pytest.approx(8.63)
