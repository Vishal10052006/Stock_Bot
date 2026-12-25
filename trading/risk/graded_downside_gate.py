"""Volatility-aware graded downside risk allocation gate.

Complements the frozen Block 5 Candidate 5 downside risk model without mutating
frozen governance artifacts. Instead of a binary >0.50 -> 100% cash veto, this
module calibrates probabilities via temperature scaling, adjusts thresholds for
market volatility (ATR% / VIX proxy), and outputs graded exposure multipliers.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence


DEFAULT_SYMBOL_RISK_PATH = Path(".stock_bot_runtime/autonomous_learning/symbol_risk_adjustments.json")


@dataclass(frozen=True, slots=True)
class ProbabilityCalibrator:
    """Fitted Platt-scaling parameters: P(y=1|p) = sigmoid(slope * logit(p) + intercept)."""

    slope: float = 1.0
    intercept: float = 0.0

    def transform(self, prob: float) -> float:
        if prob is None or not math.isfinite(float(prob)):
            return 1.0
        p = min(max(float(prob), 1e-6), 1.0 - 1e-6)
        logit = math.log(p / (1.0 - p))
        z = max(-30.0, min(30.0, self.slope * logit + self.intercept))
        return 1.0 / (1.0 + math.exp(-z))


def fit_probability_calibrator(
    probs: Sequence[float],
    outcomes: Sequence[int],
    *,
    lr: float = 0.05,
    steps: int = 300,
    l2: float = 1e-3,
) -> ProbabilityCalibrator:
    """Fit a Platt/logistic calibrator from historical probabilities and binary outcomes (0/1)."""
    if len(probs) != len(outcomes) or len(probs) < 5:
        return ProbabilityCalibrator()

    logits = []
    ys = []
    for p_raw, y_raw in zip(probs, outcomes):
        p = min(max(float(p_raw), 1e-6), 1.0 - 1e-6)
        logits.append(math.log(p / (1.0 - p)))
        ys.append(1.0 if int(y_raw) > 0 else 0.0)

    a, b = 1.0, 0.0
    n = float(len(logits))
    for _ in range(steps):
        grad_a = 0.0
        grad_b = 0.0
        for x, y in zip(logits, ys):
            z = max(-30.0, min(30.0, a * x + b))
            pred = 1.0 / (1.0 + math.exp(-z))
            err = pred - y
            grad_a += err * x
            grad_b += err
        a -= lr * ((grad_a / n) + l2 * (a - 1.0))
        b -= lr * ((grad_b / n) + l2 * b)

    return ProbabilityCalibrator(slope=round(a, 6), intercept=round(b, 6))


def _load_symbol_risk_adjustment(symbol: str, risk_path: Path | None = None) -> Mapping[str, Any] | None:
    path = risk_path or DEFAULT_SYMBOL_RISK_PATH
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        adj = data.get("adjustments", {}).get(symbol.strip().upper())
        return adj if isinstance(adj, dict) else None
    except Exception:
        return None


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
    if prob is None or not math.isfinite(float(prob)):
        return 1.0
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
    calibrator: ProbabilityCalibrator | None = None,
    internet_risk_adjustment: Mapping[str, Any] | None = None,
    symbol_risk_path: Path | None = None,
    vpin_toxicity: float | None = None,
    kyle_lambda_bps: float | None = None,
) -> GradedDownsideDecision:
    """Compute graded position sizing from downside probability, volatility, and news bias.

    Args:
        symbol: Trading symbol.
        downside_prob: Raw downside risk probability from C5 (0.0 to 1.0).
        realized_atr_pct: Current realized ATR as fraction of price (e.g. 0.015 = 1.5%).
        baseline_atr_pct: Baseline normal-market ATR fraction.
        base_threshold: Reference downside threshold (default 0.50).
        temperature: Calibration temperature (>1.0 softens extreme overconfidence).
        calibrator: Optional fitted ProbabilityCalibrator (Platt scaling).
        internet_risk_adjustment: Optional dict from AutonomousBackgroundLearner.
        symbol_risk_path: Optional path to symbol_risk_adjustments.json for auto-loading.

    Returns:
        GradedDownsideDecision with continuous/tiered allocation multiplier.
    """
    # Fail closed on non-finite or missing downside_prob / realized_atr_pct / threshold scalars
    def _is_valid_scalar(v: object) -> bool:
        if v is None or isinstance(v, bool):
            return False
        try:
            return math.isfinite(float(v))
        except (TypeError, ValueError):
            return False

    if (
        not _is_valid_scalar(downside_prob)
        or not _is_valid_scalar(base_threshold)
        or not _is_valid_scalar(baseline_atr_pct)
        or not _is_valid_scalar(temperature)
        or float(temperature) <= 0.0
    ):
        return GradedDownsideDecision(
            symbol=symbol,
            raw_downside_prob=float("nan") if not _is_valid_scalar(downside_prob) else float(downside_prob),
            calibrated_prob=1.0,
            effective_threshold=0.50,
            allocation_multiplier=0.0,
            sl_tightening_factor=0.50,
            action="VETO_INVALID_INPUT",
            reason="Fail-closed: non-finite or missing risk scalar input",
        )
    if realized_atr_pct is not None and not _is_valid_scalar(realized_atr_pct):
        return GradedDownsideDecision(
            symbol=symbol,
            raw_downside_prob=float(downside_prob),
            calibrated_prob=1.0,
            effective_threshold=round(min(0.75, max(0.35, float(base_threshold))), 4),
            allocation_multiplier=0.0,
            sl_tightening_factor=0.50,
            action="VETO_INVALID_INPUT",
            reason="Fail-closed: realized_atr_pct is non-finite",
        )
    if vpin_toxicity is not None and not _is_valid_scalar(vpin_toxicity):
        return GradedDownsideDecision(
            symbol=symbol,
            raw_downside_prob=float(downside_prob),
            calibrated_prob=1.0,
            effective_threshold=round(min(0.75, max(0.35, float(base_threshold))), 4),
            allocation_multiplier=0.0,
            sl_tightening_factor=0.50,
            action="VETO_INVALID_INPUT",
            reason="Fail-closed: vpin_toxicity is non-finite",
        )
    if kyle_lambda_bps is not None and not _is_valid_scalar(kyle_lambda_bps):
        return GradedDownsideDecision(
            symbol=symbol,
            raw_downside_prob=float(downside_prob),
            calibrated_prob=1.0,
            effective_threshold=round(min(0.75, max(0.35, float(base_threshold))), 4),
            allocation_multiplier=0.0,
            sl_tightening_factor=0.50,
            action="VETO_INVALID_INPUT",
            reason="Fail-closed: kyle_lambda_bps is non-finite",
        )

    calibrated = (
        calibrator.transform(downside_prob)
        if calibrator is not None
        else calibrate_probability(downside_prob, temperature=temperature)
    )
    if internet_risk_adjustment is None:
        internet_risk_adjustment = _load_symbol_risk_adjustment(symbol, symbol_risk_path)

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
            raw_mult = internet_risk_adjustment.get("position_size_multiplier", 1.0)
            raw_sl = internet_risk_adjustment.get("sl_tightening_factor", 1.0)
            if not _is_valid_scalar(raw_mult) or not _is_valid_scalar(raw_sl):
                alloc = 0.0
                sl_factor = min(sl_factor, 0.50)
                action = "VETO_INVALID_INPUT"
                reason = f"{reason}; fail-closed on non-finite internet_risk_adjustment scalar"
            else:
                net_mult = float(raw_mult)
                net_sl = float(raw_sl)
                alloc = round(min(1.0, max(0.0, alloc * net_mult)), 3)
                sl_factor = round(min(sl_factor, net_sl), 3)

    # Volume-clock flow toxicity scaling (Easley, Lopez de Prado & O'Hara 2012)
    if vpin_toxicity is not None and float(vpin_toxicity) >= 0.75:
        alloc = round(alloc * 0.50, 3)
        sl_factor = round(min(sl_factor, 0.75), 3)
        reason = f"{reason}; VPIN toxicity={float(vpin_toxicity):.2f} >= 0.75 (50% size)"
    if kyle_lambda_bps is not None and abs(float(kyle_lambda_bps)) >= 1.0:
        alloc = round(alloc * 0.80, 3)
        reason = f"{reason}; elevated Kyle lambda={float(kyle_lambda_bps):.2f} bps"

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
