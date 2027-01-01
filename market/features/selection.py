"""Evidence-based feature selection specifications for STOCK BOT.

This module provides versioned feature subsets derived from empirical
information theory, multicollinearity pruning, and market-regime engineering.
The frozen Phase 5 `FEATURE_COLUMNS` schema is preserved for backward
compatibility.
"""

from __future__ import annotations

from typing import Mapping

from market.features.builder import FEATURE_COLUMNS as FEATURE_COLUMNS_V1
from market.features.regime_engineering import REGIME_ENGINEERED_COLUMNS


# ---------------------------------------------------------------------------
# Versioned feature schemas
# ---------------------------------------------------------------------------

# V2 Pruned Feature Set (20 features):
# Removes 20 redundant, noisy, or zero-information features from V1
PRUNED_FEATURE_COLUMNS_V2: tuple[str, ...] = (
    # Volatility & Compression Structure (Highest Mutual Information)
    "opening_range_width_normalized",
    "realized_volatility_20",
    "atr_normalized",
    "bb_width_normalized",

    # Macro & Market Context
    "market_return_12",
    "market_return_3",
    "market_return_1",
    "market_volatility_20",

    # Price Structure & Boundary Headroom
    "distance_to_resistance_pct",
    "distance_to_support_pct",
    "previous_day_low_distance_pct",
    "previous_day_high_distance_pct",
    "opening_range_high_distance_pct",
    "opening_range_low_distance_pct",
    "swing_high_distance_pct",
    "swing_low_distance_pct",

    # Trend & Momentum (Non-collinear representative features)
    "price_ema_50_distance_pct",
    "macd_histogram",
    "rsi_14",

    # Volume Activity
    "rvol_20",
)

REGIME_INTERACTION_COLUMNS_V2: tuple[str, ...] = REGIME_ENGINEERED_COLUMNS

# V2 Enhanced Feature Set (24 features):
# Combines the pruned causal features with regime interaction features
ENHANCED_FEATURE_COLUMNS_V2: tuple[str, ...] = (
    *PRUNED_FEATURE_COLUMNS_V2,
    *REGIME_INTERACTION_COLUMNS_V2,
)


# ---------------------------------------------------------------------------
# Feature selection audit metadata and rationale
# ---------------------------------------------------------------------------

RETAINED_FEATURE_RATIONALE: Mapping[str, str] = {
    "opening_range_width_normalized": (
        "Highest overall mutual information (MI ~ 0.215); captures morning volatility compression/expansion."
    ),
    "realized_volatility_20": (
        "Strong predictive signal (MI ~ 0.061); measures 20-period historical price variance."
    ),
    "atr_normalized": (
        "High information on intrabar volatility; essential for target-to-stop barrier feasibility."
    ),
    "bb_width_normalized": (
        "Effective compression oscillator; identifies volatility squeeze before breakout."
    ),
    "market_return_12": (
        "Primary macro trend signal (MI ~ 0.076); provides market-wide directional context."
    ),
    "market_return_3": (
        "Short-term market momentum confirmation; aligns stock trade with broad index pulse."
    ),
    "market_return_1": (
        "Immediate causal market return impulse."
    ),
    "market_volatility_20": (
        "Broad market risk baseline; normalizes individual stock fluctuations."
    ),
    "distance_to_resistance_pct": (
        "Structural headroom to overhead resistance; directly governs long trade reward potential."
    ),
    "distance_to_support_pct": (
        "Structural headroom to underlying support; directly governs short trade reward potential."
    ),
    "previous_day_low_distance_pct": (
        "Crucial key level; frequent reversal and breakdown trigger across sessions."
    ),
    "previous_day_high_distance_pct": (
        "Crucial key level; key breakout and resistance test line."
    ),
    "opening_range_high_distance_pct": (
        "Session-local boundary test for upward continuation."
    ),
    "opening_range_low_distance_pct": (
        "Session-local boundary test for downward continuation."
    ),
    "swing_high_distance_pct": (
        "Local pivot resistance level."
    ),
    "swing_low_distance_pct": (
        "Local pivot support level."
    ),
    "price_ema_50_distance_pct": (
        "Retained as the canonical trend distance feature (MI ~ 0.043); eliminates collinearity with 9/20 EMA distances."
    ),
    "macd_histogram": (
        "Captures momentum acceleration and divergence without scaling distortion."
    ),
    "rsi_14": (
        "Bounded momentum oscillator; useful for overextension detection."
    ),
    "rvol_20": (
        "Normalized relative volume indicator; confirms genuine participant conviction."
    ),
}

REJECTED_FEATURE_RATIONALE: Mapping[str, str] = {
    # Extreme collinearity group (r > 0.88 - 0.94 with price_ema_50_distance_pct)
    "price_ema_9_distance_pct": "Redundant with price_ema_20/50 distance (r = 0.895); near-zero unique MI (0.0002).",
    "price_ema_20_distance_pct": "Redundant with price_ema_50 distance (r = 0.895); collinear trend signal.",
    "ema_9_20_distance_pct": "Collinear derivative of EMA 9 and EMA 20 (r = 0.940 with EMA 50 distance).",
    "ema_20_50_distance_pct": "Collinear derivative of EMA 20 and EMA 50 (r = 0.890 with EMA 50 distance).",
    "vwap_distance_pct": "Highly collinear with opening_range_low_distance_pct (r = 0.868); low unique MI (0.002).",
    "roc_14": "Highly collinear with price_ema_20_distance_pct (r = 0.875) and rsi_14.",

    # Zero mutual information / uninformative structural flags
    "higher_high": "Zero mutual information (MI = 0.0000); collinear with lower_high (r = 0.885); adds 0.000 accuracy.",
    "lower_low": "Zero or near-zero mutual information; collinear with higher_low (r = 0.874); adds 0.000 accuracy.",
    "higher_low": "Near-zero mutual information (MI = 0.0018); uninformative for future outcome classification.",
    "lower_high": "Zero mutual information (MI = 0.0000); noisy boolean flag with no predictive edge.",
    "volume_change_1": "Zero mutual information (MI = 0.0000); single-bar volume ratio dominated by microstructure noise.",

    # Level retest noise flags
    "retest_up": "Low mutual information (MI = 0.007); noisy boolean touch flag.",
    "retest_down": "Zero mutual information (MI = 0.0000); noisy boolean touch flag.",
    "retest_distance_pct": "Low mutual information (MI = 0.004); redundant with swing distance features.",

    # Opening range width redundant representation
    "opening_range_width_normalized": "Retained.",  # (Not rejected)

    # Incomplete historical sector context features
    "sector_return_1": "Incomplete historical coverage; missing across older dates; redundant with market return.",
    "sector_return_3": "Incomplete historical coverage; missing across older dates.",
    "sector_return_12": "Incomplete historical coverage; missing across older dates.",
    "sector_volatility_20": "High missingness across non-indexed symbols; redundant with market_volatility_20.",
    "stock_vs_sector_return_1": "Zero mutual information (MI = 0.0000); severe missingness when sector data absent.",
    "stock_vs_market_return_1": "Zero mutual information (MI = 0.0000); noisy single-bar difference.",
}

REGIME_INTERACTION_RATIONALE: Mapping[str, str] = {
    "headroom_asymmetry": (
        "Normalized directional headroom: (dist_res - dist_sup) / (|dist_res| + |dist_sup| + eps). "
        "Quantifies asymmetric upside vs downside room before hitting key support/resistance."
    ),
    "relative_volatility_ratio": (
        "Ratio of stock realized volatility to market volatility. Identifies stock-specific volatility expansion."
    ),
    "regime_confidence": (
        "Continuous rule-confidence score from detect_market_regime (MI ~ 0.045)."
    ),
    "regime_is_high_vol": (
        "Binary indicator for HIGH_VOLATILITY regime where empirical NO_EDGE probability rises to ~60%."
    ),
}


def get_feature_set(version: str = "v2_enhanced") -> tuple[str, ...]:
    """Retrieve an immutable feature schema by version identifier.

    Supported versions:
    - "v1" or "v1_raw": The original 40-feature Phase 5 schema.
    - "v2_pruned": The pruned 20-feature non-redundant schema.
    - "v2_enhanced": The 24-feature schema including regime interaction features.
    """
    version_clean = str(version).strip().lower()
    if version_clean in {"v1", "v1_raw", "phase5"}:
        return FEATURE_COLUMNS_V1
    if version_clean in {"v2_pruned", "pruned"}:
        return PRUNED_FEATURE_COLUMNS_V2
    if version_clean in {"v2_enhanced", "enhanced", "v2"}:
        return ENHANCED_FEATURE_COLUMNS_V2

    raise ValueError(
        f"Unknown feature set version: {version}. "
        "Valid options: 'v1', 'v2_pruned', 'v2_enhanced'."
    )
