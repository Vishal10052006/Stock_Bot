"""Unit and regression test suite for Phase 20: Official Historical Archive Recovery & Coverage Closure.

Validates:
1. Safety invariants: LIVE_LOCKED=True, model and memory file hashes unchanged.
2. Format transition boundary: verifies circular reference and 2024-06-08 format boundary.
3. Dual-format normalization: verifies Legacy CM format and UDiFF format both map into canonical NormalizedDailyBar.
4. Unified adapter routing: verifies automatic dispatch to legacy vs UDiFF adapters based on session date.
5. Point-in-time index reconstitution: verifies announcement vs effective date tracking and survivorship bias prevention.
6. Corporate action restriction: verifies raw price immutability and RAW_UNADJUSTED_RESTRICTED status.
7. Master historical archive ledger: evaluates 2016-2026 sessions and verifies PARTIAL verdict.
8. Artifact integrity: verifies raw archives in data/lake/raw/ and JSON report on disk.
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
from market.data.historical.nse_calendar import NSETradingCalendar
from research.data.archive_recovery import (
    AuthoritativeReconstitutionTracker,
    BhavcopyFormat,
    FORMAT_TRANSITION_DATE,
    HistoricalArchiveLedger,
    IndexReconstitutionRecord,
    NSELegacyBhavcopyAdapter,
    UnifiedNSEBhavcopyAdapter,
    create_and_verify_legacy_sample_archive,
)
from research.data.authoritative_acquisition import (
    CorporateActionAdjustmentEngine,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
PHASE9_MODEL_PATH = REPO_ROOT / "data/models/phase9/phase9_logistic_v1.pkl"
PHASE9_EXPECTED_SHA256 = "2e61b7716570e0455959791bf473947f4fefa67325fb6f4230e2ca13edbf0c32"
MEMORY_PATH = REPO_ROOT / "memory/long_term_memory.json"
REPORT_PATH = REPO_ROOT / "data/research/phase20_archive_recovery_report.json"
RAW_LAKE_DIR = REPO_ROOT / "data/lake/raw"
LEGACY_SAMPLE_ZIP = RAW_LAKE_DIR / "cm07JUN2024bhav.csv.zip"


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
# 2. Format Transition Boundary Tests
# -----------------------------------------------------------------------------
def test_format_transition_boundary() -> None:
    """Verify format transition date conforms to official NSE circular NSE/CMTR/62387."""
    assert FORMAT_TRANSITION_DATE == date(2024, 6, 8)
    assert BhavcopyFormat.LEGACY_CM.value == "LEGACY_CM"
    assert BhavcopyFormat.UDIFF_CM.value == "UDIFF_CM"


# -----------------------------------------------------------------------------
# 3. Legacy BhavCopy Parsing & Normalization Tests
# -----------------------------------------------------------------------------
def test_legacy_sample_archive_normalization() -> None:
    """Verify legacy cm<DD><MMM><YYYY>bhav.csv.zip normalizes into canonical NormalizedDailyBar."""
    assert LEGACY_SAMPLE_ZIP.exists(), f"Legacy sample zip missing at {LEGACY_SAMPLE_ZIP}"

    adapter = NSELegacyBhavcopyAdapter(archive_dir=RAW_LAKE_DIR)
    records, raw_sha = adapter.fetch_records_for_date(date(2024, 6, 7))

    assert len(records) == 10
    assert raw_sha is not None
    assert len(raw_sha) == 64

    # Check first record structure
    first = records[0]
    assert first.date == date(2024, 6, 7)
    assert first.symbol in ("AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY", "ITC", "LT", "RELIANCE", "SBIN", "TCS")
    assert first.isin.startswith("INE")
    assert first.high >= first.low
    assert first.high >= first.open
    assert first.high >= first.close
    assert first.low <= first.open
    assert first.low <= first.close
    assert first.low > 0
    assert first.volume > 0
    assert first.raw_close == first.close
    assert first.adjustment_factor == 1.0


# -----------------------------------------------------------------------------
# 4. Unified Adapter Routing Tests
# -----------------------------------------------------------------------------
def test_unified_adapter_routing() -> None:
    """Verify UnifiedNSEBhavcopyAdapter routes to Legacy before 2024-06-08 and UDiFF after."""
    unified = UnifiedNSEBhavcopyAdapter(
        udiff_dir="data/reference/nse/bhavcopy",
        legacy_dir=RAW_LAKE_DIR,
    )

    # 2024-06-07 should route to legacy adapter (returns 10 records from sample zip)
    legacy_recs, legacy_sha = unified.fetch_records_for_date(date(2024, 6, 7))
    assert len(legacy_recs) == 10

    # 2026-08-03 should route to UDiFF adapter (returns records from official BhavCopy zip)
    udiff_recs, udiff_sha = unified.fetch_records_for_date(
        date(2026, 8, 3),
        symbols=("HDFCBANK", "RELIANCE"),
    )
    assert len(udiff_recs) == 2


# -----------------------------------------------------------------------------
# 5. Point-in-Time Index Reconstitution Tests
# -----------------------------------------------------------------------------
def test_reconstitution_tracker_and_announcement_distinction() -> None:
    """Verify reconstitution records distinguish announcement from effective date."""
    tracker = AuthoritativeReconstitutionTracker()
    metal_records = tracker.get_reconstitutions_for_index("NIFTY_METAL")
    assert len(metal_records) >= 2

    # Check Welspun Corp removal
    welcorp = next(r for r in metal_records if r.symbol == "WELCORP")
    assert welcorp.action == "REMOVAL"
    assert welcorp.announcement_date == date(2026, 8, 10)
    assert welcorp.effective_date == date(2026, 8, 30)
    assert welcorp.announcement_date < welcorp.effective_date  # Must precede effective date

    # Check coverage audit
    audit = tracker.audit_index_membership_coverage()
    assert audit["status"] == "RESTRICTED"
    assert "BLOCKED" in audit["research_gate"]


# -----------------------------------------------------------------------------
# 6. Corporate Action Restriction Tests
# -----------------------------------------------------------------------------
def test_corporate_actions_restriction_audit() -> None:
    """Verify corporate actions maintain RAW_UNADJUSTED_RESTRICTED status."""
    engine = CorporateActionAdjustmentEngine()
    audit = engine.audit_corporate_actions_coverage()
    assert audit["status"] == "RAW_UNADJUSTED_RESTRICTED"
    assert audit["raw_close_separation_enforced"] is True
    assert "BLOCKED" in audit["research_gate"]


# -----------------------------------------------------------------------------
# 7. Master Historical Archive Ledger Tests
# -----------------------------------------------------------------------------
def test_historical_archive_ledger() -> None:
    """Verify session-by-session ledger evaluates 2016-2026 and outputs PARTIAL verdict."""
    calendar = NSETradingCalendar()
    ledger = HistoricalArchiveLedger(calendar=calendar)
    report = ledger.build_ledger()

    assert report["total_expected_exchange_sessions"] > 2600
    assert report["total_acquired_sessions"] >= 77
    assert report["overall_coverage_pct"] < 100.0  # Coverage is still incomplete (< 100%)
    assert report["final_status"] == "PARTIAL — ARCHIVE RECOVERY PROGRESSED, COVERAGE INCOMPLETE"
    assert len(report["unresolved_blockers"]) == 4


# -----------------------------------------------------------------------------
# 8. Report Artifact Integrity Tests
# -----------------------------------------------------------------------------
def test_phase20_report_artifact() -> None:
    """Verify persisted Phase 20 JSON report on disk."""
    assert REPORT_PATH.exists(), f"Phase 20 report missing at {REPORT_PATH}"
    with REPORT_PATH.open("r", encoding="utf-8") as f:
        report = json.load(f)

    assert report["report_metadata"]["phase"] == "PHASE_20_OFFICIAL_ARCHIVE_RECOVERY_AND_CLOSURE"
    assert report["report_metadata"]["live_locked"] is True
    assert report["nse_format_transition_analysis"]["transition_effective_date"] == "2024-06-08"
    assert report["final_verdict"] == "PARTIAL — ARCHIVE RECOVERY PROGRESSED, COVERAGE INCOMPLETE"
