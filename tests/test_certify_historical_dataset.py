"""Regression tests for the historical dataset certification gate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from scripts.data.certify_historical_dataset import certify_dataset, main


def _dataset(tmp_path: Path, *, frame: pd.DataFrame | None = None) -> tuple[Path, pd.DataFrame]:
    """Create a tiny manifest-backed fixture; parquet decoding is injected in tests."""
    root = tmp_path / "dataset"
    partition = root / "ABC" / "2026_10.parquet"
    partition.parent.mkdir(parents=True)
    partition.write_bytes(b"fixture parquet bytes")

    if frame is None:
        frame = pd.DataFrame(
            {
                "timestamp": [pd.Timestamp("2026-10-13T09:55:00Z")],
                "symbol": ["ABC"],
                "open": [100.0],
                "high": [102.0],
                "low": [99.0],
                "close": [101.0],
                "volume": [1000.0],
            }
        )

    manifest = {
        "schema_version": "1.0",
        "provider": "upstox",
        "timeframe_minutes": 5,
        "requested_symbols": ["ABC"],
        "requested_start_date": "2026-10-01",
        "requested_end_date": "2026-10-14",
        "partitions": {
            "ABC": [
                {
                    "partition": "2026_10",
                    "file_path": "ABC/2026_10.parquet",
                    "sha256": hashlib.sha256(partition.read_bytes()).hexdigest(),
                    "row_count": len(frame),
                    "duplicate_count": 0,
                    "gap_count": 0,
                    "validation_status": "PASSED",
                }
            ]
        },
        "summary": {
            "total_requested_symbols": 1,
            "total_partitions": 1,
            "total_rows": len(frame),
            "total_gaps": 0,
            "failed_partitions": 0,
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root, frame


def test_certifier_passes_valid_manifest_hash_and_candles(tmp_path: Path) -> None:
    root, frame = _dataset(tmp_path)
    report = certify_dataset(
        root,
        expected_symbols=1,
        expected_partitions=1,
        parquet_reader=lambda _path: frame.copy(),
    )

    assert report["status"] == "PASS", report["errors"]
    assert report["metrics"]["instrument_count"] == 1
    assert report["metrics"]["verified_partition_count"] == 1
    assert report["metrics"]["verified_rows"] == 1
    assert report["research_boundary"]["oos_quarantine_start"] == "2026-09-16"


def test_certifier_fails_when_partition_hash_changes(tmp_path: Path) -> None:
    root, frame = _dataset(tmp_path)
    partition = root / "ABC" / "2026_10.parquet"
    partition.write_bytes(b"changed bytes")

    report = certify_dataset(root, expected_symbols=1, expected_partitions=1, parquet_reader=lambda _path: frame.copy())

    assert report["status"] == "FAIL"
    assert any("SHA-256 mismatch" in error for error in report["errors"])


def test_certifier_rejects_path_traversal(tmp_path: Path) -> None:
    root, frame = _dataset(tmp_path)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["partitions"]["ABC"][0]["file_path"] = "../outside.parquet"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    report = certify_dataset(root, expected_symbols=1, expected_partitions=1, parquet_reader=lambda _path: frame.copy())

    assert report["status"] == "FAIL"
    assert any("unsafe file path" in error for error in report["errors"])


def test_certifier_rejects_invalid_ohlc(tmp_path: Path) -> None:
    invalid = pd.DataFrame(
        {
            "timestamp": [pd.Timestamp("2026-10-13T09:55:00Z")],
            "symbol": ["ABC"],
            "open": [100.0],
            "high": [98.0],
            "low": [99.0],
            "close": [101.0],
            "volume": [1000.0],
        }
    )
    root, _ = _dataset(tmp_path, frame=invalid)

    report = certify_dataset(
        root,
        expected_symbols=1,
        expected_partitions=1,
        parquet_reader=lambda _path: invalid.copy(),
    )

    assert report["status"] == "FAIL"
    assert any("OHLC integrity violation" in error for error in report["errors"])


def test_certifier_rejects_invalid_quarantine_dates(tmp_path: Path) -> None:
    root, frame = _dataset(tmp_path)
    report = certify_dataset(
        root,
        expected_symbols=1,
        expected_partitions=1,
        oos_start=pd.Timestamp("2026-10-14").date(),
        oos_end=pd.Timestamp("2026-09-16").date(),
        parquet_reader=lambda _path: frame.copy(),
    )

    assert report["status"] == "FAIL"
    assert any("OOS quarantine start date" in error for error in report["errors"])


def test_certifier_fails_closed_when_manifest_is_missing(tmp_path: Path) -> None:
    report = certify_dataset(tmp_path / "missing", expected_symbols=1, expected_partitions=1)

    assert report["status"] == "FAIL"
    assert report["errors"] == ["manifest.json is missing"]



def test_certifier_rejects_lowercase_corporate_action_symbol(tmp_path: Path) -> None:
    root, frame = _dataset(tmp_path)
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["requested_symbols"] = ["tmpv"]
    manifest["partitions"] = {"tmpv": manifest["partitions"]["ABC"]}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    report = certify_dataset(
        root,
        expected_symbols=1,
        expected_partitions=1,
        parquet_reader=lambda _path: frame.assign(symbol="tmpv"),
    )

    assert report["status"] == "FAIL"
    assert any("excluded corporate-action symbols" in error for error in report["errors"])


def test_cli_refuses_report_path_inside_dataset(tmp_path: Path, capsys) -> None:
    root, _ = _dataset(tmp_path)
    partition = root / "ABC" / "2026_10.parquet"
    original_bytes = partition.read_bytes()

    exit_code = main(
        [
            "--dataset-dir",
            str(root),
            "--expected-symbols",
            "1",
            "--expected-partitions",
            "1",
            "--report",
            str(partition),
        ]
    )

    assert exit_code == 2
    assert partition.read_bytes() == original_bytes
    assert "Refusing to write --report inside --dataset-dir" in capsys.readouterr().err
