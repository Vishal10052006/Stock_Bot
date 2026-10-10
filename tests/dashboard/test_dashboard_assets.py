import json
from pathlib import Path


def test_v1_dashboard_is_local_desk_style_and_canonical():
    """The dashboard must present the V1 contract in the local desk UI."""
    root = Path(__file__).resolve().parents[2]
    html = (root / "dashboard" / "index.html").read_text(encoding="utf-8")

    assert "STOCK_BOT" in html
    assert "V1 MANUAL REVIEW DESK" in html
    assert "BROKER: LOCKED" in html
    assert "Ranked Setups" in html
    assert "Desk Trade Copilot" in html
    assert "Accept setup" in html
    assert "Reject setup" in html
    assert 'id="acceptBtn" disabled' in html
    assert 'id="rejectBtn" disabled' in html
    assert "setReviewControls" in html
    assert "Review unavailable — waiting for a canonical V1 signal." in html
    assert "Prediction evidence" in html
    assert "Human review evidence" in html
    assert 'fetch("/api/snapshot"' in html
    assert 'fetch("/api/review"' in html
    assert 'fetch("/api/outcome"' in html
    assert "NO BROKER ORDER AUTHORITY" in html
    assert "MANUAL_REAL_MONEY_REVIEW" in html


def test_demo_snapshot_remains_observation_only():
    """The legacy demo payload must not claim broker authority."""
    root = Path(__file__).resolve().parents[2]
    snapshot = json.loads(
        (root / "dashboard" / "demo_snapshot.json").read_text(encoding="utf-8")
    )

    assert snapshot["mode"] == "research_paper_demo"
    assert snapshot["metrics"]["execution.fill_count"] == 0
    assert snapshot["health"][4]["status"] == "LOCKED"


def test_v1_dashboard_chart_freshness_and_timestamps():
    """The dashboard must display prominent chart freshness, forming indicators, and timestamps."""
    root = Path(__file__).resolve().parents[2]
    html = (root / "dashboard" / "index.html").read_text(encoding="utf-8")

    # Header indicators and badges
    assert 'id="chartFreshnessBadge"' in html
    assert 'id="chartCandleStateBadge"' in html
    assert 'class="chartMetaPill"' in html
    assert 'id="chartSymbol"' in html
    assert 'id="chartFreshnessWarning"' in html

    # Separate timestamps and age
    assert 'id="timeSourceEvent"' in html
    assert 'id="timeCandleRange"' in html
    assert 'id="timeFeedUpdate"' in html
    assert 'id="timeSnapshotGen"' in html
    assert 'id="timeCandleAge"' in html
    assert 'id="timeFreshnessReason"' in html

    # Signal levels and notices
    assert 'id="chartSignalId"' in html
    assert 'id="chartStrategyVersion"' in html

    # Accessibility attributes
    assert 'aria-label="5-minute candlestick chart"' in html
    assert 'role="region"' in html

    # Script logic for forming candles, watermarks, and accept blocking
    assert "candleBadge" in html
    assert "chart-watermark" in html
    assert "MARKET CLOSED" in html
    assert "DELAYED" in html
    assert "STALE" in html
    assert "UNAVAILABLE" in html
    assert "formatText" in html
