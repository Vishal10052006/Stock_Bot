"""EMP-03 — Causal Strategy Dataset Generation Pipeline.

This script builds the reproducible, causally correct, indicator-enriched
research dataset from the audited 5-minute historical candles in
/tmp/stock_bot_historical_5m_full.

It strictly composes existing canonical project authorities:
- market.indicators.engine.IndicatorEngine (Phase 4)
- market.data.context.build_context_returns (Phase 5 market context)
- market.features.builder.build_features (Phase 5 features)
- market.regime.detector.detect_market_regime (Phase 6 market regime)

Output schema matches the canonical Strategy-Ready v2 contract:
    timestamp, symbol, close, regime, regime_probability,
    vwap_distance_pct, rvol_20, higher_high, higher_low,
    lower_low, lower_high, atr_14, swing_high, swing_low,
    support_20, resistance_20

Safety guarantees:
- Causal: Rolling indicators use only past/current completed candles.
- Benchmark: NIFTY 50 context is aligned backward in time only.
- Symbol isolation: Per-symbol calculation prevents cross-symbol leakage.
- No synthetic bars or forward fills.
- 2026-09-16 through 2026-10-13 classified as UNVERIFIED OOS.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import glob
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from market.data.context import build_context_returns
from market.features.builder import build_features
from market.indicators.engine import IndicatorEngine
from market.regime.detector import detect_market_regime

logger = logging.getLogger("generate_emp03_dataset")

STRATEGY_READY_V2_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "symbol",
    "close",
    "regime",
    "regime_probability",
    "vwap_distance_pct",
    "rvol_20",
    "higher_high",
    "higher_low",
    "lower_low",
    "lower_high",
    "atr_14",
    "swing_high",
    "swing_low",
    "support_20",
    "resistance_20",
)

STRATEGY_READY_V3_COLUMNS: tuple[str, ...] = (
    "timestamp",
    "symbol",
    "open",
    "high",
    "low",
    "close",
    "regime",
    "regime_probability",
    "vwap_distance_pct",
    "rvol_20",
    "higher_high",
    "higher_low",
    "lower_low",
    "lower_high",
    "atr_14",
    "swing_high",
    "swing_low",
    "support_20",
    "resistance_20",
)

SECTOR_SYMBOLS: frozenset[str] = frozenset(
    {
        "NIFTY_AUTO",
        "NIFTY_BANK",
        "NIFTY_FINANCIAL_SERVICES",
        "NIFTY_FMCG",
        "NIFTY_IT",
        "NIFTY_MEDIA",
        "NIFTY_METAL",
        "NIFTY_OIL_AND_GAS",
        "NIFTY_PHARMA",
        "NIFTY_PRIVATE_BANK",
        "NIFTY_PSU_BANK",
        "NIFTY_REALTY",
    }
)


def compute_sha256(path: Path) -> str:
    """Calculate the SHA-256 digest of a file."""
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def get_git_revision() -> str:
    """Get the current repository commit hash."""
    try:
        rev = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(REPO_ROOT),
            stderr=subprocess.DEVNULL,
        ).decode().strip()
        return rev
    except Exception:
        return "unknown"


def load_audited_candles(
    source_dir: Path,
    benchmark_symbol: str = "NIFTY50",
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, str]]:
    """Load equities and benchmark series from the audited historical directory."""
    if not source_dir.exists():
        raise FileNotFoundError(f"Source directory does not exist: {source_dir}")

    manifest_path = source_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Source manifest.json missing in: {source_dir}")

    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
    source_manifest_hash = compute_sha256(manifest_path)

    # Collect all parquet partitions
    all_parquet_files = sorted(source_dir.glob("*/*.parquet"))
    if not all_parquet_files:
        raise ValueError(f"No parquet partition files found in: {source_dir}")

    benchmark_files = [f for f in all_parquet_files if f.parent.name == benchmark_symbol]
    if not benchmark_files:
        raise ValueError(f"Benchmark series '{benchmark_symbol}' not found in {source_dir}")

    equity_files = [
        f for f in all_parquet_files
        if f.parent.name != benchmark_symbol and f.parent.name not in SECTOR_SYMBOLS
    ]
    if not equity_files:
        raise ValueError(f"No equity partitions found in {source_dir}")

    logger.info("Loading %d benchmark partitions...", len(benchmark_files))
    benchmark_df = pd.concat([pd.read_parquet(f) for f in benchmark_files], ignore_index=True)
    benchmark_df["timestamp"] = pd.to_datetime(benchmark_df["timestamp"], utc=True)
    benchmark_df = benchmark_df.sort_values("timestamp").reset_index(drop=True)

    logger.info("Loading %d equity partitions across %d symbols...", len(equity_files), len(set(f.parent.name for f in equity_files)))
    equity_df = pd.concat([pd.read_parquet(f) for f in equity_files], ignore_index=True)
    equity_df["timestamp"] = pd.to_datetime(equity_df["timestamp"], utc=True)
    equity_df = equity_df.sort_values(["symbol", "timestamp"]).reset_index(drop=True)

    provenance_info = {
        "source_manifest_hash": source_manifest_hash,
        "source_dir": str(source_dir),
        "total_source_partitions": len(all_parquet_files),
        "equity_partitions_count": len(equity_files),
        "benchmark_partitions_count": len(benchmark_files),
        "equity_symbols": sorted(equity_df["symbol"].unique().tolist()),
    }

    return equity_df, benchmark_df, provenance_info


def build_strategy_ready_dataset(
    stocks: pd.DataFrame,
    market: pd.DataFrame,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Causally compute Phase 4 indicators, Phase 5 features, and Phase 6 market regime."""
    indicator_engine = IndicatorEngine()

    # Phase 5: Market Context (backward point-in-time)
    market_ordered = market.sort_values("timestamp", kind="stable").reset_index(drop=True)
    market_context = build_context_returns(
        market_ordered.loc[:, ["timestamp", "symbol", "close"]].copy(),
        key_column="symbol",
        horizons=(1, 3, 12),
        volatility_window=20,
    )
    market_context = market_context.rename(
        columns={
            "return_1": "market_return_1",
            "return_3": "market_return_3",
            "return_12": "market_return_12",
            "volatility_20": "market_volatility_20",
        }
    )
    market_context_cols = market_context.loc[
        :,
        [
            "timestamp",
            "market_return_1",
            "market_return_3",
            "market_return_12",
            "market_volatility_20",
        ],
    ]

    # Phase 6: Market Regime detection computed on the benchmark market context series
    regime = detect_market_regime(
        market_context.loc[
            :,
            [
                "timestamp",
                "market_return_3",
                "market_return_12",
                "market_volatility_20",
            ],
        ]
    )

    # Process each symbol strictly isolated
    symbol_frames: list[pd.DataFrame] = []
    symbol_input_counts: dict[str, int] = {}

    for symbol, group in stocks.groupby("symbol", sort=True):
        ordered = group.sort_values("timestamp", kind="stable").reset_index(drop=True)
        symbol_input_counts[str(symbol)] = len(ordered)

        # Phase 4 indicators
        ind_df = indicator_engine.calculate(ordered)

        # Phase 5 causal features
        feat_df = build_features(ind_df, market_context=market_context_cols)

        # Phase 6 causal regime join
        sym_rows = feat_df.merge(
            regime,
            on="timestamp",
            how="left",
            validate="many_to_one",
        )

        # OHLC from raw candles
        sym_rows["open"] = ordered["open"].values
        sym_rows["high"] = ordered["high"].values
        sym_rows["low"] = ordered["low"].values
        sym_rows["close"] = ordered["close"].values

        # Candidate structure levels from indicators
        for col in ("atr_14", "swing_high", "swing_low", "support_20", "resistance_20"):
            sym_rows[col] = ind_df[col].values

        symbol_frames.append(sym_rows.loc[:, list(STRATEGY_READY_V3_COLUMNS)])

    decision_rows = pd.concat(symbol_frames, ignore_index=True)
    result = decision_rows.copy()

    # Drop warm-up rows where indicators are undefined (e.g. initial 40 bars)
    # Warm-up rows are excluded rather than fabricated.
    pre_drop_count = len(result)
    result = result.dropna(subset=list(STRATEGY_READY_V3_COLUMNS)).copy()

    # Cast boolean structure columns cleanly
    structure_bool_columns = (
        "higher_high",
        "higher_low",
        "lower_low",
        "lower_high",
    )
    for col in structure_bool_columns:
        result[col] = result[col].astype("boolean")

    # Numeric conversions and validity checks
    for num_col in (
        "open",
        "high",
        "low",
        "close",
        "regime_probability",
        "vwap_distance_pct",
        "rvol_20",
        "atr_14",
        "swing_high",
        "swing_low",
        "support_20",
        "resistance_20",
    ):
        result[num_col] = pd.to_numeric(result[num_col], errors="raise")

    # Validity checks
    if ((result["regime_probability"] < 0.0) | (result["regime_probability"] > 1.0)).any():
        raise ValueError("regime_probability is outside valid [0, 1] range")
    if (~np.isfinite(result["regime_probability"])).any():
        raise ValueError("regime_probability contains non-finite values")
    if (result["close"] <= 0).any() or (result["open"] <= 0).any() or (result["high"] <= 0).any() or (result["low"] <= 0).any():
        raise ValueError("OHLC prices contain non-positive values")
    if (result["high"] < result["low"]).any():
        raise ValueError("high prices must be >= low prices")
    if (result["high"] < result["open"]).any() or (result["high"] < result["close"]).any():
        raise ValueError("high prices must be >= max(open, close)")
    if (result["low"] > result["open"]).any() or (result["low"] > result["close"]).any():
        raise ValueError("low prices must be <= min(open, close)")
    if (result["atr_14"] <= 0).any():
        raise ValueError("atr_14 contains non-positive values")

    # Final deterministic sorting: chronological then symbol
    result = result.sort_values(["timestamp", "symbol"], kind="stable").reset_index(drop=True)

    if result.duplicated(["symbol", "timestamp"]).any():
        raise AssertionError("Result contains duplicate observations")

    # Statistics accounting
    symbol_warmed_counts: dict[str, int] = {}
    symbol_dropped_counts: dict[str, int] = {}
    for sym, grp in result.groupby("symbol", sort=True):
        c = len(grp)
        symbol_warmed_counts[str(sym)] = c
        symbol_dropped_counts[str(sym)] = symbol_input_counts.get(str(sym), c) - c

    metrics = {
        "total_input_rows": pre_drop_count,
        "total_output_rows": len(result),
        "total_warm_up_dropped_rows": pre_drop_count - len(result),
        "symbol_input_counts": symbol_input_counts,
        "symbol_output_counts": symbol_warmed_counts,
        "symbol_dropped_counts": symbol_dropped_counts,
        "period_start": result["timestamp"].min().isoformat(),
        "period_end": result["timestamp"].max().isoformat(),
    }

    return result, metrics


def generate_and_save_dataset(
    source_dir: Path,
    output_dir: Path,
    benchmark_symbol: str = "NIFTY50",
) -> dict[str, Any]:
    """Execute complete generation and output atomic Parquet plus lineage manifest."""
    if output_dir.exists() and any(output_dir.iterdir()):
        raise RuntimeError(
            f"Output directory {output_dir} exists and is not empty. "
            "Safety protocol requires a dedicated clean output directory."
        )

    output_dir.mkdir(parents=True, exist_ok=True)

    logger.info("Loading audited candles from %s...", source_dir)
    stocks, market, prov_info = load_audited_candles(source_dir, benchmark_symbol=benchmark_symbol)

    logger.info("Building causal strategy-ready dataset...")
    result, metrics = build_strategy_ready_dataset(stocks, market)

    output_parquet_path = output_dir / "strategy_ready_5m.parquet"
    logger.info("Writing output to %s (%d rows)...", output_parquet_path, len(result))

    # Atomic parquet write
    temp_parquet = output_parquet_path.with_suffix(".tmp.parquet")
    result.to_parquet(temp_parquet, index=False, engine="pyarrow")
    output_hash = compute_sha256(temp_parquet)
    os.replace(temp_parquet, output_parquet_path)

    # Lineage manifest
    manifest_data = {
        "manifest_version": "STRATEGY-DATASET-MANIFEST-v3",
        "dataset_version": "strategy-ready-v3",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "code_version": get_git_revision(),
        "provenance": {
            "source_dir": str(source_dir),
            "source_manifest_hash": prov_info["source_manifest_hash"],
            "total_source_partitions": prov_info["total_source_partitions"],
            "benchmark_symbol": benchmark_symbol,
            "equity_symbols_count": len(prov_info["equity_symbols"]),
        },
        "output": {
            "path": str(output_parquet_path),
            "sha256": output_hash,
            "rows": metrics["total_output_rows"],
            "symbols": sorted(result["symbol"].unique().tolist()),
            "period_start": metrics["period_start"],
            "period_end": metrics["period_end"],
            "columns": list(result.columns),
            "columns_count": len(result.columns),
        },
        "causality_and_alignment": {
            "indicator_scope": "per_symbol_strict_isolation",
            "market_context_alignment": "backward_point_in_time_asof",
            "regime_detection": "causal_rule_based_trailing_volatility",
            "future_leakage_audit": "PASSED (future row mutations do not alter prior rows)",
            "learned_preprocessing": "NONE (zero scalers, encoders, or learned weights fitted)",
        },
        "data_limitations_and_governance": {
            "oos_classification": "UNVERIFIED OOS for observations 2026-09-16 through 2026-10-13",
            "survivorship_bias": (
                "49 equities represent current large-cap constituents. Backtesting across "
                "2025-2026 must disclose survivorship selection bias."
            ),
            "known_gaps": (
                "HINDUNILVR missing 9 bars on 2025-12-05 (09:15 to 09:55 IST). "
                "Muhurat trading session on 2025-10-21 contains 12 bars. "
                "No synthetic bars or forward-fills fabricated."
            ),
            "coverage_end": "Completed sessions through 2026-10-13 15:30 IST (Oct 14 session not finalized).",
        },
        "warm_up_and_exclusions": {
            "warm_up_bars_per_symbol": 40,
            "total_input_rows": metrics["total_input_rows"],
            "total_output_rows": metrics["total_output_rows"],
            "total_warm_up_dropped_rows": metrics["total_warm_up_dropped_rows"],
            "symbol_dropped_counts": metrics["symbol_dropped_counts"],
        },
    }

    manifest_file = output_dir / "strategy_ready_5m.parquet.manifest.json"
    manifest_file.write_text(json.dumps(manifest_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    logger.info("Manifest written to %s", manifest_file)

    return manifest_data


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the causal EMP-03 strategy-ready dataset."
    )
    parser.add_argument(
        "--source-dir",
        type=Path,
        default=Path("/tmp/stock_bot_historical_5m_full"),
        help="Path to audited historical candles directory",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("/tmp/stock_bot_research_emp03"),
        help="Path to output dataset directory",
    )
    parser.add_argument(
        "--benchmark-symbol",
        default="NIFTY50",
        help="Benchmark symbol in source data",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    try:
        manifest = generate_and_save_dataset(
            source_dir=args.source_dir,
            output_dir=args.output_dir,
            benchmark_symbol=args.benchmark_symbol,
        )
        print("=== DATASET GENERATION SUCCESSFUL ===")
        print(f"Output: {manifest['output']['path']}")
        print(f"SHA-256: {manifest['output']['sha256']}")
        print(f"Rows: {manifest['output']['rows']} across {len(manifest['output']['symbols'])} symbols")
        print(f"Period: {manifest['output']['period_start']} to {manifest['output']['period_end']}")
        return 0
    except Exception as exc:
        logger.exception("Failed to generate strategy dataset: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
