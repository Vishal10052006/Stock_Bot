"""Phase 7 Institutional Monitoring UI (FastAPI + WebSocket + Lightweight Charts v5).

Read-mostly operator plane over Stock_Bot's Phase 1-7 state:
- Live / paper P&L gross & net of verified March 1, 2026 Navia costs (core/costs.py)
- Active regime & playbook telemetry (alpha/router.py & phase4_dev_gate_summary.json)
- PreTradeRMS utilization, consecutive-loss streak & 20-paper-session certification
- ExecutionRiskWatchdog heartbeat, SEBI/NSE 2026 compliance & Holdout Vault lock
- 5m OHLCV + strictly causal VWAP & std bands endpoint for TradingView Lightweight Charts v5
- Manual human-override controls: HOLD (Runner), EXIT NOW, and Emergency KILL SWITCH
- Phase 7 self-learning visibility: ADWIN drift status & Shadow Challenger receipts
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, time as dt_time
import gc
import json
import math
import os
from pathlib import Path
import time as time_mod
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
import pandas as pd
import polars as pl
from pydantic import BaseModel, Field

from alpha.router import PHASE4_PLAYBOOK_IDS
from backtesting.costs import round_trip_cost_bps
from engine.compliance import ComplianceConfig, DEFAULT_COMPLIANCE_LOG_PATH
from engine.paper_certification import DEFAULT_PAPER_CERT_PATH, get_paper_certification_status
from learning.adwin_monitor import AdwinDriftMonitor
from learning.arena_promotion import ManualApprovalRequiredError
from learning.shadow_challenger import DEFAULT_COMPARISON_LOG_PATH, ShadowChallengerEvaluator
from market.data.historical.nse_calendar import NSETradingCalendar
from market.indicators.trend import vwap_bands
from paper.arena import DEFAULT_ARENA_DB_PATH, PaperArena
from research.hypothesis.store import DEFAULT_HYPOTHESIS_STORE_PATH, HypothesisStore
from research.hypothesis.variant_queue import (
    BoundedVariantQueue,
    DEFAULT_VARIANT_QUEUE_PATH,
    RULE_TEMPLATE_IDS,
    STRATEGY_DISPLAY_NAMES,
    VariantQueuePolicyError,
    WeeklyQuotaExceededError,
)
from trading.scalping_manager import ScalpingLifecycleManager, get_global_scalping_manager

IST = ZoneInfo("Asia/Kolkata")
STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_HTML_PATH = STATIC_DIR / "index.html"
DEFAULT_CANDLES_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
DEFAULT_PHASE4_SUMMARY_PATH = Path(".stock_bot_runtime/backtest_health/phase4_dev_gate_summary.json")
DEFAULT_PHASE2_HEALTH_PATH = Path(".stock_bot_runtime/backtest_health/latest_phase2_health.json")
DEFAULT_PHASE3_REPORT_PATH = Path(".stock_bot_runtime/features/phase3_feature_gate_report.json")
DEFAULT_HOLDOUT_CONSUMED_PATH = Path("experiments/holdout_consumed.json")
DEFAULT_DAILY_OBS_STATUS_PATH = Path(".stock_bot_runtime/daily_observation_status.json")
_LOCALHOST_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class TradeOverrideRequest(BaseModel):
    trade_id: str = Field(..., min_length=1, max_length=128)


class KillSwitchRequest(BaseModel):
    reason: str = Field(default="UI_MANUAL_KILL_SWITCH", min_length=1, max_length=256)


class QueueEnqueueRequest(BaseModel):
    template_id: str = Field(..., min_length=1, max_length=64)
    params: dict[str, Any] | None = None
    use_ml: bool = False
    is_benchmark_only: bool = False
    holdout_allowed: bool = False
    universe: list[str] = Field(default_factory=lambda: ["PILOT_10"])


class ArenaApproveRequest(BaseModel):
    challenger_id: str = Field(..., min_length=1, max_length=128)
    confirmed: bool = False
    approved_by: str = Field(default="owner", min_length=1, max_length=64)


class ArenaRollbackRequest(BaseModel):
    confirmed: bool = False
    reason: str = Field(default="UI_OWNER_ROLLBACK", min_length=1, max_length=256)
    approved_by: str = Field(default="owner", min_length=1, max_length=64)


def _require_localhost(request: Request) -> None:
    client_host = (request.client.host if request.client else "").strip().lower()
    if client_host and client_host not in _LOCALHOST_HOSTS:
        raise HTTPException(status_code=403, detail=f"Control endpoint restricted to localhost (got {client_host!r})")


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _read_last_jsonl_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if not lines:
            return None
        rec = json.loads(lines[-1])
        return rec if isinstance(rec, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _sanitize_float(val: Any, default: float | None = 0.0) -> float | None:
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def create_app(
    *,
    manager: ScalpingLifecycleManager | None = None,
    adwin_monitor: AdwinDriftMonitor | None = None,
    shadow_evaluator: ShadowChallengerEvaluator | None = None,
    arena: PaperArena | None = None,
    arena_db_path: str | Path = DEFAULT_ARENA_DB_PATH,
    variant_queue: BoundedVariantQueue | None = None,
    variant_queue_path: str | Path = DEFAULT_VARIANT_QUEUE_PATH,
    hypothesis_store_path: str | Path = DEFAULT_HYPOTHESIS_STORE_PATH,
    daily_obs_status_path: str | Path = DEFAULT_DAILY_OBS_STATUS_PATH,
    candles_path: str | Path = DEFAULT_CANDLES_PATH,
    phase4_summary_path: str | Path = DEFAULT_PHASE4_SUMMARY_PATH,
    phase2_health_path: str | Path = DEFAULT_PHASE2_HEALTH_PATH,
    phase3_report_path: str | Path = DEFAULT_PHASE3_REPORT_PATH,
    compliance_log_path: str | Path = DEFAULT_COMPLIANCE_LOG_PATH,
    paper_cert_path: str | Path = DEFAULT_PAPER_CERT_PATH,
    shadow_log_path: str | Path = DEFAULT_COMPARISON_LOG_PATH,
    holdout_consumed_path: str | Path = DEFAULT_HOLDOUT_CONSUMED_PATH,
) -> FastAPI:
    """Create configured FastAPI Phase 7 Monitoring UI application."""
    app = FastAPI(
        title="Stock_Bot Quant Monitoring UI (Phase 7)",
        version="2.0.0",
        description="Institutional intraday execution, risk, Edge Gate, and shadow self-learning desk.",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://127.0.0.1:8766",
            "http://localhost:8766",
            "http://127.0.0.1:8767",
            "http://localhost:8767",
        ],
        allow_methods=["GET", "POST"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def _frame_ancestors_header(request: Request, call_next: Any):  # type: ignore[no-untyped-def]
        response = await call_next(request)
        if "x-frame-options" in response.headers:
            del response.headers["x-frame-options"]
        response.headers["Content-Security-Policy"] = (
            "frame-ancestors 'self' http://127.0.0.1:8766 http://localhost:8766"
        )
        return response

    resolved_candles = Path(candles_path)
    resolved_p4 = Path(phase4_summary_path)
    resolved_p2 = Path(phase2_health_path)
    resolved_p3 = Path(phase3_report_path)
    resolved_comp = Path(compliance_log_path)
    resolved_cert = Path(paper_cert_path)
    resolved_shadow_log = Path(shadow_log_path)
    resolved_holdout_consumed = Path(holdout_consumed_path)
    resolved_arena_db = Path(arena_db_path)
    resolved_vq_path = Path(variant_queue_path)
    resolved_hypo_path = Path(hypothesis_store_path)
    resolved_obs_status = Path(daily_obs_status_path)

    active_adwin = adwin_monitor or AdwinDriftMonitor(enabled_by_default=False, min_trades_for_activation=200)
    active_shadow = shadow_evaluator or ShadowChallengerEvaluator(log_path=resolved_shadow_log)
    active_calendar = NSETradingCalendar()
    arena_holder: dict[str, PaperArena | None] = {"instance": arena}
    queue_holder: dict[str, BoundedVariantQueue | None] = {"instance": variant_queue}
    arena_cache: dict[str, Any] = {"ts": 0.0, "payload": None}
    ws_clients: set[WebSocket] = set()

    def _get_manager() -> ScalpingLifecycleManager:
        return manager if manager is not None else get_global_scalping_manager()

    def _get_arena() -> PaperArena:
        inst = arena_holder["instance"]
        if inst is None:
            inst = PaperArena(resolved_arena_db)
            arena_holder["instance"] = inst
        return inst

    def _get_queue() -> BoundedVariantQueue:
        inst = queue_holder["instance"]
        if inst is None:
            hstore = HypothesisStore(resolved_hypo_path)
            inst = BoundedVariantQueue(resolved_vq_path, hypothesis_store=hstore)
            queue_holder["instance"] = inst
        return inst

    def _invalidate_arena_cache() -> None:
        arena_cache["ts"] = 0.0
        arena_cache["payload"] = None

    def _compute_arena_payload(*, force: bool = False) -> dict[str, Any]:
        now_mono = time_mod.monotonic()
        if not force and arena_cache["payload"] is not None and (now_mono - float(arena_cache["ts"])) < 10.0:
            return arena_cache["payload"]

        now_ist = datetime.now(IST)
        raw = _get_arena().get_arena_snapshot(now_ist=now_ist)
        q_snap = _get_queue().status_snapshot(now_ist=now_ist)
        obs = _read_json_safe(resolved_obs_status) or {}

        # Normalize top-banner market_status strictly to OPEN | CLOSED
        local_t = now_ist.timetz().replace(tzinfo=None)
        is_open_now = (
            active_calendar.is_trading_day(now_ist.date())
            and dt_time(9, 15) <= local_t < dt_time(15, 30)
        )
        market_status = "OPEN" if is_open_now else "CLOSED"

        # Determine data_status: LIVE | STALE | OFFLINE + last_ts
        last_ts = raw.get("last_candle_ts_ist") or obs.get("last_tick_at") or obs.get("updated_at")
        raw_ds = str(raw.get("data_status") or "").upper()
        if raw_ds == "STALE":
            data_status = "STALE"
        elif raw_ds == "OK" and last_ts:
            data_status = "LIVE"
        elif str(obs.get("status") or "").upper() in {"LIVE", "CONNECTED", "STREAMING"}:
            data_status = "LIVE"
        elif last_ts:
            data_status = "STALE" if is_open_now else "OFFLINE"
        else:
            data_status = "OFFLINE"

        # Derive login status without reading or logging any token secret
        token_present = bool(os.environ.get("UPSTOX_ACCESS_TOKEN", "").strip())
        obs_msg = json.dumps(obs).lower() if obs else ""
        if "expired" in obs_msg or "invalid token" in obs_msg or "401" in obs_msg:
            login_status = "EXPIRED"
        elif token_present or str(obs.get("auth_status") or "").upper() == "OK":
            login_status = "OK"
        else:
            login_status = "UNKNOWN"

        paused = bool(raw.get("arena_paused", False) or q_snap.get("queue_paused", False))
        ready_ch = [c for c in raw.get("challengers", []) if c.get("status_badge") == "READY_TO_REPLACE"]
        suspended_ch = [c for c in raw.get("challengers", []) if c.get("status_badge") == "SUSPENDED"]

        if login_status == "EXPIRED":
            action_needed = "Broker token expired"
        elif ready_ch:
            action_needed = f"Replacement ready for approval ({ready_ch[0]['display_name']})"
        elif suspended_ch:
            action_needed = f"Challenger suspended: {suspended_ch[0]['display_name']} ({suspended_ch[0]['reason']})"
        elif data_status == "STALE" and is_open_now:
            action_needed = "Market data feed stale (>10m)"
        else:
            action_needed = "none"

        system_status = "PAUSED" if paused else "RUNNING"
        payload = {
            **raw,
            "system_status": system_status,
            "market_status": market_status,
            "market_status_detail": raw.get("market_status", "UNKNOWN"),
            "data_status": data_status,
            "last_data_timestamp": last_ts,
            "login_status": login_status,
            "action_needed": action_needed,
            "refresh_cadence_sec": 10,
            "queue_paused": bool(q_snap.get("queue_paused", False)),
            "arena_paused": bool(raw.get("arena_paused", False)),
            "variant_queue": q_snap,
        }
        arena_cache["ts"] = now_mono
        arena_cache["payload"] = payload
        return payload

    def _reclaim_leaked_sqlite_fds(threshold: int = 128) -> None:
        # engine/rms.py uses `with sqlite3.connect(...)` which does not call .close();
        # triggering GC when FD count rises reclaims those connections cleanly without
        # modifying engine/rms.py.
        try:
            if len(os.listdir("/proc/self/fd")) > threshold:
                gc.collect()
        except OSError:
            pass

    def build_state_payload() -> dict[str, Any]:
        mgr = _get_manager()
        dash = mgr.get_dashboard_state()
        _reclaim_leaked_sqlite_fds()
        guardrails = dash.get("guardrails", {})
        audit = dash.get("audit", {})
        active_trades = dash.get("active_trades", [])
        closed_trades = dash.get("closed_trades", [])

        p4_data = _read_json_safe(resolved_p4) or {}
        p2_data = _read_json_safe(resolved_p2) or {"status": "NO_PHASE2_RUN_YET"}
        p3_data = _read_json_safe(resolved_p3) or {}
        if not p3_data and isinstance(p4_data.get("phase3_ic_gate"), dict):
            p3_data = p4_data["phase3_ic_gate"]

        # Recompute explicit Mar 1, 2026 round-trip statutory bps via core/costs.py
        sample_notional = float(getattr(mgr.config, "capital_inr", 20_000.0))
        explicit_rt_bps = round_trip_cost_bps(
            notional=max(1_000.0, sample_notional),
            profile="navia_intraday_equity",
            as_of_date=date(2026, 3, 15),
        )
        net_realized = float(audit.get("realized_pnl_inr", 0.0) or 0.0)
        unrealized_net = float(audit.get("unrealized_pnl_inr", 0.0) or 0.0)
        closed_notional = sum(
            abs(float(c.get("entry_price", 0.0)) * float(c.get("qty", 0.0))) for c in closed_trades
        )
        est_statutory_inr = closed_notional * (explicit_rt_bps / 10_000.0)
        gross_realized_inr = net_realized + est_statutory_inr

        playbooks = p4_data.get("phase4_playbooks", [])
        accepted_playbooks = [p["playbook_id"] for p in playbooks if p.get("decision") == "ACCEPTED"]
        active_playbook = accepted_playbooks[0] if accepted_playbooks else "OBSERVATION_PAPER_ONLY"

        last_comp = _read_last_jsonl_safe(resolved_comp)
        if last_comp is None:
            comp_cfg = ComplianceConfig.from_env()
            last_comp = {
                "ok": False,
                "circular_ref": comp_cfg.circular_ref,
                "static_ip_configured": bool(comp_cfg.allowed_static_ips),
                "ops_limit": comp_cfg.ops_limit,
                "max_mods_per_order": comp_cfg.max_mods_per_order,
                "no_plain_market_orders": comp_cfg.no_plain_market_orders,
                "sebi_tech_savvy_undertaking_confirmed": comp_cfg.sebi_tech_savvy_undertaking_confirmed,
                "source": "env_default",
            }

        paper_cert = get_paper_certification_status(store_path=resolved_cert).to_dict()
        holdout_untouched = not resolved_holdout_consumed.exists()
        live_broker_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() == "true"

        return {
            "server_time_ist": datetime.now(IST).isoformat(),
            "safety": {
                "paper_trading": bool(guardrails.get("paper_trading", mgr.config.paper_trading)),
                "mode_label": guardrails.get("mode_label", "PAPER MODE"),
                "live_broker_enabled": live_broker_enabled,
                "holdout_untouched": holdout_untouched,
                "holdout_status": "LOCKED_UNCONSUMED" if holdout_untouched else "CONSUMED",
            },
            "pnl": {
                "capital_inr": round(float(mgr.config.capital_inr), 2),
                "gross_realized_pnl_inr": round(gross_realized_inr, 2),
                "net_realized_pnl_inr": round(net_realized, 2),
                "unrealized_pnl_net_inr": round(unrealized_net, 2),
                "estimated_statutory_cost_inr": round(est_statutory_inr, 2),
                "cost_profile": "navia_intraday_equity",
                "explicit_round_trip_bps": round(explicit_rt_bps, 5),
                "total_trades": int(audit.get("total_trades", 0) or 0),
                "win_rate_pct": float(audit.get("win_rate_pct", 0.0) or 0.0),
                "profit_factor": float(audit.get("profit_factor", 0.0) or 0.0),
            },
            "regime_and_playbook": {
                "registered_playbooks": list(PHASE4_PLAYBOOK_IDS),
                "active_playbook": active_playbook,
                "accepted_playbooks": accepted_playbooks,
                "phase4_dev_summary": playbooks,
                "dev_window": p4_data.get("dev_window", {"start": "2022-01-01", "end": "2026-07-17"}),
            },
            "risk_and_compliance": {
                "guardrails": guardrails,
                "rms_utilization": dash.get("rms_utilization", {}),
                "loss_streak": dash.get("loss_streak", {}),
                "watchdog": dash.get("watchdog", mgr.watchdog.status.to_dict()),
                "sebi_nse_2026": last_comp,
                "paper_certification": paper_cert,
            },
            "phase2_health": p2_data,
            "phase3_features": {
                "surviving_features": p3_data.get("surviving_features", []),
                "dropped_features": p3_data.get("dropped_features", []),
                "assumed_round_trip_cost_bps": p3_data.get("assumed_round_trip_cost_bps"),
            },
            "positions_and_orders": {
                "active_trades": active_trades,
                "closed_trades": closed_trades[:30],
                "cooldown_map": mgr.get_cooldown_map(),
            },
            "self_learning": {
                "adwin": active_adwin.status_snapshot(),
                "shadow_comparisons": active_shadow.list_recent_comparisons(limit=10),
                "shadow_predictions_recorded": active_shadow.shadow_predictions_recorded,
            },
            "arena": _compute_arena_payload(),
            "variant_queue": _get_queue().status_snapshot(),
        }

    async def _broadcast_state(event_type: str = "state_snapshot") -> None:
        if not ws_clients:
            return
        payload = {"type": event_type, "data": build_state_payload()}
        dead: list[WebSocket] = []
        for ws in list(ws_clients):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            ws_clients.discard(ws)

    @app.get("/", response_class=HTMLResponse)
    async def get_index() -> HTMLResponse:
        if INDEX_HTML_PATH.exists():
            return HTMLResponse(INDEX_HTML_PATH.read_text(encoding="utf-8"))
        return HTMLResponse("<html><body><h1>Stock_Bot Monitoring UI</h1></body></html>")

    @app.get("/api/v2/state")
    async def get_state() -> JSONResponse:
        return JSONResponse(build_state_payload())

    @app.get("/api/v2/arena")
    async def get_arena() -> JSONResponse:
        return JSONResponse(_compute_arena_payload(force=True))

    @app.get("/api/v2/arena/strategies/{slot_id}")
    async def get_arena_strategy_drilldown(
        slot_id: str,
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> JSONResponse:
        try:
            data = _get_arena().get_slot_drilldown(slot_id, limit=limit)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return JSONResponse(data)

    @app.get("/api/v2/arena/trades")
    async def get_arena_trades(
        slot_id: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
    ) -> JSONResponse:
        trades = _get_arena().get_slot_trades(slot_id=slot_id, limit=limit)
        return JSONResponse({"slot_id": slot_id, "count": len(trades), "trades": trades})

    @app.get("/api/v2/queue")
    async def get_queue() -> JSONResponse:
        q = _get_queue().status_snapshot()
        return JSONResponse(
            {
                **q,
                "allowed_templates": [
                    {"template_id": tid, "display_name": STRATEGY_DISPLAY_NAMES.get(tid, tid)}
                    for tid in (*RULE_TEMPLATE_IDS, "BaselineStrategy_v1.0")
                ],
                "use_ml": False,
                "holdout_allowed": False,
            }
        )

    @app.post("/api/v2/queue/enqueue")
    async def enqueue_owner_idea(request: Request, body: QueueEnqueueRequest) -> JSONResponse:
        _require_localhost(request)
        try:
            job = _get_queue().enqueue_variant(
                body.template_id,
                params=body.params,
                source="owner_idea",
                use_ml=body.use_ml,
                is_benchmark_only=body.is_benchmark_only,
                holdout_allowed=body.holdout_allowed,
                universe=tuple(body.universe),
            )
        except (VariantQueuePolicyError, WeeklyQuotaExceededError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _invalidate_arena_cache()
        await _broadcast_state("queue_updated")
        return JSONResponse({"ok": True, "job": job, "queue": _get_queue().status_snapshot()})

    @app.get("/api/v2/history")
    async def get_history() -> JSONResponse:
        arena_snap = _get_arena().get_arena_snapshot()
        p2_data = _read_json_safe(resolved_p2) or {}
        p4_data = _read_json_safe(resolved_p4) or {}
        return JSONResponse(
            {
                "champion_history": arena_snap.get("champion_history", []),
                "phase2_latest_run": {
                    "generated_at_ist": p2_data.get("generated_at_ist"),
                    "dev_end_date_cap": p2_data.get("dev_end_date_cap"),
                    "max_bar_date": p2_data.get("max_bar_date"),
                    "reason": p2_data.get("reason"),
                    "results": p2_data.get("results", []),
                },
                "phase4_dev_playbooks": p4_data.get("phase4_playbooks", []),
            }
        )

    @app.get("/api/v2/alerts")
    async def get_alerts(limit: int = Query(default=100, ge=1, le=500)) -> JSONResponse:
        events = _get_arena().get_system_events(limit=limit)
        return JSONResponse({"count": len(events), "alerts": events})

    @app.post("/api/v2/control/pause")
    async def control_pause(request: Request) -> JSONResponse:
        _require_localhost(request)
        q_snap = _get_queue().pause()
        a_snap = _get_arena().set_paused(True, actor="owner_ui")
        _invalidate_arena_cache()
        await _broadcast_state("system_paused")
        return JSONResponse({"ok": True, "system_status": "PAUSED", "queue": q_snap, "arena": a_snap})

    @app.post("/api/v2/control/resume")
    async def control_resume(request: Request) -> JSONResponse:
        _require_localhost(request)
        q_snap = _get_queue().resume()
        a_snap = _get_arena().set_paused(False, actor="owner_ui")
        _invalidate_arena_cache()
        await _broadcast_state("system_resumed")
        return JSONResponse({"ok": True, "system_status": "RUNNING", "queue": q_snap, "arena": a_snap})

    @app.post("/api/v2/arena/approve")
    async def arena_approve(request: Request, body: ArenaApproveRequest) -> JSONResponse:
        _require_localhost(request)
        if body.confirmed is not True:
            raise HTTPException(
                status_code=400,
                detail="Manual confirmation required (confirmed=true) to replace Champion.",
            )
        try:
            res = _get_arena().approve_replacement(
                body.challenger_id,
                approved_by=body.approved_by,
                auto_promote=False,
            )
        except ManualApprovalRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _invalidate_arena_cache()
        await _broadcast_state("champion_replaced")
        return JSONResponse({"ok": True, **res})

    @app.post("/api/v2/arena/rollback")
    async def arena_rollback(request: Request, body: ArenaRollbackRequest) -> JSONResponse:
        _require_localhost(request)
        if body.confirmed is not True:
            raise HTTPException(
                status_code=400,
                detail="Manual confirmation required (confirmed=true) to rollback Champion.",
            )
        try:
            res = _get_arena().rollback_champion(
                approved_by=body.approved_by,
                auto_promote=False,
                reason=body.reason,
            )
        except ManualApprovalRequiredError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _invalidate_arena_cache()
        await _broadcast_state("champion_rolled_back")
        return JSONResponse({"ok": True, **res})

    @app.get("/api/v2/candles/{symbol}")
    async def get_candles(
        symbol: str,
        limit: int = Query(default=200, ge=10, le=2000),
    ) -> JSONResponse:
        sym = symbol.strip().upper()
        if not resolved_candles.exists():
            raise HTTPException(status_code=404, detail=f"Candle dataset not found: {resolved_candles}")
        try:
            lf = pl.scan_parquet(resolved_candles)
            filtered = lf.filter(pl.col("symbol") == sym).sort("timestamp").tail(int(limit)).collect()
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed reading candle parquet: {exc}") from exc

        if filtered.height == 0:
            raise HTTPException(status_code=404, detail=f"No candles found for symbol {sym}")

        pdf = filtered.to_pandas()
        pdf["timestamp"] = pd.to_datetime(pdf["timestamp"])
        if pdf["timestamp"].dt.tz is None:
            pdf["timestamp"] = pdf["timestamp"].dt.tz_localize("UTC")
        pdf["timestamp"] = pdf["timestamp"].dt.tz_convert(IST)

        vb = vwap_bands(pdf)
        for col in vb.columns:
            pdf[col] = vb[col].to_numpy()

        ist_offset_sec = 19800
        records: list[dict[str, Any]] = []
        for row in pdf.itertuples(index=False):
            ts_ist = pd.Timestamp(row.timestamp).tz_convert(IST)
            # Keep true UTC Unix epoch seconds in ``time`` alongside shifted ``display_time_ist``
            # (+19800s) so Lightweight Charts renders exact IST (09:15-15:30) cleanly.
            epoch_s = int(ts_ist.timestamp())
            records.append(
                {
                    "time": epoch_s,
                    "display_time_ist": epoch_s + ist_offset_sec,
                    "time_ist": ts_ist.isoformat(),
                    "open": round(float(row.open), 2),
                    "high": round(float(row.high), 2),
                    "low": round(float(row.low), 2),
                    "close": round(float(row.close), 2),
                    "volume": float(row.volume),
                    "vwap": _sanitize_float(getattr(row, "vwap", None), None),
                    "vwap_upper_1s": _sanitize_float(getattr(row, "vwap_upper_1s", None), None),
                    "vwap_lower_1s": _sanitize_float(getattr(row, "vwap_lower_1s", None), None),
                    "vwap_upper_2s": _sanitize_float(getattr(row, "vwap_upper_2s", None), None),
                    "vwap_lower_2s": _sanitize_float(getattr(row, "vwap_lower_2s", None), None),
                }
            )

        return JSONResponse(
            {
                "symbol": sym,
                "timeframe": "5m",
                "timezone": "Asia/Kolkata",
                "ist_offset_seconds": ist_offset_sec,
                "count": len(records),
                "candles": records,
            }
        )

    @app.post("/api/v2/control/hold")
    async def control_hold(body: TradeOverrideRequest) -> JSONResponse:
        mgr = _get_manager()
        res = mgr.override_hold(body.trade_id)
        if not res.get("ok"):
            raise HTTPException(status_code=404, detail=res.get("error", "Trade not found"))
        await _broadcast_state("override_hold")
        return JSONResponse(res)

    @app.post("/api/v2/control/exit_now")
    async def control_exit_now(body: TradeOverrideRequest) -> JSONResponse:
        mgr = _get_manager()
        res = mgr.override_exit_now(body.trade_id)
        if not res.get("ok"):
            raise HTTPException(status_code=404, detail=res.get("error", "Trade not found"))
        await _broadcast_state("override_exit_now")
        return JSONResponse(res)

    @app.post("/api/v2/control/kill_switch")
    async def control_kill_switch(body: KillSwitchRequest | None = None) -> JSONResponse:
        mgr = _get_manager()
        reason = body.reason if body is not None else "UI_MANUAL_KILL_SWITCH"
        closed = mgr.trigger_kill_switch(reason=reason)
        await _broadcast_state("kill_switch")
        return JSONResponse(
            {
                "ok": True,
                "kill_switch_active": True,
                "reason": reason,
                "flattened_count": len(closed),
                "flattened_trades": [c.to_dict() for c in closed],
            }
        )

    @app.websocket("/ws/telemetry")
    async def ws_telemetry(websocket: WebSocket) -> None:
        await websocket.accept()
        ws_clients.add(websocket)
        try:
            await websocket.send_json({"type": "state_snapshot", "data": build_state_payload()})
            while True:
                try:
                    msg = await asyncio.wait_for(websocket.receive_text(), timeout=2.0)
                    if msg.strip().lower() in {"ping", "refresh", "state"}:
                        await websocket.send_json({"type": "state_snapshot", "data": build_state_payload()})
                except asyncio.TimeoutError:
                    await websocket.send_json({"type": "heartbeat", "data": build_state_payload()})
        except WebSocketDisconnect:
            pass
        finally:
            ws_clients.discard(websocket)

    return app


app = create_app()
