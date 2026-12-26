"""Paper Arena 6-Week / 100-Trade Block-Bootstrap Promotion Evaluator (Step 4).

Design invariants:
- Never promotes automatically: manual owner approval is strictly required.
- Excludes ``gap_invalidated`` trades from clean promotion statistics.
- Compares Challenger vs Champion (and vs Coin Toss) over matched overlapping trading days.
- Hard-blocks ``Coin Toss`` / ``is_benchmark_only=True`` unconditionally.
- Computes read-only 4-week progress when >= 20 matched trading days exist while keeping
  eligibility strictly locked until >= 6 weeks (30 days) AND >= 100 valid trades pass.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Mapping, Sequence

import numpy as np

BENCHMARK_STRATEGY_IDS: frozenset[str] = frozenset(
    {"COIN_TOSS", "COINTOSS", "COIN_TOSS_BENCHMARK"}
)


class ManualApprovalRequiredError(PermissionError):
    """Raised on any attempt to swap/promote/rollback Champion without explicit owner approval."""


@dataclass(frozen=True, slots=True)
class ArenaPromotionPolicy:
    min_active_weeks: int = 6
    min_matched_trading_days: int = 30
    min_valid_trades: int = 100
    min_expectancy_r_margin: float = 0.05
    min_profit_factor: float = 1.15
    min_bootstrap_win_prob: float = 0.95
    bootstrap_samples: int = 1000
    bootstrap_seed: int = 42
    shadow_retention_days: int = 28
    early_progress_min_days: int = 20  # 4 weeks read-only progress preview
    not_enough_data_min_trades: int = 20
    not_enough_data_min_days: int = 10  # 2 weeks


@dataclass(frozen=True, slots=True)
class SlotRMetrics:
    valid_trades: int
    gap_invalidated_count: int
    active_days: int
    weeks_completed: float
    win_rate: float
    loss_rate: float
    planned_rr: float
    realized_avg_win_r: float
    realized_avg_loss_r: float
    expectancy_r: float
    profit_factor: float
    net_pnl_inr: float
    max_drawdown_pct: float
    daily_r_map: dict[str, float]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("daily_r_map", None)
        return d


@dataclass(frozen=True, slots=True)
class ArenaPromotionEvaluation:
    challenger_id: str
    status_badge: str   # READY_TO_REPLACE | TESTING | NOT_ENOUGH_DATA | BEHIND | REJECTED
    eligible: bool
    reason: str
    failed_rules: tuple[str, ...]
    matched_days: int
    weeks_completed: float
    valid_trades: int
    champion_expectancy_r: float
    challenger_expectancy_r: float
    coin_toss_expectancy_r: float
    champion_max_dd_pct: float
    challenger_max_dd_pct: float
    challenger_profit_factor: float
    bootstrap_win_prob: float | None
    bootstrap_ci_lo_r: float | None
    bootstrap_ci_hi_r: float | None
    read_only_4w_preview: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rollup_valid_entries(
    trades: Sequence[Mapping[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Roll up non-gap-invalidated trades by parent entry so partial exits never double-count."""
    gap_inv = 0
    grouped: dict[str, dict[str, Any]] = {}
    for row in trades:
        if bool(row.get("gap_invalidated", False)):
            gap_inv += 1
            continue
        pos_id = str(row.get("position_id") or f"{row.get('symbol')}:{row.get('entry_time')}")
        rec = grouped.get(pos_id)
        if rec is None:
            rec = {
                "position_id": pos_id,
                "symbol": str(row.get("symbol", "")),
                "trading_date": str(row.get("trading_date") or str(row.get("entry_time", ""))[:10]),
                "exit_time": str(row.get("exit_time") or row.get("entry_time") or ""),
                "net_pnl": 0.0,
                "risk_inr": 0.0,
                "planned_rr": float(row.get("planned_rr") or 1.50),
                "has_risk": True,
            }
            grouped[pos_id] = rec
        rec["net_pnl"] += float(row.get("net_pnl") or 0.0)
        exit_ts = str(row.get("exit_time") or "")
        if exit_ts > rec["exit_time"]:
            rec["exit_time"] = exit_ts
        r_inr = row.get("risk_inr")
        if r_inr is not None and math.isfinite(float(r_inr)) and float(r_inr) > 0.0:
            rec["risk_inr"] += float(r_inr)
        else:
            rec["has_risk"] = False

    entries = sorted(grouped.values(), key=lambda x: (x["exit_time"], x["position_id"]))
    for e in entries:
        if e["has_risk"] and e["risk_inr"] > 0.0:
            e["realized_r"] = float(e["net_pnl"]) / float(e["risk_inr"])
        else:
            e["realized_r"] = 0.0
    return entries, gap_inv


def compute_slot_r_metrics(
    trades: Sequence[Mapping[str, Any]],
    *,
    starting_equity: float = 20_000.0,
    default_planned_rr: float = 1.50,
) -> SlotRMetrics:
    """Compute entry-level realised R, profit factor, DD%, and daily R map excluding gap-invalidated fills."""
    entries, gap_inv = _rollup_valid_entries(trades)
    if not entries:
        return SlotRMetrics(
            valid_trades=0,
            gap_invalidated_count=gap_inv,
            active_days=0,
            weeks_completed=0.0,
            win_rate=0.0,
            loss_rate=0.0,
            planned_rr=float(default_planned_rr),
            realized_avg_win_r=0.0,
            realized_avg_loss_r=0.0,
            expectancy_r=0.0,
            profit_factor=0.0,
            net_pnl_inr=0.0,
            max_drawdown_pct=0.0,
            daily_r_map={},
        )

    r_vals = [float(e["realized_r"]) for e in entries]
    pnls = [float(e["net_pnl"]) for e in entries]
    wins_r = [r for r in r_vals if r > 0.0]
    losses_r = [abs(r) for r in r_vals if r < 0.0]
    n_tot = float(len(r_vals))
    win_rate = len(wins_r) / n_tot
    loss_rate = len(losses_r) / n_tot
    avg_win_r = float(np.mean(wins_r)) if wins_r else 0.0
    avg_loss_r = float(np.mean(losses_r)) if losses_r else 0.0
    exp_r = float(win_rate * avg_win_r - loss_rate * avg_loss_r)

    gross_wins = sum(p for p in pnls if p > 0.0)
    gross_losses = abs(sum(p for p in pnls if p < 0.0))
    if gross_losses > 0.0:
        pf = gross_wins / gross_losses
    elif gross_wins > 0.0:
        pf = 9999.0
    else:
        pf = 0.0

    eq = float(starting_equity) + np.cumsum(np.asarray(pnls, dtype=np.float64))
    peaks = np.maximum(float(starting_equity), np.maximum.accumulate(eq))
    dd_arr = np.where(peaks > 0.0, ((peaks - eq) / peaks) * 100.0, 0.0)
    max_dd = max(0.0, float(np.max(dd_arr))) if len(dd_arr) else 0.0

    daily_r: dict[str, float] = {}
    for e in entries:
        d = str(e["trading_date"])
        daily_r[d] = daily_r.get(d, 0.0) + float(e["realized_r"])

    planned_rr_avg = float(np.mean([float(e["planned_rr"]) for e in entries]))
    return SlotRMetrics(
        valid_trades=len(entries),
        gap_invalidated_count=gap_inv,
        active_days=len(daily_r),
        weeks_completed=round(len(daily_r) / 5.0, 2),
        win_rate=round(win_rate, 4),
        loss_rate=round(loss_rate, 4),
        planned_rr=round(planned_rr_avg, 4),
        realized_avg_win_r=round(avg_win_r, 4),
        realized_avg_loss_r=round(avg_loss_r, 4),
        expectancy_r=round(exp_r, 6),
        profit_factor=round(float(pf), 4),
        net_pnl_inr=round(float(sum(pnls)), 2),
        max_drawdown_pct=round(max_dd, 4),
        daily_r_map=daily_r,
    )


def day_clustered_paired_bootstrap_win_prob(
    champion_daily_r: Mapping[str, float],
    challenger_daily_r: Mapping[str, float],
    *,
    matched_days: Sequence[str],
    n_boot: int = 1000,
    seed: int = 42,
) -> tuple[float, float, float]:
    """Compute P(mean(challenger_daily_R - champion_daily_R) > 0) via seeded day-clustered bootstrap."""
    days = sorted(matched_days)
    n_days = len(days)
    if n_days == 0:
        return 0.0, 0.0, 0.0
    diffs = np.array(
        [float(challenger_daily_r.get(d, 0.0)) - float(champion_daily_r.get(d, 0.0)) for d in days],
        dtype=np.float64,
    )
    if n_days == 1:
        val = float(diffs[0])
        return (1.0 if val > 0.0 else 0.0), val, val

    reps = max(100, int(n_boot))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n_days, size=(reps, n_days))
    boot_means = diffs[idx].mean(axis=1)
    win_prob = float(np.mean(boot_means > 0.0))
    lo, hi = np.percentile(boot_means, [2.5, 97.5])
    return win_prob, float(lo), float(hi)


def _filter_entries_to_days(
    entries: Sequence[Mapping[str, Any]],
    day_set: set[str],
) -> list[dict[str, Any]]:
    return [dict(e) for e in entries if str(e["trading_date"]) in day_set]


def _filter_trades_to_days(
    trades: Sequence[Mapping[str, Any]],
    day_set: set[str],
) -> list[Mapping[str, Any]]:
    out: list[Mapping[str, Any]] = []
    for row in trades:
        d = str(row.get("trading_date") or str(row.get("entry_time", ""))[:10])
        if d in day_set:
            out.append(row)
    return out


def _entry_expectancy_r(entries: Sequence[Mapping[str, Any]]) -> float:
    if not entries:
        return 0.0
    return float(np.mean([float(e["realized_r"]) for e in entries]))


def record_arena_transition_in_champion_store(
    store: Any,
    *,
    from_version: str,
    to_version: str,
    approved_by: str,
    reason: str,
    experiment_id: str,
    activated_at_iso: str,
    evidence_payload: Mapping[str, Any],
    rollback_of: str | None = None,
) -> dict[str, str]:
    """Persist an approved Paper Arena Champion promotion or rollback into ChampionStore."""
    import hashlib
    import json

    from .champion import build_rollback_plan
    from .self_learning_models import ChampionRecord
    from self_learning.contracts import PromotionDecision, PromotionState

    def _sha256(obj: Mapping[str, Any]) -> str:
        raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    ev_fp = _sha256(evidence_payload)
    cand_fp = _sha256({"from": from_version, "to": to_version, "experiment_id": experiment_id})

    # Seed baseline record once if store is empty so successor parent chaining holds.
    current_ver = store.current()
    if current_ver is None:
        base_fp = _sha256({"baseline": from_version, "seed": "paper_arena_init"})
        base_decision = PromotionDecision(
            candidate_id=f"ARENA-INIT-{from_version}",
            candidate_fingerprint=base_fp,
            champion_version="__EMPTY__",
            challenger_version=from_version,
            state=PromotionState.PROMOTED,
            reasons=("Initial Paper Arena baseline champion",),
            validation_fingerprints=(base_fp,),
            approval_reference="system_init",
            created_at=activated_at_iso,
        )
        base_rec = ChampionRecord(
            model_version=from_version,
            status="PROMOTED",
            activated_at=activated_at_iso,
            experiment_id="ARENA-INIT",
            promotion_review_fingerprint=base_decision.fingerprint,
            parent_model_version=None,
        )
        store.activate(base_rec, promotion_decision=base_decision)
        current_ver = from_version

    parent_ver = current_ver
    decision = PromotionDecision(
        candidate_id=experiment_id,
        candidate_fingerprint=cand_fp,
        champion_version=parent_ver,
        challenger_version=to_version,
        state=PromotionState.PROMOTED,
        reasons=(str(reason),),
        validation_fingerprints=(ev_fp,),
        approval_reference=f"owner:{str(approved_by).strip()}",
        created_at=activated_at_iso,
    )
    record = ChampionRecord(
        model_version=to_version,
        status="PROMOTED",
        activated_at=activated_at_iso,
        experiment_id=experiment_id,
        promotion_review_fingerprint=decision.fingerprint,
        parent_model_version=parent_ver,
        rollback_of=rollback_of,
    )
    store.activate(record, promotion_decision=decision)
    out = {
        "champion_store_current": str(to_version),
        "promotion_review_fingerprint": decision.fingerprint,
    }
    if rollback_of is not None:
        plan = build_rollback_plan(
            current_model_version=parent_ver,
            previous_verified_version=to_version,
            reason=str(reason),
            promotion_review_fingerprint=decision.fingerprint,
        )
        out["rollback_plan_fingerprint"] = plan.fingerprint
    return out


def evaluate_arena_promotion(
    champion_trades: Sequence[Mapping[str, Any]],
    challenger_trades: Sequence[Mapping[str, Any]],
    coin_toss_trades: Sequence[Mapping[str, Any]] = (),
    *,
    challenger_id: str,
    is_benchmark_only: bool = False,
    starting_equity: float = 20_000.0,
    policy: ArenaPromotionPolicy | None = None,
) -> ArenaPromotionEvaluation:
    """Evaluate one Challenger slot against Champion and Coin Toss over matched trading days."""
    pol = policy or ArenaPromotionPolicy()
    cid_upper = str(challenger_id).strip().upper()

    if is_benchmark_only or cid_upper in BENCHMARK_STRATEGY_IDS:
        return ArenaPromotionEvaluation(
            challenger_id=str(challenger_id),
            status_badge="REJECTED",
            eligible=False,
            reason="BENCHMARK_NEVER_PROMOTED",
            failed_rules=("BENCHMARK_NEVER_PROMOTED",),
            matched_days=0,
            weeks_completed=0.0,
            valid_trades=0,
            champion_expectancy_r=0.0,
            challenger_expectancy_r=0.0,
            coin_toss_expectancy_r=0.0,
            champion_max_dd_pct=0.0,
            challenger_max_dd_pct=0.0,
            challenger_profit_factor=0.0,
            bootstrap_win_prob=None,
            bootstrap_ci_lo_r=None,
            bootstrap_ci_hi_r=None,
            read_only_4w_preview=False,
        )

    champ_m = compute_slot_r_metrics(champion_trades, starting_equity=starting_equity)
    chall_m = compute_slot_r_metrics(challenger_trades, starting_equity=starting_equity)
    coin_m = compute_slot_r_metrics(coin_toss_trades, starting_equity=starting_equity)

    # Match over the shared overlapping trading-day span (defaulting flat days to 0.0R)
    all_champ_days = sorted(champ_m.daily_r_map.keys())
    all_chall_days = sorted(chall_m.daily_r_map.keys())
    if all_champ_days and all_chall_days:
        overlap_start = max(all_champ_days[0], all_chall_days[0])
        overlap_end = min(all_champ_days[-1], all_chall_days[-1])
        all_known = sorted(set(all_champ_days) | set(all_chall_days) | set(coin_m.daily_r_map.keys()))
        matched_days = [d for d in all_known if overlap_start <= d <= overlap_end]
    else:
        matched_days = []

    day_set = set(matched_days)
    n_matched = len(matched_days)
    weeks_flt = round(n_matched / 5.0, 2)
    weeks_int = n_matched // 5

    champ_entries, _ = _rollup_valid_entries(champion_trades)
    chall_entries, _ = _rollup_valid_entries(challenger_trades)
    coin_entries, _ = _rollup_valid_entries(coin_toss_trades)

    champ_matched_e = _filter_entries_to_days(champ_entries, day_set)
    chall_matched_e = _filter_entries_to_days(chall_entries, day_set)
    coin_matched_e = _filter_entries_to_days(coin_entries, day_set)

    champ_eval_m = (
        compute_slot_r_metrics(_filter_trades_to_days(champion_trades, day_set), starting_equity=starting_equity)
        if matched_days
        else champ_m
    )
    chall_eval_m = (
        compute_slot_r_metrics(_filter_trades_to_days(challenger_trades, day_set), starting_equity=starting_equity)
        if matched_days
        else chall_m
    )
    coin_eval_m = (
        compute_slot_r_metrics(_filter_trades_to_days(coin_toss_trades, day_set), starting_equity=starting_equity)
        if matched_days
        else coin_m
    )

    champ_exp_r = _entry_expectancy_r(champ_matched_e) if champ_matched_e else champ_eval_m.expectancy_r
    chall_exp_r = _entry_expectancy_r(chall_matched_e) if chall_matched_e else chall_eval_m.expectancy_r
    coin_exp_r = _entry_expectancy_r(coin_matched_e) if coin_matched_e else coin_eval_m.expectancy_r
    valid_trades = len(chall_matched_e) if matched_days else chall_m.valid_trades

    has_4w_preview = n_matched >= pol.early_progress_min_days
    boot_prob: float | None = None
    ci_lo: float | None = None
    ci_hi: float | None = None
    if has_4w_preview and n_matched > 0:
        boot_prob, ci_lo, ci_hi = day_clustered_paired_bootstrap_win_prob(
            champ_eval_m.daily_r_map,
            chall_eval_m.daily_r_map,
            matched_days=matched_days,
            n_boot=pol.bootstrap_samples,
            seed=pol.bootstrap_seed,
        )

    if valid_trades < pol.not_enough_data_min_trades or n_matched < pol.not_enough_data_min_days:
        reason = f"NOT_ENOUGH_DATA (week {weeks_int} of {pol.min_active_weeks}, trades {valid_trades}/{pol.min_valid_trades})"
        return ArenaPromotionEvaluation(
            challenger_id=str(challenger_id),
            status_badge="NOT_ENOUGH_DATA",
            eligible=False,
            reason=reason,
            failed_rules=("INSUFFICIENT_DATA",),
            matched_days=n_matched,
            weeks_completed=weeks_flt,
            valid_trades=valid_trades,
            champion_expectancy_r=round(champ_exp_r, 4),
            challenger_expectancy_r=round(chall_exp_r, 4),
            coin_toss_expectancy_r=round(coin_exp_r, 4),
            champion_max_dd_pct=champ_eval_m.max_drawdown_pct,
            challenger_max_dd_pct=chall_eval_m.max_drawdown_pct,
            challenger_profit_factor=chall_eval_m.profit_factor,
            bootstrap_win_prob=(round(boot_prob, 4) if boot_prob is not None else None),
            bootstrap_ci_lo_r=(round(ci_lo, 4) if ci_lo is not None else None),
            bootstrap_ci_hi_r=(round(ci_hi, 4) if ci_hi is not None else None),
            read_only_4w_preview=has_4w_preview,
        )

    if valid_trades < pol.min_valid_trades or n_matched < pol.min_matched_trading_days:
        reason = f"TESTING (week {weeks_int} of {pol.min_active_weeks}, trades {valid_trades}/{pol.min_valid_trades})"
        return ArenaPromotionEvaluation(
            challenger_id=str(challenger_id),
            status_badge="TESTING",
            eligible=False,
            reason=reason,
            failed_rules=("MIN_6_WEEKS_OR_100_TRADES_NOT_MET",),
            matched_days=n_matched,
            weeks_completed=weeks_flt,
            valid_trades=valid_trades,
            champion_expectancy_r=round(champ_exp_r, 4),
            challenger_expectancy_r=round(chall_exp_r, 4),
            coin_toss_expectancy_r=round(coin_exp_r, 4),
            champion_max_dd_pct=champ_eval_m.max_drawdown_pct,
            challenger_max_dd_pct=chall_eval_m.max_drawdown_pct,
            challenger_profit_factor=chall_eval_m.profit_factor,
            bootstrap_win_prob=(round(boot_prob, 4) if boot_prob is not None else None),
            bootstrap_ci_lo_r=(round(ci_lo, 4) if ci_lo is not None else None),
            bootstrap_ci_hi_r=(round(ci_hi, 4) if ci_hi is not None else None),
            read_only_4w_preview=has_4w_preview,
        )

    # Full 6-week / 100-trade matched-day evaluation
    boot_prob, ci_lo, ci_hi = day_clustered_paired_bootstrap_win_prob(
        champ_eval_m.daily_r_map,
        chall_eval_m.daily_r_map,
        matched_days=matched_days,
        n_boot=pol.bootstrap_samples,
        seed=pol.bootstrap_seed,
    )

    failed: list[str] = []
    if chall_exp_r < champ_exp_r + pol.min_expectancy_r_margin - 1e-12:
        failed.append(
            f"EXPECTANCY_MARGIN_LOW({chall_exp_r:.4f}R < {champ_exp_r + pol.min_expectancy_r_margin:.4f}R)"
        )
    if chall_eval_m.max_drawdown_pct > champ_eval_m.max_drawdown_pct + 1e-12:
        failed.append(
            f"DRAWDOWN_WORSE({chall_eval_m.max_drawdown_pct:.2f}% > {champ_eval_m.max_drawdown_pct:.2f}%)"
        )
    if chall_eval_m.profit_factor < pol.min_profit_factor - 1e-12:
        failed.append(
            f"PROFIT_FACTOR_LOW({chall_eval_m.profit_factor:.3f} < {pol.min_profit_factor:.2f})"
        )
    if boot_prob < pol.min_bootstrap_win_prob - 1e-12:
        failed.append(
            f"BOOTSTRAP_WIN_PROB_LOW({boot_prob:.3f} < {pol.min_bootstrap_win_prob:.2f})"
        )
    if chall_exp_r <= coin_exp_r:
        failed.append(
            f"NOT_BEATS_COIN_TOSS({chall_exp_r:.4f}R <= {coin_exp_r:.4f}R)"
        )

    if not failed:
        return ArenaPromotionEvaluation(
            challenger_id=str(challenger_id),
            status_badge="READY_TO_REPLACE",
            eligible=True,
            reason=(
                f"Ready for owner approval: +{chall_exp_r - champ_exp_r:.3f}R vs Champion, "
                f"PF={chall_eval_m.profit_factor:.2f}, DD={chall_eval_m.max_drawdown_pct:.2f}%, "
                f"bootstrap={boot_prob * 100:.1f}%."
            ),
            failed_rules=(),
            matched_days=n_matched,
            weeks_completed=weeks_flt,
            valid_trades=valid_trades,
            champion_expectancy_r=round(champ_exp_r, 4),
            challenger_expectancy_r=round(chall_exp_r, 4),
            coin_toss_expectancy_r=round(coin_exp_r, 4),
            champion_max_dd_pct=champ_eval_m.max_drawdown_pct,
            challenger_max_dd_pct=chall_eval_m.max_drawdown_pct,
            challenger_profit_factor=chall_eval_m.profit_factor,
            bootstrap_win_prob=round(boot_prob, 4),
            bootstrap_ci_lo_r=round(ci_lo, 4),
            bootstrap_ci_hi_r=round(ci_hi, 4),
            read_only_4w_preview=True,
        )

    return ArenaPromotionEvaluation(
        challenger_id=str(challenger_id),
        status_badge="BEHIND",
        eligible=False,
        reason="Did not beat Champion: " + "; ".join(failed),
        failed_rules=tuple(failed),
        matched_days=n_matched,
        weeks_completed=weeks_flt,
        valid_trades=valid_trades,
        champion_expectancy_r=round(champ_exp_r, 4),
        challenger_expectancy_r=round(chall_exp_r, 4),
        coin_toss_expectancy_r=round(coin_exp_r, 4),
        champion_max_dd_pct=champ_eval_m.max_drawdown_pct,
        challenger_max_dd_pct=chall_eval_m.max_drawdown_pct,
        challenger_profit_factor=chall_eval_m.profit_factor,
        bootstrap_win_prob=round(boot_prob, 4),
        bootstrap_ci_lo_r=round(ci_lo, 4),
        bootstrap_ci_hi_r=round(ci_hi, 4),
        read_only_4w_preview=True,
    )
