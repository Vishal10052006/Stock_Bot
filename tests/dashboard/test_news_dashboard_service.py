"""Regression test suite for NewsDashboardService and snapshot integration.

Verifies:
1. NewsDashboardService imports and instantiates cleanly.
2. get_overview returns point-in-time summary with broker_locked=True and 0 broker orders.
3. Secret redaction functions scrub sensitive patterns.
4. Snapshot integration helper returns healthy overview with error=None.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import pytest

from dashboard.news_contracts import (
    NewsFeedItem,
    NewsMonitoringSummary,
    ProviderHealthSummary,
    sanitize_text,
    sanitize_url,
)
from dashboard.news_service import NewsDashboardService, redact_secrets
from scripts.publish_live_review_snapshot import _get_news_monitoring_snapshot_view


def test_news_dashboard_service_overview_invariants() -> None:
    """NewsDashboardService overview must enforce broker lock and point-in-time safety."""
    service = NewsDashboardService()
    now_dt = datetime.now(timezone.utc)
    overview = service.get_overview(as_of=now_dt)

    assert isinstance(overview, NewsMonitoringSummary)
    assert overview.broker_locked is True
    assert overview.broker_orders_count == 0
    assert overview.overall_health in {"HEALTHY", "DEGRADED", "UNCONFIGURED"}

    # Serializes to dict
    ov_dict = overview.to_dict()
    assert ov_dict["broker_locked"] is True
    assert ov_dict["broker_orders_count"] == 0


def test_news_dashboard_service_secret_redaction() -> None:
    """Sensitive patterns must be sanitized recursively."""
    payload = {
        "api_key": "secret_abc123456",
        "authorization": "Bearer eyJhbGciOiJIUzI1NiJ9",
        "normal_text": "Quarterly earnings report for RELIANCE",
    }
    redacted = redact_secrets(payload)
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["authorization"] == "[REDACTED]"
    assert "RELIANCE" in redacted["normal_text"]


def test_news_snapshot_view_integration() -> None:
    """Snapshot integration helper must return healthy overview with error=None."""
    now_dt = datetime.now(timezone.utc)
    view = _get_news_monitoring_snapshot_view(now_dt)

    assert "error" not in view["overview"] or view["overview"].get("error") is None
    assert view["overview"]["overall_health"] in {"HEALTHY", "DEGRADED"}
    assert isinstance(view["providers"], list)
    assert isinstance(view["recent_feed"]["items"], list)
    assert view["diagnostics"]["overall_status"] in {"HEALTHY", "DEGRADED"}
