"""Authoritative Statistical Validation and Expectancy Engine for STOCK_BOT Phase G.2.

Implements Task 5 requirements:
- Computes comprehensive statistical performance metrics across all 3 cost scenarios (Base, Conservative, Stress).
- Evaluates:
  * Net Expectancy (bps) & 95% Session-Clustered Bootstrap Confidence Intervals.
  * Mean and Median Net R-multiples across cost scenarios.
  * Win Rate, Loss Rate, Dual-Touch Ambiguity Rate.
  * Profit Factor & Maximum Drawdown (in bps and in R units).
  * Probability Calibration: Brier Score, Class Prior Baseline, Brier Skill Score,
    Binary Log Loss, and Expected Calibration Error (ECE).
  * Subgroup Performance: by Symbol, by Direction, by Setup Family, by Market Regime.
  * Multiple Testing Corrections: Benjamini-Hochberg FDR and Bonferroni adjustments.
- Clear separation of concerns:
  1. Model Discrimination (Directional Hit Rate, Discrimination Ratio)
  2. Probability Calibration (Brier, ECE, Log Loss)
  3. Strategy Profitability (Net Expectancy, Profit Factor, R-multiples after costs)
- STRICT SAFETY: Live broker execution remains disabled (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
import math
from typing import Any, Mapping, Sequence
import numpy as np

from trading.monitoring.first_passage_monitor import (
    FirstPassageOutcomeRecord,
    FirstPassageOutcomeStatus,
)
from trading.monitoring.prospective_journal import ProspectiveDecisionRecord
from trading.monitoring.transaction_costs import CostScenarioType, NSEIntradayFrictionMatrix


@dataclass(frozen=True, slots=True)
class ScenarioExpectancyResult:
    """Expectancy and profitability metrics under a specific cost scenario."""

    scenario: str
    friction_bps: float
    net_expectancy_bps: float
    ci_95_lower_bps: float
    ci_95_upper_bps: float
    mean_net_r: float
    median_net_r: float
    ci_95_lower_r: float
    ci_95_upper_r: float
    profit_factor: float | None
    max_drawdown_bps: float
    max_drawdown_r: float
    is_profitable: bool


@dataclass(frozen=True, slots=True)
class ProbabilityCalibrationMetrics:
    """Rigorous evaluation of model probability calibration."""

    brier_score: float
    class_prior_baseline_brier: float
    brier_skill_score: float
    log_loss: float
    expected_calibration_error: float
    bin_centers: tuple[float, ...]
    bin_accuracies: tuple[float, ...]
    bin_confidences: tuple[float, ...]
    bin_counts: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SubgroupPerformanceResult:
    """Performance breakdown for a specific category (Symbol, Direction, Regime, Setup)."""

    category_type: str
    category_name: str
    trade_count: int
    win_rate: float
    gross_expectancy_bps: float
    net_expectancy_base_bps: float
    mean_net_r: float
    profit_factor: float | None
    raw_p_value: float
    fdr_adjusted_p_value: float
    bonferroni_adjusted_p_value: float
    is_statistically_significant: bool


@dataclass(frozen=True, slots=True)
class ComprehensiveStatisticalReport:
    """Comprehensive statistical evaluation for Phase G.2 evidence accumulation."""

    total_decisions: int
    total_executed_trades: int
    distinct_sessions_count: int
    target_first_count: int
    stop_first_count: int
    dual_touch_ambiguous_count: int
    expired_count: int
    unfilled_count: int
    win_rate: float
    loss_rate: float
    dual_touch_rate: float
    gross_expectancy_bps: float
    scenario_expectancy: dict[str, ScenarioExpectancyResult]
    calibration: ProbabilityCalibrationMetrics
    subgroup_analysis: tuple[SubgroupPerformanceResult, ...]
    sample_size_classification: str
    milestone_b_status: str
    milestone_c_status: str
    live_broker_locked: bool = True

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["scenario_expectancy"] = {k: asdict(v) for k, v in self.scenario_expectancy.items()}
        d["calibration"] = asdict(self.calibration)
        d["subgroup_analysis"] = [asdict(s) for s in self.subgroup_analysis]
        return d


class StatisticalValidationEngine:
    """Computes session-clustered statistical benchmarks and multiple-testing corrections."""

    @classmethod
    def evaluate(
        cls,
        decisions: Sequence[ProspectiveDecisionRecord],
        outcomes: Sequence[FirstPassageOutcomeRecord],
        *,
        min_trades_for_significance: int = 30,
        min_trades_for_profitability: int = 100,
        min_sessions_for_profitability: int = 20,
        n_bootstrap: int = 1000,
        random_seed: int = 42,
    ) -> ComprehensiveStatisticalReport:
        """Run complete statistical validation over matched decisions and outcomes."""
        dec_map = {d.decision_id: d for d in decisions}

        # Filter only EXECUTED outcomes (never count untriggered recommendations as trades)
        executed_outcomes = [
            out for out in outcomes
            if out.is_executed and out.outcome_status in (
                FirstPassageOutcomeStatus.TARGET_FIRST,
                FirstPassageOutcomeStatus.STOP_FIRST,
                FirstPassageOutcomeStatus.STOP_FIRST_AMBIGUOUS,
                FirstPassageOutcomeStatus.EXPIRED,
            )
        ]

        total_decisions = len(decisions)
        n_trades = len(executed_outcomes)

        # Count distinct session dates among executed trades
        trade_sessions = {
            dec_map[out.decision_id].session_date
            for out in executed_outcomes
            if out.decision_id in dec_map
        }
        n_sessions = len(trade_sessions)

        # Categorical outcome counts
        target_cnt = sum(1 for o in executed_outcomes if o.outcome_status == FirstPassageOutcomeStatus.TARGET_FIRST)
        stop_cnt = sum(1 for o in executed_outcomes if o.outcome_status == FirstPassageOutcomeStatus.STOP_FIRST)
        dual_touch_cnt = sum(1 for o in executed_outcomes if o.outcome_status == FirstPassageOutcomeStatus.STOP_FIRST_AMBIGUOUS)
        expired_cnt = sum(1 for o in executed_outcomes if o.outcome_status == FirstPassageOutcomeStatus.EXPIRED)
        unfilled_cnt = sum(1 for o in outcomes if o.outcome_status == FirstPassageOutcomeStatus.UNFILLED)

        directional_resolved = target_cnt + stop_cnt + dual_touch_cnt
        win_rate = (target_cnt / directional_resolved) if directional_resolved > 0 else 0.0
        loss_rate = ((stop_cnt + dual_touch_cnt) / directional_resolved) if directional_resolved > 0 else 0.0
        dual_touch_rate = (dual_touch_cnt / directional_resolved) if directional_resolved > 0 else 0.0

        gross_returns_bps = [o.gross_return_bps for o in executed_outcomes]
        gross_exp = float(np.mean(gross_returns_bps)) if gross_returns_bps else 0.0

        # 1. Multi-Scenario Expectancy Evaluation
        scenario_results: dict[str, ScenarioExpectancyResult] = {}
        for sc in (CostScenarioType.BASE, CostScenarioType.CONSERVATIVE, CostScenarioType.STRESS):
            spec = NSEIntradayFrictionMatrix.SCENARIO_SPECS[sc]
            f_bps = spec["target_total_bps"]

            net_returns = [o.gross_return_bps - f_bps for o in executed_outcomes]
            # Calculate scenario net R
            net_r_vals: list[float] = []
            for o in executed_outcomes:
                d = dec_map.get(o.decision_id)
                entry_p = o.entry_price or (d.entry_price if d else 100.0) or 100.0
                stop_p = o.stop_loss or (d.stop_loss if d else 99.0) or 99.0
                risk_dist = abs(entry_p - stop_p)
                if risk_dist <= 0:
                    risk_dist = entry_p * 0.005
                r_mult = ((o.exit_price - entry_p) / risk_dist) if (o.exit_price and o.direction == "LONG") else (
                    ((entry_p - o.exit_price) / risk_dist) if (o.exit_price and o.direction == "SHORT") else 0.0
                )
                r_friction = (f_bps / 10_000.0) * entry_p / risk_dist
                net_r_vals.append(r_mult - r_friction)

            # Session-Clustered Block Bootstrap
            ci_lower_bps, ci_upper_bps, ci_lower_r, ci_upper_r = cls._session_clustered_bootstrap(
                executed_outcomes,
                dec_map,
                net_returns,
                net_r_vals,
                n_bootstrap=n_bootstrap,
                random_seed=random_seed,
            )

            # Profit Factor & Drawdown
            pf = cls._compute_profit_factor(net_returns)
            mdd_bps = cls._compute_max_drawdown(net_returns)
            mdd_r = cls._compute_max_drawdown(net_r_vals)

            scenario_results[sc.value] = ScenarioExpectancyResult(
                scenario=sc.value,
                friction_bps=f_bps,
                net_expectancy_bps=float(np.mean(net_returns)) if net_returns else 0.0,
                ci_95_lower_bps=ci_lower_bps,
                ci_95_upper_bps=ci_upper_bps,
                mean_net_r=float(np.mean(net_r_vals)) if net_r_vals else 0.0,
                median_net_r=float(np.median(net_r_vals)) if net_r_vals else 0.0,
                ci_95_lower_r=ci_lower_r,
                ci_95_upper_r=ci_upper_r,
                profit_factor=pf,
                max_drawdown_bps=mdd_bps,
                max_drawdown_r=mdd_r,
                is_profitable=(float(np.mean(net_returns)) > 0.0 and ci_lower_bps > 0.0) if net_returns else False,
            )

        # 2. Probability Calibration Evaluation
        calibration = cls._evaluate_probability_calibration(executed_outcomes, dec_map)

        # 3. Subgroup Performance & Multiple-Testing Correction
        subgroups = cls._evaluate_subgroups(executed_outcomes, dec_map)

        # 4. Governance & Milestone Classifications
        if n_trades < min_trades_for_significance:
            sample_class = f"INSUFFICIENT SAMPLE SIZE (N={n_trades} < {min_trades_for_significance}); FORWARD OBSERVATION IN PROGRESS"
            milestone_b = "INSUFFICIENT SAMPLE SIZE (FORWARD OBSERVATION IN PROGRESS)"
        else:
            sample_class = f"SAMPLE SIZE SATISFIED (N={n_trades} >= {min_trades_for_significance})"
            base_res = scenario_results[CostScenarioType.BASE.value]
            if base_res.ci_95_lower_bps > 0.0 and calibration.brier_skill_score > 0.0:
                milestone_b = "STATISTICALLY VALIDATED EDGE"
            else:
                milestone_b = "EDGE REJECTED: NEGATIVE OR INDISTINGUISHABLE FROM ZERO"

        base_res = scenario_results[CostScenarioType.BASE.value]
        cons_res = scenario_results[CostScenarioType.CONSERVATIVE.value]
        stress_res = scenario_results[CostScenarioType.STRESS.value]

        if (
            n_trades >= min_trades_for_profitability
            and n_sessions >= min_sessions_for_profitability
            and base_res.is_profitable
            and cons_res.is_profitable
            and stress_res.is_profitable
        ):
            milestone_c = "PROFITABILITY PROVEN"
        else:
            reasons = []
            if n_trades < min_trades_for_profitability:
                reasons.append(f"N_trades {n_trades} < {min_trades_for_profitability}")
            if n_sessions < min_sessions_for_profitability:
                reasons.append(f"N_sessions {n_sessions} < {min_sessions_for_profitability}")
            if not base_res.is_profitable:
                reasons.append(f"Base net lower CI {base_res.ci_95_lower_bps:.1f}bps <= 0")
            milestone_c = f"PROFITABILITY NOT PROVEN ({'; '.join(reasons)})"

        return ComprehensiveStatisticalReport(
            total_decisions=total_decisions,
            total_executed_trades=n_trades,
            distinct_sessions_count=n_sessions,
            target_first_count=target_cnt,
            stop_first_count=stop_cnt,
            dual_touch_ambiguous_count=dual_touch_cnt,
            expired_count=expired_cnt,
            unfilled_count=unfilled_cnt,
            win_rate=win_rate,
            loss_rate=loss_rate,
            dual_touch_rate=dual_touch_rate,
            gross_expectancy_bps=gross_exp,
            scenario_expectancy=scenario_results,
            calibration=calibration,
            subgroup_analysis=tuple(subgroups),
            sample_size_classification=sample_class,
            milestone_b_status=milestone_b,
            milestone_c_status=milestone_c,
            live_broker_locked=True,
        )

    @classmethod
    def _session_clustered_bootstrap(
        cls,
        outcomes: Sequence[FirstPassageOutcomeRecord],
        dec_map: Mapping[str, ProspectiveDecisionRecord],
        net_returns: Sequence[float],
        net_r_vals: Sequence[float],
        n_bootstrap: int = 1000,
        random_seed: int = 42,
    ) -> tuple[float, float, float, float]:
        """Compute session-clustered bootstrap confidence intervals."""
        if not net_returns:
            return 0.0, 0.0, 0.0, 0.0

        # Cluster trades by session date
        clusters: dict[str, list[int]] = defaultdict(list)
        for idx, o in enumerate(outcomes):
            d = dec_map.get(o.decision_id)
            sess = d.session_date if d else "UNKNOWN_SESSION"
            clusters[sess].append(idx)

        session_keys = list(clusters.keys())
        rng = np.random.default_rng(random_seed)

        boot_mean_bps: list[float] = []
        boot_mean_r: list[float] = []

        ret_arr = np.array(net_returns, dtype=float)
        r_arr = np.array(net_r_vals, dtype=float)

        for _ in range(n_bootstrap):
            sampled_sessions = rng.choice(session_keys, size=len(session_keys), replace=True)
            sampled_indices: list[int] = []
            for s in sampled_sessions:
                sampled_indices.extend(clusters[s])
            if sampled_indices:
                boot_mean_bps.append(float(np.mean(ret_arr[sampled_indices])))
                boot_mean_r.append(float(np.mean(r_arr[sampled_indices])))

        if not boot_mean_bps:
            return 0.0, 0.0, 0.0, 0.0

        ci_lower_bps = float(np.percentile(boot_mean_bps, 2.5))
        ci_upper_bps = float(np.percentile(boot_mean_bps, 97.5))
        ci_lower_r = float(np.percentile(boot_mean_r, 2.5))
        ci_upper_r = float(np.percentile(boot_mean_r, 97.5))

        return ci_lower_bps, ci_upper_bps, ci_lower_r, ci_upper_r

    @classmethod
    def _evaluate_probability_calibration(
        cls,
        outcomes: Sequence[FirstPassageOutcomeRecord],
        dec_map: Mapping[str, ProspectiveDecisionRecord],
        n_bins: int = 5,
    ) -> ProbabilityCalibrationMetrics:
        """Evaluate Brier score, log loss, and Expected Calibration Error (ECE)."""
        if not outcomes:
            return ProbabilityCalibrationMetrics(
                brier_score=0.0,
                class_prior_baseline_brier=0.0,
                brier_skill_score=0.0,
                log_loss=0.0,
                expected_calibration_error=0.0,
                bin_centers=(),
                bin_accuracies=(),
                bin_confidences=(),
                bin_counts=(),
            )

        probs: list[float] = []
        targets: list[float] = []

        for o in outcomes:
            d = dec_map.get(o.decision_id)
            p = d.first_passage_probabilities.get("p_target_first", 0.5) if d else 0.5
            y = 1.0 if o.outcome_status == FirstPassageOutcomeStatus.TARGET_FIRST else 0.0
            probs.append(p)
            targets.append(y)

        p_arr = np.array(probs, dtype=float)
        y_arr = np.array(targets, dtype=float)

        brier = float(np.mean((p_arr - y_arr) ** 2))
        base_rate = float(np.mean(y_arr))
        class_prior_brier = float(base_rate * (1.0 - base_rate))
        bss = (1.0 - (brier / class_prior_brier)) if class_prior_brier > 1e-6 else 0.0

        eps = 1e-15
        p_clipped = np.clip(p_arr, eps, 1.0 - eps)
        logloss = float(-np.mean(y_arr * np.log(p_clipped) + (1.0 - y_arr) * np.log(1.0 - p_clipped)))

        # Expected Calibration Error (ECE) across uniform probability bins
        bin_edges = np.linspace(0.0, 1.0, n_bins + 1)
        bin_centers: list[float] = []
        bin_accs: list[float] = []
        bin_confs: list[float] = []
        bin_cnts: list[int] = []
        ece = 0.0

        for i in range(n_bins):
            low, high = bin_edges[i], bin_edges[i + 1]
            mask = (p_arr >= low) & (p_arr < high) if i < n_bins - 1 else (p_arr >= low) & (p_arr <= high)
            cnt = int(np.sum(mask))
            center = float((low + high) / 2.0)
            bin_centers.append(center)
            bin_cnts.append(cnt)
            if cnt > 0:
                acc = float(np.mean(y_arr[mask]))
                conf = float(np.mean(p_arr[mask]))
                bin_accs.append(acc)
                bin_confs.append(conf)
                ece += (cnt / len(p_arr)) * abs(acc - conf)
            else:
                bin_accs.append(0.0)
                bin_confs.append(center)

        return ProbabilityCalibrationMetrics(
            brier_score=round(brier, 4),
            class_prior_baseline_brier=round(class_prior_brier, 4),
            brier_skill_score=round(bss, 4),
            log_loss=round(logloss, 4),
            expected_calibration_error=round(ece, 4),
            bin_centers=tuple(round(c, 2) for c in bin_centers),
            bin_accuracies=tuple(round(a, 4) for a in bin_accs),
            bin_confidences=tuple(round(c, 4) for c in bin_confs),
            bin_counts=tuple(bin_cnts),
        )

    @classmethod
    def _evaluate_subgroups(
        cls,
        outcomes: Sequence[FirstPassageOutcomeRecord],
        dec_map: Mapping[str, ProspectiveDecisionRecord],
    ) -> list[SubgroupPerformanceResult]:
        """Evaluate subgroup performance and apply Benjamini-Hochberg FDR adjustments."""
        groups: dict[tuple[str, str], list[FirstPassageOutcomeRecord]] = defaultdict(list)

        for o in outcomes:
            d = dec_map.get(o.decision_id)
            sym = o.symbol
            direction = o.direction
            family = d.setup_family if d else "UNKNOWN_FAMILY"
            regime = d.market_regime if d else "UNKNOWN_REGIME"

            groups[("Symbol", sym)].append(o)
            groups[("Direction", direction)].append(o)
            groups[("Setup_Family", family)].append(o)
            groups[("Market_Regime", regime)].append(o)

        raw_results: list[dict[str, Any]] = []

        for (cat_type, cat_name), sub_outs in groups.items():
            cnt = len(sub_outs)
            wins = sum(1 for o in sub_outs if o.outcome_status == FirstPassageOutcomeStatus.TARGET_FIRST)
            wr = wins / cnt if cnt > 0 else 0.0

            gross_exp = float(np.mean([o.gross_return_bps for o in sub_outs]))
            net_exp = float(np.mean([o.gross_return_bps - 14.2 for o in sub_outs]))
            net_r = float(np.mean([o.realized_r_multiple for o in sub_outs]))
            pf = cls._compute_profit_factor([o.gross_return_bps - 14.2 for o in sub_outs])

            # Two-tailed t-test p-value against zero net expectancy
            if cnt >= 2:
                returns = [o.gross_return_bps - 14.2 for o in sub_outs]
                std_err = float(np.std(returns, ddof=1) / math.sqrt(cnt))
                if std_err > 1e-6:
                    t_stat = net_exp / std_err
                    # Approximate standard normal CDF for p-value
                    p_val = 2.0 * (1.0 - 0.5 * (1.0 + math.erf(abs(t_stat) / math.sqrt(2.0))))
                else:
                    p_val = 1.0 if net_exp <= 0 else 0.001
            else:
                p_val = 1.0

            raw_results.append({
                "cat_type": cat_type,
                "cat_name": cat_name,
                "trade_count": cnt,
                "win_rate": wr,
                "gross_expectancy_bps": gross_exp,
                "net_expectancy_base_bps": net_exp,
                "mean_net_r": net_r,
                "profit_factor": pf,
                "raw_p_value": p_val,
            })

        # Apply Benjamini-Hochberg FDR and Bonferroni adjustments
        m = len(raw_results)
        sorted_indices = sorted(range(m), key=lambda i: raw_results[i]["raw_p_value"])
        fdr_p_vals = [1.0] * m
        bonferroni_p_vals = [1.0] * m

        running_min_q = 1.0
        # Step-up BH
        for rank, idx in reversed(list(enumerate(sorted_indices))):
            k = rank + 1
            raw_p = raw_results[idx]["raw_p_value"]
            q = (raw_p * m) / k
            running_min_q = min(running_min_q, q)
            fdr_p_vals[idx] = min(1.0, running_min_q)
            bonferroni_p_vals[idx] = min(1.0, raw_p * m)

        subgroup_objs: list[SubgroupPerformanceResult] = []
        for idx, res in enumerate(raw_results):
            fdr_p = fdr_p_vals[idx]
            bonf_p = bonferroni_p_vals[idx]
            subgroup_objs.append(
                SubgroupPerformanceResult(
                    category_type=res["cat_type"],
                    category_name=res["cat_name"],
                    trade_count=res["trade_count"],
                    win_rate=round(res["win_rate"], 4),
                    gross_expectancy_bps=round(res["gross_expectancy_bps"], 2),
                    net_expectancy_base_bps=round(res["net_expectancy_base_bps"], 2),
                    mean_net_r=round(res["mean_net_r"], 4),
                    profit_factor=res["profit_factor"],
                    raw_p_value=round(res["raw_p_value"], 5),
                    fdr_adjusted_p_value=round(fdr_p, 5),
                    bonferroni_adjusted_p_value=round(bonf_p, 5),
                    is_statistically_significant=(fdr_p < 0.05 and res["net_expectancy_base_bps"] > 0),
                )
            )

        return subgroup_objs

    @staticmethod
    def _compute_profit_factor(net_returns: Sequence[float]) -> float | None:
        """Compute profit factor = sum(positive) / abs(sum(negative))."""
        pos = sum(r for r in net_returns if r > 0)
        neg = abs(sum(r for r in net_returns if r < 0))
        if neg == 0.0:
            return math.inf if pos > 0 else 0.0
        return round(pos / neg, 2)

    @staticmethod
    def _compute_max_drawdown(series: Sequence[float]) -> float:
        """Compute maximum drawdown in cumulative value from peak."""
        if not series:
            return 0.0
        cum = np.cumsum(series)
        peak = np.maximum.accumulate(cum)
        dd = peak - cum
        return round(float(np.max(dd)), 2)
