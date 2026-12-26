"""Causal L2 LOB Feature Extractor (Polars + DuckDB over UPSTOX_FEED_MODE=full Parquet).

Computes strictly causal microstructure features aligned to exchange event_ts:
- Multi-Level Cont-Kukanov-Stoikov (2014) L1-L5 Order Flow Imbalance (10s, 30s, 60s)
- Top-of-book Book Imbalance & Microprice Skew (bps)
- Live Spread (bps) + Top-5 Depth Ratio + Spread Gate
- Causal Volume-Bucketed VPIN Z-Score & Kyle's Lambda
- Cross-Asset NIFTY_FUT Impulse (bps) & OFI via backward asof-join (tolerance <= 5s)
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
import pandas as pd
import polars as pl

from core.data_pipeline import ParquetDataPipeline


@dataclass(frozen=True, slots=True)
class LobFeatureConfig:
    max_spread_bps: float = 15.0
    vpin_window_ticks: int = 50
    kyle_window_ticks: int = 30
    nifty_fut_symbol: str = "NIFTY_FUT"
    nifty_asof_tolerance: str = "5s"
    level_weights: tuple[float, float, float, float, float] = (1.0, 0.8, 0.6, 0.4, 0.2)


def load_lob_parquet_polars(
    parquet_glob: str | Path,
    *,
    symbols: Sequence[str] | None = None,
    start_ts: str | None = None,
    end_ts: str | None = None,
) -> pl.DataFrame:
    pipe = ParquetDataPipeline()
    return pipe.load_polars(
        parquet_glob,
        symbols=symbols,
        start_ts=start_ts,
        end_ts=end_ts,
        timestamp_col="event_ts",
        symbol_col="symbol",
    )


def _compute_single_symbol_lob(
    df: pl.DataFrame,
    cfg: LobFeatureConfig,
) -> pl.DataFrame:
    """Compute causal L2 LOB features for one symbol sorted by event_ts."""
    w = cfg.level_weights
    has_l5 = all(f"{side}_p{lvl}" in df.columns and f"{side}_q{lvl}" in df.columns for side in ("bid", "ask") for lvl in range(1, 6))

    # L1-L5 Cont-Kukanov-Stoikov OFI per tick
    ofi_exprs = []
    max_lvl = 5 if has_l5 else 1
    for lvl in range(1, max_lvl + 1):
        bp = pl.col(f"bid_p{lvl}")
        bq = pl.col(f"bid_q{lvl}")
        ap = pl.col(f"ask_p{lvl}")
        aq = pl.col(f"ask_q{lvl}")
        bp_prev = bp.shift(1)
        bq_prev = bq.shift(1)
        ap_prev = ap.shift(1)
        aq_prev = aq.shift(1)

        bid_flow = (
            pl.when(bp > bp_prev).then(bq)
            .when(bp == bp_prev).then(bq - bq_prev)
            .otherwise(-bq_prev)
            .fill_null(0.0)
        )
        ask_flow = (
            pl.when(ap < ap_prev).then(aq)
            .when(ap == ap_prev).then(aq - aq_prev)
            .otherwise(-aq_prev)
            .fill_null(0.0)
        )
        ofi_exprs.append((bid_flow - ask_flow) * w[lvl - 1])

    tick_ofi = ofi_exprs[0]
    for e in ofi_exprs[1:]:
        tick_ofi = tick_ofi + e

    mid = 0.5 * (pl.col("bid_p1") + pl.col("ask_p1"))
    spread_bps = pl.when(mid > 0).then(((pl.col("ask_p1") - pl.col("bid_p1")) / mid) * 10_000.0).otherwise(999.0)
    q_sum1 = pl.col("bid_q1") + pl.col("ask_q1")
    book_imb = pl.when(q_sum1 > 0).then((pl.col("bid_q1") - pl.col("ask_q1")) / q_sum1).otherwise(0.0)
    microprice = pl.when(q_sum1 > 0).then(
        (pl.col("ask_p1") * pl.col("bid_q1") + pl.col("bid_p1") * pl.col("ask_q1")) / q_sum1
    ).otherwise(mid)
    microprice_bps = pl.when(mid > 0).then(((microprice - mid) / mid) * 10_000.0).otherwise(0.0)

    if has_l5:
        bid_top5 = sum(pl.col(f"bid_q{i}") for i in range(1, 6))
        ask_top5 = sum(pl.col(f"ask_q{i}") for i in range(1, 6))
        top5_ratio = pl.when((bid_top5 + ask_top5) > 0).then((bid_top5 - ask_top5) / (bid_top5 + ask_top5)).otherwise(0.0)
    else:
        top5_ratio = book_imb

    # Signed tick volume & return for causal VPIN & Kyle's Lambda
    d_mid = (mid - mid.shift(1)).fill_null(0.0)
    vol = pl.col("volume").fill_null(0.0) if "volume" in df.columns else (pl.col("bid_q1") + pl.col("ask_q1"))
    signed_vol = (
        pl.when(d_mid > 0).then(vol)
        .when(d_mid < 0).then(-vol)
        .otherwise(0.0)
    )

    out = (
        df.sort("event_ts")
        .with_columns(
            tick_ofi.alias("_tick_ofi"),
            mid.alias("midprice"),
            spread_bps.alias("spread_bps"),
            book_imb.alias("book_imbalance"),
            microprice_bps.alias("microprice_bps"),
            top5_ratio.alias("top5_depth_ratio"),
            d_mid.alias("_d_mid"),
            signed_vol.alias("_signed_vol"),
            vol.alias("_vol"),
        )
        # Time-based causal rolling OFI windows (10s, 30s, 60s)
        .rolling(index_column="event_ts", period="10s").agg(
            pl.col("_tick_ofi").sum().alias("lob_ofi_10s"),
        )
    )
    # Join time-based rolling windows cleanly back on event_ts
    base = (
        df.sort("event_ts")
        .with_columns(
            tick_ofi.alias("_tick_ofi"),
            mid.alias("midprice"),
            spread_bps.alias("spread_bps"),
            book_imb.alias("book_imbalance"),
            microprice_bps.alias("microprice_bps"),
            top5_ratio.alias("top5_depth_ratio"),
            d_mid.alias("_d_mid"),
            signed_vol.alias("_signed_vol"),
            vol.alias("_vol"),
        )
    )
    r10 = base.rolling(index_column="event_ts", period="10s").agg(pl.col("_tick_ofi").sum().alias("lob_ofi_10s"))
    r30 = base.rolling(index_column="event_ts", period="30s").agg(pl.col("_tick_ofi").sum().alias("lob_ofi_30s"))
    r60 = base.rolling(index_column="event_ts", period="60s").agg(pl.col("_tick_ofi").sum().alias("lob_ofi_60s"))

    base = base.with_columns(
        r10["lob_ofi_10s"],
        r30["lob_ofi_30s"],
        r60["lob_ofi_60s"],
        r30["lob_ofi_30s"].alias("lob_ofi"),
        (spread_bps <= cfg.max_spread_bps).alias("spread_gate_pass"),
    )

    # Causal VPIN (rolling |signed_vol| / rolling total_vol, z-scored causally)
    w_vpin = cfg.vpin_window_ticks
    w_kyle = cfg.kyle_window_ticks
    vpin_raw = (
        pl.col("_signed_vol").abs().rolling_sum(window_size=w_vpin, min_samples=5)
        / pl.col("_vol").rolling_sum(window_size=w_vpin, min_samples=5).clip(lower_bound=1e-6)
    )
    base = base.with_columns(vpin_raw.alias("_vpin_raw")).with_columns(
        (
            (pl.col("_vpin_raw") - pl.col("_vpin_raw").rolling_mean(window_size=w_vpin, min_samples=10))
            / pl.col("_vpin_raw").rolling_std(window_size=w_vpin, min_samples=10).clip(lower_bound=1e-6)
        ).fill_null(0.0).alias("vpin_z"),
        (
            (pl.col("_d_mid") * pl.col("_signed_vol")).rolling_sum(window_size=w_kyle, min_samples=10)
            / (pl.col("_signed_vol") ** 2).rolling_sum(window_size=w_kyle, min_samples=10).clip(lower_bound=1e-6)
            * 10_000.0
        ).fill_null(0.0).alias("kyle_lambda"),
    )
    return base.drop(["_tick_ofi", "_d_mid", "_signed_vol", "_vol", "_vpin_raw"])


def normalize_lob_schema(pl_df: pl.DataFrame) -> pl.DataFrame:
    """Normalize Upstox V3 lob_logger.py schema (timestamp_ms, bid_p_1..5, ltq) to canonical L2 schema."""
    rename_map: dict[str, str] = {}
    for lvl in range(1, 6):
        for side in ("bid", "ask"):
            for kind in ("p", "q"):
                src = f"{side}_{kind}_{lvl}"
                dst = f"{side}_{kind}{lvl}"
                if src in pl_df.columns and dst not in pl_df.columns:
                    rename_map[src] = dst
    if "ltq" in pl_df.columns and "volume" not in pl_df.columns:
        rename_map["ltq"] = "volume"
    if rename_map:
        pl_df = pl_df.rename(rename_map)

    if "event_ts" not in pl_df.columns and "timestamp_ms" in pl_df.columns:
        pl_df = pl_df.with_columns(
            pl.from_epoch(pl.col("timestamp_ms"), time_unit="ms")
            .dt.replace_time_zone("UTC")
            .dt.convert_time_zone("Asia/Kolkata")
            .alias("event_ts")
        )
    if "symbol" in pl_df.columns:
        from trading.observation.universe import resolve_canonical_lob_symbol

        sym_upper = pl_df["symbol"].cast(pl.String).str.strip_chars().str.to_uppercase()
        unique_syms = sym_upper.unique().drop_nulls().to_list()
        remap = {str(s): resolve_canonical_lob_symbol(str(s)) for s in unique_syms}
        pl_df = pl_df.with_columns(
            sym_upper.replace(remap).alias("symbol")
        )
    return pl_df


def extract_causal_lob_features(
    lob_df: pl.DataFrame | pd.DataFrame,
    *,
    config: LobFeatureConfig | None = None,
) -> pl.DataFrame:
    """Extract causal L2 LOB features + NIFTY_FUT lead-lag aligned strictly by event_ts."""
    cfg = config or LobFeatureConfig()
    pl_df = pl.from_pandas(lob_df) if isinstance(lob_df, pd.DataFrame) else lob_df
    if pl_df.is_empty():
        return pl_df

    pl_df = normalize_lob_schema(pl_df)
    pl_df = pl_df.with_columns(
        pl.col("symbol").cast(pl.String).str.strip_chars().str.to_uppercase(),
        pl.col("event_ts").cast(pl.Datetime("us", "Asia/Kolkata")) if pl_df.schema["event_ts"].time_zone is None else pl.col("event_ts"),
    ).sort(["symbol", "event_ts"])

    # Compute per-symbol features
    parts = [
        _compute_single_symbol_lob(grp, cfg)
        for grp in pl_df.partition_by("symbol", maintain_order=True)
    ]
    feat_df = pl.concat(parts, how="vertical_relaxed")

    # Cross-asset NIFTY_FUT lead-lag (strict backward asof join, tolerance <= 5s, no stale forward-fill)
    fut_df = feat_df.filter(pl.col("symbol") == cfg.nifty_fut_symbol).sort("event_ts")
    if not fut_df.is_empty():
        fut_feats = fut_df.select(
            pl.col("event_ts"),
            (
                (pl.col("midprice") - pl.col("midprice").shift(1))
                / pl.col("midprice").shift(1).clip(lower_bound=1e-6)
                * 10_000.0
            ).fill_null(0.0).alias("nifty_fut_impulse_bps"),
            pl.col("lob_ofi_10s").alias("nifty_fut_ofi"),
        )
        feat_df = (
            feat_df.sort("event_ts")
            .join_asof(
                fut_feats,
                on="event_ts",
                strategy="backward",
                tolerance=cfg.nifty_asof_tolerance,
            )
            .with_columns(
                pl.col("nifty_fut_impulse_bps").fill_null(0.0),
                pl.col("nifty_fut_ofi").fill_null(0.0),
            )
            .sort(["symbol", "event_ts"])
        )
    else:
        feat_df = feat_df.with_columns(
            pl.lit(0.0).alias("nifty_fut_impulse_bps"),
            pl.lit(0.0).alias("nifty_fut_ofi"),
        )

    return feat_df
