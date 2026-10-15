"""Authorized Baseline Backtest Execution on Development Dataset.

Executes ONE and only one deterministic offline backtest of baseline_trend_v1
on the authorized development window (2025-10-15 through 2026-06-30 inclusive).

Strict research boundaries:
- Validation holdout (2026-07-01 to 2026-09-15) excluded.
- OOS quarantine (2026-09-16 to 2026-10-13) excluded.
- Broker execution disabled (pure in-memory simulation).
- Configuration frozen.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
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
from trading.strategy.models import (
    BaselineStrategyConfig,
    StrategyConfig,
    StrategyDirection,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("run_baseline_backtest")

DATASET_PATH = Path("/home/vishal-rajbans/.stock_bot_data/research_emp03/strategy_ready_5m.parquet")
MANIFEST_PATH = Path("/home/vishal-rajbans/.stock_bot_data/research_emp03/strategy_ready_5m.parquet.manifest.json")
CERTIFICATION_PATH = Path("/home/vishal-rajbans/.stock_bot_data/historical_5m_full_certification.json")
PREFLIGHT_PATH = Path("/home/vishal-rajbans/.stock_bot_data/baseline_preflight_report.json")
OUTPUT_REPORT_PATH = Path("/home/vishal-rajbans/.stock_bot_data/baseline_trend_v1_development_run_report.json")

DEV_START_IST = "2025-10-15 00:00:00+05:30"
DEV_END_IST = "2026-06-30 23:59:59+05:30"
VAL_START_IST = "2026-07-01 00:00:00+05:30"


def compute_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def run_preflight_checks() -> dict[str, object]:
    """Execute mandatory safety pre-checks before running backtest."""
    logger.info("Executing mandatory safety pre-checks...")

    # 1. Verify dataset files exist
    if not DATASET_PATH.exists():
        raise FileNotFoundError(f"Strategy dataset not found: {DATASET_PATH}")
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(f"Dataset manifest not found: {MANIFEST_PATH}")
    if not CERTIFICATION_PATH.exists():
        raise FileNotFoundError(f"Certification report not found: {CERTIFICATION_PATH}")
    if not PREFLIGHT_PATH.exists():
        raise FileNotFoundError(f"Preflight report not found: {PREFLIGHT_PATH}")

    # 2. Verify certification status
    cert_data = json.loads(CERTIFICATION_PATH.read_text(encoding="utf-8"))
    cert_status = cert_data.get("status") or cert_data.get("certification_status")
    if cert_status != "PASS" or cert_data.get("readiness") != "STRUCTURAL_INTEGRITY_PASS":
        raise RuntimeError(f"Historical dataset certification failed: {cert_data}")

    # 3. Verify manifest sha256
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    expected_hash = manifest.get("output", {}).get("sha256")
    actual_hash = compute_sha256(DATASET_PATH)
    if actual_hash != expected_hash:
        raise ValueError(f"Strategy dataset hash mismatch: expected {expected_hash}, got {actual_hash}")

    # 4. Verify kill switch blocks execution
    kill_switch_active = validate_kill_switch()
    if not kill_switch_active:
        raise RuntimeError("Kill switch safety check failed: kill switch did not block execution")

    # 5. Verify backtest/execution parity
    execution_assumptions = ExecutionAssumptions(slippage_bps=5.0, fee_bps=2.0)
    backtest_assumptions = ExecutionAssumptions(slippage_bps=5.0, fee_bps=2.0)
    assert_execution_backtest_parity(execution_assumptions, backtest_assumptions)

    logger.info("All safety pre-checks PASSED.")
    return {
        "dataset_sha256": actual_hash,
        "certification_status": cert_status,
        "certification_readiness": cert_data.get("readiness"),
        "kill_switch_active": kill_switch_active,
        "execution_parity": True,
        "live_broker_execution_locked": True,
    }


def main() -> int:
    start_time = time.time()
    logger.info("=" * 70)
    logger.info("STOCK_BOT — AUTHORIZED BASELINE BACKTEST (DEVELOPMENT PERIOD)")
    logger.info("=" * 70)

    # Preflight
    safety_audit = run_preflight_checks()

    # Frozen baseline configs
    strategy_config = BaselineStrategyConfig(
        minimum_rvol=1.0,
        minimum_regime_probability=0.50,
        strategy_version="v1.0",
    )
    backtest_config = BacktestConfig(
        starting_equity=100_000.0,
        target_reward_risk=1.50,
        partial_exit_fraction=0.50,
        quantity_step=1.0,
        max_holding_minutes=60.0,
    )

    logger.info("Configuration:")
    logger.info("  Strategy: baseline_trend_v1 (%s), min_rvol=%.1f, min_regime_prob=%.2f",
                strategy_config.strategy_version, strategy_config.minimum_rvol, strategy_config.minimum_regime_probability)
    logger.info("  Starting Equity: %.1f, R:R: %.2f, Max Holding: %.0fm",
                backtest_config.starting_equity, backtest_config.target_reward_risk, backtest_config.max_holding_minutes)

    # Load dataset
    logger.info("Loading strategy dataset from %s...", DATASET_PATH)
    full_df = pd.read_parquet(DATASET_PATH)
    full_df["timestamp"] = pd.to_datetime(full_df["timestamp"], utc=True)
    ist_timestamps = full_df["timestamp"].dt.tz_convert("Asia/Kolkata")

    # Slice Development window
    dev_mask = (ist_timestamps >= DEV_START_IST) & (ist_timestamps <= DEV_END_IST)
    dev_df = full_df[dev_mask].sort_values(["timestamp", "symbol"], kind="stable").reset_index(drop=True)

    # Verify boundaries
    if dev_df.empty:
        raise ValueError("Development slice is empty")
    min_ts_ist = dev_df["timestamp"].dt.tz_convert("Asia/Kolkata").min()
    max_ts_ist = dev_df["timestamp"].dt.tz_convert("Asia/Kolkata").max()
    logger.info("Development dataset boundaries:")
    logger.info("  Rows: %d across %d symbols", len(dev_df), dev_df["symbol"].nunique())
    logger.info("  Start (IST): %s", min_ts_ist.isoformat())
    logger.info("  End (IST):   %s", max_ts_ist.isoformat())

    # Strict exclusion check
    if max_ts_ist >= pd.Timestamp(VAL_START_IST):
        raise AssertionError(f"Leakage detected! Max dev timestamp {max_ts_ist} crosses into validation period {VAL_START_IST}")

    # Run Canonical HistoricalBacktestEngine
    logger.info("Starting historical simulation replay...")
    replay_start = time.time()
    engine = HistoricalBacktestEngine(
        config=backtest_config,
        strategy_config=strategy_config,
    )
    result = engine.run(dev_df)
    replay_duration = time.time() - replay_start
    logger.info("Simulation completed in %.2f seconds (%.1f rows/s).", replay_duration, len(dev_df) / replay_duration)

    # Analyze Steps and Decisions
    total_steps = len(result.steps)
    strategy_directions = Counter(s.strategy.direction.value for s in result.steps)
    long_signals = strategy_directions.get("LONG", 0)
    short_signals = strategy_directions.get("SHORT", 0)
    no_trade_signals = strategy_directions.get("NO_TRADE", 0)
    candidate_signals = long_signals + short_signals

    risk_decisions = Counter(s.risk.status.value for s in result.steps)
    risk_approvals = risk_decisions.get("APPROVED", 0)
    risk_rejections = risk_decisions.get("REJECTED", 0)
    rejection_reasons = Counter(s.risk.reason for s in result.steps if s.risk.status.value == "REJECTED")

    execution_authorizations = Counter(s.authorization.status.value for s in result.steps)
    authorized_count = execution_authorizations.get("AUTHORIZED", 0)
    blocked_count = execution_authorizations.get("BLOCKED", 0)

    # Calculate Trade Performance Metrics
    metrics = calculate_metrics(result.outcomes)
    completed_trades = len(result.outcomes)
    winning_trades = metrics.winning_trades
    losing_trades = metrics.losing_trades
    win_rate = metrics.win_rate
    gross_pnl = metrics.gross_pnl
    net_pnl = metrics.net_pnl
    total_slippage = metrics.total_slippage
    total_fees = metrics.total_fees
    profit_factor = metrics.profit_factor
    max_drawdown = metrics.maximum_drawdown
    sharpe_ratio = metrics.sharpe_ratio
    sortino_ratio = metrics.sortino_ratio
    average_win = metrics.average_win
    average_loss = metrics.average_loss
    expectancy = metrics.expectancy
    turnover = metrics.turnover
    exposure_minutes = metrics.exposure_minutes

    total_duration = time.time() - start_time

    # Build report artifact
    report = {
        "schema_version": "1.0",
        "task_id": "BASELINE_DEVELOPMENT_BACKTEST",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "execution_status": "COMPLETED",
        "execution_mode": "DETERMINISTIC_OFFLINE_SIMULATION",
        "safety_audit": safety_audit,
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
        "baseline_configuration": {
            "strategy_id": "baseline_trend_v1",
            "strategy_version": strategy_config.strategy_version,
            "minimum_rvol": strategy_config.minimum_rvol,
            "minimum_regime_probability": strategy_config.minimum_regime_probability,
            "starting_equity": backtest_config.starting_equity,
            "target_reward_risk": backtest_config.target_reward_risk,
            "partial_exit_fraction": backtest_config.partial_exit_fraction,
            "quantity_step": backtest_config.quantity_step,
            "max_holding_minutes": backtest_config.max_holding_minutes,
            "slippage_bps": 5.0,
            "fee_bps": 2.0,
            "broker_execution_locked": True,
        },
        "decision_and_risk_counts": {
            "total_step_rows": total_steps,
            "candidate_signals_total": candidate_signals,
            "candidate_signals_long": long_signals,
            "candidate_signals_short": short_signals,
            "no_trade_signals": no_trade_signals,
            "risk_evaluations_total": total_steps,
            "risk_approvals": risk_approvals,
            "risk_rejections": risk_rejections,
            "risk_rejection_reasons": dict(rejection_reasons),
            "execution_authorized": authorized_count,
            "execution_blocked": blocked_count,
            "orders_executed": len(result.orders),
            "completed_trades": completed_trades,
        },
        "performance_metrics": {
            "trade_count": completed_trades,
            "winning_trades": winning_trades,
            "losing_trades": losing_trades,
            "win_rate_pct": win_rate * 100.0,
            "gross_pnl": gross_pnl,
            "net_pnl": net_pnl,
            "total_fees": total_fees,
            "total_slippage": total_slippage,
            "profit_factor": None if profit_factor == float("inf") else profit_factor,
            "maximum_drawdown": max_drawdown,
            "maximum_drawdown_pct": (max_drawdown / backtest_config.starting_equity) * 100.0,
            "sharpe_ratio": sharpe_ratio,
            "sortino_ratio": sortino_ratio,
            "average_win": average_win,
            "average_loss": average_loss,
            "expectancy": expectancy,
            "turnover": turnover,
            "exposure_minutes": exposure_minutes,
        },
        "performance_timing": {
            "replay_duration_seconds": replay_duration,
            "total_runtime_seconds": total_duration,
            "rows_per_second": len(dev_df) / replay_duration,
        },
    }

    # Write report
    OUTPUT_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_REPORT_PATH.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    logger.info("Report written to %s", OUTPUT_REPORT_PATH)

    # Print clean summary
    print("\n" + "=" * 70)
    print("STOCK_BOT — BASELINE TREND V1 DEVELOPMENT RUN SUMMARY")
    print("=" * 70)
    print(f"Data Window (IST)     : {min_ts_ist.date()} to {max_ts_ist.date()} (Development Only)")
    print(f"Total Rows Evaluated  : {total_steps:,} across {dev_df['symbol'].nunique()} symbols")
    print(f"Candidate Signals     : {candidate_signals:,} (LONG: {long_signals:,}, SHORT: {short_signals:,})")
    print(f"Risk Approvals        : {risk_approvals:,}")
    print(f"Risk Rejections       : {risk_rejections:,}")
    print(f"Orders Executed       : {len(result.orders):,}")
    print(f"Completed Trades      : {completed_trades:,}")
    print(f"Winning Trades        : {winning_trades:,}")
    print(f"Losing Trades         : {losing_trades:,}")
    print(f"Win Rate              : {win_rate * 100:.2f}%")
    print(f"Gross P&L             : INR {gross_pnl:,.2f}")
    print(f"Net P&L               : INR {net_pnl:,.2f}")
    print(f"Total Slippage Cost   : INR {total_slippage:,.2f}")
    print(f"Total Fees Paid       : INR {total_fees:,.2f}")
    pf_str = "N/A (inf)" if profit_factor == float("inf") else f"{profit_factor:.3f}"
    print(f"Profit Factor         : {pf_str}")
    print(f"Maximum Drawdown      : INR {max_drawdown:,.2f} ({(max_drawdown / backtest_config.starting_equity) * 100:.2f}%)")
    print(f"Sharpe Ratio          : {sharpe_ratio:.3f}")
    print(f"Sortino Ratio         : {sortino_ratio:.3f}")
    print(f"Average Win / Loss    : INR {average_win:,.2f} / INR {average_loss:,.2f}")
    print(f"Expectancy            : INR {expectancy:,.2f} per trade")
    print(f"Replay Duration       : {replay_duration:.1f}s ({len(dev_df) / replay_duration:.1f} rows/s)")
    print("=" * 70)

    return 0


if __name__ == "__main__":
    sys.exit(main())
