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
from datetime import date, datetime
import json
import math
import os
from pathlib import Path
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
from learning.shadow_challenger import DEFAULT_COMPARISON_LOG_PATH, ShadowChallengerEvaluator
from market.indicators.trend import vwap_bands
from trading.scalping_manager import ScalpingLifecycleManager, get_global_scalping_manager

IST = ZoneInfo("Asia/Kolkata")
STATIC_DIR = Path(__file__).resolve().parent / "static"
INDEX_HTML_PATH = STATIC_DIR / "index.html"
DEFAULT_CANDLES_PATH = Path("data/paper/ohlcv_5m_20220101_20261208.parquet")
DEFAULT_PHASE4_SUMMARY_PATH = Path(".stock_bot_runtime/backtest_health/phase4_dev_gate_summary.json")
DEFAULT_PHASE2_HEALTH_PATH = Path(".stock_bot_runtime/backtest_health/latest_phase2_health.json")
DEFAULT_PHASE3_REPORT_PATH = Path(".stock_bot_runtime/features/phase3_feature_gate_report.json")
DEFAULT_HOLDOUT_CONSUMED_PATH = Path("experiments/holdout_consumed.json")


class TradeOverrideRequest(BaseModel):
    trade_id: str = Field(..., min_length=1, max_length=128)


class KillSwitchRequest(BaseModel):
    reason: str = Field(default="UI_MANUAL_KILL_SWITCH", min_length=1, max_length=256)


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

    active_adwin = adwin_monitor or AdwinDriftMonitor(enabled_by_default=False, min_trades_for_activation=200)
    active_shadow = shadow_evaluator or ShadowChallengerEvaluator(log_path=resolved_shadow_log)
    ws_clients: set[WebSocket] = set()

    def _get_manager() -> ScalpingLifecycleManager:
        return manager if manager is not None else get_global_scalping_manager()

    def build_state_payload() -> dict[str, Any]:
        mgr = _get_manager()
        dash = mgr.get_dashboard_state()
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
