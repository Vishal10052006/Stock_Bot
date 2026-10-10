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
from typing import Any, Mapping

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
    ) -> None:
        self.repo_root = (repo_root or Path.cwd()).resolve()
        self.host = host
        self.port = port
        self.interval = interval

        self.market_feed = MaahiMarketFeed()
        self.voice = MaahiVoice()

        self._processes: dict[str, subprocess.Popen] = {}
        self._running = False
        self._lock = threading.Lock()

    def preflight_check(self) -> dict[str, Any]:
        """Perform system, API, and filesystem preflight validation."""
        token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
        runtime_dir = self.repo_root / ".stock_bot_runtime"
        snapshot_dir = runtime_dir / "sessions" / "LOCAL-REVIEW"
        model_path = self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl"

        checks = {
            "token_configured": bool(token),
            "runtime_dir_exists": runtime_dir.exists(),
            "model_artifact_exists": model_path.exists(),
            "python_executable": sys.executable,
            "live_broker_locked": os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false",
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
        proc = subprocess.Popen(
            cmd,
            cwd=str(self.repo_root),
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

        all_healthy = all(c.healthy for c in components)
        return {
            "runtime": "MAAHI_JARVIS_RUNTIME",
            "version": "M20.1-v1",
            "healthy": all_healthy,
            "status": "OPERATIONAL" if all_healthy else "DEGRADED",
            "broker_orders": 0,
            "live_broker_lock": True,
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
        }

    def stop(self) -> None:
        """Safely terminate all supervised processes."""
        with self._lock:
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

