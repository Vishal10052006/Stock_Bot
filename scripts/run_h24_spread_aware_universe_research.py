#!/usr/bin/env python3
"""STOCK_BOT H24 — Spread-Aware High-Beta Instrument Selection Research Runner.

Role: Senior Quant Researcher, Quant Engineer, Independent Risk Reviewer.
Repository: ~/STOCK_MODEL/Stock_Bot
Milestone: H24
Hypothesis: H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION
Research Partition: P1 only (P1_IN_SAMPLE_DISCOVERY, 146 sessions)
Mode: Research-only, observation-only

Evaluates the effect of dynamic point-in-time instrument selection based on volatility
and relative volume expansion proxies under 14.0 bps round-trip friction on P1.
"""

from __future__ import annotations

from collections import defaultdict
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
from trading.strategy.models import StrategyDecision, StrategyDirection

IST = ZoneInfo("Asia/Kolkata")
H18_DIR = REPO_ROOT / "paper/sessions/H18_RESEARCH"
H16_NORM_DIR = REPO_ROOT / "paper/sessions/H16_DATA/normalized_datasets"
OUTPUT_DIR = REPO_ROOT / "paper/sessions/H24_RESEARCH"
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


def load_point_in_time_features(df_p1: pd.DataFrame) -> tuple[dict, dict, dict, dict]:
    """Compute point-in-time trailing 20-day beta and realized volatility per symbol."""
    with open(H16_NORM_DIR / "NIFTY_50.json") as f:
        n_bars = json.load(f)["bars"]
    df_n = pd.DataFrame(n_bars)
    df_n["timestamp"] = pd.to_datetime(df_n["timestamp"], utc=True)
    df_n["date"] = df_n["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date
    nifty_daily = df_n.groupby("date")["close"].last().pct_change()

    daily_closes = df_p1.groupby(["date", "symbol"])["close"].last().unstack()
    daily_rets = daily_closes.pct_change()

    p1_dates = sorted(df_p1["date"].unique())
    daily_symbol_features = {}

    for d_idx, d in enumerate(p1_dates):
        if d_idx < 20:
            for sym in daily_rets.columns:
                daily_symbol_features[(d, sym)] = {
                    "beta_20d": None,
                    "vol_20d": None,
                    "warmup": True,
                }
            continue

        past_dates = p1_dates[d_idx - 20:d_idx]
        sub_rets = daily_rets.loc[past_dates]
        sub_nifty = nifty_daily.loc[past_dates]
        n_var = sub_nifty.var()

        for sym in daily_rets.columns:
            s_ret = sub_rets[sym]
            cov = s_ret.cov(sub_nifty)
            beta = float(cov / n_var) if n_var > 0 else 1.0
            vol = float(s_ret.std() * np.sqrt(252))
            daily_symbol_features[(d, sym)] = {
                "beta_20d": beta,
                "vol_20d": vol,
                "warmup": False,
            }

    daily_top5_beta = {}
    daily_top5_vol = {}

    for d in p1_dates:
        day_betas = [
            (sym, daily_symbol_features[(d, sym)]["beta_20d"])
            for sym in daily_rets.columns
            if daily_symbol_features[(d, sym)]["beta_20d"] is not None
        ]
        if day_betas:
            day_betas.sort(key=lambda x: x[1], reverse=True)
            daily_top5_beta[d] = set(sym for sym, _ in day_betas[:5])
        else:
            daily_top5_beta[d] = set()

        day_vols = [
            (sym, daily_symbol_features[(d, sym)]["vol_20d"])
            for sym in daily_rets.columns
            if daily_symbol_features[(d, sym)]["vol_20d"] is not None
        ]
        if day_vols:
            day_vols.sort(key=lambda x: x[1], reverse=True)
            daily_top5_vol[d] = set(sym for sym, _ in day_vols[:5])
        else:
            daily_top5_vol[d] = set()

    bar_features = {}
    for _, row in df_p1[["timestamp", "symbol", "atr_normalized", "rvol_20", "realized_volatility_20"]].iterrows():
        bar_features[(row["timestamp"], row["symbol"])] = {
            "atr_normalized": float(row["atr_normalized"]),
            "rvol_20": float(row["rvol_20"]),
            "realized_volatility_20": float(row["realized_volatility_20"]),
        }

    return daily_symbol_features, daily_top5_beta, daily_top5_vol, bar_features


def run_configuration_replay(
    config_id: str,
    df_data: pd.DataFrame,
    allow_fn=None,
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
    engine = HistoricalBacktestEngine(
        config=BacktestConfig(
            starting_equity=initial_equity,
            max_holding_minutes=60.0,
        ),
        broker=BrokerSimulator(config=BrokerSimulatorConfig(slippage_bps=slippage_bps, fee_bps=fee_bps)),
        risk_engine=RiskEngine(config=risk_config),
    )

    eligible_signals_count = 0
    rejected_by_selection_count = 0
    rejected_signals_detail = []

    orig_decide = engine.strategy_engine.decide

    if allow_fn is not None:
        def wrapped_decide(strategy_input):
            nonlocal eligible_signals_count, rejected_by_selection_count
            decision, trace = orig_decide(strategy_input)
            if decision.direction == StrategyDirection.NO_TRADE:
                return decision, trace

            eligible_signals_count += 1
            if not allow_fn(strategy_input):
                rejected_by_selection_count += 1
                reason = "INSTRUMENT_GATED: Symbol does not meet point-in-time volatility/beta threshold."
                rejected_signals_detail.append({
                    "timestamp": str(strategy_input.timestamp),
                    "symbol": strategy_input.symbol,
                    "direction": decision.direction.value,
                    "reason": reason,
                })
                return StrategyDecision(
                    timestamp=decision.timestamp,
                    symbol=decision.symbol,
                    direction=StrategyDirection.NO_TRADE,
                    strategy_version=decision.strategy_version,
                    rationale=reason,
                ), trace

            return decision, trace

        engine.strategy_engine.decide = wrapped_decide
    else:
        def wrapped_count_decide(strategy_input):
            nonlocal eligible_signals_count
            decision, trace = orig_decide(strategy_input)
            if decision.direction != StrategyDirection.NO_TRADE:
                eligible_signals_count += 1
            return decision, trace

        engine.strategy_engine.decide = wrapped_count_decide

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

    # Profit factors
    gross_wins = sum(o.gross_pnl for o in outcomes if o.gross_pnl > 0)
    gross_losses = sum(abs(o.gross_pnl) for o in outcomes if o.gross_pnl < 0)
    gross_profit_factor = gross_wins / gross_losses if gross_losses > 0 else (float("inf") if gross_wins > 0 else 0.0)

    net_wins = sum(o.net_pnl for o in outcomes if o.net_pnl > 0)
    net_losses = sum(abs(o.net_pnl) for o in outcomes if o.net_pnl < 0)
    net_profit_factor = net_wins / net_losses if net_losses > 0 else (float("inf") if net_wins > 0 else 0.0)

    # Durations
    durations = [o.holding_minutes for o in outcomes] if outcomes else [0.0]
    avg_duration = float(np.mean(durations)) if durations else 0.0
    median_duration = float(np.median(durations)) if durations else 0.0

    # Turnover & Expectancy
    total_turnover = sum(o.entry_price * o.quantity + o.exit_price * o.quantity for o in outcomes)
    net_expectancy_bps = (net / total_turnover * 10000.0) if total_turnover > 0 else 0.0
    breakeven_friction_bps = (gross / total_turnover * 10000.0) if total_turnover > 0 else 0.0

    # Max Drawdown
    eq = initial_equity
    equity_series = [eq]
    for o in outcomes:
        eq += o.net_pnl
        equity_series.append(eq)
    max_dd = compute_max_drawdown(equity_series)

    # Instrument breakdown
    inst_breakdown = defaultdict(lambda: {
        "trades_count": 0,
        "gross_pnl": 0.0,
        "fees": 0.0,
        "slippage": 0.0,
        "total_friction": 0.0,
        "net_pnl": 0.0,
        "turnover": 0.0,
        "wins_count": 0,
    })

    for o in outcomes:
        sym = o.symbol
        inst_breakdown[sym]["trades_count"] += 1
        inst_breakdown[sym]["gross_pnl"] += float(o.gross_pnl)
        inst_breakdown[sym]["fees"] += float(o.fees)
        inst_breakdown[sym]["slippage"] += float(o.slippage_cost)
        inst_breakdown[sym]["total_friction"] += float(o.fees + o.slippage_cost)
        inst_breakdown[sym]["net_pnl"] += float(o.net_pnl)
        to = float(o.entry_price * o.quantity + o.exit_price * o.quantity)
        inst_breakdown[sym]["turnover"] += to
        if o.net_pnl > 0:
            inst_breakdown[sym]["wins_count"] += 1

    formatted_instruments = {}
    for sym in TARGET_SYMBOLS:
        st = inst_breakdown[sym]
        cnt = st["trades_count"]
        to = st["turnover"]
        formatted_instruments[sym] = {
            "trades_count": cnt,
            "gross_pnl": float(st["gross_pnl"]),
            "total_friction": float(st["total_friction"]),
            "net_pnl": float(st["net_pnl"]),
            "turnover": to,
            "net_expectancy_bps": float((st["net_pnl"] / to * 10000.0) if to > 0 else 0.0),
            "breakeven_friction_bps": float((st["gross_pnl"] / to * 10000.0) if to > 0 else 0.0),
            "win_rate": float(st["wins_count"] / cnt) if cnt > 0 else 0.0,
        }

    # Pre-registered decision criteria
    # Statutory floor = 2.47 bps RT
    if config_id in ("FROZEN_BASELINE", "RESIZED_CONTROL"):
        verdict = "CONTROL"
    elif (
        breakeven_friction_bps >= 5.0
        and net_expectancy_bps >= 10.0
        and net > 0
        and len(outcomes) >= 40
    ):
        verdict = "PROMISING_IN_SAMPLE"
    elif (
        breakeven_friction_bps < 2.47
        or net <= 0
        or net_expectancy_bps <= 0
    ):
        verdict = "FALSIFIED"
    else:
        verdict = "INCONCLUSIVE"

    # Trade details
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

    return {
        "config_id": config_id,
        "allow_resize": allow_resize,
        "eligible_signals_count": eligible_signals_count,
        "rejected_by_selection_count": rejected_by_selection_count,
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
        "total_turnover": float(total_turnover),
        "net_expectancy_bps": float(net_expectancy_bps),
        "breakeven_friction_bps": float(breakeven_friction_bps),
        "max_drawdown_pct": float(max_dd * 100.0),
        "verdict": verdict,
        "instrument_breakdown": formatted_instruments,
        "trade_details": trade_details,
    }


def main() -> int:
    print("=" * 115, flush=True)
    print("STOCK_BOT H24 — SPREAD-AWARE HIGH-BETA INSTRUMENT SELECTION RESEARCH", flush=True)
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

    # 2. Load Dataset & Point-in-Time Features
    print("\n[Phase 2: Loading Strategy-Ready Dataset & Point-in-Time Features]", flush=True)
    print("-" * 115, flush=True)
    parquet_path = H18_DIR / "h18_strategy_ready_p1_p2_p3.parquet"
    print(f"  ● Source Parquet: {parquet_path.name} (SHA-256: {file_sha256(parquet_path)[:16]}...)", flush=True)

    df_all = pd.read_parquet(parquet_path)
    df_all["timestamp"] = pd.to_datetime(df_all["timestamp"], utc=True)
    df_all["date"] = df_all["timestamp"].dt.tz_convert("Asia/Kolkata").dt.date

    df_p1 = df_all[df_all["date"] <= pd.to_datetime(P1_END_DATE).date()].copy().reset_index(drop=True)
    p1_sessions = df_p1["date"].nunique()
    print(f"  ● P1 Dataset Isolated: {len(df_p1)} rows across {p1_sessions} sessions (10 symbols).", flush=True)

    daily_symbol_features, daily_top5_beta, daily_top5_vol, bar_features = load_point_in_time_features(df_p1)
    print("  ● Point-in-Time Features: 20-day beta and realized volatility computed lagged by 1 session.", flush=True)

    # 3. Execute Candidate Replay Matrix
    print("\n[Phase 3: Execution of Pre-Registered Instrument Selection Matrix on P1]", flush=True)
    print("=" * 115, flush=True)
    headers = f"{'Configuration':<30} | {'Trades':<6} | {'Gross P&L':<11} | {'Friction':<10} | {'Net P&L':<11} | {'Net Exp':<9} | {'Breakeven':<10} | {'Verdict':<12}"
    print(headers, flush=True)
    print("-" * len(headers), flush=True)

    # Candidate 1: H20 Backlog Primary
    def c1(inp):
        bf = bar_features.get((inp.timestamp, inp.symbol))
        if not bf:
            return False
        return bf["atr_normalized"] >= 0.0015 and bf["rvol_20"] >= 1.20

    # Candidate 2: Top-5 Trailing Beta
    def c2(inp):
        d = inp.timestamp.tz_convert("Asia/Kolkata").date()
        return inp.symbol in daily_top5_beta.get(d, set())

    # Candidate 3: Top-5 Trailing Realized Volatility
    def c3(inp):
        d = inp.timestamp.tz_convert("Asia/Kolkata").date()
        return inp.symbol in daily_top5_vol.get(d, set())

    # Candidate 4: ATR Expansion Only
    def c4(inp):
        bf = bar_features.get((inp.timestamp, inp.symbol))
        if not bf:
            return False
        return bf["atr_normalized"] >= 0.0015

    # Candidate 5: Beta >= 1.0
    def c5(inp):
        d = inp.timestamp.tz_convert("Asia/Kolkata").date()
        feats = daily_symbol_features.get((d, inp.symbol))
        if not feats or feats["warmup"] or feats["beta_20d"] is None:
            return False
        return feats["beta_20d"] >= 1.0

    configs = [
        ("FROZEN_BASELINE", None),
        ("RESIZED_CONTROL", None),
        ("H24_V1_VOL_RVOL_EXPANSION", c1),
        ("H24_V2_TOP5_TRAILING_BETA", c2),
        ("H24_V3_TOP5_TRAILING_VOLATILITY", c3),
        ("H24_V4_ATR_EXPANSION_ONLY", c4),
        ("H24_V5_BETA_GE_1_0", c5),
    ]

    all_results = {}
    all_trade_records = []

    for cid, allow_fn in configs:
        res = run_configuration_replay(
            config_id=cid,
            df_data=df_p1,
            allow_fn=allow_fn,
        )
        all_results[cid] = res
        all_trade_records.extend(res["trade_details"])

        print(
            f"{cid:<30} | {res['executed_trades_count']:<6} | "
            f"₹{res['gross_pnl']:>10.2f} | ₹{res['total_friction']:>9.2f} | "
            f"₹{res['net_pnl']:>10.2f} | {res['net_expectancy_bps']:>7.2f}bp | "
            f"{res['breakeven_friction_bps']:>8.2f}bp | {res['verdict']:<12}",
            flush=True,
        )

    # 4. Materialize Deliverable Artifacts
    print("\n[Phase 4: Materializing Authoritative Research Artifacts]", flush=True)
    print("-" * 115, flush=True)

    perf_summary = {}
    inst_summary = {}

    for cid, res in all_results.items():
        perf_summary[cid] = {
            k: v for k, v in res.items()
            if k not in ("trade_details", "instrument_breakdown")
        }
        inst_summary[cid] = res["instrument_breakdown"]

    # 1. Performance summary
    perf_path = OUTPUT_DIR / "h24_performance_summary.json"
    with open(perf_path, "w") as f:
        json.dump(perf_summary, f, indent=2)
    print(f"  ● Performance Summary: {perf_path.name} written.", flush=True)

    # 2. Instrument metrics
    inst_path = OUTPUT_DIR / "h24_instrument_metrics.json"
    with open(inst_path, "w") as f:
        json.dump(inst_summary, f, indent=2)
    print(f"  ● Instrument Metrics Summary: {inst_path.name} written.", flush=True)

    # 3. Trade-level audit
    trade_path = OUTPUT_DIR / "h24_trade_level_audit.json"
    with open(trade_path, "w") as f:
        json.dump(all_trade_records, f, indent=2)
    print(f"  ● Trade-Level Audit: {trade_path.name} ({len(all_trade_records)} trades) written.", flush=True)

    # 4. Governance audit
    governance_audit = {
        "audit_timestamp": datetime.now(IST).isoformat(),
        "milestone": "H24",
        "broker_enabled": False,
        "operational_mode": "OBSERVATION_ONLY",
        "production_baseline_frozen": True,
        "holdout_stewardship": {
            "partition_id": "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT",
            "status": "SEALED_PRISTINE",
            "p4_accessed": False
        },
        "formal_decision": {
            "primary_hypothesis": "H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION",
            "primary_variant_verdict": all_results["H24_V1_VOL_RVOL_EXPANSION"]["verdict"],
            "all_variant_verdicts": {
                cid: res["verdict"]
                for cid, res in all_results.items()
                if cid not in ("FROZEN_BASELINE", "RESIZED_CONTROL")
            },
            "advancement_permitted": False,
            "next_permitted_milestone": "RESEARCH_PROGRAM_DECISION_REVIEW"
        }
    }
    gov_path = OUTPUT_DIR / "h24_governance_audit.json"
    with open(gov_path, "w") as f:
        json.dump(governance_audit, f, indent=2)
    print(f"  ● Governance Audit: {gov_path.name} written.", flush=True)

    print("\n" + "=" * 115, flush=True)
    print(f"H24 EXECUTION COMPLETE: Primary Variant Verdict = {all_results['H24_V1_VOL_RVOL_EXPANSION']['verdict']}", flush=True)
    print("=" * 115, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
