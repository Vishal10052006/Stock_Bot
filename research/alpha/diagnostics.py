"""Phase 11 Alpha Diagnostics and Feature Value Research Engine.

Evaluates whether existing point-in-time features contain persistent, out-of-sample
predictive value beyond the unconditioned class-prior benchmark.

Features:
- Univariate IC, IC stability (IR), Mutual Information, and One-vs-Rest AUC.
- Controlled feature group ablations across identical walk-forward folds.
- Cross-sectional timestamp-clustered block bootstrapping for rigorous statistical inference.
- Sector and session stratification.
- Benchmark comparisons against unconditional class priors.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np
import pandas as pd
from scipy.stats import spearmanr
from sklearn.feature_selection import mutual_info_classif
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

from market.features.builder import FEATURE_COLUMNS
from ml.evaluation.baselines import class_prior_probabilities
from ml.evaluation.metrics import (
    evaluate_predictions,
    expected_calibration_error,
    multiclass_brier_score,
)
from ml.evaluation.models import EVALUATION_CLASSES
from ml.evaluation.walk_forward import (
    MultiPeriodWalkForwardValidator,
    WalkForwardSplitSpec,
)
from ml.models.calibration import IsotonicProbabilityCalibrator


# Coherent feature groupings based on domain role
FEATURE_GROUP_DEFINITIONS: dict[str, tuple[str, ...]] = {
    "all_features": tuple(FEATURE_COLUMNS),
    "trend": (
        "price_ema_9_distance_pct",
        "price_ema_20_distance_pct",
        "price_ema_50_distance_pct",
        "ema_9_20_distance_pct",
        "ema_20_50_distance_pct",
    ),
    "momentum": (
        "rsi_14",
        "macd_histogram",
        "roc_14",
    ),
    "trend_momentum_vwap": (
        "price_ema_9_distance_pct",
        "price_ema_20_distance_pct",
        "price_ema_50_distance_pct",
        "ema_9_20_distance_pct",
        "ema_20_50_distance_pct",
        "rsi_14",
        "macd_histogram",
        "roc_14",
        "vwap_distance_pct",
    ),
    "volatility_range": (
        "atr_normalized",
        "bb_width_normalized",
        "realized_volatility_20",
    ),
    "volume_liquidity": (
        "rvol_20",
        "volume_change_1",
    ),
    "price_structure_levels": (
        "distance_to_support_pct",
        "distance_to_resistance_pct",
        "previous_day_high_distance_pct",
        "previous_day_low_distance_pct",
        "swing_high_distance_pct",
        "swing_low_distance_pct",
    ),
    "opening_range": (
        "opening_range_high_distance_pct",
        "opening_range_low_distance_pct",
        "opening_range_width_normalized",
    ),
    "breakout_retest": (
        "retest_up",
        "retest_down",
        "retest_distance_pct",
    ),
    "candle_structure": (
        "higher_high",
        "lower_low",
        "higher_low",
        "lower_high",
    ),
    "market_sector_context": (
        "market_return_1",
        "market_return_3",
        "market_return_12",
        "market_volatility_20",
        "sector_return_1",
        "sector_return_3",
        "sector_return_12",
        "sector_volatility_20",
        "stock_vs_market_return_1",
        "stock_vs_sector_return_1",
    ),
    "structure_plus_volatility": (
        "distance_to_resistance_pct",
        "distance_to_support_pct",
        "swing_high_distance_pct",
        "swing_low_distance_pct",
        "atr_normalized",
        "realized_volatility_20",
        "opening_range_width_normalized",
    ),
}


@dataclass(frozen=True, slots=True)
class UnivariateFeatureDiagnostic:
    """Out-of-sample predictive diagnostic for a single feature."""

    feature: str
    total_samples: int
    missing_count: int
    missing_pct: float
    mean_directional_ic: float
    ic_std: float
    information_ratio: float
    mutual_information: float
    auc_long: float
    auc_short: float
    auc_no_edge: float
    out_of_sample_brier: float
    class_prior_brier: float
    brier_excess_loss: float
    beats_prior: bool
    direction_sign_consistency: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class FeatureGroupAblationResult:
    """Out-of-sample performance result for a coherent feature group."""

    group_name: str
    features_count: int
    features: tuple[str, ...]
    uncalibrated_weighted_brier: float
    calibrated_weighted_brier: float
    calibrated_weighted_ece: float
    calibrated_weighted_log_loss: float
    fold_briers: tuple[float, ...]
    beats_prior_aggregate: bool
    folds_beating_prior: int
    bootstrap_brier_ci_lower: float
    bootstrap_brier_ci_upper: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "group_name": self.group_name,
            "features_count": self.features_count,
            "features": list(self.features),
            "uncalibrated_weighted_brier": round(self.uncalibrated_weighted_brier, 4),
            "calibrated_weighted_brier": round(self.calibrated_weighted_brier, 4),
            "calibrated_weighted_ece": round(self.calibrated_weighted_ece, 4),
            "calibrated_weighted_log_loss": round(self.calibrated_weighted_log_loss, 4),
            "fold_briers": [round(b, 4) for b in self.fold_briers],
            "beats_prior_aggregate": self.beats_prior_aggregate,
            "folds_beating_prior": self.folds_beating_prior,
            "bootstrap_brier_ci_lower": round(self.bootstrap_brier_ci_lower, 4),
            "bootstrap_brier_ci_upper": round(self.bootstrap_brier_ci_upper, 4),
        }


class AlphaDiagnosticsEngine:
    """Performs empirical feature analysis and ablation testing across walk-forward folds."""

    def __init__(self, calibration_ratio: float = 0.20, embargo_minutes: int = 60) -> None:
        self.calibration_ratio = calibration_ratio
        self.embargo_minutes = embargo_minutes
        self.validator = MultiPeriodWalkForwardValidator(
            calibration_ratio=calibration_ratio,
            embargo_minutes=embargo_minutes,
        )

    def evaluate_univariate_features(
        self,
        df: pd.DataFrame,
        splits: Sequence[WalkForwardSplitSpec],
    ) -> list[UnivariateFeatureDiagnostic]:
        """Compute univariate out-of-sample metrics for each feature individually."""
        df = df.copy()
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        label_map = {"LONG_SUCCESS": 1, "SHORT_SUCCESS": -1, "NO_EDGE": 0}
        df["target_dir"] = df["label"].map(label_map)

        total_rows = len(df)
        total_test_rows = sum(s.test_rows for s in splits)
        classes_canonical = list(EVALUATION_CLASSES)

        diagnostics: list[UnivariateFeatureDiagnostic] = []

        for feat in FEATURE_COLUMNS:
            missing_cnt = int(df[feat].isna().sum())
            missing_pct = round(missing_cnt / total_rows * 100.0, 2)

            fold_ics: list[float] = []
            fold_briers: list[float] = []
            fold_prior_briers: list[float] = []
            fold_auc_long: list[float] = []
            fold_auc_short: list[float] = []
            fold_auc_no_edge: list[float] = []

            for s in splits:
                tr = df[df["timestamp"].dt.date.isin(s.train_dates)].copy()
                te = df[df["timestamp"].dt.date == s.test_date].copy()

                # Calculate prior Brier for this fold
                p_prior = class_prior_probabilities(tr["label"], len(te))
                b_prior = multiclass_brier_score(te["label"], p_prior)
                fold_prior_briers.append(b_prior * len(te))

                # Directional Spearman Rank IC
                valid_test = te.dropna(subset=[feat, "target_dir"])
                if len(valid_test) > 20:
                    ic, _ = spearmanr(valid_test[feat], valid_test["target_dir"])
                    fold_ics.append(float(ic) if np.isfinite(ic) else 0.0)
                else:
                    fold_ics.append(0.0)

                # Univariate Model Brier Score
                imp = SimpleImputer(strategy="median")
                scaler = StandardScaler()
                X_tr = scaler.fit_transform(imp.fit_transform(tr[[feat]]))
                X_te = scaler.transform(imp.transform(te[[feat]]))

                clf = LogisticRegression(C=0.1, max_iter=500, class_weight="balanced")
                clf.fit(X_tr, tr["label"])
                probs_raw = clf.predict_proba(X_te)

                p_df = pd.DataFrame(0.0, index=range(len(te)), columns=classes_canonical)
                for idx, c in enumerate(clf.classes_):
                    p_df[str(c)] = probs_raw[:, idx]
                p_df = p_df[classes_canonical]

                b_feat = multiclass_brier_score(te["label"], p_df)
                fold_briers.append(b_feat * len(te))

                # One-vs-Rest AUCs
                for c, container in [
                    ("LONG_SUCCESS", fold_auc_long),
                    ("SHORT_SUCCESS", fold_auc_short),
                    ("NO_EDGE", fold_auc_no_edge),
                ]:
                    y_bin = (te["label"] == c).astype(int)
                    if len(np.unique(y_bin)) > 1:
                        try:
                            score = float(roc_auc_score(y_bin, p_df[c]))
                            container.append(score)
                        except Exception:
                            container.append(0.50)
                    else:
                        container.append(0.50)

            # Mutual information computed on all available data
            clean_df = df.dropna(subset=[feat, "label"])
            if len(clean_df) > 50:
                mi = float(mutual_info_classif(clean_df[[feat]], clean_df["label"], random_state=42)[0])
            else:
                mi = 0.0

            mean_ic = float(np.mean(fold_ics)) if fold_ics else 0.0
            std_ic = float(np.std(fold_ics)) if fold_ics else 0.0
            ir = float(mean_ic / (std_ic + 1e-6)) if std_ic > 0 else 0.0

            w_brier = sum(fold_briers) / total_test_rows
            w_prior_brier = sum(fold_prior_briers) / total_test_rows
            excess_loss = w_brier - w_prior_brier
            beats = w_brier < w_prior_brier

            # Proportion of folds with the same sign as mean_ic
            sign_agreements = sum((np.sign(ic) == np.sign(mean_ic)) for ic in fold_ics)
            sign_consistency = float(sign_agreements / len(fold_ics)) if fold_ics else 0.0

            diagnostics.append(
                UnivariateFeatureDiagnostic(
                    feature=feat,
                    total_samples=total_rows,
                    missing_count=missing_cnt,
                    missing_pct=missing_pct,
                    mean_directional_ic=round(mean_ic, 4),
                    ic_std=round(std_ic, 4),
                    information_ratio=round(ir, 2),
                    mutual_information=round(mi, 4),
                    auc_long=round(float(np.mean(fold_auc_long)), 4),
                    auc_short=round(float(np.mean(fold_auc_short)), 4),
                    auc_no_edge=round(float(np.mean(fold_auc_no_edge)), 4),
                    out_of_sample_brier=round(w_brier, 4),
                    class_prior_brier=round(w_prior_brier, 4),
                    brier_excess_loss=round(excess_loss, 4),
                    beats_prior=beats,
                    direction_sign_consistency=round(sign_consistency, 2),
                )
            )

        return diagnostics

    def evaluate_feature_group_ablations(
        self,
        df: pd.DataFrame,
        splits: Sequence[WalkForwardSplitSpec],
        groups: Mapping[str, Sequence[str]] | None = None,
    ) -> list[FeatureGroupAblationResult]:
        """Perform controlled out-of-sample ablations across feature groups."""
        groups_to_run = groups or FEATURE_GROUP_DEFINITIONS
        total_test_rows = sum(s.test_rows for s in splits)
        classes_canonical = list(EVALUATION_CLASSES)

        # Baseline class prior benchmark
        prior_briers = []
        for s in splits:
            tr = df[df["timestamp"].dt.date.isin(s.train_dates)]
            te = df[df["timestamp"].dt.date == s.test_date]
            p_pr = class_prior_probabilities(tr["label"], len(te))
            prior_briers.append(multiclass_brier_score(te["label"], p_pr))
        
        ablation_results: list[FeatureGroupAblationResult] = []

        for g_name, feats in groups_to_run.items():
            uncal_fold_briers: list[float] = []
            cal_fold_briers: list[float] = []
            cal_fold_eces: list[float] = []
            cal_fold_log_losses: list[float] = []
            all_test_preds: list[pd.DataFrame] = []
            all_test_labels: list[pd.Series] = []
            all_test_timestamps: list[pd.Series] = []

            for fold_idx, s in enumerate(splits):
                tr = df[df["timestamp"].dt.date.isin(s.train_dates)].copy()
                te = df[df["timestamp"].dt.date == s.test_date].copy()

                # Temporal calibration holdout inside training partition
                ts_sorted = tr["timestamp"].drop_duplicates().sort_values().reset_index(drop=True)
                cal_count = max(1, int(len(ts_sorted) * self.calibration_ratio))
                clf_ts = ts_sorted.iloc[:-cal_count]
                cal_ts = ts_sorted.iloc[-cal_count:]

                clf_df = tr[tr["timestamp"].isin(clf_ts)]
                cal_df = tr[tr["timestamp"].isin(cal_ts)]

                imp = SimpleImputer(strategy="median")
                scaler = StandardScaler()

                X_clf = scaler.fit_transform(imp.fit_transform(clf_df[list(feats)]))
                X_cal = scaler.transform(imp.transform(cal_df[list(feats)]))
                X_te = scaler.transform(imp.transform(te[list(feats)]))

                clf = LogisticRegression(C=0.1, max_iter=1000, class_weight="balanced")
                clf.fit(X_clf, clf_df["label"])

                # Raw uncalibrated probabilities
                p_uncal_raw = clf.predict_proba(X_te)
                p_uncal = pd.DataFrame(0.0, index=range(len(te)), columns=classes_canonical)
                for idx, c in enumerate(clf.classes_):
                    p_uncal[str(c)] = p_uncal_raw[:, idx]
                p_uncal = p_uncal[classes_canonical]
                b_uncal = multiclass_brier_score(te["label"], p_uncal)
                uncal_fold_briers.append(b_uncal)

                # Calibrator fitting on calibration holdout
                p_cal_raw = clf.predict_proba(X_cal)
                p_cal_tr = pd.DataFrame(0.0, index=range(len(cal_df)), columns=classes_canonical)
                for idx, c in enumerate(clf.classes_):
                    p_cal_tr[str(c)] = p_cal_raw[:, idx]
                p_cal_tr = p_cal_tr[classes_canonical]

                calibrator = IsotonicProbabilityCalibrator()
                calibrator.fit(p_cal_tr, cal_df["label"])

                # Transform test set
                p_cal_te = calibrator.transform(p_uncal)
                b_cal = multiclass_brier_score(te["label"], p_cal_te)
                ece_cal = expected_calibration_error(te["label"], p_cal_te)
                ev_cal = evaluate_predictions(te["label"], p_cal_te)
                ll_cal = float(ev_cal["log_loss"])

                cal_fold_briers.append(b_cal)
                cal_fold_eces.append(ece_cal)
                cal_fold_log_losses.append(ll_cal)

                all_test_preds.append(p_cal_te)
                all_test_labels.append(te["label"].reset_index(drop=True))
                all_test_timestamps.append(te["timestamp"].reset_index(drop=True))

            # Aggregate weighted metrics
            w_uncal_brier = sum(b * s.test_rows for b, s in zip(uncal_fold_briers, splits)) / total_test_rows
            w_cal_brier = sum(b * s.test_rows for b, s in zip(cal_fold_briers, splits)) / total_test_rows
            w_cal_ece = sum(e * s.test_rows for e, s in zip(cal_fold_eces, splits)) / total_test_rows
            w_cal_ll = sum(l * s.test_rows for l, s in zip(cal_fold_log_losses, splits)) / total_test_rows

            folds_won = sum(cb < pb for cb, pb in zip(cal_fold_briers, prior_briers))
            w_prior_brier = sum(pb * s.test_rows for pb, s in zip(prior_briers, splits)) / total_test_rows
            beats_prior = w_cal_brier < w_prior_brier

            # Timestamp-clustered bootstrap for 95% confidence interval
            full_preds = pd.concat(all_test_preds, ignore_index=True)
            full_labels = pd.concat(all_test_labels, ignore_index=True)
            full_ts = pd.concat(all_test_timestamps, ignore_index=True)

            ci_low, ci_high = self._timestamp_clustered_bootstrap_brier_ci(
                full_labels,
                full_preds,
                full_ts,
                iterations=500,
            )

            ablation_results.append(
                FeatureGroupAblationResult(
                    group_name=g_name,
                    features_count=len(feats),
                    features=tuple(feats),
                    uncalibrated_weighted_brier=w_uncal_brier,
                    calibrated_weighted_brier=w_cal_brier,
                    calibrated_weighted_ece=w_cal_ece,
                    calibrated_weighted_log_loss=w_cal_ll,
                    fold_briers=tuple(cal_fold_briers),
                    beats_prior_aggregate=beats_prior,
                    folds_beating_prior=folds_won,
                    bootstrap_brier_ci_lower=ci_low,
                    bootstrap_brier_ci_upper=ci_high,
                )
            )

        return ablation_results

    @staticmethod
    def _timestamp_clustered_bootstrap_brier_ci(
        y_true: pd.Series,
        probabilities: pd.DataFrame,
        timestamps: pd.Series,
        iterations: int = 500,
        ci_level: float = 0.95,
        seed: int = 42,
    ) -> tuple[float, float]:
        """Compute Brier Score confidence intervals clustering by timestamp to preserve cross-stock dependence."""
        rng = np.random.RandomState(seed)
        unique_ts = timestamps.unique()
        n_clusters = len(unique_ts)

        # Precompute per-sample Brier squared errors
        targets = np.zeros_like(probabilities.to_numpy())
        for idx, c in enumerate(EVALUATION_CLASSES):
            targets[:, idx] = (y_true.to_numpy() == c).astype(float)
        sq_errors = np.sum((probabilities.to_numpy() - targets) ** 2, axis=1)

        ts_array = timestamps.to_numpy()
        # Group error indices by timestamp
        cluster_indices = [np.where(ts_array == t)[0] for t in unique_ts]

        boot_means: list[float] = []
        for _ in range(iterations):
            sampled_cluster_ids = rng.choice(n_clusters, size=n_clusters, replace=True)
            sampled_idx = np.concatenate([cluster_indices[i] for i in sampled_cluster_ids])
            boot_means.append(float(np.mean(sq_errors[sampled_idx])))

        alpha = (1.0 - ci_level) / 2.0
        ci_low = float(np.percentile(boot_means, alpha * 100))
        ci_high = float(np.percentile(boot_means, (1.0 - alpha) * 100))
        return ci_low, ci_high
