"""Primitive 4 (Memory): Persistent SQLite WAL + FTS5 memory, audit traces, and action tokens."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3
import threading
from typing import Any, Mapping
from uuid import uuid4
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def _now_ist() -> datetime:
    return datetime.now(IST)


class MaahiMemoryStore:
    """Crash-safe SQLite WAL + FTS5 store for Maahi conversations, preferences, notes, and audits."""

    def __init__(self, db_path: str | Path = Path(".stock_bot_runtime/maahi_memory.db")) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._fts_enabled = False
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=5000")
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversation_turns (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    mode TEXT DEFAULT '',
                    model TEXT DEFAULT '',
                    tool_traces_json TEXT DEFAULT '[]',
                    cards_json TEXT DEFAULT '[]',
                    timestamp_ist TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_turns_conv ON conversation_turns(conversation_id, id);

                CREATE TABLE IF NOT EXISTS operator_preferences (
                    key TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at_ist TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pinned_notes (
                    note_id TEXT PRIMARY KEY,
                    content TEXT NOT NULL,
                    tag TEXT DEFAULT 'general',
                    created_at_ist TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tool_audit_traces (
                    trace_id TEXT PRIMARY KEY,
                    conversation_id TEXT DEFAULT '',
                    tool_name TEXT NOT NULL,
                    args_json TEXT DEFAULT '{}',
                    status TEXT NOT NULL,
                    latency_ms REAL DEFAULT 0.0,
                    summary TEXT DEFAULT '',
                    confirmed INTEGER DEFAULT 0,
                    actor TEXT DEFAULT 'system',
                    timestamp_ist TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_tool_traces_ts ON tool_audit_traces(timestamp_ist DESC);

                CREATE TABLE IF NOT EXISTS pending_actions (
                    token TEXT PRIMARY KEY,
                    tool_name TEXT NOT NULL,
                    action TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    title TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    severity TEXT DEFAULT 'WARNING',
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    created_at_ist TEXT NOT NULL,
                    expires_at_ist TEXT NOT NULL,
                    executed_at_ist TEXT,
                    result_json TEXT
                );
                """
            )
            try:
                conn.executescript(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS conversation_fts USING fts5(
                        content, conversation_id UNINDEXED, role UNINDEXED, timestamp_ist UNINDEXED
                    );
                    CREATE VIRTUAL TABLE IF NOT EXISTS tool_traces_fts USING fts5(
                        summary, tool_name, trace_id UNINDEXED, timestamp_ist UNINDEXED
                    );
                    """
                )
                self._fts_enabled = True
            except sqlite3.OperationalError:
                self._fts_enabled = False
            conn.commit()

    def record_turn(
        self,
        conversation_id: str,
        role: str,
        content: str,
        *,
        mode: str = "",
        model: str = "",
        tool_traces: list[dict[str, Any]] | None = None,
        cards: list[dict[str, Any]] | None = None,
        timestamp_ist: str | None = None,
    ) -> int:
        ts = timestamp_ist or _now_ist().isoformat()
        with self._lock, closing(self._connect()) as conn:
            cur = conn.execute(
                """
                INSERT INTO conversation_turns(
                    conversation_id, role, content, mode, model, tool_traces_json, cards_json, timestamp_ist
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(conversation_id or "conv_default"),
                    str(role),
                    str(content),
                    str(mode),
                    str(model),
                    json.dumps(tool_traces or [], default=str),
                    json.dumps(cards or [], default=str),
                    ts,
                ),
            )
            if self._fts_enabled:
                conn.execute(
                    "INSERT INTO conversation_fts(content, conversation_id, role, timestamp_ist) VALUES (?, ?, ?, ?)",
                    (str(content), str(conversation_id or "conv_default"), str(role), ts),
                )
            conn.commit()
            return int(cur.lastrowid or 0)

    def get_history(self, conversation_id: str = "conv_default", *, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT id, conversation_id, role, content, mode, model, tool_traces_json, cards_json, timestamp_ist
                FROM conversation_turns
                WHERE conversation_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (str(conversation_id or "conv_default"), max(1, int(limit))),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in reversed(rows):
            try:
                traces = json.loads(r["tool_traces_json"] or "[]")
            except Exception:
                traces = []
            try:
                cards = json.loads(r["cards_json"] or "[]")
            except Exception:
                cards = []
            out.append(
                {
                    "id": int(r["id"]),
                    "conversation_id": str(r["conversation_id"]),
                    "role": str(r["role"]),
                    "content": str(r["content"]),
                    "mode": str(r["mode"] or ""),
                    "model": str(r["model"] or ""),
                    "tool_traces": traces,
                    "cards": cards,
                    "timestamp": str(r["timestamp_ist"]),
                    "timestamp_ist": str(r["timestamp_ist"]),
                }
            )
        return out

    def search_memory(self, query: str, *, limit: int = 10) -> dict[str, Any]:
        q = str(query or "").strip()
        if not q:
            return {"turns": [], "tool_traces": [], "fts_enabled": self._fts_enabled}
        with self._lock, closing(self._connect()) as conn:
            turns: list[dict[str, Any]] = []
            traces: list[dict[str, Any]] = []
            if self._fts_enabled:
                safe_q = '"' + q.replace('"', '""') + '"'
                try:
                    trows = conn.execute(
                        "SELECT conversation_id, role, content, timestamp_ist FROM conversation_fts WHERE conversation_fts MATCH ? LIMIT ?",
                        (safe_q, limit),
                    ).fetchall()
                    turns = [dict(r) for r in trows]
                    arows = conn.execute(
                        "SELECT trace_id, tool_name, summary, timestamp_ist FROM tool_traces_fts WHERE tool_traces_fts MATCH ? LIMIT ?",
                        (safe_q, limit),
                    ).fetchall()
                    traces = [dict(r) for r in arows]
                except sqlite3.OperationalError:
                    pass
            if not turns:
                like = f"%{q}%"
                trows = conn.execute(
                    "SELECT conversation_id, role, content, timestamp_ist FROM conversation_turns WHERE content LIKE ? ORDER BY id DESC LIMIT ?",
                    (like, limit),
                ).fetchall()
                turns = [dict(r) for r in trows]
            if not traces:
                like = f"%{q}%"
                arows = conn.execute(
                    "SELECT trace_id, tool_name, summary, timestamp_ist FROM tool_audit_traces WHERE summary LIKE ? OR tool_name LIKE ? ORDER BY timestamp_ist DESC LIMIT ?",
                    (like, like, limit),
                ).fetchall()
                traces = [dict(r) for r in arows]
        return {"turns": turns, "tool_traces": traces, "fts_enabled": self._fts_enabled}

    def set_preference(self, key: str, value: Any) -> dict[str, Any]:
        ts = _now_ist().isoformat()
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO operator_preferences(key, value_json, updated_at_ist)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at_ist=excluded.updated_at_ist
                """,
                (str(key), json.dumps(value, default=str), ts),
            )
            conn.commit()
        return {"key": str(key), "value": value, "updated_at_ist": ts}

    def get_preferences(self) -> dict[str, Any]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute("SELECT key, value_json FROM operator_preferences").fetchall()
        out: dict[str, Any] = {}
        for r in rows:
            try:
                out[str(r["key"])] = json.loads(r["value_json"])
            except Exception:
                out[str(r["key"])] = r["value_json"]
        return out

    def add_note(self, content: str, *, tag: str = "general") -> dict[str, Any]:
        note_id = f"NOTE-{uuid4().hex[:8]}"
        ts = _now_ist().isoformat()
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                "INSERT INTO pinned_notes(note_id, content, tag, created_at_ist) VALUES (?, ?, ?, ?)",
                (note_id, str(content), str(tag), ts),
            )
            conn.commit()
        return {"note_id": note_id, "content": str(content), "tag": str(tag), "created_at_ist": ts}

    def list_notes(self, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT note_id, content, tag, created_at_ist FROM pinned_notes ORDER BY created_at_ist DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [dict(r) for r in rows]

    def log_tool_trace(
        self,
        *,
        tool_name: str,
        args: Mapping[str, Any] | None,
        status: str,
        latency_ms: float,
        summary: str,
        conversation_id: str = "",
        confirmed: bool = False,
        actor: str = "maahi_agent",
    ) -> dict[str, Any]:
        trace_id = f"TRC-{uuid4().hex[:10]}"
        ts = _now_ist().isoformat()
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO tool_audit_traces(
                    trace_id, conversation_id, tool_name, args_json, status, latency_ms, summary, confirmed, actor, timestamp_ist
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    trace_id,
                    str(conversation_id),
                    str(tool_name),
                    json.dumps(dict(args or {}), default=str),
                    str(status),
                    round(float(latency_ms), 2),
                    str(summary)[:500],
                    1 if confirmed else 0,
                    str(actor),
                    ts,
                ),
            )
            if self._fts_enabled:
                conn.execute(
                    "INSERT INTO tool_traces_fts(summary, tool_name, trace_id, timestamp_ist) VALUES (?, ?, ?, ?)",
                    (str(summary)[:500], str(tool_name), trace_id, ts),
                )
            conn.commit()
        return {
            "trace_id": trace_id,
            "tool": str(tool_name),
            "status": str(status),
            "latency_ms": round(float(latency_ms), 2),
            "summary": str(summary)[:500],
            "confirmed": bool(confirmed),
            "actor": str(actor),
            "timestamp_ist": ts,
        }

    def list_tool_traces(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT trace_id, conversation_id, tool_name, args_json, status, latency_ms, summary, confirmed, actor, timestamp_ist
                FROM tool_audit_traces
                ORDER BY timestamp_ist DESC
                LIMIT ?
                """,
                (max(1, int(limit)),),
            ).fetchall()
        return [
            {
                "trace_id": str(r["trace_id"]),
                "tool": str(r["tool_name"]),
                "status": str(r["status"]),
                "latency_ms": float(r["latency_ms"] or 0.0),
                "summary": str(r["summary"] or ""),
                "confirmed": bool(r["confirmed"]),
                "actor": str(r["actor"] or "maahi_agent"),
                "timestamp_ist": str(r["timestamp_ist"]),
            }
            for r in rows
        ]

    def create_pending_action(
        self,
        *,
        tool_name: str,
        action: str,
        payload: Mapping[str, Any],
        title: str,
        summary: str,
        severity: str = "WARNING",
        ttl_sec: int = 600,
    ) -> dict[str, Any]:
        token = f"ACT-{uuid4().hex[:12]}"
        now = _now_ist()
        expires = now + timedelta(seconds=max(30, int(ttl_sec)))
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                INSERT INTO pending_actions(
                    token, tool_name, action, payload_json, title, summary, severity, status, created_at_ist, expires_at_ist
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', ?, ?)
                """,
                (
                    token,
                    str(tool_name),
                    str(action),
                    json.dumps(dict(payload), default=str),
                    str(title),
                    str(summary),
                    str(severity),
                    now.isoformat(),
                    expires.isoformat(),
                ),
            )
            conn.commit()
        return {
            "token": token,
            "tool_name": str(tool_name),
            "action": str(action),
            "payload": dict(payload),
            "title": str(title),
            "summary": str(summary),
            "severity": str(severity),
            "status": "PENDING",
            "created_at_ist": now.isoformat(),
            "expires_at_ist": expires.isoformat(),
        }

    def get_pending_action(self, token: str) -> dict[str, Any] | None:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute("SELECT * FROM pending_actions WHERE token = ?", (str(token),)).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row["payload_json"] or "{}")
        except Exception:
            payload = {}
        try:
            result = json.loads(row["result_json"]) if row["result_json"] else None
        except Exception:
            result = None
        return {
            "token": str(row["token"]),
            "tool_name": str(row["tool_name"]),
            "action": str(row["action"]),
            "payload": payload,
            "title": str(row["title"]),
            "summary": str(row["summary"]),
            "severity": str(row["severity"]),
            "status": str(row["status"]),
            "created_at_ist": str(row["created_at_ist"]),
            "expires_at_ist": str(row["expires_at_ist"]),
            "executed_at_ist": row["executed_at_ist"],
            "result": result,
        }

    def finalize_pending_action(self, token: str, *, status: str, result: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
        ts = _now_ist().isoformat()
        with self._lock, closing(self._connect()) as conn:
            conn.execute(
                """
                UPDATE pending_actions
                SET status = ?, executed_at_ist = ?, result_json = ?
                WHERE token = ?
                """,
                (str(status), ts, json.dumps(dict(result or {}), default=str), str(token)),
            )
            conn.commit()
        return self.get_pending_action(token)
