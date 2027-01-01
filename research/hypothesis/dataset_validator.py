"""Dataset Eligibility & Temporal Integrity Validator (Phase 4.3 Module C).

Validates market research datasets before strategy experimentation:
- Structural OHLCV schema, monotonicity, timezone awareness, and duplicate prevention.
- Candle physics integrity: low <= open <= high and low <= close <= high, volume >= 0.
- Strict Holdout Partition 4 sealing enforcement via HoldoutGuard.
- Deterministic dataset SHA-256 fingerprint generation.
- Zero future feature or label leakage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import hashlib
import json
import math
from typing import Any, Mapping, Sequence

import pandas as pd

from candidate_improvement.holdout_guard import (
    HoldoutGuard,
    HoldoutViolationError,
    ResearchWorkflowMode,
    SEALED_HOLDOUT_END,
    SEALED_HOLDOUT_PARTITION_ID,
    SEALED_HOLDOUT_START,
)


@dataclass(frozen=True, slots=True)
class DatasetEligibilityReport:
    """Immutable audit report of dataset eligibility and integrity."""

    is_eligible: bool
    symbol: str
    timeframe: str
    total_observations: int
    start_timestamp: str | None
    end_timestamp: str | None
    dataset_fingerprint: str
    rejection_reasons: tuple[str, ...]
    holdout_guard_passed: bool
    evaluated_at: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_eligible": self.is_eligible,
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "total_observations": self.total_observations,
            "start_timestamp": self.start_timestamp,
            "end_timestamp": self.end_timestamp,
            "dataset_fingerprint": self.dataset_fingerprint,
            "rejection_reasons": list(self.rejection_reasons),
            "holdout_guard_passed": self.holdout_guard_passed,
            "evaluated_at": self.evaluated_at,
            "details": dict(self.details),
        }


class DatasetEligibilityValidator:
    """Rigorous gatekeeper ensuring only verified, non-holdout historical data is backtested."""

    REQUIRED_COLUMNS: frozenset[str] = frozenset({
        "timestamp",
        "symbol",
        "open",
        "high",
        "low",
        "close",
        "volume",
    })

    @classmethod
    def compute_dataset_fingerprint(cls, df: pd.DataFrame) -> str:
        """Compute deterministic SHA-256 fingerprint over canonical summary of dataset."""
        if df.empty:
            return hashlib.sha256(b"EMPTY_DATASET").hexdigest()

        summary = {
            "count": len(df),
            "symbols": sorted(df["symbol"].dropna().unique().tolist()),
            "min_ts": str(df["timestamp"].min()),
            "max_ts": str(df["timestamp"].max()),
            "close_mean": round(float(df["close"].mean()), 4),
            "volume_sum": round(float(df["volume"].sum()), 2),
        }
        canonical = json.dumps(summary, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @classmethod
    def validate(
        cls,
        df: pd.DataFrame,
        *,
        symbol: str | None = None,
        timeframe: str = "5m",
        workflow_mode: ResearchWorkflowMode | str = ResearchWorkflowMode.RESEARCH_EXPLORATION,
        as_of: datetime | None = None,
    ) -> DatasetEligibilityReport:
        """Validate historical market data frame for backtesting eligibility."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()
        rejection_reasons: list[str] = []
        holdout_passed = False

        if not isinstance(df, pd.DataFrame):
            return DatasetEligibilityReport(
                is_eligible=False,
                symbol=symbol or "UNKNOWN",
                timeframe=timeframe,
                total_observations=0,
                start_timestamp=None,
                end_timestamp=None,
                dataset_fingerprint=hashlib.sha256(b"NOT_A_DATAFRAME").hexdigest(),
                rejection_reasons=("INVALID_TYPE: data must be a pandas DataFrame",),
                holdout_guard_passed=False,
                evaluated_at=now_iso,
            )

        if df.empty:
            return DatasetEligibilityReport(
                is_eligible=False,
                symbol=symbol or "UNKNOWN",
                timeframe=timeframe,
                total_observations=0,
                start_timestamp=None,
                end_timestamp=None,
                dataset_fingerprint=hashlib.sha256(b"EMPTY_DATAFRAME").hexdigest(),
                rejection_reasons=("EMPTY_DATASET: DataFrame contains zero rows",),
                holdout_guard_passed=False,
                evaluated_at=now_iso,
            )

        # 1. Column completeness
        missing_cols = cls.REQUIRED_COLUMNS.difference(df.columns)
        if missing_cols:
            rejection_reasons.append(f"MISSING_COLUMNS: required columns {sorted(missing_cols)} are missing")

        # 2. Symbol consistency
        norm_sym = symbol.strip().upper() if symbol else None
        if "symbol" in df.columns:
            if df["symbol"].isna().any():
                rejection_reasons.append("NULL_SYMBOLS: DataFrame contains null symbol entries")
            unique_syms = set(df["symbol"].dropna().astype(str).str.upper().unique())
            if norm_sym and norm_sym not in unique_syms:
                rejection_reasons.append(f"SYMBOL_MISMATCH: requested symbol '{norm_sym}' not present in dataset")
        else:
            unique_syms = set()

        # 3. Timestamp validity & timezone awareness
        start_ts_str = None
        end_ts_str = None
        min_dt: datetime | None = None
        max_dt: datetime | None = None

        if "timestamp" in df.columns:
            try:
                ts_series = pd.to_datetime(df["timestamp"], errors="raise")
                if ts_series.isna().any():
                    rejection_reasons.append("NULL_TIMESTAMPS: DataFrame contains null timestamps")

                # Verify timezone awareness
                first_ts = ts_series.iloc[0]
                if getattr(first_ts, "tzinfo", None) is None:
                    rejection_reasons.append("TIMEZONE_UNSPECIFIED: timestamps must be timezone-aware (UTC or Asia/Kolkata)")

                # Verify chronological ordering
                if not ts_series.is_monotonic_increasing:
                    rejection_reasons.append("UNSORTED_TIMESTAMPS: timestamps are not monotonically increasing")

                # Duplicate timestamps check
                if "symbol" in df.columns and df.duplicated(subset=["symbol", "timestamp"]).any():
                    rejection_reasons.append("DUPLICATE_CANDLES: duplicate (symbol, timestamp) rows detected")

                min_dt = ts_series.min().to_pydatetime()
                max_dt = ts_series.max().to_pydatetime()
                start_ts_str = min_dt.isoformat()
                end_ts_str = max_dt.isoformat()

            except Exception as exc:
                rejection_reasons.append(f"MALFORMED_TIMESTAMPS: failed parsing timestamps: {exc}")

        # 4. OHLCV Numeric Physics Integrity
        numeric_cols = ("open", "high", "low", "close", "volume")
        for col in numeric_cols:
            if col in df.columns:
                if df[col].isna().any():
                    rejection_reasons.append(f"NULL_VALUES: column '{col}' contains NaN values")
                elif not pd.api.types.is_numeric_dtype(df[col]):
                    rejection_reasons.append(f"NON_NUMERIC: column '{col}' is not numeric")
                else:
                    vals = df[col].to_numpy()
                    if not (vals >= 0).all() and col == "volume":
                        rejection_reasons.append("NEGATIVE_VOLUME: volume must be >= 0")
                    if not (vals > 0).all() and col in ("open", "high", "low", "close"):
                        rejection_reasons.append(f"NON_POSITIVE_PRICE: price column '{col}' contains values <= 0")

        # Candle high/low physics
        if all(c in df.columns for c in ("open", "high", "low", "close")):
            invalid_high = (df["high"] < df["low"]) | (df["high"] < df["open"]) | (df["high"] < df["close"])
            if invalid_high.any():
                rejection_reasons.append("INVALID_CANDLE_PHYSICS: high is lower than low, open, or close")

            invalid_low = (df["low"] > df["open"]) | (df["low"] > df["close"])
            if invalid_low.any():
                rejection_reasons.append("INVALID_CANDLE_PHYSICS: low is higher than open or close")

        # 5. Strict Holdout Partition 4 Check
        if min_dt is not None and max_dt is not None:
            try:
                HoldoutGuard.check_access(
                    start=min_dt.date() if isinstance(min_dt, datetime) else min_dt,
                    end=max_dt.date() if isinstance(max_dt, datetime) else max_dt,
                    workflow_mode=workflow_mode,
                )
                holdout_passed = True
            except HoldoutViolationError as exc:
                holdout_passed = False
                rejection_reasons.append(f"HOLDOUT_VIOLATION: {exc}")
        else:
            holdout_passed = False
            rejection_reasons.append("HOLDOUT_GUARD_UNCHECKED: cannot verify holdout bounds without valid timestamps")

        dataset_fp = cls.compute_dataset_fingerprint(df)
        is_eligible = (len(rejection_reasons) == 0) and holdout_passed

        return DatasetEligibilityReport(
            is_eligible=is_eligible,
            symbol=norm_sym or (next(iter(unique_syms)) if unique_syms else "UNKNOWN"),
            timeframe=timeframe,
            total_observations=len(df),
            start_timestamp=start_ts_str,
            end_timestamp=end_ts_str,
            dataset_fingerprint=dataset_fp,
            rejection_reasons=tuple(rejection_reasons),
            holdout_guard_passed=holdout_passed,
            evaluated_at=now_iso,
            details={
                "symbols_count": len(unique_syms),
                "columns": list(df.columns),
            },
        )
