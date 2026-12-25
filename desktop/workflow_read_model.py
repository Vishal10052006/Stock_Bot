"""Read-only 3D Daily Workflow & Self-Learning Telemetry Read Model.

Composes live operational state across the four daily execution windows from
authoritative STOCK_BOT modules and runtime artifacts:
1. 09:00-09:15 IST: Data Collecting & Pre-Open Readiness
   (MaahiLifecycleOrchestrator PRE_OPEN, DailyObservationScheduler preflight,
    LiveResearchRuntime internet ingestion, snapshot publisher heartbeat)
2. 09:15-15:30 IST: Active Market Session
   (Market feed, 1m/5m candle aggregation, indicators & market structure,
    M3 news risk gate, ML prediction inference, NSE scanner & V1 setup synthesis,
    risk gate & broker lock, screen observer & outcome detection)
3. 15:30-16:30 IST: Post-Market Processing & Reconciliation
   (MaahiLifecycleOrchestrator MARKET_CLOSE, DailyObservationScheduler
    7-gate reconciliation & SessionEvidenceLedger sealing)
4. Self-Learning Phase (16:30-08:30 IST + continuous outcome/internet ingestion)
   (Outcome detection experiences, failure diagnosis, repeated mistake patterns,
    NightResearchEngine hypotheses, LiveResearchRuntime internet events)

Strictly observation-only: never mutates state or triggers live broker orders.
"""

from __future__ import annotations

from collections import Counter, deque
from datetime import datetime, time, timezone
import json
import os
from pathlib import Path
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from market.data.historical.nse_calendar import (
    NSE_2026_HOLIDAY_NAMES,
    NSETradingCalendar,
)
from monitoring.model_telemetry import build_model_telemetry
from monitoring.receipts import ReceiptReader, ReceiptStore
from monitoring.workflow_telemetry import (
    apply_receipt_to_node,
    build_backtest_monitor,
    build_instrumented_node,
)

IST = ZoneInfo("Asia/Kolkata")

DATA_COLLECTING_START = time(9, 0)
MARKET_OPEN_TIME = time(9, 15)
MARKET_CLOSE_TIME = time(15, 30)
POST_MARKET_END = time(16, 30)


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    """Safely read a JSON object from disk, returning None on missing/invalid files."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _read_jsonl_tail(path: Path, max_lines: int = 200) -> tuple[list[dict[str, Any]], int]:
    """Read up to the last `max_lines` valid JSON objects from a JSONL file and total line count."""
    if not path.is_file():
        return [], 0
    tail: deque[dict[str, Any]] = deque(maxlen=max_lines)
    total = 0
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                total += 1
                try:
                    parsed = json.loads(line)
                    if isinstance(parsed, dict):
                        tail.append(parsed)
                except Exception:
                    continue
    except Exception:
        return [], 0
    return list(tail), total


def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _age_seconds(dt: datetime | None, now_dt: datetime) -> float | None:
    if dt is None:
        return None
    try:
        return max(0.0, round((now_dt - dt).total_seconds(), 1))
    except Exception:
        return None


def _format_age(age_sec: float | None) -> str:
    if age_sec is None:
        return "—"
    if age_sec < 60:
        return f"{int(age_sec)}s ago"
    if age_sec < 3600:
        return f"{age_sec / 60:.1f}m ago"
    return f"{age_sec / 3600:.1f}h ago"


def _resolve_now_ist(now: datetime | None = None, sim_time: str | None = None) -> tuple[datetime, datetime, bool]:
    """Return `(phase_now_ist, age_ref_ist, is_simulated_time)`.

    When `sim_time` (`HH:MM`) is supplied in interactive preview mode (`now is None`),
    `phase_now_ist` shifts to the previewed time window while `age_ref_ist` keeps the
    real wall-clock IST timestamp so live collectors are never falsely marked stale.
    """
    real_base = now.astimezone(IST) if now is not None else datetime.now(IST)
    if sim_time:
        parts = sim_time.strip().split(":")
        if len(parts) >= 2:
            try:
                hour = max(0, min(23, int(parts[0])))
                minute = max(0, min(59, int(parts[1])))
                second = max(0, min(59, int(parts[2]))) if len(parts) >= 3 else 0
                return real_base.replace(hour=hour, minute=minute, second=second, microsecond=0), real_base, True
            except ValueError:
                pass
    return real_base, real_base, False


def _fast_lob_day_stats(lob_day_dir: Path, now_dt: datetime) -> tuple[int, int, float | None]:
    """Read Parquet footer row counts & latest mtime age for a LOB session dir (read-only)."""
    if not lob_day_dir.is_dir():
        return 0, 0, None
    try:
        import pyarrow.parquet as pq
    except Exception:
        return 0, 0, None

    total_rows = 0
    file_count = 0
    latest_mtime: float | None = None
    try:
        for p in sorted(lob_day_dir.glob("*.parquet")):
            file_count += 1
            try:
                st = p.stat()
                if latest_mtime is None or st.st_mtime > latest_mtime:
                    latest_mtime = st.st_mtime
                total_rows += int(pq.read_metadata(p).num_rows or 0)
            except Exception:
                continue
    except Exception:
        pass

    age_sec: float | None = None
    if latest_mtime is not None:
        latest_dt = datetime.fromtimestamp(latest_mtime, tz=timezone.utc)
        age_sec = _age_seconds(latest_dt, now_dt)
    return total_rows, file_count, age_sec


def _collect_data_collecting_node(
    *,
    rt_root: Path | None = None,
    now_ist: datetime,
    age_ref_ist: datetime | None = None,
    is_trading_day: bool,
    in_window: bool,
    past_window: bool,
    obs_status: dict[str, Any] | None,
    obs_telemetry: dict[str, Any] | None,
    scheduler_state: dict[str, Any] | None,
    lifecycle_state: dict[str, Any] | None,
    today_jobs: dict[str, dict[str, Any]],
    checkpoints: dict[str, Any] | None,
    snapshot: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build Node 1 (09:00-09:15 IST Data Collecting) with clear Working/Not Working status."""
    ref_now = age_ref_ist or now_ist
    today_str = now_ist.date().isoformat()
    session_id = f"SESSION-{now_ist.strftime('%Y%m%d')}-STAGE-B"

    # 1. Research / Internet Feed Collection Health
    cp_map = checkpoints or {}
    total_sources = len(cp_map)
    healthy_sources = 0
    total_docs_ingested = 0
    latest_research_dt: datetime | None = None
    failing_sources: list[str] = []

    for src_id, info in cp_map.items():
        if not isinstance(info, Mapping):
            continue
        failures = int(info.get("consecutive_failures", 0) or 0)
        total_docs_ingested += int(info.get("total_documents_ingested", 0) or 0)
        if failures == 0:
            healthy_sources += 1
        else:
            failing_sources.append(str(src_id))
        att_dt = _parse_iso(info.get("last_attempt_at") or info.get("updated_at"))
        if att_dt and (latest_research_dt is None or att_dt > latest_research_dt):
            latest_research_dt = att_dt

    research_age_sec = _age_seconds(latest_research_dt, ref_now)
    research_working = total_sources > 0 and healthy_sources > 0 and (
        research_age_sec is None or research_age_sec <= 900.0
    )

    # 2. Daily Observation Scheduler Daemon Health
    # During ACTIVE_OBSERVATION (09:15-15:30), daily_scheduler updates daily_observation_telemetry.json
    # rather than rewriting daily_observation_status.json, so check the freshest heartbeat across both.
    telem_pid = (obs_telemetry or {}).get("pid")
    telem_lifecycle = (obs_telemetry or {}).get("lifecycle_state", "UNKNOWN")
    sched_active = bool(obs_status and obs_status.get("status") == "ACTIVE" and obs_status.get("is_locked")) or (
        telem_lifecycle == "ACTIVE_OBSERVATION" and telem_pid is not None
    )
    hb_candidates = [
        _parse_iso((obs_status or {}).get("last_heartbeat")),
        _parse_iso((obs_telemetry or {}).get("last_transport_heartbeat")),
        _parse_iso((obs_telemetry or {}).get("last_tick_timestamp")),
        _parse_iso((obs_telemetry or {}).get("updated_at")),
    ]
    valid_hbs = [dt for dt in hb_candidates if dt is not None]
    sched_hb_dt = max(valid_hbs) if valid_hbs else None
    sched_hb_age = _age_seconds(sched_hb_dt, ref_now)
    sched_fresh = sched_active and (sched_hb_age is None or sched_hb_age <= 120.0)

    # 3. Snapshot Publisher Heartbeat & Live LOB Writer Stats
    pub = (snapshot or {}).get("publisher") or {}
    pub_dt = _parse_iso(pub.get("heartbeat") or pub.get("published_at") or (snapshot or {}).get("timestamp"))
    pub_age = _age_seconds(pub_dt, ref_now)
    pub_working = bool(pub) and (pub_age is None or pub_age <= 180.0)
    lob_dir_today = (rt_root.parent if rt_root is not None else Path(".")) / "data" / "lob_logs" / today_str
    disk_lob_rows, disk_lob_files, disk_lob_age_sec = _fast_lob_day_stats(lob_dir_today, ref_now)

    # 4. Pre-Open & Preflight Checks
    pre_open_job = today_jobs.get("PRE_OPEN")
    pre_open_outcome = (pre_open_job or {}).get("outcome")
    today_sched_rec = ((scheduler_state or {}).get("sessions") or {}).get(session_id) or {}
    preflight_passed = today_sched_rec.get("preflight_passed")
    preflight_blockers = list(today_sched_rec.get("preflight_blockers") or [])
    telem_conn = (obs_telemetry or {}).get("connection_state", "UNKNOWN")
    telem_tick = int((obs_telemetry or {}).get("tick_count", 0) or 0)
    telem_lob_tick = int((obs_telemetry or {}).get("lob_tick_count", 0) or 0)
    pub_tick = int(pub.get("lob_row_count") or pub.get("tick_count") or 0)
    tick_count = max(telem_tick, telem_lob_tick, pub_tick, disk_lob_rows)
    feed_streaming = (telem_conn == "CONNECTED") and (
        sched_fresh or (disk_lob_age_sec is not None and disk_lob_age_sec <= 180.0)
    )
    warmup_working = pub_working or feed_streaming

    # Clear "Data Collecting Working vs Not Working" verdict
    active_collectors = sum([1 if research_working else 0, 1 if sched_fresh else 0, 1 if warmup_working else 0])
    if active_collectors >= 2 or (in_window and active_collectors >= 1):
        collecting_working = True
        collecting_verdict = "WORKING"
        badge_tone = "green"
    elif active_collectors == 1:
        collecting_working = True
        collecting_verdict = "PARTIAL"
        badge_tone = "amber"
    else:
        collecting_working = False
        collecting_verdict = "NOT WORKING"
        badge_tone = "red"

    if in_window:
        phase_state = "ACTIVE"
        window_status_text = "ACTIVE WINDOW (09:00–09:15 IST)"
    elif pre_open_outcome == "SUCCESS" or (past_window and active_collectors >= 1):
        phase_state = "COMPLETED" if past_window else "ACTIVE"
        window_status_text = "PRE-OPEN VERIFIED • STREAMING" if collecting_working else "PRE-OPEN COMPLETE • IDLE"
    elif not is_trading_day:
        phase_state = "STANDBY"
        window_status_text = "NON-TRADING DAY • INTERNET COLLECTING ONLY" if research_working else "NON-TRADING DAY • STANDBY"
    else:
        phase_state = "WAITING"
        window_status_text = "SCHEDULED 09:00 IST"

    token_configured = bool(os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()) or telem_conn == "CONNECTED"
    cred_label = "OK (Env)" if os.getenv("UPSTOX_ACCESS_TOKEN", "").strip() else ("OK (Feed Connected)" if telem_conn == "CONNECTED" else "MISSING")
    broker_locked = os.getenv("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() != "true"

    subparts = [
        {
            "id": "pre_open_orchestrator",
            "name": "PRE_OPEN Orchestrator & Safety Checks",
            "module": "maahi/lifecycle.py::_run_pre_open",
            "status": "WORKING" if pre_open_outcome == "SUCCESS" else ("BLOCKED" if pre_open_outcome == "FAILED" else ("ACTIVE" if in_window else "STANDBY")),
            "metric": pre_open_outcome or ("IN_PROGRESS" if in_window else "SCHEDULED"),
            "detail": f"Credentials: {cred_label} · Clock: Asia/Kolkata · Broker Lock: {'ENFORCED' if broker_locked else 'VIOLATION'}",
        },
        {
            "id": "observation_preflight",
            "name": "8-Point Observation Preflight & Lock",
            "module": "trading/observation/daily_scheduler.py::run_preflight",
            "status": "WORKING" if sched_fresh and preflight_passed is not False else ("BLOCKED" if preflight_passed is False else ("ACTIVE" if sched_fresh else "OFFLINE")),
            "metric": f"PID {(obs_telemetry or {}).get('pid') or (obs_status or {}).get('pid', '—')} · {_format_age(sched_hb_age)}",
            "detail": preflight_blockers[0] if preflight_blockers else f"Daemon locked={bool((obs_status or {}).get('is_locked'))} · State={telem_lifecycle}",
        },
        {
            "id": "internet_news_collector",
            "name": "Internet News & Announcements Collector",
            "module": "research/live/runtime.py::LiveResearchCache",
            "status": "WORKING" if research_working else "NOT_WORKING",
            "metric": f"{healthy_sources}/{total_sources} feeds · {total_docs_ingested:,} docs",
            "detail": f"Last poll {_format_age(research_age_sec)} · Failing: {', '.join(failing_sources) if failing_sources else 'None'}",
        },
        {
            "id": "market_feed_warmup",
            "name": "Upstox V3 Feed & Snapshot Publisher",
            "module": "scripts/publish_live_review_snapshot.py",
            "status": "WORKING" if warmup_working else "NOT_WORKING",
            "metric": f"Conn: {telem_conn} · {tick_count:,} ticks",
            "detail": (
                f"Publisher heartbeat {_format_age(pub_age)} · LOB {disk_lob_files} files ({disk_lob_rows:,} rows)"
                if disk_lob_rows > 0
                else f"Publisher heartbeat {_format_age(pub_age)} · PID {pub.get('pid', '—')}"
            ),
        },
    ]

    return {
        "id": "data_collecting",
        "order": 1,
        "title": "Data Collecting & Pre-Open",
        "window": "09:00 AM – 09:15 AM IST",
        "phase_state": phase_state,
        "is_active": in_window or (collecting_working and not past_window),
        "is_working": collecting_working,
        "collecting_sign": collecting_verdict,
        "badge_tone": badge_tone,
        "status_text": window_status_text,
        "summary": (
            f"Data Collecting is {collecting_verdict}: {healthy_sources}/{total_sources} internet feeds active "
            f"({total_docs_ingested:,} docs), scheduler {'locked' if sched_fresh else 'standby'}, "
            f"publisher {_format_age(pub_age)}."
        ),
        "indicators": {
            "internet_feeds": f"{healthy_sources}/{total_sources}",
            "total_docs_ingested": total_docs_ingested,
            "scheduler_locked": sched_fresh,
            "scheduler_pid": (obs_status or {}).get("pid"),
            "publisher_alive": pub_working,
            "publisher_age": _format_age(pub_age),
            "preflight_passed": preflight_passed,
            "tick_count": tick_count,
            "session_date": today_str,
        },
        "subparts": subparts,
    }


def _collect_active_market_node(
    *,
    rt_root: Path | None = None,
    age_ref_ist: datetime | None = None,
    now_ist: datetime,
    is_trading_day: bool,
    in_window: bool,
    past_window: bool,
    obs_telemetry: dict[str, Any] | None,
    today_jobs: dict[str, dict[str, Any]],
    snapshot: dict[str, Any] | None,
    outcome_events: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build Node 2 (09:15-15:30 IST Active Market Session) with codebase subparts & sub-tasks."""
    subs = ((snapshot or {}).get("maahi") or {}).get("subsystems") or {}
    views = (snapshot or {}).get("views") or {}
    scanner = views.get("scanner") or {}
    scanner_summary = scanner.get("summary") or {}
    scanner_rows = scanner.get("rows") or []
    final_setup = (snapshot or {}).get("final_trade_setup") or views.get("final_trade_setup") or {}
    risk = (snapshot or {}).get("risk") or views.get("risk") or {}
    pred = (snapshot or {}).get("prediction") or {}
    market = (snapshot or {}).get("market") or {}
    active_job = today_jobs.get("ACTIVE_MARKET")

    feed_sub = subs.get("live_market_feed") or {}
    scan_sub = subs.get("universe_scanner") or {}
    candle_sub = subs.get("candle_aggregator") or {}
    screen_sub = subs.get("screen_intelligence") or {}
    news_sub = subs.get("news_monitoring") or {}
    news_diag = (news_sub.get("diagnostics") or {}) if isinstance(news_sub, Mapping) else {}
    news_ov = (news_sub.get("overview") or {}) if isinstance(news_sub, Mapping) else {}

    pub = (snapshot or {}).get("publisher") or {}
    lob_dir_today = (rt_root.parent if rt_root is not None else Path(".")) / "data" / "lob_logs" / now_ist.date().isoformat()
    disk_lob_rows, _, _ = _fast_lob_day_stats(lob_dir_today, age_ref_ist or now_ist)
    tick_count = max(
        int((obs_telemetry or {}).get("tick_count", 0) or 0),
        int((obs_telemetry or {}).get("lob_tick_count", 0) or 0),
        int(pub.get("lob_row_count") or pub.get("tick_count") or 0),
        disk_lob_rows,
    )
    recv_bars = int((obs_telemetry or {}).get("received_bars", 0) or 0)
    exp_bars = int((obs_telemetry or {}).get("expected_bars", 375) or 375)

    today_str = now_ist.date().isoformat()
    today_outcome_events = [
        ev for ev in outcome_events
        if str(ev.get("exchange_timestamp") or ev.get("received_timestamp") or "").startswith(today_str)
    ]

    # Map subparts directly from AutomationOrchestrator.ORDER + publish_live_review_snapshot.py + daily_scheduler.py
    def _norm_status(raw: str | None, fallback: str = "STANDBY") -> str:
        val = str(raw or fallback).upper()
        if val in ("HEALTHY", "ACTIVE", "RUNNING", "LIVE", "FRESH", "READY", "APPROVED", "CLEAR", "MATCH"):
            return "WORKING"
        if val in ("MARKET_CLOSED", "STANDBY", "WAIT", "WAITING", "PAUSED"):
            return "STANDBY"
        if val in ("BLOCKED", "FAILED", "ERROR", "OPEN", "VIOLATION"):
            return "BLOCKED"
        if val == "PERMISSION_DENIED":
            return "PERMISSION_DENIED"
        if val == "LOCKED":
            return "LOCKED"
        return val

    top_sym = market.get("symbol") or final_setup.get("symbol") or "—"
    top_ltp = market.get("price")
    top_ltp_str = f"₹{float(top_ltp):.2f}" if isinstance(top_ltp, (int, float)) else "—"
    probs = pred.get("probabilities") or {}
    pred_cls = pred.get("predicted_class") or "NO_EDGE"
    approved_cnt = int(scanner_summary.get("valid_opportunities", 0) or 0)
    total_scanned = int(scanner_summary.get("total_scanned", len(scanner_rows)) or 0)
    news_gate = str(news_ov.get("overall_health") or "HEALTHY").upper()

    subparts = [
        {
            "id": "stage_data_ingest",
            "order": 1,
            "name": "Stage 1 · Live Market Vision & Tick Ingest",
            "module": "trading/observation/authoritative_pipeline.py",
            "status": _norm_status(feed_sub.get("status"), "STANDBY" if not in_window else "WORKING"),
            "metric": f"{tick_count:,} ticks · {feed_sub.get('latency_ms', '—')}ms",
            "detail": f"Upstox V3 WebSocket & quote feed · Last update: {feed_sub.get('last_successful_update', '—')}",
        },
        {
            "id": "stage_candles",
            "order": 2,
            "name": "Stage 2 · 1m/5m Candle Aggregator & Integrity",
            "module": "market/candles/multi_timeframe.py",
            "status": _norm_status(candle_sub.get("status"), "STANDBY"),
            "metric": (
                f"{recv_bars}/{exp_bars} bars · TF {candle_sub.get('timeframe', '5m')}"
                if recv_bars > 0 or not in_window
                else f"0/{exp_bars} bars (Warming 5m · {tick_count:,} ticks)"
            ),
            "detail": candle_sub.get("last_failure_reason") or f"Last valid candle: {candle_sub.get('last_valid_candle', '—')}",
        },
        {
            "id": "stage_analysis",
            "order": 3,
            "name": "Stage 3 · Technical Indicators & Market Structure",
            "module": "market/indicators/engine.py & trading/market_structure/",
            "status": "WORKING" if total_scanned > 0 else "STANDBY",
            "metric": f"{top_sym} @ {top_ltp_str}",
            "detail": "EMA(9/20/50), VWAP, RSI(14), ATR(14), MACD, Bollinger, RVOL, S/R obstacle clearance",
        },
        {
            "id": "stage_news_gate",
            "order": 4,
            "name": "Stage 4 · M3 News Risk & Event Gate",
            "module": "trading/risk/news_risk_gate.py",
            "status": _norm_status(news_gate, "WORKING"),
            "metric": f"Gate: {news_diag.get('overall_status', news_gate)}",
            "detail": "Causal point-in-time corporate announcements, earnings & commodity shock screening",
        },
        {
            "id": "stage_prediction",
            "order": 5,
            "name": "Stage 5 · ML Prediction & Calibration",
            "module": "ml/prediction/inference.py",
            "status": "WORKING" if probs else "STANDBY",
            "metric": f"{pred_cls} · {pred.get('model_version', 'phase9-logistic-v1')}",
            "detail": (
                f"L={round(float(probs.get('LONG_SUCCESS', 0))*100)}% · "
                f"S={round(float(probs.get('SHORT_SUCCESS', 0))*100)}% · "
                f"NE={round(float(probs.get('NO_EDGE', 0))*100)}% ({pred.get('calibration_version', 'isotonic-v1')})"
            ),
        },
        {
            "id": "stage_scanner_strategy",
            "order": 6,
            "name": "Stage 6 · NSE Universe Scanner & Setup Synthesis",
            "module": "scripts/publish_live_review_snapshot.py & v1_signal/",
            "status": _norm_status(scan_sub.get("status"), "WORKING" if total_scanned > 0 else "STANDBY"),
            "metric": f"{total_scanned} symbols · {approved_cnt} valid setups",
            "detail": f"Top candidate: {final_setup.get('symbol', '—')} ({final_setup.get('status', 'WAIT')}) · Entry/SL/Target + Prospective Journal",
        },
        {
            "id": "stage_risk_safety",
            "order": 7,
            "name": "Stage 7 · Risk Gate & Broker Safety Lock",
            "module": "trading/risk/engine.py & maahi/hardening.py",
            "status": "LOCKED" if risk.get("kill_switch") in ("INACTIVE", None) else "BLOCKED",
            "metric": f"Risk: {risk.get('status', 'WAIT')} · Orders: 0 (LOCKED)",
            "detail": f"Max 0.5% risk/trade · >=1.5R · KillSwitch={risk.get('kill_switch', 'INACTIVE')} · STOCK_BOT_LIVE_BROKER_ENABLED=false",
        },
        {
            "id": "stage_screen_outcome",
            "order": 8,
            "name": "Stage 8 · Screen Observer (OCR) & Outcome Engine",
            "module": "screen_observer/service.py & trading/outcome/engine.py",
            "status": _norm_status(screen_sub.get("status"), "STANDBY"),
            "metric": f"Outcomes today: {len(today_outcome_events)} · OCR: {screen_sub.get('status', 'STANDBY')}",
            "detail": "TradingView/Upstox chart reconciliation + automated TARGET_1/2/3 & SL_BREACHED detection",
        },
    ]

    if in_window:
        phase_state = "ACTIVE"
        is_working = True
        badge_tone = "green"
        status_text = "ACTIVE MARKET SESSION (09:15–15:30 IST)"
    elif past_window and is_trading_day:
        phase_state = "COMPLETED"
        is_working = False
        badge_tone = "teal"
        status_text = f"SESSION CLOSED AT 15:30 IST • {(active_job or {}).get('outcome', 'FINALIZED')}"
    elif not is_trading_day:
        phase_state = "STANDBY"
        is_working = False
        badge_tone = "muted"
        status_text = "MARKET CLOSED (WEEKEND / HOLIDAY)"
    else:
        phase_state = "WAITING"
        is_working = False
        badge_tone = "amber"
        status_text = "AWAITING 09:15 IST MARKET OPEN"

    return {
        "id": "active_market",
        "order": 2,
        "title": "Active Market Session",
        "window": "09:15 AM – 15:30 PM IST",
        "phase_state": phase_state,
        "is_active": in_window,
        "is_working": is_working,
        "badge_tone": badge_tone,
        "status_text": status_text,
        "summary": (
            f"8-stage causal pipeline across {total_scanned or 6} NSE instruments "
            f"({approved_cnt} confirmed setups, {len(today_outcome_events)} outcome events today). "
            f"Live broker strictly locked."
        ),
        "indicators": {
            "symbols_scanned": total_scanned,
            "valid_setups": approved_cnt,
            "top_symbol": top_sym,
            "top_price": top_ltp,
            "predicted_class": pred_cls,
            "risk_status": risk.get("status", "WAIT"),
            "outcome_events_today": len(today_outcome_events),
            "broker_orders": 0,
        },
        "subparts": subparts,
    }


def _collect_post_market_node(
    *,
    now_ist: datetime,
    is_trading_day: bool,
    in_window: bool,
    past_window: bool,
    scheduler_state: dict[str, Any] | None,
    today_jobs: dict[str, dict[str, Any]],
    ledger_tail: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build Node 3 (15:30-16:30 IST Post-Market Processing) showing wrapping up vs idle."""
    today_str = now_ist.date().isoformat()
    session_id = f"SESSION-{now_ist.strftime('%Y%m%d')}-STAGE-B"
    today_sched = ((scheduler_state or {}).get("sessions") or {}).get(session_id) or {}
    market_close_job = today_jobs.get("MARKET_CLOSE")
    latest_ledger = next((s for s in reversed(ledger_tail) if s.get("session_date") == today_str), None)

    sched_lifecycle = str(today_sched.get("lifecycle_state") or "")
    is_reconciling = sched_lifecycle == "POST_MARKET_RECONCILIATION" or (
        market_close_job and market_close_job.get("outcome") == "RUNNING"
    )
    is_done_today = bool(
        (market_close_job and market_close_job.get("outcome") == "SUCCESS")
        or sched_lifecycle in ("COMPLETED", "VALID", "INCOMPLETE")
        or latest_ledger is not None
    )

    if is_reconciling or (in_window and not is_done_today):
        phase_state = "WRAPPING_UP"
        is_working = True
        badge_tone = "green"
        activity_label = "WRAPPING UP (ACTIVE)"
        status_text = "ACTIVELY WRAPPING UP & RECONCILING (15:30–16:30 IST)"
    elif in_window and is_done_today:
        phase_state = "WRAPPING_UP"
        is_working = True
        badge_tone = "green"
        activity_label = "WRAPPED UP • VERIFIED"
        status_text = "POST-MARKET RECONCILIATION COMPLETE (IN 15:30–16:30 WINDOW)"
    elif past_window and is_done_today:
        phase_state = "COMPLETED"
        is_working = False
        badge_tone = "teal"
        activity_label = "IDLE • COMPLETED TODAY"
        status_text = f"IDLE • SESSION SEALED ({today_sched.get('qualification_status') or 'COMPLETED'})"
    elif not is_trading_day:
        phase_state = "IDLE"
        is_working = False
        badge_tone = "muted"
        activity_label = "IDLE (NON-TRADING DAY)"
        status_text = "IDLE • NO MARKET SESSION TODAY"
    else:
        phase_state = "IDLE"
        is_working = False
        badge_tone = "muted"
        activity_label = "IDLE (AWAITING 15:30 IST)"
        status_text = "IDLE • TRIGGERS AT 15:30 IST MARKET CLOSE"

    recv_bars = today_sched.get("received_bars")
    exp_bars = today_sched.get("expected_bars")
    bars_str = f"{recv_bars}/{exp_bars} bars" if recv_bars is not None and exp_bars is not None else "Pending"

    subparts = [
        {
            "id": "finalize_active_workers",
            "name": "Finalize Active Session & Stop Live Workers",
            "module": "maahi/lifecycle.py::_run_market_close",
            "status": "WORKING" if is_reconciling else ("COMPLETED" if market_close_job else "IDLE"),
            "metric": (market_close_job or {}).get("outcome") or ("IN_WINDOW" if in_window else "IDLE"),
            "detail": "Prevents stale closed-market candles from being treated as live ticks",
        },
        {
            "id": "seven_gate_reconcile",
            "name": "Seven-Gate Post-Market Reconciliation",
            "module": "trading/observation/daily_scheduler.py::reconcile_and_seal_session",
            "status": "WORKING" if is_reconciling else ("COMPLETED" if is_done_today else "IDLE"),
            "metric": bars_str,
            "detail": today_sched.get("qualification_reason") or "Feed continuity >=95%, completeness, monotonicity, parity, geometry, broker lock, idempotency",
        },
        {
            "id": "ledger_seal",
            "name": "SessionEvidenceLedger & SHA-256 Sealing",
            "module": "trading/observation/session_ledger.py",
            "status": "COMPLETED" if (latest_ledger or is_done_today) else "IDLE",
            "metric": sched_lifecycle or ("SEALED" if latest_ledger else "AWAITING_15:30"),
            "detail": "Appends immutable session evidence record & SHA-256 hashes of ticks/candles/parity",
        },
        {
            "id": "journal_outcome_sync",
            "name": "Manual Review & Paper Outcome Reconciliation",
            "module": "journal/manual_review.py & trading/paper/review_bridge.py",
            "status": "COMPLETED" if is_done_today else ("WORKING" if in_window else "IDLE"),
            "metric": "OBSERVATION_ONLY",
            "detail": "Reconciles manual review journal entries & simulated paper outcomes for self-learning",
        },
    ]

    return {
        "id": "post_market",
        "order": 3,
        "title": "Post-Market Processing",
        "window": "15:30 PM – 16:30 PM IST",
        "phase_state": phase_state,
        "is_active": in_window or is_reconciling,
        "is_working": is_working,
        "activity_label": activity_label,
        "badge_tone": badge_tone,
        "status_text": status_text,
        "summary": (
            f"System is {activity_label}. "
            + (today_sched.get("qualification_reason") or "Seven-gate reconciliation & evidence ledger sealing run at 15:30 IST.")
        ),
        "indicators": {
            "activity_label": activity_label,
            "lifecycle_state": sched_lifecycle or "IDLE",
            "qualification_status": today_sched.get("qualification_status"),
            "bars_reconciled": bars_str,
            "market_close_outcome": (market_close_job or {}).get("outcome"),
        },
        "subparts": subparts,
    }


def _collect_self_learning_node(
    *,
    now_ist: datetime,
    in_window: bool,
    lifecycle_state: dict[str, Any] | None,
    today_jobs: dict[str, dict[str, Any]],
    all_jobs_tail: list[dict[str, Any]],
    experiences_tail: list[dict[str, Any]],
    experiences_total: int,
    research_events_tail: list[dict[str, Any]],
    research_events_total: int,
    checkpoints: dict[str, Any] | None,
    hypotheses_tail: list[dict[str, Any]],
    candidates_tail: list[dict[str, Any]],
    error_patterns: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build Node 4 (Self-Learning Phase) showing what the system learns from trade setups & internet."""
    today_str = now_ist.date().isoformat()
    night_job = today_jobs.get("NIGHT_RESEARCH")
    if night_job is None:
        night_jobs = [j for j in all_jobs_tail if j.get("stage") == "NIGHT_RESEARCH"]
        night_job = night_jobs[-1] if night_jobs else None

    # --- A. Learning from Daily Trade Setups ---
    eligible_count = 0
    outcome_counts: Counter[str] = Counter()
    failure_counts: Counter[str] = Counter()
    component_counts: Counter[str] = Counter()
    recent_trade_lessons: list[dict[str, Any]] = []

    for exp in experiences_tail:
        if exp.get("learning_eligibility") == "ELIGIBLE":
            eligible_count += 1
        outcome_counts[str(exp.get("outcome") or "UNKNOWN")] += 1
        for cat in exp.get("failure_categories") or []:
            if cat != "NORMAL_ADVERSE_OUTCOME":
                failure_counts[str(cat)] += 1
        comp = str(exp.get("responsible_component") or "")
        if comp and comp != "EXTERNAL_OR_NORMAL_VARIANCE":
            component_counts[comp] += 1

    for exp in reversed(experiences_tail[-12:]):
        err = exp.get("original_prediction_error") or {}
        act = exp.get("actual_market_movement") or {}
        lesson_text = err.get("what_went_wrong") or (
            f"{exp.get('outcome')} at ₹{act.get('observed_price', '—')} "
            f"(entry ₹{act.get('entry_reference', '—')})"
        )
        recent_trade_lessons.append({
            "symbol": exp.get("symbol"),
            "outcome": exp.get("outcome"),
            "regime": exp.get("market_regime"),
            "eligibility": exp.get("learning_eligibility"),
            "responsible_component": exp.get("responsible_component"),
            "failure_categories": [c for c in (exp.get("failure_categories") or []) if c != "NORMAL_ADVERSE_OUTCOME"],
            "lesson": lesson_text,
            "timestamp": exp.get("timestamp"),
        })

    # Latest Night Research hypotheses & candidate artifacts
    hyp_list: list[dict[str, Any]] = []
    cand_by_ver = {c.get("candidate_version"): c for c in candidates_tail if c.get("candidate_version")}
    for h in hypotheses_tail[-5:]:
        cand = cand_by_ver.get(h.get("candidate_version")) or {}
        hyp_list.append({
            "hypothesis_id": h.get("hypothesis_id"),
            "question": h.get("research_question"),
            "challenger": h.get("candidate_version"),
            "baseline": h.get("baseline_version"),
            "status": h.get("status"),
            "design": h.get("test_design"),
            "metrics": cand.get("metrics") or {},
            "reasons": h.get("decision_reasons") or [],
        })

    # --- B. Learning from Internet Data ---
    cp_map = checkpoints or {}
    total_docs_ingested = sum(int(v.get("total_documents_ingested", 0) or 0) for v in cp_map.values() if isinstance(v, Mapping))
    sources_summary = sorted(
        [
            {
                "source_id": str(src_id),
                "docs_ingested": int(info.get("total_documents_ingested", 0) or 0),
                "failures": int(info.get("consecutive_failures", 0) or 0),
                "last_attempt_at": info.get("last_attempt_at"),
            }
            for src_id, info in cp_map.items()
            if isinstance(info, Mapping)
        ],
        key=lambda x: x["docs_ingested"],
        reverse=True,
    )
    internet_categories: Counter[str] = Counter()
    internet_sentiments: Counter[str] = Counter()
    internet_symbols: Counter[str] = Counter()
    recent_internet_insights: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for ev in reversed(research_events_tail):
        attrs = ev.get("attributes") or {}
        cat = str(attrs.get("category") or ev.get("event_type") or "OTHER")
        sent = str(attrs.get("sentiment_label") or "NEUTRAL")
        internet_categories[cat] += 1
        internet_sentiments[sent] += 1
        sym = ev.get("symbol") or "MACRO"
        internet_symbols[str(sym)] += 1

        title = str(attrs.get("title") or ev.get("evidence") or "").strip()
        if title and title.lower() not in seen_titles and len(recent_internet_insights) < 8:
            seen_titles.add(title.lower())
            recent_internet_insights.append({
                "symbol": sym,
                "title": title,
                "source": attrs.get("source_id") or "internet-feed",
                "category": cat,
                "sentiment": sent,
                "importance": ev.get("importance"),
                "quantities": attrs.get("quantities") or [],
                "timestamp": ev.get("available_at") or ev.get("event_time"),
            })

    current_stage = (lifecycle_state or {}).get("stage")
    is_active_learning = in_window or current_stage == "NIGHT_RESEARCH" or bool(
        night_job and str(night_job.get("session_date")) == today_str
    )

    if in_window or current_stage == "NIGHT_RESEARCH":
        phase_state = "ACTIVE"
        is_working = True
        badge_tone = "green"
        status_text = "SELF-LEARNING ACTIVE (NIGHT RESEARCH & EXPERIENCE MEMORY)"
    else:
        phase_state = "CONTINUOUS"
        is_working = bool(experiences_total or research_events_total)
        badge_tone = "green" if is_working else "amber"
        status_text = "CONTINUOUS PASSIVE INGEST • NIGHT RESEARCH AT 16:30 IST"

    subparts = [
        {
            "id": "trade_setup_experiences",
            "name": "Daily Trade Setup Outcome & Failure Diagnosis",
            "module": "trade_intelligence/experience_memory.py & failure_diagnosis.py",
            "status": "WORKING" if experiences_total > 0 else "STANDBY",
            "metric": f"{experiences_total} experiences · {eligible_count} eligible defects",
            "detail": (
                f"Top failures: {', '.join(f'{k} ({v})' for k, v in failure_counts.most_common(3)) or 'None recorded'}"
            ),
        },
        {
            "id": "repeated_mistake_detector",
            "name": "Repeated Mistake Pattern Detector & SL-26 Bridge",
            "module": "trade_intelligence/pattern_detection.py & learning_bridge.py",
            "status": "WORKING" if error_patterns or experiences_total > 0 else "STANDBY",
            "metric": f"{len(error_patterns)} error patterns · Champion locked",
            "detail": "Clusters failures by regime & correlated sector groups; proposes controlled challenger experiments",
        },
        {
            "id": "night_research_engine",
            "name": "Night Research Hypothesis & Walk-Forward Runner",
            "module": "maahi/night_research.py & maahi/lifecycle.py::_run_night_research",
            "status": "WORKING" if night_job and night_job.get("outcome") == "SUCCESS" else ("ACTIVE" if in_window else "STANDBY"),
            "metric": f"{len(hyp_list)} hypotheses · Last: {(night_job or {}).get('outcome', 'PENDING')}",
            "detail": f"Run {(night_job or {}).get('run_id', '—')} on verified dataset; promotion requires human approval",
        },
        {
            "id": "internet_knowledge_ingest",
            "name": "Internet Financial News & Macro Event Extraction",
            "module": "research/events/extractor.py & research/live/runtime.py",
            "status": "WORKING" if research_events_total > 0 else "STANDBY",
            "metric": f"{total_docs_ingested:,} docs · {research_events_total:,} extracted events",
            "detail": f"Sources: {len(cp_map)} RSS/Exchange/RBI/SEBI feeds · Top symbols: {', '.join(k for k, _ in internet_symbols.most_common(4)) or '—'}",
        },
    ]

    return {
        "id": "self_learning",
        "order": 4,
        "title": "Self-Learning Phase",
        "window": "16:30 PM – 08:30 AM IST (Continuous)",
        "phase_state": phase_state,
        "is_active": is_active_learning,
        "is_working": is_working,
        "badge_tone": badge_tone,
        "status_text": status_text,
        "summary": (
            f"Learning from {experiences_total} trade setup experiences ({eligible_count} failure diagnoses) "
            f"and {total_docs_ingested:,} internet documents ({research_events_total:,} structured events)."
        ),
        "learning_from_trade_setups": {
            "total_experiences": experiences_total,
            "eligible_defect_experiences": eligible_count,
            "outcome_breakdown": dict(outcome_counts),
            "top_failure_categories": [{"category": k, "count": v} for k, v in failure_counts.most_common(5)],
            "responsible_components": [{"component": k, "count": v} for k, v in component_counts.most_common(4)],
            "recent_lessons": recent_trade_lessons[:6],
            "hypotheses": hyp_list,
            "error_patterns_count": len(error_patterns),
            "latest_night_research_run": (night_job or {}).get("run_id"),
            "latest_night_research_outcome": (night_job or {}).get("outcome"),
        },
        "learning_from_internet": {
            "active_sources_count": len(cp_map),
            "total_documents_ingested": total_docs_ingested,
            "total_extracted_events": research_events_total,
            "sources_summary": sources_summary[:8],
            "category_breakdown": [{"category": k, "count": v} for k, v in internet_categories.most_common(5)],
            "sentiment_breakdown": dict(internet_sentiments),
            "top_symbols": [{"symbol": k, "count": v} for k, v in internet_symbols.most_common(6)],
            "recent_insights": recent_internet_insights,
        },
        "subparts": subparts,
    }


def _compute_power_off_advisory(
    *,
    now_ist: datetime,
    is_trading_day: bool,
    in_pre_open: bool,
    in_data_collecting: bool,
    in_active_market: bool,
    in_post_market: bool,
    lifecycle_state: dict[str, Any] | None,
    today_jobs: dict[str, dict[str, Any]],
    post_node: dict[str, Any],
) -> dict[str, Any]:
    """Determine whether the operator can safely power off the laptop without altering active work."""
    cur_t = now_ist.time()
    active_jobs = (lifecycle_state or {}).get("active_jobs") or {}
    night_job = today_jobs.get("NIGHT_RESEARCH") or {}
    market_close_job = today_jobs.get("MARKET_CLOSE") or {}
    night_running = night_job.get("outcome") == "RUNNING" or (lifecycle_state or {}).get("stage") == "NIGHT_RESEARCH" and bool(active_jobs)
    night_done = night_job.get("outcome") in ("SUCCESS", "FAILED", "SKIPPED", "DEGRADED")
    post_done = post_node.get("phase_state") == "COMPLETED" or market_close_job.get("outcome") == "SUCCESS"
    post_wrapping = post_node.get("phase_state") == "WRAPPING_UP"

    if active_jobs or night_running or post_wrapping:
        safe_to_off = False
        verdict = "DO NOT OFF"
        tone = "red"
        headline = "Active lifecycle job executing — power off would interrupt writes"
        safe_window = "Safe after 16:35 IST (post NIGHT_RESEARCH)"
    elif in_pre_open or in_data_collecting:
        safe_to_off = False
        verdict = "DO NOT OFF"
        tone = "red"
        headline = "Pre-Open & Data Collecting window (08:30–09:15 IST)"
        safe_window = "Safe: 16:35 IST – 08:30 IST"
    elif in_active_market:
        safe_to_off = False
        verdict = "DO NOT OFF"
        tone = "red"
        headline = "Active NSE Market Session running (09:15–15:30 IST)"
        safe_window = "Safe: 16:35 IST – 08:30 IST"
    elif in_post_market:
        safe_to_off = False
        verdict = "DO NOT OFF"
        tone = "amber"
        headline = "Post-Market reconciliation & 16:30 Night Research pending"
        safe_window = "After 16:35 IST once Night Research seals"
    elif is_trading_day and time(16, 30) <= cur_t < time(16, 35) and not night_done:
        safe_to_off = False
        verdict = "WAIT (16:30 RUN)"
        tone = "amber"
        headline = "16:30 IST Night Research window just opened"
        safe_window = "After 16:35 IST (or once NIGHT_RESEARCH shows SUCCESS)"
    else:
        safe_to_off = True
        verdict = "SAFE TO OFF"
        tone = "green"
        if not is_trading_day:
            headline = "Non-trading day & no batch job active"
            safe_window = "Safe now until 08:30 IST next trading day"
        elif night_done and post_done:
            headline = f"Post-Market & Night Research done ({night_job.get('outcome')})"
            safe_window = "Safe now → 08:30 IST next trading day"
        else:
            headline = "No market session or batch lifecycle job running"
            safe_window = "Safe now → 08:30 IST next trading day"

    return {
        "safe_to_off": safe_to_off,
        "verdict": verdict,
        "tone": tone,
        "headline": headline,
        "safe_window": safe_window,
        "night_research_outcome": night_job.get("outcome") or ("COMPLETED" if night_done else "PENDING"),
        "post_market_sealed": post_done,
        "active_jobs_count": len(active_jobs) if isinstance(active_jobs, Mapping) else 0,
        "shutdown_note": "Use normal OS Shut Down (SIGTERM) or scripts/stop_daily_observation_scheduler.sh so 60s RSS/snapshot loops & SQLite WAL flush cleanly.",
    }


def build_daily_workflow_state(
    *,
    runtime_root: Path | str | None = None,
    snapshot_path: Path | str | None = None,
    paper_dir: Path | str | None = None,
    now: datetime | None = None,
    sim_time: str | None = None,
) -> dict[str, Any]:
    """Compose the complete 4-node daily workflow state strictly from codebase artifacts."""
    rt = Path(runtime_root or ".stock_bot_runtime")
    pdir = Path(paper_dir or "paper/sessions")
    snap_p = Path(snapshot_path) if snapshot_path else (rt / "sessions" / "LOCAL-REVIEW" / "operator_snapshot.json")

    now_ist, age_ref_ist, is_sim_time = _resolve_now_ist(now=now, sim_time=sim_time)
    today_date = now_ist.date()
    today_str = today_date.isoformat()
    cur_t = now_ist.time()

    calendar = NSETradingCalendar()
    is_trading_day = calendar.is_trading_day(today_date)
    holiday_name = NSE_2026_HOLIDAY_NAMES.get(today_date)

    # Read authoritative runtime files (fast, read-only)
    obs_status = _read_json_safe(rt / "daily_observation_status.json")
    obs_telemetry = _read_json_safe(rt / "daily_observation_telemetry.json")
    scheduler_state = _read_json_safe(pdir / "scheduler_state.json")
    lifecycle_state = _read_json_safe(rt / "lifecycle" / "lifecycle_state.json")
    checkpoints = _read_json_safe(rt / "research" / "checkpoints.json")
    snapshot = _read_json_safe(snap_p)

    all_jobs_tail, _ = _read_jsonl_tail(rt / "lifecycle" / "lifecycle_jobs.jsonl", max_lines=100)
    today_jobs: dict[str, dict[str, Any]] = {}
    for job in all_jobs_tail:
        if job.get("session_date") == today_str and job.get("stage"):
            today_jobs[str(job["stage"])] = job

    ledger_tail, _ = _read_jsonl_tail(pdir / "session_evidence_ledger.jsonl", max_lines=30)
    experiences_tail, experiences_total = _read_jsonl_tail(
        rt / "outcome_detection" / "learning_experiences.jsonl",
        max_lines=150,
    )
    if experiences_total == 0:
        experiences_tail, experiences_total = _read_jsonl_tail(
            rt / "trade_intelligence" / "learning_experiences.jsonl",
            max_lines=150,
        )
    outcome_events_tail, _ = _read_jsonl_tail(rt / "outcome_detection" / "events.jsonl", max_lines=100)
    research_events_tail, research_events_total = _read_jsonl_tail(
        rt / "research" / "research_events.jsonl",
        max_lines=150,
    )
    hypotheses_tail, _ = _read_jsonl_tail(rt / "registered_hypotheses.jsonl", max_lines=25)
    candidates_tail, _ = _read_jsonl_tail(rt / "candidate_artifacts.jsonl", max_lines=25)

    error_patterns: list[dict[str, Any]] = []
    patterns_file = rt / "trade_intelligence" / "error_patterns.json"
    if patterns_file.is_file():
        try:
            loaded_patterns = json.loads(patterns_file.read_text(encoding="utf-8"))
            if isinstance(loaded_patterns, list):
                error_patterns = [p for p in loaded_patterns if isinstance(p, dict)]
        except Exception:
            error_patterns = []

    # Determine window flags
    in_pre_open_early = is_trading_day and (time(8, 30) <= cur_t < DATA_COLLECTING_START)
    in_data_collecting = is_trading_day and (DATA_COLLECTING_START <= cur_t < MARKET_OPEN_TIME)
    past_data_collecting = is_trading_day and (cur_t >= MARKET_OPEN_TIME)
    in_active_market = is_trading_day and (MARKET_OPEN_TIME <= cur_t < MARKET_CLOSE_TIME)
    past_active_market = is_trading_day and (cur_t >= MARKET_CLOSE_TIME)
    in_post_market = is_trading_day and (MARKET_CLOSE_TIME <= cur_t < POST_MARKET_END)
    past_post_market = is_trading_day and (cur_t >= POST_MARKET_END)
    in_self_learning = (not is_trading_day) or (cur_t >= POST_MARKET_END) or (cur_t < DATA_COLLECTING_START)

    node1 = _collect_data_collecting_node(
        rt_root=rt,
        now_ist=now_ist,
        age_ref_ist=age_ref_ist,
        is_trading_day=is_trading_day,
        in_window=in_data_collecting,
        past_window=past_data_collecting,
        obs_status=obs_status,
        obs_telemetry=obs_telemetry,
        scheduler_state=scheduler_state,
        lifecycle_state=lifecycle_state,
        today_jobs=today_jobs,
        checkpoints=checkpoints,
        snapshot=snapshot,
    )
    node2 = _collect_active_market_node(
        rt_root=rt,
        age_ref_ist=age_ref_ist,
        now_ist=now_ist,
        is_trading_day=is_trading_day,
        in_window=in_active_market,
        past_window=past_active_market,
        obs_telemetry=obs_telemetry,
        today_jobs=today_jobs,
        snapshot=snapshot,
        outcome_events=outcome_events_tail,
    )
    node3 = _collect_post_market_node(
        now_ist=now_ist,
        is_trading_day=is_trading_day,
        in_window=in_post_market,
        past_window=past_post_market,
        scheduler_state=scheduler_state,
        today_jobs=today_jobs,
        ledger_tail=ledger_tail,
    )
    node4 = _collect_self_learning_node(
        now_ist=now_ist,
        in_window=in_self_learning,
        lifecycle_state=lifecycle_state,
        today_jobs=today_jobs,
        all_jobs_tail=all_jobs_tail,
        experiences_tail=experiences_tail,
        experiences_total=experiences_total,
        research_events_tail=research_events_tail,
        research_events_total=research_events_total,
        checkpoints=checkpoints,
        hypotheses_tail=hypotheses_tail,
        candidates_tail=candidates_tail,
        error_patterns=error_patterns,
    )

    ref_utc = now_ist.astimezone(timezone.utc)
    receipt_reader = ReceiptReader(ReceiptStore(runtime_dir=rt))

    dc_receipt = receipt_reader.effective_status(
        "data_collecting", now=ref_utc, is_trading_day=is_trading_day
    )
    am_receipt = ReceiptReader.not_instrumented(
        "active_market",
        reason="Active market composite loop not instrumented; see feature_building and prediction_inference",
    )
    pm_receipt = ReceiptReader.not_instrumented(
        "post_market",
        reason="Post-market reconciliation not instrumented with NodeReceipt",
    )
    sl_receipt = receipt_reader.effective_status("self_learning", now=ref_utc)
    feat_receipt = receipt_reader.effective_status(
        "feature_building", now=ref_utc, is_trading_day=is_trading_day
    )
    pred_receipt = receipt_reader.effective_status(
        "prediction_inference", now=ref_utc, is_trading_day=is_trading_day
    )

    apply_receipt_to_node(node1, dc_receipt)
    apply_receipt_to_node(node2, am_receipt)
    apply_receipt_to_node(node3, pm_receipt)
    apply_receipt_to_node(node4, sl_receipt)

    node5 = build_instrumented_node(
        node_id="feature_building",
        title="Feature Building",
        time_window="On Bar Close",
        description="Phase 4 indicator & feature calculation (IndicatorEngine)",
        status=feat_receipt,
    )
    node6 = build_instrumented_node(
        node_id="prediction_inference",
        title="Prediction / Inference",
        time_window="On Feature Ready",
        description="Versioned ML classification inference boundary",
        status=pred_receipt,
    )

    backtest_monitor = build_backtest_monitor(runtime_dir=rt, now=ref_utc)
    if backtest_monitor.get("implemented"):
        bv_receipt = receipt_reader.effective_status("backtest_validation", now=ref_utc)
    else:
        bv_receipt = ReceiptReader.not_implemented(
            "backtest_validation",
            reason="edge_validation package not installed",
        )
    node7 = build_instrumented_node(
        node_id="backtest_validation",
        title="Backtest & Edge Validation",
        time_window="After Close / Manual",
        description="Continuous walk-forward OOS validation & Edge Gate",
        status=bv_receipt,
    )

    model_telemetry = build_model_telemetry(runtime_dir=rt, now=ref_utc)

    if in_data_collecting:
        current_phase_id = "data_collecting"
        current_activity = "Session window: 09:00–09:15 IST (status derived strictly from NodeReceipts)"
    elif in_active_market:
        current_phase_id = "active_market"
        current_activity = "Session window: 09:15–15:30 IST (status derived strictly from NodeReceipts)"
    elif in_post_market:
        current_phase_id = "post_market"
        current_activity = "Session window: 15:30–16:30 IST (status derived strictly from NodeReceipts)"
    else:
        current_phase_id = "self_learning"
        current_activity = "Off-market window (status derived strictly from NodeReceipts)"

    flow_links = [
        {
            "id": "link_collect_to_features",
            "from": "data_collecting",
            "to": "feature_building",
            "label": "Market Data -> Feature Building",
            "active": dc_receipt.effective_state in ("RUNNING", "SUCCEEDED"),
            "completed": dc_receipt.effective_state == "SUCCEEDED",
        },
        {
            "id": "link_features_to_predict",
            "from": "feature_building",
            "to": "prediction_inference",
            "label": "Features -> Prediction Inference",
            "active": feat_receipt.effective_state in ("RUNNING", "SUCCEEDED"),
            "completed": feat_receipt.effective_state == "SUCCEEDED",
        },
        {
            "id": "link_post_to_learning",
            "from": "post_market",
            "to": "self_learning",
            "label": "Session Evidence -> Self-Learning",
            "active": sl_receipt.effective_state in ("RUNNING", "SUCCEEDED"),
            "completed": sl_receipt.effective_state == "SUCCEEDED",
        },
        {
            "id": "link_learning_to_validation",
            "from": "self_learning",
            "to": "backtest_validation",
            "label": "Policy -> Continuous Edge Validation",
            "active": bv_receipt.effective_state in ("RUNNING", "SUCCEEDED"),
            "completed": bv_receipt.effective_state == "SUCCEEDED",
        },
    ]

    power_off_advisory = _compute_power_off_advisory(
        now_ist=now_ist,
        is_trading_day=is_trading_day,
        in_pre_open=in_pre_open_early,
        in_data_collecting=in_data_collecting,
        in_active_market=in_active_market,
        in_post_market=in_post_market,
        lifecycle_state=lifecycle_state,
        today_jobs=today_jobs,
        post_node=node3,
    )

    return {
        "status": "READY",
        "timestamp": now_ist.isoformat(),
        "clock_display_ist": now_ist.strftime("%a, %d %b %Y · %H:%M:%S IST"),
        "is_simulated_time": is_sim_time,
        "sim_time": sim_time,
        "session_date": today_str,
        "is_trading_day": is_trading_day,
        "holiday_name": holiday_name,
        "lifecycle_stage": (lifecycle_state or {}).get("stage", "UNKNOWN"),
        "current_phase_id": current_phase_id,
        "current_activity": current_activity,
        "data_collecting_working": node1["is_working"],
        "data_collecting_sign": node1["effective_state"],
        "power_off_advisory": power_off_advisory,
        "authority": "OBSERVATION_ONLY",
        "live_broker_locked": True,
        "nodes": [node1, node2, node3, node4, node5, node6, node7],
        "flow_links": flow_links,
        "edge_status": backtest_monitor["edge_status"],
        "backtest_monitor": backtest_monitor,
        "model_telemetry": model_telemetry,
    }
