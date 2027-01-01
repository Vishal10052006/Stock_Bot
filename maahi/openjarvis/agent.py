"""Primitive 3 (Agent): Multi-step OpenJarvis ReAct / Tool-Calling Orchestrator."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable, Mapping
from zoneinfo import ZoneInfo

from llm.client import LLMClient
from maahi.openjarvis.engine import MaahiEngine
from maahi.openjarvis.focus import ScalpFocusManager
from maahi.openjarvis.learning import MaahiTraceLogger
from maahi.openjarvis.memory import MaahiMemoryStore
from maahi.openjarvis.spec import MaahiSpec
from maahi.openjarvis.tools import MaahiToolRegistry

IST = ZoneInfo("Asia/Kolkata")

_SAFE_NEGATION_RE = re.compile(
    r"(?i)\b(?:no actionable trade(?: right now)?(?: \(wait\))?|not actionable|0 actionable|zero actionable|"
    r"no trade|no trades|do not trade|don't trade|do not buy|don't buy|do not short|don't short|"
    r"do not sell|don't sell|never buy|never short|never sell|avoid (?:buying|shorting|selling|trading)|"
    r"short_success|no_trade|no_directional_signal)\b"
)
_HALLUCINATED_CALL_RE = re.compile(
    r"(?i)\b(?:buy|short|sell|go long|go short|enter now|take (?:a |the |this )?trade|"
    r"strong buy|strong sell|actionable|target\s*[₹:]|stop[\s-]*loss\s*[₹:]|sl\s*[₹:])\b"
)

_REASON_SPOKEN_MAP: dict[str, str] = {
    "MARKET_CLOSED": "market closed",
    "STALE_FEED": "stale feed",
    "MISSING_L5_DEPTH": "missing five level order book depth",
    "INVALID_LTP": "missing price data",
    "OPEN_CHOP_0915_0920": "opening chop window",
    "MIDDAY_CHOP_1130_1330": "midday chop window",
    "CLOSE_CHOP_1500_1530": "closing square off window",
    "OUTSIDE_SESSION_WINDOW": "outside trading hours",
    "KILL_SWITCH_ACTIVE": "kill switch active",
    "RMS_DAILY_LOSS_OR_HALT": "risk limit halt",
    "VIX_BLOCK": "elevated volatility block",
    "MISSING_SPREAD": "missing spread data",
    "NO_DIRECTIONAL_SIGNAL": "no edge confirmation",
    "NO_POSITIVE_NET_EXPECTANCY": "insufficient net expectancy",
    "MISSING_META_PROB": "missing confidence score",
    "NO_LIVE_DATA": "no live data",
}


def _humanize_reason(code: str) -> str:
    up = str(code or "").strip().upper()
    if up in _REASON_SPOKEN_MAP:
        return _REASON_SPOKEN_MAP[up]
    if up.startswith("SPREAD_") and "GT_25" in up:
        return "spread wider than 25 basis points"
    return str(code or "").replace("_", " ").lower().strip()


def _clean_spoken_text(raw: str, *, max_chars: int = 240) -> str:
    """Strip markdown, pipes, dashes, underscores, JSON dumps, and raw symbols for clean TTS."""
    txt = str(raw or "")
    # Remove fenced code blocks and inline JSON objects
    txt = re.sub(r"```[\s\S]*?```", " ", txt)
    txt = re.sub(r"\{[^{}]{0,400}\}", " ", txt)
    # Markdown links [text](url) -> text
    txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", txt)
    # Remove markdown formatting characters and underscores
    txt = txt.replace("**", "").replace("__", "").replace("`", "")
    txt = txt.replace("*", "").replace("#", "").replace("_", " ")
    # Natural currency / percent words
    txt = txt.replace("₹", "rupees ").replace("%", " percent")
    # Remove decorative symbols/emojis often emitted in cards
    txt = re.sub(r"[📡⚡🛡️✅🔒⚠️👍👎✕✓]+", " ", txt)
    # Replace structural separators with natural pauses
    txt = re.sub(r"\s*[|•]\s*", ", ", txt)
    txt = re.sub(r"\s*[—–]\s*", ", ", txt)
    txt = re.sub(r"\s*/\s*", " ", txt)
    txt = txt.replace("\n", ". ")
    # Collapse repeated punctuation and whitespace
    txt = re.sub(r"([,.])\s*([,.])+", r"\1", txt)
    txt = re.sub(r"\s+([,.])", r"\1", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ,.-")
    if len(txt) > max_chars:
        cut = txt[:max_chars]
        dot = max(cut.rfind("."), cut.rfind(","))
        txt = (cut[:dot] if dot > 60 else cut.rsplit(" ", 1)[0]).strip(" ,") + "."
    elif txt and txt[-1] not in ".!?":
        txt += "."
    return txt


def _build_spoken_summary(
    tool_results: list[dict[str, Any]],
    reply_text: str,
    *,
    pending_action: dict[str, Any] | None = None,
) -> str:
    """Return 1-2 crisp, natural-speech English sentences with zero markdown/pipes/dashes."""
    if pending_action is not None:
        act = str(pending_action.get("action") or "requested action").replace("_", " ").lower()
        return _clean_spoken_text(
            f"Confirmation required for {act}. Please review the action card and click confirm or cancel."
        )

    if tool_results:
        first = tool_results[0]
        tool = str(first.get("tool") or "")
        if tool == "scan_scalping_opportunities" and first.get("ok"):
            scanned = int(first.get("total_scanned") or 0)
            act_cnt = int(first.get("actionable_count") or 0)
            fresh = str(first.get("freshness") or "").upper()
            scope = "live" if fresh == "LIVE" else ("last session" if fresh == "MARKET_CLOSED" else "stale")
            reasons = [_humanize_reason(r) for r in (first.get("block_reasons") or [])[:2]]
            if act_cnt == 0:
                reason_phrase = f" due to {' and '.join(reasons)}" if reasons else ""
                return _clean_spoken_text(
                    f"Scanned {scanned} {scope} symbols. Zero actionable scalping setups right now; all top candidates are on wait{reason_phrase}."
                )
            return _clean_spoken_text(
                f"Scanned {scanned} {scope} symbols. Found {act_cnt} actionable setup candidate. Please check the table for exact gate details."
            )
        if tool == "get_microstructure_symbol" and first.get("ok"):
            sym = str(first.get("symbol") or "symbol")
            ltp = first.get("ltp")
            fresh = str(first.get("freshness") or "unknown").replace("_", " ").lower()
            return _clean_spoken_text(
                f"{sym} last price is {ltp} rupees, with data status {fresh}. Check the microstructure card for depth levels."
            )
        if tool == "get_paper_arena_status" and first.get("ok"):
            ch = first.get("champion") or {}
            challs = len(first.get("challengers") or [])
            name = str(ch.get("display_name") or "Old Guard")
            trades = int(ch.get("trades_completed") or 0)
            paused = "paused" if first.get("arena_paused") else "active"
            return _clean_spoken_text(
                f"Paper Arena is {paused}. Champion {name} has {trades} completed trades with {challs} of 3 challengers active."
            )
        if tool == "get_ceo_brief" and first.get("ok"):
            facts = first.get("facts") or {}
            sf = facts.get("safety") or {}
            rd = facts.get("alpha_rd") or {}
            return _clean_spoken_text(
                f"CEO brief ready in paper mode with live broker locked and holdout sealed. Weekly queue has {rd.get('weekly_used', 0)} of {rd.get('weekly_cap', 10)} slots used."
            )
        if tool == "get_research_and_queue_status" and first.get("ok"):
            vq = first.get("variant_queue") or {}
            p2 = first.get("phase2_health") or {}
            st = "paused" if vq.get("queue_paused") else "active"
            return _clean_spoken_text(
                f"Variant queue is {st} with {vq.get('weekly_used', 0)} of {vq.get('weekly_cap', 10)} weekly slots used. Phase 2 backtest status is {str(p2.get('status') or 'unknown').lower()}."
            )
        if tool == "get_risk_and_rms_status" and first.get("ok"):
            sf = first.get("safety") or {}
            pos = int(first.get("open_positions") or 0)
            ks = "active" if (first.get("guardrails") or {}).get("kill_switch_active") else "inactive"
            return _clean_spoken_text(
                f"Paper mode is active with holdout {str(sf.get('holdout_status') or 'sealed').lower()}. There are {pos} open positions and the kill switch is {ks}."
            )
        if tool == "get_system_health_and_services" and first.get("ok"):
            obs = "active" if first.get("observation_active") else "inactive"
            lob = first.get("lob") or {}
            mem = first.get("memory") or {}
            d5 = lob.get("depth5_pct")
            ram = mem.get("ram_used_pct")
            return _clean_spoken_text(
                f"Observation feed is {obs} with five level depth at {d5 if d5 is not None else 'unknown'} percent. System RAM usage is {ram if ram is not None else 'unknown'} percent."
            )

    # Fallback: take first two clean sentences of reply text
    cleaned = _clean_spoken_text(reply_text, max_chars=240)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    if len(sentences) > 2:
        return " ".join(sentences[:2])
    return cleaned


def _enforce_consistency_guard(
    reply_text: str,
    tool_results: list[dict[str, Any]],
    fallback_text: str,
) -> tuple[str, bool]:
    """Fail-closed post-synthesis guard: never allow trade calls when actionable_count == 0."""
    scalp_results = [r for r in tool_results if r.get("tool") == "scan_scalping_opportunities" and r.get("ok")]
    if not scalp_results:
        return reply_text, False
    for sr in scalp_results:
        if int(sr.get("actionable_count") or 0) == 0:
            upper = reply_text.upper()
            if "NO ACTIONABLE TRADE" not in upper:
                return fallback_text, True
            scrubbed = _SAFE_NEGATION_RE.sub(" ", reply_text)
            if _HALLUCINATED_CALL_RE.search(scrubbed):
                return fallback_text, True
    return reply_text, False


def _build_grounded_fallback_text(query: str, tool_results: list[dict[str, Any]]) -> str:
    if not tool_results:
        return "Maahi OpenJarvis Command Center ready (PAPER MODE, Live Broker LOCKED, Holdout SEALED)."
    parts: list[str] = []
    for res in tool_results:
        tool = str(res.get("tool") or "")
        if res.get("requires_confirmation"):
            spec = res.get("action_spec") or {}
            parts.append(f"⚠️ Confirmation required: {spec.get('title', tool)} — {spec.get('summary', '')}")
            continue
        if not res.get("ok", False):
            parts.append(f"• {tool}: ERROR — {res.get('error') or res.get('summary')}")
            continue
        if tool == "scan_scalping_opportunities":
            opps = res.get("opportunities") or []
            act_cnt = int(res.get("actionable_count") or 0)
            reasons = list(res.get("block_reasons") or [])
            lines: list[str] = []
            if act_cnt == 0:
                lines.append("NO ACTIONABLE TRADE RIGHT NOW (WAIT)")
            else:
                lines.append(
                    f"Scalping Scan ({res.get('freshness')}, source={res.get('data_source')}, "
                    f"actionable={act_cnt}/{res.get('total_scanned', 0)}):"
                )
            lines.append(
                f"• Status: {res.get('freshness')} | source={res.get('data_source')} | "
                f"actionable={act_cnt}/{res.get('total_scanned', 0)}"
            )
            if reasons:
                lines.append(f"• Block reasons: {', '.join(reasons)}")
            if res.get("advisory_warning"):
                lines.append(f"• {res['advisory_warning']}")
            for o in opps[:5]:
                vw = f"{o['vwap_dist_pct']:+.2f}%" if o.get("vwap_dist_pct") is not None else "n/a"
                sp = f"{o['spread_bps']:.1f}bps" if o.get("spread_bps") is not None else "n/a"
                lines.append(
                    f"• {o['symbol']}: ₹{o['ltp']} | VWAP {vw} | OFI {o.get('ofi_l1_l5')} | "
                    f"Imb {o.get('bid_ask_imbalance')} | Spr {sp} | D{o.get('depth_count', 0)} → {o.get('verdict_detail') or o.get('verdict')}"
                )
            parts.append("\n".join(lines))
        elif tool == "get_microstructure_symbol":
            parts.append(
                f"{res['symbol']} Microstructure ({res.get('freshness')}, {res.get('data_source')}):\n"
                f"• LTP ₹{res.get('ltp')} | VWAP ₹{res.get('vwap')} | POC ₹{res.get('poc')} "
                f"(VA ₹{res.get('val')}–₹{res.get('vah')})\n"
                f"• CVD {res.get('cvd')} | Imbalance {res.get('imbalance_ratio')}x | Depth {res.get('depth_levels')}L"
            )
        elif tool == "get_ceo_brief":
            parts.append(str(res.get("brief_text") or res.get("summary") or ""))
        elif tool == "get_paper_arena_status":
            ch = res.get("champion") or {}
            challs = res.get("challengers") or []
            ct = res.get("coin_toss") or {}
            sr = res.get("shadow_retained")
            lines = [
                f"Paper Arena ({'PAUSED' if res.get('arena_paused') else 'ACTIVE'}, {res.get('market_status')}):",
                f"• Champion: {ch.get('display_name', 'Old Guard')} ({float(ch.get('expectancy_r') or 0.0):+.2f}R, {ch.get('trades_completed', 0)} trades, DD {ch.get('drawdown_pct', 0)}%)",
                f"• Challengers: {len(challs)}/{res.get('max_active_challengers', 3)} | Coin Toss: {float(ct.get('expectancy_r') or 0.0):+.2f}R",
            ]
            if sr:
                lines.append(f"• Shadow Retained: {sr.get('display_name')} until {str(sr.get('shadow_retention_until') or '')[:10]}")
            parts.append("\n".join(lines))
        elif tool == "get_research_and_queue_status":
            vq = res.get("variant_queue") or {}
            memo = res.get("latest_rd_memo") or {}
            p2 = res.get("phase2_health") or {}
            p4 = res.get("phase4_v2_summary") or {}
            best = p4.get("best_playbook") or {}
            p12 = res.get("phase12_backtest_status") or "NO BACKTEST RUN"
            lines = [
                f"Alpha R&D & Queue ({'PAUSED' if vq.get('queue_paused') else 'ACTIVE'}):",
                f"• Weekly Quota: {vq.get('weekly_used', 0)}/{vq.get('weekly_cap', 10)} | Pending: {vq.get('pending_count', 0)} | Completed: {vq.get('completed_count', 0)}",
                f"• Phase 2 Health: {p2.get('status', 'UNKNOWN')} ({p2.get('reason', 'n/a')})",
            ]
            if best:
                lines.append(
                    f"• Best Phase 4 v2 Dev: {best.get('playbook_id')} "
                    f"({float(best.get('net_exp_bps') or 0.0):+.2f} bps, PF={float(best.get('profit_factor') or 0.0):.2f}, {best.get('decision')})"
                )
            if memo.get("date_ist"):
                lines.append(f"• Latest R&D Memo ({memo.get('date_ist')}): {str(memo.get('diagnosis') or '')[:180]}")
            if p12 == "NO BACKTEST RUN":
                lines.append("• Phase 12 Event-Driven Gate: NO BACKTEST RUN (artifacts/phase12*.json not recorded).")
            parts.append("\n".join(lines))
        elif tool == "get_risk_and_rms_status":
            sf = res.get("safety") or {}
            gr = res.get("guardrails") or {}
            parts.append(
                f"Risk & RMS: {sf.get('mode_label', 'PAPER MODE')} | LiveBroker={sf.get('live_broker_enabled')} | "
                f"Holdout={sf.get('holdout_status')} | OpenPos={res.get('open_positions', 0)} | "
                f"KillSwitch={'ACTIVE' if gr.get('kill_switch_active') else 'INACTIVE'} | "
                f"L2 Cert={res.get('l2_cert_progress')}"
            )
        elif tool == "get_system_health_and_services":
            lob = res.get("lob") or {}
            mem = res.get("memory") or {}
            ports = res.get("ports") or {}
            svc_bits = [f"{s.get('label')}: {s.get('active_state')}" for s in (res.get("services") or [])]
            parts.append(
                "System Health:\n• " + " | ".join(svc_bits) + "\n"
                f"• Ports: :8766={'UP' if ports.get('desktop_8766') else 'DOWN'}, :8767={'UP' if ports.get('monitor_ui_8767') else 'DOWN'}\n"
                f"• LOB Parquet: {lob.get('latest_file_count', 0)} files ({lob.get('latest_date') or 'none'}, depth>=5: {lob.get('depth5_pct')}%)\n"
                f"• RAM: {mem.get('ram_used_mb', 'n/a')}/{mem.get('ram_total_mb', 'n/a')} MB ({mem.get('ram_used_pct', 'n/a')}%) | Swap: {mem.get('swap_used_mb', 0)} MB"
            )
        else:
            parts.append(str(res.get("summary") or tool))
    return "\n\n".join(p for p in parts if p)


class MaahiOrchestratorAgent:
    """OpenJarvis 5-Primitive Orchestrator Agent (ReAct max_steps=4 + Confirmation Gate)."""

    def __init__(
        self,
        spec: MaahiSpec | None = None,
        *,
        llm_client: LLMClient | None = None,
        llm_timeout_sec: float = 10.0,
        live_snapshot_provider: Callable[[], dict[str, Any]] | None = None,
        scalping_manager_provider: Callable[[], Any] | None = None,
        microstructure_registry_provider: Callable[[], Any] | None = None,
        arena_provider: Callable[[], Any] | None = None,
        variant_queue_provider: Callable[[], Any] | None = None,
        scalping_predictor_provider: Callable[[], Any] | None = None,
        now_ist_provider: Callable[[], datetime] | None = None,
        max_scalps_per_day: int | None = None,
    ) -> None:
        self.spec = spec or MaahiSpec.default()
        self.memory = MaahiMemoryStore(self.spec.tools_memory.memory_db_path)
        self.focus = ScalpFocusManager(
            self.spec.tools_memory.memory_db_path,
            max_scalps_per_day=max_scalps_per_day,
        )
        self.learning = MaahiTraceLogger(self.spec.learning.trace_log_path)
        self.engine = MaahiEngine(self.spec, llm_client=llm_client, llm_timeout_sec=llm_timeout_sec)
        self.tools = MaahiToolRegistry(
            self.spec,
            live_snapshot_provider=live_snapshot_provider,
            scalping_manager_provider=scalping_manager_provider,
            microstructure_registry_provider=microstructure_registry_provider,
            arena_provider=arena_provider,
            variant_queue_provider=variant_queue_provider,
            scalping_predictor_provider=scalping_predictor_provider,
            now_ist_provider=now_ist_provider,
        )
        self._last_alert_opportunities: list[dict[str, Any]] = []

    def _run_read_tools_parallel(
        self,
        calls: list[dict[str, Any]],
        *,
        conversation_id: str,
    ) -> list[dict[str, Any]]:
        if len(calls) == 1:
            c = calls[0]
            res = self.tools.execute(c["name"], c.get("args"))
            self.memory.log_tool_trace(
                tool_name=c["name"],
                args=c.get("args"),
                status=str(res.get("status") or "OK"),
                latency_ms=float(res.get("latency_ms") or 0.0),
                summary=str(res.get("summary") or ""),
                conversation_id=conversation_id,
                confirmed=False,
            )
            return [res]

        max_w = max(1, min(self.spec.engine.max_parallel_tools, len(calls)))
        with ThreadPoolExecutor(max_workers=max_w) as pool:
            futs = [(c, pool.submit(self.tools.execute, c["name"], c.get("args"))) for c in calls]
            results: list[dict[str, Any]] = []
            for c, fut in futs:
                res = fut.result()
                self.memory.log_tool_trace(
                    tool_name=c["name"],
                    args=c.get("args"),
                    status=str(res.get("status") or "OK"),
                    latency_ms=float(res.get("latency_ms") or 0.0),
                    summary=str(res.get("summary") or ""),
                    conversation_id=conversation_id,
                    confirmed=False,
                )
                results.append(res)
        return results

    def handle_command(
        self,
        message: str,
        *,
        conversation_id: str = "conv_default",
        deep: bool = False,
        offline: bool = False,
    ) -> dict[str, Any]:
        t0 = time.perf_counter()
        query = str(message or "").strip()
        ts_ist = datetime.now(IST).isoformat()
        if not query:
            return {
                "conversation_id": conversation_id,
                "reply": "Please enter a command or type `/` to browse slash commands.",
                "text": "Please enter a command or type `/` to browse slash commands.",
                "spoken_summary": "Please enter a command or type slash to browse available commands.",
                "mode": "offline_fallback",
                "model": "deterministic-router",
                "tool_traces": [],
                "cards": [],
                "pending_action": None,
                "sources": [],
                "as_of": ts_ist,
                "timestamp_ist": ts_ist,
            }

        tool_schemas = self.tools.list_tools()
        plan = self.engine.plan_tools(query, tool_schemas, deep=deep, offline=offline)

        # Direct Active Trade Focus Mode intents (record operator's manual trade state; zero broker orders).
        if plan.intent == "FOCUS_TAKE":
            parsed: dict[str, Any] = {}
            try:
                parsed = json.loads(plan.direct_reply or "{}")
            except Exception:
                parsed = {}
            lead = self._latest_alert_candidate(symbol=parsed.get("symbol"))
            sym = parsed.get("symbol") or (lead.get("symbol") if lead else None)
            side = parsed.get("side") or (lead.get("signal") if lead else None) or "BUY"
            entry = parsed.get("entry_price")
            if entry is None and lead:
                entry = lead.get("entry_price") or lead.get("ltp")
            if not sym or entry is None or float(entry) <= 0:
                reply_text = (
                    "Could not lock Focus Mode yet — no active alerted symbol/price found. "
                    "Say e.g. `I took RELIANCE BUY at 1220` or click `✅ I Took This Scalp` on a live setup."
                )
                spoken_summary = _clean_spoken_text("Could not lock focus mode. Please specify symbol, side, and entry price.")
                ts_now = datetime.now(IST).isoformat()
                return {
                    "conversation_id": conversation_id,
                    "intent": "FOCUS_TAKE",
                    "reply": reply_text,
                    "text": reply_text,
                    "spoken_summary": spoken_summary,
                    "mode": "deterministic_direct",
                    "model": "deterministic-router",
                    "fallback_used": False,
                    "tool_traces": [],
                    "cards": [],
                    "pending_action": None,
                    "sources": ["scalp_focus"],
                    "as_of": ts_now,
                    "timestamp_ist": ts_now,
                }
            res = self.lock_focus_trade(
                symbol=str(sym),
                side=str(side),
                entry_price=float(entry),
                hard_sl=lead.get("hard_sl") if lead and str(lead.get("symbol")).upper() == str(sym).upper() else None,
                target_price=lead.get("target_price") if lead and str(lead.get("symbol")).upper() == str(sym).upper() else None,
            )
            if res.get("ok"):
                tr = res["active_trade"]
                reply_text = (
                    f"Focus locked on {tr['symbol']} {tr['side']} at ₹{tr['entry_price']:.2f}. "
                    f"All other scalp alerts muted. Watching your SL ₹{tr['hard_sl']:.2f} and Target ₹{tr['target_price']:.2f}. "
                    f"(Sniper quota: {res['scalps_taken_today']}/{res['max_scalps_per_day']})"
                )
                spoken_summary = _clean_spoken_text(
                    f"Focus locked on {tr['symbol']} {tr['side']} at rupees {tr['entry_price']:.2f}. "
                    f"All other scalp alerts muted. Watching your stop loss {tr['hard_sl']:.2f} and target {tr['target_price']:.2f}."
                )
                cards = [{"type": "focus_trade_card", "title": f"FOCUS LOCKED: {tr['symbol']} {tr['side']}", "active_trade": tr, "scalps_taken_today": res["scalps_taken_today"], "max_scalps_per_day": res["max_scalps_per_day"]}]
            else:
                reply_text = str(res.get("error") or "Unable to lock Focus Mode.")
                spoken_summary = _clean_spoken_text(reply_text)
                cards = []
            ts_now = datetime.now(IST).isoformat()
            self.memory.record_turn(conversation_id, "user", query, mode="deterministic_direct", model="deterministic-router", timestamp_ist=ts_ist)
            self.memory.record_turn(conversation_id, "assistant", reply_text, mode="deterministic_direct", model="deterministic-router", cards=cards, timestamp_ist=ts_now)
            return {
                "conversation_id": conversation_id,
                "intent": "FOCUS_TAKE",
                "reply": reply_text,
                "text": reply_text,
                "spoken_summary": spoken_summary,
                "mode": "deterministic_direct",
                "model": "deterministic-router",
                "fallback_used": False,
                "focus_status": res,
                "tool_traces": [{"tool": "lock_focus_trade", "status": "OK" if res.get("ok") else "ERROR", "latency_ms": 1.0, "summary": reply_text}],
                "cards": cards,
                "pending_action": None,
                "sources": ["scalp_focus"],
                "as_of": ts_now,
                "timestamp_ist": ts_now,
            }

        if plan.intent == "FOCUS_EXIT":
            parsed = {}
            try:
                parsed = json.loads(plan.direct_reply or "{}")
            except Exception:
                parsed = {}
            res = self.exit_focus_trade(exit_price=parsed.get("exit_price"), reason="CHAT_EXIT")
            if res.get("ok"):
                ct = res["closed_trade"]
                pnl_part = f" Realized {ct['realized_pnl_bps']:+.1f} bps." if ct.get("realized_pnl_bps") is not None else ""
                next_part = "Daily sniper cap reached; done for the day." if res.get("sniper_cap_reached") else f"Returning to Sniper Scan ({res['scalps_taken_today']}/{res['max_scalps_per_day']})."
                reply_text = f"Focus released on {ct['symbol']} {ct['side']}.{pnl_part} {next_part}"
            else:
                reply_text = str(res.get("error") or "No active scalp trade locked.")
            spoken_summary = _clean_spoken_text(reply_text)
            ts_now = datetime.now(IST).isoformat()
            self.memory.record_turn(conversation_id, "user", query, mode="deterministic_direct", model="deterministic-router", timestamp_ist=ts_ist)
            self.memory.record_turn(conversation_id, "assistant", reply_text, mode="deterministic_direct", model="deterministic-router", timestamp_ist=ts_now)
            return {
                "conversation_id": conversation_id,
                "intent": "FOCUS_EXIT",
                "reply": reply_text,
                "text": reply_text,
                "spoken_summary": spoken_summary,
                "mode": "deterministic_direct",
                "model": "deterministic-router",
                "fallback_used": False,
                "focus_status": res,
                "tool_traces": [{"tool": "exit_focus_trade", "status": "OK" if res.get("ok") else "ERROR", "latency_ms": 1.0, "summary": reply_text}],
                "cards": [],
                "pending_action": None,
                "sources": ["scalp_focus"],
                "as_of": ts_now,
                "timestamp_ist": ts_now,
            }

        all_results: list[dict[str, Any]] = []
        tool_traces: list[dict[str, Any]] = []
        cards: list[dict[str, Any]] = []
        pending_action: dict[str, Any] | None = None
        steps_used = 1

        if plan.tool_calls:
            # Separate confirmation-gated control tools from immediate read tools
            control_calls = []
            read_calls = []
            for c in plan.tool_calls[: self.spec.agent.max_steps]:
                tdef = self.tools.get(c["name"])
                if tdef and tdef.requires_confirmation:
                    # Force confirmed=False on initial orchestrator invocation!
                    args = dict(c.get("args") or {})
                    args["confirmed"] = False
                    control_calls.append({"name": c["name"], "args": args})
                elif tdef is not None:
                    read_calls.append(c)

            if read_calls:
                read_res = self._run_read_tools_parallel(read_calls, conversation_id=conversation_id)
                all_results.extend(read_res)
                for r in read_res:
                    tool_traces.append({
                        "tool": r.get("tool"),
                        "status": r.get("status"),
                        "latency_ms": r.get("latency_ms"),
                        "summary": r.get("summary"),
                    })
                    if isinstance(r.get("card"), dict):
                        cards.append(r["card"])
                    if r.get("tool") == "scan_scalping_opportunities" and r.get("ok"):
                        act_rows = [row for row in (r.get("opportunities") or []) if str(row.get("verdict") or "") == "ACTIONABLE"]
                        if act_rows:
                            self._last_alert_opportunities = act_rows
                            try:
                                self.memory.set_preference("last_scalp_alert", act_rows[0])
                            except Exception:
                                pass

            if control_calls:
                cc = control_calls[0]
                cres = self.tools.execute(cc["name"], cc.get("args"))
                all_results.append(cres)
                self.memory.log_tool_trace(
                    tool_name=cc["name"],
                    args=cc.get("args"),
                    status="CONFIRM_REQUIRED" if cres.get("requires_confirmation") else str(cres.get("status")),
                    latency_ms=float(cres.get("latency_ms") or 0.0),
                    summary=str(cres.get("summary") or ""),
                    conversation_id=conversation_id,
                    confirmed=False,
                )
                tool_traces.append({
                    "tool": cres.get("tool"),
                    "status": "CONFIRM_REQUIRED" if cres.get("requires_confirmation") else cres.get("status"),
                    "latency_ms": cres.get("latency_ms"),
                    "summary": cres.get("summary"),
                })
                if cres.get("requires_confirmation") and isinstance(cres.get("action_spec"), dict):
                    aspec = cres["action_spec"]
                    pending_action = self.memory.create_pending_action(
                        tool_name=aspec["tool_name"],
                        action=aspec["action"],
                        payload=aspec["payload"],
                        title=aspec["title"],
                        summary=aspec["summary"],
                        severity=aspec.get("severity", "WARNING"),
                        ttl_sec=self.spec.tools_memory.pending_action_ttl_sec,
                    )
                    cards.append({
                        "type": "confirmation_card",
                        "title": pending_action["title"],
                        "summary": pending_action["summary"],
                        "severity": pending_action["severity"],
                        "pending_action": pending_action,
                    })

        # Synthesize concise trader-grade reply
        guard_triggered = False
        if plan.direct_reply and not all_results:
            reply_text = plan.direct_reply
            mode, model, fallback_used, llm_err = plan.mode, plan.model, plan.fallback_used, plan.llm_error
        elif pending_action is not None:
            reply_text = _build_grounded_fallback_text(query, all_results)
            mode, model, fallback_used, llm_err = plan.mode, plan.model, plan.fallback_used, plan.llm_error
        else:
            fallback_text = _build_grounded_fallback_text(query, all_results)
            # Only pass offline=True when explicitly requested or LLM client unavailable;
            # deterministic_direct planning still synthesizes fast via gemini-3.5-flash-lite with 10s cap!
            reply_text, mode, model, fallback_used, llm_err = self.engine.synthesize_reply(
                query,
                all_results,
                fallback_text=fallback_text,
                deep=deep,
                offline=(offline or bool(plan.llm_error)),
            )
            if plan.llm_error and not llm_err:
                llm_err = plan.llm_error
            # Post-synthesis fail-closed consistency guard against hallucinated BUY/SHORT calls
            reply_text, guard_triggered = _enforce_consistency_guard(reply_text, all_results, fallback_text)
            if guard_triggered:
                fallback_used = True
                llm_err = llm_err or "CONSISTENCY_GUARD_REPLACED"
            # Enforce honest Phase 12 label verbatim even when the LLM paraphrases.
            for r in all_results:
                if (
                    r.get("tool") == "get_research_and_queue_status"
                    and r.get("phase12_backtest_status") == "NO BACKTEST RUN"
                    and "NO BACKTEST RUN" not in reply_text
                    and "backtest" in query.lower()
                ):
                    reply_text = f"{reply_text}\n• Phase 12 Event-Driven Gate: NO BACKTEST RUN (artifacts/phase12*.json not recorded)."
                    break

        total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        sources = [str(t["tool"]) for t in tool_traces] if tool_traces else ["maahi_openjarvis"]
        spoken_summary = _build_spoken_summary(all_results, reply_text, pending_action=pending_action)

        # Persist conversation turns & interaction trace
        self.memory.record_turn(conversation_id, "user", query, mode=mode, model=model, timestamp_ist=ts_ist)
        self.memory.record_turn(
            conversation_id,
            "assistant",
            reply_text,
            mode=mode,
            model=model,
            tool_traces=tool_traces,
            cards=cards,
            timestamp_ist=datetime.now(IST).isoformat(),
        )
        trace_rec = self.learning.log_interaction(
            conversation_id=conversation_id,
            query=query,
            intent=plan.intent,
            mode=mode,
            model=model,
            tools_called=tool_traces,
            total_latency_ms=total_ms,
            fallback_used=fallback_used,
            llm_error=llm_err,
            pending_action_token=pending_action["token"] if pending_action else None,
            steps=steps_used,
        )

        return {
            "conversation_id": conversation_id,
            "trace_id": trace_rec["trace_id"],
            "intent": plan.intent,
            "reply": reply_text,
            "text": reply_text,
            "spoken_summary": spoken_summary,
            "mode": mode,
            "model": model,
            "fallback_used": fallback_used,
            "consistency_guard_triggered": guard_triggered,
            "tool_traces": tool_traces,
            "cards": cards,
            "pending_action": pending_action,
            "latency_ms": total_ms,
            "sources": sources,
            "as_of": ts_ist,
            "timestamp_ist": ts_ist,
        }

    def confirm_pending_action(
        self,
        token: str,
        *,
        confirmed: bool = True,
        actor: str = "owner",
    ) -> dict[str, Any]:
        pa = self.memory.get_pending_action(token)
        if pa is None:
            return {"ok": False, "error": f"Unknown action token: {token!r}", "status_code": 404}
        if pa["status"] != "PENDING":
            return {"ok": False, "error": f"Action token already finalized with status {pa['status']}.", "status_code": 409}

        expires_dt = datetime.fromisoformat(pa["expires_at_ist"])
        if datetime.now(IST) > expires_dt:
            self.memory.finalize_pending_action(token, status="EXPIRED", result={"reason": "TTL_EXPIRED"})
            return {"ok": False, "error": "Action token expired. Please re-issue the command.", "status_code": 410}

        if not confirmed:
            self.memory.finalize_pending_action(token, status="CANCELLED", result={"actor": actor})
            self.memory.log_tool_trace(
                tool_name=pa["tool_name"],
                args=pa["payload"],
                status="CANCELLED",
                latency_ms=0.0,
                summary=f"Cancelled by {actor}: {pa['title']}",
                confirmed=False,
                actor=actor,
            )
            return {
                "ok": True,
                "status": "CANCELLED",
                "token": token,
                "reply": f"Cancelled: {pa['title']}. No system state was modified.",
                "timestamp_ist": datetime.now(IST).isoformat(),
            }

        exec_args = dict(pa["payload"])
        exec_args["confirmed"] = True
        res = self.tools.execute(pa["tool_name"], exec_args)
        final_status = "EXECUTED" if res.get("ok") else "FAILED"
        self.memory.finalize_pending_action(token, status=final_status, result=res)
        self.memory.log_tool_trace(
            tool_name=pa["tool_name"],
            args=exec_args,
            status=final_status,
            latency_ms=float(res.get("latency_ms") or 0.0),
            summary=str(res.get("summary") or res.get("error") or final_status),
            confirmed=True,
            actor=actor,
        )
        return {
            "ok": bool(res.get("ok")),
            "status": final_status,
            "token": token,
            "result": res,
            "reply": str(res.get("summary") or res.get("error") or final_status),
            "system_truth": self.build_system_truth(),
            "timestamp_ist": datetime.now(IST).isoformat(),
        }

    def _latest_alert_candidate(self, *, symbol: str | None = None) -> dict[str, Any] | None:
        sym_u = str(symbol).strip().upper() if symbol else None
        if self._last_alert_opportunities:
            if sym_u:
                hit = next((o for o in self._last_alert_opportunities if str(o.get("symbol") or "").upper() == sym_u), None)
                if hit:
                    return hit
            else:
                return self._last_alert_opportunities[0]
        try:
            saved = self.memory.get_preferences().get("last_scalp_alert")
            if isinstance(saved, dict):
                if not sym_u or str(saved.get("symbol") or "").upper() == sym_u:
                    return saved
        except Exception:
            pass
        return None

    def lock_focus_trade(
        self,
        *,
        symbol: str,
        side: str,
        entry_price: float,
        hard_sl: float | None = None,
        target_price: float | None = None,
        qty: int = 1,
    ) -> dict[str, Any]:
        now_ist = self.tools._now_ist_provider().astimezone(IST)
        res = self.focus.lock_active_trade(
            symbol=symbol,
            side=side,
            entry_price=entry_price,
            hard_sl=hard_sl,
            target_price=target_price,
            qty=qty,
            now_ist=now_ist,
        )
        self.memory.log_tool_trace(
            tool_name="lock_focus_trade",
            args={"symbol": symbol, "side": side, "entry_price": entry_price, "hard_sl": hard_sl, "target_price": target_price, "qty": qty},
            status="OK" if res.get("ok") else "ERROR",
            latency_ms=1.0,
            summary=f"Focus locked on {symbol} {side} @ {entry_price}" if res.get("ok") else str(res.get("error")),
            confirmed=True,
            actor="owner",
        )
        return res

    def move_focus_sl_breakeven(self) -> dict[str, Any]:
        now_ist = self.tools._now_ist_provider().astimezone(IST)
        res = self.focus.move_sl_to_breakeven(now_ist=now_ist)
        self.memory.log_tool_trace(
            tool_name="move_focus_sl_breakeven",
            args={},
            status="OK" if res.get("ok") else "ERROR",
            latency_ms=1.0,
            summary="Moved active scalp SL to breakeven" if res.get("ok") else str(res.get("error")),
            confirmed=True,
            actor="owner",
        )
        return res

    def exit_focus_trade(self, *, exit_price: float | None = None, reason: str = "MANUAL_EXIT") -> dict[str, Any]:
        now_ist = self.tools._now_ist_provider().astimezone(IST)
        if exit_price is None:
            active = self.focus.get_active_trade()
            if active:
                try:
                    msnap = self.tools._get_micro_registry().get_snapshot(active["symbol"])
                    ltp = float((msnap.get("metrics") or {}).get("ltp") or 0.0)
                    if ltp > 0:
                        exit_price = ltp
                except Exception:
                    pass
        res = self.focus.release_active_trade(exit_price=exit_price, reason=reason, now_ist=now_ist)
        self.memory.log_tool_trace(
            tool_name="exit_focus_trade",
            args={"exit_price": exit_price, "reason": reason},
            status="OK" if res.get("ok") else "ERROR",
            latency_ms=1.0,
            summary=f"Exited focus trade ({reason})" if res.get("ok") else str(res.get("error")),
            confirmed=True,
            actor="owner",
        )
        return res

    def build_scalp_alert(self) -> dict[str, Any]:
        """Lightweight, zero-LLM deterministic alert check (< 50ms): FOCUS_MODE / DAILY_CAP_REACHED / SNIPER_SCAN."""
        now_ist = self.tools._now_ist_provider().astimezone(IST)
        focus_status = self.focus.get_daily_status(now_ist)

        # 1) FOCUS_MODE: STOP scanning other symbols; monitor ONLY the locked active trade.
        if focus_status["active_trade"] is not None:
            active = focus_status["active_trade"]
            live_ltp: float | None = None
            live_ofi: float | None = None
            live_vwap: float | None = None
            try:
                msnap = self.tools._get_micro_registry().get_snapshot(active["symbol"])
                m = msnap.get("metrics") or {}
                raw_ltp = float(m.get("ltp") or 0.0)
                if raw_ltp > 0:
                    live_ltp = raw_ltp
                raw_ofi = m.get("ofi_l1_l5")
                if raw_ofi is None:
                    raw_ofi = m.get("candle_delta")
                if raw_ofi is not None:
                    live_ofi = float(raw_ofi)
                raw_vwap = float(m.get("vwap") or 0.0)
                if raw_vwap > 0:
                    live_vwap = raw_vwap
            except Exception:
                pass
            eval_trade = self.focus.evaluate_active_trade_tick(
                live_ltp=live_ltp,
                live_ofi=live_ofi,
                live_vwap=live_vwap,
                now_ist=now_ist,
            )
            raw_focus_spoken = (eval_trade or {}).get("focus_spoken_alert") or ""
            focus_spoken = _clean_spoken_text(raw_focus_spoken, max_chars=220) if raw_focus_spoken else ""
            if eval_trade is not None:
                eval_trade["focus_spoken_alert"] = focus_spoken
            return {
                "mode": "FOCUS_MODE",
                "has_opportunity": False,
                "actionable_count": 0,
                "alert_id": "",
                "opportunities": [],
                "spoken_alert": "",
                "active_trade": eval_trade,
                "focus_spoken_alert": focus_spoken,
                "scalps_taken_today": focus_status["scalps_taken_today"],
                "max_scalps_per_day": focus_status["max_scalps_per_day"],
                "sniper_cap_reached": focus_status["sniper_cap_reached"],
                "strategy_v2_certified": False,
                "timestamp_ist": now_ist.isoformat(),
            }

        # 2) DAILY_CAP_REACHED: Sniper quota exhausted for the day; suppress all new alerts.
        if focus_status["sniper_cap_reached"]:
            return {
                "mode": "DAILY_CAP_REACHED",
                "has_opportunity": False,
                "actionable_count": 0,
                "alert_id": "",
                "opportunities": [],
                "spoken_alert": "",
                "active_trade": None,
                "focus_spoken_alert": "",
                "scalps_taken_today": focus_status["scalps_taken_today"],
                "max_scalps_per_day": focus_status["max_scalps_per_day"],
                "sniper_cap_reached": True,
                "strategy_v2_certified": False,
                "timestamp_ist": now_ist.isoformat(),
            }

        # 3) SNIPER_SCAN: Normal fail-closed in-memory scan.
        scan = self.tools.execute(
            "scan_scalping_opportunities",
            {"top_k": 5, "fast_in_memory_only": True},
        )
        all_opps = list(scan.get("opportunities") or [])
        actionable = [r for r in all_opps if str(r.get("verdict") or "") == "ACTIONABLE"]
        certified = bool(scan.get("strategy_v2_certified", False))

        if not actionable:
            return {
                "mode": "SNIPER_SCAN",
                "has_opportunity": False,
                "actionable_count": 0,
                "alert_id": "",
                "opportunities": [],
                "spoken_alert": "",
                "active_trade": None,
                "focus_spoken_alert": "",
                "scalps_taken_today": focus_status["scalps_taken_today"],
                "max_scalps_per_day": focus_status["max_scalps_per_day"],
                "sniper_cap_reached": False,
                "strategy_v2_certified": certified,
                "timestamp_ist": now_ist.isoformat(),
            }

        self._last_alert_opportunities = actionable
        try:
            self.memory.set_preference("last_scalp_alert", actionable[0])
        except Exception:
            pass

        # Deterministic alert_id = hash of sorted (symbol, side) + 5-min IST bucket
        bucket = int(now_ist.timestamp() // 300)
        pairs = ",".join(
            sorted(f"{str(r.get('symbol') or '').upper()}:{str(r.get('signal') or '').upper()}" for r in actionable)
        )
        alert_id = hashlib.sha256(f"{bucket}:{pairs}".encode("utf-8")).hexdigest()[:16]

        lead = actionable[0]
        lead_sym = str(lead.get("symbol") or "SYMBOL").upper()
        lead_side = str(lead.get("signal") or "BUY").upper()
        lead_ltp = float(lead.get("ltp") or 0.0)
        if len(actionable) == 1:
            raw_alert = f"Scalp found! Scalp found! {lead_sym} {lead_side} at rupees {lead_ltp:.2f}."
        else:
            extra = len(actionable) - 1
            raw_alert = (
                f"Scalp found! Scalp found! {lead_sym} {lead_side} at rupees {lead_ltp:.2f}, "
                f"plus {extra} more setup."
            )
        spoken_alert = _clean_spoken_text(raw_alert, max_chars=220)
        return {
            "mode": "SNIPER_SCAN",
            "has_opportunity": True,
            "actionable_count": len(actionable),
            "alert_id": alert_id,
            "opportunities": actionable,
            "spoken_alert": spoken_alert,
            "active_trade": None,
            "focus_spoken_alert": "",
            "scalps_taken_today": focus_status["scalps_taken_today"],
            "max_scalps_per_day": focus_status["max_scalps_per_day"],
            "sniper_cap_reached": False,
            "strategy_v2_certified": certified,
            "timestamp_ist": now_ist.isoformat(),
        }

    def build_system_truth(self) -> dict[str, Any]:
        health = self.tools.execute("get_system_health_and_services", {})
        arena = self.tools.execute("get_paper_arena_status", {})
        risk = self.tools.execute("get_risk_and_rms_status", {})
        rq = self.tools.execute("get_research_and_queue_status", {})
        llm_usage = self.engine.llm_client.usage_snapshot()

        champ = arena.get("champion") or {}
        challs = arena.get("challengers") or []
        vq = rq.get("variant_queue") or {}
        p4 = rq.get("phase4_v2_summary") or {}
        p2 = rq.get("phase2_health") or {}
        memo = rq.get("latest_rd_memo") or {}

        engine_mode = (
            "GEMINI"
            if (self.engine.llm_client.config.gemini_api_key and not llm_usage.get("daily_exhausted"))
            else "OFFLINE"
        )
        return {
            "timestamp_ist": datetime.now(IST).isoformat(),
            "safety": health.get("safety") or risk.get("safety") or {},
            "engine": {
                "name": "OPENJARVIS",
                "mode": engine_mode,
                "fast_model": self.spec.intelligence.fast_model,
                "deep_model": self.spec.intelligence.deep_model,
                "calls_today": llm_usage.get("calls_today", 0),
                "daily_cap": llm_usage.get("daily_cap", 40),
                "daily_exhausted": llm_usage.get("daily_exhausted", False),
            },
            "services": health.get("services") or [],
            "ports": health.get("ports") or {},
            "observation_active": bool(health.get("observation_active")),
            "lob": health.get("lob") or {},
            "memory": health.get("memory") or {},
            "arena": {
                "paused": bool(arena.get("arena_paused")),
                "market_status": arena.get("market_status"),
                "champion_name": champ.get("display_name", "Old Guard"),
                "champion_expectancy_r": champ.get("expectancy_r", 0.0),
                "champion_net_pnl_inr": champ.get("net_pnl_inr", 0.0),
                "champion_trades": champ.get("trades_completed", 0),
                "challenger_count": len(challs),
                "max_challengers": arena.get("max_active_challengers", 3),
                "ready_to_replace": sum(1 for c in challs if c.get("status_badge") == "READY_TO_REPLACE"),
            },
            "risk": {
                "rms_utilization": risk.get("rms_utilization") or {},
                "kill_switch_active": bool((risk.get("guardrails") or {}).get("kill_switch_active")),
                "open_positions": risk.get("open_positions", 0),
                "india_vix": risk.get("india_vix"),
                "l2_cert_progress": risk.get("l2_cert_progress", "0 / 20"),
            },
            "queue": {
                "weekly_used": int(vq.get("weekly_used", 0)),
                "weekly_cap": int(vq.get("weekly_cap", 10)),
                "pending_count": int(vq.get("pending_count", 0)),
                "queue_paused": bool(vq.get("queue_paused", False)),
            },
            "focus": self.focus.get_daily_status(self.tools._now_ist_provider().astimezone(IST)),
            "artifacts": {
                "phase4_v2": p4,
                "phase2_health": p2,
                "latest_rd_memo": memo,
            },
            "recent_tool_traces": self.memory.list_tool_traces(limit=15),
        }


_DEFAULT_AGENT_LOCK = threading.Lock()
_DEFAULT_AGENTS: dict[str, MaahiOrchestratorAgent] = {}


def build_default_maahi_agent(*, snapshot_path: Path | None = None, live_snapshot_provider: Callable[[], dict[str, Any]] | None = None) -> MaahiOrchestratorAgent:
    key = str(snapshot_path or "default")
    with _DEFAULT_AGENT_LOCK:
        existing = _DEFAULT_AGENTS.get(key)
        if existing is not None:
            if live_snapshot_provider is not None:
                existing.tools._live_snapshot_provider = live_snapshot_provider
            return existing
        spec = MaahiSpec.default(snapshot_path=snapshot_path)
        agent = MaahiOrchestratorAgent(spec, live_snapshot_provider=live_snapshot_provider)
        _DEFAULT_AGENTS[key] = agent
        return agent
