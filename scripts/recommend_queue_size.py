#!/usr/bin/env python3
"""Recommend bounded raw-frame queue sizing from measured frame sizes and burst budgets.

Guarantees:
- Derives frame size statistics empirically from recorded raw Parquet files under
  ``data/raw`` if present, or falls back to the committed fixture
  ``tests/fixtures/phase1/sample_v3_frames.parquet``.
- Computes power-of-2 queue capacity and bounded memory footprint for Nifty 50 (52 keys)
  and Nifty 100 (102 keys) burst profiles.

Does not guarantee:
- Protection against unbounded disk stalls if sustained write throughput falls
  below sustained session frame rate.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import sys
from typing import Any

import pyarrow.parquet as pq

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from market_data.recorder.writer import DEFAULT_QUEUE_MAXSIZE

DEFAULT_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "phase1" / "sample_v3_frames.parquet"
DEFAULT_RAW_ROOT = REPO_ROOT / "data" / "raw"


def _next_power_of_two(n: int) -> int:
    if n <= 1:
        return 1
    return 1 << (n - 1).bit_length()


@dataclass(frozen=True, slots=True)
class QueueSizeRecommendation:
    source: str
    sample_frame_count: int
    min_frame_bytes: int
    mean_frame_bytes: float
    max_frame_bytes: int
    symbol_count: int
    peak_fps_per_symbol: float
    burst_seconds: float
    safety_multiplier: float
    estimated_burst_frames: int
    recommended_queue_maxsize: int
    configured_default_queue_maxsize: int
    estimated_max_memory_mb: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def recommend_queue_size(
    *,
    raw_root: Path = DEFAULT_RAW_ROOT,
    fixture_path: Path = DEFAULT_FIXTURE,
    symbol_count: int = 102,
    peak_fps_per_symbol: float = 15.0,
    burst_seconds: float = 5.0,
    safety_multiplier: float = 2.0,
    min_floor: int = DEFAULT_QUEUE_MAXSIZE,
) -> QueueSizeRecommendation:
    """Compute bounded queue capacity from measured raw WebSocket frame sizes."""
    raw_parts = sorted(raw_root.glob("date=*/conn=*/part-*.parquet")) if raw_root.is_dir() else []
    sizes: list[int] = []
    source = ""
    if raw_parts:
        source = f"RECORDED_RAW ({len(raw_parts)} part file(s) under {raw_root})"
        for p in raw_parts[:5]:
            tbl = pq.read_table(p, columns=["frame_bytes"])
            sizes.extend(len(b) for b in tbl["frame_bytes"].to_pylist() if b is not None)
    if not sizes:
        if not fixture_path.is_file():
            raise FileNotFoundError(f"Missing fixture parquet: {fixture_path}")
        source = f"COMMITTED_FIXTURE ({fixture_path.relative_to(REPO_ROOT) if fixture_path.is_relative_to(REPO_ROOT) else fixture_path})"
        tbl = pq.read_table(fixture_path, columns=["frame_bytes"])
        sizes = [len(b) for b in tbl["frame_bytes"].to_pylist() if b is not None]

    min_b = int(min(sizes))
    max_b = int(max(sizes))
    mean_b = float(sum(sizes) / len(sizes))

    burst_frames = int(math.ceil(symbol_count * peak_fps_per_symbol * burst_seconds * safety_multiplier))
    rec_pow2 = max(int(min_floor), _next_power_of_two(burst_frames))
    # Envelope overhead (~256B Python tuple/object) + max frame payload
    max_mem_mb = rec_pow2 * (max_b + 256) / (1024.0 * 1024.0)

    return QueueSizeRecommendation(
        source=source,
        sample_frame_count=len(sizes),
        min_frame_bytes=min_b,
        mean_frame_bytes=round(mean_b, 2),
        max_frame_bytes=max_b,
        symbol_count=int(symbol_count),
        peak_fps_per_symbol=float(peak_fps_per_symbol),
        burst_seconds=float(burst_seconds),
        safety_multiplier=float(safety_multiplier),
        estimated_burst_frames=burst_frames,
        recommended_queue_maxsize=rec_pow2,
        configured_default_queue_maxsize=int(DEFAULT_QUEUE_MAXSIZE),
        estimated_max_memory_mb=round(max_mem_mb, 3),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Recommend bounded recorder queue size")
    parser.add_argument("--raw-root", default=str(DEFAULT_RAW_ROOT))
    parser.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    parser.add_argument("--symbols", type=int, default=102)
    parser.add_argument("--peak-fps", type=float, default=15.0)
    parser.add_argument("--burst-seconds", type=float, default=5.0)
    parser.add_argument("--safety", type=float, default=2.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    rec = recommend_queue_size(
        raw_root=Path(args.raw_root),
        fixture_path=Path(args.fixture),
        symbol_count=args.symbols,
        peak_fps_per_symbol=args.peak_fps,
        burst_seconds=args.burst_seconds,
        safety_multiplier=args.safety,
    )
    if args.json:
        print(json.dumps(rec.to_dict(), indent=2))
    else:
        print(
            f"Queue Sizing [{rec.source}]: samples={rec.sample_frame_count}, "
            f"bytes=(min={rec.min_frame_bytes}, mean={rec.mean_frame_bytes:.1f}, max={rec.max_frame_bytes}), "
            f"burst_frames={rec.estimated_burst_frames}, recommended_queue_maxsize={rec.recommended_queue_maxsize}, "
            f"default_queue_maxsize={rec.configured_default_queue_maxsize}, "
            f"worst_case_ram={rec.estimated_max_memory_mb:.2f} MB"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
