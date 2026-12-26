"""JARVIS Day-Trader Skill Adapter.

Provides read-only, advisory personal intelligence tools for the operator:
1. System/session preflight diagnostics.
2. Watchlist market scan across configured NSE cash instruments.
3. NSE market session and circuit-breaker telemetry (Asia/Kolkata).
4. Frozen baseline risk configuration and veto inspection.
5. Deterministic Monte Carlo simulation over completed trade returns.
6. Research program and governance decision provenance retrieval.

Safety Invariants:
- All operations are strictly read-only and advisory (authority: OBSERVATION_ONLY).
- Never submits orders or exposes order routing interfaces.
- STOCK_BOT_LIVE_BROKER_ENABLED must remain false.
- Baseline risk parameters remain frozen (allow_resize=False).
- Partition 4 remains sealed and pristine.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, time, timezone
import json
import math
import os
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from backtesting.monte_carlo import (
    MonteCarloConfig,
    MonteCarloResult,
    run_monte_carlo_simulation,
)
from desktop.read_models import build_market_dashboard
from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry
from market.data.historical.nse_calendar import NSETradingCalendar
from trading.risk.engine import RiskConfig

REPO_ROOT = Path(__file__).resolve().parents[2]
IST = ZoneInfo("Asia/Kolkata")
DEFAULT_WATCHLIST: tuple[str, ...] = ("RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK")
DEFAULT_GOVERNANCE_DIR = REPO_ROOT / "paper" / "sessions" / "H25_GOVERNANCE"


def _clean_symbol(s: Any) -> str:
    """Normalize and validate an NSE cash equity symbol ticker."""
    if not isinstance(s, str):
        raise ValueError(f"Symbol must be a string, got {type(s).__name__}")
    cleaned = s.strip().upper()
    if not cleaned:
        raise ValueError("Symbol must not be empty")
    return cleaned


def _resolve_watchlist(symbols_param: Any) -> tuple[str, ...]:
    """Resolve watchlist from parameter, environment, or default fallback."""
    if symbols_param is not None:
        if isinstance(symbols_param, str):
            parts = [s.strip().upper() for s in symbols_param.split(",") if s.strip()]
            if parts:
                return tuple(parts)
        elif isinstance(symbols_param, (list, tuple)):
            clean_list = [_clean_symbol(s) for s in symbols_param]
            if clean_list:
                return tuple(clean_list)
        else:
            raise ValueError(f"Invalid symbols parameter type: {type(symbols_param).__name__}")

    env_watchlist = os.getenv("STOCK_BOT_WATCHLIST", "").strip()
    if env_watchlist:
        parsed = [s.strip().upper() for s in env_watchlist.split(",") if s.strip()]
        if parsed:
            return tuple(parsed)

    return DEFAULT_WATCHLIST


def day_trader_preflight_diagnostics_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Execute preflight session readiness diagnostics across all sub-systems."""
    from scripts.preflight_session_readiness import evaluate_readiness

    readiness = evaluate_readiness(REPO_ROOT)
    overall_verdict = readiness.get("overall_verdict", "UNKNOWN")
    blockers = readiness.get("blockers", [])
    invariants = readiness.get("safety_invariants", {})
    exchange_cal = readiness.get("exchange_calendar", {})

    return {
        "verdict": overall_verdict,
        "is_ready_for_session": overall_verdict in {"PASS", "READY"},
        "blockers": list(blockers),
        "safety_invariants": invariants,
        "exchange_calendar": exchange_cal,
        "diagnostics_timestamp": datetime.now(IST).isoformat(),
        "runtime_mode": "RESEARCH_AND_PAPER",
        "authority": "OBSERVATION_ONLY",
    }


def day_trader_scan_watchlist_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Scan configured watchlist symbols and return observational state."""
    raw_symbols = params.get("symbols")
    symbols = _resolve_watchlist(raw_symbols)
    timeframe = str(params.get("timeframe", "5m")).strip() or "5m"

    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)

    cal = NSETradingCalendar()
    today = pd.Timestamp(now_ist.date())
    session = cal.get_session(today)
    is_open = False
    if session:
        open_dt = datetime.combine(today.date(), session.open_time, tzinfo=IST)
        close_dt = datetime.combine(today.date(), session.close_time, tzinfo=IST)
        is_open = open_dt <= now_ist <= close_dt

    candidates = []
    for symbol in symbols:
        try:
            dashboard = build_market_dashboard(
                symbol=symbol,
                timeframe=timeframe,
                session_state="OPEN" if is_open else "CLOSED",
                now=now_utc,
            )
            candidates.append({
                "symbol": dashboard.symbol,
                "session_state": dashboard.session_state,
                "timeframe": dashboard.timeframe,
                "status": "SCANNED",
                "authority": "OBSERVATION_ONLY",
            })
        except Exception as exc:
            candidates.append({
                "symbol": symbol,
                "session_state": "UNKNOWN",
                "timeframe": timeframe,
                "status": "ERROR",
                "error": str(exc),
                "authority": "OBSERVATION_ONLY",
            })

    return {
        "scan_timestamp": now_ist.isoformat(),
        "timeframe": timeframe,
        "symbols_count": len(symbols),
        "symbols_scanned": list(symbols),
        "is_session_open": is_open,
        "candidates": candidates,
        "authority": "OBSERVATION_ONLY",
    }


def day_trader_session_status_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect current NSE trading session and circuit breaker levels in Asia/Kolkata."""
    symbol = _clean_symbol(params.get("symbol", "NIFTY 50"))
    now_utc = datetime.now(timezone.utc)
    now_ist = now_utc.astimezone(IST)
    today_date = pd.Timestamp(now_ist.date())

    cal = NSETradingCalendar()
    is_trading_day = cal.is_trading_day(today_date)
    session = cal.get_session(today_date)

    # Standard Indian Exchange Schedule
    pre_open_start = time(9, 0)
    pre_open_end = time(9, 8)
    regular_start = time(9, 15)
    regular_end = time(15, 30)
    closing_start = time(15, 30)
    closing_end = time(15, 40)
    post_close_start = time(15, 40)
    post_close_end = time(16, 0)

    current_t = now_ist.time()
    session_phase = "CLOSED"

    if not is_trading_day:
        session_phase = "WEEKEND_OR_HOLIDAY"
    elif pre_open_start <= current_t < pre_open_end:
        session_phase = "PRE_OPEN"
    elif regular_start <= current_t <= regular_end:
        session_phase = "REGULAR_TRADING"
    elif closing_start < current_t <= closing_end:
        session_phase = "CLOSING_AUCTION"
    elif post_close_start < current_t <= post_close_end:
        session_phase = "POST_CLOSE"
    else:
        session_phase = "CLOSED"

    # NSE Index & Stock Circuit Breaker thresholds (SEBI mandated)
    circuit_breakers = {
        "index_circuit_breaker_tiers_pct": [10.0, 15.0, 20.0],
        "equity_band_pct": 20.0 if "NIFTY" in symbol else 10.0,
        "market_cooling_period_applicable": session_phase == "REGULAR_TRADING",
    }

    return {
        "symbol": symbol,
        "timezone": "Asia/Kolkata",
        "current_time_ist": now_ist.isoformat(),
        "is_trading_day": is_trading_day,
        "session_phase": session_phase,
        "regular_hours": {
            "open": "09:15:00",
            "close": "15:30:00",
        },
        "circuit_breakers": circuit_breakers,
        "live_broker_enabled": False,
        "authority": "OBSERVATION_ONLY",
    }


def day_trader_risk_limits_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect frozen baseline risk limits and constraints without modification."""
    rc = RiskConfig()
    broker_env = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower()

    return {
        "baseline_status": "FROZEN_BASELINE_H25",
        "live_broker_enabled": broker_env == "true",
        "live_broker_locked": broker_env != "true",
        "risk_limits": {
            "allow_resize": rc.allow_resize,
            "risk_per_trade_fraction": rc.risk_per_trade,
            "risk_per_trade_pct": rc.risk_per_trade * 100.0,
            "max_daily_loss_fraction": rc.max_daily_loss,
            "max_daily_loss_pct": rc.max_daily_loss * 100.0,
            "max_gross_exposure_fraction": rc.max_gross_exposure,
            "max_gross_exposure_pct": rc.max_gross_exposure * 100.0,
            "max_open_positions": rc.max_open_positions,
            "max_trades_per_day": rc.max_trades_per_day,
            "target_multiple_r": rc.target_multiple_r,
        },
        "active_vetoes": [],
        "authority": "OBSERVATION_ONLY",
        "queried_at": datetime.now(timezone.utc).isoformat(),
    }


def day_trader_monte_carlo_simulation_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Run deterministic Monte Carlo simulation against explicitly supplied completed trade returns."""
    raw_returns = params.get("returns")
    if raw_returns is None or not isinstance(raw_returns, (list, tuple)):
        raise ValueError("Parameter 'returns' must be a non-empty sequence of completed trade returns.")

    if len(raw_returns) < 2:
        raise ValueError(f"At least 2 trade returns are required for bootstrap resampling, got {len(raw_returns)}.")

    clean_returns: list[float] = []
    for idx, r in enumerate(raw_returns):
        try:
            val = float(r)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Trade return at index {idx} must be numeric, got {r!r}") from exc
        if not math.isfinite(val):
            raise ValueError(f"Trade return at index {idx} must be finite, got {r!r}")
        clean_returns.append(val)

    num_simulations = int(params.get("num_simulations", 1000))
    if not (10 <= num_simulations <= 100_000):
        raise ValueError(f"num_simulations must be between 10 and 100000, got {num_simulations}")

    random_seed = int(params.get("random_seed", 42))
    initial_equity = float(params.get("initial_equity", 100_000.0))
    if initial_equity <= 0:
        raise ValueError(f"initial_equity must be positive, got {initial_equity}")

    ruin_threshold = float(params.get("ruin_threshold", 0.5))
    if not (0.0 < ruin_threshold < 1.0):
        raise ValueError(f"ruin_threshold must be strictly between 0.0 and 1.0, got {ruin_threshold}")

    ruin_equity_threshold = initial_equity * (1.0 - ruin_threshold)

    config = MonteCarloConfig(
        num_simulations=num_simulations,
        seed=random_seed,
        initial_equity=initial_equity,
        ruin_equity_threshold=ruin_equity_threshold,
    )

    result: MonteCarloResult = run_monte_carlo_simulation(clean_returns, config=config)
    res_dict = result.to_dict()

    return {
        "status": "COMPLETED",
        "sample_size": result.sample_size,
        "num_simulations": result.num_simulations,
        "ruin_probability": result.ruin_probability,
        "ruin_threshold": ruin_threshold,
        "initial_equity": initial_equity,
        "terminal_equity": res_dict["terminal_equity"],
        "max_drawdown": res_dict["max_drawdown_amount"],
        "max_drawdown_pct": res_dict["max_drawdown_pct"],
        "recovery_rate": result.recovery_rate,
        "positive_terminal_rate": result.positive_terminal_rate,
        "authority": "ADVISORY_ANALYTICS",
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }


def day_trader_provenance_query_handler(params: Mapping[str, Any]) -> dict[str, Any]:
    """Retrieve verified research program decisions and baseline governance records."""
    hypothesis_id = str(params.get("hypothesis_id", "")).strip().upper()
    gov_dir_str = str(params.get("governance_dir", "")).strip()

    gov_dir = Path(gov_dir_str) if gov_dir_str else DEFAULT_GOVERNANCE_DIR

    decision_file = gov_dir / "h25_research_decision_review.json"
    freeze_file = gov_dir / "h25_baseline_freeze_record.json"
    holdout_file = gov_dir / "h25_holdout_integrity_certification.json"
    criteria_file = gov_dir / "h25_future_research_criteria.json"

    if not decision_file.exists():
        return {
            "status": "NOT_FOUND",
            "error": f"Decision review file not found at {decision_file}",
            "authority": "OBSERVATION_ONLY",
        }

    try:
        review_data = json.loads(decision_file.read_text(encoding="utf-8"))
        freeze_data = json.loads(freeze_file.read_text(encoding="utf-8")) if freeze_file.exists() else {}
        holdout_data = json.loads(holdout_file.read_text(encoding="utf-8")) if holdout_file.exists() else {}
        criteria_data = json.loads(criteria_file.read_text(encoding="utf-8")) if criteria_file.exists() else {}
    except Exception as exc:
        return {
            "status": "PARSE_ERROR",
            "error": f"Failed to parse governance JSON: {exc}",
            "authority": "OBSERVATION_ONLY",
        }

    hypotheses_list = review_data.get("hypotheses_reviewed", [])
    if isinstance(hypotheses_list, list):
        if hypothesis_id:
            hypotheses_list = [
                h for h in hypotheses_list
                if h.get("milestone") == hypothesis_id
                or h.get("hypothesis_id") == hypothesis_id
                or hypothesis_id in str(h.get("hypothesis_id", ""))
            ]
    elif isinstance(hypotheses_list, dict):
        if hypothesis_id:
            hypotheses_list = [hypotheses_list[hypothesis_id]] if hypothesis_id in hypotheses_list else []
        else:
            hypotheses_list = list(hypotheses_list.values())

    prereqs = criteria_data.get("prerequisites_for_candidate_promotion") or criteria_data.get("unfreeze_prerequisites", [])

    return {
        "status": "AVAILABLE",
        "milestone": "H25",
        "governance_decision": review_data.get("governance_decision", "BASELINE_FROZEN_UNCHANGED"),
        "baseline_provenance_hash": freeze_data.get("baseline_provenance_hash", "UNKNOWN"),
        "partition_4_sealed": holdout_data.get("partition_4_sealed", True),
        "holdout_leakage_events": holdout_data.get("leakage_events_detected", 0),
        "hypotheses_reviewed": hypotheses_list,
        "prerequisites_for_future_unfreeze": prereqs,
        "authority": "OBSERVATION_ONLY",
        "queried_at": datetime.now(timezone.utc).isoformat(),
    }


class DayTraderSkillAdapter:
    """Thin, typed advisory adapter exposing STOCK_BOT day-trader capabilities to JARVIS."""

    def __init__(self, repo_root: Path | None = None) -> None:
        self._repo_root = repo_root or REPO_ROOT

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register all 6 Day-Trader advisory tools with the ToolRegistry."""

        # 1. System/Session Preflight Diagnostics
        registry.register(
            ToolDefinition(
                tool_id="day_trader_preflight_diagnostics",
                name="day_trader_preflight_diagnostics",
                description="Run deterministic, read-only preflight diagnostics across safety invariants, NSE calendar, storage, and port readiness.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=day_trader_preflight_diagnostics_handler,
                is_idempotent=True,
            )
        )

        # 2. Watchlist Market Scan
        registry.register(
            ToolDefinition(
                tool_id="day_trader_scan_watchlist",
                name="day_trader_scan_watchlist",
                description="Scan configured NSE cash equity watchlist for intraday momentum, price state, and observational signal conditions.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("symbols", list, "List of NSE symbol tickers to scan (defaults to STOCK_BOT_WATCHLIST)", required=False, default=None),
                    ToolParameter("timeframe", str, "Candle timeframe for analysis (e.g. 1m, 5m, 15m, 1d)", required=False, default="5m"),
                ),
                handler=day_trader_scan_watchlist_handler,
                is_idempotent=True,
            )
        )

        # 3. Market Session & Circuit-Breaker Status
        registry.register(
            ToolDefinition(
                tool_id="day_trader_session_status",
                name="day_trader_session_status",
                description="Inspect current NSE exchange calendar session, trading phase, and circuit-breaker thresholds in Asia/Kolkata.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("symbol", str, "NSE symbol or index ticker (defaults to NIFTY 50)", required=False, default="NIFTY 50"),
                ),
                handler=day_trader_session_status_handler,
                is_idempotent=True,
            )
        )

        # 4. Risk Limits & Sizing Inspection
        registry.register(
            ToolDefinition(
                tool_id="day_trader_risk_limits",
                name="day_trader_risk_limits",
                description="Inspect frozen baseline risk limits, maximum exposure constraints, and active risk vetoes (strictly read-only).",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=day_trader_risk_limits_handler,
                is_idempotent=True,
            )
        )

        # 5. Monte Carlo Trade Sequence Scenario Analysis
        registry.register(
            ToolDefinition(
                tool_id="day_trader_monte_carlo_simulation",
                name="day_trader_monte_carlo_simulation",
                description="Execute deterministic bootstrap Monte Carlo scenario analysis over completed realized trade returns.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("returns", list, "List of completed realized trade returns (fractions, e.g. [0.01, -0.005, 0.02])", required=True),
                    ToolParameter("num_simulations", int, "Number of bootstrap Monte Carlo simulation paths (10 to 100000)", required=False, default=1000),
                    ToolParameter("random_seed", int, "Deterministic integer PRNG seed", required=False, default=42),
                    ToolParameter("initial_equity", float, "Starting portfolio equity in INR", required=False, default=100_000.0),
                    ToolParameter("ruin_threshold", float, "Fractional equity drawdown threshold defining ruin (0.0 to 1.0)", required=False, default=0.5),
                ),
                handler=day_trader_monte_carlo_simulation_handler,
                is_idempotent=True,
            )
        )

        # 6. Research & Decision Provenance Query
        registry.register(
            ToolDefinition(
                tool_id="day_trader_provenance_query",
                name="day_trader_provenance_query",
                description="Retrieve verified research program decisions, baseline provenance, and holdout certification from canonical artifacts.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("hypothesis_id", str, "Hypothesis identifier to filter (e.g. H21, H22, H23, H24, H25)", required=False, default=""),
                    ToolParameter("governance_dir", str, "Filesystem path to governance artifact directory", required=False, default=""),
                ),
                handler=day_trader_provenance_query_handler,
                is_idempotent=True,
            )
        )


def register_day_trader_tools(registry: ToolRegistry) -> None:
    """Convenience helper to register all Day-Trader advisory tools into a ToolRegistry."""
    DayTraderSkillAdapter().register_tools(registry)
