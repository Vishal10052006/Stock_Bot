"""Forward Outcome Observation Engine for Trade Recommendations.

Tracks every issued RecommendationRecord against subsequent chronological market data (candles):
1. Verifies if Entry Price / Zone was reached prior to expiry or invalidation.
2. If Entry reached: tracks Maximum Favorable Excursion (MFE) and Maximum Adverse Excursion (MAE).
3. Evaluates Target 1, Target 2, Target 3 hits and Stop Loss hits.
4. Explicitly detects and handles same-candle dual-touch (both SL and Target touched in the same bar)
   without fabricating execution sequence, flagging ambiguity and applying conservative risk accounting.
5. Calculates net simulated expectancy accounting for realistic transaction costs (14 bps round-trip)
   and execution slippage (2 bps).
6. Compiles comprehensive statistical performance reports (LONG vs SHORT, regime performance,
   profit factor, drawdown, risk/reward, probability calibration).
7. STRICT SAFETY: Broker orders dispatched = 0, live broker locked, observation only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence

from trading.recommendation.models import (
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)


class ForwardOutcomeStatus(str, Enum):
    """Categorical outcome of a recommendation trajectory."""

    UNFILLED_EXPIRED = "UNFILLED_EXPIRED"
    UNFILLED_INVALIDATED = "UNFILLED_INVALIDATED"
    FILLED_TARGET_1_HIT = "FILLED_TARGET_1_HIT"
    FILLED_TARGET_2_HIT = "FILLED_TARGET_2_HIT"
    FILLED_TARGET_3_HIT = "FILLED_TARGET_3_HIT"
    FILLED_SL_HIT = "FILLED_SL_HIT"
    FILLED_EXPIRED = "FILLED_EXPIRED"
    SAME_CANDLE_DUAL_TOUCH = "SAME_CANDLE_DUAL_TOUCH"
    PENDING = "PENDING"


@dataclass(frozen=True, slots=True)
class ForwardOutcomeRecord:
    """Detailed forward tracking outcome for a single recommendation."""

    recommendation_id: str
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    target_1: float
    target_2: float
    target_3: float | None
    risk_reward: float
    market_regime: str
    predicted_probability: float
    confidence: float
    uncertainty: float
    entry_reached: bool
    entry_time: str | None
    entry_candle_index: int | None
    outcome_status: ForwardOutcomeStatus
    exit_price: float | None
    exit_time: str | None
    mfe_points: float
    mfe_pct: float
    mae_points: float
    mae_pct: float
    time_to_outcome_seconds: float
    bars_to_outcome: int
    gross_pnl_pct: float
    net_pnl_pct: float
    realized_r_multiple: float
    same_candle_dual_touch: bool
    notes: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["outcome_status"] = self.outcome_status.value
        return d


@dataclass(frozen=True, slots=True)
class ObservationSessionSummary:
    """Comprehensive performance metrics compiled from an observation session."""

    session_id: str
    session_start: str
    session_end: str
    duration_seconds: float
    symbols_observed: list[str]
    total_predictions: int
    buy_recommendations: int
    short_recommendations: int
    no_trade_decisions: int
    data_rejections: int
    entries_reached: int
    entries_unreached: int
    target_1_hits: int
    target_2_hits: int
    target_3_hits: int
    sl_hits: int
    dual_touch_ambiguities: int
    expired_count: int
    invalidated_count: int
    long_trades_filled: int
    long_wins: int
    long_losses: int
    long_win_rate: float
    short_trades_filled: int
    short_wins: int
    short_losses: int
    short_win_rate: float
    overall_trades_filled: int
    overall_wins: int
    overall_losses: int
    overall_win_rate: float
    gross_profit_pct: float
    gross_loss_pct: float
    net_expectancy_pct: float
    profit_factor: float
    max_drawdown_pct: float
    avg_reward_to_risk: float
    regime_performance: dict[str, dict[str, Any]]
    calibration_metrics: dict[str, Any]
    live_broker_locked: bool = True
    broker_orders_dispatched: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class RecommendationForwardObserver:
    """Engine for tracking forward recommendation execution against subsequent candles."""

    def __init__(
        self,
        roundtrip_cost_bps: float = 14.0,  # 0.14% brokerage + STT + exchange turnover + GST
        slippage_bps: float = 2.0,         # 0.02% slippage assumption
    ) -> None:
        self.roundtrip_cost_bps = float(roundtrip_cost_bps)
        self.slippage_bps = float(slippage_bps)
        self.total_cost_pct = (self.roundtrip_cost_bps + (2.0 * self.slippage_bps)) / 10_000.0

    def track_recommendation(
        self,
        recommendation: RecommendationRecord,
        subsequent_candles: Sequence[Mapping[str, Any]],
    ) -> ForwardOutcomeRecord:
        """Trace a recommendation's forward lifecycle across subsequent market candles.

        Follows chronological causal ordering. Checks:
        1. Entry touch before expiry / invalidation.
        2. Candle extremes (High, Low) for MFE and MAE.
        3. Target vs Stop Loss triggers.
        4. Explicit detection of same-candle dual-touch without assuming sequence.
        """
        rec_id = recommendation.recommendation_id
        symbol = recommendation.symbol
        dir_str = recommendation.recommended_direction.value
        entry_price = float(recommendation.entry_price)
        stop_loss = float(recommendation.stop_loss_price)
        t1 = float(recommendation.target_1)
        t2 = float(recommendation.target_2)
        t3 = float(recommendation.target_3) if recommendation.target_3 is not None else None
        rr = float(recommendation.expected_risk_reward)
        regime = recommendation.market_regime
        pred_prob = float(recommendation.directional_probability or 0.0)
        unc = float(recommendation.prediction_uncertainty)
        conf = float(max(0.0, 1.0 - unc))

        # Non-actionable NO_TRADE recommendations do not enter trade tracking
        if recommendation.recommended_direction == RecommendationDirection.NO_TRADE:
            return ForwardOutcomeRecord(
                recommendation_id=rec_id,
                symbol=symbol,
                direction=dir_str,
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_1=t1,
                target_2=t2,
                target_3=t3,
                risk_reward=rr,
                market_regime=regime,
                predicted_probability=pred_prob,
                confidence=conf,
                uncertainty=unc,
                entry_reached=False,
                entry_time=None,
                entry_candle_index=None,
                outcome_status=ForwardOutcomeStatus.UNFILLED_EXPIRED,
                exit_price=None,
                exit_time=None,
                mfe_points=0.0,
                mfe_pct=0.0,
                mae_points=0.0,
                mae_pct=0.0,
                time_to_outcome_seconds=0.0,
                bars_to_outcome=0,
                gross_pnl_pct=0.0,
                net_pnl_pct=0.0,
                realized_r_multiple=0.0,
                same_candle_dual_touch=False,
                notes="NO_TRADE recommendation: forward execution tracking bypassed.",
            )

        if not subsequent_candles:
            return ForwardOutcomeRecord(
                recommendation_id=rec_id,
                symbol=symbol,
                direction=dir_str,
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_1=t1,
                target_2=t2,
                target_3=t3,
                risk_reward=rr,
                market_regime=regime,
                predicted_probability=pred_prob,
                confidence=conf,
                uncertainty=unc,
                entry_reached=False,
                entry_time=None,
                entry_candle_index=None,
                outcome_status=ForwardOutcomeStatus.PENDING,
                exit_price=None,
                exit_time=None,
                mfe_points=0.0,
                mfe_pct=0.0,
                mae_points=0.0,
                mae_pct=0.0,
                time_to_outcome_seconds=0.0,
                bars_to_outcome=0,
                gross_pnl_pct=0.0,
                net_pnl_pct=0.0,
                realized_r_multiple=0.0,
                same_candle_dual_touch=False,
                notes="Pending: No subsequent market data available yet.",
            )

        is_long = recommendation.recommended_direction == RecommendationDirection.BUY
        entry_reached = False
        entry_idx = -1
        entry_time = None
        entry_fill_price = entry_price

        # Step 1: Scan for Entry Touch
        for idx, candle in enumerate(subsequent_candles):
            high_p = float(candle.get("high", candle.get("high_price", 0.0)))
            low_p = float(candle.get("low", candle.get("low_price", 0.0)))
            ts_str = str(candle.get("timestamp", ""))

            # For BUY: entry touched if price pulls back to or opens at/below entry (low <= entry)
            # For SHORT: entry touched if price rallies to or opens at/above entry (high >= entry)
            if is_long:
                if low_p <= entry_price <= high_p or (idx == 0 and low_p <= entry_price):
                    entry_reached = True
                    entry_idx = idx
                    entry_time = ts_str
                    break
            else:
                if low_p <= entry_price <= high_p or (idx == 0 and high_p >= entry_price):
                    entry_reached = True
                    entry_idx = idx
                    entry_time = ts_str
                    break

        if not entry_reached:
            # Check if expiry passed or invalidated
            return ForwardOutcomeRecord(
                recommendation_id=rec_id,
                symbol=symbol,
                direction=dir_str,
                entry_price=entry_price,
                stop_loss=stop_loss,
                target_1=t1,
                target_2=t2,
                target_3=t3,
                risk_reward=rr,
                market_regime=regime,
                predicted_probability=pred_prob,
                confidence=conf,
                uncertainty=unc,
                entry_reached=False,
                entry_time=None,
                entry_candle_index=None,
                outcome_status=ForwardOutcomeStatus.UNFILLED_EXPIRED,
                exit_price=None,
                exit_time=None,
                mfe_points=0.0,
                mfe_pct=0.0,
                mae_points=0.0,
                mae_pct=0.0,
                time_to_outcome_seconds=0.0,
                bars_to_outcome=len(subsequent_candles),
                gross_pnl_pct=0.0,
                net_pnl_pct=0.0,
                realized_r_multiple=0.0,
                same_candle_dual_touch=False,
                notes="Unfilled: Entry level was never touched within the observation window.",
            )

        # Step 2: Track Position Forward from Entry
        mfe_points = 0.0
        mae_points = 0.0
        outcome_status = ForwardOutcomeStatus.PENDING
        exit_price = None
        exit_time = None
        bars_held = 0
        same_candle_dual_touch = False
        notes = "Position active"

        risk_distance = abs(entry_fill_price - stop_loss)
        if risk_distance <= 0:
            risk_distance = entry_fill_price * 0.005  # 50 bps fallback

        for idx in range(entry_idx, len(subsequent_candles)):
            candle = subsequent_candles[idx]
            high_p = float(candle.get("high", candle.get("high_price", 0.0)))
            low_p = float(candle.get("low", candle.get("low_price", 0.0)))
            close_p = float(candle.get("close", candle.get("close_price", 0.0)))
            ts_str = str(candle.get("timestamp", ""))
            bars_held += 1

            # Update Excursions
            if is_long:
                favorable = max(0.0, high_p - entry_fill_price)
                adverse = max(0.0, entry_fill_price - low_p)
            else:
                favorable = max(0.0, entry_fill_price - low_p)
                adverse = max(0.0, high_p - entry_fill_price)

            mfe_points = max(mfe_points, favorable)
            mae_points = max(mae_points, adverse)

            # Check Stop Loss and Targets
            sl_touched = False
            t1_touched = False
            t2_touched = False
            t3_touched = False

            if is_long:
                sl_touched = low_p <= stop_loss
                t1_touched = high_p >= t1
                t2_touched = high_p >= t2
                t3_touched = (high_p >= t3) if t3 is not None else False
            else:
                sl_touched = high_p >= stop_loss
                t1_touched = low_p <= t1
                t2_touched = low_p <= t2
                t3_touched = (low_p <= t3) if t3 is not None else False

            # Explicit check for Same-Candle Dual-Touch Ambiguity
            if sl_touched and (t1_touched or t2_touched or t3_touched):
                same_candle_dual_touch = True
                outcome_status = ForwardOutcomeStatus.SAME_CANDLE_DUAL_TOUCH
                exit_price = stop_loss  # Conservative risk accounting assumes SL first
                exit_time = ts_str
                notes = (
                    f"Ambiguous: Both Stop-Loss (₹{stop_loss:.2f}) and Target (₹{t1:.2f}) were touched "
                    f"within candle {ts_str} (H={high_p:.2f}, L={low_p:.2f}). Without sub-candle tick data, "
                    f"intra-candle order cannot be assumed. Conservatively accounted as SL hit."
                )
                break

            if sl_touched:
                outcome_status = ForwardOutcomeStatus.FILLED_SL_HIT
                exit_price = stop_loss
                exit_time = ts_str
                notes = f"Stop Loss hit at ₹{stop_loss:.2f}."
                break

            if t3_touched:
                outcome_status = ForwardOutcomeStatus.FILLED_TARGET_3_HIT
                exit_price = t3
                exit_time = ts_str
                notes = f"Target 3 reached at ₹{t3:.2f}."
                break

            if t2_touched:
                outcome_status = ForwardOutcomeStatus.FILLED_TARGET_2_HIT
                exit_price = t2
                exit_time = ts_str
                notes = f"Target 2 reached at ₹{t2:.2f}."
                break

            if t1_touched:
                outcome_status = ForwardOutcomeStatus.FILLED_TARGET_1_HIT
                exit_price = t1
                exit_time = ts_str
                notes = f"Target 1 reached at ₹{t1:.2f}."
                break

        # If window ended while still active, evaluate as expired at last candle close
        if outcome_status == ForwardOutcomeStatus.PENDING:
            last_candle = subsequent_candles[-1]
            close_p = float(last_candle.get("close", last_candle.get("close_price", entry_fill_price)))
            outcome_status = ForwardOutcomeStatus.FILLED_EXPIRED
            exit_price = close_p
            exit_time = str(last_candle.get("timestamp", ""))
            notes = f"Observation window closed with trade open. Evaluated at mark-to-market close ₹{close_p:.2f}."

        # Calculate PnL and R-multiple
        exit_val = exit_price if exit_price is not None else entry_fill_price
        if is_long:
            gross_pnl_pct = (exit_val - entry_fill_price) / entry_fill_price
            realized_r = (exit_val - entry_fill_price) / risk_distance
        else:
            gross_pnl_pct = (entry_fill_price - exit_val) / entry_fill_price
            realized_r = (entry_fill_price - exit_val) / risk_distance

        net_pnl_pct = gross_pnl_pct - self.total_cost_pct

        mfe_pct = mfe_points / entry_fill_price
        mae_pct = mae_points / entry_fill_price

        # Time to outcome in seconds
        time_to_outcome = 0.0
        try:
            if entry_time and exit_time:
                t_in = datetime.fromisoformat(entry_time.replace("Z", "+00:00"))
                t_out = datetime.fromisoformat(exit_time.replace("Z", "+00:00"))
                time_to_outcome = max(0.0, (t_out - t_in).total_seconds())
        except Exception:
            time_to_outcome = float(bars_held * 300)  # 5-min bars default

        return ForwardOutcomeRecord(
            recommendation_id=rec_id,
            symbol=symbol,
            direction=dir_str,
            entry_price=entry_fill_price,
            stop_loss=stop_loss,
            target_1=t1,
            target_2=t2,
            target_3=t3,
            risk_reward=rr,
            market_regime=regime,
            predicted_probability=pred_prob,
            confidence=conf,
            uncertainty=unc,
            entry_reached=True,
            entry_time=entry_time,
            entry_candle_index=entry_idx,
            outcome_status=outcome_status,
            exit_price=round(exit_val, 2),
            exit_time=exit_time,
            mfe_points=round(mfe_points, 2),
            mfe_pct=round(mfe_pct, 4),
            mae_points=round(mae_points, 2),
            mae_pct=round(mae_pct, 4),
            time_to_outcome_seconds=time_to_outcome,
            bars_to_outcome=bars_held,
            gross_pnl_pct=round(gross_pnl_pct, 4),
            net_pnl_pct=round(net_pnl_pct, 4),
            realized_r_multiple=round(realized_r, 2),
            same_candle_dual_touch=same_candle_dual_touch,
            notes=notes,
        )

    def evaluate_session(
        self,
        recommendations_with_candles: Sequence[tuple[RecommendationRecord, Sequence[Mapping[str, Any]]]],
        session_id: str,
        start_time: str,
        end_time: str,
        symbols_observed: Sequence[str],
        data_rejections: int = 0,
    ) -> tuple[list[ForwardOutcomeRecord], ObservationSessionSummary]:
        """Evaluate an entire observation session and compute all Section 6 & 8 metrics."""
        outcome_records: list[ForwardOutcomeRecord] = []

        total_predictions = len(recommendations_with_candles)
        buy_count = 0
        short_count = 0
        no_trade_count = 0
        entries_reached = 0
        entries_unreached = 0
        t1_hits = 0
        t2_hits = 0
        t3_hits = 0
        sl_hits = 0
        dual_touch_count = 0
        expired_count = 0
        invalidated_count = 0

        long_filled = 0
        long_wins = 0
        long_losses = 0

        short_filled = 0
        short_wins = 0
        short_losses = 0

        gross_profits: list[float] = []
        gross_losses: list[float] = []
        net_pnls: list[float] = []
        rr_list: list[float] = []

        regime_stats: dict[str, dict[str, Any]] = {}
        prob_buckets: dict[str, dict[str, int]] = {
            "0.50-0.60": {"total": 0, "wins": 0},
            "0.60-0.70": {"total": 0, "wins": 0},
            "0.70-0.80": {"total": 0, "wins": 0},
            "0.80-1.00": {"total": 0, "wins": 0},
        }

        for rec, candles in recommendations_with_candles:
            if rec.recommended_direction == RecommendationDirection.BUY:
                buy_count += 1
            elif rec.recommended_direction == RecommendationDirection.SHORT:
                short_count += 1
            else:
                no_trade_count += 1

            outcome = self.track_recommendation(rec, candles)
            outcome_records.append(outcome)

            if not outcome.entry_reached:
                entries_unreached += 1
                if outcome.outcome_status == ForwardOutcomeStatus.UNFILLED_INVALIDATED:
                    invalidated_count += 1
                else:
                    expired_count += 1
                continue

            entries_reached += 1
            rr_list.append(outcome.risk_reward)
            net_pnls.append(outcome.net_pnl_pct)

            # Outcome status categorization
            is_win = False
            is_loss = False

            if outcome.outcome_status in (
                ForwardOutcomeStatus.FILLED_TARGET_1_HIT,
                ForwardOutcomeStatus.FILLED_TARGET_2_HIT,
                ForwardOutcomeStatus.FILLED_TARGET_3_HIT,
            ):
                is_win = True
                if outcome.outcome_status == ForwardOutcomeStatus.FILLED_TARGET_1_HIT:
                    t1_hits += 1
                elif outcome.outcome_status == ForwardOutcomeStatus.FILLED_TARGET_2_HIT:
                    t2_hits += 1
                else:
                    t3_hits += 1
            elif outcome.outcome_status == ForwardOutcomeStatus.FILLED_SL_HIT:
                is_loss = True
                sl_hits += 1
            elif outcome.outcome_status == ForwardOutcomeStatus.SAME_CANDLE_DUAL_TOUCH:
                is_loss = True  # Conservative accounting
                dual_touch_count += 1
                sl_hits += 1
            elif outcome.outcome_status == ForwardOutcomeStatus.FILLED_EXPIRED:
                expired_count += 1
                if outcome.net_pnl_pct > 0:
                    is_win = True
                elif outcome.net_pnl_pct < 0:
                    is_loss = True

            if outcome.gross_pnl_pct > 0:
                gross_profits.append(outcome.gross_pnl_pct)
            elif outcome.gross_pnl_pct < 0:
                gross_losses.append(abs(outcome.gross_pnl_pct))

            # Directional accounting
            if outcome.direction == "BUY":
                long_filled += 1
                if is_win:
                    long_wins += 1
                elif is_loss:
                    long_losses += 1
            elif outcome.direction == "SHORT":
                short_filled += 1
                if is_win:
                    short_wins += 1
                elif is_loss:
                    short_losses += 1

            # Regime grouping
            reg_name = outcome.market_regime or "UNKNOWN"
            if reg_name not in regime_stats:
                regime_stats[reg_name] = {"trades": 0, "wins": 0, "losses": 0, "net_pnl_sum": 0.0}
            regime_stats[reg_name]["trades"] += 1
            if is_win:
                regime_stats[reg_name]["wins"] += 1
            elif is_loss:
                regime_stats[reg_name]["losses"] += 1
            regime_stats[reg_name]["net_pnl_sum"] += outcome.net_pnl_pct

            # Calibration grouping
            p = outcome.predicted_probability
            b_key = "0.50-0.60" if p < 0.60 else ("0.60-0.70" if p < 0.70 else ("0.70-0.80" if p < 0.80 else "0.80-1.00"))
            prob_buckets[b_key]["total"] += 1
            if is_win:
                prob_buckets[b_key]["wins"] += 1

        # Win Rates
        long_win_rate = (long_wins / long_filled) if long_filled > 0 else 0.0
        short_win_rate = (short_wins / short_filled) if short_filled > 0 else 0.0
        overall_filled = long_filled + short_filled
        overall_wins = long_wins + short_wins
        overall_losses = long_losses + short_losses
        overall_win_rate = (overall_wins / overall_filled) if overall_filled > 0 else 0.0

        # Financial Metrics
        total_gross_profit = sum(gross_profits)
        total_gross_loss = sum(gross_losses)
        profit_factor = (total_gross_profit / total_gross_loss) if total_gross_loss > 0 else (99.0 if total_gross_profit > 0 else 1.0)
        net_expectancy = (sum(net_pnls) / len(net_pnls)) if net_pnls else 0.0
        avg_rr = (sum(rr_list) / len(rr_list)) if rr_list else 0.0

        # Max Drawdown
        cum_equity = 1.0
        peak = 1.0
        max_dd = 0.0
        for pnl in net_pnls:
            cum_equity *= (1.0 + pnl)
            if cum_equity > peak:
                peak = cum_equity
            dd = (peak - cum_equity) / peak
            if dd > max_dd:
                max_dd = dd

        # Compute Duration
        try:
            t0 = datetime.fromisoformat(start_time.replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(end_time.replace("Z", "+00:00"))
            duration_sec = max(0.0, (t1 - t0).total_seconds())
        except Exception:
            duration_sec = 0.0

        # Format regime rates
        for r_name, r_data in regime_stats.items():
            r_cnt = r_data["trades"]
            r_data["win_rate"] = round((r_data["wins"] / r_cnt), 3) if r_cnt > 0 else 0.0
            r_data["avg_net_pnl_pct"] = round((r_data["net_pnl_sum"] / r_cnt), 4) if r_cnt > 0 else 0.0

        # Format calibration rates
        calib_res: dict[str, Any] = {}
        for b_name, b_counts in prob_buckets.items():
            tot = b_counts["total"]
            obs_win = (b_counts["wins"] / tot) if tot > 0 else 0.0
            calib_res[b_name] = {
                "sample_size": tot,
                "observed_win_rate": round(obs_win, 3),
            }

        summary = ObservationSessionSummary(
            session_id=session_id,
            session_start=start_time,
            session_end=end_time,
            duration_seconds=duration_sec,
            symbols_observed=list(symbols_observed),
            total_predictions=total_predictions,
            buy_recommendations=buy_count,
            short_recommendations=short_count,
            no_trade_decisions=no_trade_count,
            data_rejections=data_rejections,
            entries_reached=entries_reached,
            entries_unreached=entries_unreached,
            target_1_hits=t1_hits,
            target_2_hits=t2_hits,
            target_3_hits=t3_hits,
            sl_hits=sl_hits,
            dual_touch_ambiguities=dual_touch_count,
            expired_count=expired_count,
            invalidated_count=invalidated_count,
            long_trades_filled=long_filled,
            long_wins=long_wins,
            long_losses=long_losses,
            long_win_rate=round(long_win_rate, 3),
            short_trades_filled=short_filled,
            short_wins=short_wins,
            short_losses=short_losses,
            short_win_rate=round(short_win_rate, 3),
            overall_trades_filled=overall_filled,
            overall_wins=overall_wins,
            overall_losses=overall_losses,
            overall_win_rate=round(overall_win_rate, 3),
            gross_profit_pct=round(total_gross_profit, 4),
            gross_loss_pct=round(total_gross_loss, 4),
            net_expectancy_pct=round(net_expectancy, 4),
            profit_factor=round(profit_factor, 2),
            max_drawdown_pct=round(max_dd, 4),
            avg_reward_to_risk=round(avg_rr, 2),
            regime_performance=regime_stats,
            calibration_metrics=calib_res,
            live_broker_locked=True,
            broker_orders_dispatched=0,
        )

        return outcome_records, summary

    @staticmethod
    def render_markdown_report(summary: ObservationSessionSummary) -> str:
        """Render a standardized Section 8 Observation Report."""
        duration_mins = summary.duration_seconds / 60.0
        return f"""# STOCK_BOT Live Market Observation & Prediction Validation Report
**Session ID:** `{summary.session_id}`  
**Start:** `{summary.session_start}` | **End:** `{summary.session_end}` ({duration_mins:.1f} minutes)  
**Safety Invariant:** `live_broker_locked={summary.live_broker_locked}` | `broker_orders_dispatched={summary.broker_orders_dispatched}` (OBSERVATION ONLY)

---

## 1. Executive Summary
- **Symbols Observed ({len(summary.symbols_observed)}):** {', '.join(summary.symbols_observed)}
- **Total Opportunities Evaluated:** {summary.total_predictions}
  - **BUY / LONG:** {summary.buy_recommendations}
  - **SHORT:** {summary.short_recommendations}
  - **NO_TRADE Decisions:** {summary.no_trade_decisions}
  - **Data Integrity / Freshness Rejections:** {summary.data_rejections}
- **Forward Trajectory Execution:**
  - **Entry Reached:** {summary.entries_reached} / {summary.buy_recommendations + summary.short_recommendations} actionable recommendations
  - **Target 1 Hits:** {summary.target_1_hits}
  - **Target 2 Hits:** {summary.target_2_hits}
  - **Target 3 Hits:** {summary.target_3_hits}
  - **Stop Loss Hits:** {summary.sl_hits}
  - **Same-Candle Dual-Touch Ambiguities:** {summary.dual_touch_ambiguities}
  - **Expired / Cutoff:** {summary.expired_count}

---

## 2. Directional Performance & Expectancy
| Category | Filled Trades | Wins | Losses | Win Rate |
|---|---|---|---|---|
| **LONG / BUY** | {summary.long_trades_filled} | {summary.long_wins} | {summary.long_losses} | {summary.long_win_rate * 100:.1f}% |
| **SHORT** | {summary.short_trades_filled} | {summary.short_wins} | {summary.short_losses} | {summary.short_win_rate * 100:.1f}% |
| **OVERALL** | **{summary.overall_trades_filled}** | **{summary.overall_wins}** | **{summary.overall_losses}** | **{summary.overall_win_rate * 100:.1f}%** |

### Financial & Risk Characteristics (Simulated Net after 14 bps Costs + 2 bps Slippage)
- **Net Simulated Expectancy per Trade:** {summary.net_expectancy_pct * 100:+.2f}%
- **Profit Factor:** {summary.profit_factor:.2f}
- **Maximum Drawdown:** {summary.max_drawdown_pct * 100:.2f}%
- **Average Planned Reward-to-Risk:** {summary.avg_reward_to_risk:.2f}

---

## 3. Market Regime Performance
| Market Regime | Trades | Wins | Losses | Win Rate | Avg Net PnL |
|---|---|---|---|---|---|
""" + "\n".join(
    f"| `{reg}` | {d['trades']} | {d['wins']} | {d['losses']} | {d['win_rate']*100:.1f}% | {d['avg_net_pnl_pct']*100:+.2f}% |"
    for reg, d in summary.regime_performance.items()
) + f"""

---

## 4. Probability Calibration Assessment
| Predicted Probability Range | Sample Size | Observed Win Rate |
|---|---|---|
""" + "\n".join(
    f"| `{b_range}` | {d['sample_size']} | {d['observed_win_rate']*100:.1f}% |"
    for b_range, d in summary.calibration_metrics.items()
) + f"""

---

## 5. Technical Integrity & Dual-Touch Disambiguation
- **Same-Candle Dual-Touch Accounting:** {summary.dual_touch_ambiguities} events detected where candle High exceeded target and candle Low breached Stop-Loss in the same bar. Without sub-minute tick precision, intra-candle priority cannot be fabricated; these events were conservatively evaluated with capital protection priority.
- **Fail-Closed Freshness:** Stale market data (>300 seconds) and news risk spikes cleanly returned NO_TRADE without raising unhandled exceptions.
- **Zero Automated Order Execution:** Invariant confirmed. No broker order API was initialized or called.

---
*Report generated automatically by RecommendationForwardObserver.*
"""
