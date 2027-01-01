"""Strategy Return Correlation Analysis & Effective Trial Estimation (Phase 4.4 Module F).

Computes pairwise return correlations and estimates the effective number of independent
statistical trials (M_eff) across a multiple testing family:
- Aligns return series by timestamp or common chronological index.
- Computes Pearson and Spearman rank correlation matrices.
- Validates matrix symmetry, unit diagonal, conditioning, and positive semi-definiteness.
- Estimates effective trials via Frobenius effective rank and average correlation methods.
- Generates reproducible correlation matrix fingerprints.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy import stats


@dataclass(frozen=True, slots=True)
class CorrelationMatrixReport:
    """Audit report and diagnostics for a cross-strategy return correlation matrix."""

    matrix_id: str
    series_ids: tuple[str, ...]
    dimension: int
    pearson_matrix: tuple[tuple[float, ...], ...]
    spearman_matrix: tuple[tuple[float, ...], ...]
    pairwise_counts: tuple[tuple[int, ...], ...]
    average_correlation: float
    effective_trials_frobenius: float
    effective_trials_average_corr: float
    eigenvalues: tuple[float, ...]
    is_positive_semidefinite: bool
    condition_number: float
    matrix_fingerprint: str
    limitations: tuple[str, ...]
    evaluated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "matrix_id": self.matrix_id,
            "series_ids": list(self.series_ids),
            "dimension": self.dimension,
            "pearson_matrix": [list(row) for row in self.pearson_matrix],
            "spearman_matrix": [list(row) for row in self.spearman_matrix],
            "pairwise_counts": [list(row) for row in self.pairwise_counts],
            "average_correlation": self.average_correlation,
            "effective_trials_frobenius": self.effective_trials_frobenius,
            "effective_trials_average_corr": self.effective_trials_average_corr,
            "eigenvalues": list(self.eigenvalues),
            "is_positive_semidefinite": self.is_positive_semidefinite,
            "condition_number": self.condition_number,
            "matrix_fingerprint": self.matrix_fingerprint,
            "limitations": list(self.limitations),
            "evaluated_at": self.evaluated_at,
        }


class StrategyReturnCorrelation:
    """Analyzes statistical dependence across multiple strategy return series."""

    @classmethod
    def analyze(
        cls,
        series_map: Mapping[str, Sequence[float]],
        *,
        matrix_id: str = "CORR-MATRIX-01",
        timestamps_map: Mapping[str, Sequence[Any]] | None = None,
        as_of: datetime | None = None,
    ) -> CorrelationMatrixReport:
        """Compute Pearson and Spearman correlation matrices and effective independent trials."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()
        limitations: list[str] = []

        keys = sorted(series_map.keys())
        m = len(keys)

        if m == 0:
            return cls._empty_report(matrix_id, now_iso)

        if m == 1:
            k = keys[0]
            n_obs = len(series_map[k])
            return CorrelationMatrixReport(
                matrix_id=matrix_id,
                series_ids=(k,),
                dimension=1,
                pearson_matrix=((1.0,),),
                spearman_matrix=((1.0,),),
                pairwise_counts=((n_obs,),),
                average_correlation=1.0,
                effective_trials_frobenius=1.0,
                effective_trials_average_corr=1.0,
                eigenvalues=(1.0,),
                is_positive_semidefinite=True,
                condition_number=1.0,
                matrix_fingerprint=hashlib.sha256(b"SINGLE_TRIAL").hexdigest(),
                limitations=("SINGLE_SERIES: only one strategy evaluated in family",),
                evaluated_at=now_iso,
            )

        # Prepare aligned data frame
        aligned_df = None
        if timestamps_map is not None and all(k in timestamps_map for k in keys):
            # Align by timestamps
            dfs = []
            for k in keys:
                ts = pd.to_datetime(timestamps_map[k], utc=True, errors="coerce")
                s = pd.Series(series_map[k], index=ts, name=k)
                # Remove duplicate timestamps by averaging
                s = s.groupby(s.index).mean()
                dfs.append(s)
            aligned_df = pd.concat(dfs, axis=1, join="inner")
            if len(aligned_df) < 5:
                limitations.append(
                    f"INSUFFICIENT_TIMESTAMP_OVERLAP: inner join on timestamps yielded only {len(aligned_df)} rows. "
                    "Falling back to sequential length alignment."
                )
                aligned_df = None

        if aligned_df is None:
            # Align by common minimum sequential length
            min_len = min(len(series_map[k]) for k in keys)
            if min_len < 2:
                limitations.append("VERY_SHORT_SERIES: series have fewer than 2 observations.")
            data_dict = {k: list(series_map[k])[:min_len] for k in keys}
            aligned_df = pd.DataFrame(data_dict)
            limitations.append(
                f"SEQUENTIAL_ALIGNMENT: series aligned sequentially to common minimum length {min_len}. "
                "Assumes equal-spaced trade intervals."
            )

        pearson_mat = np.eye(m, dtype=float)
        spearman_mat = np.eye(m, dtype=float)
        counts_mat = np.zeros((m, m), dtype=int)

        off_diag_corrs: list[float] = []

        for i in range(m):
            k_i = keys[i]
            col_i = aligned_df[k_i].to_numpy(dtype=float)
            var_i = float(np.var(col_i))

            for j in range(m):
                k_j = keys[j]
                col_j = aligned_df[k_j].to_numpy(dtype=float)
                var_j = float(np.var(col_j))

                # Clean non-finite
                mask = np.isfinite(col_i) & np.isfinite(col_j)
                c_i = col_i[mask]
                c_j = col_j[mask]
                n_pair = len(c_i)
                counts_mat[i, j] = n_pair

                if i == j:
                    pearson_mat[i, j] = 1.0
                    spearman_mat[i, j] = 1.0
                elif n_pair >= 2 and var_i > 1e-12 and var_j > 1e-12:
                    p_r, _ = stats.pearsonr(c_i, c_j)
                    s_r, _ = stats.spearmanr(c_i, c_j)
                    p_val = float(np.clip(p_r if math.isfinite(p_r) else 0.0, -1.0, 1.0))
                    s_val = float(np.clip(s_r if math.isfinite(s_r) else 0.0, -1.0, 1.0))
                    pearson_mat[i, j] = p_val
                    spearman_mat[i, j] = s_val
                    if i < j:
                        off_diag_corrs.append(p_val)
                else:
                    pearson_mat[i, j] = 0.0
                    spearman_mat[i, j] = 0.0
                    if i < j:
                        off_diag_corrs.append(0.0)

        # Average off-diagonal correlation
        avg_corr = float(np.mean(off_diag_corrs)) if off_diag_corrs else 0.0

        # Frobenius effective rank: M^2 / ||C||_F^2
        frob_sq = float(np.sum(pearson_mat ** 2))
        if frob_sq > 0:
            eff_m_frob = float((m ** 2) / frob_sq)
            eff_m_frob = max(1.0, min(float(m), eff_m_frob))
        else:
            eff_m_frob = float(m)

        # Average correlation effective trials: M / (1 + (M - 1) * avg_corr)
        if avg_corr >= 0:
            denom_ac = 1.0 + (m - 1.0) * avg_corr
            eff_m_ac = float(m / denom_ac) if denom_ac > 0 else 1.0
            eff_m_ac = max(1.0, min(float(m), eff_m_ac))
        else:
            eff_m_ac = float(m)  # Negative correlations preserve maximum trial diversification

        # Eigenvalues and conditioning
        try:
            eigs = np.linalg.eigvalsh(pearson_mat)
            eigs_sorted = np.sort(eigs)[::-1]
            eigs_list = [round(float(e), 4) for e in eigs_sorted]
            min_eig = float(np.min(eigs))
            max_eig = float(np.max(eigs))
            is_psd = bool(min_eig >= -1e-6)
            cond = float(max_eig / max(1e-12, min_eig)) if min_eig > 0 else float("inf")
        except Exception:
            eigs_list = [1.0] * m
            is_psd = False
            cond = float("inf")

        fp_payload = {
            "series": keys,
            "pearson": [[round(float(v), 4) for v in row] for row in pearson_mat],
            "eff_m": round(eff_m_frob, 4),
        }
        matrix_fp = hashlib.sha256(json.dumps(fp_payload, sort_keys=True).encode("utf-8")).hexdigest()

        return CorrelationMatrixReport(
            matrix_id=matrix_id,
            series_ids=tuple(keys),
            dimension=m,
            pearson_matrix=tuple(tuple(round(float(v), 4) for v in row) for row in pearson_mat),
            spearman_matrix=tuple(tuple(round(float(v), 4) for v in row) for row in spearman_mat),
            pairwise_counts=tuple(tuple(int(v) for v in row) for row in counts_mat),
            average_correlation=round(avg_corr, 4),
            effective_trials_frobenius=round(eff_m_frob, 2),
            effective_trials_average_corr=round(eff_m_ac, 2),
            eigenvalues=tuple(eigs_list),
            is_positive_semidefinite=is_psd,
            condition_number=round(cond, 2) if math.isfinite(cond) else 9999.0,
            matrix_fingerprint=matrix_fp,
            limitations=tuple(limitations),
            evaluated_at=now_iso,
        )

    @classmethod
    def _empty_report(cls, matrix_id: str, evaluated_at: str) -> CorrelationMatrixReport:
        return CorrelationMatrixReport(
            matrix_id=matrix_id,
            series_ids=(),
            dimension=0,
            pearson_matrix=(),
            spearman_matrix=(),
            pairwise_counts=(),
            average_correlation=0.0,
            effective_trials_frobenius=0.0,
            effective_trials_average_corr=0.0,
            eigenvalues=(),
            is_positive_semidefinite=True,
            condition_number=1.0,
            matrix_fingerprint=hashlib.sha256(b"EMPTY_CORRELATION").hexdigest(),
            limitations=("EMPTY_SERIES: no return series provided for correlation analysis",),
            evaluated_at=evaluated_at,
        )

