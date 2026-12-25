#!/usr/bin/env python3
"""Verify zero regressions against docs/phase1/BASELINE_TESTS.md.

Guarantees:
- Parses the pre-existing failure and >25s timeout lists from
  ``docs/phase1/BASELINE_TESTS.md``.
- Runs pytest across baseline test batches (excluding only the 22 pre-existing
  timeout/deadlock tests) and fails with exit code 1 if ANY previously passing
  test fails or errors.
- Splits slow directories per-file to avoid spurious batch timeouts and prints
  per-batch progress cleanly.

Does not guarantee:
- Performance benchmarking; enforces functional pass/fail parity only.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import re
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
BASELINE_DOC = REPO_ROOT / "docs" / "phase1" / "BASELINE_TESTS.md"
_SERIAL_DIRS = {"desktop", "jarvis", "maahi", "observation", "paper"}
_SPLIT_TO_FILES_DIRS = {"desktop", "jarvis", "maahi", "ml", "research", "trading"}


def load_baseline_allowlists(
    baseline_path: Path = BASELINE_DOC,
) -> tuple[set[str], set[str]]:
    """Return (preexisting_failed_nodeids, preexisting_timeout_nodeids)."""
    if not baseline_path.exists():
        raise FileNotFoundError(f"Missing baseline report: {baseline_path}")

    text = baseline_path.read_text(encoding="utf-8")
    failures: set[str] = set()
    timeouts: set[str] = set()
    section = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.startswith("## Pre-existing Failures"):
            section = "failures"
            continue
        if line.startswith("## Pre-existing Timeouts"):
            section = "timeouts"
            continue
        if line.startswith("## "):
            section = ""
            continue
        if not line.startswith("- `"):
            continue
        inner = line.split("`", 2)[1]
        if section == "failures":
            if inner.startswith("FAILED "):
                inner = inner[len("FAILED ") :]
            nodeid = inner.split(" - ", 1)[0].strip()
            failures.add(nodeid)
        elif section == "timeouts":
            timeouts.add(inner.strip())

    return failures, timeouts


def _discover_batches(quick: bool) -> tuple[list[list[str]], list[list[str]]]:
    """Return (parallel_safe_batches, serial_batches)."""
    tests_root = REPO_ROOT / "tests"
    if quick:
        quick_targets = [
            "tests/backtesting",
            "tests/edge_validation",
            "tests/market",
            "tests/market_data",
            "tests/nse_universe",
            "tests/portfolio",
            "tests/risk",
            "tests/test_phase1_core.py",
            "tests/test_upstox_auth.py",
            "tests/test_upstox_config.py",
            "tests/test_upstox_decoder.py",
            "tests/test_upstox_feed.py",
            "tests/test_upstox_mapper.py",
            "tests/test_upstox_proto_integration.py",
            "tests/test_point_in_time_universe.py",
            "tests/test_corporate_actions_engine.py",
            "tests/test_indicators_volume.py",
            "tests/test_indicators_trend.py",
            "tests/test_indicators_momentum.py",
            "tests/test_indicators_volatility.py",
            "tests/test_indicators_structure.py",
        ]
        return [[t] for t in quick_targets if (REPO_ROOT / t).exists()], []

    parallel_batches: list[list[str]] = []
    serial_batches: list[list[str]] = []

    for p in sorted(tests_root.iterdir()):
        if not p.is_dir() or p.name in {"__pycache__", "phase1"}:
            continue
        target_list = serial_batches if p.name in _SERIAL_DIRS else parallel_batches
        if p.name in _SPLIT_TO_FILES_DIRS or p.name in {"paper", "observation"}:
            files = sorted(str(f.relative_to(REPO_ROOT)) for f in p.rglob("test_*.py"))
            step = 3 if p.name == "desktop" else 8
            for i in range(0, len(files), step):
                target_list.append(files[i : i + step])
        else:
            target_list.append([f"tests/{p.name}"])

    root_files = sorted(f"tests/{p.name}" for p in tests_root.glob("test_*.py"))
    for idx in range(0, len(root_files), 20):
        parallel_batches.append(root_files[idx : idx + 20])

    return parallel_batches, serial_batches


def _build_k_expr(excluded_nodeids: set[str]) -> str:
    leaf_names = sorted({nid.split("::")[-1] for nid in excluded_nodeids if "::" in nid})
    if not leaf_names:
        return ""
    return " and ".join(f"not {name}" for name in leaf_names)


def _run_one_batch(
    batch: list[str],
    *,
    python_exe: str,
    k_expr: str,
    timeout_per_batch: int,
    known_failures: set[str],
    known_timeouts: set[str],
) -> tuple[list[str], int, int, list[str], str | None, float]:
    cmd = [python_exe, "-m", "pytest", "-q", "--tb=no", "-r", "fE"]
    if k_expr:
        cmd.extend(["-k", k_expr])
    cmd.extend(batch)

    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=timeout_per_batch,
        )
    except subprocess.TimeoutExpired:
        return batch, 0, 0, [], f"TIMEOUT batch {batch}", time.monotonic() - t0

    elapsed = time.monotonic() - t0
    out = proc.stdout + "\n" + proc.stderr
    passed = 0
    preexisting = 0
    new_fails: list[str] = []

    for m in re.finditer(r"(\d+)\s+passed", out):
        passed += int(m.group(1))
    for line in out.splitlines():
        if line.startswith(("FAILED ", "ERROR ")):
            nodeid = line.split(" ", 1)[1].split(" - ", 1)[0].strip()
            if nodeid in known_failures or nodeid in known_timeouts:
                preexisting += 1
            else:
                new_fails.append(line.strip())

    err = f"EXIT_{proc.returncode} on {batch}" if proc.returncode not in (0, 1, 5) else None
    return batch, passed, preexisting, new_fails, err, elapsed


def run_regression_check(
    *,
    quick: bool = False,
    timeout_per_batch: int = 180,
    workers: int = 4,
    baseline_path: Path = BASELINE_DOC,
) -> int:
    known_failures, known_timeouts = load_baseline_allowlists(baseline_path)
    k_expr = _build_k_expr(known_timeouts)
    parallel_batches, serial_batches = _discover_batches(quick)
    python_exe = sys.executable

    total_passed = 0
    total_preexisting_failed = 0
    new_failures: list[str] = []
    batch_errors: list[str] = []
    total_batches = len(parallel_batches) + len(serial_batches)
    completed = 0

    t_start = time.monotonic()

    def _record(res: tuple[list[str], int, int, list[str], str | None, float]) -> None:
        nonlocal completed, total_passed, total_preexisting_failed
        batch, passed, pre, n_fails, err, dt = res
        completed += 1
        total_passed += passed
        total_preexisting_failed += pre
        new_failures.extend(n_fails)
        if err:
            batch_errors.append(err)
        label = batch[0] if len(batch) == 1 else f"{batch[0]}(+{len(batch)-1})"
        if n_fails or err or dt > 15 or completed % 10 == 0 or completed == total_batches:
            print(
                f"[{completed}/{total_batches}] {label} +{passed} pass, +{pre} pre, +{len(n_fails)} NEW ({dt:.1f}s)",
                flush=True,
            )

    if parallel_batches:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = [
                pool.submit(
                    _run_one_batch,
                    b,
                    python_exe=python_exe,
                    k_expr=k_expr,
                    timeout_per_batch=timeout_per_batch,
                    known_failures=known_failures,
                    known_timeouts=known_timeouts,
                )
                for b in parallel_batches
            ]
            for fut in as_completed(futs):
                _record(fut.result())

    for b in serial_batches:
        _record(
            _run_one_batch(
                b,
                python_exe=python_exe,
                k_expr=k_expr,
                timeout_per_batch=timeout_per_batch,
                known_failures=known_failures,
                known_timeouts=known_timeouts,
            )
        )

    elapsed = time.monotonic() - t_start
    print(
        f"Regression Check ({'quick' if quick else 'full'}): "
        f"passed={total_passed}, preexisting_failures={total_preexisting_failed}, "
        f"new_failures={len(new_failures)}, batch_errors={len(batch_errors)} "
        f"({elapsed:.1f}s)",
        flush=True,
    )
    if new_failures:
        print("NEW REGRESSIONS DETECTED:", flush=True)
        for nf in new_failures:
            print(f"  {nf}", flush=True)
    if batch_errors:
        print("BATCH ERRORS:", flush=True)
        for be in batch_errors:
            print(f"  {be}", flush=True)

    return 0 if (not new_failures and not batch_errors) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify zero regressions vs BASELINE_TESTS.md")
    parser.add_argument("--quick", action="store_true", help="Run targeted Phase 1 related suites")
    parser.add_argument("--timeout", type=int, default=180, help="Per-batch timeout in seconds")
    parser.add_argument("--workers", type=int, default=4, help="Parallel workers for unit batches")
    args = parser.parse_args(argv)
    return run_regression_check(
        quick=args.quick,
        timeout_per_batch=args.timeout,
        workers=args.workers,
    )


if __name__ == "__main__":
    raise SystemExit(main())
