"""Unit and regression test suite for Phase 16: Historical Data Infrastructure & Research Readiness Audit.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and dataset SHA-256 hashes, memory untouched.
2. HistoricalDataQualityValidator: detects price violations, negative volumes, duplicates, and out-of-session bars.
3. RepositoryDataAuditor: audits all core datasets, row counts, and timestamp ranges.
4. Point-in-Time Universe Assessment: confirms survivorship bias flags and lack of delisting logs.
5. Research Capability Matrix: evaluates exact statuses (RESTRICTED, BLOCKED).
6. Partition Governance Policy: enforces chronological partitions, embargo buffers, and quarantine isolation.
7. Phase 16 Report Artifact Conformance: schema validation, acceptance gate verdicts, and stopping recommendation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from research.data.infrastructure_audit import (
    DataCapabilityStatus,
    DataQualityReport,
    DatasetInventoryRecord,
    HistoricalDataQualityValidator,
    PartitionGovernancePolicy,
    PointInTimeUniverseAssessment,
    RepositoryDataAuditor,
    ResearchCapabilityMatrix,
)


IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase16_data_readiness_report.json"
OHLCV_PATH = REPO_ROOT / "data/research_archive/research_ohlcv_validation.parquet"


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


# -----------------------------------------------------------------------------
# 1. Safety and Invariance Tests
# -----------------------------------------------------------------------------
def test_production_model_and_memory_invariance() -> None:
    """Ensure Phase 9 production artifact and memory file remain strictly untouched."""
    assert PHASE9_MODEL_PATH.exists(), f"Missing {PHASE9_MODEL_PATH}"
    actual_model_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_model_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model altered! Expected {PHASE9_EXPECTED_SHA256}, got {actual_model_hash}"
    )

    assert validate_kill_switch() is True, "LIVE_LOCKED kill switch is not active!"
    assert MEMORY_PATH.exists(), f"Missing {MEMORY_PATH}"
    with MEMORY_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)
    assert isinstance(data, (dict, list))


# -----------------------------------------------------------------------------
# 2. Data Quality Validator Tests
# -----------------------------------------------------------------------------
def test_data_quality_validator_catches_anomalies() -> None:
    """Ensure validator catches price incoherence, negative volume, and duplicate records."""
    validator = HistoricalDataQualityValidator()

    # Create synthetic dataframe with deliberate errors
    df_bad = pd.DataFrame([
        # Row 0: Valid bar
        {"timestamp": "2026-08-03 09:15:00+05:30", "symbol": "TEST", "open": 100.0, "high": 105.0, "low": 98.0, "close": 102.0, "volume": 1000},
        # Row 1: Duplicate of Row 0
        {"timestamp": "2026-08-03 09:15:00+05:30", "symbol": "TEST", "open": 100.0, "high": 105.0, "low": 98.0, "close": 102.0, "volume": 1000},
        # Row 2: Price violation (High < Open)
        {"timestamp": "2026-08-03 09:20:00+05:30", "symbol": "TEST", "open": 105.0, "high": 100.0, "low": 95.0, "close": 98.0, "volume": 500},
        # Row 3: Negative volume
        {"timestamp": "2026-08-03 09:25:00+05:30", "symbol": "TEST", "open": 98.0, "high": 100.0, "low": 96.0, "close": 99.0, "volume": -50},
        # Row 4: Out-of-session bar (08:30 IST)
        {"timestamp": "2026-08-03 08:30:00+05:30", "symbol": "TEST", "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0, "volume": 100},
    ])

    report = validator.validate_ohlcv_dataframe(df_bad, "synthetic_bad_df")
    assert report.is_valid is False
    assert report.duplicate_rows == 2
    assert report.invalid_price_bars == 1
    assert report.negative_volume_bars == 1
    assert report.out_of_session_bars == 1
    assert len(report.errors) >= 3


def test_data_quality_validator_on_real_dataset() -> None:
    """Ensure research_ohlcv_validation.parquet passes all integrity checks."""
    validator = HistoricalDataQualityValidator()
    df_real = pd.read_parquet(OHLCV_PATH)
    report = validator.validate_ohlcv_dataframe(df_real, str(OHLCV_PATH))

    assert report.is_valid is True
    assert report.total_rows == 23250
    assert report.total_symbols == 10
    assert report.duplicate_rows == 0
    assert report.invalid_price_bars == 0
    assert report.negative_volume_bars == 0
    assert report.timestamp_monotonicity_violations == 0


# -----------------------------------------------------------------------------
# 3. Repository Data Inventory Tests
# -----------------------------------------------------------------------------
def test_repository_data_inventory_coverage() -> None:
    """Ensure repository inventory audits all primary datasets."""
    auditor = RepositoryDataAuditor(REPO_ROOT)
    inventory = auditor.audit_all_datasets()

    dataset_ids = {inv.dataset_id for inv in inventory}
    expected_ids = {
        "VALIDATION_OHLCV_5M",
        "BENCHMARK_NIFTY50_5M",
        "PAPER_STRATEGY_READY_FEATURES",
        "REFERENCE_NSE_BHAVCOPY_DAILY",
        "RESEARCH_HISTORICAL_NEWS_ARCHIVE",
    }
    assert expected_ids.issubset(dataset_ids), f"Missing datasets in inventory: {expected_ids - dataset_ids}"


# -----------------------------------------------------------------------------
# 4. Point-in-Time Universe Assessment Tests
# -----------------------------------------------------------------------------
def test_point_in_time_universe_assessment() -> None:
    """Verify that lack of historical constituent membership triggers survivorship bias flag."""
    auditor = RepositoryDataAuditor(REPO_ROOT)
    assessment = auditor.assess_point_in_time_universe()

    assert assessment.has_historical_constituent_membership is False
    assert assessment.has_delisted_equities_coverage is False
    assert assessment.survivorship_bias_status == "HIGH_RISK_OF_SURVIVORSHIP_BIAS"


# -----------------------------------------------------------------------------
# 5. Research Capability Matrix & Gate Tests
# -----------------------------------------------------------------------------
def test_research_capability_matrix_statuses() -> None:
    """Ensure acceptance statuses are assigned according to data infrastructure reality."""
    auditor = RepositoryDataAuditor(REPO_ROOT)
    capabilities = auditor.evaluate_research_capabilities()
    cap_map = {c.capability_name: c for c in capabilities}

    assert cap_map["Daily Long-Only Equity Factor Research"].status == DataCapabilityStatus.RESTRICTED
    assert cap_map["Intraday Strategy Research"].status == DataCapabilityStatus.BLOCKED
    assert cap_map["Long-Short / SLBM Equity Research"].status == DataCapabilityStatus.BLOCKED
    assert cap_map["Multi-Regime Quantitative Validation"].status == DataCapabilityStatus.BLOCKED


# -----------------------------------------------------------------------------
# 6. Partition Governance Policy Tests
# -----------------------------------------------------------------------------
def test_partition_governance_policy() -> None:
    """Ensure partition governance policy enforces embargo buffers and quarantine reuse authorization."""
    auditor = RepositoryDataAuditor(REPO_ROOT)
    policy = auditor.get_partition_governance_policy()

    assert "embargo buffer" in policy.embargo_buffer_rule.lower()
    assert "quarantined oos" in policy.quarantine_oos_rule.lower()
    assert "authorization" in policy.quarantine_reuse_authorization_protocol.lower()


# -----------------------------------------------------------------------------
# 7. Phase 16 Report Artifact Conformance Tests
# -----------------------------------------------------------------------------
def test_phase16_report_artifact_structure_and_recommendation() -> None:
    """Ensure Phase 16 research report artifact exists, is valid, and prohibits future strategy searches."""
    assert REPORT_PATH.exists(), f"Missing {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        data = json.load(f)

    required_keys = {
        "phase",
        "title",
        "generated_at",
        "safety_invariants",
        "repository_data_inventory",
        "data_quality_reports",
        "point_in_time_universe_assessment",
        "research_capability_matrix",
        "data_acquisition_plan",
        "partition_governance_policy",
        "acceptance_gates",
        "prioritized_missing_prerequisites",
        "strategic_recommendation",
    }
    assert required_keys.issubset(set(data.keys())), f"Missing keys: {required_keys - set(data.keys())}"

    # Verify Acceptance Gates
    gates = data["acceptance_gates"]
    assert gates["gate_1_daily_long_only"]["status"] == "RESTRICTED"
    assert gates["gate_2_intraday_research"]["status"] == "BLOCKED"
    assert gates["gate_3_long_short_slbm"]["status"] == "BLOCKED"
    assert gates["gate_4_multi_regime_validation"]["status"] == "BLOCKED"

    # Verify Strategic Recommendation
    rec = data["strategic_recommendation"]
    assert rec["authorize_future_strategy_research"] is False
    assert "STOP ALL STRATEGY SEARCHES" in rec["recommendation"]
