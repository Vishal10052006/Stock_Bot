"""Durable persistence configuration for JARVIS runtime storage and services."""

from __future__ import annotations

import os
from pathlib import Path


DEFAULT_RUNTIME_DIR = Path(os.environ.get("STOCK_BOT_RUNTIME_DIR", ".stock_bot_runtime")).resolve()

DEFAULT_TASK_DB_PATH = Path(
    os.environ.get("JARVIS_TASK_DB_PATH", str(DEFAULT_RUNTIME_DIR / "tasks.db"))
)

DEFAULT_NOTIFICATION_DB_PATH = Path(
    os.environ.get("JARVIS_NOTIFICATION_DB_PATH", str(DEFAULT_RUNTIME_DIR / "notifications.db"))
)

DEFAULT_MEMORY_DB_PATH = Path(
    os.environ.get("JARVIS_MEMORY_DB_PATH", str(DEFAULT_RUNTIME_DIR / "memory.db"))
)

DEFAULT_AUDIT_LOG_PATH = Path(
    os.environ.get("JARVIS_AUDIT_LOG_PATH", str(DEFAULT_RUNTIME_DIR / "audit.jsonl"))
)

DEFAULT_SNAPSHOT_PATH = Path(
    os.environ.get(
        "STOCK_BOT_SNAPSHOT_PATH",
        str(DEFAULT_RUNTIME_DIR / "sessions/LOCAL-REVIEW/operator_snapshot.json"),
    )
)

DEFAULT_JOURNAL_PATH = Path(
    os.environ.get(
        "STOCK_BOT_JOURNAL_PATH",
        str(DEFAULT_RUNTIME_DIR / "sessions/LOCAL-REVIEW/manual_review_journal.jsonl"),
    )
)


def ensure_runtime_directories() -> None:
    """Ensure standard runtime storage directories exist safely."""
    DEFAULT_RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    DEFAULT_TASK_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_NOTIFICATION_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_MEMORY_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DEFAULT_AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)

