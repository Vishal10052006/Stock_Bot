"""Comprehensive Test Suite for STOCK_BOT Phase 08.3.

Research-Evidence Lineage & Paper-Decision Journaling:
- Point-in-time causal availability enforcement (zero lookahead).
- Symbol, timeframe, and version mismatch rejection.
- Cryptographic SHA-256 fingerprint reproducibility and tamper detection.
- Full 7-stage pipeline journaling:
  Evidence -> Analysis/Market -> Prediction -> Strategy -> Risk -> Paper Execution -> Outcome.
- Idempotent deduplication and conflict detection.
- No-trade and risk-rejection journaling without manufactured fills.
- Task scheduler and structured monitoring integration.
- Negative tests proving invalid lineage cannot be accepted silently.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import pytest
import pandas as pd

from journal.manual_review import ManualOutcomeRecord, ManualOutcomeStatus
from paper.runtime import PaperOrder, PaperOrderStatus
from research.contracts.models import ResearchDocument
from research.lineage.contracts import (
    CausalAvailabilityError,
    DecisionEvidenceLineage,
    EvidenceStatus,
    LineageError,
    LineageFingerprintMismatchError,
    LineageIdentityMismatchError,
    ResearchEvidenceRecord,
)
from research.lineage.enforcer import CausalLineageEnforcer
from research.lineage.store import LineageStore
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
    compute_decision_id,
)
from trading.decision.journal import (
    PaperDecisionJournal,
    PaperDecisionJournalEntry,
    PaperDecisionLifecycleStatus,
    PaperOutcomeStatus,
)
from trading.decision.pipeline import DecisionPipeline
from trading.strategy.models import StrategyDirection
from jarvis.tasks.models import TaskPriority, TaskRecord, TaskState, TaskType
from jarvis.tasks.registry import TaskRegistry
from jarvis.security.audit_trail import StructuredAuditTrail, AuditEventType


@pytest.fixture
def tmp_lineage_store(tmp_path: Path) -> LineageStore:
    return LineageStore(tmp_path / "lineage.jsonl")


@pytest.fixture
def tmp_decision_journal(tmp_path: Path) -> PaperDecisionJournal:
    return PaperDecisionJournal(tmp_path / "journal.jsonl")


@pytest.fixture
def enforcer() -> CausalLineageEnforcer:
    return CausalLineageEnforcer(default_max_age_seconds=86400.0, fail_closed=True)


def _make_evidence(
    evidence_id: str = "ev-001",
    symbol: str = "RELIANCE",
    published_at: datetime | None = None,
    observed_at: datetime | None = None,
    available_at: datetime | None = None,
    dataset_version: str = "v1.0",
) -> ResearchEvidenceRecord:
    if available_at is not None:
        avail = available_at
        obs = observed_at or (avail - timedelta(minutes=2))
        pub = published_at or (obs - timedelta(minutes=5))
    else:
        now = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)
        avail = now - timedelta(minutes=20)
        obs = observed_at or (now - timedelta(minutes=25))
        pub = published_at or (now - timedelta(minutes=30))

    raw = {
        "evidence_id": evidence_id,
        "source_artifact": "ResearchDocument",
        "dataset_id": "RESEARCH_CORPUS",
        "dataset_version": dataset_version,
        "experiment_id": "EXP-001",
        "experiment_fingerprint": "a" * 64,
        "source_timestamp": pub.isoformat(),
        "observation_timestamp": obs.isoformat(),
        "available_at": avail.isoformat(),
        "symbol": symbol.upper(),
        "timeframe": "5m",
        "provenance": {"source": "test_feed"},
        "metadata": {"title": "Earnings beat", "score": 0.85},
    }
    canonical = json.dumps(raw, sort_keys=True, separators=(",", ":"))
    import hashlib
    fp = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    return ResearchEvidenceRecord(
        evidence_id=evidence_id,
        source_artifact="ResearchDocument",
        fingerprint=fp,
        dataset_id="RESEARCH_CORPUS",
        dataset_version=dataset_version,
        experiment_id="EXP-001",
        experiment_fingerprint="a" * 64,
        source_timestamp=pub,
        observation_timestamp=obs,
        available_at=avail,
        status=EvidenceStatus.VALID,
        symbol=symbol.upper(),
        timeframe="5m",
        provenance={"source": "test_feed"},
        metadata={"title": "Earnings beat", "score": 0.85},
    )


def _make_decision(
    symbol: str = "RELIANCE",
    decision_time: datetime | None = None,
    status: DecisionStatus = DecisionStatus.ELIGIBLE_FOR_REVIEW,
    approved: bool = True,
) -> CanonicalDecisionRecord:
    dt = decision_time or datetime(2026, 10, 26, 10, 15, 0, tzinfo=timezone.utc)
    avail = dt + timedelta(seconds=1)
    eval_t = dt + timedelta(seconds=2)
    cid = f"CAND-{symbol}-{int(dt.timestamp())}"
    did = compute_decision_id(symbol, dt, cid, "M4-DECISION-v1.0")

    gates = (
        GateResult(
            gate_name=DecisionGateName.RESEARCH_CAUSALITY.value,
            passed=True,
            blocked=False,
            status="CAUSAL",
            reason="Point-in-time causal.",
        ),
        GateResult(
            gate_name=DecisionGateName.RISK_LIMITS.value,
            passed=approved,
            blocked=not approved,
            status="APPROVED" if approved else "REJECTED",
            reason="Risk check passed" if approved else "Max exposure exceeded",
        ),
    )

    return CanonicalDecisionRecord(
        decision_id=did,
        candidate_id=cid,
        symbol=symbol,
        decision_time=dt,
        decision_available_at=avail,
        evaluated_at=eval_t,
        decision_status=status if approved else DecisionStatus.BLOCKED,
        eligibility_status=EligibilityStatus.ELIGIBLE_FOR_REVIEW if approved else EligibilityStatus.NOT_ELIGIBLE,
        strategy_assessment={"signal": "BUY", "direction": "BUY", "entry": 2500.0, "target": 2550.0, "stop_loss": 2480.0},
        prediction_assessment={"model_version": "phase9-logistic-v1", "prob_up": 0.68, "prob_down": 0.32},
        market_data_status={"candle_timestamp": dt.isoformat(), "freshness": "LIVE"},
        research_context_status={"evidence_count": 1, "status": "VALID"},
        news_risk_assessment={"status": "PASS", "confidence": 0.95},
        portfolio_assessment={"exposure_pct": 0.15},
        risk_assessment={"approved": approved, "status": "APPROVED" if approved else "REJECTED", "reason": "OK" if approved else "Max exposure exceeded"},
        gate_results=gates,
        reason_codes=() if approved else ("MAX_EXPOSURE_EXCEEDED",),
        evidence_references={"model_version": "phase9-logistic-v1"},
        policy_version="M4-DECISION-v1.0",
        warnings=(),
        uncertainty_flags=(),
        explanation="Evaluated setup.",
        manual_review_required=True,
        execution_locked=True,
    )


# ==============================================================================
# 1. Research-Evidence Lineage Tests
# ==============================================================================

def test_01_evidence_record_validation_and_fingerprint():
    """Verify structural integrity, UTC enforcement, and SHA-256 fingerprinting."""
    ev = _make_evidence()
    assert ev.fingerprint == ev.computed_fingerprint()
    assert len(ev.fingerprint) == 64
    assert ev.symbol == "RELIANCE"
    assert ev.source_timestamp.tzinfo == timezone.utc

    # Reject naive datetime
    with pytest.raises(ValueError, match="must be timezone-aware"):
        ResearchEvidenceRecord(
            evidence_id="ev-bad",
            source_artifact="doc",
            fingerprint="a" * 64,
            dataset_id="ds",
            dataset_version="v1",
            source_timestamp=datetime(2026, 1, 1),  # Naive!
            observation_timestamp=datetime(2026, 1, 1, tzinfo=timezone.utc),
            available_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )

    # Reject observation preceding publication
    with pytest.raises(ValueError, match="observation_timestamp cannot precede"):
        ResearchEvidenceRecord(
            evidence_id="ev-bad",
            source_artifact="doc",
            fingerprint="a" * 64,
            dataset_id="ds",
            dataset_version="v1",
            source_timestamp=datetime(2026, 1, 1, 12, tzinfo=timezone.utc),
            observation_timestamp=datetime(2026, 1, 1, 11, tzinfo=timezone.utc),
            available_at=datetime(2026, 1, 1, 13, tzinfo=timezone.utc),
        )


def test_02_point_in_time_causality_enforcement(enforcer: CausalLineageEnforcer):
    """Causal check: available_at <= decision_time passes; available_at > decision_time strictly blocked."""
    decision_time = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)

    # Valid: available 5 minutes prior
    ev_valid = _make_evidence(
        available_at=decision_time - timedelta(minutes=5),
    )
    enforcer.enforce_causal_availability(ev_valid, decision_time)
    res_valid = enforcer.verify_single_evidence(ev_valid, decision_time=decision_time, expected_symbol="RELIANCE")
    assert res_valid.is_valid is True
    assert res_valid.status is EvidenceStatus.VALID

    # Lookahead: available 10 seconds AFTER decision time
    ev_lookahead = _make_evidence(
        evidence_id="ev-future",
        available_at=decision_time + timedelta(seconds=10),
    )
    with pytest.raises(CausalAvailabilityError, match="Lookahead causality violation"):
        enforcer.enforce_causal_availability(ev_lookahead, decision_time)

    res_lookahead = enforcer.verify_single_evidence(ev_lookahead, decision_time=decision_time, expected_symbol="RELIANCE")
    assert res_lookahead.is_valid is False
    assert res_lookahead.status is EvidenceStatus.INVALID
    assert any("Lookahead causality violation" in r for r in res_lookahead.reasons)


def test_03_symbol_and_timeframe_mismatch_rejection(enforcer: CausalLineageEnforcer):
    """Mismatched symbol or timeframe must fail closed."""
    decision_time = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)
    ev_reliance = _make_evidence(symbol="RELIANCE")

    # Mismatched symbol (evaluating TCS with RELIANCE evidence)
    res_sym_mismatch = enforcer.verify_single_evidence(
        ev_reliance,
        decision_time=decision_time,
        expected_symbol="TCS",
    )
    assert res_sym_mismatch.is_valid is False
    assert res_sym_mismatch.status is EvidenceStatus.INVALID
    assert any("Symbol mismatch" in r for r in res_sym_mismatch.reasons)

    # Mismatched timeframe (evaluating 15m with 5m evidence)
    res_tf_mismatch = enforcer.verify_single_evidence(
        ev_reliance,
        decision_time=decision_time,
        expected_symbol="RELIANCE",
        expected_timeframe="15m",
    )
    assert res_tf_mismatch.is_valid is False
    assert any("Timeframe mismatch" in r for r in res_tf_mismatch.reasons)


def test_04_fingerprint_tamper_detection(enforcer: CausalLineageEnforcer):
    """Mutating declared fingerprint must be detected and rejected."""
    ev = _make_evidence()
    tampered_ev = ResearchEvidenceRecord(
        evidence_id=ev.evidence_id,
        source_artifact=ev.source_artifact,
        fingerprint="f" * 64,  # Altered digest!
        dataset_id=ev.dataset_id,
        dataset_version=ev.dataset_version,
        source_timestamp=ev.source_timestamp,
        observation_timestamp=ev.observation_timestamp,
        available_at=ev.available_at,
        symbol=ev.symbol,
        timeframe=ev.timeframe,
    )
    res = enforcer.verify_single_evidence(
        tampered_ev,
        decision_time=datetime(2026, 10, 26, 10, 30, tzinfo=timezone.utc),
        expected_symbol="RELIANCE",
    )
    assert res.is_valid is False
    assert res.status is EvidenceStatus.INVALID
    assert any("Fingerprint mismatch" in r for r in res.reasons)


def test_05_stale_evidence_handling(enforcer: CausalLineageEnforcer):
    """Evidence older than max_age_seconds must be marked STALE without lookahead."""
    decision_time = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)
    # Available 2 hours ago with 1 hour max age
    ev_stale = _make_evidence(
        available_at=decision_time - timedelta(hours=2),
    )
    res = enforcer.verify_single_evidence(
        ev_stale,
        decision_time=decision_time,
        expected_symbol="RELIANCE",
        max_age_seconds=3600.0,
    )
    assert res.status is EvidenceStatus.STALE
    assert any("is stale" in r for r in res.reasons)


def test_06_build_decision_lineage_and_composite_hash(enforcer: CausalLineageEnforcer):
    """Deterministic composite lineage hash derived across evidence and decision."""
    decision_time = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)
    ev1 = _make_evidence(evidence_id="ev-001")
    ev2 = _make_evidence(evidence_id="ev-002")

    lineage1 = enforcer.build_decision_lineage(
        decision_id="DEC-001",
        candidate_id="CAND-001",
        symbol="RELIANCE",
        decision_timestamp=decision_time,
        evidence_records=(ev1, ev2),
    )
    assert lineage1.is_valid is True
    assert len(lineage1.composite_lineage_hash) == 64

    # Identical inputs produce identical composite hash
    lineage2 = enforcer.build_decision_lineage(
        decision_id="DEC-001",
        candidate_id="CAND-001",
        symbol="RELIANCE",
        decision_timestamp=decision_time,
        evidence_records=(ev2, ev1),  # Reversed order; canonicalization sorts it!
    )
    assert lineage1.composite_lineage_hash == lineage2.composite_lineage_hash

    # Perturbed decision timestamp produces different composite hash
    lineage_perturbed = enforcer.build_decision_lineage(
        decision_id="DEC-001",
        candidate_id="CAND-001",
        symbol="RELIANCE",
        decision_timestamp=decision_time + timedelta(seconds=1),
        evidence_records=(ev1, ev2),
    )
    assert lineage1.composite_lineage_hash != lineage_perturbed.composite_lineage_hash


def test_07_lineage_store_persistence_and_idempotency(tmp_lineage_store: LineageStore, enforcer: CausalLineageEnforcer):
    """LineageStore persists append-only records, deduplicates idempotently, and detects conflicts."""
    decision_time = datetime(2026, 10, 26, 10, 0, 0, tzinfo=timezone.utc)
    ev = _make_evidence()
    lineage = enforcer.build_decision_lineage(
        decision_id="DEC-001",
        candidate_id="CAND-001",
        symbol="RELIANCE",
        decision_timestamp=decision_time,
        evidence_records=(ev,),
    )

    # First write returns True
    assert tmp_lineage_store.append(lineage) is True
    assert tmp_lineage_store.count() == 1

    # Duplicate write returns False (idempotent)
    assert tmp_lineage_store.append(lineage) is False
    assert tmp_lineage_store.count() == 1

    # Conflict detection: same decision_id with different candidate_id / hash
    conflicting_lineage = DecisionEvidenceLineage(
        decision_id="DEC-001",
        candidate_id="CAND-DIFFERENT",
        symbol="RELIANCE",
        decision_timestamp=decision_time,
        evidence_records=(ev,),
    )
    with pytest.raises(LineageFingerprintMismatchError, match="Lineage conflict for decision_id"):
        tmp_lineage_store.append(conflicting_lineage)

    # Point-in-time causal query
    res = tmp_lineage_store.query(symbol="RELIANCE", as_of=decision_time)
    assert len(res) == 1
    assert res[0].decision_id == "DEC-001"

    # Query before decision time returns empty
    res_empty = tmp_lineage_store.query(symbol="RELIANCE", as_of=decision_time - timedelta(minutes=1))
    assert len(res_empty) == 0


# ==============================================================================
# 2. Paper-Decision Journaling Lifecycle Tests
# ==============================================================================

def test_08_record_approved_decision_lifecycle(tmp_decision_journal: PaperDecisionJournal):
    """Lifecycle trace: Decision -> Paper Execution -> Closed Outcome."""
    decision = _make_decision(symbol="RELIANCE", approved=True)
    entry = tmp_decision_journal.record_decision(decision)

    assert entry.decision_id == decision.decision_id
    assert entry.lifecycle_status is PaperDecisionLifecycleStatus.DECIDED
    assert len(entry.audit_hash) == 64
    assert entry.outcome.get("status") == PaperOutcomeStatus.PENDING.value

    # Paper order fill
    order = PaperOrder(
        timestamp=pd.Timestamp("2026-10-26 10:16:00+05:30"),
        symbol="RELIANCE",
        direction=StrategyDirection.LONG,
        requested_price=2500.0,
        fill_price=2501.25,
        quantity=10.0,
        status=PaperOrderStatus.FILLED,
        fees=1.0,
        slippage_cost=1.25,
        reason="V1 approved buy setup",
    )
    exec_entry = tmp_decision_journal.record_execution(decision.decision_id, order=order, paper_run_id="RUN-001")
    assert exec_entry.lifecycle_status is PaperDecisionLifecycleStatus.FILLED
    assert exec_entry.paper_execution["fill_price"] == 2501.25
    assert exec_entry.paper_execution["quantity"] == 10.0

    # Outcome resolution
    outcome = ManualOutcomeRecord(
        outcome_id="OUT-REV-001",
        review_id="REV-001",
        signal_id="SIG-001",
        observed_at=datetime(2026, 10, 26, 10, 45, tzinfo=timezone.utc),
        status=ManualOutcomeStatus.CLOSED,
        execution_timestamp=datetime(2026, 10, 26, 10, 16, tzinfo=timezone.utc),
        entry_price=2501.25,
        exit_timestamp=datetime(2026, 10, 26, 10, 40, tzinfo=timezone.utc),
        exit_price=2540.0,
        quantity=10.0,
        fees=2.0,
        slippage_cost=2.5,
        net_pnl=383.0,
        note="Target hit cleanly",
        result="TARGET_HIT",
    )
    closed_entry = tmp_decision_journal.record_outcome(decision.decision_id, outcome=outcome)
    assert closed_entry.lifecycle_status is PaperDecisionLifecycleStatus.CLOSED
    assert closed_entry.outcome["result"] == "TARGET_HIT"
    assert closed_entry.outcome["gross_pnl"] == round((2540.0 - 2501.25) * 10.0, 4)  # 387.5
    assert closed_entry.outcome["expected_net_pnl"] == 387.5 - (2.0 + 2.5)  # 383.0

    # Total unique decisions remains 1
    assert tmp_decision_journal.count() == 1


def test_09_risk_rejection_journaling(tmp_decision_journal: PaperDecisionJournal):
    """Risk vetoed setup journals explicit rejection reason without execution fills."""
    decision_rejected = _make_decision(symbol="INFY", approved=False)
    entry = tmp_decision_journal.record_decision(decision_rejected)

    assert entry.lifecycle_status is PaperDecisionLifecycleStatus.RISK_REJECTED
    assert entry.outcome["status"] == PaperOutcomeStatus.NOT_APPLICABLE.value
    assert "MAX_EXPOSURE_EXCEEDED" in entry.rejection_reasons

    # Attempting to execute a risk-rejected decision must fail closed
    order = PaperOrder(
        timestamp=pd.Timestamp("2026-10-26 10:16:00+05:30"),
        symbol="INFY",
        direction=StrategyDirection.LONG,
        requested_price=1800.0,
        fill_price=1800.0,
        quantity=5.0,
        status=PaperOrderStatus.FILLED,
        fees=0.5,
        slippage_cost=0.5,
        reason="attempted fill",
    )
    with pytest.raises(ValueError, match="cannot execute decision.*RISK_REJECTED"):
        tmp_decision_journal.record_execution(decision_rejected.decision_id, order=order)


def test_10_delayed_outcome_resolution_without_manufactured_results(tmp_decision_journal: PaperDecisionJournal):
    """Decisions without observed outcomes must remain PENDING without fabricated numbers."""
    decision = _make_decision(symbol="TCS", approved=True)
    tmp_decision_journal.record_decision(decision)

    entry = tmp_decision_journal.get_entry(decision.decision_id)
    assert entry is not None
    assert entry.outcome.get("status") == PaperOutcomeStatus.PENDING.value
    assert "exit_price" not in entry.outcome
    assert "net_pnl" not in entry.outcome


def test_11_journal_integrity_verification(tmp_decision_journal: PaperDecisionJournal):
    """verify_integrity audits on-disk journal entries for hash tamper and causal consistency."""
    decision = _make_decision(symbol="SBIN", approved=True)
    tmp_decision_journal.record_decision(decision)

    audit = tmp_decision_journal.verify_integrity()
    assert audit["is_healthy"] is True
    assert audit["total_records"] == 1
    assert audit["valid_records"] == 1
    assert audit["corrupted_records"] == 0
    assert audit["causality_violations"] == 0


# ==============================================================================
# 3. DecisionPipeline End-to-End Integration Tests
# ==============================================================================

def test_12_decision_pipeline_with_lineage_and_journal(
    tmp_path: Path,
    enforcer: CausalLineageEnforcer,
):
    """Full pipeline integration: evaluate with evidence records and journal integration."""
    journal_path = tmp_path / "integrated_journal.jsonl"
    journal = PaperDecisionJournal(journal_path)
    store = LineageStore(tmp_path / "integrated_lineage.jsonl")

    pipeline = DecisionPipeline(
        journal=journal,
        lineage_enforcer=enforcer,
    )

    now_ts = pd.Timestamp.now(tz="UTC")
    decision_time = now_ts.to_pydatetime()
    ev = _make_evidence(
        evidence_id="ev-live-01",
        symbol="RELIANCE",
        available_at=decision_time - timedelta(minutes=10),
    )

    from unittest.mock import MagicMock
    from trading.live.risk_context import LiveManualRiskContext
    from trading.risk.engine import RiskEngine

    candle = MagicMock()
    candle.symbol = "RELIANCE"
    candle.timestamp = decision_time
    candle.open = 2500.0
    candle.high = 2510.0
    candle.low = 2495.0
    candle.close = 2505.0
    candle.volume = 10000

    prediction = MagicMock()
    prediction.symbol = "RELIANCE"
    prediction.timestamp = decision_time
    prediction.predicted_class = "BUY"
    prediction.probabilities = {"BUY": 0.70, "SELL": 0.10, "WAIT": 0.20}
    prediction.model_version = "phase9-logistic-v1"

    risk_engine = RiskEngine()
    risk_context = LiveManualRiskContext(
        as_of=now_ts,
        source="test",
        available_equity=100000.0,
        day_start_equity=100000.0,
        available_cash=100000.0,
        peak_equity=100000.0,
        realized_pnl=0.0,
        unrealized_pnl=0.0,
        open_positions=0,
        trades_today=0,
        gross_exposure=0.0,
        symbol_already_open=False,
        position_context=None,
        liquidity_available=True,
        kill_switch_active=False,
        sector="OIL_GAS",
        symbol_exposure={},
        sector_exposure={},
        pairwise_correlation={},
        atr=25.0,
        high_volatility=False,
        market_data_valid=True,
        system_ready=True,
        kill_switch_state=None,
        max_age_seconds=100000.0,
    )

    record = pipeline.evaluate(
        candle=candle,
        prediction=prediction,
        analysis_result=None,
        risk_engine=risk_engine,
        risk_context=risk_context,
        evidence_records=(ev,),
        as_of=decision_time,
        persist=True,
    )

    assert record.symbol == "RELIANCE"
    assert record.evidence_references["evidence_count"] == 1
    assert record.evidence_references["lineage_status"] == "VALID"
    assert record.evidence_references["lineage_id"] is not None

    # Check that journal received the entry
    journal_entry = journal.get_entry(record.decision_id)
    assert journal_entry is not None
    assert journal_entry.decision_id == record.decision_id
    assert journal_entry.lineage_id == record.evidence_references["lineage_id"]


# ==============================================================================
# 4. Tasks & Scheduler Subsystem Integration Tests
# ==============================================================================

def test_13_scheduler_research_ingestion_adapter(tmp_path: Path):
    """Scheduled task RESEARCH_INGESTION executes lineage and journal integrity audit."""
    journal_path = tmp_path / "sched_journal.jsonl"
    lineage_path = tmp_path / "sched_lineage.jsonl"
    audit_path = tmp_path / "sched_audit.jsonl"
    journal = PaperDecisionJournal(journal_path)
    decision = _make_decision(symbol="RELIANCE", approved=True)
    journal.record_decision(decision)

    registry = TaskRegistry()
    now = datetime.now(timezone.utc)
    task = TaskRecord(
        task_id="task_sched_lineage_001",
        task_type=TaskType.RESEARCH_INGESTION,
        description="Verify research lineage and decision journal",
        state=TaskState.PENDING,
        created_at=now,
        updated_at=now,
        priority=TaskPriority.NORMAL,
        metadata={
            "dataset_name": "NSE_EQUITY_RESEARCH_PILOT",
            "journal_path": str(journal_path),
            "lineage_path": str(lineage_path),
            "audit_trail_path": str(audit_path),
        },
    )

    result = registry.execute_task(task)
    assert result.status == "COMPLETED"
    assert result.data["lineage_valid"] is True
    assert result.data["journal_audit"]["valid_records"] == 1
    assert "Lineage intact" in result.summary

    # Verify structured audit trail entry was recorded
    audit_trail = StructuredAuditTrail(persistence_path=audit_path)
    entries = audit_trail.query(event_type=AuditEventType.LINEAGE_VERIFICATION)
    assert len(entries) >= 1
    assert entries[-1].subject == "task:task_sched_lineage_001"
    assert entries[-1].outcome == "SUCCESS"


# ==============================================================================
# 5. Non-Negotiable Safety Boundary Invariant Test
# ==============================================================================

def test_14_safety_boundaries_strictly_preserved():
    """Verify live broker locked, observation only, and frozen risk sizing."""
    import os
    from trading.risk.engine import RiskConfig
    from candidate_improvement.holdout_guard import HoldoutGuard

    assert os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false") == "false"
    assert RiskConfig().allow_resize is False
    assert HoldoutGuard.get_holdout_seal_metadata()["status"] == "SEALED_PRISTINE"
