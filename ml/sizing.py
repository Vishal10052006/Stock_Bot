"""Phase 3 Probability Calibration & López de Prado Chapter 10 Bet Sizing (M3)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression


def brier_score(y_true: np.ndarray, probs: np.ndarray) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    p = np.asarray(probs, dtype=np.float64)
    return float(np.mean((p - y) ** 2))


def expected_calibration_error(y_true: np.ndarray, probs: np.ndarray, *, n_bins: int = 10) -> float:
    y = np.asarray(y_true, dtype=np.float64)
    p = np.asarray(probs, dtype=np.float64)
    if len(y) == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for i in range(n_bins):
        mask = (p >= bins[i]) & (p <= bins[i + 1] if i == n_bins - 1 else p < bins[i + 1])
        if np.any(mask):
            ece += (float(np.sum(mask)) / len(y)) * abs(float(np.mean(y[mask])) - float(np.mean(p[mask])))
    return float(ece)


class PurgedProbabilityCalibrator:
    """Out-of-fold Platt (sigmoid) or Isotonic calibrator fit strictly on purged training folds."""

    def __init__(self, method: str = "isotonic") -> None:
        if method not in {"isotonic", "sigmoid"}:
            raise ValueError(f"Unsupported calibration method: {method!r}")
        self.method = method
        self._iso: IsotonicRegression | None = None
        self._platt: LogisticRegression | None = None

    def fit(self, probs: np.ndarray, y_true: np.ndarray) -> "PurgedProbabilityCalibrator":
        p = np.clip(np.asarray(probs, dtype=np.float64), 1e-6, 1.0 - 1e-6)
        y = np.asarray(y_true, dtype=np.int32)
        if len(p) < 10 or len(set(y)) < 2:
            return self
        if self.method == "isotonic" and len(p) >= 50:
            self._iso = IsotonicRegression(out_of_bounds="clip").fit(p, y)
        else:
            logits = np.log(p / (1.0 - p)).reshape(-1, 1)
            self._platt = LogisticRegression(C=1.0).fit(logits, y)
        return self

    def transform(self, probs: np.ndarray) -> np.ndarray:
        p = np.clip(np.asarray(probs, dtype=np.float64), 1e-6, 1.0 - 1e-6)
        if self._iso is not None:
            return np.clip(self._iso.predict(p), 1e-6, 1.0 - 1e-6)
        if self._platt is not None:
            logits = np.log(p / (1.0 - p)).reshape(-1, 1)
            return np.clip(self._platt.predict_proba(logits)[:, 1], 1e-6, 1.0 - 1e-6)
        return p


def _norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


@dataclass(frozen=True, slots=True)
class BetSizingConfig:
    step_size: float = 0.10              # 10% discrete increments
    max_half_kelly_fraction: float = 0.50
    min_notional_inr: float = 100_000.0  # 1L floor under zerodha_discount; 0 under navia_zero


def chapter10_bet_size(
    prob: float,
    *,
    step_size: float = 0.10,
    max_fraction: float = 0.50,
) -> float:
    """López de Prado Ch. 10 bet sizing: veto <= 0.50, discretize, cap <= Half-Kelly."""
    if not math.isfinite(prob) or prob <= 0.50:
        return 0.0
    p = min(0.999999, float(prob))
    z = (p - 0.5) / math.sqrt(p * (1.0 - p))
    m_raw = 2.0 * _norm_cdf(z) - 1.0
    m_disc = round(m_raw / step_size) * step_size
    return min(max_fraction, max(0.0, float(m_disc)))


def size_portfolio_bet(
    active_probs: list[float],
    *,
    base_unit_notional_inr: float,
    config: BetSizingConfig | None = None,
) -> float:
    """Average active overlapping bets per symbol and enforce cost-efficiency notional floor."""
    cfg = config or BetSizingConfig()
    if not active_probs:
        return 0.0
    sizes = [
        chapter10_bet_size(p, step_size=cfg.step_size, max_fraction=cfg.max_half_kelly_fraction)
        for p in active_probs
    ]
    avg_m = float(np.mean(sizes))
    if avg_m <= 0.0:
        return 0.0
    notional = avg_m * float(base_unit_notional_inr)
    if cfg.min_notional_inr > 0.0 and notional < cfg.min_notional_inr:
        return 0.0
    return notional
