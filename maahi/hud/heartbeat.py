"""M2: Worker Heartbeat Contract & Evidence-Based Research Truth Monitor."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Callable, Mapping

from jarvis.config import DEFAULT_RUNTIME_DIR

HEARTBEAT_CONFIG: dict[str, Any] = {
    "version": "1.0.0",
    "heartbeat_ttl_seconds": 30.0,
    "progress_ttl_seconds": 60.0,
    "workers": ("research_bot", "news_ingest", "scanner", "market_feed"),
}


@dataclass(frozen=True, slots=True)
class WorkerHeartbeat:
    worker: str
    pid: int
    timestamp: str
    items_processed: int
    last_output_ts: str
    queue_depth: int = 0
    last_error: str | None = None
    claimed_status: str = "ACTIVE"

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _parse_iso(ts: str | None) -> datetime | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def write_heartbeat(runtime_dir: Path, hb: WorkerHeartbeat) -> Path:
    """Atomically persist a worker heartbeat JSON file."""
    hb_dir = Path(runtime_dir) / "heartbeats"
    hb_dir.mkdir(parents=True, exist_ok=True)
    target = hb_dir / f"{hb.worker}.json"
    tmp = hb_dir / f".{hb.worker}.tmp"
    tmp.write_text(json.dumps(hb.as_dict(), indent=2), encoding="utf-8")
    tmp.replace(target)
    return target


class ResearchTruthMonitor:
    """Computes worker verdicts strictly from heartbeat & progress evidence."""

    def __init__(
        self,
        *,
        runtime_dir: Path | None = None,
        config: Mapping[str, Any] | None = None,
        now_fn: Callable[[], datetime] | None = None,
        pid_alive_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.hb_dir = self.runtime_dir / "heartbeats"
        self.config = dict(HEARTBEAT_CONFIG)
        if config:
            self.config.update(config)
        self.now_fn = now_fn or (lambda: datetime.now(timezone.utc))
        self.pid_alive_fn = pid_alive_fn or _is_pid_alive

    def evaluate_worker(self, hb: Mapping[str, Any]) -> dict[str, Any]:
        now = self.now_fn()
        worker = str(hb.get("worker") or "unknown")
        pid = int(hb.get("pid") or 0)
        claimed = str(hb.get("claimed_status") or "ACTIVE")
        items = int(hb.get("items_processed") or 0)
        queue_depth = int(hb.get("queue_depth") or 0)
        last_error = hb.get("last_error")

        hb_dt = _parse_iso(hb.get("timestamp"))
        out_dt = _parse_iso(hb.get("last_output_ts"))
        hb_age = round((now - hb_dt).total_seconds(), 2) if hb_dt else None
        out_age = round((now - out_dt).total_seconds(), 2) if out_dt else None

        hb_ttl = float(self.config["heartbeat_ttl_seconds"])
        prog_ttl = float(self.config["progress_ttl_seconds"])
        pid_alive = self.pid_alive_fn(pid) if pid > 0 else False

        if not pid_alive or hb_age is None or hb_age > hb_ttl:
            verdict = "STALLED (FALSE_ACTIVE)"
            reason = (
                f"Dead PID ({pid})" if not pid_alive
                else (f"Heartbeat missing" if hb_age is None else f"Heartbeat stale ({hb_age}s > {hb_ttl}s)")
            )
        elif out_age is None or out_age > prog_ttl:
            verdict = "ALIVE_NO_PROGRESS"
            reason = f"Heartbeat fresh ({hb_age}s) but no output for {out_age}s (> {prog_ttl}s)"
        else:
            verdict = "VERIFIED_RUNNING"
            reason = f"Heartbeat ({hb_age}s) and output ({out_age}s) verified"

        return {
            "worker": worker,
            "pid": pid,
            "pid_alive": pid_alive,
            "claimed_status": claimed,
            "verdict": verdict,
            "reason": reason,
            "heartbeat_age_s": hb_age,
            "output_age_s": out_age,
            "items_processed": items,
            "queue_depth": queue_depth,
            "last_error": last_error,
        }

    def evaluate_all(self) -> dict[str, Any]:
        workers: list[dict[str, Any]] = []
        if self.hb_dir.exists():
            for path in sorted(self.hb_dir.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        workers.append(self.evaluate_worker(data))
                except Exception as exc:
                    workers.append({
                        "worker": path.stem,
                        "claimed_status": "UNKNOWN",
                        "verdict": "STALLED (FALSE_ACTIVE)",
                        "reason": f"Corrupt heartbeat: {exc}",
                    })

        # Fallback: inspect known worker files if heartbeats dir is empty
        if not workers:
            for name in self.config["workers"]:
                workers.append({
                    "worker": name,
                    "pid": 0,
                    "pid_alive": False,
                    "claimed_status": "UNKNOWN",
                    "verdict": "STALLED (FALSE_ACTIVE)",
                    "reason": "No heartbeat file recorded yet",
                    "heartbeat_age_s": None,
                    "output_age_s": None,
                    "items_processed": 0,
                    "queue_depth": 0,
                    "last_error": None,
                })

        return {
            "config_version": self.config["version"],
            "heartbeat_ttl_seconds": self.config["heartbeat_ttl_seconds"],
            "progress_ttl_seconds": self.config["progress_ttl_seconds"],
            "workers": workers,
            "sources": ["worker_heartbeats"],
            "as_of": self.now_fn().isoformat(),
        }
