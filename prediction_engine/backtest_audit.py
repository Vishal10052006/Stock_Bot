"""Zero-Leakage Purged Walk-Forward Backtest Audit, Feature Pruning & Threshold Sweep."""

from __future__ import annotations

import argparse
from dataclasses import dataclass, replace
from datetime import datetime
import json
import logging
from pathlib import Path
from typing import Sequence
import warnings
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from sklearn.metrics import f1_score

from prediction_engine.config import TRAINING_UNIVERSE_25, ScalpingConfig, get_scalping_config
from prediction_engine.features import (
    FEATURE_NAMES,
    RobustZScoreNorm,
    build_feature_dataframe,
)
from prediction_engine.labeling import (
    PurgedWalkForwardCV,
    TripleBarrierResult,
    compute_triple_barrier_labels,
)
from prediction_engine.models import (
    ScalpingPredictor,
    Stage1AlphaModel,
    Stage2MetaLabeler,
    select_pruned_features,
)
from prediction_engine.universe import intersect_training_universe
from trading.market_structure.microstructure_engine import DepthLevel, NormalizedTick

IST = ZoneInfo("Asia/Kolkata")
DEFAULT_INTRADAY_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
DEFAULT_THRESHOLDS: tuple[float, ...] = (0.62, 0.65, 0.68, 0.70, 0.72)


@dataclass(frozen=True, slots=True)
class ThresholdSweepRow:
    threshold: float
    total_signals: int
    wins: int
    win_rate: float
    net_expectancy_pct: float
    profit_factor: float
    max_drawdown_pct: float
    avg_trades_per_day: float


@dataclass(frozen=True, slots=True)
class BacktestAuditReport:
    total_folds: int
    total_signals: int
    wins: int
    losses: int
    win_rate: float
    macro_f1: float
    net_expectancy_pct: float
    profit_factor: float
    max_drawdown_pct: float
    avg_trades_per_day: float
    total_net_return_pct: float
    stage1_lgbm_acc: float
    stage1_catboost_acc: float
    stage1_backend_lgbm: str
    stage1_backend_catboost: str
    threshold_sweep: tuple[ThresholdSweepRow, ...] = ()
    best_threshold: float = 0.62
    pruned_features: tuple[str, ...] = ()
    selected_features: tuple[str, ...] = FEATURE_NAMES


def _compute_triple_barrier_by_symbol(
    df: pd.DataFrame,
    config: ScalpingConfig,
) -> TripleBarrierResult:
    """Compute Triple-Barrier labels per symbol so price series never mix across symbols."""
    if "symbol" not in df.columns or df["symbol"].nunique() <= 1:
        return compute_triple_barrier_labels(df, config=config)

    n = len(df)
    labels = np.zeros(n, dtype=np.int32)
    exit_ts = df["timestamp_ms"].to_numpy(dtype=np.int64).copy()
    net_ret_buy = np.zeros(n, dtype=np.float64)
    net_ret_short = np.zeros(n, dtype=np.float64)
    buy_win = np.zeros(n, dtype=np.int32)
    short_win = np.zeros(n, dtype=np.int32)

    for _, group in df.groupby("symbol", sort=False):
        idx = group.index.to_numpy()
        tb = compute_triple_barrier_labels(group.reset_index(drop=True), config=config)
        labels[idx] = tb.labels
        exit_ts[idx] = tb.exit_ts_ms
        net_ret_buy[idx] = tb.net_ret_buy
        net_ret_short[idx] = tb.net_ret_short
        buy_win[idx] = tb.buy_win
        short_win[idx] = tb.short_win

    return TripleBarrierResult(
        labels=labels,
        exit_ts_ms=exit_ts,
        net_ret_buy=net_ret_buy,
        net_ret_short=net_ret_short,
        buy_win=buy_win,
        short_win=short_win,
    )


def _compute_meta_targets(
    s1_probs: np.ndarray,
    buy_win: np.ndarray,
    short_win: np.ndarray,
    net_ret_buy: np.ndarray,
    net_ret_short: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return (y_win, net_ret, cand_active, is_buy) for the higher-probability directional side."""
    p_short = s1_probs[:, 0]
    p_buy = s1_probs[:, 2]
    choose_buy = p_buy >= p_short
    y_win = np.where(choose_buy, buy_win, short_win)
    net_ret = np.where(choose_buy, net_ret_buy, net_ret_short)
    cand_active = np.maximum(p_buy, p_short) > 0.35
    return y_win, net_ret, cand_active, choose_buy


def _compute_max_drawdown_pct(returns: list[float]) -> float:
    if not returns:
        return 0.0
    equity = np.cumprod(1.0 + np.asarray(returns, dtype=np.float64))
    peak = np.maximum.accumulate(equity)
    dd = (peak - equity) / np.where(peak > 0, peak, 1.0)
    return float(np.max(dd) * 100.0)


def _evaluate_threshold(
    candidates: list[tuple[int, str, str, float, float]],
    threshold: float,
    max_trades_per_day: int,
    cooldown_minutes: int,
    n_days: int,
) -> ThresholdSweepRow:
    """Evaluate (t_ms, day_str, sym, meta_prob, net_ret) at a given meta threshold."""
    daily: dict[str, list[tuple[float, int, str, float]]] = {}
    for t_ms, day_str, sym_str, prob, ret in candidates:
        if prob >= threshold:
            daily.setdefault(day_str, []).append((prob, t_ms, sym_str, ret))

    cooldown_ms = cooldown_minutes * 60_000
    selected_returns: list[float] = []
    for day_str in sorted(daily.keys()):
        cands = sorted(daily[day_str], key=lambda x: x[0], reverse=True)
        chosen: list[tuple[int, float]] = []
        sym_times: dict[str, list[int]] = {}
        for _, t_ms, sym_str, ret in cands:
            if len(chosen) >= max_trades_per_day:
                break
            prev = sym_times.get(sym_str, [])
            if any(abs(t_ms - pt) < cooldown_ms for pt in prev):
                continue
            sym_times.setdefault(sym_str, []).append(t_ms)
            chosen.append((t_ms, ret))
        chosen.sort(key=lambda x: x[0])
        selected_returns.extend(r for _, r in chosen)

    total = len(selected_returns)
    wins = sum(1 for r in selected_returns if r > 0)
    win_rate = (wins / total) if total > 0 else 0.0
    net_exp = float(np.mean(selected_returns) * 100.0) if total > 0 else 0.0
    max_dd = _compute_max_drawdown_pct(selected_returns)
    gross_profit = sum(r for r in selected_returns if r > 0)
    gross_loss = abs(sum(r for r in selected_returns if r < 0))
    pf = (gross_profit / gross_loss) if gross_loss > 0 else (99.9 if gross_profit > 0 else 0.0)

    return ThresholdSweepRow(
        threshold=threshold,
        total_signals=total,
        wins=wins,
        win_rate=win_rate,
        net_expectancy_pct=net_exp,
        profit_factor=pf,
        max_drawdown_pct=max_dd,
        avg_trades_per_day=total / max(1, n_days),
    )


def _date_grouped_oof_stage1(
    X_tr: np.ndarray,
    y_tr: np.ndarray,
    ts_tr: np.ndarray,
    *,
    n_splits: int = 3,
) -> np.ndarray:
    """Compute strictly out-of-fold Stage 1 probabilities grouped by IST trading date."""
    days_tr = np.array(
        [datetime.fromtimestamp(int(t) / 1000.0, tz=IST).strftime("%Y-%m-%d") for t in ts_tr]
    )
    unique_days = np.array(sorted(set(days_tr)))
    oof = np.zeros((len(X_tr), 3), dtype=np.float64)
    if len(unique_days) >= n_splits:
        groups = [set(g) for g in np.array_split(unique_days, n_splits)]
        masks = [np.array([d in g for d in days_tr], dtype=bool) for g in groups]
    else:
        idx_splits = np.array_split(np.arange(len(X_tr)), n_splits)
        masks = []
        for s in idx_splits:
            m = np.zeros(len(X_tr), dtype=bool)
            m[s] = True
            masks.append(m)

    for va_mask in masks:
        tr_mask = ~va_mask
        if np.sum(tr_mask) < 20 or np.sum(va_mask) == 0 or len(set(y_tr[tr_mask])) < 2:
            oof[va_mask] = np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0])
            continue
        m = Stage1AlphaModel(backend="lightgbm").fit(X_tr[tr_mask], y_tr[tr_mask])
        oof[va_mask] = m.predict_proba_aligned(X_tr[va_mask])
    return oof


def run_purged_walk_forward_audit(
    df: pd.DataFrame,
    *,
    config: ScalpingConfig | None = None,
    n_splits: int = 4,
    min_train_size: int = 120,
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
) -> BacktestAuditReport:
    """Deprecated legacy 2-stage audit wrapper; prefer ``ml.meta_pipeline.run_consolidated_meta_pipeline``."""
    warnings.warn(
        "prediction_engine.backtest_audit.run_purged_walk_forward_audit is deprecated for Phase 5 research; "
        "use ml.meta_pipeline.run_consolidated_meta_pipeline instead.",
        DeprecationWarning,
        stacklevel=2,
    )
    """Run zero-leakage Purged Walk-Forward CV with automated feature pruning & threshold sweep."""
    cfg = config or ScalpingConfig()
    df = df.sort_values("timestamp_ms").reset_index(drop=True)
    tb = _compute_triple_barrier_by_symbol(df, config=cfg)
    cv = PurgedWalkForwardCV(
        n_splits=n_splits,
        embargo_bars=cfg.embargo_bars,
        min_train_size=min_train_size,
    )

    ts = df["timestamp_ms"].to_numpy(dtype=np.int64)
    X_raw = df[list(FEATURE_NAMES)].to_numpy(dtype=np.float64)
    regime_blocked = (
        df["regime_blocked"].to_numpy(dtype=bool)
        if "regime_blocked" in df.columns
        else np.zeros(len(df), dtype=bool)
    )
    vwap_dist = df["vwap_dist_pct"].to_numpy(dtype=np.float64) if "vwap_dist_pct" in df.columns else np.zeros(len(df))
    nifty_trend = df["nifty_trend"].to_numpy(dtype=np.int32) if "nifty_trend" in df.columns else np.zeros(len(df), dtype=np.int32)
    symbols_arr = (
        df["symbol"].astype(str).to_numpy()
        if "symbol" in df.columns
        else np.full(len(df), "SYMBOL", dtype=object)
    )

    oos_candidates: list[tuple[int, str, str, float, float]] = []
    test_days: set[str] = set()
    lgbm_accs: list[float] = []
    cat_accs: list[float] = []
    macro_f1s: list[float] = []
    backend_lgbm = "lightgbm"
    backend_cat = "catboost"
    last_selected: tuple[str, ...] = FEATURE_NAMES
    last_pruned: tuple[str, ...] = ()
    folds_run = 0

    for train_idx, test_idx in cv.split(ts, tb.exit_ts_ms):
        folds_run += 1
        y_tr = tb.labels[train_idx]
        y_te = tb.labels[test_idx]

        # 1. Fit initial normalizer strictly on train fold & prune low/zero-gain features
        probe_norm = RobustZScoreNorm(clip=cfg.zscore_clip).fit(X_raw[train_idx])
        X_tr_probe = probe_norm.transform(X_raw[train_idx])
        selected_feats, pruned_feats, _ = select_pruned_features(X_tr_probe, y_tr, feature_names=FEATURE_NAMES)
        last_selected = selected_feats
        last_pruned = pruned_feats
        sel_idx = [FEATURE_NAMES.index(f) for f in selected_feats]

        # 2. Re-fit normalizer, Stage 1 (LightGBM + CatBoost), and Stage 2 strictly on pruned features
        norm = RobustZScoreNorm(clip=cfg.zscore_clip).fit(X_raw[train_idx][:, sel_idx])
        X_tr = norm.transform(X_raw[train_idx][:, sel_idx])
        X_te = norm.transform(X_raw[test_idx][:, sel_idx])

        s1_lgbm = Stage1AlphaModel(backend="lightgbm").fit(X_tr, y_tr)
        s1_cat = Stage1AlphaModel(backend="catboost").fit(X_tr, y_tr)
        backend_lgbm = s1_lgbm.resolved_backend
        backend_cat = s1_cat.resolved_backend

        # Strictly out-of-fold Stage 1 probabilities for Stage 2 meta-labeler training
        p_tr_lgbm = _date_grouped_oof_stage1(X_tr, y_tr, ts[train_idx], n_splits=3)
        p_te_lgbm = s1_lgbm.predict_proba_aligned(X_te)
        p_te_cat = s1_cat.predict_proba_aligned(X_te)

        lgbm_pred_cls = np.array([-1, 0, 1])[np.argmax(p_te_lgbm, axis=1)]
        cat_pred_cls = np.array([-1, 0, 1])[np.argmax(p_te_cat, axis=1)]
        lgbm_accs.append(float(np.mean(lgbm_pred_cls == y_te)))
        cat_accs.append(float(np.mean(cat_pred_cls == y_te)))
        macro_f1s.append(float(f1_score(y_te, lgbm_pred_cls, average="macro", zero_division=0)))

        y_win_tr, _, _, _ = _compute_meta_targets(
            p_tr_lgbm,
            tb.buy_win[train_idx],
            tb.short_win[train_idx],
            tb.net_ret_buy[train_idx],
            tb.net_ret_short[train_idx],
        )
        X_meta_tr = ScalpingPredictor.build_meta_features(X_tr, p_tr_lgbm)
        s2 = Stage2MetaLabeler(method="isotonic").fit(X_meta_tr, y_win_tr)

        X_meta_te = ScalpingPredictor.build_meta_features(X_te, p_te_lgbm)
        meta_probs = s2.predict_proba(X_meta_te)
        _, net_ret_te, cand_active, is_buy_te = _compute_meta_targets(
            p_te_lgbm,
            tb.buy_win[test_idx],
            tb.short_win[test_idx],
            tb.net_ret_buy[test_idx],
            tb.net_ret_short[test_idx],
        )

        for idx_local in range(len(test_idx)):
            g_idx = int(test_idx[idx_local])
            t_ms = int(ts[g_idx])
            day_str = datetime.fromtimestamp(t_ms / 1000.0, tz=IST).strftime("%Y-%m-%d")
            test_days.add(day_str)

            if regime_blocked[g_idx] or not cand_active[idx_local]:
                continue

            buy_dir = bool(is_buy_te[idx_local])
            nt = int(nifty_trend[g_idx])
            vd = float(vwap_dist[g_idx])
            if buy_dir:
                if vd <= 0.0 or (nt != 0 and nt < 0):
                    continue
            else:
                if vd >= 0.0 or (nt != 0 and nt > 0):
                    continue

            oos_candidates.append((
                t_ms,
                day_str,
                str(symbols_arr[g_idx]),
                float(meta_probs[idx_local]),
                float(net_ret_te[idx_local]),
            ))

    n_days = max(1, len(test_days))
    sweep_rows = tuple(
        _evaluate_threshold(
            oos_candidates,
            th,
            cfg.max_trades_per_day,
            cfg.per_symbol_cooldown_minutes,
            n_days,
        )
        for th in thresholds
    )

    # Evaluate strictly at the pre-configured threshold (never select best threshold on OOS)
    best_row = _evaluate_threshold(
        oos_candidates,
        cfg.meta_prob_threshold,
        cfg.max_trades_per_day,
        cfg.per_symbol_cooldown_minutes,
        n_days,
    )

    return BacktestAuditReport(
        total_folds=folds_run,
        total_signals=best_row.total_signals,
        wins=best_row.wins,
        losses=best_row.total_signals - best_row.wins,
        win_rate=best_row.win_rate,
        macro_f1=float(np.mean(macro_f1s)) if macro_f1s else 0.0,
        net_expectancy_pct=best_row.net_expectancy_pct,
        profit_factor=best_row.profit_factor,
        max_drawdown_pct=best_row.max_drawdown_pct,
        avg_trades_per_day=best_row.avg_trades_per_day,
        total_net_return_pct=best_row.net_expectancy_pct * best_row.total_signals,
        stage1_lgbm_acc=float(np.mean(lgbm_accs)) if lgbm_accs else 0.0,
        stage1_catboost_acc=float(np.mean(cat_accs)) if cat_accs else 0.0,
        stage1_backend_lgbm=backend_lgbm,
        stage1_backend_catboost=backend_cat,
        threshold_sweep=sweep_rows,
        best_threshold=best_row.threshold,
        pruned_features=last_pruned,
        selected_features=last_selected,
    )


def train_scalping_predictor(
    df: pd.DataFrame,
    *,
    config: ScalpingConfig | None = None,
    backend: str = "lightgbm",
) -> ScalpingPredictor:
    """Fit a complete 2-stage ScalpingPredictor strictly using OOF Stage-1 probabilities (zero in-sample leakage)."""
    cfg = config or ScalpingConfig()
    df = df.sort_values("timestamp_ms").reset_index(drop=True)
    tb = _compute_triple_barrier_by_symbol(df, config=cfg)
    X_raw = df[list(FEATURE_NAMES)].to_numpy(dtype=np.float64)
    ts_ms = df["timestamp_ms"].to_numpy(dtype=np.int64)

    probe_norm = RobustZScoreNorm(clip=cfg.zscore_clip).fit(X_raw)
    X_probe = probe_norm.transform(X_raw)
    selected_feats, pruned_feats, _ = select_pruned_features(X_probe, tb.labels, feature_names=FEATURE_NAMES)
    sel_idx = [FEATURE_NAMES.index(f) for f in selected_feats]

    norm = RobustZScoreNorm(clip=cfg.zscore_clip).fit(X_raw[:, sel_idx])
    X_norm = norm.transform(X_raw[:, sel_idx])

    # Fit Stage 2 strictly on date-grouped out-of-fold Stage 1 probabilities (fixes in-sample probability leakage)
    s1_oof_probs = _date_grouped_oof_stage1(X_norm, tb.labels, ts_ms, n_splits=4)
    y_win, _, _, _ = _compute_meta_targets(
        s1_oof_probs, tb.buy_win, tb.short_win, tb.net_ret_buy, tb.net_ret_short
    )
    X_meta = ScalpingPredictor.build_meta_features(X_norm, s1_oof_probs)
    s2 = Stage2MetaLabeler(method="isotonic").fit(X_meta, y_win)

    # Fit final Stage 1 inference estimator after OOF Stage 2 calibration
    s1 = Stage1AlphaModel(backend=backend).fit(X_norm, tb.labels)

    return ScalpingPredictor(
        normalizer=norm,
        stage1=s1,
        stage2=s2,
        config=cfg,
        selected_features=selected_feats,
        pruned_features=pruned_feats,
    )


def _compute_nifty_trend_map(raw: pd.DataFrame, ts_col: str) -> dict[int, int]:
    """Build {timestamp_ms: +1/-1/0} from NIFTY 50 Intraday VWAP (or 15m EMA proxy)."""
    if "symbol" not in raw.columns:
        return {}
    nifty = raw[raw["symbol"].astype(str).str.upper() == "NIFTY 50"].copy()
    if nifty.empty:
        return {}
    nifty = nifty.sort_values(ts_col).reset_index(drop=True)
    close = nifty["close"].astype(float)
    vol = nifty["volume"].astype(float) if "volume" in nifty.columns else pd.Series(1.0, index=nifty.index)

    if (vol > 0).any():
        days = nifty[ts_col].dt.tz_convert(IST).dt.strftime("%Y-%m-%d")
        cum_pv = (close * vol).groupby(days).cumsum()
        cum_v = vol.groupby(days).cumsum().replace(0.0, np.nan)
        ref = (cum_pv / cum_v).fillna(close.ewm(span=3, adjust=False).mean())
    else:
        ref = close.ewm(span=3, adjust=False).mean()

    trend = np.where(close > ref, 1, np.where(close < ref, -1, 0))
    ts_ms_arr = (nifty[ts_col].astype("int64") // 10**6).to_numpy()
    return {int(t): int(tr) for t, tr in zip(ts_ms_arr, trend)}


def _count_real_lob_days(lob_dir: Path) -> list[Path]:
    if not lob_dir.is_dir():
        return []
    day_dirs: list[Path] = []
    for d in sorted(lob_dir.iterdir()):
        if d.is_dir() and any(d.glob("*.parquet")):
            day_dirs.append(d)
    return day_dirs


def load_real_lob_features(lob_dir: Path | str) -> tuple[pd.DataFrame, str]:
    """Load real Upstox V3 Parquet LOB snapshots from data/lob_logs/YYYY-MM-DD/*.parquet."""
    root = Path(lob_dir)
    day_dirs = _count_real_lob_days(root)
    if not day_dirs:
        raise FileNotFoundError(f"No Parquet LOB logs found in {root}")

    raw_frames = [pq.read_table(fp).to_pandas() for d in day_dirs for fp in sorted(d.glob("*.parquet"))]
    raw = pd.concat(raw_frames, ignore_index=True)
    raw = raw.sort_values("timestamp_ms").reset_index(drop=True)

    frames: list[pd.DataFrame] = []
    for sym_u, group in raw.groupby("symbol", sort=False):
        ticks: list[NormalizedTick] = []
        for row in group.itertuples(index=False):
            bids: list[DepthLevel] = []
            asks: list[DepthLevel] = []
            for lvl in range(1, 6):
                bp = float(getattr(row, f"bid_p_{lvl}", 0.0) or 0.0)
                bq = float(getattr(row, f"bid_q_{lvl}", 0.0) or 0.0)
                bo = int(getattr(row, f"bid_o_{lvl}", 0) or 0)
                ap = float(getattr(row, f"ask_p_{lvl}", 0.0) or 0.0)
                aq = float(getattr(row, f"ask_q_{lvl}", 0.0) or 0.0)
                ao = int(getattr(row, f"ask_o_{lvl}", 0) or 0)
                if bp > 0 and bq > 0:
                    bids.append(DepthLevel(price=bp, qty=bq, orders=bo))
                if ap > 0 and aq > 0:
                    asks.append(DepthLevel(price=ap, qty=aq, orders=ao))
            ticks.append(
                NormalizedTick(
                    symbol=str(sym_u).upper(),
                    timestamp_ms=int(getattr(row, "timestamp_ms")),
                    ltp=float(getattr(row, "ltp")),
                    ltq=float(getattr(row, "ltq", 0.0) or 0.0),
                    vtt=float(getattr(row, "vtt")) if getattr(row, "vtt", None) is not None else None,
                    bids=tuple(bids),
                    asks=tuple(asks),
                    vwap_hint=float(getattr(row, "vwap_hint")) if getattr(row, "vwap_hint", None) is not None else None,
                )
            )
        fdf = build_feature_dataframe(ticks)
        fdf["nifty_trend"] = 0
        frames.append(fdf)

    feat_df = pd.concat(frames, ignore_index=True).sort_values("timestamp_ms").reset_index(drop=True)
    return feat_df, f"{root} ({len(day_dirs)} LOB days, {len(feat_df)} ticks)"


def load_historical_intraday_features(
    *,
    parquet_path: Path | str = DEFAULT_INTRADAY_PATH,
    symbols: Sequence[str] = TRAINING_UNIVERSE_25,
    max_bars_per_symbol: int = 3_000,
) -> tuple[pd.DataFrame, str, bool]:
    """Load real historical NSE 5m OHLCV data across TRAINING_UNIVERSE_25 + NIFTY 50 alignment."""
    path = Path(parquet_path)
    if not path.is_file():
        fallback = Path("data/processed/phase4_4_daily_pilot10_adjusted.parquet")
        if not fallback.is_file():
            raise FileNotFoundError(f"No historical parquet found at {path} or {fallback}")
        path = fallback

    raw = pq.read_table(path).to_pandas()
    ts_col = "timestamp" if "timestamp" in raw.columns else "date"
    raw[ts_col] = pd.to_datetime(raw[ts_col], utc=True)
    is_5m_ohlcv = "5m" in path.name or "5min" in path.name

    nifty_trend_map = _compute_nifty_trend_map(raw, ts_col)

    if "symbol" in raw.columns:
        chosen = intersect_training_universe(raw["symbol"].unique(), universe=symbols)
        if not chosen:
            chosen = sorted(raw["symbol"].astype(str).str.upper().unique())[:5]
    else:
        chosen = ["NIFTY50"]

    frames: list[pd.DataFrame] = []
    loaded_syms: list[str] = []
    for sym_u in chosen:
        sub = (
            raw[raw["symbol"].astype(str).str.upper() == sym_u].copy()
            if "symbol" in raw.columns
            else raw.copy()
        )
        sub = sub.sort_values(ts_col).tail(max_bars_per_symbol).reset_index(drop=True)
        if sub.empty:
            continue

        ticks: list[NormalizedTick] = []
        for row in sub.itertuples(index=False):
            ts_ms = int(getattr(row, ts_col).timestamp() * 1000)
            h = float(getattr(row, "high"))
            l = float(getattr(row, "low"))
            c = float(getattr(row, "close"))
            v = float(getattr(row, "volume", 1000.0) or 1000.0)
            rng = max(h - l, 1e-4)
            clv = ((c - l) - (h - c)) / rng
            spread = max(0.05, round(c * 0.0001, 2))
            bid_base = max(10.0, v * (0.5 + 0.35 * clv) / 5.0)
            ask_base = max(10.0, v * (0.5 - 0.35 * clv) / 5.0)
            bids = tuple(
                DepthLevel(price=round(c - spread * (lvl + 0.5), 2), qty=round(bid_base * (1.0 - 0.1 * lvl), 1), orders=2)
                for lvl in range(5)
            )
            asks = tuple(
                DepthLevel(price=round(c + spread * (lvl + 0.5), 2), qty=round(ask_base * (1.0 - 0.1 * lvl), 1), orders=2)
                for lvl in range(5)
            )
            ticks.append(
                NormalizedTick(
                    symbol=sym_u,
                    timestamp_ms=ts_ms,
                    ltp=c,
                    ltq=v,
                    vwap_hint=None,
                    bids=bids,
                    asks=asks,
                )
            )
        fdf = build_feature_dataframe(ticks)
        fdf["nifty_trend"] = [nifty_trend_map.get(int(t), 0) for t in fdf["timestamp_ms"]]
        frames.append(fdf)
        loaded_syms.append(sym_u)

    feat_df = pd.concat(frames, ignore_index=True).sort_values("timestamp_ms").reset_index(drop=True)
    label = f"{path} ({len(loaded_syms)}/{len(TRAINING_UNIVERSE_25)} universe symbols, {len(feat_df)} bars)"
    return feat_df, label, is_5m_ohlcv


def load_audit_dataset(
    *,
    source: str = "auto",
    lob_dir: Path | str = Path("data/lob_logs"),
    parquet_path: Path | str = DEFAULT_INTRADAY_PATH,
    max_bars_per_symbol: int = 3_000,
) -> tuple[pd.DataFrame, str, bool, str]:
    """Select real Parquet LOB logs (>=3 days) or fall back to 5m OHLCV bars."""
    src = source.strip().lower()
    lob_root = Path(lob_dir)
    lob_days = _count_real_lob_days(lob_root)

    if src == "lob" or (src == "auto" and len(lob_days) >= 3):
        df, label = load_real_lob_features(lob_root)
        return df, label, False, "lob"

    df, label, is_5m = load_historical_intraday_features(
        parquet_path=parquet_path,
        symbols=TRAINING_UNIVERSE_25,
        max_bars_per_symbol=max_bars_per_symbol,
    )
    return df, label, is_5m, "ohlcv"


def _print_audit_tables(
    report: BacktestAuditReport,
    predictor: ScalpingPredictor,
    source_label: str,
    resolved_source: str,
    artifact_path: Path,
    barrier_min: int,
) -> None:
    print("\n" + "=" * 86)
    print("  SCALPING ENGINE — 2-TIER UNIVERSE, PRUNED FEATURES & THRESHOLD SWEEP")
    print("=" * 86)
    print(f"  Data Source      : {resolved_source.upper()} | {source_label}")
    print(f"  Vertical Barrier : {barrier_min} minutes | Session: 09:20-11:30 & 13:30-15:00 IST")
    print(f"  Stage 1 Backends : {report.stage1_backend_lgbm} vs {report.stage1_backend_catboost}")
    print(f"  Stage 1 Acc/F1   : LGBM {report.stage1_lgbm_acc*100:.1f}% / Cat {report.stage1_catboost_acc*100:.1f}% | Macro-F1: {report.macro_f1:.4f}")
    print(f"  Features Kept    : {len(predictor.selected_features)}/{len(FEATURE_NAMES)} | Pruned ({len(predictor.pruned_features)}): {list(predictor.pruned_features)}")
    print(f"  Best Threshold   : P >= {report.best_threshold:.2f} | Artifact: {artifact_path}")
    print("-" * 86)
    print(
        f"  {'Threshold':>9} | {'Trades':>6} | {'Win Rate':>15} | {'Net Exp':>9} | {'PF':>6} | {'Max DD':>8} | {'Trades/Day':>10}"
    )
    print("-" * 86)
    for r in report.threshold_sweep:
        wr = f"{r.wins}/{r.total_signals} ({r.win_rate * 100:.1f}%)"
        pf_s = f"{r.profit_factor:.2f}" if r.profit_factor < 90 else "INF"
        mark = "*" if abs(r.threshold - report.best_threshold) < 1e-6 else " "
        print(
            f" {mark}{r.threshold:>8.2f} | {r.total_signals:>6d} | {wr:>15} | {r.net_expectancy_pct:>+8.4f}% | {pf_s:>6} | {r.max_drawdown_pct:>7.2f}% | {r.avg_trades_per_day:>10.2f}"
        )
    print("=" * 86)

    importances = getattr(predictor.stage1.estimator, "feature_importances_", None)
    if importances is not None and len(importances) == len(predictor.selected_features):
        pairs = sorted(zip(predictor.selected_features, [float(v) for v in importances]), key=lambda kv: kv[1], reverse=True)
        print("\n  LIGHTGBM FEATURE IMPORTANCES (Pruned Model — Top 10)")
        print("  " + "-" * 50)
        for name, val in pairs[:10]:
            print(f"    {name:<26} : {val:>10.2f}")
        print("")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run 2-Tier Universe Purged Walk-Forward Audit & Feature Pruning")
    parser.add_argument("--source", choices=["auto", "lob", "ohlcv"], default="auto", help="Data source mode")
    parser.add_argument("--max-bars", type=int, default=3_000, help="Most recent N intraday bars per symbol")
    parser.add_argument("--splits", type=int, default=4, help="Number of purged walk-forward splits")
    parser.add_argument("--parquet", default=str(DEFAULT_INTRADAY_PATH), help="Path to historical OHLCV parquet")
    args = parser.parse_args()

    cfg = get_scalping_config()
    df, source_label, is_5m_ohlcv, resolved_source = load_audit_dataset(
        source=args.source,
        lob_dir=cfg.lob_log_dir,
        parquet_path=args.parquet,
        max_bars_per_symbol=args.max_bars,
    )
    audit_cfg = replace(cfg, time_stop_seconds=3600) if is_5m_ohlcv else cfg

    report = run_purged_walk_forward_audit(
        df,
        config=audit_cfg,
        n_splits=args.splits,
        min_train_size=max(400, len(df) // 4),
    )

    best_cfg = replace(cfg, meta_prob_threshold=report.best_threshold)
    predictor = train_scalping_predictor(
        df,
        config=replace(audit_cfg, meta_prob_threshold=report.best_threshold),
        backend="lightgbm",
    )
    predictor.config = best_cfg

    model_dir = Path(cfg.model_dir)
    artifact_path = predictor.save(model_dir / "scalping_predictor.pkl")
    meta_path = model_dir / "scalping_audit_metadata.json"
    meta_path.write_text(
        json.dumps(
            {
                "data_source": resolved_source,
                "dataset": source_label,
                "vertical_barrier_minutes": audit_cfg.time_stop_seconds // 60,
                "selected_features": list(predictor.selected_features),
                "pruned_features": list(predictor.pruned_features),
                "best_threshold": report.best_threshold,
                "total_signals": report.total_signals,
                "win_rate_pct": round(report.win_rate * 100.0, 2),
                "macro_f1": round(report.macro_f1, 4),
                "net_expectancy_pct": round(report.net_expectancy_pct, 4),
                "profit_factor": report.profit_factor if np.isfinite(report.profit_factor) else None,
                "max_drawdown_pct": round(report.max_drawdown_pct, 2),
                "avg_trades_per_day": round(report.avg_trades_per_day, 2),
                "stage1_backend": report.stage1_backend_lgbm,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    _print_audit_tables(
        report,
        predictor,
        source_label,
        resolved_source,
        artifact_path,
        audit_cfg.time_stop_seconds // 60,
    )


if __name__ == "__main__":
    main()
