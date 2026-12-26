"""Run Phase 4 Institutional Go / No-Go Scorecard on Development Slice ONLY.

Keep Holdout Vault locked unless ALL Stage 1 Development gates pass.
"""

from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path

import numpy as np
import pandas as pd

from alpha.regime import compute_causal_regime_features, generate_structural_m1_sleeves
from alpha.screener import ScreenerConfig, StocksInPlayScreener
from core.costs import BrokerPreset, LiquidityTier
from core.data_pipeline import ParquetDataPipeline
from ml.labeling import TripleBarrierConfig, build_triple_barrier_events
from validation.suite import evaluate_promotion_gates


def main() -> None:
    split = json.loads(Path("experiments/holdout_split.json").read_text(encoding="utf-8"))
    dev_start, dev_end = split["dev_start"], split["dev_end"]

    pipe = ParquetDataPipeline()
    ohlcv_pl = pipe.load_polars(
        "data/paper/ohlcv_5m_20220101_20261208.parquet",
        start_ts=dev_start,
        end_ts=f"{dev_end} 23:59:59",
        columns=["timestamp", "symbol", "open", "high", "low", "close", "volume"],
    )
    df = pipe.to_pandas_zero_copy(ohlcv_pl)
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    dev_dates = sorted(df["timestamp"].dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d").unique())

    sc_df = StocksInPlayScreener(ScreenerConfig(min_rvol=1.5, min_atr_14d_bps=100.0, top_k=10)).score_bars(df)
    reg_df = compute_causal_regime_features(sc_df)
    slv_df = generate_structural_m1_sleeves(reg_df)
    slv_df["tier3b_bo_sig"] = np.where(slv_df["m1_sleeve_name"] == "M1_BREAKOUT", slv_df["m1_sleeve_dir"], 0)

    ev_navia = build_triple_barrier_events(
        slv_df,
        signal_col="tier3b_bo_sig",
        config=TripleBarrierConfig(preset=BrokerPreset.NAVIA_ZERO, liquidity_tier=LiquidityTier.NIFTY50, horizon_bars=80, reward_risk_ratio=10.0),
    )

    scorecard = evaluate_promotion_gates(
        dev_events=ev_navia,
        dev_dates=dev_dates,
        placebo_net_exp_bps=-7.63,
        leakage_tests_passed=True,
        chaos_tests_passed=True,
        allow_holdout_unlock=False,
    )
    print(json.dumps(asdict(scorecard), indent=2, default=str))


if __name__ == "__main__":
    main()
