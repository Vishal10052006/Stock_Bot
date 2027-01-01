"""M20.1 — Runtime Orchestrator for MAAHI (JARVIS Mode).

Single controlled startup and runtime composition layer:
- Preflight validation & configuration
- Worker lifecycle & background process supervision
- Health telemetry & fail-closed safety state
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Mapping

from .hardening import BrokerLockGuard
from .lifecycle import LifecycleStage, MaahiLifecycleOrchestrator
from .market_feed import MaahiMarketFeed
from .voice import MaahiVoice


@dataclass
class ComponentStatus:
    name: str
    status: str
    healthy: bool
    details: str
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class MaahiOrchestrator:
    """Central M20.1 runtime orchestrator for Maahi."""

    def __init__(
        self,
        *,
        repo_root: Path | None = None,
        host: str = "127.0.0.1",
        port: int = 8765,
        interval: float = 1.0,
        lifecycle_cadence: float = 60.0,
        lifecycle_orchestrator: MaahiLifecycleOrchestrator | None = None,
        clock_fn: Callable[[], datetime] | None = None,
        dry_run: bool = False,
        state_dir: Path | None = None,
    ) -> None:
        self.repo_root = (repo_root or Path.cwd()).resolve()
        self.host = host
        self.port = port
        self.interval = interval
        self.lifecycle_cadence = max(0.01, float(lifecycle_cadence))
        self.dry_run = dry_run

        self.market_feed = MaahiMarketFeed()
        self.voice = MaahiVoice()

        # Initialize exactly one MaahiLifecycleOrchestrator
        if lifecycle_orchestrator is not None:
            self.lifecycle = lifecycle_orchestrator
        else:
            self.lifecycle = MaahiLifecycleOrchestrator(
                repo_root=self.repo_root,
                host=self.host,
                port=self.port,
                interval=self.interval,
                clock_fn=clock_fn,
                dry_run=self.dry_run,
                state_dir=state_dir,
                market_feed=self.market_feed,
                voice=self.voice,
            )

        self._processes: dict[str, subprocess.Popen] = {}
        self._running = False
        self._lock = threading.Lock()

        # Lifecycle supervised background worker state
        self._lifecycle_thread: threading.Thread | None = None
        self._lifecycle_stop_event = threading.Event()
        self._lifecycle_worker_error: str | None = None
        self._last_lifecycle_step_time: str | None = None

        # Continuous Research Runtime state
        self._research_runtime = None

    def _lifecycle_worker_loop(self) -> None:
        """Background supervised worker executing lifecycle.step() on cadence."""
        while not self._lifecycle_stop_event.is_set():
            try:
                BrokerLockGuard.assert_live_broker_locked()
                self.lifecycle.step()
                self._last_lifecycle_step_time = datetime.now(timezone.utc).isoformat()
                self._lifecycle_worker_error = None
            except Exception as exc:
                self._lifecycle_worker_error = f"Lifecycle worker step failed: {exc}"

            if self._lifecycle_stop_event.wait(timeout=self.lifecycle_cadence):
                break

    def preflight_check(self) -> dict[str, Any]:
        """Perform system, API, and filesystem preflight validation."""
        token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
        runtime_dir = self.repo_root / ".stock_bot_runtime"
        snapshot_dir = runtime_dir / "sessions" / "LOCAL-REVIEW"
        model_path = self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl"

        # Check simulation clock provenance:
        # In production mode (dry_run is False), an injected simulated clock is prohibited
        clock_is_simulated = getattr(self.lifecycle, "is_simulated", False)
        production_clock_clean = not (clock_is_simulated and not self.dry_run)

        checks = {
            "token_configured": bool(token),
            "runtime_dir_exists": runtime_dir.exists(),
            "model_artifact_exists": model_path.exists(),
            "python_executable": sys.executable,
            "live_broker_locked": os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false",
            "production_clock_clean": production_clock_clean,
        }
        all_passed = all(checks.values())
        return {
            "status": "READY" if all_passed else "PREFLIGHT_WARNING",
            "passed": all_passed,
            "checks": checks,
        }

    def start_dashboard_server(self) -> subprocess.Popen:
        """Start the dashboard server on the configured port."""
        snapshot_path = self.repo_root / ".stock_bot_runtime" / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json"
        journal_path = self.repo_root / ".stock_bot_runtime" / "sessions" / "LOCAL-REVIEW" / "manual_review.jsonl"
        cmd = [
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
        proc = subprocess.Popen(
            cmd,
            cwd=str(self.repo_root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._processes["dashboard_server"] = proc
        return proc

    def start_live_feed(self) -> subprocess.Popen:
        """Start the continuous market-data publisher."""
        cmd = [
            sys.executable,
            str(self.repo_root / "scripts" / "publish_live_review_snapshot.py"),
            "--continuous",
            "--interval",
            str(self.interval),
        ]
        child_env = os.environ.copy()
        child_env["STOCK_BOT_RESEARCH_RUNNER_ACTIVE"] = "1"
        proc = subprocess.Popen(
            cmd,
            cwd=str(self.repo_root),
            env=child_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._processes["market_feed"] = proc
        return proc

    def start(self) -> dict[str, Any]:
        """Initialize and compose all runtime workers."""
        with self._lock:
            if self._running:
                return self.health_report()

            # Ensure directories exist
            session_dir = self.repo_root / ".stock_bot_runtime" / "sessions" / "LOCAL-REVIEW"
            session_dir.mkdir(parents=True, exist_ok=True)

            self.start_dashboard_server()
            self.start_live_feed()

            # Start Continuous News & Research Runtime worker
            if self._research_runtime is None:
                try:
                    from research.live.runtime import create_live_research_runtime
                    self._research_runtime = create_live_research_runtime(
                        symbols=("ITC", "RELIANCE", "TCS", "HDFCBANK", "EICHERMOT", "INFY"),
                        storage_path=self.repo_root / ".stock_bot_runtime" / "research" / "research_documents.jsonl",
                        checkpoint_path=self.repo_root / ".stock_bot_runtime" / "research" / "checkpoints.json",
                        event_store_path=self.repo_root / ".stock_bot_runtime" / "research" / "research_events.jsonl",
                    )
                    self._research_runtime.start(initial_refresh=True)
                except Exception as exc:
                    self._research_runtime = None

            # Start lifecycle worker thread if not running
            if self._lifecycle_thread is None or not self._lifecycle_thread.is_alive():
                self._lifecycle_stop_event.clear()
                self._lifecycle_thread = threading.Thread(
                    target=self._lifecycle_worker_loop,
                    name="MaahiLifecycleWorker",
                    daemon=True,
                )
                self._lifecycle_thread.start()

            self._running = True

            return self.health_report()

    def health_report(self) -> dict[str, Any]:
        """Return unified status of all composed components."""
        components = []

        # 1. Market feed status
        feed_proc = self._processes.get("market_feed")
        feed_alive = feed_proc is not None and feed_proc.poll() is None
        components.append(
            ComponentStatus(
                name="M20.2 Live Market Feed",
                status="RUNNING" if feed_alive else "STOPPED",
                healthy=feed_alive,
                details=f"Upstox real-market tick cadence: {self.interval}s",
            )
        )

        # 2. Dashboard status
        dash_proc = self._processes.get("dashboard_server")
        dash_alive = dash_proc is not None and dash_proc.poll() is None
        components.append(
            ComponentStatus(
                name="M20.7 Unified Dashboard",
                status="RUNNING" if dash_alive else "STOPPED",
                healthy=dash_alive,
                details=f"Serving on http://{self.host}:{self.port}",
            )
        )

        # 3. Voice copilot
        components.append(
            ComponentStatus(
                name="Maahi Voice Interface",
                status="ACTIVE",
                healthy=True,
                details="Web Speech TTS desk copilot enabled",
            )
        )

        # 4. Lifecycle Worker & State Machine
        lifecycle_worker_alive = (
            self._lifecycle_thread is not None and self._lifecycle_thread.is_alive()
        )
        lifecycle_stage = self.lifecycle.stage
        lifecycle_degraded_reasons = list(self.lifecycle.degraded_reasons)
        if self._lifecycle_worker_error:
            lifecycle_degraded_reasons.append(self._lifecycle_worker_error)

        lifecycle_healthy = (
            self._lifecycle_worker_error is None
            and lifecycle_stage != LifecycleStage.DEGRADED
            and (lifecycle_worker_alive or not self._running)
        )

        lifecycle_status = "STOPPED"
        if lifecycle_worker_alive:
            lifecycle_status = "DEGRADED" if not lifecycle_healthy else "RUNNING"
        elif self._running:
            lifecycle_status = "DEGRADED" if self._lifecycle_worker_error else "STOPPED"

        lifecycle_details = f"Stage: {lifecycle_stage.value} | Cadence: {self.lifecycle_cadence}s"
        if self._lifecycle_worker_error:
            lifecycle_details += f" | Worker Error: {self._lifecycle_worker_error}"
        elif lifecycle_degraded_reasons:
            lifecycle_details += f" | Degraded: {'; '.join(lifecycle_degraded_reasons[:2])}"

        components.append(
            ComponentStatus(
                name="M20.6 Daily Lifecycle",
                status=lifecycle_status,
                healthy=lifecycle_healthy,
                details=lifecycle_details,
            )
        )

        # 5. Continuous News & Risk Intelligence
        research_alive = (
            self._research_runtime is not None
            and getattr(self._research_runtime, "is_running", False)
        )
        if research_alive:
            research_status = "RUNNING"
            research_healthy = True
        elif not self._running:
            research_status = "STOPPED"
            research_healthy = True
        elif self.dry_run:
            research_status = "STANDBY"
            research_healthy = True
        else:
            research_status = "DEGRADED"
            research_healthy = False

        components.append(
            ComponentStatus(
                name="M20.8 News & Risk Intelligence",
                status=research_status,
                healthy=research_healthy,
                details="Point-in-time multi-source Indian financial news & M3 risk gate",
            )
        )

        # Extract last Night Research job info (if any)
        night_jobs = [j for j in self.lifecycle.job_history if j.stage == "NIGHT_RESEARCH"]
        last_night_job = night_jobs[-1] if night_jobs else None
        last_night_job_id = last_night_job.run_id if last_night_job else None
        last_execution_outcome = last_night_job.outcome if last_night_job else None

        last_research_decisions: dict[str, str] | None = None
        if last_night_job and last_night_job.experiments:
            last_research_decisions = {
                e.hypothesis_id: e.decision for e in last_night_job.experiments
            }
        elif last_night_job:
            last_research_decisions = {}

        all_healthy = all(c.healthy for c in components)
        return {
            "runtime": "MAAHI_JARVIS_RUNTIME",
            "version": "M20.1-v1",
            "healthy": all_healthy,
            "status": "OPERATIONAL" if all_healthy else "DEGRADED",
            "broker_orders": 0,
            "live_broker_lock": True,
            "champion_model": "phase9-logistic-v1",
            "components": [
                {
                    "name": c.name,
                    "status": c.status,
                    "healthy": c.healthy,
                    "details": c.details,
                    "timestamp": c.timestamp,
                }
                for c in components
            ],
            "lifecycle": {
                "stage": lifecycle_stage.value,
                "healthy": lifecycle_healthy,
                "worker_alive": lifecycle_worker_alive,
                "cadence_seconds": self.lifecycle_cadence,
                "last_evaluation_time": self._last_lifecycle_step_time,
                "last_night_research_job_id": last_night_job_id,
                "last_execution_outcome": last_execution_outcome,
                "last_research_decisions": last_research_decisions,
                "degraded_reasons": lifecycle_degraded_reasons,
                "is_simulated": getattr(self.lifecycle, "is_simulated", False),
                "execution_mode": getattr(self.lifecycle, "execution_mode", "PRODUCTION"),
            },
        }

    def stop(self) -> None:
        """Safely terminate all supervised processes and workers."""
        with self._lock:
            # Stop Continuous Research Runtime
            if self._research_runtime is not None:
                try:
                    self._research_runtime.stop()
                except Exception:
                    pass
                self._research_runtime = None

            # Signal and join lifecycle background worker thread
            self._lifecycle_stop_event.set()
            if self._lifecycle_thread is not None and self._lifecycle_thread.is_alive():
                self._lifecycle_thread.join(timeout=3.0)
            self._lifecycle_thread = None

            # Stop lifecycle orchestrator safely
            try:
                self.lifecycle.stop()
            except Exception:
                pass

            for name, proc in list(self._processes.items()):
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            self._processes.clear()
            self._running = False

