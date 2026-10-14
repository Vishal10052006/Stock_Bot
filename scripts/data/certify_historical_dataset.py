#!/usr/bin/env python3
"""Certify a local historical OHLCV dataset before feature engineering/backtesting.

This gate verifies the downloader's manifest, SHA-256 fingerprints, Parquet
schemas, candle integrity, and the explicit out-of-sample quarantine boundary.
It never edits, repairs, fills, or downloads market data.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

REQUIRED_COLUMNS = {"timestamp", "symbol", "open", "high", "low", "close", "volume"}
DEFAULT_EXCLUDED_SYMBOLS = ("TATAMOTORS", "TMPV", "TMCV")


def sha256_file(path: Path) -> str:
    """Return a streaming SHA-256 digest without loading a partition into memory."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _inside_root(root: Path, relative_path: str) -> Path:
    """Resolve a manifest path and reject absolute paths or path traversal."""
    candidate = Path(relative_path)
    if candidate.is_absolute():
        raise ValueError("manifest file_path must be relative")
    resolved_root = root.resolve()
    resolved = (resolved_root / candidate).resolve()
    if resolved != resolved_root and resolved_root not in resolved.parents:
        raise ValueError("manifest file_path escapes the dataset directory")
    return resolved


def _check_frame(
    frame: pd.DataFrame,
    *,
    symbol: str,
    timeframe_minutes: int,
    expected_rows: int | None,
    requested_start: date | None,
    requested_end: date | None,
) -> list[str]:
    """Validate a loaded partition without mutating its values."""
    errors: list[str] = []
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        return [f"missing required columns: {sorted(missing)}"]

    if expected_rows is not None and len(frame) != expected_rows:
        errors.append(f"row count mismatch: manifest={expected_rows}, actual={len(frame)}")

    if frame.empty:
        return errors

    if not frame["symbol"].astype(str).eq(symbol).all():
        errors.append("partition contains a symbol different from its manifest key")

    timestamps = pd.to_datetime(frame["timestamp"], utc=True, errors="coerce")
    if timestamps.isna().any():
        errors.append("timestamp contains null or unparseable values")
    else:
        if timestamps.duplicated().any():
            errors.append(f"duplicate timestamps: {int(timestamps.duplicated().sum())}")
        if not timestamps.is_monotonic_increasing:
            errors.append("timestamps are not strictly increasing")
        # NSE intraday bars are anchored to the exchange session open (09:15 IST),
        # not to UTC epoch multiples. UTC epoch alignment rejects valid bars such as
        # 15:25 IST (10:55 UTC) for 5-minute candles because IST is UTC+05:30.
        local_timestamps = timestamps.dt.tz_convert("Asia/Kolkata")
        minutes_from_session_open = (
            (local_timestamps.dt.hour * 60 + local_timestamps.dt.minute) - (9 * 60 + 15)
        )
        misaligned = (
            (minutes_from_session_open < 0)
            | (minutes_from_session_open % timeframe_minutes != 0)
            | (local_timestamps.dt.second != 0)
            | (local_timestamps.dt.microsecond != 0)
            | (local_timestamps.dt.nanosecond != 0)
        )
        if misaligned.any():
            errors.append(
                f"timestamps are not aligned to {timeframe_minutes}-minute NSE session boundaries"
            )
        if requested_start is not None and (timestamps.dt.date < requested_start).any():
            errors.append("timestamps occur before the manifest requested_start_date")
        if requested_end is not None and (timestamps.dt.date > requested_end).any():
            errors.append("timestamps occur after the manifest requested_end_date")

    for column in ("open", "high", "low", "close", "volume"):
        numeric = pd.to_numeric(frame[column], errors="coerce")
        if numeric.isna().any() or not numeric.map(math.isfinite).all():
            errors.append(f"{column} contains null, non-numeric, or non-finite values")

    numeric = {
        column: pd.to_numeric(frame[column], errors="coerce")
        for column in ("open", "high", "low", "close", "volume")
    }
    prices = ("open", "high", "low", "close")
    if all(not numeric[key].isna().any() for key in prices):
        if (numeric["low"] > numeric["high"]).any():
            errors.append("OHLC integrity violation: low exceeds high")
        if (numeric["high"] < frame[["open", "close"]].apply(pd.to_numeric, errors="coerce").max(axis=1)).any():
            errors.append("OHLC integrity violation: high is below open or close")
        if (numeric["low"] > frame[["open", "close"]].apply(pd.to_numeric, errors="coerce").min(axis=1)).any():
            errors.append("OHLC integrity violation: low is above open or close")
        if any((numeric[key] <= 0).any() for key in prices):
            errors.append("OHLC prices must be positive")
    if not numeric["volume"].isna().any() and (numeric["volume"] < 0).any():
        errors.append("volume cannot be negative")
    return errors


def certify_dataset(
    dataset_dir: Path,
    *,
    expected_symbols: int | None = None,
    expected_partitions: int | None = None,
    excluded_symbols: tuple[str, ...] = DEFAULT_EXCLUDED_SYMBOLS,
    oos_start: date = date(2026, 9, 16),
    oos_end: date = date(2026, 10, 14),
    parquet_reader: Callable[..., pd.DataFrame] = pd.read_parquet,
) -> dict[str, Any]:
    """Return a deterministic certification report; never modifies source files."""
    root = dataset_dir.resolve()
    manifest_path = root / "manifest.json"
    report: dict[str, Any] = {
        "report_schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset_dir": str(root),
        "status": "FAIL",
        "checks": [],
        "errors": [],
        "warnings": [],
        "metrics": {},
        "research_boundary": {
            "research_eligible_end": (oos_start.fromordinal(oos_start.toordinal() - 1)).isoformat(),
            "oos_quarantine_start": oos_start.isoformat(),
            "oos_quarantine_end": oos_end.isoformat(),
            "policy": "boundary is recorded here; downstream training/tuning consumers must enforce quarantine; structural certification is not evidence of trading edge",
        },
    }

    def fail(message: str) -> None:
        report["errors"].append(message)

    if not manifest_path.is_file():
        fail("manifest.json is missing")
        return report

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"manifest.json cannot be read: {exc}")
        return report

    if not isinstance(manifest, dict):
        fail("manifest root must be a JSON object")
        return report

    symbols = manifest.get("requested_symbols")
    partitions = manifest.get("partitions")
    timeframe = manifest.get("timeframe_minutes")
    try:
        requested_start = date.fromisoformat(manifest["requested_start_date"])
        requested_end = date.fromisoformat(manifest["requested_end_date"])
        if requested_start > requested_end:
            fail("manifest requested_start_date must not be after requested_end_date")
            requested_start = requested_end = None
    except (KeyError, TypeError, ValueError):
        fail("manifest requested_start_date/requested_end_date must be ISO dates")
        requested_start = requested_end = None
    if not isinstance(symbols, list) or not all(isinstance(s, str) and s for s in symbols):
        fail("manifest requested_symbols must be a list of non-empty strings")
        symbols = []
    if len(set(symbols)) != len(symbols):
        fail("manifest requested_symbols contains duplicates")
    if not isinstance(partitions, dict):
        fail("manifest partitions must be an object keyed by symbol")
        partitions = {}
    if not isinstance(timeframe, int) or timeframe <= 0:
        fail("manifest timeframe_minutes must be a positive integer")
        timeframe = 5
    if oos_start > oos_end:
        fail("OOS quarantine start date must not be after its end date")

    # Apply corporate-action exclusions case-insensitively so lowercase manifest
    # symbols cannot bypass the safety policy.
    excluded_normalized = {str(item).strip().upper() for item in excluded_symbols}
    excluded_present = sorted(
        str(symbol).strip()
        for symbol in symbols
        if str(symbol).strip().upper() in excluded_normalized
    )
    if excluded_present:
        fail(f"excluded corporate-action symbols are present: {excluded_present}")
    if expected_symbols is not None and len(symbols) != expected_symbols:
        fail(f"instrument count mismatch: expected={expected_symbols}, manifest={len(symbols)}")
    if set(partitions) != set(symbols):
        fail("manifest partition keys do not exactly match requested_symbols")

    partition_count = 0
    verified_count = 0
    total_rows = 0
    total_gaps = 0
    total_bytes = 0

    for symbol in symbols:
        symbol_partitions = partitions.get(symbol, [])
        if not isinstance(symbol_partitions, list):
            fail(f"{symbol}: partitions entry must be a list")
            continue
        for entry in symbol_partitions:
            partition_count += 1
            label = f"{symbol}[{partition_count}]"
            if not isinstance(entry, dict):
                fail(f"{label}: partition entry must be an object")
                continue
            if entry.get("validation_status") != "PASSED":
                fail(f"{label}: manifest validation_status is {entry.get('validation_status')!r}")
                continue
            relative_path = entry.get("file_path")
            expected_hash = entry.get("sha256")
            if not isinstance(relative_path, str) or not relative_path:
                fail(f"{label}: missing file_path")
                continue
            if not isinstance(expected_hash, str) or len(expected_hash) != 64:
                fail(f"{label}: missing or malformed SHA-256")
                continue
            try:
                file_path = _inside_root(root, relative_path)
            except ValueError as exc:
                fail(f"{label}: unsafe file path: {exc}")
                continue
            if not file_path.is_file():
                fail(f"{label}: partition file is missing: {relative_path}")
                continue
            try:
                actual_hash = sha256_file(file_path)
            except OSError as exc:
                fail(f"{label}: cannot hash partition: {exc}")
                continue
            if actual_hash.lower() != expected_hash.lower():
                fail(f"{label}: SHA-256 mismatch")
                continue
            try:
                frame = parquet_reader(file_path)
            except Exception as exc:  # pandas/parquet engine errors are certification failures
                fail(f"{label}: Parquet cannot be read: {type(exc).__name__}: {exc}")
                continue
            row_count = entry.get("row_count")
            if not isinstance(row_count, int) or row_count < 0:
                fail(f"{label}: manifest row_count must be a non-negative integer")
                continue
            frame_errors = _check_frame(
                frame,
                symbol=symbol,
                timeframe_minutes=timeframe,
                expected_rows=row_count,
                requested_start=requested_start,
                requested_end=requested_end,
            )
            if frame_errors:
                for message in frame_errors:
                    fail(f"{label}: {message}")
                continue
            verified_count += 1
            total_rows += len(frame)
            total_gaps += int(entry.get("gap_count", 0) or 0)
            total_bytes += file_path.stat().st_size

    if expected_partitions is not None and partition_count != expected_partitions:
        fail(f"partition count mismatch: expected={expected_partitions}, manifest={partition_count}")
    if partition_count == 0:
        fail("manifest contains no partitions")

    declared_summary = manifest.get("summary", {})
    if isinstance(declared_summary, dict):
        declared_rows = declared_summary.get("total_rows")
        if isinstance(declared_rows, int) and declared_rows != total_rows:
            fail(f"manifest summary total_rows={declared_rows} differs from verified rows={total_rows}")
        declared_partitions = declared_summary.get("total_partitions")
        if isinstance(declared_partitions, int) and declared_partitions != partition_count:
            fail(
                "manifest summary total_partitions="
                f"{declared_partitions} differs from enumerated partitions={partition_count}"
            )

    report["metrics"] = {
        "instrument_count": len(symbols),
        "partition_count": partition_count,
        "verified_partition_count": verified_count,
        "verified_rows": total_rows,
        "recorded_gap_count": total_gaps,
        "verified_bytes": total_bytes,
        "timeframe_minutes": timeframe,
        "manifest_start_date": manifest.get("requested_start_date"),
        "manifest_end_date": manifest.get("requested_end_date"),
        "excluded_symbols_present": excluded_present,
    }
    report["checks"] = [
        {"name": "manifest_and_scope", "passed": not any("manifest" in e or "instrument count" in e or "excluded" in e for e in report["errors"])},
        {"name": "partition_count", "passed": expected_partitions is None or partition_count == expected_partitions},
        {"name": "sha256_and_parquet_integrity", "passed": verified_count == partition_count and not report["errors"]},
        {"name": "oos_quarantine_declared", "passed": oos_start <= oos_end},
    ]
    if report["errors"]:
        report["status"] = "FAIL"
    elif verified_count != partition_count:
        report["status"] = "FAIL"
        fail("not every manifest partition was verified")
    else:
        report["status"] = "PASS"
        report["readiness"] = "STRUCTURAL_INTEGRITY_PASS"
        report["warnings"].append(
            "Structural integrity does not prove absence of look-ahead/survivorship bias or establish trading edge."
        )
    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Define a non-destructive CLI for local certification."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-dir", type=Path, required=True, help="Directory containing manifest.json and symbol/*.parquet")
    parser.add_argument("--expected-symbols", type=int, default=62)
    parser.add_argument("--expected-partitions", type=int, default=806)
    parser.add_argument("--oos-start", type=date.fromisoformat, default=date(2026, 9, 16))
    parser.add_argument("--oos-end", type=date.fromisoformat, default=date(2026, 10, 14))
    parser.add_argument("--report", type=Path, default=None, help="Optional report JSON path outside the dataset")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Run certification, emit JSON, and use a non-zero exit code on failure."""
    args = parse_args(argv)
    report = certify_dataset(
        args.dataset_dir,
        expected_symbols=args.expected_symbols,
        expected_partitions=args.expected_partitions,
        oos_start=args.oos_start,
        oos_end=args.oos_end,
    )
    rendered = json.dumps(report, indent=2, sort_keys=True)
    print(rendered)
    if args.report:
        # The report must never overwrite the manifest or a source partition.
        # Resolve symlinks and relative paths before checking containment.
        report_path = args.report.resolve()
        dataset_root = args.dataset_dir.resolve()
        if report_path == dataset_root or dataset_root in report_path.parents:
            print(
                "Refusing to write --report inside --dataset-dir; choose an external path.",
                file=sys.stderr,
            )
            return 2
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(rendered + "\n", encoding="utf-8")
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
