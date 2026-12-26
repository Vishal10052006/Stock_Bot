"""Phase 13 leakage-audit helpers for frozen trading datasets."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

import numpy as np
import pandas as pd

from market.indicators.engine import (
    DECISION_WARMUP_TOLERANCE,
    FEATURE_WARMUP_REQUIREMENTS,
    FULL_CONVERGENCE_WARMUP_TOLERANCE,
    MIN_BOOTSTRAP_SESSIONS_5M,
    RECOMMENDED_BOOTSTRAP_SESSIONS_5M,
    warmup_bars_required,
)

_FORBIDDEN_NON_LABEL_PATTERNS = (
    "future", "forward", "outcome", "next_return", "target_timestamp", "exit_timestamp",
)

@dataclass(frozen=True, slots=True)
class LeakageAuditCheck:
    name: str
    passed: bool
    detail: str

@dataclass(frozen=True, slots=True)
class LeakageAuditReport:
    checks: tuple[LeakageAuditCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def failed_checks(self) -> tuple[str, ...]:
        return tuple(check.name for check in self.checks if not check.passed)

def audit_training_dataset(
    data: pd.DataFrame,
    *,
    feature_columns: tuple[str, ...],
    label_column: str = "label",
    timestamp_column: str = "timestamp",
    symbol_column: str = "symbol",
    available_at_column: str | None = None,
    allowed_missing_features: frozenset[str] = frozenset(),
) -> LeakageAuditReport:
    """Audit the frozen supervised dataset before OOS/model evaluation.

    Raw feature missingness is rejected by default. Callers may explicitly
    allow conditionally available features whose missingness is part of the
    frozen feature contract; those values must still be resolved by the
    leakage-safe preprocessing pipeline before model fitting/evaluation.
    """
    checks: list[LeakageAuditCheck] = []
    checks.append(LeakageAuditCheck("dataframe", isinstance(data, pd.DataFrame), "Input must be a pandas DataFrame."))
    if not isinstance(data, pd.DataFrame):
        return LeakageAuditReport(tuple(checks))

    required = {timestamp_column, symbol_column, label_column, *feature_columns}
    missing = sorted(required.difference(data.columns))
    checks.append(LeakageAuditCheck("required_schema", not missing, f"Missing required columns: {missing}"))
    if missing:
        return LeakageAuditReport(tuple(checks))

    timestamps = pd.to_datetime(data[timestamp_column], utc=True, errors="coerce")
    checks.append(LeakageAuditCheck("timestamps_valid", not timestamps.isna().any(), "All decision timestamps must be valid and timezone-normalizable."))

    duplicate = data.duplicated(subset=[symbol_column, timestamp_column]).any()
    checks.append(LeakageAuditCheck("unique_decision_rows", not bool(duplicate), "Each symbol/decision-timestamp pair must be unique."))

    if not timestamps.isna().any():
        ordered = data.assign(__ts=timestamps).sort_values([symbol_column, "__ts"], kind="stable")
        monotonic = all(group["__ts"].is_monotonic_increasing for _, group in ordered.groupby(symbol_column, sort=False))
    else:
        monotonic = False
    checks.append(LeakageAuditCheck("per_symbol_chronology", monotonic, "Decision rows must be chronological within each symbol."))

    bad_feature_names = [column for column in feature_columns if any(token in column.lower() for token in _FORBIDDEN_NON_LABEL_PATTERNS)]
    checks.append(LeakageAuditCheck("feature_name_screen", not bad_feature_names, f"Future-looking feature names: {bad_feature_names}"))

    suspicious_dataset_columns = [
        column for column in data.columns
        if column != label_column
        and column not in {timestamp_column, symbol_column, available_at_column}
        and any(token in column.lower() for token in _FORBIDDEN_NON_LABEL_PATTERNS)
    ]
    checks.append(LeakageAuditCheck("dataset_future_field_screen", not suspicious_dataset_columns, f"Forbidden future-looking dataset fields: {suspicious_dataset_columns}"))

    unknown_allowed_missing = sorted(
        set(allowed_missing_features).difference(feature_columns)
    )
    checks.append(
        LeakageAuditCheck(
            "allowed_missing_feature_schema",
            not unknown_allowed_missing,
            "Allowed missing features must be members of feature_columns: "
            f"{unknown_allowed_missing}",
        )
    )

    numeric = True
    invalid_features: list[str] = []
    for column in feature_columns:
        if not pd.api.types.is_numeric_dtype(data[column]):
            numeric = False
            invalid_features.append(column)
            continue

        series = pd.to_numeric(data[column], errors="coerce")
        has_infinite = series.isin([float("inf"), float("-inf")]).any()
        has_missing = series.isna().any()

        if has_infinite or (has_missing and column not in allowed_missing_features):
            invalid_features.append(column)

    checks.append(
        LeakageAuditCheck(
            "numeric_finite_features",
            numeric and not invalid_features,
            "Non-numeric, infinite, or unexpected-missing features: "
            f"{invalid_features}",
        )
    )

    checks.append(LeakageAuditCheck("label_excluded_from_features", label_column not in feature_columns, "The research label must never be a model feature."))

    if available_at_column is not None:
        present = available_at_column in data.columns
        checks.append(LeakageAuditCheck("availability_timestamp_present", present, f"Availability column {available_at_column!r} must exist."))
        if present and not timestamps.isna().any():
            available = pd.to_datetime(data[available_at_column], utc=True, errors="coerce")
            valid = not available.isna().any() and bool((available <= timestamps).all())
            checks.append(LeakageAuditCheck("availability_before_decision", valid, "Every feature availability timestamp must be <= decision time."))

    return LeakageAuditReport(tuple(checks))

def audit_future_perturbation_invariance(
    baseline: pd.DataFrame,
    perturbed: pd.DataFrame,
    *,
    cutoff_timestamp: str | pd.Timestamp,
    compare_columns: Iterable[str],
    timestamp_column: str = "timestamp",
    symbol_column: str = "symbol",
) -> LeakageAuditCheck:
    """Verify that changing future input cannot alter earlier observations."""
    cutoff = pd.Timestamp(cutoff_timestamp)
    if cutoff.tzinfo is None:
        cutoff = cutoff.tz_localize("UTC")
    else:
        cutoff = cutoff.tz_convert("UTC")

    left = baseline.copy()
    right = perturbed.copy()
    left[timestamp_column] = pd.to_datetime(left[timestamp_column], utc=True)
    right[timestamp_column] = pd.to_datetime(right[timestamp_column], utc=True)
    key = [symbol_column, timestamp_column]
    compare = list(compare_columns)
    left = left[left[timestamp_column] <= cutoff].set_index(key).sort_index()
    right = right[right[timestamp_column] <= cutoff].set_index(key).sort_index()
    if not left.index.equals(right.index):
        return LeakageAuditCheck("future_perturbation_invariance", False, "Baseline and perturbed datasets do not contain the same pre-cutoff decision rows.")
    equal = left[compare].equals(right[compare])
    detail = "Pre-cutoff outputs are unchanged after future-only input perturbation." if equal else "Future-only input perturbation changed pre-cutoff outputs."
    return LeakageAuditCheck("future_perturbation_invariance", equal, detail)


def audit_feature_prefix_invariance(
    feature_fn: Callable[[pd.DataFrame], pd.DataFrame],
    data: pd.DataFrame,
    *,
    feature_columns: Iterable[str] | None = None,
    cut_indices: Iterable[int] | None = None,
    n_cuts: int = 20,
    seed: int = 42,
    rtol: float = 1e-9,
    atol: float = 1e-12,
) -> LeakageAuditCheck:
    """Check prefix invariance across >= n_cuts truncation indices:
        feature_fn(data[:t+1]).iloc[-1] == feature_fn(data).iloc[t]
    """
    if len(data) < 2:
        return LeakageAuditCheck("prefix_invariance", True, "Series length < 2; skipped.")

    full_out = feature_fn(data.copy())
    if feature_columns is None:
        base_cols = set(data.columns)
        cols = [c for c in full_out.columns if c not in base_cols]
        if not cols:
            cols = list(full_out.columns)
    else:
        cols = list(feature_columns)

    if cut_indices is not None:
        cuts = sorted({int(i) for i in cut_indices if 0 <= int(i) < len(data)})
    else:
        rng = np.random.default_rng(seed)
        k = min(len(data), max(1, int(n_cuts)))
        cuts = sorted(int(i) for i in rng.choice(len(data), size=k, replace=False))

    violations: list[str] = []
    for t in cuts:
        pref_out = feature_fn(data.iloc[: t + 1].copy().reset_index(drop=True))
        for col in cols:
            v_full = full_out[col].iloc[t]
            v_pref = pref_out[col].iloc[-1]
            full_na = pd.isna(v_full)
            pref_na = pd.isna(v_pref)
            if full_na and pref_na:
                continue
            if full_na != pref_na:
                violations.append(f"{col}@t={t}: full={v_full!r} vs prefix={v_pref!r}")
                continue
            if isinstance(v_full, (bool, np.bool_)) or isinstance(v_pref, (bool, np.bool_)):
                if bool(v_full) != bool(v_pref):
                    violations.append(f"{col}@t={t}: {v_full!r} != {v_pref!r}")
            elif isinstance(v_full, (int, float, np.number)):
                if not np.isclose(float(v_full), float(v_pref), rtol=rtol, atol=atol):
                    violations.append(f"{col}@t={t}: {v_full!r} != {v_pref!r}")
            elif v_full != v_pref:
                violations.append(f"{col}@t={t}: {v_full!r} != {v_pref!r}")

    passed = len(violations) == 0
    detail = (
        f"All {len(cols)} feature column(s) prefix-invariant across {len(cuts)} cuts (rtol={rtol})."
        if passed
        else f"Found {len(violations)} lookahead violation(s): {violations[:5]}"
    )
    return LeakageAuditCheck("prefix_invariance", passed, detail)


def audit_feature_warmup_convergence(
    feature_fn: Callable[[pd.DataFrame], pd.DataFrame],
    data: pd.DataFrame,
    *,
    history_lengths: Sequence[int] | Iterable[int],
    feature_columns: Iterable[str] | None = None,
) -> dict[int, dict[str, float]]:
    """Measure final-bar relative error per feature as lookback history grows (N, 2N, 5N)."""
    ref_out = feature_fn(data.copy())
    if feature_columns is None:
        base_cols = set(data.columns)
        cols = [c for c in ref_out.columns if c not in base_cols]
    else:
        cols = list(feature_columns)

    errors_by_len: dict[int, dict[str, float]] = {}
    n_total = len(data)
    for hist_len in sorted({int(h) for h in history_lengths if 1 <= int(h) <= n_total}):
        sub_out = feature_fn(data.iloc[-hist_len:].copy().reset_index(drop=True))
        col_errs: dict[str, float] = {}
        for col in cols:
            v_ref = ref_out[col].iloc[-1]
            v_sub = sub_out[col].iloc[-1]
            if pd.isna(v_ref) and pd.isna(v_sub):
                col_errs[col] = 0.0
            elif pd.isna(v_ref) != pd.isna(v_sub):
                col_errs[col] = float("inf")
            elif isinstance(v_ref, (bool, np.bool_)):
                col_errs[col] = 0.0 if bool(v_ref) == bool(v_sub) else 1.0
            else:
                denom = max(1e-12, abs(float(v_ref)))
                col_errs[col] = abs(float(v_ref) - float(v_sub)) / denom
        errors_by_len[hist_len] = col_errs
    return errors_by_len


def leaky_negative_control_shift(df: pd.DataFrame) -> pd.DataFrame:
    """Deliberately leaky feature using future close shift(-1) (negative control)."""
    out = df.copy()
    out["leaky_future_close"] = out["close"].shift(-1)
    return out


def leaky_negative_control_centered_rolling(df: pd.DataFrame) -> pd.DataFrame:
    """Deliberately leaky feature using rolling(center=True) (negative control)."""
    out = df.copy()
    out["leaky_centered_ma"] = out["close"].rolling(window=5, center=True, min_periods=1).mean()
    return out


def leaky_negative_control_full_sample_zscore(df: pd.DataFrame) -> pd.DataFrame:
    """Deliberately leaky feature normalizing by full-sample mean/std (negative control)."""
    out = df.copy()
    mu = float(out["close"].mean())
    sigma = float(out["close"].std(ddof=0)) or 1.0
    out["leaky_full_zscore"] = (out["close"] - mu) / sigma
    return out
