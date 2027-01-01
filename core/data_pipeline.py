"""Polars + DuckDB Data Pipeline over Partitioned Parquet Files.

Provides:
- Lazy Parquet scanning and SQL querying via DuckDB over partitioned Parquet
  datasets (zero-copy Arrow interchange into Polars / Pandas).
- Causal per-symbol rolling feature transforms in Polars (zero look-ahead).
- Zero-copy Arrow export boundaries for sklearn / plotting consumers.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

import duckdb
import pandas as pd
import polars as pl
import pyarrow as pa


class ParquetDataPipeline:
    """High-throughput historical bar/tick loader backed by DuckDB + Polars."""

    def __init__(self, database_path: str = ":memory:") -> None:
        self._database_path = database_path

    def query_parquet_arrow(
        self,
        parquet_glob: str | Path,
        *,
        symbols: Sequence[str] | None = None,
        start_ts: str | None = None,
        end_ts: str | None = None,
        columns: Sequence[str] | None = None,
        timestamp_col: str = "timestamp",
        symbol_col: str = "symbol",
    ) -> pa.Table:
        """Query partitioned Parquet files via DuckDB and return a zero-copy Arrow Table."""
        glob_str = str(parquet_glob)
        col_sql = ", ".join(f'"{c}"' for c in columns) if columns else "*"
        clauses: list[str] = []
        params: list[object] = []

        if symbols:
            upper_syms = [s.strip().upper() for s in symbols if s.strip()]
            if upper_syms:
                placeholders = ", ".join("?" for _ in upper_syms)
                clauses.append(f'UPPER("{symbol_col}") IN ({placeholders})')
                params.extend(upper_syms)

        if start_ts is not None:
            clauses.append(f'"{timestamp_col}" >= ?')
            params.append(start_ts)
        if end_ts is not None:
            clauses.append(f'"{timestamp_col}" <= ?')
            params.append(end_ts)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            f"SELECT {col_sql} FROM read_parquet(?, hive_partitioning=true) "
            f"{where_sql} ORDER BY \"{symbol_col}\", \"{timestamp_col}\""
        )
        with duckdb.connect(self._database_path, read_only=False) as conn:
            rel = conn.sql(sql, params=[glob_str, *params])
            return rel.to_arrow_table()

    def load_polars(
        self,
        parquet_glob: str | Path,
        *,
        symbols: Sequence[str] | None = None,
        start_ts: str | None = None,
        end_ts: str | None = None,
        columns: Sequence[str] | None = None,
        timestamp_col: str = "timestamp",
        symbol_col: str = "symbol",
    ) -> pl.DataFrame:
        """Load partitioned Parquet into a Polars DataFrame via zero-copy Arrow."""
        arrow_tbl = self.query_parquet_arrow(
            parquet_glob,
            symbols=symbols,
            start_ts=start_ts,
            end_ts=end_ts,
            columns=columns,
            timestamp_col=timestamp_col,
            symbol_col=symbol_col,
        )
        df = pl.from_arrow(arrow_tbl)
        assert isinstance(df, pl.DataFrame)
        return df

    @staticmethod
    def to_pandas_zero_copy(frame: pl.DataFrame) -> pd.DataFrame:
        """Convert Polars DataFrame to Pandas at the final sklearn/plotting boundary via Arrow."""
        return frame.to_arrow().to_pandas()

    @staticmethod
    def write_partitioned_parquet(
        frame: pl.DataFrame | pd.DataFrame,
        output_dir: str | Path,
        *,
        partition_by: Sequence[str] = ("symbol",),
    ) -> Path:
        """Write a DataFrame to hive-partitioned Parquet."""
        out_path = Path(output_dir)
        out_path.mkdir(parents=True, exist_ok=True)
        pl_df = pl.from_pandas(frame) if isinstance(frame, pd.DataFrame) else frame
        pl_df.write_parquet(
            out_path,
            compression="zstd",
            partition_by=list(partition_by) if partition_by else None,
        )
        return out_path

    @staticmethod
    def add_causal_ohlcv_features(
        frame: pl.DataFrame,
        *,
        symbol_col: str = "symbol",
        timestamp_col: str = "timestamp",
        atr_period: int = 14,
        vol_window: int = 20,
    ) -> pl.DataFrame:
        """Compute strictly causal per-symbol rolling features in Polars.

        Every expression uses backward-only windows (`.over(symbol_col)`) after
        sorting by `(symbol_col, timestamp_col)` so future bars never influence
        bar `t`.
        """
        sorted_df = frame.sort([symbol_col, timestamp_col])
        prev_close = pl.col("close").shift(1).over(symbol_col)
        tr = pl.max_horizontal(
            pl.col("high") - pl.col("low"),
            (pl.col("high") - prev_close).abs(),
            (pl.col("low") - prev_close).abs(),
        )
        return (
            sorted_df.with_columns(
                tr.alias("_tr"),
                ((pl.col("high") - pl.col("low")) / pl.col("close")).alias("bar_range_pct"),
                pl.when((pl.col("high") - pl.col("low")) > 0)
                .then((pl.col("close") - pl.col("low")) / (pl.col("high") - pl.col("low")))
                .otherwise(0.5)
                .alias("clv_position"),
                pl.col("volume").log1p().alias("log_volume"),
            )
            .with_columns(
                pl.col("_tr")
                .rolling_mean(window_size=atr_period, min_samples=atr_period)
                .over(symbol_col)
                .alias(f"atr_{atr_period}"),
                (
                    pl.col("volume")
                    / pl.col("volume")
                    .rolling_mean(window_size=vol_window, min_samples=vol_window)
                    .over(symbol_col)
                ).alias(f"rvol_{vol_window}"),
            )
            .drop("_tr")
        )
