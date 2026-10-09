"""Deterministic Market Bot evaluation and causal-validation utilities."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import pandas as pd


@dataclass(frozen=True, slots=True)
class RegimeEvaluation:
    observations: int
    usable_observations: int
    transition_count: int
    transition_rate: float
    regime_persistence: float
    completeness: float


@dataclass(frozen=True, slots=True)
class FeatureAvailabilityAudit:
    """Evidence that declared feature values were available by decision time.

    This validates supplied availability timestamps only. It does not prove the
    timestamps are truthful or that feature values were constructed without
    leakage; upstream provenance and causal tests remain necessary.
    """

    decision_timestamp_column: str
    audited_features: tuple[str, ...]
    observations: int
    checked_values: int


def evaluate_regimes(regime_frame: pd.DataFrame) -> RegimeEvaluation:
    required = {"timestamp", "regime"}
    missing = required.difference(regime_frame.columns)
    if missing:
        raise ValueError(f"missing: {sorted(missing)}")
    frame = regime_frame.sort_values("timestamp").copy()
    usable = frame["regime"].notna()
    n = int(usable.sum())
    if n == 0:
        return RegimeEvaluation(len(frame), 0, 0, 0.0, 0.0, 0.0)
    seq = frame.loc[usable, "regime"]
    transition_count = int(seq.ne(seq.shift(1)).sum() - 1)
    transition_count = max(0, transition_count)
    rate = transition_count / max(n - 1, 1)
    return RegimeEvaluation(
        len(frame), n, transition_count, rate, 1.0 - rate,
        n / len(frame) if len(frame) else 0.0,
    )


def leakage_check(features: pd.DataFrame, timestamp: str = "timestamp") -> None:
    """Check timestamp structure only; this is not proof of leakage absence.

    Chronological, duplicate-free timestamps cannot establish when each feature
    value actually became available. Use audit_feature_availability with explicit
    per-feature availability metadata for that separate check.
    """
    if timestamp not in features.columns:
        raise ValueError("timestamp column required")
    ts = pd.to_datetime(features[timestamp], utc=True, errors="coerce")
    if ts.isna().any():
        raise ValueError("timestamps contain invalid or missing values")
    if not ts.is_monotonic_increasing:
        raise ValueError("timestamps must be ordered")
    if ts.duplicated().any():
        raise ValueError("duplicate timestamps detected")
    if len(features) != len(ts):
        raise ValueError("feature index mismatch")


def audit_feature_availability(
    features: pd.DataFrame,
    *,
    availability_columns: Mapping[str, str],
    decision_timestamp: str = "timestamp",
) -> FeatureAvailabilityAudit:
    """Fail closed unless each declared feature was available by decision time.

    availability_columns maps each feature name to a column containing that
    feature's actual point-in-time availability timestamp. Missing mappings or
    columns, invalid timestamps, and post-decision availability are rejected.
    This cannot independently verify source metadata or feature construction.
    """
    if not isinstance(features, pd.DataFrame):
        raise TypeError("features must be a pandas DataFrame")
    if not availability_columns:
        raise ValueError("explicit per-feature availability_columns are required")
    if decision_timestamp not in features.columns:
        raise ValueError(f"decision timestamp column required: {decision_timestamp}")

    decision_times = pd.to_datetime(
        features[decision_timestamp], utc=True, errors="coerce"
    )
    if decision_times.isna().any():
        raise ValueError("decision timestamps contain invalid or missing values")

    audited_features = tuple(sorted(availability_columns))
    checked_values = 0
    for feature in audited_features:
        availability_column = availability_columns[feature]
        if feature not in features.columns:
            raise ValueError(f"feature column missing: {feature}")
        if availability_column not in features.columns:
            raise ValueError(
                f"availability column missing for {feature}: {availability_column}"
            )
        available_times = pd.to_datetime(
            features[availability_column], utc=True, errors="coerce"
        )
        if available_times.isna().any():
            raise ValueError(
                f"availability timestamps invalid or missing for feature: {feature}"
            )
        future = available_times > decision_times
        if future.any():
            row_labels = features.index[future].tolist()
            raise ValueError(
                f"feature {feature} unavailable at decision time for rows: {row_labels}"
            )
        checked_values += int(features[feature].notna().sum())

    return FeatureAvailabilityAudit(
        decision_timestamp_column=decision_timestamp,
        audited_features=audited_features,
        observations=len(features),
        checked_values=checked_values,
    )


def deterministic_replay(first: pd.DataFrame, second: pd.DataFrame) -> bool:
    return first.reset_index(drop=True).equals(second.reset_index(drop=True))
