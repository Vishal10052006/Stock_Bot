"""Probabilistic Sharpe Ratio (PSR) & Deflated Sharpe Ratio (DSR) Engine (Phase 4.4 Modules D & E).

Implements rigorous multiple-testing adjustments for strategy Sharpe ratios:
- Probabilistic Sharpe Ratio (PSR): Accounts for non-normality (skewness, Pearson kurtosis)
  and sample length under unadjusted or benchmark thresholds.
- Expected Maximum Sharpe: Closed-form extreme value approximation across M trials.
- Deflated Sharpe Ratio (DSR): Penalizes observed performance by the expected maximum
  Sharpe ratio achievable through data mining / multiple testing under the null.
- Accounts for effective independent trials (M_eff) from correlation analysis.
- Multi-dimensional sensitivity analysis across trial counts and sample lengths.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

import numpy as np
from scipy import stats

from .return_series import ReturnMoments, ReturnSeriesValidator


EULER_MASCHERONI_CONSTANT: float = 0.57721566490153286


@dataclass(frozen=True, slots=True)
class PSRResult:
    """Evaluation result for Probabilistic Sharpe Ratio."""

    observed_sharpe: float
    benchmark_sharpe: float
    sample_size: int
    skewness: float
    kurtosis_pearson: float
    kurtosis_excess: float
    psr_probability: float
    z_stat: float
    is_statistically_significant: bool
    formula_version: str
    validation_status: str
    decision_threshold: float = 0.95

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class DSRResult:
    """Evaluation result for Deflated Sharpe Ratio under multiple testing."""

    observed_sharpe: float
    benchmark_sharpe: float
    expected_max_sharpe: float
    raw_trials_count: int
    effective_trials_count: float
    sample_size: int
    skewness: float
    kurtosis_pearson: float
    kurtosis_excess: float
    psr_probability: float
    dsr_probability: float
    z_stat: float
    is_statistically_significant: bool
    formula_version: str
    dependence_method: str
    sensitivity_table: Mapping[str, float]
    input_fingerprint: str
    validation_status: str
    decision_threshold: float = 0.95

    def to_dict(self) -> dict[str, Any]:
        res = asdict(self)
        res["sensitivity_table"] = dict(self.sensitivity_table)
        return res


class ProbabilisticSharpeRatio:
    """Calculates non-normality adjusted Probabilistic Sharpe Ratio (PSR)."""

    FORMULA_VERSION: str = "PSR_DE_PRADO_2012_PEARSON_K"

    @classmethod
    def calculate(
        cls,
        *,
        observed_sharpe: float,
        benchmark_sharpe: float = 0.0,
        sample_size: int,
        skewness: float = 0.0,
        kurtosis_pearson: float = 3.0,
        decision_threshold: float = 0.95,
    ) -> PSRResult:
        """Calculate PSR with non-normality correction.

        Uses Pearson kurtosis convention where standard normal kurtosis = 3.0.
        """
        # Validate inputs
        if not math.isfinite(observed_sharpe) or not math.isfinite(benchmark_sharpe):
            return cls._invalid_result(observed_sharpe, benchmark_sharpe, sample_size, "NON_FINITE_SHARPE")

        if sample_size <= 2:
            return cls._invalid_result(observed_sharpe, benchmark_sharpe, sample_size, "INSUFFICIENT_SAMPLE_SIZE")

        if not math.isfinite(skewness) or not math.isfinite(kurtosis_pearson):
            return cls._invalid_result(observed_sharpe, benchmark_sharpe, sample_size, "NON_FINITE_MOMENTS")

        if kurtosis_pearson < 1.0:
            return cls._invalid_result(observed_sharpe, benchmark_sharpe, sample_size, "INVALID_KURTOSIS_LESS_THAN_ONE")

        # Variance of Sharpe estimator denominator
        denom_sq = 1.0 - (skewness * observed_sharpe) + (((kurtosis_pearson - 1.0) / 4.0) * (observed_sharpe ** 2))

        if denom_sq <= 0:
            return cls._invalid_result(observed_sharpe, benchmark_sharpe, sample_size, "NON_POSITIVE_DENOMINATOR_VARIANCE")

        denom = math.sqrt(denom_sq)
        z_stat = ((observed_sharpe - benchmark_sharpe) * math.sqrt(sample_size - 1)) / denom
        psr_prob = float(stats.norm.cdf(z_stat))

        return PSRResult(
            observed_sharpe=round(observed_sharpe, 4),
            benchmark_sharpe=round(benchmark_sharpe, 4),
            sample_size=sample_size,
            skewness=round(skewness, 4),
            kurtosis_pearson=round(kurtosis_pearson, 4),
            kurtosis_excess=round(kurtosis_pearson - 3.0, 4),
            psr_probability=round(psr_prob, 6),
            z_stat=round(z_stat, 4),
            is_statistically_significant=bool(psr_prob >= decision_threshold),
            formula_version=cls.FORMULA_VERSION,
            validation_status="VALID",
            decision_threshold=decision_threshold,
        )

    @classmethod
    def calculate_from_moments(
        cls,
        moments: ReturnMoments,
        benchmark_sharpe: float = 0.0,
        decision_threshold: float = 0.95,
        use_effective_sample_size: bool = False,
    ) -> PSRResult:
        """Calculate PSR directly from empirical ReturnMoments."""
        n = int(round(moments.effective_sample_size)) if use_effective_sample_size else moments.sample_size
        return cls.calculate(
            observed_sharpe=moments.sharpe_ratio,
            benchmark_sharpe=benchmark_sharpe,
            sample_size=n,
            skewness=moments.skewness,
            kurtosis_pearson=moments.kurtosis_pearson,
            decision_threshold=decision_threshold,
        )

    @classmethod
    def _invalid_result(cls, sr: float, sr_star: float, n: int, reason: str) -> PSRResult:
        return PSRResult(
            observed_sharpe=float(sr) if math.isfinite(sr) else 0.0,
            benchmark_sharpe=float(sr_star) if math.isfinite(sr_star) else 0.0,
            sample_size=n,
            skewness=0.0,
            kurtosis_pearson=3.0,
            kurtosis_excess=0.0,
            psr_probability=0.0,
            z_stat=0.0,
            is_statistically_significant=False,
            formula_version=cls.FORMULA_VERSION,
            validation_status=f"INVALID: {reason}",
        )


class DeflatedSharpeRatio:
    """Calculates multiple-testing adjusted Deflated Sharpe Ratio (DSR)."""

    FORMULA_VERSION: str = "DSR_BAILEY_DE_PRADO_2014"

    @classmethod
    def expected_maximum_sharpe(
        cls,
        trials_count: float | int,
        sample_size: int,
        *,
        skewness: float = 0.0,
        kurtosis_pearson: float = 3.0,
        observed_sharpe: float = 0.0,
    ) -> float:
        """Calculate expected maximum Sharpe ratio under null hypothesis across M trials.

        E[max_M] approx sigma_SR * ((1 - gamma) * Z^-1(1 - 1/M) + gamma * Z^-1(1 - 1/(M * e)))
        """
        m = float(trials_count)
        if m <= 1.0 or sample_size <= 2:
            return 0.0

        # Variance of Sharpe ratio under null
        denom_sq = 1.0 - (skewness * observed_sharpe) + (((kurtosis_pearson - 1.0) / 4.0) * (observed_sharpe ** 2))
        var_factor = max(1.0, denom_sq)
        sigma_sr = math.sqrt(var_factor / (sample_size - 1))

        # Extreme value quantiles
        p1 = 1.0 - (1.0 / m)
        p2 = 1.0 - (1.0 / (m * math.e))
        # Guard numerical precision bounds
        p1 = min(max(p1, 1e-12), 1.0 - 1e-12)
        p2 = min(max(p2, 1e-12), 1.0 - 1e-12)

        z1 = float(stats.norm.ppf(p1))
        z2 = float(stats.norm.ppf(p2))

        emax = sigma_sr * ((1.0 - EULER_MASCHERONI_CONSTANT) * z1 + EULER_MASCHERONI_CONSTANT * z2)
        return max(0.0, float(emax))

    @classmethod
    def calculate(
        cls,
        *,
        observed_sharpe: float,
        sample_size: int,
        raw_trials_count: int,
        effective_trials_count: float | None = None,
        benchmark_sharpe: float = 0.0,
        skewness: float = 0.0,
        kurtosis_pearson: float = 3.0,
        dependence_method: str = "EFFECTIVE_RANK_EIGENVALUES",
        decision_threshold: float = 0.95,
    ) -> DSRResult:
        """Calculate DSR adjusting observed Sharpe by multiple testing inflation."""
        input_payload = {
            "sr": round(observed_sharpe, 4),
            "n": sample_size,
            "raw_m": raw_trials_count,
            "eff_m": round(effective_trials_count, 2) if effective_trials_count is not None else raw_trials_count,
            "skew": round(skewness, 4),
            "kurt": round(kurtosis_pearson, 4),
            "method": dependence_method,
        }
        fp = hashlib.sha256(json.dumps(input_payload, sort_keys=True).encode("utf-8")).hexdigest()

        if raw_trials_count < 1 or sample_size <= 2:
            return cls._invalid_result(observed_sharpe, sample_size, raw_trials_count, "INVALID_SAMPLE_OR_TRIALS", fp)

        # Base PSR against raw benchmark (unadjusted for multiple testing)
        psr_base = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=observed_sharpe,
            benchmark_sharpe=benchmark_sharpe,
            sample_size=sample_size,
            skewness=skewness,
            kurtosis_pearson=kurtosis_pearson,
            decision_threshold=decision_threshold,
        )

        if psr_base.validation_status != "VALID":
            return cls._invalid_result(observed_sharpe, sample_size, raw_trials_count, psr_base.validation_status, fp)

        eff_m = float(effective_trials_count if effective_trials_count is not None else raw_trials_count)
        eff_m = max(1.0, min(float(raw_trials_count), eff_m))

        # Expected maximum Sharpe across effective independent trials
        e_max = cls.expected_maximum_sharpe(
            trials_count=eff_m,
            sample_size=sample_size,
            skewness=skewness,
            kurtosis_pearson=kurtosis_pearson,
            observed_sharpe=observed_sharpe,
        )

        # Deflated Sharpe evaluates PSR against the stricter of benchmark or expected maximum
        eff_benchmark = max(benchmark_sharpe, e_max)
        dsr_eval = ProbabilisticSharpeRatio.calculate(
            observed_sharpe=observed_sharpe,
            benchmark_sharpe=eff_benchmark,
            sample_size=sample_size,
            skewness=skewness,
            kurtosis_pearson=kurtosis_pearson,
            decision_threshold=decision_threshold,
        )

        # Sensitivity analysis across scale of trials
        sensitivity: dict[str, float] = {}
        for mult in (0.5, 1.0, 2.0, 5.0, 10.0):
            test_m = max(1.0, eff_m * mult)
            test_emax = cls.expected_maximum_sharpe(
                test_m, sample_size, skewness=skewness, kurtosis_pearson=kurtosis_pearson, observed_sharpe=observed_sharpe
            )
            test_psr = ProbabilisticSharpeRatio.calculate(
                observed_sharpe=observed_sharpe,
                benchmark_sharpe=max(benchmark_sharpe, test_emax),
                sample_size=sample_size,
                skewness=skewness,
                kurtosis_pearson=kurtosis_pearson,
                decision_threshold=decision_threshold,
            )
            sensitivity[f"trials_{mult}x_{int(test_m)}"] = round(test_psr.psr_probability, 4)

        return DSRResult(
            observed_sharpe=round(observed_sharpe, 4),
            benchmark_sharpe=round(benchmark_sharpe, 4),
            expected_max_sharpe=round(e_max, 4),
            raw_trials_count=raw_trials_count,
            effective_trials_count=round(eff_m, 2),
            sample_size=sample_size,
            skewness=round(skewness, 4),
            kurtosis_pearson=round(kurtosis_pearson, 4),
            kurtosis_excess=round(kurtosis_pearson - 3.0, 4),
            psr_probability=psr_base.psr_probability,
            dsr_probability=dsr_eval.psr_probability,
            z_stat=dsr_eval.z_stat,
            is_statistically_significant=bool(dsr_eval.psr_probability >= decision_threshold),
            formula_version=cls.FORMULA_VERSION,
            dependence_method=dependence_method,
            sensitivity_table=sensitivity,
            input_fingerprint=fp,
            validation_status="VALID",
            decision_threshold=decision_threshold,
        )

    @classmethod
    def _invalid_result(cls, sr: float, n: int, m: int, reason: str, fp: str) -> DSRResult:
        return DSRResult(
            observed_sharpe=float(sr) if math.isfinite(sr) else 0.0,
            benchmark_sharpe=0.0,
            expected_max_sharpe=0.0,
            raw_trials_count=m,
            effective_trials_count=float(m),
            sample_size=n,
            skewness=0.0,
            kurtosis_pearson=3.0,
            kurtosis_excess=0.0,
            psr_probability=0.0,
            dsr_probability=0.0,
            z_stat=0.0,
            is_statistically_significant=False,
            formula_version=cls.FORMULA_VERSION,
            dependence_method="NONE",
            sensitivity_table={},
            input_fingerprint=fp,
            validation_status=f"INVALID: {reason}",
        )

