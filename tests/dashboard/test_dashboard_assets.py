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
    assert "Final Trade Setup — STOCK_BOT Decision" in html
    assert "finalTradeSetup" not in html or "final_trade_setup" in html
    assert "finalReviewReady" in html
    assert "only the canonical final candidate" in html


def test_demo_snapshot_remains_observation_only():
    """The legacy demo payload must not claim broker authority."""
    root = Path(__file__).resolve().parents[2]
    snapshot = json.loads(
        (root / "dashboard" / "demo_snapshot.json").read_text(encoding="utf-8")
    )

    assert snapshot["mode"] == "research_paper_demo"
    assert snapshot["metrics"]["execution.fill_count"] == 0
    assert snapshot["health"][4]["status"] == "LOCKED"
