"""Causal market-regime feature engineering for STOCK BOT.

This module constructs regime interaction features using strictly causal,
decision-time market indicators and the Phase 6 regime detector output.
No future prices, forward bars, or Phase 7 labels are accessed.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from market.regime.models import MarketRegime


REGIME_ENGINEERED_COLUMNS: tuple[str, ...] = (
    "headroom_asymmetry",
    "relative_volatility_ratio",
    "regime_confidence",
    "regime_is_high_vol",
)


def compute_regime_interaction_features(
    features: pd.DataFrame,
    regimes: pd.DataFrame,
    *,
    epsilon: float = 1e-4,
) -> pd.DataFrame:
    """Compute causal regime interaction features aligned with feature observations.

    Parameters
    ----------
    features : pd.DataFrame
        Decision-time feature matrix containing at least:
        ['timestamp', 'distance_to_resistance_pct', 'distance_to_support_pct',
         'realized_volatility_20', 'market_volatility_20']
    regimes : pd.DataFrame
        Output of detect_market_regime containing:
        ['timestamp', 'regime', 'regime_probability']
    epsilon : float, default 1e-4
        Numerical stability constant for denominators.

    Returns
    -------
    pd.DataFrame
        Frame indexed identically to `features` with columns:
        `REGIME_ENGINEERED_COLUMNS`.
    """
    if not isinstance(features, pd.DataFrame):
        raise TypeError("features must be a pandas DataFrame")
    if not isinstance(regimes, pd.DataFrame):
        raise TypeError("regimes must be a pandas DataFrame")
    if features.empty:
        raise ValueError("features must not be empty")

    required_feat = {
        "timestamp",
        "distance_to_resistance_pct",
        "distance_to_support_pct",
        "realized_volatility_20",
        "market_volatility_20",
    }
    missing_feat = required_feat.difference(features.columns)
    if missing_feat:
        raise ValueError(f"features missing required columns: {sorted(missing_feat)}")

    required_reg = {"timestamp", "regime", "regime_probability"}
    missing_reg = required_reg.difference(regimes.columns)
    if missing_reg:
        raise ValueError(f"regimes missing required columns: {sorted(missing_reg)}")

    # Merge regime information causal-lookup by timestamp
    feat_ts = features[["timestamp"]].copy()
    merged_regime = feat_ts.merge(
        regimes[["timestamp", "regime", "regime_probability"]],
        on="timestamp",
        how="left",
    )

    out = pd.DataFrame(index=features.index)

    # 1. Asymmetric headroom between support and resistance
    # Positive: more room toward resistance (favors upside)
    # Negative: more room toward support (favors downside)
    dist_res = features["distance_to_resistance_pct"].astype(float).fillna(0.0)
    dist_sup = features["distance_to_support_pct"].astype(float).fillna(0.0)
    denom = (dist_res.abs() + dist_sup.abs()) + epsilon
    headroom = (dist_res - dist_sup) / denom
    out["headroom_asymmetry"] = headroom.clip(-1.0, 1.0).replace([np.inf, -np.inf], 0.0)

    # 2. Relative volatility expansion: stock realized volatility relative to market
    stock_vol = features["realized_volatility_20"].astype(float).fillna(0.0)
    market_vol = features["market_volatility_20"].astype(float).fillna(0.0)
    vol_ratio = stock_vol / (market_vol + epsilon)
    out["relative_volatility_ratio"] = vol_ratio.clip(0.0, 10.0).replace([np.inf, -np.inf], 1.0)

    # 3. Regime confidence (uncalibrated rule confidence from detector)
    out["regime_confidence"] = (
        merged_regime["regime_probability"].astype(float).fillna(0.0).to_numpy()
    )

    # 4. Regime high volatility flag (historically signals elevated NO_EDGE probability)
    regime_series = merged_regime["regime"].fillna("")
    is_high_vol = (regime_series == MarketRegime.HIGH_VOLATILITY.value).astype(float)
    out["regime_is_high_vol"] = is_high_vol.to_numpy()

    # Ensure explicit schema ordering and strictly finite float values
    out = out[list(REGIME_ENGINEERED_COLUMNS)].astype(float)
    if not np.isfinite(out.to_numpy()).all():
        raise ValueError("Computed regime interaction features contain non-finite values")

    return out
