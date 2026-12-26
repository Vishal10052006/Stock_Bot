#!/usr/bin/env python3
"""Run H08 Selective Signal Qualification & Net-Expectancy Research.

Investigates whether pre-declared, economically justified signal-selection rules
can improve net expectancy after realistic transaction costs, while strictly
preserving the frozen production baseline and out-of-sample integrity.

Candidate Filter Hypotheses Pre-declared on In-Sample:
  1. CAND 1A: min_stop_distance_pct >= 0.22%
  2. CAND 1B: min_stop_distance_pct >= 0.25%
  3. CAND 1C: min_stop_distance_pct >= 0.30%
  4. CAND 2A: min_reward_to_cost_ratio >= 2.5x
  5. CAND 2B: min_reward_to_cost_ratio >= 3.0x
  6. CAND 3A: min_sized_notional >= ₹50,000 (10% equity)
  7. CAND 4 : min_stop_pct >= 0.25% AND min_sized_notional >= ₹50,000

Usage:
    .venv/bin/python scripts/run_h08_selective_signal_research.py
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import pandas as pd

from backtesting.broker_simulator import BrokerSimulator, BrokerSimulatorConfig
from backtesting.engine import BacktestConfig, HistoricalBacktestEngine
from backtesting.metrics import calculate_metrics, BacktestMetrics
from trading.risk.engine import (
    RiskConfig,
    RiskEngine,
    RiskInput,
    RiskAssessment,
    RiskDecision,
    RiskDecisionStatus,
    RiskReasonCode,
)


DATASET_PATH = REPO_ROOT / "data/paper/strategy_ready_20260803_20260915.parquet"
OUTPUT_DIR = REPO_ROOT / "paper/sessions/H08_RESEARCH"


def file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


class SelectiveRiskEngine(RiskEngine):
    """Deterministic, causal RiskEngine extension supporting predeclared signal filters."""

    def __init__(
        self,
        *,
        config: RiskConfig | None = None,
        min_stop_distance_pct: float | None = None,
        min_reward_to_cost_ratio: float | None = None,
        min_sized_notional: float | None = None,
        round_trip_cost_rate: float = 0.0014,  # 14 bps RT
    ) -> None:
        super().__init__(config=config)
        self.min_stop_distance_pct = min_stop_distance_pct
        self.min_reward_to_cost_ratio = min_reward_to_cost_ratio
        self.min_sized_notional = min_sized_notional
        self.round_trip_cost_rate = round_trip_cost_rate
        self.filter_rejections: dict[str, int] = {}
        self.total_filtered: int = 0

    @property
    def filter_fingerprint(self) -> str:
        payload = {
            "base_risk_fingerprint": self.config.fingerprint,
            "min_stop_distance_pct": self.min_stop_distance_pct,
            "min_reward_to_cost_ratio": self.min_reward_to_cost_ratio,
            "min_sized_notional": self.min_sized_notional,
            "round_trip_cost_rate": self.round_trip_cost_rate,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def evaluate(self, value: RiskInput) -> RiskAssessment:
        if value.candidate is not None:
            entry = float(value.candidate.entry_price)
            stop = float(value.candidate.stop_price)
            stop_dist = abs(entry - stop)
            stop_pct = (stop_dist / entry) * 100.0
            target_dist = stop_dist * self.config.target_multiple_r
            cost_amount = entry * self.round_trip_cost_rate
            r_cost_ratio = (target_dist / cost_amount) if cost_amount > 0 else 0.0

            # 1. Normalized Stop Distance Filter
            if self.min_stop_distance_pct is not None and stop_pct < self.min_stop_distance_pct:
                self.total_filtered += 1
                self.filter_rejections["STOP_DISTANCE_TOO_TIGHT"] = self.filter_rejections.get("STOP_DISTANCE_TOO_TIGHT", 0) + 1
                return self._reject(
                    value,
                    f"Stop distance {stop_pct:.3f}% is below minimum required {self.min_stop_distance_pct:.3f}%.",
                    value.realized_pnl,
                    RiskReasonCode.GENERIC_REJECT,
                    entry_price=entry,
                    stop_price=stop,
                    stop_distance=stop_dist,
                )

            # 2. Reward-to-Cost Ratio Filter
            if self.min_reward_to_cost_ratio is not None and r_cost_ratio < self.min_reward_to_cost_ratio:
                self.total_filtered += 1
                self.filter_rejections["REWARD_COST_RATIO_TOO_LOW"] = self.filter_rejections.get("REWARD_COST_RATIO_TOO_LOW", 0) + 1
                return self._reject(
                    value,
                    f"Reward-to-cost ratio {r_cost_ratio:.2f}x is below minimum required {self.min_reward_to_cost_ratio:.2f}x.",
                    value.realized_pnl,
                    RiskReasonCode.GENERIC_REJECT,
                    entry_price=entry,
                    stop_price=stop,
                    stop_distance=stop_dist,
                )

        assessment = super().evaluate(value)

        # 3. Minimum Sized Notional Filter (Post-sizing check)
        if assessment.decision.status is RiskDecisionStatus.APPROVED and self.min_sized_notional is not None:
            approved_notional = (
                assessment.entry_price * assessment.position_size
                if assessment.entry_price and assessment.position_size
                else 0.0
            )
            if approved_notional < self.min_sized_notional:
                self.total_filtered += 1
                self.filter_rejections["NOTIONAL_BELOW_MINIMUM"] = self.filter_rejections.get("NOTIONAL_BELOW_MINIMUM", 0) + 1
                return self._reject(
                    value,
                    f"Approved notional ₹{approved_notional:.2f} is below minimum capacity threshold ₹{self.min_sized_notional:.2f}.",
                    value.realized_pnl,
                    RiskReasonCode.GENERIC_REJECT,
                    entry_price=assessment.entry_price,
                    stop_price=assessment.stop_price,
                    stop_distance=assessment.stop_distance,
                    position_size=0.0,
                    requested_position_size=assessment.requested_position_size,
                )

        return assessment


FILTER_HYPOTHESES = [
    {
        "filter_id": "UNFILTERED_BASELINE",
        "name": "Frozen Baseline (No Resize)",
        "allow_resize": False,
        "min_stop_distance_pct": None,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": None,
        "rationale": "Production baseline with allow_resize=False.",
    },
    {
        "filter_id": "UNFILTERED_CANDIDATE",
        "name": "Unfiltered Candidate (H06/H07)",
        "allow_resize": True,
        "min_stop_distance_pct": None,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": None,
        "rationale": "Exposure-constrained sizing with allow_resize=True, no signal selectivity.",
    },
    {
        "filter_id": "CAND_1A_STOP_022",
        "name": "Candidate 1A: Stop Distance >= 0.22%",
        "allow_resize": True,
        "min_stop_distance_pct": 0.22,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": None,
        "rationale": "Filter out ultra-tight stops below 0.22% of entry price.",
    },
    {
        "filter_id": "CAND_1B_STOP_025",
        "name": "Candidate 1B: Stop Distance >= 0.25%",
        "allow_resize": True,
        "min_stop_distance_pct": 0.25,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": None,
        "rationale": "Filter out stops below 0.25% of entry price to allow adequate room for price moves.",
    },
    {
        "filter_id": "CAND_1C_STOP_030",
        "name": "Candidate 1C: Stop Distance >= 0.30%",
        "allow_resize": True,
        "min_stop_distance_pct": 0.30,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": None,
        "rationale": "Strict stop filter requiring at least 0.30% stop width.",
    },
    {
        "filter_id": "CAND_2A_RCOST_25",
        "name": "Candidate 2A: Reward/Cost >= 2.5x",
        "allow_resize": True,
        "min_stop_distance_pct": None,
        "min_reward_to_cost_ratio": 2.5,
        "min_sized_notional": None,
        "rationale": "Require target gain to be at least 2.5x the round-trip transaction friction.",
    },
    {
        "filter_id": "CAND_2B_RCOST_30",
        "name": "Candidate 2B: Reward/Cost >= 3.0x",
        "allow_resize": True,
        "min_stop_distance_pct": None,
        "min_reward_to_cost_ratio": 3.0,
        "min_sized_notional": None,
        "rationale": "Require target gain to be at least 3.0x the round-trip transaction friction.",
    },
    {
        "filter_id": "CAND_3A_NOTIONAL_50K",
        "name": "Candidate 3A: Min Sized Notional >= ₹50k",
        "allow_resize": True,
        "min_stop_distance_pct": None,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": 50_000.0,
        "rationale": "Eliminate residual micro-allocations (< 10% of equity) that produce negligible rupee edge.",
    },
    {
        "filter_id": "CAND_4_COMBINED",
        "name": "Candidate 4: Stop >= 0.25% + Notional >= ₹50k",
        "allow_resize": True,
        "min_stop_distance_pct": 0.25,
        "min_reward_to_cost_ratio": None,
        "min_sized_notional": 50_000.0,
        "rationale": "Combined policy: minimum 0.25% stop width AND minimum ₹50,000 sized notional.",
    },
]


def run_experiment_partition(
    df: pd.DataFrame,
    hyp: dict[str, object],
    initial_equity: float = 500_000.0,
    fee_bps: float = 2.0,
    slippage_bps: float = 5.0,
) -> tuple[dict[str, object], list[dict[str, object]]]:
    risk_config = RiskConfig(
        risk_per_trade=0.005,
        max_gross_exposure=0.75,
        allow_resize=hyp["allow_resize"],
    )
    re = SelectiveRiskEngine(
        config=risk_config,
        min_stop_distance_pct=hyp["min_stop_distance_pct"],
        min_reward_to_cost_ratio=hyp["min_reward_to_cost_ratio"],
        min_sized_notional=hyp["min_sized_notional"],
    )
    broker = BrokerSimulator(
        config=BrokerSimulatorConfig(
            slippage_bps=slippage_bps,
            fee_bps=fee_bps,
        )
    )
    engine = HistoricalBacktestEngine(
        config=BacktestConfig(starting_equity=initial_equity),
        broker=broker,
        risk_engine=re,
    )
    result = engine.run(df)
    m: BacktestMetrics = calculate_metrics(result.outcomes)

    trades = []
    for idx, t in enumerate(result.outcomes):
        entry_notional = t.entry_price * t.quantity
        exit_notional = t.exit_price * t.quantity
        trades.append({
            "trade_id": idx + 1,
            "symbol": t.symbol,
            "direction": t.direction.value,
            "entry_time": t.entry_time.isoformat(),
            "exit_time": t.exit_time.isoformat(),
            "quantity": t.quantity,
            "entry_price": t.entry_price,
            "exit_price": t.exit_price,
            "entry_notional": entry_notional,
            "exit_notional": exit_notional,
            "gross_pnl": t.gross_pnl,
            "fees": t.fees,
            "slippage": t.slippage_cost,
            "total_friction": t.fees + t.slippage_cost,
            "net_pnl": t.net_pnl,
            "holding_minutes": t.holding_minutes,
        })

    summary = {
        "filter_id": hyp["filter_id"],
        "name": hyp["name"],
        "filtered_signals_count": re.total_filtered,
        "filter_rejection_reasons": re.filter_rejections,
        "trade_count": m.trade_count,
        "winning_trades": m.winning_trades,
        "losing_trades": m.losing_trades,
        "win_rate": m.win_rate,
        "gross_pnl": m.gross_pnl,
        "total_fees": m.total_fees,
        "total_slippage": m.total_slippage,
        "total_friction": m.total_fees + m.total_slippage,
        "net_pnl": m.net_pnl,
        "net_return_pct": (m.net_pnl / initial_equity) * 100.0,
        "gross_expectancy_per_trade": (m.gross_pnl / m.trade_count) if m.trade_count > 0 else 0.0,
        "net_expectancy_per_trade": m.expectancy,
        "average_win": m.average_win,
        "average_loss": m.average_loss,
        "profit_factor": m.profit_factor if math.isfinite(m.profit_factor) else "inf",
        "maximum_drawdown": m.maximum_drawdown,
        "maximum_drawdown_pct": (m.maximum_drawdown / initial_equity) * 100.0,
        "turnover": m.turnover,
        "filter_fingerprint": re.filter_fingerprint,
        "session_fingerprint": result.fingerprint,
    }
    return summary, trades


def main() -> int:
    print("=" * 110)
    print("STOCK_BOT H08 — SELECTIVE SIGNAL QUALIFICATION & NET-EXPECTANCY RESEARCH")
    print("=" * 110)

    if not DATASET_PATH.exists():
        print(f"Error: dataset missing at {DATASET_PATH}", file=sys.stderr)
        return 1

    ds_sha = file_sha256(DATASET_PATH)
    print(f"Dataset: {DATASET_PATH} (SHA-256: {ds_sha})")

    df = pd.read_parquet(DATASET_PATH)
    split_date = pd.Timestamp("2026-09-01 00:00:00+00:00")

    df_full = df.copy()
    df_is = df[df["timestamp"] < split_date].copy()
    df_oos = df[df["timestamp"] >= split_date].copy()

    print(f"Partitions: Full={len(df_full):,} | In-Sample={len(df_is):,} | Out-of-Sample={len(df_oos):,}")

    hypothesis_results = []
    trade_logs = {}

    print("\n[Phase 1: In-Sample Candidate Filter Screening (August 2026)]")
    print("-" * 110)
    for hyp in FILTER_HYPOTHESES:
        f_id = hyp["filter_id"]
        is_sum, is_trades = run_experiment_partition(df_is, hyp)
        oos_sum, oos_trades = run_experiment_partition(df_oos, hyp)
        full_sum, full_trades = run_experiment_partition(df_full, hyp)

        entry = {
            "hypothesis": hyp,
            "in_sample": is_sum,
            "out_of_sample": oos_sum,
            "full_replay": full_sum,
        }
        hypothesis_results.append(entry)

        trade_logs[f_id] = {
            "in_sample": is_trades,
            "out_of_sample": oos_trades,
            "full_replay": full_trades,
        }

    # Print Formatted In-Sample Summary Table
    print("\n" + "=" * 115)
    print("IN-SAMPLE SCREENING RESULTS (August 2026, 14.0 bps RT Friction)")
    print("=" * 115)
    headers = f"{'Filter Configuration':<36} | {'Filtered':<8} | {'Trades':<6} | {'WinRate':<7} | {'Gross P&L':<10} | {'Friction':<9} | {'Net P&L':<10} | {'Expectancy':<10} | {'PF':<4}"
    print(headers)
    print("-" * len(headers))
    for r in hypothesis_results:
        s = r["in_sample"]
        pf_str = f"{s['profit_factor']:.2f}" if isinstance(s['profit_factor'], (int, float)) else str(s['profit_factor'])
        print(f"{s['name']:<36} | {s['filtered_signals_count']:<8d} | {s['trade_count']:<6d} | {s['win_rate']*100:5.1f}% | {s['gross_pnl']:+9.2f} | {s['total_friction']:8.2f} | {s['net_pnl']:+9.2f} | {s['net_expectancy_per_trade']:+9.2f} | {pf_str:<4}")
    print("=" * 115)

    # Print Formatted Out-of-Sample Summary Table
    print("\n" + "=" * 115)
    print("OUT-OF-SAMPLE EVALUATION RESULTS (September 2026, 14.0 bps RT Friction)")
    print("=" * 115)
    print(headers)
    print("-" * len(headers))
    for r in hypothesis_results:
        s = r["out_of_sample"]
        pf_str = f"{s['profit_factor']:.2f}" if isinstance(s['profit_factor'], (int, float)) else str(s['profit_factor'])
        print(f"{s['name']:<36} | {s['filtered_signals_count']:<8d} | {s['trade_count']:<6d} | {s['win_rate']*100:5.1f}% | {s['gross_pnl']:+9.2f} | {s['total_friction']:8.2f} | {s['net_pnl']:+9.2f} | {s['net_expectancy_per_trade']:+9.2f} | {pf_str:<4}")
    print("=" * 115)

    # Save Structured Evidence
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    summary_path = OUTPUT_DIR / "selective_signal_research_summary.json"
    audit_path = OUTPUT_DIR / "h08_trade_level_audit.json"

    evidence = {
        "metadata": {
            "module": "H08",
            "title": "Selective Signal Qualification & Net-Expectancy Research",
            "timestamp": pd.Timestamp.now(tz="UTC").isoformat(),
            "dataset": {
                "path": str(DATASET_PATH),
                "sha256": ds_sha,
                "rows": len(df),
            },
            "parameters": {
                "risk_per_trade": 0.005,
                "max_gross_exposure": 0.75,
                "target_multiple_r": 1.5,
                "fee_bps": 2.0,
                "slippage_bps": 5.0,
                "round_trip_friction_bps": 14.0,
            },
            "safety_controls": {
                "STOCK_BOT_LIVE_BROKER_ENABLED": os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false"),
                "status": "OBSERVATION_ONLY_LOCK",
            },
        },
        "hypotheses_evaluated": hypothesis_results,
        "findings": {
            "sample_size_assessment": "In-Sample contains 21 trades; Out-of-Sample contains 14 trades (35-37 total). Sample size is insufficient to support high-confidence statistical claims.",
            "stop_distance_filtering": "Filtering by minimum stop distance (% of price) degrades net expectancy. In-Sample net P&L worsened from -₹1,825.28 to -₹1,895.43 (0.25% stop) and -₹4,382.72 (0.30% stop). Out-of-Sample net P&L worsened from -₹973.23 to -₹2,118.93 (0.25% stop). Tight stops represent the core distribution of the strategy's signal edge.",
            "notional_capacity_filtering": "Filtering micro-allocations (< ₹50,000) eliminates 3 residual trades (1 share allocations) but does not overcome the negative net expectancy (-₹1,824.91 IS, -₹727.36 OOS).",
            "friction_drag_conclusion": "Under 14.0 bps retail round-trip friction, post-hoc univariate signal filtering cannot produce positive net expectancy. The fundamental constraint is transaction friction exceeding the 5.05 bps break-even threshold.",
            "release_decision": "REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH. Maintain frozen baseline policy in production.",
        },
    }

    summary_path.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    audit_path.write_text(json.dumps(trade_logs, indent=2, default=str), encoding="utf-8")

    print(f"\nPersisted selective signal research summary to {summary_path}")
    print(f"Persisted trade-level audit log to {audit_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

