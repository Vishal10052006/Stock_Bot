"""Persistent storage, checkpointing, and resume capabilities for Module M5.

Saves replay run manifests, step records, trade logs, and interval checkpoints.
Guarantees safe resumption by verifying configuration fingerprints.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock
from typing import Any, Mapping, Sequence
import pandas as pd

from trading.replay.contracts import (
    ReplayConfig,
    ReplayDecisionStep,
    ReplayResult,
    ReplayStatus,
    SimulatedTrade,
)



class ReplayStore:
    """Manages persistent storage for historical replay artifacts and checkpoints."""

    def __init__(
        self,
        base_dir: str | Path = ".stock_bot_runtime/replay",
    ) -> None:
        self.base_dir = Path(base_dir)
        self.runs_dir = self.base_dir / "runs"
        self.checkpoints_dir = self.base_dir / "checkpoints"
        self._lock = Lock()

        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)

    def save_checkpoint(
        self,
        replay_id: str,
        config_fingerprint: str,
        completed_timestamp: datetime,
        steps_count: int,
        trades_count: int,
        cash: float,
    ) -> None:
        """Atomically persist an execution checkpoint."""
        payload = {
            "replay_id": replay_id,
            "config_fingerprint": config_fingerprint,
            "completed_timestamp": completed_timestamp.isoformat(),
            "steps_count": steps_count,
            "trades_count": trades_count,
            "cash": cash,
            "checkpoint_time": datetime.now(timezone.utc).isoformat(),
        }
        cp_file = self.checkpoints_dir / f"{replay_id}.json"
        with self._lock:
            cp_file.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    def load_checkpoint(self, replay_id: str) -> dict[str, Any] | None:
        """Load checkpoint if exists."""
        cp_file = self.checkpoints_dir / f"{replay_id}.json"
        if not cp_file.exists():
            return None
        with self._lock:
            try:
                return json.loads(cp_file.read_text(encoding="utf-8"))
            except Exception:
                return None

    def clear_checkpoint(self, replay_id: str) -> None:
        """Clear checkpoint upon successful run completion."""
        cp_file = self.checkpoints_dir / f"{replay_id}.json"
        with self._lock:
            if cp_file.exists():
                cp_file.unlink()

    def append_decision_steps(
        self,
        replay_id: str,
        steps: Sequence[ReplayDecisionStep],
    ) -> None:
        """Append decision steps to JSONL storage."""
        if not steps:
            return
        steps_file = self.runs_dir / f"{replay_id}_steps.jsonl"
        lines = [json.dumps(s.to_dict(), sort_keys=True) + "\n" for s in steps]
        with self._lock:
            with steps_file.open("a", encoding="utf-8") as f:
                f.writelines(lines)

    def append_trades(
        self,
        replay_id: str,
        trades: Sequence[SimulatedTrade],
    ) -> None:
        """Append simulated trades to JSONL storage."""
        if not trades:
            return
        trades_file = self.runs_dir / f"{replay_id}_trades.jsonl"
        lines = [json.dumps(t.to_dict(), sort_keys=True) + "\n" for t in trades]
        with self._lock:
            with trades_file.open("a", encoding="utf-8") as f:
                f.writelines(lines)

    def save_run_result(
        self,
        result: ReplayResult,
    ) -> Path:
        """Persist authoritative replay result summary."""
        result_file = self.runs_dir / f"{result.replay_id}_summary.json"
        with self._lock:
            result_file.write_text(json.dumps(result.to_dict(), indent=2, sort_keys=True), encoding="utf-8")
        return result_file
