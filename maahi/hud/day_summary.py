"""M1: Read-only DaySummary aggregator, persisted HUD state, and /api/maahi/chat intent router."""

from __future__ import annotations

from collections import deque
from datetime import datetime, time as dtime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
from typing import Any, Mapping

from jarvis.config import DEFAULT_RUNTIME_DIR, DEFAULT_SNAPSHOT_PATH
from jarvis.integrations.maahi_companion import MaahiCompanion, redact_secrets

_IST = timezone(timedelta(hours=5, minutes=30))
_TAIL_BYTES = 2 * 1024 * 1024


def _now_ist() -> datetime:
    return datetime.now(_IST)


def _session_phase_ist(now_ist: datetime) -> str:
    t = now_ist.time()
    if t < dtime(9, 15):
        return "PRE_MARKET"
    if t <= dtime(15, 30):
        return "LIVE_SESSION"
    return "END_OF_DAY"


def _tail_jsonl(path: Path, *, max_lines: int = 2000) -> tuple[list[dict[str, Any]], str | None]:
    if not path.exists():
        return [], f"missing:{path.name}"
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > _TAIL_BYTES:
                fh.seek(size - _TAIL_BYTES)
                fh.readline()
            raw = fh.read().decode("utf-8", errors="replace")
        dq: deque[dict[str, Any]] = deque(maxlen=max_lines)
        for line in raw.splitlines():
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    dq.append(obj)
            except Exception:
                continue
        return list(dq), None
    except Exception as exc:
        return [], f"error:{path.name}:{exc}"


def _read_json(path: Path) -> tuple[Any, str | None]:
    if not path.exists():
        return None, f"missing:{path.name}"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as exc:
        return None, f"error:{path.name}:{exc}"


class DaySummaryAggregator:
    """Strictly read-only aggregator of today's IST STOCK_BOT activity."""

    def __init__(self, *, runtime_dir: Path | None = None, snapshot_path: Path | None = None) -> None:
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.snapshot_path = Path(snapshot_path or DEFAULT_SNAPSHOT_PATH)
        self.session_dir = self.runtime_dir / "sessions" / "LOCAL-REVIEW"
        self.state_path = self.runtime_dir / "maahi_workbench" / "hud_state.json"

    def load_hud_state(self) -> dict[str, Any]:
        defaults = {
            "proxy_on": True,
            "live_on": True,
            "voice_on": True,
            "wake_on": False,
            "auto_fix_on": True,
            "holo_theme": "Blue",
            "last_seen_at": None,
        }
        data, err = _read_json(self.state_path)
        if err or not isinstance(data, dict):
            return defaults
        merged = dict(defaults)
        merged.update(data)
        return merged

    def save_hud_state(self, updates: Mapping[str, Any]) -> dict[str, Any]:
        cur = self.load_hud_state()
        for k in ("proxy_on", "live_on", "voice_on", "wake_on", "auto_fix_on", "holo_theme", "last_seen_at"):
            if k in updates:
                cur[k] = updates[k]
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
        return cur

    def build_day_summary(self, *, live_snapshot: Mapping[str, Any] | None = None) -> dict[str, Any]:
        now = _now_ist()
        today_ist = now.strftime("%Y-%m-%d")
        as_of = now.isoformat()
        sources: list[str] = []
        errors: list[str] = []

        # 1. Decisions (canonical_decisions.jsonl)
        dec_path = self.runtime_dir / "decisions" / "canonical_decisions.jsonl"
        dec_rows, dec_err = _tail_jsonl(dec_path, max_lines=1500)
        if dec_err:
            errors.append(dec_err)
        else:
            sources.append("canonical_decisions")
        today_decs = [
            d for d in dec_rows
            if str(d.get("decision_available_at") or d.get("timestamp") or "").startswith(today_ist)
        ]
        trade_cnt = sum(1 for d in today_decs if str(d.get("decision_status", "")).upper() in ("TRADE", "APPROVED", "CONFIRMED"))
        no_trade_cnt = sum(1 for d in today_decs if str(d.get("decision_status", "")).upper() in ("NO_TRADE", "WAIT", "STAND_ASIDE"))
        blocked_cnt = sum(1 for d in today_decs if str(d.get("decision_status", "")).upper() in ("BLOCKED", "REJECTED"))
        last_decision = today_decs[-1] if today_decs else (dec_rows[-1] if dec_rows else None)

        # 2. Cycles / Scans (cycles.jsonl)
        cyc_path = self.session_dir / "cycles.jsonl"
        cyc_rows, cyc_err = _tail_jsonl(cyc_path, max_lines=800)
        if cyc_err:
            errors.append(cyc_err)
        else:
            sources.append("cycles_log")
        today_scans = sum(1 for c in cyc_rows if str(c.get("timestamp") or c.get("ts") or "").startswith(today_ist))

        # 3. Paper ledger
        orders_raw, ord_err = _read_json(self.session_dir / "orders.json")
        pos_raw, pos_err = _read_json(self.session_dir / "paper_positions.json")
        out_raw, out_err = _read_json(self.session_dir / "paper_trade_outcomes.json")
        for err in (ord_err, pos_err, out_err):
            if err:
                errors.append(err)
        if not ord_err:
            sources.append("paper_ledger")
        orders_list = orders_raw if isinstance(orders_raw, list) else (orders_raw.get("orders", []) if isinstance(orders_raw, dict) else [])
        pos_list = pos_raw if isinstance(pos_raw, list) else (list(pos_raw.values()) if isinstance(pos_raw, dict) else [])
        out_list = out_raw if isinstance(out_raw, list) else (out_raw.get("outcomes", []) if isinstance(out_raw, dict) else [])
        paper_pnl = sum(float(o.get("net_pnl") or o.get("pnl") or 0.0) for o in out_list if isinstance(o, dict)) if out_list else None

        # 3b. TradeLifecycleService journal fallback (.stock_bot_runtime/journal/accepted_trades/accepted_trades.jsonl)
        lifecycle_path = Path(".stock_bot_runtime/journal/accepted_trades/accepted_trades.jsonl")
        if lifecycle_path.exists():
            lc_rows, lc_err = _tail_jsonl(lifecycle_path, max_lines=1000)
            if not lc_err and lc_rows:
                by_id: dict[str, dict[str, Any]] = {}
                for row in lc_rows:
                    tid = str(row.get("trade_id") or "")
                    if tid:
                        by_id[tid] = row
                lc_trades = list(by_id.values())
                closed_lc = [t for t in lc_trades if str(t.get("current_trade_status") or "").upper() in ("CLOSED", "STOP_LOSS_HIT", "MANUALLY_EXITED")]
                open_lc = [t for t in lc_trades if str(t.get("current_trade_status") or "").upper() in ("ACCEPTED", "OPEN", "PARTIALLY_CLOSED", "TARGET_1_HIT")]
                if not orders_list and lc_trades:
                    orders_list = lc_trades
                    ord_err = None
                if not pos_list and open_lc:
                    pos_list = open_lc
                    pos_err = None
                if paper_pnl is None and closed_lc:
                    paper_pnl = round(sum(float(t.get("net_pnl") if t.get("net_pnl") is not None else (t.get("realized_pnl") or 0.0)) for t in closed_lc), 2)
                sources.append("accepted_trades_journal")

        # 4. Risk / Kill switch
        ks_raw, ks_err = _read_json(self.runtime_dir / "risk" / "kill_switch_state.json")
        if ks_err:
            errors.append(ks_err)
        else:
            sources.append("risk_kill_switch")

        # 5. Live desktop snapshot views (scanner, paper, health, risk, notifications)
        snap = dict(live_snapshot) if isinstance(live_snapshot, Mapping) else {}
        if not snap:
            snap_raw, snap_err = _read_json(self.snapshot_path)
            if snap_err:
                errors.append(snap_err)
            elif isinstance(snap_raw, dict):
                snap = snap_raw
                sources.append("operator_snapshot")
        else:
            sources.append("desktop_snapshot")

        views = snap.get("views") or {}
        paper_view = views.get("paper") or {}
        health_view = views.get("health") or {}
        risk_view = views.get("risk") or {}
        notif_view = views.get("notifications") or {}
        scanner_view = views.get("scanner") or {}

        # 6. News / research documents count
        res_docs_path = self.runtime_dir / "research" / "research_documents.jsonl"
        res_rows, res_err = _tail_jsonl(res_docs_path, max_lines=200)
        if res_err:
            errors.append(res_err)
        else:
            sources.append("research_documents")

        # 7. Notifications DB unread count
        notif_unread = notif_view.get("unread_count")
        notif_db = self.runtime_dir / "notifications.db"
        if notif_unread is None and notif_db.exists():
            try:
                conn = sqlite3.connect(f"file:{notif_db}?mode=ro", uri=True)
                cur = conn.execute("SELECT COUNT(*) FROM notifications WHERE is_acknowledged = 0")
                notif_unread = int(cur.fetchone()[0])
                conn.close()
                sources.append("notifications_db")
            except Exception as exc:
                errors.append(f"error:notifications.db:{exc}")

        live_broker_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() == "true"

        return {
            "session_date_ist": today_ist,
            "session_phase": _session_phase_ist(now),
            "authority": "OBSERVATION_ONLY",
            "live_broker_locked": not live_broker_enabled,
            "scans": today_scans if not cyc_err else "not available",
            "candidates": len(scanner_view.get("rows") or []) if scanner_view else "not available",
            "decisions": {
                "TRADE": trade_cnt,
                "NO_TRADE": no_trade_cnt,
                "BLOCKED": blocked_cnt,
                "total_today": len(today_decs),
            } if not dec_err else "not available",
            "last_decision": {
                "decision_id": last_decision.get("decision_id"),
                "symbol": last_decision.get("symbol") or last_decision.get("candidate_id"),
                "status": last_decision.get("decision_status"),
                "reason": last_decision.get("reason") or last_decision.get("block_reason"),
                "timestamp": last_decision.get("decision_available_at") or last_decision.get("timestamp"),
            } if isinstance(last_decision, dict) else None,
            "paper_trades": len(orders_list) if not ord_err else (paper_view.get("total_orders") if paper_view else "not available"),
            "paper_pnl": paper_pnl if paper_pnl is not None else (paper_view.get("realized_pnl") if paper_view else "not available"),
            "open_positions": len(pos_list) if not pos_err else (paper_view.get("open_positions") if paper_view else "not available"),
            "exposure": risk_view.get("gross_exposure") if risk_view.get("gross_exposure") is not None else "not available",
            "risk_blocks": blocked_cnt if not dec_err else "not available",
            "kill_switch": ks_raw if isinstance(ks_raw, dict) else "not available",
            "alerts": notif_unread if notif_unread is not None else "not available",
            "health": health_view.get("overall_status") or health_view.get("status") or "not available",
            "news_docs_recent": len(res_rows) if not res_err else "not available",
            "sources": sorted(set(sources)),
            "errors": errors,
            "as_of": as_of,
        }

    def build_timeline(self, *, limit: int = 30) -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        dec_rows, _ = _tail_jsonl(self.runtime_dir / "decisions" / "canonical_decisions.jsonl", max_lines=limit)
        for d in dec_rows[-limit:]:
            events.append({
                "timestamp": d.get("decision_available_at") or d.get("timestamp"),
                "type": "DECISION",
                "summary": f"{d.get('candidate_id') or d.get('symbol')}: {d.get('decision_status')}",
                "source": "canonical_decisions",
            })
        events.sort(key=lambda x: str(x.get("timestamp") or ""), reverse=True)
        return {"events": events[:limit], "as_of": _now_ist().isoformat()}

    def since_you_were_away(self, *, live_snapshot: Mapping[str, Any] | None = None) -> dict[str, Any]:
        state = self.load_hud_state()
        last_seen = state.get("last_seen_at")
        summary = self.build_day_summary(live_snapshot=live_snapshot)
        self.save_hud_state({"last_seen_at": summary["as_of"]})
        return {
            "last_seen_at": last_seen or "first_session",
            "session_phase": summary["session_phase"],
            "day_summary": summary,
            "as_of": summary["as_of"],
        }


def build_maahi_chat_response(
    query: str,
    *,
    runtime_dir: Path | None = None,
    snapshot_path: Path | None = None,
    live_snapshot: Mapping[str, Any] | None = None,
    truth_monitor: Any = None,
    incident_engine: Any = None,
    reports_agg: Any = None,
    learning_gov: Any = None,
    conversation_id: str = "conv_default",
) -> dict[str, Any]:
    """M1 POST /api/maahi/chat intent router returning {text, cards[], sources[], as_of}."""
    agg = DaySummaryAggregator(runtime_dir=runtime_dir, snapshot_path=snapshot_path)
    as_of = _now_ist().isoformat()
    q = (query or "").strip()
    low = q.lower()
    cards: list[dict[str, Any]] = []
    sources: list[str] = []

    if any(k in low for k in ("daily report", "today", "day summary", "did the system")):
        ds = agg.build_day_summary(live_snapshot=live_snapshot)
        sources = ds["sources"]
        decs = ds["decisions"]
        dec_str = f"TRADE {decs['TRADE']} · NO_TRADE {decs['NO_TRADE']} · BLOCKED {decs['BLOCKED']}" if isinstance(decs, dict) else "not available"
        cards.append({
            "title": f"Day Summary ({ds['session_date_ist']} · {ds['session_phase']})",
            "rows": [
                ["Scans today", str(ds["scans"])],
                ["Decisions", dec_str],
                ["Paper trades / P&L", f"{ds['paper_trades']} / {ds['paper_pnl']}"],
                ["Open positions", str(ds["open_positions"])],
                ["Unread alerts", str(ds["alerts"])],
                ["Live broker", "LOCKED (OBSERVATION_ONLY)"],
            ],
        })
        err_note = f" Unavailable sources: {', '.join(ds['errors'])}." if ds["errors"] else ""
        text = f"Daily proxy report ({ds['session_phase']}, IST {ds['session_date_ist']}): {dec_str}. Paper trades: {ds['paper_trades']}, open positions: {ds['open_positions']}.{err_note}"
    elif any(k in low for k in ("research status", "really running", "heartbeat", "truth")):
        rt = truth_monitor.evaluate_all() if truth_monitor else {"workers": [], "sources": ["heartbeat_monitor"]}
        sources = rt.get("sources", ["research_truth_monitor"])
        for w in rt.get("workers", []):
            cards.append({
                "title": f"{w['worker']} — {w['verdict']}",
                "rows": [
                    ["Claimed", str(w.get("claimed_status", "UNKNOWN"))],
                    ["Heartbeat age", f"{w.get('heartbeat_age_s', 'not available')}s"],
                    ["Last output age", f"{w.get('output_age_s', 'not available')}s"],
                    ["Items / Queue", f"{w.get('items_processed', 0)} / {w.get('queue_depth', 0)}"],
                ],
            })
        text = f"Verified {len(rt.get('workers', []))} worker(s) by heartbeat & output evidence."
    elif any(k in low for k in ("fix error", "incident", "self-heal", "heal")):
        incs = incident_engine.list_incidents() if incident_engine else []
        sources = ["incident_audit_log"]
        open_incs = [i for i in incs if i.get("outcome") not in ("FIXED_VERIFIED", "REJECTED", "PATCH_APPLIED")]
        text = f"Open incidents: {len(open_incs)} (total logged: {len(incs)}). Tier 0 auto-fixes allowlisted ops; Tier 1 requires your Approve; Tier 2 is report-only."
        for i in incs[-3:]:
            cards.append({"title": f"Incident #{i['incident_id']} (Tier {i['tier']})", "rows": [["Issue", i["detect"]], ["Outcome", i["outcome"]]]})
    elif any(k in low for k in ("explain last decision", "last decision")):
        ds = agg.build_day_summary(live_snapshot=live_snapshot)
        sources = ds["sources"]
        ld = ds.get("last_decision")
        if ld:
            cards.append({"title": f"Last Decision: {ld.get('symbol')}", "rows": [["ID", str(ld.get("decision_id"))], ["Status", str(ld.get("status"))], ["Reason", str(ld.get("reason") or "not available")], ["Timestamp", str(ld.get("timestamp"))]]})
            text = f"Last recorded decision for {ld.get('symbol')}: {ld.get('status')} ({ld.get('reason') or 'see timeline'})."
        else:
            text = "No recorded decision available."
    elif any(k in low for k in ("backtest", "accuracy", "model", "gate")):
        rep = reports_agg.build_all() if reports_agg else {}
        sources = rep.get("sources", ["saved_artifacts"])
        bt = rep.get("backtest", {})
        ml = rep.get("model", {})
        gt = rep.get("gates", {})
        cards.append({"title": "Backtest", "rows": [["Status", str(bt.get("status", "NO BACKTEST RUN"))], ["Data", str(bt.get("data_status", "NO DATA"))]]})
        cards.append({"title": "Model Evaluation", "rows": [["Version", str(ml.get("model_version", "not available"))], ["Holdout Log Loss", f"{ml.get('holdout_log_loss', 'not available')} (random ln(3)=1.0986)"]]})
        text = f"Backtest: {bt.get('status', 'NO BACKTEST RUN')}. Model holdout log loss: {ml.get('holdout_log_loss', 'not available')} (random 3-class baseline ln(3)=1.0986). Live trading gate: {gt.get('live_trading', 'LOCKED')}."
    elif any(k in low for k in ("self-learning", "learning", "drift")):
        sl = learning_gov.summary() if learning_gov else {"lessons": [], "auto_applied_trading_changes": 0}
        sources = ["governed_learning_log"]
        text = f"Governed self-learning: {len(sl.get('lessons', []))} lesson(s), auto_applied_trading_changes={sl.get('auto_applied_trading_changes', 0)} (strictly 0)."
    else:
        comp = MaahiCompanion(runtime_dir=runtime_dir, snapshot_path=snapshot_path, live_snapshot=live_snapshot)
        out = comp.reply(q, conversation_id=conversation_id, live_snapshot=live_snapshot)
        text = out["response_text"]
        sources = [str(out.get("source") or "maahi_companion")]
        if out.get("tool_used"):
            sources.append(str(out["tool_used"]))

    return {
        "text": redact_secrets(text),
        "cards": cards,
        "sources": sorted(set(sources)),
        "as_of": as_of,
    }
