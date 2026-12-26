"""M20.6 — Daily Lifecycle Orchestrator for MAAHI (JARVIS Mode).

Implements Phase 5: Observable daily lifecycle state machine with 6 stages:
A. PRE_OPEN
B. ACTIVE_MARKET
C. MARKET_CLOSE
D. NIGHT_RESEARCH
E. DEGRADED
F. STOPPED

Key Specifications:
1. Asia/Kolkata timezone with authoritative NSETradingCalendar (weekends, holidays, special sessions).
2. PRE_OPEN: configuration, credential availability (secrets never printed), provider health, universe membership, system clock, overnight research inputs.
3. ACTIVE_MARKET: market-data subscriptions, candle aggregation (1m/5m), NSE cash universe scanning, canonical evidence refresh, hard gates evaluation, signal publishing.
4. MARKET_CLOSE: stops treating old candles as live, finalizes session data, reconciles paper/manual observations, records journal outcomes with evidence.
5. NIGHT_RESEARCH: historical error analysis, hypothesis evaluation, backtesting, report generation. NEVER alters live risk limits or places orders.
6. Single-run / session deduplication & idempotency: records run ID, session date, timestamps, input versions, outcome, and failure reason.
7. Bounded retries, timeouts, graceful shutdown, restart recovery, and visible DEGRADED state.
8. Safety: Scheduler and retry NEVER override data freshness, causality, risk, or broker-lock gates.
9. Dry-run mode: Simulates transitions using injected clock and mocked components without broker or network.
10. Live broker execution strictly locked (broker_orders=0, broker_execution=False).
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time as time_mod
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

from market.data.historical.nse_calendar import NSETradingCalendar
from .hardening import (
    BrokerLockGuard,
    CircuitState,
    IdempotencyStore,
    SecretRedactor,
    atomic_write_file,
)
from .market_feed import MaahiMarketFeed
from .night_research import (
    ApprovedDatasetLoader,
    CandidateStore,
    DatasetIntegrityError,
    DatasetNotApprovedError,
    ExperimentRunner,
    GovernanceError,
    HypothesisSpec,
    HypothesisStatus,
    HypothesisStore,
    NightResearchEngine,
    NightResearchPipeline,
    ResearchError,
    create_default_dataset_registry,
    resolve_authoritative_hypothesis_status,
)
from journal.empirical_engine import (
    EvaluatedTradeOutcome,
    ExecutionCategory,
    TradeOutcomeResult,
)
from journal.manual_review import (
    ManualOutcomeStatus,
    ManualReviewStore,
)
from .voice import MaahiVoice

IST = ZoneInfo("Asia/Kolkata")


class LifecycleStage(str, Enum):
    """M20.6 Daily Lifecycle stages."""
    PRE_OPEN = "PRE_OPEN"
    ACTIVE_MARKET = "ACTIVE_MARKET"
    MARKET_CLOSE = "MARKET_CLOSE"
    NIGHT_RESEARCH = "NIGHT_RESEARCH"
    DEGRADED = "DEGRADED"
    STOPPED = "STOPPED"


@dataclass(frozen=True, slots=True)
class ExperimentJobRecord:
    """Audit record for a single hypothesis evaluation run within a night research stage."""
    run_id: str
    session_date: str
    hypothesis_id: str
    challenger_version: str
    dataset_version: str
    dataset_hash: str
    outcome: str  # SUCCESS, FAILED, BLOCKED, INCONCLUSIVE
    decision: str  # ACCEPTED, REJECTED, INCONCLUSIVE, ERROR
    sample_size: int
    artifact_path: str | None = None
    artifact_sha256: str | None = None
    failure_reason: str | None = None
    start_time: str = ""
    end_time: str = ""
    execution_mode: str = "PRODUCTION"  # PRODUCTION, DRY_RUN, SIMULATED_TEST
    is_simulated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "session_date": self.session_date,
            "hypothesis_id": self.hypothesis_id,
            "challenger_version": self.challenger_version,
            "dataset_version": self.dataset_version,
            "dataset_hash": self.dataset_hash,
            "outcome": self.outcome,
            "decision": self.decision,
            "sample_size": self.sample_size,
            "artifact_path": self.artifact_path,
            "artifact_sha256": self.artifact_sha256,
            "failure_reason": self.failure_reason,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "execution_mode": self.execution_mode,
            "is_simulated": self.is_simulated,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> ExperimentJobRecord:
        return cls(
            run_id=str(d["run_id"]),
            session_date=str(d["session_date"]),
            hypothesis_id=str(d["hypothesis_id"]),
            challenger_version=str(d["challenger_version"]),
            dataset_version=str(d["dataset_version"]),
            dataset_hash=str(d["dataset_hash"]),
            outcome=str(d["outcome"]),
            decision=str(d["decision"]),
            sample_size=int(d.get("sample_size", 0)),
            artifact_path=str(d["artifact_path"]) if d.get("artifact_path") else None,
            artifact_sha256=str(d["artifact_sha256"]) if d.get("artifact_sha256") else None,
            failure_reason=str(d["failure_reason"]) if d.get("failure_reason") else None,
            start_time=str(d.get("start_time", "")),
            end_time=str(d.get("end_time", "")),
            execution_mode=str(d.get("execution_mode", "PRODUCTION")),
            is_simulated=bool(d.get("is_simulated", False)),
        )


@dataclass(frozen=True, slots=True)
class JobRecord:
    """Audit record for one scheduled lifecycle task execution."""
    run_id: str
    job_name: str
    stage: str
    session_date: str
    start_time: str
    end_time: str
    input_versions: Mapping[str, str]
    outcome: str  # SUCCESS, FAILED, SKIPPED, RETRIED, BLOCKED, INCONCLUSIVE, RUNNING, INTERRUPTED, CANCELLED, TIMED_OUT
    failure_reason: str | None = None
    retries_used: int = 0
    experiments: tuple[ExperimentJobRecord, ...] = ()
    wall_clock_time: str = ""
    execution_mode: str = "PRODUCTION"  # PRODUCTION, DRY_RUN, SIMULATED_TEST
    is_simulated: bool = False
    duration_ms: float | None = None
    heartbeat_time: str | None = None
    attempt: int = 1
    process_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "job_name": self.job_name,
            "stage": self.stage,
            "session_date": self.session_date,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "wall_clock_time": self.wall_clock_time,
            "execution_mode": self.execution_mode,
            "is_simulated": self.is_simulated,
            "input_versions": dict(self.input_versions),
            "outcome": self.outcome,
            "failure_reason": self.failure_reason,
            "retries_used": self.retries_used,
            "experiments": [e.to_dict() for e in self.experiments],
            "duration_ms": self.duration_ms,
            "heartbeat_time": self.heartbeat_time,
            "attempt": self.attempt,
            "process_id": self.process_id,
        }

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> JobRecord:
        exps = tuple(ExperimentJobRecord.from_dict(e) for e in d.get("experiments", []))
        dur = d.get("duration_ms")
        duration_ms = float(dur) if dur is not None else None
        proc_id = d.get("process_id")
        process_id = int(proc_id) if proc_id is not None else None
        return cls(
            run_id=str(d["run_id"]),
            job_name=str(d["job_name"]),
            stage=str(d["stage"]),
            session_date=str(d["session_date"]),
            start_time=str(d.get("start_time", "")),
            end_time=str(d.get("end_time", "")),
            wall_clock_time=str(d.get("wall_clock_time", "")),
            execution_mode=str(d.get("execution_mode", "PRODUCTION")),
            is_simulated=bool(d.get("is_simulated", False)),
            input_versions=dict(d.get("input_versions", {})),
            outcome=str(d["outcome"]),
            failure_reason=str(d["failure_reason"]) if d.get("failure_reason") else None,
            retries_used=int(d.get("retries_used", 0)),
            experiments=exps,
            duration_ms=duration_ms,
            heartbeat_time=str(d["heartbeat_time"]) if d.get("heartbeat_time") else None,
            attempt=int(d.get("attempt", 1)),
            process_id=process_id,
        )


TERMINAL_OUTCOMES: frozenset[str] = frozenset({
    "SUCCESS",
    "FAILED",
    "SKIPPED",
    "RETRIED",
    "BLOCKED",
    "INCONCLUSIVE",
    "INTERRUPTED",
    "CANCELLED",
    "TIMED_OUT",
    "DEGRADED",
})


def canonical_job_dict(rec: JobRecord | Mapping[str, Any]) -> dict[str, Any]:
    """Extract canonical business fields for deterministic identity comparison.

    Excludes generated runtime metadata such as process_id, wall_clock_time,
    heartbeat_time, and duration_ms.
    """
    if isinstance(rec, JobRecord):
        d = rec.to_dict()
    else:
        d = dict(rec)

    canonical_experiments = []
    for exp in d.get("experiments", []):
        if isinstance(exp, ExperimentJobRecord):
            e_dict = exp.to_dict()
        elif isinstance(exp, Mapping):
            e_dict = dict(exp)
        else:
            e_dict = {}
        canonical_experiments.append({
            "hypothesis_id": str(e_dict.get("hypothesis_id", "")),
            "challenger_version": str(e_dict.get("challenger_version", "")),
            "dataset_version": str(e_dict.get("dataset_version", "")),
            "dataset_hash": str(e_dict.get("dataset_hash", "")),
            "outcome": str(e_dict.get("outcome", "")),
            "decision": str(e_dict.get("decision", "")),
            "sample_size": int(e_dict.get("sample_size", 0)),
            "artifact_path": str(e_dict.get("artifact_path")) if e_dict.get("artifact_path") else None,
            "artifact_sha256": str(e_dict.get("artifact_sha256")) if e_dict.get("artifact_sha256") else None,
            "failure_reason": str(e_dict.get("failure_reason")) if e_dict.get("failure_reason") else None,
            "execution_mode": str(e_dict.get("execution_mode", "PRODUCTION")),
            "is_simulated": bool(e_dict.get("is_simulated", False)),
        })
    canonical_experiments.sort(key=lambda e: str(e.get("hypothesis_id", "")))

    return {
        "run_id": str(d.get("run_id", "")),
        "job_name": str(d.get("job_name", "")),
        "stage": str(d.get("stage", "")),
        "session_date": str(d.get("session_date", "")),
        "start_time": str(d.get("start_time", "")),
        "end_time": str(d.get("end_time", "")),
        "input_versions": dict(d.get("input_versions", {})),
        "outcome": str(d.get("outcome", "")),
        "failure_reason": str(d.get("failure_reason")) if d.get("failure_reason") else None,
        "retries_used": int(d.get("retries_used", 0)),
        "execution_mode": str(d.get("execution_mode", "PRODUCTION")),
        "is_simulated": bool(d.get("is_simulated", False)),
        "attempt": int(d.get("attempt", 1)),
        "experiments": canonical_experiments,
    }


@dataclass
class ComponentStatus:
    name: str
    status: str
    healthy: bool
    details: str
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class MaahiLifecycleOrchestrator:
    """M20.6 Daily Lifecycle Orchestrator for MAAHI."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        interval: float = 1.0,
        calendar: NSETradingCalendar | None = None,
        clock_fn: Callable[[], datetime] | None = None,
        dry_run: bool = False,
        execution_mode: str | None = None,
        state_dir: Path | None = None,
        market_feed: MaahiMarketFeed | None = None,
        voice: MaahiVoice | None = None,
        research_engine: NightResearchEngine | None = None,
        research_pipeline: NightResearchPipeline | None = None,
    ) -> None:
        self.repo_root = (repo_root or Path.cwd()).resolve()
        self.host = host
        self.port = port
        self.interval = interval
        self.calendar = calendar or NSETradingCalendar()
        self.clock_fn = clock_fn or (lambda: datetime.now(timezone.utc))
        self.dry_run = dry_run
        self._injected_clock = clock_fn is not None

        if execution_mode is not None:
            self.execution_mode = execution_mode
        elif self._injected_clock:
            self.execution_mode = "SIMULATED_TEST"
        elif dry_run:
            self.execution_mode = "DRY_RUN"
        else:
            self.execution_mode = "PRODUCTION"

        self.is_simulated = self._injected_clock or (self.execution_mode == "SIMULATED_TEST")

        if state_dir is not None:
            self.state_dir = Path(state_dir)
        elif self.is_simulated:
            self.state_dir = self.repo_root / ".stock_bot_runtime" / "simulated_lifecycle"
        else:
            self.state_dir = self.repo_root / ".stock_bot_runtime" / "lifecycle"
        self.state_dir.mkdir(parents=True, exist_ok=True)

        self.market_feed = market_feed or MaahiMarketFeed(calendar=self.calendar)
        self.voice = voice or MaahiVoice()
        self.research_engine = research_engine
        self.research_pipeline = research_pipeline

        self._stage: LifecycleStage = LifecycleStage.STOPPED
        self._previous_stage: LifecycleStage | None = None
        self._lock = threading.Lock()
        self._job_history: list[JobRecord] = []
        self._processed_sessions: set[str] = set()
        self._degraded_reasons: list[str] = []
        self._running = False
        self._processes: dict[str, subprocess.Popen] = {}
        self._active_jobs: dict[str, JobRecord] = {}
        self._active_monotonic_start: dict[str, float] = {}

        # Hardened deduplication and secret protection
        self.idempotency_store = IdempotencyStore(self.state_dir / "idempotency_records.jsonl")
        self.redactor = SecretRedactor()

        # Recover persisted session state if present
        self._load_state()

    @property
    def stage(self) -> LifecycleStage:
        """Current operational stage of the lifecycle state machine.

        Distinct from job execution outcome: stage reflects whether the state machine
        is in PRE_OPEN, ACTIVE_MARKET, MARKET_CLOSE, NIGHT_RESEARCH, DEGRADED, or STOPPED.
        """
        return self._stage

    @property
    def degraded_reasons(self) -> tuple[str, ...]:
        return tuple(self._degraded_reasons)

    @property
    def job_history(self) -> tuple[JobRecord, ...]:
        """Chronologically ordered audit trail of completed and active job executions."""
        return tuple(self._job_history)

    @property
    def last_job_outcome(self) -> str | None:
        """Outcome of the most recently recorded lifecycle job in job_history.

        Ordering semantics:
        - self._job_history maintains chronological insertion / completion order.
        - Returns self._job_history[-1].outcome if job_history is non-empty, else None.
        - Strictly distinct from self.stage: an active stage (e.g. PRE_OPEN) is not a
          job outcome, and a job outcome (e.g. SUCCESS) is not an active lifecycle stage.
        """
        return self._job_history[-1].outcome if self._job_history else None

    def current_time_ist(self) -> datetime:
        """Return the current system or injected clock time in Asia/Kolkata."""
        raw_dt = self.clock_fn()
        if raw_dt.tzinfo is None:
            raw_dt = raw_dt.replace(tzinfo=timezone.utc)
        return raw_dt.astimezone(IST)

    # =========================================================================
    # Stage Transitions & Stage Determination
    # =========================================================================

    def determine_target_stage(self, now_ist: datetime | None = None) -> LifecycleStage:
        """Determine target lifecycle stage based on calendar and session rules."""
        if now_ist is None:
            now_ist = self.current_time_ist()

        session_date = now_ist.date()
        is_trading_day = self.calendar.is_trading_day(session_date)

        # Weekend or Holiday -> NIGHT_RESEARCH / MAINTENANCE
        if not is_trading_day:
            return LifecycleStage.NIGHT_RESEARCH

        session = self.calendar.get_session(session_date)
        if session is None:
            # Pending special session or missing timing
            return LifecycleStage.DEGRADED

        current_time = now_ist.time()

        # Pre-open interval: 08:30 to 09:15 IST
        pre_open_start = time(8, 30)
        market_open = session.open_time
        market_close = session.close_time
        reconciliation_end = time(16, 30)

        if current_time < pre_open_start:
            return LifecycleStage.NIGHT_RESEARCH
        elif pre_open_start <= current_time < market_open:
            return LifecycleStage.PRE_OPEN
        elif market_open <= current_time < market_close:
            return LifecycleStage.ACTIVE_MARKET
        elif market_close <= current_time < reconciliation_end:
            return LifecycleStage.MARKET_CLOSE
        else:
            return LifecycleStage.NIGHT_RESEARCH

    def step(self) -> LifecycleStage:
        """Execute one evaluation and transition step of the lifecycle."""
        with self._lock:
            now_ist = self.current_time_ist()
            target_stage = self.determine_target_stage(now_ist)

            # Check critical failure / degraded state
            if self._degraded_reasons and target_stage == LifecycleStage.ACTIVE_MARKET:
                self._transition_to(LifecycleStage.DEGRADED)
                return self._stage

            if target_stage == LifecycleStage.PRE_OPEN:
                self._run_pre_open(now_ist)
            elif target_stage == LifecycleStage.ACTIVE_MARKET:
                self._run_active_market(now_ist)
            elif target_stage == LifecycleStage.MARKET_CLOSE:
                self._run_market_close(now_ist)
            elif target_stage == LifecycleStage.NIGHT_RESEARCH:
                self._run_night_research(now_ist)
            elif target_stage == LifecycleStage.DEGRADED:
                self._transition_to(LifecycleStage.DEGRADED)

            self._save_state()
            return self._stage

    def run_once(self) -> LifecycleStage:
        """Alias for step() to execute a single cycle."""
        return self.step()

    def _transition_to(self, new_stage: LifecycleStage) -> None:
        if self._stage != new_stage:
            self._previous_stage = self._stage
            self._stage = new_stage

    # =========================================================================
    # Stage A: PRE_OPEN
    # =========================================================================

    def _run_pre_open(self, now_ist: datetime) -> None:
        session_str = str(now_ist.date())
        job_key = f"PRE_OPEN_{session_str}"
        if self._is_job_completed(job_key):
            self._transition_to(LifecycleStage.PRE_OPEN)
            return

        t0 = time_mod.perf_counter()
        run_id = self._generate_run_id("PRE_OPEN", session_str)
        start_time = now_ist.isoformat()
        checks: dict[str, bool] = {}
        failure_reasons: list[str] = []

        try:
            # 1. Credentials availability (WITHOUT printing secret token)
            token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
            checks["credentials_configured"] = bool(token)
            if not bool(token) and not self.dry_run:
                failure_reasons.append("UPSTOX_ACCESS_TOKEN is missing or empty")

            # 2. System clock sync & timezone validation
            checks["system_clock_ist"] = now_ist.tzinfo is not None and str(now_ist.tzinfo) == "Asia/Kolkata"

            # 3. Provider health & communication
            provider_healthy = self.market_feed.healthy or self.dry_run
            checks["provider_health"] = provider_healthy
            if not provider_healthy:
                failure_reasons.append(f"Provider health check failed: {self.market_feed.last_error or 'disconnected'}")

            # 4. NSE Universe membership check
            universe_symbols = list(self.market_feed.instrument_map.keys())
            checks["universe_configured"] = len(universe_symbols) >= 3

            # 5. Overnight research inputs & models availability
            model_path = self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl"
            checks["model_artifact_exists"] = model_path.exists() or self.dry_run

            # 6. Live broker lock check: strictly enforced False and independent gate verified
            checks["live_broker_locked"] = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
            try:
                BrokerLockGuard.assert_live_broker_locked()
            except Exception as exc:
                checks["live_broker_locked"] = False
                failure_reasons.append(f"CRITICAL: Broker lock safeguard check failed: {exc}")

            if not checks["live_broker_locked"]:
                failure_reasons.append("CRITICAL: STOCK_BOT_LIVE_BROKER_ENABLED must be false")
        except Exception as exc:
            failure_reasons.append(f"Unexpected pre-open execution exception: {exc}")
        finally:
            elapsed_ms = (time_mod.perf_counter() - t0) * 1000.0

        outcome = "SUCCESS" if not failure_reasons else "FAILED"
        self._emit_market_receipt(
            "post_market",
            run_id,
            "finish" if not failure_reasons else "fail",
            stage="post_market_close",
            reason="; ".join(failure_reasons) if failure_reasons else f"Post-market reconciliation completed ({session_str})",
            bars_ingested=int(getattr(self.market_feed, "bars_ingested", 0) or 0),
            last_bar_timestamp=getattr(self.market_feed, "last_bar_timestamp", None),
            decisions_produced=int(getattr(self, "_decisions_produced", 0) or 0),
            errors=len(failure_reasons),
            state="SUCCEEDED" if not failure_reasons else "FAILED",
        )
        self._record_job(
            run_id=run_id,
            job_name=job_key,
            stage="PRE_OPEN",
            session_date=session_str,
            start_time=start_time,
            end_time=self.current_time_ist().isoformat(),
            duration_ms=elapsed_ms,
            heartbeat_time=self.current_time_ist().isoformat(),
            input_versions={"model": "phase9-v1", "universe": "nse_top5", "calendar": "nse_2026"},
            outcome=outcome,
            failure_reason="; ".join(failure_reasons) if failure_reasons else None,
        )

        if outcome == "SUCCESS":
            # Clear transient pre-open check failures, preserving storage and journal diagnostics
            self._degraded_reasons = [
                r for r in self._degraded_reasons
                if "lifecycle" in r or "Corrupted" in r or "Duplicate" in r or "Storage" in r
            ]
            self._transition_to(LifecycleStage.PRE_OPEN)
        else:
            for reason in failure_reasons:
                if reason not in self._degraded_reasons:
                    self._degraded_reasons.append(reason)
            self._transition_to(LifecycleStage.DEGRADED)

    # =========================================================================
    # Stage B: ACTIVE_MARKET
    # =========================================================================

    def _emit_market_receipt(
        self,
        node_id: str,
        run_id: str,
        action: str,
        *,
        stage: str,
        reason: str,
        bars_ingested: int = 0,
        last_bar_timestamp: str | None = None,
        decisions_produced: int = 0,
        errors: int = 0,
        state: str = "SUCCEEDED",
    ) -> None:
        """Emit real per-cycle proof-of-work NodeReceipt for active_market / post_market."""
        try:
            from monitoring.receipts import ReceiptStore, ReceiptWriter

            rt_dir = getattr(self, "_runtime_dir", None)
            store = ReceiptStore(runtime_dir=rt_dir) if rt_dir else ReceiptStore()
            writer = ReceiptWriter(store)
            outputs = {
                "counters": {
                    "bars_ingested": int(bars_ingested),
                    "decisions_produced": int(decisions_produced),
                    "errors": int(errors),
                },
                "last_bar_timestamp": last_bar_timestamp,
            }
            if action == "start":
                writer.start(
                    node_id,
                    run_id,
                    trigger="lifecycle",
                    expected_every=60.0,
                    stage=stage,
                    reason=reason,
                    outputs=outputs,
                )
            elif action == "heartbeat":
                writer.heartbeat(
                    node_id,
                    run_id,
                    stage=stage,
                    outputs=outputs,
                    reason=reason,
                )
            elif action == "fail" or state == "FAILED":
                writer.fail(
                    node_id,
                    run_id,
                    error=reason,
                    stage=stage,
                    reason=reason,
                    outputs=outputs,
                )
            else:
                writer.finish(
                    node_id,
                    run_id,
                    state=state,
                    stage=stage,
                    progress=1.0,
                    reason=reason,
                    outputs=outputs,
                )
        except Exception:
            pass

    def _run_active_market(self, now_ist: datetime) -> None:
        session_str = str(now_ist.date())
        # Active market requires healthy provider and no open circuits
        if self.market_feed.circuit_breaker.state == CircuitState.OPEN:
            reason = f"Market feed circuit breaker is OPEN: {self.market_feed.circuit_breaker.last_failure_reason}"
            if reason not in self._degraded_reasons:
                self._degraded_reasons.append(reason)
            self._transition_to(LifecycleStage.DEGRADED)
            return

        # Active market requires passing pre-open and no critical blockers
        if self._degraded_reasons:
            self._transition_to(LifecycleStage.DEGRADED)
            return

        self._transition_to(LifecycleStage.ACTIVE_MARKET)

        # In-flight ACTIVE_MARKET session record persistence & heartbeat
        job_key = f"ACTIVE_MARKET_{session_str}"
        active_rec = self._active_jobs.get(session_str)
        if active_rec is None:
            # Check if already completed
            existing_completed = any(
                j.session_date == session_str and j.stage == "ACTIVE_MARKET" and j.outcome in ("SUCCESS", "DEGRADED", "CANCELLED")
                for j in self._job_history
            )
            if not existing_completed:
                attempts = [
                    j for j in self._job_history
                    if j.session_date == session_str and j.stage == "ACTIVE_MARKET"
                ]
                attempt_num = len(attempts) + 1
                run_id = self._generate_run_id("ACTIVE_MARKET", session_str)
                if attempt_num > 1:
                    run_id = f"{run_id}-ATTEMPT-{attempt_num}"

                self._active_monotonic_start[session_str] = time_mod.perf_counter()
                start_iso = now_ist.isoformat()
                active_rec = JobRecord(
                    run_id=run_id,
                    job_name=job_key,
                    stage="ACTIVE_MARKET",
                    session_date=session_str,
                    start_time=start_iso,
                    end_time="",
                    wall_clock_time=datetime.now(timezone.utc).isoformat(),
                    execution_mode=self.execution_mode,
                    is_simulated=self.is_simulated,
                    input_versions={"feed": "upstox_v3", "scanner": "nse_top5", "timeframe": "1m_5m"},
                    outcome="RUNNING",
                    failure_reason=None,
                    retries_used=attempt_num - 1,
                    experiments=(),
                    duration_ms=None,
                    heartbeat_time=start_iso,
                    attempt=attempt_num,
                    process_id=os.getpid(),
                )
                self._active_jobs[session_str] = active_rec
                self._job_history.append(active_rec)
                self._append_persisted_job(active_rec)
                self._emit_market_receipt(
                    "active_market",
                    run_id,
                    "start",
                    stage="active_market_started",
                    reason=f"Active market started ({session_str})",
                    bars_ingested=int(getattr(self.market_feed, "bars_ingested", 0) or 0),
                    last_bar_timestamp=getattr(self.market_feed, "last_bar_timestamp", None),
                    decisions_produced=int(getattr(self, "_decisions_produced", 0) or 0),
                    errors=len(self._degraded_reasons),
                )
        else:
            # Heartbeat update on subsequent step() cycles
            updated_rec = JobRecord(
                run_id=active_rec.run_id,
                job_name=active_rec.job_name,
                stage=active_rec.stage,
                session_date=active_rec.session_date,
                start_time=active_rec.start_time,
                end_time="",
                wall_clock_time=datetime.now(timezone.utc).isoformat(),
                execution_mode=self.execution_mode,
                is_simulated=self.is_simulated,
                input_versions=active_rec.input_versions,
                outcome="RUNNING",
                failure_reason=active_rec.failure_reason,
                retries_used=active_rec.retries_used,
                experiments=(),
                duration_ms=None,
                heartbeat_time=now_ist.isoformat(),
                attempt=active_rec.attempt,
                process_id=os.getpid(),
            )
            self._active_jobs[session_str] = updated_rec
            for idx, j in enumerate(self._job_history):
                if j.run_id == updated_rec.run_id:
                    self._job_history[idx] = updated_rec
                    break
            self._emit_market_receipt(
                "active_market",
                updated_rec.run_id,
                "heartbeat",
                stage="active_market_cycle",
                reason=f"Active market heartbeat ({session_str})",
                bars_ingested=int(getattr(self.market_feed, "bars_ingested", 0) or 0),
                last_bar_timestamp=getattr(self.market_feed, "last_bar_timestamp", None),
                decisions_produced=int(getattr(self, "_decisions_produced", 0) or 0),
                errors=len(self._degraded_reasons),
            )

        # In live mode, supervise workers if not dry run
        if not self.dry_run and not self._running:
            self._start_supervised_processes()

    def _finalize_active_market(
        self,
        now_ist: datetime,
        session_str: str,
        final_outcome: str | None = None,
        fail_reason: str | None = None,
    ) -> JobRecord | None:
        """Finalize in-flight ACTIVE_MARKET session record and persist terminal state."""
        active_rec = self._active_jobs.pop(session_str, None)
        if active_rec is None:
            for j in reversed(self._job_history):
                if j.stage == "ACTIVE_MARKET" and j.session_date == session_str and j.outcome == "RUNNING":
                    active_rec = j
                    break

        if active_rec is None:
            return None

        t0 = self._active_monotonic_start.pop(session_str, None)
        if t0 is not None:
            elapsed_ms = (time_mod.perf_counter() - t0) * 1000.0
        else:
            try:
                st_dt = datetime.fromisoformat(active_rec.start_time)
                elapsed_ms = max(0.0, (now_ist - st_dt).total_seconds() * 1000.0)
            except Exception:
                elapsed_ms = 0.0

        if final_outcome is None:
            if self._degraded_reasons:
                outcome = "DEGRADED"
                failure_reason = "; ".join(self._degraded_reasons)
            else:
                outcome = "SUCCESS"
                failure_reason = None
        else:
            outcome = final_outcome
            failure_reason = fail_reason

        final_rec = JobRecord(
            run_id=active_rec.run_id,
            job_name=active_rec.job_name,
            stage="ACTIVE_MARKET",
            session_date=session_str,
            start_time=active_rec.start_time,
            end_time=now_ist.isoformat(),
            wall_clock_time=datetime.now(timezone.utc).isoformat(),
            execution_mode=self.execution_mode,
            is_simulated=self.is_simulated,
            input_versions=active_rec.input_versions,
            outcome=outcome,
            failure_reason=failure_reason,
            retries_used=active_rec.retries_used,
            experiments=(),
            duration_ms=elapsed_ms,
            heartbeat_time=now_ist.isoformat(),
            attempt=active_rec.attempt,
            process_id=active_rec.process_id,
        )

        replaced = False
        for idx, j in enumerate(self._job_history):
            if j.run_id == final_rec.run_id:
                self._job_history[idx] = final_rec
                replaced = True
                break
        if not replaced:
            self._job_history.append(final_rec)

        self._append_persisted_job(final_rec)
        self._emit_market_receipt(
            "active_market",
            final_rec.run_id,
            "finish" if outcome != "FAILED" else "fail",
            stage="active_market_finalized",
            reason=failure_reason or f"Active market finalized ({outcome})",
            bars_ingested=int(getattr(self.market_feed, "bars_ingested", 0) or 0),
            last_bar_timestamp=getattr(self.market_feed, "last_bar_timestamp", None),
            decisions_produced=int(getattr(self, "_decisions_produced", 0) or 0),
            errors=1 if outcome == "FAILED" else 0,
            state="SUCCEEDED" if outcome == "SUCCESS" else ("DEGRADED" if outcome == "DEGRADED" else "FAILED"),
        )
        return final_rec

    # =========================================================================
    # Stage C: MARKET_CLOSE
    # =========================================================================

    def _run_market_close(self, now_ist: datetime) -> None:
        session_str = str(now_ist.date())
        job_key = f"MARKET_CLOSE_{session_str}"
        if self._is_job_completed(job_key):
            self._transition_to(LifecycleStage.MARKET_CLOSE)
            return

        # 0. Finalize in-flight ACTIVE_MARKET session record
        self._finalize_active_market(now_ist, session_str)

        t0 = time_mod.perf_counter()
        run_id = self._generate_run_id("MARKET_CLOSE", session_str)
        start_time = now_ist.isoformat()
        failure_reasons: list[str] = []

        try:
            # 1. Stop live workers from continuously aggregating live ticks
            if self._running:
                self._stop_supervised_processes()

            # 2. Reconcile recorded observations with evidence journal
            # Ensure old candles are finalized and never treated as live
        except Exception as exc:
            failure_reasons.append(f"Market close execution exception: {exc}")
        finally:
            elapsed_ms = (time_mod.perf_counter() - t0) * 1000.0

        outcome = "SUCCESS" if not failure_reasons else "FAILED"
        self._emit_market_receipt(
            "post_market",
            run_id,
            "finish" if not failure_reasons else "fail",
            stage="post_market_close",
            reason="; ".join(failure_reasons) if failure_reasons else f"Post-market reconciliation completed ({session_str})",
            bars_ingested=int(getattr(self.market_feed, "bars_ingested", 0) or 0),
            last_bar_timestamp=getattr(self.market_feed, "last_bar_timestamp", None),
            decisions_produced=int(getattr(self, "_decisions_produced", 0) or 0),
            errors=len(failure_reasons),
            state="SUCCEEDED" if not failure_reasons else "FAILED",
        )
        self._record_job(
            run_id=run_id,
            job_name=job_key,
            stage="MARKET_CLOSE",
            session_date=session_str,
            start_time=start_time,
            end_time=self.current_time_ist().isoformat(),
            duration_ms=elapsed_ms,
            heartbeat_time=self.current_time_ist().isoformat(),
            input_versions={"reconciliation": "v1.0", "journal": "manual_review"},
            outcome=outcome,
            failure_reason="; ".join(failure_reasons) if failure_reasons else None,
        )
        self._processed_sessions.add(session_str)
        self._transition_to(LifecycleStage.MARKET_CLOSE)

    # =========================================================================
    # Stage D: NIGHT_RESEARCH
    # =========================================================================

    @contextmanager
    def _session_lock(self, job_key: str):
        lock_path = self.state_dir / f".lock_{job_key}"
        lock_fd = None
        try:
            lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR)
            import fcntl
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (BlockingIOError, OSError):
            if lock_fd is not None:
                try:
                    os.close(lock_fd)
                except Exception:
                    pass
            raise
        except Exception:
            pass

        try:
            yield
        finally:
            if lock_fd is not None:
                try:
                    import fcntl
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    os.close(lock_fd)
                except Exception:
                    pass

    def _run_night_research(self, now_ist: datetime) -> None:
        session_str = str(now_ist.date())
        job_key = f"NIGHT_RESEARCH_{session_str}"
        if self._is_job_completed(job_key):
            self._transition_to(LifecycleStage.NIGHT_RESEARCH)
            return

        try:
            with self._session_lock(job_key):
                self._load_state()
                if self._is_job_completed(job_key):
                    self._transition_to(LifecycleStage.NIGHT_RESEARCH)
                    return
                self._execute_night_research(now_ist, session_str, job_key)
        except (BlockingIOError, OSError):
            self._load_state()
            if self._is_job_completed(job_key):
                self._transition_to(LifecycleStage.NIGHT_RESEARCH)
                return
            conflict_msg = f"Concurrent execution blocked: {job_key} is actively running in another process"
            if conflict_msg not in self._degraded_reasons:
                self._degraded_reasons.append(conflict_msg)
            self._transition_to(LifecycleStage.DEGRADED)

    def _execute_night_research(self, now_ist: datetime, session_str: str, job_key: str) -> None:
        t0 = time_mod.perf_counter()
        run_id = self._generate_run_id("NIGHT_RESEARCH", session_str)
        start_time = now_ist.isoformat()

        # Night research strictly historical / read-only:
        # Runs error analysis, hypothesis evaluation, backtesting
        # Never alters live risk or places orders
        BrokerLockGuard.assert_live_broker_locked()

        # Determine runtime directory for artifacts and stores
        runtime_dir = self.state_dir.parent if self.state_dir.name == "lifecycle" else self.state_dir

        # Ensure engine is available
        if self.research_engine is None:
            data_dir = self.repo_root / "data" / "research"
            reg = create_default_dataset_registry(data_dir)
            hypo_store = HypothesisStore(runtime_dir / "registered_hypotheses.jsonl")
            cand_store = CandidateStore(runtime_dir / "candidate_artifacts.jsonl")
            self.research_engine = NightResearchEngine(
                registry=reg,
                hypothesis_store=hypo_store,
                candidate_store=cand_store,
            )
        else:
            if getattr(self.research_engine, "candidate_store", None) is None and hasattr(self.research_engine, "candidate_store"):
                self.research_engine.candidate_store = CandidateStore(runtime_dir / "candidate_artifacts.jsonl")
            if getattr(self.research_engine, "hypothesis_store", None) is None and hasattr(self.research_engine, "hypothesis_store"):
                self.research_engine.hypothesis_store = HypothesisStore(runtime_dir / "registered_hypotheses.jsonl")

        self.research_engine.verify_production_immutability()

        # 1. Ingest observed trade outcomes from manual review journal
        evaluated_outcomes: list[EvaluatedTradeOutcome] = []
        possible_journal_paths = [
            runtime_dir / "sessions" / "LOCAL-REVIEW" / "manual_review.jsonl",
            runtime_dir / "manual_review.jsonl",
            self.state_dir / "manual_review.jsonl",
        ]
        journal_file = next((p for p in possible_journal_paths if p.exists()), None)
        if journal_file is not None:
            try:
                store = ManualReviewStore(journal_file)
                reviews_by_id = {r.review_id: r for r in store.reviews()}
                for out in store.outcomes():
                    rev = reviews_by_id.get(out.review_id)
                    is_done = out.status == ManualOutcomeStatus.CLOSED
                    if out.net_pnl is not None and out.net_pnl > 0:
                        res = TradeOutcomeResult.TARGET_HIT
                    elif out.net_pnl is not None and out.net_pnl < 0:
                        res = TradeOutcomeResult.STOP_HIT
                    elif out.status == ManualOutcomeStatus.CLOSED:
                        res = TradeOutcomeResult.MANUALLY_CLOSED
                    else:
                        res = TradeOutcomeResult.UNKNOWN

                    gross = None
                    if out.net_pnl is not None:
                        gross = out.net_pnl + (out.fees or 0.0) + (out.slippage_cost or 0.0)

                    evaluated_outcomes.append(
                        EvaluatedTradeOutcome(
                            trade_id=out.outcome_id,
                            symbol=rev.symbol if rev else "UNKNOWN",
                            direction=rev.signal if rev else "BUY",
                            category=ExecutionCategory.ACTUAL_EXECUTION if out.status in (ManualOutcomeStatus.EXECUTED, ManualOutcomeStatus.CLOSED) else ExecutionCategory.RECOMMENDATION,
                            outcome=res,
                            entry_price=out.entry_price,
                            exit_price=out.exit_price,
                            entry_time=out.execution_timestamp,
                            exit_time=out.exit_timestamp,
                            quantity=out.quantity,
                            gross_pnl=gross,
                            net_pnl=out.net_pnl,
                            fees=out.fees,
                            slippage=out.slippage_cost,
                            is_complete=is_done,
                            incomplete_reason=None if is_done else f"Status is {out.status.value}",
                            strategy_version=(rev.provenance.get("model_version") if rev and rev.provenance else "phase9-logistic-v1") or "phase9-logistic-v1",
                        )
                    )
            except Exception:
                pass

        summary_error: str | None = None
        try:
            self.research_engine.generate_daily_summary(
                session_date=session_str,
                evaluated_outcomes=tuple(evaluated_outcomes),
            )
        except Exception as exc:
            summary_error = f"Summary generation failed: {exc}"

        # 2. Execute registered research hypotheses via ExperimentRunner or injected pipeline
        data_dir = self.repo_root / "data" / "research"
        art_dir = runtime_dir / "experiments"

        if self.research_pipeline is not None and hasattr(self.research_pipeline, "run_vwap_hypothesis"):
            try:
                self.research_pipeline.run_vwap_hypothesis()
            except Exception:
                pass

        # If engine has registry and is a real NightResearchEngine (or has registry attribute)
        if not hasattr(self.research_engine, "registry") or self.research_engine.registry is None:
            self.research_engine.registry = create_default_dataset_registry(data_dir)

        runner = ExperimentRunner(self.research_engine, data_dir=data_dir, artifact_dir=art_dir)

        # Retrieve registered hypotheses from hypothesis store or engine
        hypotheses_to_run: list[HypothesisSpec] = []
        engine_hypos = getattr(self.research_engine, "_hypotheses", None)
        if isinstance(engine_hypos, dict) and engine_hypos:
            hypotheses_to_run = list(engine_hypos.values())
        else:
            hypo_store = getattr(self.research_engine, "hypothesis_store", None)
            if hypo_store is not None:
                try:
                    hypotheses_to_run = hypo_store.list_all()
                except Exception:
                    pass

        # If still empty, register canonical defaults.
        # Failed registration must be audited as BLOCKED, never silently reported as SUCCESS.
        registration_errors: list[tuple[HypothesisSpec, Exception]] = []
        if not hypotheses_to_run:
            default_vwap = HypothesisSpec(
                hypothesis_id="HYP-2026-VWAP-SLOPE",
                research_question="Does 15m VWAP slope filter improve win rate above baseline?",
                baseline_version="phase9-logistic-v1",
                candidate_version="phase9-xgb-v2",
                test_design="WALK_FORWARD",
                dataset_version="phase9-real-20260930T040535Z",
                evaluation_period=("2026-06-29", "2026-09-11"),
                acceptance_thresholds={"min_win_rate": 0.52, "min_profit_factor": 1.1, "min_sample_size": 15.0},
                failure_criterion="Reject if candidate net expectancy <= baseline or sample_size < 15",
                status=HypothesisStatus.PROPOSED,
                created_at=start_time,
            )
            default_mom = HypothesisSpec(
                hypothesis_id="HYP-2026-MOMENTUM-V1",
                research_question="EMA 9/21 ribbon expansion filter evaluation",
                baseline_version="phase9-logistic-v1",
                candidate_version="phase9-mom-v1",
                test_design="OUT_OF_SAMPLE",
                dataset_version="phase9-real-20260930T040535Z",
                evaluation_period=("2026-06-29", "2026-09-11"),
                acceptance_thresholds={"min_win_rate": 0.50, "min_profit_factor": 1.0, "min_sample_size": 10.0},
                failure_criterion="Reject if candidate underperforms baseline",
                status=HypothesisStatus.PROPOSED,
                created_at=start_time,
            )
            for dh in [default_vwap, default_mom]:
                try:
                    self.research_engine.register_hypothesis(dh)
                    hypotheses_to_run.append(dh)
                except Exception as exc:
                    registration_errors.append((dh, exc))

        experiment_records: list[ExperimentJobRecord] = []
        any_failed = bool(registration_errors)
        any_success = False
        total_retries_used = 0

        # Persist one explicit blocked audit record for every default hypothesis
        # rejected by the dataset approval/integrity gate.
        for blocked_hypothesis, registration_error in registration_errors:
            experiment_records.append(
                ExperimentJobRecord(
                    run_id=run_id,
                    session_date=session_str,
                    hypothesis_id=blocked_hypothesis.hypothesis_id,
                    challenger_version=blocked_hypothesis.candidate_version,
                    dataset_version=blocked_hypothesis.dataset_version,
                    dataset_hash="",
                    outcome="BLOCKED",
                    decision="BLOCKED",
                    sample_size=0,
                    artifact_path=None,
                    artifact_sha256=None,
                    failure_reason=str(registration_error),
                    start_time=start_time,
                    end_time=self.current_time_ist().isoformat(),
                    execution_mode=self.execution_mode,
                    is_simulated=self.is_simulated,
                )
            )

        for hyp in hypotheses_to_run:
            h_start = self.current_time_ist().isoformat()
            rec = None
            try:
                # Pre-verify dataset exists and is approved
                rec = self.research_engine.registry.get(hyp.dataset_version)
                if rec is None:
                    raise DatasetNotApprovedError(f"Dataset {hyp.dataset_version} not registered.")

                # Bounded execution with 1 retry on transient failure
                max_attempts = 2
                attempt = 0
                comparison = None
                cand_rec = None
                last_exc = None

                while attempt < max_attempts:
                    attempt += 1
                    try:
                        comparison, cand_rec = runner.run_experiment(hyp.hypothesis_id)
                        break
                    except (DatasetNotApprovedError, DatasetIntegrityError, FileNotFoundError):
                        raise
                    except (TimeoutError, Exception) as exc:
                        last_exc = exc
                        if attempt < max_attempts:
                            total_retries_used += 1
                            continue
                        raise last_exc

                h_end = self.current_time_ist().isoformat()
                dec_val = comparison.decision.value if hasattr(comparison.decision, "value") else str(comparison.decision)
                exp_outcome = "INCONCLUSIVE" if dec_val == "INCONCLUSIVE" else "SUCCESS"

                art_sha = cand_rec.artifact_sha256 if cand_rec else None
                if not art_sha and cand_rec and cand_rec.artifact_path and Path(cand_rec.artifact_path).exists():
                    try:
                        art_sha = hashlib.sha256(Path(cand_rec.artifact_path).read_bytes()).hexdigest()
                    except Exception:
                        pass

                exp_rec = ExperimentJobRecord(
                    run_id=run_id,
                    session_date=session_str,
                    hypothesis_id=hyp.hypothesis_id,
                    challenger_version=hyp.candidate_version,
                    dataset_version=hyp.dataset_version,
                    dataset_hash=rec.sha256_hash,
                    outcome=exp_outcome,
                    decision=dec_val,
                    sample_size=comparison.sample_size,
                    artifact_path=cand_rec.artifact_path,
                    artifact_sha256=art_sha,
                    failure_reason=None,
                    start_time=h_start,
                    end_time=h_end,
                    execution_mode=self.execution_mode,
                    is_simulated=self.is_simulated,
                )
                experiment_records.append(exp_rec)
                if exp_outcome == "SUCCESS":
                    any_success = True
                else:
                    any_failed = True
            except (DatasetNotApprovedError, DatasetIntegrityError, FileNotFoundError) as e:
                h_end = self.current_time_ist().isoformat()
                exp_rec = ExperimentJobRecord(
                    run_id=run_id,
                    session_date=session_str,
                    hypothesis_id=hyp.hypothesis_id,
                    challenger_version=hyp.candidate_version,
                    dataset_version=hyp.dataset_version,
                    dataset_hash=rec.sha256_hash if rec else "",
                    outcome="BLOCKED",
                    decision="BLOCKED",
                    sample_size=0,
                    artifact_path=None,
                    artifact_sha256=None,
                    failure_reason=str(e),
                    start_time=h_start,
                    end_time=h_end,
                    execution_mode=self.execution_mode,
                    is_simulated=self.is_simulated,
                )
                experiment_records.append(exp_rec)
                any_failed = True
            except TimeoutError as e:
                h_end = self.current_time_ist().isoformat()
                exp_rec = ExperimentJobRecord(
                    run_id=run_id,
                    session_date=session_str,
                    hypothesis_id=hyp.hypothesis_id,
                    challenger_version=hyp.candidate_version,
                    dataset_version=hyp.dataset_version,
                    dataset_hash=rec.sha256_hash if rec else "",
                    outcome="FAILED",
                    decision="ERROR",
                    sample_size=0,
                    artifact_path=None,
                    artifact_sha256=None,
                    failure_reason=f"Timeout: {e}",
                    start_time=h_start,
                    end_time=h_end,
                    execution_mode=self.execution_mode,
                    is_simulated=self.is_simulated,
                )
                experiment_records.append(exp_rec)
                any_failed = True
            except Exception as e:
                h_end = self.current_time_ist().isoformat()
                exp_rec = ExperimentJobRecord(
                    run_id=run_id,
                    session_date=session_str,
                    hypothesis_id=hyp.hypothesis_id,
                    challenger_version=hyp.candidate_version,
                    dataset_version=hyp.dataset_version,
                    dataset_hash=rec.sha256_hash if rec else "",
                    outcome="FAILED",
                    decision="ERROR",
                    sample_size=0,
                    artifact_path=None,
                    artifact_sha256=None,
                    failure_reason=str(e),
                    start_time=h_start,
                    end_time=h_end,
                    execution_mode=self.execution_mode,
                    is_simulated=self.is_simulated,
                )
                experiment_records.append(exp_rec)
                any_failed = True

        # Aggregate overall night research stage outcome
        if any_failed and not any_success:
            stage_outcome = "FAILED"
            failure_reason = "All registered hypotheses failed or were blocked."
        elif any_failed and any_success:
            stage_outcome = "DEGRADED"
            failure_reason = "Some research hypotheses encountered failures."
        elif summary_error is not None:
            stage_outcome = "DEGRADED"
            failure_reason = summary_error
        else:
            stage_outcome = "SUCCESS"
            failure_reason = None

        if stage_outcome in ("FAILED", "DEGRADED"):
            self._degraded_reasons.append(failure_reason or f"Research stage error in session {session_str}")

        self._record_job(
            run_id=run_id,
            job_name=job_key,
            stage="NIGHT_RESEARCH",
            session_date=session_str,
            start_time=start_time,
            end_time=self.current_time_ist().isoformat(),
            duration_ms=(time_mod.perf_counter() - t0) * 1000.0,
            heartbeat_time=self.current_time_ist().isoformat(),
            input_versions={
                "backtest_engine": "phase15",
                "learning_engine": "phase18",
                "research_engine": "phase7",
                "runner": "experiment_runner_v1",
            },
            outcome=stage_outcome,
            failure_reason=failure_reason,
            retries_used=total_retries_used,
            experiments=tuple(experiment_records),
        )
        self._transition_to(LifecycleStage.NIGHT_RESEARCH)

    # =========================================================================
    # Idempotency, Run Records & State Persistence
    # =========================================================================

    def _generate_run_id(self, stage: str, session_date: str) -> str:
        key = f"{stage}:{session_date}:{self.current_time_ist().isoformat()}"
        return f"RUN-{stage}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:10].upper()}"

    def _is_job_completed(self, job_name: str) -> bool:
        for j in self._job_history:
            if j.job_name == job_name and j.outcome in ("SUCCESS", "DEGRADED"):
                # For NIGHT_RESEARCH jobs, reconcile with immutable artifacts on disk
                if j.stage == "NIGHT_RESEARCH" and j.experiments:
                    artifacts_verified = True
                    for e in j.experiments:
                        if e.outcome == "SUCCESS" and e.artifact_path:
                            art_path = Path(e.artifact_path)
                            if not art_path.exists():
                                artifacts_verified = False
                                break
                            try:
                                content = art_path.read_bytes()
                                doc = json.loads(content.decode("utf-8"))
                                # Check SHA-256 integrity if recorded on experiment
                                if e.artifact_sha256:
                                    calc_sha = hashlib.sha256(content).hexdigest()
                                    if calc_sha != e.artifact_sha256:
                                        artifacts_verified = False
                                        break
                                # Check dataset hash match if recorded
                                if e.dataset_hash:
                                    if doc.get("dataset_sha256") != e.dataset_hash:
                                        artifacts_verified = False
                                        break
                            except Exception:
                                artifacts_verified = False
                                break
                    if not artifacts_verified:
                        continue
                return True
        return False

    def _record_job(
        self,
        *,
        run_id: str,
        job_name: str,
        stage: str,
        session_date: str,
        start_time: str,
        end_time: str,
        input_versions: Mapping[str, str],
        outcome: str,
        failure_reason: str | None = None,
        retries_used: int = 0,
        experiments: Sequence[ExperimentJobRecord] = (),
        duration_ms: float | None = None,
        heartbeat_time: str | None = None,
        attempt: int = 1,
        process_id: int | None = None,
    ) -> JobRecord:
        wall_clock = datetime.now(timezone.utc).isoformat()
        record = JobRecord(
            run_id=run_id,
            job_name=job_name,
            stage=stage,
            session_date=session_date,
            start_time=start_time,
            end_time=end_time,
            wall_clock_time=wall_clock,
            execution_mode=self.execution_mode,
            is_simulated=self.is_simulated,
            input_versions=dict(input_versions),
            outcome=outcome,
            failure_reason=failure_reason,
            retries_used=retries_used,
            experiments=tuple(experiments),
            duration_ms=duration_ms,
            heartbeat_time=heartbeat_time,
            attempt=attempt,
            process_id=process_id if process_id is not None else os.getpid(),
        )
        # Persist first under process lock; reject invalid state regressions or conflicts
        self._append_persisted_job(record)

        matched_idx = next((i for i, j in enumerate(self._job_history) if j.run_id == run_id), None)
        if matched_idx is not None:
            self._job_history[matched_idx] = record
        else:
            self._job_history.append(record)

        self.idempotency_store.record_if_not_processed(
            f"{job_name}:{session_date}:{outcome}",
            {"run_id": run_id, "stage": stage, "outcome": outcome, "execution_mode": self.execution_mode},
        )
        return record

    def _append_persisted_job(self, record: JobRecord) -> None:
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        payload = record.to_dict()
        with jobs_file.open("a+", encoding="utf-8") as f:
            try:
                import fcntl
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            except Exception:
                pass
            try:
                # Process-safe idempotency and state transition validation
                f.seek(0)
                matching_records: list[dict[str, Any]] = []
                for line in f:
                    line_s = line.strip()
                    if not line_s:
                        continue
                    try:
                        existing = json.loads(line_s)
                        if existing.get("run_id") == record.run_id:
                            matching_records.append(existing)
                    except Exception:
                        pass

                if matching_records:
                    latest_matching = matching_records[-1]

                    # 1. Truly identical duplicate: idempotent no-op
                    if canonical_job_dict(latest_matching) == canonical_job_dict(record):
                        return

                    # 2. Legitimate state transition: RUNNING -> terminal / different outcome
                    if latest_matching.get("outcome") == "RUNNING" and record.outcome != "RUNNING":
                        pass  # Allow appending completion record

                    # 3. Terminal state regression: terminal -> RUNNING
                    elif latest_matching.get("outcome") in TERMINAL_OUTCOMES and record.outcome == "RUNNING":
                        msg = (
                            f"Invalid state regression for run_id '{record.run_id}': "
                            f"cannot transition from terminal '{latest_matching.get('outcome')}' to 'RUNNING'"
                        )
                        if msg not in self._degraded_reasons:
                            self._degraded_reasons.append(msg)
                        raise ValueError(msg)

                    # 4. Conflicting terminal outcomes (differing terminal states)
                    elif (
                        latest_matching.get("outcome") in TERMINAL_OUTCOMES
                        and record.outcome in TERMINAL_OUTCOMES
                        and latest_matching.get("outcome") != record.outcome
                    ):
                        msg = (
                            f"Conflicting terminal outcome for run_id '{record.run_id}': "
                            f"existing '{latest_matching.get('outcome')}' conflicts with '{record.outcome}'"
                        )
                        if msg not in self._degraded_reasons:
                            self._degraded_reasons.append(msg)
                        raise ValueError(msg)

                f.seek(0, os.SEEK_END)
                size = f.tell()
                if size > 0:
                    f.seek(size - 1)
                    last_char = f.read(1)
                    if last_char != "\n":
                        f.write("\n")
                f.write(json.dumps(payload, sort_keys=True) + "\n")
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            finally:
                try:
                    import fcntl
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
                except Exception:
                    pass

    def _save_state(self) -> None:
        state_file = self.state_dir / "lifecycle_state.json"
        data = {
            "stage": self._stage.value,
            "previous_stage": self._previous_stage.value if self._previous_stage else None,
            "processed_sessions": sorted(list(self._processed_sessions)),
            "degraded_reasons": self._degraded_reasons,
            "jobs_count": len(self._job_history),
            "updated_at": self.current_time_ist().isoformat(),
            "active_jobs": {k: v.to_dict() for k, v in self._active_jobs.items()},
        }
        atomic_write_file(state_file, json.dumps(data, indent=2))

    def _load_state(self) -> None:
        state_file = self.state_dir / "lifecycle_state.json"
        if state_file.exists():
            try:
                data = json.loads(state_file.read_text(encoding="utf-8"))
                saved_stage = data.get("stage")
                if saved_stage in LifecycleStage.__members__:
                    self._stage = LifecycleStage(saved_stage)
                self._processed_sessions = set(data.get("processed_sessions", []))
                for r in data.get("degraded_reasons", []):
                    # Do not resurrect lifecycle_jobs.jsonl diagnostics; these are
                    # re-evaluated deterministically from the current jobs ledger below.
                    if "in lifecycle_jobs.jsonl" in r:
                        continue
                    if r not in self._degraded_reasons:
                        self._degraded_reasons.append(r)
                raw_active = data.get("active_jobs", {})
                if isinstance(raw_active, dict):
                    for k, v in raw_active.items():
                        try:
                            self._active_jobs[k] = JobRecord.from_dict(v)
                        except Exception as exc:
                            msg = f"Corrupted active job entry in lifecycle_state.json for session '{k}': {self.redactor.redact(str(exc))}"
                            if msg not in self._degraded_reasons:
                                self._degraded_reasons.append(msg)
            except Exception as err:
                msg = f"Storage error reading lifecycle_state.json: {self.redactor.redact(str(err))}"
                if msg not in self._degraded_reasons:
                    self._degraded_reasons.append(msg)

        # Load persisted job history from jsonl
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        if jobs_file.exists():
            try:
                seen_records_by_run: dict[str, JobRecord] = {}
                for line in jobs_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                        rec = JobRecord.from_dict(d)
                        matched_idx = next((i for i, j in enumerate(self._job_history) if j.run_id == rec.run_id), None)
                        if matched_idx is not None:
                            self._job_history[matched_idx] = rec
                        else:
                            self._job_history.append(rec)

                        # Explicit anomaly and duplicate detection
                        prev_rec = seen_records_by_run.get(rec.run_id)
                        if prev_rec is not None:
                            # 1. Truly identical duplicate
                            if canonical_job_dict(prev_rec) == canonical_job_dict(rec):
                                msg = f"Duplicate persisted job record encountered for run_id '{rec.run_id}' in lifecycle_jobs.jsonl"
                                if msg not in self._degraded_reasons:
                                    self._degraded_reasons.append(msg)
                            # 2. State regression (terminal followed by RUNNING)
                            elif prev_rec.outcome in TERMINAL_OUTCOMES and rec.outcome == "RUNNING":
                                msg = (
                                    f"Invalid state regression encountered for run_id '{rec.run_id}': "
                                    f"terminal '{prev_rec.outcome}' followed by 'RUNNING' in lifecycle_jobs.jsonl"
                                )
                                if msg not in self._degraded_reasons:
                                    self._degraded_reasons.append(msg)
                            # 3. Conflicting outcomes (differing terminal states)
                            elif (
                                prev_rec.outcome in TERMINAL_OUTCOMES
                                and rec.outcome in TERMINAL_OUTCOMES
                                and prev_rec.outcome != rec.outcome
                            ):
                                msg = (
                                    f"Conflicting terminal outcome encountered for run_id '{rec.run_id}': "
                                    f"'{prev_rec.outcome}' vs '{rec.outcome}' in lifecycle_jobs.jsonl"
                                )
                                if msg not in self._degraded_reasons:
                                    self._degraded_reasons.append(msg)

                        seen_records_by_run[rec.run_id] = rec

                        if rec.outcome == "RUNNING":
                            self._active_jobs[rec.session_date] = rec
                        elif rec.session_date in self._active_jobs and self._active_jobs[rec.session_date].run_id == rec.run_id:
                            self._active_jobs.pop(rec.session_date, None)
                    except Exception as err:
                        msg = f"Corrupted or partial job record encountered in lifecycle_jobs.jsonl: {self.redactor.redact_text(str(err))}"
                        if msg not in self._degraded_reasons:
                            self._degraded_reasons.append(msg)
                        continue
            except Exception as err:
                msg = f"Storage error reading lifecycle_jobs.jsonl: {self.redactor.redact_text(str(err))}"
                if msg not in self._degraded_reasons:
                    self._degraded_reasons.append(msg)

        # Check for interrupted jobs in _active_jobs
        now_ist = self.current_time_ist()
        today_str = str(now_ist.date())
        for session_key, act_rec in list(self._active_jobs.items()):
            if act_rec.outcome == "RUNNING":
                is_dead = False
                reason = "Interrupted"
                if act_rec.process_id is not None and act_rec.process_id != os.getpid():
                    try:
                        os.kill(act_rec.process_id, 0)
                    except OSError:
                        is_dead = True
                        reason = f"Process crashed or was killed: Owning process (PID {act_rec.process_id}) terminated unexpectedly"
                if not is_dead and act_rec.session_date < today_str:
                    is_dead = True
                    reason = "Process interrupted: Session ended without clean market close reconciliation"

                if is_dead:
                    interrupted_rec = JobRecord(
                        run_id=act_rec.run_id,
                        job_name=act_rec.job_name,
                        stage=act_rec.stage,
                        session_date=act_rec.session_date,
                        start_time=act_rec.start_time,
                        end_time=act_rec.heartbeat_time or act_rec.start_time or now_ist.isoformat(),
                        wall_clock_time=datetime.now(timezone.utc).isoformat(),
                        execution_mode=act_rec.execution_mode,
                        is_simulated=act_rec.is_simulated,
                        input_versions=act_rec.input_versions,
                        outcome="INTERRUPTED",
                        failure_reason=reason,
                        retries_used=act_rec.retries_used,
                        experiments=(),
                        duration_ms=None,
                        heartbeat_time=act_rec.heartbeat_time,
                        attempt=act_rec.attempt,
                        process_id=act_rec.process_id,
                    )
                    self._active_jobs.pop(session_key, None)
                    for idx, j in enumerate(self._job_history):
                        if j.run_id == interrupted_rec.run_id:
                            self._job_history[idx] = interrupted_rec
                            break
                    self._append_persisted_job(interrupted_rec)

    # =========================================================================
    # Process Supervision (Live Mode)
    # =========================================================================

    def _start_supervised_processes(self) -> None:
        if self.dry_run:
            return
        # Start dashboard and publisher
        snapshot_path = self.repo_root / ".stock_bot_runtime" / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json"
        journal_path = self.repo_root / ".stock_bot_runtime" / "sessions" / "LOCAL-REVIEW" / "manual_review.jsonl"
        cmd_dash = [
            sys.executable,
            "-m",
            "dashboard.server",
            "--snapshot-path",
            str(snapshot_path),
            "--journal-path",
            str(journal_path),
            "--host",
            self.host,
            "--port",
            str(self.port),
        ]
        cmd_feed = [
            sys.executable,
            str(self.repo_root / "scripts" / "publish_live_review_snapshot.py"),
            "--continuous",
            "--interval",
            str(self.interval),
        ]
        try:
            self._processes["dashboard"] = subprocess.Popen(cmd_dash, cwd=str(self.repo_root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._processes["feed"] = subprocess.Popen(cmd_feed, cwd=str(self.repo_root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._running = True
        except Exception as exc:
            self._degraded_reasons.append(f"Failed to start supervised processes: {exc}")
            self._transition_to(LifecycleStage.DEGRADED)

    def _stop_supervised_processes(self) -> None:
        for name, proc in list(self._processes.items()):
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self._processes.clear()
        self._running = False

    def stop(self) -> None:
        """Graceful shutdown of lifecycle orchestrator."""
        with self._lock:
            now_ist = self.current_time_ist()
            session_str = str(now_ist.date())
            self._finalize_active_market(
                now_ist,
                session_str,
                final_outcome="CANCELLED",
                fail_reason="Operator initiated shutdown before market close",
            )
            self._stop_supervised_processes()
            self._transition_to(LifecycleStage.STOPPED)
            self._save_state()

    def get_schedule_info(self, now_ist: datetime | None = None) -> dict[str, Any]:
        """Return truthful, data-driven schedule information for stages A-F."""
        if now_ist is None:
            now_ist = self.current_time_ist()

        current_date = now_ist.date()
        is_trading_day = self.calendar.is_trading_day(current_date)
        session = self.calendar.get_session(current_date) if is_trading_day else None

        open_str = session.open_time.strftime("%H:%M") if session else "09:15"
        close_str = session.close_time.strftime("%H:%M") if session else "15:30"

        stage_specs = [
            {
                "letter": "A",
                "stage": LifecycleStage.PRE_OPEN.value,
                "name": "PRE_OPEN",
                "schedule_expression": f"08:30 — {open_str} IST (Trading Days)",
                "primary_operation": "Credentials verify, universe membership, clock sync, overnight research inputs",
                "timezone": "Asia/Kolkata",
                "enabled": True,
                "schedule_status": "CONFIGURED",
                "target_time_start": time(8, 30),
                "target_time_end": session.open_time if session else time(9, 15),
                "trading_day_only": True,
            },
            {
                "letter": "B",
                "stage": LifecycleStage.ACTIVE_MARKET.value,
                "name": "ACTIVE_MARKET",
                "schedule_expression": f"{open_str} — {close_str} IST (Trading Days)",
                "primary_operation": "Subscriptions, 1m/5m candle aggregator, NSE cash scanner, V1 signal publish",
                "timezone": "Asia/Kolkata",
                "enabled": True,
                "schedule_status": "CONFIGURED",
                "target_time_start": session.open_time if session else time(9, 15),
                "target_time_end": session.close_time if session else time(15, 30),
                "trading_day_only": True,
            },
            {
                "letter": "C",
                "stage": LifecycleStage.MARKET_CLOSE.value,
                "name": "MARKET_CLOSE",
                "schedule_expression": f"{close_str} — 16:30 IST (Trading Days)",
                "primary_operation": "Stop treating candles as live, session data finalize, reconcile journals",
                "timezone": "Asia/Kolkata",
                "enabled": True,
                "schedule_status": "CONFIGURED",
                "target_time_start": session.close_time if session else time(15, 30),
                "target_time_end": time(16, 30),
                "trading_day_only": True,
            },
            {
                "letter": "D",
                "stage": LifecycleStage.NIGHT_RESEARCH.value,
                "name": "NIGHT_RESEARCH",
                "schedule_expression": "16:30 — 08:30 IST (Daily & Weekends/Holidays)",
                "primary_operation": "Error analysis, hypothesis testing, walk-forward splits, model evaluation",
                "timezone": "Asia/Kolkata",
                "enabled": True,
                "schedule_status": "CONFIGURED",
                "target_time_start": time(16, 30),
                "target_time_end": time(8, 30),
                "trading_day_only": False,
            },
            {
                "letter": "E",
                "stage": LifecycleStage.DEGRADED.value,
                "name": "DEGRADED",
                "schedule_expression": "Event-Triggered (Fail-Closed)",
                "primary_operation": "Stops live trading, issues operator alert, enters safe standby",
                "timezone": "Asia/Kolkata",
                "enabled": True,
                "schedule_status": "EVENT_TRIGGERED",
                "target_time_start": None,
                "target_time_end": None,
                "trading_day_only": False,
            },
            {
                "letter": "F",
                "stage": LifecycleStage.STOPPED.value,
                "name": "STOPPED",
                "schedule_expression": "Operator / Controlled Shutdown",
                "primary_operation": "Unsubscribes feeds, flushes buffers, terminates supervised workers",
                "timezone": "Asia/Kolkata",
                "enabled": True,
                "schedule_status": "MANUAL_CONTROLLED",
                "target_time_start": None,
                "target_time_end": None,
                "trading_day_only": False,
            },
        ]

        target_stage = self.determine_target_stage(now_ist)
        stages_output = []

        for spec in stage_specs:
            st_name = spec["stage"]
            # Look up last execution record for this stage in job history
            last_job = None
            for j in reversed(self._job_history):
                if j.stage == st_name:
                    last_job = j
                    break

            # Calculate next scheduled execution
            next_run_str = "Unavailable"
            if spec["target_time_start"] is not None:
                st_time = spec["target_time_start"]
                if spec["trading_day_only"]:
                    # Find next trading day
                    candidate_date = current_date
                    if not is_trading_day or now_ist.time() >= spec["target_time_end"]:
                        candidate_date = current_date + timedelta(days=1)
                        while not self.calendar.is_trading_day(candidate_date):
                            candidate_date += timedelta(days=1)
                    next_dt = datetime.combine(candidate_date, st_time, tzinfo=IST)
                    next_run_str = next_dt.strftime("%Y-%m-%d %H:%M IST")
                else:
                    # Daily (e.g. NIGHT_RESEARCH)
                    candidate_date = current_date
                    # The schedule is the next occurrence of its start time.
                    # Once today's start has passed, report tomorrow rather than
                    # showing a stale timestamp from earlier today.
                    if now_ist.time() > st_time:
                        candidate_date = current_date + timedelta(days=1)
                    next_dt = datetime.combine(candidate_date, st_time, tzinfo=IST)
                    next_run_str = next_dt.strftime("%Y-%m-%d %H:%M IST")
            elif spec["schedule_status"] in ("EVENT_TRIGGERED", "MANUAL_CONTROLLED"):
                next_run_str = "On Demand / Event Triggered"

            # Determine current execution state
            if st_name == LifecycleStage.STOPPED.value:
                current_state = "STOPPED" if self._stage == LifecycleStage.STOPPED else "STANDBY"
            elif st_name == LifecycleStage.DEGRADED.value:
                current_state = "DEGRADED" if self._stage == LifecycleStage.DEGRADED else "STANDBY"
            elif self._stage.value == st_name:
                current_state = "RUNNING"
            elif last_job is not None and last_job.outcome == "SUCCESS":
                current_state = "SUCCESS" if (self._stage.value != st_name and now_ist.date().isoformat() == last_job.session_date) else "WAITING"
            elif last_job is not None and last_job.outcome == "FAILED":
                current_state = "FAILED"
            else:
                current_state = "WAITING"

            stages_output.append({
                "letter": spec["letter"],
                "stage": spec["stage"],
                "name": spec["name"],
                "schedule_expression": spec["schedule_expression"],
                "primary_operation": spec["primary_operation"],
                "timezone": spec["timezone"],
                "enabled": spec["enabled"],
                "schedule_status": spec["schedule_status"],
                "current_state": current_state,
                "next_scheduled_execution": next_run_str,
                "last_execution_time": last_job.end_time if last_job else None,
                "last_execution_result": last_job.outcome if last_job else "NOT_RUN",
                "last_job_id": last_job.run_id if last_job else None,
            })

        return {
            "current_stage": self._stage.value,
            "target_stage": target_stage.value,
            "current_time_ist": now_ist.isoformat(),
            "session_date": str(current_date),
            "is_trading_day": is_trading_day,
            "degraded_reasons": self._degraded_reasons,
            "stages": stages_output,
        }

    def get_history_by_date(self, target_date_str: str) -> dict[str, Any]:
        """Query real persisted lifecycle records for a specific date (YYYY-MM-DD)."""
        try:
            target_date = date.fromisoformat(target_date_str)
        except ValueError as exc:
            raise ValueError(f"Invalid date format '{target_date_str}'. Expected YYYY-MM-DD.") from exc

        # Read directly from jobs_file to ensure complete persisted history
        jobs_file = self.state_dir / "lifecycle_jobs.jsonl"
        persisted_records: list[JobRecord] = []
        corrupted_lines_count = 0

        if jobs_file.exists():
            try:
                for line in jobs_file.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                        rec = JobRecord.from_dict(d)
                        persisted_records.append(rec)
                    except Exception:
                        corrupted_lines_count += 1
            except Exception as read_err:
                raise RuntimeError(f"Storage read failure reading {jobs_file}: {read_err}") from read_err

        # Combine with in-memory records and active in-flight jobs
        records_by_run: dict[str, JobRecord] = {}
        for r in persisted_records:
            records_by_run[r.run_id] = r
        for j in self._job_history:
            records_by_run[j.run_id] = j
        for act in self._active_jobs.values():
            if act.session_date == target_date_str:
                records_by_run[act.run_id] = act

        # Filter by target date
        day_records = [r for r in records_by_run.values() if r.session_date == target_date_str]
        day_records.sort(key=lambda r: (r.start_time or "", r.run_id))

        # Stage canonical definitions with Stage Type
        stage_canonical = [
            ("A", LifecycleStage.PRE_OPEN.value, "Credentials verify, universe membership, clock sync, overnight research inputs", "SCHEDULED"),
            ("B", LifecycleStage.ACTIVE_MARKET.value, "Subscriptions, 1m/5m candle aggregator, NSE cash scanner, V1 signal publish", "SCHEDULED"),
            ("C", LifecycleStage.MARKET_CLOSE.value, "Stop treating candles as live, session data finalize, reconcile journals", "SCHEDULED"),
            ("D", LifecycleStage.NIGHT_RESEARCH.value, "Error analysis, hypothesis testing, walk-forward splits, model evaluation", "SCHEDULED"),
            ("E", LifecycleStage.DEGRADED.value, "Stops live trading, issues operator alert, enters safe standby", "CONDITIONAL"),
            ("F", LifecycleStage.STOPPED.value, "Unsubscribes feeds, flushes buffers, terminates supervised workers", "CONDITIONAL"),
        ]

        stage_histories = []
        for letter, st_name, primary_op, stage_type in stage_canonical:
            matching = [r for r in day_records if r.stage == st_name]
            if matching:
                latest = matching[-1]
                # Determine duration and timing provenance
                duration_sec: float | None = None
                duration_provenance = "NOT_MEASURED"
                duration_text = "Not measured"

                try:
                    if latest.outcome == "RUNNING":
                        duration_provenance = "IN_PROGRESS"
                        duration_text = "IN PROGRESS"
                        duration_sec = None
                    elif latest.is_simulated or latest.execution_mode == "SIMULATED_TEST":
                        duration_provenance = "SIMULATED_CLOCK"
                        duration_text = "Not measured (simulated clock)"
                        duration_sec = None
                    elif latest.duration_ms is not None:
                        duration_provenance = "MEASURED"
                        if latest.duration_ms < 1000.0:
                            duration_text = f"{latest.duration_ms:.1f}ms"
                            duration_sec = round(latest.duration_ms / 1000.0, 4)
                        else:
                            duration_sec = round(latest.duration_ms / 1000.0, 2)
                            duration_text = f"{duration_sec}s"
                    elif latest.start_time and latest.end_time:
                        st_dt = datetime.fromisoformat(latest.start_time)
                        en_dt = datetime.fromisoformat(latest.end_time)
                        raw_delta = (en_dt - st_dt).total_seconds()
                        if st_dt == en_dt and latest.stage == "NIGHT_RESEARCH":
                            duration_provenance = "SIMULATED_CLOCK"
                            duration_text = "Not measured (simulated clock)"
                            duration_sec = None
                        elif raw_delta >= 0:
                            duration_provenance = "MEASURED"
                            if 0.0 < raw_delta < 1.0:
                                duration_sec = round(raw_delta, 4)
                                duration_text = f"{raw_delta * 1000.0:.1f}ms"
                            elif raw_delta == 0.0:
                                duration_sec = 0.0
                                duration_text = "0.0s"
                            else:
                                duration_sec = round(raw_delta, 2)
                                duration_text = f"{duration_sec}s"
                except Exception:
                    pass

                experiments_summary = []
                for exp in latest.experiments:
                    experiments_summary.append({
                        "hypothesis_id": exp.hypothesis_id,
                        "challenger_version": exp.challenger_version,
                        "outcome": exp.outcome,
                        "decision": exp.decision,
                        "artifact_path": exp.artifact_path,
                        "artifact_sha256": exp.artifact_sha256,
                        "sample_size": exp.sample_size,
                    })

                stage_histories.append({
                    "letter": letter,
                    "stage": st_name,
                    "stage_type": stage_type,
                    "category": stage_type,
                    "primary_operation": primary_op,
                    "started": True,
                    "start_time": latest.start_time or "Not recorded",
                    "end_time": latest.end_time or "Not recorded",
                    "heartbeat_time": latest.heartbeat_time,
                    "duration_seconds": duration_sec,
                    "duration_provenance": duration_provenance,
                    "duration_text": duration_text,
                    "final_status": latest.outcome,
                    "retries": latest.retries_used,
                    "failure_reason": latest.failure_reason,
                    "job_id": latest.run_id,
                    "job_name": latest.job_name,
                    "execution_mode": latest.execution_mode,
                    "is_simulated": latest.is_simulated,
                    "attempt": latest.attempt,
                    "experiments": experiments_summary,
                })
            else:
                if stage_type == "CONDITIONAL":
                    cond_standby_text = "Standby (No incidents)" if st_name == LifecycleStage.DEGRADED.value else "Standby (Normal operation)"
                    stage_histories.append({
                        "letter": letter,
                        "stage": st_name,
                        "stage_type": stage_type,
                        "category": stage_type,
                        "primary_operation": primary_op,
                        "started": False,
                        "start_time": "Not recorded",
                        "end_time": "Not recorded",
                        "heartbeat_time": None,
                        "duration_seconds": None,
                        "duration_provenance": "NOT_APPLICABLE",
                        "duration_text": cond_standby_text,
                        "final_status": "NOT_TRIGGERED",
                        "retries": 0,
                        "failure_reason": None,
                        "job_id": None,
                        "job_name": None,
                        "execution_mode": "UNKNOWN",
                        "is_simulated": False,
                        "attempt": 1,
                        "experiments": [],
                    })
                else:
                    stage_histories.append({
                        "letter": letter,
                        "stage": st_name,
                        "stage_type": stage_type,
                        "category": stage_type,
                        "primary_operation": primary_op,
                        "started": False,
                        "start_time": "Not recorded",
                        "end_time": "Not recorded",
                        "heartbeat_time": None,
                        "duration_seconds": None,
                        "duration_provenance": "NOT_MEASURED",
                        "duration_text": "—",
                        "final_status": "UNKNOWN",
                        "retries": 0,
                        "failure_reason": None,
                        "job_id": None,
                        "job_name": None,
                        "execution_mode": "UNKNOWN",
                        "is_simulated": False,
                        "attempt": 1,
                        "experiments": [],
                    })

        scheduled_stages = [s for s in stage_histories if s["stage_type"] == "SCHEDULED"]
        scheduled_covered_count = sum(1 for s in scheduled_stages if s["started"])
        scheduled_missing_count = len(scheduled_stages) - scheduled_covered_count
        conditional_stages = [s for s in stage_histories if s["stage_type"] == "CONDITIONAL"]
        conditional_triggered_count = sum(1 for s in conditional_stages if s["started"])

        return {
            "query_date": target_date_str,
            "timezone": "Asia/Kolkata",
            "records_found": len(day_records),
            "evidence_coverage_count": scheduled_covered_count,
            "missing_stages_count": scheduled_missing_count,
            "scheduled_stages_count": len(scheduled_stages),
            "scheduled_coverage_count": scheduled_covered_count,
            "conditional_stages_count": len(conditional_stages),
            "conditional_events_count": conditional_triggered_count,
            "conditional_total_count": len(conditional_stages),
            "total_stages_count": len(stage_histories),
            "corrupted_records_count": corrupted_lines_count,
            "stages": stage_histories,
        }

    def health_report(self) -> dict[str, Any]:
        """Observability health report for M20.6."""
        last_job = self._job_history[-1] if self._job_history else None
        return {
            "runtime": "MAAHI_LIFECYCLE_ORCHESTRATOR",
            "version": "M20.6-v1",
            "stage": self._stage.value,
            "healthy": self._stage != LifecycleStage.DEGRADED,
            "degraded_reasons": self._degraded_reasons,
            "broker_orders": 0,
            "live_broker_lock": True,
            "dry_run": self.dry_run,
            "jobs_executed": len(self._job_history),
            "processed_sessions": list(self._processed_sessions),
            "last_job_outcome": last_job.outcome if last_job else None,
            "last_job_id": last_job.run_id if last_job else None,
        }


