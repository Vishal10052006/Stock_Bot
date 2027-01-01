"""Empirical 5-level order-book depth slippage model and conservative fallback.

Guarantees:
- Computes depth-walk VWAP slippage over up to 5 visible bid/ask levels:
  ``slippage_bps = (fill_vwap - mid) / mid * 1e4`` for BUY (mirrored for SELL),
  inherently including the quoted half-spread plus book impact.
- Never silently assumes a fill beyond visible 5-level depth: sets
  ``exceeds_depth = True`` and applies a punitive configurable extrapolation
  multiplier when order notional exceeds top-5 liquidity.
- Keeps execution latency penalty explicitly unset-with-warning (0.0 bps) unless
  a calibrated ``latency_ms`` is provided.
- Falls back to a clearly labelled conservative liquidity-tier config table
  until at least 5 real recorded sessions exist in the calibration table.

Does not guarantee:
- Accurate queue priority or hidden iceberg liquidity; models aggressive
  marketable fills walking displayed 5-level quotes only.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time
from functools import lru_cache
import json
import logging
import math
from pathlib import Path
from typing import Any, Sequence
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_IST = ZoneInfo("Asia/Kolkata")
_DEFAULT_SLIPPAGE_JSON = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "slippage"
    / "nse_intraday_slippage.json"
)
DEFAULT_DEPTH_TABLE_PATH = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "calibration"
    / "slippage_depth_table.parquet"
)
NOTIONAL_TIERS_INR: tuple[float, ...] = (25_000.0, 100_000.0, 500_000.0)


@lru_cache(maxsize=4)
def load_slippage_schedule(path: str | Path | None = None) -> dict[str, Any]:
    """Load slippage config including conservative fallback tiers."""
    target = Path(path).resolve() if path is not None else _DEFAULT_SLIPPAGE_JSON.resolve()
    return json.loads(target.read_text(encoding="utf-8"))


def ist_bucket_30m(ts_or_bucket: str | pd.Timestamp | datetime) -> str:
    """Normalize a timestamp or string label into a canonical NSE 30-min IST bucket."""
    if isinstance(ts_or_bucket, str):
        stripped = ts_or_bucket.strip()
        # Already formatted e.g. '09:15-09:45'
        if len(stripped) == 11 and stripped[2] == ":" and stripped[5] == "-" and stripped[8] == ":":
            return stripped
        ts = pd.Timestamp(stripped)
    else:
        ts = pd.Timestamp(ts_or_bucket)

    if ts.tzinfo is None:
        ts = ts.tz_localize(_IST)
    else:
        ts = ts.tz_convert(_IST)

    # Anchor NSE 30-minute buckets from 09:15 IST
    open_mins = 9 * 60 + 15
    close_mins = 15 * 60 + 30
    cur_mins = ts.hour * 60 + ts.minute
    if cur_mins < open_mins:
        cur_mins = open_mins
    if cur_mins >= close_mins:
        cur_mins = close_mins - 1
    bucket_idx = (cur_mins - open_mins) // 30
    start_mins = open_mins + bucket_idx * 30
    end_mins = min(close_mins, start_mins + 30)
    return f"{start_mins // 60:02d}:{start_mins % 60:02d}-{end_mins // 60:02d}:{end_mins % 60:02d}"


def _nearest_notional_tier(notional: float, tiers: Sequence[float] = NOTIONAL_TIERS_INR) -> float:
    val = float(notional)
    return float(min(tiers, key=lambda t: abs(float(t) - val)))


def _is_open_close_bucket(bucket_30m: str) -> bool:
    return bucket_30m in {"09:15-09:45", "15:15-15:30"}


@dataclass(frozen=True, slots=True)
class BookWalkResult:
    """Result of walking top-5 visible book levels for one notional and side."""

    side: str
    mid_price: float
    quoted_half_spread_bps: float
    fill_vwap: float
    slippage_bps: float
    covered_notional: float
    total_visible_notional: float
    exceeds_depth: bool


def walk_order_book_5l(
    bids: Sequence[tuple[float, float]],
    asks: Sequence[tuple[float, float]],
    notional: float,
    side: str,
    *,
    extrapolation_multiplier: float = 2.0,
    minimum_unfilled_penalty_bps: float = 10.0,
) -> BookWalkResult:
    """Walk up to 5 visible levels on ask (BUY) or bid (SELL) and compute slippage vs mid.

    If target ``notional`` exceeds visible 5-level depth, ``exceeds_depth`` is True
    and unfilled notional is priced using a punitive extrapolation rather than
    assuming a full fill at displayed liquidity.
    """
    side_norm = side.strip().upper()
    if side_norm in {"LONG", "BUY"}:
        side_norm = "BUY"
    elif side_norm in {"SHORT", "SELL"}:
        side_norm = "SELL"
    else:
        raise ValueError(f"Invalid side: {side!r}")

    if not math.isfinite(float(notional)) or float(notional) <= 0:
        raise ValueError(f"notional must be finite and positive, got {notional!r}")

    clean_bids = [(float(p), float(q)) for p, q in bids[:5] if float(p) > 0 and float(q) > 0]
    clean_asks = [(float(p), float(q)) for p, q in asks[:5] if float(p) > 0 and float(q) > 0]
    if not clean_bids or not clean_asks:
        raise ValueError("Book must contain positive bid and ask level(s)")

    best_bid = max(p for p, _ in clean_bids)
    best_ask = min(p for p, _ in clean_asks)
    if best_ask <= best_bid:
        raise ValueError(f"Invalid crossed/locked top of book: bid={best_bid}, ask={best_ask}")

    mid = 0.5 * (best_bid + best_ask)
    half_spread_bps = ((best_ask - best_bid) / (2.0 * mid)) * 10_000.0

    # Sort ask ascending for BUY, bid descending for SELL
    levels = (
        sorted(clean_asks, key=lambda x: x[0])
        if side_norm == "BUY"
        else sorted(clean_bids, key=lambda x: x[0], reverse=True)
    )

    remaining_notional = float(notional)
    filled_notional = 0.0
    filled_qty = 0.0
    total_visible_notional = sum(p * q for p, q in levels)
    worst_px = levels[-1][0]

    for lvl_px, lvl_qty in levels:
        if remaining_notional <= 1e-9:
            break
        lvl_notional = lvl_px * lvl_qty
        take_notional = min(remaining_notional, lvl_notional)
        take_qty = take_notional / lvl_px
        filled_notional += take_notional
        filled_qty += take_qty
        remaining_notional -= take_notional
        worst_px = lvl_px

    exceeds_depth = remaining_notional > 1e-6
    if exceeds_depth:
        # Punitive extrapolation beyond worst visible level; never assume free liquidity.
        worst_move_frac = max(
            abs(worst_px - mid) / mid,
            float(minimum_unfilled_penalty_bps) / 10_000.0,
        )
        punitive_dist_frac = worst_move_frac * float(extrapolation_multiplier)
        if side_norm == "BUY":
            extrap_px = mid * (1.0 + punitive_dist_frac)
        else:
            extrap_px = max(1e-6, mid * (1.0 - punitive_dist_frac))
        filled_notional += remaining_notional
        filled_qty += remaining_notional / extrap_px

    fill_vwap = filled_notional / filled_qty
    if side_norm == "BUY":
        slip_bps = ((fill_vwap - mid) / mid) * 10_000.0
    else:
        slip_bps = ((mid - fill_vwap) / mid) * 10_000.0

    return BookWalkResult(
        side=side_norm,
        mid_price=mid,
        quoted_half_spread_bps=half_spread_bps,
        fill_vwap=fill_vwap,
        slippage_bps=max(0.0, float(slip_bps)),
        covered_notional=total_visible_notional if exceeds_depth else float(notional),
        total_visible_notional=total_visible_notional,
        exceeds_depth=exceeds_depth,
    )


def build_slippage_table_from_depth(
    depth_df: pd.DataFrame,
    *,
    output_path: str | Path | None = None,
    notional_tiers_inr: Sequence[float] = NOTIONAL_TIERS_INR,
    extrapolation_multiplier: float = 2.0,
    minimum_unfilled_penalty_bps: float = 10.0,
) -> pd.DataFrame:
    """Aggregate recorded 5-level depth frames into per-(symbol, bucket, tier, side) stats.

    Accepts either long-format rows matching ``market_data.contracts.decoded_schema.DEPTH_SCHEMA``
    (``symbol``, ``level``, ``side`` ('BID'|'ASK'), ``price``, ``qty``, ``recv_ts_wall_ns``,
    optional ``is_snapshot``, ``current_ts_ms``/``ltt_ms``) OR wide rows with
    ``bid_p1..bid_p5, bid_q1..bid_q5, ask_p1..ask_p5, ask_q1..ask_q5``.
    """
    required_cols = {"symbol"}
    if not required_cols.issubset(depth_df.columns):
        raise ValueError(f"depth_df missing required columns: {required_cols - set(depth_df.columns)}")

    if depth_df.empty:
        return pd.DataFrame(
            columns=[
                "symbol",
                "time_bucket_30m",
                "notional_tier_inr",
                "side",
                "median_slippage_bps",
                "p90_slippage_bps",
                "quoted_half_spread_median_bps",
                "exceeds_depth",
                "exceeds_depth_rate",
                "session_count",
                "sample_count",
                "source",
            ]
        )

    working = depth_df.copy()
    if "is_snapshot" in working.columns:
        working = working[~working["is_snapshot"].fillna(False).astype(bool)]

    if "recv_ts_wall_ns" in working.columns:
        ts_series = pd.to_datetime(working["recv_ts_wall_ns"], unit="ns", utc=True).dt.tz_convert(_IST)
    elif "timestamp" in working.columns:
        ts_raw = pd.to_datetime(working["timestamp"], utc=False)
        ts_series = ts_raw.dt.tz_localize(_IST) if ts_raw.dt.tz is None else ts_raw.dt.tz_convert(_IST)
    elif "current_ts_ms" in working.columns:
        ts_series = pd.to_datetime(working["current_ts_ms"], unit="ms", utc=True).dt.tz_convert(_IST)
    else:
        raise ValueError("depth_df requires 'recv_ts_wall_ns', 'timestamp', or 'current_ts_ms'")

    working["_ist_ts"] = ts_series
    working["_session_date"] = ts_series.dt.strftime("%Y-%m-%d")
    working["_bucket_30m"] = [ist_bucket_30m(t) for t in ts_series]

    records: list[dict[str, Any]] = []
    if {"level", "side", "price", "qty"}.issubset(working.columns):
        # Long format from D2 depth contract
        snap_key = ["symbol", "_session_date", "_bucket_30m", "_ist_ts"]
        if "seq" in working.columns:
            snap_key.append("seq")
        for key, grp in working.groupby(snap_key, sort=False):
            sym = str(key[0]).upper()
            sdate = str(key[1])
            bucket = str(key[2])
            side_upper = grp["side"].astype(str).str.upper()
            bid_df = grp[side_upper == "BID"].sort_values("level")
            ask_df = grp[side_upper == "ASK"].sort_values("level")
            bids = list(zip(bid_df["price"].astype(float), bid_df["qty"].astype(float)))
            asks = list(zip(ask_df["price"].astype(float), ask_df["qty"].astype(float)))
            if not bids or not asks or asks[0][0] <= bids[0][0]:
                continue
            for n_tier in notional_tiers_inr:
                for order_side in ("BUY", "SELL"):
                    try:
                        res = walk_order_book_5l(
                            bids,
                            asks,
                            float(n_tier),
                            order_side,
                            extrapolation_multiplier=extrapolation_multiplier,
                            minimum_unfilled_penalty_bps=minimum_unfilled_penalty_bps,
                        )
                    except ValueError:
                        continue
                    records.append(
                        {
                            "symbol": sym,
                            "session_date": sdate,
                            "time_bucket_30m": bucket,
                            "notional_tier_inr": float(n_tier),
                            "side": order_side,
                            "slippage_bps": res.slippage_bps,
                            "half_spread_bps": res.quoted_half_spread_bps,
                            "exceeds_depth_flag": float(1.0 if res.exceeds_depth else 0.0),
                        }
                    )
    else:
        # Wide format fallback
        for row in working.itertuples(index=False):
            bids = [
                (float(getattr(row, f"bid_p{i}", 0.0)), float(getattr(row, f"bid_q{i}", 0.0)))
                for i in range(1, 6)
            ]
            asks = [
                (float(getattr(row, f"ask_p{i}", 0.0)), float(getattr(row, f"ask_q{i}", 0.0)))
                for i in range(1, 6)
            ]
            bids = [(p, q) for p, q in bids if p > 0 and q > 0]
            asks = [(p, q) for p, q in asks if p > 0 and q > 0]
            if not bids or not asks or asks[0][0] <= bids[0][0]:
                continue
            for n_tier in notional_tiers_inr:
                for order_side in ("BUY", "SELL"):
                    res = walk_order_book_5l(
                        bids,
                        asks,
                        float(n_tier),
                        order_side,
                        extrapolation_multiplier=extrapolation_multiplier,
                        minimum_unfilled_penalty_bps=minimum_unfilled_penalty_bps,
                    )
                    records.append(
                        {
                            "symbol": str(row.symbol).upper(),
                            "session_date": str(row._session_date),
                            "time_bucket_30m": str(row._bucket_30m),
                            "notional_tier_inr": float(n_tier),
                            "side": order_side,
                            "slippage_bps": res.slippage_bps,
                            "half_spread_bps": res.quoted_half_spread_bps,
                            "exceeds_depth_flag": float(1.0 if res.exceeds_depth else 0.0),
                        }
                    )

    raw_walks = pd.DataFrame(records)
    if raw_walks.empty:
        return build_slippage_table_from_depth(depth_df.iloc[0:0], output_path=output_path)

    agg = (
        raw_walks.groupby(
            ["symbol", "time_bucket_30m", "notional_tier_inr", "side"],
            as_index=False,
        )
        .agg(
            median_slippage_bps=("slippage_bps", "median"),
            p90_slippage_bps=("slippage_bps", lambda s: float(np.percentile(s, 90))),
            quoted_half_spread_median_bps=("half_spread_bps", "median"),
            exceeds_depth_rate=("exceeds_depth_flag", "mean"),
            session_count=("session_date", "nunique"),
            sample_count=("slippage_bps", "count"),
        )
    )
    agg["exceeds_depth"] = agg["exceeds_depth_rate"] > 0.0
    agg["source"] = "RECORDED_DEPTH"

    if output_path is not None:
        out_p = Path(output_path)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        agg.to_parquet(out_p, index=False)

    return agg


@dataclass(frozen=True, slots=True)
class SlippageQuote:
    """Detailed output of an expected slippage query."""

    symbol: str
    time_bucket_30m: str
    notional: float
    side: str
    slippage_bps: float
    p90_slippage_bps: float
    source: str
    session_count: int
    exceeds_depth: bool
    latency_ms: float | None
    latency_penalty_bps: float
    tier_used: str | None
    warning: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class SlippageValue(float):
    """Numeric ``float`` carrying empirical slippage provenance attributes."""

    quote: SlippageQuote
    slippage_bps: float
    p90_slippage_bps: float
    source: str
    session_count: int
    exceeds_depth: bool
    latency_ms: float | None
    latency_penalty_bps: float
    tier_used: str | None
    warning: str | None

    def __new__(cls, quote: SlippageQuote) -> "SlippageValue":
        obj = super().__new__(cls, quote.slippage_bps)
        obj.quote = quote
        obj.slippage_bps = quote.slippage_bps
        obj.p90_slippage_bps = quote.p90_slippage_bps
        obj.source = quote.source
        obj.session_count = quote.session_count
        obj.exceeds_depth = quote.exceeds_depth
        obj.latency_ms = quote.latency_ms
        obj.latency_penalty_bps = quote.latency_penalty_bps
        obj.tier_used = quote.tier_used
        obj.warning = quote.warning
        return obj

    def to_dict(self) -> dict[str, Any]:
        return self.quote.to_dict()


def _fallback_slippage_from_config(
    *,
    symbol: str,
    bucket_30m: str,
    notional: float,
    side_norm: str,
    tier: str | None,
    latency_ms: float | None,
    mid_move_bps_per_sqrt_sec: float | None,
    session_count: int,
    schedule_path: str | Path | None = None,
) -> SlippageQuote:
    sched = load_slippage_schedule(schedule_path)
    fb = sched["fallback_tier_table"]
    chosen_tier = (tier or fb.get("default_tier", "medium")).strip().lower()
    tiers = fb["tiers"]
    if chosen_tier not in tiers:
        raise ValueError(f"Unknown liquidity tier {chosen_tier!r}; expected {sorted(tiers.keys())}")
    tier_entry = tiers[chosen_tier]

    by_notional = {float(k): float(v) for k, v in tier_entry["per_leg_bps_by_notional"].items()}
    nearest_n = _nearest_notional_tier(notional, sorted(by_notional.keys()))
    base_bps = by_notional[nearest_n]
    if float(notional) > max(by_notional.keys()):
        # Scale smoothly up if larger than max fallback tier
        base_bps *= float(notional) / max(by_notional.keys())
    if _is_open_close_bucket(bucket_30m):
        base_bps *= float(fb.get("open_close_multiplier", 1.5))

    lat_bps, warn_msg = _compute_latency_penalty(latency_ms, mid_move_bps_per_sqrt_sec, sched)
    if session_count < int(sched["empirical_depth_model"].get("min_sessions_for_empirical", 5)):
        sess_note = f"Using {fb['source_label']} (sessions_recorded={session_count} < 5 required)."
        warn_msg = f"{sess_note} {warn_msg}".strip() if warn_msg else sess_note

    total_bps = base_bps + lat_bps
    p90_bps = base_bps * float(tier_entry.get("p90_multiplier", 1.75)) + lat_bps

    return SlippageQuote(
        symbol=symbol.upper(),
        time_bucket_30m=bucket_30m,
        notional=float(notional),
        side=side_norm,
        slippage_bps=float(total_bps),
        p90_slippage_bps=float(p90_bps),
        source=str(fb["source_label"]),
        session_count=session_count,
        exceeds_depth=False,
        latency_ms=latency_ms,
        latency_penalty_bps=lat_bps,
        tier_used=chosen_tier,
        warning=warn_msg,
    )


def _compute_latency_penalty(
    latency_ms: float | None,
    mid_move_bps_per_sqrt_sec: float | None,
    sched: dict[str, Any],
) -> tuple[float, str | None]:
    lat_cfg = sched.get("latency_penalty", {})
    eff_lat = latency_ms if latency_ms is not None else lat_cfg.get("latency_ms")
    if eff_lat is None:
        warn = (
            "latency_ms is UNSET (latency penalty = 0.0 bps) until Navia round-trip "
            "order latency is empirically measured."
        )
        logger.warning(warn)
        return 0.0, warn

    lat_val = float(eff_lat)
    if not math.isfinite(lat_val) or lat_val < 0:
        raise ValueError(f"latency_ms must be finite and >= 0, got {eff_lat!r}")
    move_rate = (
        float(mid_move_bps_per_sqrt_sec)
        if mid_move_bps_per_sqrt_sec is not None
        else float(lat_cfg.get("default_mid_move_bps_per_sqrt_sec", 1.5))
    )
    return float(move_rate * math.sqrt(lat_val / 1000.0)), None


def estimate_slippage(
    symbol: str,
    time_bucket_30m: str | pd.Timestamp | datetime,
    notional: float,
    side: str,
    *,
    depth_table: pd.DataFrame | None = None,
    depth_table_path: str | Path | None = None,
    min_sessions: int | None = None,
    latency_ms: float | None = None,
    mid_move_bps_per_sqrt_sec: float | None = None,
    tier: str | None = None,
    percentile: str = "median",
    schedule_path: str | Path | None = None,
) -> SlippageQuote:
    """Estimate expected slippage (bps per leg) from recorded depth or conservative fallback."""
    sym_norm = str(symbol).strip().upper()
    if not sym_norm:
        raise ValueError("symbol must not be empty")
    side_norm = side.strip().upper()
    if side_norm in {"LONG", "BUY"}:
        side_norm = "BUY"
    elif side_norm in {"SHORT", "SELL"}:
        side_norm = "SELL"
    else:
        raise ValueError(f"Invalid side: {side!r}")
    if not math.isfinite(float(notional)) or float(notional) <= 0:
        raise ValueError(f"notional must be finite and positive, got {notional!r}")

    bucket = ist_bucket_30m(time_bucket_30m)
    sched = load_slippage_schedule(schedule_path)
    req_sessions = (
        int(min_sessions)
        if min_sessions is not None
        else int(sched["empirical_depth_model"].get("min_sessions_for_empirical", 5))
    )

    tbl = depth_table
    if tbl is None:
        candidate = Path(depth_table_path) if depth_table_path is not None else DEFAULT_DEPTH_TABLE_PATH
        if candidate.is_file():
            tbl = pd.read_parquet(candidate)

    observed_sessions = 0
    if tbl is not None and not tbl.empty:
        sym_rows = tbl[(tbl["symbol"].astype(str).str.upper() == sym_norm) & (tbl["side"].astype(str).str.upper() == side_norm)]
        if not sym_rows.empty and "session_count" in sym_rows.columns:
            observed_sessions = int(sym_rows["session_count"].max())

        if observed_sessions >= req_sessions and not sym_rows.empty:
            bucket_rows = sym_rows[sym_rows["time_bucket_30m"] == bucket]
            candidates = bucket_rows if not bucket_rows.empty else sym_rows
            avail_tiers = sorted(float(x) for x in candidates["notional_tier_inr"].unique())
            nearest_t = _nearest_notional_tier(float(notional), avail_tiers)
            row = candidates[candidates["notional_tier_inr"] == nearest_t].iloc[0]

            med_bps = float(row["median_slippage_bps"])
            p90_bps = float(row["p90_slippage_bps"])
            chosen_bps = p90_bps if percentile == "p90" else med_bps
            lat_bps, lat_warn = _compute_latency_penalty(latency_ms, mid_move_bps_per_sqrt_sec, sched)
            exceeds = bool(row.get("exceeds_depth", False))
            if float(notional) > max(NOTIONAL_TIERS_INR) and row.get("exceeds_depth", False):
                exceeds = True
            return SlippageQuote(
                symbol=sym_norm,
                time_bucket_30m=bucket,
                notional=float(notional),
                side=side_norm,
                slippage_bps=chosen_bps + lat_bps,
                p90_slippage_bps=p90_bps + lat_bps,
                source="RECORDED_DEPTH",
                session_count=observed_sessions,
                exceeds_depth=exceeds,
                latency_ms=latency_ms,
                latency_penalty_bps=lat_bps,
                tier_used=None,
                warning=lat_warn,
            )

    return _fallback_slippage_from_config(
        symbol=sym_norm,
        bucket_30m=bucket,
        notional=float(notional),
        side_norm=side_norm,
        tier=tier,
        latency_ms=latency_ms,
        mid_move_bps_per_sqrt_sec=mid_move_bps_per_sqrt_sec,
        session_count=observed_sessions,
        schedule_path=schedule_path,
    )


def expected_slippage_bps(
    symbol: str,
    time_bucket_30m: str | pd.Timestamp | datetime,
    notional: float,
    side: str,
    *,
    depth_table: pd.DataFrame | None = None,
    depth_table_path: str | Path | None = None,
    min_sessions: int | None = None,
    latency_ms: float | None = None,
    mid_move_bps_per_sqrt_sec: float | None = None,
    tier: str | None = None,
    percentile: str = "median",
    schedule_path: str | Path | None = None,
) -> SlippageValue:
    """Return per-leg expected slippage in bps (a ``float`` carrying source & metadata)."""
    quote = estimate_slippage(
        symbol=symbol,
        time_bucket_30m=time_bucket_30m,
        notional=notional,
        side=side,
        depth_table=depth_table,
        depth_table_path=depth_table_path,
        min_sessions=min_sessions,
        latency_ms=latency_ms,
        mid_move_bps_per_sqrt_sec=mid_move_bps_per_sqrt_sec,
        tier=tier,
        percentile=percentile,
        schedule_path=schedule_path,
    )
    return SlippageValue(quote)
