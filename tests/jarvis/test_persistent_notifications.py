"""Comprehensive unit tests for Jarvis PersistentNotificationStore, SQLite persistence, and lifecycle."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
import pytest

from jarvis.tasks.notifications import (
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
    PersistentNotificationStore,
    sanitize_text,
)


def test_persistent_notification_store_crud():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "test_notifications.db"
        store = PersistentNotificationStore(db_path=db_path)

        assert store.count() == 0
        assert store.unread_count() == 0

        now = datetime.now(timezone.utc)
        notif1 = Notification(
            notification_id="n_001",
            notification_type=NotificationType.TASK_COMPLETED,
            severity=NotificationSeverity.INFO,
            title="Data sync completed",
            message="NSE 5m feed synchronized 75 candles.",
            timestamp=now,
            correlation_id="corr_101",
            metadata={"source": "sync_worker"},
        )
        assert store.deliver(notif1) is True
        assert store.count() == 1
        assert store.unread_count() == 1

        notif2 = Notification(
            notification_id="n_002",
            notification_type=NotificationType.SECURITY_ALERT,
            severity=NotificationSeverity.ERROR,
            title="Permission violation blocked",
            message="Attempted to write outside allowlist.",
            timestamp=now,
            correlation_id="corr_102",
            metadata={"violator": "unauthorized_tool"},
        )
        assert store.deliver(notif2) is True
        assert store.count() == 2
        assert store.unread_count() == 2

        # Retrieve all
        all_notifs = store.get_notifications()
        assert len(all_notifs) == 2

        # Filter by severity
        err_notifs = store.get_notifications(severity=NotificationSeverity.ERROR)
        assert len(err_notifs) == 1
        assert err_notifs[0].notification_id == "n_002"

        # Filter by type
        sec_notifs = store.get_notifications(notification_type=NotificationType.SECURITY_ALERT)
        assert len(sec_notifs) == 1
        assert sec_notifs[0].notification_id == "n_002"

        # Mark read
        assert store.mark_read("n_001") is True
        assert store.unread_count() == 1

        # Unread filter
        unread = store.get_notifications(unread_only=True)
        assert len(unread) == 1
        assert unread[0].notification_id == "n_002"

        # Acknowledge
        assert store.acknowledge("n_002", acknowledged_by="LEAD_OPERATOR") is True
        assert store.unread_count() == 0
        ack_notifs = [n for n in store.get_notifications() if n.notification_id == "n_002"]
        assert len(ack_notifs) == 1
        assert ack_notifs[0].is_acknowledged is True
        assert ack_notifs[0].acknowledged_by == "LEAD_OPERATOR"
        assert ack_notifs[0].acknowledged_at is not None

        # Summary
        summary = store.get_summary()
        assert summary["total"] == 2
        assert summary["unread"] == 0
        assert summary["by_severity"]["INFO"] == 1
        assert summary["by_severity"]["ERROR"] == 1


def test_persistent_notification_store_restart_survival():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "restart_test.db"
        store1 = PersistentNotificationStore(db_path=db_path)

        now = datetime.now(timezone.utc)
        notif = Notification(
            notification_id="notif_restart_01",
            notification_type=NotificationType.SYSTEM_ALERT,
            severity=NotificationSeverity.WARNING,
            title="Feed delayed warning",
            message="Timestamp skew detected on candle feed.",
            timestamp=now,
        )
        store1.deliver(notif)
        assert store1.count() == 1

        # Simulate process termination and re-opening SQLite database
        del store1

        store2 = PersistentNotificationStore(db_path=db_path)
        assert store2.count() == 1
        records = store2.get_notifications()
        assert len(records) == 1
        assert records[0].notification_id == "notif_restart_01"
        assert records[0].title == "Feed delayed warning"
        assert records[0].severity == NotificationSeverity.WARNING


def test_notification_manager_with_persistent_store():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "mgr_test.db"
        store = PersistentNotificationStore(db_path=db_path)
        mgr = NotificationManager(sinks=[store])

        # Dispatch via emit
        n1 = mgr.emit(
            notification_type=NotificationType.TASK_FAILED,
            severity=NotificationSeverity.CRITICAL,
            title="Backtest failed with memory error",
            message="OOM during tick simulation.",
            correlation_id="task_fail_1",
        )
        assert store.count() == 1
        stored = store.get_notifications()[0]
        assert stored.notification_id == n1.notification_id
        assert stored.severity == NotificationSeverity.CRITICAL


def test_mark_all_read():
    with tempfile.TemporaryDirectory() as tmp_dir:
        db_path = Path(tmp_dir) / "all_read.db"
        store = PersistentNotificationStore(db_path=db_path)
        now = datetime.now(timezone.utc)

        for i in range(5):
            store.deliver(
                Notification(
                    notification_id=f"item_{i}",
                    notification_type=NotificationType.TASK_COMPLETED,
                    severity=NotificationSeverity.INFO,
                    title=f"Task {i} complete",
                    message="Done",
                    timestamp=now,
                )
            )

        assert store.unread_count() == 5
        count_updated = store.mark_all_read()
        assert count_updated == 5
        assert store.unread_count() == 0
