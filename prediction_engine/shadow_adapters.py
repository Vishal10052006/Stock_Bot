"""Isolated Shadow Model Adapters: Kronos-mini (5m OHLCV) & DoubleAdapt Concept-Drift Hook.

Both adapters are strictly shadow/meta-feature providers:
- KronosShadowAdapter gracefully disables itself when local weights or transformers are absent.
- ConceptDriftOnlineAdapter triggers a rolling 3-day lightweight adaptation only when PSI > threshold
  and gates promotion behind shadow out-of-sample validation.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression


@dataclass(frozen=True, slots=True)
class KronosPrediction:
    kronos_upside_prob: float
    kronos_vol_amp_prob: float
    enabled: bool


class KronosShadowAdapter:
    """Optional shadow adapter for NeoQuasar/Kronos-mini on 5m OHLCV."""

    def __init__(self, model_id_or_path: str | Path = "NeoQuasar/Kronos-mini") -> None:
        self.model_id_or_path = str(model_id_or_path)
        self.enabled: bool = False
        self._model: Any = None
        self._try_load_local()

    def _try_load_local(self) -> None:
        local = Path(self.model_id_or_path)
        if not local.exists():
            self.enabled = False
            return
        try:
            import torch  # noqa: F401
            import transformers  # noqa: F401

            self._model = transformers.AutoModel.from_pretrained(str(local), local_files_only=True)
            self.enabled = True
        except Exception:
            self.enabled = False
            self._model = None

    def predict_5m(self, ohlcv_5m: pd.DataFrame) -> KronosPrediction:
        """Return (kronos_upside_prob, kronos_vol_amp_prob); neutral 0.5 when disabled."""
        if not self.enabled or self._model is None or ohlcv_5m.empty:
            return KronosPrediction(
                kronos_upside_prob=0.5,
                kronos_vol_amp_prob=0.5,
                enabled=False,
            )
        # Placeholder for loaded local Kronos weights inference
        return KronosPrediction(
            kronos_upside_prob=0.5,
            kronos_vol_amp_prob=0.5,
            enabled=True,
        )


@dataclass(frozen=True, slots=True)
class DriftAdaptationResult:
    triggered: bool
    psi_value: float
    promoted: bool
    baseline_val_acc: float
    adapted_val_acc: float
    reason: str


class ConceptDriftOnlineAdapter:
    """DoubleAdapt-inspired rolling 3-day lightweight head/feature adaptation hook."""

    def __init__(self, *, psi_threshold: float = 0.20, lookback_days: int = 3) -> None:
        self.psi_threshold = float(psi_threshold)
        self.lookback_days = int(lookback_days)
        self.last_adapted_model: LogisticRegression | None = None

    def check_and_adapt(
        self,
        *,
        psi_value: float,
        X_recent: np.ndarray,
        y_recent: np.ndarray,
        X_val: np.ndarray,
        y_val: np.ndarray,
        baseline_val_acc: float,
    ) -> DriftAdaptationResult:
        if float(psi_value) <= self.psi_threshold:
            return DriftAdaptationResult(
                triggered=False,
                psi_value=float(psi_value),
                promoted=False,
                baseline_val_acc=float(baseline_val_acc),
                adapted_val_acc=float(baseline_val_acc),
                reason=f"PSI {psi_value:.3f} <= threshold {self.psi_threshold:.3f}",
            )

        if len(X_recent) < 20 or len(np.unique(y_recent)) < 2 or len(X_val) < 5:
            return DriftAdaptationResult(
                triggered=True,
                psi_value=float(psi_value),
                promoted=False,
                baseline_val_acc=float(baseline_val_acc),
                adapted_val_acc=float(baseline_val_acc),
                reason="Insufficient recent/validation samples for shadow adaptation",
            )

        adapter = LogisticRegression(max_iter=300, class_weight="balanced", random_state=42)
        adapter.fit(X_recent, y_recent)
        preds = adapter.predict(X_val)
        adapted_acc = float(np.mean(preds == y_val))
        promoted = adapted_acc > float(baseline_val_acc)
        if promoted:
            self.last_adapted_model = adapter
        return DriftAdaptationResult(
            triggered=True,
            psi_value=float(psi_value),
            promoted=promoted,
            baseline_val_acc=float(baseline_val_acc),
            adapted_val_acc=adapted_acc,
            reason="Promoted after beating baseline shadow validation" if promoted else "Rejected by shadow validation gate",
        )
