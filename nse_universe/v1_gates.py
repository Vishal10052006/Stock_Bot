"""Explicit V1 hard-gate contract for final candidate eligibility."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Mapping

import pandas as pd


V1_HARD_GATE_NAMES = (
    "tradable",
    "data_fresh",
    "causal",
    "research_valid",
    "analysis_valid",
    "prediction_valid",
    "strategy_approved",
    "risk_approved",
    "portfolio_approved",
    "entry_sl_target_valid",
    "rr_valid",
)


@dataclass(frozen=True, slots=True)
class V1HardGateReport:
    """Immutable, auditable V1 hard-gate state."""

    states: Mapping[str, bool]
    reasons: Mapping[str, str]

    def __post_init__(self) -> None:
        states = {str(k): bool(v) for k, v in self.states.items()}
        reasons = {str(k): str(v) for k, v in self.reasons.items()}
        missing = [name for name in V1_HARD_GATE_NAMES if name not in states]
        if missing:
            raise ValueError(f"missing V1 hard gates: {missing}")
        object.__setattr__(self, "states", states)
        object.__setattr__(self, "reasons", reasons)

    @property
    def approved(self) -> bool:
        return all(self.states[name] for name in V1_HARD_GATE_NAMES)

    @property
    def failed(self) -> tuple[str, ...]:
        return tuple(name for name in V1_HARD_GATE_NAMES if not self.states[name])

    def as_dict(self) -> dict[str, Any]:
        return {
            "approved": self.approved,
            "states": dict(self.states),
            "failed": list(self.failed),
            "reasons": dict(self.reasons),
        }


from market.data.validation import FreshnessResult, FreshnessState, MarketDataFreshnessValidator


def build_v1_hard_gate_report(
    *,
    candidate: Any,
    strategy: Any,
    risk: Any,
    portfolio_approved: bool,
    decision: Any | None = None,
    candle_timestamp: pd.Timestamp | None = None,
    candle: Any | None = None,
    observed_at: pd.Timestamp | Any | None = None,
    freshness_validator: MarketDataFreshnessValidator | None = None,
    freshness_result: FreshnessResult | None = None,
) -> V1HardGateReport:
    """Derive the complete V1 hard-gate state without inventing evidence."""

    states: dict[str, bool] = {}
    reasons: dict[str, str] = {}

    candidate_symbol = str(getattr(candidate, "symbol", "")).strip().upper()
    candidate_key = str(getattr(candidate, "instrument_key", "")).strip()
    candidate_price = getattr(candidate, "price", None)
    states["tradable"] = bool(
        candidate_symbol
        and candidate_key.startswith("NSE_EQ|")
        and candidate_price is not None
        and pd.notna(candidate_price)
        and float(candidate_price) > 0
    )
    if not states["tradable"]:
        reasons["tradable"] = "Candidate does not satisfy the NSE cash-equity tradability contract."

    strategy_timestamp = pd.Timestamp(getattr(strategy, "timestamp", pd.NaT))
    prediction = getattr(decision, "prediction", None) if decision is not None else None
    prediction_timestamp = (
        pd.Timestamp(getattr(prediction, "timestamp", pd.NaT))
        if prediction is not None
        else pd.NaT
    )
    risk_context = getattr(decision, "risk_context", None) if decision is not None else None

    obs_time = (
        pd.Timestamp(observed_at)
        if observed_at is not None
        else pd.Timestamp.now(tz="UTC")
    )

    states["data_fresh"] = (
        candle_timestamp is not None
        and pd.notna(strategy_timestamp)
        and prediction is not None
        and prediction_timestamp == strategy_timestamp
        and risk_context is not None
    )
    if not states["data_fresh"]:
        reasons["data_fresh"] = "Decision-time market/account freshness evidence is unavailable."

    if states["data_fresh"] and risk_context is not None:
        max_age = float(getattr(risk_context, "max_age_seconds", 0.0) or 0.0)
        as_of = pd.Timestamp(getattr(risk_context, "as_of", pd.NaT))
        context_error = None
        try:
            context_error = risk_context.validation_error(
                observed_at=obs_time,
                decision_timestamp=pd.Timestamp(candle_timestamp),
            )
        except AttributeError:
            context_error = None
        if not (
            pd.notna(as_of)
            and max_age > 0
            and as_of <= obs_time
            and context_error is None
        ):
            states["data_fresh"] = False
            reasons["data_fresh"] = (
                context_error
                or "Risk context freshness validation failed."
            )

    # Evaluate strict market-data freshness validator if provided or attached
    resolved_freshness = freshness_result
    if resolved_freshness is None and decision is not None:
        resolved_freshness = getattr(decision, "freshness_result", None)

    if resolved_freshness is None and freshness_validator is not None:
        eval_candle = candle if candle is not None else candle_timestamp
        resolved_freshness = freshness_validator.evaluate(
            candle=eval_candle,
            now=obs_time,
        )

    if resolved_freshness is not None:
        if resolved_freshness.state != FreshnessState.LIVE:
            states["data_fresh"] = False
            reasons["data_fresh"] = (
                f"Market data freshness failed [{resolved_freshness.state.value}]: "
                f"{resolved_freshness.reason}"
            )

    # Check for historical fallback provenance
    if states["data_fresh"]:
        provenance = None
        if candle is not None:
            if isinstance(candle, Mapping):
                provenance = candle.get("provenance")
            else:
                provenance = getattr(candle, "provenance", None)
        if provenance and "HISTORICAL" in str(provenance).upper():
            states["data_fresh"] = False
            reasons["data_fresh"] = (
                f"Market data uses historical fallback provenance '{provenance}'; "
                "live market data is required."
            )


    states["causal"] = (
        candle_timestamp is not None
        and pd.notna(strategy_timestamp)
        and strategy_timestamp == pd.Timestamp(candle_timestamp)
        and (prediction is None or prediction_timestamp == strategy_timestamp)
    )
    if not states["causal"]:
        reasons["causal"] = "Causal timestamp continuity failed."

    research = getattr(decision, "research_context", None) if decision is not None else None
    research_valid = research is not None
    if research_valid and candle_timestamp is not None:
        try:
            if isinstance(research, dict):
                as_of_val = research.get("as_of") or research.get("timestamp")
            else:
                as_of_val = getattr(research, "as_of", None) or getattr(research, "timestamp", None)
            if as_of_val is not None:
                research_valid = pd.Timestamp(as_of_val) <= pd.Timestamp(candle_timestamp)
            else:
                research_valid = False
        except (TypeError, ValueError, AttributeError):
            research_valid = False
    # Research may legitimately have an explicit unavailable state only after
    # the Research runtime has produced a causal context. A missing context is
    # not accepted as a valid final-decision research gate.
    news_risk = getattr(decision, "news_risk_assessment", None) if decision is not None else None
    if news_risk is not None and getattr(news_risk, "is_blocked", False):
        research_valid = False
        reasons["research_valid"] = f"News risk gate BLOCKED: {news_risk.explanation}"

    states["research_valid"] = research_valid
    if not research_valid and "research_valid" not in reasons:
        reasons["research_valid"] = "Valid decision-time Research context is unavailable."

    # The final decision object reaches this gate only after Analysis has
    # successfully constructed canonical PredictionContext/StrategyDecision.
    analysis_valid = decision is not None and prediction is not None
    if analysis_valid:
        analysis_valid = bool(
            getattr(prediction, "analysis_version", None)
            and getattr(prediction, "feature_version", None)
            and getattr(decision, "market_context", None) is not None
            and getattr(decision, "sector_context", None) is not None
        )
    states["analysis_valid"] = analysis_valid
    if not states["analysis_valid"]:
        reasons["analysis_valid"] = "Canonical Analysis context/version evidence was not observed."

    probability_table = getattr(prediction, "probabilities", None) if prediction is not None else None
    prediction_valid = (
        prediction is not None
        and pd.notna(prediction_timestamp)
        and probability_table is not None
        and len(probability_table) == 1
    )
    states["prediction_valid"] = prediction_valid
    if not prediction_valid:
        reasons["prediction_valid"] = "Canonical PredictionContext/probabilities are incomplete."

    direction = str(getattr(getattr(strategy, "direction", None), "value", getattr(strategy, "direction", "")))
    states["strategy_approved"] = direction in {"LONG", "SHORT"}
    if not states["strategy_approved"]:
        reasons["strategy_approved"] = "Strategy does not approve an actionable direction."

    risk_status = str(getattr(getattr(risk, "status", None), "value", getattr(risk, "status", "")))
    ks_state = getattr(risk_context, "kill_switch_state", None) if risk_context is not None else None
    ks_is_unknown = False
    ks_is_active = False
    if ks_state is not None:
        ks_is_unknown = getattr(ks_state, "is_unknown", False) or getattr(ks_state, "status", None) == "UNKNOWN"
        ks_is_active = getattr(ks_state, "active", False) or getattr(ks_state, "status", None) == "ACTIVE"

    gross_exp = getattr(risk_context, "gross_exposure", None) if risk_context is not None else None
    realized_pnl = getattr(risk_context, "realized_pnl", None) if risk_context is not None else None
    unrealized_pnl = getattr(risk_context, "unrealized_pnl", None) if risk_context is not None else None

    risk_failure_reasons = []
    if risk_status != "APPROVED":
        risk_failure_reasons.append(f"Risk status is {risk_status or 'UNKNOWN'}")
    if risk_context is None:
        risk_failure_reasons.append("Risk context unavailable")
    else:
        if not bool(getattr(risk_context, "market_data_valid", False)):
            risk_failure_reasons.append("Market data invalid")
        if not bool(getattr(risk_context, "system_ready", False)):
            risk_failure_reasons.append("Risk system not ready")
        if bool(getattr(risk_context, "kill_switch_active", False)) or ks_is_active:
            risk_failure_reasons.append("Kill switch active")
        if ks_is_unknown:
            risk_failure_reasons.append("Kill switch UNKNOWN")
        if gross_exp is None or not math.isfinite(float(gross_exp)) or float(gross_exp) < 0:
            risk_failure_reasons.append("Gross exposure unavailable or invalid")
        if realized_pnl is None or not math.isfinite(float(realized_pnl)) or unrealized_pnl is None or not math.isfinite(float(unrealized_pnl)):
            risk_failure_reasons.append("Daily loss tracking unavailable or invalid")

    states["risk_approved"] = len(risk_failure_reasons) == 0
    if not states["risk_approved"]:
        reasons["risk_approved"] = "; ".join(risk_failure_reasons)

    if not portfolio_approved:
        states["portfolio_approved"] = False
        reasons["portfolio_approved"] = "Portfolio gate did not approve the candidate."
    elif risk_context is None or getattr(risk_context, "available_equity", None) is None:
        states["portfolio_approved"] = False
        reasons["portfolio_approved"] = "Portfolio state unavailable."
    else:
        states["portfolio_approved"] = True

    entry = getattr(getattr(decision, "risk_assessment", None), "entry_price", None)
    stop = getattr(getattr(decision, "risk_assessment", None), "stop_price", None)
    target = getattr(getattr(decision, "risk_assessment", None), "target_price", None)
    if entry is None:
        entry = getattr(strategy, "entry_reference", None)
    if stop is None:
        stop = getattr(strategy, "stop_reference", None)
    if target is None:
        target = getattr(strategy, "target_reference", None)

    levels_valid = all(
        value is not None and pd.notna(value) and float(value) > 0
        for value in (entry, stop, target)
    )
    if levels_valid:
        if direction == "LONG":
            levels_valid = float(stop) < float(entry) < float(target)
        elif direction == "SHORT":
            levels_valid = float(target) < float(entry) < float(stop)
        else:
            levels_valid = False
    states["entry_sl_target_valid"] = levels_valid
    if not levels_valid:
        reasons["entry_sl_target_valid"] = "Entry/Stop/Target are missing or directionally invalid."

    rr = None
    if levels_valid:
        rr = abs(float(target) - float(entry)) / abs(float(entry) - float(stop))
    states["rr_valid"] = rr is not None and pd.notna(rr) and float(rr) > 0
    if not states["rr_valid"]:
        reasons["rr_valid"] = "Deterministic R:R is invalid."

    return V1HardGateReport(states=states, reasons=reasons)


from datetime import datetime, time
from zoneinfo import ZoneInfo

DEFAULT_10AM_IST_CUTOFF = time(10, 0, 0)
IST_TZ = ZoneInfo("Asia/Kolkata")


def check_10am_cutoff(
    timestamp: datetime | pd.Timestamp,
    cutoff_time: time | None = DEFAULT_10AM_IST_CUTOFF,
) -> bool:
    """Return True if timestamp is strictly before the cutoff_time in IST (Asia/Kolkata).
    
    Returns False once cutoff_time has been reached or passed (e.g. at or after 10:00:00 AM IST).
    """
    if cutoff_time is None:
        return True
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize(IST_TZ)
    else:
        ts = ts.tz_convert(IST_TZ)
    return ts.time() < cutoff_time


__all__ = [
    "DEFAULT_10AM_IST_CUTOFF",
    "IST_TZ",
    "V1_HARD_GATE_NAMES",
    "V1HardGateReport",
    "build_v1_hard_gate_report",
    "check_10am_cutoff",
]
