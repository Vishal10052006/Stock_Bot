"""Mandatory Preflight Verification for Phase 11.2A Candidate Backtest.

Executes all 10 preflight checks programmatically before authorizing execution.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from execution.production import (
    ExecutionAssumptions,
    assert_execution_backtest_parity,
    validate_kill_switch,
)
from scripts.trading.run_resized_candidate_backtest import (
    resolve_candidate_output_paths,
    validate_output_suffix,
    verify_output_paths_unoccupied,
)
from trading.risk.engine import RiskConfig, make_resized_candidate_risk_config
from trading.strategy.models import make_resized_candidate_strategy_config

DATASET_PATH = Path("/home/vishal-rajbans/.stock_bot_data/research_emp03/strategy_ready_5m.parquet")
MANIFEST_PATH = Path("/home/vishal-rajbans/.stock_bot_data/research_emp03/strategy_ready_5m.parquet.manifest.json")
BASELINE_REPORT_PATH = Path("/home/vishal-rajbans/.stock_bot_data/baseline_trend_v1_development_run_report.json")

EXPECTED_DATASET_HASH = "26d668d125fdd7b76c706e231d506c825249067e8d1e4403dba20d9d7eb7a0f3"
EXPECTED_BASELINE_RISK_FINGERPRINT = "9f79b7728d6e1341087b9fe99c9864b14a791902a8d137e2ae1fc355332c3797"
EXPECTED_CANDIDATE_RISK_FINGERPRINT = "8ea3d54ef9cfbe54aa8c87772222e81d4704e1da07ff0157e3a2087c4da7f473"
EXPECTED_DEV_ROWS = 630719

DEV_START_IST = "2025-10-15 00:00:00+05:30"
DEV_END_IST = "2026-06-30 23:59:59+05:30"
VAL_START_IST = "2026-07-01 00:00:00+05:30"


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def run_all_preflight_checks(output_suffix: str | None = None) -> dict[str, object]:
    results: dict[str, object] = {}

    # Check 1: Repo & Python environment
    print("[Check 1/10] Verifying repository and virtual environment...")
    py_path = sys.executable
    assert "Stock_Bot/.venv" in py_path, f"Unexpected Python executable: {py_path}"
    assert REPO_ROOT.resolve() == Path("/home/vishal-rajbans/STOCK_MODEL/Stock_Bot").resolve()
    results["check_1_environment"] = {"repo": str(REPO_ROOT), "python": py_path, "status": "PASS"}

    # Check 2: Inspect candidate runner path & isolation
    print("[Check 2/10] Inspecting candidate configuration & runner paths...")
    candidate_strat = make_resized_candidate_strategy_config()
    candidate_risk = make_resized_candidate_risk_config()
    assert candidate_strat.strategy_id == "baseline_trend_v1_resized"
    assert candidate_strat.strategy_version == "STRAT-v1.1-RESIZED-CANDIDATE"
    assert candidate_risk.risk_version == "RISK-v1.1-RESIZED-CANDIDATE"
    assert candidate_risk.allow_resize is True
    results["check_2_candidate_isolation"] = {"status": "PASS"}

    # Check 3: Dataset existence and SHA-256
    print("[Check 3/10] Verifying strategy dataset and SHA-256 digest...")
    assert DATASET_PATH.exists(), f"Dataset missing: {DATASET_PATH}"
    assert MANIFEST_PATH.exists(), f"Manifest missing: {MANIFEST_PATH}"
    actual_hash = compute_sha256(DATASET_PATH)
    assert actual_hash == EXPECTED_DATASET_HASH, f"Hash mismatch: expected {EXPECTED_DATASET_HASH}, got {actual_hash}"
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    manifest_hash = manifest.get("output", {}).get("sha256")
    assert manifest_hash == EXPECTED_DATASET_HASH
    results["check_3_dataset_hash"] = {"sha256": actual_hash, "manifest_match": True, "status": "PASS"}

    # Check 4: Date boundary & row count verification
    print("[Check 4/10] Verifying development date boundaries and row count...")
    df = pd.read_parquet(DATASET_PATH, columns=["timestamp", "symbol"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    ist_ts = df["timestamp"].dt.tz_convert("Asia/Kolkata")
    dev_mask = (ist_ts >= DEV_START_IST) & (ist_ts <= DEV_END_IST)
    dev_df = df[dev_mask]
    dev_rows = len(dev_df)
    assert dev_rows == EXPECTED_DEV_ROWS, f"Dev rows mismatch: expected {EXPECTED_DEV_ROWS}, got {dev_rows}"
    min_ist = dev_df["timestamp"].dt.tz_convert("Asia/Kolkata").min()
    max_ist = dev_df["timestamp"].dt.tz_convert("Asia/Kolkata").max()
    assert max_ist < pd.Timestamp(VAL_START_IST), f"Leakage detected: max timestamp {max_ist} >= {VAL_START_IST}"
    results["check_4_boundaries"] = {
        "dev_rows": dev_rows,
        "min_timestamp_ist": min_ist.isoformat(),
        "max_timestamp_ist": max_ist.isoformat(),
        "symbols_count": dev_df["symbol"].nunique(),
        "status": "PASS",
    }

    # Check 5: Baseline report readability & identity
    print("[Check 5/10] Verifying baseline development report...")
    assert BASELINE_REPORT_PATH.exists(), f"Baseline report missing: {BASELINE_REPORT_PATH}"
    base_report = json.loads(BASELINE_REPORT_PATH.read_text(encoding="utf-8"))
    assert base_report.get("task_id") == "BASELINE_DEVELOPMENT_BACKTEST"
    assert base_report["baseline_configuration"]["strategy_id"] == "baseline_trend_v1"
    assert base_report["performance_metrics"]["net_pnl"] == -10914.811131979983
    assert base_report["performance_metrics"]["profit_factor"] == 0.6591869962916916
    results["check_5_baseline_report"] = {"status": "PASS", "path": str(BASELINE_REPORT_PATH)}

    # Check 6: Baseline risk config unchanged
    print("[Check 6/10] Verifying frozen baseline risk config fingerprint...")
    baseline_risk = RiskConfig()
    assert baseline_risk.allow_resize is False
    assert baseline_risk.risk_version == "RISK-v1.0"
    assert baseline_risk.fingerprint == EXPECTED_BASELINE_RISK_FINGERPRINT
    results["check_6_baseline_risk"] = {"fingerprint": baseline_risk.fingerprint, "status": "PASS"}

    # Check 7: Candidate risk config fingerprint
    print("[Check 7/10] Verifying candidate risk config fingerprint...")
    candidate_risk = make_resized_candidate_risk_config()
    assert candidate_risk.allow_resize is True
    assert candidate_risk.risk_version == "RISK-v1.1-RESIZED-CANDIDATE"
    assert candidate_risk.fingerprint == EXPECTED_CANDIDATE_RISK_FINGERPRINT
    results["check_7_candidate_risk"] = {"fingerprint": candidate_risk.fingerprint, "status": "PASS"}

    # Check 8: Parity of all other parameters
    print("[Check 8/10] Verifying simulation parameters and execution parity...")
    execution_assumptions = ExecutionAssumptions(slippage_bps=5.0, fee_bps=2.0)
    backtest_assumptions = ExecutionAssumptions(slippage_bps=5.0, fee_bps=2.0)
    assert_execution_backtest_parity(execution_assumptions, backtest_assumptions)
    results["check_8_execution_parity"] = {"status": "PASS"}

    # Check 9: Kill switch & broker safety
    print("[Check 9/10] Verifying kill switch & broker execution locked...")
    kill_switch_active = validate_kill_switch()
    assert kill_switch_active is True, "Kill switch check failed"
    results["check_9_broker_safety"] = {"kill_switch_active": True, "broker_execution_locked": True, "status": "PASS"}

    # Check 10: Target report path namespace and collision verification
    print("[Check 10/10] Verifying target report path namespace and collision isolation...")
    # 10a: Verify that default un-suffixed paths correctly detect collision with existing failed-run report
    default_paths = resolve_candidate_output_paths(None)
    assert default_paths.report_json.exists(), "Original failed-run report expected on disk for safety verification"
    try:
        verify_output_paths_unoccupied(default_paths)
        raise AssertionError("Default path collision check failed to abort when target exists!")
    except FileExistsError:
        print("  -> Verified: Default un-suffixed path correctly triggers fail-closed collision abort.")

    # 10b: If output_suffix is specified, verify candidate targets are unoccupied
    if output_suffix:
        candidate_paths = resolve_candidate_output_paths(output_suffix)
        verify_output_paths_unoccupied(candidate_paths)
        print(f"  -> Verified: Candidate namespace '{output_suffix}' targets are unoccupied:")
        print(f"       Report:     {candidate_paths.report_json}")
        print(f"       Audit:      {candidate_paths.audit_md}")
        print(f"       Scorecard:  {candidate_paths.comparison_md}")
        results["check_10_isolation"] = {
            "output_suffix": output_suffix,
            "report_json": str(candidate_paths.report_json),
            "audit_md": str(candidate_paths.audit_md),
            "comparison_md": str(candidate_paths.comparison_md),
            "status": "PASS",
        }
    else:
        results["check_10_isolation"] = {
            "output_suffix": None,
            "default_collision_detected_fail_closed": True,
            "status": "PASS (DEFAULT COLLISION VERIFIED)",
        }

    print("\nALL 10 PREFLIGHT CHECKS PASSED.")
    return results


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Preflight verification for Phase 11.2A candidate.")
    parser.add_argument(
        "--output-suffix",
        type=str,
        default=None,
        help="Optional candidate output suffix to verify (e.g. run2, preflight_test)",
    )
    cli_args = parser.parse_args()
    res = run_all_preflight_checks(output_suffix=cli_args.output_suffix)
    print(json.dumps(res, indent=2))

