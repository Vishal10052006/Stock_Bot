"""Process Supervisor for STOCK_BOT Daily Observation Scheduler.

Provides production-grade supervision with:
1. Automatic restart on unexpected process termination.
2. Exponential backoff restart delays (5s, 10s, 20s, 40s, max 60s).
3. Crash loop protection (max 5 restarts per 300-second window).
4. Signal forwarding (SIGTERM, SIGINT) for graceful shutdown.
5. Structured lifecycle event logging to JSONL.
6. Supervisor state and health persistence.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger("stock_bot_supervisor")


@dataclass(frozen=True, slots=True)
class SupervisorLifecycleEvent:
    """Immutable audit record for supervisor and process lifecycle events."""

    event_id: str
    event_type: str
    timestamp: str
    pid: int | None
    child_pid: int | None
    session_id: str | None
    recovery_generation: int
    exit_code: int | None
    details: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ProcessSupervisor:
    """Supervises the DailyObservationScheduler daemon process."""

    def __init__(
        self,
        repo_root: Path | str | None = None,
        command: Sequence[str] | None = None,
        max_restarts: int = 5,
        restart_window_seconds: float = 300.0,
        initial_backoff_seconds: float = 5.0,
        max_backoff_seconds: float = 60.0,
        backoff_multiplier: float = 2.0,
        graceful_timeout_seconds: float = 15.0,
    ) -> None:
        self.repo_root = Path(repo_root) if repo_root else Path(__file__).resolve().parent.parent.parent
        self.runtime_dir = self.repo_root / ".stock_bot_runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)

        self.events_log_path = self.runtime_dir / "scheduler_lifecycle_events.jsonl"
        self.status_path = self.runtime_dir / "supervisor_status.json"
        self.supervisor_pid_path = self.runtime_dir / "supervisor.pid"

        if command is not None:
            self.command = list(command)
        else:
            python_bin = self.repo_root / ".venv" / "bin" / "python3"
            if not python_bin.exists():
                python_bin = Path(sys.executable)
            script_path = self.repo_root / "scripts" / "run_daily_observation_scheduler.py"
            self.command = [str(python_bin), str(script_path), "--daemon"]

        self.max_restarts = max_restarts
        self.restart_window_seconds = restart_window_seconds
        self.initial_backoff = initial_backoff_seconds
        self.max_backoff = max_backoff_seconds
        self.backoff_multiplier = backoff_multiplier
        self.graceful_timeout = graceful_timeout_seconds

        self._running = False
        self._child_process: subprocess.Popen | None = None
        self._restart_timestamps: list[float] = []
        self._current_backoff = self.initial_backoff
        self._recovery_generation = 0
        self._start_time = datetime.now(IST)

    def log_lifecycle_event(
        self,
        event_type: str,
        child_pid: int | None = None,
        session_id: str | None = None,
        exit_code: int | None = None,
        details: str = "",
    ) -> SupervisorLifecycleEvent:
        """Atomically append a structured lifecycle event to JSONL."""
        now = datetime.now(IST)
        event_id = f"EVT-{now.strftime('%Y%m%d%H%M%S')}-{os.getpid()}-{len(self._restart_timestamps)}"
        event = SupervisorLifecycleEvent(
            event_id=event_id,
            event_type=event_type,
            timestamp=now.isoformat(),
            pid=os.getpid(),
            child_pid=child_pid,
            session_id=session_id,
            recovery_generation=self._recovery_generation,
            exit_code=exit_code,
            details=details,
        )
        try:
            with open(self.events_log_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event.to_dict()) + "\n")
        except Exception as exc:
            logger.error("Failed to append supervisor lifecycle event: %s", exc)
        return event

    def persist_status(
        self,
        status: str,
        child_pid: int | None = None,
        details: str = "",
    ) -> None:
        """Persist supervisor health and state snapshot to disk."""
        now = datetime.now(IST)
        payload = {
            "supervisor_pid": os.getpid(),
            "child_pid": child_pid,
            "status": status,
            "recovery_generation": self._recovery_generation,
            "total_restarts": len(self._restart_timestamps),
            "recent_restarts_in_window": self._count_recent_restarts(),
            "max_restarts_allowed": self.max_restarts,
            "restart_window_seconds": self.restart_window_seconds,
            "current_backoff_seconds": self._current_backoff,
            "start_time": self._start_time.isoformat(),
            "updated_at": now.isoformat(),
            "command": self.command,
            "details": details,
        }
        try:
            self.status_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.error("Failed to persist supervisor status: %s", exc)

    def _count_recent_restarts(self) -> int:
        """Count restarts within the configured sliding time window."""
        now_mono = time.monotonic()
        cutoff = now_mono - self.restart_window_seconds
        self._restart_timestamps = [t for t in self._restart_timestamps if t >= cutoff]
        return len(self._restart_timestamps)

    def _is_crash_looping(self) -> bool:
        """Determine whether child restarts have exceeded the burst threshold."""
        return self._count_recent_restarts() >= self.max_restarts

    def run(self, max_cycles: int | None = None) -> int:
        """Run the supervision loop until explicit termination or crash loop limit."""
        self._running = True
        self.supervisor_pid_path.write_text(f"{os.getpid()}\n", encoding="utf-8")

        def _handle_signal(signum: int, frame: Any) -> None:
            logger.info("Supervisor received signal %d. Forwarding to child process...", signum)
            self._running = False
            self._terminate_child_gracefully()

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

        self.log_lifecycle_event("SUPERVISOR_ONLINE", details="ProcessSupervisor started")
        self.persist_status("SUPERVISOR_ONLINE", details="Supervisor online")
        logger.info("STOCK_BOT Process Supervisor online (PID: %d)", os.getpid())

        cycles = 0
        try:
            while self._running:
                cycles += 1
                if max_cycles is not None and cycles > max_cycles:
                    logger.info("Maximum supervisor test cycles (%d) reached. Halting cleanly.", max_cycles)
                    break

                if self._is_crash_looping():
                    msg = (
                        f"CRASH LOOP DETECTED: {len(self._restart_timestamps)} restarts in "
                        f"{self.restart_window_seconds}s exceeds limit ({self.max_restarts}). "
                        "Circuit breaker open. Halting supervisor to prevent runaway loop."
                    )
                    logger.critical(msg)
                    self.log_lifecycle_event("CRASH_LOOP_BLOCKED", details=msg)
                    self.persist_status("CRASH_LOOP_BLOCKED", details=msg)
                    return 3

                # Spawn child scheduler
                logger.info(
                    "Spawning scheduler child process (Generation: %d)...",
                    self._recovery_generation,
                )
                self.persist_status("SPAWNING_CHILD", details=f"Spawning child generation {self._recovery_generation}")

                env = os.environ.copy()
                env["STOCK_BOT_RECOVERY_GENERATION"] = str(self._recovery_generation)
                env["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"

                try:
                    self._child_process = subprocess.Popen(
                        self.command,
                        cwd=str(self.repo_root),
                        env=env,
                    )
                    child_pid = self._child_process.pid
                    self.log_lifecycle_event(
                        "SCHEDULER_SPAWNED",
                        child_pid=child_pid,
                        details=f"Child PID {child_pid} spawned",
                    )
                    self.persist_status("CHILD_RUNNING", child_pid=child_pid)
                    logger.info("Child scheduler PID: %d online.", child_pid)
                except Exception as exc:
                    logger.error("Failed to spawn child scheduler: %s", exc)
                    self.log_lifecycle_event("SPAWN_FAILURE", details=str(exc))
                    time.sleep(self._current_backoff)
                    continue

                # Supervise child execution
                child_exit_code = self._supervise_child()

                if not self._running:
                    # Clean termination requested via signal
                    logger.info("Supervisor shutdown requested. Exiting loop.")
                    break

                # Child terminated unexpectedly
                self._restart_timestamps.append(time.monotonic())
                self._recovery_generation += 1

                self.log_lifecycle_event(
                    "SCHEDULER_TERMINATED_UNEXPECTEDLY",
                    child_pid=child_pid,
                    exit_code=child_exit_code,
                    details=f"Exit code: {child_exit_code}. Preparing recovery generation {self._recovery_generation}.",
                )
                logger.warning(
                    "Child scheduler (PID: %d) exited with code %d. Backing off %.1fs before restart...",
                    child_pid,
                    child_exit_code,
                    self._current_backoff,
                )

                self.persist_status(
                    "BACKOFF_WAITING",
                    details=f"Child exited ({child_exit_code}); waiting {self._current_backoff}s before restart",
                )

                time.sleep(self._current_backoff)
                self._current_backoff = min(self.max_backoff, self._current_backoff * self.backoff_multiplier)

        finally:
            self._terminate_child_gracefully()
            if self.supervisor_pid_path.exists():
                try:
                    self.supervisor_pid_path.unlink()
                except OSError:
                    pass
            self.log_lifecycle_event("SUPERVISOR_STOPPED", details="Supervisor stopped cleanly")
            self.persist_status("STOPPED", details="Supervisor terminated cleanly")
            logger.info("Process Supervisor terminated.")

        return 0

    def _supervise_child(self) -> int:
        """Poll child process until it terminates or supervisor receives signal."""
        while self._running:
            if self._child_process is None:
                return -1
            ret = self._child_process.poll()
            if ret is not None:
                return ret
            time.sleep(0.5)
        return self._child_process.poll() or 0

    def _terminate_child_gracefully(self) -> None:
        """Send SIGTERM to child process and wait up to timeout before SIGKILL."""
        if self._child_process is None or self._child_process.poll() is not None:
            return

        child_pid = self._child_process.pid
        logger.info("Terminating child process %d gracefully with SIGTERM...", child_pid)
        try:
            self._child_process.terminate()
        except OSError:
            return

        start_wait = time.monotonic()
        while (time.monotonic() - start_wait) < self.graceful_timeout:
            if self._child_process.poll() is not None:
                logger.info("Child process %d exited cleanly.", child_pid)
                return
            time.sleep(0.2)

        logger.warning("Child %d did not terminate in %.1fs; sending SIGKILL...", child_pid, self.graceful_timeout)
        try:
            self._child_process.kill()
            self._child_process.wait(timeout=2.0)
        except Exception as exc:
            logger.error("Error killing child %d: %s", child_pid, exc)
