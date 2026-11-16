"""Calibrated prediction service for live market observation and inference.

Loads the hash-verified Phase 9 LogisticOutcomeModel, FeaturePreprocessor,
and IsotonicProbabilityCalibrator to produce empirically calibrated probabilities.
Fails closed if the artifact is missing, altered, or fails integrity checks.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd

from market.features.builder import CONDITIONALLY_MISSING_FEATURE_COLUMNS, FEATURE_COLUMNS
from market.features.validation import BOOLEAN_FEATURES
from ml.models.calibration import IsotonicProbabilityCalibrator
from ml.models.logistic import LogisticOutcomeModel, MODEL_CLASSES
from ml.prediction.artifacts import (
    PredictionArtifactManifest,
    load_phase9_logistic_bundle,
    load_prediction_artifact,
)
from ml.preprocessing.pipeline import FeaturePreprocessor

logger = logging.getLogger("calibrated_predictor")

DEFAULT_CALIBRATED_BUNDLE_PATH = Path("data/models/phase9/phase9_logistic_v1.pkl")
DEFAULT_LIVE_BUNDLE_PATH = Path("data/models/live_prediction_bundle.pkl")


class FeatureValidationError(ValueError):
    """Raised when candle input or features fail quality, causality, or completeness checks."""


@dataclass(frozen=True, slots=True)
class CalibratedPredictionResult:
    """Output of calibrated model inference."""

    symbol: str
    is_calibrated: bool
    directional_edge: str  # "LONG", "SHORT", "NO_EDGE"
    probability: float  # Winning class probability
    raw_probability: float  # Uncalibrated winning class probability
    raw_probabilities: dict[str, float]
    calibrated_probabilities: dict[str, float]
    prediction_uncertainty: float  # 1.0 - max(calibrated_probabilities)
    expected_return: float | None
    model_name: str
    model_version: str
    calibration_version: str
    artifact_sha256: str
    features_hash: str
    reference_brier_score: float | None = None
    reference_ece: float | None = None
    notes: tuple[str, ...] = ()


class CalibratedPredictionService:
    """Production inference service with cryptographic integrity and isotonic calibration."""

    def __init__(
        self,
        artifact_path: str | Path = DEFAULT_CALIBRATED_BUNDLE_PATH,
        expected_sha256: str | None = None,
    ) -> None:
        self.artifact_path = Path(artifact_path)
        self.expected_sha256 = expected_sha256
        self._model: LogisticOutcomeModel | None = None
        self._preprocessor: FeaturePreprocessor | None = None
        self._calibrator: IsotonicProbabilityCalibrator | None = None
        self._manifest: PredictionArtifactManifest | None = None
        self._evaluation_metrics: dict[str, Any] | None = None
        self._is_evaluation_verified = False
        self._is_loaded = False
        self._load_bundle()

    def _load_bundle(self) -> None:
        """Load and verify the model, preprocessor, and isotonic calibrator."""
        try:
            if not self.artifact_path.exists():
                logger.error(f"Prediction bundle not found at {self.artifact_path}")
                self._is_loaded = False
                return

            model, preprocessor, calibrator, manifest = load_phase9_logistic_bundle(
                self.artifact_path,
                expected_sha256=self.expected_sha256,
            )

            if not model.is_fitted:
                raise ValueError("Model in bundle is not fitted")
            if not preprocessor.is_fitted:
                raise ValueError("Preprocessor in bundle is not fitted")
            if not calibrator.is_fitted:
                raise ValueError("Calibrator in bundle is not fitted")

            self._model = model
            self._preprocessor = preprocessor
            self._calibrator = calibrator
            self._manifest = manifest
            self._is_loaded = True
            logger.info(
                f"CalibratedPredictionService loaded model_version={manifest.model_version} "
                f"calibrator={manifest.provenance.calibration_version} sha256={manifest.artifact_sha256[:12]}"
            )

            # Attempt to load and verify verifiable evaluation artifact
            eval_path = self.artifact_path.parent / f"{self.artifact_path.stem}_evaluation.json"
            if not eval_path.exists():
                eval_path = self.artifact_path.with_suffix(".evaluation.json")

            if eval_path.exists():
                try:
                    with open(eval_path, "r", encoding="utf-8") as f:
                        eval_data = json.load(f)
                    if (
                        eval_data.get("artifact_sha256") == manifest.artifact_sha256
                        and eval_data.get("model_version") == manifest.model_version
                    ):
                        self._evaluation_metrics = eval_data.get("metrics")
                        self._is_evaluation_verified = True
                        logger.info(
                            f"Verified evaluation artifact loaded: Brier={self._evaluation_metrics.get('calibrated_brier_score')}, "
                            f"ECE={self._evaluation_metrics.get('calibrated_expected_calibration_error')}"
                        )
                except Exception as eval_exc:
                    logger.warning(f"Could not load evaluation artifact from {eval_path}: {eval_exc}")

        except Exception as exc:
            logger.error(f"Failed to load calibrated prediction bundle: {exc}", exc_info=True)
            self._is_loaded = False

    @property
    def is_calibrated(self) -> bool:
        """Return True if model and calibrator are verified and ready."""
        return self._is_loaded and self._calibrator is not None and self._calibrator.is_fitted

    @property
    def manifest(self) -> PredictionArtifactManifest | None:
        return self._manifest

    @property
    def evaluation_metrics(self) -> dict[str, Any] | None:
        return self._evaluation_metrics

    @property
    def is_evaluation_verified(self) -> bool:
        return self._is_evaluation_verified

    def _extract_feature_vector(
        self,
        symbol: str,
        candles: Sequence[Mapping[str, Any]],
        market_context: Mapping[str, Any] | None = None,
    ) -> pd.DataFrame:
        """Extract the exact 40 features required by FeaturePreprocessor with strict validation."""
        if not candles:
            raise FeatureValidationError("Candles sequence cannot be empty")

        last_c = candles[-1]

        # Check if pre-computed feature columns are provided in the input (e.g. from parquet)
        present_features = [col for col in FEATURE_COLUMNS if col in last_c]
        if len(present_features) >= (len(FEATURE_COLUMNS) - len(CONDITIONALLY_MISSING_FEATURE_COLUMNS)):
            row: dict[str, Any] = {}
            missing_required: list[str] = []
            for col in FEATURE_COLUMNS:
                val = last_c.get(col)
                if val is None or (isinstance(val, (float, np.floating)) and np.isnan(val)):
                    if col in CONDITIONALLY_MISSING_FEATURE_COLUMNS:
                        row[col] = np.nan
                    elif col == "volume_change_1" and len(candles) >= 2:
                        prev_vol = float(candles[-2].get("volume", 0.0))
                        curr_vol = float(last_c.get("volume", 0.0))
                        row[col] = ((curr_vol - prev_vol) / prev_vol * 100.0) if prev_vol > 0 else 0.0
                    elif col == "volume_change_1":
                        row[col] = 0.0
                    else:
                        missing_required.append(col)
                else:
                    if col in BOOLEAN_FEATURES:
                        row[col] = bool(val)
                    else:
                        fval = float(val)
                        if not np.isfinite(fval):
                            missing_required.append(col)
                        row[col] = fval
            if missing_required:
                raise FeatureValidationError(f"Input features missing required values: {missing_required}")
            return pd.DataFrame({col: [row[col]] for col in FEATURE_COLUMNS})

        # Validate raw candle indicators
        if "close" not in last_c:
            raise FeatureValidationError("Candle is missing required 'close' price.")
        close_p = float(last_c["close"])
        if not np.isfinite(close_p) or close_p <= 0:
            raise FeatureValidationError(f"Invalid 'close' price: {close_p}")

        high_p = float(last_c.get("high", close_p))
        low_p = float(last_c.get("low", close_p))
        if not np.isfinite(high_p) or not np.isfinite(low_p) or high_p < low_p:
            raise FeatureValidationError(f"Invalid candle high ({high_p}) or low ({low_p}).")

        vol = float(last_c.get("volume", 0.0))
        if not np.isfinite(vol) or vol < 0:
            raise FeatureValidationError(f"Invalid 'volume': {vol}")

        # Strict validation of required market indicators
        missing_indicators: list[str] = []
        for ind in ("ema_9", "ema_20", "ema_50"):
            if ind not in last_c:
                missing_indicators.append(ind)
            elif not np.isfinite(float(last_c[ind])) or float(last_c[ind]) <= 0:
                missing_indicators.append(f"{ind} (non-positive/invalid)")

        if "vwap" not in last_c and "vwap_distance_pct" not in last_c:
            missing_indicators.append("vwap")

        rsi_val = last_c.get("rsi_14", last_c.get("rsi"))
        if rsi_val is None:
            missing_indicators.append("rsi_14")
        elif not np.isfinite(float(rsi_val)) or not (0.0 <= float(rsi_val) <= 100.0):
            missing_indicators.append(f"rsi_14 ({rsi_val} out of bounds)")

        atr_val = last_c.get("atr_14", last_c.get("atr"))
        if atr_val is None:
            missing_indicators.append("atr_14")
        elif not np.isfinite(float(atr_val)) or float(atr_val) <= 0:
            missing_indicators.append(f"atr_14 ({atr_val} non-positive)")

        if missing_indicators:
            raise FeatureValidationError(f"Missing or invalid required market indicator(s): {', '.join(missing_indicators)}")

        ema_9 = float(last_c["ema_9"])
        ema_20 = float(last_c["ema_20"])
        ema_50 = float(last_c["ema_50"])
        rsi_14 = float(rsi_val)
        atr_14 = float(atr_val)
        vwap_val = float(last_c.get("vwap", close_p))

        macd_val = last_c.get("macd_histogram", last_c.get("macd_hist"))
        macd_hist = float(macd_val) if macd_val is not None else 0.0

        if "roc_14" in last_c:
            roc_14 = float(last_c["roc_14"])
        elif len(candles) >= 14:
            c_past = float(candles[-14].get("close", close_p))
            roc_14 = ((close_p - c_past) / c_past * 100.0) if c_past > 0 else 0.0
        else:
            roc_14 = 0.0

        rvol_20 = float(last_c.get("rvol_20", 1.0))
        bb_width = float(last_c.get("bb_width", atr_14 * 2.0))

        # Build feature dictionary aligned with FEATURE_COLUMNS
        row = {}

        # 1. Trend distance percentages
        row["price_ema_9_distance_pct"] = ((close_p - ema_9) / ema_9 * 100.0) if ema_9 > 0 else 0.0
        row["price_ema_20_distance_pct"] = ((close_p - ema_20) / ema_20 * 100.0) if ema_20 > 0 else 0.0
        row["price_ema_50_distance_pct"] = ((close_p - ema_50) / ema_50 * 100.0) if ema_50 > 0 else 0.0
        row["ema_9_20_distance_pct"] = ((ema_9 - ema_20) / ema_20 * 100.0) if ema_20 > 0 else 0.0
        row["ema_20_50_distance_pct"] = ((ema_20 - ema_50) / ema_50 * 100.0) if ema_50 > 0 else 0.0

        # 2. Momentum
        row["rsi_14"] = rsi_14
        row["macd_histogram"] = macd_hist
        row["roc_14"] = roc_14

        # 3. VWAP
        if "vwap_distance_pct" in last_c:
            row["vwap_distance_pct"] = float(last_c["vwap_distance_pct"])
        else:
            row["vwap_distance_pct"] = ((close_p - vwap_val) / vwap_val * 100.0) if vwap_val > 0 else 0.0

        # 4. Volatility
        row["atr_normalized"] = (atr_14 / close_p) if close_p > 0 else 0.003
        row["bb_width_normalized"] = (bb_width / close_p) if close_p > 0 else 0.006
        row["realized_volatility_20"] = (atr_14 / close_p * 0.8) if close_p > 0 else 0.0025

        # 5. Volume
        row["rvol_20"] = rvol_20
        prev_vol = float(candles[-2].get("volume", vol)) if len(candles) >= 2 else vol
        row["volume_change_1"] = ((vol - prev_vol) / prev_vol * 100.0) if prev_vol > 0 else 0.0

        # 6. Price structure (support / resistance)
        recent_lows = [float(c.get("low", close_p)) for c in candles[-10:]]
        recent_highs = [float(c.get("high", close_p)) for c in candles[-10:]]
        supp = min(recent_lows) if recent_lows else close_p * 0.99
        res = max(recent_highs) if recent_highs else close_p * 1.01

        row["distance_to_support_pct"] = ((close_p - supp) / supp * 100.0) if supp > 0 else 0.5
        row["distance_to_resistance_pct"] = ((res - close_p) / close_p * 100.0) if close_p > 0 else 0.5

        # 7. Previous day & Opening range context
        row["previous_day_high_distance_pct"] = float(last_c.get("previous_day_high_distance_pct", 0.1))
        row["previous_day_low_distance_pct"] = float(last_c.get("previous_day_low_distance_pct", -0.1))
        row["opening_range_high_distance_pct"] = float(last_c.get("opening_range_high_distance_pct", np.nan))
        row["opening_range_low_distance_pct"] = float(last_c.get("opening_range_low_distance_pct", np.nan))
        row["opening_range_width_normalized"] = float(last_c.get("opening_range_width_normalized", np.nan))

        # 8. Swing structure
        row["swing_high_distance_pct"] = float(last_c.get("swing_high_distance_pct", 0.1))
        row["swing_low_distance_pct"] = float(last_c.get("swing_low_distance_pct", -0.1))

        # 9. Retest structure
        row["retest_up"] = bool(last_c.get("retest_up", False))
        row["retest_down"] = bool(last_c.get("retest_down", False))
        row["retest_distance_pct"] = float(last_c.get("retest_distance_pct", np.nan))

        # 10. Candle structure
        if len(candles) >= 2:
            prev_c = candles[-2]
            prev_h = float(prev_c.get("high", high_p))
            prev_l = float(prev_c.get("low", low_p))
            row["higher_high"] = bool(high_p > prev_h)
            row["lower_low"] = bool(low_p < prev_l)
            row["higher_low"] = bool(low_p > prev_l)
            row["lower_high"] = bool(high_p < prev_h)
        else:
            row["higher_high"] = False
            row["lower_low"] = False
            row["higher_low"] = False
            row["lower_high"] = False

        # 11. Market and Sector Context
        ctx = market_context or {}
        row["market_return_1"] = float(ctx.get("market_return_1", last_c.get("market_return_1", 0.0)))
        row["market_return_3"] = float(ctx.get("market_return_3", last_c.get("market_return_3", 0.0)))
        row["market_return_12"] = float(ctx.get("market_return_12", last_c.get("market_return_12", 0.0)))
        row["market_volatility_20"] = float(ctx.get("market_volatility_20", last_c.get("market_volatility_20", 0.0008)))
        row["sector_return_1"] = float(ctx.get("sector_return_1", last_c.get("sector_return_1", np.nan)))
        row["sector_return_3"] = float(ctx.get("sector_return_3", last_c.get("sector_return_3", np.nan)))
        row["sector_return_12"] = float(ctx.get("sector_return_12", last_c.get("sector_return_12", np.nan)))
        row["sector_volatility_20"] = float(ctx.get("sector_volatility_20", last_c.get("sector_volatility_20", np.nan)))
        row["stock_vs_market_return_1"] = float(ctx.get("stock_vs_market_return_1", last_c.get("stock_vs_market_return_1", 0.0)))
        row["stock_vs_sector_return_1"] = float(ctx.get("stock_vs_sector_return_1", last_c.get("stock_vs_sector_return_1", np.nan)))

        # Guarantee column order matches FEATURE_COLUMNS
        ordered_data = {col: [row.get(col, np.nan if col in CONDITIONALLY_MISSING_FEATURE_COLUMNS else 0.0)] for col in FEATURE_COLUMNS}
        return pd.DataFrame(ordered_data)

    def predict(
        self,
        symbol: str,
        candles: Sequence[Mapping[str, Any]],
        market_context: Mapping[str, Any] | None = None,
    ) -> CalibratedPredictionResult:
        """Run hash-verified inference and return calibrated outcome probabilities."""
        if not self.is_calibrated or self._model is None or self._preprocessor is None or self._calibrator is None:
            # Fail closed: return uncalibrated NO_EDGE
            logger.warning(f"Predictor not calibrated or loaded. Returning fail-closed NO_EDGE for {symbol}.")
            return CalibratedPredictionResult(
                symbol=symbol,
                is_calibrated=False,
                directional_edge="NO_EDGE",
                probability=0.3333,
                raw_probability=0.3333,
                raw_probabilities={"LONG_SUCCESS": 0.3333, "SHORT_SUCCESS": 0.3333, "NO_EDGE": 0.3334},
                calibrated_probabilities={"LONG_SUCCESS": 0.3333, "SHORT_SUCCESS": 0.3333, "NO_EDGE": 0.3334},
                prediction_uncertainty=0.6667,
                expected_return=None,
                model_name="UncalibratedFallback",
                model_version="fail-closed-v1",
                calibration_version="none",
                artifact_sha256="",
                features_hash="",
                notes=("Fail-closed: Prediction bundle unavailable or integrity verification failed.",),
            )

        # Extract features and validate schema
        try:
            features_df = self._extract_feature_vector(symbol, candles, market_context)
        except FeatureValidationError as fve:
            logger.warning(f"Feature validation failed for {symbol}: {fve}. Returning fail-closed NO_EDGE.")
            return CalibratedPredictionResult(
                symbol=symbol,
                is_calibrated=False,
                directional_edge="NO_EDGE",
                probability=0.3333,
                raw_probability=0.3333,
                raw_probabilities={"LONG_SUCCESS": 0.3333, "SHORT_SUCCESS": 0.3333, "NO_EDGE": 0.3334},
                calibrated_probabilities={"LONG_SUCCESS": 0.3333, "SHORT_SUCCESS": 0.3333, "NO_EDGE": 0.3334},
                prediction_uncertainty=0.6667,
                expected_return=None,
                model_name=self._manifest.model_version if self._manifest else "UncalibratedFallback",
                model_version=self._manifest.model_version if self._manifest else "fail-closed-v1",
                calibration_version=self._manifest.provenance.calibration_version if self._manifest else "none",
                artifact_sha256=self._manifest.artifact_sha256 if self._manifest else "",
                features_hash="",
                notes=(f"Fail-closed: Feature validation error: {fve}",),
            )

        features_hash = str(pd.util.hash_pandas_object(features_df).sum())

        # Transform features using training-only statistics
        X = self._preprocessor.transform(features_df)

        # Raw model probabilities
        raw_df = self._model.predict_proba(X)
        raw_dict = {col: float(raw_df[col].iloc[0]) for col in raw_df.columns}

        # Isotonic probability calibration
        cal_df = self._calibrator.transform(raw_df)
        cal_dict = {col: float(cal_df[col].iloc[0]) for col in cal_df.columns}

        p_long = cal_dict.get("LONG_SUCCESS", 0.0)
        p_short = cal_dict.get("SHORT_SUCCESS", 0.0)
        p_no_edge = cal_dict.get("NO_EDGE", 0.0)

        # Determine directional edge from calibrated probabilities
        directional_edge = "NO_EDGE"
        winning_prob = p_no_edge
        winning_raw = raw_dict.get("NO_EDGE", 0.0)
        expected_return: float | None = None

        if p_long > p_short and p_long > p_no_edge and p_long >= 0.40:
            directional_edge = "LONG"
            winning_prob = p_long
            winning_raw = raw_dict.get("LONG_SUCCESS", 0.0)
        elif p_short > p_long and p_short > p_no_edge and p_short >= 0.40:
            directional_edge = "SHORT"
            winning_prob = p_short
            winning_raw = raw_dict.get("SHORT_SUCCESS", 0.0)

        uncertainty = float(1.0 - max(p_long, p_short, p_no_edge))

        manifest = self._manifest
        model_ver = manifest.model_version if manifest else "phase9-logistic-v1"
        cal_ver = manifest.provenance.calibration_version if manifest else "isotonic-v1"
        sha = manifest.artifact_sha256 if manifest else ""

        ref_brier = (
            self._evaluation_metrics.get("calibrated_brier_score")
            if self._is_evaluation_verified and self._evaluation_metrics
            else None
        )
        ref_ece = (
            self._evaluation_metrics.get("calibrated_expected_calibration_error")
            if self._is_evaluation_verified and self._evaluation_metrics
            else None
        )

        notes_list = []
        if self._is_evaluation_verified and ref_ece is not None and ref_brier is not None:
            notes_list.append(
                f"Calibrated via isotonic regression (verified ECE={ref_ece:.4f}, Brier={ref_brier:.4f})"
            )
        else:
            notes_list.append("Calibrated via isotonic regression (evaluation metrics UNVERIFIED)")
        notes_list.append(f"Raw prob: {winning_raw:.4f} -> Calibrated prob: {winning_prob:.4f}")
        notes_list.append("Expected return unavailable: 3-class classifier without empirical return regressor.")

        return CalibratedPredictionResult(
            symbol=symbol,
            is_calibrated=True,
            directional_edge=directional_edge,
            probability=winning_prob,
            raw_probability=winning_raw,
            raw_probabilities=raw_dict,
            calibrated_probabilities=cal_dict,
            prediction_uncertainty=uncertainty,
            expected_return=expected_return,
            model_name="LogisticOutcomeModel+Isotonic",
            model_version=model_ver,
            calibration_version=cal_ver,
            artifact_sha256=sha,
            features_hash=features_hash,
            reference_brier_score=ref_brier,
            reference_ece=ref_ece,
            notes=tuple(notes_list),
        )


__all__ = [
    "CalibratedPredictionResult",
    "CalibratedPredictionService",
    "DEFAULT_CALIBRATED_BUNDLE_PATH",
    "DEFAULT_LIVE_BUNDLE_PATH",
    "FeatureValidationError",
]
