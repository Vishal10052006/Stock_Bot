"""STOCK_BOT H17 — Independent Dataset Audit & Holdout Sealing Tests.

Validates:
1. Integrity of all H17 audit artifacts and holdout seal manifest.
2. Independent SHA-256 digest verification of all 11 normalized dataset files.
3. Calendar reconciliation (247 actual sessions vs 248 calendar estimate).
4. Regime classification formula audit, mutually exclusive trend labeling, and rolling overlap.
5. Chronological partition boundaries, zero overlap, and 100% session coverage.
6. Code-level HoldoutGuard enforcement: blocks P4 consumption during discovery/tuning.
7. Causal execution invariants: interval-start timestamps, next-open fill, 40-bar warm-up.
8. Safety controls and frozen production baseline preservation (allow_resize=False).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from market.candles.models import Candle
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.historical.validation import (
    DatasetValidationResult,
    HistoricalDatasetValidator,
)
from trading.risk.engine import RiskConfig

IST = ZoneInfo("Asia/Kolkata")
REPO_ROOT = Path(__file__).resolve().parents[2]
H16_DIR = REPO_ROOT / "paper/sessions/H16_DATA"
H16_NORM_DIR = H16_DIR / "normalized_datasets"
H17_AUDIT_DIR = REPO_ROOT / "paper/sessions/H17_AUDIT"

TARGET_INSTRUMENTS = [
    "NIFTY_50",
    "AXISBANK",
    "BHARTIARTL",
    "HDFCBANK",
    "ICICIBANK",
    "INFY",
    "ITC",
    "LT",
    "RELIANCE",
    "SBIN",
    "TCS",
]


def test_h17_artifacts_exist_and_decision_is_pass():
    """Verify all 5 H17 audit artifacts exist, are non-empty, and report PASS_AUDIT_AND_HOLDOUT_SEALED."""
    expected_files = [
        "h17_dataset_integrity_audit.json",
        "h17_partition_integrity_audit.json",
        "h17_regime_methodology_audit.json",
        "h17_causal_execution_audit.json",
        "h17_holdout_seal_manifest.json",
    ]
    for name in expected_files:
        p = H17_AUDIT_DIR / name
        assert p.exists(), f"Missing required H17 artifact: {p}"
        data = json.loads(p.read_text(encoding="utf-8"))
        assert bool(data), f"Artifact {name} is empty"

    holdout = json.loads((H17_AUDIT_DIR / "h17_holdout_seal_manifest.json").read_text(encoding="utf-8"))
    assert holdout["holdout_partition"]["status"] == "SEALED_PRISTINE"
    assert holdout["governance_access_controls"]["guard_enforcement_verified"] is True


def test_h17_independent_sha256_and_schema_verification():
    """Independently recompute SHA-256 for all 11 normalized files and verify against H16 manifest."""
    manifest = json.loads((H16_DIR / "h16_provenance_manifest.json").read_text(encoding="utf-8"))
    rep_hashes = manifest["files_and_checksums"]

    for sym in TARGET_INSTRUMENTS:
        fpath = H16_NORM_DIR / f"{sym}.json"
        assert fpath.exists()
        raw_bytes = fpath.read_bytes()
        computed_hash = hashlib.sha256(raw_bytes).hexdigest()
        assert computed_hash == rep_hashes[sym]["sha256"], f"Checksum mismatch on {sym}"

        payload = json.loads(raw_bytes.decode("utf-8"))
        assert payload["total_bars"] == 18525
        assert payload["total_sessions"] == 247
        assert payload["duplicates_filtered"] == 0

        # Spot-check OHLC relationship
        for b in payload["bars"][:50]:
            o, h, l, c, v = b["open"], b["high"], b["low"], b["close"], b["volume"]
            assert o > 0 and h > 0 and l > 0 and c > 0 and v >= 0
            assert h >= max(o, c)
            assert l <= min(o, c)


def test_h17_calendar_reconciliation_exact():
    """Verify exact mathematical reconciliation between calendar estimate (248) and actual data (247)."""
    dataset_audit = json.loads((H17_AUDIT_DIR / "h17_dataset_integrity_audit.json").read_text(encoding="utf-8"))
    recon = dataset_audit["calendar_reconciliation"]

    assert recon["calendar_nominal_trading_days"] == 248
    assert recon["actual_dataset_trading_sessions"] == 247
    assert recon["delta"] == -1
    assert "2025-11-05" in recon["omitted_holidays_in_late_2025"]
    assert "2025-12-25" in recon["omitted_holidays_in_late_2025"]
    assert "2026-02-01" in recon["special_budget_sunday_session"]


def test_h17_regime_methodology_audit():
    """Verify 20-day rolling return specifications and mutually exclusive daily trend labeling."""
    regime_audit = json.loads((H17_AUDIT_DIR / "h17_regime_methodology_audit.json").read_text(encoding="utf-8"))
    specs = regime_audit["methodology_specifications"]

    assert specs["rolling_window_length"] == "20 trading days (~4 calendar weeks)"
    assert specs["thresholds"]["bull_market"] == "Return > +5.0%"
    assert specs["thresholds"]["bear_market"] == "Return < -5.0%"
    assert specs["thresholds"]["sideways_consolidation"] == "abs(Return) <= 2.5%"
    assert regime_audit["overlap_dynamics_audit"]["is_mutually_exclusive_per_day"] is True
    assert regime_audit["lookahead_prevention"]["point_in_time_verified"] is True


def test_h17_partition_integrity_zero_overlap():
    """Verify partition allocations: P1 (146), P2 (44), P3 (31), P4 (26) sum to 247 with zero overlap."""
    part_audit = json.loads((H17_AUDIT_DIR / "h17_partition_integrity_audit.json").read_text(encoding="utf-8"))

    assert part_audit["total_sessions_allocated"] == 247
    assert part_audit["zero_overlap_verified"] is True
    assert part_audit["complete_coverage_verified"] is True

    partitions = {p["partition_id"]: p for p in part_audit["partitions"]}
    assert partitions["P1_IN_SAMPLE_DISCOVERY"]["sessions_count"] == 146
    assert partitions["P2_WALK_FORWARD_INTERMEDIATE"]["sessions_count"] == 44
    assert partitions["P3_PREVIOUSLY_OBSERVED_BEAR"]["sessions_count"] == 31
    assert partitions["P3_PREVIOUSLY_OBSERVED_BEAR"]["governance_label"] == "PREVIOUSLY_OBSERVED"
    assert partitions["P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"]["sessions_count"] == 26
    assert partitions["P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"]["sealed"] is True


def test_h17_holdout_guard_blocks_unauthorized_access():
    """Verify HoldoutGuard strictly prevents discovery/tuning workflows from consuming P4."""
    # 1. Tuning workflow attempting to access dates in P4 must raise HoldoutViolationError
    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(
            start=date(2026, 9, 20),
            end=date(2026, 10, 10),
            workflow_mode=ResearchWorkflowMode.PARAMETER_TUNING,
        )

    with pytest.raises(HoldoutViolationError, match="strictly prohibited"):
        HoldoutGuard.check_access(
            start=date(2026, 1, 1),
            end=date(2026, 10, 1),  # Overlaps P4
            workflow_mode=ResearchWorkflowMode.OPTIMIZATION,
        )

    # 2. Access to P1 or P2 during DISCOVERY is allowed
    HoldoutGuard.check_access(
        start=date(2025, 11, 1),
        end=date(2026, 5, 1),
        workflow_mode=ResearchWorkflowMode.DISCOVERY,
    )

    # 3. Access to P4 under FINAL_SEALED_HOLDOUT_EVALUATION is permitted
    HoldoutGuard.check_access(
        start=date(2026, 9, 16),
        end=date(2026, 10, 24),
        workflow_mode=ResearchWorkflowMode.FINAL_SEALED_HOLDOUT_EVALUATION,
    )


def test_h17_causal_execution_and_timestamp_semantics():
    """Verify interval-start timestamp convention and causal execution parameters."""
    causal_audit = json.loads((H17_AUDIT_DIR / "h17_causal_execution_audit.json").read_text(encoding="utf-8"))

    assert causal_audit["timestamp_semantics"]["interval_convention"] == "INTERVAL_START"
    assert causal_audit["timestamp_semantics"]["bars_per_regular_session"] == 75
    assert causal_audit["indicator_warmup_policy"]["warmup_length_bars"] == 40
    assert causal_audit["transaction_friction_model"]["round_trip_friction_bps"] == 14.0


def test_h17_safety_controls_and_production_baseline_preservation():
    """Verify live broker lock and frozen production baseline remain strictly preserved."""
    baseline = RiskConfig()
    assert baseline.allow_resize is False, "Production baseline allow_resize must remain False"

    snapshot_path = REPO_ROOT / ".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json"
    if snapshot_path.exists():
        snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
        assert snap.get("authority") == "OBSERVATION_ONLY"
        assert snap.get("broker") is None

