"""Deterministic validation run fingerprinting."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

import pandas as pd

from utils.fingerprint import artifact_fingerprint


def dataset_content_hash(data: pd.DataFrame | str | Path) -> str:
    """Return a deterministic SHA-256 hash of dataset bytes or DataFrame."""
    if isinstance(data, (str, Path)):
        path = Path(data)
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    if isinstance(data, pd.DataFrame):
        return artifact_fingerprint(data)
    raise TypeError("data must be a DataFrame or file path")


def current_git_commit() -> str:
    """Return current git HEAD commit hash or 'UNKNOWN'."""
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return "UNKNOWN"


def compute_validation_fingerprint(
    *,
    dataset_hash: str,
    cost_config_id: str,
    slippage_config_id: str,
    fill_timing_mode: str,
    fill_delay_bars: int,
    policy_version: str,
    spec_version: str,
    code_commit: str,
    rules_version: str = "edge_gate_rules_v1",
) -> str:
    """Deterministic SHA-256 fingerprint over all validation inputs."""
    payload = {
        "dataset_hash": dataset_hash,
        "cost_config_id": cost_config_id,
        "slippage_config_id": slippage_config_id,
        "fill_timing_mode": fill_timing_mode,
        "fill_delay_bars": int(fill_delay_bars),
        "policy_version": policy_version,
        "spec_version": spec_version,
        "code_commit": code_commit,
        "rules_version": rules_version,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()
