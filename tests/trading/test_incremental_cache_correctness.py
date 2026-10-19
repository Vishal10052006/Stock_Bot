"""Regression test suite for JsonlDecisionStore and JsonlNewsRiskStore incremental caching.

Verifies:
1. External append detection without stale reads.
2. File truncation and atomic file replacement detection (inode & size tracking).
3. Idempotent deduplication through the in-memory cache.
4. Malformed-line handling semantics across stores.
5. Thread-safe concurrent operations.
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

import pytest

from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
    compute_decision_id,
)
from trading.decision.store import JsonlDecisionStore
from trading.risk.news_risk_contracts import (
    CoverageStatus,
    DataFreshnessStatus,
    NewsRiskAssessment,
    NewsRiskGateStatus,
    NewsRiskLevel,
    NewsRiskReasonCode,
    compute_assessment_id,
)
from trading.risk.news_risk_store import JsonlNewsRiskStore


def _sample_decision_record(sym: str = "RELIANCE", cid: str = "CAND-1", as_of: datetime | None = None) -> CanonicalDecisionRecord:
    ts = as_of or datetime.now(timezone.utc)
    dec_id = compute_decision_id(sym, ts, cid, "M4-DECISION-v1.0")
    gates = (
        GateResult(
            gate_name=DecisionGateName.MARKET_DATA_FRESHNESS.value,
            passed=True,
            blocked=False,
            status="PASS",
            reason="Fresh",
        ),
    )
    return CanonicalDecisionRecord(
        decision_id=dec_id,
        candidate_id=cid,
        symbol=sym,
        decision_time=ts,
        decision_available_at=ts,
        evaluated_at=ts,
        decision_status=DecisionStatus.ELIGIBLE_FOR_REVIEW,
        eligibility_status=EligibilityStatus.ELIGIBLE_FOR_REVIEW,
        strategy_assessment={"direction": "BUY"},
        prediction_assessment={"predicted_class": "LONG_SUCCESS"},
        market_data_status={"status": "LIVE"},
        research_context_status={"status": "CAUSAL"},
        news_risk_assessment={"gate_status": "ALLOW"},
        portfolio_assessment={"status": "CONSTRAINTS_SATISFIED"},
        risk_assessment={"status": "APPROVED"},
        gate_results=gates,
        reason_codes=("ALL_GATES_PASSED",),
        evidence_references={"ref": "test"},
        policy_version="M4-DECISION-v1.0",
        warnings=(),
        uncertainty_flags=(),
        explanation="Eligible for manual review",
        audit_metadata={"source": "test"},
        manual_review_required=True,
        execution_locked=True,
    )


def _sample_news_risk(sym: str = "RELIANCE", aid: str = "NRA-1", as_of: datetime | None = None) -> NewsRiskAssessment:
    ts = as_of or datetime.now(timezone.utc)
    return NewsRiskAssessment(
        assessment_id=aid,
        symbol=sym,
        decision_time=ts,
        assessment_available_at=ts,
        gate_status=NewsRiskGateStatus.CLEAR,
        risk_level=NewsRiskLevel.LOW,
        risk_score=0.1,
        reason_codes=("NORMAL_FLOW",),
        event_ids=(),
        source_document_ids=(),
        data_freshness=DataFreshnessStatus.FRESH.value,
        coverage_status=CoverageStatus.FULL.value,
        uncertainty_flags=(),
        evaluated_at=ts,
        policy_version="NEWS-RISK-v1.0",
        explanation="No adverse events",
    )


class TestIncrementalCacheCorrectness:
    def test_decision_store_external_append_detection(self):
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "decisions.jsonl"
            store1 = JsonlDecisionStore(file_path)
            store2 = JsonlDecisionStore(file_path)

            rec1 = _sample_decision_record("ITC", "C-1")
            assert store1.append_unique(rec1) is True

            # Store 2 reads
            recs = store2.read()
            assert len(recs) == 1
            assert recs[0].decision_id == rec1.decision_id

            # External append directly to file via raw open
            rec2 = _sample_decision_record("RELIANCE", "C-2")
            with file_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec2.to_dict()) + "\n")

            # Store 1 and Store 2 must immediately detect the new record without staleness
            recs_after = store1.read()
            assert len(recs_after) == 2
            assert recs_after[1].decision_id == rec2.decision_id

            latest_rel = store2.get_latest("RELIANCE")
            assert latest_rel is not None
            assert latest_rel.decision_id == rec2.decision_id

    def test_decision_store_file_replacement_and_truncation(self):
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "decisions.jsonl"
            store = JsonlDecisionStore(file_path)

            rec1 = _sample_decision_record("ITC", "C-1")
            rec2 = _sample_decision_record("ITC", "C-2")
            store.append_batch([rec1, rec2])
            assert store.count() == 2

            # Atomic replace via temp file with new content
            new_tmp = Path(tmp_dir) / "replacement.tmp"
            rec3 = _sample_decision_record("TCS", "C-3")
            with new_tmp.open("w", encoding="utf-8") as f:
                f.write(json.dumps(rec3.to_dict()) + "\n")

            # Replace original file
            os.replace(str(new_tmp), str(file_path))

            # Store must detect inode / size change and invalidate stale records
            recs = store.read()
            assert len(recs) == 1
            assert recs[0].symbol == "TCS"
            assert store.get_latest("ITC") is None
            assert store.get_latest("TCS") is not None

    def test_news_risk_store_external_append_and_malformed_lines(self):
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "news_risk.jsonl"
            store = JsonlNewsRiskStore(file_path)

            a1 = _sample_news_risk("ITC", "A-1")
            assert store.append_unique(a1) is True
            assert store.append_unique(a1) is False
            assert len(store.read()) == 1

            # External append
            a2 = _sample_news_risk("RELIANCE", "A-2")
            with file_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(a2.to_dict()) + "\n")

            read_back = store.read()
            assert len(read_back) == 2
            assert read_back[1].assessment_id == "A-2"

            # Corrupted line must raise ValueError per contract
            with file_path.open("a", encoding="utf-8") as f:
                f.write("CORRUPTED_JSON_NOT_VALID\n")

            with pytest.raises(ValueError, match="invalid news risk JSONL"):
                store.read()

    def test_concurrent_multithreaded_appends(self):
        with TemporaryDirectory() as tmp_dir:
            file_path = Path(tmp_dir) / "concurrent_decisions.jsonl"
            store = JsonlDecisionStore(file_path)

            errors = []

            def worker(thread_idx: int):
                try:
                    for i in range(10):
                        rec = _sample_decision_record("ITC", f"THREAD-{thread_idx}-{i}")
                        store.append_unique(rec)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=worker, args=(t,)) for t in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            assert len(errors) == 0
            assert store.count() == 50
            assert len(store.deduplicated()) == 50
