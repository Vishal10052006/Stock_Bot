"""Combinatorial Purged Cross-Validation (CPCV), Deflated Sharpe Ratio (DSR), and PBO.

Implements Bailey & Lopez de Prado (2014, 2017) anti-overfitting validation
without requiring external ``skfolio`` dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
import math
from typing import Iterator

import numpy as np


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _norm_ppf(p: float) -> float:
    """Acklam's rational approximation for standard normal inverse CDF."""
    p = min(max(float(p), 1e-12), 1.0 - 1e-12)
    a = (-3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
         1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00)
    b = (-5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
         6.680131188771972e01, -1.328068155288572e01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
         -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
         3.754408661907416e00)
    plow, phigh = 0.02425, 1.0 - 0.02425
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    if p > phigh:
        q = math.sqrt(-2.0 * math.log(1.0 - p))
        return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1.0)
    q = p - 0.5
    r = q * q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1.0)


@dataclass(frozen=True, slots=True)
class CombinatorialPurgedCV:
    """Combinatorial Purged Cross-Validation splitter with purge & embargo."""

    n_folds: int = 6
    n_test_folds: int = 2
    purge_bars: int = 5
    embargo_bars: int = 15

    def __post_init__(self) -> None:
        if self.n_folds < 2:
            raise ValueError("n_folds must be >= 2")
        if not 1 <= self.n_test_folds < self.n_folds:
            raise ValueError("n_test_folds must be in [1, n_folds)")
        if self.purge_bars < 0 or self.embargo_bars < 0:
            raise ValueError("purge_bars and embargo_bars must be >= 0")

    def split(self, n_samples: int) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        """Yield ``(train_indices, test_indices)`` with strict zero overlap."""
        if n_samples < self.n_folds:
            raise ValueError("n_samples must be >= n_folds")
        indices = np.arange(n_samples, dtype=np.int64)
        folds = np.array_split(indices, self.n_folds)
        fold_bounds = [(int(f[0]), int(f[-1]) + 1) for f in folds]

        for test_combo in combinations(range(self.n_folds), self.n_test_folds):
            test_mask = np.zeros(n_samples, dtype=bool)
            train_mask = np.ones(n_samples, dtype=bool)
            for fid in test_combo:
                lo, hi = fold_bounds[fid]
                test_mask[lo:hi] = True
                purge_lo = max(0, lo - self.purge_bars)
                embargo_hi = min(n_samples, hi + self.embargo_bars)
                train_mask[purge_lo:embargo_hi] = False
            yield indices[train_mask], indices[test_mask]

    def get_n_splits(self) -> int:
        return math.comb(self.n_folds, self.n_test_folds)


def compute_deflated_sharpe_ratio(
    returns: np.ndarray | list[float],
    *,
    n_trials: int = 1,
    sr_benchmark: float = 0.0,
) -> float:
    """Compute Deflated Sharpe Ratio (DSR) probability in [0, 1]."""
    arr = np.asarray(returns, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    t = len(arr)
    if t < 3:
        return 0.0
    std = float(np.std(arr, ddof=1))
    if std <= 1e-12:
        return 0.0
    sr = float(np.mean(arr) / std)
    centered = (arr - float(np.mean(arr))) / std
    skew = float(np.mean(centered ** 3))
    kurt = float(np.mean(centered ** 4))

    sr_thresh = sr_benchmark
    if n_trials > 1:
        euler_gamma = 0.5772156649015329
        sr_std = math.sqrt(1.0 / max(t - 1, 1))
        z1 = _norm_ppf(1.0 - 1.0 / float(n_trials))
        z2 = _norm_ppf(1.0 - 1.0 / (float(n_trials) * math.e))
        sr_thresh = max(sr_benchmark, sr_std * ((1.0 - euler_gamma) * z1 + euler_gamma * z2))

    denom_sq = 1.0 - skew * sr + ((kurt - 1.0) / 4.0) * (sr ** 2)
    denom = math.sqrt(max(denom_sq, 1e-12))
    z = ((sr - sr_thresh) * math.sqrt(t - 1.0)) / denom
    return round(_norm_cdf(z), 6)


def compute_pbo(
    is_sharpes: np.ndarray,
    oos_sharpes: np.ndarray,
) -> float:
    """Compute Probability of Backtest Overfitting (PBO) in [0, 1].

    ``is_sharpes`` and ``oos_sharpes`` have shape ``(n_splits, n_configs)``
    (or 1D ``(n_splits,)`` for single-config fold-level comparison against 0).
    """
    is_arr = np.asarray(is_sharpes, dtype=np.float64)
    oos_arr = np.asarray(oos_sharpes, dtype=np.float64)
    if is_arr.ndim == 1:
        if len(oos_arr) == 0:
            return 0.0
        return round(float(np.mean(oos_arr <= 0.0)), 6)
    if is_arr.shape != oos_arr.shape or is_arr.shape[0] == 0 or is_arr.shape[1] < 2:
        return 0.0

    overfit_count = 0
    for s in range(is_arr.shape[0]):
        best_idx = int(np.argmax(is_arr[s]))
        oos_best = oos_arr[s, best_idx]
        oos_med = float(np.median(oos_arr[s]))
        if oos_best <= oos_med:
            overfit_count += 1
    return round(overfit_count / float(is_arr.shape[0]), 6)


def compute_daily_sharpe(
    daily_returns: np.ndarray | list[float],
    *,
    annualization_days: int = 252,
) -> float:
    """Compute annualized Sharpe ratio strictly on daily portfolio returns (* sqrt(252))."""
    arr = np.asarray(daily_returns, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if len(arr) < 2:
        return 0.0
    std = float(np.std(arr, ddof=1))
    if std <= 1e-12:
        return 0.0
    return float(np.mean(arr) / std * math.sqrt(float(annualization_days)))


def compute_cpcv_daily_sharpe(
    daily_returns: np.ndarray | list[float],
    *,
    n_folds: int = 5,
    n_test_folds: int = 2,
    purge_days: int = 1,
    embargo_days: int = 1,
    annualization_days: int = 252,
) -> tuple[float, list[float], list[float]]:
    """Compute CPCV mean daily Sharpe (* sqrt(252)), IS fold Sharpes, and OOS fold Sharpes."""
    arr = np.asarray(daily_returns, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if len(arr) < n_folds:
        sr = compute_daily_sharpe(arr, annualization_days=annualization_days)
        return sr, [sr], [sr]
    splitter = CombinatorialPurgedCV(
        n_folds=n_folds,
        n_test_folds=n_test_folds,
        purge_bars=purge_days,
        embargo_bars=embargo_days,
    )
    is_sharpes: list[float] = []
    oos_sharpes: list[float] = []
    for tr_idx, te_idx in splitter.split(len(arr)):
        is_sharpes.append(compute_daily_sharpe(arr[tr_idx], annualization_days=annualization_days))
        oos_sharpes.append(compute_daily_sharpe(arr[te_idx], annualization_days=annualization_days))
    mean_oos = float(np.mean(oos_sharpes)) if oos_sharpes else 0.0
    return round(mean_oos, 4), is_sharpes, oos_sharpes
