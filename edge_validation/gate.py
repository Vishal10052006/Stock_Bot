"""Fail-closed Edge Gate state machine."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math

from .models import EdgeState, EdgeStatus, GateRules, ValidationRun, canonical_strategy_id
from .store import EdgeValidationStore


_BENCHMARK_STRATEGY_IDS = frozenset({"COIN_TOSS", "COINTOSS", "COIN_TOSS_BENCHMARK"})


class EdgeGate:
    """Evaluates EdgeStatus for a strategy/policy from the append-only store."""

    def __init__(
        self,
        *,
        store: EdgeValidationStore | None = None,
        rules: GateRules | None = None,
    ) -> None:
        self.store = store or EdgeValidationStore()
        self.rules = rules or GateRules.from_json()

    def _candidate_failures(self, run: ValidationRun) -> list[str]:
        failures: list[str] = []
        if run.is_benchmark_only or run.strategy_id.strip().upper() in _BENCHMARK_STRATEGY_IDS:
            failures.append("BENCHMARK_ONLY_PROMOTION_BLOCKED (is_benchmark_only=True cannot be promoted)")
        if run.net_expectancy_per_entry <= self.rules.degraded_expectancy_threshold:
            failures.append(
                f"net_expectancy={run.net_expectancy_per_entry:.2f} <= {self.rules.degraded_expectancy_threshold}"
            )
        if run.entries < self.rules.min_entries:
            failures.append(f"entries={run.entries} < {self.rules.min_entries}")
        if run.days < self.rules.min_days:
            failures.append(f"days={run.days} < {self.rules.min_days}")
        if self.rules.require_ci_lower_gt_zero and run.ci_lower <= 0.0:
            failures.append(f"ci_lower={run.ci_lower:.2f} <= 0")
        if self.rules.min_expectancy_r is not None:
            if run.expectancy_r is None or not math.isfinite(float(run.expectancy_r)):
                failures.append("expectancy_r=MISSING")
            elif float(run.expectancy_r) < float(self.rules.min_expectancy_r):
                failures.append(
                    f"expectancy_r={run.expectancy_r:.4f} < {self.rules.min_expectancy_r:.4f}"
                )
        if run.profit_factor is not None and not (run.profit_factor > self.rules.min_profit_factor):
            failures.append(
                f"profit_factor={run.profit_factor:.3f} <= {self.rules.min_profit_factor:.2f}"
            )
        if self.rules.max_drawdown_pct is not None:
            if run.max_drawdown_pct is None or not math.isfinite(float(run.max_drawdown_pct)):
                failures.append("max_drawdown_pct=MISSING")
            elif float(run.max_drawdown_pct) > float(self.rules.max_drawdown_pct):
                failures.append(
                    f"max_drawdown_pct={run.max_drawdown_pct:.2f}% > {self.rules.max_drawdown_pct:.2f}%"
                )
        if run.positive_fold_fraction < self.rules.min_positive_fold_fraction:
            failures.append(
                f"positive_fold_fraction={run.positive_fold_fraction:.2f} < {self.rules.min_positive_fold_fraction:.2f}"
            )
        if self.rules.require_beats_null:
            if run.null_status == "INSUFFICIENT_SAMPLE":
                failures.append("null_status=INSUFFICIENT_SAMPLE")
            elif run.null_status == "NOT_BEATS_NULL" or not run.beats_null:
                failures.append("NOT_BEATS_NULL (did not beat random-entry null control)")
        if self.rules.require_beats_shifted_placebo and run.beats_shifted_placebo is not None:
            if not run.beats_shifted_placebo:
                failures.append("NOT_BEATS_SHIFTED_PLACEBO (did not beat date/circular-shifted signal control)")
        if self.rules.require_beats_coin_toss:
            if run.beats_coin_toss is None:
                failures.append("beats_coin_toss=MISSING")
            elif not run.beats_coin_toss:
                failures.append("NOT_BEATS_COIN_TOSS (did not beat random-direction benchmark)")
        if self.rules.require_2x_slippage_positive:
            if run.stress_2x_net_expectancy_bps is None or not math.isfinite(float(run.stress_2x_net_expectancy_bps)):
                failures.append("stress_2x_net_expectancy_bps=MISSING")
            elif float(run.stress_2x_net_expectancy_bps) <= 0.0:
                failures.append(
                    f"STRESS_2X_SLIPPAGE_FAIL (net_bps={run.stress_2x_net_expectancy_bps:.2f} <= 0)"
                )
        if self.rules.min_param_perturbation_pass_fraction is not None:
            if run.param_perturbation_pass_fraction is None or not math.isfinite(float(run.param_perturbation_pass_fraction)):
                failures.append("param_perturbation_pass_fraction=MISSING")
            elif float(run.param_perturbation_pass_fraction) < float(self.rules.min_param_perturbation_pass_fraction):
                failures.append(
                    f"param_perturbation_pass_fraction={run.param_perturbation_pass_fraction:.2f} < {self.rules.min_param_perturbation_pass_fraction:.2f}"
                )
        if self.rules.max_single_stock_profit_share is not None and (
            run.universe_symbol_count == 0 or run.universe_symbol_count > 3
        ):
            if run.max_stock_profit_share is None or not math.isfinite(float(run.max_stock_profit_share)):
                failures.append("max_stock_profit_share=MISSING")
            elif float(run.max_stock_profit_share) > float(self.rules.max_single_stock_profit_share):
                failures.append(
                    f"max_stock_profit_share={run.max_stock_profit_share:.3f} > {self.rules.max_single_stock_profit_share:.2f}"
                )
        if self.rules.max_single_year_profit_share is not None:
            if run.max_year_profit_share is None or not math.isfinite(float(run.max_year_profit_share)):
                failures.append("max_year_profit_share=MISSING")
            elif float(run.max_year_profit_share) > float(self.rules.max_single_year_profit_share):
                failures.append(
                    f"max_year_profit_share={run.max_year_profit_share:.3f} > {self.rules.max_single_year_profit_share:.2f}"
                )
        if run.wfa_passed is False:
            failures.append(f"WFA_FAIL (wfe_pct={run.wfe_pct})")
        elif run.wfe_pct is not None and run.wfe_pct < self.rules.min_wfe_pct:
            failures.append(f"wfe_pct={run.wfe_pct:.2f} < {self.rules.min_wfe_pct:.2f}")
        if run.cpcv_pbo is not None and not (run.cpcv_pbo < self.rules.max_cpcv_pbo):
            failures.append(f"cpcv_pbo={run.cpcv_pbo:.3f} >= {self.rules.max_cpcv_pbo:.2f}")
        if run.dsr is not None and run.dsr < self.rules.min_dsr:
            failures.append(f"dsr={run.dsr:.4f} < {self.rules.min_dsr:.2f}")
        return failures

    def _passed_candidate_rules(self, run: ValidationRun) -> bool:
        return (not run.error) and run.calendar_ok and (len(self._candidate_failures(run)) == 0)

    def status(
        self,
        strategy_id: str,
        policy_version: str,
        *,
        now: datetime | None = None,
    ) -> EdgeStatus:
        strategy_id = canonical_strategy_id(strategy_id)
        try:
            runs = self.store.load_runs(
                strategy_id=strategy_id,
                policy_version=policy_version,
            )
        except Exception as exc:
            return EdgeStatus(
                strategy_id=strategy_id,
                policy_version=policy_version,
                state=EdgeState.UNVALIDATED,
                rules_version=self.rules.rules_version,
                reason=f"Store error (fail-closed): {exc}",
            )

        if not runs:
            return EdgeStatus(
                strategy_id=strategy_id,
                policy_version=policy_version,
                state=EdgeState.UNVALIDATED,
                rules_version=self.rules.rules_version,
                reason="No validation runs recorded.",
            )

        # Prefer manual-delay N=2 (fill_delay_bars == gating_fill_delay_bars) as the gating condition;
        # keep N=1 and N=3 as informational when N=2 runs exist.
        n2_runs = [
            r for r in runs
            if r.fill_timing_mode == "DELAY_N_BARS"
            and r.fill_delay_bars == self.rules.gating_fill_delay_bars
        ]
        info_notes: list[str] = []
        if n2_runs:
            eval_runs = n2_runs
            for info_n in (1, 3):
                info_matches = [
                    r for r in runs
                    if r.fill_timing_mode == "DELAY_N_BARS" and r.fill_delay_bars == info_n
                ]
                if info_matches:
                    ir = info_matches[-1]
                    info_notes.append(
                        f"N={info_n}: net_exp={ir.net_expectancy_per_entry:.2f}, entries={ir.entries}"
                    )
        else:
            eval_runs = runs

        latest = eval_runs[-1]
        if latest.error or not latest.calendar_ok:
            return EdgeStatus(
                strategy_id=strategy_id,
                policy_version=policy_version,
                state=EdgeState.UNVALIDATED,
                run_id=latest.run_id,
                valid_as_of=latest.data_as_of,
                fingerprint=latest.fingerprint,
                rules_version=self.rules.rules_version,
                reason=f"Latest run failed integrity/execution: {latest.error}",
            )

        ref_now = now or datetime.now(timezone.utc)
        if ref_now.tzinfo is None:
            ref_now = ref_now.replace(tzinfo=timezone.utc)
        created_dt = datetime.fromisoformat(latest.created_at)
        if created_dt.tzinfo is None:
            created_dt = created_dt.replace(tzinfo=timezone.utc)

        if ref_now - created_dt > timedelta(days=self.rules.ttl_days):
            return EdgeStatus(
                strategy_id=strategy_id,
                policy_version=policy_version,
                state=EdgeState.STALE,
                run_id=latest.run_id,
                valid_as_of=latest.data_as_of,
                fingerprint=latest.fingerprint,
                rules_version=self.rules.rules_version,
                reason=f"Validation TTL ({self.rules.ttl_days}d) expired.",
            )

        ever_candidate = any(self._passed_candidate_rules(r) for r in eval_runs[:-1])

        # Check SUSPENDED (N consecutive degraded runs after reaching CANDIDATE/VALIDATED)
        k = self.rules.suspended_consecutive_degraded_runs
        if ever_candidate and len(eval_runs) >= k and all(
            r.net_expectancy_per_entry <= self.rules.degraded_expectancy_threshold
            for r in eval_runs[-k:]
        ):
            return EdgeStatus(
                strategy_id=strategy_id,
                policy_version=policy_version,
                state=EdgeState.SUSPENDED,
                run_id=latest.run_id,
                valid_as_of=latest.data_as_of,
                fingerprint=latest.fingerprint,
                rules_version=self.rules.rules_version,
                reason=f"{k} consecutive runs with net expectancy <= {self.rules.degraded_expectancy_threshold}.",
            )

        failures = self._candidate_failures(latest)
        if failures:
            if ever_candidate:
                return EdgeStatus(
                    strategy_id=strategy_id,
                    policy_version=policy_version,
                    state=EdgeState.DEGRADED,
                    run_id=latest.run_id,
                    valid_as_of=latest.data_as_of,
                    fingerprint=latest.fingerprint,
                    rules_version=self.rules.rules_version,
                    reason="Previously CANDIDATE/VALIDATED strategy degraded: " + "; ".join(failures),
                )
            return EdgeStatus(
                strategy_id=strategy_id,
                policy_version=policy_version,
                state=EdgeState.REJECTED,
                run_id=latest.run_id,
                valid_as_of=latest.data_as_of,
                fingerprint=latest.fingerprint,
                rules_version=self.rules.rules_version,
                reason="Rejected (never reached CANDIDATE): " + "; ".join(failures),
            )

        # Phase A cap: VALIDATED requires the forward shadow gate.
        state = EdgeState.VALIDATED if latest.forward_shadow_passed else EdgeState.CANDIDATE
        return EdgeStatus(
            strategy_id=strategy_id,
            policy_version=policy_version,
            state=state,
            run_id=latest.run_id,
            valid_as_of=latest.data_as_of,
            fingerprint=latest.fingerprint,
            rules_version=self.rules.rules_version,
            reason=(
                "Passed all backtest and forward shadow gates."
                if state is EdgeState.VALIDATED
                else "Passed backtest gate; capped at CANDIDATE (forward shadow gate not yet passed)."
            ),
        )
