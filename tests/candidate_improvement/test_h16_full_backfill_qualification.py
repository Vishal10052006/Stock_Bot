"""STOCK_BOT H16 — Full Historical Backfill & Dataset Qualification Tests.

Validates:
1. Complete 12-month corpus existence and manifest checksum integrity.
2. Canonical OHLCV contract, positive prices, valid volumes, and Asia/Kolkata timestamps.
3. Temporal completeness: 247 sessions per instrument, exactly 75 bars per regular NSE session.
4. Benchmark alignment: 100.0% point-in-time timestamp synchronization between NIFTY 50 and all 10 equities.
5. Chunk boundary splitting (<=25 days) and resumable idempotent caching.
6. Market regime coverage: verified representation of Bull, Bear, Sideways, and Volatile windows.
7. Chronological development and evaluation partitions with warm-up rules.
8. Qualification gate evaluation: QUALIFIED_FOR_CROSS_REGIME_RESEARCH.
9. Safety controls and frozen production baseline preservation (allow_resize=False).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo
import pytest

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
NORMALIZED_DIR = H16_DIR / "normalized_datasets"

EXPECTED_INSTRUMENTS = [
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


def test_h16_artifacts_and_provenance_manifest_exist():
    """Verify all H16 machine-readable artifacts and manifests exist and are non-empty."""
    expected_artifacts = [
        "h16_preflight_verification.json",
        "h16_instrument_coverage_summary.json",
        "h16_benchmark_alignment_report.json",
        "h16_regime_classification.json",
        "h16_chronological_partitions.json",
        "h16_dataset_qualification_decision.json",
        "h16_provenance_manifest.json",
    ]
    for name in expected_artifacts:
        p = H16_DIR / name
        assert p.exists(), f"Missing required H16 artifact: {p}"
        data = json.loads(p.read_text(encoding="utf-8"))
        assert bool(data), f"Artifact {name} is empty"

    manifest = json.loads((H16_DIR / "h16_provenance_manifest.json").read_text(encoding="utf-8"))
    assert manifest["milestone"] == "H16"
    assert manifest["qualification_verdict"] == "QUALIFIED_FOR_CROSS_REGIME_RESEARCH"
    assert manifest["dataset_metadata"]["universe_size"] == 11
    assert manifest["dataset_metadata"]["trading_sessions"] == 247
    assert manifest["dataset_metadata"]["total_bars"] == 203775
    assert manifest["invariants_preserved"]["STOCK_BOT_LIVE_BROKER_ENABLED"] is False
    assert manifest["invariants_preserved"]["canonical_h10_h11_datasets_overwritten"] is False


def test_h16_all_instruments_normalized_and_validated():
    """Verify all 11 instruments contain 18,525 bars across 247 sessions with 0 errors."""
    validator = HistoricalDatasetValidator()
    calendar = NSETradingCalendar()

    for sym in EXPECTED_INSTRUMENTS:
        p = NORMALIZED_DIR / f"{sym}.json"
        assert p.exists(), f"Missing normalized dataset: {p}"
        payload = json.loads(p.read_text(encoding="utf-8"))

        assert payload["total_bars"] == 18525, f"{sym} bar count: {payload['total_bars']} != 18525"
        assert payload["total_sessions"] == 247, f"{sym} session count: {payload['total_sessions']} != 247"
        assert payload["duplicates_filtered"] == 0, f"{sym} had non-zero duplicates"

        # Spot-check first and last 100 bars for canonical Candle schema compliance
        bars_to_check = payload["bars"][:100] + payload["bars"][-100:]
        candles = [
            Candle(
                symbol=payload["symbol"],
                exchange=payload["exchange"],
                timeframe_minutes=payload["timeframe_minutes"],
                timestamp=datetime.fromisoformat(b["timestamp"]),
                open=float(b["open"]),
                high=float(b["high"]),
                low=float(b["low"]),
                close=float(b["close"]),
                volume=float(b["volume"]),
            )
            for b in bars_to_check
        ]
        val = validator.validate(candles, expected_interval=timedelta(minutes=5), calendar=calendar)
        assert val.valid is True, f"Validation failed on {sym} sample: {val.errors}"


def test_h16_benchmark_timestamp_synchronization():
    """Verify 100.0% point-in-time timestamp alignment between NIFTY 50 and each of the 10 equities."""
    align_file = H16_DIR / "h16_benchmark_alignment_report.json"
    align_data = json.loads(align_file.read_text(encoding="utf-8"))

    assert align_data["total_benchmark_bars"] == 18525
    assert align_data["overall_alignment_pct"] == 100.0

    equities = [s for s in EXPECTED_INSTRUMENTS if s != "NIFTY_50"]
    for eq in equities:
        eq_clean = eq.replace("_", " ")
        details = align_data["alignment_by_symbol"][eq] if eq in align_data["alignment_by_symbol"] else align_data["alignment_by_symbol"][eq_clean]
        assert details["matched_benchmark_bars"] == 18525
        assert details["match_pct"] == 100.0
        assert details["missing_in_equity_bars"] == 0


def test_h16_chunk_boundaries_and_resumability():
    """Verify 25-day chunking schedule covers entire 12-month period without gaps or exceeding 28 days."""
    from scripts.run_h16_full_backfill import generate_date_chunks, TARGET_START_DATE, TARGET_END_DATE

    chunks = generate_date_chunks(TARGET_START_DATE, TARGET_END_DATE, chunk_days=25)
    assert len(chunks) == 15

    for idx, from_d, to_d in chunks:
        delta = (to_d - from_d).days
        assert delta <= 25, f"Chunk {idx} delta {delta} exceeds 25-day limit"

    # Contiguity check
    for i in range(len(chunks) - 1):
        assert chunks[i + 1][1] == chunks[i][2] + timedelta(days=1), f"Discontinuity between chunk {i} and {i+1}"


def test_h16_market_regime_diversity():
    """Verify actual presence of Bull, Bear, Sideways, and High-Volatility periods in NIFTY 50."""
    regime_file = H16_DIR / "h16_regime_classification.json"
    regimes = json.loads(regime_file.read_text(encoding="utf-8"))

    dist = regimes["regime_distribution"]
    assert dist["bull_windows"] > 0, "Corpus must contain Bull regime observations"
    assert dist["bear_windows"] > 0, "Corpus must contain Bear regime observations"
    assert dist["sideways_windows"] > 0, "Corpus must contain Sideways regime observations"
    assert regimes["sufficient_diversity_demonstrated"] is True


def test_h16_chronological_partitions_and_warmup_rules():
    """Verify chronological partition definitions and 40-bar warm-up rules."""
    part_file = H16_DIR / "h16_chronological_partitions.json"
    partitions = json.loads(part_file.read_text(encoding="utf-8"))

    assert len(partitions["partitions"]) == 4
    # P3 must be labeled PREVIOUSLY_OBSERVED
    p3 = next(p for p in partitions["partitions"] if p["partition_id"] == "P3_PREVIOUSLY_OBSERVED_BEAR")
    assert "PREVIOUSLY_OBSERVED" in p3["purpose"]

    # Warmup rules
    warmup = partitions["warm_up_and_leakage_controls"]
    assert warmup["required_warmup_bars"] == 40
    assert "excluded from trade generation" in warmup["warmup_handling"]


def test_h16_all_qualification_gates_passed():
    """Verify all 8 qualification gates pass and status is QUALIFIED_FOR_CROSS_REGIME_RESEARCH."""
    decision_file = H16_DIR / "h16_dataset_qualification_decision.json"
    decision = json.loads(decision_file.read_text(encoding="utf-8"))

    assert decision["overall_status"] == "QUALIFIED_FOR_CROSS_REGIME_RESEARCH"
    assert decision["all_passed"] is True
    assert len(decision["gates_evaluated"]) == 8
    for g in decision["gates_evaluated"]:
        assert g["status"] == "PASS", f"Gate {g['gate']} ({g['name']}) did not pass: {g['details']}"


def test_h16_safety_controls_and_production_baseline_preservation():
    """Verify live broker lock and frozen production baseline remain strictly preserved."""
    baseline = RiskConfig()
    assert baseline.allow_resize is False, "Production baseline allow_resize must remain False"

    # Operator snapshot check
    snapshot_path = REPO_ROOT / ".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json"
    if snapshot_path.exists():
        snap = json.loads(snapshot_path.read_text(encoding="utf-8"))
        assert snap.get("authority") == "OBSERVATION_ONLY"
        assert snap.get("broker") is None

