"""Tests for Feed Continuity Surveillance Subsystem."""

from __future__ import annotations

import time
import pytest

from trading.observation.feed_continuity import (
    ConnectionState,
    FeedContinuitySessionReport,
    FeedContinuityTracker,
    FeedInterruptionRecord,
    OutageCategory,
)


class TestFeedContinuity:
    def test_clean_session_continuity(self) -> None:
        """Session with zero interruptions passes continuity."""
        tracker = FeedContinuityTracker("SESSION-TEST-001", total_session_seconds=1000.0)
        tracker.record_connection_start()
        tracker.record_heartbeat()

        rep = tracker.evaluate()
        assert rep.continuity_passed is True
        assert rep.interruptions_count == 0
        assert rep.total_downtime_seconds == 0.0
        assert rep.continuity_pct == 100.0
        assert rep.connection_state == ConnectionState.CONNECTED

    def test_interruption_and_reconnection_preserves_history(self) -> None:
        """Reconnection preserves previous interruption record and does not erase history."""
        tracker = FeedContinuityTracker("SESSION-TEST-002", total_session_seconds=1000.0)
        tracker.record_connection_start("2026-10-28T09:15:00Z")

        # Interruption occurs
        tracker.record_interruption(
            OutageCategory.PROVIDER_OUTAGE,
            "Upstream WebSocket disconnect",
            timestamp_iso="2026-10-28T10:00:00Z",
        )
        assert tracker.state == ConnectionState.INTERRUPTED

        # Reconnection after 30s
        rec = tracker.record_reconnection("2026-10-28T10:00:30Z")
        assert rec is not None
        assert rec.category == OutageCategory.PROVIDER_OUTAGE
        assert rec.recovered is True
        assert tracker.state == ConnectionState.CONNECTED

        rep = tracker.evaluate()
        # History is preserved!
        assert rep.interruptions_count == 1
        assert len(rep.interruptions) == 1
        assert rep.interruptions[0].category == OutageCategory.PROVIDER_OUTAGE
        assert rep.unrecovered_interruptions_count == 0

    def test_outage_classification_categories(self) -> None:
        """Tracker correctly records distinct outage categories."""
        tracker = FeedContinuityTracker("SESSION-TEST-003")
        tracker.record_connection_start()

        categories = [
            (OutageCategory.PROVIDER_OUTAGE, "Cloudflare WAF / 5xx"),
            (OutageCategory.LOCAL_NETWORK_OUTAGE, "Host interface reset"),
            (OutageCategory.SUBSCRIPTION_FAILURE, "Instrument channel rejected"),
            (OutageCategory.INTERNAL_PROCESSING_FAILURE, "Buffer queue overflow"),
        ]

        for cat, desc in categories:
            tracker.record_interruption(cat, desc)
            tracker.record_reconnection()

        rep = tracker.evaluate()
        assert rep.interruptions_count == 4
        recorded_cats = [i.category for i in rep.interruptions]
        assert recorded_cats == [c[0].value for c in categories]

    def test_unrecovered_interruption_fails_continuity(self) -> None:
        """Active unrecovered interruption marks continuity_passed as False."""
        tracker = FeedContinuityTracker("SESSION-TEST-004", total_session_seconds=1000.0)
        tracker.record_connection_start()
        tracker.record_interruption(OutageCategory.PROVIDER_OUTAGE, "Connection lost")

        rep = tracker.evaluate()
        assert rep.unrecovered_interruptions_count == 1
        assert rep.continuity_passed is False
        assert rep.connection_state == ConnectionState.INTERRUPTED

