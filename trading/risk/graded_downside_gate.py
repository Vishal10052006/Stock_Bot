"""Volatility-aware graded downside risk allocation gate.

Complements the frozen Block 5 Candidate 5 downside risk model without mutating
frozen governance artifacts. Instead of a binary >0.50 -> 100% cash veto, this
module calibrates probabilities via temperature scaling, adjusts thresholds for
market volatility (ATR% / VIX proxy), and outputs graded exposure multipliers.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping


@dataclass(frozen=True, slots=True)
class GradedDownsideDecision:
    """Result of graded downside risk evaluation for a candidate position."""

    symbol: str
    raw_downside_prob: float
    calibrated_prob: float
    effective_threshold: float
    allocation_multiplier: float
    sl_tightening_factor: float
    action: str
    reason: str


def calibrate_probability(prob: float, *, temperature: float = 1.0, bias_shift: float = 0.0) -> float:
    """Apply logit temperature scaling and shift calibration to a raw probability."""
    p = min(max(float(prob), 1e-6), 1.0 - 1e-6)
    logit = math.log(p / (1.0 - p))
    scaled = (logit / max(0.1, float(temperature))) + float(bias_shift)
    return 1.0 / (1.0 + math.exp(-scaled))


def evaluate_graded_downside_allocation(
    *,
    symbol: str,
    downside_prob: float,
    realized_atr_pct: float | None = None,
    baseline_atr_pct: float = 0.015,
    base_threshold: float = 0.50,
    temperature: float = 1.15,
    internet_risk_adjustment: Mapping[str, Any] | None = None,
) -> GradedDownsideDecision:
    """Compute graded position sizing from downside probability, volatility, and news bias.

    Args:
        symbol: Trading symbol.
        downside_prob: Raw downside risk probability from C5 (0.0 to 1.0).
        realized_atr_pct: Current realized ATR as fraction of price (e.g. 0.015 = 1.5%).
        baseline_atr_pct: Baseline normal-market ATR fraction.
        base_threshold: Reference downside threshold (default 0.50).
        temperature: Calibration temperature (>1.0 softens extreme overconfidence).
        internet_risk_adjustment: Optional dict from AutonomousBackgroundLearner.

    Returns:
        GradedDownsideDecision with continuous/tiered allocation multiplier.
    """
    calibrated = calibrate_probability(downside_prob, temperature=temperature)

    # Volatility-aware threshold adjustment:
    # In calm markets (low ATR%), allow slightly higher tolerance (+0.05 max);
    # in high-volatility markets (high ATR%), tighten threshold (-0.06 max).
    vol_shift = 0.0
    if realized_atr_pct is not None and baseline_atr_pct > 0:
        vol_ratio = float(realized_atr_pct) / float(baseline_atr_pct)
        vol_shift = max(-0.06, min(0.05, (1.0 - vol_ratio) * 0.06))

    effective_threshold = round(min(0.75, max(0.35, base_threshold + vol_shift)), 4)

    # Graded allocation tiers instead of binary 1.0 -> 0.0
    if calibrated >= effective_threshold + 0.12:
        alloc, sl_factor, action = 0.0, 0.50, "VETO_CASH"
        reason = f"Calibrated downside risk {calibrated:.3f} exceeds severe threshold {effective_threshold + 0.12:.3f}"
    elif calibrated >= effective_threshold:
        alloc, sl_factor, action = 0.35, 0.70, "REDUCED_DEFENSIVE"
        reason = f"Calibrated downside risk {calibrated:.3f} >= {effective_threshold:.3f}; scaled to 35%"
    elif calibrated >= effective_threshold - 0.08:
        alloc, sl_factor, action = 0.65, 0.85, "CAUTIOUS_PARTIAL"
        reason = f"Moderate downside risk {calibrated:.3f}; scaled to 65%"
    else:
        alloc, sl_factor, action = 1.0, 1.0, "FULL_ALLOCATION"
        reason = f"Downside risk {calibrated:.3f} well below {effective_threshold:.3f}"

    # Combine with internet learning catalyst/risk adjustment if provided
    if internet_risk_adjustment:
        if internet_risk_adjustment.get("veto_new_longs"):
            alloc = 0.0
            sl_factor = min(sl_factor, 0.50)
            action = "VETO_NEWS_CATALYST"
            reason = f"{reason}; vetoed by severe adverse internet catalyst"
        else:
            net_mult = float(internet_risk_adjustment.get("position_size_multiplier", 1.0))
            net_sl = float(internet_risk_adjustment.get("sl_tightening_factor", 1.0))
            alloc = round(min(1.0, max(0.0, alloc * net_mult)), 3)
            sl_factor = round(min(sl_factor, net_sl), 3)

    return GradedDownsideDecision(
        symbol=symbol.strip().upper(),
        raw_downside_prob=round(float(downside_prob), 4),
        calibrated_prob=round(calibrated, 4),
        effective_threshold=effective_threshold,
        allocation_multiplier=alloc,
        sl_tightening_factor=sl_factor,
        action=action,
        reason=reason,
    )
