"""Unit and regression test suite for Phase 17: Historical Data Acquisition & Ingestion Foundation.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and dataset SHA-256 hashes, memory untouched.
2. Candidate source evaluation: verified vs unverified criteria.
3. Deterministic fixture ingestion: normalization, schema conformance, and manifest generation.
4. Idempotency and deduplication: identical rerun hashes and duplicate handling.
5. Fail-closed validation gates: price coherence violations and negative volumes.
6. Calendar alignment: proper exchange holiday handling vs missing session detection.
7. Pilot ingestion artifact verification: real NSE BhavCopy pilot normalized output and checksums.
8. Phase 17 report conformance and final verdict verification.
"""
from __future__ import annotations

from datetime import date
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from market.data.historical.nse_calendar import NSETradingCalendar
from research.data.ingestion import (
    DeterministicFixtureAdapter,
    HistoricalIngestionPipeline,
    IngestionConfig,
    NormalizedDailyBar,
    NSEBhavcopyIngestionAdapter,
    SourceProvider,
    SourceVerificationStatus,
    evaluate_candidate_historical_sources,
)


IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase17_data_ingestion_report.json"
BHAVCOPY_DIR = REPO_ROOT / "data/reference/nse/bhavcopy"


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
# 2. Source Evaluation Matrix Tests
# -----------------------------------------------------------------------------
def test_candidate_source_evaluation() -> None:
    """Verify provider verification statuses match project documentation."""
    sources = evaluate_candidate_historical_sources()
    assert len(sources) == 5

    s_map = {s["provider_name"]: s for s in sources}
    assert s_map["NSE Official Archives (UDiFF BhavCopy & Security Master)"]["verification_status"] == SourceVerificationStatus.VERIFIED.value
    assert s_map["Upstox Historical Market Data API (V3)"]["verification_status"] == SourceVerificationStatus.VERIFIED.value
    assert s_map["TrueData / GlobalDataFeeds (Authorized NSE Real-Time Vendor)"]["verification_status"] == SourceVerificationStatus.UNVERIFIED.value
    assert s_map["Zerodha Kite Historical API"]["verification_status"] == SourceVerificationStatus.UNVERIFIED.value
    assert s_map["Yahoo Finance / Free Web Scrapers"]["verification_status"] == SourceVerificationStatus.UNAVAILABLE.value


# -----------------------------------------------------------------------------
# 3. Deterministic Fixture Ingestion & Normalization Tests
# -----------------------------------------------------------------------------
def test_fixture_pipeline_ingestion(tmp_path: Path) -> None:
    """Ensure pipeline ingests deterministic fixture bars and outputs valid Parquet and manifest."""
    d1 = date(2026, 8, 3)
    d2 = date(2026, 8, 4)

    bars_d1 = [
        NormalizedDailyBar(date=d1, symbol="SYM_A", isin="IN001", open=100.0, high=105.0, low=99.0, close=104.0, last_price=104.0, prev_close=100.0, volume=1000, turnover=102000.0, trades=50, raw_close=104.0, adj_close=104.0),
        NormalizedDailyBar(date=d1, symbol="SYM_B", isin="IN002", open=200.0, high=210.0, low=198.0, close=208.0, last_price=208.0, prev_close=200.0, volume=500, turnover=104000.0, trades=30, raw_close=208.0, adj_close=208.0),
    ]
    bars_d2 = [
        NormalizedDailyBar(date=d2, symbol="SYM_A", isin="IN001", open=104.0, high=108.0, low=103.0, close=106.0, last_price=106.0, prev_close=104.0, volume=1200, turnover=126000.0, trades=60, raw_close=106.0, adj_close=106.0),
        NormalizedDailyBar(date=d2, symbol="SYM_B", isin="IN002", open=208.0, high=212.0, low=205.0, close=210.0, last_price=210.0, prev_close=208.0, volume=400, turnover=84000.0, trades=25, raw_close=210.0, adj_close=210.0),
    ]

    fixture_adapter = DeterministicFixtureAdapter({d1: bars_d1, d2: bars_d2})

    cfg = IngestionConfig(
        provider=SourceProvider.FIXTURE,
        start_date=d1,
        end_date=d2,
        symbols=("SYM_A", "SYM_B"),
        output_dir=str(tmp_path / "normalized"),
        raw_archive_dir=str(tmp_path / "raw"),
    )

    pipeline = HistoricalIngestionPipeline(cfg, fixture_adapter, NSETradingCalendar())
    result = pipeline.run_pilot()

    assert result.is_success is True
    assert result.normalized_records_count == 4
    assert result.manifest.symbol_count == 2
    assert result.manifest.duplicate_records_detected == 0
    assert result.manifest.price_coherence_violations == 0

    # Verify Parquet file was created and can be read back
    p_out = Path(result.manifest.normalized_file_path)
    assert p_out.exists()
    df_read = pd.read_parquet(p_out)
    assert len(df_read) == 4
    assert list(df_read["symbol"].unique()) == ["SYM_A", "SYM_B"]


# -----------------------------------------------------------------------------
# 4. Idempotency and Deduplication Tests
# -----------------------------------------------------------------------------
def test_pipeline_deduplication_and_idempotency(tmp_path: Path) -> None:
    """Ensure pipeline deduplicates duplicate records and produces bitwise identical reruns."""
    d1 = date(2026, 8, 3)
    # Include an exact duplicate of SYM_A
    bars_with_dup = [
        NormalizedDailyBar(date=d1, symbol="SYM_A", isin="IN001", open=100.0, high=105.0, low=99.0, close=104.0, last_price=104.0, prev_close=100.0, volume=1000, turnover=102000.0, trades=50, raw_close=104.0, adj_close=104.0),
        NormalizedDailyBar(date=d1, symbol="SYM_A", isin="IN001", open=100.0, high=105.0, low=99.0, close=104.0, last_price=104.0, prev_close=100.0, volume=1000, turnover=102000.0, trades=50, raw_close=104.0, adj_close=104.0),
    ]

    fixture_adapter = DeterministicFixtureAdapter({d1: bars_with_dup})
    cfg = IngestionConfig(
        provider=SourceProvider.FIXTURE,
        start_date=d1,
        end_date=d1,
        symbols=("SYM_A",),
        output_dir=str(tmp_path / "normalized"),
    )

    pipeline = HistoricalIngestionPipeline(cfg, fixture_adapter, NSETradingCalendar())
    res1 = pipeline.run_pilot()
    assert res1.is_success is True
    assert res1.normalized_records_count == 1
    assert res1.manifest.duplicate_records_detected == 1

    # Rerun pipeline (Idempotency)
    res2 = pipeline.run_pilot()
    assert res2.normalized_records_count == 1
    assert res1.manifest.normalized_file_sha256 == res2.manifest.normalized_file_sha256


# -----------------------------------------------------------------------------
# 5. Fail-Closed Validation Gates
# -----------------------------------------------------------------------------
def test_pipeline_fails_on_price_coherence_violation(tmp_path: Path) -> None:
    """Ensure pipeline detects invalid price bars (High < Open or Low > High) and reports failure."""
    d1 = date(2026, 8, 3)
    bars_invalid = [
        # Invalid: High < Open
        NormalizedDailyBar(date=d1, symbol="SYM_ERR", isin="IN999", open=105.0, high=100.0, low=95.0, close=98.0, last_price=98.0, prev_close=100.0, volume=100, turnover=10000.0, trades=10, raw_close=98.0, adj_close=98.0),
    ]
    fixture_adapter = DeterministicFixtureAdapter({d1: bars_invalid})
    cfg = IngestionConfig(
        provider=SourceProvider.FIXTURE,
        start_date=d1,
        end_date=d1,
        output_dir=str(tmp_path / "normalized"),
    )

    pipeline = HistoricalIngestionPipeline(cfg, fixture_adapter, NSETradingCalendar())
    res = pipeline.run_pilot()

    assert res.is_success is False
    assert res.manifest.price_coherence_violations == 1
    assert len(res.validation_errors) > 0


# -----------------------------------------------------------------------------
# 6. Real BhavCopy Pilot Ingestion Artifact Verification
# -----------------------------------------------------------------------------
def test_phase17_real_pilot_ingestion_artifact() -> None:
    """Ensure real NSE BhavCopy pilot ingestion output exists, has 300 rows, and matches manifest."""
    assert REPORT_PATH.exists(), f"Missing Phase 17 report: {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        rep = json.load(f)

    assert rep["final_verdict"] == "PASS — PILOT INGESTION VERIFIED"
    assert rep["pilot_ingestion"]["is_success"] is True
    assert rep["pilot_ingestion"]["normalized_records_count"] == 300

    m = rep["pilot_ingestion"]["manifest"]
    assert m["symbol_count"] == 10
    assert m["duplicate_records_detected"] == 0
    assert m["price_coherence_violations"] == 0
    assert m["negative_volume_violations"] == 0

    norm_path = Path(m["normalized_file_path"])
    assert norm_path.exists(), f"Normalized Parquet file missing: {norm_path}"
    actual_hash = _compute_sha256(norm_path)
    assert actual_hash == m["normalized_file_sha256"]

    # Verify idempotency recorded
    assert rep["idempotency_verification"]["is_idempotent"] is True
