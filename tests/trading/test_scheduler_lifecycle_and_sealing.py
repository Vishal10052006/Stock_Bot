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
