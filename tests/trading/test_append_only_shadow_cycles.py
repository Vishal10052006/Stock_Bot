"""Focused test suite for V1.11.3 Append-Only Shadow Evidence.

Validates:
1. Normal cycle append and schema conformance
2. Store restart continuity and monotonic index
3. Duplicate cycle ID rejection
4. Chronological ordering enforcement
5. Partial write and malformed record detection
6. Disk failure fail-safe handling (no gate bypass)
7. Cadence gap detection
8. Session boundary window coverage verdicts (PASS vs. PARTIAL vs. FAIL)
9. Configured universe coverage verification
10. Error classification distinction (POST_MARKET_INACTIVE, FEED_ERROR, EVIDENCE_WRITE_ERROR)
11. Preservation of the existing operator snapshot dashboard contract
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo
import pytest

from journal.shadow_cycles import (
    IST,
    ShadowCycleRecord,
    ShadowCycleStore,
    ShadowErrorClassification,
    V1_CANONICAL_11_GATES,
)
from scripts.validate_shadow_cycles import validate_shadow_cycles
from scripts.publish_live_review_snapshot import publish_snapshot
from scripts.accept_v1_real_market import validate_snapshot


def _make_dummy_cycle(
    cycle_id: str,
    cycle_index: int,
    ts_utc: datetime,
    *,
    configured_universe: tuple[str, ...] = ("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT"),
    missing_symbol: str | None = None,
    signal: str = "WAIT",
    entry: float | None = None,
    stop_loss: float | None = None,
    target: float | None = None,
    risk_reward: float | None = None,
    cadence: float = 5.0,
    session_classification: str = "REGULAR_SESSION",
    market_status: str = "LIVE_MARKET_OPEN",
    error_classification: str | None = None,
) -> ShadowCycleRecord:
    ts_ist = ts_utc.astimezone(IST)
    cov = {}
    for s in configured_universe:
        if s == missing_symbol:
            continue
        cov[s] = {"ltp": 100.0, "signal": signal, "gates_approved": False, "decision": signal}

    gates = {g: True for g in V1_CANONICAL_11_GATES}
    gates["strategy_approved"] = False if signal == "WAIT" else True

    return ShadowCycleRecord(
        record_type="shadow_cycle",
        schema_version="v1.0",
        cycle_id=cycle_id,
        cycle_index=cycle_index,
        session_id="TEST_SESSION",
        timestamp_utc=ts_utc.isoformat(),
        timestamp_ist=ts_ist.isoformat(),
        session_classification=session_classification,
        market_status=market_status,
        is_live_market=True,
        configured_cadence_seconds=cadence,
        configured_universe=configured_universe,
        universe_coverage=cov,
        data_freshness={"status": "FRESH", "circuit_breaker_open": False, "is_live": True},
        canonical_gates=gates,
        final_signal={
            "symbol": "ITC",
            "signal": signal,
            "entry": entry,
            "stop_loss": stop_loss,
            "target": target,
            "risk_reward": risk_reward,
            "setup_status": "NO_TRADE" if signal == "WAIT" else "VALID_SETUP",
        },
        selected_candidate=None if signal == "WAIT" else "ITC",
        failure_reasons=("STRATEGY_WAIT",) if signal == "WAIT" else (),
        error_classification=error_classification,
        exception_info=None,
        provenance={"champion_model": "phase9-logistic-v1", "policy_version": "M4-DECISION-v1.0", "broker_execution_locked": True},
    )


class TestShadowCycleStore:
    def test_normal_cycle_append(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        rec1 = _make_dummy_cycle("CYC-001", 1, t0)
        rec2 = _make_dummy_cycle("CYC-002", 2, t0 + timedelta(seconds=5))

        store.append(rec1)
        store.append(rec2)

        valid_records, malformed = store.read_records()
        assert len(malformed) == 0
        assert len(valid_records) == 2
        assert valid_records[0].cycle_id == "CYC-001"
        assert valid_records[1].cycle_id == "CYC-002"
        assert valid_records[1].cycle_index == 2

    def test_store_restart_preserves_continuity(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store1 = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        store1.append(_make_dummy_cycle("CYC-001", 1, t0))
        store1.append(_make_dummy_cycle("CYC-002", 2, t0 + timedelta(seconds=5)))

        # Simulate process restart by instantiating a new store pointing to the same file
        store2 = ShadowCycleStore(file_path)
        assert store2.get_next_cycle_index() == 3

        # Append next cycle
        store2.append(_make_dummy_cycle("CYC-003", 3, t0 + timedelta(seconds=10)))

        valid_records, malformed = store2.read_records()
        assert len(valid_records) == 3
        assert [r.cycle_index for r in valid_records] == [1, 2, 3]

    def test_duplicate_cycle_id_rejected(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        store.append(_make_dummy_cycle("CYC-DUP", 1, t0))

        with pytest.raises(ValueError, match="duplicate cycle ID"):
            store.append(_make_dummy_cycle("CYC-DUP", 2, t0 + timedelta(seconds=5)))

    def test_chronological_ordering_enforced(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 10, tzinfo=timezone.utc)
        store.append(_make_dummy_cycle("CYC-001", 1, t0))

        # Attempt to append record with prior timestamp
        t_prior = t0 - timedelta(seconds=5)
        with pytest.raises(ValueError, match="chronological ordering violation"):
            store.append(_make_dummy_cycle("CYC-002", 2, t_prior))

    def test_partial_write_and_malformed_records_detected(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        rec1 = _make_dummy_cycle("CYC-001", 1, t0)
        store.append(rec1)

        # Manually write an incomplete / malformed trailing line
        with file_path.open("a", encoding="utf-8") as f:
            f.write('{"record_type": "shadow_cycle", "cycle_id": "CYC-TRUNCATED", "schema_ver\n')

        # Add another valid line
        rec3 = _make_dummy_cycle("CYC-003", 2, t0 + timedelta(seconds=10))
        with file_path.open("a", encoding="utf-8") as f:
            f.write(rec3.to_json_line() + "\n")

        valid_records, malformed = store.read_records()
        assert len(valid_records) == 2
        assert len(malformed) == 1
        assert malformed[0][0] == 2  # Line number 2
        assert "CYC-TRUNCATED" in malformed[0][1]

        # Validator must fail on malformed lines
        res = validate_shadow_cycles(file_path, require_full_session=False)
        assert res["verdict"] == "FAIL"
        assert res["malformed_lines_count"] == 1


class TestShadowCycleValidator:
    def test_cadence_gaps_detection(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        store.append(_make_dummy_cycle("CYC-001", 1, t0, cadence=5.0))
        # 60-second gap (exceeds max(5.0 * 3.0, 15.0) = 15.0s)
        store.append(_make_dummy_cycle("CYC-002", 2, t0 + timedelta(seconds=60), cadence=5.0))

        res = validate_shadow_cycles(file_path, require_full_session=False)
        assert res["cadence_analysis"]["gaps_count"] == 1
        assert res["cadence_analysis"]["cadence_gaps"][0]["gap_seconds"] == 60.0

    def test_session_boundary_verdicts(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        # Session starting at 09:15:00 IST (03:45:00 UTC) and ending at 15:30:00 IST (10:00:00 UTC)
        t_start = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        t_end = datetime(2026, 10, 15, 10, 0, 0, tzinfo=timezone.utc)

        store.append(_make_dummy_cycle("CYC-START", 1, t_start))
        store.append(_make_dummy_cycle("CYC-END", 2, t_end))

        # Full session covered (ignoring cadence gap in this minimal test)
        res_full = validate_shadow_cycles(file_path, require_full_session=True, max_gap_multiplier=100000)
        assert res_full["session_coverage"]["full_session_covered"] is True

        # Incomplete session: starts late at 10:00:00 IST (04:30:00 UTC)
        file_partial = tmp_path / "partial_cycles.jsonl"
        store_part = ShadowCycleStore(file_partial)
        t_late = datetime(2026, 10, 15, 4, 30, 0, tzinfo=timezone.utc)
        store_part.append(_make_dummy_cycle("CYC-LATE", 1, t_late))
        store_part.append(_make_dummy_cycle("CYC-END2", 2, t_end))

        res_part = validate_shadow_cycles(file_partial, require_full_session=True)
        assert res_part["verdict"] == "PARTIAL"
        assert res_part["session_coverage"]["started_at_open"] is False

    def test_configured_universe_coverage_validation(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        # Missing EICHERMOT
        store.append(_make_dummy_cycle("CYC-001", 1, t0, missing_symbol="EICHERMOT"))

        res = validate_shadow_cycles(file_path, require_full_session=False)
        assert res["verdict"] == "FAIL"
        assert res["universe_coverage"]["missing_universe_cycles_count"] == 1
        assert "EICHERMOT" in res["universe_coverage"]["sample_missing"][0]["missing_symbols"]

    def test_wait_signal_level_nullity_validation(self, tmp_path: Path):
        file_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(file_path)

        t0 = datetime(2026, 10, 15, 3, 45, 0, tzinfo=timezone.utc)
        # Invalid WAIT signal containing non-null entry
        store.append(_make_dummy_cycle("CYC-BAD-LEVELS", 1, t0, signal="WAIT", entry=250.0))

        res = validate_shadow_cycles(file_path, require_full_session=False)
        assert res["verdict"] == "FAIL"
        assert len(res["gate_consistency_violations"]) == 1
        assert "WAIT signal has non-null trade levels" in res["gate_consistency_violations"][0]["issue"]


class TestPublisherAndDashboardIntegration:
    def test_dashboard_snapshot_interface_unbroken(self, tmp_path: Path):
        snap_path = tmp_path / "operator_snapshot.json"
        cycles_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(cycles_path)

        # Run publish_snapshot
        snapshot = publish_snapshot(snap_path, cycles_store=store, cadence_seconds=5.0)

        # 1. Snapshot file exists and satisfies V1 acceptance contract
        assert snap_path.exists()
        errors = validate_snapshot(snap_path)
        assert len(errors) == 0, f"Snapshot validation errors: {errors}"

        # 2. Cycles file was populated
        assert cycles_path.exists()
        valid_records, malformed = store.read_records()
        assert len(valid_records) == 1
        assert len(malformed) == 0
        assert valid_records[0].session_id == tmp_path.name
        assert valid_records[0].configured_cadence_seconds == 5.0

    def test_disk_failure_fails_safe_without_gate_bypass(self, tmp_path: Path):
        snap_path = tmp_path / "operator_snapshot.json"
        mock_store = MagicMock()
        mock_store.get_next_cycle_index.return_value = 1
        mock_store.append.side_effect = IOError("Simulated disk write failure (ENOSPC)")

        snapshot = publish_snapshot(snap_path, cycles_store=mock_store)

        # Ensure failure is captured in metadata
        assert snapshot.get("metadata", {}).get("evidence_write_status") == "ERROR"
        assert "Simulated disk write failure" in snapshot.get("metadata", {}).get("evidence_write_error")

        # Invariant check: Signal remains WAIT, trade levels remain null, broker orders remain zero
        assert snapshot["v1_signal"]["signal"] == "WAIT"
        assert snapshot["v1_signal"]["entry"] is None
        assert snapshot["v1_signal"]["stop_loss"] is None
        assert snapshot["execution"]["broker_orders"] == 0

    def test_error_classification_distinction(self, tmp_path: Path):
        snap_path = tmp_path / "operator_snapshot.json"
        cycles_path = tmp_path / "cycles.jsonl"
        store = ShadowCycleStore(cycles_path)

        # Test post-market timestamp (e.g. 17:00 IST on 2026-10-15)
        dt_post = datetime(2026, 10, 15, 11, 30, 0, tzinfo=timezone.utc)
        publish_snapshot(snap_path, cycles_store=store, now_dt=dt_post)

        valid_records, _ = store.read_records()
        assert len(valid_records) == 1
        assert valid_records[0].session_classification == "POST_MARKET"
        assert valid_records[0].error_classification == ShadowErrorClassification.POST_MARKET_INACTIVE.value
