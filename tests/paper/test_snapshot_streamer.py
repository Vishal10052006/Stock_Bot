"""Unit and edge-case tests for Deterministic Historical Snapshot Streamer (SB-PAPER-01.3.7.2)."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import pytest

from trading.paper.snapshot_streamer import (
    DuplicateBarPolicy,
    HistoricalSnapshotStreamer,
    SetupReplayMode,
    SnapshotStreamerConfig,
    SnapshotStreamerError,
    SnapshotTemporalError,
    SnapshotValidationError,
    StreamedSnapshot,
)
from trading.paper.snapshot_adapter import SnapshotAdapter, SnapshotAdapterConfig
from trading.paper.candle_ingestion import (
    CandleBootstrapPolicy,
    CandleIngestionConfig,
    MultiSymbolCandleIngestionEngine,
)


IST = timezone(timedelta(hours=5, minutes=30))


def _make_sample_snapshot(
    *,
    num_bars: int = 5,
    start_time: str = "2026-10-15T09:15:00+05:30",
    symbols: tuple[str, ...] = ("ITC", "RELIANCE"),
    include_setups: bool = True,
) -> dict:
    """Create a synthetic snapshot with deterministic bars and setups."""
    start_dt = datetime.fromisoformat(start_time)
    tf_delta = timedelta(minutes=5)

    charts = {}
    charts_meta = {}

    for sym in symbols:
        bar_list = []
        base_price = 250.0 if sym == "ITC" else 1200.0
        for i in range(num_bars):
            bar_ts = start_dt + (i * tf_delta)
            bar_list.append({
                "timestamp": bar_ts.isoformat(),
                "open": base_price + i,
                "high": base_price + i + 1.0,
                "low": base_price + i - 0.5,
                "close": base_price + i + 0.5,
                "volume": 1000.0 * (i + 1),
            })
        charts[sym] = bar_list
        last_ts = bar_list[-1]["timestamp"]
        charts_meta[sym] = {
            "freshness_state": "LIVE",
            "candle_age_seconds": 2.0,
            "is_forming": False,
            "candle_time": last_ts,
            "session_date": "2026-10-15",
            "bar_count": num_bars,
        }

    daily_shortlist = {"active": [], "history": []}
    if include_setups:
        # Setup 1: Active during bar 1 (09:20 - 09:25 IST)
        t_create = start_dt + timedelta(minutes=6)  # 09:21 IST
        t_expiry = start_dt + timedelta(minutes=11)  # 09:26 IST
        setup1 = {
            "setup_id": "SETUP-ITC-001",
            "symbol": "ITC",
            "direction": "BUY",
            "entry_price": 252.0,
            "stop_loss": 250.0,
            "target": 256.0,
            "risk_reward": 2.0,
            "created_at": t_create.isoformat(),
            "valid_until": t_expiry.isoformat(),
            "status": "EXPIRED",  # In history at EOD
        }
        daily_shortlist["history"].append(setup1)

    return {
        "timestamp": (start_dt + (num_bars * tf_delta)).isoformat(),
        "market": {
            "status": "LIVE_OPEN",
            "is_live": True,
            "freshness_state": "LIVE",
            "symbol": symbols[0],
            "candle_age_seconds": 2.0,
            "candle_time": charts[symbols[0]][-1]["timestamp"],
        },
        "views": {
            "charts": charts,
            "charts_meta": charts_meta,
            "daily_shortlist": daily_shortlist,
        },
    }


def test_chronological_replay_order():
    """Verify bars are emitted in strictly increasing chronological order."""
    snap = _make_sample_snapshot(num_bars=6)
    streamer = HistoricalSnapshotStreamer(snap)
    assert len(streamer) == 6

    prev_candle_ts: datetime | None = None
    prev_clock: datetime | None = None

    for i, cycle in enumerate(streamer):
        assert isinstance(cycle, StreamedSnapshot)
        assert cycle.bar_index == i
        assert cycle.total_bars == 6

        if prev_candle_ts is not None:
            assert cycle.candle_timestamp > prev_candle_ts
            assert cycle.simulated_clock > prev_clock
            assert cycle.candle_timestamp - prev_candle_ts == timedelta(minutes=5)

        prev_candle_ts = cycle.candle_timestamp
        prev_clock = cycle.simulated_clock


def test_no_future_candle_leakage():
    """Verify each cycle exposes ONLY candles up to cycle T, never future bars."""
    snap = _make_sample_snapshot(num_bars=5)
    streamer = HistoricalSnapshotStreamer(snap)

    for cycle in streamer:
        charts = cycle.snapshot_payload["views"]["charts"]
        for sym, bars in charts.items():
            assert len(bars) == cycle.bar_index + 1
            last_bar_ts = datetime.fromisoformat(bars[-1]["timestamp"])
            assert last_bar_ts == cycle.candle_timestamp
            for b in bars:
                b_ts = datetime.fromisoformat(b["timestamp"])
                assert b_ts <= cycle.candle_timestamp


def test_timestamp_alignment_and_clock_coordination():
    """Verify snapshot timestamp, candle completion, and simulated clock coordination."""
    snap = _make_sample_snapshot(num_bars=3)
    latency_sec = 2.5
    streamer = HistoricalSnapshotStreamer(
        snap,
        latency_seconds=latency_sec,
        timeframe_minutes=5,
    )

    for cycle in streamer:
        payload = cycle.snapshot_payload
        snap_ts = datetime.fromisoformat(payload["timestamp"])

        # Completion time must equal bucket start + 5m
        expected_completion = cycle.candle_timestamp + timedelta(minutes=5)
        assert cycle.completion_timestamp == expected_completion
        assert snap_ts == expected_completion

        # Simulated clock must equal completion time + latency
        expected_clock = expected_completion + timedelta(seconds=latency_sec)
        assert cycle.simulated_clock == expected_clock

        # Heartbeat age within 30s limit
        heartbeat_age = (cycle.simulated_clock - snap_ts).total_seconds()
        assert heartbeat_age == pytest.approx(latency_sec)
        assert heartbeat_age <= 30.0

        # Market candle age and charts_meta candle age match latency
        assert payload["market"]["candle_age_seconds"] == latency_sec
        for sym_meta in payload["views"]["charts_meta"].values():
            assert sym_meta["candle_age_seconds"] == latency_sec
            assert sym_meta["freshness_state"] == "LIVE"
            assert sym_meta["is_forming"] is False


def test_causal_setup_filtering_and_lifespan():
    """Verify setup is excluded before created_at, active during validity, and terminal after."""
    # Start at 09:15 IST
    # Bar 0: 09:15 -> completes 09:20 -> clock 09:20:02
    # Bar 1: 09:20 -> completes 09:25 -> clock 09:25:02
    # Bar 2: 09:25 -> completes 09:30 -> clock 09:30:02
    # Setup created at 09:22:00, valid until 09:27:00
    snap = _make_sample_snapshot(num_bars=4, include_setups=False)
    setup = {
        "setup_id": "SETUP-TEST-CAUSAL",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 255.0,
        "stop_loss": 252.0,
        "target": 260.0,
        "risk_reward": 1.67,
        "created_at": "2026-10-15T09:22:00+05:30",
        "valid_until": "2026-10-15T09:27:00+05:30",
        "status": "EXPIRED",
    }
    snap["views"]["daily_shortlist"]["history"].append(setup)

    streamer = HistoricalSnapshotStreamer(
        snap,
        setup_replay_mode=SetupReplayMode.CAUSAL_RECONSTRUCTION,
        setup_status_override="CONFIRMED",
    )
    cycles = list(streamer)

    # Bar 0 (clock 09:20:02 < created_at 09:22:00): Zero look-ahead leakage
    b0_active = cycles[0].snapshot_payload["views"]["daily_shortlist"]["active"]
    b0_hist = cycles[0].snapshot_payload["views"]["daily_shortlist"]["history"]
    assert len(b0_active) == 0
    assert len(b0_hist) == 0

    # Bar 1 (clock 09:25:02, within [09:22:00, 09:27:00)): Active!
    b1_active = cycles[1].snapshot_payload["views"]["daily_shortlist"]["active"]
    b1_hist = cycles[1].snapshot_payload["views"]["daily_shortlist"]["history"]
    assert len(b1_active) == 1
    assert b1_active[0]["setup_id"] == "SETUP-TEST-CAUSAL"
    assert b1_active[0]["status"] == "CONFIRMED"
    # Frozen price levels must be preserved
    assert b1_active[0]["entry_price"] == 255.0
    assert b1_active[0]["stop_loss"] == 252.0
    assert b1_active[0]["target"] == 260.0
    assert len(b1_hist) == 0

    # Bar 2 (clock 09:30:02 >= valid_until 09:27:00): Expired, moved to history
    b2_active = cycles[2].snapshot_payload["views"]["daily_shortlist"]["active"]
    b2_hist = cycles[2].snapshot_payload["views"]["daily_shortlist"]["history"]
    assert len(b2_active) == 0
    assert len(b2_hist) == 1
    assert b2_hist[0]["setup_id"] == "SETUP-TEST-CAUSAL"
    assert b2_hist[0]["status"] == "EXPIRED"


def test_exclude_setups_mode():
    """Verify EXCLUDE_SETUPS mode completely empties shortlist."""
    snap = _make_sample_snapshot(num_bars=3, include_setups=True)
    streamer = HistoricalSnapshotStreamer(
        snap,
        setup_replay_mode=SetupReplayMode.EXCLUDE_SETUPS,
    )
    for cycle in streamer:
        shortlist = cycle.snapshot_payload["views"]["daily_shortlist"]
        assert shortlist["active"] == []
        assert shortlist["history"] == []


def test_read_only_source_immutability(tmp_path):
    """Verify source snapshot file on disk is never modified during streaming."""
    snap = _make_sample_snapshot(num_bars=5)
    file_path = tmp_path / "operator_snapshot.json"
    with open(file_path, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2)

    hasher_before = hashlib.sha256()
    with open(file_path, "rb") as f:
        hasher_before.update(f.read())
    sha_before = hasher_before.hexdigest()

    streamer = HistoricalSnapshotStreamer(file_path)
    # Stream all bars
    _ = list(streamer)

    streamer.verify_source_integrity()

    hasher_after = hashlib.sha256()
    with open(file_path, "rb") as f:
        hasher_after.update(f.read())
    sha_after = hasher_after.hexdigest()

    assert sha_before == sha_after


def test_deterministic_repeatability():
    """Verify streaming the same source produces bit-identical sequences."""
    snap = _make_sample_snapshot(num_bars=4)
    streamer1 = HistoricalSnapshotStreamer(snap)
    streamer2 = HistoricalSnapshotStreamer(snap)

    runs1 = [cycle.snapshot_payload for cycle in streamer1]
    runs2 = [cycle.snapshot_payload for cycle in streamer2]

    assert json.dumps(runs1, sort_keys=True) == json.dumps(runs2, sort_keys=True)


def test_duplicate_bar_policy_error():
    """Verify duplicate candle timestamps trigger error under ERROR policy."""
    snap = _make_sample_snapshot(num_bars=3)
    # Duplicate the 2nd candle
    snap["views"]["charts"]["ITC"].insert(1, copy.deepcopy(snap["views"]["charts"]["ITC"][1]))

    with pytest.raises(SnapshotTemporalError, match="Duplicate candle timestamp"):
        HistoricalSnapshotStreamer(
            snap,
            config=SnapshotStreamerConfig(duplicate_bar_policy=DuplicateBarPolicy.ERROR),
        )


def test_duplicate_bar_policy_keep_first():
    """Verify KEEP_FIRST policy handles duplicate candle gracefully."""
    snap = _make_sample_snapshot(num_bars=3)
    dup = copy.deepcopy(snap["views"]["charts"]["ITC"][1])
    dup["close"] = 9999.0
    snap["views"]["charts"]["ITC"].insert(2, dup)

    streamer = HistoricalSnapshotStreamer(
        snap,
        config=SnapshotStreamerConfig(duplicate_bar_policy=DuplicateBarPolicy.KEEP_FIRST),
    )
    assert len(streamer) == 3


def test_non_chronological_candle_fails_closed():
    """Verify non-chronological candles trigger SnapshotTemporalError."""
    snap = _make_sample_snapshot(num_bars=3)
    # Swap candle 0 and 1
    snap["views"]["charts"]["ITC"][0], snap["views"]["charts"]["ITC"][1] = (
        snap["views"]["charts"]["ITC"][1],
        snap["views"]["charts"]["ITC"][0],
    )

    with pytest.raises(SnapshotTemporalError, match="Non-chronological candle"):
        HistoricalSnapshotStreamer(snap)


def test_malformed_json_and_schema_validation(tmp_path):
    """Verify missing required fields and corrupt JSON fail closed."""
    corrupt_file = tmp_path / "corrupt.json"
    corrupt_file.write_text("{ invalid json ...", encoding="utf-8")
    with pytest.raises(SnapshotValidationError, match="Invalid JSON"):
        HistoricalSnapshotStreamer(corrupt_file)

    # Missing views
    with pytest.raises(SnapshotValidationError, match="missing 'views'"):
        HistoricalSnapshotStreamer({"timestamp": "2026-10-15T09:15:00+05:30"})

    # Missing charts
    with pytest.raises(SnapshotValidationError, match="missing non-empty 'charts'"):
        HistoricalSnapshotStreamer({"views": {}})


def test_directory_resolution(tmp_path):
    """Verify resolving directory containing operator_snapshot.json."""
    session_dir = tmp_path / "session_dir"
    session_dir.mkdir()
    file_path = session_dir / "operator_snapshot.json"
    file_path.write_text(json.dumps(_make_sample_snapshot(num_bars=2)), encoding="utf-8")

    streamer = HistoricalSnapshotStreamer(session_dir)
    assert len(streamer) == 2
    assert streamer.source_path == file_path.resolve()


def test_save_to_file_and_adapter_compatibility(tmp_path):
    """Verify streamed slice can be saved to file and parsed by SnapshotAdapter."""
    snap = _make_sample_snapshot(num_bars=3, include_setups=True)
    streamer = HistoricalSnapshotStreamer(snap)
    cycles = list(streamer)

    # Save cycle 1 (where setup is active)
    slice_path = tmp_path / "streamed_slice.json"
    cycles[1].save_to(slice_path)
    assert slice_path.exists()

    adapter = SnapshotAdapter(SnapshotAdapterConfig(require_live_market=True))
    res = adapter.read_snapshot(slice_path, as_of=cycles[1].simulated_clock)
    assert res.success is True
    assert res.market is not None
    assert res.market.is_live is True
    assert res.market.freshness_state == "LIVE"
    assert len(res.eligible_intents) == 1
    assert res.eligible_intents[0].setup_id == "SETUP-ITC-001"
    assert res.eligible_intents[0].broker_execution is False


def test_candle_ingestion_engine_end_to_end_streaming():
    """Verify multi-symbol candle ingestion engine consumes streamed snapshots directly in-memory."""
    snap = _make_sample_snapshot(num_bars=4, symbols=("ITC", "RELIANCE"))
    streamer = HistoricalSnapshotStreamer(snap)

    engine = MultiSymbolCandleIngestionEngine(
        config=CandleIngestionConfig(
            require_live_market=True,
            bootstrap_policy=CandleBootstrapPolicy.INGEST_ALL_COMPLETED,
        ),
    )

    total_ingested = 0
    for cycle in streamer:
        # Ingest directly from in-memory dictionary with simulated clock!
        engine._now = lambda c=cycle.simulated_clock: c
        batch_res = engine.ingest_snapshot(cycle.snapshot_payload)

        assert batch_res.success is True, f"Ingestion failed on bar {cycle.bar_index}: {batch_res.errors}"
        for sym, sym_res in batch_res.symbol_results.items():
            assert sym_res.success is True
            total_ingested += len(sym_res.ingested_candles)

    # In cycle 0: 1 bar per symbol ingested (2 total)
    # In cycles 1, 2, 3: 1 incremental bar per symbol ingested (2 * 3 = 6)
    # Total ingested across 4 cycles for 2 symbols = 8
    assert total_ingested == 8


def test_recorded_full_day_fixture():
    """Test streaming the actual recorded 2026-10-15 full-day shadow session."""
    fixture_path = Path(".stock_bot_runtime/sessions/V1_11_2_FULL_DAY_SHADOW_20261015/operator_snapshot.json")
    if not fixture_path.exists():
        pytest.skip(f"Fixture {fixture_path} not found")

    streamer = HistoricalSnapshotStreamer(fixture_path)
    assert streamer.total_bars == 75
    assert set(streamer.symbols) == {"ITC", "HDFCBANK", "RELIANCE", "TCS", "EICHERMOT"}

    # Verify first and last cycle timing
    cycles = list(streamer)
    assert len(cycles) == 75

    first_cycle = cycles[0]
    assert first_cycle.bar_index == 0
    assert first_cycle.candle_timestamp == datetime(2026, 10, 15, 9, 15, tzinfo=IST)
    assert first_cycle.completion_timestamp == datetime(2026, 10, 15, 9, 20, tzinfo=IST)
    assert first_cycle.simulated_clock == datetime(2026, 10, 15, 9, 20, 2, tzinfo=IST)

    last_cycle = cycles[-1]
    assert last_cycle.bar_index == 74
    assert last_cycle.candle_timestamp == datetime(2026, 10, 15, 15, 25, tzinfo=IST)
    assert last_cycle.completion_timestamp == datetime(2026, 10, 15, 15, 30, tzinfo=IST)
    assert last_cycle.simulated_clock == datetime(2026, 10, 15, 15, 30, 2, tzinfo=IST)

    # Verify read-only integrity
    streamer.verify_source_integrity()


def test_recorded_full_day_20261016_fixture():
    """Test streaming the recorded 2026-10-16 full-day shadow session."""
    fixture_path = Path(".stock_bot_runtime/sessions/V1_11_3_FULL_DAY_SHADOW_20261016/operator_snapshot.json")
    if not fixture_path.exists():
        pytest.skip(f"Fixture {fixture_path} not found")

    streamer = HistoricalSnapshotStreamer(fixture_path)
    assert streamer.total_bars == 75
    assert len(list(streamer)) == 75
    streamer.verify_source_integrity()


def test_authoritative_confirmation_timestamp_created_before_confirmed():
    """Verify setup is invisible before confirmed_at even if created_at is earlier."""
    # Bar 0: 09:15 -> completes 09:20 -> clock 09:20:02
    # Bar 1: 09:20 -> completes 09:25 -> clock 09:25:02
    # Bar 2: 09:25 -> completes 09:30 -> clock 09:30:02
    snap = _make_sample_snapshot(num_bars=4, include_setups=False)
    setup = {
        "setup_id": "SETUP-DELAYED-CONFIRM",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 255.0,
        "stop_loss": 252.0,
        "target": 260.0,
        "risk_reward": 1.67,
        "created_at": "2026-10-15T09:18:00+05:30",    # created before bar 0 completes
        "confirmed_at": "2026-10-15T09:23:00+05:30",  # confirmed during bar 1
        "valid_until": "2026-10-15T09:28:00+05:30",
        "status": "EXPIRED",
    }
    snap["views"]["daily_shortlist"]["history"].append(setup)
    streamer = HistoricalSnapshotStreamer(snap)
    cycles = list(streamer)

    # Bar 0 (clock 09:20:02): after created_at (09:18) but BEFORE confirmed_at (09:23)
    # Must NOT appear in active or history!
    b0_active = cycles[0].snapshot_payload["views"]["daily_shortlist"]["active"]
    b0_hist = cycles[0].snapshot_payload["views"]["daily_shortlist"]["history"]
    assert len(b0_active) == 0
    assert len(b0_hist) == 0

    # Bar 1 (clock 09:25:02): after confirmed_at (09:23) and before valid_until (09:28)
    b1_active = cycles[1].snapshot_payload["views"]["daily_shortlist"]["active"]
    assert len(b1_active) == 1
    assert b1_active[0]["setup_id"] == "SETUP-DELAYED-CONFIRM"
    assert b1_active[0]["status"] == "CONFIRMED"

    # Bar 2 (clock 09:30:02): after valid_until (09:28) -> in history
    b2_active = cycles[2].snapshot_payload["views"]["daily_shortlist"]["active"]
    b2_hist = cycles[2].snapshot_payload["views"]["daily_shortlist"]["history"]
    assert len(b2_active) == 0
    assert len(b2_hist) == 1
    assert b2_hist[0]["setup_id"] == "SETUP-DELAYED-CONFIRM"


def test_evaluation_immediately_before_and_at_confirmation():
    """Verify evaluation immediately before confirmation excludes setup; evaluation at confirmation includes it."""
    # Confirmation at 09:20:02
    snap = _make_sample_snapshot(num_bars=3, include_setups=False)
    setup = {
        "setup_id": "SETUP-EXACT-BOUNDARY",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 255.0,
        "stop_loss": 252.0,
        "target": 260.0,
        "risk_reward": 1.67,
        "created_at": "2026-10-15T09:15:00+05:30",
        "confirmed_at": "2026-10-15T09:20:02+05:30",  # Exact clock time of bar 0
        "valid_until": "2026-10-15T09:25:02+05:30",
        "status": "EXPIRED",
    }
    snap["views"]["daily_shortlist"]["history"].append(setup)

    # 1. Replay with latency=2.0s -> bar 0 clock is exactly 09:20:02 -> active!
    streamer_exact = HistoricalSnapshotStreamer(snap, latency_seconds=2.0)
    cycle0 = next(iter(streamer_exact))
    assert cycle0.simulated_clock == datetime(2026, 10, 15, 9, 20, 2, tzinfo=IST)
    assert len(cycle0.snapshot_payload["views"]["daily_shortlist"]["active"]) == 1

    # 2. Replay with latency=1.0s -> bar 0 clock is 09:20:01 (< confirmed_at 09:20:02) -> invisible!
    streamer_before = HistoricalSnapshotStreamer(snap, latency_seconds=1.0)
    cycle0_before = next(iter(streamer_before))
    assert cycle0_before.simulated_clock == datetime(2026, 10, 15, 9, 20, 1, tzinfo=IST)
    assert len(cycle0_before.snapshot_payload["views"]["daily_shortlist"]["active"]) == 0
    assert len(cycle0_before.snapshot_payload["views"]["daily_shortlist"]["history"]) == 0


def test_missing_and_malformed_confirmation_timestamps():
    """Verify malformed, naive, and missing confirmation timestamps fail closed or fallback legitimately."""
    snap = _make_sample_snapshot(num_bars=2, include_setups=False)

    # 1. Malformed string
    bad_setup1 = {
        "setup_id": "SETUP-BAD-1",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "created_at": "2026-10-15T09:15:00+05:30",
        "confirmed_at": "not-an-iso-timestamp",
        "valid_until": "2026-10-15T09:25:00+05:30",
        "status": "CONFIRMED",
    }
    snap["views"]["daily_shortlist"]["history"] = [bad_setup1]
    streamer1 = HistoricalSnapshotStreamer(snap)
    with pytest.raises(SnapshotValidationError, match="Invalid ISO timestamp"):
        list(streamer1)

    # 2. Timezone-naive timestamp
    bad_setup2 = {
        "setup_id": "SETUP-BAD-2",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "created_at": "2026-10-15T09:15:00+05:30",
        "confirmed_at": "2026-10-15T09:15:00",  # naive
        "valid_until": "2026-10-15T09:25:00+05:30",
        "status": "CONFIRMED",
    }
    snap["views"]["daily_shortlist"]["history"] = [bad_setup2]
    streamer2 = HistoricalSnapshotStreamer(snap)
    with pytest.raises(SnapshotValidationError, match="must be timezone-aware"):
        list(streamer2)

    # 3. Missing confirmation timestamp with unconfirmed/ineligible status -> fails closed
    bad_setup3 = {
        "setup_id": "SETUP-BAD-3",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "created_at": "2026-10-15T09:15:00+05:30",
        "valid_until": "2026-10-15T09:25:00+05:30",
        "status": "PENDING_CONFIRMATION",  # Never confirmed!
    }
    snap["views"]["daily_shortlist"]["history"] = [bad_setup3]
    streamer3 = HistoricalSnapshotStreamer(snap)
    with pytest.raises(SnapshotValidationError, match="lacks justified legacy confirmation evidence"):
        list(streamer3)

    # 4. Legitimate legacy record: confirmed status, valid levels, created_at -> justified fallback
    legacy_setup = {
        "setup_id": "SETUP-LEGACY-OK",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "created_at": "2026-10-15T09:15:00+05:30",
        "valid_until": "2026-10-15T09:25:00+05:30",
        "status": "CONFIRMED",
    }
    snap["views"]["daily_shortlist"]["history"] = [legacy_setup]
    streamer_legacy = HistoricalSnapshotStreamer(snap)
    cycles = list(streamer_legacy)
    assert len(cycles[0].snapshot_payload["views"]["daily_shortlist"]["active"]) == 1


def test_timezone_equivalent_timestamps():
    """Verify UTC and IST timezone-equivalent timestamps evaluate identically."""
    # 03:50:00 UTC == 09:20:00 IST
    # Candle 0 ends at 09:20:00 IST -> clock at 09:20:02 IST
    snap = _make_sample_snapshot(num_bars=3, include_setups=False)
    setup = {
        "setup_id": "SETUP-TZ-TEST",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "created_at": "2026-10-15T03:45:00+00:00",    # 09:15:00 IST
        "confirmed_at": "2026-10-15T03:50:00+00:00",  # 09:20:00 IST
        "valid_until": "2026-10-15T03:55:00+00:00",   # 09:25:00 IST
        "status": "EXPIRED",
    }
    snap["views"]["daily_shortlist"]["history"].append(setup)

    streamer = HistoricalSnapshotStreamer(snap, latency_seconds=2.0)
    cycles = list(streamer)

    # Bar 0 clock is 09:20:02 IST (> 09:20:00 IST == 03:50:00 UTC) -> active!
    b0_active = cycles[0].snapshot_payload["views"]["daily_shortlist"]["active"]
    assert len(b0_active) == 1
    assert b0_active[0]["setup_id"] == "SETUP-TZ-TEST"


def test_shortlist_capacity_and_fifo_ranking():
    """Verify active shortlist is capped at max_active_slots with FIFO ranking."""
    snap = _make_sample_snapshot(num_bars=3, symbols=("ITC", "RELIANCE", "TCS"), include_setups=False)
    # 3 setups for 3 different symbols, confirmed at slightly different times
    setup_itc = {
        "setup_id": "SETUP-ITC",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "confirmed_at": "2026-10-15T09:16:00+05:30",  # First
        "created_at": "2026-10-15T09:16:00+05:30",
        "valid_until": "2026-10-15T09:21:00+05:30",   # Expires at 09:21 (before bar 1 clock)
        "status": "EXPIRED",
    }
    setup_rel = {
        "setup_id": "SETUP-RELIANCE",
        "symbol": "RELIANCE",
        "direction": "BUY",
        "entry_price": 1200.0,
        "stop_loss": 1190.0,
        "target": 1220.0,
        "risk_reward": 2.0,
        "confirmed_at": "2026-10-15T09:17:00+05:30",  # Second
        "created_at": "2026-10-15T09:17:00+05:30",
        "valid_until": "2026-10-15T09:28:00+05:30",   # Still valid at bar 1
        "status": "EXPIRED",
    }
    setup_tcs = {
        "setup_id": "SETUP-TCS",
        "symbol": "TCS",
        "direction": "BUY",
        "entry_price": 3500.0,
        "stop_loss": 3480.0,
        "target": 3540.0,
        "risk_reward": 2.0,
        "confirmed_at": "2026-10-15T09:18:00+05:30",  # Third
        "created_at": "2026-10-15T09:18:00+05:30",
        "valid_until": "2026-10-15T09:28:00+05:30",   # Still valid at bar 1
        "status": "EXPIRED",
    }
    snap["views"]["daily_shortlist"]["history"] = [setup_tcs, setup_itc, setup_rel]

    # Streamer with max_active_slots=2 (default production capacity)
    streamer = HistoricalSnapshotStreamer(snap, max_active_slots=2, latency_seconds=2.0)
    cycles = list(streamer)

    # Bar 0 (clock 09:20:02): All 3 are active.
    # But max_active_slots=2, so only ITC and RELIANCE are admitted in FIFO order!
    b0_shortlist = cycles[0].snapshot_payload["views"]["daily_shortlist"]
    assert b0_shortlist["max_active_slots"] == 2
    assert b0_shortlist["active_count"] == 2
    b0_active = b0_shortlist["active"]
    assert len(b0_active) == 2
    assert b0_active[0]["setup_id"] == "SETUP-ITC"
    assert b0_active[1]["setup_id"] == "SETUP-RELIANCE"

    # Bar 1 (clock 09:25:02): ITC expired (valid_until 09:21 <= 09:25:02).
    # RELIANCE and TCS are active! TCS now enters the active shortlist!
    b1_shortlist = cycles[1].snapshot_payload["views"]["daily_shortlist"]
    assert b1_shortlist["active_count"] == 2
    b1_active = b1_shortlist["active"]
    assert b1_active[0]["setup_id"] == "SETUP-RELIANCE"
    assert b1_active[1]["setup_id"] == "SETUP-TCS"


def test_symbol_deduplication_in_active_shortlist():
    """Verify at most one active setup per symbol is admitted into the shortlist."""
    snap = _make_sample_snapshot(num_bars=2, include_setups=False)
    setup1 = {
        "setup_id": "SETUP-ITC-v1",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 250.0,
        "stop_loss": 245.0,
        "target": 260.0,
        "risk_reward": 2.0,
        "confirmed_at": "2026-10-15T09:16:00+05:30",  # earlier
        "valid_until": "2026-10-15T09:25:00+05:30",
        "status": "CONFIRMED",
    }
    setup2 = {
        "setup_id": "SETUP-ITC-v2",
        "symbol": "ITC",
        "direction": "BUY",
        "entry_price": 252.0,
        "stop_loss": 248.0,
        "target": 262.0,
        "risk_reward": 2.5,
        "confirmed_at": "2026-10-15T09:17:00+05:30",  # later
        "valid_until": "2026-10-15T09:25:00+05:30",
        "status": "CONFIRMED",
    }
    snap["views"]["daily_shortlist"]["history"] = [setup1, setup2]

    streamer = HistoricalSnapshotStreamer(snap)
    cycle0 = next(iter(streamer))
    active = cycle0.snapshot_payload["views"]["daily_shortlist"]["active"]
    # Only 1 setup for ITC admitted (the earlier confirmed one)
    assert len(active) == 1
    assert active[0]["setup_id"] == "SETUP-ITC-v1"


