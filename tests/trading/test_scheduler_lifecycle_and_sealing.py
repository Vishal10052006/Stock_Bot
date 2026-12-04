"""Regression tests for DailyObservationScheduler lifecycle, transient retry, telemetry preservation, and post-market sealing."""

from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from trading.observation.contracts import SessionQualificationStatus
from trading.observation.session_scheduler import SessionLifecycleState
from trading.observation.daily_scheduler import DailyObservationScheduler, PreflightAuditResult

IST = ZoneInfo("Asia/Kolkata")


class _FixedClock:
    def __init__(self, current: datetime) -> None:
        self._current = current

    def set_time(self, dt: datetime) -> None:
        self._current = dt

    def now(self, tz=None) -> datetime:
        if tz is not None:
            return self._current.astimezone(tz)
        return self._current


def _make_scheduler(tmp_path: Path, now_dt: datetime) -> DailyObservationScheduler:
    return DailyObservationScheduler(
        repo_root=tmp_path,
        production_dir=tmp_path / "production_observation",
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily.lock",
        pid_path=tmp_path / "daily.pid",
        telemetry_path=tmp_path / "daily_observation_telemetry.json",
        events_log_path=tmp_path / "events.jsonl",
        clock=_FixedClock(now_dt),
    )


def test_transient_ssl_blocker_retries_after_cooldown(tmp_path: Path) -> None:
    session_date = date(2026, 11, 25)
    clock = _FixedClock(datetime(2026, 11, 25, 9, 25, 0, tzinfo=IST))
    sched = _make_scheduler(tmp_path, clock.now(IST))
    sched._transient_retry_cooldown_seconds = 30.0
    s_id = sched.compute_session_id(session_date)

    sched.session_scheduler.schedule_session(session_date, session_id=s_id)
    sched.session_scheduler.record_preflight_result(
        s_id,
        passed=False,
        blockers=["Preflight check failed: Upstox API access error: _ssl.c:1063: The handshake operation timed out"],
        is_udapi1221=False,
    )

    # First check immediately after failure (< 30s) stays blocked awaiting retry cooldown
    sched._last_preflight_retry_monotonic = 1000.0
    with patch("trading.observation.daily_scheduler.time_mod.monotonic", return_value=1010.0):
        res1 = sched.evaluate_tick(max_seconds=0.1)
        assert res1["action"] == "BLOCKED_AWAITING_OPERATOR"

    # Once cooldown (>= 30s) elapses, scheduler retries execute_session automatically
    with patch("trading.observation.daily_scheduler.time_mod.monotonic", return_value=1035.0), \
         patch.object(sched, "execute_session") as mock_exec:
        mock_exec.return_value = sched.session_scheduler._sessions[s_id]
        res2 = sched.evaluate_tick(max_seconds=0.1)
        assert res2["action"] == "RESUMING_OBSERVATION"
        mock_exec.assert_called_once()


def test_udapi1221_stays_blocked_within_operator_cooldown(tmp_path: Path) -> None:
    session_date = date(2026, 11, 25)
    sched = _make_scheduler(tmp_path, datetime(2026, 11, 25, 9, 25, 0, tzinfo=IST))
    s_id = sched.compute_session_id(session_date)

    sched.session_scheduler.schedule_session(session_date, session_id=s_id)
    sched.session_scheduler.record_preflight_result(
        s_id,
        passed=False,
        blockers=["Preflight check failed: Upstox API HTTP 401 [UDAPI1221]: Static IP allowlist restriction"],
        is_udapi1221=True,
    )
    sched._last_preflight_retry_monotonic = 1000.0

    # Even after 60s (>30s transient cooldown), permanent UDAPI1221 waits for operator cooldown (300s)
    with patch("trading.observation.daily_scheduler.time_mod.monotonic", return_value=1060.0):
        res = sched.evaluate_tick(max_seconds=0.1)
        assert res["action"] == "BLOCKED_AWAITING_OPERATOR"


def test_post_market_evaluate_tick_reconciles_and_hashes_artifacts(tmp_path: Path) -> None:
    session_date = date(2026, 11, 25)
    sched = _make_scheduler(tmp_path, datetime(2026, 11, 25, 15, 35, 0, tzinfo=IST))
    s_id = sched.compute_session_id(session_date)

    # Prepare session artifacts on disk as if 5 candles were recorded mid-day before outage
    s_dir = tmp_path / "production_observation" / s_id
    s_dir.mkdir(parents=True)
    candles_bytes = b'{"symbol":"HDFCBANK"}\n{"symbol":"TCS"}\n'
    (s_dir / "observation_candles.jsonl").write_bytes(candles_bytes)
    (s_dir / "observation_ticks.jsonl").write_bytes(b'{"tick":1}\n')
    (s_dir / "recovery_state.json").write_text(
        json.dumps({
            "accepted_ticks_count": 42,
            "total_completed_candles": 2,
            "completed_candles_by_symbol": {"HDFCBANK": 1, "TCS": 1},
        }),
        encoding="utf-8",
    )

    sched.session_scheduler.schedule_session(session_date, session_id=s_id, expected_bars=375)
    sched.session_scheduler.transition_to_state(
        s_id,
        SessionLifecycleState.DEGRADED,
        reason="Disconnected mid-session",
        received_bars=2,
    )

    res = sched.evaluate_tick()
    assert res["action"] == "POST_MARKET_RECONCILED"
    assert res["active_session"]["lifecycle_state"] == SessionLifecycleState.INCOMPLETE.value
    assert res["active_session"]["received_bars"] == 2

    # Ledger must have genuine SHA-256 digests, never raw labels
    ledger_rec = next(s for s in sched.ledger.sessions if s.session_id == s_id)
    expected_sha = hashlib.sha256(candles_bytes).hexdigest()
    assert ledger_rec.evidence_artifacts[str(s_dir / "observation_candles.jsonl")] == expected_sha

    # Telemetry must preserve disk candle counts and accepted ticks instead of zeroing
    tel = json.loads((tmp_path / "daily_observation_telemetry.json").read_text(encoding="utf-8"))
    assert tel["candle_counts_by_symbol"]["HDFCBANK"] == 1
    assert tel["candle_counts_by_symbol"]["TCS"] == 1
    assert tel["raw_accepted_tick_count"] == 42


def test_reconcile_rolls_up_c9_signals_and_syncs_isolated_shadow_ledger(tmp_path: Path) -> None:
    session_date = date(2026, 12, 3)
    shadow_dir = tmp_path / "shadow"
    sched = DailyObservationScheduler(
        repo_root=tmp_path,
        production_dir=tmp_path / "production_observation",
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily.lock",
        pid_path=tmp_path / "daily.pid",
        telemetry_path=tmp_path / "daily_observation_telemetry.json",
        events_log_path=tmp_path / "events.jsonl",
        shadow_dir=shadow_dir,
        clock=_FixedClock(datetime(2026, 12, 3, 15, 35, 0, tzinfo=IST)),
    )
    s_id = sched.compute_session_id(session_date)
    s_dir = tmp_path / "production_observation" / s_id
    s_dir.mkdir(parents=True)

    (s_dir / "observation_candles.jsonl").write_text('{"symbol":"HDFCBANK"}\n', encoding="utf-8")
    (s_dir / "observation_ticks.jsonl").write_text('{"tick":1}\n', encoding="utf-8")
    (s_dir / "candidate_parity_records.jsonl").write_text(
        json.dumps({
            "decision_id": "DEC-C9-001",
            "symbol": "HDFCBANK",
            "source_candle_timestamp": "2026-12-03T11:15:00+05:30",
            "candidate_outcomes": {
                "C5": {"is_eligible": True, "direction": "LONG", "entry": 1650.0, "stop_loss": 1640.0, "target": 1670.0, "risk_reward": 2.0},
                "C6": {"is_eligible": True, "direction": "LONG", "entry": 1650.0, "stop_loss": 1640.0, "target": 1670.0, "risk_reward": 2.0},
                "C9": {"is_eligible": True, "direction": "LONG", "entry": 1650.0, "stop_loss": 1640.0, "target": 1670.0, "risk_reward": 2.0},
            },
        }) + "\n",
        encoding="utf-8",
    )
    (s_dir / "canonical_decisions.jsonl").write_text(
        json.dumps({"decision_id": "DEC-C9-001", "symbol": "HDFCBANK", "is_actionable": False, "decision_status": "NO_TRADE"}) + "\n"
        + json.dumps({"decision_id": "DEC-TCS-002", "symbol": "TCS", "is_actionable": False, "decision_status": "BLOCKED"}) + "\n",
        encoding="utf-8",
    )

    sched.session_scheduler.schedule_session(session_date, session_id=s_id, expected_bars=825)
    sched.session_scheduler.transition_to_state(
        s_id,
        SessionLifecycleState.ACTIVE_OBSERVATION,
        reason="Active test",
        received_bars=804,
    )
    (s_dir / "recovery_state.json").write_text(json.dumps({"accepted_ticks_count": 100, "total_completed_candles": 804}), encoding="utf-8")

    sched.reconcile_and_seal_session(session_date, session_id=s_id, enforce_market_close=True)

    ledger_rec = next(s for s in sched.ledger.sessions if s.session_id == s_id)
    assert ledger_rec.risk_approvals_count == 1
    assert ledger_rec.risk_rejections_count == 1
    assert ledger_rec.paper_lifecycle_events_count == 3

    c9_shadow = json.loads((shadow_dir / "c9_shadow_ledger.json").read_text(encoding="utf-8"))
    assert c9_shadow["prospective_session_count"] == 1
    assert c9_shadow["prospective_trade_count"] == 1
    assert c9_shadow["orders"][0]["decision_id"] == "DEC-C9-001"


def test_execute_session_live_loop_refreshes_status_with_as_dict(tmp_path: Path) -> None:
    session_date = date(2026, 12, 4)
    clock = _FixedClock(datetime(2026, 12, 4, 9, 15, 0, tzinfo=IST))

    class _FakeWs:
        def settimeout(self, timeout: float) -> None:
            return None

        def recv(self):
            clock.set_time(datetime(2026, 12, 4, 15, 31, 0, tzinfo=IST))
            raise TimeoutError("no frame")

        def close(self) -> None:
            return None

    class _FakeFeed:
        connected = True
        _ws = _FakeWs()
        _stopping = False

        def subscribe(self, symbols) -> None:
            return None

        def connect(self) -> None:
            return None

    sched = DailyObservationScheduler(
        repo_root=tmp_path,
        production_dir=tmp_path / "production_observation",
        storage_path=tmp_path / "scheduler_state.json",
        ledger_path=tmp_path / "session_evidence_ledger.jsonl",
        incidents_path=tmp_path / "operational_incidents.json",
        status_path=tmp_path / "daily_observation_status.json",
        lock_path=tmp_path / "daily.lock",
        pid_path=tmp_path / "daily.pid",
        telemetry_path=tmp_path / "daily_observation_telemetry.json",
        events_log_path=tmp_path / "events.jsonl",
        shadow_dir=tmp_path / "shadow",
        feed_factory=lambda: _FakeFeed(),
        clock=clock,
    )
    sched._is_locked = True
    s_id = sched.compute_session_id(session_date)

    with patch.object(
        sched,
        "run_preflight",
        return_value=PreflightAuditResult(
            target_date=session_date.isoformat(),
            session_id=s_id,
            evaluated_at=clock.now(IST).isoformat(),
            passed=True,
            blockers=(),
            warnings=(),
            details={"broker_locked": True, "outbound_ip": "127.0.0.1"},
        ),
    ):
        rec = sched.execute_session(
            session_date,
            session_id=s_id,
            cycles_count=1,
            cycle_interval_seconds=0.0,
            enforce_market_close=True,
            max_bars=825,
        )

    assert rec.session_id == s_id
    status_doc = json.loads((tmp_path / "daily_observation_status.json").read_text(encoding="utf-8"))
    assert status_doc["status"] == "ACTIVE"
    assert status_doc["active_session"]["session_id"] == s_id
