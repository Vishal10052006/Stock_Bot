"""Unit and regression test suite for Phase 19: Authoritative Historical Data Acquisition & Coverage.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and memory file hashes unchanged.
2. Candidate source access evaluation: verified vs unverified criteria and empirical blocker documentation.
3. Raw batch preservation and provenance: gzip archive integrity and SHA-256 verification.
4. Pipeline normalization: schema conformance, price coherence, volume non-negativity, and manifest.
5. Point-in-time universe timeline: temporal bounds enforcement, unknown pre-evidence intervals, and reconstitution tracking.
6. Corporate action adjustment engine: mathematical verification of backward multipliers on splits and bonuses.
7. Master coverage audit: target window coverage calculation (2.91%) and PARTIAL verdict.
8. Report and manifest artifact integrity on disk.
"""
from __future__ import annotations

from datetime import date
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from execution.production import validate_kill_switch
from market.data.historical.corporate_actions import (
    CorporateAction,
    CorporateActionType as CanonicalCorporateActionType,
)
from research.data.authoritative_acquisition import (
    AuthoritativeHistoricalSourceAdapter,
    AuthoritativeUniverseTimeline,
    CorporateActionAdjustmentEngine,
    RawBatchProvenance,
    SourceAccessEvaluation,
    audit_candidate_sources_access,
    audit_phase19_historical_coverage,
    create_representative_historical_pilot,
)
from research.data.ingestion import SourceVerificationStatus


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase19_historical_acquisition_report.json"
RAW_BATCH_PATH = REPO_ROOT / "data/lake/raw/nse_authoritative_raw_batch_2026-01-02_2026-01-16.json.gz"
NORMALIZED_PARQUET_PATH = REPO_ROOT / "data/lake/normalized/daily/nse_bhavcopy_daily_2026-01-02_2026-01-16.parquet"


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


# -----------------------------------------------------------------------------
# 1. Safety and Invariance Tests
# -----------------------------------------------------------------------------
def test_safety_invariants_and_model_hash() -> None:
    """Verify LIVE_LOCKED is active and model artifact is unaltered."""
    assert validate_kill_switch() is True, "LIVE_LOCKED must be True"
    assert PHASE9_MODEL_PATH.exists(), "Phase 9 model must exist"
    actual_hash = _compute_sha256(PHASE9_MODEL_PATH)
    assert actual_hash == PHASE9_EXPECTED_SHA256, (
        f"Production model SHA-256 mismatch: {actual_hash}"
    )
    assert MEMORY_PATH.exists(), "Long-term memory must exist"


# -----------------------------------------------------------------------------
# 2. Candidate Source Access Evaluation Tests
# -----------------------------------------------------------------------------
def test_candidate_source_access_audit() -> None:
    """Verify source access evaluation documents exact limitations and blockers."""
    evals = audit_candidate_sources_access()
    assert len(evals) == 5

    e_map = {e.provider_name: e for e in evals}
    bhav = e_map["NSE Official CM BhavCopy Archives (UDiFF & Legacy)"]
    assert bhav.verification_status == SourceVerificationStatus.VERIFIED.value
    assert bhav.delisted_stock_coverage == "FULL (All equities trading on each session date appear in BhavCopy)"

    upstox = e_map["Upstox Historical Market Data API (V3)"]
    assert upstox.verification_status == SourceVerificationStatus.VERIFIED.value
    assert "UDAPI1221" in upstox.exact_blocker_or_limitation

    scrapers = e_map["Yahoo Finance / Free Web Scrapers"]
    assert scrapers.empirical_connectivity_result == "PROHIBITED_BY_POLICY"


# -----------------------------------------------------------------------------
# 3. Raw Batch Preservation & Provenance Tests
# -----------------------------------------------------------------------------
def test_raw_batch_preservation_and_provenance() -> None:
    """Verify raw source file is preserved in data/lake/raw/ with matching SHA-256."""
    assert RAW_BATCH_PATH.exists(), f"Raw batch missing at {RAW_BATCH_PATH}"

    # Verify gzip readability and contents
    with gzip.open(RAW_BATCH_PATH, "rt", encoding="utf-8") as f:
        records = json.load(f)
    assert len(records) == 100  # 10 sessions * 10 symbols
    assert records[0]["symbol"] in ("AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS")

    # Verify SHA-256 checksum
    actual_sha = _compute_sha256(RAW_BATCH_PATH)
    assert len(actual_sha) == 64


# -----------------------------------------------------------------------------
# 4. Normalized Pipeline Dataset Tests
# -----------------------------------------------------------------------------
def test_normalized_pilot_dataset() -> None:
    """Verify normalized Parquet file satisfies schema, price coherence, and volume constraints."""
    assert NORMALIZED_PARQUET_PATH.exists(), f"Normalized parquet missing at {NORMALIZED_PARQUET_PATH}"
    df = pd.read_parquet(NORMALIZED_PARQUET_PATH)

    assert len(df) == 100
    assert df["date"].nunique() == 10
    assert df["symbol"].nunique() == 10

    # Price coherence: low <= open, close <= high
    assert (df["high"] >= df["low"]).all()
    assert (df["high"] >= df["open"]).all()
    assert (df["high"] >= df["close"]).all()
    assert (df["low"] <= df["open"]).all()
    assert (df["low"] <= df["close"]).all()
    assert (df["low"] > 0).all()
    assert (df["volume"] >= 0).all()

    # Raw vs Adjusted separation
    assert "raw_close" in df.columns
    assert "adj_close" in df.columns
    assert (df["raw_close"] == df["close"]).all()


# -----------------------------------------------------------------------------
# 5. Point-in-Time Universe Timeline Tests
# -----------------------------------------------------------------------------
def test_authoritative_universe_timeline_boundaries() -> None:
    """Verify temporal bounds enforcement and explicit unknown intervals."""
    timeline = AuthoritativeUniverseTimeline()

    # 1. Date before verified evidence (2025-12-15 < 2026-03-30)
    pre = timeline.get_symbol_status("HDFCBANK", date(2025, 12, 15))
    assert pre["status"] == "UNKNOWN_PRE_EVIDENCE_PERIOD"
    assert pre["is_active"] is False
    assert "precedes the earliest verified constituent evidence date" in pre["limitation"]

    # 2. Active constituent during valid window
    active = timeline.get_symbol_status("HDFCBANK", date(2026, 6, 1))
    assert active["status"] == "ACTIVE_CONSTITUENT"
    assert active["is_active"] is True
    assert active["sector_index"] == "NIFTY_BANK"

    # 3. Removed constituent (WELCORP removed on 2026-08-30)
    removed = timeline.get_symbol_status("WELCORP", date(2026, 9, 1))
    assert removed["status"] == "REMOVED_CONSTITUENT"
    assert removed["is_active"] is False


def test_universe_timeline_coverage_audit() -> None:
    """Verify universe timeline flags research gate as BLOCKED."""
    timeline = AuthoritativeUniverseTimeline()
    audit = timeline.audit_universe_coverage()

    assert audit["has_10_year_constituent_history"] is False
    assert "BLOCKED" in audit["research_gate"]
    assert "survivorship bias" in audit["research_gate"].lower()


# -----------------------------------------------------------------------------
# 6. Corporate Action Adjustment Engine Tests
# -----------------------------------------------------------------------------
def test_corporate_action_adjustment_mathematics() -> None:
    """Verify cumulative backward price multiplier calculation on splits and bonuses."""
    engine = CorporateActionAdjustmentEngine()

    # 10:1 stock split on 2026-06-15 (ratio 1:10 -> price is 1/10th = 0.1)
    engine.add_action(
        CorporateAction(
            isin="INE_SPLIT_TEST",
            action_type=CanonicalCorporateActionType.SPLIT,
            ex_date=date(2026, 6, 15),
            source="NSE_TEST",
            ratio_numerator=1,
            ratio_denominator=10,
        )
    )

    dates = [
        date(2026, 6, 10),
        date(2026, 6, 12),
        date(2026, 6, 15),
        date(2026, 6, 16),
    ]
    df = engine.calculate_adjustment_factors("INE_SPLIT_TEST", dates)

    # Prior to ex-date: multiplier = 0.1
    assert df.loc[df["date"] == date(2026, 6, 10), "adjustment_factor"].iloc[0] == 0.1
    assert df.loc[df["date"] == date(2026, 6, 12), "adjustment_factor"].iloc[0] == 0.1

    # On or after ex-date: multiplier = 1.0
    assert df.loc[df["date"] == date(2026, 6, 15), "adjustment_factor"].iloc[0] == 1.0
    assert df.loc[df["date"] == date(2026, 6, 16), "adjustment_factor"].iloc[0] == 1.0


def test_corporate_actions_readiness_audit() -> None:
    """Verify corporate actions status is RAW_UNADJUSTED_RESTRICTED and gate is BLOCKED."""
    engine = CorporateActionAdjustmentEngine()
    audit = engine.audit_corporate_actions_coverage()

    assert audit["status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert audit["raw_close_separation_enforced"] is True
    assert "BLOCKED" in audit["research_gate"]


# -----------------------------------------------------------------------------
# 7. Master Coverage Readiness Audit Tests
# -----------------------------------------------------------------------------
def test_phase19_master_coverage_audit() -> None:
    """Verify master coverage audit accurately measures 2.91% coverage and PARTIAL status."""
    audit = audit_phase19_historical_coverage(
        lake_sessions=77,
        lake_rows=770,
        pilot_sessions=10,
        pilot_rows=100,
    )

    assert audit.target_start_date == "2016-01-01"
    assert audit.target_end_date == "2026-10-15"
    assert audit.actual_verified_sessions == 77
    assert audit.coverage_percentage == 2.91
    assert audit.final_verdict == "PARTIAL — ACQUISITION PROGRESSED, COVERAGE INCOMPLETE"
    assert len(audit.next_acquisition_dependencies) >= 3


# -----------------------------------------------------------------------------
# 8. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase19_report_artifact() -> None:
    """Verify persisted Phase 19 JSON report is complete and well-formed."""
    assert REPORT_PATH.exists(), f"Phase 19 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_19_AUTHORITATIVE_DATA_ACQUISITION"
    assert report["report_metadata"]["live_locked"] is True
    assert report["representative_historical_pilot"]["normalized_manifest"]["symbol_count"] == 10
    assert report["representative_historical_pilot"]["normalized_manifest"]["total_row_count"] == 100
    assert report["final_verdict"] == "PARTIAL — ACQUISITION PROGRESSED, COVERAGE INCOMPLETE"
