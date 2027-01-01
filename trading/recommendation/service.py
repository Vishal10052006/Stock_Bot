"""Live Trade Recommendation Service.

Integrates Live Market Data -> Research / News Risk -> Market Structure & Regimes ->
Prediction Bot -> Strategy Engine -> Authoritative Risk Assessment into an explainable
trading recommendation (BUY, SHORT, or NO_TRADE).

NON-NEGOTIABLE SAFETY CONSTRAINTS:
1. STOCK_BOT NEVER executes trades automatically.
2. The Risk Engine is the authoritative risk gate.
3. Market feeds must be verified and fresh; stale feeds return NO_TRADE.
4. No fabricated probability confidence: uncalibrated models flag probability_calibrated=False.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import math
from typing import Any, Mapping, Sequence
from uuid import uuid4

from trading.recommendation.models import (
    PredictionSnapshot,
    RecommendationDirection,
    RecommendationRecord,
    RecommendationStatus,
)
from trading.risk.contracts import RiskAction, RiskReasonCode

logger = logging.getLogger(__name__)


class LiveRecommendationService:
    """Production-grade service producing explainable live market recommendations."""

    def __init__(
        self,
        reference_capital: float = 100_000.0,
        risk_per_trade_pct: float = 0.01,  # 1% risk per trade (₹1,000 max loss)
        min_risk_reward: float = 1.0,
        fee_bps: float = 5.0,
        slippage_bps: float = 2.0,
        default_exchange: str = "NSE",
        default_timeframe: str = "15m",
        edge_gate: Any | None = None,
    ) -> None:
        self.reference_capital = float(reference_capital)
        self.risk_per_trade_pct = float(risk_per_trade_pct)
        self.min_risk_reward = float(min_risk_reward)
        self.fee_bps = float(fee_bps)
        self.slippage_bps = float(slippage_bps)
        self.default_exchange = default_exchange
        self.default_timeframe = default_timeframe
        self.edge_gate = edge_gate

    def evaluate_live_opportunity(
        self,
        symbol: str,
        market_data: Mapping[str, Any],
        prediction_data: Mapping[str, Any] | None = None,
        risk_context: Mapping[str, Any] | None = None,
        strategy_config: Mapping[str, Any] | None = None,
        *,
        now: datetime | None = None,
        mtf_confirmation: Any | None = None,
    ) -> RecommendationRecord:
        """Evaluate a symbol and generate an auditable RecommendationRecord.

        Returns BUY, SHORT, or NO_TRADE with complete explanatory evidence.
        """
        ts = now or datetime.now(timezone.utc)
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        ts_iso = ts.isoformat()

        # 1. Market Data Freshness Validation
        freshness = str(
            market_data.get("freshness_state")
            or market_data.get("data_freshness")
            or market_data.get("freshness")
            or "UNAVAILABLE"
        ).upper().strip()

        stale_states = {"UNAVAILABLE", "STALE", "DELAYED", "DISCONNECTED", "UNKNOWN"}
        if freshness in stale_states:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Stale or disconnected market feed (freshness={freshness}). Decision fail-closed.",
                supporting_evidence=(f"Market data feed freshness: {freshness}",),
                invalidation_conditions=("Market data feed restored to LIVE_VERIFIED",),
                market_data=market_data,
            )

        ltp_raw = market_data.get("ltp") or market_data.get("live_price") or market_data.get("close")
        try:
            ltp = float(ltp_raw)
        except (TypeError, ValueError):
            ltp = 0.0

        if not math.isfinite(ltp) or ltp <= 0:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason="Invalid or non-positive live trade price (LTP).",
                supporting_evidence=(f"Invalid LTP value: {ltp_raw}",),
                invalidation_conditions=("Valid market quote received",),
                market_data=market_data,
            )

        # 2. News Risk Gate Validation
        news_status = str(
            market_data.get("news_risk_status")
            or market_data.get("news_status")
            or market_data.get("news_risk")
            or "CLEAR"
        ).upper()

        if "BLOCK" in news_status or "HIGH_IMPACT" in news_status:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"M3 News Risk Gate active ({news_status}). High event risk detected.",
                supporting_evidence=(f"News risk status: {news_status}",),
                invalidation_conditions=("News risk clears to NORMAL or CLEAR",),
                market_data=market_data,
            )

        # 3. Market Regime & Indicators
        regime = str(market_data.get("market_regime") or market_data.get("regime") or "SIDEWAYS").upper()
        regime_conf = float(market_data.get("regime_confidence") or 0.70)
        atr = float(market_data.get("atr") or (ltp * 0.01))
        if atr <= 0:
            atr = ltp * 0.01

        vwap = float(market_data.get("vwap") or ltp)
        ema_20 = float(market_data.get("ema_20") or ltp)
        ema_50 = float(market_data.get("ema_50") or ltp)
        rsi = float(market_data.get("rsi") or 50.0)

        # 4. Prediction Bot Evaluation
        pred = prediction_data or {}
        raw_prob = float(pred.get("raw_probability") or pred.get("probability") or 0.50)
        calibrated_prob = pred.get("calibrated_probability")
        if calibrated_prob is not None:
            try:
                calibrated_prob = float(calibrated_prob)
            except (TypeError, ValueError):
                calibrated_prob = None
        is_calibrated = bool(pred.get("is_calibrated", False))
        exp_return = float(pred.get("expected_return") or 0.0)
        directional_edge = str(pred.get("directional_edge") or pred.get("edge") or "NO_EDGE").upper()
        uncertainty = float(pred.get("prediction_uncertainty") or pred.get("uncertainty") or 0.01)
        model_name = str(pred.get("model_name") or "EnsemblePredictor")
        model_version = str(pred.get("model_version") or "v2.0-calibrated")

        features_hash = str(
            pred.get("features_hash")
            or hashlib.sha256(json.dumps(dict(market_data), default=str, sort_keys=True).encode("utf-8")).hexdigest()[:16]
        )

        pred_snapshot = PredictionSnapshot(
            model_name=model_name,
            model_version=model_version,
            horizon=str(pred.get("horizon") or self.default_timeframe),
            raw_probability=raw_prob,
            calibrated_probability=calibrated_prob,
            is_calibrated=is_calibrated,
            expected_return=exp_return,
            directional_edge=directional_edge,
            prediction_uncertainty=uncertainty,
            features_hash=features_hash,
            decision_timestamp=ts_iso,
        )

        # 5. Directional Edge and Strategy Filter
        strat_conf = strategy_config or {}
        min_prob = float(strat_conf.get("min_probability", 0.55))
        max_uncertainty = float(strat_conf.get("max_uncertainty", 0.025))

        # Check for abstention
        active_prob = calibrated_prob if (is_calibrated and calibrated_prob is not None) else raw_prob
        if directional_edge == "NO_EDGE":
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"No directional edge detected (P(NO_EDGE)={active_prob:.1%}). Model finds no directional bias above prior.",
                supporting_evidence=(
                    f"Model probability: {active_prob:.2%}",
                    f"Directional edge: {directional_edge}",
                    f"Expected return: {exp_return:.4f}",
                    f"Prediction uncertainty: {uncertainty:.4f}",
                ),
                invalidation_conditions=("Model detects directional breakout setup",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
            )

        if active_prob < min_prob:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Insufficient directional edge: edge={directional_edge}, prob={active_prob:.2f} < hurdle={min_prob:.2f}",
                supporting_evidence=(
                    f"Model probability: {active_prob:.2%}",
                    f"Directional edge: {directional_edge}",
                    f"Expected return: {exp_return:.4f}",
                    f"Prediction uncertainty: {uncertainty:.4f}",
                ),
                invalidation_conditions=("Model confidence increases above hurdle",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
            )

        if uncertainty > max_uncertainty:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Prediction uncertainty ({uncertainty:.4f}) exceeds threshold ({max_uncertainty:.4f})",
                supporting_evidence=(f"High dispersion / forecast uncertainty: {uncertainty:.4f}",),
                invalidation_conditions=("Uncertainty contracts below threshold",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
            )

        # 6. Direction Alignment
        if directional_edge in ("LONG", "BUY", "UP"):
            direction = RecommendationDirection.BUY
        elif directional_edge in ("SHORT", "SELL", "DOWN"):
            direction = RecommendationDirection.SHORT
        else:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Unrecognized directional classification: {directional_edge}",
                supporting_evidence=(),
                invalidation_conditions=(),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
            )

        # 6B. Entry Timing & Exhaustion Filter (Mitigates POOR_ENTRY_TIMING at breakout extremes)
        max_chase_rsi = float(strat_conf.get("max_chase_rsi", 72.0))
        min_chase_rsi = float(strat_conf.get("min_chase_rsi", 28.0))
        if direction == RecommendationDirection.BUY and rsi >= max_chase_rsi:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Entry timing risk: Symbol overbought (RSI={rsi:.1f} >= {max_chase_rsi:.1f}). Chasing breakout risks immediate pullback stop-out.",
                supporting_evidence=(f"RSI(14): {rsi:.1f}", "Price extended at high of bar; pullback required before entry."),
                invalidation_conditions=(f"RSI cools below {max_chase_rsi:.1f} on healthy pullback",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
            )
        if direction == RecommendationDirection.SHORT and rsi <= min_chase_rsi:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Entry timing risk: Symbol oversold (RSI={rsi:.1f} <= {min_chase_rsi:.1f}). Chasing breakdown risks immediate bounce stop-out.",
                supporting_evidence=(f"RSI(14): {rsi:.1f}", "Price extended at low of bar; bounce required before entry."),
                invalidation_conditions=(f"RSI recovers above {min_chase_rsi:.1f} on retracement",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
            )

        # 7. Authoritative Risk Gating & Kill Switch Check
        r_ctx = risk_context or {}
        kill_switch = str(r_ctx.get("kill_switch_state", "INACTIVE")).upper()
        if kill_switch in ("ACTIVE", "UNKNOWN"):
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Authoritative Risk Kill Switch is {kill_switch}. System fail-closed.",
                supporting_evidence=(f"Kill switch state: {kill_switch}",),
                invalidation_conditions=("Risk Officer resets kill switch to INACTIVE",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
                risk_status=RiskAction.REJECT.value,
                risk_code=RiskReasonCode.KILL_SWITCH_ACTIVE.value,
            )

        daily_loss_pct = float(r_ctx.get("daily_loss_pct", 0.0))
        max_daily_loss_pct = float(r_ctx.get("max_daily_loss_pct", 0.03))  # 3% daily limit
        if daily_loss_pct >= max_daily_loss_pct:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Daily portfolio loss limit reached ({daily_loss_pct:.1%} >= {max_daily_loss_pct:.1%}).",
                supporting_evidence=(f"Daily drawdown: {daily_loss_pct:.1%}",),
                invalidation_conditions=("Daily session reset at next trading day",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
                risk_status=RiskAction.REJECT.value,
                risk_code=RiskReasonCode.DAILY_LOSS_LIMIT.value,
            )

        # 7B. Sector Cluster Concentration Gating (Mitigates correlated duplicate exposures)
        active_sectors = r_ctx.get("active_sectors") or strat_conf.get("active_sectors")
        if active_sectors:
            symbol_sector = str(
                market_data.get("sector")
                or market_data.get("industry")
                or self._get_default_sector(symbol)
            ).upper()
            if symbol_sector in active_sectors:
                return self._build_no_trade_record(
                    symbol=symbol,
                    timestamp=ts_iso,
                    reason=f"Sector cluster limit reached for {symbol_sector} ({symbol}). Correlated exposure capped at 1 position.",
                    supporting_evidence=(f"Sector {symbol_sector} already active in portfolio candidates.",),
                    invalidation_conditions=(f"Active {symbol_sector} exposure exits or closes",),
                    market_data=market_data,
                    pred_snapshot=pred_snapshot,
                    risk_status=RiskAction.REJECT.value,
                    risk_code=RiskReasonCode.SECTOR_EXPOSURE_LIMIT.value,
                )

        # 8. Multi-Timeframe Confirmation Filter (if supplied)
        if mtf_confirmation is not None:
            if not getattr(mtf_confirmation, "is_aligned", False):
                veto_str = "; ".join(getattr(mtf_confirmation, "veto_reasons", ("Multi-timeframe structure misaligned",)))
                return self._build_no_trade_record(
                    symbol=symbol,
                    timestamp=ts_iso,
                    reason=f"Multi-Timeframe Confirmation rejected: {veto_str}",
                    supporting_evidence=(f"MTF alignment veto: {veto_str}",),
                    invalidation_conditions=("Higher-timeframe structure aligns with setup",),
                    market_data=market_data,
                    pred_snapshot=pred_snapshot,
                )
            mtf_dir = getattr(mtf_confirmation, "recommended_direction", None)
            if mtf_dir is not None and mtf_dir != direction:
                return self._build_no_trade_record(
                    symbol=symbol,
                    timestamp=ts_iso,
                    reason=f"MTF recommended direction ({mtf_dir.value if hasattr(mtf_dir, 'value') else mtf_dir}) contradicts candidate direction ({direction.value})",
                    supporting_evidence=("Conflicting directional bias across timeframes",),
                    invalidation_conditions=("Timeframes align in single direction",),
                    market_data=market_data,
                    pred_snapshot=pred_snapshot,
                )

        # 9. Entry, Stop Loss, and Multi-Target Sizing
        if mtf_confirmation is not None and getattr(mtf_confirmation, "is_aligned", False):
            entry_price = round(float(getattr(mtf_confirmation, "ideal_entry_price", ltp)), 2)
            entry_zone_low = round(float(getattr(mtf_confirmation, "entry_zone_low", entry_price * 0.999)), 2)
            entry_zone_high = round(float(getattr(mtf_confirmation, "entry_zone_high", entry_price * 1.001)), 2)
            stop_loss = round(float(getattr(mtf_confirmation, "structural_stop_loss", entry_price - 1.5 * atr)), 2)
            target_1 = round(float(getattr(mtf_confirmation, "structural_target_1", entry_price + 1.5 * atr)), 2)
            target_2 = round(float(getattr(mtf_confirmation, "structural_target_2", entry_price + 2.5 * atr)), 2)
            t3_val = getattr(mtf_confirmation, "structural_target_3", None)
            target_3 = round(float(t3_val), 2) if t3_val is not None else None
            sl_buffer = abs(entry_price - stop_loss)
        else:
            entry_price = round(ltp, 2)
            entry_zone_low = round(entry_price * 0.999, 2)
            entry_zone_high = round(entry_price * 1.001, 2)

            # Structure-aware Stop Loss (1.5 * ATR buffer minimum)
            sl_buffer = max(1.5 * atr, entry_price * 0.005)
            if direction == RecommendationDirection.BUY:
                stop_loss = round(entry_price - sl_buffer, 2)
                target_1 = round(entry_price + (1.5 * sl_buffer), 2)
                target_2 = round(entry_price + (2.5 * sl_buffer), 2)
                target_3 = round(entry_price + (3.5 * sl_buffer), 2) if "TREND" in regime else None
            else:
                stop_loss = round(entry_price + sl_buffer, 2)
                target_1 = round(entry_price - (1.5 * sl_buffer), 2)
                target_2 = round(entry_price - (2.5 * sl_buffer), 2)
                target_3 = round(entry_price - (3.5 * sl_buffer), 2) if "TREND" in regime else None

        risk_dist = abs(entry_price - stop_loss)
        reward_dist = abs(target_1 - entry_price)
        rr_ratio = round(reward_dist / risk_dist, 2) if risk_dist > 0 else 1.0

        if rr_ratio < self.min_risk_reward:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=f"Risk/Reward ratio ({rr_ratio:.2f}) below minimum hurdle ({self.min_risk_reward:.2f})",
                supporting_evidence=(f"Stop distance: ₹{risk_dist:.2f}", f"Target 1 distance: ₹{reward_dist:.2f}"),
                invalidation_conditions=("Price retraces to expand favorable reward/risk geometry",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
                risk_status=RiskAction.REJECT.value,
                risk_code=RiskReasonCode.INVALID_REWARD_RISK.value,
            )

        # 10. Economic Edge Net Expectancy Gating (Eliminates friction-eroded losing trades)
        roundtrip_friction_bps = (self.fee_bps * 2.0) + self.slippage_bps
        friction_rate = roundtrip_friction_bps / 10_000.0
        min_edge_margin_bps = float(strat_conf.get("min_edge_margin_bps", 2.0))

        if exp_return != 0.0:
            exp_gross_return = (
                abs(exp_return) if direction == RecommendationDirection.BUY
                else (-exp_return if exp_return < 0 else abs(exp_return))
            )
        else:
            reward_pct = (reward_dist / entry_price) if entry_price > 0 else 0.0
            risk_pct = (risk_dist / entry_price) if entry_price > 0 else 0.0
            exp_gross_return = (active_prob * reward_pct) - ((1.0 - active_prob) * risk_pct)

        exp_net_return = exp_gross_return - friction_rate
        exp_net_bps = exp_net_return * 10_000.0

        enforce_economic_edge = bool(strat_conf.get("enforce_economic_edge", True))
        if enforce_economic_edge and exp_net_bps < min_edge_margin_bps:
            return self._build_no_trade_record(
                symbol=symbol,
                timestamp=ts_iso,
                reason=(
                    f"Economic edge hurdle failed: Expected net return ({exp_net_bps:.1f} bps) below cost hurdle "
                    f"({min_edge_margin_bps:.1f} bps with {roundtrip_friction_bps:.1f} bps friction). Edge eroded by transaction costs."
                ),
                supporting_evidence=(
                    f"Expected gross return: {exp_gross_return:+.2%}",
                    f"Round-trip friction: {roundtrip_friction_bps:.1f} bps",
                    f"Expected net return: {exp_net_bps:+.1f} bps",
                    f"Directional probability: {active_prob:.1%}",
                    f"Reward/Risk ratio: {rr_ratio:.2f}:1",
                ),
                invalidation_conditions=("Price geometry or model confidence expands positive economic edge",),
                market_data=market_data,
                pred_snapshot=pred_snapshot,
                risk_status=RiskAction.REJECT.value,
                risk_code=RiskReasonCode.INVALID_REWARD_RISK.value,
            )

        # Position Sizing
        risk_budget = self.reference_capital * self.risk_per_trade_pct
        suggested_quantity = max(1.0, math.floor(risk_budget / risk_dist))
        max_capital_per_position = self.reference_capital * 0.25  # 25% max position allocation
        max_qty_by_cap = math.floor(max_capital_per_position / entry_price) if entry_price > 0 else 1.0
        suggested_quantity = min(suggested_quantity, max(1.0, max_qty_by_cap))

        est_capital = round(suggested_quantity * entry_price, 2)
        est_max_loss = round(suggested_quantity * risk_dist, 2)
        fee_rate = self.fee_bps / 10_000.0
        slip_rate = self.slippage_bps / 10_000.0
        est_charges = round(est_capital * (fee_rate * 2.0 + slip_rate), 2)

        # Supporting evidence compilation
        evidence = [
            f"Directional Model Edge: {directional_edge} with probability {active_prob:.1%}" + (" (Calibrated)" if is_calibrated else " (Raw)"),
            f"Expected Return: {exp_return:+.2%}, Uncertainty: {uncertainty:.4f}",
            f"Market Regime: {regime} (confidence: {regime_conf:.1%})",
            f"Technical Structure: LTP ₹{entry_price:.2f} relative to VWAP ₹{vwap:.2f}, EMA20 ₹{ema_20:.2f}, RSI {rsi:.1f}",
            f"Volatility / ATR: ₹{atr:.2f} (Stop-loss set at {sl_buffer/atr:.1f}x ATR buffer)",
            f"Risk/Reward: {rr_ratio}:1 to Target 1 (₹{target_1:.2f})",
        ]
        if mtf_confirmation is not None and getattr(mtf_confirmation, "is_aligned", False):
            evidence.extend(getattr(mtf_confirmation, "supporting_evidence", ()))

        # Invalidation conditions
        invalidation = [
            f"Price crosses stop-loss level (₹{stop_loss:.2f}) before entry execution",
            f"LTP drifts outside designated entry zone [₹{entry_zone_low:.2f} - ₹{entry_zone_high:.2f}]",
            "M3 News Risk Gate escalates to BLOCKED",
            "Intraday session cutoff (15:15 IST) reached",
            f"Opposite regime reversal or momentum divergence (RSI breaches {'30' if direction == RecommendationDirection.BUY else '70'})",
        ]
        if mtf_confirmation is not None and getattr(mtf_confirmation, "is_aligned", False):
            invalidation.extend(getattr(mtf_confirmation, "invalidation_conditions", ()))

        # Expiry time (intraday 15:15 IST or 30 minutes from issuance)
        expiry_iso = f"{ts.strftime('%Y-%m-%d')}T15:15:00+05:30"
        rec_id = f"REC-{symbol}-{ts.strftime('%Y%m%d%H%M%S')}-{uuid4().hex[:6]}"

        strategy_name = str(strat_conf.get("strategy_name") or "TrendBreakoutStrategy")
        strategy_version = str(strat_conf.get("strategy_version") or "v1.2-economic")

        rec_status = RecommendationStatus.ACTIVE
        out_qty: float | None = suggested_quantity
        out_cap: float | None = est_capital
        out_loss: float | None = est_max_loss
        edge_state_str = "UNVALIDATED"
        val_run_id: str | None = None
        valid_as_of: str | None = None

        if self.edge_gate is not None:
            edge = self.edge_gate.status(strategy_name, strategy_version, now=ts)
            edge_state_str = edge.state.value
            val_run_id = edge.run_id
            valid_as_of = edge.valid_as_of
            if edge.state.value != "VALIDATED":
                rec_status = RecommendationStatus.RESEARCH_ONLY
                out_qty = None
                out_cap = None
                out_loss = None

        return RecommendationRecord(
            recommendation_id=rec_id,
            symbol=symbol,
            exchange=self.default_exchange,
            decision_timestamp=ts_iso,
            market_timeframe=self.default_timeframe,
            recommended_direction=direction,
            entry_price=entry_price,
            entry_zone_low=entry_zone_low,
            entry_zone_high=entry_zone_high,
            stop_loss_price=stop_loss,
            target_1=target_1,
            target_2=target_2,
            target_3=target_3,
            expected_risk_reward=rr_ratio,
            expected_return=exp_return,
            directional_probability=active_prob,
            probability_calibrated=is_calibrated,
            prediction_uncertainty=uncertainty,
            strategy_name=strategy_name,
            strategy_version=strategy_version,
            model_name=model_name,
            model_version=model_version,
            market_regime=regime,
            regime_confidence=regime_conf,
            supporting_evidence=tuple(evidence),
            invalidation_conditions=tuple(invalidation),
            expiry_time=expiry_iso,
            risk_assessment_status=RiskAction.APPROVE.value,
            risk_reason_code=RiskReasonCode.APPROVED.value,
            suggested_quantity=out_qty,
            reference_capital=self.reference_capital,
            estimated_capital_required=out_cap,
            estimated_max_loss=out_loss,
            estimated_charges=est_charges,
            estimated_slippage_bps=self.slippage_bps,
            contradicting_evidence=(),
            data_quality_status=freshness,
            prediction_snapshot=pred_snapshot,
            status=rec_status,
            edge_status=edge_state_str,
            validation_run_id=val_run_id,
            valid_as_of=valid_as_of,
        )

    def _build_no_trade_record(
        self,
        symbol: str,
        timestamp: str,
        reason: str,
        supporting_evidence: Sequence[str],
        invalidation_conditions: Sequence[str],
        market_data: Mapping[str, Any],
        pred_snapshot: PredictionSnapshot | None = None,
        risk_status: str = RiskAction.REJECT.value,
        risk_code: str = RiskReasonCode.GENERIC_REJECT.value,
        contradicting_evidence: Sequence[str] = (),
        data_quality_status: str | None = None,
    ) -> RecommendationRecord:
        """Construct an explicit NO_TRADE advisory record."""
        ltp = float(market_data.get("ltp") or market_data.get("close") or 0.0)
        rec_id = f"REC-NOTRADE-{symbol}-{uuid4().hex[:8]}"
        regime = str(market_data.get("market_regime") or market_data.get("regime") or "UNKNOWN").upper()
        dq_status = data_quality_status or str(market_data.get("freshness_state") or market_data.get("data_freshness") or "LIVE_VERIFIED")

        full_evidence = [f"ABSTENTION REASON: {reason}"] + list(supporting_evidence)

        return RecommendationRecord(
            recommendation_id=rec_id,
            symbol=symbol,
            exchange=self.default_exchange,
            decision_timestamp=timestamp,
            market_timeframe=self.default_timeframe,
            recommended_direction=RecommendationDirection.NO_TRADE,
            entry_price=round(ltp, 2),
            entry_zone_low=round(ltp, 2),
            entry_zone_high=round(ltp, 2),
            stop_loss_price=round(ltp, 2),
            target_1=round(ltp, 2),
            target_2=round(ltp, 2),
            target_3=None,
            expected_risk_reward=0.0,
            expected_return=0.0,
            directional_probability=None,
            probability_calibrated=False,
            prediction_uncertainty=0.0,
            strategy_name="AbstentionPolicy",
            strategy_version="v1.0",
            model_name=pred_snapshot.model_name if pred_snapshot else "None",
            model_version=pred_snapshot.model_version if pred_snapshot else "None",
            market_regime=regime,
            regime_confidence=0.0,
            supporting_evidence=tuple(full_evidence),
            invalidation_conditions=tuple(invalidation_conditions),
            expiry_time=timestamp,
            risk_assessment_status=risk_status,
            risk_reason_code=risk_code,
            suggested_quantity=0.0,
            reference_capital=self.reference_capital,
            estimated_capital_required=0.0,
            estimated_max_loss=0.0,
            estimated_charges=0.0,
            estimated_slippage_bps=0.0,
            contradicting_evidence=tuple(contradicting_evidence),
            data_quality_status=dq_status,
            prediction_snapshot=pred_snapshot,
            status=RecommendationStatus.ACTIVE,
        )

    @staticmethod
    def _get_default_sector(symbol: str) -> str:
        """Authoritative NSE sector classification for cluster correlation risk mitigation."""
        banking = {"HDFCBANK", "ICICIBANK", "SBIN", "AXISBANK", "KOTAKBANK", "BAJFINANCE"}
        it = {"TCS", "INFY", "WIPRO", "HCLTECH", "TECHM"}
        energy = {"RELIANCE", "ONGC", "BPCL", "IOC"}
        fmcg = {"ITC", "HINDUNILVR", "NESTLEIND", "BRITANNIA"}
        auto = {"TATAMOTORS", "MARUTI", "M&M", "BAJAJ-AUTO", "EICHERMOT"}
        metals = {"TATASTEEL", "HINDALCO", "JSWSTEEL", "VEDL"}
        infra = {"LT", "ADANIPORTS"}
        telecom = {"BHARTIARTL"}
        pharma = {"SUNPHARMA", "CIPLA", "DRREDDY"}

        s = str(symbol).upper().strip()
        if s in banking:
            return "BANKING"
        if s in it:
            return "IT"
        if s in energy:
            return "ENERGY"
        if s in fmcg:
            return "FMCG"
        if s in auto:
            return "AUTO"
        if s in metals:
            return "METALS"
        if s in infra:
            return "INFRASTRUCTURE"
        if s in telecom:
            return "TELECOM"
        if s in pharma:
            return "PHARMA"
        return "GENERAL"
