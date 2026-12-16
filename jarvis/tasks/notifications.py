"""Typed notification interface, deduplication, SQLite persistence, and delivery sinks for Jarvis."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import html
import json
from pathlib import Path
import os
import re
import sqlite3
from threading import RLock
from typing import Any, Callable, Iterator, Mapping, Protocol, Sequence
import urllib.request
import uuid

from jarvis.config import DEFAULT_NOTIFICATION_DB_PATH


class NotificationSeverity(str, Enum):
    """Notification urgency level."""

    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"


class NotificationType(str, Enum):
    """Functional event categories for notifications."""

    TASK_SCHEDULED = "TASK_SCHEDULED"
    TASK_STARTED = "TASK_STARTED"
    TASK_PROGRESS = "TASK_PROGRESS"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_CANCELLED = "TASK_CANCELLED"
    TASK_RETRYING = "TASK_RETRYING"
    REMINDER_DUE = "REMINDER_DUE"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    SCHEDULER_UNAVAILABLE = "SCHEDULER_UNAVAILABLE"
    SYSTEM_ALERT = "SYSTEM_ALERT"
    SECURITY_ALERT = "SECURITY_ALERT"
    MARKET_ALERT = "MARKET_ALERT"
    DECISION_ALERT = "DECISION_ALERT"
    AUDIT_EVENT = "AUDIT_EVENT"
    GENERAL = "GENERAL"


# Secret redaction pattern for notifications
_SECRET_PATTERNS = re.compile(
    r"(api[_-]?key|secret|token|password|passwd|private[_-]?key|\bauth\b|bearer|credential)",
    re.IGNORECASE,
)


def sanitize_text(text: str) -> str:
    """Scrub sensitive credential words from notification text."""
    if not text:
        return ""
    return _SECRET_PATTERNS.sub("[REDACTED]", text)


@dataclass(frozen=True, slots=True)
class Notification:
    """Immutable, deduplicated notification container with read/acknowledgement tracking."""

    notification_id: str
    notification_type: NotificationType
    severity: NotificationSeverity
    title: str
    message: str
    timestamp: datetime
    correlation_id: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    is_read: bool = False
    is_acknowledged: bool = False
    acknowledged_at: datetime | None = None
    acknowledged_by: str | None = None

    def __post_init__(self) -> None:
        if not self.notification_id.strip():
            raise ValueError("notification_id must not be empty")
        if not self.title.strip():
            raise ValueError("title must not be empty")
        if self.timestamp.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware (UTC)")
        # Scrub title and message upon initialization
        object.__setattr__(self, "title", sanitize_text(self.title))
        object.__setattr__(self, "message", sanitize_text(self.message))

    @property
    def fingerprint(self) -> str:
        """Stable fingerprint used for storm deduplication."""
        payload = {
            "type": self.notification_type.value,
            "title": self.title,
            "message": self.message,
            "correlation_id": self.correlation_id,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {
            "notification_id": self.notification_id,
            "notification_type": self.notification_type.value,
            "severity": self.severity.value,
            "title": self.title,
            "message": self.message,
            "timestamp": self.timestamp.isoformat(),
            "correlation_id": self.correlation_id,
            "fingerprint": self.fingerprint,
            "is_read": self.is_read,
            "is_acknowledged": self.is_acknowledged,
            "acknowledged_at": self.acknowledged_at.isoformat() if self.acknowledged_at else None,
            "acknowledged_by": self.acknowledged_by,
            "metadata": dict(self.metadata),
        }


class NotificationSink(Protocol):
    """Protocol for delivering notifications."""

    def deliver(self, notification: Notification) -> bool:
        ...


class NotificationStoreError(RuntimeError):
    """Raised when an operation against the notification store fails."""


class MemoryNotificationSink:
    """Thread-safe in-memory sink for testing, inspection, and desktop read models."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._notifications: list[Notification] = []

    def deliver(self, notification: Notification) -> bool:
        with self._lock:
            self._notifications.append(notification)
            return True

    def get_notifications(
        self,
        severity: NotificationSeverity | str | None = None,
        notification_type: NotificationType | str | None = None,
        limit: int | None = None,
        unread_only: bool = False,
    ) -> Sequence[Notification]:
        with self._lock:
            res = list(self._notifications)
            if severity is not None:
                sev_val = severity.value if isinstance(severity, NotificationSeverity) else str(severity)
                res = [n for n in res if n.severity.value == sev_val]
            if notification_type is not None:
                type_val = (
                    notification_type.value
                    if isinstance(notification_type, NotificationType)
                    else str(notification_type)
                )
                res = [n for n in res if n.notification_type.value == type_val]
            if unread_only:
                res = [n for n in res if not n.is_read]
            if limit is not None and limit > 0:
                res = res[-limit:]
            return tuple(res)

    def mark_read(self, notification_id: str) -> bool:
        with self._lock:
            for i, n in enumerate(self._notifications):
                if n.notification_id == notification_id:
                    updated = Notification(
                        notification_id=n.notification_id,
                        notification_type=n.notification_type,
                        severity=n.severity,
                        title=n.title,
                        message=n.message,
                        timestamp=n.timestamp,
                        correlation_id=n.correlation_id,
                        metadata=n.metadata,
                        is_read=True,
                        is_acknowledged=n.is_acknowledged,
                        acknowledged_at=n.acknowledged_at,
                        acknowledged_by=n.acknowledged_by,
                    )
                    self._notifications[i] = updated
                    return True
            return False

    def mark_all_read(self) -> int:
        with self._lock:
            count = 0
            for i, n in enumerate(self._notifications):
                if not n.is_read:
                    self._notifications[i] = Notification(
                        notification_id=n.notification_id,
                        notification_type=n.notification_type,
                        severity=n.severity,
                        title=n.title,
                        message=n.message,
                        timestamp=n.timestamp,
                        correlation_id=n.correlation_id,
                        metadata=n.metadata,
                        is_read=True,
                        is_acknowledged=n.is_acknowledged,
                        acknowledged_at=n.acknowledged_at,
                        acknowledged_by=n.acknowledged_by,
                    )
                    count += 1
            return count

    def acknowledge(self, notification_id: str, acknowledged_by: str = "OPERATOR") -> bool:
        with self._lock:
            for i, n in enumerate(self._notifications):
                if n.notification_id == notification_id:
                    updated = Notification(
                        notification_id=n.notification_id,
                        notification_type=n.notification_type,
                        severity=n.severity,
                        title=n.title,
                        message=n.message,
                        timestamp=n.timestamp,
                        correlation_id=n.correlation_id,
                        metadata=n.metadata,
                        is_read=True,
                        is_acknowledged=True,
                        acknowledged_at=datetime.now(timezone.utc),
                        acknowledged_by=acknowledged_by,
                    )
                    self._notifications[i] = updated
                    return True
            return False

    def count(self, unread_only: bool = False) -> int:
        with self._lock:
            if unread_only:
                return sum(1 for n in self._notifications if not n.is_read)
            return len(self._notifications)

    def unread_count(self) -> int:
        return self.count(unread_only=True)

    def get_summary(self) -> dict[str, Any]:
        with self._lock:
            by_sev: dict[str, int] = {}
            for n in self._notifications:
                by_sev[n.severity.value] = by_sev.get(n.severity.value, 0) + 1
            return {
                "total": len(self._notifications),
                "unread": self.unread_count(),
                "by_severity": by_sev,
            }

    def clear(self) -> None:
        with self._lock:
            self._notifications.clear()


class PersistentNotificationStore:
    """Thread-safe, durable SQLite notification store with WAL mode and lifecycle management."""

    SCHEMA_VERSION = 1

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            self._db_path = str(DEFAULT_NOTIFICATION_DB_PATH)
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
            yield conn
        finally:
            conn.close()

    def _init_database(self) -> None:
        if not self._is_in_memory:
            try:
                Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
            except OSError as e:
                raise NotificationStoreError(f"Cannot initialize database directory: {e}") from e

        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cursor = conn.execute("PRAGMA user_version;")
                    current_ver = int(cursor.fetchone()[0])
                    if current_ver == 0:
                        conn.execute("""
                            CREATE TABLE IF NOT EXISTS notifications (
                                notification_id TEXT PRIMARY KEY,
                                notification_type TEXT NOT NULL,
                                severity TEXT NOT NULL,
                                title TEXT NOT NULL,
                                message TEXT NOT NULL,
                                timestamp TEXT NOT NULL,
                                correlation_id TEXT,
                                fingerprint TEXT NOT NULL,
                                is_read INTEGER NOT NULL DEFAULT 0,
                                is_acknowledged INTEGER NOT NULL DEFAULT 0,
                                acknowledged_at TEXT,
                                acknowledged_by TEXT,
                                metadata_json TEXT NOT NULL DEFAULT '{}'
                            );
                        """)
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_notifs_ts ON notifications(timestamp DESC);")
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_notifs_read ON notifications(is_read);")
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_notifs_sev ON notifications(severity);")
                        conn.execute("CREATE INDEX IF NOT EXISTS idx_notifs_fp ON notifications(fingerprint);")
                        conn.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION};")

    def deliver(self, notification: Notification) -> bool:
        """Insert or update a notification durably."""
        with self._lock:
            try:
                with self._get_connection() as conn:
                    with conn:
                        conn.execute(
                            """
                            INSERT INTO notifications (
                                notification_id, notification_type, severity, title, message,
                                timestamp, correlation_id, fingerprint, is_read, is_acknowledged,
                                acknowledged_at, acknowledged_by, metadata_json
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(notification_id) DO UPDATE SET
                                title = excluded.title,
                                message = excluded.message,
                                is_read = excluded.is_read,
                                is_acknowledged = excluded.is_acknowledged,
                                acknowledged_at = excluded.acknowledged_at,
                                acknowledged_by = excluded.acknowledged_by;
                            """,
                            (
                                notification.notification_id,
                                notification.notification_type.value,
                                notification.severity.value,
                                notification.title,
                                notification.message,
                                notification.timestamp.isoformat(),
                                notification.correlation_id,
                                notification.fingerprint,
                                1 if notification.is_read else 0,
                                1 if notification.is_acknowledged else 0,
                                notification.acknowledged_at.isoformat() if notification.acknowledged_at else None,
                                notification.acknowledged_by,
                                json.dumps(dict(notification.metadata)),
                            ),
                        )
                return True
            except Exception:
                return False

    def get_notifications(
        self,
        severity: NotificationSeverity | str | None = None,
        notification_type: NotificationType | str | None = None,
        limit: int | None = 50,
        unread_only: bool = False,
    ) -> Sequence[Notification]:
        """Fetch notifications sorted newest first."""
        query = "SELECT * FROM notifications"
        clauses: list[str] = []
        params: list[Any] = []

        if severity is not None:
            sev_val = severity.value if isinstance(severity, NotificationSeverity) else str(severity)
            clauses.append("severity = ?")
            params.append(sev_val)

        if notification_type is not None:
            type_val = (
                notification_type.value
                if isinstance(notification_type, NotificationType)
                else str(notification_type)
            )
            clauses.append("notification_type = ?")
            params.append(type_val)

        if unread_only:
            clauses.append("is_read = 0")

        if clauses:
            query += " WHERE " + " AND ".join(clauses)

        query += " ORDER BY timestamp DESC, notification_id DESC"

        if limit is not None and limit > 0:
            query += " LIMIT ?"
            params.append(limit)

        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(query, params)
                rows = cursor.fetchall()

        results: list[Notification] = []
        for r in rows:
            ts = datetime.fromisoformat(r["timestamp"])
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)

            ack_at = None
            if r["acknowledged_at"]:
                ack_at = datetime.fromisoformat(r["acknowledged_at"])
                if ack_at.tzinfo is None:
                    ack_at = ack_at.replace(tzinfo=timezone.utc)

            try:
                ntype = NotificationType(r["notification_type"])
            except ValueError:
                ntype = NotificationType.GENERAL

            try:
                nsev = NotificationSeverity(r["severity"])
            except ValueError:
                nsev = NotificationSeverity.INFO

            meta = {}
            if r["metadata_json"]:
                try:
                    meta = json.loads(r["metadata_json"])
                except Exception:
                    pass

            results.append(
                Notification(
                    notification_id=r["notification_id"],
                    notification_type=ntype,
                    severity=nsev,
                    title=r["title"],
                    message=r["message"],
                    timestamp=ts,
                    correlation_id=r["correlation_id"],
                    metadata=meta,
                    is_read=bool(r["is_read"]),
                    is_acknowledged=bool(r["is_acknowledged"]),
                    acknowledged_at=ack_at,
                    acknowledged_by=r["acknowledged_by"],
                )
            )
        return tuple(results)

    def mark_read(self, notification_id: str) -> bool:
        """Mark a single notification as read."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cur = conn.execute(
                        "UPDATE notifications SET is_read = 1 WHERE notification_id = ?;",
                        (notification_id,),
                    )
                    return cur.rowcount > 0

    def mark_all_read(self) -> int:
        """Mark all unread notifications as read."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cur = conn.execute("UPDATE notifications SET is_read = 1 WHERE is_read = 0;")
                    return cur.rowcount

    def acknowledge(self, notification_id: str, acknowledged_by: str = "OPERATOR") -> bool:
        """Acknowledge a notification with operator attribution and UTC timestamp."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    cur = conn.execute(
                        """
                        UPDATE notifications
                        SET is_acknowledged = 1, is_read = 1, acknowledged_at = ?, acknowledged_by = ?
                        WHERE notification_id = ?;
                        """,
                        (now_iso, acknowledged_by, notification_id),
                    )
                    return cur.rowcount > 0

    def count(self, unread_only: bool = False) -> int:
        """Return total or unread count."""
        query = "SELECT COUNT(*) FROM notifications"
        if unread_only:
            query += " WHERE is_read = 0"
        with self._lock:
            with self._get_connection() as conn:
                cursor = conn.execute(query)
                return int(cursor.fetchone()[0])

    def unread_count(self) -> int:
        return self.count(unread_only=True)

    def get_summary(self) -> dict[str, Any]:
        """Return summary breakdown."""
        with self._lock:
            with self._get_connection() as conn:
                total = int(conn.execute("SELECT COUNT(*) FROM notifications").fetchone()[0])
                unread = int(conn.execute("SELECT COUNT(*) FROM notifications WHERE is_read = 0").fetchone()[0])
                cur = conn.execute("SELECT severity, COUNT(*) FROM notifications GROUP BY severity")
                by_sev = {row[0]: int(row[1]) for row in cur.fetchall()}
                return {
                    "total": total,
                    "unread": unread,
                    "by_severity": by_sev,
                }

    def clear(self) -> None:
        """Clear all stored notifications (used in test teardown)."""
        with self._lock:
            with self._get_connection() as conn:
                with conn:
                    conn.execute("DELETE FROM notifications;")


NotificationStore = PersistentNotificationStore


def _default_http_post(url: str, payload: bytes, timeout_seconds: float) -> int:
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "User-Agent": "StockBot-Notifier/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        return int(getattr(resp, "status", 200))


def _default_http_multipart(url: str, body: bytes, content_type: str, timeout_seconds: float) -> int:
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": content_type,
            "User-Agent": "StockBot-Notifier/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
        return int(getattr(resp, "status", 200))


def _build_telegram_photo_multipart(
    chat_id: str,
    caption: str,
    image_bytes: bytes,
    filename: str = "chart.png",
) -> tuple[bytes, str]:
    boundary = f"----StockBotBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []
    fields = (
        ("chat_id", chat_id),
        ("caption", caption[:1024]),
        ("parse_mode", "HTML"),
    )
    for name, value in fields:
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="photo"; filename="{filename}"\r\n'
            f"Content-Type: image/png\r\n\r\n"
        ).encode("utf-8")
        + image_bytes
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class TelegramBotSink:
    """Delivers selected notifications to Telegram via the official Bot API."""

    def __init__(
        self,
        bot_token: str,
        chat_id: str,
        *,
        enabled: bool = True,
        allowed_types: Sequence[NotificationType] | None = None,
        timeout_seconds: float = 10.0,
        api_base_url: str = "https://api.telegram.org",
        transport: Callable[[str, bytes, float], int] | None = None,
        photo_transport: Callable[[str, bytes, str, float], int] | None = None,
        extra_chat_ids_provider: Callable[[], Sequence[str]] | None = None,
    ) -> None:
        self._bot_token = bot_token.strip()
        raw_chats = [c.strip() for c in str(chat_id).split(",") if c.strip()]
        self._chat_ids: tuple[str, ...] = tuple(raw_chats)
        self._chat_id = self._chat_ids[0] if self._chat_ids else ""
        self._enabled = bool(enabled)
        self._allowed_types = frozenset(
            allowed_types
            if allowed_types is not None
            else (NotificationType.DECISION_ALERT, NotificationType.MARKET_ALERT)
        )
        self._timeout_seconds = float(timeout_seconds)
        self._api_base_url = api_base_url.rstrip("/")
        self._transport = transport or _default_http_post
        self._photo_transport = photo_transport or _default_http_multipart
        self._extra_chat_ids_provider = extra_chat_ids_provider

    @property
    def bot_token(self) -> str:
        """Return the configured Telegram bot token."""
        return self._bot_token

    @classmethod
    def from_env(cls) -> TelegramBotSink | None:
        """Build a Telegram sink from environment variables if configured and enabled."""
        enabled_raw = os.environ.get("STOCK_BOT_TELEGRAM_ENABLED", "true").strip().lower()
        if enabled_raw in {"0", "false", "no", "off"}:
            return None
        bot_token = (
            os.environ.get("TELEGRAM_BOT_TOKEN")
            or os.environ.get("STOCK_BOT_TELEGRAM_BOT_TOKEN")
            or ""
        ).strip()
        chat_id = (
            os.environ.get("TELEGRAM_CHAT_ID")
            or os.environ.get("STOCK_BOT_TELEGRAM_CHAT_ID")
            or ""
        ).strip()
        if not bot_token or not chat_id:
            return None
        extra_provider = None
        try:
            from desktop.telegram_bot_listener import TelegramSubscriptionStore

            extra_provider = TelegramSubscriptionStore().list_active_chat_ids
        except Exception:
            extra_provider = None
        return cls(
            bot_token=bot_token,
            chat_id=chat_id,
            enabled=True,
            extra_chat_ids_provider=extra_provider,
        )

    def _resolved_chat_ids(self) -> list[str]:
        targets: list[str] = []
        seen: set[str] = set()
        for cid in self._chat_ids:
            if cid and cid not in seen:
                seen.add(cid)
                targets.append(cid)
        if self._extra_chat_ids_provider is not None:
            try:
                for cid in self._extra_chat_ids_provider():
                    clean = str(cid).strip()
                    if clean and clean not in seen:
                        seen.add(clean)
                        targets.append(clean)
            except Exception:
                pass
        return targets

    def deliver(self, notification: Notification) -> bool:
        target_chats = self._resolved_chat_ids()
        if not self._enabled or not self._bot_token or not target_chats:
            return False
        if notification.metadata.get("telegram") is False:
            return False
        if (
            notification.notification_type not in self._allowed_types
            and notification.metadata.get("telegram") is not True
        ):
            return False

        title_escaped = html.escape(notification.title)
        msg_escaped = html.escape(notification.message)
        text = f"<b>{title_escaped}</b>\n\n{msg_escaped}".strip()
        image_bytes = notification.metadata.get("image_bytes")
        has_image = isinstance(image_bytes, (bytes, bytearray)) and len(image_bytes) > 0
        animation_url = str(notification.metadata.get("animation_url") or "").strip()
        poll_cfg = notification.metadata.get("poll") if isinstance(notification.metadata.get("poll"), Mapping) else None

        any_delivered = False
        for target_chat_id in target_chats:
            delivered_target = False
            if poll_cfg and poll_cfg.get("question") and isinstance(poll_cfg.get("options"), (list, tuple)):
                poll_payload = json.dumps(
                    {
                        "chat_id": target_chat_id,
                        "question": str(poll_cfg["question"])[:300],
                        "options": [str(o)[:100] for o in poll_cfg["options"][:10]],
                        "is_anonymous": bool(poll_cfg.get("is_anonymous", True)),
                    }
                ).encode("utf-8")
                poll_url = f"{self._api_base_url}/bot{self._bot_token}/sendPoll"
                try:
                    status = self._transport(poll_url, poll_payload, self._timeout_seconds)
                    if 200 <= int(status) < 300:
                        delivered_target = True
                except Exception:
                    pass

            if not delivered_target and animation_url:
                anim_payload = json.dumps(
                    {
                        "chat_id": target_chat_id,
                        "animation": animation_url,
                        "caption": text[:1024],
                        "parse_mode": "HTML",
                    }
                ).encode("utf-8")
                anim_url = f"{self._api_base_url}/bot{self._bot_token}/sendAnimation"
                try:
                    status = self._transport(anim_url, anim_payload, self._timeout_seconds)
                    if 200 <= int(status) < 300:
                        delivered_target = True
                except Exception:
                    pass

            if not delivered_target and has_image:
                photo_url = f"{self._api_base_url}/bot{self._bot_token}/sendPhoto"
                body, content_type = _build_telegram_photo_multipart(
                    target_chat_id,
                    text,
                    bytes(image_bytes),
                )
                try:
                    status = self._photo_transport(photo_url, body, content_type, self._timeout_seconds)
                    if 200 <= int(status) < 300:
                        delivered_target = True
                except Exception:
                    pass

            if not delivered_target:
                payload = json.dumps(
                    {
                        "chat_id": target_chat_id,
                        "text": text,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    }
                ).encode("utf-8")
                url = f"{self._api_base_url}/bot{self._bot_token}/sendMessage"
                try:
                    status = self._transport(url, payload, self._timeout_seconds)
                    if 200 <= int(status) < 300:
                        delivered_target = True
                except Exception:
                    pass

            if delivered_target:
                any_delivered = True

        return any_delivered


class NotificationManager:
    """Manages notification dispatching, deduplication, and sink delivery."""

    def __init__(self, sinks: Sequence[NotificationSink] | None = None) -> None:
        self._lock = RLock()
        self._sinks: list[NotificationSink] = list(sinks if sinks is not None else [PersistentNotificationStore()])
        self._seen_fingerprints: set[str] = set()

    def add_sink(self, sink: NotificationSink) -> None:
        with self._lock:
            if sink not in self._sinks:
                self._sinks.append(sink)

    def notify(self, notification: Notification) -> bool:
        """Deliver notification to sinks, deduplicating storm repetitions."""
        fp = notification.fingerprint
        with self._lock:
            if fp in self._seen_fingerprints:
                return False  # Deduplicated / throttled
            self._seen_fingerprints.add(fp)

            success = False
            for sink in self._sinks:
                try:
                    if sink.deliver(notification):
                        success = True
                except Exception:
                    pass
            return success

    def emit(
        self,
        notification_type: NotificationType | str,
        severity: NotificationSeverity | str,
        title: str,
        message: str,
        correlation_id: str | None = None,
        metadata: Mapping[str, Any] | None = None,
    ) -> Notification:
        """Convenience method to construct and dispatch a notification."""
        if isinstance(notification_type, str):
            try:
                ntype = NotificationType(notification_type)
            except ValueError:
                ntype = NotificationType.GENERAL
        else:
            ntype = notification_type

        if isinstance(severity, str):
            try:
                nsev = NotificationSeverity(severity)
            except ValueError:
                nsev = NotificationSeverity.INFO
        else:
            nsev = severity

        notif = Notification(
            notification_id=f"notif_{uuid.uuid4().hex[:12]}",
            notification_type=ntype,
            severity=nsev,
            title=title,
            message=message,
            timestamp=datetime.now(timezone.utc),
            correlation_id=correlation_id,
            metadata=dict(metadata or {}),
        )
        self.notify(notif)
        return notif

    def clear_seen(self) -> None:
        """Clear deduplication cache."""
        with self._lock:
            self._seen_fingerprints.clear()
