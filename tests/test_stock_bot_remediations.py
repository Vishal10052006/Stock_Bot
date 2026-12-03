"""Tests for all 6 Stock_Bot remediations:
1. Dynamic dataset discovery & rolling ingestion
2. Intrabar OHLC High/Low SL/Target & gap slippage simulation
3. Upgraded internet learning -> symbol risk adjustments (>6 symbols)
4. Upstox REST backfill for incomplete WebSocket sessions
5. Volatility-aware graded downside risk allocation gate
6. Runtime log rotation & gzip archival
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import time

import pandas as pd

from learning.autonomous_background_learner import AutonomousBackgroundLearner, StrategySpec
from learning.runtime_maintenance import rotate_runtime_logs
from trade_intelligence.experience_memory import ExperienceLearningMemory
from trade_intelligence.pattern_detection import RepeatedMistakeDetector
from trading.paper.session_backfill import backfill_missing_session_bars, heal_incomplete_sessions
from trading.risk.graded_downside_gate import (
    evaluate_graded_downside_allocation,
    fit_probability_calibrator,
)


def test_dynamic_dataset_ingestion_and_intrabar_gap_sl(tmp_path: Path) -> None:
    live_dir = tmp_path / "live_datasets"
    learner = AutonomousBackgroundLearner(
        runtime_dir=tmp_path / "runtime",
        accepted_trades_path=tmp_path / "accepted.jsonl",
        outcome_experiences_path=tmp_path / "exp.jsonl",
        dataset_path=tmp_path / "nonexistent_base.parquet",
        live_datasets_dir=live_dir,
        experience_memory=ExperienceLearningMemory(storage_path=tmp_path / "mem.jsonl"),
        mistake_detector=RepeatedMistakeDetector(storage_path=tmp_path / "mistakes.json"),
        news_fetcher=lambda syms: [],
        strategy_suite=[
            StrategySpec(
                strategy_id="test_trend",
                name="Test Trend",
                setup_family="TREND_PULLBACK_CONTINUATION",
                description="Test intrabar SL",
                stop_loss_pct=0.01,
                target_pct=0.02,
                max_hold_bars=5,
            )
        ],
    )

    # Bar 0 triggers entry (TREND_UP, prob >= 0.60, higher_high & higher_low).
    # Bar 1 has close above SL, but intrabar low breaches -1.5% -> must trigger SL!
    # Bar 2 triggers another entry, Bar 3 gaps down -3% at open -> un-clamped gap loss!
    ts = pd.date_range("2026-12-01 09:15:00", periods=6, freq="5min", tz="Asia/Kolkata")
    df = pd.DataFrame({
        "timestamp": ts,
        "symbol": ["INFY"] * 6,
        "open": [100.0, 100.0, 100.0, 97.0, 100.0, 100.0],
        "high": [100.5, 102.5, 100.5, 97.5, 100.5, 100.5],
        "low": [99.8, 98.5, 99.8, 96.8, 99.8, 99.8],
        "close": [100.0, 101.0, 100.0, 97.2, 100.0, 100.0],
        "regime": ["TREND_UP"] * 6,
        "regime_probability": [0.85] * 6,
        "higher_high": [True, False, True, False, False, False],
        "higher_low": [True, False, True, False, False, False],
    })

    saved_path = learner.ingest_market_data(df)
    assert saved_path.exists()

    result = learner.run_cycle(symbols=["INFY"], include_internet=False)
    assert result["dataset_info"]["rows"] == 6
    assert str(saved_path) in result["dataset_info"]["sources"]

    lb = result["backtest_leaderboard"]
    assert len(lb) == 1
    assert lb[0]["simulation_mode"] == "INTRABAR_OHLC"
    assert lb[0]["total_trades"] == 2
    assert lb[0]["sl_hit_rate_pct"] == 100.0
    # Gap down of -3% + -1% SL means net return is worse than two -1% clamped SLs
    assert lb[0]["net_return_pct"] < -0.35


def test_internet_learning_scales_beyond_6_symbols_and_creates_risk_adjustments(tmp_path: Path) -> None:
    symbols = [f"SYM{i}" for i in range(10)]

    def fake_news(syms):
        assert len(syms) == 10
        return [
            {"title": "SYM0 faces SEBI notice, fraud probe and slump", "symbols": ["SYM0"]},
            {"title": "SYM8 wins record order win and profit jump", "symbols": ["SYM8"]},
        ]

    learner = AutonomousBackgroundLearner(
        runtime_dir=tmp_path / "runtime",
        accepted_trades_path=tmp_path / "a.jsonl",
        outcome_experiences_path=tmp_path / "o.jsonl",
        experience_memory=ExperienceLearningMemory(storage_path=tmp_path / "m.jsonl"),
        mistake_detector=RepeatedMistakeDetector(storage_path=tmp_path / "k.json"),
        news_fetcher=fake_news,
        max_internet_symbols=20,
    )
    res = learner.run_cycle(symbols=symbols, market_df=pd.DataFrame())
    assert res["internet_learning"]["symbols_scanned"] == 10

    adj_sym0 = learner.get_symbol_risk_adjustment("SYM0")
    assert adj_sym0["veto_new_longs"] is True
    assert adj_sym0["position_size_multiplier"] == 0.0

    adj_sym8 = learner.get_symbol_risk_adjustment("SYM8")
    assert adj_sym8["veto_new_longs"] is False
    assert adj_sym8["position_size_multiplier"] > 1.0


def test_session_rest_backfill_heals_missing_bars_without_overwriting() -> None:
    class _StubProvider:
        def fetch_intraday_candles(self, instrument_key: str, *, unit: str = "minutes", interval: int = 1) -> pd.DataFrame:
            ts = pd.date_range("2026-12-03 09:15:00", periods=5, freq="1min", tz="Asia/Kolkata")
            return pd.DataFrame({
                "timestamp": ts,
                "open": [100.0] * 5,
                "high": [101.0] * 5,
                "low": [99.0] * 5,
                "close": [100.5] * 5,
                "volume": [1000] * 5,
            })

        def fetch_historical_candles(self, *args, **kwargs) -> pd.DataFrame:
            return pd.DataFrame()

    # Existing WebSocket session only captured 2 bars with custom close=999.0 on bar 0
    ws_ts = pd.date_range("2026-12-03 09:15:00", periods=2, freq="1min", tz="Asia/Kolkata")
    existing = pd.DataFrame({
        "timestamp": ws_ts,
        "symbol": ["RELIANCE", "RELIANCE"],
        "open": [999.0, 100.0],
        "high": [999.0, 101.0],
        "low": [999.0, 99.0],
        "close": [999.0, 100.5],
        "volume": [500, 1000],
    })

    merged, summary = backfill_missing_session_bars(
        existing,
        symbol="RELIANCE",
        instrument_key="NSE_EQ|INE002A01018",
        session_date="2026-12-03",
        provider=_StubProvider(),
        expected_bars=5,
        use_intraday=True,
    )
    assert summary.existing_bars == 2
    assert summary.backfilled_bars == 3
    assert summary.total_bars == 5
    assert summary.completeness_pct == 100.0
    assert summary.status == "HEALED_COMPLETE"
    # Existing WS bar must not be overwritten
    assert merged.iloc[0]["close"] == 999.0
    assert merged.iloc[0]["provenance"] == "WEBSOCKET_LIVE"
    assert merged.iloc[2]["provenance"] == "REST_BACKFILLED"


def test_graded_downside_gate_volatility_and_news_integration() -> None:
    # Mildly elevated downside prob in calm market -> partial allocation, not 100% cash
    calm = evaluate_graded_downside_allocation(
        symbol="INFY",
        downside_prob=0.52,
        realized_atr_pct=0.010,
        baseline_atr_pct=0.015,
    )
    assert calm.allocation_multiplier > 0.0
    assert calm.action in {"CAUTIOUS_PARTIAL", "REDUCED_DEFENSIVE"}

    # Severe news catalyst forces veto
    vetoed = evaluate_graded_downside_allocation(
        symbol="INFY",
        downside_prob=0.35,
        internet_risk_adjustment={"veto_new_longs": True, "position_size_multiplier": 0.0},
    )
    assert vetoed.allocation_multiplier == 0.0
    assert vetoed.action == "VETO_NEWS_CATALYST"


def test_runtime_log_rotation_compresses_and_prunes(tmp_path: Path) -> None:
    rt = tmp_path / ".stock_bot_runtime"
    decisions = rt / "decisions"
    decisions.mkdir(parents=True)
    big_log = decisions / "canonical_decisions.jsonl"
    big_log.write_bytes(b'{"a": 1}\n' * 200_000)  # ~1.8 MB

    # Create 2 pre-existing archives to test keep_archives=2 pruning
    for idx in range(2):
        old_gz = decisions / f"canonical_decisions.2026010{idx}T000000Z.jsonl.gz"
        old_gz.write_bytes(b"old")
        time.sleep(0.01)

    report = rotate_runtime_logs(rt, max_file_mb=1.0, keep_archives=2, dry_run=False)
    assert str(big_log) in report.rotated_files
    assert big_log.stat().st_size == 0
    gz_files = list(decisions.glob("canonical_decisions.*.jsonl.gz"))
    assert len(gz_files) == 2
    assert len(report.pruned_archives) == 1


def test_walk_forward_oos_scoring_and_platt_calibrator(tmp_path: Path) -> None:
    # 1. Rolling walk-forward OOS scoring on >= 60 bars
    ts = pd.date_range("2026-11-01 09:15:00", periods=80, freq="5min", tz="Asia/Kolkata")
    closes = [100.0 + (i * 0.25 if i % 4 != 0 else -0.1) for i in range(80)]
    df = pd.DataFrame({
        "timestamp": ts,
        "symbol": ["TCS"] * 80,
        "open": [c - 0.1 for c in closes],
        "high": [c + 0.6 for c in closes],
        "low": [c - 0.3 for c in closes],
        "close": closes,
        "regime": ["TREND_UP"] * 80,
        "regime_probability": [0.85] * 80,
        "higher_high": [i % 3 == 0 for i in range(80)],
        "higher_low": [True] * 80,
    })

    learner = AutonomousBackgroundLearner(
        runtime_dir=tmp_path / "rt" / "autonomous_learning",
        accepted_trades_path=tmp_path / "a.jsonl",
        outcome_experiences_path=tmp_path / "o.jsonl",
        experience_memory=ExperienceLearningMemory(storage_path=tmp_path / "m.jsonl"),
        mistake_detector=RepeatedMistakeDetector(storage_path=tmp_path / "k.json"),
        news_fetcher=lambda syms: [],
        rotate_every_n_cycles=1,
    )
    res = learner.run_cycle(symbols=["TCS"], market_df=df, include_internet=False)
    assert res["maintenance"] is not None
    assert any(item["oos_folds"] > 0 for item in res["backtest_leaderboard"])

    # 2. Platt calibrator fitting
    calibrator = fit_probability_calibrator(
        probs=[0.2, 0.3, 0.4, 0.6, 0.7, 0.8, 0.9],
        outcomes=[0, 0, 0, 1, 1, 1, 1],
    )
    assert calibrator.transform(0.85) > calibrator.transform(0.25)

    # 3. Auto-loaded internet risk adjustment from symbol_risk_adjustments.json
    risk_file = tmp_path / "symbol_risk_adjustments.json"
    risk_file.write_text(
        '{"adjustments": {"TCS": {"veto_new_longs": false, "position_size_multiplier": 0.5, "sl_tightening_factor": 0.75}}}',
        encoding="utf-8",
    )
    decision = evaluate_graded_downside_allocation(
        symbol="TCS",
        downside_prob=0.20,
        calibrator=calibrator,
        symbol_risk_path=risk_file,
    )
    assert decision.allocation_multiplier == 0.5
    assert decision.sl_tightening_factor == 0.75
