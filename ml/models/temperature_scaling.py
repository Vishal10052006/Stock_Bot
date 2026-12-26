"""Multiclass Temperature Scaling probability calibrator.

Implements joint softmax temperature scaling for multiclass outcome models:
p_i(T) = exp(z_i / T) / sum_j exp(z_j / T)

Guarantees:
1. Monotonicity: For any T > 0, argmax_k p_k(T) == argmax_k z_k (class ranking is preserved).
2. Probabilistic validity: Output probabilities strictly sum to 1 and lie in (0, 1).
3. No artificial probability ceilings or dead step intervals (unlike one-vs-rest isotonic regression).
4. Strictly fitted on validation/calibration partitions with no lookahead.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np
import pandas as pd
from scipy.optimize import minimize_scalar

from ml.labeling.models import PredictionLabel

MODEL_CLASSES: tuple[str, ...] = (
    PredictionLabel.LONG_SUCCESS.value,
    PredictionLabel.SHORT_SUCCESS.value,
    PredictionLabel.NO_EDGE.value,
)


class TemperatureScalingCalibrator:
    """Joint multiclass probability calibrator using scalar temperature scaling."""

    def __init__(self, eps: float = 1e-12) -> None:
        self.eps = eps
        self.temperature: float = 1.0
        self._fitted = False

    @property
    def is_fitted(self) -> bool:
        return self._fitted

    def fit(
        self,
        probabilities: pd.DataFrame | np.ndarray,
        y_true: pd.Series | np.ndarray,
    ) -> "TemperatureScalingCalibrator":
        """Optimize scalar temperature T > 0 to minimize negative log-likelihood on calibration data."""
        probs = self._validate_probabilities(probabilities)
        labels = self._validate_labels(y_true)

        if len(probs) != len(labels):
            raise ValueError("probabilities and y_true must have the same length.")

        # Convert probabilities to pseudo-logits: z = log(p + eps)
        # Shift by row mean for numerical stability
        logits = np.log(np.clip(probs, self.eps, 1.0))
        logits = logits - np.mean(logits, axis=1, keepdims=True)

        # One-hot encode targets
        n_samples = len(labels)
        n_classes = len(MODEL_CLASSES)
        y_onehot = np.zeros((n_samples, n_classes), dtype=float)
        for i, label in enumerate(labels):
            idx = MODEL_CLASSES.index(label)
            y_onehot[i, idx] = 1.0

        def nll_objective(temp: float) -> float:
            if temp <= 1e-4:
                return 1e9
            scaled_logits = logits / temp
            # Stable log-sum-exp
            max_l = np.max(scaled_logits, axis=1, keepdims=True)
            exp_l = np.exp(scaled_logits - max_l)
            sum_exp = np.sum(exp_l, axis=1, keepdims=True)
            log_probs = (scaled_logits - max_l) - np.log(sum_exp)
            nll = -np.sum(y_onehot * log_probs) / n_samples
            return float(nll)

        # Optimize temperature T over interval [0.05, 10.0]
        res = minimize_scalar(nll_objective, bounds=(0.05, 10.0), method="bounded")
        if not res.success or res.x <= 0:
            self.temperature = 1.0
        else:
            self.temperature = float(res.x)

        self._fitted = True
        return self

    def transform(self, probabilities: pd.DataFrame | np.ndarray) -> pd.DataFrame:
        """Apply learned temperature scaling to probabilities."""
        if not self._fitted:
            raise RuntimeError("TemperatureScalingCalibrator must be fitted before transform().")

        probs = self._validate_probabilities(probabilities)
        logits = np.log(np.clip(probs, self.eps, 1.0))
        logits = logits - np.mean(logits, axis=1, keepdims=True)

        scaled_logits = logits / self.temperature
        max_l = np.max(scaled_logits, axis=1, keepdims=True)
        exp_l = np.exp(scaled_logits - max_l)
        calibrated_probs = exp_l / np.sum(exp_l, axis=1, keepdims=True)

        return pd.DataFrame(calibrated_probs, columns=list(MODEL_CLASSES))

    @staticmethod
    def _validate_probabilities(probabilities: pd.DataFrame | np.ndarray) -> np.ndarray:
        if isinstance(probabilities, pd.DataFrame):
            if list(probabilities.columns) != list(MODEL_CLASSES):
                raise ValueError(f"probabilities columns must match {list(MODEL_CLASSES)}")
            values = probabilities.to_numpy(dtype=float)
        elif isinstance(probabilities, np.ndarray):
            values = probabilities.astype(float)
        else:
            raise TypeError("probabilities must be a pandas DataFrame or numpy ndarray.")

        if values.ndim != 2 or values.shape[1] != len(MODEL_CLASSES):
            raise ValueError(f"probabilities must be of shape (N, {len(MODEL_CLASSES)})")

        if not np.isfinite(values).all():
            raise ValueError("probabilities must contain only finite numbers.")

        return values

    @staticmethod
    def _validate_labels(y_true: pd.Series | np.ndarray) -> np.ndarray:
        if isinstance(y_true, pd.Series):
            values = y_true.to_numpy()
        elif isinstance(y_true, np.ndarray):
            values = y_true
        else:
            raise TypeError("y_true must be a pandas Series or numpy ndarray.")

        values = values.astype(str)
        invalid = set(values) - set(MODEL_CLASSES)
        if invalid:
            raise ValueError(f"y_true contains invalid labels: {invalid}")

        return values
