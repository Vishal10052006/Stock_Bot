"""Versioned, prediction-only inference boundary.

The service validates decision-time feature rows, invokes a supplied model
adapter, attaches provenance, and optionally persists telemetry. It never
constructs labels, reads future outcomes, chooses trades, sizes positions,
or calls a broker.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import pandas as pd

from ml.prediction.contracts import ClassificationPrediction, PredictionLineage, PredictionProvenance, hash_prediction_inputs
from ml.prediction.storage import PredictionRecord, PredictionStore
from ml.prediction.monitoring import PredictionTelemetry
from monitoring.receipts import ReceiptWriter
from uuid import uuid4


class ClassificationPredictor(Protocol):
    def predict(self, features: pd.DataFrame, *, identifiers: pd.DataFrame) -> pd.DataFrame:
        ...


@dataclass(frozen=True, slots=True)
class PredictionInferenceRequest:
    features: pd.DataFrame
    identifiers: pd.DataFrame
    provenance: PredictionProvenance

    def __post_init__(self) -> None:
        if not isinstance(self.features, pd.DataFrame):
            raise TypeError("features must be a pandas DataFrame")
        if not isinstance(self.identifiers, pd.DataFrame):
            raise TypeError("identifiers must be a pandas DataFrame")
        if len(self.features) != len(self.identifiers):
            raise ValueError("features and identifiers must have equal row counts")
        required = {"timestamp", "symbol"}
        if not required.issubset(self.identifiers.columns):
            raise ValueError("identifiers must contain timestamp and symbol")


class PredictionInferenceService:
    """Execute one deterministic classification inference request."""

    api_version = "prediction-inference-v1"

    def __init__(
        self,
        predictor: ClassificationPredictor,
        *,
        store: PredictionStore | None = None,
        monitoring: object | None = None,
        receipt_writer: ReceiptWriter | None = None,
    ) -> None:
        self.predictor = predictor
        self.store = store
        self.monitoring = monitoring
        self.receipt_writer = receipt_writer

    def predict(self, request: PredictionInferenceRequest) -> tuple[ClassificationPrediction, ...]:
        writer = self.receipt_writer or ReceiptWriter()
        run_id = f"PRED-{uuid4().hex[:10]}"
        writer.start(
            "prediction_inference",
            run_id,
            trigger="inference_request",
            expected_every=900.0,
            inputs_fingerprint=request.provenance.model_version,
            stage="predict",
            reason=f"Running inference for {len(request.features)} rows",
        )
        try:
            result = self.predictor.predict(
                request.features,
                identifiers=request.identifiers,
            )

            expected = {
                "timestamp",
                "symbol",
                "long_probability",
                "short_probability",
                "no_edge_probability",
                "model_version",
            }
            if not expected.issubset(result.columns):
                raise ValueError("predictor returned an invalid classification schema")
            if len(result) != len(request.features):
                raise ValueError("predictor returned an unexpected row count")
        except Exception as exc:
            writer.fail(
                "prediction_inference",
                run_id,
                error=str(exc),
                stage="predict",
                reason=f"Inference failed: {exc}",
            )
            raise

        predictions: list[ClassificationPrediction] = []
        for position, (_, row) in enumerate(result.iterrows()):
            request_row = request.identifiers.iloc[position]
            if (
                pd.Timestamp(row["timestamp"]) != pd.Timestamp(request_row["timestamp"])
                or str(row["symbol"]).strip().upper()
                != str(request_row["symbol"]).strip().upper()
            ):
                raise ValueError("predictor identifiers do not match the inference request")
            feature_row = request.features.iloc[position].to_dict()
            lineage = PredictionLineage(
                source_type="prediction_inference_request",
                source_version=self.api_version,
                input_timestamp=pd.Timestamp(row["timestamp"]),
                input_symbol=str(row["symbol"]).strip().upper(),
                feature_names=tuple(str(name) for name in request.features.columns),
                feature_hash=hash_prediction_inputs(feature_row),
                context_hash=hash_prediction_inputs({
                    "features": feature_row,
                    "timestamp": str(row["timestamp"]),
                    "symbol": str(row["symbol"]),
                }),
            )
            prediction = ClassificationPrediction(
                timestamp=pd.Timestamp(row["timestamp"]),
                symbol=str(row["symbol"]),
                probabilities={
                    "LONG_SUCCESS": float(row["long_probability"]),
                    "SHORT_SUCCESS": float(row["short_probability"]),
                    "NO_EDGE": float(row["no_edge_probability"]),
                },
                provenance=request.provenance,
                lineage=lineage,
            )
            predictions.append(prediction)

            if self.monitoring is not None:
                probabilities = prediction.probabilities
                predicted_class = max(probabilities, key=probabilities.get)
                self.monitoring.observe_prediction(
                    PredictionTelemetry(
                        timestamp=prediction.timestamp,
                        symbol=prediction.symbol,
                        model_version=request.provenance.model_version,
                        feature_version=request.provenance.feature_version,
                        long_probability=probabilities["LONG_SUCCESS"],
                        short_probability=probabilities["SHORT_SUCCESS"],
                        no_edge_probability=probabilities["NO_EDGE"],
                        predicted_class=predicted_class,
                    )
                )

            if self.store is not None:
                self.store.append(
                    PredictionRecord(
                        timestamp=prediction.timestamp,
                        symbol=prediction.symbol,
                        model_version=request.provenance.model_version,
                        dataset_version=request.provenance.dataset_version,
                        feature_version=request.provenance.feature_version,
                        generated_at=pd.Timestamp.now(tz="UTC"),
                        prediction_type="classification",
                        payload={
                            "p_long": prediction.probabilities["LONG_SUCCESS"],
                            "p_short": prediction.probabilities["SHORT_SUCCESS"],
                            "p_no_edge": prediction.probabilities["NO_EDGE"],
                            "api_version": self.api_version,
                        },
                    )
                )

        writer.finish(
            "prediction_inference",
            run_id,
            state="SUCCEEDED",
            stage="completed",
            progress=1.0,
            reason=f"Predicted {len(predictions)} rows with {request.provenance.model_version}",
            outputs={
                "counters": {"predictions": len(predictions)},
                "model_version": request.provenance.model_version,
                "feature_version": request.provenance.feature_version,
            },
        )
        return tuple(predictions)
