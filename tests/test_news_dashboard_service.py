"""Regression tests for dashboard.news_service integration and snapshot view."""

import pytest
from datetime import datetime, timezone
from dashboard.news_service import NewsDashboardService
from scripts.publish_live_review_snapshot import _get_news_monitoring_snapshot_view
import scripts.publish_live_review_snapshot as p_snapshot


def test_news_dashboard_service_import_and_initialization():
    """Verify that NewsDashboardService can be instantiated without missing dependency errors."""
    service = NewsDashboardService()
    assert service is not None
    assert hasattr(service, "get_overview")
    assert hasattr(service, "get_provider_health")
    assert hasattr(service, "get_news_feed")
    assert hasattr(service, "get_diagnostics")


def test_news_dashboard_service_get_overview():
    """Verify that get_overview executes point-in-time assessment without attribute errors."""
    service = NewsDashboardService()
    now_dt = datetime.now(timezone.utc)
    overview = service.get_overview(as_of=now_dt)
    assert overview is not None
    ov_dict = overview.to_dict()
    assert isinstance(ov_dict, dict)
    assert "timestamp" in ov_dict
    assert "overall_health" in ov_dict


def test_news_monitoring_snapshot_view_integration():
    """Verify that _get_news_monitoring_snapshot_view returns structured overview with zero import errors."""
    p_snapshot._NEWS_MONITORING_CACHE = {}
    p_snapshot._NEWS_MONITORING_CACHE_TS = 0.0

    now_dt = datetime.now(timezone.utc)
    res = _get_news_monitoring_snapshot_view(now_dt)
    assert isinstance(res, dict)
    assert "overview" in res
    assert "providers" in res
    assert "recent_feed" in res
    assert "diagnostics" in res

    overview = res["overview"]
    assert overview.get("error") is None
