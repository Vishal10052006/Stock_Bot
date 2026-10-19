"""Authorized Candidate Backtest Execution: baseline_trend_v1_resized.

Executes ONE and only one deterministic offline backtest of baseline_trend_v1_resized
on the authorized development window (2025-10-15 through 2026-06-30 inclusive).

Strict research boundaries:
- Validation holdout (2026-07-01 to 2026-09-15) excluded.
- OOS quarantine (2026-09-16 to 2026-10-13) excluded.
- Broker execution disabled (pure in-memory simulation).
- Configuration frozen as pre-registered.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
import time

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import argparse

from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.metrics import calculate_metrics
from execution.production import (
    ExecutionAssumptions,
    assert_execution_backtest_parity,
    validate_kill_switch,
)
from trading.risk.engine import (
    RiskConfig,
    RiskEngine,
    make_resized_candidate_risk_config,
)
from trading.risk.aggregate_audit import (
    AggregateAuditResult,
    audit_aggregate_portfolio_invariants,
)
from trading.strategy.models import make_resized_candidate_strategy_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_resized_candidate_backtest")

DEFAULT_DATA_DIR = Path("/home/vishal-rajbans/.stock_bot_data")
DATASET_PATH = DEFAULT_DATA_DIR / "research_emp03" / "strategy_ready_5m.parquet"
MANIFEST_PATH = DEFAULT_DATA_DIR / "research_emp03" / "strategy_ready_5m.parquet.manifest.json"
BASELINE_REPORT_PATH = DEFAULT_DATA_DIR / "baseline_trend_v1_development_run_report.json"

DEFAULT_OUTPUT_REPORT_PATH = DEFAULT_DATA_DIR / "baseline_trend_v1_resized_development_run_report.json"
DEFAULT_AUDIT_MD_PATH = DEFAULT_DATA_DIR / "baseline_trend_v1_resized_development_audit.md"
DEFAULT_COMPARISON_MD_PATH = DEFAULT_DATA_DIR / "phase11_2a_resizing_comparison.md"

# Backwards compatibility module-level constants pointing to default paths
OUTPUT_REPORT_PATH = DEFAULT_OUTPUT_REPORT_PATH
AUDIT_MD_PATH = DEFAULT_AUDIT_MD_PATH
COMPARISON_MD_PATH = DEFAULT_COMPARISON_MD_PATH

VALID_SUFFIX_PATTERN = re.compile(r"^[a-zA-Z0-9_-]+$")
MAX_SUFFIX_LENGTH = 64

FROZEN_BASELINE_FILENAMES = frozenset({
    "baseline_trend_v1_development_run_report.json",
    "baseline_dev_evaluation_report.json",
    "baseline_dev_result.pkl",
    "baseline_preflight_report.json",
    "historical_5m_full_certification.json",
    "historical_5m_full_certification_report.json",
})


@dataclass(frozen=True)
class CandidateOutputPaths:
    """Resolved file paths for all candidate runner outputs."""

    report_json: Path
    audit_md: Path
    comparison_md: Path


def validate_output_suffix(suffix: str | None) -> str | None:
    """Strictly validate optional output suffix.

    Permits None (default). If supplied, rejects empty strings, path separators,
    traversal components, whitespace, and non-alphanumeric characters (except '-' and '_').
    """
    if suffix is None:
        return None
    if not isinstance(suffix, str):
        raise ValueError(f"Output suffix must be a string, got {type(suffix).__name__}")
    if len(suffix) == 0:
        raise ValueError("Output suffix cannot be empty when explicitly supplied.")
    if len(suffix) > MAX_SUFFIX_LENGTH:
        raise ValueError(f"Output suffix exceeds maximum length of {MAX_SUFFIX_LENGTH} characters: '{suffix}'")
    if "/" in suffix or "\\" in suffix or ".." in suffix:
        raise ValueError(f"Path traversal or directory separators forbidden in suffix: '{suffix}'")
    if not VALID_SUFFIX_PATTERN.match(suffix):
        raise ValueError(
            f"Invalid output suffix: '{suffix}'. Allowed characters are alphanumeric, hyphens, and underscores."
        )
    return suffix


def resolve_candidate_output_paths(
    suffix: str | None = None,
    base_dir: Path | None = None,
) -> CandidateOutputPaths:
    """Resolve and validate the full paths for all candidate runner outputs.

    Ensures all resolved paths remain strictly within the designated output directory
    and do not collide with frozen baseline artifacts.
    """
    validated = validate_output_suffix(suffix)
    root = (base_dir or DEFAULT_DATA_DIR).resolve()

    if validated is None:
        report_name = "baseline_trend_v1_resized_development_run_report.json"
        audit_name = "baseline_trend_v1_resized_development_audit.md"
        comp_name = "phase11_2a_resizing_comparison.md"
    else:
        report_name = f"baseline_trend_v1_resized_development_run_report_{validated}.json"
        audit_name = f"baseline_trend_v1_resized_development_audit_{validated}.md"
        comp_name = f"phase11_2a_resizing_comparison_{validated}.md"

    report_path = (root / report_name).resolve()
    audit_path = (root / audit_name).resolve()
    comp_path = (root / comp_name).resolve()

    # Security: Ensure paths remain inside root directory
    for path in (report_path, audit_path, comp_path):
        if path.parent != root:
            raise ValueError(f"Output path escapes designated directory ({root}): '{path}'")
        if path.name in FROZEN_BASELINE_FILENAMES:
            raise ValueError(f"Output path collides with frozen baseline artifact: '{path.name}'")

    return CandidateOutputPaths(
        report_json=report_path,
        audit_md=audit_path,
        comparison_md=comp_path,
    )


def verify_output_paths_unoccupied(paths: CandidateOutputPaths) -> None:
    """Fail-closed collision check: ensures NONE of the target outputs already exist.

    Must be called before dataset loading or backtest engine invocation.
    """
    existing: list[Path] = []
    for path in (paths.report_json, paths.audit_md, paths.comparison_md):
        if path.exists():
            existing.append(path)

    if existing:
        existing_str = ", ".join(str(p) for p in existing)
        raise FileExistsError(
            f"Fail-closed collision: candidate output target(s) already exist: {existing_str}. "
            "Aborting run to prevent accidental overwrite."
        )

DEV_START_IST = "2025-10-15 00:00:00+05:30"
DEV_END_IST = "2026-06-30 23:59:59+05:30"
VAL_START_IST = "2026-07-01 00:00:00+05:30"

EXPECTED_DATASET_HASH = "26d668d125fdd7b76c706e231d506c825249067e8d1e4403dba20d9d7eb7a0f3"
EXPECTED_BASELINE_RISK_FINGERPRINT = "9f79b7728d6e1341087b9fe99c9864b14a791902a8d137e2ae1fc355332c3797"
EXPECTED_CANDIDATE_RISK_FINGERPRINT = "8ea3d54ef9cfbe54aa8c87772222e81d4704e1da07ff0157e3a2087c4da7f473"
EXPECTED_DEV_ROWS = 630719


def compute_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_drawdown_pct(maximum_drawdown: float, starting_equity: float) -> float:
    """Calculate maximum drawdown percentage with safe zero/invalid equity handling."""
    if not isinstance(starting_equity, (int, float)) or starting_equity <= 0:
        return 0.0
    return (float(maximum_drawdown) / float(starting_equity)) * 100.0


def build_candidate_performance_dict(
    metrics: BacktestMetrics,
    starting_equity: float,
    completed_trades: int,
) -> dict[str, object]:
    """Assemble performance dictionary with correct drawdown pct and win rate pct."""
    max_dd = float(metrics.maximum_drawdown)
    max_dd_pct = compute_drawdown_pct(max_dd, starting_equity)
    pf = None if metrics.profit_factor == float("inf") else float(metrics.profit_factor)

    return {
        "net_pnl": float(metrics.net_pnl),
        "gross_pnl": float(metrics.gross_pnl),
        "profit_factor": pf,
        "maximum_drawdown": max_dd,
        "maximum_drawdown_pct": max_dd_pct,
        "trade_count": completed_trades,
        "winning_trades": int(metrics.winning_trades),
        "losing_trades": int(metrics.losing_trades),
        "win_rate_pct": float(metrics.win_rate) * 100.0,
        "average_win": float(metrics.average_win),
        "average_loss": float(metrics.average_loss),
        "expectancy": float(metrics.expectancy),
        "total_slippage": float(metrics.total_slippage),
        "total_fees": float(metrics.total_fees),
        "turnover": float(metrics.turnover),
        "exposure_minutes": float(metrics.exposure_minutes),
        "sharpe_ratio": float(metrics.sharpe_ratio),
        "sortino_ratio": float(metrics.sortino_ratio),
    }


def render_candidate_audit_markdown(
    *,
    report: dict[str, object],
    verdict: str,
    strategy_id: str,
    strategy_version: str,
    risk_version: str,
    output_suffix: str | None,
    total_steps: int,
    authorized_count: int,
    base_orders_executed: int,
    completed_trades: int,
    base_completed_trades: int,
    resized_decisions_count: int,
    unresized_approved_count: int,
    cand_gross_rejections: int,
    base_gross_rejections: int,
    rejection_reduction_pct: float,
    gross_exposure_violations: int,
    single_order_exposure_violations: int,
    position_count_violations: int,
    daily_trade_violations: int,
    stop_risk_violations: int,
    quantity_expansion_violations: int,
    resizing_audit_records: list[dict[str, object]],
) -> str:
    """Render the detailed candidate resizing audit trail markdown."""
    audit_md = f"""# Phase 11.2A Candidate Resizing Audit Trail
Generated: {report.get('generated_at_utc', '')}
Verdict: {verdict}

## 1. Summary of Execution
- Candidate Strategy: {strategy_id} ({strategy_version})
- Risk Version: {risk_version} (allow_resize=True)
- Output Suffix: {output_suffix}
- Total Signals Evaluated: {total_steps}
- Orders Executed: {authorized_count} (vs Baseline: {base_orders_executed})
- Completed Trade Outcomes: {completed_trades} (vs Baseline: {base_completed_trades})
- Resized Approvals: {resized_decisions_count}
- Unresized Approvals: {unresized_approved_count}
- Gross Exposure Rejections: {cand_gross_rejections} (Baseline: {base_gross_rejections}, Reduction: {rejection_reduction_pct:.2f}%)

## 2. Invariant Violations
- Aggregate Gross Exposure Violations (> ₹75,000): {gross_exposure_violations}
- Single-Order Gross Exposure Violations (> ₹75,000): {single_order_exposure_violations}
- Max Open Position Violations (> 3): {position_count_violations}
- Daily Trade Entry Violations (> 5): {daily_trade_violations}
- Stop Loss Risk Violations: {stop_risk_violations}
- Quantity Inflation Violations: {quantity_expansion_violations}

## 3. Sample Resized Decisions
| Timestamp | Symbol | Direction | Price | Stop | Quantity | Notional | Resized |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
"""
    for r in resizing_audit_records[:40]:
        audit_md += f"| {r['timestamp']} | {r['symbol']} | {r['direction']} | ₹{r['entry_price']:.2f} | ₹{r['stop_price']:.2f} | {r['approved_quantity']} | ₹{r['approved_notional']:.2f} | {r['resized']} |\n"
    return audit_md


def render_candidate_comparison_markdown(
    *,
    output_suffix: str | None,
    verdict: str,
    base_metrics: dict[str, object],
    cand_perf: dict[str, object],
    base_decisions: dict[str, object],
    cand_max_dd_pct: float,
    cand_win_rate_pct: float,
    completed_trades: int,
    authorized_count: int,
    cand_gross_rejections: int,
    base_gross_rejections: int,
    rejection_reduction_pct: float,
    rejection_reduction_count: int,
    c1_passed: bool,
    c2_passed: bool,
    c3_passed: bool,
    c4_passed: bool,
    c5_passed: bool,
    c6_passed: bool,
    total_c5_violations: int,
    total_c6_violations: int,
) -> str:
    """Render the candidate vs baseline comparison scorecard markdown."""
    base_net_pnl = float(base_metrics.get("net_pnl", 0.0))
    cand_net_pnl = float(cand_perf.get("net_pnl", 0.0))
    base_gross_pnl = float(base_metrics.get("gross_pnl", 0.0))
    cand_gross_pnl = float(cand_perf.get("gross_pnl", 0.0))
    base_pf = float(base_metrics.get("profit_factor", 0.0))
    cand_pf = float(cand_perf.get("profit_factor", 0.0) or 0.0)
    base_max_dd = float(base_metrics.get("maximum_drawdown", 0.0))
    cand_max_dd = float(cand_perf.get("maximum_drawdown", 0.0))
    base_max_dd_pct = float(base_metrics.get("maximum_drawdown_pct", 0.0))
    base_completed = int(base_decisions.get("completed_trades", 0))
    base_orders = int(base_decisions.get("orders_executed", 0))
    base_win_rate = float(base_metrics.get("win_rate_pct", 0.0))
    base_avg_win = float(base_metrics.get("average_win", 0.0))
    cand_avg_win = float(cand_perf.get("average_win", 0.0))
    base_avg_loss = float(base_metrics.get("average_loss", 0.0))
    cand_avg_loss = float(cand_perf.get("average_loss", 0.0))
    base_expectancy = float(base_metrics.get("expectancy", 0.0))
    cand_expectancy = float(cand_perf.get("expectancy", 0.0))
    base_slippage = float(base_metrics.get("total_slippage", 0.0))
    cand_slippage = float(cand_perf.get("total_slippage", 0.0))
    base_fees = float(base_metrics.get("total_fees", 0.0))
    cand_fees = float(cand_perf.get("total_fees", 0.0))
    base_turnover = float(base_metrics.get("turnover", 0.0))
    cand_turnover = float(cand_perf.get("turnover", 0.0))

    return f"""# Phase 11.2A Development Run Comparison
**Baseline:** `baseline_trend_v1` (v1.0, allow_resize=False)
**Candidate:** `baseline_trend_v1_resized` (STRAT-v1.1, allow_resize=True)
**Output Suffix:** `{output_suffix}`
**Verdict:** `{verdict}`

## 1. Side-by-Side Performance Comparison
| Metric | Frozen Baseline | Resized Candidate | Delta |
| :--- | :--- | :--- | :--- |
| **Net P&L (₹)** | ₹{base_net_pnl:,.2f} | ₹{cand_net_pnl:,.2f} | ₹{cand_net_pnl - base_net_pnl:+,.2f} |
| **Gross P&L (₹)** | ₹{base_gross_pnl:,.2f} | ₹{cand_gross_pnl:,.2f} | ₹{cand_gross_pnl - base_gross_pnl:+,.2f} |
| **Profit Factor** | {base_pf:.3f} | {cand_pf:.3f} | {cand_pf - base_pf:+.3f} |
| **Max Drawdown (₹)** | ₹{base_max_dd:,.2f} | ₹{cand_max_dd:,.2f} | ₹{cand_max_dd - base_max_dd:+,.2f} |
| **Max Drawdown (%)** | {base_max_dd_pct:.2f}% | {cand_max_dd_pct:.2f}% | {cand_max_dd_pct - base_max_dd_pct:+.2f}% |
| **Trade Outcomes** | {base_completed} | {completed_trades} | {completed_trades - base_completed:+d} |
| **Orders Executed** | {base_orders} | {authorized_count} | {authorized_count - base_orders:+d} |
| **Win Rate** | {base_win_rate:.2f}% | {cand_win_rate_pct:.2f}% | {cand_win_rate_pct - base_win_rate:+.2f}% |
| **Average Win (₹)** | ₹{base_avg_win:,.2f} | ₹{cand_avg_win:,.2f} | ₹{cand_avg_win - base_avg_win:+,.2f} |
| **Average Loss (₹)** | ₹{base_avg_loss:,.2f} | ₹{cand_avg_loss:,.2f} | ₹{cand_avg_loss - base_avg_loss:+,.2f} |
| **Expectancy (₹)** | ₹{base_expectancy:,.2f} | ₹{cand_expectancy:,.2f} | ₹{cand_expectancy - base_expectancy:+,.2f} |
| **Slippage (₹)** | ₹{base_slippage:,.2f} | ₹{cand_slippage:,.2f} | ₹{cand_slippage - base_slippage:+,.2f} |
| **Fees (₹)** | ₹{base_fees:,.2f} | ₹{cand_fees:,.2f} | ₹{cand_fees - base_fees:+,.2f} |
| **Turnover (₹)** | ₹{base_turnover:,.2f} | ₹{cand_turnover:,.2f} | ₹{cand_turnover - base_turnover:+,.2f} |
| **Gross Exposure Vetoes** | {base_gross_rejections:,} | {cand_gross_rejections:,} | {cand_gross_rejections - base_gross_rejections:+d} ({rejection_reduction_pct:.2f}%) |

## 2. Pre-Registered Criteria Scorecard
1. **Net P&L Improvement (> -₹10,914.81):** {'PASS' if c1_passed else 'FAIL'} (₹{cand_net_pnl:,.2f})
2. **Profit Factor Improvement (> 0.659):** {'PASS' if c2_passed else 'FAIL'} ({cand_pf:.3f})
3. **Max Drawdown Bounded (≤ ₹15,000 / 15%):** {'PASS' if c3_passed else 'FAIL'} (₹{cand_max_dd:,.2f} / {cand_max_dd_pct:.2f}%)
4. **Gross Exposure Rejection Reduction (Material):** {'PASS' if c4_passed else 'FAIL'} ({rejection_reduction_pct:.2f}% reduction, {rejection_reduction_count:,} fewer vetoes)
5. **Zero Gross Exposure & Portfolio Invariant Violations:** {'PASS' if c5_passed else 'FAIL'} ({total_c5_violations} violations)
6. **Zero Stop Loss Risk Invariant Violations:** {'PASS' if c6_passed else 'FAIL'} ({total_c6_violations} violations)

## 3. Final Conclusion
**{verdict}**
"""


def write_candidate_reporting_artifacts(
    *,
    output_paths: CandidateOutputPaths,
    report: dict[str, object],
    audit_md: str,
    comparison_md: str,
) -> None:
    """Safely write candidate reporting artifacts with fail-closed cleanup on error.

    Ensures that if writing any artifact fails, any partially written artifacts
    for this namespace are removed so that incomplete or misleading success
    artifacts are never left on disk.
    """
    written_files: list[Path] = []
    try:
        # Pre-validate JSON serialization before touching any file on disk
        report_text = json.dumps(report, indent=2)

        output_paths.report_json.write_text(report_text, encoding="utf-8")
        written_files.append(output_paths.report_json)
        logger.info("Saved candidate run report to %s", output_paths.report_json)

        output_paths.audit_md.write_text(audit_md, encoding="utf-8")
        written_files.append(output_paths.audit_md)
        logger.info("Saved audit markdown to %s", output_paths.audit_md)

        output_paths.comparison_md.write_text(comparison_md, encoding="utf-8")
        written_files.append(output_paths.comparison_md)
        logger.info("Saved comparison markdown to %s", output_paths.comparison_md)
    except Exception as exc:
        for p in written_files:
            try:
                if p.exists():
                    p.unlink()
                    logger.warning("Cleaned up partial artifact after failure: %s", p)
            except OSError:
                pass
        raise RuntimeError(f"Failed writing candidate artifacts: {exc}") from exc


def main(argv: list[str] | None = None) -> int:
    start_time = time.time()
    logger.info("=" * 80)
    logger.info("STOCK_BOT — AUTHORIZED PHASE 11.2A CANDIDATE BACKTEST (RESIZED CANDIDATE)")
    logger.info("=" * 80)

    parser = argparse.ArgumentParser(
        description="Run Phase 11.2A candidate backtest with isolated output namespace."
    )
    parser.add_argument(
        "--output-suffix",
        type=str,
        default=None,
        help="Optional unique suffix for all candidate output files (e.g. run2, exp01).",
    )
    parsed_args = parser.parse_args(argv)

    # 1. Output Namespace Resolution & Fail-Closed Collision Checks
    logger.info("Resolving candidate output paths and performing fail-closed collision checks...")
    output_paths = resolve_candidate_output_paths(suffix=parsed_args.output_suffix)
    verify_output_paths_unoccupied(output_paths)
    logger.info("Target output paths verified unoccupied:")
    logger.info("  JSON Report: %s", output_paths.report_json)
    logger.info("  Audit Trail: %s", output_paths.audit_md)
    logger.info("  Scorecard:   %s", output_paths.comparison_md)

    # 2. Mandatory Preflight Safety Checks
    logger.info("Executing mandatory safety pre-checks...")
    assert DATASET_PATH.exists(), f"Dataset missing: {DATASET_PATH}"
    assert MANIFEST_PATH.exists(), f"Manifest missing: {MANIFEST_PATH}"
    assert BASELINE_REPORT_PATH.exists(), f"Baseline report missing: {BASELINE_REPORT_PATH}"

    # Verify hashes
    actual_hash = compute_sha256(DATASET_PATH)
    assert actual_hash == EXPECTED_DATASET_HASH, f"Hash mismatch: expected {EXPECTED_DATASET_HASH}, got {actual_hash}"

    # Verify baseline risk config
    baseline_risk = RiskConfig()
    assert baseline_risk.fingerprint == EXPECTED_BASELINE_RISK_FINGERPRINT, "Baseline risk fingerprint mismatch"

    # Verify candidate risk config
    candidate_strategy = make_resized_candidate_strategy_config()
    backtest_config = BacktestConfig(
        starting_equity=100_000.0,
        target_reward_risk=1.50,
        partial_exit_fraction=0.50,
        quantity_step=1.0,
        max_holding_minutes=60.0,
    )
    candidate_risk = make_resized_candidate_risk_config(
        target_multiple_r=backtest_config.target_reward_risk,
        quantity_step=backtest_config.quantity_step,
    )
    # Ensure default candidate fingerprint matches
    default_candidate_risk = make_resized_candidate_risk_config()
    assert default_candidate_risk.fingerprint == EXPECTED_CANDIDATE_RISK_FINGERPRINT, "Candidate risk fingerprint mismatch"
    assert candidate_risk.allow_resize is True

    # Parity & kill switch
    execution_assumptions = ExecutionAssumptions(slippage_bps=5.0, fee_bps=2.0)
    backtest_assumptions = ExecutionAssumptions(slippage_bps=5.0, fee_bps=2.0)
    assert_execution_backtest_parity(execution_assumptions, backtest_assumptions)
    kill_switch_active = validate_kill_switch()
    assert kill_switch_active is True, "Kill switch is not active"

    # Read baseline report for control
    baseline_report = json.loads(BASELINE_REPORT_PATH.read_text(encoding="utf-8"))

    # 2. Dataset Slicing & Boundary Verification
    logger.info("Loading strategy dataset from %s...", DATASET_PATH)
    full_df = pd.read_parquet(DATASET_PATH)
    full_df["timestamp"] = pd.to_datetime(full_df["timestamp"], utc=True)
    ist_timestamps = full_df["timestamp"].dt.tz_convert("Asia/Kolkata")

    dev_mask = (ist_timestamps >= DEV_START_IST) & (ist_timestamps <= DEV_END_IST)
    dev_df = full_df[dev_mask].sort_values(["timestamp", "symbol"], kind="stable").reset_index(drop=True)

    assert len(dev_df) == EXPECTED_DEV_ROWS, f"Dev rows mismatch: expected {EXPECTED_DEV_ROWS}, got {len(dev_df)}"
    min_ts_ist = dev_df["timestamp"].dt.tz_convert("Asia/Kolkata").min()
    max_ts_ist = dev_df["timestamp"].dt.tz_convert("Asia/Kolkata").max()
    assert max_ts_ist < pd.Timestamp(VAL_START_IST), f"Leakage detected: max timestamp {max_ts_ist} crosses into {VAL_START_IST}"

    logger.info("Development dataset boundaries verified: %d rows from %s to %s", len(dev_df), min_ts_ist.isoformat(), max_ts_ist.isoformat())

    # 3. Instantiate Engine & Execute Single Simulation Replay
    candidate_risk_engine = RiskEngine(config=candidate_risk)
    engine = HistoricalBacktestEngine(
        config=backtest_config,
        strategy_config=candidate_strategy,
        risk_engine=candidate_risk_engine,
    )

    logger.info("Starting candidate simulation replay...")
    replay_start = time.time()
    result = engine.run(dev_df)
    replay_duration = time.time() - replay_start
    logger.info("Candidate simulation completed in %.2f seconds (%.1f rows/s).", replay_duration, len(dev_df) / replay_duration)

    # 4. Invariant Auditing & Decision Analysis
    logger.info("Auditing resizing decisions and mathematical invariants...")
    total_steps = len(result.steps)
    strategy_directions = Counter(s.strategy.direction.value for s in result.steps)
    candidate_signals = strategy_directions.get("LONG", 0) + strategy_directions.get("SHORT", 0)

    risk_decisions = Counter(s.risk.status.value for s in result.steps)
    risk_approvals = risk_decisions.get("APPROVED", 0)
    risk_rejections = risk_decisions.get("REJECTED", 0)
    rejection_reasons = Counter(s.risk.reason for s in result.steps if s.risk.status.value == "REJECTED")

    execution_authorizations = Counter(s.authorization.status.value for s in result.steps)
    authorized_count = execution_authorizations.get("AUTHORIZED", 0)

    # Detailed resizing invariant audit
    resized_decisions_count = 0
    unresized_approved_count = 0
    quantity_expansion_violations = 0

    resizing_audit_records: list[dict[str, object]] = []

    for s in result.steps:
        r = s.risk
        if r.status.value == "APPROVED":
            qty = r.approved_quantity
            notional = r.approved_notional
            resized = r.resized
            if resized:
                resized_decisions_count += 1
            else:
                unresized_approved_count += 1

            # Invariant: approved quantity must be positive
            if qty <= 0:
                quantity_expansion_violations += 1

            if len(resizing_audit_records) < 500:  # sample records for audit artifact
                resizing_audit_records.append({
                    "timestamp": s.timestamp.isoformat(),
                    "symbol": s.symbol,
                    "direction": s.strategy.direction.value,
                    "entry_price": s.price,
                    "stop_price": s.stop_price,
                    "approved_quantity": qty,
                    "approved_notional": notional,
                    "resized": resized,
                })

    # Comprehensive aggregate and per-trade portfolio invariant audit
    aggregate_audit = audit_aggregate_portfolio_invariants(
        result,
        max_gross_exposure_limit=75000.0,
        max_open_positions_limit=3,
        max_trades_per_day_limit=5,
        risk_per_trade=candidate_risk.risk_per_trade,
    )
    gross_exposure_violations = aggregate_audit.gross_exposure_violations
    single_order_exposure_violations = aggregate_audit.single_order_exposure_violations
    position_count_violations = aggregate_audit.position_count_violations
    daily_trade_violations = aggregate_audit.daily_trade_violations
    stop_risk_violations = aggregate_audit.stop_risk_violations

    # Performance metrics
    metrics = calculate_metrics(result.outcomes)
    completed_trades = len(result.outcomes)

    total_duration = time.time() - start_time

    cand_perf = build_candidate_performance_dict(
        metrics=metrics,
        starting_equity=backtest_config.starting_equity,
        completed_trades=completed_trades,
    )
    cand_max_dd_pct = float(cand_perf["maximum_drawdown_pct"])
    cand_win_rate_pct = float(cand_perf["win_rate_pct"])

    # Comparison metrics vs baseline
    base_metrics = baseline_report["performance_metrics"]
    base_decisions = baseline_report["decision_and_risk_counts"]
    base_gross_rejections = base_decisions["risk_rejection_reasons"].get("Maximum gross exposure would be exceeded.", 0)
    cand_gross_rejections = rejection_reasons.get("Maximum gross exposure would be exceeded.", 0)
    rejection_reduction_count = base_gross_rejections - cand_gross_rejections
    rejection_reduction_pct = (rejection_reduction_count / base_gross_rejections * 100.0) if base_gross_rejections > 0 else 0.0

    # 5. Pre-registered Acceptance Criteria Evaluation
    c1_passed = metrics.net_pnl > base_metrics["net_pnl"]
    c2_passed = metrics.profit_factor > base_metrics["profit_factor"]
    c3_passed = metrics.maximum_drawdown <= 15000.0 and cand_max_dd_pct <= 15.0
    c4_passed = rejection_reduction_count > 0 and rejection_reduction_pct > 10.0
    c5_passed = (
        gross_exposure_violations == 0
        and single_order_exposure_violations == 0
        and position_count_violations == 0
        and daily_trade_violations == 0
    )
    c6_passed = (stop_risk_violations == 0) and (quantity_expansion_violations == 0)
    total_c5_violations = (
        gross_exposure_violations
        + single_order_exposure_violations
        + position_count_violations
        + daily_trade_violations
    )
    total_c6_violations = stop_risk_violations + quantity_expansion_violations

    all_criteria_met = all([c1_passed, c2_passed, c3_passed, c4_passed, c5_passed, c6_passed])
    verdict = (
        "CANDIDATE PASSES PRE-REGISTERED DEVELOPMENT CRITERIA"
        if all_criteria_met
        else "CANDIDATE FAILS PRE-REGISTERED DEVELOPMENT CRITERIA"
    )

    # 6. Build Final Report Payload
    report = {
        "schema_version": "1.0",
        "task_id": "PHASE_11_2A_RESIZED_CANDIDATE_BACKTEST",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "execution_status": "COMPLETED",
        "execution_mode": "DETERMINISTIC_OFFLINE_SIMULATION",
        "verdict": verdict,
        "preflight_and_safety_audit": {
            "dataset_sha256": actual_hash,
            "expected_dataset_sha256": EXPECTED_DATASET_HASH,
            "baseline_risk_fingerprint": baseline_risk.fingerprint,
            "candidate_risk_fingerprint": candidate_risk.fingerprint,
            "kill_switch_active": True,
            "live_broker_execution_locked": True,
            "execution_parity": True,
        },
        "dataset_boundaries": {
            "period": "DEVELOPMENT_ONLY",
            "start_ist": min_ts_ist.isoformat(),
            "end_ist": max_ts_ist.isoformat(),
            "total_rows": len(dev_df),
            "symbols_count": dev_df["symbol"].nunique(),
            "symbols": sorted(dev_df["symbol"].unique().tolist()),
            "validation_excluded": True,
            "oos_quarantine_excluded": True,
        },
        "candidate_configuration": {
            "strategy_id": candidate_strategy.strategy_id,
            "strategy_version": candidate_strategy.strategy_version,
            "risk_version": candidate_risk.risk_version,
            "allow_resize": candidate_risk.allow_resize,
            "output_suffix": parsed_args.output_suffix,
            "output_paths": {
                "report_json": str(output_paths.report_json),
                "audit_md": str(output_paths.audit_md),
                "comparison_md": str(output_paths.comparison_md),
            },
            "starting_equity": backtest_config.starting_equity,
            "target_reward_risk": backtest_config.target_reward_risk,
            "partial_exit_fraction": backtest_config.partial_exit_fraction,
            "quantity_step": backtest_config.quantity_step,
            "max_holding_minutes": backtest_config.max_holding_minutes,
            "slippage_bps": 5.0,
            "fee_bps": 2.0,
            "broker_execution_locked": True,
        },
        "performance_metrics": cand_perf,
        "decision_and_risk_counts": {
            "total_step_rows": total_steps,
            "candidate_signals_total": candidate_signals,
            "risk_evaluations_total": total_steps,
            "risk_approvals": risk_approvals,
            "risk_rejections": risk_rejections,
            "orders_executed": authorized_count,
            "completed_trades": completed_trades,
            "resized_approvals_count": resized_decisions_count,
            "unresized_approvals_count": unresized_approved_count,
            "risk_rejection_reasons": dict(rejection_reasons),
        },
        "acceptance_criteria_evaluation": {
            "criterion_1_net_pnl_improved": {
                "passed": c1_passed,
                "candidate": metrics.net_pnl,
                "baseline": base_metrics["net_pnl"],
            },
            "criterion_2_profit_factor_improved": {
                "passed": c2_passed,
                "candidate": metrics.profit_factor,
                "baseline": base_metrics["profit_factor"],
            },
            "criterion_3_drawdown_bounded": {
                "passed": c3_passed,
                "candidate_max_dd": metrics.maximum_drawdown,
                "candidate_max_dd_pct": cand_max_dd_pct,
                "limit_inr": 15000.0,
                "limit_pct": 15.0,
            },
            "criterion_4_rejection_reduction": {
                "passed": c4_passed,
                "candidate_gross_rejections": cand_gross_rejections,
                "baseline_gross_rejections": base_gross_rejections,
                "reduction_count": rejection_reduction_count,
                "reduction_pct": rejection_reduction_pct,
                "additional_approvals": risk_approvals - base_decisions["risk_approvals"],
                "additional_orders": authorized_count - base_decisions["orders_executed"],
            },
            "criterion_5_gross_exposure_invariants": {
                "passed": c5_passed,
                "violations_count": (
                    gross_exposure_violations
                    + single_order_exposure_violations
                    + position_count_violations
                    + daily_trade_violations
                ),
                "aggregate_gross_exposure_violations": gross_exposure_violations,
                "single_order_exposure_violations": single_order_exposure_violations,
                "position_count_violations": position_count_violations,
                "daily_trade_violations": daily_trade_violations,
                "peak_aggregate_gross_exposure": aggregate_audit.peak_aggregate_gross_exposure,
                "peak_concurrent_open_positions": aggregate_audit.peak_concurrent_open_positions,
                "peak_daily_filled_trades": aggregate_audit.peak_daily_filled_trades,
            },
            "criterion_6_stop_risk_invariants": {
                "passed": c6_passed,
                "violations_count": stop_risk_violations + quantity_expansion_violations,
                "stop_risk_violations": stop_risk_violations,
                "quantity_expansion_violations": quantity_expansion_violations,
            },
        },
        "performance_timing": {
            "replay_duration_seconds": replay_duration,
            "rows_per_second": len(dev_df) / replay_duration,
            "total_runtime_seconds": total_duration,
        },
    }

    # Write output artifacts via fail-safe transaction writer
    audit_md = render_candidate_audit_markdown(
        report=report,
        verdict=verdict,
        strategy_id=candidate_strategy.strategy_id,
        strategy_version=candidate_strategy.strategy_version,
        risk_version=candidate_risk.risk_version,
        output_suffix=parsed_args.output_suffix,
        total_steps=total_steps,
        authorized_count=authorized_count,
        base_orders_executed=int(base_decisions.get("orders_executed", 0)),
        completed_trades=completed_trades,
        base_completed_trades=int(base_decisions.get("completed_trades", 0)),
        resized_decisions_count=resized_decisions_count,
        unresized_approved_count=unresized_approved_count,
        cand_gross_rejections=cand_gross_rejections,
        base_gross_rejections=base_gross_rejections,
        rejection_reduction_pct=rejection_reduction_pct,
        gross_exposure_violations=gross_exposure_violations,
        single_order_exposure_violations=single_order_exposure_violations,
        position_count_violations=position_count_violations,
        daily_trade_violations=daily_trade_violations,
        stop_risk_violations=stop_risk_violations,
        quantity_expansion_violations=quantity_expansion_violations,
        resizing_audit_records=resizing_audit_records,
    )

    comparison_md = render_candidate_comparison_markdown(
        output_suffix=parsed_args.output_suffix,
        verdict=verdict,
        base_metrics=base_metrics,
        cand_perf=cand_perf,
        base_decisions=base_decisions,
        cand_max_dd_pct=cand_max_dd_pct,
        cand_win_rate_pct=cand_win_rate_pct,
        completed_trades=completed_trades,
        authorized_count=authorized_count,
        cand_gross_rejections=cand_gross_rejections,
        base_gross_rejections=base_gross_rejections,
        rejection_reduction_pct=rejection_reduction_pct,
        rejection_reduction_count=rejection_reduction_count,
        c1_passed=c1_passed,
        c2_passed=c2_passed,
        c3_passed=c3_passed,
        c4_passed=c4_passed,
        c5_passed=c5_passed,
        c6_passed=c6_passed,
        total_c5_violations=total_c5_violations,
        total_c6_violations=total_c6_violations,
    )

    write_candidate_reporting_artifacts(
        output_paths=output_paths,
        report=report,
        audit_md=audit_md,
        comparison_md=comparison_md,
    )

    logger.info("=" * 80)
    logger.info("PHASE 11.2A SINGLE CANDIDATE BACKTEST COMPLETE: %s", verdict)
    logger.info("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())

