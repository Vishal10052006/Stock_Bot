"""Comprehensive test suite for Phase 05 — Historical Session Replay & Decision Timeline Hydration.

Validates:
1. HistoricalTimelineReader incremental reading, stat caching, and streaming of genuine cycles.jsonl & manual_review_journal.jsonl.
2. Chronological ordering, tie-breaking, and sequence normalization.
3. Bounded pagination, symbol filtering, and event type filtering.
4. Missing session directories, empty sessions, malformed JSON lines, and trailing partial writes.
5. SessionReplayController deterministic cursor navigation: step, step_back, seek, pause, resume.
6. Session switching and state isolation between historical sessions.
7. Safety invariants: OBSERVATION_ONLY authority, live_mutation=False strictly enforced, no broker order side effects.
8. HTTP server endpoints for GET /api/timeline, GET /api/replay/sessions, GET /api/replay/state, and all replay POST routes.
9. Integration into DesktopApplication / UnifiedDesktopApplication snapshot hydration.
10. HTML template integration and safety notice rendering.
"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import time
from typing import Any
import urllib.request

import pytest

from desktop.application import DesktopApplication, UnifiedDesktopApplication
from desktop.read_models import DecisionTimelineEvent, DecisionTimelineState, ReplayState
from desktop.server import create_desktop_server
from desktop.timeline_replay import (
    DEFAULT_SESSION_ID,
    HistoricalTimelineReader,
    SessionReplayController,
)


@pytest.fixture
def mock_session_environment(tmp_path: Path) -> tuple[Path, str]:
    """Create a temporary session directory with realistic cycle and review records."""
    sessions_dir = tmp_path / "sessions"
    sess_id = "TEST-SESSION-20261025"
    sess_dir = sessions_dir / sess_id
    sess_dir.mkdir(parents=True, exist_ok=True)

    cycles_file = sess_dir / "cycles.jsonl"
    journal_file = sess_dir / "manual_review_journal.jsonl"

    sample_cycles = [
        {
            "cycle_id": "CYC-001",
            "timestamp": "2026-10-25T04:00:00+00:00",
            "symbol": "INFY",
            "market_status": "OPEN",
            "raw_signal": "BUY",
            "final_signal": "BUY",
            "passed": True,
            "gates_evaluated": {"trend_alignment": True, "liquidity": True, "spread_filter": True},
            "gate_failures": [],
            "reasons": ["Strong momentum breakout above resistance"],
            "signal_details": {"price": 1850.5, "stop_loss": 1830.0, "target": 1890.0, "confidence": 0.88},
        },
        {
            "cycle_id": "CYC-002",
            "timestamp": "2026-10-25T04:05:00+00:00",
            "symbol": "RELIANCE",
            "market_status": "OPEN",
            "raw_signal": "BUY",
            "final_signal": "NO_TRADE",
            "passed": False,
            "gates_evaluated": {"trend_alignment": True, "liquidity": False},
            "gate_failures": ["liquidity_threshold_unmet"],
            "reasons": ["Spread exceeds 0.05% threshold"],
            "signal_details": {"price": 2950.0, "confidence": 0.60},
        },
        {
            "cycle_id": "CYC-003",
            "timestamp": "2026-10-25T04:10:00+00:00",
            "symbol": "TCS",
            "market_status": "OPEN",
            "raw_signal": None,
            "final_signal": "NO_TRADE",
            "passed": False,
            "gates_evaluated": {},
            "gate_failures": [],
            "reasons": ["No actionable technical signal detected"],
        },
    ]

    with cycles_file.open("w", encoding="utf-8") as f:
        for c in sample_cycles:
            f.write(json.dumps(c) + "\n")

    sample_reviews = [
        {
            "record_type": "review",
            "review_id": "REV-TEST-001",
            "signal_id": "SIG-INFY-101",
            "symbol": "INFY",
            "action": "ACCEPT",
            "reviewed_at": "2026-10-25T04:01:00+00:00",
            "operator_id": "OP_DESK_1",
            "review_note": "Approved manual trade confirmation for INFY",
        }
    ]

    with journal_file.open("w", encoding="utf-8") as f:
        for r in sample_reviews:
            f.write(json.dumps(r) + "\n")

    return sessions_dir, sess_id


class TestHistoricalTimelineReader:
    """Unit tests for the HistoricalTimelineReader streaming engine."""

    def test_01_discover_sessions(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        sessions = reader.list_available_sessions()

        assert len(sessions) >= 1
        found = next((s for s in sessions if s["session_id"] == sess_id), None)
        assert found is not None
        assert found["has_cycles"] is True
        assert found["has_reviews"] is True
        assert found["cycles_size_bytes"] > 0

    def test_02_load_and_chronological_ordering(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        events, meta = reader.load_session_events(sess_id)

        assert len(events) == 4  # 3 cycles + 1 manual review
        # Order should be: CYC-001 (04:00:00), REV-TEST-001 (04:01:00), CYC-002 (04:05:00), CYC-003 (04:10:00)
        assert events[0].event_id == "CYC-001"
        assert events[0].event_type == "SIGNAL_CONFIRMED"
        assert events[0].symbol == "INFY"

        assert events[1].event_id == "REV-TEST-001"
        assert events[1].event_type == "MANUAL_REVIEW"
        assert events[1].symbol == "INFY"

        assert events[2].event_id == "CYC-002"
        assert events[2].event_type == "GATE_REJECTION"
        assert events[2].symbol == "RELIANCE"

        assert events[3].event_id == "CYC-003"
        assert events[3].event_type == "SHADOW_CYCLE"

        # Check sequence numbering is continuous
        for i, ev in enumerate(events):
            assert ev.sequence == i

    def test_03_incremental_reading_and_stat_caching(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)

        # Initial read
        ev1, _ = reader.load_session_events(sess_id)
        assert len(ev1) == 4

        # Append new cycle to cycles.jsonl
        cycles_file = sessions_dir / sess_id / "cycles.jsonl"
        new_cycle = {
            "cycle_id": "CYC-004",
            "timestamp": "2026-10-25T04:15:00+00:00",
            "symbol": "HDFCBANK",
            "final_signal": "BUY",
            "passed": True,
            "reasons": ["Volume surge"],
        }
        with cycles_file.open("a", encoding="utf-8") as f:
            f.write(json.dumps(new_cycle) + "\n")

        # Second read should pick up the appended line incrementally
        ev2, _ = reader.load_session_events(sess_id)
        assert len(ev2) == 5
        assert ev2[-1].event_id == "CYC-004"
        assert ev2[-1].symbol == "HDFCBANK"

    def test_04_pagination_and_filtering(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)

        # Pagination: offset=1, limit=2
        paged_events, total, status = reader.get_events(sess_id, offset=1, limit=2)
        assert total == 4
        assert len(paged_events) == 2
        assert paged_events[0].sequence == 1
        assert paged_events[1].sequence == 2

        # Filter by symbol
        infy_events, infy_total, _ = reader.get_events(sess_id, symbol="INFY")
        assert infy_total == 2
        assert all(e.symbol == "INFY" for e in infy_events)

        # Filter by event_type
        rejected_events, rej_total, _ = reader.get_events(sess_id, event_type="GATE_REJECTION")
        assert rej_total == 1
        assert rejected_events[0].event_type == "GATE_REJECTION"

    def test_05_incomplete_trailing_bytes_and_malformed_lines(self, tmp_path: Path) -> None:
        sessions_dir = tmp_path / "sessions"
        sess_id = "CORRUPT-TEST"
        sess_dir = sessions_dir / sess_id
        sess_dir.mkdir(parents=True)
        cycles_file = sess_dir / "cycles.jsonl"

        with cycles_file.open("w", encoding="utf-8") as f:
            # Valid line
            f.write(json.dumps({"cycle_id": "V1", "timestamp": "2026-10-25T01:00:00Z", "symbol": "SBIN"}) + "\n")
            # Corrupted malformed JSON line
            f.write("{NOT_VALID_JSON}\n")
            # Valid line
            f.write(json.dumps({"cycle_id": "V2", "timestamp": "2026-10-25T01:05:00Z", "symbol": "WIPRO"}) + "\n")
            # Incomplete line not terminated by newline (simulating write in-flight)
            f.write('{"cycle_id": "V3", "timestamp": "2026')

        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        events, _ = reader.load_session_events(sess_id)

        # Should safely parse V1 and V2, ignoring malformed line and trailing incomplete fragment
        assert len(events) == 2
        assert events[0].event_id == "V1"
        assert events[1].event_id == "V2"

    def test_06_missing_session_returns_empty_safely(self, tmp_path: Path) -> None:
        reader = HistoricalTimelineReader(sessions_dir=tmp_path / "non_existent")
        assert reader.list_available_sessions() == []
        events, total, status = reader.get_events("DOES_NOT_EXIST")
        assert events == ()
        assert total == 0
        assert status == "EMPTY"

    def test_07_idempotent_event_id_deduplication(self, tmp_path: Path) -> None:
        sessions_dir = tmp_path / "sessions"
        sess_id = "DEDUP-TEST"
        sess_dir = sessions_dir / sess_id
        sess_dir.mkdir(parents=True)
        cycles_file = sess_dir / "cycles.jsonl"

        with cycles_file.open("w", encoding="utf-8") as f:
            # 3 lines, but CYC-DUP-01 is repeated twice
            f.write(json.dumps({"cycle_id": "CYC-DUP-01", "timestamp": "2026-10-25T01:00:00Z", "symbol": "ITC", "market_status": "POST_MARKET_INACTIVE", "failure_reasons": ["data_fresh", "news_risk"]}) + "\n")
            f.write(json.dumps({"cycle_id": "CYC-DUP-01", "timestamp": "2026-10-25T01:00:00Z", "symbol": "ITC", "market_status": "POST_MARKET_INACTIVE", "failure_reasons": ["data_fresh", "news_risk"]}) + "\n")
            f.write(json.dumps({"cycle_id": "CYC-DUP-02", "timestamp": "2026-10-25T01:00:05Z", "symbol": "TCS", "final_signal": {"signal": "BUY", "setup_status": "CONFIRMED"}}) + "\n")

        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        events, meta = reader.load_session_events(sess_id)

        # Should deduplicate CYC-DUP-01, leaving exactly 2 unique events
        assert len(events) == 2
        assert events[0].event_id == "CYC-DUP-01"
        assert events[0].sequence == 0
        assert events[0].event_type == "GATE_REJECTION"
        assert events[0].details["failure_reasons"] == ("data_fresh", "news_risk")

        assert events[1].event_id == "CYC-DUP-02"
        assert events[1].sequence == 1
        assert events[1].event_type == "SIGNAL_CONFIRMED"

    def test_08_advanced_filtering_and_sorting(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)

        # Filter by source: shadow_cycle (3 events) vs manual_review (1 event)
        shadow_ev, s_total, _ = reader.get_events(sess_id, source="shadow_cycle")
        assert s_total == 3
        assert all(e.source == "shadow_cycle" for e in shadow_ev)

        manual_ev, m_total, _ = reader.get_events(sess_id, source="manual_review")
        assert m_total == 1
        assert manual_ev[0].source == "manual_review"

        # Filter by severity
        rej_ev, r_total, _ = reader.get_events(sess_id, severity="REJECTED")
        assert r_total == 1
        assert rej_ev[0].event_type == "GATE_REJECTION"

        conf_ev, c_total, _ = reader.get_events(sess_id, severity="CONFIRMED")
        assert c_total == 2  # SIGNAL_CONFIRMED and MANUAL_REVIEW
        assert all(e.event_type in ("SIGNAL_CONFIRMED", "MANUAL_REVIEW") for e in conf_ev)

        # Filter by time range
        ranged_ev, rg_total, _ = reader.get_events(sess_id, from_time="2026-10-25T04:01:00", to_time="2026-10-25T04:05:00")
        assert rg_total == 2  # REV-TEST-001 (04:01) and CYC-002 (04:05)
        assert ranged_ev[0].event_id == "REV-TEST-001"
        assert ranged_ev[1].event_id == "CYC-002"

        # Query search on reason/symbol/id
        q_ev, q_total, _ = reader.get_events(sess_id, query="RELIANCE")
        assert q_total == 1
        assert q_ev[0].symbol == "RELIANCE"

        # Descending sort (newest first)
        desc_ev, d_total, _ = reader.get_events(sess_id, order="desc")
        assert d_total == 4
        assert desc_ev[0].event_id == "CYC-003"  # newest (04:10:00)
        assert desc_ev[-1].event_id == "CYC-001"  # oldest (04:00:00)

    def test_09_get_session_summary(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)

        summary = reader.get_session_summary(sess_id)
        assert summary["session_id"] == sess_id
        assert summary["total_events"] == 4
        assert "INFY" in summary["symbols"]
        assert "RELIANCE" in summary["symbols"]
        assert "GATE_REJECTION" in summary["event_types"]
        assert "SIGNAL_CONFIRMED" in summary["event_types"]
        assert "shadow_cycle" in summary["sources"]
        assert "manual_review" in summary["sources"]
        assert summary["status"] == "READY"


class TestSessionReplayController:
    """Unit tests for the SessionReplayController state machine."""

    def test_01_replay_initialization_and_safety_invariants(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)

        state = controller.get_state()
        assert state.session_id == sess_id
        assert state.cursor == 0
        assert state.status == "PAUSED"
        assert state.total_events == 4
        # Safety invariants
        assert state.live_mutation is False
        assert state.authority == "OBSERVATION_ONLY"
        assert "NO LIVE EXECUTION" in state.disclaimer

    def test_02_step_and_step_back(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)

        # Step forward
        state1 = controller.step()
        assert state1.cursor == 1
        ev1 = controller.get_current_event()
        assert ev1 is not None
        assert ev1.event_id == "CYC-001"

        # Step forward 2
        state2 = controller.step(count=2)
        assert state2.cursor == 3
        ev2 = controller.get_current_event()
        assert ev2 is not None
        assert ev2.event_id == "CYC-002"

        # Step back 1
        state3 = controller.step_back(count=1)
        assert state3.cursor == 2
        ev3 = controller.get_current_event()
        assert ev3 is not None
        assert ev3.event_id == "REV-TEST-001"

        # Step back beyond 0 clamps to 0
        state4 = controller.step_back(count=10)
        assert state4.cursor == 0
        assert controller.get_current_event() is None

    def test_03_seek_and_completion_boundary(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)

        # Seek to 2
        controller.seek(2)
        assert controller.cursor == 2

        # Seek beyond total clamps to total and sets status COMPLETE
        controller.seek(100)
        assert controller.cursor == 4
        assert controller.status == "COMPLETE"

        # Step when complete stays at boundary
        controller.step()
        assert controller.cursor == 4

    def test_04_pause_and_resume(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)

        controller.resume()
        assert controller.status == "PLAYING"

        controller.pause()
        assert controller.status == "PAUSED"

    def test_05_session_switching_and_isolation(self, tmp_path: Path) -> None:
        sessions_dir = tmp_path / "sessions"
        s1 = sessions_dir / "SESSION_A"
        s2 = sessions_dir / "SESSION_B"
        s1.mkdir(parents=True)
        s2.mkdir(parents=True)

        with (s1 / "cycles.jsonl").open("w") as f:
            f.write(json.dumps({"cycle_id": "A1", "timestamp": "2026-10-25T01:00:00Z", "symbol": "INFY"}) + "\n")
        with (s2 / "cycles.jsonl").open("w") as f:
            f.write(json.dumps({"cycle_id": "B1", "timestamp": "2026-10-25T02:00:00Z", "symbol": "TCS"}) + "\n")
            f.write(json.dumps({"cycle_id": "B2", "timestamp": "2026-10-25T02:05:00Z", "symbol": "TCS"}) + "\n")

        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id="SESSION_A")
        controller = SessionReplayController(timeline_reader=reader, default_session_id="SESSION_A")

        controller.step()
        assert controller.session_id == "SESSION_A"
        assert controller.cursor == 1
        assert controller.total_events == 1

        # Switch to SESSION_B
        state_b = controller.select_session("SESSION_B")
        assert state_b.session_id == "SESSION_B"
        assert state_b.cursor == 0
        assert state_b.total_events == 2
        assert controller.get_current_event() is None


class TestDesktopServerReplayAndTimelineEndpoints:
    """Integration tests for the HTTP server endpoints."""

    def test_01_http_timeline_and_replay_endpoints(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)
        app = UnifiedDesktopApplication(timeline_reader=reader, replay_controller=controller)

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            desktop_app=app,
            timeline_reader=reader,
            replay_controller=controller,
        )
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        base_url = f"http://127.0.0.1:{port}"

        try:
            # 1. GET /api/timeline
            with urllib.request.urlopen(f"{base_url}/api/timeline?session_id={sess_id}&limit=10") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["session_id"] == sess_id
                assert data["total_count"] == 4
                assert data["total_session_events"] == 4
                assert len(data["events"]) == 4
                assert data["authority"] == "OBSERVATION_ONLY"
                assert "INFY" in data["available_symbols"]
                assert "GATE_REJECTION" in data["available_event_types"]
                assert "shadow_cycle" in data["available_sources"]

            # 1b. GET /api/timeline with filters (symbol, event_type, severity, order=desc)
            with urllib.request.urlopen(f"{base_url}/api/timeline?session_id={sess_id}&symbol=INFY&order=desc") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["total_count"] == 2
                assert all(e["symbol"] == "INFY" for e in data["events"])
                assert data["order"] == "desc"

            with urllib.request.urlopen(f"{base_url}/api/timeline?session_id={sess_id}&severity=REJECTED") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["total_count"] == 1
                assert data["events"][0]["event_type"] == "GATE_REJECTION"
                assert data["events"][0]["details"]["canonical_gates"] is not None

            # 2. GET /api/replay/sessions
            with urllib.request.urlopen(f"{base_url}/api/replay/sessions") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert "sessions" in data
                assert any(s["session_id"] == sess_id for s in data["sessions"])

            # 3. GET /api/replay/state
            with urllib.request.urlopen(f"{base_url}/api/replay/state") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["session_id"] == sess_id
                assert data["cursor"] == 0
                assert data["status"] == "PAUSED"
                assert data["authority"] == "OBSERVATION_ONLY"

            # 4. POST /api/replay/step
            req = urllib.request.Request(
                f"{base_url}/api/replay/step",
                data=json.dumps({"count": 1}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["cursor"] == 1

            # 5. POST /api/replay/resume
            req = urllib.request.Request(
                f"{base_url}/api/replay/resume",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["status"] == "PLAYING"

            # 6. POST /api/replay/pause
            req = urllib.request.Request(
                f"{base_url}/api/replay/pause",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["status"] == "PAUSED"

            # 7. POST /api/replay/step_back
            req = urllib.request.Request(
                f"{base_url}/api/replay/step_back",
                data=json.dumps({"count": 1}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["cursor"] == 0

            # 8. POST /api/replay/seek
            req = urllib.request.Request(
                f"{base_url}/api/replay/seek",
                data=json.dumps({"cursor": 2}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["cursor"] == 2

            # 9. GET /api/snapshot verifies hydrated timeline and replay views
            with urllib.request.urlopen(f"{base_url}/api/snapshot") as resp:
                assert resp.status == 200
                snap = json.loads(resp.read().decode())
                assert "timeline" in snap["views"]
                assert snap["views"]["timeline"]["status"] == "READY"
                assert len(snap["views"]["timeline"]["events"]) == 4

                assert "replay" in snap["views"]
                assert snap["views"]["replay"]["session_id"] == sess_id
                assert snap["views"]["replay"]["cursor"] == 2
                assert snap["views"]["replay"]["live_mutation"] is False

        finally:
            server.shutdown()
            server.server_close()


class TestSnapshotAndHtmlSafety:
    """Tests confirming template rendering safety and observation authority."""

    def test_01_html_renders_replay_notice_and_controls(self) -> None:
        html_path = Path("desktop/index.html")
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        assert "HISTORICAL REPLAY — NO LIVE EXECUTION" in content
        assert "replayStep" in content
        assert "replayStepBack" in content
        assert "replaySeek" in content
        assert "replay-session-select" in content
        assert "OBSERVATION ONLY" in content
        assert "DECISION TIMELINE & SHADOW JOURNAL" in content
        assert "loadTimelineData" in content
        assert "timelineApplyFilters" in content
        assert "timelineResetFilters" in content
        assert "tl-symbol-select" in content
        assert "tl-type-select" in content

    def test_02_zero_live_mutation_contract(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)

        # Confirm ReplayState dataclass has frozen live_mutation=False
        state = controller.get_state()
        assert state.live_mutation is False

        # Confirm step forward to end cannot mutate
        controller.seek(100)
        assert controller.get_state().live_mutation is False

    def test_03_html_contains_replay_enhancements(self) -> None:
        html_path = Path("desktop/index.html")
        content = html_path.read_text(encoding="utf-8")

        # Speed controls, keyboard shortcuts, scrubber input
        assert "replay-speed-select" in content
        assert "replaySetSpeed" in content
        assert "replayScrubberInput" in content
        assert "clearReplayTimer" in content
        assert "startReplayTimer" in content
        assert "Event Payload Details" in content


class TestSessionReplayDeterministicEngineAndSafety:
    """Rigorous verification of deterministic replay, orders parsing, and safety bounds."""

    def test_01_empty_session_handling(self, tmp_path: Path) -> None:
        sessions_dir = tmp_path / "sessions"
        empty_dir = sessions_dir / "EMPTY_SESSION"
        empty_dir.mkdir(parents=True)

        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id="EMPTY_SESSION")
        controller = SessionReplayController(timeline_reader=reader, default_session_id="EMPTY_SESSION")

        state = controller.get_state()
        assert state.status == "EMPTY"
        assert state.cursor == 0
        assert state.total_events == 0
        assert controller.get_current_event() is None

        # Stepping, seeking, and resuming on empty session are safe no-ops
        s_step = controller.step()
        assert s_step.status == "EMPTY"
        assert s_step.cursor == 0

        s_back = controller.step_back()
        assert s_back.status == "EMPTY"
        assert s_back.cursor == 0

        s_seek = controller.seek(10)
        assert s_seek.status == "EMPTY"
        assert s_seek.cursor == 0

        s_res = controller.resume()
        assert s_res.status == "EMPTY"

        s_pause = controller.pause()
        assert s_pause.status == "EMPTY"

    def test_02_orders_json_parsing_and_chronological_interleaving(self, tmp_path: Path) -> None:
        sessions_dir = tmp_path / "sessions"
        sess_dir = sessions_dir / "ORDERS_TEST"
        sess_dir.mkdir(parents=True)

        # 1. Cycle record at 09:15
        with (sess_dir / "cycles.jsonl").open("w") as f:
            f.write(json.dumps({
                "cycle_id": "CYC-01",
                "timestamp": "2026-10-25T09:15:00Z",
                "symbol": "RELIANCE",
                "raw_signal": "BUY",
                "final_signal": "BUY",
                "passed": True,
            }) + "\n")

        # 2. Simulated order filled at 09:16
        with (sess_dir / "orders.json").open("w") as f:
            f.write(json.dumps([
                {
                    "order_id": "ORD-SIM-001",
                    "status": "FILLED",
                    "symbol": "RELIANCE",
                    "side": "BUY",
                    "quantity": 50,
                    "filled_price": 2450.50,
                    "executed_at": "2026-10-25T09:16:00Z",
                    "message": "Paper order filled: BUY 50 RELIANCE @ 2450.50",
                }
            ]))

        # 3. Manual review at 09:17 (in manual_review.jsonl fallback)
        with (sess_dir / "manual_review.jsonl").open("w") as f:
            f.write(json.dumps({
                "record_type": "manual_review",
                "review_id": "REV-01",
                "symbol": "RELIANCE",
                "action": "ACCEPT",
                "reviewed_at": "2026-10-25T09:17:00Z",
                "review_note": "Approved manual trade entry",
            }) + "\n")

        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id="ORDERS_TEST")
        events, meta = reader.load_session_events("ORDERS_TEST")

        assert len(events) == 3
        assert events[0].event_type == "SIGNAL_CONFIRMED"
        assert events[0].timestamp == "2026-10-25T09:15:00Z"

        assert events[1].event_type == "ORDER_FILLED"
        assert events[1].event_id == "ORD-SIM-001"
        assert events[1].source == "paper_order"
        assert events[1].timestamp == "2026-10-25T09:16:00Z"

        assert events[2].event_type == "MANUAL_REVIEW"
        assert events[2].event_id == "REV-01"
        assert events[2].timestamp == "2026-10-25T09:17:00Z"

        # Check session discovery includes orders
        discovered = reader.list_available_sessions()
        assert len(discovered) == 1
        assert discovered[0]["has_orders"] is True
        assert discovered[0]["has_cycles"] is True
        assert discovered[0]["has_reviews"] is True

    def test_03_http_replay_event_inspector_endpoints(self, mock_session_environment: tuple[Path, str]) -> None:
        sessions_dir, sess_id = mock_session_environment
        reader = HistoricalTimelineReader(sessions_dir=sessions_dir, default_session_id=sess_id)
        controller = SessionReplayController(timeline_reader=reader, default_session_id=sess_id)
        app = UnifiedDesktopApplication(timeline_reader=reader, replay_controller=controller)

        server = create_desktop_server(
            host="127.0.0.1",
            port=0,
            desktop_app=app,
            timeline_reader=reader,
            replay_controller=controller,
        )
        port = server.server_port
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{port}"

        try:
            # 1. GET /api/replay/state?include_events=true
            with urllib.request.urlopen(f"{base_url}/api/replay/state?include_events=true") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert "events" in data
                assert len(data["events"]) == 4
                assert data["total_events"] == 4

            # 2. GET /api/replay/event?cursor=1
            with urllib.request.urlopen(f"{base_url}/api/replay/event?cursor=1") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["cursor"] == 1
                assert data["event"]["event_id"] == "CYC-001"

            # 3. GET /api/replay/event?event_id=REV-TEST-001
            with urllib.request.urlopen(f"{base_url}/api/replay/event?event_id=REV-TEST-001") as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert data["event"]["event_type"] == "MANUAL_REVIEW"
                assert data["cursor"] == 2

            # 4. GET /api/replay/event?cursor=999 (out of range -> 404)
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(f"{base_url}/api/replay/event?cursor=999")
            assert exc_info.value.code == 404

            # 5. GET /api/replay/event?cursor=invalid (bad input -> 400)
            with pytest.raises(urllib.error.HTTPError) as exc_info:
                urllib.request.urlopen(f"{base_url}/api/replay/event?cursor=invalid")
            assert exc_info.value.code == 400

            # 6. POST /api/replay/select_session returns include_events=True
            req = urllib.request.Request(
                f"{base_url}/api/replay/select_session",
                data=json.dumps({"session_id": sess_id}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req) as resp:
                assert resp.status == 200
                data = json.loads(resp.read().decode())
                assert "events" in data
                assert len(data["events"]) == 4
        finally:
            server.shutdown()
            server.server_close()
