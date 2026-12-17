#!/usr/bin/env python3
"""Automated Test and Release Pipeline Gate (Module G05).

Executes end-to-end foundation, safety, integration, and regression checks:
1. Preflight safety invariants (Live Broker LOCKED, Holdout SEALED_PRISTINE).
2. Static AST / syntax compilation integrity across repository modules.
3. Focused security, resilience, tools, and permissions test suites.
4. Persistent task journal, worker runtime, and notification test suites.
5. Candidate improvement engine, Monte Carlo, and governance test suites.
6. Full-pipeline and roadmap end-to-end acceptance integration suites.
7. Emission of reproducible, tamper-evident JSON verification manifest.

Fails closed on any single violation or test failure, preventing release.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import time
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass(frozen=True, slots=True)
class GateResult:
    gate_name: str
    status: str
    duration_seconds: float
    command: list[str]
    details: dict[str, Any] = field(default_factory=dict)


def verify_preflight_safety() -> tuple[bool, str]:
    """Verify non-negotiable safety boundaries before running release checks."""
    broker_val = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
    if broker_val in ("true", "1", "yes"):
        return False, "CRITICAL: STOCK_BOT_LIVE_BROKER_ENABLED is enabled! Live execution prohibited."

    # Verify risk config frozen baseline
    try:
        from trading.risk.engine import RiskConfig
        cfg = RiskConfig()
        if cfg.allow_resize:
            return False, "CRITICAL: RiskConfig.allow_resize must be False in production baseline."
    except Exception as e:
        return False, f"CRITICAL: Failed to inspect RiskConfig: {e}"

    # Verify holdout guard
    try:
        from candidate_improvement.champion_controller import assert_live_broker_locked
        assert_live_broker_locked()
    except Exception as e:
        return False, f"CRITICAL: assert_live_broker_locked check failed: {e}"

    # Verify sealed holdout protection (Partition 4 access fails closed)
    try:
        from datetime import date
        from candidate_improvement.holdout_guard import (
            HoldoutGuard,
            HoldoutViolationError,
            ResearchWorkflowMode,
            SEALED_HOLDOUT_START,
            SEALED_HOLDOUT_END,
        )
        try:
            HoldoutGuard.check_access(
                start=SEALED_HOLDOUT_START,
                end=SEALED_HOLDOUT_END,
                workflow_mode=ResearchWorkflowMode.DISCOVERY,
            )
            return False, "CRITICAL: HoldoutGuard permitted DISCOVERY access to sealed Partition 4!"
        except HoldoutViolationError:
            pass  # Strictly expected: Holdout is sealed
    except Exception as e:
        return False, f"CRITICAL: HoldoutGuard verification error: {e}"

    # Verify secrets and environment safety audit
    try:
        from jarvis.security.secrets_manager import SecretsManager
        sm = SecretsManager()
        env_status = sm.audit_environment_config()
        if not env_status.live_broker_locked:
            return False, "CRITICAL: SecretsManager reports live broker is not locked!"
    except Exception as e:
        return False, f"CRITICAL: SecretsManager audit error: {e}"

    return True, "All preflight safety locks verified: LIVE_BROKER_LOCKED, Risk frozen, Partition 4 SEALED, Secrets masked."


def run_static_syntax_check() -> GateResult:
    """Compile all Python source files to verify syntax and AST integrity."""
    t0 = time.perf_counter()
    errors: list[str] = []
    checked_count = 0

    scan_dirs = ["jarvis", "desktop", "market", "trading", "backtesting", "candidate_improvement", "scripts", "tests"]
    for dir_name in scan_dirs:
        dir_path = REPO_ROOT / dir_name
        if not dir_path.is_dir():
            continue
        for py_file in dir_path.rglob("*.py"):
            checked_count += 1
            try:
                py_compile.compile(str(py_file), doraise=True)
            except py_compile.PyCompileError as e:
                errors.append(f"{py_file.relative_to(REPO_ROOT)}: {e}")

    duration = time.perf_counter() - t0
    status = "PASS" if not errors else "FAIL"
    return GateResult(
        gate_name="Static Syntax & Compilation Check",
        status=status,
        duration_seconds=round(duration, 3),
        command=["python", "-m", "py_compile", "..."],
        details={"files_checked": checked_count, "syntax_errors": errors},
    )


def run_pytest_gate(gate_name: str, test_paths: list[str]) -> GateResult:
    """Run a pytest test suite and capture outcome."""
    t0 = time.perf_counter()
    cmd = [sys.executable, "-m", "pytest"] + test_paths + ["-q"]
    proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
    duration = time.perf_counter() - t0

    status = "PASS" if proc.returncode == 0 else "FAIL"
    output_lines = [line.strip() for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    summary_line = output_lines[-1] if output_lines else "No output"
    if status != "PASS":
        print("\n--- GATE FAILURE OUTPUT ---")
        print("\n".join(output_lines[-25:]))
        print("---------------------------\n")

    return GateResult(
        gate_name=gate_name,
        status=status,
        duration_seconds=round(duration, 3),
        command=cmd,
        details={
            "returncode": proc.returncode,
            "summary": summary_line,
            "target_paths": test_paths,
        },
    )


def compute_manifest_hash(manifest: dict[str, Any]) -> str:
    """Compute SHA-256 fingerprint over canonical JSON manifest."""
    hasher = hashlib.sha256()
    payload = json.dumps(manifest, sort_keys=True)
    hasher.update(payload.encode("utf-8"))
    return hasher.hexdigest()


def main() -> int:
    print("=" * 76)
    print("  STOCK_BOT — AUTOMATED TEST & RELEASE PIPELINE GATE (MODULE G05)")
    print("=" * 76)

    overall_t0 = time.perf_counter()
    manifest: dict[str, Any] = {
        "pipeline_version": "1.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "python_version": sys.version.split()[0],
        "platform": sys.platform,
        "gates": [],
    }

    # 1. Preflight Safety Check
    safety_ok, safety_msg = verify_preflight_safety()
    print(f"\n[1/7] Preflight Safety Verification: {'PASS' if safety_ok else 'FAIL'}")
    print(f"      {safety_msg}")
    manifest["safety_preflight"] = {"status": "PASS" if safety_ok else "FAIL", "message": safety_msg}
    if not safety_ok:
        print("\n[BLOCKED] Safety preflight violated. Release gate aborted.")
        return 1

    # 2. Static Syntax Check
    print("\n[2/7] Running Static Syntax & AST Integrity Gate...")
    syntax_res = run_static_syntax_check()
    manifest["gates"].append(asdict(syntax_res))
    print(f"      {syntax_res.gate_name}: {syntax_res.status} ({syntax_res.details['files_checked']} files, {syntax_res.duration_seconds}s)")
    if syntax_res.status != "PASS":
        print(f"      Errors: {syntax_res.details['syntax_errors']}")
        return 1

    # 3. Security, Resilience, Tools, Permissions Gate
    print("\n[3/7] Running Foundation Security & Contracts Gate...")
    sec_res = run_pytest_gate(
        gate_name="Foundation Security & Tool Contracts",
        test_paths=[
            "tests/jarvis/test_security_and_resilience.py",
            "tests/jarvis/test_tools.py",
            "tests/jarvis/test_permissions.py",
            "tests/integration/test_phase1_foundation_safety_integration.py",
        ],
    )
    manifest["gates"].append(asdict(sec_res))
    print(f"      {sec_res.gate_name}: {sec_res.status} ({sec_res.details['summary']}) in {sec_res.duration_seconds}s")
    if sec_res.status != "PASS":
        return 1

    # 4. Persistent Tasks & Notifications Gate
    print("\n[4/7] Running Task Journal & Persistence Gate...")
    task_res = run_pytest_gate(
        gate_name="Persistent Task Journal & Worker Runtime",
        test_paths=[
            "tests/jarvis/test_task_daemon_and_persistence.py",
            "tests/jarvis/test_persistent_notifications.py",
        ],
    )
    manifest["gates"].append(asdict(task_res))
    print(f"      {task_res.gate_name}: {task_res.status} ({task_res.details['summary']}) in {task_res.duration_seconds}s")
    if task_res.status != "PASS":
        return 1

    # 5. Candidate Improvement, Monte Carlo & Governance Gate
    print("\n[5/7] Running Candidate Improvement & Strategy Lab Gate...")
    strat_res = run_pytest_gate(
        gate_name="Candidate Improvement & Strategy Lab",
        test_paths=[
            "tests/candidate_improvement/test_phase19_candidate_engine_p19_spec.py",
            "tests/candidate_improvement/test_phase20_promotion_governance.py",
            "tests/backtesting/test_monte_carlo.py",
            "tests/test_upstox_history_resilience.py",
        ],
    )
    manifest["gates"].append(asdict(strat_res))
    print(f"      {strat_res.gate_name}: {strat_res.status} ({strat_res.details['summary']}) in {strat_res.duration_seconds}s")
    if strat_res.status != "PASS":
        return 1

    # 6. Full-Pipeline Consolidated Acceptance Gate
    print("\n[6/7] Running Full-Pipeline Acceptance Gate...")
    full_pipe_res = run_pytest_gate(
        gate_name="Full-Pipeline Acceptance Workflows",
        test_paths=["tests/integration/test_full_pipeline_acceptance.py"],
    )
    manifest["gates"].append(asdict(full_pipe_res))
    print(f"      {full_pipe_res.gate_name}: {full_pipe_res.status} ({full_pipe_res.details['summary']}) in {full_pipe_res.duration_seconds}s")
    if full_pipe_res.status != "PASS":
        return 1

    # 7. Roadmap End-to-End Acceptance Gate
    print("\n[7/7] Running Authoritative Roadmap End-to-End Acceptance Gate...")
    roadmap_res = run_pytest_gate(
        gate_name="Roadmap End-to-End Acceptance",
        test_paths=["tests/integration/test_roadmap_e2e_acceptance.py"],
    )
    manifest["gates"].append(asdict(roadmap_res))
    print(f"      {roadmap_res.gate_name}: {roadmap_res.status} ({roadmap_res.details['summary']}) in {roadmap_res.duration_seconds}s")
    if roadmap_res.status != "PASS":
        return 1

    # Finalize Release Manifest
    total_duration = time.perf_counter() - overall_t0
    manifest["overall_status"] = "ALL_GATES_PASSED"
    manifest["total_duration_seconds"] = round(total_duration, 3)
    manifest_hash = compute_manifest_hash(manifest)
    manifest["manifest_sha256"] = manifest_hash

    report_path = REPO_ROOT / "docs" / "RELEASE_GATE_VERIFICATION_REPORT.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    print("\n" + "=" * 76)
    print(f"  RELEASE GATE CERTIFICATION: PASS (Duration: {total_duration:.2f}s)")
    print(f"  Manifest SHA-256: {manifest_hash}")
    print(f"  Verification Report: {report_path.relative_to(REPO_ROOT)}")
    print("=" * 76)

    return 0


if __name__ == "__main__":
    sys.exit(main())
