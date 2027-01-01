"""Top 3 Intraday Stock Selection Engine for STOCK_BOT.

Evaluates every stock in the configured universe against strict model, strategy,
risk, and data-freshness gates, and deterministically ranks eligible candidates
to select the top 3 (or fewer) intraday trading opportunities.

Safety and Causal Boundaries:
- OBSERVATION_ONLY authority permanently enforced.
- LIVE BROKER LOCKED: zero broker orders or execution mutations.
- Preserves point-in-time causal data integrity; rejects look-ahead timestamps.
- Quality over quantity: never forces 3 stocks if fewer qualify.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

import pandas as pd

from market.data.historical.nse_calendar import NSETradingCalendar


def get_next_trading_day(calendar: NSETradingCalendar, current_date: date) -> date:
    """Find the next official trading date on the NSE calendar."""
    candidate = current_date + timedelta(days=1)
    for _ in range(60):
        if calendar.is_trading_day(candidate):
            return candidate
        candidate += timedelta(days=1)
    return candidate


class SessionLifecycleState(str, Enum):
    """Explicit lifecycle states for the NSE intraday session clock."""

    PRE_MARKET = "PRE_MARKET"
    MARKET_OPEN = "MARKET_OPEN"
    ENTRY_WINDOW = "ENTRY_WINDOW"
    ENTRY_CUTOFF_REACHED = "ENTRY_CUTOFF_REACHED"
    FLATTENING_WINDOW = "FLATTENING_WINDOW"
    MARKET_CLOSED = "MARKET_CLOSED"
    NON_TRADING_DAY = "NON_TRADING_DAY"


class SetupDecisionState(str, Enum):
    """Authoritative decision state for an intraday candidate evaluation.
    
    Strictly separates model prediction, potential setup, and actionable setup:
    - QUALIFIED_SETUP: All mandatory gates pass (data, edge, trigger, geometry, rr, risk, time, structure).
    - PENDING_TRIGGER: Directional opportunity exists & geometry valid, but trigger has not occurred.
    - INSUFFICIENT_TIME: Setup cannot be safely managed before mandatory intraday flattening (15:15 IST).
    - EXPIRED_SETUP: Setup validity window has elapsed.
    - INVALIDATED_SETUP: Market conditions invalidated the setup (e.g. price breached stop or target).
    - RISK_REJECTED: Risk engine rejected the candidate.
    - ENTRY_BLOCKED_BY_RESISTANCE: Long entry blocked directly below or inside significant resistance.
    - ENTRY_BLOCKED_BY_SUPPORT: Short entry blocked directly above or inside significant support.
    - ENTRY_BLOCKED_BY_MARKET_STRUCTURE: Entry blocked by higher timeframe structural conflict or obstacle.
    - NO_TRADE: No valid setup exists (no edge, invalid price/data, or no strategy direction).
    """

    QUALIFIED_SETUP = "QUALIFIED_SETUP"
    PENDING_TRIGGER = "PENDING_TRIGGER"
    INSUFFICIENT_TIME = "INSUFFICIENT_TIME"
    EXPIRED_SETUP = "EXPIRED_SETUP"
    INVALIDATED_SETUP = "INVALIDATED_SETUP"
    RISK_REJECTED = "RISK_REJECTED"
    ENTRY_BLOCKED_BY_RESISTANCE = "ENTRY_BLOCKED_BY_RESISTANCE"
    ENTRY_BLOCKED_BY_SUPPORT = "ENTRY_BLOCKED_BY_SUPPORT"
    ENTRY_BLOCKED_BY_OBSTACLE = "ENTRY_BLOCKED_BY_OBSTACLE"
    ENTRY_BLOCKED_BY_MARKET_STRUCTURE = "ENTRY_BLOCKED_BY_MARKET_STRUCTURE"
    NO_TRADE = "NO_TRADE"


@dataclass(frozen=True, slots=True)
class SessionTimeEvaluation:
    """Detailed time-aware evaluation of an exchange-local session timestamp."""

    local_time: datetime
    exchange_date: str
    session_phase: str  # "PRE_MARKET", "OPEN_SESSION", "POST_CUTOFF", "POST_FLATTEN", "MARKET_CLOSED", "WEEKEND", "NON_TRADING_DAY"
    is_trading_day: bool
    is_session_open: bool
    is_before_cutoff: bool
    remaining_seconds_to_flatten: float
    remaining_minutes_to_flatten: float
    mandatory_flatten_time_str: str  # e.g. "15:15 IST"
    entry_cutoff_time_str: str       # e.g. "14:45 IST"
    market_close_time_str: str       # e.g. "15:30 IST"
    lifecycle_state: str = SessionLifecycleState.ENTRY_WINDOW.value
    operational_status: str = "READY"
    next_eligible_session: str | None = None
    rejection_reason: str | None = None
    can_qualify_new_setups: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "local_time": self.local_time.isoformat(),
            "exchange_date": self.exchange_date,
            "session_phase": self.session_phase,
            "lifecycle_state": self.lifecycle_state,
            "operational_status": self.operational_status,
            "next_eligible_session": self.next_eligible_session,
            "is_trading_day": self.is_trading_day,
            "is_session_open": self.is_session_open,
            "is_before_cutoff": self.is_before_cutoff,
            "remaining_seconds_to_flatten": round(self.remaining_seconds_to_flatten, 1),
            "remaining_minutes_to_flatten": round(self.remaining_minutes_to_flatten, 1),
            "mandatory_flatten_time": self.mandatory_flatten_time_str,
            "entry_cutoff_time": self.entry_cutoff_time_str,
            "market_close_time": self.market_close_time_str,
            "rejection_reason": self.rejection_reason,
            "can_qualify_new_setups": self.can_qualify_new_setups,
        }


@dataclass(frozen=True, slots=True)
class SessionTimingRules:
    """Deterministic NSE intraday session timing constraints and boundaries.
    
    Key Invariant:
    Positions must be flattened by 15:15 IST (mandatory broker cutoff).
    The nominal 15:30 close is NEVER used as the trade management horizon.
    """

    exchange_tz: str = "Asia/Kolkata"
    market_open_time: str = "09:15"          # 09:15:00 IST: Official opening bell
    entry_cutoff_time: str = "14:45"         # 14:45:00 IST: Strict entry cutoff (30m before 15:15)
    mandatory_flatten_time: str = "15:15"    # 15:15:00 IST: Intraday position flattening deadline
    market_close_time: str = "15:30"         # 15:30:00 IST: Official cash market close
    min_management_minutes: float = 30.0     # Minimum 30 mins required between entry and 15:15 flattening
    setup_validity_minutes: float = 15.0     # Setup valid for 15 minutes without trigger confirmation
    enforce_trading_day: bool = True         # Disallow weekends / holidays unless disabled
    enforce_market_hours: bool = True        # Enforce 09:15 to 14:45 intraday entry window

    def evaluate_session_time(self, dt: datetime | None) -> SessionTimeEvaluation:
        """Evaluate session time relative to NSE intraday trading horizons."""
        tz = ZoneInfo(self.exchange_tz)
        if dt is None:
            local_dt = datetime.now(tz)
        elif dt.tzinfo is None:
            local_dt = dt.replace(tzinfo=tz)
        else:
            local_dt = dt.astimezone(tz)

        d = local_dt.date()
        calendar = NSETradingCalendar()
        is_trading = calendar.is_trading_day(d)
        is_weekend = local_dt.weekday() in (5, 6)
        is_holiday = d in calendar.holidays

        # Check trading day (weekends and official NSE calendar holidays)
        if (not is_trading) and self.enforce_trading_day:
            next_date = get_next_trading_day(calendar, d)
            next_session_str = f"{next_date.isoformat()} 09:15 IST"
            day_type = "weekends (Saturday/Sunday)" if is_weekend else f"NSE holiday ({d.isoformat()})"
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="WEEKEND" if is_weekend else "NON_TRADING_DAY",
                lifecycle_state=SessionLifecycleState.NON_TRADING_DAY.value,
                operational_status="NON_TRADING_DAY",
                next_eligible_session=next_session_str,
                is_trading_day=False,
                is_session_open=False,
                is_before_cutoff=False,
                remaining_seconds_to_flatten=0.0,
                remaining_minutes_to_flatten=0.0,
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=f"Exchange is closed on {day_type}; zero intraday trading time. Next session opens {next_session_str}.",
                can_qualify_new_setups=False,
            )

        # Parse boundaries for this date
        open_h, open_m = map(int, self.market_open_time.split(":"))
        cutoff_h, cutoff_m = map(int, self.entry_cutoff_time.split(":"))
        flatten_h, flatten_m = map(int, self.mandatory_flatten_time.split(":"))
        close_h, close_m = map(int, self.market_close_time.split(":"))

        open_dt = datetime(d.year, d.month, d.day, open_h, open_m, 0, tzinfo=tz)
        cutoff_dt = datetime(d.year, d.month, d.day, cutoff_h, cutoff_m, 0, tzinfo=tz)
        flatten_dt = datetime(d.year, d.month, d.day, flatten_h, flatten_m, 0, tzinfo=tz)
        close_dt = datetime(d.year, d.month, d.day, close_h, close_m, 0, tzinfo=tz)

        rem_sec = (flatten_dt - local_dt).total_seconds()
        rem_min = rem_sec / 60.0

        if not self.enforce_market_hours:
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="OPEN_SESSION",
                lifecycle_state=SessionLifecycleState.ENTRY_WINDOW.value,
                operational_status="READY",
                next_eligible_session=None,
                is_trading_day=True,
                is_session_open=True,
                is_before_cutoff=True,
                remaining_seconds_to_flatten=max(0.0, rem_sec),
                remaining_minutes_to_flatten=max(0.0, round(rem_min, 1)),
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=None,
                can_qualify_new_setups=True,
            )

        if local_dt < open_dt:
            next_session_str = f"{d.isoformat()} 09:15 IST"
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="PRE_MARKET",
                lifecycle_state=SessionLifecycleState.PRE_MARKET.value,
                operational_status="PRE_MARKET",
                next_eligible_session=next_session_str,
                is_trading_day=True,
                is_session_open=False,
                is_before_cutoff=False,
                remaining_seconds_to_flatten=rem_sec,
                remaining_minutes_to_flatten=round(rem_min, 1),
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=f"Exchange session not open yet (opens at {self.market_open_time} IST). Next session: {next_session_str}.",
                can_qualify_new_setups=False,
            )
        elif local_dt >= close_dt:
            next_date = get_next_trading_day(calendar, d)
            next_session_str = f"{next_date.isoformat()} 09:15 IST"
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="MARKET_CLOSED",
                lifecycle_state=SessionLifecycleState.MARKET_CLOSED.value,
                operational_status="MARKET_CLOSED",
                next_eligible_session=next_session_str,
                is_trading_day=True,
                is_session_open=False,
                is_before_cutoff=False,
                remaining_seconds_to_flatten=0.0,
                remaining_minutes_to_flatten=0.0,
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=f"Exchange cash market is closed for the day (closed at {self.market_close_time} IST). Next trading session: {next_session_str}.",
                can_qualify_new_setups=False,
            )
        elif local_dt >= flatten_dt:
            next_date = get_next_trading_day(calendar, d)
            next_session_str = f"{next_date.isoformat()} 09:15 IST"
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="POST_FLATTEN",
                lifecycle_state=SessionLifecycleState.FLATTENING_WINDOW.value,
                operational_status="ENTRY_CUTOFF_PASSED",
                next_eligible_session=next_session_str,
                is_trading_day=True,
                is_session_open=True,
                is_before_cutoff=False,
                remaining_seconds_to_flatten=0.0,
                remaining_minutes_to_flatten=0.0,
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=f"Past mandatory intraday flattening cutoff ({self.mandatory_flatten_time} IST); positions must be closed. Entry cutoff passed. Next session: {next_session_str}.",
                can_qualify_new_setups=False,
            )
        elif local_dt > cutoff_dt or rem_min < self.min_management_minutes:
            next_date = get_next_trading_day(calendar, d)
            next_session_str = f"{next_date.isoformat()} 09:15 IST"
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="POST_CUTOFF",
                lifecycle_state=SessionLifecycleState.ENTRY_CUTOFF_REACHED.value,
                operational_status="ENTRY_CUTOFF_PASSED",
                next_eligible_session=next_session_str,
                is_trading_day=True,
                is_session_open=True,
                is_before_cutoff=False,
                remaining_seconds_to_flatten=rem_sec,
                remaining_minutes_to_flatten=round(rem_min, 1),
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=(
                    f"Insufficient session time: remaining time ({rem_min:.1f}m) is below minimum "
                    f"trade-management threshold ({self.min_management_minutes:.0f}m before {self.mandatory_flatten_time} IST flattening). Entry cutoff passed at {self.entry_cutoff_time} IST. Next session: {next_session_str}."
                ),
                can_qualify_new_setups=False,
            )
        elif local_dt == open_dt:
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="OPEN_SESSION",
                lifecycle_state=SessionLifecycleState.MARKET_OPEN.value,
                operational_status="READY",
                next_eligible_session=None,
                is_trading_day=True,
                is_session_open=True,
                is_before_cutoff=True,
                remaining_seconds_to_flatten=rem_sec,
                remaining_minutes_to_flatten=round(rem_min, 1),
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=None,
                can_qualify_new_setups=True,
            )
        else:
            return SessionTimeEvaluation(
                local_time=local_dt,
                exchange_date=str(d),
                session_phase="OPEN_SESSION",
                lifecycle_state=SessionLifecycleState.ENTRY_WINDOW.value,
                operational_status="READY",
                next_eligible_session=None,
                is_trading_day=True,
                is_session_open=True,
                is_before_cutoff=True,
                remaining_seconds_to_flatten=rem_sec,
                remaining_minutes_to_flatten=round(rem_min, 1),
                mandatory_flatten_time_str=f"{self.mandatory_flatten_time} IST",
                entry_cutoff_time_str=f"{self.entry_cutoff_time} IST",
                market_close_time_str=f"{self.market_close_time} IST",
                rejection_reason=None,
                can_qualify_new_setups=True,
            )


def _finite_float(val: Any, default: float | None = None) -> float | None:
    if val is None:
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _parse_ts(val: Any) -> datetime | None:
    if val is None:
        return None
    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if not math.isfinite(val) or val <= 0:
            return None
        if 1e11 <= val <= 3e13:
            return datetime.fromtimestamp(val / 1000.0, tz=timezone.utc)
        elif 1e9 <= val <= 3e9:
            return datetime.fromtimestamp(val, tz=timezone.utc)
        return None
    if isinstance(val, pd.Timestamp):
        if pd.isna(val):
            return None
        dt = val.to_pydatetime()
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    if isinstance(val, datetime):
        return val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)
    try:
        s = str(val).strip()
        if not s:
            return None
        try:
            num = float(s)
            if math.isfinite(num) and num > 0:
                if 1e11 <= num <= 3e13:
                    return datetime.fromtimestamp(num / 1000.0, tz=timezone.utc)
                elif 1e9 <= num <= 3e9:
                    return datetime.fromtimestamp(num, tz=timezone.utc)
        except (ValueError, OverflowError):
            pass
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def to_ist_iso(val: Any) -> str | None:
    """Normalize any parseable timestamp to ISO-8601 with Asia/Kolkata (+05:30) offset."""
    dt = _parse_ts(val)
    if dt is None:
        return None
    return dt.astimezone(ZoneInfo("Asia/Kolkata")).isoformat()


COMPANY_NAME_REGISTRY: dict[str, str] = {
    "RELIANCE": "Reliance Industries Ltd",
    "TCS": "Tata Consultancy Services Ltd",
    "INFY": "Infosys Ltd",
    "HDFCBANK": "HDFC Bank Ltd",
    "ICICIBANK": "ICICI Bank Ltd",
    "ITC": "ITC Limited",
    "SBIN": "State Bank of India",
    "BHARTIARTL": "Bharti Airtel Ltd",
    "LT": "Larsen & Toubro Ltd",
    "KOTAKBANK": "Kotak Mahindra Bank Ltd",
    "HINDUNILVR": "Hindustan Unilever Ltd",
    "AXISBANK": "Axis Bank Ltd",
    "BAJFINANCE": "Bajaj Finance Ltd",
    "ASIANPAINT": "Asian Paints Ltd",
    "MARUTI": "Maruti Suzuki India Ltd",
    "SUNPHARMA": "Sun Pharmaceutical Industries Ltd",
    "TITAN": "Titan Company Ltd",
    "ULTRACEMCO": "UltraTech Cement Ltd",
    "WIPRO": "Wipro Ltd",
    "TATAMOTORS": "Tata Motors Ltd",
    "EICHERMOT": "Eicher Motors Ltd",
    "NIFTY 50": "NIFTY 50 Benchmark Index",
    "NIFTY50": "NIFTY 50 Benchmark Index",
}


@dataclass(frozen=True, slots=True)
class CandidateRankingWeights:
    """Deterministic weights for scoring eligible intraday candidates.

    All weights are strictly non-negative and sum to exactly 1.0.
    """

    model_prob: float = 0.35
    predictive_edge: float = 0.25
    risk_reward: float = 0.20
    confidence: float = 0.10
    regime_alignment: float = 0.10

    def __post_init__(self) -> None:
        vals = (
            self.model_prob,
            self.predictive_edge,
            self.risk_reward,
            self.confidence,
            self.regime_alignment,
        )
        if any(v < 0.0 for v in vals):
            raise ValueError("Ranking weights must be non-negative")
        if not math.isclose(sum(vals), 1.0, rel_tol=1e-5, abs_tol=1e-5):
            raise ValueError("Ranking weights must sum to exactly 1.0")

    def as_dict(self) -> dict[str, float]:
        return {
            "model_prob": self.model_prob,
            "predictive_edge": self.predictive_edge,
            "risk_reward": self.risk_reward,
            "confidence": self.confidence,
            "regime_alignment": self.regime_alignment,
        }


@dataclass(frozen=True, slots=True)
class CandidateRejection:
    """Traceable reason why a symbol failed intraday qualification."""

    symbol: str
    reason_code: str
    reason_description: str
    decision_state: str = SetupDecisionState.NO_TRADE.value
    observed_state: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "reason_code": self.reason_code,
            "reason_description": self.reason_description,
            "decision_state": self.decision_state,
            "observed_state": dict(self.observed_state),
        }


@dataclass(frozen=True, slots=True)
class RankedIntradayCandidate:
    """One of up to three model-selected intraday stock candidates."""

    rank: int
    symbol: str
    company_name: str
    direction: str  # "LONG" or "SHORT"
    ranking_score: float
    score_meaning: str
    predicted_class: str
    probabilities: Mapping[str, float]
    model_version: str
    calibration_version: str | None
    selection_rationale: str
    current_price: float
    timestamp: str
    entry_price: float | None
    stop_loss: float | None
    target_price: float | None
    risk_reward: float | None
    data_freshness: str
    freshness_age_seconds: float | None
    strategy_status: str
    risk_status: str
    decision_state: str = SetupDecisionState.QUALIFIED_SETUP.value
    entry_trigger_status: str = "TRIGGERED"
    remaining_trading_minutes: float | None = None
    mandatory_flatten_time: str = "15:15 IST"
    setup_expiry_time: str | None = None
    confidence: float | None = None
    paper_order_status: str | None = None
    trade_id: str | None = None
    regime: str | None = None
    provenance: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "symbol": self.symbol,
            "company_name": self.company_name,
            "direction": self.direction,
            "ranking_score": round(self.ranking_score, 4),
            "score_meaning": self.score_meaning,
            "predicted_class": self.predicted_class,
            "probabilities": dict(self.probabilities),
            "model_version": self.model_version,
            "calibration_version": self.calibration_version,
            "selection_rationale": self.selection_rationale,
            "current_price": self.current_price,
            "price": self.current_price,
            "timestamp": self.timestamp,
            "entry_price": self.entry_price,
            "entry_reference": self.entry_price,
            "stop_loss": self.stop_loss,
            "stop_reference": self.stop_loss,
            "target_price": self.target_price,
            "target_reference": self.target_price,
            "risk_reward": self.risk_reward,
            "data_freshness": self.data_freshness,
            "freshness_age_seconds": self.freshness_age_seconds,
            "strategy_status": self.strategy_status,
            "strategy": self.direction,
            "risk_status": self.risk_status,
            "decision_state": self.decision_state,
            "entry_trigger_status": self.entry_trigger_status,
            "remaining_trading_minutes": self.remaining_trading_minutes,
            "mandatory_flatten_time": self.mandatory_flatten_time,
            "setup_expiry_time": self.setup_expiry_time,
            "confidence": self.confidence,
            "paper_order_status": self.paper_order_status,
            "trade_id": self.trade_id,
            "regime": self.regime,
            "long_success": self.probabilities.get("LONG_SUCCESS"),
            "short_success": self.probabilities.get("SHORT_SUCCESS"),
            "no_edge": self.probabilities.get("NO_EDGE"),
            "provenance": dict(self.provenance),
        }


@dataclass(frozen=True, slots=True)
class TopIntradaySelectionResult:
    """Complete output of the Top 3 Intraday Stock Selection Engine."""

    timestamp: str | None
    status: str  # "QUALIFIED_PICKS_FOUND" or "NO_QUALIFIED_OPPORTUNITY"
    candidates: tuple[RankedIntradayCandidate, ...]
    rejections: tuple[CandidateRejection, ...]
    evaluated_count: int
    qualified_count: int
    session_timing: Mapping[str, Any] = field(default_factory=dict)
    authority: str = "OBSERVATION_ONLY"
    weights: Mapping[str, float] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "status": self.status,
            "candidates": [c.as_dict() for c in self.candidates],
            "rejections": [r.as_dict() for r in self.rejections],
            "evaluated_count": self.evaluated_count,
            "qualified_count": self.qualified_count,
            "session_timing": dict(self.session_timing),
            "authority": self.authority,
            "weights": dict(self.weights),
        }


class TopIntradaySelectionEngine:
    """Model-driven ranking and selection engine for Top 3 intraday stocks.
    
    Upgraded with mandatory time-aware session eligibility, strategy entry trigger
    validation, setup expiry tracking, and explicit decision state semantics.
    """

    def __init__(
        self,
        weights: CandidateRankingWeights | None = None,
        max_candidates: int = 3,
        max_data_age_seconds: float = 300.0,
        timing_rules: SessionTimingRules | None = None,
        enforce_session_timing: bool = True,
    ) -> None:
        self.weights = weights or CandidateRankingWeights()
        self.max_candidates = max_candidates
        self.max_data_age_seconds = max_data_age_seconds
        self.timing_rules = timing_rules or SessionTimingRules()
        self.enforce_session_timing = enforce_session_timing

    def select(
        self,
        observations: Sequence[Mapping[str, Any]],
        *,
        as_of: Any = None,
        enforce_session_timing: bool | None = None,
    ) -> TopIntradaySelectionResult:
        """Evaluate and rank all symbol observations to select up to 3 candidates."""
        as_of_dt = _parse_ts(as_of)
        if as_of_dt is None:
            # Authoritative exchange time: derive from observations if present
            obs_times = []
            for r in observations:
                if isinstance(r, Mapping):
                    t = _parse_ts(r.get("timestamp") or r.get("decision_time") or r.get("candle_time") or r.get("observed_at"))
                    if t is not None:
                        obs_times.append(t)
            if obs_times:
                as_of_dt = max(obs_times)
        as_of_iso = as_of_dt.isoformat() if as_of_dt else None

        do_enforce_timing = (
            self.enforce_session_timing if enforce_session_timing is None else enforce_session_timing
        )

        time_eval = self.timing_rules.evaluate_session_time(as_of_dt)

        # 1. Deduplicate by symbol keeping latest observation
        deduped: dict[str, Mapping[str, Any]] = {}
        for row in observations:
            sym = str(row.get("symbol", "")).strip().upper()
            if not sym:
                continue
            existing = deduped.get(sym)
            if existing is None:
                deduped[sym] = row
            else:
                ts_curr = _parse_ts(row.get("timestamp"))
                ts_exist = _parse_ts(existing.get("timestamp"))
                if ts_curr and ts_exist and ts_curr > ts_exist:
                    deduped[sym] = row

        evaluated_symbols = tuple(sorted(deduped.keys()))
        evaluated_count = len(evaluated_symbols)

        eligible_evaluations: list[tuple[float, float, str, RankedIntradayCandidate]] = []
        rejections: list[CandidateRejection] = []

        for sym in evaluated_symbols:
            row = deduped[sym]
            rejection = self._evaluate_eligibility(
                row,
                as_of_dt=as_of_dt,
                time_eval=time_eval,
                do_enforce_timing=do_enforce_timing,
            )
            if rejection is not None:
                rejections.append(rejection)
                continue

            # Candidate passed all hard gates: calculate deterministic score
            candidate = self._score_candidate(
                row,
                as_of_dt=as_of_dt,
                time_eval=time_eval,
            )
            # Tuple for sorting: (-score, -risk_reward, symbol)
            rr_val = candidate.risk_reward if candidate.risk_reward is not None else 0.0
            eligible_evaluations.append((-candidate.ranking_score, -rr_val, sym, candidate))

        # 2. Sort deterministically
        eligible_evaluations.sort(key=lambda item: (item[0], item[1], item[2]))
        qualified_count = len(eligible_evaluations)

        # 3. Take up to max_candidates (Top 3)
        top_candidates: list[RankedIntradayCandidate] = []
        for rank_idx, (_, _, _, cand) in enumerate(eligible_evaluations[:self.max_candidates], 1):
            # Assign final rank 1, 2, or 3
            ranked_cand = RankedIntradayCandidate(
                rank=rank_idx,
                symbol=cand.symbol,
                company_name=cand.company_name,
                direction=cand.direction,
                ranking_score=cand.ranking_score,
                score_meaning=cand.score_meaning,
                predicted_class=cand.predicted_class,
                probabilities=cand.probabilities,
                model_version=cand.model_version,
                calibration_version=cand.calibration_version,
                selection_rationale=cand.selection_rationale,
                current_price=cand.current_price,
                timestamp=cand.timestamp,
                entry_price=cand.entry_price,
                stop_loss=cand.stop_loss,
                target_price=cand.target_price,
                risk_reward=cand.risk_reward,
                data_freshness=cand.data_freshness,
                freshness_age_seconds=cand.freshness_age_seconds,
                strategy_status=cand.strategy_status,
                risk_status=cand.risk_status,
                decision_state=cand.decision_state,
                entry_trigger_status=cand.entry_trigger_status,
                remaining_trading_minutes=cand.remaining_trading_minutes,
                mandatory_flatten_time=cand.mandatory_flatten_time,
                setup_expiry_time=cand.setup_expiry_time,
                confidence=cand.confidence,
                paper_order_status=cand.paper_order_status,
                trade_id=cand.trade_id,
                regime=cand.regime,
                provenance=cand.provenance,
            )
            top_candidates.append(ranked_cand)

        # 4. If any qualified candidates fall beyond top_candidates (e.g. rank 4+),
        # record them in rejections as rank-cutoff exclusions.
        for rank_idx, (_, _, sym, cand) in enumerate(eligible_evaluations[self.max_candidates:], self.max_candidates + 1):
            rejections.append(
                CandidateRejection(
                    symbol=sym,
                    reason_code="RANK_CAP_EXCEEDED",
                    reason_description=(
                        f"Qualified with composite score {cand.ranking_score:.4f} but ranked #{rank_idx}; "
                        f"only top {self.max_candidates} selections displayed."
                    ),
                    decision_state=SetupDecisionState.QUALIFIED_SETUP.value,
                    observed_state={"score": cand.ranking_score, "rank": rank_idx},
                )
            )

        status = "QUALIFIED_PICKS_FOUND" if top_candidates else "NO_QUALIFIED_OPPORTUNITY"

        return TopIntradaySelectionResult(
            timestamp=as_of_iso,
            status=status,
            candidates=tuple(top_candidates),
            rejections=tuple(sorted(rejections, key=lambda r: r.symbol)),
            evaluated_count=evaluated_count,
            qualified_count=qualified_count,
            session_timing=time_eval.as_dict(),
            authority="OBSERVATION_ONLY",
            weights=self.weights.as_dict(),
        )

    def _evaluate_eligibility(
        self,
        row: Mapping[str, Any],
        as_of_dt: datetime | None,
        time_eval: SessionTimeEvaluation | None = None,
        do_enforce_timing: bool = True,
    ) -> CandidateRejection | None:
        """Verify all non-negotiable hard gates for an intraday candidate."""
        sym = str(row.get("symbol", "")).strip().upper()

        # Gate 1: Price validity
        price = _finite_float(row.get("price"))
        if price is None or price <= 0.0:
            return CandidateRejection(
                symbol=sym,
                reason_code="INVALID_OR_MISSING_PRICE",
                reason_description="Market price is missing or not a positive finite number.",
                decision_state=SetupDecisionState.NO_TRADE.value,
                observed_state={"price": row.get("price")},
            )

        # Gate 2: Timestamp validity and point-in-time check
        raw_ts = row.get("timestamp")
        if raw_ts is None:
            raw_ts = row.get("decision_time") or row.get("candle_time") or row.get("observed_at")
        row_dt = _parse_ts(raw_ts)
        if row_dt is None:
            return CandidateRejection(
                symbol=sym,
                reason_code="INVALID_TIMESTAMP",
                reason_description="Observation timestamp is missing or malformed.",
                decision_state=SetupDecisionState.NO_TRADE.value,
                observed_state={"timestamp": raw_ts},
            )

        # Reject look-ahead future timestamps (> 2.0s in future relative to as_of)
        if as_of_dt is not None:
            future_skew = (row_dt - as_of_dt).total_seconds()
            if future_skew > 2.0:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="LOOKAHEAD_TIMESTAMP_VIOLATION",
                    reason_description=f"Timestamp lies in the future ({future_skew:.1f}s skew); violates point-in-time causality.",
                    decision_state=SetupDecisionState.NO_TRADE.value,
                    observed_state={"timestamp": raw_ts, "as_of": as_of_dt.isoformat()},
                )

            # Gate 3: Data Freshness check
            age_seconds = (as_of_dt - row_dt).total_seconds()
            if age_seconds > self.max_data_age_seconds:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="STALE_MARKET_DATA",
                    reason_description=(
                        f"Data age ({age_seconds:.0f}s) exceeds the maximum allowed freshness window "
                        f"({self.max_data_age_seconds:.0f}s)."
                    ),
                    decision_state=SetupDecisionState.NO_TRADE.value,
                    observed_state={"age_seconds": round(age_seconds, 1)},
                )

        # Gate 4: Directional Strategy Qualification
        strat = str(row.get("strategy", "NO_TRADE")).strip().upper()
        disp_sig = str(row.get("display_signal", "WAIT")).strip().upper()
        row_dir = str(row.get("direction", "")).strip().upper()

        direction: str | None = None
        if strat in {"LONG", "BUY"} or disp_sig == "BUY" or row_dir == "LONG":
            direction = "LONG"
        elif strat in {"SHORT", "SELL"} or disp_sig == "SELL" or row_dir == "SHORT":
            direction = "SHORT"

        if direction is None:
            strat_reason = str(row.get("strategy_reason", "")).strip() or "No directional breakout or momentum setup."
            return CandidateRejection(
                symbol=sym,
                reason_code="STRATEGY_NO_TRADE",
                reason_description=f"Strategy direction is {strat}; {strat_reason}",
                decision_state=SetupDecisionState.NO_TRADE.value,
                observed_state={"strategy": strat, "display_signal": disp_sig},
            )

        # Gate 5: Trade Level Geometry & Pricing
        entry = _finite_float(row.get("entry_reference"))
        if entry is None:
            entry = _finite_float(row.get("entry_price")) or _finite_float(row.get("entry"))

        stop = _finite_float(row.get("stop_reference"))
        if stop is None:
            stop = _finite_float(row.get("stop_loss")) or _finite_float(row.get("stop"))

        target = _finite_float(row.get("target_reference"))
        if target is None:
            target = _finite_float(row.get("target_price")) or _finite_float(row.get("target"))

        if entry is None or entry <= 0:
            return CandidateRejection(
                symbol=sym,
                reason_code="MISSING_ENTRY_LEVEL",
                reason_description="Valid positive entry price level is required.",
                decision_state=SetupDecisionState.NO_TRADE.value,
                observed_state={"entry_reference": row.get("entry_reference") or row.get("entry_price") or row.get("entry")},
            )
        if stop is None or stop <= 0:
            return CandidateRejection(
                symbol=sym,
                reason_code="MISSING_STOP_LEVEL",
                reason_description="Valid positive stop-loss level is required.",
                decision_state=SetupDecisionState.NO_TRADE.value,
                observed_state={"stop_reference": row.get("stop_reference") or row.get("stop_loss") or row.get("stop")},
            )
        if target is None or target <= 0:
            return CandidateRejection(
                symbol=sym,
                reason_code="MISSING_TARGET_LEVEL",
                reason_description="Valid positive target price level is required.",
                decision_state=SetupDecisionState.NO_TRADE.value,
                observed_state={"target_reference": row.get("target_reference") or row.get("target_price") or row.get("target")},
            )

        if direction == "LONG":
            if not (stop < entry < target):
                return CandidateRejection(
                    symbol=sym,
                    reason_code="INVALID_LONG_GEOMETRY",
                    reason_description=f"Long geometry violated: requires stop ({stop:.2f}) < entry ({entry:.2f}) < target ({target:.2f}).",
                    decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                    observed_state={"stop": stop, "entry": entry, "target": target},
                )
        elif direction == "SHORT":
            if not (target < entry < stop):
                return CandidateRejection(
                    symbol=sym,
                    reason_code="INVALID_SHORT_GEOMETRY",
                    reason_description=f"Short geometry violated: requires target ({target:.2f}) < entry ({entry:.2f}) < stop ({stop:.2f}).",
                    decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                    observed_state={"stop": stop, "entry": entry, "target": target},
                )

        risk_dist = abs(entry - stop)
        reward_dist = abs(target - entry)
        if risk_dist <= 0:
            return CandidateRejection(
                symbol=sym,
                reason_code="ZERO_RISK_DISTANCE",
                reason_description="Stop distance is zero or invalid.",
                decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                observed_state={"risk_distance": risk_dist},
            )

        rr = reward_dist / risk_dist
        if rr < 1.0:
            return CandidateRejection(
                symbol=sym,
                reason_code="INSUFFICIENT_RISK_REWARD",
                reason_description=f"Risk/reward ratio ({rr:.2f}R) is below minimum required 1.00R.",
                decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                observed_state={"risk_reward": round(rr, 2)},
            )

        # Gate 5b: Market Structure Entry Confirmation Gate
        ms_st = str(row.get("market_structure_status") or row.get("setup_status") or "").strip().upper()
        if not ms_st and ("candles" in row or "candles_5m" in row):
            try:
                from trading.market_structure import get_market_structure_service
                _ms_srv = get_market_structure_service()
                _c_list = row.get("candles_5m") or row.get("candles") or []
                if _c_list and isinstance(_c_list, (list, tuple)):
                    _ms_res = _ms_srv.evaluate(
                        symbol=sym,
                        current_price=price,
                        directional_bias=direction,
                        candles_5m=list(_c_list),
                        vwap=_finite_float(row.get("vwap")),
                        rvol=_finite_float(row.get("rvol")),
                        is_candle_closed=True,
                    )
                    ms_st = _ms_res.decision_status.value
                    if not _ms_res.entry_eligible and "BLOCKED" in ms_st:
                        row["market_structure_status"] = ms_st
                        row["market_structure_blocked"] = True
                        row["market_structure_explanation"] = _ms_res.explanation
                        row["is_entry_eligible"] = False
            except Exception:
                pass

        if (
            ms_st in (
                "ENTRY_BLOCKED_BY_RESISTANCE",
                "ENTRY_BLOCKED_BY_SUPPORT",
                "ENTRY_BLOCKED_BY_OBSTACLE",
                "ENTRY_BLOCKED_BY_MARKET_STRUCTURE",
            )
            or row.get("market_structure_blocked") is True
            or (row.get("is_entry_eligible") is False and ms_st.startswith("ENTRY_BLOCKED"))
        ):
            dec_state = (
                SetupDecisionState.ENTRY_BLOCKED_BY_RESISTANCE.value
                if "RESISTANCE" in ms_st
                else (
                    SetupDecisionState.ENTRY_BLOCKED_BY_SUPPORT.value
                    if "SUPPORT" in ms_st
                    else (
                        SetupDecisionState.ENTRY_BLOCKED_BY_OBSTACLE.value
                        if "OBSTACLE" in ms_st
                        else SetupDecisionState.ENTRY_BLOCKED_BY_MARKET_STRUCTURE.value
                    )
                )
            )
            ms_expl = str(row.get("market_structure_explanation") or row.get("explanation") or f"Entry blocked by market structure: {ms_st}.")
            return CandidateRejection(
                symbol=sym,
                reason_code=ms_st or "ENTRY_BLOCKED_BY_MARKET_STRUCTURE",
                reason_description=ms_expl,
                decision_state=dec_state,
                observed_state={"market_structure_status": ms_st},
            )

        # Gate 6: Risk Engine Approval
        risk_st = str(row.get("risk_status", "UNKNOWN")).strip().upper()
        if risk_st != "APPROVED":
            risk_reason = str(row.get("risk_reason", "")).strip() or "Risk engine approval not granted."
            return CandidateRejection(
                symbol=sym,
                reason_code="RISK_CHECK_FAILED",
                reason_description=f"Risk status is {risk_st}: {risk_reason}",
                decision_state=SetupDecisionState.RISK_REJECTED.value,
                observed_state={"risk_status": risk_st, "risk_reason": risk_reason},
            )

        # Gate 7: Model Predictive Edge Threshold (A prediction alone is NOT a setup, but lack of edge means NO_TRADE)
        long_p = _finite_float(row.get("long_success"), 0.0) or 0.0
        short_p = _finite_float(row.get("short_success"), 0.0) or 0.0
        no_edge = _finite_float(row.get("no_edge"), 0.0) or 0.0

        pred_cls_raw = row.get("predicted_class")
        if pred_cls_raw is not None:
            pred_cls = str(pred_cls_raw).strip().upper()
        else:
            if direction == "LONG" and long_p >= 0.50 and long_p > no_edge:
                pred_cls = "LONG_SUCCESS"
            elif direction == "SHORT" and short_p >= 0.50 and short_p > no_edge:
                pred_cls = "SHORT_SUCCESS"
            else:
                pred_cls = "NO_EDGE"

        if direction == "LONG":
            dir_prob = long_p
            if pred_cls == "NO_EDGE" or dir_prob < 0.50 or dir_prob <= no_edge:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="INSUFFICIENT_PREDICTIVE_EDGE",
                    reason_description=(
                        f"Bullish model probability ({dir_prob*100:.1f}%) lacks statistical edge over "
                        f"neutral ({no_edge*100:.1f}%)."
                    ),
                    decision_state=SetupDecisionState.NO_TRADE.value,
                    observed_state={"long_p": long_p, "no_edge": no_edge},
                )
        elif direction == "SHORT":
            dir_prob = short_p
            if pred_cls == "NO_EDGE" or dir_prob < 0.50 or dir_prob <= no_edge:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="INSUFFICIENT_PREDICTIVE_EDGE",
                    reason_description=(
                        f"Bearish model probability ({dir_prob*100:.1f}%) lacks statistical edge over "
                        f"neutral ({no_edge*100:.1f}%)."
                    ),
                    decision_state=SetupDecisionState.NO_TRADE.value,
                    observed_state={"short_p": short_p, "no_edge": no_edge},
                )

        # Gate 8: Market Invalidation Checks (Price breach before entry)
        if direction == "LONG":
            if price <= stop:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="PRICE_BREACHED_STOP",
                    reason_description=f"Market price ({price:.2f}) has breached stop level ({stop:.2f}) prior to entry qualification.",
                    decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                    observed_state={"price": price, "stop": stop},
                )
            if price >= target:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="PRICE_ALREADY_AT_TARGET",
                    reason_description=f"Market price ({price:.2f}) has already reached target level ({target:.2f}); setup invalidated.",
                    decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                    observed_state={"price": price, "target": target},
                )
        elif direction == "SHORT":
            if price >= stop:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="PRICE_BREACHED_STOP",
                    reason_description=f"Market price ({price:.2f}) has breached stop level ({stop:.2f}) prior to entry qualification.",
                    decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                    observed_state={"price": price, "stop": stop},
                )
            if price <= target:
                return CandidateRejection(
                    symbol=sym,
                    reason_code="PRICE_ALREADY_AT_TARGET",
                    reason_description=f"Market price ({price:.2f}) has already reached target level ({target:.2f}); setup invalidated.",
                    decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                    observed_state={"price": price, "target": target},
                )

        # Gate 9: Setup Expiry & Invalidation Flag Checks
        if bool(row.get("is_invalidated")) or str(row.get("setup_status", "")).upper() == "INVALIDATED":
            return CandidateRejection(
                symbol=sym,
                reason_code="SETUP_INVALIDATED",
                reason_description="Technical conditions or market structure invalidated the setup.",
                decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                observed_state={"setup_status": row.get("setup_status")},
            )

        if bool(row.get("is_expired")) or str(row.get("setup_status", "")).upper() == "EXPIRED":
            return CandidateRejection(
                symbol=sym,
                reason_code="SETUP_EXPIRED",
                reason_description="Setup validity window has elapsed without trigger execution.",
                decision_state=SetupDecisionState.EXPIRED_SETUP.value,
                observed_state={"setup_status": row.get("setup_status")},
            )

        setup_ts_raw = row.get("setup_timestamp") or row.get("pattern_detected_at")
        if setup_ts_raw is not None:
            setup_dt = _parse_ts(setup_ts_raw)
            if setup_dt is not None and as_of_dt is not None:
                setup_age_min = max(0.0, (as_of_dt - setup_dt).total_seconds() / 60.0)
                if setup_age_min > self.timing_rules.setup_validity_minutes:
                    return CandidateRejection(
                        symbol=sym,
                        reason_code="SETUP_EXPIRED",
                        reason_description=(
                            f"Setup validity window elapsed ({setup_age_min:.1f}m > "
                            f"{self.timing_rules.setup_validity_minutes:.0f}m) without execution trigger."
                        ),
                        decision_state=SetupDecisionState.EXPIRED_SETUP.value,
                        observed_state={"setup_age_minutes": round(setup_age_min, 1)},
                    )

        # Gate 10: Actual Strategy Entry Trigger
        trigger_st = str(row.get("entry_trigger_status") or "").strip().upper()
        raw_disp_sig = row.get("display_signal")
        if trigger_st == "PENDING":
            return CandidateRejection(
                symbol=sym,
                reason_code="PENDING_ENTRY_TRIGGER",
                reason_description=(
                    f"Directional opportunity identified ({direction}), awaiting technical breakout trigger at "
                    f"entry {entry:.2f} (current price {price:.2f})."
                ),
                decision_state=SetupDecisionState.PENDING_TRIGGER.value,
                observed_state={"entry": entry, "current_price": price},
            )
        elif trigger_st == "INVALIDATED":
            return CandidateRejection(
                symbol=sym,
                reason_code="SETUP_INVALIDATED",
                reason_description="Entry trigger invalidated by market action.",
                decision_state=SetupDecisionState.INVALIDATED_SETUP.value,
                observed_state={"trigger_status": trigger_st},
            )
        elif trigger_st == "EXPIRED":
            return CandidateRejection(
                symbol=sym,
                reason_code="SETUP_EXPIRED",
                reason_description="Entry trigger window expired without confirmation.",
                decision_state=SetupDecisionState.EXPIRED_SETUP.value,
                observed_state={"trigger_status": trigger_st},
            )
        elif not trigger_st and raw_disp_sig is not None and str(raw_disp_sig).strip().upper() == "WAIT":
            return CandidateRejection(
                symbol=sym,
                reason_code="PENDING_ENTRY_TRIGGER",
                reason_description="Directional setup identified, awaiting confirmation trigger (display signal is WAIT).",
                decision_state=SetupDecisionState.PENDING_TRIGGER.value,
                observed_state={"display_signal": str(raw_disp_sig)},
            )

        # Gate 11: Mandatory Time-Aware Session Eligibility
        if do_enforce_timing and time_eval is not None and not time_eval.can_qualify_new_setups:
            return CandidateRejection(
                symbol=sym,
                reason_code="INSUFFICIENT_SESSION_TIME",
                reason_description=(
                    time_eval.rejection_reason
                    or f"Insufficient session time before mandatory {self.timing_rules.mandatory_flatten_time} IST flattening."
                ),
                decision_state=SetupDecisionState.INSUFFICIENT_TIME.value,
                observed_state={
                    "remaining_minutes_to_flatten": time_eval.remaining_minutes_to_flatten,
                    "session_phase": time_eval.session_phase,
                    "lifecycle_state": time_eval.lifecycle_state,
                    "operational_status": time_eval.operational_status,
                    "mandatory_flatten_time": time_eval.mandatory_flatten_time_str,
                    "entry_cutoff_time": time_eval.entry_cutoff_time_str,
                    "next_eligible_session": time_eval.next_eligible_session,
                },
            )

        return None

    def _score_candidate(
        self,
        row: Mapping[str, Any],
        as_of_dt: datetime | None,
        time_eval: SessionTimeEvaluation | None = None,
    ) -> RankedIntradayCandidate:
        """Compute the composite opportunity score for an eligible candidate."""
        sym = str(row.get("symbol", "")).strip().upper()
        company_name = COMPANY_NAME_REGISTRY.get(sym, f"{sym} Limited")
        price = float(row["price"])
        raw_ts = str(row.get("timestamp") or row.get("decision_time") or row.get("candle_time") or row.get("observed_at") or "")
        row_dt = _parse_ts(raw_ts)

        strat = str(row.get("strategy", "")).strip().upper()
        disp_sig = str(row.get("display_signal", "")).strip().upper()
        row_dir = str(row.get("direction", "")).strip().upper()
        direction = "LONG" if (strat in {"LONG", "BUY"} or disp_sig == "BUY" or row_dir == "LONG") else "SHORT"

        long_p = _finite_float(row.get("long_success"), 0.0) or 0.0
        short_p = _finite_float(row.get("short_success"), 0.0) or 0.0
        no_edge = _finite_float(row.get("no_edge"), 0.0) or 0.0

        dir_prob = long_p if direction == "LONG" else short_p
        edge = max(0.0, dir_prob - no_edge)

        entry = float(row.get("entry_reference") or row.get("entry_price") or row.get("entry") or price)
        stop = float(row.get("stop_reference") or row.get("stop_loss") or row.get("stop") or (price * 0.99))
        target = float(row.get("target_reference") or row.get("target_price") or row.get("target") or (price * 1.02))

        risk_dist = abs(entry - stop)
        reward_dist = abs(target - entry)
        rr = reward_dist / risk_dist if risk_dist > 0 else 1.0

        # Sub-score 1: Model probability (0..1)
        s_model = min(1.0, max(0.0, dir_prob))

        # Sub-score 2: Predictive edge over neutral (normalized: 0.50 edge -> 1.0)
        s_edge = min(1.0, max(0.0, edge * 2.0))

        # Sub-score 3: Risk/Reward efficiency (1.0R -> 0.0, 3.0R+ -> 1.0)
        s_rr = min(1.0, max(0.0, (rr - 1.0) / 2.0))

        # Sub-score 4: Confidence (use explicit confidence if available, else derive certainty)
        conf_raw = _finite_float(row.get("confidence"))
        if conf_raw is not None and 0.0 <= conf_raw <= 1.0:
            s_conf = conf_raw
        else:
            s_conf = min(1.0, max(0.0, dir_prob))

        # Sub-score 5: Market regime alignment
        regime = str(row.get("regime", "")).strip().upper()
        if direction == "LONG":
            s_regime = 1.0 if "UP" in regime else (0.5 if "RANGE" in regime or "STANDARD" in regime else 0.2)
        else:
            s_regime = 1.0 if "DOWN" in regime else (0.5 if "RANGE" in regime or "STANDARD" in regime else 0.2)

        # Composite score calculation
        composite_score = (
            self.weights.model_prob * s_model
            + self.weights.predictive_edge * s_edge
            + self.weights.risk_reward * s_rr
            + self.weights.confidence * s_conf
            + self.weights.regime_alignment * s_regime
        )
        composite_score = max(0.0, min(1.0, composite_score))

        # Data Freshness calculation
        freshness_label = "LIVE_FRESH"
        age_seconds: float | None = None
        if as_of_dt is not None and row_dt is not None:
            age_seconds = max(0.0, (as_of_dt - row_dt).total_seconds())
            if age_seconds <= 300:
                freshness_label = "LIVE_FRESH"
            elif age_seconds <= 900:
                freshness_label = "DELAYED"
            else:
                freshness_label = "STALE"

        score_meaning = (
            f"Composite score {composite_score:.3f}/1.000 integrates model probability ({dir_prob*100:.1f}%), "
            f"predictive edge (+{edge*100:.1f}% over neutral), {rr:.2f}R risk/reward, and regime alignment."
        )

        rem_mins = time_eval.remaining_minutes_to_flatten if time_eval else None
        flatten_str = time_eval.mandatory_flatten_time_str if time_eval else f"{self.timing_rules.mandatory_flatten_time} IST"
        time_note = f" Sufficient session time ({rem_mins:.0f}m before {flatten_str} flattening)." if rem_mins is not None else ""

        rationale = (
            f"Qualified {direction} setup: Model projects {dir_prob*100:.1f}% directional probability with "
            f"+{edge*100:.1f}% edge. Target {target:.2f} offers {rr:.2f}R efficiency with validated risk clearance.{time_note}"
        )

        expiry_dt = (row_dt + timedelta(minutes=self.timing_rules.setup_validity_minutes)) if row_dt else None

        return RankedIntradayCandidate(
            rank=0,  # Assigned after sorting
            symbol=sym,
            company_name=company_name,
            direction=direction,
            ranking_score=composite_score,
            score_meaning=score_meaning,
            predicted_class=str(row.get("predicted_class", "LONG_SUCCESS" if direction == "LONG" else "SHORT_SUCCESS")),
            probabilities={
                "LONG_SUCCESS": round(long_p, 4),
                "SHORT_SUCCESS": round(short_p, 4),
                "NO_EDGE": round(no_edge, 4),
            },
            model_version=str(row.get("prediction_model_version", "phase9-logistic-v1")),
            calibration_version=row.get("calibration_version"),
            selection_rationale=rationale,
            current_price=price,
            timestamp=raw_ts,
            entry_price=entry,
            stop_loss=stop,
            target_price=target,
            risk_reward=round(rr, 2),
            data_freshness=freshness_label,
            freshness_age_seconds=round(age_seconds, 1) if age_seconds is not None else None,
            strategy_status="BUY_SETUP" if direction == "LONG" else "SELL_SETUP",
            risk_status="APPROVED",
            decision_state=SetupDecisionState.QUALIFIED_SETUP.value,
            entry_trigger_status=str(row.get("entry_trigger_status") or "TRIGGERED").upper(),
            remaining_trading_minutes=rem_mins,
            mandatory_flatten_time=flatten_str,
            setup_expiry_time=expiry_dt.isoformat() if expiry_dt else None,
            confidence=round(conf_raw, 4) if conf_raw is not None else None,
            paper_order_status=row.get("paper_order_status"),
            trade_id=row.get("trade_id"),
            regime=regime or None,
            provenance={
                **dict(row.get("provenance", {})),
                **{
                    k: row[k]
                    for k in (
                        "source_timestamp",
                        "ingestion_timestamp",
                        "timestamp_source",
                        "data_source",
                        "freshness_state",
                    )
                    if k in row and k not in row.get("provenance", {})
                },
            },
        )


def select_top_intraday_candidates(
    observations: Sequence[Mapping[str, Any]],
    *,
    as_of: Any = None,
    max_candidates: int = 3,
    weights: CandidateRankingWeights | None = None,
    max_data_age_seconds: float = 300.0,
    timing_rules: SessionTimingRules | None = None,
    enforce_session_timing: bool = True,
) -> TopIntradaySelectionResult:
    """Convenience functional interface for top intraday stock selection."""
    engine = TopIntradaySelectionEngine(
        weights=weights,
        max_candidates=max_candidates,
        max_data_age_seconds=max_data_age_seconds,
        timing_rules=timing_rules,
        enforce_session_timing=enforce_session_timing,
    )
    return engine.select(observations, as_of=as_of)


__all__ = [
    "_parse_ts",
    "to_ist_iso",
    "SessionLifecycleState",
    "SetupDecisionState",
    "SessionTimingRules",
    "SessionTimeEvaluation",
    "CandidateRankingWeights",
    "CandidateRejection",
    "RankedIntradayCandidate",
    "TopIntradaySelectionResult",
    "TopIntradaySelectionEngine",
    "select_top_intraday_candidates",
]
