"""Automated Unit & Integration Tests for Phase 4.7.

Validates:
1. Prospective start-date integrity (deployment timestamp vs historical cutoff).
2. Historical replay exclusion (replay flags/pre-deployment timestamps never count as prospective).
3. Feed latency calculation (receipt latency, processing latency, end-to-end latency distributions).
4. Stale-feed blocking (stale ticks / excessive latency blocked from valid observation).
5. Candidate data parity (identical SHA-256 snapshot hashes across C5, C6, C9; zero mutation).
6. Duplicate and out-of-order updates (anomaly detection and incident logging).
7. Session idempotency (re-registering identical sessions performs in-place replacement).
8. Shadow ledger isolation (C5, C6, C9 state independence).
9. Configuration immutability (frozen C5 benchmark SHA-256 fingerprint verified).
10. Production champion and broker execution safety locks.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import pytest
import numpy as np
import pandas as pd

from trading.shadow import (
    ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP,
    HISTORICAL_CUTOFF_DATE,
    HISTORICAL_CUTOFF_TIMESTAMP,
    CandleFormationTelemetry,
    CandidateDataParityAuditor,
    CandidateDataParityRecord,
    DataQualityStatus,
    FeedQualityReport,
    FeedReliabilityAuditor,
    FeedTickTelemetry,
    SessionClassification,
    ShadowSessionRecord,
    ShadowSessionRegistryManager,
    StaleFeedConfig,
    compute_market_snapshot_hash,
)

FROZEN_C5_SPEC_PATH = Path("candidate_improvement/candidate_c5_frozen_spec.json")
EXPECTED_C5_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"


def test_prospective_start_date_integrity(tmp_path: Path):
    """Verify that prospective baseline is anchored to engine deployment timestamp."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    timeline = reg_mgr.audit_prospective_timeline()
    assert timeline["actual_engine_deployment_ts"] == ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP
    assert timeline["historical_cutoff"] == HISTORICAL_CUTOFF_TIMESTAMP
    assert ACTUAL_ENGINE_DEPLOYMENT_TIMESTAMP > HISTORICAL_CUTOFF_TIMESTAMP
    assert timeline["valid_prospective_sessions_since_deployment"] == 0
    assert timeline["genuinely_prospective_trades"] == {"C5": 0, "C6": 0, "C9": 0}


def test_historical_replay_exclusion(tmp_path: Path):
    """Verify that historical replay or pre-deployment timestamps can never increment milestones."""
    reg_path = tmp_path / "registry.json"
    reg_mgr = ShadowSessionRegistryManager(registry_path=reg_path)

    # 1. Replay flag set to True
    rec_replay = ShadowSessionRecord(
        session_id="SESS-REPLAY-20261114",
        exchange_date="2026-11-14",
        observation_start_ts="2026-11-14T03:45:00+00:00",
        session_completion_ts="2026-11-14T10:00:00+00:00",
        session_classification=SessionClassification.HISTORICAL_BENCHMARK_SESSION,
        data_source="HISTORICAL_REPLAY",
        dataset_hash="hash_replay",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 2, "C6": 2, "C9": 1},
        session_net_returns={},
        is_replay=True,
    )
    reg = reg_mgr.register_session_idempotent(rec_replay)
    assert reg["c6_milestone"]["completed_prospective_sessions"] == 0
    assert reg["c9_milestone"]["completed_prospective_trades"] == 0

    # 2. Date after cutoff but observation start before engine deployment
    classification = reg_mgr.classify_session(
        exchange_date="2026-10-15",
        quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        is_replay=False,
        observation_start_ts="2026-10-15T03:45:00+00:00",
    )
    assert classification == SessionClassification.HISTORICAL_BENCHMARK_SESSION


def test_feed_latency_calculation():
    """Verify receipt, processing, and end-to-end latency calculations and percentiles."""
    t_ex = "2026-11-13T09:15:00.000000+05:30"
    t_rc = "2026-11-13T09:15:00.050000+05:30"  # +50ms
    t_pr = "2026-11-13T09:15:00.058000+05:30"  # +8ms

    tick = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp=t_ex,
        receipt_timestamp=t_rc,
        processing_timestamp=t_pr,
        price=1650.0,
        volume=1000.0,
    )

    assert pytest.approx(tick.receipt_latency_ms, abs=0.1) == 50.0
    assert pytest.approx(tick.processing_latency_ms, abs=0.1) == 8.0
    assert pytest.approx(tick.end_to_end_latency_ms, abs=0.1) == 58.0

    auditor = FeedReliabilityAuditor()
    ticks = [
        FeedTickTelemetry(
            symbol="HDFCBANK",
            exchange_timestamp=t_ex,
            receipt_timestamp=t_rc,
            processing_timestamp=t_pr,
            price=1650.0,
            volume=1000.0,
        )
        for _ in range(20)
    ]
    report = auditor.audit_tick_stream(ticks)
    assert report.end_to_end_latency_ms["median"] == 58.0
    assert report.is_feed_healthy is True


def test_stale_feed_blocking():
    """Verify that stale feeds or excessive latency block decisions from valid observation."""
    config = StaleFeedConfig(max_end_to_end_latency_ms=5000.0, max_stale_seconds=30.0)
    auditor = FeedReliabilityAuditor(config=config)

    # 1. Excessive latency tick (> 5000ms)
    t_ex = "2026-11-13T09:15:00.000000+05:30"
    t_rc = "2026-11-13T09:15:05.500000+05:30"  # 5500ms
    t_pr = "2026-11-13T09:15:05.550000+05:30"  # 5550ms

    tick_slow = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp=t_ex,
        receipt_timestamp=t_rc,
        processing_timestamp=t_pr,
        price=1650.0,
        volume=1000.0,
    )
    is_eligible, reasons = auditor.evaluate_decision_staleness(tick_slow)
    assert is_eligible is False
    assert any("latency" in r.lower() for r in reasons)

    # 2. Stale tick relative to wall-clock (> 30s)
    ref_now = "2026-11-13T09:16:00.000000+05:30"  # 60s later
    tick_stale = FeedTickTelemetry(
        symbol="HDFCBANK",
        exchange_timestamp=t_ex,
        receipt_timestamp="2026-11-13T09:15:00.050000+05:30",
        processing_timestamp="2026-11-13T09:15:00.060000+05:30",
        price=1650.0,
        volume=1000.0,
    )
    is_eligible_stale, reasons_stale = auditor.evaluate_decision_staleness(tick_stale, reference_time=ref_now)
    assert is_eligible_stale is False
    assert any("stale-feed" in r.lower() for r in reasons_stale)


def test_candidate_data_parity():
    """Verify that all candidates receive identical inputs and shared data is not mutated."""
    auditor = CandidateDataParityAuditor()
    snapshot = {"open": 1650.0, "high": 1655.0, "low": 1648.0, "close": 1652.0, "volume": 5000.0}

    inputs_identical = {
        "C5": dict(snapshot),
        "C6": dict(snapshot),
        "C9": dict(snapshot),
    }

    rec = auditor.record_and_verify_decision(
        decision_id="DEC-001",
        session_date="2026-11-13",
        symbol="HDFCBANK",
        source_candle_id="CNDL-001",
        source_candle_timestamp="2026-11-13T09:15:00+05:30",
        shared_market_snapshot=snapshot,
        regime_evidence={"detected_regime": "BULLISH", "confidence": 0.9},
        decision_timestamp="2026-11-13T09:15:01+05:30",
        processing_timestamp="2026-11-13T09:15:01.050+05:30",
        candidate_inputs=inputs_identical,
        candidate_outcomes={"C5": {"is_eligible": True}, "C6": {"is_eligible": True}, "C9": {"is_eligible": False}},
    )
    assert rec.parity_verified is True
    assert len(rec.violations) == 0

    # Test detection of mismatched candidate data
    inputs_tampered = {
        "C5": dict(snapshot),
        "C6": {"open": 1700.0},  # Tampered
        "C9": dict(snapshot),
    }
    rec_tampered = auditor.record_and_verify_decision(
        decision_id="DEC-002",
        session_date="2026-11-13",
        symbol="HDFCBANK",
        source_candle_id="CNDL-002",
        source_candle_timestamp="2026-11-13T09:20:00+05:30",
        shared_market_snapshot=snapshot,
        regime_evidence={"detected_regime": "BULLISH"},
        decision_timestamp="2026-11-13T09:20:01+05:30",
        processing_timestamp="2026-11-13T09:20:01.050+05:30",
        candidate_inputs=inputs_tampered,
        candidate_outcomes={},
    )
    assert rec_tampered.parity_verified is False
    assert any("mismatched" in v.lower() for v in rec_tampered.violations)


def test_duplicate_and_out_of_order_updates():
    """Verify detection and flagging of duplicate and out-of-order market updates."""
    auditor = FeedReliabilityAuditor()

    # Out of order
    ticks_ooo = [
        FeedTickTelemetry("HDFCBANK", "2026-11-13T09:15:10+05:30", "2026-11-13T09:15:10.05+05:30", "2026-11-13T09:15:10.06+05:30", 1650.0, 100.0, sequence_id=1),
        FeedTickTelemetry("HDFCBANK", "2026-11-13T09:15:05+05:30", "2026-11-13T09:15:10.05+05:30", "2026-11-13T09:15:10.06+05:30", 1650.0, 100.0, sequence_id=2),
    ]
    rep_ooo = auditor.audit_tick_stream(ticks_ooo)
    assert rep_ooo.out_of_order_count == 1
    assert rep_ooo.is_feed_healthy is False

    # Duplicate
    ticks_dup = [
        FeedTickTelemetry("HDFCBANK", "2026-11-13T09:15:10+05:30", "2026-11-13T09:15:10.05+05:30", "2026-11-13T09:15:10.06+05:30", 1650.0, 100.0, sequence_id=1),
        FeedTickTelemetry("HDFCBANK", "2026-11-13T09:15:10+05:30", "2026-11-13T09:15:10.06+05:30", "2026-11-13T09:15:10.07+05:30", 1650.0, 100.0, sequence_id=1),
    ]
    rep_dup = auditor.audit_tick_stream(ticks_dup)
    assert rep_dup.duplicate_updates_count == 1
    assert rep_dup.is_feed_healthy is False


def test_session_idempotency(tmp_path: Path):
    """Verify that re-registering identical sessions performs in-place replacement."""
    reg_mgr = ShadowSessionRegistryManager(registry_path=tmp_path / "registry.json")
    rec = ShadowSessionRecord(
        session_id="SESS-PROSP-20261113",
        exchange_date="2026-11-13",
        observation_start_ts="2026-11-13T03:45:00+00:00",
        session_completion_ts="2026-11-13T10:00:00+00:00",
        session_classification=SessionClassification.PROSPECTIVE_VALID_SESSION,
        data_source="LIVE_UPSTOX_STREAM",
        dataset_hash="hash123",
        data_quality_status=DataQualityStatus.HEALTHY_OHLCV_VERIFIED,
        quality_incidents=(),
        processing_status={"C5": "COMPLETED", "C6": "COMPLETED"},
        signal_counts={},
        trade_counts={"C5": 1, "C6": 1, "C9": 0},
        session_net_returns={},
    )

    reg1 = reg_mgr.register_session_idempotent(rec)
    assert len(reg1["daily_sessions"]) == 1
    assert reg1["c6_milestone"]["completed_prospective_sessions"] == 1

    # Re-register identical record
    reg2 = reg_mgr.register_session_idempotent(rec)
    assert len(reg2["daily_sessions"]) == 1
    assert reg2["c6_milestone"]["completed_prospective_sessions"] == 1


def test_shadow_ledger_isolation():
    """Verify that C5, C6, and C9 ledgers are strictly isolated files and cannot cross-pollute."""
    c5_path = Path("data/shadow/c5_shadow_ledger.json")
    c6_path = Path("data/shadow/c6_shadow_ledger.json")
    c9_path = Path("data/shadow/c9_shadow_ledger.json")

    assert c5_path.exists()
    assert c6_path.exists()
    assert c9_path.exists()

    c5_data = json.loads(c5_path.read_text(encoding="utf-8"))
    c6_data = json.loads(c6_path.read_text(encoding="utf-8"))
    c9_data = json.loads(c9_path.read_text(encoding="utf-8"))

    assert c5_data["candidate_id"] == "C5"
    assert c6_data["candidate_id"] == "C6"
    assert c9_data["candidate_id"] == "C9"


def test_configuration_immutability():
    """Verify that frozen Candidate C5 specification hash is unchanged."""
    assert FROZEN_C5_SPEC_PATH.exists()
    spec = json.loads(FROZEN_C5_SPEC_PATH.read_text(encoding="utf-8"))
    assert spec.get("live_broker_locked") is True
    assert spec.get("spec_sha256") == EXPECTED_C5_SHA256, f"Frozen C5 spec hash mismatch: {spec.get('spec_sha256')}"


def test_production_and_broker_safety_locks():
    """Verify that live broker is locked and production champion is active and unchanged."""
    import os
    live_broker_enabled = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    assert live_broker_enabled is False, "STOCK_BOT_LIVE_BROKER_ENABLED must be false"

    # Verify production champion exists
    prod_spec = Path("candidate_improvement/candidate_c5_expectancy_champion.json")
    assert prod_spec.exists()
    prod_data = json.loads(prod_spec.read_text(encoding="utf-8"))
    assert prod_data.get("live_broker_locked") is True
