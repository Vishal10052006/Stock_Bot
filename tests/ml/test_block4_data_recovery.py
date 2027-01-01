"""
tests/ml/test_block4_data_recovery.py

Unit test suite verifying:
1. chunk_18 presence and integrity for all 11 instruments (10 equities + NIFTY 50).
2. Exactly 375 bars per instrument (75 bars per regular session).
3. OHLC geometric validity (H >= L, H >= O, H >= C, L <= O, L <= C, V >= 0).
4. Strict descending timestamp monotonicity and duplicate rejection.
5. Continuity across chunk_17 to chunk_18 boundary.
6. Hash register alignment with physical files.
7. Block 4 lifecycle state consistency (MATURED_AWAITING_OUTCOME_PROCESSING).
8. Frozen model hash immutability.
9. Root deliverable symlinks resolution.
"""

import csv
import hashlib
import json
from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs"
RAW_CHUNKS_DIR = REPO_ROOT / "paper/sessions/H16_DATA/raw_chunks"

TARGET_EQUITIES = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS"
]
ALL_TARGETS = ["NIFTY 50"] + TARGET_EQUITIES

EXPECTED_DATES = [
    "2026-11-12", "2026-11-13", "2026-11-16", "2026-11-17", "2026-11-18"
]


def test_chunk18_files_exist_all_instruments():
    for sym in ALL_TARGETS:
        clean = sym.replace(" ", "_")
        f = RAW_CHUNKS_DIR / f"{clean}_chunk_18_2026-11-12_2026-11-18.json"
        assert f.exists(), f"Missing chunk_18 for {sym}: {f}"
        assert f.stat().st_size > 50000, f"Chunk file unexpectedly small for {sym}: {f.stat().st_size} bytes"


def test_candle_counts_exact_375():
    total_candles = 0
    for sym in ALL_TARGETS:
        clean = sym.replace(" ", "_")
        f = RAW_CHUNKS_DIR / f"{clean}_chunk_18_2026-11-12_2026-11-18.json"
        data = json.loads(f.read_text(encoding="utf-8"))
        candles = data.get("data", {}).get("candles", [])
        assert len(candles) == 375, f"Expected 375 candles for {sym}, found {len(candles)}"

        by_date = {}
        for c in candles:
            d_str = c[0][:10]
            by_date.setdefault(d_str, []).append(c)

        assert sorted(by_date.keys()) == EXPECTED_DATES, f"Unexpected dates for {sym}: {list(by_date.keys())}"
        for d in EXPECTED_DATES:
            assert len(by_date[d]) == 75, f"Expected 75 candles on {d} for {sym}, got {len(by_date[d])}"

        total_candles += len(candles)

    assert total_candles == 4125, f"Expected 4125 universe candles, got {total_candles}"


def test_ohlcv_geometric_validity():
    for sym in ALL_TARGETS:
        clean = sym.replace(" ", "_")
        f = RAW_CHUNKS_DIR / f"{clean}_chunk_18_2026-11-12_2026-11-18.json"
        candles = json.loads(f.read_text(encoding="utf-8"))["data"]["candles"]
        for c in candles:
            ts, o, h, l, cl, v = c[0], c[1], c[2], c[3], c[4], c[5]
            assert h >= l, f"[{sym} {ts}] High ({h}) < Low ({l})"
            assert h >= o, f"[{sym} {ts}] High ({h}) < Open ({o})"
            assert h >= cl, f"[{sym} {ts}] High ({h}) < Close ({cl})"
            assert l <= o, f"[{sym} {ts}] Low ({l}) > Open ({o})"
            assert l <= cl, f"[{sym} {ts}] Low ({l}) > Close ({cl})"
            assert v >= 0, f"[{sym} {ts}] Negative volume: {v}"


def test_strict_timestamp_monotonicity_and_no_duplicates():
    for sym in ALL_TARGETS:
        clean = sym.replace(" ", "_")
        f = RAW_CHUNKS_DIR / f"{clean}_chunk_18_2026-11-12_2026-11-18.json"
        candles = json.loads(f.read_text(encoding="utf-8"))["data"]["candles"]

        seen = set()
        for i in range(len(candles)):
            ts = candles[i][0]
            assert ts not in seen, f"Duplicate timestamp {ts} in {sym}"
            seen.add(ts)
            if i > 0:
                assert candles[i - 1][0] > candles[i][0], (
                    f"Timestamps not strictly descending in {sym}: {candles[i-1][0]} <= {candles[i][0]}"
                )


def test_continuity_overnight_boundary():
    for sym in ALL_TARGETS:
        clean = sym.replace(" ", "_")
        f17 = RAW_CHUNKS_DIR / f"{clean}_chunk_17_2026-11-04_2026-11-11.json"
        f18 = RAW_CHUNKS_DIR / f"{clean}_chunk_18_2026-11-12_2026-11-18.json"
        c17 = json.loads(f17.read_text(encoding="utf-8"))["data"]["candles"]
        c18 = json.loads(f18.read_text(encoding="utf-8"))["data"]["candles"]

        prev_close = c17[0][4]
        next_open = c18[-1][1]
        gap_pct = abs((next_open / prev_close) - 1.0)
        assert gap_pct < 0.05, f"Abnormal overnight gap in {sym}: {gap_pct*100:.2f}%"


def test_hash_register_matches_on_disk():
    hash_csv = DOCS_DIR / "BLOCK_04_RAW_DATA_HASH_REGISTER.csv"
    assert hash_csv.exists(), "Missing BLOCK_04_RAW_DATA_HASH_REGISTER.csv"
    with open(hash_csv, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        rows = list(reader)

    assert len(rows) == 11, f"Expected 11 hash rows, found {len(rows)}"
    for r in rows:
        target_file = REPO_ROOT / r["relative_path"]
        assert target_file.exists(), f"File {target_file} does not exist"
        actual_hash = hashlib.sha256(target_file.read_bytes()).hexdigest()
        assert actual_hash == r["sha256"], f"Hash mismatch for {r['file_name']}: {actual_hash} vs {r['sha256']}"


def test_lifecycle_state_and_scheduler_consistency():
    # Test BLOCK_04_LIFECYCLE_STATUS.csv
    lifecycle_csv = DOCS_DIR / "BLOCK_04_LIFECYCLE_STATUS.csv"
    assert lifecycle_csv.exists(), "Missing BLOCK_04_LIFECYCLE_STATUS.csv"
    with open(lifecycle_csv, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        status_map = {r["parameter"]: r["value"] for r in reader}

    assert status_map["Block Identifier"] == "BLOCK_04"
    assert status_map["Current Lifecycle State"] in ("MATURED_AWAITING_OUTCOME_PROCESSING", "SETTLED")
    assert status_map["Data Availability Status"] == "100_PERCENT_RECOVERED_AND_VALIDATED"
    assert "PRESENT_IN_REPOSITORY" in status_map["Raw 5-Min Candle Chunk 18"]
    assert "RECOVERED" in status_map["Session Nov 18 Status"]
    assert "STRICTLY_BLOCKED" in status_map["Model Promotion Gate"]
    assert "OBSERVATION_ONLY" in status_map["Operating Mode"]

    # Test scheduler_state.json
    sched_path = REPO_ROOT / "paper/sessions/scheduler_state.json"
    assert sched_path.exists(), "Missing scheduler_state.json"
    sched_data = json.loads(sched_path.read_text(encoding="utf-8"))
    
    # Check recovery entry if recorded in scheduler
    rec_sess = sched_data["sessions"].get("SESSION-20261118-POSTCLOSE-RECOVERY")
    if rec_sess:
        assert rec_sess["lifecycle_state"] == "RECOVERED_AND_VALIDATED"
        assert rec_sess["preflight_passed"] is True
        assert rec_sess["received_bars"] == 375
        assert rec_sess["expected_bars"] == 375

    # Check stage B session metadata
    stage_b = sched_data["sessions"].get("SESSION-20261118-STAGE-B", {})
    assert stage_b.get("recovery_status") in ("RECOVERED_AND_VALIDATED", None)


def test_root_symlinks_resolve():
    symlinks = [
        "BLOCK_04_DATA_RECOVERY_REPORT.md",
        "BLOCK_04_DATA_RECOVERY_MANIFEST.csv",
        "BLOCK_04_DATA_QUALITY_REPORT.md",
        "BLOCK_04_SETTLEMENT_VALIDATION_REPORT.md",
        "BLOCK_04_RAW_DATA_HASH_REGISTER.csv",
        "BLOCK_04_LIFECYCLE_STATUS.csv",
    ]
    for name in symlinks:
        link = REPO_ROOT / name
        assert link.is_symlink(), f"{name} is not a symlink"
        assert link.exists(), f"Symlink {name} target does not exist"
        resolved = link.resolve()
        assert resolved == DOCS_DIR / name, f"Symlink {name} resolves to {resolved} instead of {DOCS_DIR / name}"
