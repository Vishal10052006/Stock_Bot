"""Deterministic, explicitly test-only approved dataset for night-research tests.

The real Phase 9 dataset is intentionally excluded from source control. These
fixtures exercise the approval, experiment, and lifecycle paths without
pretending synthetic rows are production market data.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from maahi.night_research import (
    ApprovedDatasetRecord,
    DatasetRegistry,
    DatasetStatus,
)

DATASET_VERSION = "phase9-real-20260930T040535Z"
DATASET_FILENAME = "phase9_dataset_20260930T040535Z.parquet"


def create_approved_test_dataset(data_dir: Path | str) -> tuple[DatasetRegistry, Path]:
    """Create a reproducible feature-complete test Parquet and register its real hash."""
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    dataset_path = root / DATASET_FILENAME

    # Build 75 five-minute bars for each NSE weekday in the test evaluation window.
    timestamps = []
    for day in pd.bdate_range("2026-09-01", "2026-09-11"):
        timestamps.extend(
            pd.date_range(
                day.strftime("%Y-%m-%d") + " 09:15:00",
                periods=75,
                freq="5min",
                tz="Asia/Kolkata",
            )
        )

    rows = []
    for index, timestamp in enumerate(timestamps):
        # Smooth deterministic features produce reproducible candidate samples.
        rows.append(
            {
                "timestamp": timestamp,
                "symbol": "ITC",
                "price_ema_9_distance_pct": 0.01 + index * 0.00001,
                "price_ema_20_distance_pct": 0.02 + index * 0.00001,
                "price_ema_50_distance_pct": 0.03 + index * 0.00001,
                "ema_9_20_distance_pct": 0.01 + index * 0.0001,
                "ema_20_50_distance_pct": 0.01 + index * 0.00005,
                "rsi_14": 58.0,
                "macd_histogram": 0.2,
                "roc_14": 0.01,
                "vwap_distance_pct": index * 0.001,
                "atr_normalized": 0.01,
                "bb_width_normalized": 0.02,
                "realized_volatility_20": 0.03,
                "rvol_20": 1.2,
                "volume_change_1": 0.05,
                "distance_to_support_pct": 0.02,
                "distance_to_resistance_pct": 0.03,
                "previous_day_high_distance_pct": 0.01,
                "previous_day_low_distance_pct": 0.02,
                "label": "LONG_SUCCESS",
                "future_return": 0.01,
                "decision_close": 260.0 + index * 0.01,
            }
        )

    if not dataset_path.exists():
        pd.DataFrame(rows).to_parquet(dataset_path, index=False)
    # Read the existing fixture instead of rewriting it in concurrent worker tests.
    row_count = len(pd.read_parquet(dataset_path))
    digest = hashlib.sha256(dataset_path.read_bytes()).hexdigest()

    registry = DatasetRegistry()
    record = ApprovedDatasetRecord(
        dataset_id="DS-TEST-NSE",
        version=DATASET_VERSION,
        file_path=str(dataset_path),
        sha256_hash=digest,
        row_count=row_count,
        status=DatasetStatus.APPROVED,
        approved_by="AutomatedTestFixture",
        approved_at="2026-10-01T00:00:00Z",
        metadata={"test_only": True, "source": "deterministic synthetic fixture"},
    )
    registry.register(record)
    registry.register(
        ApprovedDatasetRecord(
            dataset_id=record.dataset_id,
            version="v2026.10-approved",
            file_path=record.file_path,
            sha256_hash=digest,
            row_count=row_count,
            status=DatasetStatus.APPROVED,
            approved_by=record.approved_by,
            approved_at=record.approved_at,
            metadata=dict(record.metadata),
        )
    )
    return registry, dataset_path
