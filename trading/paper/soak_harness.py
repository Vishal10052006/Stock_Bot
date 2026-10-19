"""Live-Market Feed Paper Preflight & Soak Harness (SB-PAPER-01.4).

Provides an authoritative preflight verification and multi-symbol soak testing
harness connecting live or streaming market snapshots to the Unified Paper
Execution Loop:

1. LiveFeedPaperPreflight:
   - Broker execution safety invariant verification (broker orders = 0 locked).
   - Champion model verification (phase9-logistic-v1 weight hash match).
   - Protected memory immutability verification (memory/long_term_memory.json).
   - Market calendar and trading session verification (NSETradingCalendar).
   - Upstox / feed configuration and credential check (with simulated fallback).
   - Session output directory isolation and journal collision prevention.

2. LiveSnapshotWatcher:
   - Polls / watches authoritative operator snapshot artifacts (operator_snapshot.json).
   - Detects fresh 5-minute candle cycles by timestamp and content fingerprint.
   - Tolerates concurrent write latency with bounded retry backoff.
   - Cadence gap tracking and timing diagnostics.

3. LiveMarketPaperSoakHarness:
   - Manages bounded multi-candle or full-session live paper soak sessions.
   - Wires snapshots directly into UnifiedPaperExecutionLoop.
   - Enforces 15:15 IST entry cutoff and 15:30 IST square-off and finalization.
   - Seamlessly executes Unified Paper Session Validator (SB-PAPER-01.3.10) as
     authoritative acceptance gate upon session conclusion.
   - Persists structured preflight and soak reports (JSON and Markdown).
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import sys
import time
from typing import Any, Callable, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from market.data.historical.nse_calendar import NSETradingCalendar
from paper.virtual_session import VirtualIntradaySession, VirtualIntradaySessionConfig
from trading.paper.candle_ingestion import MultiSymbolCandleIngestionEngine
from trading.paper.execution_loop import (
    ExecutionCycleResult,
    UnifiedPaperExecutionConfig,
    UnifiedPaperExecutionLoop,
)
from trading.paper.exit_engine import PaperExitEngine
from trading.paper.paper_journal import PaperJournalWriter
from trading.paper.pending_order_tracker import PendingOrderTracker
from trading.paper.session_validator import (
    SessionValidationReport,
    SessionValidationStatus,
    validate_unified_paper_session,
)
from trading.paper.snapshot_adapter import SnapshotAdapter

logger = logging.getLogger("paper_soak_harness")

IST = ZoneInfo("Asia/Kolkata")
CHAMPION_MODEL_VERSION = "phase9-logistic-v1"
CHAMPION_MODEL_PATH = REPO_ROOT / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl"
CHAMPION_METADATA_PATH = REPO_ROOT / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl.json"
PROTECTED_MEMORY_PATH = REPO_ROOT / "memory" / "long_term_memory.json"
EXPECTED_MEMORY_HASH = "bf8544974573d438bf462f4ecbffb7f5aca5ea30df308ff3cd4b27ded4e2ae39"


class PreflightCheckStatus(str, Enum):
    """Evaluation status for an individual preflight check."""

    PASS = "PASS"
    FAIL = "FAIL"
    WARN = "WARN"
    BLOCKED = "BLOCKED"


@dataclass(frozen=True)
class PreflightCheckResult:
    """Outcome of an individual preflight gate."""

    name: str
    status: PreflightCheckStatus
    message: str
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PreflightReport:
    """Consolidated preflight readiness report."""

    overall_status: str
    can_proceed: bool
    session_id: str
    timestamp: str
    checks: tuple[PreflightCheckResult, ...]
    warnings: tuple[str, ...]
    errors: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_boundary": (
                "Authoritative preflight audit for live-market feed paper soak (SB-PAPER-01.4); "
                "verifies safety locks, model hash, protected memory, and feed readiness."
            ),
            "overall_status": self.overall_status,
            "can_proceed": self.can_proceed,
            "session_id": self.session_id,
            "timestamp": self.timestamp,
            "checks": [
                {
                    "name": c.name,
                    "status": c.status.value,
                    "message": c.message,
                    "details": c.details,
                }
                for c in self.checks
            ],
            "warnings": list(self.warnings),
            "errors": list(self.errors),
        }

    def to_markdown(self) -> str:
        lines = [
            f"# STOCK_BOT — Live Paper Feed Preflight Report (SB-PAPER-01.4)",
            f"**Session ID:** `{self.session_id}`  ",
            f"**Overall Status:** **`{self.overall_status}`** (Can Proceed: `{self.can_proceed}`)  ",
            f"**Timestamp:** `{self.timestamp}`  ",
            "",
            "## 1. Preflight Gates Checklist",
            "",
            "| Gate | Status | Findings |",
            "|---|---|---|",
        ]
        for c in self.checks:
            icon = "✓" if c.status is PreflightCheckStatus.PASS else ("⚠️" if c.status is PreflightCheckStatus.WARN else "❌")
            lines.append(f"| `{c.name}` | {icon} `{c.status.value}` | {c.message} |")

        if self.errors:
            lines.extend([
                "",
                f"### Critical Defect Blocks ({len(self.errors)})",
            ])
            for err in self.errors:
                lines.append(f"- ❌ {err}")

        if self.warnings:
            lines.extend([
                "",
                f"### Warnings ({len(self.warnings)})",
            ])
            for warn in self.warnings:
                lines.append(f"- ⚠️ {warn}")

        return "\n".join(lines) + "\n"


class LiveFeedPaperPreflight:
    """Performs rigorous preflight safety and integrity verification."""

    def __init__(
        self,
        *,
        calendar: NSETradingCalendar | None = None,
        allow_simulated_feed: bool = True,
        champion_model_path: Path = CHAMPION_MODEL_PATH,
        champion_metadata_path: Path = CHAMPION_METADATA_PATH,
        protected_memory_path: Path = PROTECTED_MEMORY_PATH,
    ) -> None:
        self.calendar = calendar or NSETradingCalendar()
        self.allow_simulated_feed = allow_simulated_feed
        self.champion_model_path = champion_model_path
        self.champion_metadata_path = champion_metadata_path
        self.protected_memory_path = protected_memory_path

    def verify_safety_locks(self) -> PreflightCheckResult:
        """Enforce strict broker execution disabling and zero-order invariants."""
        broker_flag = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
        if broker_flag in ("1", "true", "yes", "on"):
            return PreflightCheckResult(
                name="broker_safety_lock",
                status=PreflightCheckStatus.FAIL,
                message=f"STOCK_BOT_LIVE_BROKER_ENABLED is enabled ({broker_flag}); live broker execution strictly forbidden",
                details={"env_broker_flag": broker_flag},
            )
        return PreflightCheckResult(
            name="broker_safety_lock",
            status=PreflightCheckStatus.PASS,
            message="Broker execution strictly locked (STOCK_BOT_LIVE_BROKER_ENABLED=false)",
            details={"env_broker_flag": broker_flag, "live_broker_orders": 0},
        )

    def verify_champion_model(self) -> PreflightCheckResult:
        """Verify presence and exact SHA-256 weight hash of the champion model."""
        if not self.champion_model_path.is_file():
            return PreflightCheckResult(
                name="champion_model_integrity",
                status=PreflightCheckStatus.FAIL,
                message=f"Champion model artifact missing at {self.champion_model_path}",
                details={"path": str(self.champion_model_path)},
            )

        if not self.champion_metadata_path.is_file():
            return PreflightCheckResult(
                name="champion_model_integrity",
                status=PreflightCheckStatus.FAIL,
                message=f"Champion metadata missing at {self.champion_metadata_path}",
                details={"path": str(self.champion_metadata_path)},
            )

        try:
            meta = json.loads(self.champion_metadata_path.read_text(encoding="utf-8"))
            expected_sha = meta.get("artifact_sha256")
            if not expected_sha:
                return PreflightCheckResult(
                    name="champion_model_integrity",
                    status=PreflightCheckStatus.FAIL,
                    message="Champion metadata missing 'artifact_sha256'",
                )

            model_bytes = self.champion_model_path.read_bytes()
            actual_sha = hashlib.sha256(model_bytes).hexdigest()

            if actual_sha != expected_sha:
                return PreflightCheckResult(
                    name="champion_model_integrity",
                    status=PreflightCheckStatus.FAIL,
                    message=f"Model artifact SHA-256 mismatch (expected {expected_sha}, got {actual_sha})",
                    details={"expected": expected_sha, "actual": actual_sha},
                )

            return PreflightCheckResult(
                name="champion_model_integrity",
                status=PreflightCheckStatus.PASS,
                message=f"Champion model '{CHAMPION_MODEL_VERSION}' verified with SHA-256 {actual_sha[:12]}...",
                details={"model_version": CHAMPION_MODEL_VERSION, "sha256": actual_sha},
            )
        except Exception as exc:
            return PreflightCheckResult(
                name="champion_model_integrity",
                status=PreflightCheckStatus.FAIL,
                message=f"Error reading champion model: {exc}",
            )

    def verify_protected_memory(self) -> PreflightCheckResult:
        """Verify that long-term memory remains byte-for-byte pristine."""
        if not self.protected_memory_path.is_file():
            return PreflightCheckResult(
                name="protected_memory_integrity",
                status=PreflightCheckStatus.FAIL,
                message=f"Protected memory file missing at {self.protected_memory_path}",
            )

        try:
            content = self.protected_memory_path.read_bytes()
            actual_hash = hashlib.sha256(content).hexdigest()
            # Verify valid JSON
            json.loads(content.decode("utf-8"))

            if actual_hash != EXPECTED_MEMORY_HASH:
                return PreflightCheckResult(
                    name="protected_memory_integrity",
                    status=PreflightCheckStatus.WARN,
                    message=f"Protected memory modified from reference (SHA-256: {actual_hash[:12]}...)",
                    details={"sha256": actual_hash, "expected": EXPECTED_MEMORY_HASH},
                )

            return PreflightCheckResult(
                name="protected_memory_integrity",
                status=PreflightCheckStatus.PASS,
                message=f"Protected memory verified byte-for-byte (SHA-256: {actual_hash[:12]}...)",
                details={"sha256": actual_hash},
            )
        except Exception as exc:
            return PreflightCheckResult(
                name="protected_memory_integrity",
                status=PreflightCheckStatus.FAIL,
                message=f"Protected memory corrupted or unreadable: {exc}",
            )

    def verify_feed_and_auth(self) -> PreflightCheckResult:
        """Verify Upstox access token and network feed readiness."""
        token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
        has_token = bool(token and len(token) > 20)

        if has_token:
            return PreflightCheckResult(
                name="feed_and_auth_readiness",
                status=PreflightCheckStatus.PASS,
                message="Upstox authentication token present in environment",
                details={"token_length": len(token), "feed_mode": "LIVE_ENABLED"},
            )

        if self.allow_simulated_feed:
            return PreflightCheckResult(
                name="feed_and_auth_readiness",
                status=PreflightCheckStatus.WARN,
                message="UPSTOX_ACCESS_TOKEN not configured; operating in permitted simulated/file-feed mode",
                details={"feed_mode": "SIMULATED_FILE_FEED"},
            )

        return PreflightCheckResult(
            name="feed_and_auth_readiness",
            status=PreflightCheckStatus.BLOCKED,
            message="UPSTOX_ACCESS_TOKEN missing and simulated feed is disabled",
            details={"feed_mode": "BLOCKED"},
        )

    def verify_market_calendar(self, check_time: datetime | None = None) -> PreflightCheckResult:
        """Verify trading calendar status for the target session."""
        ref_dt = check_time or datetime.now(IST)
        ref_date = ref_dt.date()
        is_trading = self.calendar.is_trading_day(ref_date)
        session = self.calendar.get_session(ref_date)

        if not is_trading:
            return PreflightCheckResult(
                name="market_calendar_session",
                status=PreflightCheckStatus.WARN,
                message=f"Target date {ref_date} is not an official NSE equity trading day (weekend/holiday)",
                details={"date": ref_date.isoformat(), "is_trading_day": False},
            )

        return PreflightCheckResult(
            name="market_calendar_session",
            status=PreflightCheckStatus.PASS,
            message=f"Target date {ref_date} is a valid NSE trading day (09:15–15:30 IST)",
            details={
                "date": ref_date.isoformat(),
                "is_trading_day": True,
                "open": str(session.open_time) if session else "09:15",
                "close": str(session.close_time) if session else "15:30",
            },
        )

    def verify_output_isolation(
        self,
        output_dir: Path,
        session_id: str,
        *,
        allow_existing: bool = False,
    ) -> PreflightCheckResult:
        """Verify target journal and session directory collision protection."""
        journal_target = output_dir / "journals" / f"{session_id}.jsonl"
        summary_target = output_dir / "virtual_sessions" / session_id / "account_summary.json"

        if (journal_target.exists() or summary_target.exists()) and not allow_existing:
            return PreflightCheckResult(
                name="output_isolation_collision",
                status=PreflightCheckStatus.FAIL,
                message=f"Session artifacts already exist for session '{session_id}'; collision prevention active",
                details={
                    "journal_exists": journal_target.exists(),
                    "summary_exists": summary_target.exists(),
                },
            )

        return PreflightCheckResult(
            name="output_isolation_collision",
            status=PreflightCheckStatus.PASS,
            message=f"Output destination clean and isolated for session '{session_id}'",
            details={"journal_target": str(journal_target)},
        )

    def run_all(
        self,
        *,
        session_id: str,
        output_dir: Path,
        check_time: datetime | None = None,
        allow_existing: bool = False,
    ) -> PreflightReport:
        """Run all preflight gates and synthesize authoritative readiness report."""
        checks = [
            self.verify_safety_locks(),
            self.verify_champion_model(),
            self.verify_protected_memory(),
            self.verify_feed_and_auth(),
            self.verify_market_calendar(check_time),
            self.verify_output_isolation(output_dir, session_id, allow_existing=allow_existing),
        ]

        errors = [c.message for c in checks if c.status in (PreflightCheckStatus.FAIL, PreflightCheckStatus.BLOCKED)]
        warnings = [c.message for c in checks if c.status is PreflightCheckStatus.WARN]

        can_proceed = len(errors) == 0
        if any(c.status is PreflightCheckStatus.FAIL for c in checks):
            overall = "FAIL"
        elif any(c.status is PreflightCheckStatus.BLOCKED for c in checks):
            overall = "BLOCKED"
        elif any(c.name == "feed_and_auth_readiness" and c.status is PreflightCheckStatus.WARN for c in checks):
            overall = "SIMULATED_READY"
        else:
            overall = "READY"

        now_str = (check_time or datetime.now(timezone.utc)).isoformat()
        return PreflightReport(
            overall_status=overall,
            can_proceed=can_proceed,
            session_id=session_id,
            timestamp=now_str,
            checks=tuple(checks),
            warnings=tuple(warnings),
            errors=tuple(errors),
        )


@dataclass(frozen=True, slots=True)
class SnapshotTimingAudit:
    """Detailed timestamp breakdown for a single snapshot ingestion."""

    provider_event_time: str | None
    snapshot_generation_time: str | None
    file_publication_time: str | None
    watcher_read_time: str
    heartbeat_age_seconds: float
    is_fresh: bool
    is_out_of_order: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_event_time": self.provider_event_time,
            "snapshot_generation_time": self.snapshot_generation_time,
            "file_publication_time": self.file_publication_time,
            "watcher_read_time": self.watcher_read_time,
            "heartbeat_age_seconds": self.heartbeat_age_seconds,
            "is_fresh": self.is_fresh,
            "is_out_of_order": self.is_out_of_order,
        }


class LiveSnapshotWatcher:
    """Watches and streams authoritative operator snapshots as they arrive."""

    def __init__(
        self,
        snapshot_source: Path | str,
        *,
        poll_interval_seconds: float = 1.0,
        expected_cadence_seconds: float = 300.0,
        max_read_retries: int = 5,
        retry_delay_seconds: float = 0.2,
        max_heartbeat_age_seconds: float = 30.0,
        reject_out_of_order: bool = True,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.source_path = Path(snapshot_source).resolve()
        self.poll_interval = poll_interval_seconds
        self.expected_cadence = expected_cadence_seconds
        self.max_read_retries = max_read_retries
        self.retry_delay = retry_delay_seconds
        self.max_heartbeat_age_seconds = max_heartbeat_age_seconds
        self.reject_out_of_order = reject_out_of_order
        self._clock = clock

        self._last_content_hash: str | None = None
        self._last_generation_time: str | None = None
        self._last_snapshot_dt: datetime | None = None
        self._last_arrival_time: float | None = None
        self._observed_cycles: int = 0
        self._cadence_gaps: list[dict[str, Any]] = []
        self._timing_history: list[SnapshotTimingAudit] = []
        self._out_of_order_count: int = 0
        self._stale_count: int = 0
        self._timeouts_count: int = 0
        self._duplicate_count: int = 0

    @property
    def observed_cycles(self) -> int:
        return self._observed_cycles

    @property
    def cadence_gaps(self) -> tuple[dict[str, Any], ...]:
        return tuple(self._cadence_gaps)

    @property
    def timing_history(self) -> tuple[SnapshotTimingAudit, ...]:
        return tuple(self._timing_history)

    @property
    def last_timing(self) -> SnapshotTimingAudit | None:
        return self._timing_history[-1] if self._timing_history else None

    @property
    def out_of_order_count(self) -> int:
        return self._out_of_order_count

    @property
    def stale_count(self) -> int:
        return self._stale_count

    @property
    def timeouts_count(self) -> int:
        return self._timeouts_count

    @property
    def duplicate_count(self) -> int:
        return self._duplicate_count

    def _read_snapshot_safely(self) -> dict[str, Any] | None:
        """Read and parse snapshot with retry backoff against partial file writes."""
        if not self.source_path.exists():
            return None

        for attempt in range(self.max_read_retries):
            try:
                raw_bytes = self.source_path.read_bytes()
                if not raw_bytes:
                    time.sleep(self.retry_delay)
                    continue

                content_hash = hashlib.sha256(raw_bytes).hexdigest()
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, dict) or "views" not in parsed:
                    time.sleep(self.retry_delay)
                    continue

                # Content is genuinely new
                if content_hash == self._last_content_hash:
                    self._duplicate_count += 1
                    return None

                # Extract and audit lifecycle timestamps
                now_read = self._clock() if self._clock else datetime.now(timezone.utc)
                if now_read.tzinfo is None:
                    now_read = now_read.replace(tzinfo=timezone.utc)

                meta = parsed.get("metadata", {})
                prov_time = meta.get("source_event_time") or parsed.get("market", {}).get("candle_time")
                gen_time = meta.get("snapshot_generation_time") or parsed.get("timestamp")

                # Publication time from file modification timestamp
                pub_time: str | None = None
                try:
                    st = self.source_path.stat()
                    pub_time = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat()
                except OSError:
                    pass

                ts_val = parsed.get("timestamp") or gen_time or prov_time
                snap_dt: datetime | None = None
                if ts_val:
                    try:
                        snap_dt = datetime.fromisoformat(str(ts_val))
                        if snap_dt.tzinfo is None:
                            snap_dt = snap_dt.replace(tzinfo=timezone.utc)
                        else:
                            snap_dt = snap_dt.astimezone(timezone.utc)
                    except (ValueError, TypeError):
                        snap_dt = None

                heartbeat_age = 0.0
                is_fresh = True
                if snap_dt is not None:
                    heartbeat_age = max(0.0, (now_read - snap_dt).total_seconds())
                    if heartbeat_age > self.max_heartbeat_age_seconds:
                        is_fresh = False
                        self._stale_count += 1

                is_out_of_order = False
                if snap_dt is not None and self._last_snapshot_dt is not None:
                    if snap_dt < self._last_snapshot_dt:
                        is_out_of_order = True
                        self._out_of_order_count += 1
                        if self.reject_out_of_order:
                            self._last_content_hash = content_hash
                            audit = SnapshotTimingAudit(
                                provider_event_time=str(prov_time) if prov_time else None,
                                snapshot_generation_time=str(gen_time) if gen_time else None,
                                file_publication_time=pub_time,
                                watcher_read_time=now_read.isoformat(),
                                heartbeat_age_seconds=heartbeat_age,
                                is_fresh=is_fresh,
                                is_out_of_order=True,
                            )
                            self._timing_history.append(audit)
                            return None

                audit = SnapshotTimingAudit(
                    provider_event_time=str(prov_time) if prov_time else None,
                    snapshot_generation_time=str(gen_time) if gen_time else None,
                    file_publication_time=pub_time,
                    watcher_read_time=now_read.isoformat(),
                    heartbeat_age_seconds=heartbeat_age,
                    is_fresh=is_fresh,
                    is_out_of_order=is_out_of_order,
                )
                self._timing_history.append(audit)

                self._last_content_hash = content_hash
                if snap_dt is not None and not is_out_of_order:
                    self._last_snapshot_dt = snap_dt
                if gen_time:
                    self._last_generation_time = str(gen_time)
                return parsed
            except (json.JSONDecodeError, OSError):
                time.sleep(self.retry_delay)

        return None

    def poll_next(self, timeout_seconds: float | None = None) -> dict[str, Any] | None:
        """Poll until the next novel snapshot arrives or timeout expires."""
        start_mono = time.monotonic()
        while True:
            snapshot = self._read_snapshot_safely()
            if snapshot is not None:
                now_mono = time.monotonic()
                if self._last_arrival_time is not None:
                    delta = now_mono - self._last_arrival_time
                    if delta > (self.expected_cadence * 1.5):
                        self._cadence_gaps.append({
                            "cycle_index": self._observed_cycles + 1,
                            "interval_seconds": delta,
                            "expected_seconds": self.expected_cadence,
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                        })
                self._last_arrival_time = now_mono
                self._observed_cycles += 1
                return snapshot

            if timeout_seconds is not None and (time.monotonic() - start_mono) >= timeout_seconds:
                self._timeouts_count += 1
                return None

            time.sleep(self.poll_interval)

    def stream(
        self,
        max_cycles: int | None = None,
        cycle_timeout_seconds: float | None = None,
    ) -> Iterable[dict[str, Any]]:
        """Yield novel snapshots as they arrive until max_cycles or timeout."""
        cycles = 0
        while True:
            if max_cycles is not None and cycles >= max_cycles:
                break
            snap = self.poll_next(timeout_seconds=cycle_timeout_seconds)
            if snap is None:
                break
            yield snap
            cycles += 1


@dataclass(frozen=True)
class PaperSoakConfig:
    """Configuration for a multi-symbol live paper soak session."""

    session_id: str
    output_dir: Path | str
    snapshot_path: Path | str | None = None
    initial_equity: float = 100_000.0
    fee_bps: float = 5.0
    slippage_bps: float = 2.0
    session_cutoff_time: str = "15:15"
    session_close_time: str = "15:30"
    market_timezone: str = "Asia/Kolkata"
    max_cycles: int | None = None
    poll_interval_seconds: float = 1.0
    expected_cadence_seconds: float = 300.0
    cycle_timeout_seconds: float | None = None
    allow_simulated_feed: bool = True
    run_validator_gate: bool = True
    require_preflight_pass: bool = True
    broker_execution: bool = False

    def __post_init__(self) -> None:
        if self.broker_execution:
            raise ValueError("broker_execution must strictly remain False")
        if not self.session_id.strip():
            raise ValueError("session_id must not be empty")
        if self.initial_equity <= 0:
            raise ValueError("initial_equity must be positive")


@dataclass(frozen=True)
class PaperSoakReport:
    """Comprehensive execution report for a live paper soak run."""

    session_id: str
    status: str
    preflight_report: PreflightReport
    cycles_processed: int
    cadence_gaps_count: int
    cadence_gaps: tuple[dict[str, Any], ...]
    total_trades_completed: int
    initial_equity: float
    final_equity: float
    realized_pnl: float
    unrealized_pnl: float
    validation_report: SessionValidationReport | None
    artifacts: dict[str, str]
    watcher_diagnostics: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        if self.status != "COMPLETED":
            return False
        if self.validation_report:
            return self.validation_report.passed
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "claim_boundary": (
                "Authoritative live-market feed paper soak execution report (SB-PAPER-01.4); "
                "evaluates preflight gates, cycle cadence, trade lifecycle, and post-session validation."
            ),
            "session_id": self.session_id,
            "status": self.status,
            "passed": self.passed,
            "preflight": self.preflight_report.to_dict(),
            "cycles_processed": self.cycles_processed,
            "cadence_gaps_count": self.cadence_gaps_count,
            "cadence_gaps": list(self.cadence_gaps),
            "total_trades_completed": self.total_trades_completed,
            "initial_equity": self.initial_equity,
            "final_equity": self.final_equity,
            "realized_pnl": self.realized_pnl,
            "unrealized_pnl": self.unrealized_pnl,
            "validation": self.validation_report.to_dict() if self.validation_report else None,
            "artifacts": self.artifacts,
            "watcher_diagnostics": self.watcher_diagnostics,
        }

    def to_markdown(self) -> str:
        lines = [
            f"# STOCK_BOT — Live Paper Feed Soak Report (SB-PAPER-01.4)",
            f"**Session ID:** `{self.session_id}`  ",
            f"**Status:** **`{self.status}`** (Passed: `{self.passed}`)  ",
            "",
            "## 1. Execution Summary",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Preflight Status | `{self.preflight_report.overall_status}` |",
            f"| Cycles Processed | {self.cycles_processed:,} |",
            f"| Cadence Gaps | {self.cadence_gaps_count} |",
            f"| Completed Trades | {self.total_trades_completed:,} |",
            f"| Initial Equity | ₹{self.initial_equity:,.2f} |",
            f"| Final Equity | ₹{self.final_equity:,.2f} |",
            f"| Realized P&L | ₹{self.realized_pnl:+,.2f} |",
            f"| Broker Orders | 0 (LOCKED) |",
        ]

        if self.validation_report:
            vr = self.validation_report
            lines.extend([
                "",
                "## 2. Session Validation Gate (SB-PAPER-01.3.10)",
                "",
                f"**Validation Status:** **`{vr.status.value}`** (Finalized: `{vr.is_finalized}`)  ",
            ])
            if vr.issues:
                lines.append(f"### Validation Defects ({len(vr.issues)})")
                for issue in vr.issues:
                    lines.append(f"- ❌ {issue}")
            else:
                lines.append("✓ **All journal, state-machine, and ledger reconciliation invariants verified.**")

        if self.cadence_gaps:
            lines.extend([
                "",
                "## 3. Cadence Gaps Observed",
                "",
                "| Cycle | Observed Interval | Expected | Timestamp |",
                "|---|---|---|---|",
            ])
            for gap in self.cadence_gaps:
                lines.append(
                    f"| {gap['cycle_index']} | {gap['interval_seconds']:.1f}s | {gap['expected_seconds']:.1f}s | {gap['timestamp']} |"
                )

        lines.extend([
            "",
            "## 4. Persisted Artifacts",
            "",
        ])
        for name, path_str in sorted(self.artifacts.items()):
            lines.append(f"- **{name}:** `{path_str}`")

        return "\n".join(lines) + "\n"


class LiveMarketPaperSoakHarness:
    """Authoritative harness for executing live paper preflight and soak sessions."""

    def __init__(
        self,
        config: PaperSoakConfig,
        *,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config
        self._clock = clock
        self.output_dir = Path(config.output_dir).resolve()
        self.session_output_dir = self.output_dir / "virtual_sessions" / config.session_id
        self.preflight = LiveFeedPaperPreflight(allow_simulated_feed=config.allow_simulated_feed)

    def run_preflight(self, check_time: datetime | None = None) -> PreflightReport:
        """Execute preflight safety and readiness inspection."""
        return self.preflight.run_all(
            session_id=self.config.session_id,
            output_dir=self.output_dir,
            check_time=check_time,
        )

    def run_soak(
        self,
        *,
        snapshot_feed: Iterable[Mapping[str, Any]] | None = None,
        check_time: datetime | None = None,
    ) -> PaperSoakReport:
        """Execute the end-to-end live paper soak workflow."""
        artifacts: dict[str, str] = {}
        now_dt = check_time or (self._clock() if self._clock else datetime.now(timezone.utc))

        # 1. Run Preflight Inspection
        preflight_report = self.run_preflight(check_time=now_dt)

        # Persist preflight reports
        self.session_output_dir.mkdir(parents=True, exist_ok=True)
        preflight_json = self.session_output_dir / "preflight_report.json"
        preflight_md = self.session_output_dir / "preflight_report.md"
        preflight_json.write_text(json.dumps(preflight_report.to_dict(), indent=2), encoding="utf-8")
        preflight_md.write_text(preflight_report.to_markdown(), encoding="utf-8")
        artifacts["preflight_report_json"] = str(preflight_json)
        artifacts["preflight_report_md"] = str(preflight_md)

        if self.config.require_preflight_pass and not preflight_report.can_proceed:
            return PaperSoakReport(
                session_id=self.config.session_id,
                status="PREFLIGHT_BLOCKED",
                preflight_report=preflight_report,
                cycles_processed=0,
                cadence_gaps_count=0,
                cadence_gaps=(),
                total_trades_completed=0,
                initial_equity=self.config.initial_equity,
                final_equity=self.config.initial_equity,
                realized_pnl=0.0,
                unrealized_pnl=0.0,
                validation_report=None,
                artifacts=artifacts,
            )

        # 2. Wire Output Paths & Unified Execution Loop
        journal_path = self.output_dir / "journals" / f"{self.config.session_id}.jsonl"
        journal_writer = PaperJournalWriter(
            journal_path,
            session_id=self.config.session_id,
            auto_create_parent=True,
        )
        artifacts["journal"] = str(journal_path)

        exit_engine = PaperExitEngine(
            fee_bps=self.config.fee_bps,
            slippage_bps=self.config.slippage_bps,
            session_cutoff_time=self.config.session_cutoff_time,
            market_timezone=self.config.market_timezone,
        )

        vs_cfg = VirtualIntradaySessionConfig(
            initial_equity=self.config.initial_equity,
            output_dir=self.output_dir / "virtual_sessions",
            session_id=self.config.session_id,
            market_timezone=self.config.market_timezone,
            session_open="09:15",
            session_close=self.config.session_close_time,
        )
        virtual_session = VirtualIntradaySession(
            exit_engine=exit_engine,
            config=vs_cfg,
        )

        loop_config = UnifiedPaperExecutionConfig(
            initial_equity=self.config.initial_equity,
            session_cutoff_time=self.config.session_cutoff_time,
            session_close_time=self.config.session_close_time,
            market_timezone=self.config.market_timezone,
            require_live_market=False,
            max_heartbeat_age_seconds=10_000_000.0 if self.config.allow_simulated_feed else 30.0,
            max_candle_age_seconds=10_000_000.0 if self.config.allow_simulated_feed else 300.0,
            broker_execution=False,
        )

        # Seed initial clock from first snapshot if available
        first_snap_ts: datetime | None = None
        if snapshot_feed is not None:
            feed_list = list(snapshot_feed)
            snapshot_feed = feed_list
            if feed_list:
                ts_str = feed_list[0].get("timestamp") or feed_list[0].get("metadata", {}).get("snapshot_generation_time")
                if ts_str:
                    try:
                        first_snap_ts = datetime.fromisoformat(str(ts_str))
                    except Exception:
                        pass
        elif self.config.snapshot_path and Path(self.config.snapshot_path).is_file():
            try:
                first_raw = json.loads(Path(self.config.snapshot_path).read_text(encoding="utf-8"))
                ts_str = first_raw.get("timestamp") or first_raw.get("metadata", {}).get("snapshot_generation_time")
                if ts_str:
                    first_snap_ts = datetime.fromisoformat(str(ts_str))
            except Exception:
                pass

        active_sim_clock = [first_snap_ts or now_dt]

        def soak_clock() -> datetime:
            return active_sim_clock[0]

        def _advance_clock_if_simulated(snap_payload: Mapping[str, Any]) -> None:
            if self.config.allow_simulated_feed:
                ts_val = snap_payload.get("timestamp") or snap_payload.get("metadata", {}).get("snapshot_generation_time")
                if ts_val:
                    try:
                        active_sim_clock[0] = datetime.fromisoformat(str(ts_val))
                    except Exception:
                        pass

        loop = UnifiedPaperExecutionLoop(
            config=loop_config,
            exit_engine=exit_engine,
            virtual_session=virtual_session,
            journal=journal_writer,
            clock=self._clock or soak_clock,
        )

        # 3. Stream / Poll Snapshot Cycles
        cycles_count = 0
        cadence_gaps: list[dict[str, Any]] = []
        last_cycle_charts: dict[str, list[dict[str, Any]]] = {}
        watcher: LiveSnapshotWatcher | None = None

        if snapshot_feed is not None:
            # Injected snapshot feed (for deterministic testing & soak feeds)
            for snap in snapshot_feed:
                if self.config.max_cycles is not None and cycles_count >= self.config.max_cycles:
                    break
                _advance_clock_if_simulated(snap)
                loop.process_snapshot(snap)
                cycles_count += 1
                last_cycle_charts = snap.get("views", {}).get("charts", {})
        elif self.config.snapshot_path:
            watcher = LiveSnapshotWatcher(
                self.config.snapshot_path,
                poll_interval_seconds=self.config.poll_interval_seconds,
                expected_cadence_seconds=self.config.expected_cadence_seconds,
                max_heartbeat_age_seconds=10_000_000.0 if self.config.allow_simulated_feed else 30.0,
                clock=self._clock,
            )
            cycle_timeout = (
                self.config.cycle_timeout_seconds
                if self.config.cycle_timeout_seconds is not None
                else max(30.0, self.config.expected_cadence_seconds * 1.5)
            )
            while True:
                if self.config.max_cycles is not None and cycles_count >= self.config.max_cycles:
                    break
                snap = watcher.poll_next(timeout_seconds=cycle_timeout)
                if snap is None:
                    break
                _advance_clock_if_simulated(snap)
                loop.process_snapshot(snap)
                cycles_count += 1
                last_cycle_charts = snap.get("views", {}).get("charts", {})
            cadence_gaps.extend(watcher.cadence_gaps)

        # 4. Finalize Session (Clean square-off if complete, or partial state)
        is_partial = False
        final_prices: dict[str, float] = {}
        for sym, bars in last_cycle_charts.items():
            if bars:
                final_prices[sym] = float(bars[-1]["close"])

        # If cycles were observed, finalize cleanly
        if cycles_count > 0:
            loop.finalize_session(prices=final_prices)
        else:
            is_partial = True

        ledger_file = self.session_output_dir / "account_ledger.jsonl"
        summary_file = self.session_output_dir / "account_summary.json"
        if ledger_file.exists():
            artifacts["ledger"] = str(ledger_file)
        if summary_file.exists():
            artifacts["summary"] = str(summary_file)

        # Read summary metrics
        fin_eq = self.config.initial_equity
        realized_tot = 0.0
        unrealized_tot = 0.0
        completed_trades = len(exit_engine.completed_outcomes)

        if summary_file.exists():
            try:
                s_data = json.loads(summary_file.read_text(encoding="utf-8"))
                fin_eq = float(s_data.get("final_equity", fin_eq))
                realized_tot = float(s_data.get("realized_pnl", 0.0))
                unrealized_tot = float(s_data.get("unrealized_pnl", 0.0))
            except Exception:
                pass

        # 5. Authoritative Session Validation Acceptance Gate (SB-PAPER-01.3.10)
        validation_report: SessionValidationReport | None = None
        if self.config.run_validator_gate and journal_path.exists():
            validation_report = validate_unified_paper_session(
                self.output_dir,
                expected_session_id=self.config.session_id,
                allow_partial=is_partial,
            )

        status_str = "COMPLETED" if (validation_report and validation_report.passed) else ("PARTIAL" if is_partial else "FAILED")

        watcher_diag: dict[str, Any] = {}
        if watcher is not None:
            watcher_diag = {
                "observed_cycles": watcher.observed_cycles,
                "cadence_gaps_count": len(watcher.cadence_gaps),
                "out_of_order_count": watcher.out_of_order_count,
                "stale_count": watcher.stale_count,
                "timeouts_count": watcher.timeouts_count,
                "duplicate_count": watcher.duplicate_count,
                "latest_timing": watcher.last_timing.to_dict() if watcher.last_timing else None,
            }

        soak_report = PaperSoakReport(
            session_id=self.config.session_id,
            status=status_str,
            preflight_report=preflight_report,
            cycles_processed=cycles_count,
            cadence_gaps_count=len(cadence_gaps),
            cadence_gaps=tuple(cadence_gaps),
            total_trades_completed=completed_trades,
            initial_equity=self.config.initial_equity,
            final_equity=fin_eq,
            realized_pnl=realized_tot,
            unrealized_pnl=unrealized_tot,
            validation_report=validation_report,
            artifacts=artifacts,
            watcher_diagnostics=watcher_diag,
        )

        # 6. Persist Soak Reports
        soak_json = self.session_output_dir / "soak_report.json"
        soak_md = self.session_output_dir / "soak_report.md"
        soak_json.write_text(json.dumps(soak_report.to_dict(), indent=2), encoding="utf-8")
        soak_md.write_text(soak_report.to_markdown(), encoding="utf-8")
        artifacts["soak_report_json"] = str(soak_json)
        artifacts["soak_report_md"] = str(soak_md)

        return soak_report
