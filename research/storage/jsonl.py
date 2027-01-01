"""Append-only JSONL research storage with deterministic replay."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Lock
from typing import Sequence

from research.contracts import ResearchDocument

_PATH_CACHE: dict[str, tuple[float, int, tuple[ResearchDocument, ...]]] = {}
_CACHE_LOCK = Lock()


class JsonlResearchStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, document: ResearchDocument) -> None:
        self.append_batch((document,))

    def append_batch(self, documents: Sequence[ResearchDocument]) -> int:
        """Atomically append a sequence of research documents to storage."""
        if not documents:
            return 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lines = []
        for document in documents:
            payload = asdict(document)
            for key in ("published_at", "observed_at", "processed_at", "available_at"):
                payload[key] = payload[key].isoformat()
            lines.append(json.dumps(payload, sort_keys=True) + "\n")
        with self.path.open("a", encoding="utf-8") as handle:
            handle.writelines(lines)
        resolved_path = str(self.path.resolve())
        with _CACHE_LOCK:
            _PATH_CACHE.pop(resolved_path, None)
        return len(documents)

    def read(self) -> tuple[ResearchDocument, ...]:
        if not self.path.exists():
            return ()
        try:
            stat = self.path.stat()
        except OSError:
            return ()

        resolved_path = str(self.path.resolve())
        with _CACHE_LOCK:
            cached = _PATH_CACHE.get(resolved_path)
            if (
                cached is not None
                and cached[0] == stat.st_mtime
                and cached[1] == stat.st_size
            ):
                return cached[2]

        rows = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    payload = json.loads(line)
                    for key in ("published_at", "observed_at", "processed_at", "available_at"):
                        payload[key] = datetime.fromisoformat(payload[key])
                    payload["symbols"] = tuple(payload.get("symbols", ()))
                    payload["entities"] = tuple(payload.get("entities", ()))
                    rows.append(ResearchDocument(**payload))
                except (TypeError, ValueError, KeyError, json.JSONDecodeError) as exc:
                    raise ValueError(f"invalid research JSONL at line {line_number}") from exc

        res = tuple(rows)
        with _CACHE_LOCK:
            _PATH_CACHE[resolved_path] = (stat.st_mtime, stat.st_size, res)
        return res

    def deduplicated(self) -> tuple[ResearchDocument, ...]:
        """Deduplicate records by document_id, retaining the latest version for any updates."""
        from research.storage.deduplication import DocumentDeduplicator
        return DocumentDeduplicator.deduplicate_by_id(self.read())

    def deduplicated_by_content(self) -> tuple[ResearchDocument, ...]:
        """Deduplicate syndicated stories sharing identical content_hash across multiple feeds."""
        from research.storage.deduplication import DocumentDeduplicator
        return DocumentDeduplicator.deduplicate_syndicated(self.read())
