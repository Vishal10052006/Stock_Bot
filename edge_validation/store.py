"""Append-only, content-hashed runtime store for EdgeValidation runs."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any

import pandas as pd

from .models import ValidationRun, equivalent_strategy_ids

DEFAULT_EDGE_STORE_DIR = Path(".stock_bot_runtime/edge_validation")


class CorruptedStoreError(RuntimeError):
    """Raised when the append-only validation store fails integrity checks."""


def _line_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


class EdgeValidationStore:
    """Append-only JSONL + parquet artifact store under runtime dir."""

    def __init__(self, runtime_dir: str | Path | None = None) -> None:
        if runtime_dir is None:
            env_dir = os.environ.get("STOCK_BOT_EDGE_STORE_DIR")
            runtime_dir = Path(env_dir) if env_dir else DEFAULT_EDGE_STORE_DIR
        self.runtime_dir = Path(runtime_dir)
        self.runs_path = self.runtime_dir / "runs.jsonl"
        self.artifacts_dir = self.runtime_dir / "artifacts"

    def append(
        self,
        run: ValidationRun,
        *,
        outcomes_df: pd.DataFrame | None = None,
    ) -> Path | None:
        """Append a content-hashed ValidationRun and optional parquet artifact."""
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        payload = run.to_dict()
        record = {
            "run": payload,
            "sha256": _line_hash(payload),
        }
        with self.runs_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n")

        if outcomes_df is not None:
            self.artifacts_dir.mkdir(parents=True, exist_ok=True)
            pq_path = self.artifacts_dir / f"{run.run_id}.parquet"
            outcomes_df.to_parquet(pq_path, index=False)
            return pq_path
        return None

    def load_runs(
        self,
        *,
        strategy_id: str | None = None,
        policy_version: str | None = None,
    ) -> list[ValidationRun]:
        """Load and verify all runs. Raises CorruptedStoreError on tampering/corruption."""
        if not self.runs_path.exists():
            return []

        runs: list[ValidationRun] = []
        with self.runs_path.open("r", encoding="utf-8") as f:
            for idx, raw_line in enumerate(f, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    payload = record["run"]
                    expected_hash = record["sha256"]
                except Exception as exc:
                    raise CorruptedStoreError(
                        f"Malformed JSONL record at line {idx} in {self.runs_path}: {exc}"
                    ) from exc

                if _line_hash(payload) != expected_hash:
                    raise CorruptedStoreError(
                        f"Content hash mismatch at line {idx} in {self.runs_path}"
                    )

                run = ValidationRun.from_dict(payload)
                if strategy_id is not None and run.strategy_id not in equivalent_strategy_ids(strategy_id):
                    continue
                if policy_version is not None and run.policy_version != policy_version:
                    continue
                runs.append(run)
        return runs

    def latest_by_fingerprint(
        self,
        fingerprint: str,
        *,
        strategy_id: str,
        policy_version: str,
    ) -> ValidationRun | None:
        """Return the latest verified run matching the given fingerprint, or None."""
        try:
            runs = self.load_runs(strategy_id=strategy_id, policy_version=policy_version)
        except CorruptedStoreError:
            return None
        for run in reversed(runs):
            if run.fingerprint == fingerprint:
                return run
        return None
