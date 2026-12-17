"""Tests for Research / News Module (C01 — Research Workbench).

Validates end-to-end evidence data-flow, read-model contracts, causal boundaries,
source provenance, claim classification (VERIFIED_FACT vs SOURCE_REPORTED vs MODEL_INTERPRETATION),
HTTP endpoints, snapshot extraction, and read-only safety invariants.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from desktop.application import DesktopApplication, DesktopSnapshot
from desktop.read_models import (
    ResearchEvidenceItem,
    ResearchPanelState,
    build_research_panel,
)
from desktop.snapshot_bridge import RuntimeSnapshotBridge


# ============================================================================
# 1. Read Model & Contract Tests
# ============================================================================


def test_research_panel_valid_evidence_attribution_and_provenance() -> None:
    now = datetime(2026, 10, 23, 10, 0, tzinfo=timezone.utc)
    evidence = [
        {
            "evidence_id": "doc_01",
            "title": "ITC Board approves strategic restructuring",
            "source": "exchange-announcements",
            "available_at": (now - timedelta(hours=2)).isoformat(),
            "published_at": (now - timedelta(hours=2, minutes=15)).isoformat(),
            "context": "Official corporate disclosure filed with NSE/BSE regarding corporate restructuring.",
            "url": "https://www.nseindia.com/filing/itc-01",
            "symbols": ["ITC"],
            "metadata": {"is_confirmed": True},
        },
        {
            "evidence_id": "doc_02",
            "title": "FMCG Sector Q2 Outlook highlights margin stability",
            "source": "livemint-markets",
            "available_at": (now - timedelta(hours=1)).isoformat(),
            "published_at": (now - timedelta(hours=1, minutes=5)).isoformat(),
            "context": "Market analysts anticipate steady volume growth in cigarette and agribusiness divisions.",
            "url": "https://moneycontrol.com/news/itc-margin",
            "symbols": ["ITC", "HUL"],
            "sentiment_label": "POSITIVE",
            "sentiment_score": 0.82,
        },
    ]

    state = build_research_panel(
        evidence,
        decision_timestamp=now,
        selected_symbol="ITC",
    )

    assert state.status == "AVAILABLE"
    assert len(state.items) == 2
    assert state.authority == "OBSERVATION_ONLY"
    assert state.live_broker_locked is True

    # Item 1: Verified Fact from official exchange filing
    item1 = state.items[0]
    assert item1.evidence_id == "doc_01"
    assert item1.claim_type == "VERIFIED_FACT"
    assert item1.source == "exchange-announcements"
    assert item1.provenance_hash is not None and len(item1.provenance_hash) == 64
    assert item1.url == "https://www.nseindia.com/filing/itc-01"
    assert item1.causality_note == "Temporal correlation only; no direct price causality demonstrated."

    # Item 2: Source Reported Claim from financial portal
    item2 = state.items[1]
    assert item2.evidence_id == "doc_02"
    assert item2.claim_type == "SOURCE_REPORTED"
    assert item2.sentiment_label == "POSITIVE"
    assert item2.sentiment_score == 0.82
    assert item2.causality_note == "Temporal correlation only; no direct price causality demonstrated."


def test_research_panel_claim_type_distinction() -> None:
    now = datetime(2026, 10, 23, 10, 0, tzinfo=timezone.utc)
    evidence = [
        {"title": "RBI Monetary Policy Statement", "source": "rbi-press-releases", "available_at": now.isoformat()},
        {"title": "Tech stocks rally on global cues", "source": "reuters-markets", "available_at": now.isoformat()},
        {"title": "Logistic sentiment prediction", "source": "ml-prediction-engine", "available_at": now.isoformat()},
    ]

    state = build_research_panel(evidence, decision_timestamp=now)
    assert len(state.items) == 3
    assert state.items[0].claim_type == "VERIFIED_FACT"
    assert state.items[1].claim_type == "SOURCE_REPORTED"
    assert state.items[2].claim_type == "MODEL_INTERPRETATION"


def test_research_panel_causal_anti_leakage_boundary() -> None:
    decision = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)
    past = decision - timedelta(minutes=10)
    future = decision + timedelta(minutes=5)

    evidence = [
        {"evidence_id": "past_doc", "title": "Past News", "source": "news", "available_at": past.isoformat()},
        {"evidence_id": "future_doc", "title": "Future News", "source": "news", "available_at": future.isoformat()},
    ]

    state = build_research_panel(evidence, decision_timestamp=decision)
    assert state.status == "AVAILABLE"
    assert len(state.items) == 1
    assert state.items[0].evidence_id == "past_doc"
    assert state.rejected_count == 1
    assert state.total_evaluated == 2


def test_research_panel_future_evidence_rejected_state() -> None:
    decision = datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc)
    future = decision + timedelta(minutes=5)

    evidence = [
        {"evidence_id": "future_doc1", "title": "Future 1", "source": "news", "available_at": future.isoformat()},
        {"evidence_id": "future_doc2", "title": "Future 2", "source": "news", "available_at": (future + timedelta(minutes=1)).isoformat()},
    ]

    state = build_research_panel(evidence, decision_timestamp=decision)
    assert state.status == "FUTURE_EVIDENCE_REJECTED"
    assert len(state.items) == 0
    assert state.rejected_count == 2
    assert "after the causal decision cutoff" in (state.empty_reason or "")


def test_research_panel_genuine_no_evidence_with_explanation() -> None:
    state = build_research_panel(
        [],
        selected_symbol="TCS",
        empty_reason="No verified research documents found for symbol 'TCS'.",
    )
    assert state.status == "NO_EVIDENCE"
    assert len(state.items) == 0
    assert state.empty_reason == "No verified research documents found for symbol 'TCS'."


def test_research_panel_symbol_and_source_filtering() -> None:
    now = datetime(2026, 10, 23, 10, 0, tzinfo=timezone.utc)
    evidence = [
        {"title": "ITC Notice", "source": "exchange-announcements", "symbols": ["ITC"], "available_at": now.isoformat()},
        {"title": "RELIANCE Notice", "source": "exchange-announcements", "symbols": ["RELIANCE"], "available_at": now.isoformat()},
        {"title": "ITC News", "source": "google-news-itc", "symbols": ["ITC"], "available_at": now.isoformat()},
    ]

    # Filter by symbol
    itc_state = build_research_panel(evidence, selected_symbol="ITC", decision_timestamp=now)
    assert len(itc_state.items) == 2
    assert all("ITC" in it.symbols for it in itc_state.items)

    # Filter by symbol + source
    itc_exchange = build_research_panel(
        evidence,
        selected_symbol="ITC",
        source_filter="exchange",
        decision_timestamp=now,
    )
    assert len(itc_exchange.items) == 1
    assert itc_exchange.items[0].source == "exchange-announcements"


# ============================================================================
# 2. Snapshot Extraction & Application Hydration Tests
# ============================================================================


def test_snapshot_bridge_extract_research_payload() -> None:
    data = {
        "market": {"symbol": "ITC", "decision_time": "2026-10-23T12:00:00+00:00"},
        "v1_signal": {
            "evidence_view": {
                "research": [
                    {
                        "source": "exchange-announcements",
                        "title": "ITC Corporate Action",
                        "timestamp": "2026-10-23T11:00:00+00:00",
                        "available_at": "2026-10-23T11:00:00+00:00",
                        "symbols": ["ITC"],
                    }
                ]
            }
        },
    }

    extracted = RuntimeSnapshotBridge.extract_research_payload(data)
    assert len(extracted) == 1
    assert extracted[0]["title"] == "ITC Corporate Action"

    # Explanation payload includes research
    explanation = RuntimeSnapshotBridge.extract_explanation_payload(data)
    assert explanation is not None
    assert explanation.get("research") is not None


def test_desktop_application_hydrates_research_from_runtime_store() -> None:
    app = DesktopApplication()
    snapshot = app.snapshot(symbol="ITC")

    assert "research" in snapshot.views
    research_view = snapshot.views["research"]
    assert research_view["authority"] == "OBSERVATION_ONLY"
    assert research_view["live_broker_locked"] is True
    # The runtime store has real ITC documents, so it should be AVAILABLE
    assert research_view["status"] in ("AVAILABLE", "NO_EVIDENCE")
    if research_view["status"] == "AVAILABLE":
        assert len(research_view["items"]) > 0
        first_item = research_view["items"][0]
        assert "provenance_hash" in first_item
        assert "claim_type" in first_item
        assert "causality_note" in first_item


# ============================================================================
# 3. HTTP Server API Endpoints Tests
# ============================================================================


@pytest.fixture(scope="module")
def desktop_server_url() -> Any:
    from desktop.server import create_desktop_server
    import threading

    app = DesktopApplication(include_unified=True)
    server = create_desktop_server(
        host="127.0.0.1",
        port=0,
        desktop_app=app,
        index_html_path=Path(__file__).resolve().parents[2] / "desktop" / "index.html",
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()
    server.server_close()


def test_http_get_research_endpoint(desktop_server_url: str) -> None:
    url = f"{desktop_server_url}/api/research?symbol=ITC&limit=10"
    with urlopen(url) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))

        assert data["authority"] == "OBSERVATION_ONLY"
        assert data["live_broker_locked"] is True
        assert data["status"] in ("AVAILABLE", "NO_EVIDENCE")
        assert "causal_boundary" in data
        assert isinstance(data["items"], list)
        if data["items"]:
            item = data["items"][0]
            assert "evidence_id" in item
            assert "title" in item
            assert "source" in item
            assert "provenance_hash" in item
            assert "claim_type" in item
            assert "causality_note" in item


def test_http_get_research_source_and_symbol_filter(desktop_server_url: str) -> None:
    url = f"{desktop_server_url}/api/research?symbol=ITC&source=exchange&limit=5"
    with urlopen(url) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        for item in data["items"]:
            assert "exchange" in item["source"].lower()


def test_http_post_research_refresh_endpoint(desktop_server_url: str) -> None:
    req = Request(
        f"{desktop_server_url}/api/research/refresh",
        data=json.dumps({"symbol": "ITC"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req) as resp:
        assert resp.status == 200
        data = json.loads(resp.read().decode("utf-8"))
        assert data["authority"] == "OBSERVATION_ONLY"
        assert data["live_broker_locked"] is True
        assert "refreshed_count" in data


# ============================================================================
# 4. HTML Template Safety & UI Component Validation
# ============================================================================


def test_index_html_contains_research_workbench_components() -> None:
    html_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
    assert html_path.exists()
    content = html_path.read_text(encoding="utf-8")

    # Render function
    assert "function renderResearch(v)" in content

    # Navigation & view entry
    assert '["research","Research / News"]' in content

    # Controls & filtering
    assert "filterResearchSymbol" in content
    assert "filterResearchSource" in content
    assert "filterResearchClaim" in content
    assert "refreshResearchNow" in content
    assert "/api/research" in content

    # Safety & Causal banners
    assert "C01 Research Workbench & Causal Safety" in content
    assert "available_at &le; decision_timestamp" in content
    assert "Temporal correlation between press releases and price changes does" in content
    assert "LIVE BROKER: LOCKED" in content
