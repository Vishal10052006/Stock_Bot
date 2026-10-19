from datetime import datetime, timezone
import json

import pytest

from dashboard.server import (
    DashboardConfigurationError,
    _validate_loopback_host,
    execute_order,
    record_outcome,
    record_review,
    square_off_order,
)
from journal.manual_review import ManualOutcomeStatus, ManualReviewJournal, ManualReviewStore
from v1_signal.contracts import V1Signal, V1SignalContract


def _signal(*, valid_until=None) -> V1SignalContract:
    timestamp = datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc)
    return V1SignalContract(
        signal_id="V1-TEST-SERVER",
        timestamp=timestamp,
        symbol="TEST.NS",
        signal=V1Signal.BUY,
        entry=100.0,
        stop_loss=95.0,
        target=110.0,
        risk_reward=2.0,
        confidence=0.8,
        prediction_evidence={"probabilities": {"LONG_SUCCESS": 0.8, "SHORT_SUCCESS": 0.1, "NO_EDGE": 0.1}},
        valid_until=valid_until or datetime(2099, 1, 1, 0, 0, tzinfo=timezone.utc),
        technical_evidence=(),
        level_reasons={"entry": "strategy entry", "stop_loss": "risk invalidation", "target": "strategy target"},
        gates={"approved": True},
        provenance={"strategy_version": "test"},
    )


def _snapshot(path, signal, *, final_status=None, selected_symbol=None, market=None, gates=None):
    payload = {"v1_signal": signal.as_dict(), "session": {"symbol": signal.symbol}}
    if final_status is not None:
        payload["views"] = {
            "final_candidate": {
                "status": final_status,
                "selected": (
                    {"symbol": selected_symbol or signal.symbol}
                    if selected_symbol is not None
                    else None
                ),
            }
        }
    if market is not None:
        payload["market"] = market
    if gates is not None:
        payload["gates"] = gates
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_dashboard_server_accepts_only_loopback_hosts():
    _validate_loopback_host("127.0.0.1")
    _validate_loopback_host("::1")
    _validate_loopback_host("localhost")
    with pytest.raises(DashboardConfigurationError, match="loopback"):
        _validate_loopback_host("0.0.0.0")
    with pytest.raises(DashboardConfigurationError, match="loopback"):
        _validate_loopback_host("192.168.1.10")


def test_signal_snapshot_round_trip_revalidates_contract():
    original = _signal()
    restored = V1SignalContract.from_dict(original.as_dict())

    assert restored.signal_id == original.signal_id
    assert restored.symbol == original.symbol
    assert restored.signal is V1Signal.BUY
    assert restored.broker_execution is False
    assert restored.authority == "MANUAL_REAL_MONEY_REVIEW"


def test_dashboard_review_records_exact_snapshot(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    _snapshot(snapshot, _signal())
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    review = record_review(
        snapshot_path=snapshot,
        journal=journal,
        action="ACCEPT",
        reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
        review_note="Reviewed canonical evidence.",
    )

    assert review.signal_id == "V1-TEST-SERVER"
    assert review.action.value == "ACCEPT"
    assert journal.reviews()[0] == review


def test_dashboard_rejects_accepting_expired_signal(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    _snapshot(
        snapshot,
        _signal(valid_until=datetime(2026, 10, 3, 9, 30, tzinfo=timezone.utc)),
    )
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    with pytest.raises(ValueError, match="expired"):
        record_review(
            snapshot_path=snapshot,
            journal=journal,
            action="ACCEPT",
            reviewed_at=datetime(2026, 10, 3, 10, 0, tzinfo=timezone.utc),
            review_note="Too late.",
        )


def test_dashboard_outcome_is_operator_supplied_and_single_per_review(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    _snapshot(snapshot, _signal())
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))
    review = record_review(
        snapshot_path=snapshot,
        journal=journal,
        action="ACCEPT",
        reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
        review_note="Manual review.",
    )

    outcome = record_outcome(
        journal=journal,
        payload={
            "review_id": review.review_id,
            "observed_at": "2026-10-03T12:00:00+00:00",
            "status": "CLOSED",
            "execution_timestamp": "2026-10-03T09:06:00+00:00",
            "entry_price": 100.5,
            "exit_timestamp": "2026-10-03T11:00:00+00:00",
            "exit_price": 109.0,
            "quantity": 2,
            "fees": 2,
            "slippage_cost": 1,
            "net_pnl": 15,
            "note": "Entered and exited manually.",
        },
    )

    assert outcome.status is ManualOutcomeStatus.CLOSED
    assert journal.outcome_for_review(review.review_id) == outcome

    with pytest.raises(ValueError, match="already exists"):
        record_outcome(
            journal=journal,
            payload={
                "review_id": review.review_id,
                "observed_at": "2026-10-03T12:01:00+00:00",
                "status": "NOT_EXECUTED",
            },
        )


def test_dashboard_review_rejects_non_final_candidate(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(snapshot, signal, final_status="VALID_SETUP", selected_symbol="OTHER")
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    with pytest.raises(ValueError, match="only the current final V1 candidate"):
        record_review(
            snapshot_path=snapshot,
            journal=journal,
            action="REJECT",
            reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
            review_note="Wrong row.",
            symbol=signal.symbol,
        )


def test_dashboard_review_rejects_accepting_wait(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = V1SignalContract(
        signal_id="V1-WAIT",
        timestamp=datetime(2026, 10, 3, 9, 0, tzinfo=timezone.utc),
        symbol="TEST.NS",
        signal=V1Signal.WAIT,
        entry=None,
        stop_loss=None,
        target=None,
        risk_reward=None,
        confidence=None,
        prediction_evidence={},
        valid_until=datetime(2099, 1, 1, tzinfo=timezone.utc),
    )
    _snapshot(snapshot, signal)
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    with pytest.raises(ValueError, match="WAIT signals cannot be accepted"):
        record_review(
            snapshot_path=snapshot,
            journal=journal,
            action="ACCEPT",
            reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
            review_note="Cannot accept WAIT.",
        )


def test_dashboard_signal_exposes_grouped_evidence_view(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(snapshot, signal)
    restored = V1SignalContract.from_dict(json.loads(snapshot.read_text())["v1_signal"])
    evidence = restored.as_dict()["evidence_view"]
    assert set(evidence) == {"research", "technical", "fundamental", "market_sector"}


def test_dashboard_rejects_accepting_non_live_market_data(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(
        snapshot,
        signal,
        market={"freshness_state": "MARKET_CLOSED", "freshness_reason": "NSE session closed"},
    )
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    with pytest.raises(ValueError, match="cannot accept setup with non-live market data"):
        record_review(
            snapshot_path=snapshot,
            journal=journal,
            action="ACCEPT",
            reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
            review_note="Should be blocked",
        )


def test_dashboard_rejects_accepting_failed_freshness_gate(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(
        snapshot,
        signal,
        gates={
            "approved": False,
            "states": {"data_fresh": False},
            "failure_reasons": {"data_fresh": "Candle age 1200s exceeds max age 300s"},
        },
    )
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    with pytest.raises(ValueError, match="cannot accept setup with failed market data freshness"):
        record_review(
            snapshot_path=snapshot,
            journal=journal,
            action="ACCEPT",
            reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
            review_note="Should be blocked",
        )


def test_dashboard_allows_rejecting_when_market_data_is_closed_or_stale(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(
        snapshot,
        signal,
        market={"freshness_state": "MARKET_CLOSED", "freshness_reason": "NSE session closed"},
        gates={"approved": False, "states": {"data_fresh": False}},
    )
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    review = record_review(
        snapshot_path=snapshot,
        journal=journal,
        action="REJECT",
        reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
        review_note="Rejecting because market is closed.",
    )

    assert review.signal_id == "V1-TEST-SERVER"
    assert review.action.value == "REJECT"
    assert journal.reviews()[0] == review


def test_execute_order_simulated(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(snapshot, signal)

    payload = {
        "symbol": "TEST.NS",
        "side": "BUY",
        "quantity": 2,
        "price": 100.0,
        "stop_loss": 95.0,
        "target": 110.0,
        "mode": "SIMULATED",
    }
    server_now = datetime(2026, 10, 3, 9, 15, tzinfo=timezone.utc)
    res = execute_order(snapshot_path=snapshot, payload=payload, server_now=server_now)

    assert res["status"] == "FILLED"
    assert res["symbol"] == "TEST.NS"
    assert res["side"] == "BUY"
    assert res["quantity"] == 2
    assert res["requested_price"] == 100.0
    assert res["filled_price"] == 100.05  # 5 bps slippage
    assert res["mode"] == "SIMULATED"
    assert res["order_id"].startswith("SIM-TEST.NS-")

    orders_file = tmp_path / "orders.json"
    assert orders_file.exists()
    orders = json.loads(orders_file.read_text(encoding="utf-8"))
    assert len(orders) == 1
    assert orders[0]["order_id"] == res["order_id"]


def test_execute_order_live_fails_when_unconfigured_or_guarded(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(snapshot, signal)

    payload = {
        "symbol": "TEST.NS",
        "side": "BUY",
        "quantity": 1,
        "mode": "LIVE",
    }
    with pytest.raises(ValueError, match="Live broker execution"):
        execute_order(snapshot_path=snapshot, payload=payload)


def test_square_off_order_calculates_pnl_and_records_journal_outcome(tmp_path):
    snapshot = tmp_path / "snapshot.json"
    signal = _signal()
    _snapshot(snapshot, signal)
    journal = ManualReviewJournal(ManualReviewStore(tmp_path / "journal.jsonl"))

    review = record_review(
        snapshot_path=snapshot,
        journal=journal,
        action="ACCEPT",
        reviewed_at=datetime(2026, 10, 3, 9, 5, tzinfo=timezone.utc),
        review_note="Reviewed canonical evidence.",
    )

    payload = {
        "symbol": "TEST.NS",
        "side": "BUY",
        "quantity": 5,
        "entry_price": 100.0,
        "exit_price": 108.0,
        "reason": "TARGET_HIT",
        "review_id": review.review_id,
    }
    server_now = datetime(2026, 10, 3, 11, 30, tzinfo=timezone.utc)
    res = square_off_order(snapshot_path=snapshot, payload=payload, journal=journal, server_now=server_now)

    assert res["status"] == "SQUARED_OFF"
    assert res["symbol"] == "TEST.NS"
    assert res["gross_pnl"] == 40.0  # (108 - 100) * 5
    assert res["net_pnl"] < 40.0  # minus fees
    assert res["journal_recorded"] is True

    outcome = journal.outcome_for_review(review.review_id)
    assert outcome is not None
    assert outcome.status is ManualOutcomeStatus.CLOSED
    assert outcome.exit_price == 108.0

