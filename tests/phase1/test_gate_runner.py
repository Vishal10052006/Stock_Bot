"""Phase 1 tests for D6 gate runner skeleton (G1-G9) and queue sizing tool."""

from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from market_data.recorder.writer import DEFAULT_QUEUE_MAXSIZE
from scripts.phase1_gate_report import evaluate_phase1_gates
from scripts.recommend_queue_size import recommend_queue_size


def test_recommend_queue_size_uses_fixture_and_bounds_ram() -> None:
    rec = recommend_queue_size(raw_root=Path("/nonexistent_raw_root_for_test"))
    assert rec.source.startswith("COMMITTED_FIXTURE")
    assert rec.sample_frame_count == 5
    assert rec.max_frame_bytes >= 280
    assert rec.recommended_queue_maxsize >= DEFAULT_QUEUE_MAXSIZE
    # Power-of-2 invariant
    q = rec.recommended_queue_maxsize
    assert q > 0 and (q & (q - 1)) == 0
    assert rec.estimated_max_memory_mb < 50.0


def test_gate_runner_honestly_marks_real_data_gates_not_yet_evaluable(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    out_md = tmp_path / "GATE_REPORT.md"
    outcomes, summary = evaluate_phase1_gates(data_root=data_root, output_path=out_md)
    by_id = {g.gate_id: g for g in outcomes}

    # G5 PASS; G6 PASS (fixture only) while no real contract notes supplied; G7 PARTIAL while <10 verified CA fixtures
    assert by_id["G5"].status == "PASS", f"G5 failed: {by_id['G5'].summary}"
    assert by_id["G6"].status == "PASS (fixture only)", f"G6 unexpected: {by_id['G6']}"
    assert by_id["G6"].evidence["real_contract_notes_reconciled"] is False
    assert by_id["G7"].status == "PARTIAL", f"G7 unexpected: {by_id['G7']}"
    assert by_id["G7"].evidence["verified_ca_checked"] == 7
    assert by_id["G7"].evidence["required_verified_ca"] == 10
    assert summary["pass_fixture_only_count"] == 1
    assert summary["partial_count"] == 1

    # G1, G2, G3, G4, G8, G9 require recorded sessions -> NOT_YET_EVALUABLE (never PASS!)
    for gid in ("G1", "G2", "G3", "G4", "G8", "G9"):
        assert by_id[gid].status == "NOT_YET_EVALUABLE"
    assert by_id["G9"].evidence["recorded_sessions"] == 0
    assert summary["fail_count"] == 0
    assert out_md.is_file()
    md_text = out_md.read_text(encoding="utf-8")
    assert "NOT_YET_EVALUABLE" in md_text


def test_gate_runner_g8_and_g9_react_to_session_files(tmp_path: Path) -> None:
    data_root = tmp_path / "data"
    # Create 1 session with drops=0, disconnect=1, reconnect=1
    part = data_root / "raw" / "date=2026-12-22" / "conn=0" / "part-00000.parquet"
    part.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.table({"conn_id": [0]}), part)

    health = data_root / "health" / "date=2026-12-22" / "session_health.json"
    health.parent.mkdir(parents=True, exist_ok=True)
    health.write_text(
        json.dumps({"total_drops": 0, "disconnects": 1, "reconnects": 1}),
        encoding="utf-8",
    )

    outcomes, _ = evaluate_phase1_gates(data_root=data_root, output_path=None)
    by_id = {g.gate_id: g for g in outcomes}
    assert by_id["G8"].status == "PASS"
    assert by_id["G9"].status == "FAIL"  # 1 / 20 sessions -> FAIL until >= 20
    assert by_id["G9"].evidence["recorded_sessions"] == 1

    # Non-zero drops must FAIL G8
    health.write_text(
        json.dumps({"total_drops": 3, "disconnects": 0, "reconnects": 0}),
        encoding="utf-8",
    )
    outcomes_bad, _ = evaluate_phase1_gates(data_root=data_root, output_path=None)
    assert {g.gate_id: g for g in outcomes_bad}["G8"].status == "FAIL"


def test_gate_runner_g1_and_g3_pass_with_decoded_and_live_candles(tmp_path: Path) -> None:
    from market_data.decode import decode_raw_day
    from market_data.recorder.proto import MarketDataFeedV3_pb2 as pb
    from market_data.replay import replay_day

    data_root = tmp_path / "data"
    session_date = "2026-12-22"
    raw_dir = data_root / "raw" / f"date={session_date}"
    part_dir = raw_dir / "conn=0"
    part_dir.mkdir(parents=True, exist_ok=True)
    (raw_dir / "symbol_key_map.json").write_text(
        json.dumps({"mappings": [{"instrument_key": "NSE_EQ|INE002A01018", "trading_symbol": "RELIANCE"}]}),
        encoding="utf-8",
    )

    msg = pb.FeedResponse()
    msg.type = pb.live_feed
    msg.currentTs = 1797911100000  # 2026-12-23-ish ms epoch
    ff = msg.feeds["NSE_EQ|INE002A01018"].fullFeed.marketFF
    ff.ltpc.ltp = 1300.0
    ff.ltpc.ltt = 1797911100000
    ff.ltpc.ltq = 10
    ff.ltpc.cp = 1290.0
    ff.vtt = 100
    q = ff.marketLevel.bidAskQuote.add()
    q.bidP = 1299.5
    q.bidQ = 50
    q.askP = 1300.5
    q.askQ = 40

    pq.write_table(
        pa.table(
            {
                "conn_id": [0],
                "seq": [1],
                "recv_ts_wall_ns": [1797911100000 * 1_000_000],
                "recv_ts_mono_ns": [1000],
                "frame_bytes": [msg.SerializeToString()],
            }
        ),
        part_dir / "part-00000.parquet",
    )

    decode_raw_day(session_date, raw_root=data_root / "raw", output_root=data_root, write_outputs=True, write_health_reports=False)
    replay_day(session_date, data_root=data_root, source="decoded", timeframes=(1, 5), write_outputs=True)

    health = data_root / "health" / f"date={session_date}" / "session_health.json"
    health.parent.mkdir(parents=True, exist_ok=True)
    health.write_text(json.dumps({"total_drops": 0, "disconnects": 0, "reconnects": 0}), encoding="utf-8")

    outcomes, _ = evaluate_phase1_gates(data_root=data_root, output_path=None)
    by_id = {g.gate_id: g for g in outcomes}
    assert by_id["G1"].status == "PASS", by_id["G1"]
    assert by_id["G1"].evidence["byte_identical"] is True
    assert by_id["G3"].status == "PASS", by_id["G3"]
    assert by_id["G3"].evidence["sha256_match"] is True
    assert by_id["G8"].status == "PASS"
    assert by_id["G9"].status == "FAIL"

