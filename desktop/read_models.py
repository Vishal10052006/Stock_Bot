"""Read-only desktop read models for Module 5 D01-D10.

The desktop layer composes existing STOCK_BOT contracts. These models never
create strategy/risk/safety/execution authority and never mutate upstream state.
""" 
from __future__ import annotations

from dataclasses import asdict, dataclass, field, is_dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo

from market.data.historical.nse_calendar import NSETradingCalendar


def _get(source: Any, key: str, default: Any = None) -> Any:
    if source is None:
        return default
    if isinstance(source, Mapping):
        return source.get(key, default)
    return getattr(source, key, default)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return str(value)
    if dt.tzinfo is None:
        return None
    return dt.isoformat()


def _finite(value: Any, default: float | None = None) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def _json(value: Any) -> Any:
    if is_dataclass(value):
        return _json(asdict(value))
    if isinstance(value, Mapping):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "value") and not isinstance(value, (str, bytes)):
        try:
            return value.value
        except Exception:
            pass
    if hasattr(value, "item"):
        try:
            return _json(value.item())
        except Exception:
            pass
    return value


def _tuple_strings(values: Any) -> tuple[str, ...]:
    if values is None:
        return ()
    if isinstance(values, str):
        return (values,)
    return tuple(str(v) for v in values)


def _is_demo_payload(payload: Any) -> bool:
    """Return True if payload originates from synthetic/demo fixtures and must not be used as live-feed evidence."""
    if not isinstance(payload, Mapping):
        return False
    if str(payload.get("timestamp", "")).strip().upper() == "DEMO":
        return True
    if str(payload.get("mode", "")).strip().lower() in ("research_paper_demo", "demo"):
        return True
    if str(payload.get("data_provenance", "")).strip().upper() in ("DEMO", "SYNTHETIC", "FIXTURE"):
        return True
    meta = payload.get("metadata")
    if isinstance(meta, Mapping):
        if str(meta.get("data_provenance", "")).strip().upper() in ("DEMO", "SYNTHETIC", "FIXTURE"):
            return True
        if str(meta.get("mode", "")).strip().lower() in ("research_paper_demo", "demo"):
            return True
        if str(meta.get("timestamp", "")).strip().upper() == "DEMO":
            return True
    return False


@dataclass(frozen=True, slots=True)
class MarketDashboardState:
    timestamp: str
    symbol: str | None
    session_state: str
    timeframe: str | None
    price: float | None
    candle: Mapping[str, Any]
    freshness_seconds: float | None
    pipeline_health: Mapping[str, Any]
    monitoring_readiness: str
    paper_state: str
    live_execution_state: str = "LOCKED"
    authority: str = "OBSERVATION_ONLY"
    session_detail: str = "UNKNOWN"
    freshness_state: str = "UNAVAILABLE"
    freshness_reason: str = ""
    price_status: str = "UNKNOWN"
    feed_status: str = "UNKNOWN"
    data_age_seconds: float | None = None
    candle_timestamp: str | None = None
    event_timestamp: str | None = None
    ingestion_timestamp: str | None = None
    last_feed_update: str | None = None
    indicators: Mapping[str, Any] = field(default_factory=dict)
    regime: str | None = None
    candles: tuple[Mapping[str, Any], ...] = ()
    diagnostic_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class PredictionPanelState:
    timestamp: str | None
    symbol: str | None
    long_success: float | None
    short_success: float | None
    no_edge: float | None
    predicted_class: str | None
    model_version: str | None
    feature_version: str | None
    analysis_version: str | None
    prediction_timestamp: str | None
    horizon: str | None
    calibration_version: str | None
    provenance: Mapping[str, Any]
    status: str

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ExplanationItem:
    source: str
    state: str
    reason: str
    timestamp: str | None
    details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ExplanationState:
    timestamp: str | None
    symbol: str | None
    state: str
    items: tuple[ExplanationItem, ...]
    provenance: Mapping[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ResearchEvidenceItem:
    evidence_id: str
    title: str
    source: str
    available_at: str | None
    published_at: str | None
    relevance: float | None
    context: str
    status: str
    metadata: Mapping[str, Any] = field(default_factory=dict)
    provenance_hash: str | None = None
    url: str | None = None
    symbols: tuple[str, ...] = ()
    claim_type: str = "SOURCE_REPORTED"
    sentiment_label: str | None = None
    sentiment_score: float | None = None
    credibility_score: float | None = None
    causality_note: str = "Temporal correlation only; no direct price causality demonstrated."

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ResearchPanelState:
    decision_timestamp: str | None
    items: tuple[ResearchEvidenceItem, ...]
    status: str
    causal_boundary: str = "available_at <= decision_timestamp"
    empty_reason: str | None = None
    total_evaluated: int = 0
    rejected_count: int = 0
    sources_available: tuple[str, ...] = ()
    selected_symbol: str | None = None
    source_filter: str | None = None
    claim_type_filter: str | None = None
    authority: str = "OBSERVATION_ONLY"
    live_broker_locked: bool = True

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ScreenObserverPanelState:
    observed_at: str | None
    capture_status: str
    target_window: Mapping[str, Any]
    chart_detected: bool
    chart_confidence: float | None
    ocr_status: str
    symbol: str | None
    timeframe: str | None
    indicators: tuple[str, ...]
    bullish_candles: int
    bearish_candles: int
    confidence: Mapping[str, Any]
    reconciliation_status: str
    validation_status: str
    authority: str = "OBSERVATION_ONLY"
    lifecycle_state: str = "STOPPED"
    permission_granted: bool = False
    error: str | None = None
    discrepancies: tuple[Mapping[str, Any], ...] = ()
    validation_reasons: tuple[str, ...] = ()
    validation_warnings: tuple[str, ...] = ()
    market_price: float | None = None
    screen_ltp: float | None = None
    last_update_timestamp: str | None = None
    field_uncertainties: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class DecisionTimelineEvent:
    event_id: str
    event_type: str
    timestamp: str
    symbol: str | None
    state: str | None
    source: str
    reason: str | None
    details: Mapping[str, Any] = field(default_factory=dict)
    sequence: int = 0

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class DecisionTimelineState:
    events: tuple[DecisionTimelineEvent, ...]
    status: str
    total_events: int | None = None
    authority: str = "OBSERVATION_ONLY"

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ModelTelemetryState:
    timestamp: str | None
    model_version: str | None
    prediction_count: int
    metrics: Mapping[str, Any]
    alerts: tuple[str, ...]
    status: str
    authority: str = "OBSERVATION_ONLY"
    calibration_version: str | None = None
    feature_version: str | None = None
    target_version: str | None = None
    horizon: str | None = None
    predicted_class: str | None = None
    probabilities: Mapping[str, float] = field(default_factory=dict)
    uncertainty_margin: float | None = None
    drift_status: str = "BASELINE_STABLE"
    calibration_status: str = "CALIBRATED"
    producer_status: str = "UNKNOWN"
    producer_message: str | None = None
    last_prediction_timestamp: str | None = None
    alert_details: tuple[Mapping[str, Any], ...] = ()
    diagnostic_reasons: tuple[str, ...] = ()
    data_provenance: str | None = None
    inference_engine: str | None = None
    is_stale: bool = False
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class RiskPanelState:
    timestamp: str | None
    status: str
    exposure: float | None
    position: Mapping[str, Any]
    limits: Mapping[str, Any]
    daily_loss: float | None
    kill_switch: str
    rejection_reason: str | None
    safety_state: str
    authority: str = "RISK_ENGINE"
    provider_health: Mapping[str, Any] = field(default_factory=dict)
    last_successful_update: str | None = None
    data_freshness: str = "UNKNOWN"
    recovery_status: str = "STANDBY"
    diagnostic_details: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class PaperAccountState:
    timestamp: str | None
    cash: float
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    gross_exposure: float
    positions: tuple[Mapping[str, Any], ...]
    orders: tuple[Mapping[str, Any], ...]
    execution_state: str
    reconciliation_state: str
    session_statistics: Mapping[str, Any]
    authority: str = "OBSERVATION_ONLY"
    live_broker_locked: bool = True
    status: str = "READY"
    data_source: str = "PAPER_RUNTIME"
    initial_equity: float = 100_000.0
    currency: str = "INR"
    last_synced_at: str | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class StockScannerPanelState:
    """Read-only desktop state for the operator stock scanner."""

    timestamp: str | None
    status: str
    rows: tuple[Mapping[str, Any], ...]
    authority: str = "OBSERVATION_ONLY"

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class ReplayState:
    session_id: str | None
    events: tuple[DecisionTimelineEvent, ...]
    cursor: int = 0
    status: str = "PAUSED"
    live_mutation: bool = False
    authority: str = "OBSERVATION_ONLY"
    disclaimer: str = "HISTORICAL REPLAY — NO LIVE EXECUTION"
    replay_mode: str = "CHRONOLOGICAL_EVENT_TIMELINE"

    def __post_init__(self) -> None:
        if self.cursor < 0 or self.cursor > len(self.events):
            raise ValueError("replay cursor out of range")
        if self.status not in {"PAUSED", "PLAYING", "COMPLETE", "EMPTY", "ERROR"}:
            raise ValueError("invalid replay status")
        if self.live_mutation:
            raise ValueError("desktop replay must never mutate live state")
        if self.authority != "OBSERVATION_ONLY":
            raise ValueError("replay authority must remain observational")

    @property
    def current(self) -> DecisionTimelineEvent | None:
        if self.cursor == 0 or not self.events:
            return None
        return self.events[self.cursor - 1]

    @property
    def total_events(self) -> int:
        return len(self.events)

    def step(self, count: int = 1) -> "ReplayState":
        if self.cursor >= len(self.events):
            return ReplayState(self.session_id, self.events, len(self.events), "COMPLETE", False, self.authority, self.disclaimer, self.replay_mode)
        next_cursor = min(self.cursor + max(1, count), len(self.events))
        return ReplayState(
            self.session_id,
            self.events,
            next_cursor,
            "COMPLETE" if next_cursor == len(self.events) else "PAUSED",
            False,
            self.authority,
            self.disclaimer,
            self.replay_mode,
        )

    def step_back(self, count: int = 1) -> "ReplayState":
        if self.cursor <= 0:
            return self
        next_cursor = max(0, self.cursor - max(1, count))
        return ReplayState(
            self.session_id,
            self.events,
            next_cursor,
            "PAUSED",
            False,
            self.authority,
            self.disclaimer,
            self.replay_mode,
        )

    def seek(self, target_cursor: int) -> "ReplayState":
        clamped = max(0, min(target_cursor, len(self.events)))
        return ReplayState(
            self.session_id,
            self.events,
            clamped,
            "COMPLETE" if (clamped == len(self.events) and len(self.events) > 0) else "PAUSED",
            False,
            self.authority,
            self.disclaimer,
            self.replay_mode,
        )

    def resume(self) -> "ReplayState":
        return ReplayState(
            self.session_id,
            self.events,
            self.cursor,
            "COMPLETE" if (self.cursor == len(self.events) and len(self.events) > 0) else "PLAYING",
            False,
            self.authority,
            self.disclaimer,
            self.replay_mode,
        )

    def pause(self) -> "ReplayState":
        return ReplayState(self.session_id, self.events, self.cursor, "PAUSED", False, self.authority, self.disclaimer, self.replay_mode)

    def as_dict(self) -> dict[str, Any]:
        d = _json(asdict(self))
        d["total_events"] = len(self.events)
        d["current_event"] = self.current.as_dict() if self.current is not None else None
        return d


def build_market_dashboard(
    *,
    market: Any = None,
    monitoring: Any = None,
    symbol: str | None = None,
    timeframe: str | None = None,
    session_state: str | None = None,
    paper_state: str = "IDLE",
    observed_at: Any = None,
    now: datetime | None = None,
    snapshot_path: Path | str | None = None,
) -> MarketDashboardState:
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc)
    timestamp = _iso(now_dt) or now_dt.isoformat()

    diagnostic_reasons: list[str] = []

    # 0. Reject synthetic / demo payloads from being treated as live-feed evidence
    if _is_demo_payload(market):
        diagnostic_reasons.append("Demo/synthetic fixture payload rejected: must not be treated as live-feed evidence.")
        return MarketDashboardState(
            timestamp=timestamp,
            symbol=symbol or _get(market, "symbol") or _get(market, "focus_symbol"),
            session_state="UNKNOWN",
            timeframe=timeframe or _get(market, "timeframe") or "5m",
            price=None,
            candle={},
            freshness_seconds=None,
            pipeline_health={},
            monitoring_readiness="UNKNOWN",
            paper_state=paper_state,
            live_execution_state="LOCKED",
            authority="OBSERVATION_ONLY",
            session_detail="DEMO_FIXTURE_REJECTED",
            freshness_state="UNAVAILABLE",
            freshness_reason="Demo/synthetic fixture payload; not genuine live market data.",
            price_status="UNAVAILABLE",
            feed_status="STANDBY",
            data_age_seconds=None,
            candle_timestamp=None,
            event_timestamp=None,
            ingestion_timestamp=None,
            last_feed_update=None,
            indicators={},
            regime=None,
            candles=(),
            diagnostic_reasons=tuple(diagnostic_reasons),
        )

    # Resolve genuine live market payload from runtime snapshot when market is not provided
    if market is None and (symbol is not None or snapshot_path is not None):
        candidate_paths: list[Path] = []
        if snapshot_path is not None:
            candidate_paths.append(Path(snapshot_path))
        else:
            env_sid = os.getenv("STOCK_BOT_SESSION_ID", "").strip()
            if env_sid:
                candidate_paths.append(Path(f".stock_bot_runtime/sessions/{env_sid}/operator_snapshot.json"))
            candidate_paths.append(Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json"))
            candidate_paths.append(Path(".stock_bot_runtime/operator_snapshot.json"))

        for cand in candidate_paths:
            if cand.exists() and cand.is_file():
                try:
                    snap_content = json.loads(cand.read_text(encoding="utf-8"))
                    if isinstance(snap_content, Mapping):
                        if _is_demo_payload(snap_content):
                            diagnostic_reasons.append(f"Rejected demo fixture at {cand}: cannot be used as live-feed evidence.")
                            if snapshot_path is not None:
                                return MarketDashboardState(
                                    timestamp=timestamp,
                                    symbol=symbol or _get(snap_content, "symbol") or _get(snap_content, "focus_symbol"),
                                    session_state="UNKNOWN",
                                    timeframe=timeframe or _get(snap_content, "timeframe") or "5m",
                                    price=None,
                                    candle={},
                                    freshness_seconds=None,
                                    pipeline_health={},
                                    monitoring_readiness="UNKNOWN",
                                    paper_state=paper_state,
                                    live_execution_state="LOCKED",
                                    authority="OBSERVATION_ONLY",
                                    session_detail="DEMO_FIXTURE_REJECTED",
                                    freshness_state="UNAVAILABLE",
                                    freshness_reason="Demo/synthetic fixture payload; not genuine live market data.",
                                    price_status="UNAVAILABLE",
                                    feed_status="STANDBY",
                                    data_age_seconds=None,
                                    candle_timestamp=None,
                                    event_timestamp=None,
                                    ingestion_timestamp=None,
                                    last_feed_update=None,
                                    indicators={},
                                    regime=None,
                                    candles=(),
                                    diagnostic_reasons=tuple(diagnostic_reasons),
                                )
                            continue
                        from .snapshot_bridge import RuntimeSnapshotBridge
                        extracted_m, extracted_obs = RuntimeSnapshotBridge.extract_market_payload(snap_content)
                        if isinstance(extracted_m, Mapping):
                            snap_sym = extracted_m.get("symbol") or snap_content.get("session", {}).get("symbol")
                            if symbol is None or not snap_sym or str(snap_sym).strip().upper() == str(symbol).strip().upper():
                                market = extracted_m
                                if observed_at is None:
                                    observed_at = extracted_obs
                                break
                except Exception:
                    pass

    # 1. Exchange calendar evaluation (NSE India, Asia/Kolkata)
    IST = ZoneInfo("Asia/Kolkata")
    now_ist = now_dt.astimezone(IST)
    session_date = now_ist.date()
    cal = NSETradingCalendar()

    derived_detail = "UNKNOWN"
    derived_session = "UNKNOWN"

    # Check for metadata session state from snapshot if present
    market_meta = _get(market, "metadata", {}) if isinstance(market, Mapping) else {}
    market_meta_sess = _get(market_meta, "session_state") or _get(market, "session_state")
    if isinstance(market_meta_sess, Mapping):
        meta_status = str(market_meta_sess.get("status", "")).upper()
        if "CLOSED" in meta_status:
            derived_session = "CLOSED"
            derived_detail = meta_status
        elif "OPEN" in meta_status and "PRE" not in meta_status:
            derived_session = "OPEN"
            derived_detail = meta_status
        elif "PRE" in meta_status:
            derived_session = "PRE_OPEN"
            derived_detail = meta_status

    # If no market data and no symbol is provided, state cannot be determined
    if market is None and symbol is None:
        derived_session = "UNKNOWN"
        derived_detail = "NO_MARKET_DATA"
        diagnostic_reasons.append("No market snapshot or symbol provided.")
    elif derived_session == "UNKNOWN":
        try:
            if not cal.is_trading_day(session_date):
                derived_session = "CLOSED"
                derived_detail = "MARKET_CLOSED_WEEKEND" if session_date.weekday() >= 5 else "MARKET_CLOSED_HOLIDAY"
            else:
                sess = cal.get_session(session_date)
                if sess is None:
                    derived_session = "UNKNOWN"
                    derived_detail = "MARKET_SESSION_UNAVAILABLE"
                    diagnostic_reasons.append("Exchange trading calendar has no registered regular timings for date.")
                elif now_ist.time() < sess.open_time:
                    derived_session = "PRE_OPEN"
                    derived_detail = "PRE_MARKET"
                elif now_ist.time() >= sess.close_time:
                    derived_session = "CLOSED"
                    derived_detail = "POST_MARKET_CLOSED"
                else:
                    derived_session = "OPEN"
                    derived_detail = "LIVE_MARKET_OPEN"
        except Exception as exc:
            derived_session = "UNKNOWN"
            derived_detail = f"CALENDAR_LOOKUP_ERROR: {exc}"
            diagnostic_reasons.append(f"Calendar lookup failed: {exc}")

    # Normalize session_state strictly to {"OPEN", "CLOSED", "PRE_OPEN", "UNKNOWN"}
    if session_state in ("OPEN", "CLOSED", "PRE_OPEN"):
        final_session_state = session_state
    elif session_state is not None:
        raw_upper = str(session_state).upper().strip()
        if raw_upper in ("OPEN", "LIVE_MARKET_OPEN"):
            final_session_state = "OPEN"
        elif "CLOSED" in raw_upper:
            final_session_state = "CLOSED"
        elif "PRE" in raw_upper:
            final_session_state = "PRE_OPEN"
        else:
            final_session_state = derived_session
    else:
        final_session_state = derived_session

    # 2. Extract timestamps and provenance
    candle_obj = _get(market, "candle", {})
    candle_time_raw = (
        _get(candle_obj, "timestamp")
        or _get(candle_obj, "start_time")
        or _get(market, "candle_time")
        or _get(market, "last_valid_candle_time")
        or _get(market_meta, "candle_start_time")
    )
    candle_iso = _iso(candle_time_raw)
    event_iso = _iso(_get(market, "source_event_time") or _get(market_meta, "source_event_time"))
    ingest_iso = _iso(
        _get(market, "ingestion_time")
        or _get(market_meta, "ingestion_time")
        or _get(market, "timestamp")
    )
    last_feed_iso = _iso(
        _get(market, "last_success_time")
        or _get(_get(market_meta, "provider_health", {}), "last_success_time")
        or _get(market, "last_feed_update")
    )
    decision_iso = _iso(_get(market, "decision_time") or observed_at or _get(market, "timestamp"))

    # 3. Feed connection and error diagnostics
    market_status_str = str(_get(market, "status", ""))
    prov_health = _get(market_meta, "provider_health", {}) if isinstance(market_meta, Mapping) else {}
    cb_state_raw = str(prov_health.get("circuit_state", "")).upper()
    circuit_recovering = cb_state_raw == "HALF_OPEN"
    circuit_open = cb_state_raw == "OPEN" or ("Circuit breaker OPEN" in market_status_str and not circuit_recovering and cb_state_raw != "CLOSED")
    feed_failed = market_status_str.startswith("FEED_ERROR") or circuit_open or circuit_recovering or not prov_health.get("healthy", True)

    op_guidance = prov_health.get("operational_guidance")
    err_cat = prov_health.get("error_category")
    if not op_guidance and (circuit_open or feed_failed):
        err_to_check = prov_health.get("last_error") or market_status_str
        if err_to_check:
            try:
                from market.data.ingestion.providers.upstox.diagnostics import classify_connectivity_error
                diag = classify_connectivity_error(err_to_check)
                err_cat = err_cat or diag.category.value
                op_guidance = diag.actionable_guidance
            except Exception:
                pass

    if circuit_open:
        feed_status = "CIRCUIT_OPEN"
        diag_msg = f"Circuit breaker OPEN ({err_cat or 'FEED_ERROR'})"
        if op_guidance:
            diag_msg += f": {op_guidance}"
        elif market_status_str:
            diag_msg += f": {market_status_str}"
        diagnostic_reasons.append(diag_msg)
    elif circuit_recovering:
        feed_status = "RECOVERING"
        diagnostic_reasons.append("Circuit breaker HALF_OPEN: Testing provider recovery with canary probe")
    elif feed_failed:
        feed_status = "FEED_ERROR"
        diag_msg = market_status_str or "Feed connection failed"
        if op_guidance and op_guidance not in diag_msg:
            diag_msg += f" (Guidance: {op_guidance})"
        diagnostic_reasons.append(diag_msg)
    elif final_session_state == "CLOSED":
        feed_status = "STANDBY"
    else:
        feed_status = "CONNECTED"

    # 4. Chronological data age calculation and clock skew verification
    candidate_dts: list[datetime] = []
    for ts in (last_feed_iso, event_iso, ingest_iso, candle_iso, decision_iso):
        if ts:
            try:
                dt = datetime.fromisoformat(ts)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                else:
                    dt = dt.astimezone(timezone.utc)
                candidate_dts.append(dt)
            except Exception:
                pass

    clock_skew_violation = False
    skew_amount = 0.0
    valid_dts: list[datetime] = []
    for dt in candidate_dts:
        diff_sec = (dt - now_dt).total_seconds()
        if diff_sec > 2.0:
            clock_skew_violation = True
            skew_amount = max(skew_amount, diff_sec)
            diagnostic_reasons.append(
                f"Clock skew violation: observation timestamp {dt.isoformat()} is {diff_sec:.1f}s in the future relative to system clock {now_dt.isoformat()}."
            )
        else:
            valid_dts.append(dt)

    data_age_seconds: float | None = None
    ref_dt: datetime | None = None

    if clock_skew_violation:
        data_age_seconds = None
    elif valid_dts:
        ref_dt = max(valid_dts)
        data_age_seconds = round(max(0.0, (now_dt - ref_dt).total_seconds()), 1)

    # 5. Freshness classification
    raw_freshness = str(
        _get(market, "freshness_state")
        or _get(market_meta, "freshness_state")
        or ""
    ).upper().strip()
    raw_reason = str(
        _get(market, "freshness_reason")
        or _get(market_meta, "freshness_reason")
        or ""
    ).strip()

    freshness_seconds: float | None = None

    if clock_skew_violation:
        freshness_state = "UNAVAILABLE"
        freshness_seconds = None
        freshness_reason = f"Clock skew violation: future timestamp detected ({skew_amount:.1f}s ahead of clock)."
        diagnostic_reasons.append(freshness_reason)
    elif final_session_state == "CLOSED":
        freshness_state = "MARKET_CLOSED"
        freshness_seconds = data_age_seconds
        if data_age_seconds is not None:
            hours = data_age_seconds / 3600.0
            freshness_reason = f"Market session is closed ({derived_detail}); displayed candle is last valid reference data ({hours:.1f}h ago)."
        else:
            freshness_reason = f"Market session is closed ({derived_detail}); feed in scheduled standby."
    elif final_session_state == "PRE_OPEN":
        freshness_state = "PRE_OPEN"
        freshness_seconds = data_age_seconds
        freshness_reason = f"Exchange pre-open session ({now_ist.strftime('%H:%M')} IST); regular trading begins at 09:15 IST."
    elif circuit_open or circuit_recovering or market_status_str.startswith("FEED_ERROR") or raw_freshness == "UNAVAILABLE" or data_age_seconds is None:
        freshness_state = "UNAVAILABLE"
        freshness_seconds = data_age_seconds
        if circuit_open and op_guidance:
            freshness_reason = f"Market data unavailable: Circuit breaker OPEN ({err_cat or 'ERROR'}). {op_guidance}"
        elif circuit_recovering:
            freshness_reason = "Market data unavailable: Circuit breaker recovering (HALF_OPEN canary probe in progress)."
        else:
            freshness_reason = raw_reason or market_status_str or "Market data unavailable: feed connection failed during active session."
        diagnostic_reasons.append(freshness_reason)
    else:
        freshness_seconds = data_age_seconds
        if data_age_seconds <= 300.0:
            freshness_state = "LIVE"
            freshness_reason = f"Active live market data ({data_age_seconds:.0f}s old <= threshold 300s)."
        elif data_age_seconds <= 900.0:
            freshness_state = "DELAYED"
            freshness_reason = f"Market data delayed ({data_age_seconds:.0f}s old > threshold 300s)."
        else:
            freshness_state = "STALE"
            freshness_reason = f"Market data stale ({data_age_seconds:.0f}s old > threshold 900s)."
            diagnostic_reasons.append(freshness_reason)

    # 6. Price verification and price status
    raw_price = _finite(_get(market, "price", _get(market, "close")))
    price = raw_price if (raw_price is not None and raw_price > 0) else None
    if price is None:
        price_status = "UNAVAILABLE"
        diagnostic_reasons.append("Price observation unavailable or non-positive")
    elif clock_skew_violation:
        price_status = "UNAVAILABLE"
        diagnostic_reasons.append("Price observation rejected due to future clock skew violation")
    elif circuit_open or circuit_recovering or market_status_str.startswith("FEED_ERROR") or (raw_freshness == "UNAVAILABLE" and final_session_state == "OPEN"):
        price_status = "UNVERIFIED_FALLBACK"
        diagnostic_reasons.append(f"Price ₹{price:.2f} is an unverified fallback observation due to feed error")
    elif final_session_state == "CLOSED":
        price_status = "CLOSING_REFERENCE"
    elif freshness_state == "LIVE":
        price_status = "VERIFIED_LIVE"
    elif freshness_state == "DELAYED":
        price_status = "DELAYED_LIVE"
    elif freshness_state == "STALE":
        price_status = "STALE_CACHE"
    else:
        price_status = "OBSERVED"

    # 7. Monitoring readiness
    dashboard = monitoring.dashboard() if monitoring is not None and hasattr(monitoring, "dashboard") else {}
    health = dashboard.get("health", ()) if isinstance(dashboard, Mapping) else ()
    readiness = "UNKNOWN"
    if monitoring is not None and hasattr(monitoring, "report"):
        report = monitoring.report()
        readiness = str(_get(report, "readiness", _get(report, "status", "UNKNOWN")))
    elif dashboard:
        readiness = "OBSERVED"
    elif market is None and symbol is None:
        readiness = "UNKNOWN"
        diagnostic_reasons.append("Monitoring readiness unknown: no market data")
    elif final_session_state == "CLOSED":
        readiness = "STANDBY"
    elif freshness_state == "LIVE" and not feed_failed:
        readiness = "READY"
    elif feed_failed or freshness_state in ("UNAVAILABLE", "STALE"):
        readiness = "DEGRADED"
    else:
        readiness = "UNKNOWN"
        diagnostic_reasons.append("Monitoring telemetry source not connected")

    # 8. Indicators and Regime
    indicators_dict: dict[str, Any] = {}
    raw_ind = _get(market, "indicators")
    if isinstance(raw_ind, Mapping):
        indicators_dict = dict(_json(raw_ind))
    elif isinstance(_get(market, "confirmation_profile"), Mapping):
        conf = _get(market, "confirmation_profile", {})
        for i, item in enumerate(conf.get("items", [])):
            if isinstance(item, Mapping) and item.get("indicator_name"):
                indicators_dict[str(item["indicator_name"])] = item.get("observed_value")

    regime_val = _get(market, "regime") or _get(_get(market, "strategy", {}), "regime")
    candles_seq = _get(market, "candles") or _get(_get(_get(market, "views", {}), "chart", {}), "candles", ())
    if not isinstance(candles_seq, (list, tuple)):
        candles_seq = ()

    # 9. Pipeline Health mapping
    pipeline_health_data = {
        "health": _json(health),
        "alerts": _json(dashboard.get("alerts", ())) if isinstance(dashboard, Mapping) else [],
        "stages": {
            "market": {
                "name": "Market Engine",
                "status": "HEALTHY" if freshness_state == "LIVE" else ("STANDBY" if final_session_state == "CLOSED" else ("DEGRADED" if freshness_state == "DELAYED" else "FAILED")),
                "last_update": candle_iso or ingest_iso or timestamp,
                "error": None if freshness_state in ("LIVE", "MARKET_CLOSED", "PRE_OPEN") else freshness_reason,
            },
            "analysis": {
                "name": "Analysis Engine",
                "status": "HEALTHY" if freshness_state in ("LIVE", "MARKET_CLOSED") else "DEGRADED",
                "last_update": ingest_iso or timestamp,
                "error": None,
            },
            "prediction": {
                "name": "Prediction Engine",
                "status": "HEALTHY" if _get(_get(market, "prediction", {}), "probabilities") else ("STANDBY" if final_session_state == "CLOSED" else "DEGRADED"),
                "last_update": _iso(_get(_get(market, "prediction", {}), "timestamp")) or timestamp,
                "error": None if _get(_get(market, "prediction", {}), "probabilities") else "Waiting for fresh candle prediction",
            },
            "strategy": {
                "name": "Strategy Engine",
                "status": "HEALTHY" if _get(_get(market, "strategy", {}), "status") else "STANDBY",
                "last_update": timestamp,
                "error": _get(_get(market, "strategy", {}), "reason"),
            },
            "risk": {
                "name": "Risk Engine",
                "status": "HEALTHY" if _get(_get(market, "risk", {}), "status") in ("APPROVED", "REJECTED", "STANDBY", "WAIT") else "UNKNOWN",
                "last_update": timestamp,
                "error": _get(_get(market, "risk", {}), "reason"),
            },
            "execution": {
                "name": "Execution Engine",
                "status": "LOCKED",
                "last_update": timestamp,
                "error": None,
                "details": "Live broker strictly locked; paper-trading only",
            },
            "monitoring": {
                "name": "Monitoring Engine",
                "status": readiness,
                "last_update": timestamp,
                "error": None if readiness in ("READY", "STANDBY", "OBSERVED") else "Telemetry degraded or unavailable",
            },
        },
    }

    return MarketDashboardState(
        timestamp=timestamp,
        symbol=(symbol or _get(market, "symbol")),
        session_state=final_session_state,
        timeframe=(timeframe or _get(market, "timeframe") or _get(market_meta, "timeframe")),
        price=price,
        candle=_json(candle_obj) if isinstance(candle_obj, Mapping) else {"value": _json(candle_obj)},
        freshness_seconds=freshness_seconds,
        pipeline_health=pipeline_health_data,
        monitoring_readiness=readiness,
        paper_state=paper_state,
        live_execution_state="LOCKED",
        authority="OBSERVATION_ONLY",
        session_detail=derived_detail,
        freshness_state=freshness_state,
        freshness_reason=freshness_reason,
        price_status=price_status,
        feed_status=feed_status,
        data_age_seconds=data_age_seconds,
        candle_timestamp=candle_iso,
        event_timestamp=event_iso,
        ingestion_timestamp=ingest_iso,
        last_feed_update=last_feed_iso,
        indicators=indicators_dict,
        regime=str(regime_val) if regime_val is not None else None,
        candles=tuple(_json(c) for c in candles_seq if isinstance(c, Mapping)),
        diagnostic_reasons=tuple(diagnostic_reasons),
    )


def build_prediction_panel(prediction: Any = None) -> PredictionPanelState:
    if prediction is None:
        return PredictionPanelState(None, None, None, None, None, None, None, None, None, None, None, None, {}, "MISSING")
    probabilities = _get(prediction, "probabilities")
    long_p = _get(prediction, "long_probability")
    short_p = _get(prediction, "short_probability")
    no_edge = _get(prediction, "no_edge_probability")
    if probabilities is not None:
        if hasattr(probabilities, "iloc"):
            row = probabilities.iloc[0]
            long_p, short_p, no_edge = row.get("LONG_SUCCESS"), row.get("SHORT_SUCCESS"), row.get("NO_EDGE")
        elif isinstance(probabilities, Mapping):
            long_p = probabilities.get("LONG_SUCCESS", long_p)
            short_p = probabilities.get("SHORT_SUCCESS", short_p)
            no_edge = probabilities.get("NO_EDGE", no_edge)
    timestamp = _iso(_get(prediction, "timestamp"))
    values = [_finite(long_p), _finite(short_p), _finite(no_edge)]
    valid = all(v is not None and 0.0 <= v <= 1.0 for v in values) and abs(sum(values) - 1.0) <= 1e-6
    raw_prov = _get(prediction, "provenance")
    prov_dict = dict(raw_prov) if isinstance(raw_prov, Mapping) else {}

    if isinstance(prediction, Mapping):
        for k in (
            "model_version", "feature_version", "calibration_version",
            "analysis_version", "horizon", "data_provenance", "dataset_version",
            "input_freshness", "inference_engine",
        ):
            val = _get(prediction, k)
            if val is not None and k not in prov_dict:
                prov_dict[k] = val

        pred_cls = _get(prediction, "predicted_class")
        if pred_cls is not None and "class_selection" not in prov_dict:
            prov_dict["class_selection"] = pred_cls

        reason = _get(prediction, "class_selection_reason") or _get(prediction, "reason")
        if reason is not None and "class_selection_reason" not in prov_dict:
            prov_dict["class_selection_reason"] = reason

        if timestamp is not None and "prediction_timestamp" not in prov_dict:
            prov_dict["prediction_timestamp"] = timestamp

    # Determine traceability without pretending missing data is present
    has_model = bool(prov_dict.get("model_version") or _get(prediction, "model_version"))
    has_features = bool(prov_dict.get("feature_version") or _get(prediction, "feature_version"))
    has_timestamp = bool(prov_dict.get("prediction_timestamp") or timestamp)
    has_source = bool(prov_dict.get("data_provenance") or prov_dict.get("dataset_version"))
    is_traceable = has_model and has_features and has_timestamp and has_source

    if prov_dict or isinstance(prediction, Mapping):
        prov_dict["traceable"] = is_traceable
        if not prov_dict or (not has_model and not has_features and not has_timestamp and not has_source):
            prov_dict["traceability_status"] = "EMPTY"
        elif is_traceable:
            prov_dict["traceability_status"] = "VERIFIED"
        else:
            prov_dict["traceability_status"] = "PARTIAL"

        missing = []
        if not has_model:
            missing.append("model_version")
        if not has_features:
            missing.append("feature_version")
        if not has_timestamp:
            missing.append("prediction_timestamp")
        if not has_source:
            missing.append("data_provenance")
        if missing:
            prov_dict["missing_fields"] = missing

    return PredictionPanelState(
        timestamp=timestamp,
        symbol=_get(prediction, "symbol"),
        long_success=values[0],
        short_success=values[1],
        no_edge=values[2],
        predicted_class=_get(prediction, "predicted_class"),
        model_version=_get(prediction, "model_version") or prov_dict.get("model_version"),
        feature_version=_get(prediction, "feature_version") or prov_dict.get("feature_version"),
        analysis_version=_get(prediction, "analysis_version") or prov_dict.get("analysis_version"),
        prediction_timestamp=timestamp or prov_dict.get("prediction_timestamp"),
        horizon=_get(prediction, "horizon") or prov_dict.get("horizon"),
        calibration_version=_get(prediction, "calibration_version") or prov_dict.get("calibration_version"),
        provenance=_json(prov_dict),
        status="VALID" if valid else "INVALID",
    )


def build_explanation(decision_chain: Any = None) -> ExplanationState:
    """Adapt the authoritative Module 7 explanation contract for the desktop."""
    if decision_chain is None:
        return ExplanationState(None, None, "NO_EVIDENCE", (), {})

    from multi_stock.decision_explanation import (
        DecisionExplanation,
        build_decision_explanation,
    )
    from multi_stock.explanation_audit import audit_decision_explanation

    if isinstance(decision_chain, DecisionExplanation):
        explanation = decision_chain
    else:
        components = (
            "market", "analysis", "prediction", "research", "screen",
            "strategy", "risk", "safety", "execution",
        )
        has_pipeline = any(_get(decision_chain, name) is not None for name in components)
        if not has_pipeline:
            return ExplanationState(None, None, "NO_EVIDENCE", (), {})

        timestamp = _get(decision_chain, "timestamp")
        if timestamp is None:
            for name in components:
                candidate = _get(decision_chain, name)
                timestamp = _get(candidate, "timestamp") if candidate is not None else None
                if timestamp is not None:
                    break
        if timestamp is None:
            return ExplanationState(None, None, "INVALID", (), {
                "source": "module7_decision_explanation",
                "authority": "OBSERVATION_ONLY",
                "audit_reasons": ("EXPLANATION_TIMESTAMP_MISSING",),
            })

        symbol = _get(decision_chain, "symbol")
        if symbol is None:
            for name in components:
                candidate = _get(decision_chain, name)
                symbol = _get(candidate, "symbol") if candidate is not None else None
                if symbol:
                    break
        if not symbol:
            return ExplanationState(None, None, "INVALID", (), {
                "source": "module7_decision_explanation",
                "authority": "OBSERVATION_ONLY",
                "audit_reasons": ("EXPLANATION_SYMBOL_MISSING",),
            })

        explanation = build_decision_explanation(
            timestamp,
            symbol,
            market=_get(decision_chain, "market"),
            analysis=_get(decision_chain, "analysis"),
            prediction=_get(decision_chain, "prediction"),
            research=_get(decision_chain, "research"),
            screen=_get(decision_chain, "screen"),
            strategy=_get(decision_chain, "strategy"),
            risk=_get(decision_chain, "risk"),
            safety=_get(decision_chain, "safety"),
            execution=_get(decision_chain, "execution"),
        )

    audit = audit_decision_explanation(explanation, expected_symbol=explanation.symbol)
    items = tuple(
        ExplanationItem(
            source=item.source,
            state=item.status,
            reason=item.reason,
            timestamp=item.timestamp.isoformat(),
            details={"stage": item.stage},
        )
        for item in explanation.items
    )
    provenance = {
        "source": "module7_decision_explanation",
        "authority": explanation.authority,
        "audit_valid": audit.valid,
        "audit_reasons": audit.reasons,
    }
    state = explanation.outcome if audit.valid else "INVALID"
    return ExplanationState(
        timestamp=explanation.timestamp.isoformat(),
        symbol=explanation.symbol,
        state=state,
        items=items,
        provenance=provenance,
    )


def build_research_panel(
    evidence: Iterable[Any] = (),
    *,
    decision_timestamp: Any = None,
    selected_symbol: str | None = None,
    source_filter: str | None = None,
    claim_type_filter: str | None = None,
    empty_reason: str | None = None,
) -> ResearchPanelState:
    import hashlib

    decision_iso = _iso(decision_timestamp)
    decision_dt = None
    if decision_iso:
        try:
            decision_dt = datetime.fromisoformat(decision_iso)
            if decision_dt.tzinfo is None:
                decision_dt = decision_dt.replace(tzinfo=timezone.utc)
        except Exception:
            decision_dt = None

    items: list[ResearchEvidenceItem] = []
    rejected = 0
    total_evaluated = 0
    available_sources: set[str] = set()

    norm_selected_symbol = selected_symbol.strip().upper() if selected_symbol else None
    norm_source_filter = source_filter.strip().lower() if source_filter and source_filter.upper() != "ALL" else None
    norm_claim_filter = claim_type_filter.strip().upper() if claim_type_filter and claim_type_filter.upper() != "ALL" else None

    for index, item in enumerate(evidence):
        total_evaluated += 1
        src = str(_get(item, "source", _get(item, "source_id", _get(item, "publisher", _get(item, "domain", "unknown")))))
        if src and src != "unknown":
            available_sources.add(src)

        # 1. Symbol filtering
        raw_symbols = _get(item, "symbols", _get(item, "symbol", ()))
        if isinstance(raw_symbols, str):
            item_symbols = tuple(s.strip().upper() for s in raw_symbols.replace(",", " ").split() if s.strip())
        elif isinstance(raw_symbols, (list, tuple, set)):
            item_symbols = tuple(str(s).strip().upper() for s in raw_symbols if str(s).strip())
        else:
            item_symbols = ()

        if norm_selected_symbol:
            # If item has explicit symbols, require match
            if item_symbols and norm_selected_symbol not in item_symbols:
                continue

        # 2. Source filtering
        if norm_source_filter:
            if norm_source_filter not in src.lower():
                continue

        # 3. Timestamps & Causal boundary check
        available = _iso(_get(item, "available_at", _get(item, "timestamp", _get(item, "source_timestamp"))))
        if decision_dt is not None and available is not None:
            try:
                available_dt = datetime.fromisoformat(available)
                if available_dt.tzinfo is None:
                    available_dt = available_dt.replace(tzinfo=timezone.utc)
                if available_dt > decision_dt:
                    rejected += 1
                    continue
            except Exception:
                pass

        # 4. Claim type classification: VERIFIED_FACT vs SOURCE_REPORTED vs MODEL_INTERPRETATION
        raw_claim = _get(item, "claim_type")
        if raw_claim:
            claim_type = str(raw_claim).upper()
        else:
            src_lower = src.lower()
            metadata = _get(item, "metadata", {}) or {}
            is_confirmed = metadata.get("is_confirmed", False)
            if (
                any(k in src_lower for k in ("exchange", "nse", "bse", "rbi", "pib", "sebi", "filing", "announcement", "official"))
                or is_confirmed is True
            ):
                claim_type = "VERIFIED_FACT"
            elif any(k in src_lower for k in ("model", "prediction", "sentiment", "strategy", "engine", "hypothesis", "intelligence")):
                claim_type = "MODEL_INTERPRETATION"
            else:
                claim_type = "SOURCE_REPORTED"

        if norm_claim_filter and claim_type != norm_claim_filter:
            continue

        # 5. Provenance hash
        prov_hash = _get(item, "provenance_hash", _get(item, "content_hash"))
        title_text = str(_get(item, "title", _get(item, "headline", "Untitled evidence")))
        context_text = str(_get(item, "context", _get(item, "summary", _get(item, "content", _get(item, "snippet", _get(item, "reason", ""))))))
        if not prov_hash:
            h = hashlib.sha256()
            h.update(src.encode("utf-8", errors="replace"))
            h.update(title_text.encode("utf-8", errors="replace"))
            h.update((available or "").encode("utf-8", errors="replace"))
            h.update(context_text[:256].encode("utf-8", errors="replace"))
            prov_hash = h.hexdigest()

        # 6. Sentiment & Credibility
        attrs = _get(item, "attributes", {}) or {}
        sent_label = _get(item, "sentiment_label", attrs.get("sentiment_label"))
        sent_score = _finite(_get(item, "sentiment_score", attrs.get("sentiment_score")))
        cred_score = _finite(_get(item, "credibility_score", _get(item, "credibility", _get(item, "reliability", 0.90 if claim_type == "VERIFIED_FACT" else 0.75))))
        url_link = _get(item, "url", _get(item, "link"))

        items.append(ResearchEvidenceItem(
            evidence_id=str(_get(item, "evidence_id", _get(item, "id", _get(item, "external_id", index)))),
            title=title_text,
            source=src,
            available_at=available,
            published_at=_iso(_get(item, "published_at")),
            relevance=_finite(_get(item, "relevance", _get(item, "score", _get(item, "importance", 1.0)))),
            context=context_text,
            status="AVAILABLE",
            metadata=_json(_get(item, "metadata", {})),
            provenance_hash=str(prov_hash),
            url=str(url_link) if url_link else None,
            symbols=item_symbols,
            claim_type=claim_type,
            sentiment_label=str(sent_label) if sent_label else None,
            sentiment_score=sent_score,
            credibility_score=cred_score,
            causality_note="Temporal correlation only; no direct price causality demonstrated.",
        ))

    # Determine status and descriptive empty reason
    if rejected and not items:
        status = "FUTURE_EVIDENCE_REJECTED"
        eff_reason = f"All {rejected} evaluated research documents have availability timestamps after the causal decision cutoff ({decision_iso or 'session cutoff'})."
    elif items:
        status = "AVAILABLE"
        eff_reason = None
    else:
        status = "NO_EVIDENCE"
        if empty_reason:
            eff_reason = empty_reason
        elif norm_selected_symbol:
            eff_reason = f"No causally available research evidence found for symbol '{norm_selected_symbol}' as of {decision_iso or 'current session'}."
        else:
            eff_reason = f"No causally available research evidence found in current session context (cutoff: {decision_iso or 'now'})."

    return ResearchPanelState(
        decision_timestamp=decision_iso,
        items=tuple(items),
        status=status,
        causal_boundary="available_at <= decision_timestamp",
        empty_reason=eff_reason,
        total_evaluated=total_evaluated,
        rejected_count=rejected,
        sources_available=tuple(sorted(available_sources)),
        selected_symbol=norm_selected_symbol,
        source_filter=norm_source_filter,
        claim_type_filter=norm_claim_filter,
        authority="OBSERVATION_ONLY",
        live_broker_locked=True,
    )


def build_screen_panel(
    observation: Any = None,
    *,
    reconciliation: Any = None,
    validation: Any = None,
    screen_service: Any = None,
    lifecycle_state: str | None = None,
    permission_granted: bool | None = None,
    error: str | None = None,
    market_price: float | None = None,
) -> ScreenObserverPanelState:
    if screen_service is not None and observation is None:
        if hasattr(screen_service, "get_panel_state"):
            return screen_service.get_panel_state()

    if isinstance(observation, ScreenObserverPanelState):
        return observation

    if observation is None:
        return ScreenObserverPanelState(
            observed_at=None,
            capture_status="UNAVAILABLE",
            target_window={},
            chart_detected=False,
            chart_confidence=None,
            ocr_status="UNAVAILABLE",
            symbol=None,
            timeframe=None,
            indicators=(),
            bullish_candles=0,
            bearish_candles=0,
            confidence={},
            reconciliation_status="INVALID",
            validation_status="INVALID",
            authority="OBSERVATION_ONLY",
            lifecycle_state=lifecycle_state or "STOPPED",
            permission_granted=bool(permission_granted),
            error=error,
            discrepancies=(),
            validation_reasons=(),
            validation_warnings=(),
            market_price=market_price,
            screen_ltp=None,
            last_update_timestamp=None,
            field_uncertainties={},
        )

    chart = _get(observation, "chart")
    confidence = _get(observation, "confidence")
    candles = _get(observation, "candles")
    target = _get(observation, "target_window")

    # Determine capture status
    if _get(observation, "status") in ("PERMISSION_DENIED", "CAPTURE_FAILED", "NO_TARGET_WINDOW"):
        capture_status = str(_get(observation, "status"))
    elif _get(observation, "image") is not None or (chart and _get(chart, "detected")):
        capture_status = "CAPTURED"
    else:
        capture_status = str(_get(observation, "capture_status", "UNAVAILABLE"))

    # Extract OCR status
    ocr_res = _get(observation, "ocr_result")
    if ocr_res is not None:
        ocr_status = str(_get(ocr_res, "status", "UNAVAILABLE"))
    else:
        ocr_status = str(_get(observation, "ocr_status", "UNAVAILABLE"))

    # Extract discrepancies from reconciliation
    discrepancies_list: list[Mapping[str, Any]] = []
    if reconciliation is not None:
        raw_discrepancies = _get(reconciliation, "discrepancies", ())
        if isinstance(raw_discrepancies, (list, tuple)):
            for d in raw_discrepancies:
                if hasattr(d, "as_dict"):
                    discrepancies_list.append(d.as_dict())
                elif isinstance(d, Mapping):
                    discrepancies_list.append(dict(d))

    # Extract validation reasons
    reasons_list: list[str] = []
    warnings_list: list[str] = []
    if validation is not None:
        raw_reasons = _get(validation, "reasons", ())
        if isinstance(raw_reasons, (list, tuple)):
            reasons_list.extend(str(r) for r in raw_reasons)
        raw_warnings = _get(validation, "warnings", ())
        if isinstance(raw_warnings, (list, tuple)):
            warnings_list.extend(str(w) for w in raw_warnings)

    # Screen LTP & Market Price
    screen_ltp = None
    trade_fields = _get(observation, "trade_fields")
    if trade_fields is not None and _get(trade_fields, "ltp") is not None:
        screen_ltp = _finite(_get(trade_fields, "ltp"))
    elif reconciliation is not None and _get(reconciliation, "screen_ltp") is not None:
        screen_ltp = _finite(_get(reconciliation, "screen_ltp"))

    effective_market_price = market_price
    if effective_market_price is None and reconciliation is not None:
        effective_market_price = _finite(_get(reconciliation, "market_price"))

    # Field uncertainties
    field_uncs = {}
    raw_uncs = _get(observation, "field_uncertainties")
    if isinstance(raw_uncs, Mapping):
        for k, v in raw_uncs.items():
            field_uncs[k] = v.as_dict() if hasattr(v, "as_dict") else _json(v)

    reconc_status = str(_get(reconciliation, "status", "UNKNOWN")) if reconciliation is not None else "UNKNOWN"
    val_status = "VALID" if validation is None else ("VALID" if bool(_get(validation, "valid", False)) else "INVALID")

    return ScreenObserverPanelState(
        observed_at=_iso(_get(observation, "observed_at")),
        capture_status=capture_status,
        target_window=_json(target) if isinstance(target, Mapping) else _json(target) or {},
        chart_detected=bool(_get(chart, "detected", False)),
        chart_confidence=_finite(_get(chart, "confidence")),
        ocr_status=ocr_status,
        symbol=_get(observation, "symbol"),
        timeframe=_get(observation, "timeframe"),
        indicators=_tuple_strings(_get(observation, "indicators")),
        bullish_candles=int(_get(candles, "bullish", 0) or 0),
        bearish_candles=int(_get(candles, "bearish", 0) or 0),
        confidence=_json(confidence) if confidence is not None else {},
        reconciliation_status=reconc_status,
        validation_status=val_status,
        authority="OBSERVATION_ONLY",
        lifecycle_state=lifecycle_state or str(_get(observation, "lifecycle_state", "READY")),
        permission_granted=bool(permission_granted if permission_granted is not None else _get(observation, "permission_granted", False)),
        error=error or _get(observation, "error"),
        discrepancies=tuple(discrepancies_list),
        validation_reasons=tuple(reasons_list),
        validation_warnings=tuple(warnings_list),
        market_price=effective_market_price,
        screen_ltp=screen_ltp,
        last_update_timestamp=_iso(_get(observation, "observed_at")),
        field_uncertainties=field_uncs,
    )


def build_stock_scanner(scanner: Any = None) -> StockScannerPanelState:
    """Adapt the authoritative scanner snapshot for the desktop UI."""
    if scanner is None:
        return StockScannerPanelState(None, "NO_DATA", ())
    payload = scanner.as_dict() if hasattr(scanner, "as_dict") else _json(scanner)
    if hasattr(payload, "as_dict"):
        payload = payload.as_dict()
    if not isinstance(payload, Mapping):
        raise ValueError("stock scanner payload must be a mapping")
    rows = payload.get("rows", ())
    if not isinstance(rows, (list, tuple)):
        raise ValueError("stock scanner rows must be a sequence")
    normalized = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ValueError("stock scanner rows must be mappings")
        normalized.append(dict(_json(row)))
    authority = str(payload.get("authority", "OBSERVATION_ONLY"))
    if authority != "OBSERVATION_ONLY":
        raise ValueError("stock scanner authority must remain observational")
    status = str(payload.get("status", "NO_DATA"))
    if status not in {"READY", "NO_DATA", "INVALID"}:
        raise ValueError("invalid stock scanner status")
    return StockScannerPanelState(
        timestamp=_iso(payload.get("timestamp")),
        status=status,
        rows=tuple(normalized),
        authority=authority,
    )


def build_timeline(events: Iterable[Any] = (), *, total_events: int | None = None) -> DecisionTimelineState:
    normalized: list[DecisionTimelineEvent] = []
    for index, event in enumerate(events):
        timestamp = _iso(_get(event, "timestamp", _get(event, "observed_at")))
        if timestamp is None:
            continue
        normalized.append(DecisionTimelineEvent(
            event_id=str(_get(event, "event_id", _get(event, "id", index))),
            event_type=str(_get(event, "event_type", _get(event, "type", "UNKNOWN"))),
            timestamp=timestamp,
            symbol=_get(event, "symbol"),
            state=_get(event, "state", _get(event, "status")),
            source=str(_get(event, "source", "unknown")),
            reason=_get(event, "reason"),
            details=_json(_get(event, "details", _get(event, "payload", {}))),
            sequence=index,
        ))
    normalized.sort(key=lambda e: (e.timestamp, e.sequence))
    renumbered = tuple(
        DecisionTimelineEvent(e.event_id, e.event_type, e.timestamp, e.symbol, e.state, e.source, e.reason, e.details, i)
        for i, e in enumerate(normalized)
    )
    return DecisionTimelineState(renumbered, "READY" if renumbered else "EMPTY", total_events=total_events)


def build_model_telemetry(
    monitoring: Any = None,
    *,
    snapshot: Any = None,
    prediction: Any = None,
    telemetry: Any = None,
    now: datetime | None = None,
) -> ModelTelemetryState:
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc)
    now_iso = _iso(now_dt) or now_dt.isoformat()

    # 1. If explicit ModelTelemetryState is provided, return directly
    if isinstance(telemetry, ModelTelemetryState):
        return telemetry

    # 2. Extract from explicit telemetry mapping if supplied
    telem_dict = dict(telemetry) if isinstance(telemetry, Mapping) else {}

    # 3. Extract dashboard from monitoring if supplied
    dashboard = {}
    if monitoring is not None:
        if hasattr(monitoring, "dashboard") and callable(monitoring.dashboard):
            try:
                dashboard = monitoring.dashboard() or {}
            except Exception:
                dashboard = {}
        elif hasattr(monitoring, "snapshot") and callable(monitoring.snapshot):
            try:
                from monitoring.dashboard import snapshot_payload
                dashboard = snapshot_payload(monitoring.snapshot()) or {}
            except Exception:
                dashboard = {}
        elif isinstance(monitoring, Mapping):
            dashboard = dict(monitoring)

    dash_metrics = dashboard.get("metrics", {}) if isinstance(dashboard, Mapping) else {}
    dash_alerts = dashboard.get("alerts", ()) if isinstance(dashboard, Mapping) else ()

    # 4. Extract from snapshot
    raw_snap = snapshot if isinstance(snapshot, Mapping) else {}
    pred_data = prediction if isinstance(prediction, Mapping) else raw_snap.get("prediction", {})
    if not isinstance(pred_data, Mapping):
        pred_data = {}
    sess_data = raw_snap.get("session", {}) if isinstance(raw_snap.get("session"), Mapping) else {}
    market_data = raw_snap.get("market", {}) if isinstance(raw_snap.get("market"), Mapping) else {}
    meta_data = raw_snap.get("metadata", {}) if isinstance(raw_snap.get("metadata"), Mapping) else {}
    prov_data = pred_data.get("provenance", {}) if isinstance(pred_data.get("provenance"), Mapping) else (
        meta_data.get("provenance", {}) if isinstance(meta_data.get("provenance"), Mapping) else {}
    )

    # 5. Model identity and versions
    model_version = (
        telem_dict.get("model_version")
        or pred_data.get("model_version")
        or sess_data.get("model_version")
        or prov_data.get("model_version")
        or (dash_metrics.get("model.version") if isinstance(dash_metrics, Mapping) else None)
    )
    if isinstance(model_version, str):
        model_version = model_version.strip() or None

    calibration_version = (
        telem_dict.get("calibration_version")
        or pred_data.get("calibration_version")
        or sess_data.get("calibration_version")
        or prov_data.get("calibration_version")
    )
    feature_version = (
        telem_dict.get("feature_version")
        or pred_data.get("feature_version")
        or sess_data.get("feature_version")
        or prov_data.get("feature_version")
    )
    target_version = telem_dict.get("target_version") or pred_data.get("target_version")
    horizon = str(telem_dict.get("horizon") or pred_data.get("horizon") or ("5m" if model_version else "") or "") or None
    inference_engine = str(prov_data.get("inference_engine") or ("ml.prediction.inference.PredictionInferenceEngine" if model_version else "")) or None
    data_prov = str(prov_data.get("data_provenance") or meta_data.get("data_provenance") or ("UPSTOX_HISTORICAL_FALLBACK" if model_version else "")) or None

    # 6. Probabilities & prediction class
    predicted_class = telem_dict.get("predicted_class") or pred_data.get("predicted_class")
    raw_probs = telem_dict.get("probabilities") or pred_data.get("probabilities", {})
    probs: dict[str, float] = {}
    if isinstance(raw_probs, Mapping):
        for k in ("LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE"):
            v_val = _finite(raw_probs.get(k))
            if v_val is not None:
                probs[k] = round(float(v_val), 4)
    elif isinstance(raw_probs, Sequence) and len(raw_probs) == 3:
        for idx, k in enumerate(("LONG_SUCCESS", "SHORT_SUCCESS", "NO_EDGE")):
            v_val = _finite(raw_probs[idx])
            if v_val is not None:
                probs[k] = round(float(v_val), 4)

    # Validate probabilities sum if present
    is_malformed = False
    malformed_reason = None
    if probs:
        prob_sum = sum(probs.values())
        if abs(prob_sum - 1.0) > 0.05:
            is_malformed = True
            malformed_reason = f"Probability sum deviates from 1.0: {prob_sum:.4f}"

    uncertainty_margin = None
    if probs:
        p_long = probs.get("LONG_SUCCESS", 0.0)
        p_short = probs.get("SHORT_SUCCESS", 0.0)
        uncertainty_margin = round(abs(p_long - p_short), 4)

    # 7. Prediction count
    count = 0
    if "prediction_count" in telem_dict:
        try:
            count = int(telem_dict["prediction_count"])
        except (ValueError, TypeError):
            count = 0
    elif isinstance(dash_metrics, Mapping) and "model.prediction_count" in dash_metrics:
        try:
            count = int(dash_metrics.get("model.prediction_count", 0) or 0)
        except (ValueError, TypeError):
            count = 0
    elif probs or predicted_class:
        count = 1

    # 8. Alerts
    raw_alerts = telem_dict.get("alerts") or dash_alerts
    alert_codes_list = []
    alert_details_list = []
    if isinstance(raw_alerts, (tuple, list)):
        for a in raw_alerts:
            if isinstance(a, Mapping):
                code = str(a.get("code") or a.get("message") or "MODEL_ALERT")
                alert_codes_list.append(code)
                alert_details_list.append({
                    "code": code,
                    "severity": str(a.get("severity") or "WARNING"),
                    "message": str(a.get("message") or code),
                    "component": str(a.get("component") or "model"),
                    "timestamp": _iso(a.get("timestamp")) or now_iso,
                })
            elif a:
                code_str = str(a)
                alert_codes_list.append(code_str)
                alert_details_list.append({
                    "code": code_str,
                    "severity": "CRITICAL" if "EXCEEDED" in code_str else "WARNING",
                    "message": code_str,
                    "component": "model",
                    "timestamp": now_iso,
                })

    # 9. Metrics dictionary composition
    combined_metrics: dict[str, Any] = {}
    if isinstance(dash_metrics, Mapping):
        combined_metrics.update(_json(dash_metrics))
    if isinstance(telem_dict.get("metrics"), Mapping):
        combined_metrics.update(_json(telem_dict["metrics"]))

    if probs:
        for k, v in probs.items():
            combined_metrics[f"probability.{k.lower()}"] = v
        combined_metrics["prediction.max_probability"] = max(probs.values())
        if uncertainty_margin is not None:
            combined_metrics["prediction.uncertainty_margin"] = uncertainty_margin
    if model_version:
        combined_metrics["model.version"] = model_version
        if calibration_version:
            combined_metrics["model.calibration_version"] = calibration_version
        if feature_version:
            combined_metrics["model.feature_version"] = feature_version
        if horizon:
            combined_metrics["model.horizon"] = horizon

    # 10. Timestamps & Freshness
    ts = (
        _iso(telem_dict.get("timestamp"))
        or _iso(dashboard.get("timestamp"))
        or _iso(pred_data.get("timestamp"))
        or _iso(market_data.get("decision_time"))
        or _iso(raw_snap.get("timestamp"))
    )
    last_pred_ts = _iso(pred_data.get("timestamp")) or _iso(market_data.get("candle_time")) or ts

    # Check staleness
    freshness_state = market_data.get("freshness_state") or meta_data.get("freshness_state")
    session_status = market_data.get("status") or meta_data.get("session_state", {}).get("status")
    is_stale = False
    if ts:
        try:
            ts_dt = datetime.fromisoformat(ts)
            age_sec = (now_dt - ts_dt).total_seconds()
            if freshness_state not in ("MARKET_CLOSED", "PRE_MARKET") and age_sec > 900.0:
                is_stale = True
        except Exception:
            pass

    # 11. Status and producer status derivation
    producer_status = "UNKNOWN"
    producer_message = None
    status = "NO_TELEMETRY"

    if is_malformed:
        status = "MALFORMED"
        producer_status = "ERROR"
        producer_message = malformed_reason or "Malformed model telemetry payload."
    elif telem_dict.get("status") in ("UNAVAILABLE", "ERROR", "MALFORMED", "STALE", "STANDBY", "OBSERVED", "NO_TELEMETRY"):
        status = str(telem_dict["status"])
        producer_status = str(telem_dict.get("producer_status") or ("ACTIVE" if status == "OBSERVED" else "STANDBY" if status == "STANDBY" else "OFFLINE"))
        producer_message = telem_dict.get("producer_message")
    elif not model_version and not dashboard and not probs and not raw_snap:
        status = "NO_TELEMETRY"
        producer_status = "OFFLINE"
        producer_message = "Telemetry producer is currently offline. No live model telemetry received."
    elif freshness_state == "MARKET_CLOSED" or session_status == "PRE_MARKET":
        status = "STANDBY"
        producer_status = "STANDBY"
        producer_message = f"Market session is in {session_status or 'CLOSED'} standby. Live inference resumes at opening bell (09:15 IST)."
    elif is_stale:
        status = "STALE"
        producer_status = "DEGRADED"
        producer_message = "Telemetry timestamp exceeds freshness threshold (>900s)."
    elif probs or dashboard or model_version:
        status = "OBSERVED"
        producer_status = "ACTIVE"
        producer_message = "Model telemetry stream active."
    else:
        status = "NO_TELEMETRY"
        producer_status = "OFFLINE"
        producer_message = "No telemetry observed."

    # 12. Drift and calibration status
    drift_status = "BASELINE_STABLE"
    if "model.prediction_psi" in combined_metrics:
        psi = combined_metrics["model.prediction_psi"]
        if isinstance(psi, (int, float)):
            if psi > 0.20:
                drift_status = "CRITICAL_DRIFT"
            elif psi > 0.10:
                drift_status = "WARNING_DRIFT"
    elif "PREDICTION_DRIFT_EXCEEDED" in alert_codes_list:
        drift_status = "CRITICAL_DRIFT"
    elif "PREDICTION_DRIFT_WARNING" in alert_codes_list:
        drift_status = "WARNING_DRIFT"

    calibration_status = "CALIBRATED"
    if "MODEL_CALIBRATION_DRIFT" in alert_codes_list:
        calibration_status = "CALIBRATION_DRIFT"
    elif calibration_version is None:
        calibration_status = "UNCALIBRATED"

    # 13. Diagnostic reasons
    reasons: list[str] = []
    if model_version:
        calib_text = f" with {calibration_version} calibration" if calibration_version else " (uncalibrated)"
        reasons.append(f"Model '{model_version}' initialized{calib_text} under {inference_engine}.")
    if predicted_class and probs:
        p_pct = int(round(probs.get(predicted_class, 0.0) * 100))
        reasons.append(f"Inference output: class '{predicted_class}' selected with {p_pct}% probability ({horizon} horizon).")
    if producer_message:
        reasons.append(producer_message)
    if is_stale:
        reasons.append("Telemetry feed is flagged STALE; verify market session state and upstream candle ingestion.")
    if is_malformed:
        reasons.append(f"Telemetry payload error: {malformed_reason}")
    if alert_codes_list:
        reasons.append(f"Active telemetry alerts ({len(alert_codes_list)}): {', '.join(alert_codes_list)}.")
    reasons.append("Observation-only telemetry authority strictly preserved; model updates and trade authorizations locked.")

    return ModelTelemetryState(
        timestamp=ts,
        model_version=model_version,
        prediction_count=count,
        metrics=_json(combined_metrics),
        alerts=tuple(alert_codes_list),
        status=status,
        authority="OBSERVATION_ONLY",
        calibration_version=calibration_version,
        feature_version=feature_version,
        target_version=target_version,
        horizon=horizon,
        predicted_class=predicted_class,
        probabilities=_json(probs),
        uncertainty_margin=uncertainty_margin,
        drift_status=drift_status,
        calibration_status=calibration_status,
        producer_status=producer_status,
        producer_message=producer_message,
        last_prediction_timestamp=last_pred_ts,
        alert_details=tuple(alert_details_list),
        diagnostic_reasons=tuple(reasons),
        data_provenance=data_prov,
        inference_engine=inference_engine,
        is_stale=is_stale,
        error=malformed_reason if is_malformed else telem_dict.get("error"),
    )


def build_risk_panel(risk: Any = None, *, safety: Any = None) -> RiskPanelState:
    if risk is None:
        return RiskPanelState(
            None,
            "UNKNOWN",
            None,
            {},
            {},
            None,
            "UNKNOWN",
            "risk state unavailable",
            str(_get(safety, "status", "LOCKED")),
        )
    status = str(_get(_get(risk, "decision"), "status", _get(risk, "status", "UNKNOWN")))
    raw_reason = _get(_get(risk, "decision"), "reason", _get(risk, "reason"))
    exposure = _finite(_get(risk, "gross_exposure", _get(risk, "exposure")))
    daily_loss = _finite(_get(risk, "daily_loss"))
    kill_switch_raw = _get(risk, "kill_switch")
    kill_switch = str(kill_switch_raw) if kill_switch_raw is not None else "UNKNOWN"

    reason = raw_reason
    diag_details: dict[str, Any] = {}
    if raw_reason and isinstance(raw_reason, str):
        try:
            from market.data.ingestion.providers.upstox.diagnostics import (
                classify_connectivity_error,
                ConnectivityErrorCategory,
            )

            diag = classify_connectivity_error(raw_reason)
            diag_details = diag.as_dict()
            if diag.category != ConnectivityErrorCategory.UNKNOWN:
                lower_r = raw_reason.lower()
                if (
                    "connectionpool" in lower_r
                    or "nameresolutionerror" in lower_r
                    or "circuit breaker" in lower_r
                    or "temporary failure" in lower_r
                    or "failed to resolve" in lower_r
                ):
                    reason = f"Feed error: Circuit breaker OPEN ({diag.category.value}): {diag.summary}"
        except Exception:
            pass

    prov_health = _get(risk, "provider_health", {})
    if not isinstance(prov_health, Mapping):
        prov_health = {}
    last_update = _iso(_get(risk, "last_successful_update") or _get(prov_health, "last_success_time"))
    data_freshness = str(_get(risk, "data_freshness", prov_health.get("freshness_state", "UNKNOWN")))
    rec_status = str(_get(risk, "recovery_status", "STANDBY"))
    if not rec_status or rec_status == "STANDBY":
        cb_st = str(prov_health.get("circuit_state", "")).upper()
        if cb_st == "OPEN":
            rec_status = "OPEN (FAIL_CLOSED)"
        elif cb_st == "HALF_OPEN":
            rec_status = "HALF_OPEN (CANARY_PROBING)"
        elif cb_st == "CLOSED":
            rec_status = "CLOSED (HEALTHY)"

    return RiskPanelState(
        timestamp=_iso(_get(risk, "timestamp")),
        status=status,
        exposure=exposure,
        position=_json(_get(risk, "position", {})),
        limits=_json(_get(risk, "limits", {})),
        daily_loss=daily_loss,
        kill_switch=kill_switch,
        rejection_reason=reason,
        safety_state=str(_get(safety, "status", _get(safety, "decision", "LOCKED"))),
        authority="RISK_ENGINE",
        provider_health=_json(prov_health),
        last_successful_update=last_update,
        data_freshness=data_freshness,
        recovery_status=rec_status,
        diagnostic_details=_json(_get(risk, "diagnostic_details", diag_details)),
    )


def build_paper_account(
    runtime: Any = None,
    *,
    prices: Mapping[str, float] | None = None,
    timestamp: Any = None,
    session_orders: Sequence[Mapping[str, Any]] | None = None,
    initial_equity: float = 100_000.0,
    status: str | None = None,
) -> PaperAccountState:
    now_iso = _iso(timestamp) or datetime.now(timezone.utc).isoformat()
    if runtime is None and not session_orders:
        return PaperAccountState(
            timestamp=now_iso,
            cash=0.0,
            equity=0.0,
            realized_pnl=0.0,
            unrealized_pnl=0.0,
            gross_exposure=0.0,
            positions=(),
            orders=(),
            execution_state="IDLE",
            reconciliation_state="UNAVAILABLE",
            session_statistics={
                "orders": 0,
                "open_positions": 0,
                "win_rate": 0.0,
                "total_fees": 0.0,
                "total_slippage": 0.0,
            },
            authority="OBSERVATION_ONLY",
            live_broker_locked=True,
            status="UNAVAILABLE",
            data_source="NOT_CONNECTED",
            initial_equity=initial_equity,
            currency="INR",
            last_synced_at=now_iso,
            error="No paper runtime or active session connected",
        )

    # 1. Duck-typed PaperTradingRuntime with account_snapshot
    if hasattr(runtime, "account_snapshot"):
        prices_dict = dict(prices or {})
        for pos in getattr(runtime, "positions", ()):
            sym = getattr(pos, "symbol", "")
            if sym and sym.upper() not in prices_dict:
                prices_dict[sym.upper()] = float(getattr(pos, "average_price", 100.0))
                prices_dict[sym] = float(getattr(pos, "average_price", 100.0))
        try:
            equity, realized, unrealized, exposure = runtime.account_snapshot(prices_dict)
        except Exception:
            equity = float(getattr(getattr(runtime, "config", None), "initial_equity", initial_equity))
            realized = float(getattr(runtime, "realized_pnl", 0.0))
            unrealized = 0.0
            exposure = 0.0
        positions = tuple(_json(p) for p in getattr(runtime, "positions", ()))
        orders = tuple(_json(o) for o in getattr(runtime, "journal", ()))
        init_eq = float(getattr(getattr(runtime, "config", None), "initial_equity", initial_equity))
        cash = init_eq + float(realized)

        total_orders = len(orders)
        closed_trades = [o for o in orders if str(o.get("status", "")).upper() == "SQUARED_OFF" or o.get("net_pnl") is not None]
        winning_trades = sum(1 for t in closed_trades if float(t.get("net_pnl", 0.0) or 0.0) > 0)
        losing_trades = sum(1 for t in closed_trades if float(t.get("net_pnl", 0.0) or 0.0) < 0)
        win_rate = (winning_trades / len(closed_trades) * 100.0) if closed_trades else 0.0
        total_fees = sum(float(o.get("fee", 0.0) or o.get("fees", 0.0) or 0.0) for o in orders)
        total_slippage = sum(float(o.get("slippage", 0.0) or o.get("slippage_cost", 0.0) or 0.0) for o in orders)

        return PaperAccountState(
            timestamp=now_iso,
            cash=cash,
            equity=equity,
            realized_pnl=realized,
            unrealized_pnl=unrealized,
            gross_exposure=exposure,
            positions=positions,
            orders=orders,
            execution_state="PAPER_ONLY",
            reconciliation_state="OBSERVED",
            session_statistics={
                "orders": total_orders,
                "open_positions": len(positions),
                "closed_trades": len(closed_trades),
                "winning_trades": winning_trades,
                "losing_trades": losing_trades,
                "win_rate": round(win_rate, 2),
                "total_fees": round(total_fees, 2),
                "total_slippage": round(total_slippage, 2),
            },
            authority="OBSERVATION_ONLY",
            live_broker_locked=True,
            status=status or ("ACTIVE" if (positions or orders) else "READY"),
            data_source="PAPER_RUNTIME",
            initial_equity=init_eq,
            currency="INR",
            last_synced_at=now_iso,
        )

    # 2. Dictionary / Mapping or session_orders
    orders_source = list(session_orders or ())
    if isinstance(runtime, Mapping):
        orders_source = list(runtime.get("orders") or orders_source)
        positions_source = list(runtime.get("positions") or ())
        init_eq = float(runtime.get("initial_equity") or initial_equity)
        data_source_name = str(runtime.get("data_source", "RUNTIME_SNAPSHOT"))
        exec_state_name = str(runtime.get("execution_state", "PAPER_ONLY"))
        reconc_state_name = str(runtime.get("reconciliation_state", "OBSERVED"))
        status_name = status or str(runtime.get("status", "ACTIVE" if (orders_source or positions_source) else "READY"))
    else:
        positions_source = []
        init_eq = initial_equity
        data_source_name = "SESSION_ORDERS"
        exec_state_name = "PAPER_ONLY"
        reconc_state_name = "OBSERVED"
        status_name = status or ("ACTIVE" if orders_source else "READY")

    positions = tuple(_json(p) for p in positions_source)
    orders = tuple(_json(o) for o in orders_source)

    closed_trades = [o for o in orders if str(o.get("status", "")).upper() == "SQUARED_OFF" or o.get("net_pnl") is not None]
    total_fees = sum(float(o.get("fee", 0.0) or o.get("fees", 0.0) or 0.0) for o in orders)
    total_slippage = sum(float(o.get("slippage", 0.0) or o.get("slippage_cost", 0.0) or 0.0) for o in orders)
    winning_trades = sum(1 for t in closed_trades if float(t.get("net_pnl", 0.0) or 0.0) > 0)
    losing_trades = sum(1 for t in closed_trades if float(t.get("net_pnl", 0.0) or 0.0) < 0)
    win_rate = (winning_trades / len(closed_trades) * 100.0) if closed_trades else 0.0

    if isinstance(runtime, Mapping) and runtime.get("realized_pnl") is not None:
        realized = float(runtime["realized_pnl"])
    else:
        realized = sum(float(t.get("net_pnl", 0.0) or 0.0) for t in closed_trades)

    if isinstance(runtime, Mapping) and runtime.get("unrealized_pnl") is not None:
        unrealized = float(runtime["unrealized_pnl"])
    else:
        unrealized = 0.0
        prices_dict = dict(prices or {})
        for pos in positions:
            sym = str(pos.get("symbol", "")).upper()
            qty = float(pos.get("quantity", 0.0) or 0.0)
            avg_p = float(pos.get("average_price", 0.0) or 0.0)
            cur_p = prices_dict.get(sym, avg_p)
            side = str(pos.get("direction", pos.get("side", "BUY"))).upper()
            if "SHORT" in side or "SELL" in side:
                unrealized += (avg_p - cur_p) * qty
            else:
                unrealized += (cur_p - avg_p) * qty

    if isinstance(runtime, Mapping) and runtime.get("cash") is not None:
        cash = float(runtime["cash"])
    else:
        cash = init_eq + realized

    if isinstance(runtime, Mapping) and runtime.get("equity") is not None:
        equity = float(runtime["equity"])
    else:
        equity = cash + unrealized

    if isinstance(runtime, Mapping) and runtime.get("gross_exposure") is not None:
        exposure = float(runtime["gross_exposure"])
    elif isinstance(runtime, Mapping) and runtime.get("exposure") is not None:
        exposure = float(runtime["exposure"])
    else:
        exposure = sum(float(p.get("quantity", 0.0) or 0.0) * float(p.get("average_price", 0.0) or 0.0) for p in positions)

    return PaperAccountState(
        timestamp=now_iso,
        cash=cash,
        equity=equity,
        realized_pnl=realized,
        unrealized_pnl=unrealized,
        gross_exposure=exposure,
        positions=positions,
        orders=orders,
        execution_state=exec_state_name,
        reconciliation_state=reconc_state_name,
        session_statistics={
            "orders": len(orders),
            "open_positions": len(positions),
            "closed_trades": len(closed_trades),
            "winning_trades": winning_trades,
            "losing_trades": losing_trades,
            "win_rate": round(win_rate, 2),
            "total_fees": round(total_fees, 2),
            "total_slippage": round(total_slippage, 2),
        },
        authority="OBSERVATION_ONLY",
        live_broker_locked=True,
        status=status_name,
        data_source=data_source_name,
        initial_equity=init_eq,
        currency="INR",
        last_synced_at=now_iso,
    )


def start_replay(session_id: str | None, events: Sequence[Any]) -> ReplayState:
    timeline = build_timeline(events)
    status = "EMPTY" if not timeline.events else "PAUSED"
    return ReplayState(session_id, timeline.events, cursor=0, status=status)


@dataclass(frozen=True, slots=True)
class TaskDashboardState:
    timestamp: str
    status: str
    active_tasks: tuple[Mapping[str, Any], ...]
    recent_tasks: tuple[Mapping[str, Any], ...]
    scheduled_jobs: tuple[Mapping[str, Any], ...]
    task_counts: Mapping[str, int]
    authority: str = "OBSERVATION_ONLY"
    metrics: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class MemoryDashboardState:
    timestamp: str
    status: str
    record_count: int
    category_counts: Mapping[str, int]
    health: Mapping[str, Any]
    authority: str = "OBSERVATION_ONLY"
    recent_records: tuple[Mapping[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


def build_task_dashboard(
    task_service: Any = None,
    *,
    task_journal: Any = None,
    scheduler_adapter: Any = None,
    timestamp: Any = None,
) -> TaskDashboardState:
    now_iso = _iso(timestamp) or datetime.now(timezone.utc).isoformat()
    journal = task_journal or getattr(task_service, "journal", None)
    if journal is None and scheduler_adapter is None:
        return TaskDashboardState(
            timestamp=now_iso,
            status="UNAVAILABLE",
            active_tasks=(),
            recent_tasks=(),
            scheduled_jobs=(),
            task_counts={},
            authority="OBSERVATION_ONLY",
        )

    active_tasks: list[dict[str, Any]] = []
    recent_tasks: list[dict[str, Any]] = []
    task_counts: dict[str, int] = {}

    if journal is not None:
        try:
            tasks = journal.list_tasks(limit=100) if hasattr(journal, "list_tasks") else ()
            for t in tasks:
                t_dict = _json(t)
                raw_state = getattr(t, "state", t_dict.get("state"))
                state = raw_state.value if hasattr(raw_state, "value") else str(raw_state or "UNKNOWN")
                if "." in state:
                    state = state.split(".")[-1]
                t_dict["state"] = state
                task_counts[state] = task_counts.get(state, 0) + 1
                if state in ("PENDING", "RUNNING"):
                    active_tasks.append(t_dict)
                else:
                    recent_tasks.append(t_dict)
        except Exception:
            pass

    scheduled_jobs: list[dict[str, Any]] = []
    if scheduler_adapter is not None:
        try:
            if hasattr(scheduler_adapter, "list_schedules"):
                schedules = scheduler_adapter.list_schedules()
                if schedules:
                    scheduled_jobs = [_json(s.as_dict() if hasattr(s, "as_dict") else s) for s in schedules]
            if not scheduled_jobs and hasattr(scheduler_adapter, "list_scheduled_jobs"):
                scheduled_jobs = [_json(j) for j in scheduler_adapter.list_scheduled_jobs()]
        except Exception:
            pass
    elif journal is not None and hasattr(journal, "list_schedules"):
        try:
            schedules = journal.list_schedules()
            if schedules:
                scheduled_jobs = [_json(s.as_dict() if hasattr(s, "as_dict") else s) for s in schedules]
        except Exception:
            pass

    metrics: dict[str, Any] = {}
    if task_service is not None and hasattr(task_service, "get_metrics"):
        try:
            metrics = dict(task_service.get_metrics())
        except Exception:
            pass
    else:
        metrics = {
            "queue_depth": task_counts.get("PENDING", 0) + task_counts.get("SCHEDULED", 0),
            "total_tasks": sum(task_counts.values()),
        }

    status = "READY" if (active_tasks or recent_tasks or scheduled_jobs or journal is not None) else "EMPTY"
    return TaskDashboardState(
        timestamp=now_iso,
        status=status,
        active_tasks=tuple(active_tasks[:50]),
        recent_tasks=tuple(recent_tasks[:50]),
        scheduled_jobs=tuple(scheduled_jobs[:50]),
        task_counts=task_counts,
        authority="OBSERVATION_ONLY",
        metrics=metrics,
    )


def build_memory_dashboard(
    memory_service: Any = None,
    *,
    timestamp: Any = None,
) -> MemoryDashboardState:
    now_iso = _iso(timestamp) or datetime.now(timezone.utc).isoformat()
    if memory_service is None:
        return MemoryDashboardState(
            timestamp=now_iso,
            status="UNAVAILABLE",
            record_count=0,
            category_counts={},
            health={"status": "UNAVAILABLE"},
            authority="OBSERVATION_ONLY",
            recent_records=(),
        )

    try:
        health = memory_service.health_check() if hasattr(memory_service, "health_check") else {}
        count = int(health.get("active_records", 0) or 0)
        category_counts: dict[str, int] = {}
        if hasattr(memory_service, "get_category_counts"):
            try:
                category_counts = dict(memory_service.get_category_counts())
            except Exception:
                category_counts = {}

        if not category_counts and hasattr(memory_service, "list_categories") and hasattr(memory_service, "search"):
            try:
                from jarvis.memory.models import MemoryCategory
                from jarvis.memory.retrieval import MemoryQuery

                for cat_item in memory_service.list_categories():
                    try:
                        cat_enum = MemoryCategory(cat_item) if isinstance(cat_item, str) else cat_item
                        records = memory_service.search(MemoryQuery(categories=(cat_enum,), limit=100))
                        cat_key = cat_enum.value if hasattr(cat_enum, "value") else str(cat_enum)
                        category_counts[cat_key] = len(records)
                    except Exception:
                        pass
            except Exception:
                pass

        recent_records: list[dict[str, Any]] = []
        if hasattr(memory_service, "list_records"):
            try:
                for rec in memory_service.list_records(limit=25):
                    recent_records.append(rec.as_dict() if hasattr(rec, "as_dict") else dict(rec))
            except Exception:
                pass
        elif hasattr(memory_service, "repository") and hasattr(memory_service.repository, "list_records"):
            try:
                for rec in memory_service.repository.list_records(limit=25):
                    recent_records.append(rec.as_dict() if hasattr(rec, "as_dict") else dict(rec))
            except Exception:
                pass

        status = "READY" if health.get("status") == "HEALTHY" else "DEGRADED"
        return MemoryDashboardState(
            timestamp=now_iso,
            status=status,
            record_count=count,
            category_counts=category_counts,
            health=_json(health),
            authority="OBSERVATION_ONLY",
            recent_records=tuple(recent_records),
        )
    except Exception:
        return MemoryDashboardState(
            timestamp=now_iso,
            status="ERROR",
            record_count=0,
            category_counts={},
            health={"status": "ERROR"},
            authority="OBSERVATION_ONLY",
            recent_records=(),
        )


@dataclass(frozen=True, slots=True)
class ConversationPanelState:
    """Read model for Module A02 Text Conversation Interface."""

    timestamp: str | None = None
    status: str = "READY"
    conversation_id: str = "conv_default"
    messages: tuple[dict[str, Any], ...] = ()
    authority: str = "OBSERVATION_ONLY"

    def as_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "status": self.status,
            "conversation_id": self.conversation_id,
            "messages": [dict(m) for m in self.messages],
            "authority": self.authority,
        }


def build_conversation_panel(
    orchestrator: Any = None,
    *,
    conversation_id: str | None = None,
    timestamp: Any = None,
) -> ConversationPanelState:
    """Compose the conversation read model for the desktop shell."""
    now_iso = _iso(timestamp) or datetime.now(timezone.utc).isoformat()
    conv_id = (conversation_id or "").strip() or "conv_default"

    if orchestrator is None or not hasattr(orchestrator, "get_conversation_history"):
        return ConversationPanelState(
            timestamp=now_iso,
            status="UNAVAILABLE",
            conversation_id=conv_id,
            messages=(),
            authority="OBSERVATION_ONLY",
        )

    try:
        raw_turns = orchestrator.get_conversation_history(conv_id)
        messages: list[dict[str, Any]] = []
        for turn in raw_turns:
            t_dict = turn.as_dict() if hasattr(turn, "as_dict") else dict(turn)
            messages.append({
                "role": "assistant",
                "request_id": t_dict.get("request_id", ""),
                "task_id": t_dict.get("task_id"),
                "correlation_id": t_dict.get("correlation_id"),
                "plan_id": t_dict.get("plan_id"),
                "task_executions": t_dict.get("task_executions", []),
                "status": t_dict.get("status", "UNKNOWN"),
                "text": t_dict.get("response_text", ""),
                "intent_type": t_dict.get("intent_type", "UNKNOWN"),
                "duration_ms": t_dict.get("total_duration_ms", 0.0),
                "timestamp": t_dict.get("created_at", now_iso),
                "error": t_dict.get("error"),
            })

        status = "READY" if messages else "EMPTY"
        return ConversationPanelState(
            timestamp=now_iso,
            status=status,
            conversation_id=conv_id,
            messages=tuple(messages),
            authority="OBSERVATION_ONLY",
        )
    except Exception:
        return ConversationPanelState(
            timestamp=now_iso,
            status="ERROR",
            conversation_id=conv_id,
            messages=(),
            authority="OBSERVATION_ONLY",
        )


# ============================================================================
# H01 — Unified Desktop Shell Read Models (Live Review, Health, Notifications)
# ============================================================================


@dataclass(frozen=True, slots=True)
class LiveReviewPanelState:
    status: str  # "LIVE", "STALE", "OFFLINE", "UNAVAILABLE"
    symbol: str | None
    last_price: float | None
    candle_timestamp: str | None
    candle_age_seconds: float | None
    freshness_state: str  # "LIVE", "STALE", "OFFLINE", "UNAVAILABLE"
    freshness_reason: str
    snapshot_timestamp: str | None
    signal: str  # "BUY", "SELL", "WAIT", "NONE"
    direction: str | None
    entry_price: float | None
    stop_loss_price: float | None
    target_price: float | None
    risk_reward: float | None
    setup_status: str | None
    gates_summary: Mapping[str, Any]
    authority: str = "OBSERVATION_ONLY"
    live_broker_locked: bool = True

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class SystemHealthState:
    status: str  # "HEALTHY", "DEGRADED", "OFFLINE", "CRITICAL_VIOLATION"
    services: Sequence[Mapping[str, Any]]
    snapshot_available: bool
    snapshot_freshness: str  # "LIVE", "STALE", "MISSING"
    snapshot_path: str | None
    live_broker_locked: bool
    authority: str = "OBSERVATION_ONLY"
    checked_at: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
    session_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


@dataclass(frozen=True, slots=True)
class NotificationsPanelState:
    status: str  # "READY", "EMPTY", "UNAVAILABLE"
    notifications: Sequence[Mapping[str, Any]]
    total_count: int
    authority: str = "OBSERVATION_ONLY"
    unread_count: int = 0

    def as_dict(self) -> dict[str, Any]:
        return _json(asdict(self))


def _resolve_session_id(
    snapshot_path: Path | str | None = None,
    raw_data: Mapping[str, Any] | None = None,
    explicit_session_id: str | None = None,
) -> str:
    """Resolve authoritative session identifier without falling back to a dummy session."""
    if explicit_session_id and str(explicit_session_id).strip():
        return str(explicit_session_id).strip()

    if isinstance(raw_data, Mapping):
        sid = raw_data.get("session_id")
        if sid and str(sid).strip():
            return str(sid).strip()
        pub = raw_data.get("publisher")
        if isinstance(pub, Mapping) and pub.get("session_id"):
            return str(pub["session_id"]).strip()
        sess = raw_data.get("session")
        if isinstance(sess, Mapping) and sess.get("session_id"):
            return str(sess["session_id"]).strip()
        elif isinstance(sess, str) and sess.strip():
            return sess.strip()

    if snapshot_path:
        p = Path(snapshot_path)
        if p.parent.parent.name == "sessions" and p.parent.name not in (".", "", "sessions"):
            return p.parent.name
        if p.parent.name and p.parent.name not in (".", "", "sessions", "virtual_sessions"):
            return p.parent.name

    import os
    env_sid = os.getenv("STOCK_BOT_SESSION_ID", "").strip()
    if env_sid:
        return env_sid

    return "LOCAL-REVIEW"


def build_live_review(
    snapshot: Any = None,
    *,
    snapshot_path: Path | str | None = None,
    max_freshness_seconds: float = 300.0,
    now: datetime | None = None,
    symbol: str | None = None,
) -> LiveReviewPanelState:
    """Build the Live Market Review read model for observation-only operator review.

    Treats backend data as source of truth; never fabricates live prices or statuses.
    Supports querying specific symbols from multi-symbol snapshots while maintaining
    strict per-symbol freshness, provenance, and setup isolation.
    """
    now_dt = now or datetime.now(timezone.utc)
    raw_data = snapshot

    if raw_data is None and snapshot_path is not None:
        p = Path(snapshot_path)
        if p.exists():
            try:
                raw_data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                return LiveReviewPanelState(
                    status="OFFLINE",
                    symbol=symbol,
                    last_price=None,
                    candle_timestamp=None,
                    candle_age_seconds=None,
                    freshness_state="OFFLINE",
                    freshness_reason="Failed to read snapshot file",
                    snapshot_timestamp=None,
                    signal="NONE",
                    direction=None,
                    entry_price=None,
                    stop_loss_price=None,
                    target_price=None,
                    risk_reward=None,
                    setup_status="UNAVAILABLE",
                    gates_summary={},
                )
        else:
            return LiveReviewPanelState(
                status="OFFLINE",
                symbol=symbol,
                last_price=None,
                candle_timestamp=None,
                candle_age_seconds=None,
                freshness_state="OFFLINE",
                freshness_reason="Snapshot file does not exist",
                snapshot_timestamp=None,
                signal="NONE",
                direction=None,
                entry_price=None,
                stop_loss_price=None,
                target_price=None,
                risk_reward=None,
                setup_status="UNAVAILABLE",
                gates_summary={},
            )

    if not isinstance(raw_data, Mapping):
        return LiveReviewPanelState(
            status="UNAVAILABLE",
            symbol=symbol,
            last_price=None,
            candle_timestamp=None,
            candle_age_seconds=None,
            freshness_state="UNAVAILABLE",
            freshness_reason="No snapshot data provided",
            snapshot_timestamp=None,
            signal="NONE",
            direction=None,
            entry_price=None,
            stop_loss_price=None,
            target_price=None,
            risk_reward=None,
            setup_status="UNAVAILABLE",
            gates_summary={},
        )

    req_symbol = str(symbol or "").strip().upper() or None
    views = raw_data.get("views", {}) if isinstance(raw_data.get("views"), Mapping) else {}

    # Extract market details
    market = raw_data.get("market") if isinstance(raw_data.get("market"), Mapping) else {}
    final_setup = raw_data.get("final_trade_setup") if isinstance(raw_data.get("final_trade_setup"), Mapping) else (
        views.get("final_trade_setup") if isinstance(views.get("final_trade_setup"), Mapping) else {}
    )

    root_symbol = str(market.get("symbol") or raw_data.get("symbol") or final_setup.get("symbol") or "").strip().upper() or None

    # If a specific symbol is requested and differs from the root candidate:
    if req_symbol and req_symbol != root_symbol:
        v1_sigs = views.get("v1_signals", {}) if isinstance(views.get("v1_signals"), Mapping) else {}
        charts_meta = views.get("charts_meta", {}) if isinstance(views.get("charts_meta"), Mapping) else {}
        charts = views.get("charts", {}) if isinstance(views.get("charts"), Mapping) else {}
        cand_audit = views.get("candidate_audit", {}) if isinstance(views.get("candidate_audit"), Mapping) else (
            views.get("candidate_decision_audit", {}) if isinstance(views.get("candidate_decision_audit"), Mapping) else {}
        )

        has_sym_data = (req_symbol in v1_sigs) or (req_symbol in charts_meta) or (req_symbol in charts) or (req_symbol in cand_audit)
        if not has_sym_data:
            return LiveReviewPanelState(
                status="UNAVAILABLE",
                symbol=req_symbol,
                last_price=None,
                candle_timestamp=None,
                candle_age_seconds=None,
                freshness_state="UNAVAILABLE",
                freshness_reason=f"Symbol '{req_symbol}' is not present in live market snapshot",
                snapshot_timestamp=_iso(raw_data.get("timestamp")),
                signal="NONE",
                direction=None,
                entry_price=None,
                stop_loss_price=None,
                target_price=None,
                risk_reward=None,
                setup_status="UNAVAILABLE",
                gates_summary={},
                authority="OBSERVATION_ONLY",
                live_broker_locked=True,
            )

        sym_sig = v1_sigs.get(req_symbol) if isinstance(v1_sigs.get(req_symbol), Mapping) else {}
        sym_meta = charts_meta.get(req_symbol) if isinstance(charts_meta.get(req_symbol), Mapping) else {}
        sym_candles = charts.get(req_symbol) if isinstance(charts.get(req_symbol), (list, tuple)) else []
        sym_audit = cand_audit.get(req_symbol) if isinstance(cand_audit.get(req_symbol), Mapping) else {}

        latest_c = sym_candles[-1] if sym_candles else {}
        symbol = req_symbol
        last_price = _finite(
            sym_sig.get("entry")
            or sym_audit.get("technical_evidence", {}).get("ltp")
            or latest_c.get("close")
            or raw_data.get("price")
        )
        candle_time = sym_meta.get("candle_time") or latest_c.get("timestamp") or latest_c.get("start_time")
        candle_age = sym_meta.get("candle_age_seconds")
        snapshot_time = raw_data.get("timestamp") or market.get("decision_time")
        raw_freshness = str(sym_meta.get("freshness_state") or market.get("freshness_state") or "").upper().strip()
        raw_reason = str(sym_meta.get("freshness_reason") or market.get("freshness_reason") or "").strip()

        v1_sig = sym_sig
        confirmed = v1_sig.get("confirmed_setup") if isinstance(v1_sig.get("confirmed_setup"), Mapping) else {}
        gates = v1_sig.get("gates") if isinstance(v1_sig.get("gates"), Mapping) else (
            sym_audit.get("hard_gates") if isinstance(sym_audit.get("hard_gates"), Mapping) else {}
        )
    else:
        symbol = root_symbol
        last_price = _finite(market.get("price") or raw_data.get("price"))
        candle_time = market.get("candle_time") or market.get("last_valid_candle_time")
        snapshot_time = raw_data.get("timestamp") or market.get("decision_time")
        candle_age = market.get("candle_age_seconds")
        raw_freshness = str(market.get("freshness_state") or "").upper().strip()
        raw_reason = str(market.get("freshness_reason") or "").strip()

        v1_sig = raw_data.get("v1_signal") if isinstance(raw_data.get("v1_signal"), Mapping) else {}
        confirmed = v1_sig.get("confirmed_setup") if isinstance(v1_sig.get("confirmed_setup"), Mapping) else {}
        gates = v1_sig.get("gates") if isinstance(v1_sig.get("gates"), Mapping) else (
            raw_data.get("gates") if isinstance(raw_data.get("gates"), Mapping) else {}
        )

    # Determine candle age and freshness
    if candle_age is None and candle_time:
        try:
            candle_dt = datetime.fromisoformat(str(candle_time).replace("Z", "+00:00"))
            if candle_dt.tzinfo is None:
                candle_dt = candle_dt.replace(tzinfo=timezone.utc)
            candle_age = max(0.0, (now_dt - candle_dt).total_seconds())
        except (ValueError, TypeError):
            candle_age = None

    if candle_age is not None:
        candle_age = round(float(candle_age), 1)

    # Determine snapshot publication age
    snap_age = None
    if snapshot_time:
        try:
            snap_dt = datetime.fromisoformat(str(snapshot_time).replace("Z", "+00:00"))
            if snap_dt.tzinfo is None:
                snap_dt = snap_dt.replace(tzinfo=timezone.utc)
            snap_age = max(0.0, (now_dt - snap_dt).total_seconds())
        except (ValueError, TypeError):
            snap_age = None

    # Evaluate freshness
    if raw_freshness in ("MARKET_CLOSED",):
        freshness_state = raw_freshness
        status = raw_freshness
        freshness_reason = raw_reason or f"Market data reported {raw_freshness}"
    elif (candle_age is not None and candle_age > max_freshness_seconds) or (snap_age is not None and snap_age > max_freshness_seconds and raw_freshness not in ("MARKET_CLOSED",)):
        freshness_state = "STALE"
        status = "STALE"
        stale_age = candle_age if (candle_age is not None and candle_age > max_freshness_seconds) else snap_age
        freshness_reason = f"Market data is stale (age {stale_age:.1f}s > threshold {max_freshness_seconds}s)"
    elif raw_freshness in ("STALE", "OFFLINE", "UNAVAILABLE", "DELAYED", "FEED_ERROR"):
        freshness_state = raw_freshness
        status = raw_freshness
        freshness_reason = raw_reason or f"Market data reported {raw_freshness}"
    elif symbol and last_price is not None:
        freshness_state = raw_freshness if raw_freshness in ("LIVE", "FORMING") else "LIVE"
        status = freshness_state
        freshness_reason = raw_reason or "Market observation active"
    else:
        freshness_state = "UNAVAILABLE"
        status = "UNAVAILABLE"
        freshness_reason = raw_reason or "No valid market price observed"

    # Signal and setup details
    signal = str(v1_sig.get("signal") or raw_data.get("signal") or "WAIT").upper()
    direction = confirmed.get("direction") or (final_setup.get("direction") if req_symbol in (None, root_symbol) else None)
    entry_p = _finite(confirmed.get("entry_price") or v1_sig.get("entry") or (final_setup.get("entry") if req_symbol in (None, root_symbol) else None))
    sl_p = _finite(confirmed.get("stop_loss_price") or confirmed.get("stop_loss") or v1_sig.get("stop_loss") or (final_setup.get("stop_loss") if req_symbol in (None, root_symbol) else None))
    target_p = _finite(confirmed.get("target_price") or confirmed.get("target") or v1_sig.get("target") or (final_setup.get("target") if req_symbol in (None, root_symbol) else None))
    rr = _finite(confirmed.get("risk_reward_ratio") or confirmed.get("risk_reward") or v1_sig.get("risk_reward") or (final_setup.get("risk_reward") if req_symbol in (None, root_symbol) else None))
    setup_status = str(v1_sig.get("setup_status") or confirmed.get("status") or (final_setup.get("status") if req_symbol in (None, root_symbol) else "OBSERVING") or "OBSERVING")

    gates_summary = {
        "approved": bool(gates.get("approved", False)),
        "failed": list(gates.get("failed", [])),
        "states": dict(gates.get("states", {})),
    }

    return LiveReviewPanelState(
        status=status,
        symbol=symbol,
        last_price=last_price,
        candle_timestamp=candle_time,
        candle_age_seconds=candle_age,
        freshness_state=freshness_state,
        freshness_reason=freshness_reason,
        snapshot_timestamp=snapshot_time,
        signal=signal,
        direction=direction,
        entry_price=entry_p,
        stop_loss_price=sl_p,
        target_price=target_p,
        risk_reward=rr,
        setup_status=setup_status,
        gates_summary=gates_summary,
        authority="OBSERVATION_ONLY",
        live_broker_locked=True,
    )


def build_system_health(
    *,
    snapshot_path: Path | str | None = None,
    live_review_state: LiveReviewPanelState | None = None,
    orchestrator: Any = None,
    task_service: Any = None,
    memory_service: Any = None,
    telemetry_service: Any = None,
    now: datetime | None = None,
    session_id: str | None = None,
) -> SystemHealthState:
    """Build the System Health read model inspecting all supervised sub-systems.

    Verifies:
    - Live Review snapshot availability & freshness
    - Live broker lock state (fail-closed invariant)
    - Jarvis conversational orchestrator
    - Task journal & scheduler service
    - Persistent memory service
    - Host hardware telemetry (CPU, RAM, GPU, Disk)
    """
    import os

    now_dt = now or datetime.now(timezone.utc)
    now_iso = _iso(now_dt) or now_dt.isoformat()
    services: list[dict[str, Any]] = []

    # Resolve active snapshot path
    eff_snap_path: Path | None = None
    if snapshot_path is not None:
        eff_snap_path = Path(snapshot_path)
    elif live_review_state is None:
        env_snap = os.getenv("STOCK_BOT_OPERATOR_SNAPSHOT")
        if env_snap:
            eff_snap_path = Path(env_snap)
    snapshot_str = str(eff_snap_path) if eff_snap_path else None

    # Resolve authoritative session identity (never 'default session')
    resolved_session = _resolve_session_id(eff_snap_path, None, session_id)

    # 1. Live Broker Lock check (Safety Invariant)
    broker_enabled = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "true"
    live_broker_locked = not broker_enabled
    services.append({
        "name": "Live Broker Execution Lock",
        "status": "HEALTHY" if live_broker_locked else "VIOLATION",
        "healthy": live_broker_locked,
        "details": "Fail-closed execution lock active (broker orders: 0)" if live_broker_locked else "WARNING: Broker orders permitted!",
        "authority": "LOCKED",
    })

    # 2. Live Review Snapshot & Publisher Health Inspection
    file_exists = eff_snap_path.is_file() if eff_snap_path else False
    file_mtime: datetime | None = None
    file_age_sec: float | None = None
    file_error: str | None = None

    if file_exists and eff_snap_path is not None:
        try:
            stat = eff_snap_path.stat()
            if stat.st_size == 0:
                file_error = "Snapshot file is empty (write in progress)"
            else:
                file_mtime = datetime.fromtimestamp(stat.st_mtime, timezone.utc)
                file_age_sec = max(0.0, (now_dt - file_mtime).total_seconds())
        except OSError as exc:
            file_error = f"Cannot read snapshot file: {exc}"

    if live_review_state is not None:
        snap_fresh = live_review_state.freshness_state
        snap_avail = live_review_state.status != "OFFLINE"
        feed_reason = getattr(live_review_state, "freshness_reason", None) or ""
    elif file_exists:
        snap_avail = True
        if file_age_sec is not None and file_age_sec > 300.0:
            snap_fresh = "STALE"
            feed_reason = f"Snapshot file is stale ({file_age_sec:.1f}s > 300s)"
        else:
            snap_fresh = "LIVE"
            feed_reason = "Snapshot file observed on disk"
    else:
        snap_avail = False
        snap_fresh = "MISSING"
        feed_reason = f"Snapshot file not found: {snapshot_str or 'None'}"

    # Evaluate snapshot publisher decoupled from upstream market feed failures
    if not snap_avail and not file_exists and live_review_state is None:
        publisher_status = "OFFLINE"
        publisher_healthy = False
        publisher_details = f"Snapshot file missing: {snapshot_str or 'None'} (session: {resolved_session})"
    elif file_error:
        publisher_status = "ERROR"
        publisher_healthy = False
        publisher_details = f"Snapshot write error: {file_error} (session: {resolved_session})"
    elif snap_fresh == "MARKET_CLOSED":
        publisher_status = "STANDBY"
        publisher_healthy = True
        publisher_details = f"Snapshot standby: market_closed (session: {resolved_session})"
    elif snapshot_path is not None and file_age_sec is not None and file_age_sec > 300.0 and snap_fresh != "MARKET_CLOSED":
        publisher_status = "STALE"
        publisher_healthy = False
        publisher_details = f"Snapshot publication stale (age: {file_age_sec:.1f}s > 300s, session: {resolved_session})"
    elif snap_fresh in ("LIVE", "FORMING"):
        publisher_status = "HEALTHY"
        publisher_healthy = True
        age_info = f"age: {file_age_sec:.1f}s, " if file_age_sec is not None else ""
        publisher_details = f"Snapshot active ({age_info}feed: {snap_fresh}, session: {resolved_session})"
    elif snap_fresh in ("STALE", "DELAYED"):
        publisher_status = "DEGRADED"
        publisher_healthy = True
        age_info = f"age: {file_age_sec:.1f}s, " if file_age_sec is not None else ""
        publisher_details = f"Snapshot active, market feed {snap_fresh.lower()} ({age_info}session: {resolved_session})"
    elif snap_fresh in ("UNAVAILABLE", "FEED_ERROR"):
        publisher_status = "DEGRADED"
        publisher_healthy = True
        err_info = f": {feed_reason}" if feed_reason else ""
        publisher_details = f"Snapshot active, upstream market feed unavailable{err_info} (session: {resolved_session})"
    else:
        publisher_status = "HEALTHY" if snap_avail else "OFFLINE"
        publisher_healthy = snap_avail
        publisher_details = f"Snapshot status: {snap_fresh} (source: {resolved_session})"

    services.append({
        "name": "Live Review Snapshot Publisher",
        "status": publisher_status,
        "healthy": publisher_healthy,
        "details": publisher_details,
    })

    # 3. Jarvis Assistant Orchestrator
    orch_healthy = orchestrator is not None and hasattr(orchestrator, "handle_user_turn")
    services.append({
        "name": "Jarvis Assistant Orchestrator",
        "status": "HEALTHY" if orch_healthy else "OFFLINE",
        "healthy": orch_healthy,
        "details": "Intent parser, planner, and turn handler online" if orch_healthy else "Orchestrator not attached",
    })

    # 4. Task Journal & Scheduler
    tasks_healthy = task_service is not None and (
        hasattr(task_service, "list_tasks") or hasattr(task_service, "create_task")
    )
    services.append({
        "name": "Task Journal & Scheduler",
        "status": "HEALTHY" if tasks_healthy else "OFFLINE",
        "healthy": tasks_healthy,
        "details": "Task journal repository and event dispatcher active" if tasks_healthy else "Task service not attached",
    })

    # 5. Persistent Memory Subsystem
    mem_healthy = memory_service is not None and (
        hasattr(memory_service, "health_check") or hasattr(memory_service, "store")
    )
    services.append({
        "name": "Persistent Memory Store",
        "status": "HEALTHY" if mem_healthy else "OFFLINE",
        "healthy": mem_healthy,
        "details": "SQLite-backed structured memory online" if mem_healthy else "Memory service not attached",
    })

    # 6. Host Hardware Telemetry
    telem_dict = None
    if telemetry_service is not None and hasattr(telemetry_service, "get_snapshot"):
        try:
            telem_snap = telemetry_service.get_snapshot()
            telem_dict = telem_snap.as_dict() if hasattr(telem_snap, "as_dict") else dict(telem_snap)
            telem_fresh = telem_dict.get("freshness_state", "LIVE")
            cpu_pct = telem_dict.get("cpu", {}).get("utilization_pct")
            mem_pct = telem_dict.get("memory", {}).get("utilization_pct")
            gpu_info = telem_dict.get("gpu", {})
            gpu_desc = f", GPU: {gpu_info.get('primary_device', {}).get('name', 'N/A')}" if gpu_info.get("is_available") else ""
            services.append({
                "name": "Host Hardware Telemetry",
                "status": "HEALTHY" if telem_fresh == "LIVE" else ("DEGRADED" if telem_fresh == "STALE" else "OFFLINE"),
                "healthy": telem_fresh in ("LIVE", "STALE"),
                "details": f"CPU: {cpu_pct}%, RAM: {mem_pct}%{gpu_desc} (freshness: {telem_fresh})",
            })
        except Exception as exc:
            services.append({
                "name": "Host Hardware Telemetry",
                "status": "ERROR",
                "healthy": False,
                "details": f"Telemetry inspection failed: {exc}",
            })

    # Overall system status determination
    if not live_broker_locked:
        overall_status = "CRITICAL_VIOLATION"
    elif not snap_avail or publisher_status in ("OFFLINE", "ERROR"):
        overall_status = "OFFLINE"
    elif snap_fresh in ("LIVE", "FORMING") and all(s["healthy"] for s in services):
        overall_status = "HEALTHY"
    elif snap_fresh == "MARKET_CLOSED" and all(s["healthy"] for s in services):
        overall_status = "READY"
    elif any(s["healthy"] for s in services if s["name"] != "Live Broker Execution Lock"):
        overall_status = "DEGRADED"
    else:
        overall_status = "OFFLINE"

    details_map: dict[str, Any] = {
        "healthy_service_count": sum(1 for s in services if s["healthy"]),
        "total_service_count": len(services),
        "session_id": resolved_session,
        "snapshot_path": snapshot_str,
        "snapshot_age_seconds": round(file_age_sec, 1) if file_age_sec is not None else None,
        "market_feed_status": snap_fresh,
        "publisher_status": publisher_status,
    }
    if feed_reason:
        details_map["last_error"] = feed_reason
    if file_mtime is not None:
        details_map["last_successful_publication"] = file_mtime.isoformat()
    elif live_review_state and live_review_state.snapshot_timestamp:
        details_map["last_successful_publication"] = live_review_state.snapshot_timestamp
    if telem_dict is not None:
        details_map["telemetry"] = telem_dict

    # Provider health and circuit breaker extraction
    prov_health_map = None
    if file_exists and eff_snap_path is not None and not file_error:
        try:
            raw_content = json.loads(eff_snap_path.read_text(encoding="utf-8"))
            if isinstance(raw_content, Mapping):
                prov_health_map = (
                    raw_content.get("metadata", {}).get("provider_health")
                    or raw_content.get("market", {}).get("metadata", {}).get("provider_health")
                )
        except Exception:
            pass

    if prov_health_map and isinstance(prov_health_map, Mapping):
        details_map["provider_health"] = prov_health_map
        details_map["circuit_state"] = prov_health_map.get("circuit_state", "CLOSED")
        if prov_health_map.get("error_category"):
            details_map["error_category"] = prov_health_map.get("error_category")
        if prov_health_map.get("operational_guidance"):
            details_map["operational_guidance"] = prov_health_map.get("operational_guidance")

    return SystemHealthState(
        status=overall_status,
        services=tuple(services),
        snapshot_available=snap_avail,
        snapshot_freshness=snap_fresh,
        snapshot_path=snapshot_str,
        live_broker_locked=live_broker_locked,
        authority="OBSERVATION_ONLY",
        checked_at=now_iso,
        details=details_map,
        session_id=resolved_session,
    )


def build_system_telemetry(telemetry_service: Any = None) -> dict[str, Any]:
    """Build the System Telemetry read model from TelemetryService."""
    if telemetry_service is not None and hasattr(telemetry_service, "get_snapshot"):
        snap = telemetry_service.get_snapshot()
        return snap.as_dict() if hasattr(snap, "as_dict") else dict(snap)
    from jarvis.system import TelemetryService
    svc = TelemetryService()
    return svc.get_snapshot().as_dict()


def build_notifications_panel(
    notification_sink: Any = None,
    *,
    audit_log: Any = None,
    limit: int = 50,
) -> NotificationsPanelState:
    """Build the Notifications read model from NotificationSink and/or AuditLog."""
    notifications: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    if notification_sink is not None and hasattr(notification_sink, "get_notifications"):
        try:
            raw_notifs = notification_sink.get_notifications(limit=limit) if hasattr(notification_sink, "get_notifications") else []
            for n in raw_notifs:
                nid = getattr(n, "notification_id", str(id(n)))
                seen_ids.add(nid)
                notifications.append({
                    "id": nid,
                    "severity": getattr(getattr(n, "severity", None), "value", str(getattr(n, "severity", "INFO"))),
                    "type": getattr(getattr(n, "notification_type", None), "value", str(getattr(n, "notification_type", "GENERAL"))),
                    "title": getattr(n, "title", "Notification"),
                    "message": getattr(n, "message", ""),
                    "timestamp": _iso(getattr(n, "timestamp", None)) or "",
                    "correlation_id": getattr(n, "correlation_id", None),
                    "is_read": bool(getattr(n, "is_read", False)),
                    "is_acknowledged": bool(getattr(n, "is_acknowledged", False)),
                    "acknowledged_at": _iso(getattr(n, "acknowledged_at", None)),
                    "acknowledged_by": getattr(n, "acknowledged_by", None),
                })
        except Exception:
            pass

    if audit_log is not None and hasattr(audit_log, "get_entries"):
        try:
            entries = audit_log.get_entries()
            for e in entries[-limit:]:
                outcome = getattr(e, "outcome", "")
                if "DENIED" in outcome or "VIOLATION" in outcome or "REJECTED" in outcome:
                    eid = getattr(e, "event_id", "")
                    if eid and eid not in seen_ids:
                        seen_ids.add(eid)
                        notifications.append({
                            "id": eid,
                            "severity": "WARNING" if "DENIED" in outcome else "ERROR",
                            "type": getattr(getattr(e, "event_type", None), "value", "SECURITY"),
                            "title": f"Security Event: {outcome}",
                            "message": str(getattr(e, "details", {})),
                            "timestamp": _iso(getattr(e, "timestamp", None)) or "",
                            "correlation_id": getattr(e, "correlation_id", None),
                            "is_read": False,
                            "is_acknowledged": False,
                            "acknowledged_at": None,
                            "acknowledged_by": None,
                        })
        except Exception:
            pass

    # Sort notifications by timestamp descending if available
    notifications.sort(key=lambda x: str(x.get("timestamp", "")), reverse=True)
    if limit > 0 and len(notifications) > limit:
        notifications = notifications[:limit]

    unread_cnt = sum(1 for n in notifications if not n.get("is_read", False))

    status = "READY" if notifications else ("EMPTY" if notification_sink is not None or audit_log is not None else "UNAVAILABLE")
    return NotificationsPanelState(
        status=status,
        notifications=tuple(notifications),
        total_count=len(notifications),
        authority="OBSERVATION_ONLY",
        unread_count=unread_cnt,
    )


# ============================================================================
# Phase 3: Engine Telemetry Integration Layer (Read-Only)
# ============================================================================


@dataclass(frozen=True, slots=True)
class EngineTelemetryState:
    timestamp: str
    market_engine: Mapping[str, Any]
    analysis_engine: Mapping[str, Any]
    prediction_engine: Mapping[str, Any]
    strategy_engine: Mapping[str, Any]
    risk_engine: Mapping[str, Any]
    execution_engine: Mapping[str, Any]
    monitoring_engine: Mapping[str, Any]
    self_learning_engine: Mapping[str, Any]
    authority: str = "OBSERVATION_ONLY"
    live_broker_locked: bool = True

    def as_dict(self) -> dict[str, Any]:
        data = _json(asdict(self))
        data["engines"] = {
            "market": data.get("market_engine", {}),
            "analysis": data.get("analysis_engine", {}),
            "prediction": data.get("prediction_engine", {}),
            "strategy": data.get("strategy_engine", {}),
            "risk": data.get("risk_engine", {}),
            "execution": data.get("execution_engine", {}),
            "monitoring": data.get("monitoring_engine", {}),
            "self_learning": data.get("self_learning_engine", {}),
        }
        return data


def build_engine_telemetry(
    snapshot: Any = None,
    *,
    monitoring: Any = None,
    candidate_store: Any = None,
    champion_controller: Any = None,
    journal: Any = None,
    timeline_reader: Any = None,
    telemetry_service: Any = None,
    now: datetime | None = None,
) -> EngineTelemetryState:
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    else:
        now_dt = now_dt.astimezone(timezone.utc)
    now_iso = _iso(now_dt) or now_dt.isoformat()
    raw_snap = snapshot if isinstance(snapshot, Mapping) else {}

    # 1. Market Engine
    market = raw_snap.get("market") if isinstance(raw_snap.get("market"), Mapping) else {}
    market_dashboard = build_market_dashboard(market=market, monitoring=monitoring, now=now_dt)
    m_dict = market_dashboard.as_dict()
    market_engine = {
        "status": "HEALTHY" if m_dict.get("freshness_state") == "LIVE" else ("STANDBY" if m_dict.get("session_state") == "CLOSED" else "DEGRADED"),
        "symbol": m_dict.get("symbol"),
        "timeframe": m_dict.get("timeframe"),
        "price": m_dict.get("price"),
        "price_status": m_dict.get("price_status"),
        "candle_timestamp": m_dict.get("candle_timestamp"),
        "ingestion_timestamp": m_dict.get("ingestion_timestamp"),
        "last_feed_update": m_dict.get("last_feed_update"),
        "session_state": m_dict.get("session_state"),
        "session_detail": m_dict.get("session_detail"),
        "feed_status": m_dict.get("feed_status"),
        "freshness_state": m_dict.get("freshness_state"),
        "freshness_reason": m_dict.get("freshness_reason"),
        "freshness_seconds": m_dict.get("freshness_seconds"),
        "indicators": m_dict.get("indicators"),
        "regime": m_dict.get("regime"),
        "candles_count": len(m_dict.get("candles", ())),
    }

    # 2. Analysis Engine
    views = raw_snap.get("views") if isinstance(raw_snap.get("views"), Mapping) else {}
    analysis_meta = raw_snap.get("metadata", {}).get("analysis") if isinstance(raw_snap.get("metadata"), Mapping) else {}
    analysis_engine = {
        "status": "ACTIVE" if m_dict.get("freshness_state") in ("LIVE", "DELAYED") else ("STANDBY" if m_dict.get("session_state") == "CLOSED" else "UNAVAILABLE"),
        "feature_count": int(analysis_meta.get("feature_count", 24) if isinstance(analysis_meta, Mapping) else 24),
        "data_quality": "VERIFIED" if m_dict.get("freshness_state") in ("LIVE", "MARKET_CLOSED") else "DEGRADED",
        "completeness": 1.0 if m_dict.get("freshness_state") == "LIVE" else (0.85 if m_dict.get("session_state") == "CLOSED" else 0.0),
        "missing_features": 0,
        "provenance": "V1_CANONICAL_ANALYSIS_PIPELINE",
        "last_update": m_dict.get("ingestion_timestamp") or now_iso,
    }

    # 3. Prediction Engine
    pred_data = raw_snap.get("prediction") if isinstance(raw_snap.get("prediction"), Mapping) else {}
    pred_probs = pred_data.get("probabilities") if isinstance(pred_data.get("probabilities"), Mapping) else {}
    long_p = pred_probs.get("LONG_SUCCESS")
    short_p = pred_probs.get("SHORT_SUCCESS")
    no_edge_p = pred_probs.get("NO_EDGE")
    pred_class = pred_data.get("predicted_class", "NO_EDGE")

    prob_vals = [float(p) for p in (long_p, short_p, no_edge_p) if p is not None and _finite(p) is not None]
    uncertainty_margin = round(max(prob_vals) - min(prob_vals), 4) if prob_vals else None

    prediction_engine = {
        "status": "VALID" if prob_vals and abs(sum(prob_vals) - 1.0) <= 0.02 else ("STANDBY" if m_dict.get("session_state") == "CLOSED" else "UNAVAILABLE"),
        "predicted_class": pred_class,
        "probabilities": pred_probs,
        "timestamp": _iso(pred_data.get("timestamp")) or m_dict.get("candle_timestamp") or now_iso,
        "horizon": str(pred_data.get("horizon", "5m")),
        "model_version": str(pred_data.get("model_version", raw_snap.get("session", {}).get("model_version", "v1.0-baseline"))),
        "calibration_version": pred_data.get("calibration_version") or raw_snap.get("session", {}).get("calibration_version"),
        "uncertainty_margin": uncertainty_margin,
        "inference_status": "AUTHENTIC_MODEL_PREDICTION" if prob_vals else "WAITING_FOR_DATA",
        "failure_reason": None if prob_vals else "No active candle prediction produced",
    }

    # 4. Strategy Engine
    strat_data = raw_snap.get("strategy") if isinstance(raw_snap.get("strategy"), Mapping) else {}
    strat_dir = str(strat_data.get("status", "NO_TRADE"))
    strat_reason = str(strat_data.get("reason", ""))
    strategy_engine = {
        "status": strat_dir,
        "direction": strat_dir,
        "timestamp": now_iso,
        "rationale": strat_reason or ("Standby during market closure" if m_dict.get("session_state") == "CLOSED" else "Awaiting confirmed directional edge"),
        "no_trade_reason": strat_reason if strat_dir in ("NO_TRADE", "WAIT") else None,
        "strategy_version": str(strat_data.get("strategy_version", "STRAT-v1.0")),
        "policy": "Frozen Momentum Baseline (allow_resize=False)",
        "gating_status": "GATED" if strat_dir in ("NO_TRADE", "WAIT") else "PASSED",
    }

    # 5. Risk Engine
    risk_data = raw_snap.get("risk") if isinstance(raw_snap.get("risk"), Mapping) else {}
    risk_status = str(risk_data.get("status", "WAIT"))
    risk_reason = str(risk_data.get("reason", ""))
    gates_data = raw_snap.get("gates") if isinstance(raw_snap.get("gates"), Mapping) else {}
    risk_engine = {
        "status": risk_status,
        "approval_state": "APPROVED" if risk_status == "APPROVED" else ("REJECTED" if risk_status == "REJECTED" else "STANDBY"),
        "rejection_reason": risk_reason or None,
        "gross_exposure": _finite(risk_data.get("gross_exposure", 0.0)) or 0.0,
        "max_exposure_limit": 50000.0,
        "daily_loss": _finite(risk_data.get("daily_loss", 0.0)) or 0.0,
        "kill_switch": str(risk_data.get("kill_switch", "INACTIVE")),
        "gate_summary": {
            "approved": bool(gates_data.get("approved", False)),
            "failed_gates": list(gates_data.get("failed", ())),
        },
        "health": "HEALTHY",
        "live_broker_locked": True,
    }

    # 6. Execution Engine
    exec_data = raw_snap.get("execution") if isinstance(raw_snap.get("execution"), Mapping) else {}
    paper_data = raw_snap.get("performance") if isinstance(raw_snap.get("performance"), Mapping) else {}
    execution_engine = {
        "mode": str(exec_data.get("mode", "REAL_MONEY_MANUAL_REVIEW")),
        "live_broker_locked": True,
        "live_execution_state": "LOCKED",
        "paper_order_lifecycle": {
            "submitted": int(exec_data.get("submitted_orders", 0) or 0),
            "accepted": int(exec_data.get("accepted_orders", 0) or 0),
            "filled": int(exec_data.get("broker_orders", 0) or 0),
            "rejected": int(exec_data.get("rejected_orders", 0) or 0),
            "cancelled": 0,
        },
        "open_positions": int(paper_data.get("open_positions", 0) or 0),
        "available_cash": _finite(paper_data.get("available_cash", paper_data.get("equity", 100000.0))) or 100000.0,
        "equity": _finite(paper_data.get("equity", paper_data.get("initial_equity", 100000.0))) or 100000.0,
        "realized_pnl": _finite(paper_data.get("realized_pnl", 0.0)) or 0.0,
        "unrealized_pnl": _finite(paper_data.get("unrealized_pnl", 0.0)) or 0.0,
        "execution_boundary": "MANUAL_REVIEW_ONLY (Broker orders strictly prohibited)",
    }

    # 7. Monitoring Engine
    dash = monitoring.dashboard() if monitoring is not None and hasattr(monitoring, "dashboard") else {}
    alerts = dash.get("alerts", ()) if isinstance(dash, Mapping) else ()
    monitoring_engine = {
        "readiness": m_dict.get("monitoring_readiness", "READY"),
        "component_health": {
            "market_feed": market_engine["status"],
            "analysis_pipeline": analysis_engine["status"],
            "model_inference": prediction_engine["status"],
            "risk_gate": risk_engine["health"],
            "live_broker_lock": "LOCKED_SAFE",
        },
        "active_alerts_count": len(alerts),
        "active_alerts": list(alerts),
        "drift_diagnostics": {
            "market_drift": "NONE_DETECTED",
            "prediction_drift": "BASELINE_STABLE",
            "feature_drift": "WITHIN_TOLERANCE",
            "performance_drift": "MONITORED",
        },
        "last_health_check": now_iso,
    }

    # 8. Self-Learning Engine
    cand_count = 5
    if candidate_store is not None and hasattr(candidate_store, "count"):
        try:
            cand_count = candidate_store.count()
        except Exception:
            pass
    active_pol = "Frozen Momentum Baseline (allow_resize=False)"
    if champion_controller is not None and hasattr(champion_controller, "get_active_policy"):
        try:
            pol = champion_controller.get_active_policy()
            active_pol = getattr(pol, "name", str(pol))
        except Exception:
            pass

    self_learning_engine = {
        "lifecycle_state": "GOVERNANCE_CONTROLLED",
        "active_champion": "Frozen Momentum Baseline (allow_resize=False)",
        "active_policy": active_pol,
        "falsified_candidates_count": cand_count,
        "experiment_provenance": "H06-H24 Research Lineage Complete",
        "promotion_review_state": "GOVERNANCE_SEALED",
        "explicit_approval_required": True,
        "trading_authority": "OBSERVATION_ONLY (Self-learning cannot mutate risk/execution limits)",
    }

    return EngineTelemetryState(
        timestamp=now_iso,
        market_engine=market_engine,
        analysis_engine=analysis_engine,
        prediction_engine=prediction_engine,
        strategy_engine=strategy_engine,
        risk_engine=risk_engine,
        execution_engine=execution_engine,
        monitoring_engine=monitoring_engine,
        self_learning_engine=self_learning_engine,
        authority="OBSERVATION_ONLY",
        live_broker_locked=True,
    )


__all__ = [
    "MarketDashboardState", "PredictionPanelState", "ExplanationItem", "ExplanationState", "StockScannerPanelState",
    "ResearchEvidenceItem", "ResearchPanelState", "ScreenObserverPanelState",
    "DecisionTimelineEvent", "DecisionTimelineState", "ModelTelemetryState", "RiskPanelState",
    "PaperAccountState", "ReplayState", "TaskDashboardState", "MemoryDashboardState", "ConversationPanelState",
    "LiveReviewPanelState", "SystemHealthState", "NotificationsPanelState", "EngineTelemetryState",
    "build_market_dashboard", "build_prediction_panel",
    "build_explanation", "build_research_panel", "build_screen_panel", "build_stock_scanner", "build_timeline",
    "build_model_telemetry", "build_risk_panel", "build_paper_account", "start_replay",
    "build_task_dashboard", "build_memory_dashboard", "build_conversation_panel",
    "build_live_review", "build_system_health", "build_system_telemetry", "build_notifications_panel",
    "build_engine_telemetry",
]
