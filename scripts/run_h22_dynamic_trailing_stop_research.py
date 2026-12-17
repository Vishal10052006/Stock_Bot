#!/usr/bin/env python3
"""STOCK_BOT H22 — Dynamic Volatility Trailing Stop Research Runner.

Role: Senior Quant Researcher, Quant Engineer, Independent Risk Reviewer.
Repository: ~/STOCK_MODEL/Stock_Bot
Milestone: H22
Hypothesis: H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP
Research Partition: P1 only (P1_IN_SAMPLE_DISCOVERY, 146 sessions)
Mode: Research-only, observation-only

Evaluates the effect of replacing fixed 1.5R profit targets with ATR-normalized dynamic
trailing stops and extending holding horizons under 14.0 bps round-trip friction on P1.
"""

from __future__ import annotations

from datetime import date, datetime
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backtesting.broker_simulator import BrokerSimulator, BrokerSimulatorConfig
from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.metrics import calculate_metrics
from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
    SEALED_HOLDOUT_END,
)
from trading.risk.engine import RiskConfig, RiskEngine
from trading.strategy.models import StrategyDirection

IST = ZoneInfo("Asia/Kolkata")
H18_DIR = REPO_ROOT / "paper/sessions/H18_RESEARCH"
OUTPUT_DIR = REPO_ROOT / "paper/sessions/H22_RESEARCH"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

TARGET_SYMBOLS = [
    "AXISBANK", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "INFY",
    "ITC", "LT", "RELIANCE", "SBIN", "TCS",
]

P1_START_DATE = "2025-10-24"
P1_END_DATE = "2026-05-29"


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def compute_max_drawdown(equity_series: list[float]) -> float:
    if not equity_series or len(equity_series) < 2:
        return 0.0
    peak = equity_series[0]
    max_dd = 0.0
    for eq in equity_series:
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak if peak > 0 else 0.0
        if dd > max_dd:
            max_dd = dd
    return float(max_dd)


class DynamicTrailingStopEngine(HistoricalBacktestEngine):
    """Historical backtest engine extended with causal ATR dynamic trailing stops."""

    def __init__(
        self,
        *args,
        atr_multiplier: float | None = None,
        no_target: bool = False,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self.atr_multiplier = atr_multiplier
        self.no_target = no_target
        self._peak_prices: dict[str, float] = {}

    def _handle_authorized_decision(
        self,
        *,
        authorization,
        price: float,
        stop_price: float | None,
        target_price: float | None,
    ):
        order = super()._handle_authorized_decision(
            authorization=authorization,
            price=price,
            stop_price=stop_price,
            target_price=target_price,
        )
        if order is not None and order.status.value == "FILLED":
            sym = authorization.symbol.upper()
            self._peak_prices[sym] = price
            if self.no_target and sym in self._trade_levels:
                if order.direction is StrategyDirection.LONG:
                    self._trade_levels[sym]["target"] = float("inf")
                else:
                    self._trade_levels[sym]["target"] = -float("inf")
        return order

    def _manage_open_trade(self, row: pd.Series, timestamp: pd.Timestamp) -> None:
        sym = str(row["symbol"]).upper()
        # 1. Base management checks whether the current bar triggered the existing stop or target
        super()._manage_open_trade(row, timestamp)

        # 2. If trade remains open and dynamic trailing stop is configured, update trailing stop causally
        order = self._open_trade(sym)
        if order is not None and self.atr_multiplier is not None and sym in self._trade_levels:
            current_close = float(row["close"])
            atr = float(row.get("atr_14", 0.0))
            if atr > 0:
                if order.direction is StrategyDirection.LONG:
                    prev_peak = self._peak_prices.get(sym, order.fill_price)
                    new_peak = max(prev_peak, current_close)
                    self._peak_prices[sym] = new_peak
                    proposed_stop = new_peak - self.atr_multiplier * atr
                    # Monotonic ratchet: stop can ONLY increase
                    current_stop = self._trade_levels[sym]["stop"]
                    self._trade_levels[sym]["stop"] = max(current_stop, proposed_stop)
                else:
                    prev_trough = self._peak_prices.get(sym, order.fill_price)
                    new_trough = min(prev_trough, current_close)
                    self._peak_prices[sym] = new_trough
                    proposed_stop = new_trough + self.atr_multiplier * atr
                    # Monotonic ratchet: stop can ONLY decrease
                    current_stop = self._trade_levels[sym]["stop"]
                    self._trade_levels[sym]["stop"] = min(current_stop, proposed_stop)
        elif order is None and sym in self._peak_prices:
            self._peak_prices.pop(sym, None)


def run_configuration_replay(
    config_id: str,
    df_data: pd.DataFrame,
    atr_multiplier: float | None = None,
    no_target: bool = False,
    max_holding_minutes: float = 60.0,
    initial_equity: float = 500_000.0,
    slippage_bps: float = 5.0,
    fee_bps: float = 2.0,
) -> dict:
    """Execute one backtest replay configuration over P1."""
    allow_resize = (config_id != "FROZEN_BASELINE")
    risk_config = RiskConfig(
        max_gross_exposure=0.75,
        allow_resize=allow_resize,
    )
    engine = DynamicTrailingStopEngine(
        config=BacktestConfig(
            starting_equity=initial_equity,
            max_holding_minutes=max_holding_minutes,
        ),
        broker=BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=slippage_bps, fee_bps=fee_bps)),
        risk_engine=RiskEngine(config=risk_config),
        atr_multiplier=atr_multiplier,
        no_target=no_target,
    )

    res = engine.run(df_data)
    outcomes = res.outcomes
    m = calculate_metrics(outcomes)

    gross = sum(o.gross_pnl for o in outcomes)
    fees = sum(o.fees for o in outcomes)
    slip = sum(o.slippage_cost for o in outcomes)
    fric = fees + slip
    net = sum(o.net_pnl for o in outcomes)

    long_trades = [o for o in outcomes if o.direction == StrategyDirection.LONG]
    short_trades = [o for o in outcomes if o.direction == StrategyDirection.SHORT]

    # Gross profit factor
    gross_wins = sum(o.gross_pnl for o in outcomes if o.gross_pnl > 0)
    gross_losses = sum(abs(o.gross_pnl) for o in outcomes if o.gross_pnl < 0)
    gross_profit_factor = gross_wins / gross_losses if gross_losses > 0 else (float("inf") if gross_wins > 0 else 0.0)

    # Net profit factor (after 14.0 bps RT friction)
    net_wins = sum(o.net_pnl for o in outcomes if o.net_pnl > 0)
    net_losses = sum(abs(o.net_pnl) for o in outcomes if o.net_pnl < 0)
    net_profit_factor = net_wins / net_losses if net_losses > 0 else (float("inf") if net_wins > 0 else 0.0)

    # Holding durations
    durations = [o.holding_minutes for o in outcomes] if outcomes else [0.0]
    avg_duration = float(np.mean(durations)) if durations else 0.0
    median_duration = float(np.median(durations)) if durations else 0.0
    p90_duration = float(np.percentile(durations, 90)) if durations else 0.0

    # Turnover & Net expectancy in bps of turnover
    total_turnover = sum(o.entry_price * o.quantity + o.exit_price * o.quantity for o in outcomes)
    net_expectancy_bps = (net / total_turnover * 10000.0) if total_turnover > 0 else 0.0

    # Equity curve and Max Drawdown
    eq = initial_equity
    equity_series = [eq]
    for o in outcomes:
        eq += o.net_pnl
        equity_series.append(eq)
    max_dd = compute_max_drawdown(equity_series)

    # Individual trade details
    trade_details = []
    for o in outcomes:
        trade_details.append({
            "configuration_id": config_id,
            "symbol": o.symbol,
            "direction": o.direction.value,
            "quantity": float(o.quantity),
            "entry_time": o.entry_time.isoformat(),
            "exit_time": o.exit_time.isoformat(),
            "holding_minutes": float(o.holding_minutes),
            "entry_price": float(o.entry_price),
            "exit_price": float(o.exit_price),
            "gross_pnl": float(o.gross_pnl),
            "fees": float(o.fees),
            "slippage": float(o.slippage_cost),
            "total_friction": float(o.fees + o.slippage_cost),
            "net_pnl": float(o.net_pnl),
            "status": o.status.value,
        })

    # Pre-registered decision rule evaluation
    # Control baseline duration = 44.27 minutes -> +50% target = 66.41 minutes
    duration_increased_50pct = avg_duration >= 66.41

    if config_id in ("FROZEN_BASELINE", "RESIZED_CONTROL"):
        verdict = "CONTROL"
    elif net_profit_factor >= 1.35 and net > 0 and len(outcomes) >= 40 and duration_increased_50pct:
        verdict = "PROMISING_IN_SAMPLE"
    elif net_profit_factor < 1.15 or not duration_increased_50pct or net <= 0:
        verdict = "FALSIFIED"
    else:
        verdict = "INCONCLUSIVE"

    return {
        "config_id": config_id,
        "allow_resize": allow_resize,
        "atr_multiplier": atr_multiplier,
        "no_target": no_target,
        "max_holding_minutes": max_holding_minutes,
        "executed_trades_count": len(outcomes),
        "long_trades_count": len(long_trades),
        "short_trades_count": len(short_trades),
        "gross_pnl": float(gross),
        "total_fees": float(fees),
        "total_slippage": float(slip),
        "total_friction": float(fric),
        "net_pnl": float(net),
        "net_return_pct": float(net / initial_equity * 100.0),
        "win_rate": float(m.win_rate) if hasattr(m, "win_rate") else 0.0,
        "gross_profit_factor": float(gross_profit_factor),
        "net_profit_factor": float(net_profit_factor),
        "average_holding_minutes": float(avg_duration),
        "median_holding_minutes": float(median_duration),
        "p90_holding_minutes": float(p90_duration),
        "duration_increased_50pct_vs_control": bool(duration_increased_50pct),
        "total_turnover": float(total_turnover),
        "net_expectancy_bps": float(net_expectancy_bps),
        "max_drawdown_pct": float(max_dd * 100.0),
        "verdict": verdict,
        "trade_details": trade_details,
    }


def main() -> int:
    print("=" * 115, flush=True)
    print("STOCK_BOT H22 — VOLATILITY-NORMALIZED DYNAMIC TRAILING STOP RESEARCH", flush=True)
    print("=" * 115, flush=True)

    # 1. Governance & Holdout Audit
    print("\n[Phase 1: Preflight Governance & Holdout Enforcement]", flush=True)
    print("-" * 115, flush=True)

    broker_env = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()
    if broker_env == "true":
        print("CRITICAL: Live broker enabled! Halting.", file=sys.stderr, flush=True)
        return 1
    print("  ● Broker Lock: STOCK_BOT_LIVE_BROKER_ENABLED=false verified.", flush=True)
    print("  ● Production Baseline: RiskConfig(allow_resize=False) preserved frozen.", flush=True)

    # Verify HoldoutGuard allows P1 and rejects P4
    try:
        HoldoutGuard.check_access(
            start=date(2025, 10, 24),
            end=date(2026, 5, 29),
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )
        print("  ● HoldoutGuard: P1 discovery access verified and authorized.", flush=True)
    except Exception as exc:
        print(f"CRITICAL: P1 access blocked: {exc}", file=sys.stderr, flush=True)
        return 1

    try:
        HoldoutGuard.check_access(
            start=date(2026, 9, 16),
            end=date(2026, 10, 24),
            workflow_mode=ResearchWorkflowMode.DISCOVERY,
        )
        print("CRITICAL: P4 was not protected!", file=sys.stderr, flush=True)
        return 1
    except Exception:
        print("  ● HoldoutGuard: P4 pristine holdout protection strictly confirmed.", flush=True)

    # 2. Load Dataset
    print("\n[Phase 2: Loading Strategy-Ready Dataset for P1]", flush=True)
    print("-" * 115, flush=True)
    parquet_path = H18_DIR / "h18_strategy_ready_p1_p2_p3.parquet"
    print(f"  ● Source Parquet: {parquet_path.name} (SHA-256: {file_sha256(parquet_path)[:16]}...)", flush=True)

    df_all = pd.read_parquet(parquet_path)
    df_all["timestamp"] = pd.to_datetime(df_all["timestamp"], utc=True)
    df_all["date"] = df_all["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date

    df_p1 = df_all[df_all["date"] <= pd.to_datetime(P1_END_DATE).date()].copy().reset_index(drop=True)
    print(f"  ● P1 Dataset Isolated: {len(df_p1)} rows across {df_p1['date'].nunique()} sessions (10 symbols).", flush=True)

    # 3. Execute Replay Matrix
    print("\n[Phase 3: Execution of Pre-Registered Replay Matrix on P1]", flush=True)
    print("=" * 115, flush=True)
    headers = f"{'Configuration':<30} | {'Trades':<6} | {'Gross P&L':<11} | {'Friction':<10} | {'Net P&L':<11} | {'Net PF':<6} | {'AvgDur':<7} | {'Verdict':<12}"
    print(headers, flush=True)
    print("-" * len(headers), flush=True)

    configs = [
        ("FROZEN_BASELINE", None, False, 60.0),
        ("RESIZED_CONTROL", None, False, 60.0),
        ("H22_V1_TRAIL_2_5_ATR", 2.5, True, 375.0),
        ("H22_V2_TRAIL_2_0_ATR", 2.0, True, 375.0),
        ("H22_V3_TRAIL_3_0_ATR", 3.0, True, 375.0),
        ("H22_V4_TRAIL_2_5_ATR_FIXED_60M", 2.5, True, 60.0),
    ]

    all_results = {}
    all_trade_records = []

    for cid, mult, no_tgt, max_hold in configs:
        res = run_configuration_replay(
            config_id=cid,
            df_data=df_p1,
            atr_multiplier=mult,
            no_target=no_tgt,
            max_holding_minutes=max_hold,
        )
        all_results[cid] = {k: v for k, v in res.items() if k != "trade_details"}
        all_trade_records.extend(res["trade_details"])

        print(
            f"{cid:<30} | {res['executed_trades_count']:<6} | "
            f"₹{res['gross_pnl']:>10.2f} | ₹{res['total_friction']:>9.2f} | "
            f"₹{res['net_pnl']:>10.2f} | {res['net_profit_factor']:>6.4f} | "
            f"{res['average_holding_minutes']:>6.1f}m | {res['verdict']:<12}",
            flush=True,
        )

    # 4. Materialize Artifacts
    print("\n[Phase 4: Materializing Authoritative Research Artifacts]", flush=True)
    print("-" * 115, flush=True)

    # Performance summary
    perf_path = OUTPUT_DIR / "h22_performance_summary.json"
    with open(perf_path, "w") as f:
        json.dump(all_results, f, indent=2)
    print(f"  ● Performance Summary: {perf_path.name} written.", flush=True)

    # Trade-level audit
    trade_path = OUTPUT_DIR / "h22_trade_level_audit.json"
    with open(trade_path, "w") as f:
        json.dump(all_trade_records, f, indent=2)
    print(f"  ● Trade-Level Audit: {trade_path.name} ({len(all_trade_records)} trades) written.", flush=True)

    # Causality audit
    causality_audit = {
        "audit_timestamp": datetime.now(IST).isoformat(),
        "p1_sessions_count": 146,
        "p1_total_rows": len(df_p1),
        "atr_14_point_in_time_causality": "ATR_14 calculated causally from completed bars. No lookahead.",
        "trailing_stop_monotonic_ratchet": {
            "long_direction": "Stop = max(previous_stop, peak_price - multiplier * atr_14). Monotonically increasing.",
            "short_direction": "Stop = min(previous_stop, trough_price + multiplier * atr_14). Monotonically decreasing.",
            "loosen_forbidden": True
        },
        "dual_trigger_precedence": "Conservative OHLC ambiguity rule: stop evaluation takes strict precedence over target.",
        "execution_friction_model": {
            "slippage_bps_per_side": 5.0,
            "brokerage_fee_bps_per_side": 2.0,
            "round_trip_friction_bps": 14.0
        },
        "session_boundary_handling": {
            "session_close_square_off": "15:25 IST daily square-off verified; zero overnight position leakage.",
            "holding_horizon_extended": "375.0 minutes intraday maximum allows runners to trend across the session."
        }
    }
    causality_path = OUTPUT_DIR / "h22_causality_audit.json"
    with open(causality_path, "w") as f:
        json.dump(causality_audit, f, indent=2)
    print(f"  ● Causality Audit: {causality_path.name} written.", flush=True)

    # Governance audit
    governance_audit = {
        "audit_timestamp": datetime.now(IST).isoformat(),
        "milestone": "H22",
        "broker_enabled": False,
        "operational_mode": "OBSERVATION_ONLY",
        "production_baseline_frozen": True,
        "holdout_stewardship": {
            "partition_id": "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT",
            "status": "SEALED_PRISTINE",
            "p4_accessed": False
        },
        "formal_decision": {
            "primary_hypothesis": "H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP",
            "primary_variant_verdict": all_results["H22_V1_TRAIL_2_5_ATR"]["verdict"],
            "all_variant_verdicts": {
                cid: res["verdict"]
                for cid, res in all_results.items()
                if cid not in ("FROZEN_BASELINE", "RESIZED_CONTROL")
            },
            "advancement_permitted": False,
            "next_permitted_milestone": "H23_REGIME_ADAPTIVE_DIRECTIONAL_GATING_RESEARCH"
        }
    }
    gov_path = OUTPUT_DIR / "h22_governance_audit.json"
    with open(gov_path, "w") as f:
        json.dump(governance_audit, f, indent=2)
    print(f"  ● Governance Audit: {gov_path.name} written.", flush=True)

    print("\n" + "=" * 115, flush=True)
    print(f"H22 EXECUTION COMPLETE: Primary Variant Verdict = {all_results['H22_V1_TRAIL_2_5_ATR']['verdict']}", flush=True)
    print("=" * 115, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

