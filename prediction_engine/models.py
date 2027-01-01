"""2-Stage Hybrid Prediction Engine: Stage 1 Alpha (LightGBM/CatBoost) + Stage 2 Calibrated Meta-Labeler."""

from __future__ import annotations

from dataclasses import dataclass
import pickle
from pathlib import Path
import time
from typing import Any, Mapping

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

from prediction_engine.config import ScalpingConfig
from prediction_engine.features import (
    FEATURE_NAMES,
    MicrostructureFeatureExtractor,
    RobustZScoreNorm,
    explain_top_reasons,
)
from trading.market_structure.microstructure_engine import NormalizedTick


def _build_stage1_estimator(kind: str = "lightgbm", random_state: int = 42) -> tuple[BaseEstimator, str]:
    """Return (estimator, resolved_backend_name) for Stage 1 Alpha."""
    if kind == "lightgbm":
        try:
            from lightgbm import LGBMClassifier

            return (
                LGBMClassifier(
                    n_estimators=160,
                    learning_rate=0.05,
                    num_leaves=31,
                    subsample_for_bin=50000,
                    class_weight="balanced",
                    random_state=random_state,
                    verbose=-1,
                ),
                "lightgbm",
            )
        except ImportError:
            return (
                HistGradientBoostingClassifier(
                    max_iter=160,
                    learning_rate=0.05,
                    max_leaf_nodes=31,
                    class_weight="balanced",
                    random_state=random_state,
                ),
                "hist_gradient_boosting_lgbm_compat",
            )
    if kind == "catboost":
        try:
            from catboost import CatBoostClassifier

            return (
                CatBoostClassifier(
                    iterations=160,
                    learning_rate=0.05,
                    depth=6,
                    auto_class_weights="Balanced",
                    random_seed=random_state,
                    verbose=0,
                ),
                "catboost",
            )
        except ImportError:
            return (
                HistGradientBoostingClassifier(
                    max_iter=160,
                    learning_rate=0.06,
                    max_depth=6,
                    l2_regularization=1.0,
                    class_weight="balanced",
                    random_state=random_state,
                ),
                "hist_gradient_boosting_catboost_compat",
            )
    raise ValueError(f"Unsupported Stage 1 backend: {kind}")


class Stage1AlphaModel:
    """Stage 1 directional classifier predicting {-1: SHORT, 0: NO_TRADE, 1: BUY}."""

    CLASSES = (-1, 0, 1)

    def __init__(self, backend: str = "lightgbm", random_state: int = 42) -> None:
        self.requested_backend = backend
        self.estimator, self.resolved_backend = _build_stage1_estimator(backend, random_state)
        self.classes_: np.ndarray = np.array(self.CLASSES, dtype=np.int32)

    def fit(self, X: np.ndarray, y: np.ndarray) -> "Stage1AlphaModel":
        self.estimator.fit(X, y)
        self.classes_ = np.asarray(self.estimator.classes_, dtype=np.int32)
        return self

    def predict_proba_aligned(self, X: np.ndarray) -> np.ndarray:
        """Return probabilities aligned to columns [-1 (SHORT), 0 (NO_TRADE), 1 (BUY)]."""
        raw = self.estimator.predict_proba(X)
        out = np.zeros((len(X), 3), dtype=np.float64)
        class_to_idx = {int(c): i for i, c in enumerate(self.classes_)}
        for col_idx, cls_val in enumerate(self.CLASSES):
            if cls_val in class_to_idx:
                out[:, col_idx] = raw[:, class_to_idx[cls_val]]
        row_sum = out.sum(axis=1, keepdims=True)
        row_sum = np.where(row_sum > 0, row_sum, 1.0)
        return out / row_sum


def select_pruned_features(
    X_norm: np.ndarray,
    y: np.ndarray,
    *,
    feature_names: tuple[str, ...] = FEATURE_NAMES,
    min_gain_ratio: float = 0.01,
) -> tuple[tuple[str, ...], tuple[str, ...], dict[str, float]]:
    """Run a fast initial LightGBM fit and prune features with gain <= 1% of mean gain."""
    probe = Stage1AlphaModel(backend="lightgbm").fit(X_norm, y)
    importances = getattr(probe.estimator, "feature_importances_", None)
    if importances is None or len(importances) != len(feature_names):
        return feature_names, (), {name: 1.0 for name in feature_names}

    gains = np.asarray(importances, dtype=np.float64)
    mean_gain = float(np.mean(gains)) if len(gains) > 0 else 0.0
    threshold = max(0.0, float(min_gain_ratio) * mean_gain)

    selected: list[str] = []
    pruned: list[str] = []
    gain_map: dict[str, float] = {}
    for name, g in zip(feature_names, gains):
        gf = float(g)
        gain_map[name] = gf
        if gf > threshold:
            selected.append(name)
        else:
            pruned.append(name)

    if not selected:
        return feature_names, (), gain_map
    return tuple(selected), tuple(pruned), gain_map


class Stage2MetaLabeler:
    """Stage 2 calibrated binary classifier predicting P(Target hit before SL after costs)."""

    def __init__(self, method: str = "isotonic", random_state: int = 42) -> None:
        self.method = method if method in {"isotonic", "sigmoid"} else "sigmoid"
        self.random_state = random_state
        base = HistGradientBoostingClassifier(
            max_iter=80,
            learning_rate=0.04,
            max_depth=3,
            min_samples_leaf=30,
            l2_regularization=5.0,
            random_state=random_state,
        )
        self._model: Any = None
        self._base = base
        self._constant_prob: float | None = None
        self.resolved_calibration_method: str = self.method
        self.calibration_brier_before: float | None = None
        self.calibration_brier_after: float | None = None
        self.calibration_ece_before: float | None = None
        self.calibration_ece_after: float | None = None

    @staticmethod
    def _compute_brier_and_ece(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 10) -> tuple[float, float]:
        brier = float(np.mean((probs - y_true) ** 2)) if len(y_true) > 0 else 0.0
        ece = 0.0
        if len(y_true) > 0:
            edges = np.linspace(0.0, 1.0, n_bins + 1)
            for i in range(n_bins):
                lo, hi = edges[i], edges[i + 1]
                mask = (probs >= lo) & (probs <= hi if i == n_bins - 1 else probs < hi)
                if np.any(mask):
                    ece += (float(np.sum(mask)) / len(y_true)) * abs(float(np.mean(y_true[mask])) - float(np.mean(probs[mask])))
        return round(brier, 6), round(float(ece), 6)

    def fit(self, X_meta: np.ndarray, y_win: np.ndarray) -> "Stage2MetaLabeler":
        y_bin = np.asarray(y_win, dtype=np.int32)
        unique_classes = np.unique(y_bin)
        if len(unique_classes) < 2:
            self._constant_prob = float(unique_classes[0]) if len(unique_classes) == 1 else 0.0
            self._model = None
            return self

        pos_count = int(np.sum(y_bin == 1))
        neg_count = int(np.sum(y_bin == 0))
        min_count = min(pos_count, neg_count)
        # Use Isotonic for >= 500 samples, Platt/Sigmoid fallback for < 500 samples
        cal_method = "isotonic" if (self.method == "isotonic" and len(y_bin) >= 500) else "sigmoid"
        self.resolved_calibration_method = cal_method

        # Uncalibrated baseline on OOF / base model
        if min_count >= 5:
            from sklearn.model_selection import StratifiedKFold, cross_val_predict

            cv = min(3, min_count)
            skf = StratifiedKFold(n_splits=cv, shuffle=False)
            try:
                uncal = HistGradientBoostingClassifier(
                    max_iter=80,
                    learning_rate=0.04,
                    max_depth=3,
                    min_samples_leaf=30,
                    l2_regularization=5.0,
                    random_state=self.random_state,
                )
                raw_oof = cross_val_predict(uncal, X_meta, y_bin, cv=skf, method="predict_proba")[:, 1]
                self.calibration_brier_before, self.calibration_ece_before = self._compute_brier_and_ece(y_bin, raw_oof)
            except Exception:
                pass

            self._model = CalibratedClassifierCV(
                estimator=self._base,
                method=cal_method,
                cv=skf,
            )
            self._model.fit(X_meta, y_bin)
            try:
                cal_oof = cross_val_predict(
                    CalibratedClassifierCV(estimator=self._base, method=cal_method, cv=2),
                    X_meta,
                    y_bin,
                    cv=skf,
                    method="predict_proba",
                )[:, 1]
                self.calibration_brier_after, self.calibration_ece_after = self._compute_brier_and_ece(y_bin, cal_oof)
            except Exception:
                cal_probs = self.predict_proba(X_meta)
                self.calibration_brier_after, self.calibration_ece_after = self._compute_brier_and_ece(y_bin, cal_probs)
        else:
            # Small-sample fallback: logistic Platt scaling
            self.resolved_calibration_method = "sigmoid_small_sample"
            self._model = LogisticRegression(max_iter=500, random_state=self.random_state)
            self._model.fit(X_meta, y_bin)
            cal_probs = self.predict_proba(X_meta)
            self.calibration_brier_after, self.calibration_ece_after = self._compute_brier_and_ece(y_bin, cal_probs)
        self._constant_prob = None
        return self

    def predict_proba(self, X_meta: np.ndarray) -> np.ndarray:
        if self._constant_prob is not None or self._model is None:
            p = self._constant_prob if self._constant_prob is not None else 0.0
            return np.full(len(X_meta), p, dtype=np.float64)
        probs = self._model.predict_proba(X_meta)
        classes = list(self._model.classes_)
        if 1 in classes:
            return probs[:, classes.index(1)].astype(np.float64)
        return np.zeros(len(X_meta), dtype=np.float64)


@dataclass(frozen=True, slots=True)
class ScalpingSignal:
    """Real-time prediction output for a single tick."""

    symbol: str
    timestamp_ms: int
    side: str                  # "BUY", "SHORT", or "NO_TRADE"
    meta_prob: float           # Calibrated P(Target before SL after costs)
    stage1_conf: float         # Stage 1 directional probability
    ltp: float
    bid1: float
    ask1: float
    atr_pct: float
    regime_blocked: bool
    block_reason: str | None
    reasons: tuple[str, ...]
    latency_ms: float
    vwap: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize authoritative tick/LOB contract for desktop/dashboard/Telegram."""
        return {
            "contract": "ScalpingSignal",
            "symbol": self.symbol,
            "timestamp_ms": self.timestamp_ms,
            "side": self.side,
            "meta_prob": round(float(self.meta_prob), 6),
            "stage1_conf": round(float(self.stage1_conf), 6),
            "ltp": float(self.ltp),
            "bid1": float(self.bid1),
            "ask1": float(self.ask1),
            "atr_pct": float(self.atr_pct),
            "regime_blocked": bool(self.regime_blocked),
            "block_reason": self.block_reason,
            "reasons": list(self.reasons),
            "latency_ms": round(float(self.latency_ms), 3),
            "vwap": float(self.vwap),
        }


class ScalpingPredictor:
    """Fast (<50ms) 2-stage inference engine with zero-leakage normalization."""

    def __init__(
        self,
        normalizer: RobustZScoreNorm,
        stage1: Stage1AlphaModel,
        stage2: Stage2MetaLabeler,
        config: ScalpingConfig | None = None,
        selected_features: tuple[str, ...] | list[str] | None = None,
        pruned_features: tuple[str, ...] | list[str] | None = None,
    ) -> None:
        self.normalizer = normalizer
        self.stage1 = stage1
        self.stage2 = stage2
        self.config = config or ScalpingConfig()
        self.selected_features: tuple[str, ...] = (
            tuple(selected_features) if selected_features else FEATURE_NAMES
        )
        self.pruned_features: tuple[str, ...] = (
            tuple(pruned_features) if pruned_features else ()
        )
        self.extractor = MicrostructureFeatureExtractor()

    @staticmethod
    def build_meta_features(X_norm: np.ndarray, s1_probs: np.ndarray) -> np.ndarray:
        """Combine normalized microstructure features with Stage 1 probabilities."""
        p_short = s1_probs[:, 0:1]
        p_nt = s1_probs[:, 1:2]
        p_buy = s1_probs[:, 2:3]
        dir_edge = np.abs(p_buy - p_short)
        return np.hstack([X_norm, p_short, p_nt, p_buy, dir_edge])

    def predict_from_features(
        self,
        *,
        symbol: str,
        timestamp_ms: int,
        ltp: float,
        bid1: float,
        ask1: float,
        atr_pct: float,
        regime_blocked: bool,
        block_reason: str | None,
        features: Mapping[str, float],
        vwap: float = 0.0,
        t_start_ns: int | None = None,
    ) -> ScalpingSignal:
        t0 = t_start_ns if t_start_ns is not None else time.perf_counter_ns()
        try:
            from prediction_engine.lob_logger import get_global_lob_health_monitor

            depth_blocked, depth_reason = get_global_lob_health_monitor().is_blocked(symbol)
            if depth_blocked:
                regime_blocked = True
                block_reason = depth_reason
        except Exception:
            pass

        if regime_blocked:
            elapsed_ms = (time.perf_counter_ns() - t0) / 1e6
            return ScalpingSignal(
                symbol=symbol,
                timestamp_ms=timestamp_ms,
                side="NO_TRADE",
                meta_prob=0.0,
                stage1_conf=0.0,
                ltp=ltp,
                bid1=bid1,
                ask1=ask1,
                atr_pct=atr_pct,
                regime_blocked=True,
                block_reason=block_reason,
                reasons=(f"Blocked by regime filter: {block_reason}",),
                latency_ms=elapsed_ms,
                vwap=vwap,
            )

        vec = np.array([[float(features.get(name, 0.0)) for name in self.selected_features]], dtype=np.float64)
        X_norm = self.normalizer.transform(vec)
        s1_probs = self.stage1.predict_proba_aligned(X_norm)
        p_short, _, p_buy = float(s1_probs[0, 0]), float(s1_probs[0, 1]), float(s1_probs[0, 2])

        if p_buy >= p_short and p_buy > 0.35:
            cand_side = "BUY"
            s1_conf = p_buy
        elif p_short > p_buy and p_short > 0.35:
            cand_side = "SHORT"
            s1_conf = p_short
        else:
            cand_side = "NO_TRADE"
            s1_conf = max(p_buy, p_short)

        X_meta = self.build_meta_features(X_norm, s1_probs)
        meta_prob = float(self.stage2.predict_proba(X_meta)[0])

        final_side = cand_side if (cand_side != "NO_TRADE" and meta_prob >= self.config.meta_prob_threshold) else "NO_TRADE"
        out_block_reason: str | None = None
        if final_side in ("BUY", "SHORT"):
            sl_pct, tp_pct = self.config.compute_atr_barriers(atr_pct)
            expected_sl_bps = sl_pct * 10000.0
            expected_target_bps = tp_pct * 10000.0
            spread_pct = float(features.get("spread_pct", 0.0))
            round_trip_cost_bps = self.config.estimate_round_trip_cost_bps(spread_pct)
            if expected_target_bps < self.config.net_edge_cost_mult * round_trip_cost_bps:
                final_side = "NO_TRADE"
                out_block_reason = "INSUFFICIENT_NET_EDGE"
            else:
                ev_net_bps = self.config.compute_net_ev_bps(
                    meta_prob, expected_sl_bps, expected_target_bps, round_trip_cost_bps
                )
                if ev_net_bps < self.config.min_ev_bps:
                    final_side = "NO_TRADE"
                    out_block_reason = "NEGATIVE_OR_LOW_NET_EV"

        reasons = tuple(explain_top_reasons(features, cand_side if cand_side != "NO_TRADE" else "BUY", top_k=3))
        if out_block_reason:
            reasons = (f"Blocked by net-edge gate: {out_block_reason}",) + reasons
        elapsed_ms = (time.perf_counter_ns() - t0) / 1e6

        return ScalpingSignal(
            symbol=symbol,
            timestamp_ms=timestamp_ms,
            side=final_side,
            meta_prob=meta_prob,
            stage1_conf=s1_conf,
            ltp=ltp,
            bid1=bid1,
            ask1=ask1,
            atr_pct=atr_pct,
            regime_blocked=False,
            block_reason=out_block_reason,
            reasons=reasons,
            latency_ms=elapsed_ms,
            vwap=vwap,
        )

    def predict_tick(self, tick: NormalizedTick) -> ScalpingSignal:
        t0 = time.perf_counter_ns()
        extracted = self.extractor.process_tick(tick)
        return self.predict_from_features(
            symbol=extracted["symbol"],
            timestamp_ms=extracted["timestamp_ms"],
            ltp=extracted["ltp"],
            bid1=extracted["bid1"],
            ask1=extracted["ask1"],
            atr_pct=extracted["atr_pct"],
            regime_blocked=extracted["regime_blocked"],
            block_reason=extracted["block_reason"],
            features=extracted["features"],
            vwap=float(extracted.get("vwap") or 0.0),
            t_start_ns=t0,
        )

    def save(self, path: Path | str) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("wb") as fh:
            pickle.dump(
                {
                    "normalizer": self.normalizer,
                    "stage1": self.stage1,
                    "stage2": self.stage2,
                    "config": self.config,
                    "selected_features": self.selected_features,
                    "pruned_features": self.pruned_features,
                },
                fh,
            )
        return target

    @classmethod
    def load(cls, path: Path | str) -> "ScalpingPredictor":
        with Path(path).open("rb") as fh:
            payload = pickle.load(fh)
        return cls(
            normalizer=payload["normalizer"],
            stage1=payload["stage1"],
            stage2=payload["stage2"],
            config=payload.get("config"),
            selected_features=payload.get("selected_features"),
            pruned_features=payload.get("pruned_features"),
        )

    @classmethod
    def load_default(cls, config: ScalpingConfig | None = None) -> "ScalpingPredictor | None":
        """Auto-load saved Stage 1 + Stage 2 model artifact from data/models/scalping/ if present."""
        cfg = config or ScalpingConfig()
        artifact = Path(cfg.model_dir) / "scalping_predictor.pkl"
        if artifact.is_file():
            return cls.load(artifact)
        return None
