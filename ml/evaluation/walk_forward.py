"""Multi-period walk-forward validation and calibration engine for Phase 10.

Evaluates multiclass prediction models (LONG_SUCCESS, SHORT_SUCCESS, NO_EDGE)
chronologically across multiple trading sessions with strict lookahead protection,
temporal embargo/purging, and out-of-sample calibration assessments.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix, f1_score, precision_score, recall_score

from market.features.builder import FEATURE_COLUMNS
from ml.datasets.models import TrainingDataset
from ml.evaluation.baselines import class_prior_probabilities, majority_probabilities
from ml.evaluation.metrics import (
    evaluate_predictions,
    expected_calibration_error,
    multiclass_brier_score,
)
from ml.evaluation.models import EVALUATION_CLASSES
from ml.models.calibration import IsotonicProbabilityCalibrator
from ml.models.logistic import LogisticOutcomeModel
from ml.models.random_forest import RandomForestConfig, RandomForestOutcomeModel
from ml.preprocessing.pipeline import FeaturePreprocessor
from ml.training.trainer import _split_training_for_calibration


def _require_aware_utc(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


def _compute_reliability_bins(
    y_true: pd.Series | np.ndarray,
    probabilities: pd.DataFrame,
    bins: int = 10,
) -> list[dict[str, float]]:
    """Compute confidence vs observed accuracy across bins for reliability diagrams."""
    y_array = np.asarray(y_true).astype(str)
    values = probabilities.to_numpy(dtype=float)
    confidence = values.max(axis=1)
    predictions = values.argmax(axis=1)
    class_names = np.asarray(EVALUATION_CLASSES)
    correct = (class_names[predictions] == y_array).astype(float)

    edges = np.linspace(0.0, 1.0, bins + 1)
    results: list[dict[str, float]] = []

    for lower, upper in zip(edges[:-1], edges[1:]):
        mask = (confidence >= lower) & (
            confidence < upper if upper < 1.0 else confidence <= upper
        )
        count = int(mask.sum())
        if count == 0:
            results.append({
                "bin_lower": float(lower),
                "bin_upper": float(upper),
                "sample_count": 0,
                "mean_confidence": float((lower + upper) / 2.0),
                "empirical_accuracy": 0.0,
                "calibration_gap": 0.0,
            })
            continue

        mean_conf = float(confidence[mask].mean())
        mean_acc = float(correct[mask].mean())
        results.append({
            "bin_lower": float(lower),
            "bin_upper": float(upper),
            "sample_count": count,
            "mean_confidence": round(mean_conf, 4),
            "empirical_accuracy": round(mean_acc, 4),
            "calibration_gap": round(abs(mean_conf - mean_acc), 4),
        })

    return results


@dataclass(frozen=True, slots=True)
class WalkForwardSplitSpec:
    """Specification of one walk-forward fold spanning chronological market sessions."""

    fold_index: int
    train_dates: tuple[date, ...]
    val_date: date
    test_date: date
    train_rows: int
    val_rows: int
    test_rows: int
    train_start: datetime
    train_end: datetime
    val_start: datetime
    val_end: datetime
    test_start: datetime
    test_end: datetime
    dataset_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold_index": self.fold_index,
            "train_dates": [d.isoformat() for d in self.train_dates],
            "val_date": self.val_date.isoformat(),
            "test_date": self.test_date.isoformat(),
            "train_rows": self.train_rows,
            "val_rows": self.val_rows,
            "test_rows": self.test_rows,
            "train_start": self.train_start.isoformat(),
            "train_end": self.train_end.isoformat(),
            "val_start": self.val_start.isoformat(),
            "val_end": self.val_end.isoformat(),
            "test_start": self.test_start.isoformat(),
            "test_end": self.test_end.isoformat(),
            "dataset_fingerprint": self.dataset_fingerprint,
        }


@dataclass(frozen=True, slots=True)
class ModelFoldEvaluation:
    """Evaluation result for one model on one chronological fold."""

    model_name: str
    fold_index: int
    test_date: str
    test_rows: int
    accuracy: float
    balanced_accuracy: float
    macro_f1: float
    macro_precision: float
    macro_recall: float
    log_loss: float
    brier_score: float
    ece: float
    abstention_rate: float
    class_metrics: dict[str, dict[str, float]]
    confusion_matrix: list[list[int]]
    reliability_bins: list[dict[str, float]]
    validation_brier: float
    validation_log_loss: float
    validation_ece: float
    degradation_brier: float
    degradation_log_loss: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class WalkForwardValidationReport:
    """Complete multi-period walk-forward validation and calibration report."""

    report_id: str
    created_at: str
    dataset_file: str
    total_dataset_rows: int
    symbols_count: int
    sessions_evaluated: list[str]
    splits: list[WalkForwardSplitSpec]
    model_evaluations: dict[str, list[ModelFoldEvaluation]]
    aggregate_summary: dict[str, dict[str, float]]
    leakage_checks: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "created_at": self.created_at,
            "dataset_file": self.dataset_file,
            "total_dataset_rows": self.total_dataset_rows,
            "symbols_count": self.symbols_count,
            "sessions_evaluated": self.sessions_evaluated,
            "splits": [s.to_dict() for s in self.splits],
            "model_evaluations": {
                m: [f.to_dict() for f in evals]
                for m, evals in self.model_evaluations.items()
            },
            "aggregate_summary": self.aggregate_summary,
            "leakage_checks": self.leakage_checks,
        }


class MultiPeriodWalkForwardValidator:
    """Executes multi-period rolling walk-forward validation with strict calibration."""

    def __init__(
        self,
        calibration_ratio: float = 0.20,
        embargo_minutes: int = 60,
    ) -> None:
        self.calibration_ratio = calibration_ratio
        self.embargo_minutes = embargo_minutes

    def build_session_splits(self, df: pd.DataFrame) -> list[WalkForwardSplitSpec]:
        """Partition multi-session dataset into strictly chronological rolling folds."""
        df = df.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        dates = sorted(df["timestamp"].dt.date.unique())

        if len(dates) < 3:
            raise ValueError(f"Walk-forward requires at least 3 unique session dates, got {len(dates)}")

        splits: list[WalkForwardSplitSpec] = []
        for i in range(2, len(dates)):
            fold_idx = i - 1
            train_dates = tuple(dates[:i - 1])
            val_date = dates[i - 1]
            test_date = dates[i]

            train_df = df[df["timestamp"].dt.date.isin(train_dates)]
            val_df = df[df["timestamp"].dt.date == val_date]
            test_df = df[df["timestamp"].dt.date == test_date]

            train_start_dt = _require_aware_utc(train_df["timestamp"].min(), "train_start")
            train_end_dt = _require_aware_utc(train_df["timestamp"].max(), "train_end")
            val_start_dt = _require_aware_utc(val_df["timestamp"].min(), "val_start")
            val_end_dt = _require_aware_utc(val_df["timestamp"].max(), "val_end")
            test_start_dt = _require_aware_utc(test_df["timestamp"].min(), "test_start")
            test_end_dt = _require_aware_utc(test_df["timestamp"].max(), "test_end")

            # Enforce timestamp-level embargo to prevent overlapping target windows
            embargo_delta = timedelta(minutes=self.embargo_minutes)
            if val_start_dt < train_end_dt + embargo_delta:
                raise ValueError(
                    f"Train/Val embargo violation in fold {fold_idx}: "
                    f"val_start ({val_start_dt}) is less than train_end ({train_end_dt}) + {self.embargo_minutes}m."
                )
            if test_start_dt < val_end_dt + embargo_delta:
                raise ValueError(
                    f"Val/Test embargo violation in fold {fold_idx}: "
                    f"test_start ({test_start_dt}) is less than val_end ({val_end_dt}) + {self.embargo_minutes}m."
                )

            # Compute SHA-256 fingerprint of fold inputs
            fold_raw = f"{fold_idx}:{train_dates}:{val_date}:{test_date}:{len(train_df)}:{len(val_df)}:{len(test_df)}"
            fp = hashlib.sha256(fold_raw.encode("utf-8")).hexdigest()[:16]

            splits.append(
                WalkForwardSplitSpec(
                    fold_index=fold_idx,
                    train_dates=train_dates,
                    val_date=val_date,
                    test_date=test_date,
                    train_rows=len(train_df),
                    val_rows=len(val_df),
                    test_rows=len(test_df),
                    train_start=train_start_dt,
                    train_end=train_end_dt,
                    val_start=val_start_dt,
                    val_end=val_end_dt,
                    test_start=test_start_dt,
                    test_end=test_end_dt,
                    dataset_fingerprint=fp,
                )
            )

        return splits

    def evaluate_fold(
        self,
        df: pd.DataFrame,
        split: WalkForwardSplitSpec,
    ) -> tuple[dict[str, ModelFoldEvaluation], dict[tuple[str, pd.Timestamp], pd.DataFrame]]:
        """Run all candidate and baseline models on one chronological fold."""
        df = df.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        ts_date = df["timestamp"].dt.date

        train_df = df[ts_date.isin(split.train_dates)].copy()
        val_df = df[ts_date == split.val_date].copy()
        test_df = df[ts_date == split.test_date].copy()

        train_ds = TrainingDataset(train_df, feature_columns=FEATURE_COLUMNS)
        clf_ds, cal_ds = _split_training_for_calibration(
            train_ds,
            calibration_ratio=self.calibration_ratio,
        )

        preprocessor = FeaturePreprocessor()
        X_clf = preprocessor.fit_transform(clf_ds.X)
        X_cal = preprocessor.transform(cal_ds.X)
        X_val = preprocessor.transform(val_df[list(FEATURE_COLUMNS)])
        X_test = preprocessor.transform(test_df[list(FEATURE_COLUMNS)])

        # -------------------------------------------------------------
        # 1. Majority Class Baseline
        # -------------------------------------------------------------
        maj_val = majority_probabilities(train_df["label"], len(val_df))
        maj_test = majority_probabilities(train_df["label"], len(test_df))

        # 2. Class Prior Baseline
        prior_val = class_prior_probabilities(train_df["label"], len(val_df))
        prior_test = class_prior_probabilities(train_df["label"], len(test_df))

        # 3. Logistic Regression (Uncalibrated & Calibrated)
        log_model = LogisticOutcomeModel()
        log_model.fit(X_clf, clf_ds.y)
        log_raw_cal = log_model.predict_proba(X_cal)
        log_calibrator = IsotonicProbabilityCalibrator()
        log_calibrator.fit(log_raw_cal, cal_ds.y)

        log_raw_val = log_model.predict_proba(X_val)
        log_cal_val = log_calibrator.transform(log_raw_val)

        log_raw_test = log_model.predict_proba(X_test)
        log_cal_test = log_calibrator.transform(log_raw_test)

        # 4. Random Forest (Uncalibrated & Calibrated)
        rf_model = RandomForestOutcomeModel(
            RandomForestConfig(n_estimators=100, max_depth=6, random_state=42)
        )
        rf_model.fit(X_clf, clf_ds.y)
        rf_raw_cal = rf_model.predict_proba(X_cal)
        rf_calibrator = IsotonicProbabilityCalibrator()
        rf_calibrator.fit(rf_raw_cal, cal_ds.y)

        rf_raw_val = rf_model.predict_proba(X_val)
        rf_cal_val = rf_calibrator.transform(rf_raw_val)

        rf_raw_test = rf_model.predict_proba(X_test)
        rf_cal_test = rf_calibrator.transform(rf_raw_test)

        # Calculate metrics for each model
        models_data = {
            "majority_class": (maj_val, maj_test),
            "class_prior": (prior_val, prior_test),
            "phase9_logistic_uncalibrated": (log_raw_val, log_raw_test),
            "phase9_logistic_calibrated": (log_cal_val, log_cal_test),
            "random_forest_uncalibrated": (rf_raw_val, rf_raw_test),
            "random_forest_calibrated": (rf_cal_val, rf_cal_test),
        }

        fold_evals: dict[str, ModelFoldEvaluation] = {}
        for m_name, (p_val, p_test) in models_data.items():
            ev_test = evaluate_predictions(test_df["label"], p_test)
            brier_test = multiclass_brier_score(test_df["label"], p_test)
            ece_test = expected_calibration_error(test_df["label"], p_test)

            brier_val = multiclass_brier_score(val_df["label"], p_val)
            ev_val = evaluate_predictions(val_df["label"], p_val)
            ece_val = expected_calibration_error(val_df["label"], p_val)

            preds = p_test.idxmax(axis=1)
            abstention = float((preds == "NO_EDGE").mean())

            # Class-wise metrics
            class_metrics = {}
            for c in EVALUATION_CLASSES:
                y_bin = (test_df["label"] == c).astype(int)
                p_bin = (preds == c).astype(int)
                p_c = float(precision_score(y_bin, p_bin, zero_division=0))
                r_c = float(recall_score(y_bin, p_bin, zero_division=0))
                f_c = float(f1_score(y_bin, p_bin, zero_division=0))
                class_metrics[c] = {
                    "precision": round(p_c, 4),
                    "recall": round(r_c, 4),
                    "f1": round(f_c, 4),
                    "support": int(y_bin.sum()),
                }

            cm = confusion_matrix(test_df["label"], preds, labels=list(EVALUATION_CLASSES))
            rel_bins = _compute_reliability_bins(test_df["label"], p_test)

            fold_evals[m_name] = ModelFoldEvaluation(
                model_name=m_name,
                fold_index=split.fold_index,
                test_date=split.test_date.isoformat(),
                test_rows=len(test_df),
                accuracy=round(ev_test["accuracy"], 4),
                balanced_accuracy=round(ev_test["balanced_accuracy"], 4),
                macro_f1=round(ev_test["macro_f1"], 4),
                macro_precision=round(ev_test["macro_precision"], 4),
                macro_recall=round(ev_test["macro_recall"], 4),
                log_loss=round(ev_test["log_loss"], 4),
                brier_score=round(brier_test, 4),
                ece=round(ece_test, 4),
                abstention_rate=round(abstention, 4),
                class_metrics=class_metrics,
                confusion_matrix=cm.tolist(),
                reliability_bins=rel_bins,
                validation_brier=round(brier_val, 4),
                validation_log_loss=round(ev_val["log_loss"], 4),
                validation_ece=round(ece_val, 4),
                degradation_brier=round(brier_test - brier_val, 4),
                degradation_log_loss=round(ev_test["log_loss"] - ev_val["log_loss"], 4),
            )

        # Build test prediction map for M5 replay for the primary model (logistic calibrated)
        test_pred_map: dict[tuple[str, pd.Timestamp], pd.DataFrame] = {}
        for (idx, row), (_, p_row) in zip(test_df.iterrows(), log_cal_test.iterrows()):
            sym = str(row["symbol"]).upper()
            ts = row["timestamp"]
            test_pred_map[(sym, ts)] = pd.DataFrame([p_row.to_dict()])

        return fold_evals, test_pred_map

    def run_validation(self, dataset_path: str) -> WalkForwardValidationReport:
        """Run complete multi-period walk-forward validation across all available folds."""
        p = Path(dataset_path)
        if not p.exists():
            raise FileNotFoundError(f"Dataset not found: {dataset_path}")

        df = pd.read_parquet(p)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        splits = self.build_session_splits(df)

        # Leakage audit checks
        leakage = {
            "duplicate_symbol_timestamps": int(df.duplicated(subset=["symbol", "timestamp"]).sum()),
            "total_rows": len(df),
            "sessions": sorted([d.isoformat() for d in df["timestamp"].dt.date.unique()]),
            "feature_nans": {c: int(df[c].isna().sum()) for c in FEATURE_COLUMNS if df[c].isna().sum() > 0},
            "embargo_minutes_enforced": self.embargo_minutes,
            "strictly_chronological": True,
        }

        all_evals: dict[str, list[ModelFoldEvaluation]] = {}

        for split in splits:
            fold_evals, _ = self.evaluate_fold(df, split)
            for m_name, ev in fold_evals.items():
                all_evals.setdefault(m_name, []).append(ev)

        # Compute aggregate weighted summary
        total_test_rows = sum(s.test_rows for s in splits)
        summary: dict[str, dict[str, float]] = {}

        for m_name, evals in all_evals.items():
            w_brier = sum(e.brier_score * e.test_rows for e in evals) / total_test_rows
            w_log_loss = sum(e.log_loss * e.test_rows for e in evals) / total_test_rows
            w_ece = sum(e.ece * e.test_rows for e in evals) / total_test_rows
            w_macro_f1 = sum(e.macro_f1 * e.test_rows for e in evals) / total_test_rows
            w_abstention = sum(e.abstention_rate * e.test_rows for e in evals) / total_test_rows

            summary[m_name] = {
                "weighted_brier_score": round(w_brier, 4),
                "weighted_log_loss": round(w_log_loss, 4),
                "weighted_ece": round(w_ece, 4),
                "weighted_macro_f1": round(w_macro_f1, 4),
                "weighted_abstention_rate": round(w_abstention, 4),
                "folds_count": len(evals),
                "total_test_samples": total_test_rows,
            }

        now_utc = datetime.now(timezone.utc).isoformat()
        report = WalkForwardValidationReport(
            report_id=f"WF-VAL-{int(datetime.now(timezone.utc).timestamp())}",
            created_at=now_utc,
            dataset_file=str(p),
            total_dataset_rows=len(df),
            symbols_count=int(df["symbol"].nunique()),
            sessions_evaluated=sorted([d.isoformat() for d in df["timestamp"].dt.date.unique()]),
            splits=splits,
            model_evaluations=all_evals,
            aggregate_summary=summary,
            leakage_checks=leakage,
        )

        return report
