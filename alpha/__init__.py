"""Phase 3/4 Alpha Overlay: Causal Features, IC Gate, Playbooks & Regime Router."""

from alpha.feature_gate import (
    FeatureGateConfig,
    Phase3FeatureGateReport,
    evaluate_phase3_feature_gate,
)
from alpha.features import (
    EXCLUDED_5M_FEATURES,
    PHASE3_CANDIDATE_FEATURES,
    build_phase3_causal_features,
)
from alpha.playbooks import PlaybookConfig, generate_phase4_playbooks
from alpha.regime import (
    CausalRegimeHMM,
    ClockWindow,
    RegimeConfig,
    classify_ist_window,
    compute_causal_regime_features,
    generate_structural_m1_sleeves,
)
from alpha.router import (
    PHASE4_PLAYBOOK_IDS,
    Phase4PromotionGuard,
    route_phase4_playbooks,
)
from alpha.screener import ScreenerConfig, StocksInPlayScreener

__all__ = [
    "CausalRegimeHMM",
    "ClockWindow",
    "EXCLUDED_5M_FEATURES",
    "FeatureGateConfig",
    "PHASE3_CANDIDATE_FEATURES",
    "PHASE4_PLAYBOOK_IDS",
    "Phase3FeatureGateReport",
    "Phase4PromotionGuard",
    "PlaybookConfig",
    "RegimeConfig",
    "ScreenerConfig",
    "StocksInPlayScreener",
    "build_phase3_causal_features",
    "classify_ist_window",
    "compute_causal_regime_features",
    "evaluate_phase3_feature_gate",
    "generate_phase4_playbooks",
    "generate_structural_m1_sleeves",
    "route_phase4_playbooks",
]
