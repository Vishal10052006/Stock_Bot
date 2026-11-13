"""HistGradientBoosting outcome model for STOCK BOT.

This model provides high-capacity, regularized gradient boosted decision trees
with native NaN handling, L2 shrinkage, early stopping, and training-fold-only
balanced class weighting.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

from ml.labeling.models import PredictionLabel


MODEL_CLASSES: tuple[str, ...] = (
    PredictionLabel.LONG_SUCCESS.value,
    PredictionLabel.SHORT_SUCCESS.value,
    PredictionLabel.NO_EDGE.value,
)


@dataclass(frozen=True)
class HistGradientBoostingConfig:
    """Configuration for HistGradientBoostingOutcomeModel."""

    learning_rate: float = 0.05
    max_iter: int = 150
    max_leaf_nodes: int = 31
    max_depth: int | None = 6
    min_samples_leaf: int = 20
    l2_regularization: float = 1.0
    early_stopping: bool | str = True
    random_state: int = 42
    class_weight: str | Mapping[str, float] | None = "balanced"

    def __post_init__(self) -> None:
        if self.learning_rate <= 0:
            raise ValueError("learning_rate must be positive.")
        if self.max_iter <= 0:
            raise ValueError("max_iter must be greater than 0.")
        if self.max_leaf_nodes <= 1:
            raise ValueError("max_leaf_nodes must be greater than 1.")
        if self.max_depth is not None and self.max_depth <= 0:
            raise ValueError("max_depth must be positive when supplied.")
        if self.min_samples_leaf <= 0:
            raise ValueError("min_samples_leaf must be positive.")
        if self.l2_regularization < 0:
            raise ValueError("l2_regularization must be non-negative.")


class HistGradientBoostingOutcomeModel:
    """Auditable wrapper around sklearn HistGradientBoostingClassifier."""

    def __init__(self, config: HistGradientBoostingConfig | None = None) -> None:
        self.config = config or HistGradientBoostingConfig()
        self._model = HistGradientBoostingClassifier(
            loss="log_loss",
            learning_rate=self.config.learning_rate,
            max_iter=self.config.max_iter,
            max_leaf_nodes=self.config.max_leaf_nodes,
            max_depth=self.config.max_depth,
            min_samples_leaf=self.config.min_samples_leaf,
            l2_regularization=self.config.l2_regularization,
            early_stopping=self.config.early_stopping,
            random_state=self.config.random_state,
            class_weight=self.config.class_weight,
        )
        self._fitted = False
        self._feature_count: int | None = None

    @property
    def is_fitted(self) -> bool:
        return self._fitted

    @property
    def feature_count(self) -> int:
        if not self._fitted or self._feature_count is None:
            raise RuntimeError("HistGradientBoostingOutcomeModel has not been fitted.")
        return self._feature_count

    @property
    def classes(self) -> tuple[str, ...]:
        if not self._fitted:
            raise RuntimeError("HistGradientBoostingOutcomeModel has not been fitted.")
        return tuple(str(value) for value in self._model.classes_)

    def fit(
        self,
        X: np.ndarray | pd.DataFrame,
        y: pd.Series | np.ndarray,
    ) -> "HistGradientBoostingOutcomeModel":
        """Fit the gradient boosting model on training data."""
        X_array = self._validate_X(X)
        y_array = self._validate_y(y)

        if len(X_array) != len(y_array):
            raise ValueError("X and y must contain the same number of rows.")

        missing = set(MODEL_CLASSES) - set(y_array)
        if missing:
            raise ValueError(
                "Training data must contain all three Phase 9 prediction "
                f"classes. Missing classes: {sorted(missing)}"
            )

        self._model.fit(X_array, y_array)
        self._fitted = True
        self._feature_count = X_array.shape[1]
        return self

    def predict_proba(self, X: np.ndarray | pd.DataFrame) -> pd.DataFrame:
        """Predict calibrated or uncalibrated class probabilities."""
        if not self._fitted:
            raise RuntimeError(
                "HistGradientBoostingOutcomeModel must be fitted before prediction."
            )

        X_array = self._validate_X(X)
        probabilities = self._model.predict_proba(X_array)

        result = pd.DataFrame(
            0.0,
            index=range(len(X_array)),
            columns=list(MODEL_CLASSES),
        )

        for index, model_class in enumerate(self._model.classes_):
            result[str(model_class)] = probabilities[:, index]

        result = result.loc[:, list(MODEL_CLASSES)]
        values = result.to_numpy(dtype=float)

        if not np.isfinite(values).all():
            raise ValueError("Model produced non-finite probabilities.")

        if not np.allclose(values.sum(axis=1), 1.0, atol=1e-8):
            raise ValueError("Model probabilities must sum to 1.")

        return result

    @staticmethod
    def _validate_X(X: np.ndarray | pd.DataFrame) -> np.ndarray:
        if isinstance(X, pd.DataFrame):
            values = X.to_numpy(dtype=float)
        elif isinstance(X, np.ndarray):
            values = np.asarray(X, dtype=float)
        else:
            raise TypeError("X must be a numpy ndarray or pandas DataFrame.")

        if values.ndim != 2 or values.shape[0] == 0 or values.shape[1] == 0:
            raise ValueError("X must be a non-empty two-dimensional array.")

        # HistGradientBoosting supports NaNs, but reject infinities
        if np.isinf(values).any():
            raise ValueError("X must not contain infinite values.")

        return values

    @staticmethod
    def _validate_y(y: pd.Series | np.ndarray) -> np.ndarray:
        if isinstance(y, pd.Series):
            values = y.to_numpy()
        elif isinstance(y, np.ndarray):
            values = y
        else:
            raise TypeError("y must be a pandas Series or numpy ndarray.")

        if values.ndim != 1 or len(values) == 0:
            raise ValueError("y must be a non-empty one-dimensional array.")

        values = values.astype(str)
        invalid = set(values) - set(MODEL_CLASSES)

        if invalid:
            raise ValueError(
                f"y contains invalid prediction labels: {sorted(invalid)}"
            )

        return values
