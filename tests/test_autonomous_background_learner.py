"""Tests for AutonomousBackgroundLearner, TaskRegistry integration, and Desktop APIs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import urllib.request

import numpy as np
import pandas as pd

from desktop.server import create_desktop_server
from jarvis.tasks.models import TaskRecord, TaskState, TaskType
from jarvis.tasks.registry import TaskRegistry
from learning.autonomous_background_learner import AutonomousBackgroundLearner
from trade_intelligence.experience_memory import ExperienceLearningMemory
from trade_intelligence.pattern_detection import RepeatedMistakeDetector


def _make_sample_market_df(rows_per_sym: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    records = []
    base_ts = pd.Timestamp("2026-09-01 09:15:00", tz="UTC")
    for sym, base_px in [("RELIANCE", 2900.0), ("TCS", 3900.0)]:
        px = base_px
        for i in range(rows_per_sym):
            drift = 0.0012 if (i % 15) < 9 else -0.0015
            px = px * (1.0 + drift + rng.normal(0.0, 0.002))
            records.append({
                "timestamp": base_ts + pd.Timedelta(minutes=5 * i),
                "symbol": sym,
                "close": round(px, 2),
                "regime": "TREND_UP" if i % 2 == 0 else "RANGE",
                "regime_probability": 0.88 if i % 3 != 0 else 0.70,
                "vwap_distance_pct": -0.60 if i % 7 == 0 else (0.90 if i % 11 == 0 else 0.15),
                "rvol_20": 1.9 if i % 5 == 0 else 1.25,
                "higher_high": bool(i % 2 == 0),
                "higher_low": bool(i % 3 != 0),
                "lower_low": False,
                "lower_high": False,
                "atr_14": round(px * 0.01, 2),
                "swing_high": round(px * 1.01, 2),
                "swing_low": round(px * 0.99, 2),
                "support_20": round(px * 0.985, 2),
                "resistance_20": round(px * 0.999, 2) if i % 6 == 0 else round(px * 1.02, 2),
            })
    return pd.DataFrame(records)


def test_autonomous_learner_full_cycle_internet_outcomes_backtest_and_selection(tmp_path: Path) -> None:
    accepted_trades = tmp_path / "accepted_trades.jsonl"
    accepted_trades.write_text(
        "\n".join([
            json.dumps({
                "trade_id": "TRD-SL-1",
                "symbol": "HDFCBANK",
                "status": "STOP_LOSS_HIT",
                "outcome": "LOSS",
                "net_pnl": -500.0,
                "r_multiple": -1.0,
                "strategy_version": "v1.2-INTRADAY",
            }),
            json.dumps({
                "trade_id": "TRD-TGT-1",
                "symbol": "TCS",
                "status": "TARGET_2_HIT",
                "outcome": "WIN",
                "net_pnl": 1200.0,
                "r_multiple": 2.4,
                "strategy_version": "v1.2-INTRADAY",
            }),
        ]) + "\n",
        encoding="utf-8",
    )

    outcome_exp = tmp_path / "outcome_experiences.jsonl"
    outcome_exp.write_text("", encoding="utf-8")

    def fake_news(symbols):
        return [
            {
                "title": "TCS wins major cloud expansion deal; profit jump expected",
                "summary": "Strong quarterly beat and order win",
                "source_id": "test-rss",
                "symbols": ["TCS"],
            },
            {
                "title": "HDFCBANK faces regulatory penalty warning",
                "summary": "Compliance notice",
                "source_id": "test-rss",
                "symbols": ["HDFCBANK"],
            },
        ]

    learner = AutonomousBackgroundLearner(
        runtime_dir=tmp_path / "runtime",
        accepted_trades_path=accepted_trades,
        outcome_experiences_path=outcome_exp,
        experience_memory=ExperienceLearningMemory(storage_path=tmp_path / "exp_mem.jsonl"),
        mistake_detector=RepeatedMistakeDetector(storage_path=tmp_path / "mistakes.json"),
        news_fetcher=fake_news,
    )

    result = learner.run_cycle(symbols=["TCS", "HDFCBANK"], market_df=_make_sample_market_df())

    assert result["status"] == "OPERATIONAL"
    assert result["live_broker_locked"] is True
    assert result["cycle_count"] == 1
    assert result["internet_learning"]["new_insights"] == 2
    assert result["internet_learning"]["symbol_bias"]["TCS"] > 0
    assert result["internet_learning"]["symbol_bias"]["HDFCBANK"] < 0
    assert result["sl_target_learning"]["total_sl_hits"] == 1
    assert result["sl_target_learning"]["total_target_hits"] == 1
    assert result["sl_target_learning"]["newly_ingested"] == 2
    assert len(result["backtest_leaderboard"]) == 6
    assert result["best_strategy"] is not None
    assert result["best_strategy"]["rank"] == 1
    assert (tmp_path / "runtime" / "status.json").exists()


def test_desktop_server_autonomous_learning_endpoints(tmp_path: Path) -> None:
    learner = AutonomousBackgroundLearner(
        runtime_dir=tmp_path / "runtime",
        accepted_trades_path=tmp_path / "none.jsonl",
        outcome_experiences_path=tmp_path / "none2.jsonl",
        experience_memory=ExperienceLearningMemory(storage_path=tmp_path / "exp.jsonl"),
        mistake_detector=RepeatedMistakeDetector(storage_path=tmp_path / "mistakes.json"),
        news_fetcher=lambda syms: [{"title": "RELIANCE rally on expansion", "symbols": ["RELIANCE"]}],
    )
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        autonomous_learner=learner,
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/autonomous-learning/run",
            data=json.dumps({"include_internet": False}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            assert resp.status == 200
            run_data = json.loads(resp.read().decode("utf-8"))
        assert run_data["status"] == "OPERATIONAL"
        assert run_data["cycle_count"] == 1

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/autonomous-learning/status", timeout=10) as resp:
            assert resp.status == 200
            status_data = json.loads(resp.read().decode("utf-8"))
        assert status_data["cycle_count"] == 1
        assert status_data["best_strategy"] is not None
    finally:
        server.shutdown()
        server.server_close()


def test_task_registry_strategy_experiment_runs_selector() -> None:
    registry = TaskRegistry()
    now = datetime.now(timezone.utc)
    task = TaskRecord(
        task_id="task_test_strat",
        task_type=TaskType.STRATEGY_EXPERIMENT,
        description="Run autonomous backtest and pick best strategy",
        state=TaskState.PENDING,
        created_at=now,
        updated_at=now,
        metadata={"candidate_model": "v1_rule_signal", "include_internet": False},
    )
    res = registry.execute_task(task)
    assert res.status == "COMPLETED"
    assert res.data["evaluated"] is True
    assert res.data["live_broker"] == "LOCKED"
    assert res.data["leaderboard_count"] == 6
