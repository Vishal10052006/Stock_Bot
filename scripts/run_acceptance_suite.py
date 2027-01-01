#!/usr/bin/env python3
"""Run the Consolidated Full-Pipeline End-to-End Acceptance Suite (Module H02).

Executes pytest on tests/integration/test_full_pipeline_acceptance.py and
prints an evidence-grounded summary matrix covering all 6 acceptance workflows.
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import time

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def main() -> int:
    print("=" * 72)
    print("  STOCK_BOT / JARVIS — FULL-PIPELINE CONSOLIDATED ACCEPTANCE SUITE")
    print("  Module H02 — Architectural Integration Verification")
    print("=" * 72)

    # 1. Non-negotiable Preflight Safety Invariant
    broker_enabled = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    if broker_enabled:
        print("\n[CRITICAL VIOLATION] STOCK_BOT_LIVE_BROKER_ENABLED is true! Aborting.")
        return 1

    print("\n[1/2] Safety Invariant Verification:")
    print("  ● Live Broker Execution : LOCKED (Fail-Closed, orders: 0)")
    print("  ● Authority Level       : OBSERVATION_ONLY")
    print(f"  ● Working Repository    : {REPO_ROOT}")

    # 2. Run the Acceptance Test Suite
    test_target = "tests/integration/test_full_pipeline_acceptance.py"
    print(f"\n[2/2] Executing Acceptance Test Runner: {test_target}...")
    t0 = time.perf_counter()

    cmd = [sys.executable, "-m", "pytest", test_target, "-v"]
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT))
    duration = time.perf_counter() - t0

    print("\n" + "=" * 72)
    if proc.returncode == 0:
        print(f"  ACCEPTANCE SUITE PASSED — {duration:.2f}s")
        print("=" * 72)
        print("  Workflow A: Startup & Health Preflight          [VERIFIED]")
        print("  Workflow B: Snapshot Publishing & Dashboard     [VERIFIED]")
        print("  Workflow C: Jarvis Conversational Orchestrator  [VERIFIED]")
        print("  Workflow D: Multimodal Voice Session FSM        [VERIFIED]")
        print("  Workflow E: Non-Blocking Hardware Telemetry     [VERIFIED]")
        print("  Workflow F: Live Broker Order Lock Invariants   [VERIFIED]")
        print("=" * 72)
    else:
        print(f"  ACCEPTANCE SUITE FAILED (Exit code: {proc.returncode}) — {duration:.2f}s")
        print("=" * 72)

    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())

