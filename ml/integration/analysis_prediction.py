"""AB-25 AnalysisContext -> Phase 9 prediction adapter.

The adapter reuses the existing Phase 9 FeaturePreprocessor, LogisticOutcomeModel,
and IsotonicProbabilityCalibrator. It is intentionally inference-only: no labels,
future data, training, strategy, risk, or execution logic are introduced here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from intelligence.analysis.contracts import AnalysisContext
from ml.models.calibration import IsotonicProbabilityCalibrator
from ml.models.logistic import LogisticOutcomeModel, MODEL_CLASSES
from ml.preprocessing.pipeline import FeaturePreprocessor
from ml.prediction.monitoring import PredictionTelemetry


@dataclass(frozen=True, slots=True)
class PredictionContext:
    """Auditable prediction output for one AnalysisContext."""

    timestamp: pd.Timestamp
    symbol: str
    probabilities: pd.DataFrame
    predicted_class: str
    model_version: str
    feature_version: str
    analysis_version: str
    target_version: str | None = None
    calibration_version: str | None = None
    expected_return: float | None = None
    uncertainty: float | None = None

    def __post_init__(self) -> None:
        if pd.Timestamp(self.timestamp).tzinfo is None:
            raise ValueError("prediction timestamp must be timezone-aware")
        if not self.symbol:
            raise ValueError("symbol must not be empty")
        if self.predicted_class not in MODEL_CLASSES:
            raise ValueError("predicted_class must be a canonical Phase 9 class")
        if list(self.probabilities.columns) != list(MODEL_CLASSES):
            raise ValueError("probabilities must use the canonical Phase 9 class order")
        if len(self.probabilities) != 1:
            raise ValueError("PredictionContext requires exactly one probability row")
        if not self.probabilities.apply(
            lambda column: column.between(0.0, 1.0).all()
        ).all():
            raise ValueError("prediction probabilities must lie in [0, 1]")
        if not self.probabilities.sum(axis=1).sub(1.0).abs().le(1e-8).all():
            raise ValueError("prediction probabilities must sum to 1")


def predict_from_analysis(
    context: AnalysisContext,
    *,
    model: LogisticOutcomeModel,
    preprocessor: FeaturePreprocessor,
    calibrator: IsotonicProbabilityCalibrator | None = None,
    model_version: str = "phase9-logistic-v1",
    target_version: str | None = None,
    calibration_version: str | None = None,
    monitoring: Any | None = None,
    available_history_bars: int | None = None,
) -> PredictionContext:
    """Generate Phase 9 probabilities from one validated AnalysisContext."""
    if not isinstance(context, AnalysisContext):
        raise TypeError("context must be an AnalysisContext")

    if available_history_bars is not None:
        from market.data.model_requirements import MODEL_DATA_REGISTRY, ModelReadinessStatus
        readiness = MODEL_DATA_REGISTRY.validate_readiness("prediction_engine", available_bars=available_history_bars)
        if readiness.status == ModelReadinessStatus.INSUFFICIENT_HISTORY:
            raise ValueError(f"INSUFFICIENT_HISTORY: {readiness.message}")

    if not isinstance(model, LogisticOutcomeModel):
        raise TypeError("model must be a LogisticOutcomeModel")
    if not model.is_fitted:
        raise ValueError("model must be fitted before inference")
    if not isinstance(preprocessor, FeaturePreprocessor):
        raise TypeError("preprocessor must be a FeaturePreprocessor")
    if not preprocessor.is_fitted:
        raise ValueError("preprocessor must be fitted before inference")
    if model.feature_count != len(preprocessor.get_feature_names_out()):
        raise ValueError("model/preprocessor feature counts do not match")

    if calibrator is not None and not isinstance(calibrator, IsotonicProbabilityCalibrator):
        raise TypeError("calibrator must be an IsotonicProbabilityCalibrator")
    if calibrator is not None and not calibrator.is_fitted:
        raise ValueError("calibrator must be fitted before inference")
    if calibrator is None and calibration_version is not None:
        raise ValueError("calibration_version requires a fitted calibrator")

    row = pd.DataFrame([dict(context.feature_vector)])

    # Use the same Phase 9 feature schema and train-fitted preprocessing.
    transformed = preprocessor.transform(row)
    probabilities = model.predict_proba(transformed)
    if calibrator is not None:
        probabilities = calibrator.transform(probabilities)
    predicted_class = str(probabilities.iloc[0].idxmax())

    prediction = PredictionContext(
        timestamp=context.timestamp,
        symbol=context.symbol,
        probabilities=probabilities,
        predicted_class=predicted_class,
        model_version=model_version,
        feature_version=context.feature_version,
        analysis_version=context.analysis_version,
        target_version=target_version,
        calibration_version=calibration_version,
    )
    if monitoring is not None:
        monitoring.observe_prediction(
            PredictionTelemetry(
                timestamp=prediction.timestamp,
                symbol=prediction.symbol,
                model_version=prediction.model_version,
                feature_version=prediction.feature_version,
                long_probability=float(prediction.probabilities.iloc[0]["LONG_SUCCESS"]),
                short_probability=float(prediction.probabilities.iloc[0]["SHORT_SUCCESS"]),
                no_edge_probability=float(prediction.probabilities.iloc[0]["NO_EDGE"]),
                predicted_class=prediction.predicted_class,
            )
        )
    return prediction
