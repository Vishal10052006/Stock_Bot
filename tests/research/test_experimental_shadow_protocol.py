"""Tests for SB-PAPER-01.3.7.4.7 Multi-Bar Setup Validity Shadow Protocol."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest

from scripts.publish_live_review_snapshot import publish_snapshot
from scripts.research.publish_experimental_shadow_snapshot import (
    DEFAULT_EXPERIMENTAL_VALIDITY_MINUTES,
    EXPERIMENT_ID,
    EXPERIMENT_VERSION,
    get_experimental_metadata,
    publish_experimental_snapshot,
    validate_experimental_output_dir,
)
from trading.paper.execution_loop import (
    UnifiedPaperExecutionConfig,
    UnifiedPaperExecutionLoop,
)
from trading.paper.paper_journal import PaperJournalWriter
from trading.paper.snapshot_streamer import (
    HistoricalSnapshotStreamer,
    SnapshotStreamerConfig,
)
from v1_signal.contracts import ConfirmedSetup, V1SetupStatus, V1Signal
from v1_signal.store import SetupStore


IST = timezone(timedelta(hours=5, minutes=30))


def test_canonical_default_immutability(tmp_path: Path):
    """Calling publish_snapshot without overrides must preserve 5m validity and is_canonical=True."""
    snap_file = tmp_path / "canonical_snapshot.json"
    fake_now = datetime(2026, 10, 15, 10, 0, 0, tzinfo=timezone.utc)

    store = SetupStore(tmp_path / "setups.jsonl")

    # Generate snapshot using default canonical parameters
    result = publish_snapshot(
        snap_file,
        now_dt=fake_now,
        setup_store=store,
    )

    data = json.loads(snap_file.read_text(encoding="utf-8"))
    meta = data.get("metadata", {})

    assert meta.get("is_canonical") is True
    assert "experimental_metadata" not in meta

    # Check setup validity in views.daily_shortlist
    active = data.get("views", {}).get("daily_shortlist", {}).get("active", [])
    history = data.get("views", {}).get("daily_shortlist", {}).get("history", [])

    all_setups = active + history
    for s in all_setups:
        vu = datetime.fromisoformat(s["valid_until"])
        conf = datetime.fromisoformat(s["confirmed_at"]) if s.get("confirmed_at") else datetime.fromisoformat(s["created_at"])
        delta_sec = (vu - conf).total_seconds()
        assert delta_sec == pytest.approx(300.0, abs=1.0), f"Expected 300s validity in canonical, got {delta_sec}s"


def test_experimental_30m_validity(tmp_path: Path):
    """Calling experimental publisher must produce strictly 30m validity and is_canonical=False."""
    exp_dir = tmp_path / "experiments" / "shadow_30m"
    exp_dir.mkdir(parents=True, exist_ok=True)
    snap_file = exp_dir / "operator_snapshot.json"
    fake_now = datetime(2026, 10, 15, 10, 0, 0, tzinfo=timezone.utc)

    store = SetupStore(exp_dir / "setups.jsonl")

    result = publish_experimental_snapshot(
        output_path=snap_file,
        validity_minutes=30.0,
        now_dt=fake_now,
        setup_store=store,
    )

    data = json.loads(snap_file.read_text(encoding="utf-8"))
    meta = data.get("metadata", {})

    assert meta.get("is_canonical") is False
    exp_meta = meta.get("experimental_metadata", {})
    assert exp_meta["is_canonical"] is False
    assert exp_meta["experiment_id"] == EXPERIMENT_ID
    assert exp_meta["experiment_version"] == EXPERIMENT_VERSION
    assert exp_meta["validity_horizon_minutes"] == 30.0
    assert exp_meta["validity_horizon_seconds"] == 1800.0

    # Verify setup valid_until horizon is exactly 30 minutes (1800s)
    active = data.get("views", {}).get("daily_shortlist", {}).get("active", [])
    history = data.get("views", {}).get("daily_shortlist", {}).get("history", [])
    all_setups = active + history
    for s in all_setups:
        vu = datetime.fromisoformat(s["valid_until"])
        conf = datetime.fromisoformat(s["confirmed_at"]) if s.get("confirmed_at") else datetime.fromisoformat(s["created_at"])
        delta_sec = (vu - conf).total_seconds()
        assert delta_sec == pytest.approx(1800.0, abs=1.0), f"Expected 1800s validity in experiment, got {delta_sec}s"


def test_experimental_namespace_isolation_guard():
    """validate_experimental_output_dir must forbid canonical runtime paths."""
    # Allowed: paths under 'experiments'
    allowed_path = Path("/home/user/.stock_bot_runtime/experiments/shadow_30m/operator_snapshot.json")
    assert validate_experimental_output_dir(allowed_path) == allowed_path

    # Forbidden: canonical session archive
    forbidden_sessions = Path("/home/user/.stock_bot_runtime/sessions/V1_11_2_FULL_DAY_SHADOW_20261015/operator_snapshot.json")
    with pytest.raises(ValueError, match="Safety Violation: Experimental publisher cannot target canonical directory"):
        validate_experimental_output_dir(forbidden_sessions)

    # Forbidden: canonical decisions archive
    forbidden_decisions = Path("/home/user/.stock_bot_runtime/decisions/canonical_decisions.jsonl")
    with pytest.raises(ValueError, match="Safety Violation: Experimental publisher cannot target canonical directory"):
        validate_experimental_output_dir(forbidden_decisions)

    # Forbidden: paths lacking 'experiments' in hierarchy
    non_exp_path = Path("/tmp/somewhere_else/snapshot.json")
    with pytest.raises(ValueError, match="must reside under an 'experiments' hierarchy"):
        validate_experimental_output_dir(non_exp_path)


def test_discrete_5m_replay_evaluates_30m_setup_across_multiple_bars(tmp_path: Path):
    """Verify that a 30m validity setup survives across 6 5m bars without prematurely expiring."""
    # Build a synthetic 7-bar snapshot (35 minutes: 09:15 to 09:50)
    start_dt = datetime(2026, 10, 15, 9, 15, 0, tzinfo=IST)
    tf_delta = timedelta(minutes=5)
    num_bars = 7

    charts = {}
    charts_meta = {}
    for sym in ("ITC", "RELIANCE"):
        bars = []
        base_p = 250.0 if sym == "ITC" else 1200.0
        for i in range(num_bars):
            ts = start_dt + (i * tf_delta)
            bars.append({
                "timestamp": ts.isoformat(),
                "open": base_p + i,
                "high": base_p + i + 1.0,
                "low": base_p + i - 1.0,
                "close": base_p + i + 0.5,
                "volume": 1000.0 * (i + 1),
            })
        charts[sym] = bars
        charts_meta[sym] = {
            "freshness_state": "LIVE",
            "candle_age_seconds": 2.0,
            "is_forming": False,
            "candle_time": bars[-1]["timestamp"],
            "session_date": "2026-10-15",
            "bar_count": num_bars,
        }

    # Setup confirmed at 09:16 with 30-minute validity -> valid_until = 09:46
    # Entry price at 260.0 (above bar highs 251..257) ensures no touch, verifying multi-bar survival & expiry
    setup_30m = {
        "setup_id": "SETUP-EXP-30M-001",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 260.0,
        "stop_loss": 235.0,
        "target": 275.0,
        "risk_reward": 1.5,
        "created_at": (start_dt + timedelta(minutes=1)).isoformat(),
        "confirmed_at": (start_dt + timedelta(minutes=1)).isoformat(),
        "valid_until": (start_dt + timedelta(minutes=31)).isoformat(),  # 09:46:00
        "status": "CONFIRMED",
    }

    payload = {
        "timestamp": (start_dt + (num_bars * tf_delta)).isoformat(),
        "market": {
            "status": "LIVE_OPEN",
            "is_live": True,
            "freshness_state": "LIVE",
            "symbol": "ITC",
            "candle_age_seconds": 2.0,
            "candle_time": charts["ITC"][-1]["timestamp"],
            "session_date": "2026-10-15",
        },
        "metadata": {
            "snapshot_generation_time": (start_dt + (num_bars * tf_delta)).isoformat(),
            "exchange": "NSE",
            "is_canonical": False,
            "experimental_metadata": get_experimental_metadata(30.0),
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
            "daily_shortlist": {
                "active": [],
                "history": [setup_30m],
            },
        },
    }

    snap_file = tmp_path / "exp_source_snapshot.json"
    snap_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # Stream through HistoricalSnapshotStreamer
    streamer = HistoricalSnapshotStreamer(snap_file)
    assert streamer.total_bars == 7

    # Initialize UnifiedPaperExecutionLoop
    journal_path = tmp_path / "journal.jsonl"
    journal = PaperJournalWriter(journal_path, session_id="EXP-REPLAY-30M")

    current_clock = [start_dt]
    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            session_cutoff_time="15:15",
            session_close_time="15:30",
        ),
        journal=journal,
        clock=lambda: current_clock[0],
    )

    pending_history = []
    expired_history = []

    for idx, cycle in enumerate(streamer):
        current_clock[0] = cycle.simulated_clock
        res = loop.process_snapshot(cycle.snapshot_payload)
        pending_count = len(loop.pending_setups)
        expired_count = len(loop.controller._expired_setup_ids)
        pending_history.append(pending_count)
        expired_history.append(expired_count)

    # Progression analysis:
    # Cycle 0 (09:20:02): Setup admitted into tracker (pending_count = 1, expired = 0)
    assert pending_history[0] == 1
    assert expired_history[0] == 0

    # Cycle 1 (09:25:02): Setup remains pending (SURVIVES under 30m validity! unlike canonical 5m)
    assert pending_history[1] == 1
    assert expired_history[1] == 0

    # Cycle 2 (09:30:02): Still pending (survives bar 2)
    assert pending_history[2] == 1
    assert expired_history[2] == 0

    # Cycle 3 (09:35:02): Still pending (survives bar 3)
    assert pending_history[3] == 1
    assert expired_history[3] == 0

    # Cycle 4 (09:40:02): Still pending (survives bar 4)
    assert pending_history[4] == 1
    assert expired_history[4] == 0

    # Cycle 5 (09:45:02): Still pending (survives bar 5: 09:45:02 <= 09:46:00 valid_until)
    assert pending_history[5] == 1
    assert expired_history[5] == 0

    # Cycle 6 (09:50:02): 09:50:02 > 09:46:00 valid_until -> Cleanly EXPIRES at 30-minute boundary!
    assert pending_history[6] == 0
    assert expired_history[6] == 1


def test_discrete_5m_replay_30m_setup_produces_fill_and_target_exit(tmp_path: Path):
    """Verify that a 30m validity setup fills on an eligible multi-bar touch and exits at target."""
    start_dt = datetime(2026, 10, 15, 9, 15, 0, tzinfo=IST)
    tf_delta = timedelta(minutes=5)
    num_bars = 5

    charts = {}
    charts_meta = {}
    for sym in ("ITC", "RELIANCE"):
        bars = []
        base_p = 250.0 if sym == "ITC" else 1200.0
        for i in range(num_bars):
            ts = start_dt + (i * tf_delta)
            bars.append({
                "timestamp": ts.isoformat(),
                "open": base_p + i,
                "high": base_p + i + 1.0,
                "low": base_p + i - 1.0,
                "close": base_p + i + 0.5,
                "volume": 1000.0 * (i + 1),
            })
        charts[sym] = bars
        charts_meta[sym] = {
            "freshness_state": "LIVE",
            "candle_age_seconds": 2.0,
            "is_forming": False,
            "candle_time": bars[-1]["timestamp"],
            "session_date": "2026-10-15",
            "bar_count": num_bars,
        }

    # Setup with 30m validity, entry 240.0, target 255.0
    setup_fillable = {
        "setup_id": "SETUP-EXP-FILL-001",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 240.0,
        "stop_loss": 235.0,
        "target": 255.0,
        "risk_reward": 1.5,
        "created_at": (start_dt + timedelta(minutes=1)).isoformat(),
        "confirmed_at": (start_dt + timedelta(minutes=1)).isoformat(),
        "valid_until": (start_dt + timedelta(minutes=31)).isoformat(),
        "status": "CONFIRMED",
    }

    payload = {
        "timestamp": (start_dt + (num_bars * tf_delta)).isoformat(),
        "market": {
            "status": "LIVE_OPEN",
            "is_live": True,
            "freshness_state": "LIVE",
            "symbol": "ITC",
            "candle_age_seconds": 2.0,
            "candle_time": charts["ITC"][-1]["timestamp"],
            "session_date": "2026-10-15",
        },
        "metadata": {
            "snapshot_generation_time": (start_dt + (num_bars * tf_delta)).isoformat(),
            "exchange": "NSE",
            "is_canonical": False,
            "experimental_metadata": get_experimental_metadata(30.0),
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
            "daily_shortlist": {
                "active": [],
                "history": [setup_fillable],
            },
        },
    }

    snap_file = tmp_path / "exp_fill_snapshot.json"
    snap_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    streamer = HistoricalSnapshotStreamer(snap_file)
    journal_path = tmp_path / "fill_journal.jsonl"
    journal = PaperJournalWriter(journal_path, session_id="EXP-REPLAY-FILL")

    current_clock = [start_dt]
    loop = UnifiedPaperExecutionLoop(
        UnifiedPaperExecutionConfig(
            initial_equity=100_000.0,
            session_cutoff_time="15:15",
            session_close_time="15:30",
        ),
        journal=journal,
        clock=lambda: current_clock[0],
    )

    filled_orders_count = 0
    exited_trades_count = 0

    for idx, cycle in enumerate(streamer):
        current_clock[0] = cycle.simulated_clock
        res = loop.process_snapshot(cycle.snapshot_payload)
        filled_orders_count += len(res.filled_orders)
        exited_trades_count += len(res.exited_trades)

    # Assertions: 1 order filled on bar 2, 1 trade exited at target on bar 4
    assert filled_orders_count == 1
    assert exited_trades_count == 1
    assert len(loop.completed_outcomes) == 1
    outcome = loop.completed_outcomes[0]
    exit_reason_str = outcome.exit_reason.value if hasattr(outcome.exit_reason, "value") else str(outcome.exit_reason)
    assert exit_reason_str == "TARGET"
    assert outcome.net_pnl > 0.0

