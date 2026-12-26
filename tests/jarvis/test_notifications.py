"""Unit tests for Jarvis notification system, deduplication, and secret scrubbing."""

from __future__ import annotations

from datetime import datetime, timezone
import pytest

from jarvis.tasks.notifications import (
    MemoryNotificationSink,
    Notification,
    NotificationManager,
    NotificationSeverity,
    NotificationType,
)


def test_notification_creation_and_credential_scrubbing():
    now = datetime.now(timezone.utc)

    # Secret pattern in title and message
    notif = Notification(
        notification_id="notif_1",
        notification_type=NotificationType.TASK_FAILED,
        severity=NotificationSeverity.ERROR,
        title="Error with api_key in task",
        message="The password or token failed authentication.",
        timestamp=now,
    )

    # Must be sanitized
    assert "api_key" not in notif.title
    assert "[REDACTED]" in notif.title
    assert "password" not in notif.message
    assert "token" not in notif.message
    assert "[REDACTED]" in notif.message


def test_notification_deduplication_prevents_storms():
    sink = MemoryNotificationSink()
    manager = NotificationManager(sinks=[sink])
    now = datetime.now(timezone.utc)

    notif = Notification(
        notification_id="storm_1",
        notification_type=NotificationType.TASK_FAILED,
        severity=NotificationSeverity.WARNING,
        title="Feed latency warning",
        message="Feed latency exceeded 5 seconds.",
        timestamp=now,
    )

    # First delivery succeeds
    assert manager.notify(notif) is True
    assert sink.count() == 1

    # Identical repeated notification is deduplicated (returns False)
    assert manager.notify(notif) is False
    assert sink.count() == 1

    # After clearing seen cache, delivery succeeds again
    manager.clear_seen()
    assert manager.notify(notif) is True
    assert sink.count() == 2


def test_sink_filtering_and_retrieval():
    sink = MemoryNotificationSink()
    now = datetime.now(timezone.utc)

    sink.deliver(
        Notification(
            notification_id="n1",
            notification_type=NotificationType.TASK_COMPLETED,
            severity=NotificationSeverity.INFO,
            title="Scan complete",
            message="No actionable setups.",
            timestamp=now,
        )
    )
    sink.deliver(
        Notification(
            notification_id="n2",
            notification_type=NotificationType.PERMISSION_DENIED,
            severity=NotificationSeverity.WARNING,
            title="Permission denied",
            message="Attempted restricted operation.",
            timestamp=now,
        )
    )

    assert sink.count() == 2
    info_notifs = sink.get_notifications(severity=NotificationSeverity.INFO)
    assert len(info_notifs) == 1
    assert info_notifs[0].notification_id == "n1"

    perm_notifs = sink.get_notifications(notification_type=NotificationType.PERMISSION_DENIED)
    assert len(perm_notifs) == 1
    assert perm_notifs[0].notification_id == "n2"

