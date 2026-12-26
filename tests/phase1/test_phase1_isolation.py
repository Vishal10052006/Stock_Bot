"""Phase 1 architectural isolation & secret-hygiene gate tests.

Guarantees:
- No module under ``market_data/`` imports from ``execution`` or references
  order-submission classes (``ExecutionEngine``, ``NaviaExecutor``,
  ``scalping_manager``).
- ``.env`` is ignored by git and not tracked.
"""

from __future__ import annotations

import ast
from pathlib import Path
import subprocess

REPO_ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN_IMPORT_PREFIXES = ("execution", "trading.scalping_manager")
FORBIDDEN_NAMES = {"ExecutionEngine", "NaviaExecutor", "scalping_manager"}


def test_phase1_modules_never_import_execution() -> None:
    market_data_dir = REPO_ROOT / "market_data"
    py_files = sorted(market_data_dir.rglob("*.py"))
    assert py_files, "Expected Python modules under market_data/"

    violations: list[str] = []
    for path in py_files:
        # Generated protobuf modules are third-party compiler output
        if path.name.endswith("_pb2.py"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if any(
                        alias.name == p or alias.name.startswith(p + ".")
                        for p in FORBIDDEN_IMPORT_PREFIXES
                    ):
                        violations.append(f"{path.relative_to(REPO_ROOT)}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if any(
                    mod == p or mod.startswith(p + ".")
                    for p in FORBIDDEN_IMPORT_PREFIXES
                ):
                    violations.append(f"{path.relative_to(REPO_ROOT)}: from {mod} import ...")
                for alias in node.names:
                    if alias.name in FORBIDDEN_NAMES:
                        violations.append(f"{path.relative_to(REPO_ROOT)}: imports {alias.name}")
            elif isinstance(node, ast.Name) and node.id in FORBIDDEN_NAMES:
                violations.append(f"{path.relative_to(REPO_ROOT)}: references {node.id}")

    assert not violations, f"Phase 1 execution isolation violated: {violations}"


def test_env_is_gitignored_and_untracked() -> None:
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert any(line.strip() == ".env" for line in gitignore), ".env missing from .gitignore"

    tracked = subprocess.check_output(
        ["git", "ls-files", ".env"],
        cwd=REPO_ROOT,
        text=True,
    ).strip()
    assert tracked == "", f".env must never be tracked by git, found: {tracked}"
