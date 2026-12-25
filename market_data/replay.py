"""Deterministic Tick-to-Candle Replay & Live-vs-Replay Parity Harness (G3/G4).

Guarantees:
- Replays recorded market days completely offline (zero network access) from:
  1. Raw Parquet frames via D2 ``decode_raw_day`` (``source='raw'``)
  2. Decoded ``data/ticks/date=YYYY-MM-DD/ticks.parquet`` (+ optional ``depth``)
     partitions (``source='decoded'``)
  3. Live ``data/lob_logs/YYYY-MM-DD/*.parquet`` logs (``source='lob_logs'``)
- Strictly orders normalized ticks by ``(symbol, event_ts, seq_no)`` before
  invoking ``market_data.candles_bridge.build_candles_from_ticks``.
- Computes canonical SHA-256 hashes and verifies exact live-vs-replay bar
  timestamp + OHLCV parity within configurable tolerance (default ``1e-9``).

Does not guarantee:
- Live socket ingestion or order execution.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from core.data_pipeline import ParquetDataPipeline
from market_data.candles_bridge import build_candles_from_ticks, candles_sha256
from market_data.decode.decoder import decode_raw_day


@dataclass(frozen=True, slots=True)
class ReplayResult:
    session_date: str
    source: str
    input_ticks: int
    candles_by_tf: dict[int, pd.DataFrame]
    sha256_by_tf: dict[int, str]
    output_paths: dict[int, str]

    def summary_dict(self) -> dict[str, Any]:
        return {
            "session_date": self.session_date,
            "source": self.source,
            "input_ticks": self.input_ticks,
            "bar_counts": {str(tf): len(df) for tf, df in self.candles_by_tf.items()},
            "sha256": {str(tf): h for tf, h in self.sha256_by_tf.items()},
            "output_paths": {str(tf): p for tf, p in self.output_paths.items()},
        }


@dataclass(frozen=True, slots=True)
class CandleParityReport:
    passed: bool
    float_tol: float
    checked_timeframes: tuple[int, ...]
    missing_bars: int
    extra_bars: int
    max_ohlcv_abs_diff: float
    live_sha256: dict[int, str]
    replay_sha256: dict[int, str]
    mismatches: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _normalize_replay_frame(df: pd.DataFrame, *, source_kind: str) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(
            columns=["symbol", "ltp", "ltq", "ltt_ms", "current_ts_ms", "vtt", "recv_ts_wall_ns", "seq", "event_ts", "seq_no"]
        )
    work = df.copy()
    if source_kind == "lob_logs":
        work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()
        work["ltt_ms"] = pd.to_numeric(work["timestamp_ms"], errors="coerce").fillna(0).astype("int64")
        work["current_ts_ms"] = work["ltt_ms"]
        work["recv_ts_wall_ns"] = work["ltt_ms"] * 1_000_000
        work["seq"] = np.arange(len(work), dtype=np.int64)
    else:
        ltt = pd.to_numeric(work["ltt_ms"], errors="coerce") if "ltt_ms" in work.columns else pd.Series(0, index=work.index)
        cur = pd.to_numeric(work["current_ts_ms"], errors="coerce") if "current_ts_ms" in work.columns else ltt
        work["ltt_ms"] = ltt.fillna(cur).fillna(0).astype("int64")
        work["current_ts_ms"] = cur.fillna(work["ltt_ms"]).fillna(0).astype("int64")
        if "seq" not in work.columns:
            work["seq"] = np.arange(len(work), dtype=np.int64)

    eff = work["ltt_ms"].where(work["ltt_ms"] > 0, work["current_ts_ms"]).astype("int64")
    work["event_ts"] = eff
    work["seq_no"] = pd.to_numeric(work["seq"], errors="coerce").fillna(0).astype("int64")
    work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()
    return work.sort_values(["symbol", "event_ts", "seq_no"], kind="stable").reset_index(drop=True)


def load_replay_ticks(
    session_date: str,
    *,
    data_root: Path | str = Path("data"),
    source: str = "auto",
) -> tuple[pd.DataFrame, str]:
    """Load and deterministically order ticks for replay from raw/decoded/lob_logs."""
    root = Path(data_root)
    date_str = str(session_date).strip()
    pipe = ParquetDataPipeline()

    raw_dir = root / "raw" / f"date={date_str}"
    decoded_ticks = root / "ticks" / f"date={date_str}" / "ticks.parquet"
    lob_dir = root / "lob_logs" / date_str

    chosen = source.strip().lower()
    if chosen == "auto":
        if list(raw_dir.glob("conn=*/part-*.parquet")):
            chosen = "raw"
        elif decoded_ticks.is_file():
            chosen = "decoded"
        elif list(lob_dir.glob("*.parquet")):
            chosen = "lob_logs"
        else:
            raise FileNotFoundError(
                f"No raw, decoded ticks, or lob_logs found for {date_str} under {root}"
            )

    if chosen == "raw":
        decode_raw_day(date_str, raw_root=root / "raw", output_root=root, write_outputs=True, write_health_reports=False)
        chosen_kind = "decoded"
        target_glob = str(root / "ticks" / f"date={date_str}" / "ticks.parquet")
        pl_df = pipe.load_polars(target_glob, timestamp_col="ltt_ms")
        return _normalize_replay_frame(pipe.to_pandas_zero_copy(pl_df), source_kind=chosen_kind), "raw->decoded"

    if chosen == "decoded":
        if not decoded_ticks.is_file():
            raise FileNotFoundError(f"Decoded ticks parquet missing: {decoded_ticks}")
        pl_df = pipe.load_polars(str(decoded_ticks), timestamp_col="ltt_ms")
        return _normalize_replay_frame(pipe.to_pandas_zero_copy(pl_df), source_kind="decoded"), "decoded"

    if chosen == "lob_logs":
        lob_files = sorted(lob_dir.glob("*.parquet"))
        if not lob_files:
            raise FileNotFoundError(f"No LOB Parquet files found under {lob_dir}")
        pl_df = pipe.load_polars(str(lob_dir / "*.parquet"), timestamp_col="timestamp_ms")
        return _normalize_replay_frame(pipe.to_pandas_zero_copy(pl_df), source_kind="lob_logs"), "lob_logs"

    raise ValueError(f"Unsupported replay source {source!r}; choose auto, raw, decoded, or lob_logs")


def replay_day(
    session_date: str,
    *,
    data_root: Path | str = Path("data"),
    source: str = "auto",
    timeframes: Sequence[int] = (1, 5),
    write_outputs: bool = False,
) -> ReplayResult:
    """Replay one recorded day offline through D2 + ``candles_bridge``."""
    ticks_df, resolved_source = load_replay_ticks(
        session_date,
        data_root=data_root,
        source=source,
    )
    candles_by_tf = build_candles_from_ticks(ticks_df, timeframes=timeframes)
    sha_by_tf = {int(tf): candles_sha256(df) for tf, df in candles_by_tf.items()}

    out_paths: dict[int, str] = {}
    if write_outputs:
        root = Path(data_root)
        date_str = str(session_date).strip()
        candle_dir = root / "candles" / f"date={date_str}"
        candle_dir.mkdir(parents=True, exist_ok=True)
        for tf, df in candles_by_tf.items():
            out_p = candle_dir / f"candles_{tf}m.parquet"
            df.to_parquet(out_p, index=False, compression="zstd")
            out_paths[int(tf)] = str(out_p)
        hash_p = candle_dir / "candles_sha256.json"
        hash_p.write_text(json.dumps({str(k): v for k, v in sorted(sha_by_tf.items())}, indent=2), encoding="utf-8")

    return ReplayResult(
        session_date=str(session_date).strip(),
        source=resolved_source,
        input_ticks=len(ticks_df),
        candles_by_tf=candles_by_tf,
        sha256_by_tf=sha_by_tf,
        output_paths=out_paths,
    )


def verify_live_vs_replay_candle_parity(
    live_candles: Mapping[int, pd.DataFrame] | pd.DataFrame,
    replayed_candles: Mapping[int, pd.DataFrame] | pd.DataFrame,
    *,
    float_tol: float = 1e-9,
) -> CandleParityReport:
    """Verify exact OHLCV + timestamp parity between live and replayed candles."""
    live_map = {1: live_candles} if isinstance(live_candles, pd.DataFrame) else dict(live_candles)
    replay_map = {1: replayed_candles} if isinstance(replayed_candles, pd.DataFrame) else dict(replayed_candles)

    tfs = tuple(sorted(set(live_map.keys()) | set(replay_map.keys())))
    missing_bars = 0
    extra_bars = 0
    max_diff = 0.0
    mismatches: list[str] = []
    live_sha: dict[int, str] = {}
    replay_sha: dict[int, str] = {}

    for tf in tfs:
        ldf = live_map.get(tf, pd.DataFrame()).copy()
        rdf = replay_map.get(tf, pd.DataFrame()).copy()
        live_sha[tf] = candles_sha256(ldf)
        replay_sha[tf] = candles_sha256(rdf)

        if ldf.empty and rdf.empty:
            continue
        if ldf.empty or rdf.empty:
            missing_bars += len(ldf)
            extra_bars += len(rdf)
            mismatches.append(f"tf={tf}m: live_rows={len(ldf)} vs replay_rows={len(rdf)}")
            continue

        ldf["timestamp"] = pd.to_datetime(ldf["timestamp"], utc=True)
        rdf["timestamp"] = pd.to_datetime(rdf["timestamp"], utc=True)

        l_idx = ldf.set_index(["symbol", "timestamp"]).sort_index()
        r_idx = rdf.set_index(["symbol", "timestamp"]).sort_index()

        miss_keys = l_idx.index.difference(r_idx.index)
        ext_keys = r_idx.index.difference(l_idx.index)
        missing_bars += len(miss_keys)
        extra_bars += len(ext_keys)
        if len(miss_keys) > 0:
            mismatches.append(f"tf={tf}m missing keys: {list(miss_keys[:3])}")
        if len(ext_keys) > 0:
            mismatches.append(f"tf={tf}m extra keys: {list(ext_keys[:3])}")

        common = l_idx.index.intersection(r_idx.index)
        for col in ("open", "high", "low", "close", "volume"):
            a = pd.to_numeric(l_idx.loc[common, col], errors="coerce").to_numpy(dtype=np.float64)
            b = pd.to_numeric(r_idx.loc[common, col], errors="coerce").to_numpy(dtype=np.float64)
            nan_mismatch = int(np.sum(np.isnan(a) != np.isnan(b)))
            if nan_mismatch:
                mismatches.append(f"tf={tf}m {col}: NaN mismatch count={nan_mismatch}")
            valid = np.isfinite(a) & np.isfinite(b)
            if np.any(valid):
                col_diff = float(np.max(np.abs(a[valid] - b[valid])))
                max_diff = max(max_diff, col_diff)
                if col_diff > float_tol:
                    mismatches.append(f"tf={tf}m {col}: max_diff={col_diff:.3e} > tol={float_tol:.3e}")

    passed = (missing_bars == 0) and (extra_bars == 0) and (max_diff <= float_tol) and (len(mismatches) == 0)
    return CandleParityReport(
        passed=passed,
        float_tol=float_tol,
        checked_timeframes=tfs,
        missing_bars=missing_bars,
        extra_bars=extra_bars,
        max_ohlcv_abs_diff=max_diff,
        live_sha256=live_sha,
        replay_sha256=replay_sha,
        mismatches=tuple(mismatches),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline Phase 1 Tick-to-Candle Replay")
    parser.add_argument("--date", required=True, help="Session date YYYY-MM-DD")
    parser.add_argument("--data-root", default="data", help="Data root directory")
    parser.add_argument("--source", default="auto", choices=["auto", "raw", "decoded", "lob_logs"])
    parser.add_argument("--write", action="store_true", help="Persist reconstructed candle Parquet files")
    args = parser.parse_args(argv)

    rep = replay_day(
        args.date,
        data_root=Path(args.data_root),
        source=args.source,
        write_outputs=args.write,
    )
    print(json.dumps(rep.summary_dict(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
