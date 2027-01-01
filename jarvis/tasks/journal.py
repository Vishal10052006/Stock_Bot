"""Durable SQLite lifecycle journal for background and scheduled Jarvis tasks.

Provides durable multi-table persistence, transactional integrity, WAL mode,
schema migrations, priority ordering, execution leases, run tracking, event logging,
and schedule definitions.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
from threading import RLock
from typing import Any, Iterator, Mapping, Sequence
import uuid

from jarvis.config import DEFAULT_TASK_DB_PATH
from .models import (
    InvalidTaskStateTransitionError,
    MissedRunPolicy,
    ScheduleRecord,
    ScheduleType,
    TaskEvent,
    TaskPriority,
    TaskRecord,
    TaskRunRecord,
    TaskState,
    TaskType,
)


class TaskJournalError(RuntimeError):
    """Raised when an operation against the task journal fails."""


TaskStorageError = TaskJournalError


class TaskJournal:
    """Thread-safe SQLite persistent journal for task lifecycle state."""

    SCHEMA_VERSION = 1

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            self._db_path = str(DEFAULT_TASK_DB_PATH)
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
        """Create tables and indexes if absent; handle migrations."""
        if not self._is_in_memory:
            try:
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise TaskJournalError(f"Cannot initialize database directory: {e}") from e

        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cursor = conn.execute("PRAGMA user_version;")
                    current_ver = int(cursor.fetchone()[0])

                    if current_ver == 0:
                        self._create_tables_v2(conn)
                        conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION};")
                    elif current_ver < self.SCHEMA_VERSION:
                        self._apply_migrations(conn, current_ver, self.SCHEMA_VERSION)
                        conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION};")

    def _create_tables_v2(self, conn: sqlite3.Connection) -> None:
        """Create initial tables for schema v2."""
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_journal (
                task_id TEXT PRIMARY KEY,
                task_type TEXT NOT NULL,
                description TEXT NOT NULL,
                state TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                due_at TEXT,
                idempotency_key TEXT,
                plan_id TEXT,
                correlation_id TEXT,
                result_summary TEXT,
                error_message TEXT,
                max_retries INTEGER NOT NULL DEFAULT 0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                is_idempotent INTEGER NOT NULL DEFAULT 1,
                metadata_json TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 20,
                timeout_seconds REAL NOT NULL DEFAULT 60.0,
                current_run_id TEXT,
                lease_token TEXT,
                lease_expires_at TEXT,
                worker_id TEXT,
                schema_version INTEGER NOT NULL DEFAULT 1
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_state ON task_journal (state);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_idempotency ON task_journal (idempotency_key);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_due_at ON task_journal (due_at);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_priority ON task_journal (priority DESC, due_at ASC);")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_runs (
                run_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                attempt_number INTEGER NOT NULL DEFAULT 1,
                state TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                worker_id TEXT,
                lease_token TEXT,
                lease_expires_at TEXT,
                result_summary TEXT,
                error_message TEXT,
                duration_ms REAL NOT NULL DEFAULT 0.0,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_runs_task ON task_runs (task_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_runs_state ON task_runs (state);")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_events (
                event_id TEXT PRIMARY KEY,
                task_id TEXT NOT NULL,
                run_id TEXT,
                event_type TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                message TEXT NOT NULL,
                severity TEXT NOT NULL DEFAULT 'INFO',
                payload_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_events_task ON task_events (task_id);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_task_events_time ON task_events (timestamp);")

        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS task_schedules (
                schedule_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                task_type TEXT NOT NULL,
                schedule_type TEXT NOT NULL,
                expression TEXT NOT NULL,
                timezone_str TEXT NOT NULL DEFAULT 'UTC',
                is_enabled INTEGER NOT NULL DEFAULT 1,
                is_paused INTEGER NOT NULL DEFAULT 0,
                missed_run_policy TEXT NOT NULL DEFAULT 'RUN_IMMEDIATELY',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_run_at TEXT,
                next_run_at TEXT,
                total_runs INTEGER NOT NULL DEFAULT 0,
                instruction TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_schedules_next_run ON task_schedules (next_run_at);")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_schedules_active ON task_schedules (is_enabled, is_paused);")

    def _apply_migrations(self, conn: sqlite3.Connection, from_version: int, to_version: int) -> None:
        """Apply incremental schema migrations safely."""
        if from_version < 2:
            # Upgrade from v1 to v2
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(task_journal);").fetchall()}
            if "priority" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN priority INTEGER NOT NULL DEFAULT 20;")
            if "timeout_seconds" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN timeout_seconds REAL NOT NULL DEFAULT 60.0;")
            if "current_run_id" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN current_run_id TEXT;")
            if "lease_token" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN lease_token TEXT;")
            if "lease_expires_at" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN lease_expires_at TEXT;")
            if "worker_id" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN worker_id TEXT;")
            if "schema_version" not in cols:
                conn.execute("ALTER TABLE task_journal ADD COLUMN schema_version INTEGER NOT NULL DEFAULT 1;")

            conn.execute("CREATE INDEX IF NOT EXISTS idx_task_priority ON task_journal (priority DESC, due_at ASC);")
            self._create_tables_v2(conn)

    def migrate_schema(self, target_version: int) -> int:
        """Apply migration steps up to target_version."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cursor = conn.execute("PRAGMA user_version;")
                    current_ver = int(cursor.fetchone()[0])
                    if current_ver < target_version:
                        self._apply_migrations(conn, current_ver, target_version)
                        conn.execute(f"PRAGMA user_version = {target_version};")
                        return target_version
                    return current_ver

    # -------------------------------------------------------------------------
    # Task Record CRUD
    # -------------------------------------------------------------------------

    def save(self, task: TaskRecord) -> None:
        """Atomically persist or update a task record."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        conn.execute(
                            """
                            INSERT INTO task_journal (
                                task_id, task_type, description, state,
                                created_at, updated_at, due_at, idempotency_key,
                                plan_id, correlation_id, result_summary,
                                error_message, max_retries, retry_count,
                                is_idempotent, metadata_json, priority,
                                timeout_seconds, current_run_id, lease_token,
                                lease_expires_at, worker_id, schema_version
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(task_id) DO UPDATE SET
                                state = excluded.state,
                                updated_at = excluded.updated_at,
                                due_at = excluded.due_at,
                                result_summary = excluded.result_summary,
                                error_message = excluded.error_message,
                                retry_count = excluded.retry_count,
                                metadata_json = excluded.metadata_json,
                                priority = excluded.priority,
                                timeout_seconds = excluded.timeout_seconds,
                                current_run_id = excluded.current_run_id,
                                lease_token = excluded.lease_token,
                                lease_expires_at = excluded.lease_expires_at,
                                worker_id = excluded.worker_id;
                            """,
                            (
                                task.task_id,
                                task.task_type.value,
                                task.description,
                                task.state.value,
                                task.created_at.isoformat(),
                                task.updated_at.isoformat(),
                                task.due_at.isoformat() if task.due_at else None,
                                task.idempotency_key,
                                task.plan_id,
                                task.correlation_id,
                                task.result_summary,
                                task.error_message,
                                task.max_retries,
                                task.retry_count,
                                1 if task.is_idempotent else 0,
                                json.dumps(dict(task.metadata)),
                                task.priority.value,
                                task.timeout_seconds,
                                task.current_run_id,
                                task.lease_token,
                                task.lease_expires_at.isoformat() if task.lease_expires_at else None,
                                task.worker_id,
                                task.schema_version,
                            ),
                        )
            except sqlite3.Error as e:
                raise TaskJournalError(f"Failed to persist task {task.task_id}: {e}") from e

    def get(self, task_id: str) -> TaskRecord | None:
        """Retrieve task by unique ID."""
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute("SELECT * FROM task_journal WHERE task_id = ?;", (task_id,))
                row = cursor.fetchone()
                if row is None:
                    return None
                return self._row_to_record(row)

    def get_by_idempotency_key(self, key: str) -> TaskRecord | None:
        """Retrieve task by its idempotency key."""
        if not key:
            return None
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    "SELECT * FROM task_journal WHERE idempotency_key = ? ORDER BY updated_at DESC LIMIT 1;",
                    (key,),
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                return self._row_to_record(row)

    def list_tasks(
        self,
        state: TaskState | None = None,
        task_type: TaskType | None = None,
        priority: TaskPriority | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[TaskRecord]:
        """Query tasks matching filters with pagination."""
        with self._lock:
            with self._get_connection() as conn:
                query = "SELECT * FROM task_journal WHERE 1=1"
                params: list[Any] = []

                if state is not None:
                    query += " AND state = ?"
                    params.append(state.value)
                if task_type is not None:
                    query += " AND task_type = ?"
                    params.append(task_type.value)
                if priority is not None:
                    query += " AND priority = ?"
                    params.append(priority.value)

                query += " ORDER BY updated_at DESC LIMIT ? OFFSET ?;"
                params.extend([limit, offset])

                cursor = conn.execute(query, tuple(params))
                return tuple(self._row_to_record(row) for row in cursor.fetchall())

    def count(self, state: TaskState | None = None) -> int:
        """Count total tasks, optionally filtered by state."""
        with self._lock:
            with self._get_connection() as conn:
                if state is not None:
                    cursor = conn.execute("SELECT COUNT(*) FROM task_journal WHERE state = ?;", (state.value,))
                else:
                    cursor = conn.execute("SELECT COUNT(*) FROM task_journal;")
                return int(cursor.fetchone()[0])

    # -------------------------------------------------------------------------
    # Priority & Lease-Based Claiming
    # -------------------------------------------------------------------------

    def claim_due_tasks(
        self,
        limit: int = 5,
        now: datetime | None = None,
    ) -> Sequence[TaskRecord]:
        """Atomically claim due tasks by transitioning them from PENDING or SCHEDULED to RUNNING.

        Preserves backwards-compatibility with existing tests.
        """
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_iso = ts.isoformat()

        claimed: list[TaskRecord] = []
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        query = """
                            SELECT task_id FROM task_journal
                            WHERE state IN ('PENDING', 'SCHEDULED')
                              AND (due_at IS NULL OR due_at <= ?)
                            ORDER BY priority DESC, due_at ASC, created_at ASC
                            LIMIT ?;
                        """
                        candidates = [row[0] for row in conn.execute(query, (ts_iso, limit)).fetchall()]

                        for cid in candidates:
                            run_id = f"run_{uuid.uuid4().hex[:12]}"
                            cur = conn.execute(
                                """
                                UPDATE task_journal
                                SET state = 'RUNNING', updated_at = ?, current_run_id = ?
                                WHERE task_id = ? AND state IN ('PENDING', 'SCHEDULED');
                                """,
                                (ts_iso, run_id, cid),
                            )
                            if cur.rowcount == 1:
                                row = conn.execute("SELECT * FROM task_journal WHERE task_id = ?;", (cid,)).fetchone()
                                if row:
                                    rec = self._row_to_record(row)
                                    claimed.append(rec)
                                    # Create run record
                                    conn.execute(
                                        """
                                        INSERT INTO task_runs (
                                            run_id, task_id, attempt_number, state, started_at
                                        ) VALUES (?, ?, ?, 'RUNNING', ?);
                                        """,
                                        (run_id, cid, rec.retry_count + 1, ts_iso),
                                    )
            except sqlite3.Error as e:
                raise TaskJournalError(f"Failed to claim due tasks: {e}") from e

        return tuple(claimed)

    def claim_due_tasks_with_lease(
        self,
        limit: int = 5,
        worker_id: str = "worker_1",
        lease_seconds: float = 30.0,
        now: datetime | None = None,
    ) -> Sequence[tuple[TaskRecord, TaskRunRecord]]:
        """Atomically claim due tasks with a bounded execution lease and priority ordering."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_iso = ts.isoformat()
        lease_expires = ts + timedelta(seconds=lease_seconds)
        lease_expires_iso = lease_expires.isoformat()

        results: list[tuple[TaskRecord, TaskRunRecord]] = []
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        query = """
                            SELECT task_id FROM task_journal
                            WHERE state IN ('PENDING', 'SCHEDULED')
                              AND (due_at IS NULL OR due_at <= ?)
                            ORDER BY priority DESC, due_at ASC, created_at ASC
                            LIMIT ?;
                        """
                        candidates = [row[0] for row in conn.execute(query, (ts_iso, limit)).fetchall()]

                        for cid in candidates:
                            run_id = f"run_{uuid.uuid4().hex[:12]}"
                            lease_token = f"lease_{uuid.uuid4().hex[:16]}"
                            cur = conn.execute(
                                """
                                UPDATE task_journal
                                SET state = 'RUNNING', updated_at = ?,
                                    current_run_id = ?, lease_token = ?,
                                    lease_expires_at = ?, worker_id = ?
                                WHERE task_id = ? AND state IN ('PENDING', 'SCHEDULED');
                                """,
                                (ts_iso, run_id, lease_token, lease_expires_iso, worker_id, cid),
                            )
                            if cur.rowcount == 1:
                                row = conn.execute("SELECT * FROM task_journal WHERE task_id = ?;", (cid,)).fetchone()
                                if row:
                                    task_rec = self._row_to_record(row)
                                    attempt = task_rec.retry_count + 1
                                    run_rec = TaskRunRecord(
                                        run_id=run_id,
                                        task_id=cid,
                                        attempt_number=attempt,
                                        state=TaskState.RUNNING,
                                        started_at=ts,
                                        worker_id=worker_id,
                                        lease_token=lease_token,
                                        lease_expires_at=lease_expires,
                                    )
                                    self._save_run_conn(conn, run_rec)
                                    self._save_event_conn(
                                        conn,
                                        TaskEvent(
                                            event_id=f"ev_{uuid.uuid4().hex[:12]}",
                                            task_id=cid,
                                            run_id=run_id,
                                            event_type="TASK_CLAIMED",
                                            timestamp=ts,
                                            message=f"Task claimed by worker {worker_id} with lease expiring at {lease_expires_iso}",
                                            payload={"worker_id": worker_id, "lease_token": lease_token},
                                        ),
                                    )
                                    results.append((task_rec, run_rec))
            except sqlite3.Error as e:
                raise TaskJournalError(f"Failed to claim due tasks with lease: {e}") from e

        return tuple(results)

    def renew_lease(
        self,
        task_id: str,
        run_id: str,
        lease_token: str,
        extension_seconds: float = 30.0,
        now: datetime | None = None,
    ) -> bool:
        """Renew worker execution lease (heartbeat). Returns True on success, False if lease lost."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        new_expires = ts + timedelta(seconds=extension_seconds)

        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cur = conn.execute(
                        """
                        UPDATE task_journal
                        SET lease_expires_at = ?, updated_at = ?
                        WHERE task_id = ? AND current_run_id = ? AND lease_token = ? AND state = 'RUNNING';
                        """,
                        (new_expires.isoformat(), ts.isoformat(), task_id, run_id, lease_token),
                    )
                    if cur.rowcount == 1:
                        conn.execute(
                            """
                            UPDATE task_runs
                            SET lease_expires_at = ?
                            WHERE run_id = ? AND lease_token = ?;
                            """,
                            (new_expires.isoformat(), run_id, lease_token),
                        )
                        return True
                    return False

    def complete_task_run(
        self,
        run_id: str,
        task_id: str,
        lease_token: str | None,
        final_state: TaskState,
        result_summary: str | None = None,
        error_message: str | None = None,
        duration_ms: float = 0.0,
        now: datetime | None = None,
    ) -> bool:
        """Atomically finalize a task run with lease-fencing protection."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_iso = ts.isoformat()

        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        # Check lease token if provided
                        if lease_token is not None:
                            check = conn.execute(
                                """
                                SELECT 1 FROM task_journal
                                WHERE task_id = ? AND current_run_id = ? AND lease_token = ?;
                                """,
                                (task_id, run_id, lease_token),
                            ).fetchone()
                            if not check:
                                # Stale lease! Worker lost execution authority
                                return False

                        # Update task_journal
                        conn.execute(
                            """
                            UPDATE task_journal
                            SET state = ?, updated_at = ?, result_summary = ?,
                                error_message = ?, lease_token = NULL, lease_expires_at = NULL
                            WHERE task_id = ?;
                            """,
                            (final_state.value, ts_iso, result_summary, error_message, task_id),
                        )

                        # Update task_runs
                        conn.execute(
                            """
                            UPDATE task_runs
                            SET state = ?, completed_at = ?, result_summary = ?,
                                error_message = ?, duration_ms = ?
                            WHERE run_id = ?;
                            """,
                            (final_state.value, ts_iso, result_summary, error_message, duration_ms, run_id),
                        )

                        # Record event
                        self._save_event_conn(
                            conn,
                            TaskEvent(
                                event_id=f"ev_{uuid.uuid4().hex[:12]}",
                                task_id=task_id,
                                run_id=run_id,
                                event_type=f"RUN_{final_state.value}",
                                timestamp=ts,
                                message=f"Run {run_id} transitioned to {final_state.value}",
                                severity="INFO" if final_state == TaskState.COMPLETED else "ERROR",
                                payload={"result_summary": result_summary, "error_message": error_message},
                            ),
                        )
                        return True
            except sqlite3.Error as e:
                raise TaskJournalError(f"Failed to finalize run {run_id}: {e}") from e

    def reclaim_expired_leases(self, now: datetime | None = None) -> int:
        """Discover and reclaim tasks whose execution lease expired without renewal."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_iso = ts.isoformat()

        reclaimed = 0
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        rows = conn.execute(
                            """
                            SELECT * FROM task_journal
                            WHERE state = 'RUNNING'
                              AND lease_expires_at IS NOT NULL
                              AND lease_expires_at < ?;
                            """,
                            (ts_iso,),
                        ).fetchall()

                        for row in rows:
                            task = self._row_to_record(row)
                            run_id = task.current_run_id
                            # Close the stale run
                            if run_id:
                                conn.execute(
                                    """
                                    UPDATE task_runs
                                    SET state = 'FAILED', completed_at = ?,
                                        error_message = 'Lease expired without worker heartbeat renewal'
                                    WHERE run_id = ? AND state = 'RUNNING';
                                    """,
                                    (ts_iso, run_id),
                                )

                            if task.retry_count < task.max_retries:
                                new_retries = task.retry_count + 1
                                backoff = min(300, 5 * (2 ** (new_retries - 1)))
                                retry_due = ts + timedelta(seconds=backoff)
                                conn.execute(
                                    """
                                    UPDATE task_journal
                                    SET state = 'PENDING', updated_at = ?, due_at = ?,
                                        retry_count = ?, error_message = ?,
                                        lease_token = NULL, lease_expires_at = NULL, current_run_id = NULL
                                    WHERE task_id = ?;
                                    """,
                                    (
                                        ts_iso,
                                        retry_due.isoformat(),
                                        new_retries,
                                        f"Lease expired; scheduled retry ({new_retries}/{task.max_retries}).",
                                        task.task_id,
                                    ),
                                )
                            else:
                                conn.execute(
                                    """
                                    UPDATE task_journal
                                    SET state = 'FAILED', updated_at = ?,
                                        error_message = 'Lease expired; max retries exceeded.',
                                        lease_token = NULL, lease_expires_at = NULL
                                    WHERE task_id = ?;
                                    """,
                                    (ts_iso, task.task_id),
                                )

                            self._save_event_conn(
                                conn,
                                TaskEvent(
                                    event_id=f"ev_{uuid.uuid4().hex[:12]}",
                                    task_id=task.task_id,
                                    run_id=run_id,
                                    event_type="LEASE_EXPIRED",
                                    timestamp=ts,
                                    message=f"Lease expired for task {task.task_id}",
                                    severity="WARNING",
                                ),
                            )
                            reclaimed += 1
            except sqlite3.Error as e:
                raise TaskJournalError(f"Failed to reclaim expired leases: {e}") from e

        return reclaimed

    def recover_interrupted_tasks(
        self,
        now: datetime | None = None,
    ) -> tuple[int, int]:
        """Recover tasks left in RUNNING state upon server restart or crash."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)

        recovered_count = 0
        failed_count = 0

        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        rows = conn.execute(
                            "SELECT * FROM task_journal WHERE state = 'RUNNING';"
                        ).fetchall()

                        for row in rows:
                            task = self._row_to_record(row)
                            if task.retry_count < task.max_retries:
                                new_retries = task.retry_count + 1
                                backoff_seconds = min(300, 5 * (2 ** (new_retries - 1)))
                                retry_due = ts + timedelta(seconds=backoff_seconds)
                                conn.execute(
                                    """
                                    UPDATE task_journal
                                    SET state = ?, updated_at = ?, due_at = ?,
                                        error_message = ?, retry_count = ?,
                                        lease_token = NULL, lease_expires_at = NULL, current_run_id = NULL
                                    WHERE task_id = ?;
                                    """,
                                    (
                                        TaskState.PENDING.value,
                                        ts.isoformat(),
                                        retry_due.isoformat(),
                                        (
                                            f"Task was interrupted in RUNNING state by process restart; "
                                            f"scheduled for retry ({new_retries}/{task.max_retries})."
                                        ),
                                        new_retries,
                                        task.task_id,
                                    ),
                                )
                                recovered_count += 1
                            else:
                                conn.execute(
                                    """
                                    UPDATE task_journal
                                    SET state = ?, updated_at = ?, error_message = ?,
                                        lease_token = NULL, lease_expires_at = NULL
                                    WHERE task_id = ?;
                                    """,
                                    (
                                        TaskState.FAILED.value,
                                        ts.isoformat(),
                                        "Task was interrupted in RUNNING state by process restart; max retries exceeded.",
                                        task.task_id,
                                    ),
                                )
                                failed_count += 1
            except sqlite3.Error as e:
                raise TaskJournalError(f"Failed to recover interrupted tasks: {e}") from e

        return recovered_count, failed_count

    # -------------------------------------------------------------------------
    # Task Runs & Execution Attempts
    # -------------------------------------------------------------------------

    def record_run(self, run: TaskRunRecord) -> None:
        """Persist or update an execution attempt record."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    self._save_run_conn(conn, run)

    def _save_run_conn(self, conn: sqlite3.Connection, run: TaskRunRecord) -> None:
        conn.execute(
            """
            INSERT INTO task_runs (
                run_id, task_id, attempt_number, state, started_at, completed_at,
                worker_id, lease_token, lease_expires_at, result_summary,
                error_message, duration_ms, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                state = excluded.state,
                completed_at = excluded.completed_at,
                worker_id = excluded.worker_id,
                lease_token = excluded.lease_token,
                lease_expires_at = excluded.lease_expires_at,
                result_summary = excluded.result_summary,
                error_message = excluded.error_message,
                duration_ms = excluded.duration_ms,
                metadata_json = excluded.metadata_json;
            """,
            (
                run.run_id,
                run.task_id,
                run.attempt_number,
                run.state.value,
                run.started_at.isoformat(),
                run.completed_at.isoformat() if run.completed_at else None,
                run.worker_id,
                run.lease_token,
                run.lease_expires_at.isoformat() if run.lease_expires_at else None,
                run.result_summary,
                run.error_message,
                run.duration_ms,
                json.dumps(dict(run.metadata)),
            ),
        )

    def get_run(self, run_id: str) -> TaskRunRecord | None:
        """Retrieve task run by run_id."""
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM task_runs WHERE run_id = ?;", (run_id,)).fetchone()
                if row is None:
                    return None
                return self._row_to_run(row)

    def list_runs(self, task_id: str | None = None, limit: int = 100) -> Sequence[TaskRunRecord]:
        """List execution runs, optionally filtered by task_id."""
        with self._lock:
            with self._get_connection() as conn:
                if task_id:
                    cursor = conn.execute(
                        "SELECT * FROM task_runs WHERE task_id = ? ORDER BY started_at DESC LIMIT ?;",
                        (task_id, limit),
                    )
                else:
                    cursor = conn.execute(
                        "SELECT * FROM task_runs ORDER BY started_at DESC LIMIT ?;",
                        (limit,),
                    )
                return tuple(self._row_to_run(row) for row in cursor.fetchall())

    # -------------------------------------------------------------------------
    # Task Events
    # -------------------------------------------------------------------------

    def record_event(self, event: TaskEvent) -> None:
        """Record an audit event."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    self._save_event_conn(conn, event)

    def _save_event_conn(self, conn: sqlite3.Connection, event: TaskEvent) -> None:
        conn.execute(
            """
            INSERT OR REPLACE INTO task_events (
                event_id, task_id, run_id, event_type, timestamp, message, severity, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (
                event.event_id,
                event.task_id,
                event.run_id,
                event.event_type,
                event.timestamp.isoformat(),
                event.message,
                event.severity,
                json.dumps(dict(event.payload)),
            ),
        )

    def list_events(
        self,
        task_id: str | None = None,
        run_id: str | None = None,
        limit: int = 100,
    ) -> Sequence[TaskEvent]:
        """Query task audit events."""
        with self._lock:
            with self._get_connection() as conn:
                query = "SELECT * FROM task_events WHERE 1=1"
                params: list[Any] = []
                if task_id:
                    query += " AND task_id = ?"
                    params.append(task_id)
                if run_id:
                    query += " AND run_id = ?"
                    params.append(run_id)
                query += " ORDER BY timestamp DESC LIMIT ?;"
                params.append(limit)
                cursor = conn.execute(query, tuple(params))
                return tuple(self._row_to_event(row) for row in cursor.fetchall())

    # -------------------------------------------------------------------------
    # Schedule Definitions
    # -------------------------------------------------------------------------

    def save_schedule(self, schedule: ScheduleRecord) -> None:
        """Atomically persist or update a schedule definition."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO task_schedules (
                            schedule_id, name, task_type, schedule_type, expression,
                            timezone_str, is_enabled, is_paused, missed_run_policy,
                            created_at, updated_at, last_run_at, next_run_at, total_runs,
                            instruction, metadata_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(schedule_id) DO UPDATE SET
                            name = excluded.name,
                            task_type = excluded.task_type,
                            schedule_type = excluded.schedule_type,
                            expression = excluded.expression,
                            timezone_str = excluded.timezone_str,
                            is_enabled = excluded.is_enabled,
                            is_paused = excluded.is_paused,
                            missed_run_policy = excluded.missed_run_policy,
                            updated_at = excluded.updated_at,
                            last_run_at = excluded.last_run_at,
                            next_run_at = excluded.next_run_at,
                            total_runs = excluded.total_runs,
                            instruction = excluded.instruction,
                            metadata_json = excluded.metadata_json;
                        """,
                        (
                            schedule.schedule_id,
                            schedule.name,
                            schedule.task_type.value,
                            schedule.schedule_type.value,
                            schedule.expression,
                            schedule.timezone_str,
                            1 if schedule.is_enabled else 0,
                            1 if schedule.is_paused else 0,
                            schedule.missed_run_policy.value,
                            schedule.created_at.isoformat(),
                            schedule.updated_at.isoformat(),
                            schedule.last_run_at.isoformat() if schedule.last_run_at else None,
                            schedule.next_run_at.isoformat() if schedule.next_run_at else None,
                            schedule.total_runs,
                            schedule.instruction,
                            json.dumps(dict(schedule.metadata)),
                        ),
                    )

    def get_schedule(self, schedule_id: str) -> ScheduleRecord | None:
        """Retrieve schedule definition by ID."""
        with self._lock:
            with self._get_connection() as conn:
                row = conn.execute("SELECT * FROM task_schedules WHERE schedule_id = ?;", (schedule_id,)).fetchone()
                if row is None:
                    return None
                return self._row_to_schedule(row)

    def list_schedules(self, enabled_only: bool = False) -> Sequence[ScheduleRecord]:
        """List schedule definitions."""
        with self._lock:
            with self._get_connection() as conn:
                query = "SELECT * FROM task_schedules"
                if enabled_only:
                    query += " WHERE is_enabled = 1 AND is_paused = 0"
                query += " ORDER BY name ASC;"
                cursor = conn.execute(query)
                return tuple(self._row_to_schedule(row) for row in cursor.fetchall())

    def delete_schedule(self, schedule_id: str) -> bool:
        """Remove a schedule definition by ID."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cur = conn.execute("DELETE FROM task_schedules WHERE schedule_id = ?;", (schedule_id,))
                    return cur.rowcount > 0

    def claim_due_schedules(self, now: datetime | None = None, limit: int = 10) -> Sequence[ScheduleRecord]:
        """Discover schedules due for dispatch."""
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_iso = ts.isoformat()

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(
                    """
                    SELECT * FROM task_schedules
                    WHERE is_enabled = 1 AND is_paused = 0
                      AND next_run_at IS NOT NULL AND next_run_at <= ?
                    ORDER BY next_run_at ASC LIMIT ?;
                    """,
                    (ts_iso, limit),
                )
                return tuple(self._row_to_schedule(row) for row in cursor.fetchall())

    # -------------------------------------------------------------------------
    # Health Check & Inspection
    # -------------------------------------------------------------------------

    def health_check(self) -> dict[str, Any]:
        """Verify task journal readiness without exposing sensitive task details."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    cursor = conn.execute("SELECT COUNT(*) FROM task_journal;")
                    count = int(cursor.fetchone()[0])
                    cursor = conn.execute("PRAGMA user_version;")
                    ver = int(cursor.fetchone()[0])
                    cursor = conn.execute("SELECT COUNT(*) FROM task_schedules;")
                    sched_count = int(cursor.fetchone()[0])
                    cursor = conn.execute("SELECT COUNT(*) FROM task_runs WHERE state = 'RUNNING';")
                    running_runs = int(cursor.fetchone()[0])
                    return {
                        "status": "HEALTHY",
                        "backend": "SQLITE",
                        "total_tasks": count,
                        "total_schedules": sched_count,
                        "running_runs": running_runs,
                        "schema_version": ver,
                        "is_in_memory": self._is_in_memory,
                        "db_path": self._db_path if not self._is_in_memory else ":memory:",
                    }
            except sqlite3.Error as e:
                return {"status": "UNHEALTHY", "backend": "SQLITE", "error": str(e)}

    # -------------------------------------------------------------------------
    # Internal Row Deserializers
    # -------------------------------------------------------------------------

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> TaskRecord:
        keys = row.keys()
        raw_priority = row["priority"] if "priority" in keys else 20
        try:
            priority = TaskPriority(int(raw_priority))
        except (ValueError, TypeError):
            priority = TaskPriority.NORMAL

        timeout = float(row["timeout_seconds"]) if "timeout_seconds" in keys else 60.0
        run_id = row["current_run_id"] if "current_run_id" in keys else None
        lease_tok = row["lease_token"] if "lease_token" in keys else None
        lease_exp = None
        if "lease_expires_at" in keys and row["lease_expires_at"]:
            lease_exp = datetime.fromisoformat(row["lease_expires_at"])
            if lease_exp.tzinfo is None:
                lease_exp = lease_exp.replace(tzinfo=timezone.utc)
        worker = row["worker_id"] if "worker_id" in keys else None
        s_ver = int(row["schema_version"]) if "schema_version" in keys else 1

        return TaskRecord(
            task_id=row["task_id"],
            task_type=TaskType(row["task_type"]),
            description=row["description"],
            state=TaskState(row["state"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
            due_at=datetime.fromisoformat(row["due_at"]) if row["due_at"] else None,
            idempotency_key=row["idempotency_key"],
            plan_id=row["plan_id"],
            correlation_id=row["correlation_id"],
            result_summary=row["result_summary"],
            error_message=row["error_message"],
            max_retries=row["max_retries"],
            retry_count=row["retry_count"],
            is_idempotent=bool(row["is_idempotent"]),
            metadata=json.loads(row["metadata_json"]),
            priority=priority,
            timeout_seconds=timeout,
            current_run_id=run_id,
            lease_token=lease_tok,
            lease_expires_at=lease_exp,
            worker_id=worker,
            schema_version=s_ver,
        )

    @staticmethod
    def _row_to_run(row: sqlite3.Row) -> TaskRunRecord:
        started_dt = datetime.fromisoformat(row["started_at"])
        if started_dt.tzinfo is None:
            started_dt = started_dt.replace(tzinfo=timezone.utc)
        comp_dt = None
        if row["completed_at"]:
            comp_dt = datetime.fromisoformat(row["completed_at"])
            if comp_dt.tzinfo is None:
                comp_dt = comp_dt.replace(tzinfo=timezone.utc)
        lease_exp_dt = None
        if row["lease_expires_at"]:
            lease_exp_dt = datetime.fromisoformat(row["lease_expires_at"])
            if lease_exp_dt.tzinfo is None:
                lease_exp_dt = lease_exp_dt.replace(tzinfo=timezone.utc)

        return TaskRunRecord(
            run_id=row["run_id"],
            task_id=row["task_id"],
            attempt_number=row["attempt_number"],
            state=TaskState(row["state"]),
            started_at=started_dt,
            completed_at=comp_dt,
            worker_id=row["worker_id"],
            lease_token=row["lease_token"],
            lease_expires_at=lease_exp_dt,
            result_summary=row["result_summary"],
            error_message=row["error_message"],
            duration_ms=row["duration_ms"],
            metadata=json.loads(row["metadata_json"]),
        )

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> TaskEvent:
        ts = datetime.fromisoformat(row["timestamp"])
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        return TaskEvent(
            event_id=row["event_id"],
            task_id=row["task_id"],
            run_id=row["run_id"],
            event_type=row["event_type"],
            timestamp=ts,
            message=row["message"],
            severity=row["severity"],
            payload=json.loads(row["payload_json"]),
        )

    @staticmethod
    def _row_to_schedule(row: sqlite3.Row) -> ScheduleRecord:
        c_dt = datetime.fromisoformat(row["created_at"])
        if c_dt.tzinfo is None:
            c_dt = c_dt.replace(tzinfo=timezone.utc)
        u_dt = datetime.fromisoformat(row["updated_at"])
        if u_dt.tzinfo is None:
            u_dt = u_dt.replace(tzinfo=timezone.utc)
        l_dt = None
        if row["last_run_at"]:
            l_dt = datetime.fromisoformat(row["last_run_at"])
            if l_dt.tzinfo is None:
                l_dt = l_dt.replace(tzinfo=timezone.utc)
        n_dt = None
        if row["next_run_at"]:
            n_dt = datetime.fromisoformat(row["next_run_at"])
            if n_dt.tzinfo is None:
                n_dt = n_dt.replace(tzinfo=timezone.utc)

        return ScheduleRecord(
            schedule_id=row["schedule_id"],
            name=row["name"],
            task_type=TaskType(row["task_type"]),
            schedule_type=ScheduleType(row["schedule_type"]),
            expression=row["expression"],
            timezone_str=row["timezone_str"],
            is_enabled=bool(row["is_enabled"]),
            is_paused=bool(row["is_paused"]),
            missed_run_policy=MissedRunPolicy(row["missed_run_policy"]),
            created_at=c_dt,
            updated_at=u_dt,
            last_run_at=l_dt,
            next_run_at=n_dt,
            total_runs=row["total_runs"],
            instruction=row["instruction"],
            metadata=json.loads(row["metadata_json"]),
        )
