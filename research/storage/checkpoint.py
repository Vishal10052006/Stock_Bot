"""Persistent, restart-safe checkpoint storage for research providers."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Mapping

logger = logging.getLogger(__name__)


def _parse_dt(val: Any) -> datetime | None:
    if not val:
        return None
    if isinstance(val, datetime):
        if val.tzinfo is None:
            return val.replace(tzinfo=timezone.utc)
        return val.astimezone(timezone.utc)
    try:
        clean = str(val).replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            return dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


@dataclass(slots=True)
class ProviderCheckpoint:
    """Telemetry and incremental watermark for a research provider."""
    source_id: str
    last_checkpoint_timestamp: datetime | None = None
    last_etag: str | None = None
    last_modified: str | None = None
    last_success_at: datetime | None = None
    last_attempt_at: datetime | None = None
    consecutive_failures: int = 0
    total_documents_ingested: int = 0
    updated_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_id": self.source_id,
            "last_checkpoint_timestamp": self.last_checkpoint_timestamp.isoformat() if self.last_checkpoint_timestamp else None,
            "last_etag": self.last_etag,
            "last_modified": self.last_modified,
            "last_success_at": self.last_success_at.isoformat() if self.last_success_at else None,
            "last_attempt_at": self.last_attempt_at.isoformat() if self.last_attempt_at else None,
            "consecutive_failures": self.consecutive_failures,
            "total_documents_ingested": self.total_documents_ingested,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ProviderCheckpoint:
        return cls(
            source_id=str(data.get("source_id", "")).strip(),
            last_checkpoint_timestamp=_parse_dt(data.get("last_checkpoint_timestamp")),
            last_etag=data.get("last_etag"),
            last_modified=data.get("last_modified"),
            last_success_at=_parse_dt(data.get("last_success_at")),
            last_attempt_at=_parse_dt(data.get("last_attempt_at")),
            consecutive_failures=int(data.get("consecutive_failures", 0)),
            total_documents_ingested=int(data.get("total_documents_ingested", 0)),
            updated_at=_parse_dt(data.get("updated_at")),
        )


class JsonCheckpointStore:
    """Atomic, restart-safe JSON persistence for provider checkpoints."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def load_all(self) -> dict[str, ProviderCheckpoint]:
        """Load all checkpoints, recovering safely if the file is missing or corrupted."""
        if not self.path.exists():
            return {}
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                raw = json.load(handle)
            if not isinstance(raw, dict):
                logger.warning("Corrupted checkpoint file format at %s; returning empty", self.path)
                return {}
            checkpoints: dict[str, ProviderCheckpoint] = {}
            for source_id, entry in raw.items():
                if isinstance(entry, dict):
                    cp = ProviderCheckpoint.from_dict(entry)
                    if cp.source_id:
                        checkpoints[cp.source_id] = cp
            return checkpoints
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            logger.warning("Failed to parse checkpoint file at %s: %s; recovering with empty state", self.path, exc)
            return {}

    def load(self, source_id: str) -> ProviderCheckpoint | None:
        """Load checkpoint for a single provider."""
        all_cps = self.load_all()
        return all_cps.get(source_id.strip())

    def save(self, checkpoint: ProviderCheckpoint) -> None:
        """Atomically persist a provider checkpoint."""
        if not checkpoint.source_id:
            raise ValueError("checkpoint source_id cannot be empty")

        self.path.parent.mkdir(parents=True, exist_ok=True)
        all_cps = self.load_all()

        # Update or set timestamp
        if checkpoint.updated_at is None:
            checkpoint.updated_at = datetime.now(timezone.utc)

        all_cps[checkpoint.source_id] = checkpoint

        payload = {k: v.to_dict() for k, v in sorted(all_cps.items())}

        # Write to temporary file in the same directory, then atomic rename
        tmp_file = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
        try:
            with tmp_file.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
            tmp_file.replace(self.path)
        except Exception:
            if tmp_file.exists():
                try:
                    tmp_file.unlink()
                except OSError:
                    pass
            raise

    def reset(self, source_id: str | None = None) -> None:
        """Reset one or all provider checkpoints."""
        if not self.path.exists():
            return
        if source_id is None:
            try:
                self.path.unlink()
            except OSError:
                pass
            return

        all_cps = self.load_all()
        clean_src = source_id.strip()
        if clean_src in all_cps:
            del all_cps[clean_src]
            payload = {k: v.to_dict() for k, v in sorted(all_cps.items())}
            tmp_file = self.path.with_name(f"{self.path.name}.tmp.{os.getpid()}")
            with tmp_file.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, sort_keys=True)
            tmp_file.replace(self.path)

