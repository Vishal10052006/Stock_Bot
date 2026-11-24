"""Entry Location & Candle-by-Candle Confirmation Validator.

Enforces:
1. Location-Aware Gating:
   - NEVER buy directly below resistance without validated breakout & retest.
   - NEVER short directly above or inside support without validated breakdown & retest.
   - Invalidation level must be structurally anchored (support for LONG, resistance for SHORT).
   - Available room to next obstacle must yield Risk/Reward >= 1.5.
2. Multi-Stage Confirmation Mechanics:
   - Stage 1: Breakout / Breakdown (Completed candle close beyond zone boundary, directional body, volume expansion).
   - Stage 2: Retest (Orderly pullback to broken level, holding as new support/resistance, volume contraction).
   - Stage 3: Rejection & Entry Clearance (Rejection candle, confirmation close, risk validation).
   - Never chase extended candles (returns MISSED_ENTRY or WAITING_FOR_RETEST).
"""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import math
from typing import Any, Mapping, Sequence

from trading.market_structure.contracts import (
    BreakoutStatus,
    CandleConfirmationState,
    MarketStructureDecisionStatus,
    MarketStructureEvaluation,
    MarketStructureZoneType,
    SupportResistanceZone,
    ZoneOrigin,
)
from trading.market_structure.volume_confirmation import (
    VolumeConfirmationAnalysis,
    VolumeConfirmationEvaluator,
)

logger = logging.getLogger(__name__)


class MarketStructureEntryValidator:
    """Validates trade setup location and multi-stage candle confirmation."""

    def __init__(
        self,
        min_risk_reward: float = 1.0,
        min_distance_to_obstacle_atr: float = 1.0,
        volume_evaluator: VolumeConfirmationEvaluator | None = None,
    ) -> None:
        self.min_risk_reward = float(min_risk_reward)
        self.min_distance_to_obstacle_atr = float(min_distance_to_obstacle_atr)
        self.volume_evaluator = volume_evaluator or VolumeConfirmationEvaluator()

    def evaluate_entry(
        self,
        symbol: str,
        current_price: float,
        directional_bias: str,  # "LONG" or "SHORT" or "NEUTRAL"
        active_zones: Sequence[SupportResistanceZone],
        candles_5m: Sequence[Mapping[str, Any]] | None = None,
        candles_15m: Sequence[Mapping[str, Any]] | None = None,
        candles_1h: Sequence[Mapping[str, Any]] | None = None,
        vwap: float | None = None,
        rvol: float | None = None,
        is_candle_closed: bool = True,
    ) -> MarketStructureEvaluation:
        """Conduct rigorous market structure and entry location validation."""
        sym_clean = symbol.strip().upper()
        dir_clean = directional_bias.strip().upper()
        now_iso = datetime.now(timezone.utc).isoformat()

        candles_5m_list = list(candles_5m or [])
        candles_15m_list = list(candles_15m or [])
        candles_1h_list = list(candles_1h or [])

        # Estimate ATR
        last_c = candles_5m_list[-1] if candles_5m_list else {}
        atr = float(last_c.get("atr_14") or (current_price * 0.01))
        eff_vwap = float(vwap or last_c.get("vwap") or current_price)
        norm_dir = "LONG" if dir_clean in ("LONG", "BUY") else ("SHORT" if dir_clean in ("SHORT", "SELL") else "NEUTRAL")

        # 1. Identify Nearest Support and Resistance strictly independently
        # Normalize and partition zones by their physical boundary location relative to current price
        supports_below: list[SupportResistanceZone] = []
        resistances_above: list[SupportResistanceZone] = []
        testing_zones: list[SupportResistanceZone] = []

        for z in active_zones:
            # Skip invalid structural levels (malformed bounds, non-positive or non-finite values)
            if (
                z.lower_boundary > z.upper_boundary
                or z.lower_boundary <= 0.0
                or not math.isfinite(z.lower_boundary)
                or not math.isfinite(z.upper_boundary)
            ):
                continue

            if z.contains_price(current_price):
                testing_zones.append(z)
            elif z.upper_boundary < current_price:
                # Strictly below price -> acts as SUPPORT
                # Role reversal: If originally resistance, convert effective display type to Support
                if "RESISTANCE" in z.zone_type.value or "SUPPLY" in z.zone_type.value or "HIGH" in z.zone_type.value:
                    flipped_type = MarketStructureZoneType.MAJOR_SUPPORT if "MAJOR" in z.zone_type.value else MarketStructureZoneType.MINOR_SUPPORT
                    z_eff = SupportResistanceZone(
                        zone_id=z.zone_id,
                        symbol=z.symbol,
                        zone_type=flipped_type,
                        origin=z.origin,
                        timeframe=z.timeframe,
                        lower_boundary=z.lower_boundary,
                        upper_boundary=z.upper_boundary,
                        reference_price=z.reference_price,
                        creation_timestamp=z.creation_timestamp,
                        touch_count=z.touch_count,
                        strength_score=z.strength_score,
                        strength_calculation_details=dict(z.strength_calculation_details, role_reversal="Broken Resistance acting as Support"),
                        freshness_score=z.freshness_score,
                        breakout_status=BreakoutStatus.BROKEN_OUT,
                        supporting_market_data_references=z.supporting_market_data_references + (f"Broken Resistance now acting as Support at ₹{z.reference_price:.2f}",),
                    )
                    supports_below.append(z_eff)
                else:
                    supports_below.append(z)
            elif z.lower_boundary > current_price:
                # Strictly above price -> acts as RESISTANCE
                # Role reversal: If originally support, convert effective display type to Resistance
                if "SUPPORT" in z.zone_type.value or "DEMAND" in z.zone_type.value or "LOW" in z.zone_type.value:
                    flipped_type = MarketStructureZoneType.MAJOR_RESISTANCE if "MAJOR" in z.zone_type.value else MarketStructureZoneType.MINOR_RESISTANCE
                    z_eff = SupportResistanceZone(
                        zone_id=z.zone_id,
                        symbol=z.symbol,
                        zone_type=flipped_type,
                        origin=z.origin,
                        timeframe=z.timeframe,
                        lower_boundary=z.lower_boundary,
                        upper_boundary=z.upper_boundary,
                        reference_price=z.reference_price,
                        creation_timestamp=z.creation_timestamp,
                        touch_count=z.touch_count,
                        strength_score=z.strength_score,
                        strength_calculation_details=dict(z.strength_calculation_details, role_reversal="Broken Support acting as Resistance"),
                        freshness_score=z.freshness_score,
                        breakout_status=BreakoutStatus.BROKEN_DOWN,
                        supporting_market_data_references=z.supporting_market_data_references + (f"Broken Support now acting as Resistance at ₹{z.reference_price:.2f}",),
                    )
                    resistances_above.append(z_eff)
                else:
                    resistances_above.append(z)

        # Sort candidate pools by distance to current price
        supports_below.sort(key=lambda s: s.distance_to_price(current_price))
        resistances_above.sort(key=lambda r: r.distance_to_price(current_price))

        nearest_support: SupportResistanceZone | None = None
        nearest_resistance: SupportResistanceZone | None = None

        # Disambiguate when price is inside a zone
        if testing_zones:
            # Pick primary testing zone with highest strength
            testing_zones.sort(key=lambda z: (z.strength_score, -abs(z.reference_price - current_price)), reverse=True)
            primary_test_zone = testing_zones[0]

            if norm_dir == "LONG":
                # For LONG: This zone is the ceiling/obstacle being tested. It acts as RESISTANCE.
                if "RESISTANCE" in primary_test_zone.zone_type.value or "SUPPLY" in primary_test_zone.zone_type.value:
                    nearest_resistance = primary_test_zone
                else:
                    res_type = MarketStructureZoneType.MAJOR_RESISTANCE if "MAJOR" in primary_test_zone.zone_type.value else MarketStructureZoneType.MINOR_RESISTANCE
                    nearest_resistance = SupportResistanceZone(
                        zone_id=primary_test_zone.zone_id,
                        symbol=primary_test_zone.symbol,
                        zone_type=res_type,
                        origin=primary_test_zone.origin,
                        timeframe=primary_test_zone.timeframe,
                        lower_boundary=primary_test_zone.lower_boundary,
                        upper_boundary=primary_test_zone.upper_boundary,
                        reference_price=primary_test_zone.reference_price,
                        creation_timestamp=primary_test_zone.creation_timestamp,
                        touch_count=primary_test_zone.touch_count,
                        strength_score=primary_test_zone.strength_score,
                        strength_calculation_details=primary_test_zone.strength_calculation_details,
                        freshness_score=primary_test_zone.freshness_score,
                        breakout_status=primary_test_zone.breakout_status,
                        supporting_market_data_references=primary_test_zone.supporting_market_data_references,
                    )
                # Nearest support MUST be strictly below the tested zone's lower boundary
                valid_supports = [s for s in supports_below if s.upper_boundary <= primary_test_zone.lower_boundary]
                nearest_support = valid_supports[0] if valid_supports else None

            elif norm_dir == "SHORT":
                # For SHORT: This zone is the floor/obstacle being tested. It acts as SUPPORT.
                if "SUPPORT" in primary_test_zone.zone_type.value or "DEMAND" in primary_test_zone.zone_type.value:
                    nearest_support = primary_test_zone
                else:
                    sup_type = MarketStructureZoneType.MAJOR_SUPPORT if "MAJOR" in primary_test_zone.zone_type.value else MarketStructureZoneType.MINOR_SUPPORT
                    nearest_support = SupportResistanceZone(
                        zone_id=primary_test_zone.zone_id,
                        symbol=primary_test_zone.symbol,
                        zone_type=sup_type,
                        origin=primary_test_zone.origin,
                        timeframe=primary_test_zone.timeframe,
                        lower_boundary=primary_test_zone.lower_boundary,
                        upper_boundary=primary_test_zone.upper_boundary,
                        reference_price=primary_test_zone.reference_price,
                        creation_timestamp=primary_test_zone.creation_timestamp,
                        touch_count=primary_test_zone.touch_count,
                        strength_score=primary_test_zone.strength_score,
                        strength_calculation_details=primary_test_zone.strength_calculation_details,
                        freshness_score=primary_test_zone.freshness_score,
                        breakout_status=primary_test_zone.breakout_status,
                        supporting_market_data_references=primary_test_zone.supporting_market_data_references,
                    )
                # Nearest resistance MUST be strictly above the tested zone's upper boundary
                valid_res = [r for r in resistances_above if r.lower_boundary >= primary_test_zone.upper_boundary]
                nearest_resistance = valid_res[0] if valid_res else None

            else:
                # NEUTRAL: Disambiguate by original zone character
                if "SUPPORT" in primary_test_zone.zone_type.value or "DEMAND" in primary_test_zone.zone_type.value or "LOW" in primary_test_zone.zone_type.value:
                    nearest_support = primary_test_zone
                    valid_res = [r for r in resistances_above if r.lower_boundary >= primary_test_zone.upper_boundary]
                    nearest_resistance = valid_res[0] if valid_res else None
                else:
                    nearest_resistance = primary_test_zone
                    valid_supports = [s for s in supports_below if s.upper_boundary <= primary_test_zone.lower_boundary]
                    nearest_support = valid_supports[0] if valid_supports else None
        else:
            nearest_support = supports_below[0] if supports_below else None
            nearest_resistance = resistances_above[0] if resistances_above else None

        dist_sup_pts = round(current_price - nearest_support.upper_boundary, 2) if (nearest_support and current_price >= nearest_support.upper_boundary) else (0.0 if nearest_support and nearest_support.contains_price(current_price) else None)
        dist_res_pts = round(nearest_resistance.lower_boundary - current_price, 2) if (nearest_resistance and current_price <= nearest_resistance.lower_boundary) else (0.0 if nearest_resistance and nearest_resistance.contains_price(current_price) else None)

        dist_sup_pct = round(dist_sup_pts / current_price * 100.0, 2) if (dist_sup_pts is not None and current_price > 0) else None
        dist_res_pct = round(dist_res_pts / current_price * 100.0, 2) if (dist_res_pts is not None and current_price > 0) else None

        # 2. Check Higher Timeframe Alignment
        htf_align = self._evaluate_htf_alignment(current_price, candles_1h_list, candles_15m_list, candles_5m_list, eff_vwap)

        # 3. If directional bias is NEUTRAL / STAND_ASIDE
        if dir_clean not in ("LONG", "SHORT", "BUY", "SELL"):
            return MarketStructureEvaluation(
                symbol=sym_clean,
                current_price=current_price,
                directional_bias="NEUTRAL",
                decision_status=MarketStructureDecisionStatus.DIRECTIONAL_BIAS_ONLY,
                entry_eligible=False,
                nearest_support=nearest_support,
                nearest_resistance=nearest_resistance,
                distance_to_support_pts=dist_sup_pts,
                distance_to_resistance_pts=dist_res_pts,
                distance_to_support_pct=dist_sup_pct,
                distance_to_resistance_pct=dist_res_pct,
                risk_to_reward_ratio=None,
                volume_confirmation_passed=False,
                volume_status="STANDBY",
                relative_volume=rvol,
                first_candle_status="STANDBY",
                retest_candle_status="STANDBY",
                higher_timeframe_alignment=htf_align,
                blocking_reasons=("No directional bias identified; standing aside.",),
                explanation="Consolidation phase. No directional trade setup authorized.",
                recommended_entry_zone="CONDITIONAL REFERENCE — NOT APPROVED",
                structural_stop_loss=None,
                structural_target=None,
                active_zones=tuple(active_zones),
                user_drawn_zones=tuple(z for z in active_zones if z.origin.value == "USER_DRAWN_ANNOTATION"),
                evaluation_timestamp=now_iso,
            )

        norm_dir = "LONG" if dir_clean in ("LONG", "BUY") else "SHORT"

        # 4. Multi-Stage Candle Confirmation & Volume Analysis
        candle_stage, vol_analysis = self._evaluate_candle_stages(
            norm_dir, current_price, candles_5m_list, nearest_support, nearest_resistance, eff_vwap, rvol, is_candle_closed,
            active_zones=active_zones, atr=atr,
        )

        blocking_reasons: list[str] = []

        # Incomplete candle gate
        if not is_candle_closed:
            blocking_reasons.append("Current 5m candle is incomplete / unclosed. Decisions require completed bar evidence.")

        # Volume gate
        if not vol_analysis.is_confirmed:
            blocking_reasons.append(f"Volume confirmation pending: {vol_analysis.details_text}")

        # 5. Location-Aware Structure Rules
        is_blocked_by_structure = False
        decision_status: MarketStructureDecisionStatus = MarketStructureDecisionStatus.DIRECTIONAL_BIAS_ONLY
        explanation_narrative = ""

        # Higher Timeframe Structural Conflict Check
        htf_1h = htf_align.get("1h", "UNKNOWN")
        if norm_dir == "LONG" and htf_1h == "BEARISH":
            is_blocked_by_structure = True
            decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_MARKET_STRUCTURE
            blocking_reasons.append("Higher timeframe 1h trend is BEARISH, conflicting with LONG directional bias.")
            explanation_narrative = (
                "LONG entry blocked by market structure: 1-hour trend is distinctly bearish. "
                "5m tactical signal cannot silently override conflicting higher timeframe trend."
            )
        elif norm_dir == "SHORT" and htf_1h == "BULLISH":
            is_blocked_by_structure = True
            decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_MARKET_STRUCTURE
            blocking_reasons.append("Higher timeframe 1h trend is BULLISH, conflicting with SHORT directional bias.")
            explanation_narrative = (
                "SHORT entry blocked by market structure: 1-hour trend is distinctly bullish. "
                "5m tactical signal cannot silently override conflicting higher timeframe trend."
            )

        # Pre-calculate Structural SL, Targets, and Risk Distance for Obstacle Clearance Check
        struct_sl, struct_target, rr = self._calculate_structural_geometry(
            norm_dir, current_price, nearest_support, nearest_resistance, atr
        )
        risk_dist = abs(current_price - struct_sl) if struct_sl else (1.5 * atr)
        if risk_dist <= 0.0:
            risk_dist = 1.5 * atr

        obstacle_clearance_r: float | None = None

        # --- SHORT RULES ---
        if norm_dir == "SHORT" and not is_blocked_by_structure:
            if nearest_support and dist_sup_pts is not None:
                obstacle_clearance_r = round(dist_sup_pts / risk_dist, 2) if risk_dist > 0 else 0.0

            # Rule A: Is price directly inside or above a significant support zone without confirmed breakdown?
            in_support = nearest_support is not None and (
                nearest_support.contains_price(current_price) or (dist_sup_pts is not None and dist_sup_pts <= 0.3 * atr)
            )

            # Did a breakdown and retest occur?
            breakdown_confirmed = nearest_support is not None and nearest_support.breakout_status in (
                BreakoutStatus.BROKEN_DOWN, BreakoutStatus.RETEST_ACCEPTED
            )

            if in_support and not breakdown_confirmed:
                is_blocked_by_structure = True
                decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT
                blocking_reasons.append(
                    f"SHORT entry blocked: Price (₹{current_price:.2f}) is testing or directly inside support zone "
                    f"[{nearest_support.lower_boundary:.2f} – {nearest_support.upper_boundary:.2f}] ({nearest_support.origin.value}). "
                    f"Shorting directly into support without breakdown confirmation is strictly forbidden."
                )
                explanation_narrative = (
                    f"SHORT directional bias detected, but price is currently testing a significant support zone "
                    f"[₹{nearest_support.lower_boundary:.2f} – ₹{nearest_support.upper_boundary:.2f}]. "
                    f"Immediate short entry is blocked. Wait for a confirmed 5-minute breakdown, followed by a valid "
                    f"retest and bearish rejection with the required volume confirmation."
                )
            elif obstacle_clearance_r is not None and obstacle_clearance_r < 1.5:
                # Less than 1.5R clearance to support obstacle
                is_blocked_by_structure = True
                decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_OBSTACLE
                blocking_reasons.append(
                    f"SHORT entry blocked: Available downside to support ({dist_sup_pts:.2f} pts, {obstacle_clearance_r:.2f}R) is less than "
                    f"required 1.50R obstacle clearance."
                )
                explanation_narrative = (
                    f"SHORT entry blocked by obstacle: Distance to next support at ₹{nearest_support.upper_boundary:.2f} "
                    f"is only {dist_sup_pts:.2f} pts ({obstacle_clearance_r:.2f}R). Minimum required obstacle clearance is 1.50R."
                )
            elif candle_stage.stage == "STAGE_1_BREAKOUT":
                decision_status = MarketStructureDecisionStatus.WAITING_FOR_RETEST
                explanation_narrative = (
                    f"Support breakdown initiated, but retest is pending. Avoid chasing extended move. "
                    f"Awaiting 5m retest and bearish rejection at broken level."
                )
            elif candle_stage.stage == "INCOMPLETE":
                if not vol_analysis.is_confirmed:
                    decision_status = MarketStructureDecisionStatus.WAITING_FOR_VOLUME_CONFIRMATION
                else:
                    decision_status = MarketStructureDecisionStatus.WAITING_FOR_BREAKDOWN
                explanation_narrative = (
                    f"SHORT bias identified, but breakdown confirmation conditions remain pending. "
                    f"Requires completed 5m close below support/VWAP and volume expansion."
                )

        # --- LONG RULES ---
        elif norm_dir == "LONG" and not is_blocked_by_structure:
            if nearest_resistance and dist_res_pts is not None:
                obstacle_clearance_r = round(dist_res_pts / risk_dist, 2) if risk_dist > 0 else 0.0

            in_resistance = nearest_resistance is not None and (
                nearest_resistance.contains_price(current_price) or (dist_res_pts is not None and dist_res_pts <= 0.3 * atr)
            )
            breakout_confirmed = nearest_resistance is not None and nearest_resistance.breakout_status in (
                BreakoutStatus.BROKEN_OUT, BreakoutStatus.RETEST_ACCEPTED
            )

            if in_resistance and not breakout_confirmed:
                is_blocked_by_structure = True
                decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE
                blocking_reasons.append(
                    f"LONG entry blocked: Price (₹{current_price:.2f}) is testing or directly below resistance zone "
                    f"[{nearest_resistance.lower_boundary:.2f} – {nearest_resistance.upper_boundary:.2f}] ({nearest_resistance.origin.value}). "
                    f"Buying directly into resistance without breakout confirmation is strictly forbidden."
                )
                explanation_narrative = (
                    f"LONG directional bias detected, but price is currently testing a significant resistance zone "
                    f"[₹{nearest_resistance.lower_boundary:.2f} – ₹{nearest_resistance.upper_boundary:.2f}]. "
                    f"Immediate long entry is blocked. Wait for a confirmed 5-minute breakout, followed by a valid "
                    f"retest and bullish rejection with the required volume confirmation."
                )
            elif obstacle_clearance_r is not None and obstacle_clearance_r < 1.5:
                is_blocked_by_structure = True
                decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_OBSTACLE
                blocking_reasons.append(
                    f"LONG entry blocked: Available upside to resistance ({dist_res_pts:.2f} pts, {obstacle_clearance_r:.2f}R) is less than "
                    f"required 1.50R obstacle clearance."
                )
                explanation_narrative = (
                    f"LONG entry blocked by obstacle: Distance to next resistance at ₹{nearest_resistance.lower_boundary:.2f} "
                    f"is only {dist_res_pts:.2f} pts ({obstacle_clearance_r:.2f}R). Minimum required obstacle clearance is 1.50R."
                )
            elif candle_stage.stage == "STAGE_1_BREAKOUT":
                decision_status = MarketStructureDecisionStatus.WAITING_FOR_RETEST
                explanation_narrative = (
                    f"Resistance breakout initiated, but retest is pending. Avoid chasing extended move. "
                    f"Awaiting 5m retest and bullish rejection at broken level."
                )
            elif candle_stage.stage == "INCOMPLETE":
                if not vol_analysis.is_confirmed:
                    decision_status = MarketStructureDecisionStatus.WAITING_FOR_VOLUME_CONFIRMATION
                else:
                    decision_status = MarketStructureDecisionStatus.WAITING_FOR_BREAKOUT
                explanation_narrative = (
                    f"LONG bias identified, but breakout confirmation conditions remain pending. "
                    f"Requires completed 5m close above resistance/VWAP and volume expansion."
                )

        if rr is not None and rr < self.min_risk_reward:
            blocking_reasons.append(f"Risk/Reward {rr:.2f} is below minimum threshold ({self.min_risk_reward:.2f}R).")
            if not is_blocked_by_structure:
                decision_status = MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_MARKET_STRUCTURE
                is_blocked_by_structure = True

        # 7. Final Entry Eligibility
        is_entry_eligible = (
            not is_blocked_by_structure
            and is_candle_closed
            and vol_analysis.is_confirmed
            and candle_stage.stage == "STAGE_3_ENTRY_CONFIRMED"
            and (rr is not None and rr >= self.min_risk_reward)
        )

        if is_entry_eligible:
            decision_status = MarketStructureDecisionStatus.ENTRY_ELIGIBLE
            entry_zone_str = f"₹{current_price - 1.5:.2f} – ₹{current_price + 1.5:.2f}"
            explanation_narrative = (
                f"{norm_dir} entry confirmed by market structure: Validated breakout and retest completed, "
                f"volume expansion verified ({vol_analysis.rvol or 1.0:.2f}x), structural SL at ₹{struct_sl:.2f}, "
                f"target ₹{struct_target:.2f} offering {rr:.2f}R efficiency."
            )
        else:
            entry_zone_str = "CONDITIONAL REFERENCE — NOT APPROVED"

        return MarketStructureEvaluation(
            symbol=sym_clean,
            current_price=current_price,
            directional_bias=norm_dir,
            decision_status=decision_status,
            entry_eligible=is_entry_eligible,
            nearest_support=nearest_support,
            nearest_resistance=nearest_resistance,
            distance_to_support_pts=dist_sup_pts,
            distance_to_resistance_pts=dist_res_pts,
            distance_to_support_pct=dist_sup_pct,
            distance_to_resistance_pct=dist_res_pct,
            risk_to_reward_ratio=rr,
            volume_confirmation_passed=vol_analysis.is_confirmed,
            volume_status=vol_analysis.status,
            relative_volume=vol_analysis.rvol,
            first_candle_status=candle_stage.stage,
            retest_candle_status="CONFIRMED" if candle_stage.is_retest_valid else "PENDING",
            higher_timeframe_alignment=htf_align,
            blocking_reasons=tuple(blocking_reasons),
            explanation=explanation_narrative,
            recommended_entry_zone=entry_zone_str,
            structural_stop_loss=struct_sl,
            structural_target=struct_target,
            active_zones=tuple(active_zones),
            user_drawn_zones=tuple(z for z in active_zones if z.origin.value == "USER_DRAWN_ANNOTATION"),
            evaluation_timestamp=now_iso,
            obstacle_clearance_r=obstacle_clearance_r,
        )

    def _evaluate_htf_alignment(
        self,
        current_price: float,
        candles_1h: list[Mapping[str, Any]],
        candles_15m: list[Mapping[str, Any]],
        candles_5m: list[Mapping[str, Any]],
        vwap: float,
    ) -> dict[str, str]:
        """Synthesize directional structure across timeframes."""
        align: dict[str, str] = {}

        # 1-Hour Trend
        if candles_1h:
            last = candles_1h[-1]
            ema20 = float(last.get("ema_20") or last.get("close", current_price))
            align["1h"] = "BULLISH" if current_price > ema20 else "BEARISH"
        else:
            align["1h"] = "UNKNOWN"

        # 15-Minute Structure
        if candles_15m:
            last = candles_15m[-1]
            c = float(last.get("close", current_price))
            align["15m"] = "BULLISH" if c >= vwap else "BEARISH"
        else:
            align["15m"] = "UNKNOWN"

        # 5-Minute Entry
        if candles_5m:
            last = candles_5m[-1]
            c = float(last.get("close", current_price))
            align["5m"] = "ABOVE_VWAP" if c >= vwap else "BELOW_VWAP"
        else:
            align["5m"] = "UNKNOWN"

        return align

    def _evaluate_candle_stages(
        self,
        direction: str,
        current_price: float,
        candles_5m: list[Mapping[str, Any]],
        nearest_support: SupportResistanceZone | None,
        nearest_resistance: SupportResistanceZone | None,
        vwap: float,
        rvol: float | None,
        is_candle_closed: bool,
        active_zones: Sequence[SupportResistanceZone] | None = None,
        atr: float = 1.0,
    ) -> tuple[CandleConfirmationState, VolumeConfirmationAnalysis]:
        """Evaluate multi-candle confirmation: breakout bar, retest bar, rejection bar."""
        now_iso = datetime.now(timezone.utc).isoformat()
        if not candles_5m:
            vol_eval = self.volume_evaluator.evaluate(direction, None, rvol)
            c_state = CandleConfirmationState(
                stage="INCOMPLETE",
                candle_timestamp=now_iso,
                candle_close=current_price,
                vwap=vwap,
                is_candle_closed=is_candle_closed,
                is_direction_aligned=False,
                is_vwap_conforming=False,
                volume_ratio=0.0,
                volume_expanding=False,
                rejection_wick_ratio=0.0,
                is_retest_valid=False,
                details_text="No 5m candle bars available for confirmation.",
            )
            return c_state, vol_eval

        last_c = candles_5m[-1]
        c_open = float(last_c.get("open", current_price))
        c_high = float(last_c.get("high", current_price))
        c_low = float(last_c.get("low", current_price))
        c_close = float(last_c.get("close", current_price))
        c_time = str(last_c.get("timestamp", now_iso))

        body = abs(c_close - c_open)
        rng = max(0.01, c_high - c_low)

        # 1. VWAP conformance
        # For LONG: Close >= VWAP
        # For SHORT: Close <= VWAP
        if direction == "LONG":
            vwap_conforming = c_close >= vwap
            dir_aligned = c_close > c_open
            rejection_wick = (c_close - c_low) / rng  # Lower wick rejection
        else:
            vwap_conforming = c_close <= vwap
            dir_aligned = c_close < c_open
            rejection_wick = (c_high - c_close) / rng  # Upper wick rejection

        # 2. Check Breakout / Breakdown / Retest
        is_breakout_candle = False
        is_retest_candle = False
        is_entry_confirmed = False

        if direction == "LONG":
            target_resistances = [z for z in (active_zones or []) if ("RESISTANCE" in z.zone_type.value or "SUPPLY" in z.zone_type.value or z.breakout_status in (BreakoutStatus.BROKEN_OUT, BreakoutStatus.RETEST_ACCEPTED))]
            if nearest_resistance and nearest_resistance not in target_resistances:
                target_resistances.append(nearest_resistance)

            for res in target_resistances:
                res_broken = (
                    c_close > res.upper_boundary
                    or res.breakout_status in (BreakoutStatus.BROKEN_OUT, BreakoutStatus.RETEST_ACCEPTED)
                )
                if res_broken:
                    is_breakout_candle = True
                    if len(candles_5m) >= 2:
                        prev_c = candles_5m[-2]
                        prev_low = float(prev_c.get("low", 0.0))
                        prev_close = float(prev_c.get("close", 0.0))
                        prev_was_retest = (
                            prev_low <= res.upper_boundary + 0.5 * atr
                            and prev_close >= res.lower_boundary
                        )
                        curr_is_retest = (
                            c_low <= res.upper_boundary + 0.5 * atr
                            and c_close >= res.upper_boundary
                        )
                        if prev_was_retest and dir_aligned and c_close > prev_close:
                            is_entry_confirmed = True
                            break
                        elif curr_is_retest and rejection_wick >= 0.35 and dir_aligned:
                            is_retest_candle = True
                            is_entry_confirmed = True
                            break
                        elif curr_is_retest:
                            is_retest_candle = True

        elif direction == "SHORT":
            target_supports = [z for z in (active_zones or []) if ("SUPPORT" in z.zone_type.value or "DEMAND" in z.zone_type.value or z.breakout_status in (BreakoutStatus.BROKEN_DOWN, BreakoutStatus.RETEST_ACCEPTED))]
            if nearest_support and nearest_support not in target_supports:
                target_supports.append(nearest_support)

            for sup in target_supports:
                sup_broken = (
                    c_close < sup.lower_boundary
                    or sup.breakout_status in (BreakoutStatus.BROKEN_DOWN, BreakoutStatus.RETEST_ACCEPTED)
                )
                if sup_broken:
                    is_breakout_candle = True
                    if len(candles_5m) >= 2:
                        prev_c = candles_5m[-2]
                        prev_high = float(prev_c.get("high", 0.0))
                        prev_close = float(prev_c.get("close", 0.0))
                        prev_was_retest = (
                            prev_high >= sup.lower_boundary - 0.5 * atr
                            and prev_close <= sup.upper_boundary
                        )
                        curr_is_retest = (
                            c_high >= sup.lower_boundary - 0.5 * atr
                            and c_close <= sup.lower_boundary
                        )
                        if prev_was_retest and dir_aligned and c_close < prev_close:
                            is_entry_confirmed = True
                            break
                        elif curr_is_retest and rejection_wick >= 0.35 and dir_aligned:
                            is_retest_candle = True
                            is_entry_confirmed = True
                            break
                        elif curr_is_retest:
                            is_retest_candle = True

        # 3. Volume analysis for current stage
        vol_is_retest = is_retest_candle and not is_entry_confirmed
        vol_analysis = self.volume_evaluator.evaluate(
            direction, candles_5m, rvol, is_retest_stage=vol_is_retest
        )

        # 4. Resolve Stage
        if is_entry_confirmed and vol_analysis.is_confirmed and vwap_conforming and is_candle_closed:
            stage = "STAGE_3_ENTRY_CONFIRMED"
        elif is_retest_candle:
            stage = "STAGE_2_RETEST"
        elif is_breakout_candle:
            stage = "STAGE_1_BREAKOUT"
        else:
            stage = "INCOMPLETE"

        details = (
            f"Stage: {stage}. Candle close: ₹{c_close:.2f} (VWAP: ₹{vwap:.2f}), "
            f"VWAP-Conforming: {vwap_conforming}, Rejection Wick: {rejection_wick:.1%}, Closed: {is_candle_closed}."
        )

        c_state = CandleConfirmationState(
            stage=stage,
            candle_timestamp=c_time,
            candle_close=c_close,
            vwap=vwap,
            is_candle_closed=is_candle_closed,
            is_direction_aligned=dir_aligned,
            is_vwap_conforming=vwap_conforming,
            volume_ratio=vol_analysis.volume_ratio_vs_sma20 or 1.0,
            volume_expanding=vol_analysis.status == "EXPANDING",
            rejection_wick_ratio=round(rejection_wick, 2),
            is_retest_valid=is_retest_candle,
            details_text=details,
        )

        return c_state, vol_analysis

    def _calculate_structural_geometry(
        self,
        direction: str,
        current_price: float,
        support: SupportResistanceZone | None,
        resistance: SupportResistanceZone | None,
        atr: float,
    ) -> tuple[float | None, float | None, float | None]:
        """Calculate structural invalidation Stop Loss and target."""
        if direction == "LONG":
            # SL placed below nearest structural support
            sl = round(support.lower_boundary - (0.2 * atr), 2) if support else round(current_price - (1.5 * atr), 2)
            risk_dist = abs(current_price - sl)
            # Target placed at next resistance or 2R
            target = round(resistance.lower_boundary - (0.1 * atr), 2) if resistance and resistance.lower_boundary > current_price else round(current_price + (2.0 * risk_dist), 2)
            reward_dist = abs(target - current_price)
            rr = round(reward_dist / risk_dist, 2) if risk_dist > 0 else 1.5
            return sl, target, rr
        elif direction == "SHORT":
            # SL placed above nearest structural resistance
            sl = round(resistance.upper_boundary + (0.2 * atr), 2) if resistance else round(current_price + (1.5 * atr), 2)
            risk_dist = abs(sl - current_price)
            # Target placed at next support or 2R
            target = round(support.upper_boundary + (0.1 * atr), 2) if support and support.upper_boundary < current_price else round(current_price - (2.0 * risk_dist), 2)
            reward_dist = abs(current_price - target)
            rr = round(reward_dist / risk_dist, 2) if risk_dist > 0 else 1.5
            return sl, target, rr

        return None, None, None
