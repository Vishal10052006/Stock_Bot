"""Tests for server learner env guard, NodeReceipt writer, 900s self_learning, and non-trading-day IDLE."""

from __future__ import annotations

from datetime import datetime, timedelta
import os
from pathlib import Path
import socket
from zoneinfo import ZoneInfo

import pytest

from desktop.workflow_read_model import build_daily_workflow_state
from learning.autonomous_background_learner import AutonomousBackgroundLearner
from monitoring.receipts import ReceiptReader, ReceiptStore, ReceiptWriter


IST = ZoneInfo("Asia/Kolkata")


def test_task1_server_learner_env_guard_source() -> None:
    src = Path("desktop/server.py").read_text(encoding="utf-8")
    assert 'os.environ.get("STOCK_BOT_SERVER_LEARNER", "0")' in src
    assert "DISABLED; manual /api/autonomous-learning/run remains available" in src
    assert "STOCK_BOT_SERVER_LEARNER=1: starting in-process AutonomousBackgroundLearner loop" in src


def test_task2_receipt_includes_writer_and_inspector_exposes_it(tmp_path: Path) -> None:
    store = ReceiptStore(runtime_dir=tmp_path)
    writer = ReceiptWriter(store)
    rec = writer.start("self_learning", "RUN-W1", trigger="test", expected_every=900.0)
    assert rec.writer["pid"] == os.getpid()
    assert rec.writer["hostname"] == socket.gethostname()
    assert rec.writer["process_name"]

    wf = build_daily_workflow_state(
        runtime_root=tmp_path,
        paper_dir=tmp_path / "paper",
        snapshot_path=tmp_path / "snap.json",
        now=datetime(2026, 12, 18, 18, 0, tzinfo=IST),
    )
    sl_node = next(n for n in wf["nodes"] if n["id"] == "self_learning")
    assert sl_node["receipt"]["writer"]["pid"] == os.getpid()
    assert sl_node["receipt"]["writer"]["hostname"] == socket.gethostname()

    html = Path("desktop/index.html").read_text(encoding="utf-8")
    assert "rec.writer" in html


def test_task3_self_learning_expected_every_is_900s(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STOCK_BOT_RUNTIME_DIR", str(tmp_path))
    learner = AutonomousBackgroundLearner(runtime_dir=tmp_path / "autonomous")
    # Minimal fast cycle without internet or heavy dataset
    monkeypatch.setattr(learner, "_learn_from_internet", lambda syms: {"status": "SKIPPED", "fetched_count": 0, "new_insights": 0})
    monkeypatch.setattr(learner, "_learn_from_trade_outcomes", lambda: {"status": "OK"})
    monkeypatch.setattr(learner, "_resolve_market_dataframe", lambda market_df=None: (None, {"rows": 0}))
    monkeypatch.setattr(learner, "_run_multi_strategy_backtests", lambda market_df=None: [])
    monkeypatch.setattr(
        learner,
        "_select_best_strategies",
        lambda **kw: {"leaderboard": [], "best_strategy": None, "regime_winners": {}, "recommendations": []},
    )
    monkeypatch.setattr(learner, "_evaluate_20y_benchmark", lambda: None)
    learner.run_cycle(symbols=["RELIANCE"], include_internet=False)

    eff = ReceiptReader(ReceiptStore(runtime_dir=tmp_path)).effective_status("self_learning")
    assert eff.expected_every == 900.0


def test_task4_non_trading_day_shows_grey_idle_not_stale_and_never_green(tmp_path: Path) -> None:
    store = ReceiptStore(runtime_dir=tmp_path)
    writer = ReceiptWriter(store)

    # Friday SUCCEEDED receipt with expected_every=300s (would be STALE on Sunday if trading-day-only not checked)
    writer.finish("data_collecting", "RUN-FRI", state="SUCCEEDED", expected_every=300.0)
    writer.finish("feature_building", "RUN-FRI", state="SUCCEEDED", expected_every=900.0)

    # Sunday 2026-12-20 (non-trading day per NSETradingCalendar)
    sunday_ist = datetime(2026, 12, 20, 12, 0, tzinfo=IST)
    wf = build_daily_workflow_state(
        runtime_root=tmp_path,
        paper_dir=tmp_path / "paper",
        snapshot_path=tmp_path / "snap.json",
        now=sunday_ist,
    )
    for nid in ("data_collecting", "feature_building", "prediction_inference"):
        node = next(n for n in wf["nodes"] if n["id"] == nid)
        assert node["effective_state"] == "IDLE"
        assert node["badge_tone"] == "grey"
        assert node["is_active"] is False
        assert "non-trading day" in (node["receipt"]["reason"] or "").lower()
