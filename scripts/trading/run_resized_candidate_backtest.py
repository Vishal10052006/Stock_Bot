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
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import sys
import time

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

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
from trading.strategy.models import make_resized_candidate_strategy_config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_resized_candidate_backtest")

DATASET_PATH = Path("/home/vishal-rajbans/.stock_bot_data/research_emp03/strategy_ready_5m.parquet")
MANIFEST_PATH = Path("/home/vishal-rajbans/.stock_bot_data/research_emp03/strategy_ready_5m.parquet.manifest.json")
BASELINE_REPORT_PATH = Path("/home/vishal-rajbans/.stock_bot_data/baseline_trend_v1_development_run_report.json")
OUTPUT_REPORT_PATH = Path("/home/vishal-rajbans/.stock_bot_data/baseline_trend_v1_resized_development_run_report.json")
AUDIT_MD_PATH = Path("/home/vishal-rajbans/.stock_bot_data/baseline_trend_v1_resized_development_audit.md")
COMPARISON_MD_PATH = Path("/home/vishal-rajbans/.stock_bot_data/phase11_2a_resizing_comparison.md")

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


def main() -> int:
    start_time = time.time()
    logger.info("=" * 80)
    logger.info("STOCK_BOT — AUTHORIZED PHASE 11.2A CANDIDATE BACKTEST (RESIZED CANDIDATE)")
    logger.info("=" * 80)

    # 1. Mandatory Preflight Safety Checks
    logger.info("Executing mandatory safety pre-checks...")
    assert DATASET_PATH.exists(), f"Dataset missing: {DATASET_PATH}"
    assert MANIFEST_PATH.exists(), f"Manifest missing: {MANIFEST_PATH}"
    assert BASELINE_REPORT_PATH.exists(), f"Baseline report missing: {BASELINE_REPORT_PATH}"
    assert not OUTPUT_REPORT_PATH.exists(), f"Candidate report already exists: {OUTPUT_REPORT_PATH}"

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
    gross_exposure_violations = 0
    stop_risk_violations = 0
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

            # Invariant: gross exposure limit check
            # Note: 75,000 is 75% of 100k
            if notional > 75000.0 + 1e-6:
                gross_exposure_violations += 1

            # Effective stop loss risk check
            if s.stop_price is not None:
                stop_dist = abs(s.price - s.stop_price)
                eff_risk = qty * stop_dist
                if eff_risk > 500.0 + 1e-4:
                    stop_risk_violations += 1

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

    # Performance metrics
    metrics = calculate_metrics(result.outcomes)
    completed_trades = len(result.outcomes)

    total_duration = time.time() - start_time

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
    c3_passed = metrics.maximum_drawdown <= 15000.0 and metrics.maximum_drawdown_pct <= 15.0
    c4_passed = rejection_reduction_count > 0 and rejection_reduction_pct > 10.0
    c5_passed = (gross_exposure_violations == 0)
    c6_passed = (stop_risk_violations == 0) and (quantity_expansion_violations == 0)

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
            "starting_equity": backtest_config.starting_equity,
            "target_reward_risk": backtest_config.target_reward_risk,
            "partial_exit_fraction": backtest_config.partial_exit_fraction,
            "quantity_step": backtest_config.quantity_step,
            "max_holding_minutes": backtest_config.max_holding_minutes,
            "slippage_bps": 5.0,
            "fee_bps": 2.0,
            "broker_execution_locked": True,
        },
        "performance_metrics": {
            "net_pnl": metrics.net_pnl,
            "gross_pnl": metrics.gross_pnl,
            "profit_factor": metrics.profit_factor,
            "maximum_drawdown": metrics.maximum_drawdown,
            "maximum_drawdown_pct": metrics.maximum_drawdown_pct,
            "trade_count": completed_trades,
            "winning_trades": metrics.winning_trades,
            "losing_trades": metrics.losing_trades,
            "win_rate_pct": metrics.win_rate,
            "average_win": metrics.average_win,
            "average_loss": metrics.average_loss,
            "expectancy": metrics.expectancy,
            "total_slippage": metrics.total_slippage,
            "total_fees": metrics.total_fees,
            "turnover": metrics.turnover,
            "exposure_minutes": metrics.exposure_minutes,
            "sharpe_ratio": metrics.sharpe_ratio,
            "sortino_ratio": metrics.sortino_ratio,
        },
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
                "candidate_max_dd_pct": metrics.maximum_drawdown_pct,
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
                "violations_count": gross_exposure_violations,
            },
            "criterion_6_stop_risk_invariants": {
                "passed": c6_passed,
                "violations_count": stop_risk_violations + quantity_expansion_violations,
            },
        },
        "performance_timing": {
            "replay_duration_seconds": replay_duration,
            "rows_per_second": len(dev_df) / replay_duration,
            "total_runtime_seconds": total_duration,
        },
    }

    # Write output report
    OUTPUT_REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    logger.info("Saved candidate run report to %s", OUTPUT_REPORT_PATH)

    # Write audit markdown
    audit_md = f"""# Phase 11.2A Candidate Resizing Audit Trail
Generated: {report['generated_at_utc']}
Verdict: {verdict}

## 1. Summary of Execution
- Candidate Strategy: {candidate_strategy.strategy_id} ({candidate_strategy.strategy_version})
- Risk Version: {candidate_risk.risk_version} (allow_resize=True)
- Total Signals Evaluated: {total_steps}
- Orders Executed: {authorized_count} (vs Baseline: {base_decisions['orders_executed']})
- Completed Trade Outcomes: {completed_trades} (vs Baseline: {base_decisions['completed_trades']})
- Resized Approvals: {resized_decisions_count}
- Unresized Approvals: {unresized_approved_count}
- Gross Exposure Rejections: {cand_gross_rejections} (Baseline: {base_gross_rejections}, Reduction: {rejection_reduction_pct:.2f}%)

## 2. Invariant Violations
- Gross Exposure Violations (> ₹75,000): {gross_exposure_violations}
- Stop Loss Risk Violations (> ₹500): {stop_risk_violations}
- Quantity Inflation Violations: {quantity_expansion_violations}

## 3. Sample Resized Decisions
| Timestamp | Symbol | Direction | Price | Stop | Quantity | Notional | Resized |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
"""
    for r in resizing_audit_records[:40]:
        audit_md += f"| {r['timestamp']} | {r['symbol']} | {r['direction']} | ₹{r['entry_price']:.2f} | ₹{r['stop_price']:.2f} | {r['approved_quantity']} | ₹{r['approved_notional']:.2f} | {r['resized']} |\n"

    AUDIT_MD_PATH.write_text(audit_md, encoding="utf-8")
    logger.info("Saved audit markdown to %s", AUDIT_MD_PATH)

    # Write comparison markdown
    comparison_md = f"""# Phase 11.2A Development Run Comparison
**Baseline:** `baseline_trend_v1` (v1.0, allow_resize=False)  
**Candidate:** `baseline_trend_v1_resized` (STRAT-v1.1, allow_resize=True)  
**Verdict:** `{verdict}`  

## 1. Side-by-Side Performance Comparison
| Metric | Frozen Baseline | Resized Candidate | Delta |
| :--- | :--- | :--- | :--- |
| **Net P&L (₹)** | ₹{base_metrics['net_pnl']:,.2f} | ₹{metrics.net_pnl:,.2f} | ₹{metrics.net_pnl - base_metrics['net_pnl']:+,.2f} |
| **Gross P&L (₹)** | ₹{base_metrics['gross_pnl']:,.2f} | ₹{metrics.gross_pnl:,.2f} | ₹{metrics.gross_pnl - base_metrics['gross_pnl']:+,.2f} |
| **Profit Factor** | {base_metrics['profit_factor']:.3f} | {metrics.profit_factor:.3f} | {metrics.profit_factor - base_metrics['profit_factor']:+.3f} |
| **Max Drawdown (₹)** | ₹{base_metrics['maximum_drawdown']:,.2f} | ₹{metrics.maximum_drawdown:,.2f} | ₹{metrics.maximum_drawdown - base_metrics['maximum_drawdown']:+,.2f} |
| **Max Drawdown (%)** | {base_metrics['maximum_drawdown_pct']:.2f}% | {metrics.maximum_drawdown_pct:.2f}% | {metrics.maximum_drawdown_pct - base_metrics['maximum_drawdown_pct']:+.2f}% |
| **Trade Outcomes** | {base_decisions['completed_trades']} | {completed_trades} | {completed_trades - base_decisions['completed_trades']:+d} |
| **Orders Executed** | {base_decisions['orders_executed']} | {authorized_count} | {authorized_count - base_decisions['orders_executed']:+d} |
| **Win Rate** | {base_metrics['win_rate_pct']:.2f}% | {metrics.win_rate:.2f}% | {metrics.win_rate - base_metrics['win_rate_pct']:+.2f}% |
| **Average Win (₹)** | ₹{base_metrics['average_win']:,.2f} | ₹{metrics.average_win:,.2f} | ₹{metrics.average_win - base_metrics['average_win']:+,.2f} |
| **Average Loss (₹)** | ₹{base_metrics['average_loss']:,.2f} | ₹{metrics.average_loss:,.2f} | ₹{metrics.average_loss - base_metrics['average_loss']:+,.2f} |
| **Expectancy (₹)** | ₹{base_metrics['expectancy']:,.2f} | ₹{metrics.expectancy:,.2f} | ₹{metrics.expectancy - base_metrics['expectancy']:+,.2f} |
| **Slippage (₹)** | ₹{base_metrics['total_slippage']:,.2f} | ₹{metrics.total_slippage:,.2f} | ₹{metrics.total_slippage - base_metrics['total_slippage']:+,.2f} |
| **Fees (₹)** | ₹{base_metrics['total_fees']:,.2f} | ₹{metrics.total_fees:,.2f} | ₹{metrics.total_fees - base_metrics['total_fees']:+,.2f} |
| **Turnover (₹)** | ₹{base_metrics['turnover']:,.2f} | ₹{metrics.turnover:,.2f} | ₹{metrics.turnover - base_metrics['turnover']:+,.2f} |
| **Gross Exposure Vetoes** | {base_gross_rejections:,} | {cand_gross_rejections:,} | {cand_gross_rejections - base_gross_rejections:+d} ({rejection_reduction_pct:.2f}%) |

## 2. Pre-Registered Criteria Scorecard
1. **Net P&L Improvement (> -₹10,914.81):** {'PASS' if c1_passed else 'FAIL'} (₹{metrics.net_pnl:,.2f})
2. **Profit Factor Improvement (> 0.659):** {'PASS' if c2_passed else 'FAIL'} ({metrics.profit_factor:.3f})
3. **Max Drawdown Bounded (≤ ₹15,000 / 15%):** {'PASS' if c3_passed else 'FAIL'} (₹{metrics.maximum_drawdown:,.2f} / {metrics.maximum_drawdown_pct:.2f}%)
4. **Gross Exposure Rejection Reduction (Material):** {'PASS' if c4_passed else 'FAIL'} ({rejection_reduction_pct:.2f}% reduction, {rejection_reduction_count:,} fewer vetoes)
5. **Zero Gross Exposure Invariant Violations:** {'PASS' if c5_passed else 'FAIL'} ({gross_exposure_violations} violations)
6. **Zero Stop Loss Risk Invariant Violations:** {'PASS' if c6_passed else 'FAIL'} ({stop_risk_violations + quantity_expansion_violations} violations)

## 3. Final Conclusion
**{verdict}**
"""
    COMPARISON_MD_PATH.write_text(comparison_md, encoding="utf-8")
    logger.info("Saved comparison markdown to %s", COMPARISON_MD_PATH)

    logger.info("=" * 80)
    logger.info("PHASE 11.2A SINGLE CANDIDATE BACKTEST COMPLETE: %s", verdict)
    logger.info("=" * 80)
    return 0


if __name__ == "__main__":
    sys.exit(main())

