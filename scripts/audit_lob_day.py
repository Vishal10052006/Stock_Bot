"""Day-1 / Daily L2 LOB Capture Integrity Audit & Phase 5 Dry Run."""

from __future__ import annotations

from datetime import time as dt_time
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import polars as pl

from alpha.lob_features import extract_causal_lob_features, normalize_lob_schema
from research.lob_passive_eval import PassiveEvalConfig, evaluate_passive_vs_taker_lob

_INDEX_SYMBOLS = frozenset({"NIFTY_50", "NIFTY 50", "INDIA_VIX", "INDIA VIX"})
_REG_OPEN_IST = dt_time(9, 15, 0)
_REG_CLOSE_IST = dt_time(15, 30, 0)


def audit_lob_directory(lob_dir: str | Path) -> dict[str, object]:
    p_dir = Path(lob_dir)
    files = sorted(p_dir.glob("*.parquet"))
    if not files:
        return {"status": "NO_PARQUET_FILES_FOUND", "lob_dir": str(p_dir)}

    raw_frames = [pl.read_parquet(f) for f in files]
    raw_df = pl.concat(raw_frames, how="vertical_relaxed")
    norm_df = (
        normalize_lob_schema(raw_df)
        .sort(["symbol", "event_ts"])
        .unique(subset=["symbol", "event_ts"], keep="first", maintain_order=True)
    )

    per_symbol: list[dict[str, object]] = []
    for grp in norm_df.partition_by("symbol", maintain_order=True):
        sym = str(grp["symbol"][0])
        ts_arr = grp["event_ts"].to_pandas()
        if getattr(ts_arr.dt, "tz", None) is not None:
            ts_ist = ts_arr.dt.tz_convert("Asia/Kolkata")
        else:
            ts_ist = ts_arr
        tod = ts_ist.dt.time
        reg_ts = ts_ist[(tod >= _REG_OPEN_IST) & (tod <= _REG_CLOSE_IST)]
        gaps = reg_ts.diff().dt.total_seconds().dropna()
        max_gap_s = float(gaps.max()) if len(gaps) else 0.0
        drops_gt_30s = int((gaps > 30.0).sum())

        bid1 = grp["bid_p1"].cast(pl.Float64).to_numpy()
        ask1 = grp["ask_p1"].cast(pl.Float64).to_numpy()
        mid = 0.5 * (bid1 + ask1)
        if sym.upper() in _INDEX_SYMBOLS:
            crossed = 0
        else:
            crossed = int(np.sum((~np.isfinite(bid1)) | (~np.isfinite(ask1)) | (bid1 >= ask1) | (bid1 <= 0) | (ask1 <= 0)))
        valid_book = np.isfinite(bid1) & np.isfinite(ask1) & np.isfinite(mid) & (mid > 0) & (bid1 > 0) & (ask1 > bid1)
        spread = np.full(len(mid), np.nan, dtype=np.float64)
        np.divide((ask1 - bid1) * 10_000.0, mid, out=spread, where=valid_book)
        valid_sp = spread[np.isfinite(spread)]

        depth_pct = {}
        for lvl in range(1, 6):
            bc = f"bid_q{lvl}"
            ac = f"ask_q{lvl}"
            if bc in grp.columns and ac in grp.columns:
                ok = (grp[bc].fill_null(0.0) > 0) & (grp[ac].fill_null(0.0) > 0)
                depth_pct[f"L{lvl}_pct"] = round(float(ok.mean()) * 100.0, 2)

        per_symbol.append(
            {
                "symbol": sym,
                "rows": grp.height,
                "first_ts_ist": str(ts_arr.iloc[0]),
                "last_ts_ist": str(ts_arr.iloc[-1]),
                "max_gap_sec": round(max_gap_s, 3),
                "ws_drops_gt_30s": drops_gt_30s,
                "crossed_or_zero_books": crossed,
                "median_spread_bps": round(float(np.median(valid_sp)), 2) if len(valid_sp) else None,
                "p95_spread_bps": round(float(np.percentile(valid_sp, 95)), 2) if len(valid_sp) else None,
                "depth_nonzero_pct": depth_pct,
            }
        )

    # Dry run alpha/lob_features.py
    feat_pl = extract_causal_lob_features(norm_df)
    feat_pd = feat_pl.to_pandas()
    nan_counts = {
        c: int(feat_pd[c].isna().sum())
        for c in ("lob_ofi", "microprice_bps", "vpin_z", "kyle_lambda", "nifty_fut_impulse_bps")
        if c in feat_pd.columns
    }
    fut_nonzero = float((feat_pd["nifty_fut_impulse_bps"] != 0.0).mean() * 100.0) if "nifty_fut_impulse_bps" in feat_pd.columns else 0.0

    # Dry run research/lob_passive_eval.py (diagnostic_baseline only)
    feat_pd["signal_dir"] = np.where(np.arange(len(feat_pd)) % 10 == 2, 1, 0)
    passive_rep = evaluate_passive_vs_taker_lob(feat_pd, config=PassiveEvalConfig(paper_trading=True))

    return {
        "status": "AUDITED",
        "lob_dir": str(p_dir),
        "total_rows": norm_df.height,
        "symbol_count": len(per_symbol),
        "per_symbol": per_symbol,
        "lob_features_nan_counts": nan_counts,
        "nifty_fut_nonzero_match_pct": round(fut_nonzero, 2),
        "passive_eval_dry_run_diagnostic": passive_rep.to_dict(),
    }


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else "data/lob_logs/2023-11-15"
    print(json.dumps(audit_lob_directory(target), indent=2))
