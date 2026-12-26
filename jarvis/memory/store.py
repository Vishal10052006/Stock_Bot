"""Durable SQLite storage engine for Jarvis persistent memory."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Any, Iterator, Mapping, Sequence

from jarvis.config import DEFAULT_MEMORY_DB_PATH
from .models import MemoryCategory, MemoryRecord


class MemoryStorageError(RuntimeError):
    """Raised when an operation against the memory storage engine fails."""


class MemoryStore:
    """Thread-safe, transactional SQLite persistent store for memory records."""

    SCHEMA_VERSION = 1

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            self._db_path = str(DEFAULT_MEMORY_DB_PATH)
        else:
            self._db_path = str(db_path)

        self._lock = RLock()
        self._is_in_memory = (self._db_path == ":memory:")
        if self._is_in_memory:
            self._conn = sqlite3.connect(":memory:", check_same_thread=False, timeout=10.0)
            self._conn.row_factory = sqlite3.Row
        else:
            self._conn = None
        self._init_database()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        if self._is_in_memory:
            yield self._conn
            return
        conn = sqlite3.connect(self._db_path, check_same_thread=False, timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.execute("PRAGMA synchronous = NORMAL;")
            conn.execute("PRAGMA busy_timeout = 5000;")
            conn.execute("PRAGMA foreign_keys = ON;")
            yield conn
        finally:
            conn.close()

    def _init_database(self) -> None:
        """Create tables and indexes if they do not exist; track schema version."""
        if not self._is_in_memory:
            try:
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise MemoryStorageError(f"Cannot initialize database directory: {e}") from e

        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cursor = conn.execute("PRAGMA user_version;")
                    current_ver = int(cursor.fetchone()[0])

                    if current_ver == 0:
                        conn.execute(
                            """
                            CREATE TABLE IF NOT EXISTS memories (
                                memory_id TEXT PRIMARY KEY,
                                category TEXT NOT NULL,
                                summary TEXT NOT NULL,
                                content_json TEXT NOT NULL,
                                created_at TEXT NOT NULL,
                                updated_at TEXT NOT NULL,
                                source TEXT NOT NULL,
                                provenance_json TEXT NOT NULL,
                                tags_json TEXT NOT NULL,
                                expires_at TEXT,
                                user_approved INTEGER NOT NULL,
                                is_tombstoned INTEGER NOT NULL DEFAULT 0,
                                confidence REAL NOT NULL DEFAULT 1.0,
                                schema_version TEXT NOT NULL DEFAULT '1.0'
                            );
                            """
                        )
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_memories_category ON memories (category);"
                        )
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_memories_updated_at ON memories (updated_at);"
                        )
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_memories_expires_at ON memories (expires_at);"
                        )
                        conn.execute(
                            "CREATE INDEX IF NOT EXISTS idx_memories_tombstone ON memories (is_tombstoned);"
                        )
                        conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION};")

    def migrate_schema(self, target_version: int) -> int:
        """Apply schema migrations up to target_version."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cursor = conn.execute("PRAGMA user_version;")
                    current_ver = int(cursor.fetchone()[0])
                    if current_ver < target_version:
                        conn.execute(f"PRAGMA user_version = {target_version};")
                        return target_version
                    return current_ver

    def save(self, record: MemoryRecord) -> None:
        """Atomically persist or replace a memory record."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        conn.execute(
                            """
                            INSERT INTO memories (
                                memory_id, category, summary, content_json,
                                created_at, updated_at, source, provenance_json,
                                tags_json, expires_at, user_approved,
                                is_tombstoned, confidence, schema_version
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(memory_id) DO UPDATE SET
                                category = excluded.category,
                                summary = excluded.summary,
                                content_json = excluded.content_json,
                                updated_at = excluded.updated_at,
                                source = excluded.source,
                                provenance_json = excluded.provenance_json,
                                tags_json = excluded.tags_json,
                                expires_at = excluded.expires_at,
                                user_approved = excluded.user_approved,
                                is_tombstoned = excluded.is_tombstoned,
                                confidence = excluded.confidence,
                                schema_version = excluded.schema_version;
                            """,
                            (
                                record.memory_id,
                                record.category.value,
                                record.summary,
                                json.dumps(dict(record.content)),
                                record.created_at.isoformat(),
                                record.updated_at.isoformat(),
                                record.source,
                                json.dumps(dict(record.provenance)),
                                json.dumps(list(record.tags)),
                                record.expires_at.isoformat() if record.expires_at else None,
                                1 if record.user_approved else 0,
                                1 if record.is_tombstoned else 0,
                                record.confidence,
                                record.schema_version,
                            ),
                        )
            except sqlite3.Error as e:
                raise MemoryStorageError(f"Failed to persist memory {record.memory_id}: {e}") from e

    def get(self, memory_id: str) -> MemoryRecord | None:
        """Retrieve a specific memory record by ID."""
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    "SELECT * FROM memories WHERE memory_id = ?;",
                    (memory_id,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return self._row_to_record(row)

    def count(self, include_tombstoned: bool = False) -> int:
        """Count memory records in storage."""
        with self._lock:
            with self._get_connection() as conn:
                if include_tombstoned:
                    cursor = conn.execute("SELECT COUNT(*) FROM memories;")
                else:
                    cursor = conn.execute("SELECT COUNT(*) FROM memories WHERE is_tombstoned = 0;")
                return int(cursor.fetchone()[0])

    def get_category_counts(self, include_tombstoned: bool = False) -> dict[str, int]:
        """Return exact record counts grouped by memory category."""
        with self._lock:
            with self._get_connection() as conn:
                if include_tombstoned:
                    cursor = conn.execute(
                        "SELECT category, COUNT(*) FROM memories GROUP BY category;"
                    )
                else:
                    cursor = conn.execute(
                        "SELECT category, COUNT(*) FROM memories WHERE is_tombstoned = 0 GROUP BY category;"
                    )
                return {str(row[0]): int(row[1]) for row in cursor.fetchall()}

    def delete(self, memory_id: str, hard: bool = False, hard_delete: bool = False) -> bool:
        """Delete or tombstone a memory record."""
        is_hard = hard or hard_delete
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        if is_hard:
                            cursor = conn.execute(
                                "DELETE FROM memories WHERE memory_id = ?;",
                                (memory_id,),
                            )
                        else:
                            now = datetime.now(timezone.utc).isoformat()
                            cursor = conn.execute(
                                "UPDATE memories SET is_tombstoned = 1, updated_at = ? WHERE memory_id = ?;",
                                (now, memory_id),
                            )
                        return cursor.rowcount > 0
            except sqlite3.Error as e:
                raise MemoryStorageError(f"Failed to delete memory {memory_id}: {e}") from e

    def fetch_all(
        self,
        category: MemoryCategory | None = None,
        include_tombstoned: bool = False,
        limit: int = 100,
    ) -> Sequence[MemoryRecord]:
        """Alias for list_records providing candidate retrieval for policy filtering."""
        return self.list_records(category=category, include_tombstoned=include_tombstoned, limit=limit)

    def list_records(
        self,
        category: MemoryCategory | None = None,
        include_tombstoned: bool = False,
        limit: int = 100,
    ) -> Sequence[MemoryRecord]:
        """Query memory records with optional category filtering."""
        with self._lock:
            with self._get_connection() as conn:
                query = "SELECT * FROM memories WHERE 1=1"
                params: list[Any] = []

                if not include_tombstoned:
                    query += " AND is_tombstoned = 0"
                if category is not None:
                    query += " AND category = ?"
                    params.append(category.value)

                query += " ORDER BY updated_at DESC LIMIT ?;"
                params.append(limit)

                cursor = conn.execute(query, tuple(params))
                return tuple(self._row_to_record(row) for row in cursor.fetchall())

    def health_check(self) -> dict[str, Any]:
        """Inspect storage engine readiness and metrics without leaking content."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    cursor = conn.execute("SELECT COUNT(*) FROM memories WHERE is_tombstoned = 0;")
                    active_count = int(cursor.fetchone()[0])
                    cursor = conn.execute("SELECT COUNT(*) FROM memories WHERE is_tombstoned = 1;")
                    tombstoned_count = int(cursor.fetchone()[0])
                    cursor = conn.execute("PRAGMA user_version;")
                    ver = int(cursor.fetchone()[0])

                    return {
                        "status": "HEALTHY",
                        "backend": "SQLITE",
                        "is_in_memory": self._is_in_memory,
                        "db_path": self._db_path if not self._is_in_memory else ":memory:",
                        "schema_version": ver,
                        "active_records": active_count,
                        "tombstoned_records": tombstoned_count,
                    }
            except sqlite3.Error as e:
                return {
                    "status": "UNHEALTHY",
                    "backend": "SQLITE",
                    "error": str(e),
                }

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> MemoryRecord:
        return MemoryRecord(
            memory_id=row["memory_id"],
            category=MemoryCategory(row["category"]),
            summary=row["summary"],
            content=json.loads(row["content_json"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            source=row["source"],
            provenance=json.loads(row["provenance_json"]),
            tags=tuple(json.loads(row["tags_json"])),
            expires_at=datetime.fromisoformat(row["expires_at"]) if row["expires_at"] else None,
            user_approved=bool(row["user_approved"]),
            is_tombstoned=bool(row["is_tombstoned"]),
            confidence=float(row["confidence"]),
            schema_version=row["schema_version"],
        )
