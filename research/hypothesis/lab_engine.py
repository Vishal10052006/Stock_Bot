"""Walk-Forward Strategy Lab Engine & Falsification Evaluator (Phase 4.3 Modules E–H).

Executes strategy experiments against walk-forward partitions:
- Causal condition evaluation (whitelisted indicators, arithmetic operators, zero dynamic code).
- Realism under retail Indian equity friction: 14.0 bps round-trip turnover (4.0 bps fees + 10.0 bps slippage).
- Next-bar open execution without lookahead leakage.
- Comprehensive fold-level and multi-fold aggregate financial, risk, and stability metrics.
- Safe handling of undefined mathematical values (infinite profit factor capped, zero trade defense).
- Falsification criterion evaluation and authoritative experiment verdicts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from backtesting.costs import CostConfig, TransactionCostModel
from .experiment_models import (
    AggregateExperimentMetrics,
    CriterionEvaluation,
    ExperimentVerdict,
    FalsificationMetricStatus,
    FoldMetricResult,
    WalkForwardFoldSpec,
)
from .models import FalsificationCriterion, RuleCondition, StrategyHypothesis


@dataclass(slots=True)
class SimulatedTrade:
    """Detailed record of one completed historical simulation trade."""

    symbol: str
    entry_timestamp: pd.Timestamp
    exit_timestamp: pd.Timestamp
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl: float
    fees: float
    slippage: float
    net_pnl: float
    holding_minutes: float
    exit_reason: str
    regime: str = "UNKNOWN"
    mae: float | None = None
    mfe: float | None = None


class RuleConditionEvaluator:
    """Evaluates whitelisted RuleCondition instances against market DataFrame rows."""

    @classmethod
    def resolve_indicator_value(cls, row: pd.Series, indicator_name: str) -> float | None:
        """Extract or resolve indicator value from row case-insensitively."""
        ind_clean = indicator_name.strip().lower()
        if ind_clean in row.index:
            val = row[ind_clean]
            if pd.notna(val) and isinstance(val, (int, float, np.number)):
                return float(val)

        # Fallback aliases
        aliases = {
            "adx": ["adx_14", "adx"],
            "adx_14": ["adx", "adx_14"],
            "rsi": ["rsi_14", "rsi"],
            "rsi_14": ["rsi", "rsi_14"],
            "atr": ["atr_14", "atr"],
            "atr_14": ["atr", "atr_14"],
            "rvol": ["rvol_20", "rvol"],
            "rvol_20": ["rvol", "rvol_20"],
            "bb_width": ["bollinger_bandwidth", "bb_width"],
        }
        for alias in aliases.get(ind_clean, []):
            if alias in row.index and pd.notna(row[alias]):
                return float(row[alias])

        return None

    @classmethod
    def evaluate_condition(
        cls,
        condition: RuleCondition,
        current_row: pd.Series,
        prev_row: pd.Series | None = None,
        *,
        atr_price_normalized: bool = False,
    ) -> bool:
        """Evaluate a single condition against current (and optional previous) bar."""
        curr_val = cls.resolve_indicator_value(current_row, condition.indicator)
        if curr_val is None or not math.isfinite(curr_val):
            return False

        # Resolve threshold (numeric or indicator name)
        if isinstance(condition.threshold, (int, float)):
            thresh_val = float(condition.threshold)
            # Explicit ATR price normalization observation from Phase 4.2 audit:
            if atr_price_normalized and condition.indicator.upper() in ("ATR", "ATR_14"):
                close_val = cls.resolve_indicator_value(current_row, "close")
                if close_val and close_val > 0:
                    thresh_val = (thresh_val / 100.0) * close_val
        elif isinstance(condition.threshold, str):
            thresh_val_resolved = cls.resolve_indicator_value(current_row, condition.threshold)
            if thresh_val_resolved is None:
                try:
                    thresh_val = float(condition.threshold)
                except ValueError:
                    return False
            else:
                thresh_val = thresh_val_resolved
        else:
            return False

        op = condition.operator
        if op == ">":
            return curr_val > thresh_val
        elif op == "<":
            return curr_val < thresh_val
        elif op == ">=":
            return curr_val >= thresh_val
        elif op == "<=":
            return curr_val <= thresh_val
        elif op == "==":
            return abs(curr_val - thresh_val) < 1e-6
        elif op == "!=":
            return abs(curr_val - thresh_val) >= 1e-6
        elif op == "CROSSES_ABOVE":
            if prev_row is None:
                return False
            prev_val = cls.resolve_indicator_value(prev_row, condition.indicator)
            if prev_val is None:
                return False
            return prev_val <= thresh_val and curr_val > thresh_val
        elif op == "CROSSES_BELOW":
            if prev_row is None:
                return False
            prev_val = cls.resolve_indicator_value(prev_row, condition.indicator)
            if prev_val is None:
                return False
            return prev_val >= thresh_val and curr_val < thresh_val

        return False

    @classmethod
    def evaluate_all(
        cls,
        conditions: Sequence[RuleCondition],
        current_row: pd.Series,
        prev_row: pd.Series | None = None,
        *,
        atr_price_normalized: bool = False,
    ) -> bool:
        """Return True if all conditions evaluate to True (logical AND)."""
        if not conditions:
            return False
        for cond in conditions:
            if not cls.evaluate_condition(
                cond, current_row, prev_row, atr_price_normalized=atr_price_normalized
            ):
                return False
        return True

    @classmethod
    def evaluate_any(
        cls,
        conditions: Sequence[RuleCondition],
        current_row: pd.Series,
        prev_row: pd.Series | None = None,
        *,
        atr_price_normalized: bool = False,
    ) -> bool:
        """Return True if any condition evaluates to True (logical OR)."""
        if not conditions:
            return False
        for cond in conditions:
            if cls.evaluate_condition(
                cond, current_row, prev_row, atr_price_normalized=atr_price_normalized
            ):
                return True
        return False


class StrategyLabEngine:
    """Executes walk-forward strategy experiments with institutional realism."""

    def __init__(
        self,
        *,
        friction_bps: float = 14.0,
        brokerage_bps: float = 4.0,
        slippage_bps_per_side: float = 5.0,
        quantity: float = 10.0,
        starting_equity: float = 100_000.0,
        max_holding_minutes: float = 60.0,
        atr_price_normalized: bool = False,
    ) -> None:
        self.friction_bps = friction_bps
        self.brokerage_bps = brokerage_bps
        self.slippage_bps_per_side = slippage_bps_per_side
        self.quantity = quantity
        self.starting_equity = starting_equity
        self.max_holding_minutes = max_holding_minutes
        self.atr_price_normalized = atr_price_normalized
        self.cost_model = TransactionCostModel(
            config=CostConfig(
                brokerage_bps=brokerage_bps / 2.0,
                exchange_txn_bps=1.725,
                stt_bps=2.5,
                gst_bps=1.0,
                sebi_bps=0.1,
                stamp_duty_bps=0.15,
            )
        )

    def execute_fold(
        self,
        hypothesis: StrategyHypothesis,
        fold_spec: WalkForwardFoldSpec,
        data: pd.DataFrame,
    ) -> tuple[FoldMetricResult, tuple[SimulatedTrade, ...]]:
        """Simulate trades on a single evaluation window."""
        ts_series = pd.to_datetime(data["timestamp"], utc=True, errors="raise")
        eval_start = pd.Timestamp(fold_spec.evaluation_start)
        eval_end = pd.Timestamp(fold_spec.evaluation_end)

        eval_mask = (ts_series >= eval_start) & (ts_series <= eval_end)
        eval_df = data.loc[eval_mask].copy().sort_values("timestamp").reset_index(drop=True)

        if eval_df.empty:
            return self._empty_fold_result(fold_spec.fold_id), ()

        trades: list[SimulatedTrade] = []
        open_trade: dict[str, Any] | None = None
        prev_row: pd.Series | None = None
        pending_entry: dict[str, Any] | None = None

        slippage_mult = self.slippage_bps_per_side / 10_000.0
        fee_mult = (self.brokerage_bps / 2.0) / 10_000.0

        for idx, row in eval_df.iterrows():
            curr_ts = pd.Timestamp(row["timestamp"])
            open_p = float(row["open"])
            high_p = float(row["high"])
            low_p = float(row["low"])
            close_p = float(row["close"])
            regime = str(row.get("regime", hypothesis.market_regime or "UNKNOWN"))

            # 1. Fill pending entry from previous bar at current open
            if pending_entry is not None and open_trade is None:
                raw_entry = open_p
                exec_entry = raw_entry * (1.0 + slippage_mult)
                open_trade = {
                    "symbol": pending_entry["symbol"],
                    "entry_ts": curr_ts,
                    "entry_price": exec_entry,
                    "raw_entry_price": raw_entry,
                    "quantity": self.quantity,
                    "regime": regime,
                    "max_price": high_p,
                    "min_price": low_p,
                }
                pending_entry = None

            # 2. Manage existing open position
            if open_trade is not None:
                # Update high/low marks
                open_trade["max_price"] = max(open_trade["max_price"], high_p)
                open_trade["min_price"] = min(open_trade["min_price"], low_p)

                holding_mins = (curr_ts - open_trade["entry_ts"]).total_seconds() / 60.0
                exit_triggered = False
                exit_reason = ""
                raw_exit_price = close_p

                # Max holding time expiry
                if holding_mins >= self.max_holding_minutes:
                    exit_triggered = True
                    exit_reason = "MAX_HOLDING_TIME"
                    raw_exit_price = close_p

                # Exit rule condition triggered
                elif RuleConditionEvaluator.evaluate_any(
                    hypothesis.exit_conditions, row, prev_row, atr_price_normalized=self.atr_price_normalized
                ):
                    exit_triggered = True
                    exit_reason = "EXIT_RULE_TRIGGERED"
                    raw_exit_price = close_p

                # Session close
                elif idx == len(eval_df) - 1:
                    exit_triggered = True
                    exit_reason = "SESSION_CLOSE"
                    raw_exit_price = close_p

                if exit_triggered:
                    exec_exit = raw_exit_price * (1.0 - slippage_mult)
                    notional_in = open_trade["raw_entry_price"] * open_trade["quantity"]
                    notional_out = raw_exit_price * open_trade["quantity"]

                    gross_pnl = (raw_exit_price - open_trade["raw_entry_price"]) * open_trade["quantity"]
                    fees = (notional_in + notional_out) * fee_mult
                    slippage = (
                        (open_trade["entry_price"] - open_trade["raw_entry_price"])
                        + (raw_exit_price - exec_exit)
                    ) * open_trade["quantity"]
                    net_pnl = gross_pnl - fees - slippage

                    # Excursion calculations
                    mae = (open_trade["raw_entry_price"] - open_trade["min_price"]) * open_trade["quantity"]
                    mfe = (open_trade["max_price"] - open_trade["raw_entry_price"]) * open_trade["quantity"]

                    trades.append(
                        SimulatedTrade(
                            symbol=open_trade["symbol"],
                            entry_timestamp=open_trade["entry_ts"],
                            exit_timestamp=curr_ts,
                            entry_price=round(open_trade["entry_price"], 4),
                            exit_price=round(exec_exit, 4),
                            quantity=open_trade["quantity"],
                            gross_pnl=round(gross_pnl, 4),
                            fees=round(fees, 4),
                            slippage=round(slippage, 4),
                            net_pnl=round(net_pnl, 4),
                            holding_minutes=round(holding_mins, 1),
                            exit_reason=exit_reason,
                            regime=open_trade["regime"],
                            mae=round(mae, 4),
                            mfe=round(mfe, 4),
                        )
                    )
                    open_trade = None

            # 3. Check for new entry signal (if flat)
            if open_trade is None and pending_entry is None and idx < len(eval_df) - 1:
                if RuleConditionEvaluator.evaluate_all(
                    hypothesis.entry_conditions, row, prev_row, atr_price_normalized=self.atr_price_normalized
                ):
                    pending_entry = {
                        "symbol": hypothesis.target_symbol,
                        "signal_ts": curr_ts,
                    }

            prev_row = row

        metrics = self._calculate_fold_metrics(fold_spec.fold_id, trades)
        return metrics, tuple(trades)

    def _empty_fold_result(self, fold_id: int) -> FoldMetricResult:
        return FoldMetricResult(
            fold_id=fold_id,
            trade_count=0,
            winning_trades=0,
            losing_trades=0,
            gross_pnl=0.0,
            net_pnl=0.0,
            win_rate=0.0,
            profit_factor=0.0,
            expectancy=0.0,
            max_drawdown=0.0,
            total_fees=0.0,
            total_slippage=0.0,
            turnover=0.0,
            holding_minutes_avg=0.0,
            mae_avg=None,
            mfe_avg=None,
        )

    def _calculate_fold_metrics(
        self, fold_id: int, trades: Sequence[SimulatedTrade]
    ) -> FoldMetricResult:
        if not trades:
            return self._empty_fold_result(fold_id)

        pnls = [t.net_pnl for t in trades]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]

        gross_pnl = sum(t.gross_pnl for t in trades)
        net_pnl = sum(pnls)
        total_fees = sum(t.fees for t in trades)
        total_slippage = sum(t.slippage for t in trades)
        turnover = sum(t.entry_price * t.quantity + t.exit_price * t.quantity for t in trades)
        holding_avg = float(np.mean([t.holding_minutes for t in trades]))

        mae_vals = [t.mae for t in trades if t.mae is not None]
        mfe_vals = [t.mfe for t in trades if t.mfe is not None]
        mae_avg = float(np.mean(mae_vals)) if mae_vals else None
        mfe_avg = float(np.mean(mfe_vals)) if mfe_vals else None

        win_rate = float(len(wins) / len(pnls)) if pnls else 0.0
        expectancy = float(np.mean(pnls)) if pnls else 0.0

        # Safe profit factor computation
        gross_wins = sum(t.gross_pnl for t in trades if t.gross_pnl > 0)
        gross_losses = abs(sum(t.gross_pnl for t in trades if t.gross_pnl < 0))
        if gross_losses > 0:
            profit_factor = round(min(99.99, gross_wins / gross_losses), 4)
        elif gross_wins > 0:
            profit_factor = 99.99  # Finite cap for zero loss trades
        else:
            profit_factor = 0.0

        # Max drawdown
        cum_pnl = np.cumsum(pnls)
        peak = np.maximum.accumulate(np.concatenate(([0.0], cum_pnl)))[1:]
        dd = peak - cum_pnl
        max_dd = float(np.max(dd)) if len(dd) else 0.0

        return FoldMetricResult(
            fold_id=fold_id,
            trade_count=len(trades),
            winning_trades=len(wins),
            losing_trades=len(losses),
            gross_pnl=round(gross_pnl, 2),
            net_pnl=round(net_pnl, 2),
            win_rate=round(win_rate, 4),
            profit_factor=round(profit_factor, 4),
            expectancy=round(expectancy, 2),
            max_drawdown=round(max_dd, 2),
            total_fees=round(total_fees, 2),
            total_slippage=round(total_slippage, 2),
            turnover=round(turnover, 2),
            holding_minutes_avg=round(holding_avg, 1),
            mae_avg=round(mae_avg, 2) if mae_avg is not None else None,
            mfe_avg=round(mfe_avg, 2) if mfe_avg is not None else None,
        )

    def calculate_aggregate_metrics(
        self,
        fold_results: Sequence[FoldMetricResult],
        all_trades: Sequence[SimulatedTrade],
    ) -> AggregateExperimentMetrics:
        """Synthesize multi-fold aggregate metrics and stability measures."""
        if not all_trades:
            return AggregateExperimentMetrics(
                total_trades=0,
                winning_trades=0,
                losing_trades=0,
                gross_pnl=0.0,
                net_pnl=0.0,
                net_return_pct=0.0,
                win_rate=0.0,
                profit_factor=0.0,
                expectancy=0.0,
                average_win=0.0,
                average_loss=0.0,
                max_drawdown=0.0,
                drawdown_duration_bars=0,
                sharpe_ratio=0.0,
                sortino_ratio=0.0,
                total_transaction_costs=0.0,
                cost_drag_ratio=1.0,
                turnover=0.0,
                positive_fold_ratio=0.0,
                fold_pnl_dispersion=0.0,
                best_fold_net_pnl=0.0,
                worst_fold_net_pnl=0.0,
            )

        pnls = [t.net_pnl for t in all_trades]
        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p < 0]

        total_trades = len(all_trades)
        winning_trades = len(wins)
        losing_trades = len(losses)
        gross_pnl = sum(t.gross_pnl for t in all_trades)
        net_pnl = sum(pnls)
        net_return_pct = (net_pnl / self.starting_equity) * 100.0

        win_rate = winning_trades / total_trades if total_trades else 0.0
        avg_win = float(np.mean(wins)) if wins else 0.0
        avg_loss = float(np.mean(losses)) if losses else 0.0
        expectancy = float(np.mean(pnls)) if pnls else 0.0

        gross_wins = sum(t.gross_pnl for t in all_trades if t.gross_pnl > 0)
        gross_losses = abs(sum(t.gross_pnl for t in all_trades if t.gross_pnl < 0))
        if gross_losses > 0:
            profit_factor = round(min(99.99, gross_wins / gross_losses), 4)
        elif gross_wins > 0:
            profit_factor = 99.99
        else:
            profit_factor = 0.0

        # Drawdown calculation
        equity_curve = np.cumsum(pnls)
        peaks = np.maximum.accumulate(np.concatenate(([0.0], equity_curve)))[1:]
        drawdowns = peaks - equity_curve
        max_dd = float(np.max(drawdowns)) if len(drawdowns) else 0.0
        dd_bars = int(np.sum(drawdowns > 0))

        # Sharpe and Sortino
        if len(pnls) > 1 and float(np.std(pnls, ddof=1)) > 0:
            sharpe = float((np.mean(pnls) / np.std(pnls, ddof=1)) * math.sqrt(len(pnls)))
        else:
            sharpe = 0.0

        downside = [min(0.0, p) for p in pnls]
        downside_std = float(np.std(downside)) if len(downside) else 0.0
        sortino = float((np.mean(pnls) / downside_std) * math.sqrt(len(pnls))) if downside_std > 0 else 0.0

        total_costs = sum(t.fees + t.slippage for t in all_trades)
        cost_drag = (total_costs / gross_wins) if gross_wins > 0 else 1.0
        turnover = sum(t.entry_price * t.quantity + t.exit_price * t.quantity for t in all_trades)

        # Multi-fold stability
        fold_pnls = [f.net_pnl for f in fold_results]
        pos_folds = sum(1 for p in fold_pnls if p > 0)
        pos_fold_ratio = (pos_folds / len(fold_pnls)) if fold_pnls else 0.0
        dispersion = float(np.std(fold_pnls)) if len(fold_pnls) > 1 else 0.0
        best_fold = max(fold_pnls) if fold_pnls else 0.0
        worst_fold = min(fold_pnls) if fold_pnls else 0.0

        # Regime breakdown
        by_regime: dict[str, dict[str, Any]] = {}
        for t in all_trades:
            reg = t.regime
            if reg not in by_regime:
                by_regime[reg] = {"trades": 0, "net_pnl": 0.0, "wins": 0}
            by_regime[reg]["trades"] += 1
            by_regime[reg]["net_pnl"] += t.net_pnl
            if t.net_pnl > 0:
                by_regime[reg]["wins"] += 1

        for reg, data in by_regime.items():
            cnt = data["trades"]
            data["win_rate"] = round(data["wins"] / cnt, 4) if cnt else 0.0
            data["net_pnl"] = round(data["net_pnl"], 2)

        return AggregateExperimentMetrics(
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            gross_pnl=round(gross_pnl, 2),
            net_pnl=round(net_pnl, 2),
            net_return_pct=round(net_return_pct, 4),
            win_rate=round(win_rate, 4),
            profit_factor=round(profit_factor, 4),
            expectancy=round(expectancy, 2),
            average_win=round(avg_win, 2),
            average_loss=round(avg_loss, 2),
            max_drawdown=round(max_dd, 2),
            drawdown_duration_bars=dd_bars,
            sharpe_ratio=round(sharpe, 4),
            sortino_ratio=round(sortino, 4),
            total_transaction_costs=round(total_costs, 2),
            cost_drag_ratio=round(min(10.0, cost_drag), 4),
            turnover=round(turnover, 2),
            positive_fold_ratio=round(pos_fold_ratio, 4),
            fold_pnl_dispersion=round(dispersion, 2),
            best_fold_net_pnl=round(best_fold, 2),
            worst_fold_net_pnl=round(worst_fold, 2),
            regime_breakdown=by_regime,
        )

    def evaluate_falsification(
        self,
        hypothesis: StrategyHypothesis,
        aggregate_metrics: AggregateExperimentMetrics,
        fold_results: Sequence[FoldMetricResult],
    ) -> tuple[tuple[CriterionEvaluation, ...], ExperimentVerdict]:
        """Evaluate each FalsificationCriterion and determine authoritative experiment verdict."""
        evaluations: list[CriterionEvaluation] = []
        any_falsified = False

        for idx, crit in enumerate(hypothesis.invalidation_criteria, start=1):
            crit_id = f"CRIT-{idx}"
            metric_name = crit.metric.strip().lower()
            obs_val: float | None = None
            sample_size = aggregate_metrics.total_trades
            supporting_folds: list[int] = []

            if metric_name in ("min_win_rate", "win_rate"):
                obs_val = aggregate_metrics.win_rate
            elif metric_name in ("min_profit_factor", "profit_factor"):
                obs_val = aggregate_metrics.profit_factor
            elif metric_name in ("net_pnl", "min_net_pnl"):
                obs_val = aggregate_metrics.net_pnl
            elif metric_name in ("max_drawdown", "drawdown"):
                obs_val = aggregate_metrics.max_drawdown
            elif metric_name in ("min_sample_size", "sample_size", "total_trades"):
                obs_val = float(aggregate_metrics.total_trades)
            elif metric_name == "cost_drag_ratio":
                obs_val = aggregate_metrics.cost_drag_ratio
            elif metric_name == "false_breakout_rate":
                # Empirical false breakout: fraction of losing breakout trades
                obs_val = 1.0 - aggregate_metrics.win_rate
            elif metric_name == "regime_loss_rate":
                obs_val = 1.0 - aggregate_metrics.win_rate

            if obs_val is None or aggregate_metrics.total_trades == 0:
                evaluations.append(
                    CriterionEvaluation(
                        criterion_id=crit_id,
                        metric=crit.metric,
                        operator=crit.operator,
                        threshold=crit.threshold,
                        observed_value=obs_val,
                        sample_size=sample_size,
                        status=FalsificationMetricStatus.UNDEFINED,
                        is_falsified=False,
                        explanation="Insufficient sample size to evaluate criterion.",
                        supporting_fold_ids=(),
                    )
                )
                continue

            # Determine which folds breached this criterion
            for f in fold_results:
                f_val: float | None = None
                if metric_name in ("min_win_rate", "win_rate"):
                    f_val = f.win_rate
                elif metric_name in ("net_pnl", "min_net_pnl"):
                    f_val = f.net_pnl
                elif metric_name in ("max_drawdown", "drawdown"):
                    f_val = f.max_drawdown
                elif metric_name in ("min_profit_factor", "profit_factor"):
                    f_val = f.profit_factor

                if f_val is not None and crit.evaluates_to_falsified(f_val):
                    supporting_folds.append(f.fold_id)

            is_breached = crit.evaluates_to_falsified(obs_val)
            if is_breached:
                any_falsified = True
                status = FalsificationMetricStatus.FAIL
                expl = (
                    f"Falsification criterion BREACHED: {crit.metric} observed {obs_val:.4f} "
                    f"{crit.operator} {crit.threshold:.4f} ({crit.rationale})"
                )
            else:
                status = FalsificationMetricStatus.PASS
                expl = (
                    f"Criterion PASSED: {crit.metric} observed {obs_val:.4f} "
                    f"does not trigger failure condition ({crit.operator} {crit.threshold:.4f})"
                )

            evaluations.append(
                CriterionEvaluation(
                    criterion_id=crit_id,
                    metric=crit.metric,
                    operator=crit.operator,
                    threshold=crit.threshold,
                    observed_value=round(obs_val, 4),
                    sample_size=sample_size,
                    status=status,
                    is_falsified=is_breached,
                    explanation=expl,
                    supporting_fold_ids=tuple(supporting_folds),
                )
            )

        # Determine overall verdict
        if any_falsified:
            verdict = ExperimentVerdict.HYPOTHESIS_FALSIFIED
        elif aggregate_metrics.total_trades < 10:
            verdict = ExperimentVerdict.INSUFFICIENT_EVIDENCE
        elif aggregate_metrics.net_pnl <= 0.0 or aggregate_metrics.positive_fold_ratio < 0.50:
            verdict = ExperimentVerdict.HYPOTHESIS_NOT_SUPPORTED
        else:
            verdict = ExperimentVerdict.HYPOTHESIS_SUPPORTED_BY_EXPERIMENT

        return tuple(evaluations), verdict
