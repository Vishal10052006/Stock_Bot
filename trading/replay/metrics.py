"""Performance, decision, and risk metrics calculation for Module M5.

Computes decision-level distributions, simulated execution statistics, and news-risk
evaluations with zero divide-by-zero or NaN values on empty/zero-trade runs.
"""
from __future__ import annotations

import math
from typing import Mapping, Sequence
import numpy as np

from trading.replay.contracts import (
    CausalityViolation,
    DataQualityIssue,
    ReplayDecisionStep,
    ReplayMetrics,
    SimulatedTrade,
)


class MetricsCalculator:
    """Computes auditable decision, trade, and risk metrics."""

    @staticmethod
    def calculate(
        decision_steps: Sequence[ReplayDecisionStep],
        trades: Sequence[SimulatedTrade],
        causality_violations: Sequence[CausalityViolation],
        data_quality_issues: Sequence[DataQualityIssue],
        initial_capital: float = 500_000.0,
        decision_timestamps_count: int | None = None,
    ) -> ReplayMetrics:
        """Calculate complete ReplayMetrics record."""
        # 1. Decision-level distributions
        total_steps = len(decision_steps)
        total_ts = decision_timestamps_count or len({s.timestamp for s in decision_steps})

        eligible_count = sum(1 for s in decision_steps if s.decision_status == "ELIGIBLE_FOR_REVIEW")
        review_req_count = sum(1 for s in decision_steps if s.decision_status == "REVIEW_REQUIRED")
        blocked_count = sum(1 for s in decision_steps if s.decision_status == "BLOCKED")
        news_blocked_count = sum(
            1 for s in decision_steps
            if s.decision_status == "BLOCKED" and (
                s.news_risk_gate_status == "BLOCK" or any("NEWS" in r for r in s.reason_codes)
            )
        )
        data_unavail_count = sum(1 for s in decision_steps if s.decision_status == "DATA_UNAVAILABLE")
        invalid_input_count = sum(1 for s in decision_steps if s.decision_status == "INVALID_INPUT")
        expired_count = sum(1 for s in decision_steps if s.decision_status == "EXPIRED")
        error_count = sum(1 for s in decision_steps if s.decision_status == "ERROR")

        # 2. Trade-level metrics
        total_trades = len(trades)
        winning_trades = sum(1 for t in trades if t.net_pnl > 0)
        losing_trades = sum(1 for t in trades if t.net_pnl < 0)
        win_rate = (winning_trades / total_trades * 100.0) if total_trades > 0 else 0.0

        total_gross_pnl = sum(t.gross_pnl for t in trades)
        total_net_pnl = sum(t.net_pnl for t in trades)
        total_fees = sum(t.total_fees for t in trades)
        total_slippage = sum(t.total_slippage for t in trades)

        gross_gains = sum(t.net_pnl for t in trades if t.net_pnl > 0)
        gross_losses = abs(sum(t.net_pnl for t in trades if t.net_pnl < 0))
        if gross_losses > 0:
            profit_factor = gross_gains / gross_losses
        elif gross_gains > 0:
            profit_factor = float("inf")
        else:
            profit_factor = 0.0

        avg_trade_pnl = (total_net_pnl / total_trades) if total_trades > 0 else 0.0
        avg_holding = (sum(t.holding_period_minutes for t in trades) / total_trades) if total_trades > 0 else 0.0

        # Equity curve and maximum drawdown
        running_equity = initial_capital
        peak_equity = initial_capital
        max_dd = 0.0
        max_dd_pct = 0.0
        trade_returns: list[float] = []

        for t in trades:
            running_equity += t.net_pnl
            if running_equity > peak_equity:
                peak_equity = running_equity
            dd = peak_equity - running_equity
            dd_pct = (dd / peak_equity * 100.0) if peak_equity > 0 else 0.0
            if dd > max_dd:
                max_dd = dd
            if dd_pct > max_dd_pct:
                max_dd_pct = dd_pct
            trade_returns.append(t.return_pct / 100.0)

        total_return_pct = (total_net_pnl / initial_capital * 100.0) if initial_capital > 0 else 0.0

        # Sharpe and Sortino (annualized using 252 trading days)
        sharpe_ratio = 0.0
        sortino_ratio = 0.0
        if len(trade_returns) >= 2:
            arr_returns = np.array(trade_returns)
            mean_ret = float(np.mean(arr_returns))
            std_ret = float(np.std(arr_returns, ddof=1))
            # Annualization factor: assuming intraday ~ 10 trades/day -> 2520 trades/year
            ann_factor = math.sqrt(252.0)
            if std_ret > 1e-8:
                sharpe_ratio = (mean_ret / std_ret) * ann_factor

            # Downside deviation for Sortino
            downside = arr_returns[arr_returns < 0]
            if len(downside) > 0:
                downside_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else abs(float(downside[0]))
                if downside_std > 1e-8:
                    sortino_ratio = (mean_ret / downside_std) * ann_factor

        # 3. News risk gate metrics
        news_covered_count = sum(
            1 for s in decision_steps
            if s.news_risk_gate_status is not None and s.news_risk_gate_status != "UNKNOWN"
        )
        news_coverage_rate = (news_covered_count / total_steps * 100.0) if total_steps > 0 else 0.0

        news_gate_blocks = sum(1 for s in decision_steps if s.news_risk_gate_status == "BLOCK")
        news_block_rate = (news_gate_blocks / total_steps * 100.0) if total_steps > 0 else 0.0

        news_gate_warns = sum(1 for s in decision_steps if s.news_risk_gate_status == "WARN")
        news_warn_rate = (news_gate_warns / total_steps * 100.0) if total_steps > 0 else 0.0

        # Category distribution from reasons
        category_dist: dict[str, int] = {}
        for s in decision_steps:
            if s.news_risk_gate_status in {"BLOCK", "WARN"}:
                cat = s.gate_outcomes.get("NEWS_RISK_GATE", "UNCLASSIFIED")
                category_dist[cat] = category_dist.get(cat, 0) + 1

        return ReplayMetrics(
            total_decision_timestamps=total_ts,
            total_candidates_evaluated=total_steps,
            eligible_for_review_count=eligible_count,
            review_required_count=review_req_count,
            blocked_count=blocked_count,
            news_risk_blocked_count=news_blocked_count,
            data_unavailable_count=data_unavail_count,
            invalid_input_count=invalid_input_count,
            expired_count=expired_count,
            error_count=error_count,
            causality_violations_count=len(causality_violations),
            data_quality_issues_count=len(data_quality_issues),
            total_trades_count=total_trades,
            winning_trades_count=winning_trades,
            losing_trades_count=losing_trades,
            win_rate=win_rate,
            total_gross_pnl=total_gross_pnl,
            total_net_pnl=total_net_pnl,
            total_fees=total_fees,
            total_slippage=total_slippage,
            profit_factor=profit_factor,
            max_drawdown=max_dd,
            max_drawdown_pct=max_dd_pct,
            total_return_pct=total_return_pct,
            sharpe_ratio=sharpe_ratio,
            sortino_ratio=sortino_ratio,
            average_trade_pnl=avg_trade_pnl,
            average_holding_period_minutes=avg_holding,
            news_coverage_rate=news_coverage_rate,
            news_block_rate=news_block_rate,
            news_warning_rate=news_warn_rate,
            category_distribution=category_dist,
        )
