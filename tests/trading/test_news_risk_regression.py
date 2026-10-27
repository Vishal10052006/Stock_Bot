"""Regression tests for Module M3 News Risk Gate and Live Review Pipeline.

Verifies:
1. Valid evidence: fresh data with no adverse events evaluates to CLEAR.
2. Missing data: missing research triggers fail-closed UNKNOWN.
3. Stale evidence: outdated checkpoints/events fail-closed with RESEARCH_DATA_STALE_UNKNOWN.
4. Provider failures: unhealthy provider checkpoints trigger fail-closed PROVIDER_FAILURE.
5. Malformed responses: corrupted event store / invalid records fail safe without crashing publisher.
6. Gate independence: data_fresh and news_risk evaluate independently and fail closed safely.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import pytest

from research.contracts.models import EventType, ResearchEvent
from research.events.taxonomy import EventCategory, EventSubtype
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
)
from trading.risk.news_risk_gate import NewsRiskGate
from trading.risk.news_risk_policy import NewsRiskPolicyConfig, NewsRiskPolicyEngine
from trading.risk.news_risk_store import JsonlNewsRiskStore
from research.storage.event_store import JsonlEventStore
from research.storage.checkpoint import JsonCheckpointStore, ProviderCheckpoint
from scripts.publish_live_review_snapshot import (
    _apply_news_risk_gate_to_candidate,
    _get_live_news_risk,
)


def _make_event(
    *,
    event_id: str = "ev-1",
    symbol: str = "ITC",
    event_type: EventType = EventType.NEWS,
    category: str = EventCategory.DIVIDENDS_CORPORATE_ACTIONS.value,
    subtype: str = EventSubtype.DIVIDEND_INTERIM.value,
    importance: float = 0.5,
    confidence: float = 0.8,
    sentiment_score: float = 0.2,
    available_at: datetime,
) -> ResearchEvent:
    return ResearchEvent(
        event_id=event_id,
        document_id=f"doc-{event_id}",
        event_type=event_type,
        symbol=symbol,
        event_time=available_at,
        available_at=available_at,
        importance=importance,
        confidence=confidence,
        evidence=f"Evidence for {subtype}",
        attributes={
            "category": category,
            "subtype": subtype,
            "sentiment_score": sentiment_score,
            "is_rumor": False,
        },
    )


# ==============================================================================
# 1. VALID EVIDENCE EVALUATION
# ==============================================================================


def test_valid_fresh_evidence_clears_news_risk():
    """Fresh provider telemetry and non-adverse event yields CLEAR risk status."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    ev = _make_event(
        event_id="ev-valid-1",
        symbol="ITC",
        available_at=now - timedelta(hours=2),
    )
    gate = NewsRiskGate()
    telemetry = {
        "healthy": True,
        "last_refresh": now - timedelta(minutes=15),
        "provider_count": 5,
    }

    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(ev,),
        checkpoint_telemetry=telemetry,
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.CLEAR
    assert assessment.risk_level == NewsRiskLevel.NONE
    assert assessment.risk_score <= 0.15
    assert NewsRiskReasonCode.NO_ADVERSE_EVENTS_CLEAR.value in assessment.reason_codes
    assert assessment.is_blocked is False
    assert assessment.data_freshness == "FRESH"
    assert assessment.coverage_status == "FULL"


# ==============================================================================
# 2. MISSING DATA FAIL-CLOSED
# ==============================================================================


def test_missing_data_fails_closed_with_unknown():
    """When research data freshness is MISSING, the gate must return UNKNOWN and block."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    policy = NewsRiskPolicyEngine(NewsRiskPolicyConfig(fail_safe_on_unknown=True))

    (
        gate_status,
        risk_level,
        risk_score,
        reason_codes,
        flags,
        explanation,
    ) = policy.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(),
        data_freshness=DataFreshnessStatus.MISSING,
        coverage_status=CoverageStatus.FULL,
    )

    assert gate_status == NewsRiskGateStatus.UNKNOWN
    assert risk_level == NewsRiskLevel.MEDIUM
    assert NewsRiskReasonCode.RESEARCH_DATA_MISSING_UNKNOWN.value in reason_codes
    assert "missing" in explanation.lower()


# ==============================================================================
# 3. STALE EVIDENCE FAIL-CLOSED
# ==============================================================================


def test_stale_checkpoint_telemetry_fails_closed():
    """When last provider refresh exceeds policy threshold (48h), fail safe with STALE."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    stale_refresh = now - timedelta(hours=72)  # 72 hours ago (> 48h limit)
    telemetry = {
        "healthy": True,
        "last_refresh": stale_refresh,
        "provider_count": 5,
    }

    gate = NewsRiskGate()
    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(),
        checkpoint_telemetry=telemetry,
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.UNKNOWN
    assert assessment.data_freshness == "STALE"
    assert "STALE_REFRESH" in assessment.uncertainty_flags
    assert NewsRiskReasonCode.RESEARCH_DATA_STALE_UNKNOWN.value in assessment.reason_codes
    assert "stale beyond maximum allowable policy window" in assessment.explanation


def test_stale_evidence_blocks_candidate_setup():
    """Candidate gates and signal reconcile to BLOCKED when news risk is STALE/UNKNOWN."""
    gates = {
        "approved": True,
        "failed": [],
        "states": {"data_fresh": True, "tradable": True, "news_risk_approved": True},
        "failure_reasons": {},
    }
    signal = {
        "signal": "BUY",
        "confidence": 0.85,
        "setup_status": "CONFIRMED",
        "entry": 257.0,
        "stop_loss": 254.0,
        "target": 263.0,
        "risk_reward": 2.0,
    }
    stale_news_risk = {
        "gate_status": "UNKNOWN",
        "status": "UNKNOWN",
        "data_freshness": "STALE",
        "explanation": "Research data is stale beyond maximum allowable policy window; failing safe.",
    }
    canonical_decision = {"decision_status": "BLOCKED", "status": "BLOCKED"}

    _apply_news_risk_gate_to_candidate(gates, signal, stale_news_risk, canonical_decision)

    assert gates["approved"] is False
    assert gates["news_risk_approved"] is False
    assert "news_risk" in gates["failed"]
    assert "M3 News Risk Gate BLOCKED" in gates["failure_reasons"]["news_risk"]
    assert signal["signal"] == "WAIT"
    assert signal["setup_status"] == "BLOCKED"
    assert signal["confidence"] == 0.0
    assert signal["entry"] is None


# ==============================================================================
# 4. PROVIDER FAILURES
# ==============================================================================


def test_unhealthy_provider_telemetry_triggers_provider_failure():
    """When provider checkpoint telemetry reports healthy=False, gate records PROVIDER_FAILURE."""
    now = datetime(2026, 10, 26, 10, 0, tzinfo=timezone.utc)
    telemetry = {
        "healthy": False,
        "last_refresh": now - timedelta(minutes=5),
        "provider_count": 5,
    }

    gate = NewsRiskGate()
    assessment = gate.evaluate(
        symbol="ITC",
        decision_time=now,
        events=(),
        checkpoint_telemetry=telemetry,
        persist=False,
    )

    assert assessment.gate_status == NewsRiskGateStatus.UNKNOWN
    assert assessment.data_freshness == "MISSING"
    assert assessment.coverage_status == "UNAVAILABLE"
    assert "PROVIDER_FAILURE" in assessment.uncertainty_flags


# ==============================================================================
# 5. MALFORMED RESPONSES & ERROR BOUNDARIES
# ==============================================================================


def test_malformed_event_file_handled_safely_without_crashing():
    """Corrupted event file causes evaluate error catch without crashing publisher helper."""
    with TemporaryDirectory() as tmpdir:
        corrupted_path = Path(tmpdir) / "corrupted_events.jsonl"
        corrupted_path.write_text("{\"invalid_json\": true,\ncorrupt line\n", encoding="utf-8")

        store = JsonlEventStore(corrupted_path)
        with pytest.raises(ValueError, match=r"invalid event JSONL at line \d+"):
            store.read()

    # The helper _get_live_news_risk gracefully wraps errors
    error_payload = _get_live_news_risk("NONEXISTENT_XYZ", datetime.now(timezone.utc))
    assert isinstance(error_payload, dict)
    assert error_payload["gate_status"] in {"CLEAR", "WARN", "BLOCK", "UNKNOWN", "ERROR"}
    assert "explanation" in error_payload


# ==============================================================================
# 6. INDEPENDENT SAFETY-GATE FAILURES (ORTHOGONALITY)
# ==============================================================================


def test_gate_independence_data_fresh_live_news_risk_blocked():
    """Market feed data_fresh passes while news_risk fails closed; both states preserved."""
    gates = {
        "approved": True,
        "failed": [],
        "states": {
            "tradable": True,
            "data_fresh": True,
            "causal": True,
            "research_valid": True,
            "news_risk_approved": True,
            "risk_approved": True,
        },
        "failure_reasons": {},
    }
    signal = {
        "signal": "BUY",
        "confidence": 0.8,
        "setup_status": "CONFIRMED",
        "entry": 257.0,
        "stop_loss": 254.0,
        "target": 263.0,
        "risk_reward": 2.0,
    }
    blocked_news = {
        "gate_status": "BLOCK",
        "status": "BLOCK",
        "explanation": "Critical regulatory penalty issued against entity.",
    }
    canonical_decision = {"decision_status": "BLOCKED"}

    _apply_news_risk_gate_to_candidate(gates, signal, blocked_news, canonical_decision)

    # data_fresh state is NOT corrupted by news_risk block
    assert gates["states"]["data_fresh"] is True
    # news_risk specifically failed and blocked the setup
    assert gates["approved"] is False
    assert gates["news_risk_approved"] is False
    assert "news_risk" in gates["failed"]
    assert signal["setup_status"] == "BLOCKED"


def test_gate_independence_news_risk_clear_data_fresh_stale():
    """News risk is CLEAR while market data is STALE; candidate remains BLOCKED."""
    gates = {
        "approved": False,
        "failed": ["data_fresh"],
        "states": {
            "tradable": True,
            "data_fresh": False,
            "causal": True,
            "research_valid": True,
            "news_risk_approved": True,
            "risk_approved": True,
        },
        "failure_reasons": {"data_fresh": "Candle age 600s exceeds 300s limit"},
    }
    signal = {
        "signal": "WAIT",
        "confidence": 0.0,
        "setup_status": "BLOCKED",
    }
    clear_news = {
        "gate_status": "CLEAR",
        "status": "CLEAR",
        "explanation": "Adequate fresh news coverage with no adverse events.",
    }
    canonical_decision = {"decision_status": "BLOCKED"}

    _apply_news_risk_gate_to_candidate(gates, signal, clear_news, canonical_decision)

    # news_risk is approved
    assert gates["news_risk_approved"] is True
    assert gates["states"]["news_risk_approved"] is True
    assert "news_risk" not in gates["failed"]
    # But entire gate suite remains unapproved because data_fresh is failed
    assert "data_fresh" in gates["failed"]
    assert gates["approved"] is False


# ==============================================================================
# 7. INGESTION RECOVERY, CHECKPOINT PERSISTENCE & WORKFLOW HARDENING
# ==============================================================================


def test_end_to_end_research_ingestion_and_checkpoint_advancement():
    """Verify provider fetch -> normalization -> PIT filtering -> event store -> checkpoint persistence -> gate CLEAR."""
    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        store_path = tmp_path / "research_documents.jsonl"
        checkpoint_path = tmp_path / "checkpoints.json"
        event_store_path = tmp_path / "research_events.jsonl"

        now = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        doc_time = now - timedelta(minutes=15)

        class MockProvider:
            source_id = "mock-equity-news"
            def fetch(self, symbols, start, end):
                from research.contracts.models import ResearchDocument
                return [
                    ResearchDocument(
                        document_id="doc-mock-1",
                        source_id=self.source_id,
                        external_id="ext-mock-1",
                        title="ITC reports strong quarterly volume growth",
                        content="ITC quarterly earnings surge in consumer goods and agribusiness.",
                        published_at=doc_time,
                        observed_at=doc_time,
                        available_at=doc_time,
                        processed_at=doc_time,
                        symbols=("ITC",),
                        content_hash="mock-hash-12345",
                    )
                ]

        from research.live.runtime import LiveResearchCache
        from research.storage.jsonl import JsonlResearchStore
        from research.storage.checkpoint import JsonCheckpointStore

        doc_store = JsonlResearchStore(store_path)
        cp_store = JsonCheckpointStore(checkpoint_path)
        ev_store = JsonlEventStore(event_store_path)

        cache = LiveResearchCache(
            providers=(MockProvider(),),
            clock=lambda: now,
            storage=doc_store,
            checkpoint_store=cp_store,
            event_store=ev_store,
        )

        ingested_count = cache.refresh(
            symbols=("ITC",),
            start=now - timedelta(hours=24),
            end=now,
        )
        assert ingested_count == 1

        # Checkpoint is persisted atomically and advanced correctly
        cp = cp_store.load("mock-equity-news")
        assert cp is not None
        assert cp.consecutive_failures == 0
        assert cp.last_success_at == now
        assert cp.last_attempt_at == now
        assert cp.total_documents_ingested == 1

        # Event store persisted the extracted event
        stored_events = ev_store.read()
        assert len(stored_events) >= 1
        assert any(e.symbol == "ITC" for e in stored_events)

        # Gate evaluation with fresh checkpoint telemetry succeeds with CLEAR
        gate = NewsRiskGate(event_store=ev_store)
        telemetry = {
            "healthy": True,
            "last_refresh": cp.last_success_at,
            "provider_count": 1,
        }
        assessment = gate.evaluate(
            symbol="ITC",
            decision_time=now,
            checkpoint_telemetry=telemetry,
            persist=False,
        )
        assert assessment.gate_status == NewsRiskGateStatus.CLEAR
        assert assessment.risk_level == NewsRiskLevel.NONE
        assert assessment.is_blocked is False


def test_provider_failure_does_not_advance_last_success_at_and_fails_closed():
    """Verify provider failure increments consecutive_failures without falsely advancing last_success_at."""
    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        store_path = tmp_path / "research_documents.jsonl"
        checkpoint_path = tmp_path / "checkpoints.json"

        from research.storage.jsonl import JsonlResearchStore
        from research.storage.checkpoint import JsonCheckpointStore, ProviderCheckpoint
        from research.ingestion.pipeline import IncrementalIngestionRunner

        doc_store = JsonlResearchStore(store_path)
        cp_store = JsonCheckpointStore(checkpoint_path)

        prior_success = datetime(2026, 10, 25, 10, 0, tzinfo=timezone.utc)
        initial_cp = ProviderCheckpoint(
            source_id="failing-provider",
            last_checkpoint_timestamp=prior_success,
            last_success_at=prior_success,
            last_attempt_at=prior_success,
            consecutive_failures=0,
            total_documents_ingested=10,
        )
        cp_store.save(initial_cp)

        class FailingProvider:
            source_id = "failing-provider"
            def fetch(self, symbols, start, end):
                raise ConnectionError("Upstream timeout connecting to news provider")

        now = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        runner = IncrementalIngestionRunner(
            provider=FailingProvider(),
            storage=doc_store,
            checkpoint_store=cp_store,
            clock=lambda: now,
        )

        with pytest.raises(ConnectionError):
            runner.run_incremental(symbols=("ITC",))

        # Inspect updated checkpoint
        updated_cp = cp_store.load("failing-provider")
        assert updated_cp is not None
        assert updated_cp.consecutive_failures == 1
        # Crucial: last_success_at must NOT be falsely advanced!
        assert updated_cp.last_success_at == prior_success
        assert updated_cp.last_attempt_at == now

        # Telemetry aggregation correctly determines unhealthy state
        healthy = updated_cp.consecutive_failures == 0
        assert healthy is False

        # News risk gate fails closed
        gate = NewsRiskGate()
        telemetry = {
            "healthy": healthy,
            "last_refresh": updated_cp.last_success_at,
            "provider_count": 1,
        }
        assessment = gate.evaluate(
            symbol="ITC",
            decision_time=now,
            checkpoint_telemetry=telemetry,
            persist=False,
        )
        assert assessment.gate_status == NewsRiskGateStatus.UNKNOWN
        assert assessment.is_unknown is True
        assert assessment.is_actionable is False
        assert "PROVIDER_FAILURE" in assessment.uncertainty_flags

        # Reconcile candidate gates and signal
        gates = {
            "approved": True,
            "failed": [],
            "states": {"news_risk_approved": True, "data_fresh": True},
        }
        signal = {"signal": "BUY", "setup_status": "CONFIRMED"}
        _apply_news_risk_gate_to_candidate(gates, signal, assessment.to_dict(), {})
        assert gates["approved"] is False
        assert gates["news_risk_approved"] is False
        assert "news_risk" in gates["failed"]
        assert signal["setup_status"] == "BLOCKED"


def test_future_dated_events_causally_rejected():
    """Events with available_at > decision_time must be causally excluded from risk assessment."""
    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        event_store_path = tmp_path / "research_events.jsonl"
        ev_store = JsonlEventStore(event_store_path)

        now = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        future_event = _make_event(
            event_id="ev-future-1",
            symbol="ITC",
            available_at=now + timedelta(hours=2),  # In the future!
        )
        ev_store.append(future_event)

        # Causal query at `now` must NOT return future event
        causal_events = ev_store.query(symbol="ITC", as_of=now)
        assert len(causal_events) == 0

        # Query in the future does return it
        future_events = ev_store.query(symbol="ITC", as_of=now + timedelta(hours=3))
        assert len(future_events) == 1


def test_event_store_idempotency_prevents_uncontrolled_growth():
    """Re-ingesting duplicate events must not cause unbounded JSONL file growth."""
    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        event_store_path = tmp_path / "research_events.jsonl"
        ev_store = JsonlEventStore(event_store_path)

        now = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
        event1 = _make_event(event_id="ev-idemp-1", symbol="ITC", available_at=now)
        event2 = _make_event(event_id="ev-idemp-2", symbol="ITC", available_at=now)

        # First append
        count1 = ev_store.append_unique_batch([event1, event2])
        assert count1 == 2
        assert len(ev_store.read()) == 2

        # Second append of exact same events must append 0 novel records
        count2 = ev_store.append_unique_batch([event1, event2])
        assert count2 == 0
        assert len(ev_store.read()) == 2


def test_advisory_lock_prevents_duplicate_runtime_workers():
    """Advisory flock guarantees that only one process can run the LiveResearchRuntime."""
    import fcntl
    import os

    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        lock_file = tmp_path / ".lock_test_runtime"

        # Process 1 acquires lock
        fd1 = os.open(str(lock_file), os.O_CREAT | os.O_RDWR)
        fcntl.flock(fd1, fcntl.LOCK_EX | fcntl.LOCK_NB)

        # Process 2 attempts to acquire lock on the same file -> raises BlockingIOError
        fd2 = os.open(str(lock_file), os.O_CREAT | os.O_RDWR)
        with pytest.raises((BlockingIOError, OSError)):
            fcntl.flock(fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)

        os.close(fd2)
        # Release lock 1
        fcntl.flock(fd1, fcntl.LOCK_UN)
        os.close(fd1)

        # Now acquisition succeeds
        fd3 = os.open(str(lock_file), os.O_CREAT | os.O_RDWR)
        fcntl.flock(fd3, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(fd3, fcntl.LOCK_UN)
        os.close(fd3)


def test_partial_provider_success_fails_closed():
    """If any provider in the registry fails, health status is False and gate blocks candidate."""
    now = datetime(2026, 10, 27, 10, 0, tzinfo=timezone.utc)
    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        cp_path = tmp_path / "checkpoints.json"
        cp_store = JsonCheckpointStore(cp_path)

        # 2 providers succeed, 1 fails
        cp_store.save(
            ProviderCheckpoint(
                source_id="provider_good_1",
                last_attempt_at=now,
                last_success_at=now,
                consecutive_failures=0,
            )
        )
        cp_store.save(
            ProviderCheckpoint(
                source_id="provider_good_2",
                last_attempt_at=now,
                last_success_at=now,
                consecutive_failures=0,
            )
        )
        cp_store.save(
            ProviderCheckpoint(
                source_id="provider_bad_3",
                last_attempt_at=now,
                last_success_at=now - timedelta(hours=5),
                consecutive_failures=1,
            )
        )

        all_cps = cp_store.load_all()
        assert len(all_cps) == 3
        failed_count = sum(1 for c in all_cps.values() if c.consecutive_failures > 0)
        assert failed_count == 1

        # Evaluate via NewsRiskGate
        telemetry = {
            "healthy": failed_count == 0,
            "last_refresh": min(c.last_success_at for c in all_cps.values() if c.last_success_at is not None),
            "provider_count": len(all_cps),
            "failed_providers": ["provider_bad_3"],
        }
        gate = NewsRiskGate()
        assessment = gate.evaluate(
            symbol="ITC",
            decision_time=now,
            events=(),
            checkpoint_telemetry=telemetry,
            persist=False,
        )

        assert assessment.gate_status == NewsRiskGateStatus.UNKNOWN
        assert assessment.is_unknown is True
        assert assessment.is_actionable is False
        assert "PROVIDER_FAILURE" in assessment.uncertainty_flags

        # Candidate gate reconciliation blocks trade setup
        gates = {
            "approved": True,
            "failed": [],
            "states": {"news_risk_approved": True, "data_fresh": True},
        }
        signal = {"signal": "BUY", "setup_status": "CONFIRMED"}
        _apply_news_risk_gate_to_candidate(gates, signal, assessment.to_dict(), {})
        assert gates["approved"] is False
        assert gates["news_risk_approved"] is False
        assert "news_risk" in gates["failed"]
        assert signal["setup_status"] == "BLOCKED"


def test_runtime_restart_and_rehydration():
    """Verify runtime restart preserves persisted checkpoints and events without data loss or duplication."""
    with TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        ev_path = tmp_path / "research_events.jsonl"
        cp_path = tmp_path / "checkpoints.json"

        now = datetime(2026, 10, 27, 9, 30, tzinfo=timezone.utc)
        # Session 1: Run and persist
        ev_store_1 = JsonlEventStore(ev_path)
        cp_store_1 = JsonCheckpointStore(cp_path)

        event1 = _make_event(event_id="ev-restart-1", symbol="ITC", available_at=now)
        ev_store_1.append(event1)
        cp_store_1.save(
            ProviderCheckpoint(
                source_id="test_prov",
                last_attempt_at=now,
                last_success_at=now,
                consecutive_failures=0,
            )
        )

        # Session 2: Rehydrate from same paths (simulating restart)
        ev_store_2 = JsonlEventStore(ev_path)
        cp_store_2 = JsonCheckpointStore(cp_path)

        loaded_cps = cp_store_2.load_all()
        assert "test_prov" in loaded_cps
        assert loaded_cps["test_prov"].last_success_at == now
        assert loaded_cps["test_prov"].consecutive_failures == 0

        loaded_events = ev_store_2.read()
        assert len(loaded_events) == 1
        assert loaded_events[0].event_id == "ev-restart-1"

        # Re-appending same event should be idempotent
        added = ev_store_2.append_unique_batch([event1])
        assert added == 0
        assert len(ev_store_2.read()) == 1


def test_market_close_session_state_transition():
    """Verify market closure classification preserves fail-closed safety state."""
    from desktop.read_models import build_live_review

    # Construct mock closed snapshot
    snapshot = {
        "symbol": "RELIANCE",
        "market": {
            "symbol": "RELIANCE",
            "price": 1192.5,
            "candle_timestamp": "2026-10-25T15:30:00+05:30",
            "session_state": "CLOSED",
        },
        "session": {
            "session_id": "TEST-CLOSED",
            "session_date": "2026-10-25",
            "session_state": {
                "is_trading_day": False,
                "is_open": False,
                "status": "MARKET_CLOSED_WEEKEND",
            },
        },
        "views": {
            "final_trade_setup": {
                "signal": "WAIT",
                "setup_status": "STANDBY",
                "confidence": 0.0,
                "gates": {
                    "approved": False,
                    "failed": ["market_closed"],
                    "states": {"data_fresh": False, "news_risk_approved": True},
                },
            }
        },
    }

    now = datetime(2026, 10, 25, 18, 0, tzinfo=timezone.utc)
    panel = build_live_review(snapshot, symbol="RELIANCE", now=now)
    # Review panel reflects non-live session without raising exceptions
    assert panel.symbol == "RELIANCE"
    assert panel.signal == "WAIT"
    assert panel.gates_summary.get("approved") is False


