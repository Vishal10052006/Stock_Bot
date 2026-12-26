"""Authoritative quantitative Strategy Engine."""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from typing import TYPE_CHECKING

from .baseline import evaluate_row
from .models import (
    BaselineStrategyConfig,
    NoTradeReason,
    StrategyConfig,
    StrategyDecision,
    StrategyDirection,
    StrategyInput,
)
from .policy import prediction_allows_direction, prediction_evidence

if TYPE_CHECKING:
    from .economic_edge import EconomicEdgeEvaluator


@dataclass(frozen=True, slots=True)
class StrategyTrace:
    """Observable decision trace for monitoring and failure analysis."""

    stages: tuple[str, ...]
    failed_reasons: tuple[NoTradeReason, ...]


_PLAYBOOK_COL_SPECS: dict[str, tuple[str, str, str, float | None, int | None]] = {
    "M1_ORB_WIDE": ("m1_orb_wide_dir", "m1_orb_wide_sl_bps", "m1_orb_wide_tp_bps", 1.5, 15 * 60 + 5),
    "M1_VWAP_MR_RANGE": ("m1_vwap_mr_dir", "m1_vwap_mr_sl_bps", "m1_vwap_mr_tp_bps", None, 15 * 60 + 5),
    "M1_GAP_AND_GO": ("m1_gap_and_go_dir", "m1_gap_and_go_sl_bps", "m1_gap_and_go_tp_bps", 1.8, 15 * 60 + 10),
    "M1_PDH_PDL_SWEEP": ("m1_pdh_pdl_sweep_dir", "m1_pdh_pdl_sweep_sl_bps", "m1_pdh_pdl_sweep_tp_bps", None, 15 * 60 + 5),
    "PHASE4_ROUTED": ("playbook_dir", "playbook_stop_bps", "playbook_target_bps", None, None),
}


class StrategyEngine:
    """Canonical quantitative trading decision layer."""

    def __init__(
        self,
        config: StrategyConfig | None = None,
        economic_evaluator: EconomicEdgeEvaluator | None = None,
    ) -> None:
        self.config = config or StrategyConfig()
        self.economic_evaluator = economic_evaluator

    @staticmethod
    def coerce_config(
        config: StrategyConfig | BaselineStrategyConfig | None,
    ) -> StrategyConfig:
        """Normalize legacy baseline config to the authoritative engine config."""
        if config is None:
            return StrategyConfig()
        if isinstance(config, StrategyConfig):
            return config
        if isinstance(config, BaselineStrategyConfig):
            return StrategyConfig(baseline=config)
        raise TypeError(
            "strategy config must be StrategyConfig, BaselineStrategyConfig, or None"
        )

    def decide(self, strategy_input: StrategyInput) -> tuple[StrategyDecision, StrategyTrace]:
        """Produce one deterministic TRADE/NO_TRADE decision."""
        self._validate_input(strategy_input)
        stages = ["INPUT_VALIDATION", "CONTEXT_VALIDATION"]

        pred_cls, pred_prob, pred_margin, pred_error = prediction_evidence(
            strategy_input.prediction,
            timestamp=strategy_input.timestamp,
            symbol=strategy_input.symbol,
            config=self.config,
        )
        stages.append("PREDICTION_VALIDATION")
        if pred_error is not None:
            return self._reject(strategy_input, pred_error, stages, pred_cls, pred_prob, pred_margin)

        pb_stop_bps: float | None = None
        pb_target_bps: float | None = None
        pb_trail_mult: float | None = None
        pb_eod_min: int | None = None

        if self.config.playbook_id is not None:
            pb_dir_int, pb_stop_bps, pb_target_bps, pb_trail_mult, pb_eod_min, pb_rationale = self._evaluate_playbook_row(
                strategy_input.decision_features,
                playbook_id=self.config.playbook_id,
            )
            pb_enum = (
                StrategyDirection.LONG
                if pb_dir_int > 0
                else (StrategyDirection.SHORT if pb_dir_int < 0 else StrategyDirection.NO_TRADE)
            )
            baseline = StrategyDecision(
                timestamp=pd.Timestamp(strategy_input.timestamp),
                symbol=str(strategy_input.symbol),
                direction=pb_enum,
                strategy_version=self.config.strategy_version,
                rationale=pb_rationale,
                primary_reason=(None if pb_enum is not StrategyDirection.NO_TRADE else NoTradeReason.STRATEGY_CONDITION_FAILED),
            )
            stages.append("PHASE4_PLAYBOOK")
        else:
            row_dict = dict(strategy_input.decision_features)
            row_dict["timestamp"] = strategy_input.timestamp
            row_dict["symbol"] = strategy_input.symbol
            row_dict["regime"] = strategy_input.regime
            row_dict["regime_probability"] = strategy_input.regime_probability
            row = pd.Series(row_dict)
            baseline = evaluate_row(row, config=self.config.baseline)
            stages.append("BASELINE_STRATEGY")

        checks = (
            ("REGIME_FILTER", None if self.config.playbook_id is not None else self._regime_reason(strategy_input)),
            (
                "PREDICTION_POLICY",
                prediction_allows_direction(
                    pred_cls,
                    baseline.direction,
                    config=self.config,
                    probability=pred_prob,
                    margin=pred_margin,
                ),
            ),
            ("ANALYSIS_FILTER", self._analysis_reason(strategy_input, baseline.direction)),
            ("LIQUIDITY_FILTER", self._liquidity_reason(strategy_input)),
            ("COST_FILTER", self._cost_reason(strategy_input)),
            ("ECONOMIC_EDGE_FILTER", self._economic_edge_reason(strategy_input, baseline.direction)),
        )

        for stage, reason in checks:
            if reason is not None:
                return self._reject(
                    strategy_input,
                    reason,
                    stages + [stage],
                    pred_cls,
                    pred_prob,
                    pred_margin,
                    baseline.rationale,
                )

        if baseline.direction is StrategyDirection.NO_TRADE:
            reason = (
                NoTradeReason.NO_EDGE
                if self.config.playbook_id is not None
                else (
                    NoTradeReason.REGIME_NOT_ELIGIBLE
                    if strategy_input.regime not in self.config.allowed_regimes
                    else NoTradeReason.STRATEGY_CONDITION_FAILED
                )
            )
            return self._reject(
                strategy_input,
                reason,
                stages + ["FINAL_DECISION"],
                pred_cls,
                pred_prob,
                pred_margin,
                baseline.rationale,
            )

        decision = StrategyDecision(
            timestamp=strategy_input.timestamp,
            symbol=strategy_input.symbol,
            direction=baseline.direction,
            strategy_version=self.config.strategy_version,
            rationale=baseline.rationale,
            prediction_class=pred_cls,
            prediction_probability=pred_prob,
            prediction_margin=pred_margin,
            regime=strategy_input.regime,
            regime_probability=strategy_input.regime_probability,
            estimated_cost=strategy_input.cost_estimate,
            slippage_assumption_bps=strategy_input.slippage_bps,
            research_version=strategy_input.versions.get("research"),
            analysis_version=strategy_input.versions.get("analysis"),
            market_version=strategy_input.versions.get("market"),
            prediction_model_version=getattr(strategy_input.prediction, "model_version", None),
            feature_version=strategy_input.versions.get("feature"),
            cost_model_version=self.config.cost_model_version,
            stop_bps=pb_stop_bps,
            target_bps=pb_target_bps,
            trail_atr_mult=pb_trail_mult,
            eod_cutoff_minute=pb_eod_min,
            provenance={
                "strategy_id": self.config.strategy_id,
                "strategy_version": self.config.strategy_version,
                "candidate_policy_version": self.config.candidate_policy_version,
            },
            features=strategy_input.decision_features,
        )
        return decision, StrategyTrace(tuple(stages + ["FINAL_DECISION"]), ())

    @staticmethod
    def _evaluate_playbook_row(
        row: Any,
        *,
        playbook_id: str,
    ) -> tuple[int, float | None, float | None, float | None, int | None, str]:
        if playbook_id not in _PLAYBOOK_COL_SPECS:
            raise ValueError(f"Unsupported playbook_id: {playbook_id!r}")
        d_col, sl_col, tp_col, trail_default, eod_default = _PLAYBOOK_COL_SPECS[playbook_id]
        raw_d = row.get(d_col, 0)
        d_int = 0 if pd.isna(raw_d) else int(raw_d)
        if d_int == 0:
            return 0, None, None, None, None, f"{playbook_id} condition not met"
        raw_sl = row.get(sl_col)
        raw_tp = row.get(tp_col)
        sl_bps = float(raw_sl) if raw_sl is not None and pd.notna(raw_sl) else 50.0
        tp_bps = float(raw_tp) if raw_tp is not None and pd.notna(raw_tp) else 100.0
        raw_trail = row.get("playbook_trail_atr_mult") if playbook_id == "PHASE4_ROUTED" else trail_default
        trail_mult = float(raw_trail) if raw_trail is not None and pd.notna(raw_trail) else None
        raw_eod = row.get("playbook_eod_minute") if playbook_id == "PHASE4_ROUTED" else eod_default
        eod_min = int(raw_eod) if raw_eod is not None and pd.notna(raw_eod) else (15 * 60 + 5)
        pb_label = str(row.get("playbook_name", playbook_id)) if playbook_id == "PHASE4_ROUTED" else playbook_id
        return d_int, max(50.0, sl_bps), max(25.0, tp_bps), trail_mult, eod_min, f"{pb_label} routed entry"

    def _validate_input(self, value: StrategyInput) -> None:
        if not isinstance(value, StrategyInput):
            raise TypeError("strategy_input must be a StrategyInput")

        required = {
            "vwap_distance_pct",
            "rvol_20",
            "higher_high",
            "higher_low",
            "lower_low",
            "lower_high",
        }
        missing = required.difference(value.decision_features)
        if missing:
            raise ValueError(
                "strategy input is missing required fields: "
                f"{sorted(missing)}"
            )

        if value.regime is None or value.regime_probability is None:
            raise ValueError(
                "strategy input requires regime and regime_probability"
            )

        for name, context, exact in (
            ("analysis", value.analysis_context, True),
            ("market", value.market_context, False),
            ("research", value.research_context, False),
        ):
            if context is None:
                continue
            context_timestamp = getattr(context, "timestamp", None)
            if context_timestamp is None:
                continue
            context_timestamp = pd.Timestamp(context_timestamp)
            if context_timestamp.tzinfo is None:
                raise ValueError(
                    f"{name} context timestamp must be timezone-aware"
                )
            if context_timestamp > value.timestamp:
                raise ValueError(
                    f"{name} context cannot be from the future"
                )
            if exact and context_timestamp != value.timestamp:
                raise ValueError(
                    "analysis context timestamp must match strategy timestamp"
                )

        if value.prediction is not None:
            prediction_timestamp = pd.Timestamp(
                getattr(value.prediction, "timestamp", value.timestamp)
            )
            if prediction_timestamp.tzinfo is None:
                raise ValueError(
                    "prediction timestamp must be timezone-aware"
                )
            if prediction_timestamp > value.timestamp:
                raise ValueError(
                    "prediction cannot be from the future"
                )
            if str(getattr(value.prediction, "symbol", "")).strip().upper() != value.symbol:
                raise ValueError(
                    "prediction symbol must match strategy symbol"
                )

    def _regime_reason(self, value: StrategyInput) -> NoTradeReason | None:
        if value.regime_probability < self.config.baseline.minimum_regime_probability:
            return NoTradeReason.REGIME_CONFIDENCE_TOO_LOW
        if value.regime not in self.config.allowed_regimes:
            return NoTradeReason.REGIME_NOT_ELIGIBLE
        return None

    def _analysis_reason(
        self,
        value: StrategyInput,
        direction: StrategyDirection,
    ) -> NoTradeReason | None:
        if not self.config.require_analysis_alignment:
            return None
        context = value.analysis_context
        if context is None:
            return NoTradeReason.MISSING_CONTEXT
        expected = "BULLISH" if direction is StrategyDirection.LONG else "BEARISH"
        if getattr(context, "analytical_direction", None) != expected:
            return NoTradeReason.SIGNAL_CONFLICT
        return None

    def _liquidity_reason(self, value: StrategyInput) -> NoTradeReason | None:
        if value.liquidity_available is None:
            if self.config.require_liquidity_when_present and value.market_context is not None:
                return NoTradeReason.MISSING_CONTEXT
            return None
        return None if value.liquidity_available else NoTradeReason.LIQUIDITY_INSUFFICIENT

    def _cost_reason(self, value: StrategyInput) -> NoTradeReason | None:
        if value.cost_fraction is None:
            return None
        if value.cost_fraction > self.config.max_cost_fraction:
            return NoTradeReason.COST_TOO_HIGH
        if value.cost_estimate is not None and value.cost_estimate < 0:
            return NoTradeReason.INVALID_INPUT
        return None

    def _economic_edge_reason(
        self,
        value: StrategyInput,
        direction: StrategyDirection,
    ) -> NoTradeReason | None:
        if self.economic_evaluator is None or direction is StrategyDirection.NO_TRADE:
            return None

        pred = value.prediction
        exp_ret = getattr(pred, "expected_return", None) if pred is not None else None
        if exp_ret is None and "expected_return" in value.decision_features:
            exp_ret = value.decision_features["expected_return"]

        if exp_ret is None:
            return None

        uncertainty = getattr(pred, "uncertainty", 0.0) if pred is not None else 0.0
        if not uncertainty and "uncertainty" in value.decision_features:
            uncertainty = float(value.decision_features["uncertainty"])

        probs_dict = {}
        probs_df = getattr(pred, "probabilities", None) if pred is not None else None
        if probs_df is not None and not probs_df.empty:
            for col in probs_df.columns:
                probs_dict[col] = float(probs_df.iloc[0][col])

        econ_res = self.economic_evaluator.evaluate(
            timestamp=value.timestamp,
            symbol=value.symbol,
            probabilities=probs_dict,
            expected_return=float(exp_ret),
            uncertainty=float(uncertainty),
            direction_candidate=direction.value,
        )

        if not econ_res.is_economically_viable:
            return NoTradeReason.EXPECTED_VALUE_BELOW_THRESHOLD

        return None

    def _reject(
        self,
        value: StrategyInput,
        reason: NoTradeReason,
        stages: list[str],
        pred_cls: str | None,
        pred_prob: float | None,
        pred_margin: float | None,
        rationale: str | None = None,
    ) -> tuple[StrategyDecision, StrategyTrace]:
        decision = StrategyDecision(
            timestamp=value.timestamp,
            symbol=value.symbol,
            direction=StrategyDirection.NO_TRADE,
            strategy_version=self.config.strategy_version,
            rationale=rationale or reason.value,
            primary_reason=reason,
            prediction_class=pred_cls,
            prediction_probability=pred_prob,
            prediction_margin=pred_margin,
            regime=value.regime,
            regime_probability=value.regime_probability,
            estimated_cost=value.cost_estimate,
            slippage_assumption_bps=value.slippage_bps,
            research_version=value.versions.get("research"),
            analysis_version=value.versions.get("analysis"),
            market_version=value.versions.get("market"),
            prediction_model_version=getattr(value.prediction, "model_version", None),
            feature_version=value.versions.get("feature"),
            cost_model_version=self.config.cost_model_version,
            provenance={
                "strategy_id": self.config.strategy_id,
                "strategy_version": self.config.strategy_version,
                "reason": reason.value,
            },
        )
        return decision, StrategyTrace(tuple(stages), (reason,))
