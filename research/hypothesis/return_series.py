"""Return Series Validation & Empirical Moment Diagnostics (Phase 4.4 Module C).

Validates empirical return series from strategy experiments:
- Structural integrity: monotonicity, timezone, finite values, non-zero variance.
- Preserves observation type (TRADE_NET_RETURN, PERIODIC_BAR_RETURN, FOLD_NET_RETURN).
- Computes empirical sample moments (mean, variance, skewness, Pearson kurtosis).
- Diagnoses autocorrelation at lag-1 and estimates effective sample size under AR(1).
- Generates reproducible SHA-256 return series fingerprints.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd


class ReturnObservationType(str, Enum):
    """Frequency and structural convention of return observations."""

    TRADE_NET_RETURN = "TRADE_NET_RETURN"
    PERIODIC_BAR_RETURN = "PERIODIC_BAR_RETURN"
    FOLD_NET_RETURN = "FOLD_NET_RETURN"


@dataclass(frozen=True, slots=True)
class ReturnMoments:
    """Empirical sample moments and autocorrelation diagnostics."""

    sample_size: int
    mean: float
    std_dev: float
    variance: float
    skewness: float
    kurtosis_pearson: float
    kurtosis_excess: float
    autocorrelation_lag1: float
    effective_sample_size: float
    sharpe_ratio: float
    is_normal: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ReturnSeriesValidationReport:
    """Audit report for an empirical return series."""

    is_valid: bool
    observation_type: ReturnObservationType
    sample_size: int
    start_timestamp: str | None
    end_timestamp: str | None
    moments: ReturnMoments | None
    rejection_reasons: tuple[str, ...]
    limitations: tuple[str, ...]
    series_fingerprint: str
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_valid": self.is_valid,
            "observation_type": self.observation_type.value,
            "sample_size": self.sample_size,
            "start_timestamp": self.start_timestamp,
            "end_timestamp": self.end_timestamp,
            "moments": self.moments.to_dict() if self.moments else None,
            "rejection_reasons": list(self.rejection_reasons),
            "limitations": list(self.limitations),
            "series_fingerprint": self.series_fingerprint,
            "evaluated_at": self.evaluated_at,
        }


class ReturnSeriesValidator:
    """Validates return arrays or Series for DSR, PSR, and correlation analysis."""

    MIN_SAMPLE_SIZE: int = 5

    @classmethod
    def compute_fingerprint(cls, returns: Sequence[float], timestamps: Sequence[Any] | None = None) -> str:
        """Deterministic SHA-256 fingerprint for a sequence of return observations."""
        payload = {
            "count": len(returns),
            "head": [round(float(r), 6) for r in returns[:10]],
            "tail": [round(float(r), 6) for r in returns[-10:]],
            "sum": round(float(sum(returns)), 6) if returns else 0.0,
            "first_ts": str(timestamps[0]) if timestamps and len(timestamps) > 0 else None,
            "last_ts": str(timestamps[-1]) if timestamps and len(timestamps) > 0 else None,
        }
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def compute_moments(cls, values: Sequence[float]) -> ReturnMoments:
        """Compute empirical sample mean, variance, skewness, Pearson kurtosis, and lag-1 autocorrelation."""
        arr = np.asarray(values, dtype=float)
        n = len(arr)
        if n < 2:
            raise ValueError(f"Sample size {n} insufficient to calculate moments (minimum 2)")

        mean = float(np.mean(arr))
        var = float(np.var(arr, ddof=1))
        std = math.sqrt(var) if var > 0 else 0.0

        diff = arr - mean
        m2 = float(np.mean(diff ** 2))
        m3 = float(np.mean(diff ** 3))
        m4 = float(np.mean(diff ** 4))

        # Skewness: m3 / m2^(3/2)
        if m2 > 1e-12:
            skew = m3 / (m2 ** 1.5)
            # Pearson kurtosis: m4 / m2^2 (standard normal = 3.0)
            kurt_pearson = m4 / (m2 ** 2)
        else:
            skew = 0.0
            kurt_pearson = 3.0

        kurt_excess = kurt_pearson - 3.0

        # Lag-1 Autocorrelation
        if n > 2 and m2 > 1e-12:
            c1 = float(np.mean(diff[:-1] * diff[1:]))
            rho1 = float(np.clip(c1 / m2, -0.9999, 0.9999))
            # AR(1) Effective sample size adjustment: n * (1 - rho1) / (1 + rho1)
            n_eff = max(2.0, min(float(n), float(n) * (1.0 - rho1) / (1.0 + rho1)))
        else:
            rho1 = 0.0
            n_eff = float(n)

        # Sample Sharpe: mean / std (un-annualized per-period)
        sharpe = (mean / std) if std > 1e-12 else 0.0

        # Normality diagnostic: Jarque-Bera statistic
        # JB = (n/6) * (S^2 + (K_excess^2 / 4))
        jb_stat = (n / 6.0) * (skew ** 2 + (kurt_excess ** 2) / 4.0)
        # Critical value at alpha=0.05 for Chi-sq(2) is ~5.991
        is_normal = bool(jb_stat <= 5.991)

        return ReturnMoments(
            sample_size=n,
            mean=round(mean, 6),
            std_dev=round(std, 6),
            variance=round(var, 6),
            skewness=round(skew, 4),
            kurtosis_pearson=round(kurt_pearson, 4),
            kurtosis_excess=round(kurt_excess, 4),
            autocorrelation_lag1=round(rho1, 4),
            effective_sample_size=round(n_eff, 2),
            sharpe_ratio=round(sharpe, 4),
            is_normal=is_normal,
        )

    @classmethod
    def validate(
        cls,
        returns: Sequence[float],
        *,
        timestamps: Sequence[Any] | None = None,
        observation_type: ReturnObservationType = ReturnObservationType.TRADE_NET_RETURN,
        as_of: datetime | None = None,
    ) -> ReturnSeriesValidationReport:
        """Validate return observations against structural, statistical, and causal constraints."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()
        rejections: list[str] = []
        limitations: list[str] = []

        if returns is None or len(returns) == 0:
            return ReturnSeriesValidationReport(
                is_valid=False,
                observation_type=observation_type,
                sample_size=0,
                start_timestamp=None,
                end_timestamp=None,
                moments=None,
                rejection_reasons=("EMPTY_RETURN_SERIES: return array contains zero observations",),
                limitations=(),
                series_fingerprint=hashlib.sha256(b"EMPTY_SERIES").hexdigest(),
                evaluated_at=now_iso,
            )

        n = len(returns)
        arr = np.asarray(returns, dtype=float)

        # 1. Non-finite values check
        if not np.all(np.isfinite(arr)):
            rejections.append("NON_FINITE_RETURNS: return array contains NaN or Inf values")

        # 2. Minimum sample size
        if n < cls.MIN_SAMPLE_SIZE:
            rejections.append(
                f"INSUFFICIENT_SAMPLE_SIZE: {n} observations is below minimum required ({cls.MIN_SAMPLE_SIZE})"
            )

        # 3. Variance check (constant returns)
        if len(arr) > 1 and np.all(np.isfinite(arr)):
            if float(np.std(arr)) < 1e-12:
                rejections.append("ZERO_VARIANCE: return series has zero variance (constant returns)")

        # 4. Timestamps validation if provided
        start_ts = None
        end_ts = None
        if timestamps is not None:
            if len(timestamps) != n:
                rejections.append(
                    f"TIMESTAMP_LENGTH_MISMATCH: {len(timestamps)} timestamps for {n} return observations"
                )
            else:
                try:
                    ts_series = pd.to_datetime(timestamps, utc=True, errors="raise")
                    if not ts_series.is_monotonic_increasing:
                        rejections.append("UNSORTED_TIMESTAMPS: timestamps are not monotonically increasing")
                    if ts_series.duplicated().any():
                        limitations.append("MULTIPLE_TRADES_SAME_TIMESTAMP: multiple returns share exact timestamp")
                    start_ts = str(ts_series.iloc[0])
                    end_ts = str(ts_series.iloc[-1])
                except Exception as exc:
                    rejections.append(f"MALFORMED_TIMESTAMPS: failed parsing timestamps: {exc}")

        # Document limitations based on observation type
        if observation_type == ReturnObservationType.TRADE_NET_RETURN:
            limitations.append(
                "TRADE_LEVEL_RETURNS: observations reflect trade completion P&L rather than calendar periodic returns. "
                "Annualization factors must not assume daily/bar frequency."
            )
        elif observation_type == ReturnObservationType.FOLD_NET_RETURN:
            limitations.append(
                "FOLD_LEVEL_RETURNS: observations represent aggregate fold outcomes; sample size is limited to fold count."
            )

        # Calculate moments if valid
        moments = None
        if len(rejections) == 0:
            try:
                moments = cls.compute_moments(returns)
                if abs(moments.autocorrelation_lag1) > 0.20:
                    limitations.append(
                        f"MATERIAL_SERIAL_CORRELATION: lag-1 autocorrelation is {moments.autocorrelation_lag1:.4f}; "
                        f"effective sample size reduced from {n} to {moments.effective_sample_size:.1f}."
                    )
            except Exception as exc:
                rejections.append(f"MOMENT_CALCULATION_ERROR: {exc}")

        fp = cls.compute_fingerprint(returns, timestamps)
        is_valid = len(rejections) == 0 and moments is not None

        return ReturnSeriesValidationReport(
            is_valid=is_valid,
            observation_type=observation_type,
            sample_size=n,
            start_timestamp=start_ts,
            end_timestamp=end_ts,
            moments=moments,
            rejection_reasons=tuple(rejections),
            limitations=tuple(limitations),
            series_fingerprint=fp,
            evaluated_at=now_iso,
        )

