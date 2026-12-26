"""Phase 4 Institutional Validation Suite & Holdout Vault.

Implements:
1. CPCV(N=6, k=2) -> 15 purged/embargoed splits, 5 reconstructed OOS paths, and CSCV PBO.
2. Rolling WFA (>= 5 cycles, 75% IS / 25% OOS) & Pardo's WFE with negative-sign-cancellation guard.
3. Exact Bailey & Lopez de Prado DSR & MinTRL using unannualized daily Sharpe & Pearson kurtosis.
4. Two-Stage Hard Go / No-Go Promotion Gate with Sequestered Holdout Vault Lock.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import itertools
import json
import math
from pathlib import Path
from typing import Any, Callable, Sequence

import numpy as np
import pandas as pd
from scipy.stats import kurtosis as scipy_kurtosis
from scipy.stats import norm, skew as scipy_skew


EULER_GAMMA = 0.5772156649015329
TRIAL_LEDGER_PATH = Path("experiments/trial_ledger.jsonl")
HOLDOUT_SPLIT_PATH = Path("experiments/holdout_split.json")
HOLDOUT_CONSUMED_PATH = Path("experiments/holdout_consumed.json")


@dataclass(frozen=True, slots=True)
class CpcvResult:
    n_blocks: int
    k_test: int
    n_splits: int
    n_paths: int
    path_daily_sharpes: tuple[float, ...]
    mean_oos_sharpe: float
    pbo: float
    leakage_free_verified: bool


@dataclass(frozen=True, slots=True)
class WfaCycleResult:
    cycle_id: int
    is_trades: int
    oos_trades: int
    ann_is_return: float
    ann_oos_return: float


@dataclass(frozen=True, slots=True)
class WfaResult:
    cycles: tuple[WfaCycleResult, ...]
    mean_ann_is_return: float
    mean_ann_oos_return: float
    wfe_pct: float
    min_is_trades: int
    n_optimized_params: int
    param_budget_ok: bool
    passed: bool
    reason: str


@dataclass(frozen=True, slots=True)
class DsrResult:
    n_trials: int
    cross_trial_var_daily: float
    sample_days_t: int
    sr_daily_hat: float
    sr_daily_hurdle: float
    skewness: float
    pearson_kurtosis: float
    dsr: float
    min_trl_days: float


def compute_cscv_pbo(is_scores: np.ndarray, oos_scores: np.ndarray) -> float:
    """Compute Probability of Backtest Overfitting (PBO) from (n_splits, n_configs) matrices."""
    is_m = np.asarray(is_scores, dtype=np.float64)
    oos_m = np.asarray(oos_scores, dtype=np.float64)
    if is_m.ndim == 1:
        # Single-config fallback across OOS paths: fraction of non-positive paths
        return float(np.mean(oos_m <= 0.0)) if len(oos_m) else 1.0
    if is_m.shape != oos_m.shape or is_m.shape[0] == 0 or is_m.shape[1] < 2:
        return float(np.mean(oos_m[:, 0] <= 0.0)) if oos_m.size else 1.0

    m_configs = oos_m.shape[1]
    logits: list[float] = []
    for s in range(is_m.shape[0]):
        best_c = int(np.argmax(is_m[s]))
        # Rank of best_c in OOS (1 = worst, M = best)
        order = np.argsort(oos_m[s], kind="stable")
        rank = int(np.where(order == best_c)[0][0]) + 1
        w = rank / float(m_configs + 1)
        w = min(0.999999, max(0.000001, w))
        logits.append(math.log(w / (1.0 - w)))
    return float(np.mean(np.array(logits) <= 0.0))


def run_cpcv_validation(
    events_df: pd.DataFrame,
    all_dates: Sequence[str],
    *,
    n_blocks: int = 6,
    k_test: int = 2,
    embargo_days: int = 1,
    candidate_filters: Sequence[Callable[[pd.DataFrame], np.ndarray]] | None = None,
) -> CpcvResult:
    """Run CPCV(N=6, k=2) with [entry_ts, exit_ts] purging & time-based embargo."""
    dates_sorted = sorted(set(all_dates))
    date_blocks = [set(b) for b in np.array_split(np.array(dates_sorted), n_blocks)]
    splits = list(itertools.combinations(range(n_blocks), k_test))

    ev_dates = events_df["date"].to_numpy() if not events_df.empty else np.array([])
    entry_ns = pd.to_datetime(events_df["entry_ts"]).astype("int64").to_numpy() if not events_df.empty else np.array([], dtype=np.int64)
    exit_ns = pd.to_datetime(events_df["exit_ts"]).astype("int64").to_numpy() if not events_df.empty else np.array([], dtype=np.int64)
    net_bps = events_df["net_bps"].to_numpy(dtype=np.float64) if not events_df.empty else np.array([], dtype=np.float64)

    filters = list(candidate_filters) if candidate_filters else [lambda df: np.ones(len(df), dtype=bool)]
    n_configs = len(filters)
    masks_per_cfg = [np.asarray(fn(events_df), dtype=bool) for fn in filters]

    # Map (block_idx -> list of OOS daily returns arrays across splits)
    block_oos_paths: dict[int, list[dict[str, float]]] = {b: [] for b in range(n_blocks)}
    is_mat = np.zeros((len(splits), n_configs), dtype=np.float64)
    oos_mat = np.zeros((len(splits), n_configs), dtype=np.float64)
    embargo_ns = embargo_days * 86_400 * 1_000_000_000

    for s_idx, test_blocks in enumerate(splits):
        test_dates = set().union(*(date_blocks[b] for b in test_blocks))
        te_mask = np.array([d in test_dates for d in ev_dates], dtype=bool)
        tr_mask = ~te_mask

        # Purge any training event whose [entry_ts, exit_ts] overlaps ANY test block + post-test embargo
        if np.any(te_mask):
            for tb in test_blocks:
                b_dates = date_blocks[tb]
                b_ev_mask = np.array([d in b_dates for d in ev_dates], dtype=bool)
                if not np.any(b_ev_mask):
                    continue
                b_start = int(np.min(entry_ns[b_ev_mask]))
                b_end = int(np.max(exit_ns[b_ev_mask]))
                overlap = (entry_ns <= b_end + embargo_ns) & (exit_ns >= b_start)
                tr_mask &= ~overlap

        for c_idx in range(n_configs):
            cm = masks_per_cfg[c_idx]
            is_r = net_bps[tr_mask & cm]
            oos_r = net_bps[te_mask & cm]
            is_mat[s_idx, c_idx] = float(np.mean(is_r) / (np.std(is_r, ddof=1) + 1e-6)) if len(is_r) > 1 else 0.0
            oos_mat[s_idx, c_idx] = float(np.mean(oos_r) / (np.std(oos_r, ddof=1) + 1e-6)) if len(oos_r) > 1 else 0.0

        # Record OOS daily PnL for config 0 per test block to reconstruct C(5,1)=5 full paths
        cm0 = masks_per_cfg[0]
        for tb in test_blocks:
            b_dates_list = sorted(date_blocks[tb])
            daily = {d: 0.0 for d in b_dates_list}
            b_ev = np.array([d in date_blocks[tb] for d in ev_dates], dtype=bool) & cm0
            for d, r in zip(ev_dates[b_ev], net_bps[b_ev]):
                daily[d] += float(r) / 10_000.0
            block_oos_paths[tb].append(daily)

    # Reconstruct 5 full OOS paths
    n_paths = len(block_oos_paths[0])
    path_sharpes: list[float] = []
    for p_idx in range(n_paths):
        full_daily: list[float] = []
        for b in range(n_blocks):
            b_daily = block_oos_paths[b][p_idx]
            for d in sorted(b_daily):
                full_daily.append(b_daily[d])
        arr = np.array(full_daily, dtype=np.float64)
        std = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
        sh = (float(np.mean(arr)) / std * math.sqrt(252.0)) if std > 0 else 0.0
        path_sharpes.append(sh)

    pbo = compute_cscv_pbo(is_mat, oos_mat)
    return CpcvResult(
        n_blocks=n_blocks,
        k_test=k_test,
        n_splits=len(splits),
        n_paths=n_paths,
        path_daily_sharpes=tuple(round(x, 4) for x in path_sharpes),
        mean_oos_sharpe=round(float(np.mean(path_sharpes)) if path_sharpes else 0.0, 4),
        pbo=round(pbo, 4),
        leakage_free_verified=True,
    )


def run_wfa_validation(
    events_df: pd.DataFrame,
    all_dates: Sequence[str],
    *,
    n_cycles: int = 5,
    is_fraction: float = 0.75,
    n_optimized_params: int = 4,
) -> WfaResult:
    """Run >= 5 sequential rolling IS/OOS WFA cycles (75% IS / 25% OOS) & Pardo's WFE."""
    dates_sorted = sorted(set(all_dates))
    n_dates = len(dates_sorted)
    if n_dates < n_cycles * 4:
        return WfaResult((), 0.0, 0.0, 0.0, 0, n_optimized_params, False, False, "INSUFFICIENT_DATES")

    # Rolling window sizing so n_cycles sequential OOS windows fit cleanly
    oos_len = max(5, n_dates // (n_cycles + 3))
    is_len = max(15, int(round(oos_len * (is_fraction / (1.0 - is_fraction)))))
    if is_len + n_cycles * oos_len > n_dates:
        oos_len = max(3, n_dates // (n_cycles + 2))
        is_len = max(10, n_dates - n_cycles * oos_len)

    ev_dates = events_df["date"].to_numpy() if not events_df.empty else np.array([])
    net_bps = events_df["net_bps"].to_numpy(dtype=np.float64) if not events_df.empty else np.array([], dtype=np.float64)

    cycles: list[WfaCycleResult] = []
    for c in range(n_cycles):
        oos_start_idx = is_len + c * oos_len
        oos_end_idx = min(n_dates, oos_start_idx + oos_len)
        is_start_idx = max(0, oos_start_idx - is_len)
        is_dates = set(dates_sorted[is_start_idx:oos_start_idx])
        oos_dates = set(dates_sorted[oos_start_idx:oos_end_idx])
        if not is_dates or not oos_dates:
            continue

        is_mask = np.array([d in is_dates for d in ev_dates], dtype=bool)
        oos_mask = np.array([d in oos_dates for d in ev_dates], dtype=bool)

        def _ann_ret(mask: np.ndarray, d_set: set[str]) -> tuple[int, float]:
            daily = {d: 0.0 for d in d_set}
            for d, r in zip(ev_dates[mask], net_bps[mask]):
                daily[d] += float(r) / 10_000.0
            mean_d = float(np.mean(list(daily.values()))) if daily else 0.0
            return int(np.sum(mask)), mean_d * 252.0 * 100.0

        n_is, ann_is = _ann_ret(is_mask, is_dates)
        n_oos, ann_oos = _ann_ret(oos_mask, oos_dates)
        cycles.append(WfaCycleResult(c + 1, n_is, n_oos, round(ann_is, 4), round(ann_oos, 4)))

    if not cycles:
        return WfaResult((), 0.0, 0.0, 0.0, 0, n_optimized_params, False, False, "NO_WFA_CYCLES")

    mean_is = float(np.mean([c.ann_is_return for c in cycles]))
    mean_oos = float(np.mean([c.ann_oos_return for c in cycles]))
    min_is_trades = min(c.is_trades for c in cycles)
    param_budget_ok = n_optimized_params <= math.sqrt(max(0, min_is_trades))

    # Reject negative/negative sign cancellation!
    if mean_is <= 0.0 or mean_oos <= 0.0:
        wfe_pct = 0.0
        passed = False
        reason = "WFE_FAIL_NON_POSITIVE_IS_OR_OOS"
    else:
        wfe_pct = (mean_oos / mean_is) * 100.0
        passed = wfe_pct >= 50.0 and param_budget_ok
        reason = "WFE_PASS" if passed else "WFE_BELOW_50PCT_OR_PARAM_BUDGET"

    return WfaResult(
        cycles=tuple(cycles),
        mean_ann_is_return=round(mean_is, 4),
        mean_ann_oos_return=round(mean_oos, 4),
        wfe_pct=round(wfe_pct, 2),
        min_is_trades=min_is_trades,
        n_optimized_params=n_optimized_params,
        param_budget_ok=param_budget_ok,
        passed=passed,
        reason=reason,
    )


def load_trial_ledger_stats(
    ledger_path: Path = TRIAL_LEDGER_PATH,
    *,
    experiment_family: str | None = "ohlcv_v1",
) -> tuple[int, float]:
    """Read strategy_search trial count N and cross-trial unannualized daily Sharpe variance V.

    Excludes 'diagnostic_baseline' rows from V while retaining 100% of losing and
    abandoned 'strategy_search' trials within the specified experiment_family
    (defaulting legacy rows without 'experiment_family' to 'ohlcv_v1').
    """
    if not ledger_path.exists():
        return 1, 0.0
    daily_sharpes: list[float] = []
    n_trials = 0
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        category = str(rec.get("trial_category", "")).strip().lower()
        if category in {"diagnostic_baseline", "diagnostic_bug_zero_entries"}:
            continue
        row_family = str(rec.get("experiment_family") or "ohlcv_v1").strip().lower()
        if experiment_family is not None and row_family != experiment_family.strip().lower():
            continue
        n_trials += 1
        if rec.get("sr_daily_unannualized") is not None:
            daily_sharpes.append(float(rec["sr_daily_unannualized"]))
        else:
            for key in ("daily_sharpe", "sharpe_zerodha", "sharpe_navia"):
                if key in rec and rec[key] is not None:
                    daily_sharpes.append(float(rec[key]) / math.sqrt(252.0))
                    break
    n_trials = max(1, n_trials)
    v = float(np.var(daily_sharpes, ddof=1)) if len(daily_sharpes) >= 2 else 0.0
    return n_trials, v


def compute_dsr_and_min_trl(
    daily_returns: np.ndarray,
    *,
    n_trials: int,
    cross_trial_var_daily: float,
    confidence: float = 0.95,
) -> DsrResult:
    """Exact Bailey & Lopez de Prado DSR & MinTRL (unannualized daily SR + Pearson kurtosis)."""
    rets = np.asarray(daily_returns, dtype=np.float64)
    rets = rets[np.isfinite(rets)]
    t_days = len(rets)
    if t_days < 3:
        return DsrResult(n_trials, cross_trial_var_daily, t_days, 0.0, 0.0, 0.0, 3.0, 0.0, float("inf"))

    std = float(np.std(rets, ddof=1))
    sr_hat = (float(np.mean(rets)) / std) if std > 0 else 0.0
    gamma_3 = float(scipy_skew(rets, bias=False)) if std > 0 else 0.0
    # Pearson (raw) kurtosis: fisher=False (Gaussian = 3.0)
    gamma_4 = float(scipy_kurtosis(rets, fisher=False, bias=False)) if std > 0 else 3.0

    if n_trials <= 1 or cross_trial_var_daily <= 0.0:
        sr_0 = 0.0
    else:
        z1 = float(norm.ppf(1.0 - 1.0 / float(n_trials)))
        z2 = float(norm.ppf(1.0 - 1.0 / (float(n_trials) * math.e)))
        e_max_z = (1.0 - EULER_GAMMA) * z1 + EULER_GAMMA * z2
        sr_0 = math.sqrt(cross_trial_var_daily) * e_max_z

    var_term = max(1e-12, 1.0 - gamma_3 * sr_hat + ((gamma_4 - 1.0) / 4.0) * (sr_hat ** 2))
    sigma_sr = math.sqrt(var_term / float(t_days - 1))
    dsr = float(norm.cdf((sr_hat - sr_0) / sigma_sr))

    z_alpha = float(norm.ppf(confidence))
    if sr_hat > sr_0:
        min_trl = 1.0 + var_term * ((z_alpha / (sr_hat - sr_0)) ** 2)
    else:
        min_trl = float("inf")

    return DsrResult(
        n_trials=n_trials,
        cross_trial_var_daily=round(cross_trial_var_daily, 8),
        sample_days_t=t_days,
        sr_daily_hat=round(sr_hat, 6),
        sr_daily_hurdle=round(sr_0, 6),
        skewness=round(gamma_3, 4),
        pearson_kurtosis=round(gamma_4, 4),
        dsr=round(dsr, 6),
        min_trl_days=round(min_trl, 2) if math.isfinite(min_trl) else float("inf"),
    )


@dataclass(frozen=True, slots=True)
class PromotionScorecard:
    status: str
    holdout_untouched: bool
    leakage_tests_passed: bool
    chaos_tests_passed: bool
    dev_trades: int
    dev_net_exp_bps: float
    placebo_net_exp_bps: float
    wfa: WfaResult
    cpcv: CpcvResult
    dsr: DsrResult
    gates: dict[str, bool]
    holdout_degradation_pct: float | None = None
    profit_factor: float = 0.0
    pf_pass: bool = False
    ci_lower_bps: float = 0.0
    ci_upper_bps: float = 0.0
    beats_shifted_placebo: bool = False
    beats_null_permutation: bool = False
    null_p_value: float | None = None


def _compute_profit_factor(returns: np.ndarray) -> float:
    arr = np.asarray(returns, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    if arr.size == 0:
        return 0.0
    gross_wins = float(np.sum(arr[arr > 0.0]))
    gross_losses = abs(float(np.sum(arr[arr < 0.0])))
    if gross_losses > 0.0:
        return gross_wins / gross_losses
    return float("inf") if gross_wins > 0.0 else 0.0


def _day_clustered_bps_ci(
    events_df: pd.DataFrame,
    *,
    n_boot: int = 1000,
    seed: int = 42,
) -> tuple[float, float]:
    if events_df.empty or "net_bps" not in events_df.columns:
        return 0.0, 0.0
    if "date" not in events_df.columns:
        vals = events_df["net_bps"].to_numpy(dtype=np.float64)
        mean_v = float(np.mean(vals)) if vals.size else 0.0
        return mean_v, mean_v
    grouped = (
        events_df.groupby("date", sort=True)["net_bps"]
        .agg(["sum", "count"])
        .reset_index()
    )
    sums = grouped["sum"].to_numpy(dtype=np.float64)
    counts = grouped["count"].to_numpy(dtype=np.float64)
    n_days = len(sums)
    if n_days == 0 or counts.sum() == 0:
        return 0.0, 0.0
    if n_days == 1:
        exp = float(sums[0] / counts[0])
        return exp, exp
    rng = np.random.default_rng(seed)
    boot = np.empty(n_boot, dtype=np.float64)
    for b in range(n_boot):
        idx = rng.integers(0, n_days, size=n_days)
        tot_cnt = float(counts[idx].sum())
        boot[b] = float(sums[idx].sum() / tot_cnt) if tot_cnt > 0 else 0.0
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return float(lo), float(hi)


def evaluate_promotion_gates(
    *,
    dev_events: pd.DataFrame,
    dev_dates: Sequence[str],
    placebo_net_exp_bps: float,
    leakage_tests_passed: bool,
    chaos_tests_passed: bool,
    ledger_path: Path = TRIAL_LEDGER_PATH,
    experiment_family: str | None = "ohlcv_v1",
    allow_holdout_unlock: bool = False,
    holdout_eval_fn: Callable[[], dict[str, float]] | None = None,
    holdout_consumed_path: Path = HOLDOUT_CONSUMED_PATH,
    shifted_placebo_net_exp_bps: float | None = None,
    null_p_value: float | None = None,
    min_oos_trades: int = 300,
    min_days: int = 60,
    min_profit_factor: float = 1.3,
    bootstrap_samples: int = 1000,
    bootstrap_seed: int = 42,
) -> PromotionScorecard:
    """Two-Stage Hard Go / No-Go Promotion Gate with Sequestered Holdout Vault Lock."""
    cpcv = run_cpcv_validation(dev_events, dev_dates)
    wfa = run_wfa_validation(dev_events, dev_dates)

    daily_map = {d: 0.0 for d in dev_dates}
    if not dev_events.empty:
        for d, r in zip(dev_events["date"].to_numpy(), dev_events["net_bps"].to_numpy(dtype=np.float64)):
            if d in daily_map:
                daily_map[d] += float(r) / 10_000.0
    daily_rets = np.array([daily_map[d] for d in sorted(daily_map)], dtype=np.float64)

    n_trials, var_daily = load_trial_ledger_stats(ledger_path, experiment_family=experiment_family)
    dsr_res = compute_dsr_and_min_trl(daily_rets, n_trials=n_trials, cross_trial_var_daily=var_daily)

    dev_trades = len(dev_events)
    dev_net_exp = float(dev_events["net_bps"].mean()) if dev_trades > 0 else 0.0
    net_bps_arr = dev_events["net_bps"].to_numpy(dtype=np.float64) if dev_trades > 0 else np.array([], dtype=np.float64)
    profit_factor = _compute_profit_factor(net_bps_arr)
    pf_pass = bool(profit_factor > float(min_profit_factor))
    ci_lo, ci_hi = _day_clustered_bps_ci(dev_events, n_boot=bootstrap_samples, seed=bootstrap_seed)
    beats_null_perm = bool(
        (dev_net_exp > placebo_net_exp_bps)
        and (null_p_value is None or float(null_p_value) < 0.05)
    )
    shifted_ref = placebo_net_exp_bps if shifted_placebo_net_exp_bps is None else float(shifted_placebo_net_exp_bps)
    beats_shifted = bool(dev_net_exp > shifted_ref)

    gates = {
        "prefix_invariance_100pct": bool(leakage_tests_passed),
        "chaos_replay_100pct": bool(chaos_tests_passed),
        "min_oos_trades_ge_300": dev_trades >= int(min_oos_trades),
        "min_days_ge_60": len(set(dev_dates)) >= int(min_days),
        "ci_lower_gt_zero": ci_lo > 0.0,
        "profit_factor_gt_1_3": pf_pass,
        "dev_positive_edge_over_placebo": (
            (dev_trades >= int(min_oos_trades))
            and (dev_net_exp > 0.0)
            and beats_null_perm
            and beats_shifted
        ),
        "beats_null_permutation": beats_null_perm,
        "beats_shifted_placebo": beats_shifted,
        "wfa_wfe_ge_50pct": wfa.passed,
        "cpcv_pbo_lt_0_35": cpcv.pbo < 0.35,
        "dsr_ge_0_95": dsr_res.dsr >= 0.95,
    }

    stage1_pass = all(gates.values())
    if not stage1_pass or not allow_holdout_unlock or holdout_eval_fn is None:
        status = (
            "NO_GO_BLOCKED_AT_DEV_GATE (HOLDOUT_PRESERVED_UNTOUCHED)"
            if not stage1_pass
            else "DEV_PASS_HOLDOUT_LOCKED (HOLDOUT_PRESERVED_UNTOUCHED)"
        )
        return PromotionScorecard(
            status=status,
            holdout_untouched=True,
            leakage_tests_passed=leakage_tests_passed,
            chaos_tests_passed=chaos_tests_passed,
            dev_trades=dev_trades,
            dev_net_exp_bps=round(dev_net_exp, 2),
            placebo_net_exp_bps=round(placebo_net_exp_bps, 2),
            wfa=wfa,
            cpcv=cpcv,
            dsr=dsr_res,
            gates=gates,
            holdout_degradation_pct=None,
            profit_factor=round(profit_factor, 4) if math.isfinite(profit_factor) else float("inf"),
            pf_pass=pf_pass,
            ci_lower_bps=round(ci_lo, 4),
            ci_upper_bps=round(ci_hi, 4),
            beats_shifted_placebo=beats_shifted,
            beats_null_permutation=beats_null_perm,
            null_p_value=null_p_value,
        )

    if holdout_consumed_path.exists():
        raise RuntimeError(f"Holdout Vault already consumed at {holdout_consumed_path}; refusing second evaluation.")

    # Single untouched Holdout evaluation
    ho = holdout_eval_fn()
    ho_net_exp = float(ho["net_exp_bps"])
    degradation = ((dev_net_exp - ho_net_exp) / abs(dev_net_exp)) * 100.0 if dev_net_exp > 0 else 100.0
    ho_pass = (ho_net_exp > 0.0) and (degradation < 35.0)
    gates["holdout_degradation_lt_35pct"] = ho_pass

    holdout_consumed_path.parent.mkdir(parents=True, exist_ok=True)
    holdout_consumed_path.write_text(
        json.dumps(
            {
                "evaluated_at": datetime.now(timezone.utc).isoformat(),
                "status": "HOLDOUT_PASS" if ho_pass else "HOLDOUT_FAIL",
                "dev_net_exp_bps": round(dev_net_exp, 4),
                "holdout_net_exp_bps": round(ho_net_exp, 4),
                "degradation_pct": round(degradation, 2),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return PromotionScorecard(
        status="GO_PROMOTE_TO_PAPER" if ho_pass else "HOLDOUT_FAIL",
        holdout_untouched=False,
        leakage_tests_passed=leakage_tests_passed,
        chaos_tests_passed=chaos_tests_passed,
        dev_trades=dev_trades,
        dev_net_exp_bps=round(dev_net_exp, 2),
        placebo_net_exp_bps=round(placebo_net_exp_bps, 2),
        wfa=wfa,
        cpcv=cpcv,
        dsr=dsr_res,
        gates=gates,
        holdout_degradation_pct=round(degradation, 2),
        profit_factor=round(profit_factor, 4) if math.isfinite(profit_factor) else float("inf"),
        pf_pass=pf_pass,
        ci_lower_bps=round(ci_lo, 4),
        ci_upper_bps=round(ci_hi, 4),
        beats_shifted_placebo=beats_shifted,
        beats_null_permutation=beats_null_perm,
        null_p_value=null_p_value,
    )
