"""False Discovery Rate (FDR) Defense Engine (Phase 4.4 Module G).

Implements rigorous multiple-hypothesis testing error control:
- Benjamini-Hochberg (BH, 1995): Controls FDR under independence / positive dependence.
- Benjamini-Yekutieli (BY, 2001): Controls FDR under arbitrary / general dependence via harmonic penalty.
- Studentized one-tailed t-test p-value derivation under H0: mean return <= 0 (Sharpe <= 0).
- Monotonic adjusted q-values with deterministic tie-breaking.
- Immutable FDR assessment reports with complete audit trail.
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


@dataclass(frozen=True, slots=True)
class FDRTrialResult:
    """Individual hypothesis result within an FDR family assessment."""

    trial_id: str
    rank: int
    raw_p_value: float
    bh_threshold: float
    by_threshold: float
    bh_q_value: float
    by_q_value: float
    bh_rejected: bool
    by_rejected: bool
    observed_sharpe: float
    sample_size: int
    null_hypothesis: str = "H0: mean_return <= 0 (Sharpe <= 0)"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class FDRFamilyReport:
    """Comprehensive False Discovery Rate multiple testing report for a strategy family."""

    family_id: str
    target_q_value: float
    total_tests: int
    valid_tests_count: int
    missing_p_values_count: int
    bh_rejected_count: int
    by_rejected_count: int
    harmonic_penalty: float
    dependence_assumption: str
    trial_results: tuple[FDRTrialResult, ...]
    family_fdr_fingerprint: str
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "family_id": self.family_id,
            "target_q_value": self.target_q_value,
            "total_tests": self.total_tests,
            "valid_tests_count": self.valid_tests_count,
            "missing_p_values_count": self.missing_p_values_count,
            "bh_rejected_count": self.bh_rejected_count,
            "by_rejected_count": self.by_rejected_count,
            "harmonic_penalty": self.harmonic_penalty,
            "dependence_assumption": self.dependence_assumption,
            "trial_results": [r.to_dict() for r in self.trial_results],
            "family_fdr_fingerprint": self.family_fdr_fingerprint,
            "evaluated_at": self.evaluated_at,
        }


class FDREngine:
    """Orchestrates Benjamini-Hochberg and Benjamini-Yekutieli FDR multiple testing corrections."""

    DEFAULT_Q_VALUE: float = 0.05

    @classmethod
    def calculate_p_value_from_returns(
        cls, returns: Sequence[float], *, null_mean: float = 0.0
    ) -> tuple[float, float, int]:
        """Derive one-tailed p-value for H0: mu <= null_mean from empirical returns.

        Returns (p_value, sharpe, sample_size).
        """
        arr = np.asarray(returns, dtype=float)
        n = len(arr)
        if n < 2 or not np.all(np.isfinite(arr)):
            return 1.0, 0.0, n

        mean = float(np.mean(arr))
        std = float(np.std(arr, ddof=1))
        if std < 1e-12:
            # Zero variance
            return 1.0 if mean <= null_mean else 0.0, 0.0, n

        sharpe = (mean - null_mean) / std
        t_stat = sharpe * math.sqrt(n)

        # One-tailed survival function: P(T >= t_stat)
        p_val = float(stats.t.sf(t_stat, df=n - 1))
        p_val = float(np.clip(p_val, 0.0, 1.0))
        return round(p_val, 6), round(sharpe, 4), n

    @classmethod
    def calculate_p_value_from_sharpe(
        cls, sharpe: float, sample_size: int, *, benchmark_sharpe: float = 0.0
    ) -> float:
        """Derive one-tailed p-value from sample Sharpe and sample size under Student-t."""
        if sample_size < 2 or not math.isfinite(sharpe):
            return 1.0
        t_stat = (sharpe - benchmark_sharpe) * math.sqrt(sample_size)
        p_val = float(stats.t.sf(t_stat, df=sample_size - 1))
        return round(float(np.clip(p_val, 0.0, 1.0)), 6)

    @classmethod
    def evaluate_family(
        cls,
        family_id: str,
        trial_p_values: Mapping[str, float],
        *,
        trial_sharpes: Mapping[str, float] | None = None,
        trial_sample_sizes: Mapping[str, int] | None = None,
        target_q_value: float = DEFAULT_Q_VALUE,
        as_of: datetime | None = None,
    ) -> FDRFamilyReport:
        """Execute Benjamini-Hochberg and Benjamini-Yekutieli adjustments across all trials in family."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()
        q = float(np.clip(target_q_value, 1e-4, 0.50))

        sharpes = dict(trial_sharpes or {})
        samples = dict(trial_sample_sizes or {})

        total_tests = len(trial_p_values)
        if total_tests == 0:
            return cls._empty_report(family_id, q, now_iso)

        # Filter valid finite p-values
        valid_items: list[tuple[str, float]] = []
        missing_count = 0

        for t_id, p in trial_p_values.items():
            if p is not None and math.isfinite(p) and 0.0 <= p <= 1.0:
                valid_items.append((t_id, float(p)))
            else:
                missing_count += 1

        m = len(valid_items)
        if m == 0:
            return cls._empty_report(family_id, q, now_iso, total=total_tests, missing=missing_count)

        # Sort ascending by p-value; tie-break deterministically by trial_id
        sorted_items = sorted(valid_items, key=lambda x: (x[1], x[0]))

        # Calculate BY harmonic constant: c(m) = sum_{i=1}^m (1/i)
        harmonic_c = float(sum(1.0 / i for i in range(1, m + 1)))

        # 1. Benjamini-Hochberg (BH) Thresholds & Rejection
        # Find largest k such that p_(k) <= (k / m) * q
        bh_rejections: set[str] = set()
        max_k_bh = 0
        for rank, (t_id, p_val) in enumerate(sorted_items, start=1):
            crit_bh = (rank / m) * q
            if p_val <= crit_bh:
                max_k_bh = rank

        if max_k_bh > 0:
            for rank in range(1, max_k_bh + 1):
                bh_rejections.add(sorted_items[rank - 1][0])

        # 2. Benjamini-Yekutieli (BY) Thresholds & Rejection
        # Find largest k such that p_(k) <= (k / (m * c(m))) * q
        by_rejections: set[str] = set()
        max_k_by = 0
        for rank, (t_id, p_val) in enumerate(sorted_items, start=1):
            crit_by = (rank / (m * harmonic_c)) * q
            if p_val <= crit_by:
                max_k_by = rank

        if max_k_by > 0:
            for rank in range(1, max_k_by + 1):
                by_rejections.add(sorted_items[rank - 1][0])

        # 3. Monotonic Adjusted Q-values
        # BH q-values: q_(k) = min_{j >= k} (m/j * p_(j))
        bh_q_vals = [0.0] * m
        running_min_bh = 1.0
        for k in range(m - 1, -1, -1):
            rank = k + 1
            raw_p = sorted_items[k][1]
            val = min(1.0, (m / rank) * raw_p)
            running_min_bh = min(running_min_bh, val)
            bh_q_vals[k] = running_min_bh

        # BY q-values: q_(k)^BY = min_{j >= k} ( (m * c(m))/j * p_(j) )
        by_q_vals = [0.0] * m
        running_min_by = 1.0
        for k in range(m - 1, -1, -1):
            rank = k + 1
            raw_p = sorted_items[k][1]
            val = min(1.0, ((m * harmonic_c) / rank) * raw_p)
            running_min_by = min(running_min_by, val)
            by_q_vals[k] = running_min_by

        # Build detailed trial results
        results: list[FDRTrialResult] = []
        for rank, (t_id, p_val) in enumerate(sorted_items, start=1):
            bh_thresh = round((rank / m) * q, 6)
            by_thresh = round((rank / (m * harmonic_c)) * q, 6)
            results.append(
                FDRTrialResult(
                    trial_id=t_id,
                    rank=rank,
                    raw_p_value=round(p_val, 6),
                    bh_threshold=bh_thresh,
                    by_threshold=by_thresh,
                    bh_q_value=round(bh_q_vals[rank - 1], 6),
                    by_q_value=round(by_q_vals[rank - 1], 6),
                    bh_rejected=(t_id in bh_rejections),
                    by_rejected=(t_id in by_rejections),
                    observed_sharpe=round(sharpes.get(t_id, 0.0), 4),
                    sample_size=samples.get(t_id, 0),
                )
            )

        # Deterministic fingerprint
        fp_payload = {
            "family_id": family_id,
            "q": q,
            "m": m,
            "p_values": [r.raw_p_value for r in results],
            "bh_rejected": len(bh_rejections),
            "by_rejected": len(by_rejections),
        }
        fam_fp = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()

        return FDRFamilyReport(
            family_id=family_id,
            target_q_value=round(q, 4),
            total_tests=total_tests,
            valid_tests_count=m,
            missing_p_values_count=missing_count,
            bh_rejected_count=len(bh_rejections),
            by_rejected_count=len(by_rejections),
            harmonic_penalty=round(harmonic_c, 4),
            dependence_assumption="BH: Independence/PRDS; BY: Arbitrary Dependence",
            trial_results=tuple(results),
            family_fdr_fingerprint=fam_fp,
            evaluated_at=now_iso,
        )

    @classmethod
    def _empty_report(
        cls, family_id: str, q: float, evaluated_at: str, total: int = 0, missing: int = 0
    ) -> FDRFamilyReport:
        return FDRFamilyReport(
            family_id=family_id,
            target_q_value=round(q, 4),
            total_tests=total,
            valid_tests_count=0,
            missing_p_values_count=missing,
            bh_rejected_count=0,
            by_rejected_count=0,
            harmonic_penalty=1.0,
            dependence_assumption="NONE",
            trial_results=(),
            family_fdr_fingerprint=hashlib.sha256(b"EMPTY_FDR").hexdigest(),
            evaluated_at=evaluated_at,
        )

