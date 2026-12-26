"""Unified Phase 3 causal 5m feature pipeline (zero leakage, per-symbol isolated).

Guarantees:
- Computes causal session VWAP + volume-weighted std bands (vwap_std, *_1s, *_2s,
  vwap_zscore), causal 5m tick-rule/CLV session CVD (cvd_5m, cvd_5m_zscore,
  cvd_5m_slope_5), IndicatorEngine trend/momentum/volatility/volume/structure,
  causal regime (CHOP, ADX, clock_window), Stocks-in-Play screener features, and
  causal corporate-action flags.
- Excludes kyle_lambda, kyle_lambda_bps, roll_spread, and roll_spread_bps on 5m OHLCV
  bars (kyle_lambda stays strictly isolated to L2 tick/LOB pipelines in alpha/lob_features.py).

Does not guarantee:
- Predictive profitability without passing alpha/feature_gate.py and EdgeGate.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from alpha.regime import RegimeConfig, compute_causal_regime_features
from alpha.screener import ScreenerConfig, StocksInPlayScreener
from market.data.historical.corporate_actions_engine import attach_causal_corp_action_context_to_5m
from market.indicators.engine import IndicatorEngine
from market.indicators.trend import vwap_bands
from market.indicators.volume import cvd_5m_indicators


EXCLUDED_5M_FEATURES: frozenset[str] = frozenset(
    {
        "kyle_lambda",
        "kyle_lambda_bps",
        "roll_spread",
        "roll_spread_bps",
    }
)

PHASE3_CANDIDATE_FEATURES: tuple[str, ...] = (
    "ema_9",
    "ema_20",
    "ema_50",
    "rsi_14",
    "roc_14",
    "atr_14",
    "bb_width",
    "realized_volatility_20",
    "rvol_20",
    "volume_change_1",
    "vwap_distance_pct",
    "vwap_std",
    "vwap_zscore",
    "vwap_atr_z",
    "cvd_5m",
    "cvd_5m_zscore",
    "cvd_5m_slope_5",
    "chop_14",
    "adx_14",
    "opening_rvol",
    "distance_to_support_pct",
    "distance_to_resistance_pct",
)


def build_phase3_causal_features(
    df: pd.DataFrame,
    *,
    screener_config: ScreenerConfig | None = None,
    regime_config: RegimeConfig | None = None,
    include_corporate_actions: bool = True,
    attach_screener: bool = True,
    attach_regime: bool = True,
    drop_excluded_5m: bool = True,
) -> pd.DataFrame:
    """Compute strictly causal Phase 3 feature matrix isolated by symbol & IST date."""
    if df.empty:
        return df.copy()

    work = df.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"])
    if work["timestamp"].dt.tz is None:
        work["timestamp"] = work["timestamp"].dt.tz_localize("Asia/Kolkata")
    else:
        work["timestamp"] = work["timestamp"].dt.tz_convert("Asia/Kolkata")

    if "symbol" not in work.columns:
        work["symbol"] = "SYMBOL"
    work["symbol"] = work["symbol"].astype(str).str.strip().str.upper()

    work["_orig_pos"] = np.arange(len(work), dtype=np.int64)
    work = work.sort_values(["symbol", "timestamp", "_orig_pos"], kind="stable").reset_index(drop=True)

    # 1. Causal Corporate-Action join (before price indicators so adj_* or ex-date flags exist)
    if include_corporate_actions:
        work = attach_causal_corp_action_context_to_5m(work)
    else:
        if "is_corp_action_ex_date" not in work.columns:
            work["is_corp_action_ex_date"] = False
        else:
            work["is_corp_action_ex_date"] = work["is_corp_action_ex_date"].fillna(False).astype(bool)

    # 2. Core IndicatorEngine (per-symbol, without receipt spam during research runs)
    ind_out = IndicatorEngine().calculate(work, emit_receipt=False)

    # 3. Causal Session VWAP Std Bands & 5m Tick-Rule CVD (per-symbol, session-reset at 09:15 IST)
    vb = vwap_bands(ind_out)
    for col in vb.columns:
        ind_out[col] = vb[col].to_numpy()

    cvd = cvd_5m_indicators(ind_out)
    for col in cvd.columns:
        ind_out[col] = cvd[col].to_numpy()

    # 4. Screener (ADV, prior-day ATR bps, Opening RVOL) & Regime (CHOP, ADX, clock_window)
    if attach_screener:
        ind_out = StocksInPlayScreener(screener_config).score_bars(ind_out)
    if attach_regime:
        ind_out = compute_causal_regime_features(ind_out, config=regime_config)

    # Explicit Phase 3 skip rule: exclude kyle_lambda and Roll spread on 5m OHLCV bars
    if drop_excluded_5m:
        drop_cols = [c for c in ind_out.columns if c in EXCLUDED_5M_FEATURES]
        if drop_cols:
            ind_out = ind_out.drop(columns=drop_cols)

    ind_out = ind_out.sort_values("_orig_pos", kind="stable").drop(columns=["_orig_pos"]).reset_index(drop=True)
    return ind_out


__all__ = [
    "EXCLUDED_5M_FEATURES",
    "PHASE3_CANDIDATE_FEATURES",
    "build_phase3_causal_features",
]
