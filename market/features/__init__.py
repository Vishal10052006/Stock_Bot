"""Phase 5 feature-engineering public API."""

from market.features.builder import (
    FEATURE_COLUMNS,
    FEATURE_VERSION,
    IDENTIFIER_COLUMNS,
    FeatureBuilder,
    build_features,
)

from market.features.selection import (
    ENHANCED_FEATURE_COLUMNS_V2,
    PRUNED_FEATURE_COLUMNS_V2,
    REGIME_INTERACTION_COLUMNS_V2,
    get_feature_set,
)
from market.features.regime_engineering import (
    REGIME_ENGINEERED_COLUMNS,
    compute_regime_interaction_features,
)

from market.features.validation import (
    EXPECTED_COLUMNS,
    FeatureDatasetValidator,
    validate_feature_dataset,
)

__all__ = [
    "FEATURE_COLUMNS",
    "FEATURE_VERSION",
    "IDENTIFIER_COLUMNS",
    "EXPECTED_COLUMNS",
    "PRUNED_FEATURE_COLUMNS_V2",
    "REGIME_INTERACTION_COLUMNS_V2",
    "ENHANCED_FEATURE_COLUMNS_V2",
    "REGIME_ENGINEERED_COLUMNS",
    "FeatureBuilder",
    "FeatureDatasetValidator",
    "build_features",
    "validate_feature_dataset",
    "get_feature_set",
    "compute_regime_interaction_features",
]
