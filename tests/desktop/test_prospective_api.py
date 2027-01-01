"""Tests for Prospective Decision and Metrics API endpoints in Desktop Server."""

import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen
import pytest

from desktop.server import create_desktop_server
from trading.monitoring.prospective_journal import ProspectiveDecisionJournal, ProspectiveDecisionRecord


def test_prospective_api_endpoints(tmp_path: Path) -> None:
    journal_dir = tmp_path / "journal"
    journal_dir.mkdir(parents=True, exist_ok=True)
    ProspectiveDecisionJournal.reset_instance_for_testing()
    journal = ProspectiveDecisionJournal.get_instance(root_dir=journal_dir)

    record = ProspectiveDecisionRecord(
        decision_id="DEC-TCS-20261118-TEST0001",
        symbol="TCS",
        exchange="NSE",
        session_date="2026-11-18",
        decision_timestamp="2026-11-18T10:00:00+00:00",
        market_data_timestamp="2026-11-18T10:00:00+00:00",
        direction="LONG",
        entry_price=2400.0,
        stop_loss=2380.0,
        target_price=2430.0,
        setup_family="MOMENTUM_BREAKOUT",
        market_regime="TRENDING_INTRADAY",
        model_version="v1.0-p0-canonical",
        feature_schema_version="v2.1-causal-m4",
        model_probabilities={"p_up": 0.65, "p_down": 0.20, "p_flat": 0.15},
        first_passage_probabilities={"p_target_first": 0.60, "p_stop_first": 0.30, "p_neither": 0.10},
        expected_gross_return_bps=34.0,
        expected_transaction_costs_bps=14.0,
        expected_net_return_bps=20.0,
        obstacle_clearance_r=2.1,
        structural_validation_status="PASSED",
        risk_validation_status="APPROVED",
        final_decision_status="ACTIONABLE",
        rejection_reason=None,
        live_broker_locked=True,
    )
    journal.append(record)

    server = create_desktop_server(host="127.0.0.1", port=0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        # 1. Test /api/prospective/decisions
        req = Request(f"http://127.0.0.1:{port}/api/prospective/decisions", method="GET")
        with urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["count"] == 1
            assert data["decisions"][0]["decision_id"] == "DEC-TCS-20261118-TEST0001"
            assert data["decisions"][0]["live_broker_locked"] is True

        # 2. Test /api/prospective/metrics
        req2 = Request(f"http://127.0.0.1:{port}/api/prospective/metrics", method="GET")
        with urlopen(req2, timeout=5) as resp:
            metrics = json.loads(resp.read().decode("utf-8"))
            assert metrics["total_candidates_evaluated"] == 1
            assert metrics["actionable_count"] == 1
            assert metrics["live_broker_locked"] is True
            assert "FORWARD OBSERVED" in metrics["milestone_a_status"]

        # 3. Test /api/prospective/evidence
        req3 = Request(f"http://127.0.0.1:{port}/api/prospective/evidence?date=2026-11-18", method="GET")
        with urlopen(req3, timeout=5) as resp:
            evidence = json.loads(resp.read().decode("utf-8"))
            assert evidence["session_date"] == "2026-11-18"
            assert "statistics" in evidence
            assert "selection_bias" in evidence
            assert "governance" in evidence
            assert "cost_scenarios" in evidence
            assert "journal_integrity" in evidence
            assert evidence["live_broker_locked"] is True
            assert "BASE" in evidence["cost_scenarios"]
            assert evidence["cost_scenarios"]["BASE"]["total_round_trip_bps"] == 14.2
            assert evidence["governance"]["tier1_status"] == "INITIAL_OBSERVATION_IN_PROGRESS"
    finally:
        server.shutdown()
        server.server_close()
        ProspectiveDecisionJournal.reset_instance_for_testing()
