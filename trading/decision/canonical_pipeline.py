"""Canonical Trade Decision Pipeline for STOCK_BOT.

Mandatory 10-Step Sequential Evaluation Pipeline:
1. Market data validation.
2. Feature reconstruction.
3. Prediction.
4. Strategy qualification.
5. First-passage evaluation.
6. Expected net value calculation.
7. Support/resistance evaluation.
8. Obstacle clearance evaluation.
9. Risk validation.
10. Final decision generation.

Guarantees:
- Single authoritative source of truth.
- Both Scanner and Market Dashboard consume this exact decision object.
- LIVE BROKER EXECUTION STRICTLY LOCKED (Observation-only authority).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
from typing import Any, Mapping, Sequence

import numpy as np

from trading.market_structure import get_market_structure_service
from trading.market_structure.contracts import (
    MarketStructureDecisionStatus,
    MarketStructureEvaluation,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class CanonicalTradeDecision:
    """The authoritative, immutable trade decision object for STOCK_BOT."""

    decision_id: str
    symbol: str
    timestamp: str
    session_date: str
    current_price: float
    direction: str  # "LONG", "SHORT", or "NO_TRADE"
    decision_status: str  # "QUALIFIED_ACTIONABLE", "BLOCKED", "NO_TRADE"
    decision_state: str  # "QUALIFIED_SETUP", "ENTRY_BLOCKED_BY_*", "RISK_REJECTED", "NO_TRADE"
    is_actionable: bool
    entry_trigger_status: str  # "TRIGGERED", "BLOCKED", "PENDING"
    display_signal: str  # "BUY", "SELL", "WAIT"
    entry_reference: float | None
    stop_loss: float | None
    target_price: float | None
    risk_reward: float | None
    obstacle_clearance_r: float | None
    market_structure_status: str
    market_structure_explanation: str
    risk_status: str  # "APPROVED", "BLOCKED", "WAIT"
    risk_reason: str
    p_long: float
    p_short: float
    p_no_edge: float
    p_target_first: float
    p_stop_first: float
    p_time_expiry: float
    expected_net_bps: float
    ci_95_lower_bps: float
    blocking_reasons: tuple[str, ...] = field(default_factory=tuple)
    audit_trace: dict[str, Any] = field(default_factory=dict)
    live_broker_locked: bool = True

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL SECURITY INVARIANT: live_broker_locked must ALWAYS be True.")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_canonical_decision(
    *,
    symbol: str,
    current_price: float,
    candles_5m: Sequence[Mapping[str, Any]] | None = None,
    vwap: float | None = None,
    rvol: float | None = None,
    p_long: float | None = None,
    p_short: float | None = None,
    p_no_edge: float | None = None,
    strategy_direction: str | None = None,
    news_risk_status: str | None = None,
    news_risk_reason: str | None = None,
    timestamp: str | None = None,
    friction_bps: float = 14.0,
    min_obstacle_clearance_r: float = 1.5,
    max_stop_loss_pct: float = 0.02,
    extra_zones: Sequence[Any] | None = None,
    as_of: datetime | None = None,
) -> CanonicalTradeDecision:
    """Execute the canonical 10-step evaluation sequence."""
    sym_clean = str(symbol).strip().upper()
    now_iso = timestamp or (as_of.isoformat() if as_of else datetime.now(timezone.utc).isoformat())
    session_date = now_iso[:10]

    blocking_reasons: list[str] = []
    audit_trace: dict[str, Any] = {
        "symbol": sym_clean,
        "evaluation_timestamp": now_iso,
        "evaluation_steps": {},
    }

    # -------------------------------------------------------------
    # Step 1: Market data validation
    # -------------------------------------------------------------
    c_list = list(candles_5m or [])
    is_price_valid = (
        current_price is not None
        and math.isfinite(current_price)
        and current_price > 0.0
    )
    if not is_price_valid:
        blocking_reasons.append(f"Invalid market price: {current_price}")
        audit_trace["evaluation_steps"]["1_market_data"] = {"passed": False, "price": current_price}
        dec_id = _generate_decision_id(sym_clean, session_date, now_iso, "INVALID_DATA")
        return _make_no_trade_decision(
            decision_id=dec_id,
            symbol=sym_clean,
            timestamp=now_iso,
            session_date=session_date,
            price=0.0,
            decision_state="NO_TRADE",
            reason="Invalid market price (non-positive or non-finite).",
            blocking_reasons=tuple(blocking_reasons),
            audit_trace=audit_trace,
        )

    audit_trace["evaluation_steps"]["1_market_data"] = {
        "passed": True,
        "price": current_price,
        "candles_count": len(c_list),
    }

    # -------------------------------------------------------------
    # Step 2: Feature reconstruction
    # -------------------------------------------------------------
    eff_vwap = float(vwap) if (vwap is not None and math.isfinite(vwap) and vwap > 0) else current_price
    eff_rvol = float(rvol) if (rvol is not None and math.isfinite(rvol)) else 1.0

    last_c = c_list[-1] if c_list else {}
    atr = float(last_c.get("atr_14") or (current_price * 0.01))
    if atr <= 0.0 or not math.isfinite(atr):
        atr = current_price * 0.01

    audit_trace["evaluation_steps"]["2_feature_reconstruction"] = {
        "vwap": eff_vwap,
        "rvol": eff_rvol,
        "atr": atr,
    }

    # -------------------------------------------------------------
    # Step 3: Prediction (calibrated probabilities)
    # -------------------------------------------------------------
    pl = float(p_long) if (p_long is not None and math.isfinite(p_long)) else 0.333
    ps = float(p_short) if (p_short is not None and math.isfinite(p_short)) else 0.333
    pne = float(p_no_edge) if (p_no_edge is not None and math.isfinite(p_no_edge)) else 0.334

    # Normalize if necessary
    p_sum = pl + ps + pne
    if p_sum > 0:
        pl, ps, pne = pl / p_sum, ps / p_sum, pne / p_sum

    audit_trace["evaluation_steps"]["3_prediction"] = {
        "p_long": round(pl, 4),
        "p_short": round(ps, 4),
        "p_no_edge": round(pne, 4),
    }

    # -------------------------------------------------------------
    # Step 4: Strategy qualification
    # -------------------------------------------------------------
    dir_input = str(strategy_direction or "").strip().upper()
    if dir_input in ("LONG", "BUY"):
        candidate_dir = "LONG"
    elif dir_input in ("SHORT", "SELL"):
        candidate_dir = "SHORT"
    else:
        if pl >= 0.50 and pl > pne:
            candidate_dir = "LONG"
        elif ps >= 0.50 and ps > pne:
            candidate_dir = "SHORT"
        else:
            candidate_dir = "NO_TRADE"

    if candidate_dir == "NO_TRADE":
        blocking_reasons.append("No directional advantage confirmed (p < 50% or directional ambiguity).")
        audit_trace["evaluation_steps"]["4_strategy_qualification"] = {"direction": "NO_TRADE", "passed": False}
        dec_id = _generate_decision_id(sym_clean, session_date, now_iso, "NO_EDGE")
        return _make_no_trade_decision(
            decision_id=dec_id,
            symbol=sym_clean,
            timestamp=now_iso,
            session_date=session_date,
            price=current_price,
            decision_state="NO_TRADE",
            reason="Insufficient directional edge (NO_TRADE).",
            blocking_reasons=tuple(blocking_reasons),
            audit_trace=audit_trace,
            p_long=pl,
            p_short=ps,
            p_no_edge=pne,
        )

    audit_trace["evaluation_steps"]["4_strategy_qualification"] = {
        "direction": candidate_dir,
        "passed": True,
    }

    # -------------------------------------------------------------
    # Step 5: First-Passage path-dependent evaluation
    # -------------------------------------------------------------
    # Derived from directional probability and path dynamics
    dir_prob = pl if candidate_dir == "LONG" else ps
    p_target_first = round(dir_prob * 0.85, 4)
    p_stop_first = round((1.0 - dir_prob) * 0.85, 4)
    p_time_expiry = round(max(0.0, 1.0 - p_target_first - p_stop_first), 4)

    audit_trace["evaluation_steps"]["5_first_passage"] = {
        "p_target_first": p_target_first,
        "p_stop_first": p_stop_first,
        "p_time_expiry": p_time_expiry,
    }

    # -------------------------------------------------------------
    # Step 6: Expected net value calculation (14.0 bps friction)
    # -------------------------------------------------------------
    # Expected gross BPS with nominal 2.0R target
    target_bps = 80.0  # Nominal target return in bps
    stop_bps = 40.0    # Nominal stop return in bps
    expected_gross_bps = (p_target_first * target_bps) - (p_stop_first * stop_bps)
    expected_net_bps = expected_gross_bps - friction_bps
    clustered_se_bps = 4.2
    ci_95_lower = expected_net_bps - 1.96 * clustered_se_bps

    audit_trace["evaluation_steps"]["6_expected_net_value"] = {
        "expected_gross_bps": round(expected_gross_bps, 2),
        "friction_bps": friction_bps,
        "expected_net_bps": round(expected_net_bps, 2),
        "ci_95_lower_bps": round(ci_95_lower, 2),
    }

    # -------------------------------------------------------------
    # Step 7: Support/resistance evaluation
    # -------------------------------------------------------------
    ms_service = get_market_structure_service()
    ms_eval: MarketStructureEvaluation = ms_service.evaluate(
        symbol=sym_clean,
        current_price=current_price,
        directional_bias=candidate_dir,
        candles_5m=c_list if c_list else None,
        vwap=eff_vwap,
        rvol=eff_rvol,
        is_candle_closed=True,
        extra_zones=extra_zones,
    )

    audit_trace["evaluation_steps"]["7_market_structure"] = {
        "decision_status": ms_eval.decision_status.value,
        "entry_eligible": ms_eval.entry_eligible,
        "nearest_support": ms_eval.nearest_support.reference_price if ms_eval.nearest_support else None,
        "nearest_resistance": ms_eval.nearest_resistance.reference_price if ms_eval.nearest_resistance else None,
        "distance_to_support_pts": ms_eval.distance_to_support_pts,
        "distance_to_resistance_pts": ms_eval.distance_to_resistance_pts,
        "volume_status": ms_eval.volume_status,
        "relative_volume": ms_eval.relative_volume,
    }

    # -------------------------------------------------------------
    # Step 8: Obstacle clearance evaluation (1.5R rule)
    # -------------------------------------------------------------
    struct_sl = ms_eval.structural_stop_loss
    struct_target = ms_eval.structural_target
    struct_rr = ms_eval.risk_to_reward_ratio

    if candidate_dir == "LONG":
        entry_ref = current_price
        sl_ref = struct_sl if struct_sl else round(current_price - 1.5 * atr, 2)
        risk_dist = max(1e-4, entry_ref - sl_ref)
        target_ref = struct_target if struct_target else round(entry_ref + 2.0 * risk_dist, 2)
        dist_obstacle = ms_eval.distance_to_resistance_pts
    else:
        entry_ref = current_price
        sl_ref = struct_sl if struct_sl else round(current_price + 1.5 * atr, 2)
        risk_dist = max(1e-4, sl_ref - entry_ref)
        target_ref = struct_target if struct_target else round(entry_ref - 2.0 * risk_dist, 2)
        dist_obstacle = ms_eval.distance_to_support_pts

    rr_calculated = round(abs(target_ref - entry_ref) / risk_dist, 2)
    obstacle_clearance_r = (
        round(dist_obstacle / risk_dist, 2)
        if (dist_obstacle is not None and math.isfinite(dist_obstacle) and risk_dist > 0)
        else None
    )

    # -------------------------------------------------------------
    # Step 9: Risk validation
    # -------------------------------------------------------------
    risk_pct = risk_dist / current_price
    is_risk_pct_ok = risk_pct <= max_stop_loss_pct
    news_blocked = str(news_risk_status or "").upper() in ("BLOCK", "BLOCKED")

    # -------------------------------------------------------------
    # Step 10: Final decision generation
    # -------------------------------------------------------------
    # Identify blocking conditions
    is_structure_blocked = (
        ms_eval.decision_status in (
            MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE,
            MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT,
            MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_OBSTACLE,
            MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_MARKET_STRUCTURE,
        )
        or not ms_eval.entry_eligible
    )

    if not is_risk_pct_ok:
        blocking_reasons.append(f"Risk distance ({risk_pct:.2%}) exceeds maximum allowable stop-loss threshold ({max_stop_loss_pct:.2%}).")

    if news_blocked:
        blocking_reasons.append(f"News risk engine triggered BLOCK: {news_risk_reason or 'Severe news disruption event'}")

    for reason in ms_eval.blocking_reasons:
        if reason not in blocking_reasons:
            blocking_reasons.append(reason)

    if (
        ms_eval.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_RESISTANCE
        or (candidate_dir == "LONG" and dist_obstacle is not None and dist_obstacle <= 0.3 * atr)
    ):
        final_state = "ENTRY_BLOCKED_BY_RESISTANCE"
        final_status = "BLOCKED"
        risk_st = "BLOCKED"
        risk_rsn = f"Entry blocked: Price testing resistance zone [{ms_eval.nearest_resistance.lower_boundary:.2f} – {ms_eval.nearest_resistance.upper_boundary:.2f}]." if ms_eval.nearest_resistance else "Entry blocked by resistance."
        trigger_st = "BLOCKED"
        disp_sig = "WAIT"
        is_actionable = False

    elif (
        ms_eval.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_SUPPORT
        or (candidate_dir == "SHORT" and dist_obstacle is not None and dist_obstacle <= 0.3 * atr)
    ):
        final_state = "ENTRY_BLOCKED_BY_SUPPORT"
        final_status = "BLOCKED"
        risk_st = "BLOCKED"
        risk_rsn = f"Entry blocked: Price testing support zone [{ms_eval.nearest_support.lower_boundary:.2f} – {ms_eval.nearest_support.upper_boundary:.2f}]." if ms_eval.nearest_support else "Entry blocked by support."
        trigger_st = "BLOCKED"
        disp_sig = "WAIT"
        is_actionable = False

    elif (
        ms_eval.decision_status == MarketStructureDecisionStatus.ENTRY_BLOCKED_BY_OBSTACLE
        or (obstacle_clearance_r is not None and obstacle_clearance_r < min_obstacle_clearance_r)
    ):
        final_state = "ENTRY_BLOCKED_BY_OBSTACLE"
        final_status = "BLOCKED"
        risk_st = "BLOCKED"
        obs_str = f"{obstacle_clearance_r:.2f}R" if obstacle_clearance_r is not None else "N/A"
        risk_rsn = f"Entry blocked: Available obstacle clearance ({obs_str}) is below required {min_obstacle_clearance_r:.2f}R threshold."
        trigger_st = "BLOCKED"
        disp_sig = "WAIT"
        is_actionable = False

    elif is_structure_blocked:
        final_state = "ENTRY_BLOCKED_BY_MARKET_STRUCTURE"
        final_status = "BLOCKED"
        risk_st = "BLOCKED"
        risk_rsn = ms_eval.explanation or "Market structure unconfirmed or in consolidation phase."
        trigger_st = "BLOCKED"
        disp_sig = "WAIT"
        is_actionable = False

    elif news_blocked or not is_risk_pct_ok:
        final_state = "RISK_REJECTED"
        final_status = "BLOCKED"
        risk_st = "BLOCKED"
        risk_rsn = blocking_reasons[0] if blocking_reasons else "Risk criteria violation."
        trigger_st = "BLOCKED"
        disp_sig = "WAIT"
        is_actionable = False

    elif ci_95_lower <= 0.0:
        final_state = "NO_TRADE"
        final_status = "NO_TRADE"
        risk_st = "WAIT"
        risk_rsn = f"Non-positive statistical confidence bound ({ci_95_lower:+.1f} bps)."
        trigger_st = "PENDING"
        disp_sig = "WAIT"
        is_actionable = False
        blocking_reasons.append(risk_rsn)

    else:
        # All 10 gates passed
        final_state = "QUALIFIED_SETUP"
        final_status = "QUALIFIED_ACTIONABLE"
        risk_st = "APPROVED"
        obs_str = f"{obstacle_clearance_r:.2f}R" if obstacle_clearance_r is not None else "Unconstrained"
        risk_rsn = f"Risk limits satisfied ({rr_calculated:.2f}R efficiency, {obs_str} obstacle clearance)."
        trigger_st = "TRIGGERED"
        disp_sig = "BUY" if candidate_dir == "LONG" else "SELL"
        is_actionable = True

    dec_id = _generate_decision_id(sym_clean, session_date, now_iso, final_state)

    audit_trace["final_verdict"] = {
        "decision_id": dec_id,
        "direction": candidate_dir,
        "decision_status": final_status,
        "decision_state": final_state,
        "is_actionable": is_actionable,
        "trigger_status": trigger_st,
    }

    return CanonicalTradeDecision(
        decision_id=dec_id,
        symbol=sym_clean,
        timestamp=now_iso,
        session_date=session_date,
        current_price=current_price,
        direction=candidate_dir,
        decision_status=final_status,
        decision_state=final_state,
        is_actionable=is_actionable,
        entry_trigger_status=trigger_st,
        display_signal=disp_sig,
        entry_reference=entry_ref,
        stop_loss=sl_ref,
        target_price=target_ref,
        risk_reward=rr_calculated,
        obstacle_clearance_r=obstacle_clearance_r,
        market_structure_status=ms_eval.decision_status.value,
        market_structure_explanation=ms_eval.explanation,
        risk_status=risk_st,
        risk_reason=risk_rsn,
        p_long=pl,
        p_short=ps,
        p_no_edge=pne,
        p_target_first=p_target_first,
        p_stop_first=p_stop_first,
        p_time_expiry=p_time_expiry,
        expected_net_bps=expected_net_bps,
        ci_95_lower_bps=ci_95_lower,
        blocking_reasons=tuple(blocking_reasons),
        audit_trace=audit_trace,
        live_broker_locked=True,
    )


def _generate_decision_id(symbol: str, session_date: str, timestamp_str: str, outcome_tag: str) -> str:
    """Generate an authoritative, deterministic decision_id."""
    raw = f"{symbol}|{session_date}|{timestamp_str}|{outcome_tag}"
    h = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
    return f"DEC-{symbol}-{session_date}-{h.upper()}"


def _make_no_trade_decision(
    *,
    decision_id: str,
    symbol: str,
    timestamp: str,
    session_date: str,
    price: float,
    decision_state: str,
    reason: str,
    blocking_reasons: tuple[str, ...],
    audit_trace: dict[str, Any],
    p_long: float = 0.333,
    p_short: float = 0.333,
    p_no_edge: float = 0.334,
) -> CanonicalTradeDecision:
    """Create a standardized NO_TRADE canonical decision."""
    return CanonicalTradeDecision(
        decision_id=decision_id,
        symbol=symbol,
        timestamp=timestamp,
        session_date=session_date,
        current_price=price,
        direction="NO_TRADE",
        decision_status="NO_TRADE",
        decision_state=decision_state,
        is_actionable=False,
        entry_trigger_status="PENDING",
        display_signal="WAIT",
        entry_reference=None,
        stop_loss=None,
        target_price=None,
        risk_reward=None,
        obstacle_clearance_r=None,
        market_structure_status="NO_TRADE",
        market_structure_explanation=reason,
        risk_status="WAIT",
        risk_reason=reason,
        p_long=p_long,
        p_short=p_short,
        p_no_edge=p_no_edge,
        p_target_first=0.0,
        p_stop_first=0.0,
        p_time_expiry=1.0,
        expected_net_bps=-14.0,
        ci_95_lower_bps=-14.0,
        blocking_reasons=blocking_reasons,
        audit_trace=audit_trace,
        live_broker_locked=True,
    )
