"""Phase 3 Secondary Meta-Model M2, FracDiff & Validation-Fold Pareto Calibration."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from typing import Sequence

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import RobustScaler

try:
    from lightgbm import LGBMClassifier
except ImportError:  # pragma: no cover
    LGBMClassifier = None


logger = logging.getLogger(__name__)


def frac_diff_weights(d: float, *, threshold: float = 1e-4, max_len: int = 40) -> np.ndarray:
    """Fixed-Width Window Fractional Differentiation weights (López de Prado Ch. 5)."""
    w = [1.0]
    for k in range(1, max_len):
        w_k = -w[-1] * (d - k + 1.0) / float(k)
        if abs(w_k) < threshold:
            break
        w.append(w_k)
    return np.array(w[::-1], dtype=np.float64)


def apply_frac_diff_causal(series: np.ndarray, d: float, *, threshold: float = 1e-4, max_len: int = 40) -> np.ndarray:
    """Apply strictly causal fixed-width window fractional differentiation."""
    arr = np.asarray(series, dtype=np.float64)
    w = frac_diff_weights(d, threshold=threshold, max_len=max_len)
    width = len(w)
    out = np.full(len(arr), np.nan, dtype=np.float64)
    for i in range(width - 1, len(arr)):
        win = arr[i - width + 1 : i + 1]
        if np.all(np.isfinite(win)):
            out[i] = float(np.dot(w, win))
    return out


def _adf_t_stat(series: np.ndarray) -> float:
    """Simple lag-1 ADF t-statistic for stationarity check (no external statsmodels required)."""
    x = np.asarray(series, dtype=np.float64)
    x = x[np.isfinite(x)]
    if len(x) < 25:
        return 0.0
    dx = np.diff(x)
    lag_x = x[:-1]
    X = np.column_stack([np.ones(len(lag_x)), lag_x])
    beta, *_ = np.linalg.lstsq(X, dx, rcond=None)
    resid = dx - X @ beta
    dof = max(1, len(dx) - 2)
    s2 = float(np.sum(resid ** 2)) / dof
    cov = s2 * np.linalg.pinv(X.T @ X)
    se = math.sqrt(max(1e-12, float(cov[1, 1])))
    return float(beta[1] / se)


def select_min_frac_diff_d(
    train_log_prices: np.ndarray,
    *,
    candidates: Sequence[float] = (0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8),
    adf_critical_t: float = -2.86,
) -> float:
    """Select minimum d in (0, 1) achieving stationarity strictly on training data."""
    for d in candidates:
        fd = apply_frac_diff_causal(train_log_prices, d)
        if _adf_t_stat(fd) <= adf_critical_t:
            return float(d)
    return 0.4


ORTHOGONAL_OHLCV_FEATURES: tuple[str, ...] = (
    "opening_rvol",
    "opening_rvol_rank",
    "bar_vol_z",
    "vwap_atr_z",
    "chop_14",
    "adx_14",
    "india_vix_val",
    "sin_tod",
    "cos_tod",
    "frac_diff_close",
)

OPTIONAL_LOB_FEATURES: tuple[str, ...] = (
    "lob_ofi",
    "vpin_z",
    "kyle_lambda",
    "spread_bps",
)


def build_meta_features(
    df: pd.DataFrame,
    *,
    frac_diff_d: float = 0.4,
    include_lob_if_present: bool = True,
) -> tuple[pd.DataFrame, tuple[str, ...]]:
    """Build strictly causal orthogonal meta-features (with optional L2 LOB hooks)."""
    work = df.sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    ts = pd.to_datetime(work["timestamp"])
    ts_ist = ts.dt.tz_convert("Asia/Kolkata") if ts.dt.tz is not None else ts
    mins_since_open = (ts_ist.dt.hour * 60 + ts_ist.dt.minute) - (9 * 60 + 15)
    frac_day = np.clip(mins_since_open.to_numpy(dtype=np.float64) / 375.0, 0.0, 1.0)

    work["sin_tod"] = np.sin(2.0 * np.pi * frac_day)
    work["cos_tod"] = np.cos(2.0 * np.pi * frac_day)

    # Strictly causal per-symbol bar volume z-score & FracDiff(log(close))
    def _sym_feats(grp: pd.DataFrame) -> pd.DataFrame:
        g = grp.copy()
        v_mean = g["volume"].rolling(20, min_periods=5).mean()
        v_std = g["volume"].rolling(20, min_periods=5).std().replace(0.0, np.nan)
        g["bar_vol_z"] = (g["volume"] - v_mean) / v_std
        log_c = np.log(np.maximum(g["close"].to_numpy(dtype=np.float64), 1e-6))
        g["frac_diff_close"] = apply_frac_diff_causal(log_c, d=frac_diff_d)
        return g

    parts = [_sym_feats(grp) for _, grp in work.groupby("symbol", sort=False)]
    work = pd.concat(parts, ignore_index=True) if parts else work.copy()
    if "india_vix" in work.columns:
        work["india_vix_val"] = pd.to_numeric(work["india_vix"], errors="coerce").fillna(15.0)
    else:
        work["india_vix_val"] = 15.0

    for col in ORTHOGONAL_OHLCV_FEATURES:
        if col not in work.columns:
            work[col] = 0.0

    used_cols = list(ORTHOGONAL_OHLCV_FEATURES)
    if include_lob_if_present:
        for lob_col in OPTIONAL_LOB_FEATURES:
            if lob_col in work.columns:
                used_cols.append(lob_col)

    return work, tuple(used_cols)


@dataclass(frozen=True, slots=True)
class MetaModelConfig:
    model_type: str = "lgbm"          # "rf" | "lgbm"
    n_oof_folds: int = 4
    purge_minutes: int = 60
    random_state: int = 42


class MetaModelM2:
    """Shallow, heavily regularized secondary meta-classifier."""

    def __init__(self, config: MetaModelConfig | None = None) -> None:
        self.config = config or MetaModelConfig()
        self.scaler = RobustScaler()
        if self.config.model_type == "rf" or LGBMClassifier is None:
            self.clf = RandomForestClassifier(
                n_estimators=120,
                max_depth=4,
                min_samples_leaf=20,
                max_features="sqrt",
                random_state=self.config.random_state,
            )
        else:
            self.clf = LGBMClassifier(
                n_estimators=120,
                learning_rate=0.04,
                max_depth=4,
                num_leaves=15,
                min_child_samples=30,
                colsample_bytree=0.7,
                reg_lambda=5.0,
                subsample=0.8,
                subsample_freq=1,
                random_state=self.config.random_state,
                verbose=-1,
            )

    def fit(self, X: np.ndarray, y: np.ndarray) -> "MetaModelM2":
        X_clean = np.nan_to_num(np.asarray(X, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        X_scaled = self.scaler.fit_transform(X_clean)
        self.clf.fit(X_scaled, np.asarray(y, dtype=np.int32))
        return self

    def predict_proba(self, X: np.ndarray) -> np.ndarray:
        X_clean = np.nan_to_num(np.asarray(X, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
        X_scaled = self.scaler.transform(X_clean)
        probs = self.clf.predict_proba(X_scaled)
        classes = list(self.clf.classes_)
        if 1 in classes:
            return probs[:, classes.index(1)]
        return np.zeros(len(X_scaled), dtype=np.float64)


@dataclass(frozen=True, slots=True)
class OofMetaResult:
    oof_probs: np.ndarray
    oof_valid_mask: np.ndarray
    oof_auc: float
    leakage_suspected: bool
    pareto_table: tuple[dict[str, float], ...]


def run_purged_oof_meta_model(
    events_df: pd.DataFrame,
    X: np.ndarray,
    *,
    config: MetaModelConfig | None = None,
    thresholds: Sequence[float] = (0.45, 0.50, 0.55, 0.60, 0.65),
) -> OofMetaResult:
    """Train & predict M2 strictly via date-grouped purged walk-forward OOF folds."""
    cfg = config or MetaModelConfig()
    n = len(events_df)
    oof_probs = np.full(n, np.nan, dtype=np.float64)
    oof_mask = np.zeros(n, dtype=bool)

    dates = events_df["date"].to_numpy()
    entry_ts = pd.to_datetime(events_df["entry_ts"]).astype("int64").to_numpy()
    exit_ts = pd.to_datetime(events_df["exit_ts"]).astype("int64").to_numpy()
    y = events_df["y_meta"].to_numpy(dtype=np.int32)
    net_bps = events_df["net_bps"].to_numpy(dtype=np.float64)

    unique_dates = sorted(set(dates))
    folds = np.array_split(np.array(unique_dates), max(2, cfg.n_oof_folds))

    for f_idx in range(1, len(folds)):
        val_dates = set(folds[f_idx])
        val_mask = np.array([d in val_dates for d in dates], dtype=bool)
        if not np.any(val_mask):
            continue
        val_start_ns = int(np.min(entry_ts[val_mask]))
        purge_ns = cfg.purge_minutes * 60 * 1_000_000_000
        tr_mask = (entry_ts < val_start_ns - purge_ns) & (exit_ts < val_start_ns)
        if np.sum(tr_mask) < 30 or len(set(y[tr_mask])) < 2:
            continue

        model = MetaModelM2(cfg).fit(X[tr_mask], y[tr_mask])
        oof_probs[val_mask] = model.predict_proba(X[val_mask])
        oof_mask[val_mask] = True

    auc = 0.5
    if np.sum(oof_mask) >= 10 and len(set(y[oof_mask])) >= 2:
        auc = float(roc_auc_score(y[oof_mask], oof_probs[oof_mask]))
    leakage_flag = auc > 0.80
    if leakage_flag:
        logger.warning("LEAKAGE_SUSPECTED: OOS ROC-AUC %.4f exceeds 0.80 ceiling", auc)

    pareto: list[dict[str, float]] = []
    for th in thresholds:
        sel = oof_mask & (oof_probs >= th)
        cnt = int(np.sum(sel))
        if cnt == 0:
            pareto.append({"threshold": float(th), "trades": 0.0, "precision": 0.0, "net_exp_bps": 0.0, "profit_factor": 0.0})
            continue
        r = net_bps[sel]
        pos = float(np.sum(r[r > 0]))
        neg = float(-np.sum(r[r < 0]))
        pf = (pos / neg) if neg > 0 else 0.0
        pareto.append(
            {
                "threshold": float(th),
                "trades": float(cnt),
                "precision": float(np.mean(y[sel])),
                "net_exp_bps": float(np.mean(r)),
                "profit_factor": float(pf),
            }
        )

    return OofMetaResult(
        oof_probs=oof_probs,
        oof_valid_mask=oof_mask,
        oof_auc=auc,
        leakage_suspected=leakage_flag,
        pareto_table=tuple(pareto),
    )
