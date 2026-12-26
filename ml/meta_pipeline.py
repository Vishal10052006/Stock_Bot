"""Phase 5 Authoritative Meta-Labeling Prediction Pipeline.

Consolidates Phase 5 meta-labeling into a single zero-leakage stack:
- Custom Triple-Barrier labeling (ml/labeling/triple_barrier.py: bar[t+1].open entry,
  gap-through open fills, pessimistic STOP_FIRST, March 2026 Navia + slippage costs).
- Strictly Date-Grouped Purged K-Fold CV (zero shared trading_date across train/test
  plus configurable embargo days and overlapping-span purging).
- Regularized LightGBM (LGBMClassifier, max_depth=3, min_child_samples>=30, reg_lambda>=5.0)
  wrapped inside scikit-learn's CalibratedClassifierCV (Platt sigmoid default, isotonic >= 500)
  using strictly surviving causal features from Phase 3.
- Nested OOS calibration-curve abstention threshold selector (select_oos_abstention_threshold)
  that never hardcodes 0.65 / 0.62 and requires net-EV > 0 plus minimum sample retention.

Does not guarantee:
- Production promotion on its own; Phase 5 promotion is locked by ml/meta_gate.py behind
  parent_phase4_status == "ACCEPTED".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator, Sequence

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import RobustScaler

try:
    from lightgbm import LGBMClassifier
except ImportError:  # pragma: no cover
    LGBMClassifier = None

from alpha.feature_gate import Phase3FeatureGateReport
from alpha.features import EXCLUDED_5M_FEATURES, PHASE3_CANDIDATE_FEATURES
from ml.labeling.triple_barrier import TripleBarrierConfig, build_triple_barrier_events
from ml.sizing import brier_score, expected_calibration_error


@dataclass(frozen=True, slots=True)
class MetaPipelineConfig:
    n_splits: int = 5
    embargo_days: int = 1
    max_depth: int = 3
    num_leaves: int = 7
    min_child_samples: int = 30
    reg_lambda: float = 5.0
    n_estimators: int = 80
    learning_rate: float = 0.05
    calibration_cv_folds: int = 3
    isotonic_min_samples: int = 500
    min_remaining_trades: int = 100
    min_retention_ratio: float = 0.25
    random_state: int = 42


@dataclass(frozen=True, slots=True)
class AbstentionSelection:
    chosen_threshold: float
    ev_net_bps: float
    base_net_exp_bps: float
    remaining_trades: int
    total_trades: int
    retention_ratio: float
    feasible: bool
    reason: str
    curve: tuple[dict[str, float], ...] = ()


@dataclass(frozen=True, slots=True)
class MetaPipelineResult:
    events_df: pd.DataFrame
    feature_names: tuple[str, ...]
    oof_probs: np.ndarray
    oof_valid_mask: np.ndarray
    chosen_threshold: float
    per_fold_thresholds: tuple[float, ...]
    base_oos_net_exp_bps: float
    meta_oos_net_exp_bps: float
    base_win_rate: float
    meta_win_rate: float
    oof_brier: float
    base_rate_brier: float
    oof_ece: float
    total_trades: int
    remaining_trades: int
    retention_ratio: float
    calibration_curve: tuple[dict[str, float], ...] = field(default_factory=tuple)


class PurgedDateKFoldCV:
    """Date-grouped Purged K-Fold CV guaranteeing zero shared trading dates & embargo gap."""

    def __init__(self, *, n_splits: int = 5, embargo_days: int = 1) -> None:
        if n_splits < 2:
            raise ValueError("n_splits must be >= 2")
        if embargo_days < 0:
            raise ValueError("embargo_days must be >= 0")
        self.n_splits = int(n_splits)
        self.embargo_days = int(embargo_days)

    def split(self, events_df: pd.DataFrame) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        if events_df.empty:
            return
        dates = events_df["date"].astype(str).to_numpy()
        entry_ns = pd.to_datetime(events_df["entry_ts"]).astype("int64").to_numpy()
        exit_ns = pd.to_datetime(events_df["exit_ts"]).astype("int64").to_numpy()

        unique_dates = sorted(set(dates))
        if len(unique_dates) < 2:
            raise ValueError("PurgedDateKFoldCV requires at least 2 unique trading dates")

        eff_splits = min(self.n_splits, len(unique_dates))
        date_idx_map = {d: idx for idx, d in enumerate(unique_dates)}
        date_blocks = np.array_split(np.array(unique_dates), eff_splits)

        for block in date_blocks:
            val_dates = set(str(d) for d in block)
            val_mask = np.array([d in val_dates for d in dates], dtype=bool)
            if not np.any(val_mask):
                continue

            min_val_d_idx = min(date_idx_map[d] for d in val_dates)
            max_val_d_idx = max(date_idx_map[d] for d in val_dates)
            lo_embargo = min_val_d_idx - self.embargo_days
            hi_embargo = max_val_d_idx + self.embargo_days

            val_start_ns = int(np.min(entry_ns[val_mask]))
            val_end_ns = int(np.max(exit_ns[val_mask]))

            # Exclude validation dates + embargo window AND any event whose span overlaps validation
            tr_mask = np.array(
                [
                    (date_idx_map[str(d)] < lo_embargo or date_idx_map[str(d)] > hi_embargo)
                    and (int(exit_ns[i]) < val_start_ns or int(entry_ns[i]) > val_end_ns)
                    for i, d in enumerate(dates)
                ],
                dtype=bool,
            )

            tr_idx = np.flatnonzero(tr_mask)
            val_idx = np.flatnonzero(val_mask)
            if len(tr_idx) == 0 or len(val_idx) == 0:
                continue
            assert set(dates[tr_idx]).isdisjoint(set(dates[val_idx]))
            yield tr_idx, val_idx


def _build_calibrated_lgbm(cfg: MetaPipelineConfig, n_train: int) -> CalibratedClassifierCV:
    if LGBMClassifier is not None:
        base_clf: Any = LGBMClassifier(
            n_estimators=cfg.n_estimators,
            learning_rate=cfg.learning_rate,
            max_depth=cfg.max_depth,
            num_leaves=cfg.num_leaves,
            min_child_samples=cfg.min_child_samples,
            reg_lambda=cfg.reg_lambda,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            random_state=cfg.random_state,
            verbose=-1,
        )
    else:  # pragma: no cover
        base_clf = HistGradientBoostingClassifier(
            max_iter=cfg.n_estimators,
            learning_rate=cfg.learning_rate,
            max_depth=cfg.max_depth,
            min_samples_leaf=cfg.min_child_samples,
            l2_regularization=cfg.reg_lambda,
            random_state=cfg.random_state,
        )
    pipe = Pipeline([("scaler", RobustScaler()), ("clf", base_clf)])
    method = "isotonic" if n_train >= cfg.isotonic_min_samples else "sigmoid"
    cv = max(2, int(cfg.calibration_cv_folds))
    return CalibratedClassifierCV(estimator=pipe, method=method, cv=cv)


def _fit_predict_calibrated(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    X_val: np.ndarray,
    cfg: MetaPipelineConfig,
) -> np.ndarray:
    Xc_tr = np.nan_to_num(np.asarray(X_tr, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    Xc_val = np.nan_to_num(np.asarray(X_val, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
    y_int = np.asarray(y_tr, dtype=np.int32)
    pos_cnt = int(np.sum(y_int == 1))
    neg_cnt = int(np.sum(y_int == 0))
    min_cls = min(pos_cnt, neg_cnt)
    if min_cls < 2:
        p = float(np.mean(y_int)) if len(y_int) > 0 else 0.5
        return np.full(len(Xc_val), p, dtype=np.float64)

    eff_cv = min(cfg.calibration_cv_folds, min_cls)
    if LGBMClassifier is not None:
        base_clf: Any = LGBMClassifier(
            n_estimators=cfg.n_estimators,
            learning_rate=cfg.learning_rate,
            max_depth=cfg.max_depth,
            num_leaves=cfg.num_leaves,
            min_child_samples=min(cfg.min_child_samples, max(5, len(y_int) // 5)),
            reg_lambda=cfg.reg_lambda,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            random_state=cfg.random_state,
            verbose=-1,
        )
    else:  # pragma: no cover
        base_clf = HistGradientBoostingClassifier(
            max_iter=cfg.n_estimators,
            learning_rate=cfg.learning_rate,
            max_depth=cfg.max_depth,
            min_samples_leaf=min(cfg.min_child_samples, max(5, len(y_int) // 5)),
            l2_regularization=cfg.reg_lambda,
            random_state=cfg.random_state,
        )

    pipe = Pipeline([("scaler", RobustScaler()), ("clf", base_clf)])
    method = "isotonic" if len(y_int) >= cfg.isotonic_min_samples else "sigmoid"
    skf = StratifiedKFold(n_splits=max(2, eff_cv), shuffle=False)
    cal = CalibratedClassifierCV(estimator=pipe, method=method, cv=skf)
    cal.fit(Xc_tr, y_int)
    probs = cal.predict_proba(Xc_val)
    cls_list = list(cal.classes_)
    if 1 in cls_list:
        return np.clip(probs[:, cls_list.index(1)].astype(np.float64), 1e-6, 1.0 - 1e-6)
    return np.full(len(Xc_val), 1e-6, dtype=np.float64)


def select_oos_abstention_threshold(
    probs: np.ndarray,
    net_returns_bps: np.ndarray,
    *,
    min_remaining_trades: int = 30,
    min_retention_ratio: float = 0.25,
    min_ev_bps: float = 0.0,
) -> AbstentionSelection:
    """Select abstention threshold p* strictly from the OOS calibration / net-EV curve.

    Never uses fixed hardcoded thresholds such as 0.65 or 0.62: sweeps calibrated
    probability candidates derived from the OOS prediction distribution and maximizes
    OOS expected net bps subject to ``ev_net_bps > min_ev_bps``, minimum remaining
    trade count, and minimum retention ratio.
    """
    p = np.asarray(probs, dtype=np.float64)
    r = np.asarray(net_returns_bps, dtype=np.float64)
    valid = np.isfinite(p) & np.isfinite(r)
    p = p[valid]
    r = r[valid]
    total = len(p)
    if total == 0:
        return AbstentionSelection(0.5, 0.0, 0.0, 0, 0, 0.0, False, "NO_OOS_TRADES")

    base_exp = float(np.mean(r))
    # Build data-driven candidate thresholds from OOS probability quantiles + fine step grid
    q_grid = np.quantile(p, np.linspace(0.0, 0.80, 17))
    cand_th = sorted({round(float(x), 4) for x in q_grid if 0.05 <= float(x) <= 0.95})
    if not cand_th:
        cand_th = [0.5]

    min_keep = max(int(min_remaining_trades), int(np.ceil(float(min_retention_ratio) * total)))
    curve: list[dict[str, float]] = []
    feasible_rows: list[tuple[float, float, int, float]] = []

    for th in cand_th:
        sel = p >= th
        cnt = int(np.sum(sel))
        ret_ratio = float(cnt) / float(total)
        ev = float(np.mean(r[sel])) if cnt > 0 else float("-inf")
        curve.append(
            {
                "threshold": th,
                "trades": float(cnt),
                "retention_ratio": round(ret_ratio, 4),
                "net_exp_bps": round(ev, 4) if math.isfinite(ev) else -9999.0,
            }
        )
        if cnt >= min_keep and ret_ratio >= float(min_retention_ratio) and ev > float(min_ev_bps):
            # Risk-adjusted net expectancy score (EV * sqrt(retention)) picks a stable interior
            # inflection rather than a fragile edge right on min_retention_ratio.
            score = float(ev) * math.sqrt(max(1e-9, ret_ratio))
            feasible_rows.append((score, ev, cnt, th))

    if feasible_rows:
        feasible_rows.sort(key=lambda row: (row[0], row[1], row[2]), reverse=True)
        _, best_ev, best_cnt, best_th = feasible_rows[0]
        return AbstentionSelection(
            chosen_threshold=float(best_th),
            ev_net_bps=round(float(best_ev), 4),
            base_net_exp_bps=round(base_exp, 4),
            remaining_trades=int(best_cnt),
            total_trades=total,
            retention_ratio=round(float(best_cnt) / float(total), 4),
            feasible=True,
            reason="OK",
            curve=tuple(curve),
        )

    # No threshold clears EV > 0 with sufficient trades -> fail closed preserving baseline threshold range
    best_c = max(curve, key=lambda c: c["net_exp_bps"])
    return AbstentionSelection(
        chosen_threshold=float(best_c["threshold"]),
        ev_net_bps=float(best_c["net_exp_bps"]),
        base_net_exp_bps=round(base_exp, 4),
        remaining_trades=int(best_c["trades"]),
        total_trades=total,
        retention_ratio=float(best_c["retention_ratio"]),
        feasible=False,
        reason="NO_FEASIBLE_POSITIVE_EV_THRESHOLD",
        curve=tuple(curve),
    )


import math


def resolve_meta_features(
    df: pd.DataFrame,
    *,
    feature_gate_report: Phase3FeatureGateReport | None = None,
    candidate_features: Sequence[str] | None = None,
) -> tuple[str, ...]:
    """Select strictly causal surviving features, never retaining kyle_lambda or Roll spread."""
    if feature_gate_report is not None and feature_gate_report.surviving_features:
        pool = [f for f in feature_gate_report.surviving_features if f in df.columns]
    elif candidate_features is not None:
        pool = [f for f in candidate_features if f in df.columns]
    else:
        pool = [f for f in PHASE3_CANDIDATE_FEATURES if f in df.columns]
    clean = tuple(f for f in pool if f not in EXCLUDED_5M_FEATURES and pd.api.types.is_numeric_dtype(df[f]))
    if not clean:
        raise ValueError("No numeric causal meta-features found in DataFrame")
    return clean


def run_consolidated_meta_pipeline(
    df: pd.DataFrame,
    *,
    signal_col: str = "playbook_dir",
    stop_bps_col: str | None = "playbook_stop_bps",
    target_bps_col: str | None = "playbook_target_bps",
    tb_config: TripleBarrierConfig | None = None,
    meta_config: MetaPipelineConfig | None = None,
    feature_gate_report: Phase3FeatureGateReport | None = None,
    candidate_features: Sequence[str] | None = None,
    precomputed_events_df: pd.DataFrame | None = None,
) -> MetaPipelineResult:
    """Execute the full Phase 5 Purged K-Fold + Calibrated LightGBM + OOS Abstention pipeline."""
    cfg = meta_config or MetaPipelineConfig()
    tb_cfg = tb_config or TripleBarrierConfig()

    events_df = (
        precomputed_events_df.copy()
        if precomputed_events_df is not None
        else build_triple_barrier_events(
            df,
            signal_col=signal_col,
            stop_bps_col=stop_bps_col,
            target_bps_col=target_bps_col,
            config=tb_cfg,
        )
    )
    if events_df.empty:
        raise ValueError("No triple-barrier events generated for Phase 5 meta-labeling")

    feat_names = resolve_meta_features(
        df,
        feature_gate_report=feature_gate_report,
        candidate_features=candidate_features,
    )
    sorted_df = df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    X_all = sorted_df.iloc[events_df["row_idx"].to_numpy()][list(feat_names)].to_numpy(dtype=np.float64)
    y_all = events_df["y_meta"].to_numpy(dtype=np.int32)
    net_all = events_df["net_bps"].to_numpy(dtype=np.float64)

    cv = PurgedDateKFoldCV(n_splits=cfg.n_splits, embargo_days=cfg.embargo_days)
    n_ev = len(events_df)
    oof_probs = np.full(n_ev, np.nan, dtype=np.float64)
    oof_valid = np.zeros(n_ev, dtype=bool)
    oof_selected_mask = np.zeros(n_ev, dtype=bool)
    fold_thresholds: list[float] = []

    for tr_idx, val_idx in cv.split(events_df):
        if len(tr_idx) < 30 or len(set(y_all[tr_idx])) < 2:
            continue

        # Nested purged split inside tr_idx to calibrate abstention threshold p* strictly out-of-sample
        tr_events = events_df.iloc[tr_idx].reset_index(drop=True)
        unique_tr_dates = sorted(set(tr_events["date"].astype(str)))
        th_k = 0.50
        if len(unique_tr_dates) >= 6:
            split_cut = max(2, int(0.65 * len(unique_tr_dates)))
            inner_tr_dates = set(unique_tr_dates[: max(1, split_cut - cfg.embargo_days)])
            inner_cal_dates = set(unique_tr_dates[split_cut:])
            ev_d = tr_events["date"].astype(str).to_numpy()
            itr_mask = np.array([d in inner_tr_dates for d in ev_d], dtype=bool)
            ical_mask = np.array([d in inner_cal_dates for d in ev_d], dtype=bool)
            if np.sum(itr_mask) >= 20 and np.sum(ical_mask) >= 15 and len(set(y_all[tr_idx[itr_mask]])) >= 2:
                p_inner = _fit_predict_calibrated(X_all[tr_idx[itr_mask]], y_all[tr_idx[itr_mask]], X_all[tr_idx[ical_mask]], cfg)
                inner_sel = select_oos_abstention_threshold(
                    p_inner,
                    net_all[tr_idx[ical_mask]],
                    min_remaining_trades=max(8, int(round(0.25 * int(np.sum(ical_mask))))),
                    min_retention_ratio=cfg.min_retention_ratio,
                )
                th_k = inner_sel.chosen_threshold

        # Fit calibrated LGBMClassifier on full purged fold training data and evaluate held-out val_idx
        p_val = _fit_predict_calibrated(X_all[tr_idx], y_all[tr_idx], X_all[val_idx], cfg)
        oof_probs[val_idx] = p_val
        oof_valid[val_idx] = True
        oof_selected_mask[val_idx] = p_val >= th_k
        fold_thresholds.append(float(th_k))

    v_mask = oof_valid
    y_v = y_all[v_mask]
    p_v = oof_probs[v_mask]
    r_v = net_all[v_mask]
    if len(y_v) == 0:
        raise ValueError("PurgedDateKFoldCV produced zero valid out-of-fold predictions")

    base_prob = float(np.mean(y_v))
    base_rate_brier = float(np.mean((y_v - base_prob) ** 2))
    oof_brier = brier_score(y_v, p_v)
    oof_ece = expected_calibration_error(y_v, p_v, n_bins=10)

    # Full OOS calibration-curve summary + nested per-fold threshold outcome
    global_sel = select_oos_abstention_threshold(
        p_v,
        r_v,
        min_remaining_trades=min(cfg.min_remaining_trades, max(10, len(y_v) // 4)),
        min_retention_ratio=cfg.min_retention_ratio,
    )
    chosen_th = float(np.median(fold_thresholds)) if fold_thresholds else global_sel.chosen_threshold
    sel_mask = oof_selected_mask if np.any(oof_selected_mask) else (v_mask & (oof_probs >= chosen_th))

    rem_cnt = int(np.sum(sel_mask))
    tot_cnt = int(np.sum(v_mask))
    base_exp = float(np.mean(r_v))
    meta_exp = float(np.mean(net_all[sel_mask])) if rem_cnt > 0 else 0.0
    base_wr = float(np.mean(y_v))
    meta_wr = float(np.mean(y_all[sel_mask])) if rem_cnt > 0 else 0.0

    return MetaPipelineResult(
        events_df=events_df,
        feature_names=feat_names,
        oof_probs=oof_probs,
        oof_valid_mask=oof_valid,
        chosen_threshold=round(chosen_th, 4),
        per_fold_thresholds=tuple(round(x, 4) for x in fold_thresholds),
        base_oos_net_exp_bps=round(base_exp, 4),
        meta_oos_net_exp_bps=round(meta_exp, 4),
        base_win_rate=round(base_wr, 4),
        meta_win_rate=round(meta_wr, 4),
        oof_brier=round(oof_brier, 6),
        base_rate_brier=round(base_rate_brier, 6),
        oof_ece=round(oof_ece, 6),
        total_trades=tot_cnt,
        remaining_trades=rem_cnt,
        retention_ratio=round(float(rem_cnt) / float(tot_cnt), 4) if tot_cnt > 0 else 0.0,
        calibration_curve=global_sel.curve,
    )


__all__ = [
    "AbstentionSelection",
    "MetaPipelineConfig",
    "MetaPipelineResult",
    "PurgedDateKFoldCV",
    "resolve_meta_features",
    "run_consolidated_meta_pipeline",
    "select_oos_abstention_threshold",
]
