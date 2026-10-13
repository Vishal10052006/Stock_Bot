"""Audit the STOCK_BOT V1 human-review boundary before running regressions.

This is a static, fail-closed audit: it checks that the canonical signal
contract, append-only manual journal, loopback-only dashboard API, and focused
regression suites are present. It does not access market data or place orders.
"""
from __future__ import annotations

import ast
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def _read(relative_path: str) -> str:
    """Read a repository file as UTF-8, failing clearly when it is missing."""
    path = ROOT / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"required V1 file is missing: {relative_path}")
    return path.read_text(encoding="utf-8")


def _check_python_syntax(relative_path: str) -> None:
    """Parse a Python module without importing runtime integrations."""
    ast.parse(_read(relative_path), filename=relative_path)


def _check_markers(relative_path: str, markers: tuple[str, ...]) -> None:
    """Require explicit source markers for the V1 contract and safety boundary."""
    source = _read(relative_path)
    missing = [marker for marker in markers if marker not in source]
    if missing:
        raise AssertionError(
            f"{relative_path} is missing required markers: {', '.join(missing)}"
        )


def main() -> int:
    checks: tuple[tuple[str, object], ...] = (
        (
            "canonical contract syntax",
            lambda: _check_python_syntax("v1_signal/contracts.py"),
        ),
        (
            "canonical contract and broker lock",
            lambda: _check_markers(
                "v1_signal/contracts.py",
                (
                    "class V1Signal(",
                    "BUY = \"BUY\"",
                    "SELL = \"SELL\"",
                    "WAIT = \"WAIT\"",
                    "class V1SignalContract",
                    'authority: str = "MANUAL_REAL_MONEY_REVIEW"',
                    "broker_execution: bool = False",
                    "if self.broker_execution:",
                ),
            ),
        ),
        (
            "manual journal syntax",
            lambda: _check_python_syntax("journal/manual_review.py"),
        ),
        (
            "append-only review and outcome records",
            lambda: _check_markers(
                "journal/manual_review.py",
                (
                    "class ManualReviewRecord",
                    "class ManualOutcomeRecord",
                    "class ManualReviewStore",
                    "class ManualReviewJournal",
                    "def record_review(",
                    "def record_outcome(",
                    "executed outcomes require execution timestamp, entry price, and quantity",
                ),
            ),
        ),
        (
            "dashboard server syntax",
            lambda: _check_python_syntax("dashboard/server.py"),
        ),
        (
            "local-only review API boundary",
            lambda: _check_markers(
                "dashboard/server.py",
                (
                    "def _validate_loopback_host(",
                    "def record_review(",
                    "def record_outcome(",
                    'if route == "/api/review":',
                    'if route == "/api/outcome":',
                    'if route == "/api/reviews":',
                    'if route == "/api/snapshot":',
                ),
            ),
        ),
        (
            "dashboard manual-review workflow",
            lambda: _check_markers(
                "dashboard/index.html",
                (
                    "/api/snapshot",
                    "/api/review",
                    "/api/outcome",
                    "/api/reviews",
                    "decisionJournal",
                    "outcomeResult",
                    "Taken for trade",
                ),
            ),
        ),
        (
            "focused regression suites",
            lambda: _check_required_paths(
                (
                    "tests/v1_signal",
                    "tests/dashboard",
                    "tests/journal",
                    "tests/trading",
                )
            ),
        ),
    )

    failures = 0
    for name, check in checks:
        try:
            check()
        except Exception as exc:  # Keep auditing remaining items for a useful report.
            failures += 1
            print(f"FAIL: {name}: {exc}")
        else:
            print(f"PASS: {name}")

    if failures:
        print(f"V1 implementation audit failed: {failures} check(s).")
        return 1
    print(f"V1 implementation audit passed: {len(checks)} checks.")
    return 0


def _check_required_paths(paths: tuple[str, ...]) -> None:
    """Require each focused test suite directory to exist and contain Python tests."""
    for relative_path in paths:
        directory = ROOT / relative_path
        if not directory.is_dir():
            raise FileNotFoundError(f"required test suite is missing: {relative_path}")
        if not any(directory.rglob("test_*.py")):
            raise FileNotFoundError(f"no pytest test modules found under {relative_path}")


if __name__ == "__main__":
    sys.exit(main())
