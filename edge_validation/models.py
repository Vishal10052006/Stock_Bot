"""Immutable models and PROPOSED rule loader for Edge Gate validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import json
import logging
import math
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_EDGE_GATE_RULES_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "edge_gate_rules_v1.json"
)
DEFAULT_EDGE_GATE_V2_RULES_PATH = (
    Path(__file__).resolve().parents[1] / "config" / "edge_gate_rules_v2.json"
)

STRATEGY_ALIASES: dict[str, str] = {
    "TrendBreakoutStrategy": "BaselineStrategy_v1.0",
}


def canonical_strategy_id(strategy_id: str) -> str:
    return STRATEGY_ALIASES.get(strategy_id, strategy_id)


def equivalent_strategy_ids(strategy_id: str) -> set[str]:
    canon = canonical_strategy_id(strategy_id)
    ids = {strategy_id, canon}
    for alias, target in STRATEGY_ALIASES.items():
        if target == canon:
            ids.add(alias)
    return ids


class EdgeState(str, Enum):
    """Fail-closed Edge Gate state machine."""

    UNVALIDATED = "UNVALIDATED"
    REJECTED = "REJECTED"
    CANDIDATE = "CANDIDATE"
    VALIDATED = "VALIDATED"
    DEGRADED = "DEGRADED"
    SUSPENDED = "SUSPENDED"
    STALE = "STALE"


@dataclass(frozen=True, slots=True)
class GateRules:
    """Versioned Edge Gate thresholds (PROPOSED, not frozen)."""

    rules_version: str = "edge_gate_rules_v1"
    status: str = "PROPOSED"
    min_entries: int = 300
    min_days: int = 60
    require_ci_lower_gt_zero: bool = True
    min_profit_factor: float = 1.3
    min_positive_fold_fraction: float = 0.60
    require_beats_null: bool = True
    require_beats_shifted_placebo: bool = True
    min_wfe_pct: float = 50.0
    max_cpcv_pbo: float = 0.35
    min_dsr: float = 0.95
    max_fill_mode_ambiguity_gap_bps: float = 5.0
    ttl_days: int = 7
    degraded_expectancy_threshold: float = 0.0
    suspended_consecutive_degraded_runs: int = 3
    gating_fill_delay_bars: int = 2
    bootstrap_samples: int = 1000
    bootstrap_seed: int = 42
    null_seed: int = 42
    null_replications: int = 1000
    cost_profile: str = "navia_intraday_equity"
    slippage_tier: str = "high"
    min_expectancy_r: float | None = None
    max_drawdown_pct: float | None = None
    require_2x_slippage_positive: bool = False
    param_perturbation_pct: float = 0.0
    min_param_perturbation_pass_fraction: float | None = None
    max_single_stock_profit_share: float | None = None
    max_single_year_profit_share: float | None = None
    require_beats_coin_toss: bool = False
    coin_toss_seed: int = 42
    use_ml: bool = False

    def __post_init__(self) -> None:
        if not self.rules_version.strip():
            raise ValueError("rules_version must not be empty")
        if self.min_entries < 1 or self.min_days < 1 or self.ttl_days < 1:
            raise ValueError("min_entries, min_days, and ttl_days must be >= 1")
        if not 0.0 <= self.min_positive_fold_fraction <= 1.0:
            raise ValueError("min_positive_fold_fraction must be in [0, 1]")
        if not math.isfinite(float(self.min_profit_factor)) or self.min_profit_factor < 0.0:
            raise ValueError("min_profit_factor must be finite and >= 0")
        if not math.isfinite(float(self.degraded_expectancy_threshold)):
            raise ValueError("degraded_expectancy_threshold must be finite")
        if self.suspended_consecutive_degraded_runs < 1:
            raise ValueError("suspended_consecutive_degraded_runs must be >= 1")
        if self.bootstrap_samples < 10:
            raise ValueError("bootstrap_samples must be >= 10")
        if not 0.0 <= self.max_cpcv_pbo <= 1.0:
            raise ValueError("max_cpcv_pbo must be in [0, 1]")
        if not 0.0 <= self.min_dsr <= 1.0:
            raise ValueError("min_dsr must be in [0, 1]")
        if self.min_expectancy_r is not None and not math.isfinite(float(self.min_expectancy_r)):
            raise ValueError("min_expectancy_r must be finite")
        if self.max_drawdown_pct is not None and (not math.isfinite(float(self.max_drawdown_pct)) or self.max_drawdown_pct <= 0.0):
            raise ValueError("max_drawdown_pct must be finite and positive")
        if not math.isfinite(float(self.param_perturbation_pct)) or not 0.0 <= float(self.param_perturbation_pct) < 1.0:
            raise ValueError("param_perturbation_pct must be in [0, 1)")
        if self.min_param_perturbation_pass_fraction is not None and not 0.0 <= float(self.min_param_perturbation_pass_fraction) <= 1.0:
            raise ValueError("min_param_perturbation_pass_fraction must be in [0, 1]")
        if self.max_single_stock_profit_share is not None and not 0.0 < float(self.max_single_stock_profit_share) <= 1.0:
            raise ValueError("max_single_stock_profit_share must be in (0, 1]")
        if self.max_single_year_profit_share is not None and not 0.0 < float(self.max_single_year_profit_share) <= 1.0:
            raise ValueError("max_single_year_profit_share must be in (0, 1]")

    @classmethod
    def from_profile(cls, profile: str = "v1") -> "GateRules":
        """Load EdgeGate rules by profile identifier ('v1' or 'v2')."""
        norm = profile.strip().lower()
        if norm in {"v1", "edge_gate_rules_v1"}:
            return cls.from_json(DEFAULT_EDGE_GATE_RULES_PATH)
        if norm in {"v2", "edge_gate_rules_v2"}:
            return cls.from_json(DEFAULT_EDGE_GATE_V2_RULES_PATH)
        raise ValueError(f"Unknown EdgeGate rules profile: {profile!r}")

    @classmethod
    def from_json(cls, path: str | Path | None = None) -> "GateRules":
        target = Path(path) if path is not None else DEFAULT_EDGE_GATE_RULES_PATH
        payload = json.loads(target.read_text(encoding="utf-8"))
        t = payload["thresholds"]
        s = payload["simulation"]
        rules = cls(
            rules_version=str(payload["rules_version"]),
            status=str(payload.get("status", "PROPOSED")),
            min_entries=int(t["min_entries"]),
            min_days=int(t["min_days"]),
            require_ci_lower_gt_zero=bool(t["require_ci_lower_gt_zero"]),
            min_profit_factor=float(t.get("min_profit_factor", 1.3)),
            min_positive_fold_fraction=float(t["min_positive_fold_fraction"]),
            require_beats_null=bool(t["require_beats_null"]),
            require_beats_shifted_placebo=bool(t.get("require_beats_shifted_placebo", True)),
            min_wfe_pct=float(t.get("min_wfe_pct", 50.0)),
            max_cpcv_pbo=float(t.get("max_cpcv_pbo", 0.35)),
            min_dsr=float(t.get("min_dsr", 0.95)),
            max_fill_mode_ambiguity_gap_bps=float(t.get("max_fill_mode_ambiguity_gap_bps", 5.0)),
            ttl_days=int(t["ttl_days"]),
            degraded_expectancy_threshold=float(t["degraded_expectancy_threshold"]),
            suspended_consecutive_degraded_runs=int(t["suspended_consecutive_degraded_runs"]),
            bootstrap_samples=int(s["bootstrap_samples"]),
            bootstrap_seed=int(s["bootstrap_seed"]),
            null_seed=int(s["null_seed"]),
            null_replications=int(s.get("null_replications", 1000)),
            cost_profile=str(s.get("cost_profile", "navia_intraday_equity")),
            slippage_tier=str(s.get("slippage_tier", "high")),
            gating_fill_delay_bars=int(t.get("gating_fill_delay_bars", 2)),
            min_expectancy_r=(float(t["min_expectancy_r"]) if t.get("min_expectancy_r") is not None else None),
            max_drawdown_pct=(float(t["max_drawdown_pct"]) if t.get("max_drawdown_pct") is not None else None),
            require_2x_slippage_positive=bool(t.get("require_2x_slippage_positive", False)),
            param_perturbation_pct=float(t.get("param_perturbation_pct", 0.0)),
            min_param_perturbation_pass_fraction=(
                float(t["min_param_perturbation_pass_fraction"])
                if t.get("min_param_perturbation_pass_fraction") is not None
                else None
            ),
            max_single_stock_profit_share=(
                float(t["max_single_stock_profit_share"])
                if t.get("max_single_stock_profit_share") is not None
                else None
            ),
            max_single_year_profit_share=(
                float(t["max_single_year_profit_share"])
                if t.get("max_single_year_profit_share") is not None
                else None
            ),
            require_beats_coin_toss=bool(t.get("require_beats_coin_toss", False)),
            coin_toss_seed=int(s.get("coin_toss_seed", s.get("null_seed", 42))),
            use_ml=bool(t.get("use_ml", False)),
        )
        logger.info(
            "Loaded EdgeGate rules version=%s status=%s from %s",
            rules.rules_version,
            rules.status,
            target,
        )
        return rules


@dataclass(frozen=True, slots=True)
class ValidationRun:
    """Immutable record of one continuous validation evaluation."""

    run_id: str
    strategy_id: str
    policy_version: str
    fingerprint: str
    created_at: str
    data_as_of: str
    entries: int
    days: int
    net_expectancy_per_entry: float
    ci_lower: float
    ci_upper: float
    positive_fold_fraction: float
    fold_count: int
    null_mean_expectancy: float
    beats_null: bool
    gross_pnl: float
    total_fees: float
    total_slippage: float
    net_pnl: float
    fill_timing_mode: str
    fill_delay_bars: int
    rules_version: str
    forward_shadow_passed: bool = False
    calendar_ok: bool = True
    error: str | None = None
    null_status: str | None = None
    null_replications: int = 1
    null_percentiles: dict[str, float] = field(default_factory=dict)
    strategy_null_percentile: float | None = None
    null_p_value: float | None = None
    sizing_policy: str | None = None
    hypothesis_id: str | None = None
    experiment_family: str = "ohlcv_v1"
    profit_factor: float | None = None
    net_expectancy_bps: float | None = None
    ci_lower_bps: float | None = None
    ci_upper_bps: float | None = None
    intrabar_order: str = "STOP_FIRST"
    ambiguous_bar_count: int = 0
    ambiguous_bar_rate: float = 0.0
    target_first_net_expectancy_bps: float | None = None
    fill_mode_expectancy_gap_bps: float | None = None
    ambiguity_warning: bool = False
    shifted_placebo_expectancy_bps: float | None = None
    beats_shifted_placebo: bool | None = None
    wfe_pct: float | None = None
    wfa_passed: bool | None = None
    cpcv_pbo: float | None = None
    cpcv_mean_oos_sharpe: float | None = None
    dsr: float | None = None
    sr_daily_unannualized: float | None = None
    cost_profile: str | None = None
    slippage_source: str | None = None
    planned_rr: float | None = None
    realized_avg_win_r: float | None = None
    realized_avg_loss_r: float | None = None
    expectancy_r: float | None = None
    max_drawdown_pct: float | None = None
    stress_2x_net_expectancy_bps: float | None = None
    stress_2x_expectancy_r: float | None = None
    param_perturbation_pass_fraction: float | None = None
    param_perturbation_details: tuple[dict[str, Any], ...] = ()
    max_stock_profit_share: float | None = None
    max_year_profit_share: float | None = None
    universe_symbol_count: int = 0
    coin_toss_expectancy_bps: float | None = None
    coin_toss_expectancy_r: float | None = None
    beats_coin_toss: bool | None = None
    is_benchmark_only: bool = False

    def __post_init__(self) -> None:
        if self.null_status is None:
            object.__setattr__(
                self,
                "null_status",
                "beats_null" if self.beats_null else "NOT_BEATS_NULL",
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "strategy_id": self.strategy_id,
            "policy_version": self.policy_version,
            "fingerprint": self.fingerprint,
            "created_at": self.created_at,
            "data_as_of": self.data_as_of,
            "entries": self.entries,
            "days": self.days,
            "net_expectancy_per_entry": self.net_expectancy_per_entry,
            "ci_lower": self.ci_lower,
            "ci_upper": self.ci_upper,
            "positive_fold_fraction": self.positive_fold_fraction,
            "fold_count": self.fold_count,
            "null_mean_expectancy": self.null_mean_expectancy,
            "beats_null": self.beats_null,
            "gross_pnl": self.gross_pnl,
            "total_fees": self.total_fees,
            "total_slippage": self.total_slippage,
            "net_pnl": self.net_pnl,
            "fill_timing_mode": self.fill_timing_mode,
            "fill_delay_bars": self.fill_delay_bars,
            "rules_version": self.rules_version,
            "forward_shadow_passed": self.forward_shadow_passed,
            "calendar_ok": self.calendar_ok,
            "error": self.error,
            "null_status": self.null_status,
            "null_replications": self.null_replications,
            "null_percentiles": dict(self.null_percentiles),
            "strategy_null_percentile": self.strategy_null_percentile,
            "null_p_value": self.null_p_value,
            "sizing_policy": self.sizing_policy,
            "hypothesis_id": self.hypothesis_id,
            "experiment_family": self.experiment_family,
            "profit_factor": self.profit_factor,
            "net_expectancy_bps": self.net_expectancy_bps,
            "ci_lower_bps": self.ci_lower_bps,
            "ci_upper_bps": self.ci_upper_bps,
            "intrabar_order": self.intrabar_order,
            "ambiguous_bar_count": self.ambiguous_bar_count,
            "ambiguous_bar_rate": self.ambiguous_bar_rate,
            "target_first_net_expectancy_bps": self.target_first_net_expectancy_bps,
            "fill_mode_expectancy_gap_bps": self.fill_mode_expectancy_gap_bps,
            "ambiguity_warning": self.ambiguity_warning,
            "shifted_placebo_expectancy_bps": self.shifted_placebo_expectancy_bps,
            "beats_shifted_placebo": self.beats_shifted_placebo,
            "wfe_pct": self.wfe_pct,
            "wfa_passed": self.wfa_passed,
            "cpcv_pbo": self.cpcv_pbo,
            "cpcv_mean_oos_sharpe": self.cpcv_mean_oos_sharpe,
            "dsr": self.dsr,
            "sr_daily_unannualized": self.sr_daily_unannualized,
            "cost_profile": self.cost_profile,
            "slippage_source": self.slippage_source,
            "planned_rr": self.planned_rr,
            "realized_avg_win_r": self.realized_avg_win_r,
            "realized_avg_loss_r": self.realized_avg_loss_r,
            "expectancy_r": self.expectancy_r,
            "max_drawdown_pct": self.max_drawdown_pct,
            "stress_2x_net_expectancy_bps": self.stress_2x_net_expectancy_bps,
            "stress_2x_expectancy_r": self.stress_2x_expectancy_r,
            "param_perturbation_pass_fraction": self.param_perturbation_pass_fraction,
            "param_perturbation_details": list(self.param_perturbation_details),
            "max_stock_profit_share": self.max_stock_profit_share,
            "max_year_profit_share": self.max_year_profit_share,
            "universe_symbol_count": self.universe_symbol_count,
            "coin_toss_expectancy_bps": self.coin_toss_expectancy_bps,
            "coin_toss_expectancy_r": self.coin_toss_expectancy_r,
            "beats_coin_toss": self.beats_coin_toss,
            "is_benchmark_only": self.is_benchmark_only,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ValidationRun":
        return cls(
            run_id=str(data["run_id"]),
            strategy_id=str(data["strategy_id"]),
            policy_version=str(data["policy_version"]),
            fingerprint=str(data["fingerprint"]),
            created_at=str(data["created_at"]),
            data_as_of=str(data["data_as_of"]),
            entries=int(data["entries"]),
            days=int(data["days"]),
            net_expectancy_per_entry=float(data["net_expectancy_per_entry"]),
            ci_lower=float(data["ci_lower"]),
            ci_upper=float(data["ci_upper"]),
            positive_fold_fraction=float(data["positive_fold_fraction"]),
            fold_count=int(data["fold_count"]),
            null_mean_expectancy=float(data["null_mean_expectancy"]),
            beats_null=bool(data["beats_null"]),
            gross_pnl=float(data["gross_pnl"]),
            total_fees=float(data["total_fees"]),
            total_slippage=float(data["total_slippage"]),
            net_pnl=float(data["net_pnl"]),
            fill_timing_mode=str(data["fill_timing_mode"]),
            fill_delay_bars=int(data["fill_delay_bars"]),
            rules_version=str(data["rules_version"]),
            forward_shadow_passed=bool(data.get("forward_shadow_passed", False)),
            calendar_ok=bool(data.get("calendar_ok", True)),
            error=data.get("error"),
            null_status=str(
                data.get("null_status")
                or ("beats_null" if bool(data.get("beats_null")) else "NOT_BEATS_NULL")
            ),
            null_replications=int(data.get("null_replications", 1)),
            null_percentiles=dict(data.get("null_percentiles") or {}),
            strategy_null_percentile=data.get("strategy_null_percentile"),
            null_p_value=data.get("null_p_value"),
            sizing_policy=data.get("sizing_policy"),
            hypothesis_id=data.get("hypothesis_id"),
            experiment_family=str(data.get("experiment_family", "ohlcv_v1")),
            profit_factor=data.get("profit_factor"),
            net_expectancy_bps=data.get("net_expectancy_bps"),
            ci_lower_bps=data.get("ci_lower_bps"),
            ci_upper_bps=data.get("ci_upper_bps"),
            intrabar_order=str(data.get("intrabar_order", "STOP_FIRST")),
            ambiguous_bar_count=int(data.get("ambiguous_bar_count", 0)),
            ambiguous_bar_rate=float(data.get("ambiguous_bar_rate", 0.0)),
            target_first_net_expectancy_bps=data.get("target_first_net_expectancy_bps"),
            fill_mode_expectancy_gap_bps=data.get("fill_mode_expectancy_gap_bps"),
            ambiguity_warning=bool(data.get("ambiguity_warning", False)),
            shifted_placebo_expectancy_bps=data.get("shifted_placebo_expectancy_bps"),
            beats_shifted_placebo=data.get("beats_shifted_placebo"),
            wfe_pct=data.get("wfe_pct"),
            wfa_passed=data.get("wfa_passed"),
            cpcv_pbo=data.get("cpcv_pbo"),
            cpcv_mean_oos_sharpe=data.get("cpcv_mean_oos_sharpe"),
            dsr=data.get("dsr"),
            sr_daily_unannualized=data.get("sr_daily_unannualized"),
            cost_profile=data.get("cost_profile"),
            slippage_source=data.get("slippage_source"),
            planned_rr=data.get("planned_rr"),
            realized_avg_win_r=data.get("realized_avg_win_r"),
            realized_avg_loss_r=data.get("realized_avg_loss_r"),
            expectancy_r=data.get("expectancy_r"),
            max_drawdown_pct=data.get("max_drawdown_pct"),
            stress_2x_net_expectancy_bps=data.get("stress_2x_net_expectancy_bps"),
            stress_2x_expectancy_r=data.get("stress_2x_expectancy_r"),
            param_perturbation_pass_fraction=data.get("param_perturbation_pass_fraction"),
            param_perturbation_details=tuple(data.get("param_perturbation_details") or ()),
            max_stock_profit_share=data.get("max_stock_profit_share"),
            max_year_profit_share=data.get("max_year_profit_share"),
            universe_symbol_count=int(data.get("universe_symbol_count", 0)),
            coin_toss_expectancy_bps=data.get("coin_toss_expectancy_bps"),
            coin_toss_expectancy_r=data.get("coin_toss_expectancy_r"),
            beats_coin_toss=data.get("beats_coin_toss"),
            is_benchmark_only=bool(data.get("is_benchmark_only", False)),
        )


@dataclass(frozen=True, slots=True)
class EdgeStatus:
    """Current Edge Gate status for a strategy + policy version."""

    strategy_id: str
    policy_version: str
    state: EdgeState
    run_id: str | None = None
    valid_as_of: str | None = None
    fingerprint: str | None = None
    rules_version: str = "edge_gate_rules_v1"
    reason: str = "No validation run recorded."

    @property
    def decision(self) -> str:
        """Return canonical ACCEPTED / REJECTED verdict."""
        return "ACCEPTED" if self.state in {EdgeState.CANDIDATE, EdgeState.VALIDATED} else "REJECTED"

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_id": self.strategy_id,
            "policy_version": self.policy_version,
            "state": self.state.value,
            "decision": self.decision,
            "run_id": self.run_id,
            "valid_as_of": self.valid_as_of,
            "fingerprint": self.fingerprint,
            "rules_version": self.rules_version,
            "reason": self.reason,
        }
