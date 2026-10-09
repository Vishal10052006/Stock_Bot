"""Deterministic, versioned fingerprints for Market Bot run provenance."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

import pandas as pd


FINGERPRINT_SCHEMA = "market-bot-fingerprint-v1"


def dataframe_fingerprint(frame: pd.DataFrame | None) -> str | None:
    """Hash a normalized table representation for same-schema forensic replay.

    This is an identity aid, not a proof of data correctness. It deliberately
    includes column names, row order after canonical sorting, and missing values.
    """
    if frame is None:
        return None
    if not isinstance(frame, pd.DataFrame):
        raise TypeError("fingerprinted data must be a DataFrame")
    normalized = frame.copy()
    normalized.columns = [str(column) for column in normalized.columns]
    normalized = normalized.reindex(sorted(normalized.columns), axis=1)
    if "timestamp" in normalized.columns:
        normalized["timestamp"] = pd.to_datetime(
            normalized["timestamp"], utc=True, errors="coerce"
        ).map(lambda value: "" if pd.isna(value) else value.isoformat())
    sort_columns = [name for name in ("timestamp", "symbol", "sector") if name in normalized.columns]
    if sort_columns:
        normalized = normalized.sort_values(sort_columns, kind="stable", na_position="first")
    payload = normalized.to_csv(index=False, lineterminator="\n", na_rep="<NA>")
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def run_fingerprint(
    *,
    versions: Mapping[str, str],
    config: Mapping[str, Any],
    source_fingerprints: Mapping[str, str | None],
) -> str:
    """Return a stable SHA-256 identity for versions, config, and source hashes."""
    payload = {
        "schema": FINGERPRINT_SCHEMA,
        "versions": dict(sorted((str(k), str(v)) for k, v in versions.items())),
        "config": dict(sorted((str(k), v) for k, v in config.items())),
        "sources": dict(sorted(source_fingerprints.items())),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
