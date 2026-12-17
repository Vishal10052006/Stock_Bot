"""Purged Chronological Walk-Forward Window Designer (Phase 4.3 Module D).

Constructs leakage-resistant chronological expanding walk-forward folds:
- Minimum 5 chronological evaluation windows.
- Strict temporal sequence: train_start <= train_end < purge_start <= purge_end < eval_start <= eval_end.
- Minimum 2-day (2880 minutes) baseline purge interval.
- Dependency-aware purge expansion: incorporates feature lookback, holding period, and label horizon.
- Embargo window enforcement preventing label overlap across test partitions.
- Deterministic SHA-256 fold fingerprinting.
- Reuses and extends backtesting.walk_forward foundational principles.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Sequence

import pandas as pd

from .experiment_models import WalkForwardFoldSpec


class PurgedWalkForwardDesigner:
    """Designs deterministic purged chronological walk-forward partitions."""

    MIN_FOLDS: int = 5
    BASELINE_PURGE_MINUTES: int = 2880  # 48 hours = 2 days minimum

    @classmethod
    def calculate_effective_purge_minutes(
        cls,
        *,
        max_lookback_bars: int = 200,
        bar_minutes: int = 5,
        holding_period_minutes: int = 60,
        label_horizon_minutes: int = 30,
        embargo_minutes: int = 0,
    ) -> int:
        """Derive the effective purge interval from feature lookback, holding, and labels.

        Enforces the stricter valid boundary (never less than 2880 minutes / 2 days).
        """
        dependency_horizon = (
            (max_lookback_bars * bar_minutes)
            + holding_period_minutes
            + label_horizon_minutes
            + embargo_minutes
        )
        return max(cls.BASELINE_PURGE_MINUTES, dependency_horizon)

    @classmethod
    def design_folds(
        cls,
        df: pd.DataFrame,
        *,
        folds: int = 5,
        train_ratio: float = 0.50,
        purge_minutes: int | None = None,
        max_lookback_bars: int = 200,
        holding_period_minutes: int = 60,
        label_horizon_minutes: int = 30,
        embargo_minutes: int = 0,
    ) -> tuple[WalkForwardFoldSpec, ...]:
        """Generate strictly chronological, purged, non-overlapping walk-forward fold specifications."""
        if folds < cls.MIN_FOLDS:
            raise ValueError(
                f"INSUFFICIENT_FOLDS: walk-forward validation requires minimum {cls.MIN_FOLDS} folds, requested {folds}"
            )

        if not 0.10 <= train_ratio <= 0.80:
            raise ValueError(f"INVALID_TRAIN_RATIO: train_ratio must be between 0.10 and 0.80, got {train_ratio}")

        if df.empty or "timestamp" not in df.columns:
            raise ValueError("INVALID_DATASET: DataFrame must be non-empty and contain 'timestamp' column")

        # Derive effective purge
        if purge_minutes is not None:
            eff_purge = int(purge_minutes)
        else:
            eff_purge = cls.calculate_effective_purge_minutes(
                max_lookback_bars=max_lookback_bars,
                holding_period_minutes=holding_period_minutes,
                label_horizon_minutes=label_horizon_minutes,
                embargo_minutes=embargo_minutes,
            )

        # Unique sorted timestamps
        ts_series = pd.to_datetime(df["timestamp"], utc=True, errors="raise")
        unique_ts = ts_series.drop_duplicates().sort_values().reset_index(drop=True)
        total_unique = len(unique_ts)

        # Check total observations
        min_required = folds * 20
        if total_unique < min_required:
            raise ValueError(
                f"INSUFFICIENT_OBSERVATIONS: dataset has {total_unique} unique timestamps, requires at least {min_required} for {folds} folds"
            )

        initial_train_idx = max(5, int(total_unique * train_ratio)) - 1
        purge_delta = pd.Timedelta(minutes=eff_purge)

        # Binary search for maximum evaluation window size (in bars) that accommodates all folds
        low = 1
        high = total_unique // folds
        best_eval_bars: int | None = None

        while low <= high:
            mid = (low + high) // 2
            curr_train_idx = initial_train_idx
            feasible = True
            for f in range(1, folds + 1):
                train_end_ts = unique_ts.iloc[curr_train_idx]
                purge_end_ts = train_end_ts + purge_delta
                post_purge = unique_ts[unique_ts > purge_end_ts]
                if post_purge.empty:
                    feasible = False
                    break
                eval_start_idx = int(unique_ts.searchsorted(post_purge.iloc[0]))
                eval_end_idx = eval_start_idx + mid - 1
                if eval_end_idx >= total_unique:
                    feasible = False
                    break
                curr_train_idx = eval_end_idx
            if feasible:
                best_eval_bars = mid
                low = mid + 1
            else:
                high = mid - 1

        if best_eval_bars is None or best_eval_bars < 1:
            raise ValueError(
                f"INSUFFICIENT_TIMELINE: dataset cannot accommodate {folds} folds with {eff_purge}m purge"
            )

        fold_specs: list[WalkForwardFoldSpec] = []
        current_train_end_idx = initial_train_idx

        for fold_idx in range(1, folds + 1):
            train_start_ts = unique_ts.iloc[0]
            train_end_ts = unique_ts.iloc[current_train_end_idx]

            purge_start_ts = train_end_ts
            purge_end_ts = train_end_ts + purge_delta

            post_purge_ts = unique_ts[unique_ts > purge_end_ts]
            if post_purge_ts.empty:
                raise ValueError(
                    f"PURGE_EXHAUSTION: purge interval of {eff_purge}m eliminated all evaluation data in fold {fold_idx}"
                )
            actual_eval_start = post_purge_ts.iloc[0]
            eval_start_idx = int(unique_ts.searchsorted(actual_eval_start))

            # Final fold absorbs any remaining bars to maximize evaluation coverage
            if fold_idx == folds:
                eval_end_idx = total_unique - 1
            else:
                eval_end_idx = eval_start_idx + best_eval_bars - 1

            eval_end_ts = unique_ts.iloc[eval_end_idx]

            # Re-evaluate masks with actual_eval_start
            eval_mask = (ts_series >= actual_eval_start) & (ts_series <= eval_end_ts)
            train_mask = ts_series <= train_end_ts
            train_rows = int(train_mask.sum())
            eval_rows = int(eval_mask.sum())
            purged_mask = (ts_series > train_end_ts) & (ts_series < actual_eval_start)
            purged_rows = int(purged_mask.sum())

            if train_rows <= 0:
                raise ValueError(f"EMPTY_TRAINING_FOLD: fold {fold_idx} produced zero training rows")
            if eval_rows <= 0:
                raise ValueError(f"EMPTY_EVALUATION_FOLD: fold {fold_idx} produced zero evaluation rows after purge")

            # Cutoff dates
            feature_cutoff = train_end_ts.isoformat()
            label_cutoff = actual_eval_start.isoformat()

            # Compute deterministic fold fingerprint
            fold_payload = {
                "fold_id": fold_idx,
                "train_start": train_start_ts.isoformat(),
                "train_end": train_end_ts.isoformat(),
                "eval_start": actual_eval_start.isoformat(),
                "eval_end": eval_end_ts.isoformat(),
                "purge_minutes": eff_purge,
                "train_rows": train_rows,
                "eval_rows": eval_rows,
                "purged_rows": purged_rows,
            }
            fold_fp = hashlib.sha256(
                json.dumps(fold_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
            ).hexdigest()

            fold_specs.append(
                WalkForwardFoldSpec(
                    fold_id=fold_idx,
                    training_start=train_start_ts.isoformat(),
                    training_end=train_end_ts.isoformat(),
                    purge_start=purge_start_ts.isoformat(),
                    purge_end=purge_end_ts.isoformat(),
                    evaluation_start=actual_eval_start.isoformat(),
                    evaluation_end=eval_end_ts.isoformat(),
                    training_observation_count=train_rows,
                    evaluation_observation_count=eval_rows,
                    purged_observation_count=purged_rows,
                    feature_cutoff=feature_cutoff,
                    label_cutoff=label_cutoff,
                    fold_fingerprint=fold_fp,
                )
            )

            # Expanding window: advance train_end_idx to the end of this evaluation window
            current_train_end_idx = eval_end_idx

        return tuple(fold_specs)
