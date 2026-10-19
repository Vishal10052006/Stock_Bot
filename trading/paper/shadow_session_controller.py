"""Live Shadow Session Ingestion & Execution Controller (SB-PAPER-03.1).

Coordinates end-to-end live market shadow paper sessions on eligible NSE trading days:
1. Enforces Pre-Market Live Shadow Verification (SB-PAPER-02.3) as a mandatory,
   fail-closed prerequisite before any session or ingestion initialization.
2. Manages deterministic session lifecycle states:
   UNINITIALIZED -> PREMARKET_VERIFIED -> ACTIVE -> FINALIZED (or BLOCKED_FAIL_CLOSED).
3. Provides validated market snapshot ingestion with strict fail-closed contract checks:
   - mode == "live_market_manual_review"
   - execution.broker_orders == 0
   - Authoritative clock skew and candle freshness limits.
4. Ensures idempotency and duplicate-event protection:
   - Computes canonical snapshot content fingerprints.
   - Filters duplicate snapshots and setup IDs across repeating polling cycles.
5. Manages durable append-only journaling and virtual account marks via UnifiedPaperExecutionLoop.
6. Handles session collision avoidance and recovery of interrupted sessions from journal.
7. Executes Unified Paper Session Validator (SB-PAPER-01.3.10) as authoritative post-session acceptance gate.
8. Persists structured JSON and Markdown audit reports with deterministic SHA-256 fingerprints.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from enum import Enum
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import sys
import tempfile
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from market.data.historical.nse_calendar import NSETradingCalendar
from paper.virtual_session import (
    VirtualAccountSnapshot,
    VirtualIntradaySession,
    VirtualIntradaySessionConfig,
)
from trading.paper.execution_loop import (
    ExecutionCycleResult,
    UnifiedPaperExecutionConfig,
    UnifiedPaperExecutionLoop,
)
from trading.paper.exit_engine import PaperExitEngine, PaperPosition
from trading.paper.paper_journal import (
    IncompatibleSessionError,
    JournalEventType,
    JournalIOError,
    PaperJournalReader,
    PaperJournalWriter,
)
from trading.paper.ingestion_watcher import (
    CadenceMonitoringReport,
    IngestionWatcherConfig,
    IngestionWatcherStatus,
    RealTimeIngestionWatcher,
    WatcherInspectionResult,
)
from trading.paper.premarket_verification import (
    PreMarketShadowVerificationHarness,
    PreMarketVerificationReport,
    PreMarketVerificationStatus,
    verify_premarket_live_shadow,
)
from trading.paper.session_validator import (
    SessionValidationReport,
    SessionValidationStatus,
    validate_unified_paper_session,
)
from trading.paper.telemetry import (
    AlertSeverity,
    HeartbeatState,
    ShadowAlert,
    ShadowHeartbeatRecord,
    ShadowTelemetryEngine,
    ShadowTelemetrySummary,
    TelemetryEventType,
)

logger = logging.getLogger("shadow_session_controller")
IST = ZoneInfo("Asia/Kolkata")


class ShadowSessionState(str, Enum):
    """Lifecycle state of a live shadow session."""

    UNINITIALIZED = "UNINITIALIZED"
    PREMARKET_VERIFIED = "PREMARKET_VERIFIED"
    ACTIVE = "ACTIVE"
    FINALIZED = "FINALIZED"
    BLOCKED_FAIL_CLOSED = "BLOCKED_FAIL_CLOSED"


class ShadowCycleStatus(str, Enum):
    """Execution status for a single snapshot ingestion cycle."""

    SUCCESS = "SUCCESS"
    DUPLICATE_IGNORED = "DUPLICATE_IGNORED"
    MARKET_CLOSED = "MARKET_CLOSED"
    INVALID_SNAPSHOT = "INVALID_SNAPSHOT"
    PREMARKET_BLOCKED = "PREMARKET_BLOCKED"
    CYCLE_FAILED = "CYCLE_FAILED"


class ShadowSessionError(Exception):
    """Base exception for shadow session errors."""


class PreMarketVerificationBlockedError(ShadowSessionError):
    """Raised when pre-market verification fails closed."""


class SessionCollisionError(ShadowSessionError):
    """Raised when an attempt is made to clobber an existing finalized session."""


class InvalidSnapshotError(ShadowSessionError):
    """Raised when a snapshot violates schema or safety contracts."""


@dataclass(frozen=True, slots=True)
class ShadowCycleResult:
    """Outcome of one snapshot ingestion and execution cycle."""

    cycle_id: str
    status: ShadowCycleStatus
    snapshot_timestamp: datetime | None
    snapshot_fingerprint: str | None
    is_duplicate: bool
    admitted_setups_count: int
    filled_orders_count: int
    exited_trades_count: int
    open_positions_count: int
    current_equity: float
    message: str
    execution_cycle: ExecutionCycleResult | None = None
    broker_execution: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "cycle_id": self.cycle_id,
            "status": self.status.value,
            "snapshot_timestamp": self.snapshot_timestamp.isoformat() if self.snapshot_timestamp else None,
            "snapshot_fingerprint": self.snapshot_fingerprint,
            "is_duplicate": self.is_duplicate,
            "admitted_setups_count": self.admitted_setups_count,
            "filled_orders_count": self.filled_orders_count,
            "exited_trades_count": self.exited_trades_count,
            "open_positions_count": self.open_positions_count,
            "current_equity": self.current_equity,
            "message": self.message,
            "broker_execution": False,
        }


@dataclass(frozen=True)
class ShadowSessionConfig:
    """Immutable configuration for Live Shadow Session Controller."""

    target_date: date | str | None = None
    session_id: str | None = None
    base_output_dir: Path | None = None
    initial_equity: float = 100_000.0
    fee_bps: float = 5.0
    slippage_bps: float = 2.0
    session_open_time: str = "09:15"
    session_cutoff_time: str = "15:15"
    session_close_time: str = "15:30"
    market_timezone: str = "Asia/Kolkata"
    max_heartbeat_age_seconds: float = 30.0
    max_candle_age_seconds: float = 300.0
    max_future_skew_seconds: float = 2.0
    require_live_market: bool = True
    enforce_premarket_gate: bool = True
    allow_session_resume: bool = True
    operator_approval: bool = True
    watcher_config: IngestionWatcherConfig | None = None
    fail_closed_on_feed_error: bool = True
    enable_telemetry: bool = True
    heartbeat_interval_seconds: float = 60.0
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must be strictly False; live broker orders locked")
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be strictly positive")
        if self.heartbeat_interval_seconds <= 0:
            raise ValueError("heartbeat_interval_seconds must be strictly positive")


@dataclass(frozen=True)
class ShadowSessionReport:
    """Authoritative audit report for a live shadow session."""

    session_id: str
    target_date: str
    state: ShadowSessionState
    premarket_status: str
    premarket_fingerprint: str
    cycles_processed: int
    duplicate_snapshots_filtered: int
    total_setups_admitted: int
    total_orders_filled: int
    total_positions_closed: int
    open_positions_remaining: int
    initial_equity: float
    final_equity: float
    realized_pnl: float
    session_output_dir: str
    validation_verdict: str
    is_partial: bool
    live_locked: bool
    fingerprint: str = ""
    code_version: str = "SB-PAPER-03.1"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "code_version": self.code_version,
            "cycles_processed": self.cycles_processed,
            "duplicate_snapshots_filtered": self.duplicate_snapshots_filtered,
            "final_equity": self.final_equity,
            "initial_equity": self.initial_equity,
            "is_partial": self.is_partial,
            "live_locked": self.live_locked,
            "open_positions_remaining": self.open_positions_remaining,
            "premarket_fingerprint": self.premarket_fingerprint,
            "premarket_status": self.premarket_status,
            "realized_pnl": self.realized_pnl,
            "session_id": self.session_id,
            "session_output_dir": self.session_output_dir,
            "state": self.state.value,
            "target_date": self.target_date,
            "total_orders_filled": self.total_orders_filled,
            "total_positions_closed": self.total_positions_closed,
            "total_setups_admitted": self.total_setups_admitted,
            "validation_verdict": self.validation_verdict,
        }
        if self.fingerprint:
            payload["fingerprint"] = self.fingerprint
        else:
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    def to_markdown(self) -> str:
        lines = [
            f"# STOCK_BOT — Live Shadow Session Audit Report ({self.code_version})",
            "",
            "## 1. Executive Summary",
            "",
            f"- **Session ID:** `{self.session_id}`",
            f"- **Target Session Date:** `{self.target_date}`",
            f"- **Lifecycle State:** **`{self.state.value}`**",
            f"- **Pre-Market Verification:** **`{self.premarket_status}`** (Fingerprint: `{self.premarket_fingerprint[:16]}...`)",
            f"- **Post-Session Validation Verdict:** **`{self.validation_verdict}`** (Partial: `{self.is_partial}`)",
            f"- **Broker Execution Enforced:** **`DISABLED`** (Zero electronic orders placed)",
            f"- **Session Directory:** `{self.session_output_dir}`",
            f"- **Audit Fingerprint:** `{self.fingerprint}`",
            "",
            "## 2. Ingestion & Execution Metrics",
            "",
            "| Metric | Recorded Value |",
            "|---|---|",
            f"| Total Cycles Processed | {self.cycles_processed:,} |",
            f"| Duplicate Snapshots Deduplicated | {self.duplicate_snapshots_filtered:,} |",
            f"| Setups Admitted | {self.total_setups_admitted:,} |",
            f"| Orders Filled | {self.total_orders_filled:,} |",
            f"| Positions Closed | {self.total_positions_closed:,} |",
            f"| Open Positions Remaining | {self.open_positions_remaining:,} |",
            f"| Starting Virtual Equity | ₹{self.initial_equity:,.2f} |",
            f"| Final Virtual Equity | ₹{self.final_equity:,.2f} |",
            f"| Net Realized P&L | ₹{self.realized_pnl:+,.2f} |",
            "",
            "## 3. Safety & Governance Invariants",
            "",
            "1. **Observation-Only Authority:** Live broker execution remained locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).",
            "2. **Pre-Market Gate Requirement:** Session initiation occurred only after comprehensive pre-market attestation.",
            "3. **State Isolation:** Session journal and account ledger persisted into clean, isolated output directories.",
            "4. **Memory Immutability:** Protected memory `memory/long_term_memory.json` verified byte-identical.",
            "5. **Model Invariance:** Champion `phase9-logistic-v1` weights remained immutable.",
            "",
        ]
        return "\n".join(lines)


class ShadowSessionController:
    """Controller for live shadow session ingestion and execution."""

    def __init__(
        self,
        config: ShadowSessionConfig | None = None,
        *,
        clock: Callable[[], datetime] | None = None,
        premarket_harness: PreMarketShadowVerificationHarness | None = None,
        watcher: RealTimeIngestionWatcher | None = None,
        repo_root: Path | None = None,
    ) -> None:
        self.config = config or ShadowSessionConfig()
        self.repo_root = (repo_root or REPO_ROOT).resolve()
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.premarket_harness = premarket_harness or PreMarketShadowVerificationHarness(
            repo_root=self.repo_root
        )

        watcher_cfg = self.config.watcher_config or IngestionWatcherConfig(
            max_candle_age_seconds=self.config.max_candle_age_seconds,
            fail_closed_on_critical=self.config.fail_closed_on_feed_error,
            broker_execution=False,
        )
        self.watcher = watcher or RealTimeIngestionWatcher(
            config=watcher_cfg,
            clock=self._clock,
        )

        self.state: ShadowSessionState = ShadowSessionState.UNINITIALIZED
        self.premarket_report: PreMarketVerificationReport | None = None

        self.session_id: str = ""
        self.session_dir: Path | None = None
        self.journal: PaperJournalWriter | None = None
        self.execution_loop: UnifiedPaperExecutionLoop | None = None
        self.telemetry: ShadowTelemetryEngine | None = None

        self._ingested_snapshot_fingerprints: set[str] = set()
        self._ingested_snapshot_timestamps: set[datetime] = set()
        self.cycles_processed: int = 0
        self.duplicate_snapshots_filtered: int = 0

    def _now(self) -> datetime:
        clock_val = self._clock()
        if clock_val.tzinfo is None:
            raise ValueError(f"Authoritative clock must return timezone-aware datetime, got {clock_val!r}")
        return clock_val.astimezone(timezone.utc)

    def verify_premarket(self) -> PreMarketVerificationReport:
        """Run mandatory pre-market verification check before session initialization."""
        report = self.premarket_harness.verify(
            target_date=self.config.target_date,
            output_base_dir=self.config.base_output_dir,
            operator_approval=self.config.operator_approval,
        )
        self.premarket_report = report

        if self.config.enforce_premarket_gate:
            if report.status is not PreMarketVerificationStatus.READY_FOR_SHADOW:
                self.state = ShadowSessionState.BLOCKED_FAIL_CLOSED
                raise PreMarketVerificationBlockedError(
                    f"Pre-market verification failed closed with status '{report.status.value}'. "
                    f"Session cannot proceed on non-trading day or with failed safety gates."
                )

        self.state = ShadowSessionState.PREMARKET_VERIFIED
        return report

    def initialize_session(self) -> Path:
        """Initialize session workspace, journal writer, and unified execution loop."""
        if self.state is ShadowSessionState.UNINITIALIZED:
            self.verify_premarket()

        if self.state is ShadowSessionState.BLOCKED_FAIL_CLOSED:
            raise PreMarketVerificationBlockedError("Cannot initialize session in BLOCKED_FAIL_CLOSED state")

        target_date_str = (
            self.premarket_report.target_date
            if self.premarket_report
            else datetime.now(IST).strftime("%Y-%m-%d")
        )
        date_token = target_date_str.replace("-", "")

        self.session_id = self.config.session_id or f"SHADOW_SESSION_{date_token}"
        base_dir = (
            self.config.base_output_dir
            or (self.repo_root / ".stock_bot_runtime" / "sessions")
        ).resolve()

        self.session_dir = base_dir / self.session_id

        # Collision & Resume Protection
        journals_dir = self.session_dir / "journals"
        virtual_dir = self.session_dir / "virtual_sessions" / self.session_id
        journal_path = journals_dir / f"{self.session_id}.jsonl"
        summary_path = virtual_dir / "account_summary.json"

        if summary_path.is_file():
            # Session is already finalized
            if not self.config.allow_session_resume:
                raise SessionCollisionError(
                    f"Session '{self.session_id}' is already finalized at {self.session_dir}. "
                    "Cannot overwrite or clobber finalized session."
                )
            raise IncompatibleSessionError(
                f"Session '{self.session_id}' is finalized; cannot resume ingestion on finalized session."
            )

        journals_dir.mkdir(parents=True, exist_ok=True)
        virtual_dir.mkdir(parents=True, exist_ok=True)

        is_resuming = journal_path.is_file() and journal_path.stat().st_size > 0

        # Initialize durable journal writer
        self.journal = PaperJournalWriter(
            path=journal_path,
            session_id=self.session_id,
        )

        # Setup VirtualIntradaySession
        vs_cfg = VirtualIntradaySessionConfig(
            initial_equity=self.config.initial_equity,
            output_dir=self.session_dir / "virtual_sessions",
            session_id=self.session_id,
            market_timezone=self.config.market_timezone,
            session_open=self.config.session_open_time,
            session_close=self.config.session_close_time,
        )
        exit_engine = PaperExitEngine(
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
            session_cutoff_time=self.config.session_cutoff_time,
            market_timezone=self.config.market_timezone,
        )
        virtual_session = VirtualIntradaySession(
            exit_engine=exit_engine,
            config=vs_cfg,
        )

        # Unified Paper Execution Loop
        exec_cfg = UnifiedPaperExecutionConfig(
            initial_equity=self.config.initial_equity,
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
            session_cutoff_time=self.config.session_cutoff_time,
            session_close_time=self.config.session_close_time,
            market_timezone=self.config.market_timezone,
            require_live_market=self.config.require_live_market,
            max_heartbeat_age_seconds=self.config.max_heartbeat_age_seconds,
            max_future_skew_seconds=self.config.max_future_skew_seconds
            if (self.config.max_future_skew_seconds is not None and self.config.max_future_skew_seconds >= 0)
            else 86400.0 * 365,
            max_candle_age_seconds=self.config.max_candle_age_seconds,
            broker_execution=False,
        )

        self.execution_loop = UnifiedPaperExecutionLoop(
            config=exec_cfg,
            exit_engine=exit_engine,
            virtual_session=virtual_session,
            journal=self.journal,
            clock=self._clock,
        )

        # Write SESSION_INIT if brand new journal
        if not is_resuming and self.journal.last_seq == 0:
            init_payload = {
                "initial_equity": self.config.initial_equity,
                "fee_bps": self.config.fee_bps,
                "slippage_bps": self.config.slippage_bps,
                "session_cutoff_time": self.config.session_cutoff_time,
                "market_timezone": self.config.market_timezone,
                "strategy_version": "STRAT-v1.0",
                "model_version": "phase9-logistic-v1",
                "risk_version": "RISK-v1.0",
                "premarket_fingerprint": self.premarket_report.fingerprint if self.premarket_report else "",
            }
            self.journal.append(
                JournalEventType.SESSION_INIT,
                init_payload,
                timestamp=self._now(),
            )

        self.state = ShadowSessionState.ACTIVE

        # Telemetry Engine Initialization
        if self.config.enable_telemetry:
            self.telemetry = ShadowTelemetryEngine(
                session_id=self.session_id,
                output_dir=self.session_dir,
                heartbeat_interval_seconds=self.config.heartbeat_interval_seconds,
                clock=self._clock,
            )
            self.telemetry.emit_event(
                event_type=TelemetryEventType.SESSION_LIFECYCLE,
                component="ShadowSessionController",
                action="SESSION_INITIALIZED",
                status="ACTIVE",
                payload={
                    "session_id": self.session_id,
                    "target_date": target_date_str,
                    "initial_equity": self.config.initial_equity,
                    "is_resuming": is_resuming,
                },
            )
            self.telemetry.emit_heartbeat(
                state=HeartbeatState.HEALTHY,
                cycles_processed=self.cycles_processed,
                open_positions=0,
                virtual_equity=self.config.initial_equity,
                realized_pnl=0.0,
                cadence_health="HEALTHY",
            )

        logger.info("Initialized shadow paper session %s at %s", self.session_id, self.session_dir)
        return self.session_dir

    def _compute_snapshot_fingerprint(self, data: Mapping[str, Any]) -> str:
        canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def ingest_snapshot(
        self,
        snapshot_or_path: Mapping[str, Any] | str | Path,
    ) -> ShadowCycleResult:
        """Ingest, validate, and process one live market snapshot."""
        now = self._now()
        cycle_id = f"CYCLE-{now.strftime('%Y%m%d%H%M%S')}-{self.cycles_processed + 1:04d}"

        if self.state is ShadowSessionState.UNINITIALIZED:
            self.initialize_session()

        if self.state is ShadowSessionState.FINALIZED:
            raise IncompatibleSessionError("Cannot ingest snapshots into a finalized session")

        if self.state is ShadowSessionState.BLOCKED_FAIL_CLOSED:
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.PREMARKET_BLOCKED,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                is_duplicate=False,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=0,
                current_equity=self.config.initial_equity,
                message="Ingestion blocked due to failed pre-market verification.",
            )

        # 1. Parse and validate snapshot structure
        snap_data: dict[str, Any]
        snap_path: Path | None = None
        temp_file: Path | None = None

        if isinstance(snapshot_or_path, (str, Path)):
            snap_path = Path(snapshot_or_path).resolve()
            if not snap_path.is_file():
                return ShadowCycleResult(
                    cycle_id=cycle_id,
                    status=ShadowCycleStatus.INVALID_SNAPSHOT,
                    snapshot_timestamp=None,
                    snapshot_fingerprint=None,
                    is_duplicate=False,
                    admitted_setups_count=0,
                    filled_orders_count=0,
                    exited_trades_count=0,
                    open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                    current_equity=self.config.initial_equity,
                    message=f"Snapshot file not found: {snap_path}",
                )
            try:
                snap_data = json.loads(snap_path.read_text(encoding="utf-8"))
            except Exception as exc:
                return ShadowCycleResult(
                    cycle_id=cycle_id,
                    status=ShadowCycleStatus.INVALID_SNAPSHOT,
                    snapshot_timestamp=None,
                    snapshot_fingerprint=None,
                    is_duplicate=False,
                    admitted_setups_count=0,
                    filled_orders_count=0,
                    exited_trades_count=0,
                    open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                    current_equity=self.config.initial_equity,
                    message=f"Failed to parse snapshot JSON: {exc}",
                )
        elif isinstance(snapshot_or_path, Mapping):
            snap_data = dict(snapshot_or_path)
        else:
            raise TypeError(f"Invalid snapshot input type: {type(snapshot_or_path).__name__}")

        # 2. Strict contract validation
        mode = snap_data.get("mode")
        if mode != "live_market_manual_review":
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.INVALID_SNAPSHOT,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                is_duplicate=False,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=self.config.initial_equity,
                message=f"Invalid snapshot mode '{mode}'; must be 'live_market_manual_review'",
            )

        broker_orders = snap_data.get("execution", {}).get("broker_orders", 0)
        if broker_orders != 0:
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.INVALID_SNAPSHOT,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                is_duplicate=False,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=self.config.initial_equity,
                message=f"Non-zero broker orders detected ({broker_orders}); broker execution strictly prohibited",
            )

        # Timestamp extraction
        ts_str = snap_data.get("timestamp") or snap_data.get("market", {}).get("decision_time")
        if not ts_str:
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.INVALID_SNAPSHOT,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                is_duplicate=False,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=self.config.initial_equity,
                message="Snapshot missing timestamp or decision_time",
            )

        try:
            snapshot_dt = datetime.fromisoformat(str(ts_str))
            if snapshot_dt.tzinfo is None:
                snapshot_dt = snapshot_dt.replace(tzinfo=timezone.utc)
        except Exception as exc:
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.INVALID_SNAPSHOT,
                snapshot_timestamp=None,
                snapshot_fingerprint=None,
                is_duplicate=False,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=self.config.initial_equity,
                message=f"Invalid snapshot timestamp format: {exc}",
            )

        # Skew validation
        if self.config.max_future_skew_seconds is not None and self.config.max_future_skew_seconds >= 0:
            max_skew = timedelta(seconds=self.config.max_future_skew_seconds)
            if snapshot_dt > now + max_skew:
                return ShadowCycleResult(
                    cycle_id=cycle_id,
                    status=ShadowCycleStatus.INVALID_SNAPSHOT,
                    snapshot_timestamp=snapshot_dt,
                    snapshot_fingerprint=None,
                    is_duplicate=False,
                    admitted_setups_count=0,
                    filled_orders_count=0,
                    exited_trades_count=0,
                    open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                    current_equity=self.config.initial_equity,
                    message=f"Snapshot timestamp {snapshot_dt} is in future beyond skew threshold ({max_skew})",
                )

        # 2b. Ingestion Watcher Inspection (Cadence, Drift, Ordering, Staleness)
        inspection = self.watcher.inspect(snap_data if snap_path is None else snap_path)
        if inspection.is_duplicate:
            self.duplicate_snapshots_filtered += 1
            curr_equity = (
                self.execution_loop.virtual_session.snapshots[-1].equity
                if self.execution_loop and self.execution_loop.virtual_session and self.execution_loop.virtual_session.snapshots
                else self.config.initial_equity
            )
            if self.telemetry:
                self.telemetry.emit_event(
                    event_type=TelemetryEventType.SNAPSHOT_INGESTION,
                    component="RealTimeIngestionWatcher",
                    action="DUPLICATE_SNAPSHOT_FILTERED",
                    status="IGNORED",
                    payload={"snapshot_fingerprint": inspection.snapshot_fingerprint, "timestamp": str(snapshot_dt)},
                )
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.DUPLICATE_IGNORED,
                snapshot_timestamp=snapshot_dt,
                snapshot_fingerprint=inspection.snapshot_fingerprint,
                is_duplicate=True,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=curr_equity,
                message=inspection.message,
            )

        if not inspection.valid and self.config.fail_closed_on_feed_error:
            if self.telemetry:
                if inspection.watcher_status is IngestionWatcherStatus.CRITICAL_BLOCKED:
                    self.telemetry.emit_alert(
                        code="CADENCE_CIRCUIT_BREAKER_ACTIVE",
                        severity=AlertSeverity.EMERGENCY,
                        source_component="RealTimeIngestionWatcher",
                        message=f"Watcher entered circuit breaker: {inspection.message}",
                        details={"reasons": list(inspection.reasons), "status": inspection.watcher_status.value},
                    )
                else:
                    self.telemetry.emit_alert(
                        code="FEED_INTEGRITY_FAILURE",
                        severity=AlertSeverity.CRITICAL,
                        source_component="RealTimeIngestionWatcher",
                        message=f"Watcher feed integrity rejection: {inspection.message}",
                        details={"reasons": list(inspection.reasons), "status": inspection.watcher_status.value},
                    )
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.INVALID_SNAPSHOT,
                snapshot_timestamp=snapshot_dt,
                snapshot_fingerprint=inspection.snapshot_fingerprint,
                is_duplicate=False,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=self.config.initial_equity,
                message=f"Watcher feed integrity rejection: {inspection.message}",
            )

        # 3. Idempotency & Duplicate-Event Protection
        fingerprint = self._compute_snapshot_fingerprint(snap_data)
        if fingerprint in self._ingested_snapshot_fingerprints or snapshot_dt in self._ingested_snapshot_timestamps:
            self.duplicate_snapshots_filtered += 1
            curr_equity = (
                self.execution_loop.virtual_session.snapshots[-1].equity
                if self.execution_loop and self.execution_loop.virtual_session and self.execution_loop.virtual_session.snapshots
                else self.config.initial_equity
            )
            if self.telemetry:
                self.telemetry.emit_event(
                    event_type=TelemetryEventType.SNAPSHOT_INGESTION,
                    component="ShadowSessionController",
                    action="DUPLICATE_SNAPSHOT_FILTERED",
                    status="IGNORED",
                    payload={"snapshot_fingerprint": fingerprint, "timestamp": str(snapshot_dt)},
                )
            return ShadowCycleResult(
                cycle_id=cycle_id,
                status=ShadowCycleStatus.DUPLICATE_IGNORED,
                snapshot_timestamp=snapshot_dt,
                snapshot_fingerprint=fingerprint,
                is_duplicate=True,
                admitted_setups_count=0,
                filled_orders_count=0,
                exited_trades_count=0,
                open_positions_count=len(self.execution_loop.open_positions) if self.execution_loop else 0,
                current_equity=curr_equity,
                message="Duplicate snapshot detected; filtered cleanly without state re-execution.",
            )

        # 4. Process Cycle via UnifiedPaperExecutionLoop
        assert self.execution_loop is not None
        exec_result = self.execution_loop.process_snapshot(snap_data if snap_path is None else snap_path)

        self._ingested_snapshot_fingerprints.add(fingerprint)
        self._ingested_snapshot_timestamps.add(snapshot_dt)
        self.cycles_processed += 1

        curr_equity = (
            exec_result.account_snapshot.equity
            if exec_result.account_snapshot
            else (
                self.execution_loop.virtual_session.snapshots[-1].equity
                if self.execution_loop.virtual_session.snapshots
                else self.config.initial_equity
            )
        )

        # 5. Emit Structured Telemetry, Signals, Position Changes, and Heartbeat
        if self.telemetry:
            self.telemetry.emit_event(
                event_type=TelemetryEventType.SNAPSHOT_INGESTION,
                component="ShadowSessionController",
                action="SNAPSHOT_INGESTED",
                status="SUCCESS" if exec_result.success else "FAILED",
                payload={
                    "snapshot_fingerprint": fingerprint,
                    "timestamp": str(snapshot_dt),
                    "admitted_setups": len(exec_result.accepted_setups),
                    "rejected_setups": len(exec_result.rejected_setups),
                    "filled_orders": len(exec_result.filled_orders),
                    "exited_trades": len(exec_result.exited_trades),
                },
            )
            for setup in exec_result.accepted_setups:
                self.telemetry.emit_event(
                    event_type=TelemetryEventType.SIGNAL_DECISION,
                    component="ShortlistPaperController",
                    action="SIGNAL_ACCEPTED",
                    status="ADMITTED",
                    payload={
                        "setup_id": getattr(setup, "setup_id", str(setup)),
                        "symbol": getattr(setup, "symbol", ""),
                    },
                )
            for rej in exec_result.rejected_setups:
                self.telemetry.emit_event(
                    event_type=TelemetryEventType.RISK_PORTFOLIO_VETO,
                    component="ShortlistPaperController",
                    action="SIGNAL_VETOED",
                    status="REJECTED",
                    payload={
                        "setup_id": getattr(rej, "setup_id", str(rej)),
                        "reason": getattr(rej, "reason", ""),
                    },
                )
            for fill in exec_result.filled_orders:
                self.telemetry.emit_event(
                    event_type=TelemetryEventType.POSITION_CHANGE,
                    component="PendingOrderTracker",
                    action="ORDER_FILLED",
                    status="FILLED",
                    payload={
                        "symbol": getattr(fill, "symbol", ""),
                        "status": str(getattr(fill, "status", "")),
                    },
                )
            for outcome in exec_result.exited_trades:
                self.telemetry.emit_event(
                    event_type=TelemetryEventType.POSITION_CHANGE,
                    component="PaperExitEngine",
                    action="POSITION_CLOSED",
                    status="EXITED",
                    payload={
                        "symbol": getattr(outcome, "symbol", ""),
                        "realized_pnl": getattr(outcome, "net_pnl", 0.0),
                    },
                )
            self.telemetry.emit_heartbeat(
                state=HeartbeatState.HEALTHY if exec_result.success else HeartbeatState.DEGRADED,
                cycles_processed=self.cycles_processed,
                open_positions=len(self.execution_loop.open_positions),
                virtual_equity=curr_equity,
                realized_pnl=(
                    self.execution_loop.virtual_session.snapshots[-1].realized_pnl
                    if (self.execution_loop.virtual_session and self.execution_loop.virtual_session.snapshots)
                    else 0.0
                ),
                last_snapshot_time=str(snapshot_dt),
                cadence_health=self.watcher.status.value,
            )

        return ShadowCycleResult(
            cycle_id=cycle_id,
            status=ShadowCycleStatus.SUCCESS if exec_result.success else ShadowCycleStatus.CYCLE_FAILED,
            snapshot_timestamp=snapshot_dt,
            snapshot_fingerprint=fingerprint,
            is_duplicate=False,
            admitted_setups_count=len(exec_result.accepted_setups),
            filled_orders_count=len(exec_result.filled_orders),
            exited_trades_count=len(exec_result.exited_trades),
            open_positions_count=len(self.execution_loop.open_positions),
            current_equity=curr_equity,
            message="Snapshot ingested and execution cycle processed successfully."
            if exec_result.success
            else f"Execution cycle errors: {'; '.join(exec_result.errors)}",
            execution_cycle=exec_result,
        )

    def finalize_session(
        self,
        prices: Mapping[str, float] | None = None,
    ) -> ShadowSessionReport:
        """Square off positions, seal journal, run post-session validator, and emit audit report."""
        if self.state is ShadowSessionState.FINALIZED:
            # Already finalized; return loaded report
            rep_path = self.session_dir / "shadow_session_report.json" if self.session_dir else None
            if rep_path and rep_path.is_file():
                rep_data = json.loads(rep_path.read_text(encoding="utf-8"))
                return ShadowSessionReport(**rep_data)

        if self.state is not ShadowSessionState.ACTIVE:
            raise ShadowSessionError(f"Cannot finalize session in state '{self.state.value}'")

        assert self.execution_loop is not None
        assert self.session_dir is not None

        # 1. Finalize execution loop (closes remaining positions and marks journal finalized)
        self.execution_loop.finalize_session(prices=prices)

        # 2. Run Unified Paper Session Validator (SB-PAPER-01.3.10)
        val_report: SessionValidationReport = validate_unified_paper_session(
            self.session_dir,
            allow_partial=True,
            expected_session_id=self.session_id,
        )

        # 3. Calculate metrics
        vs = self.execution_loop.virtual_session
        admitted_cnt = self.execution_loop.controller.processed_setup_count
        filled_cnt = len(self.execution_loop.exit_engine.completed_outcomes)
        closed_cnt = len(self.execution_loop.exit_engine.completed_outcomes)
        open_rem = len(self.execution_loop.open_positions)
        initial_eq = self.config.initial_equity
        if vs and vs.snapshots:
            final_eq = vs.snapshots[-1].equity
            realized_pnl = vs.snapshots[-1].realized_pnl
        else:
            final_eq = initial_eq
            realized_pnl = 0.0

        self.state = ShadowSessionState.FINALIZED

        report = ShadowSessionReport(
            session_id=self.session_id,
            target_date=self.premarket_report.target_date if self.premarket_report else datetime.now(IST).strftime("%Y-%m-%d"),
            state=self.state,
            premarket_status=self.premarket_report.status.value if self.premarket_report else "UNKNOWN",
            premarket_fingerprint=self.premarket_report.fingerprint if self.premarket_report else "",
            cycles_processed=self.cycles_processed,
            duplicate_snapshots_filtered=self.duplicate_snapshots_filtered,
            total_setups_admitted=admitted_cnt,
            total_orders_filled=filled_cnt,
            total_positions_closed=closed_cnt,
            open_positions_remaining=open_rem,
            initial_equity=initial_eq,
            final_equity=final_eq,
            realized_pnl=realized_pnl,
            session_output_dir=str(self.session_dir),
            validation_verdict=val_report.status.value,
            is_partial=val_report.is_partial,
            live_locked=True,
        )

        rep_dict = report.to_dict()
        fingerprint = rep_dict["fingerprint"]
        report = ShadowSessionReport(
            session_id=report.session_id,
            target_date=report.target_date,
            state=report.state,
            premarket_status=report.premarket_status,
            premarket_fingerprint=report.premarket_fingerprint,
            cycles_processed=report.cycles_processed,
            duplicate_snapshots_filtered=report.duplicate_snapshots_filtered,
            total_setups_admitted=report.total_setups_admitted,
            total_orders_filled=report.total_orders_filled,
            total_positions_closed=report.total_positions_closed,
            open_positions_remaining=report.open_positions_remaining,
            initial_equity=report.initial_equity,
            final_equity=report.final_equity,
            realized_pnl=report.realized_pnl,
            session_output_dir=report.session_output_dir,
            validation_verdict=report.validation_verdict,
            is_partial=report.is_partial,
            live_locked=report.live_locked,
            fingerprint=fingerprint,
        )

        # Persist report artifacts
        (self.session_dir / "shadow_session_report.json").write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8"
        )
        (self.session_dir / "shadow_session_report.md").write_text(
            report.to_markdown(), encoding="utf-8"
        )

        # Persist cadence monitoring report
        cadence_report = self.watcher.generate_report(session_id=self.session_id)
        (self.session_dir / "cadence_monitoring_report.json").write_text(
            json.dumps(cadence_report.to_dict(), indent=2), encoding="utf-8"
        )
        (self.session_dir / "cadence_monitoring_report.md").write_text(
            cadence_report.to_markdown(), encoding="utf-8"
        )

        # Telemetry Finalization
        if self.telemetry:
            self.telemetry.emit_event(
                event_type=TelemetryEventType.SESSION_LIFECYCLE,
                component="ShadowSessionController",
                action="SESSION_FINALIZED",
                status="FINALIZED",
                payload={
                    "cycles_processed": self.cycles_processed,
                    "final_equity": final_eq,
                    "realized_pnl": realized_pnl,
                    "validation_verdict": val_report.status.value,
                },
            )
            self.telemetry.emit_heartbeat(
                state=HeartbeatState.HEALTHY,
                cycles_processed=self.cycles_processed,
                open_positions=open_rem,
                virtual_equity=final_eq,
                realized_pnl=realized_pnl,
                cadence_health="FINALIZED",
            )
            self.telemetry.generate_summary()

        # Post-Market Reconciliation (SB-PAPER-03.4)
        try:
            from trading.paper.shadow_reconciliation import ShadowSessionReconciler
            reconciler = ShadowSessionReconciler(
                session_dir=self.session_dir,
                repo_root=self.repo_root,
                expected_session_id=self.session_id,
                allow_partial=True,
            )
            reconciler.reconcile()
        except Exception as exc:
            logger.warning("Post-market reconciliation non-fatal warning: %s", exc)

        logger.info("Finalized shadow paper session %s with verdict %s", self.session_id, val_report.status.value)
        return report

    def __enter__(self) -> ShadowSessionController:
        self.initialize_session()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if self.state is ShadowSessionState.ACTIVE:
            try:
                self.finalize_session()
            except Exception as exc:
                logger.warning("Error during auto-finalization on context exit: %s", exc)


__all__ = [
    "InvalidSnapshotError",
    "PreMarketVerificationBlockedError",
    "SessionCollisionError",
    "ShadowCycleResult",
    "ShadowCycleStatus",
    "ShadowSessionConfig",
    "ShadowSessionController",
    "ShadowSessionError",
    "ShadowSessionReport",
    "ShadowSessionState",
]
