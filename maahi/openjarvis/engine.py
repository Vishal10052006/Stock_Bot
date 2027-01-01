"""Primitive 1 & 2 (Intelligence & Engine): Model router + deterministic offline fallback."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass
import json
import re
from typing import Any, Mapping

from llm.client import LLMClient, LLMConfig, redact_secrets
from maahi.openjarvis.spec import MaahiSpec

DEFAULT_LLM_TIMEOUT_SEC = 10.0
_DIRECT_DISPATCH_INTENTS = frozenset({
    "SCALPING_SCAN",
    "SYMBOL_MICROSTRUCTURE",
    "CEO_BRIEF",
    "PAPER_ARENA",
    "RESEARCH_QUEUE",
    "RISK_RMS",
    "SYSTEM_HEALTH",
    "KILL_SWITCH",
    "QUEUE_CONTROL",
    "SCALP_HOLD",
    "SCALP_EXIT",
    "FOCUS_TAKE",
    "FOCUS_EXIT",
    "ARENA_APPROVE",
    "ARENA_ROLLBACK",
    "GREETING",
})

_SYMBOL_RE = re.compile(r"\b([A-Z]{2,15}(?:-[A-Z]{1,6})?)\b")
_STOPWORDS = frozenset({
    "CHECK", "SHOW", "GIVE", "TELL", "WHAT", "WHEN", "WHERE", "WHY", "HOW", "ARE", "THE",
    "FOR", "AND", "WITH", "NOW", "LIVE", "TODAY", "STATUS", "REPORT", "BRIEF", "CEO",
    "PAPER", "ARENA", "QUEUE", "RISK", "RMS", "SYSTEM", "HEALTH", "HOLD", "EXIT", "KILL",
    "SWITCH", "PAUSE", "RESUME", "APPROVE", "ROLLBACK", "SCAN", "SCALP", "SCALPING",
    "MARKET", "FEED", "SYMBOL", "DEPTH", "VWAP", "OFI", "CVD", "ALPHA", "BACKTEST",
    "ME", "MY", "ON", "IN", "AT", "TO", "OF", "IS", "IT", "ALL", "OFF", "RUN", "GET",
    "OPEN", "RIGHT", "STALLED", "BOT", "STOCK", "MAAHI", "ORDER", "FLOW", "CHAMPION",
    "CHALLENGER", "PLEASE", "VARIANT", "RESEARCH", "IDEA", "SETUPS", "OPPORTUNITIES",
    "TRIGGER", "ACTIVATE", "FLATTEN", "STOP", "LOCK", "SELL", "BUY", "NIFTY",
})


@dataclass(frozen=True, slots=True)
class ToolPlan:
    intent: str
    tool_calls: list[dict[str, Any]]
    mode: str  # "openjarvis_live" | "offline_fallback"
    model: str
    fallback_used: bool
    direct_reply: str | None = None
    llm_error: str | None = None


def _extract_symbol(text: str) -> str | None:
    # Prefer token immediately following /symbol or "symbol " / "depth " / "microstructure "
    m = re.search(r"(?:/symbol|symbol|microstructure|depth|orderflow|book|for)\s+([A-Za-z][A-Za-z0-9\-]{1,14})\b", text, re.I)
    if m:
        cand = m.group(1).upper()
        if cand not in _STOPWORDS:
            return cand
    for tok in _SYMBOL_RE.findall(text.upper()):
        if tok not in _STOPWORDS and len(tok) >= 2:
            return tok
    return None


def plan_deterministic(query: str) -> ToolPlan:
    """Zero-API deterministic intent & tool router so Maahi never stalls offline."""
    raw = str(query or "").strip()
    low = " ".join(raw.lower().split())
    calls: list[dict[str, Any]] = []
    intent = "GENERAL_STATUS"

    # 1. Explicit slash commands
    if low.startswith("/scalp"):
        parts = raw.split()
        top_k = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 5
        return ToolPlan("SCALPING_SCAN", [{"name": "scan_scalping_opportunities", "args": {"top_k": top_k}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/symbol"):
        parts = raw.split()
        sym = parts[1].upper() if len(parts) > 1 else "RELIANCE"
        return ToolPlan("SYMBOL_MICROSTRUCTURE", [{"name": "get_microstructure_symbol", "args": {"symbol": sym}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/brief"):
        refresh = "refresh" in low
        return ToolPlan("CEO_BRIEF", [{"name": "get_ceo_brief", "args": {"refresh": refresh}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/arena"):
        return ToolPlan("PAPER_ARENA", [{"name": "get_paper_arena_status", "args": {}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/queue"):
        return ToolPlan("RESEARCH_QUEUE", [{"name": "get_research_and_queue_status", "args": {}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/risk"):
        return ToolPlan("RISK_RMS", [{"name": "get_risk_and_rms_status", "args": {}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/health"):
        return ToolPlan("SYSTEM_HEALTH", [{"name": "get_system_health_and_services", "args": {}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/pause"):
        return ToolPlan("QUEUE_CONTROL", [{"name": "control_variant_queue", "args": {"action": "pause", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/resume"):
        return ToolPlan("QUEUE_CONTROL", [{"name": "control_variant_queue", "args": {"action": "resume", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/kill"):
        return ToolPlan("KILL_SWITCH", [{"name": "control_scalping_position", "args": {"action": "kill_switch", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/hold"):
        sym = raw.split()[1].upper() if len(raw.split()) > 1 else None
        return ToolPlan("SCALP_HOLD", [{"name": "control_scalping_position", "args": {"action": "hold", "symbol": sym, "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/exit"):
        sym = raw.split()[1].upper() if len(raw.split()) > 1 else None
        return ToolPlan("SCALP_EXIT", [{"name": "control_scalping_position", "args": {"action": "exit_now", "symbol": sym, "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/approve"):
        parts = raw.split()
        cid = parts[1] if len(parts) > 1 else None
        return ToolPlan("ARENA_APPROVE", [{"name": "control_arena_champion", "args": {"action": "approve", "challenger_id": cid, "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if low.startswith("/rollback"):
        return ToolPlan("ARENA_ROLLBACK", [{"name": "control_arena_champion", "args": {"action": "rollback", "confirmed": False}}], "offline_fallback", "deterministic-router", True)

    # 2. Greetings
    if low in {"hi", "hello", "hey", "namaste", "good morning", "good afternoon", "good evening"}:
        return ToolPlan(
            "GREETING",
            [],
            "offline_fallback",
            "deterministic-router",
            True,
            direct_reply=(
                "Maahi OpenJarvis Command Center ready (PAPER MODE, Live Broker LOCKED, Holdout SEALED). "
                "Try `/scalp`, `/brief`, `/arena`, `/queue`, `/health`, `/risk`, or `/symbol RELIANCE`."
            ),
        )

    # 2b. Active Trade Focus Mode intents (checked before generic control intents)
    if (
        low in {"taken", "took it", "i took it", "i took this scalp", "took this scalp", "took the scalp", "i took the scalp"}
        or re.search(r"\b(?:i\s+)?took\b", low)
    ):
        sym_m = re.search(r"\btook\s+(?:this\s+scalp\s+in\s+|the\s+|a\s+)?([A-Za-z][A-Za-z0-9&\-]{1,14})\b", raw, re.I)
        cand_sym = None
        if sym_m:
            w = sym_m.group(1).upper()
            if w not in {"THIS", "THAT", "THE", "SCALP", "TRADE", "IT", "BUY", "SHORT", "SELL", "LONG"}:
                cand_sym = w
        if cand_sym is None:
            cand_sym = _extract_symbol(raw)
        side_val = None
        if re.search(r"\b(?:short|sell)\b", low):
            side_val = "SHORT"
        elif re.search(r"\b(?:buy|long)\b", low):
            side_val = "BUY"
        px_m = re.search(r"(?:at|@|price|entry)\s*₹?\s*(\d+(?:\.\d+)?)", raw, re.I)
        entry_val = float(px_m.group(1)) if px_m else None
        return ToolPlan(
            "FOCUS_TAKE",
            [],
            "deterministic_direct",
            "deterministic-router",
            False,
            direct_reply=json.dumps({"symbol": cand_sym, "side": side_val, "entry_price": entry_val}),
        )

    if (
        low in {"i exited", "exited", "closed the scalp", "exit focus", "release focus", "closed trade", "i closed", "done with scalp"}
        or any(k in low for k in ("i exited", "closed the scalp", "exit focus", "release focus", "exited the scalp", "exited the trade"))
    ):
        px_m = re.search(r"(?:at|@|price|exit)\s*₹?\s*(\d+(?:\.\d+)?)", raw, re.I)
        exit_val = float(px_m.group(1)) if px_m else None
        return ToolPlan(
            "FOCUS_EXIT",
            [],
            "deterministic_direct",
            "deterministic-router",
            False,
            direct_reply=json.dumps({"exit_price": exit_val}),
        )

    # 3. Confirmation-gated control intents (ALWAYS checked before read intents)
    if any(k in low for k in ("kill switch", "killswitch", "flatten all", "emergency stop")):
        return ToolPlan("KILL_SWITCH", [{"name": "control_scalping_position", "args": {"action": "kill_switch", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if "pause" in low and ("queue" in low or "variant" in low or "r&d" in low or "research" in low):
        return ToolPlan("QUEUE_CONTROL", [{"name": "control_variant_queue", "args": {"action": "pause", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if "resume" in low and ("queue" in low or "variant" in low or "r&d" in low or "research" in low):
        return ToolPlan("QUEUE_CONTROL", [{"name": "control_variant_queue", "args": {"action": "resume", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if "exit now" in low or ("exit" in low and ("position" in low or "trade" in low or "scalp" in low)):
        sym = _extract_symbol(raw)
        return ToolPlan("SCALP_EXIT", [{"name": "control_scalping_position", "args": {"action": "exit_now", "symbol": sym, "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if "hold" in low and ("position" in low or "runner" in low or "trade" in low):
        sym = _extract_symbol(raw)
        return ToolPlan("SCALP_HOLD", [{"name": "control_scalping_position", "args": {"action": "hold", "symbol": sym, "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if "rollback" in low and ("champion" in low or "arena" in low):
        return ToolPlan("ARENA_ROLLBACK", [{"name": "control_arena_champion", "args": {"action": "rollback", "confirmed": False}}], "offline_fallback", "deterministic-router", True)
    if "approve" in low and ("champion" in low or "challenger" in low or "slot-" in low):
        m = re.search(r"(SLOT-[A-Za-z0-9\-_]+)", raw, re.I)
        cid = m.group(1).upper() if m else None
        return ToolPlan("ARENA_APPROVE", [{"name": "control_arena_champion", "args": {"action": "approve", "challenger_id": cid, "confirmed": False}}], "offline_fallback", "deterministic-router", True)

    # 4. Multi-tool read intents
    if any(k in low for k in ("scalp", "opportunit", "setup", "signal", "top pick")):
        calls.append({"name": "scan_scalping_opportunities", "args": {"top_k": 5}})
        intent = "SCALPING_SCAN"
    if any(k in low for k in ("microstructure", "order book", "orderbook", "depth", "dom", "poc", "vah", "val", "cvd", "spoof", "absorption")):
        sym = _extract_symbol(raw) or "RELIANCE"
        calls.append({"name": "get_microstructure_symbol", "args": {"symbol": sym}})
        intent = "SYMBOL_MICROSTRUCTURE"
    if any(k in low for k in ("ceo brief", "executive brief", "daily report", "morning brief", "overnight report")):
        calls.append({"name": "get_ceo_brief", "args": {"refresh": "refresh" in low}})
        intent = "CEO_BRIEF"
    if any(k in low for k in ("arena", "champion", "challenger", "coin toss", "leaderboard")):
        calls.append({"name": "get_paper_arena_status", "args": {}})
        intent = "PAPER_ARENA" if intent == "GENERAL_STATUS" else intent
    if any(k in low for k in ("alpha", "r&d", "rd memo", "queue", "variant", "backtest", "phase 2", "phase 4", "phase2", "phase4", "quota", "accuracy", "report", "gates")):
        calls.append({"name": "get_research_and_queue_status", "args": {}})
        intent = "RESEARCH_QUEUE" if intent == "GENERAL_STATUS" else intent
    if any(k in low for k in ("risk", "rms", "drawdown", "vix", "exposure", "limit", "holdout", "lock", "loss streak")):
        calls.append({"name": "get_risk_and_rms_status", "args": {}})
        intent = "RISK_RMS" if intent == "GENERAL_STATUS" else intent
    if any(k in low for k in ("health", "service", "systemd", "stalled", "market_feed", "feed", "lob", "ram", "swap", "8766", "8767", "fix error", "uptime")):
        calls.append({"name": "get_system_health_and_services", "args": {}})
        intent = "SYSTEM_HEALTH" if intent == "GENERAL_STATUS" else intent

    if not calls:
        sym = _extract_symbol(raw)
        if sym and any(k in low for k in ("price", "ltp", "book", "flow", "buy", "sell", "swing", "analyze", "check")):
            calls.append({"name": "get_microstructure_symbol", "args": {"symbol": sym}})
            intent = "SYMBOL_MICROSTRUCTURE"
        else:
            calls = [
                {"name": "get_ceo_brief", "args": {"refresh": False}},
                {"name": "get_system_health_and_services", "args": {}},
            ]
            intent = "DESK_OVERVIEW"

    # Deduplicate while preserving order
    dedup: list[dict[str, Any]] = []
    seen: set[str] = set()
    for c in calls:
        key = json.dumps(c, sort_keys=True)
        if key not in seen:
            seen.add(key)
            dedup.append(c)
    return ToolPlan(intent=intent, tool_calls=dedup[:4], mode="offline_fallback", model="deterministic-router", fallback_used=True)


class MaahiEngine:
    """OpenJarvis Primitive 1 & 2 Engine wrapping llm/client.py with offline fallback."""

    def __init__(
        self,
        spec: MaahiSpec,
        *,
        llm_client: LLMClient | None = None,
        llm_timeout_sec: float = DEFAULT_LLM_TIMEOUT_SEC,
    ) -> None:
        self.spec = spec
        self.llm_timeout_sec = max(0.5, float(llm_timeout_sec))
        if llm_client is not None:
            self.llm_client = llm_client
        else:
            cfg = LLMConfig.from_env(usage_log_path=spec.engine.usage_log_path)
            self.llm_client = LLMClient(cfg)

    def _select_model(self, *, deep: bool = False) -> tuple[str, str | None]:
        if deep:
            return self.spec.intelligence.deep_model, self.spec.intelligence.deep_thinking_level
        return self.spec.intelligence.fast_model, None

    def plan_tools(
        self,
        query: str,
        tool_schemas: list[dict[str, Any]],
        *,
        deep: bool = False,
        offline: bool = False,
    ) -> ToolPlan:
        det_plan = plan_deterministic(query)
        # Deterministic direct dispatch: zero extra LLM planning round-trip for known commands/queries.
        if query.strip().startswith("/") or det_plan.intent in _DIRECT_DISPATCH_INTENTS:
            return ToolPlan(
                intent=det_plan.intent,
                tool_calls=det_plan.tool_calls,
                mode="deterministic_direct" if not offline else "offline_fallback",
                model="deterministic-router",
                fallback_used=offline,
                direct_reply=det_plan.direct_reply,
            )
        if offline:
            return det_plan

        model, thinking_level = self._select_model(deep=deep)
        schema = {
            "type": "object",
            "properties": {
                "intent": {"type": "string"},
                "tool_calls": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "args": {"type": "object"},
                        },
                        "required": ["name"],
                    },
                },
                "direct_reply": {"type": "string"},
            },
            "required": ["intent", "tool_calls"],
        }
        sys_inst = (
            f"{self.spec.agent.system_instruction}\n"
            "Select 1-3 typed Stock_Bot tools to answer the user's request. "
            "Never execute mutating actions without confirmed=false."
        )
        prompt = redact_secrets(
            json.dumps({"query": query, "available_tools": tool_schemas}, indent=2),
            extra_literals=self.llm_client.config.secret_literals,
        )
        resp = self.llm_client.generate(
            prompt,
            model=model,
            system_instruction=sys_inst,
            json_schema=schema,
            thinking_level=thinking_level,
            fallback_data={
                "intent": det_plan.intent,
                "tool_calls": det_plan.tool_calls,
                "direct_reply": det_plan.direct_reply or "",
            },
            offline=offline,
        )
        if not resp.ok or not isinstance(resp.data, dict):
            return ToolPlan(
                intent=det_plan.intent,
                tool_calls=det_plan.tool_calls,
                mode="offline_fallback",
                model=resp.model or "deterministic-router",
                fallback_used=True,
                direct_reply=det_plan.direct_reply,
                llm_error=resp.error,
            )
        valid_names = {str(s.get("name")) for s in tool_schemas}
        raw_calls = resp.data.get("tool_calls") or []
        chosen: list[dict[str, Any]] = []
        for item in raw_calls[:4]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if name not in valid_names:
                continue
            args = dict(item.get("args") or {}) if isinstance(item.get("args"), Mapping) else {}
            # Hard safety: LLM planner can NEVER set confirmed=True on control tools.
            if "confirmed" in args:
                args["confirmed"] = False
            chosen.append({"name": name, "args": args})
        if not chosen and not str(resp.data.get("direct_reply") or "").strip():
            return det_plan
        return ToolPlan(
            intent=str(resp.data.get("intent") or det_plan.intent),
            tool_calls=chosen,
            mode="openjarvis_live",
            model=resp.model,
            fallback_used=False,
            direct_reply=(str(resp.data.get("direct_reply")).strip() or None) if not chosen else None,
        )

    def synthesize_reply(
        self,
        query: str,
        tool_results: list[dict[str, Any]],
        *,
        fallback_text: str,
        deep: bool = False,
        offline: bool = False,
    ) -> tuple[str, str, str, bool, str | None]:
        if offline or not tool_results:
            return fallback_text, "offline_fallback", "deterministic-router", True, None
        model, thinking_level = self._select_model(deep=deep)
        compact = []
        for r in tool_results:
            c = {k: v for k, v in r.items() if k != "card"}
            compact.append(c)
        prompt = redact_secrets(
            json.dumps({"query": query, "tool_outputs": compact}, default=str)[:9000],
            extra_literals=self.llm_client.config.secret_literals,
        )
        sys_inst = (
            f"{self.spec.agent.system_instruction}\n"
            "STRICT GROUNDING RULES:\n"
            "1. NEVER invent stock prices, targets, stop-losses, R:R ratios, or BUY/SELL/SHORT calls.\n"
            "2. If scan_scalping_opportunities returns actionable_count == 0, you MUST state "
            "'NO ACTIONABLE TRADE RIGHT NOW (WAIT)' and list the exact deterministic block_reasons.\n"
            "3. If strategy_v2_certified == false, include the ADVISORY_ONLY warning verbatim.\n"
            "4. Quote exact numbers and freshness badges (LIVE/MARKET_CLOSED/STALE) from tool_outputs only.\n"
            "5. If a Phase 12 artifact is absent, state 'NO BACKTEST RUN' verbatim.\n"
            "Keep the reply concise (max 8 short lines)."
        )
        # Hard timeout so slow/hung LLM endpoints never freeze "Sending..." in the UI.
        pool = ThreadPoolExecutor(max_workers=1)
        fut = pool.submit(
            self.llm_client.generate,
            prompt,
            model=model,
            system_instruction=sys_inst,
            thinking_level=thinking_level,
            fallback_text=fallback_text,
            offline=offline,
        )
        try:
            resp = fut.result(timeout=self.llm_timeout_sec)
        except FuturesTimeoutError:
            pool.shutdown(wait=False, cancel_futures=True)
            return fallback_text, "offline_fallback", model, True, f"LLM_TIMEOUT_{self.llm_timeout_sec}S"
        except Exception as exc:
            pool.shutdown(wait=False, cancel_futures=True)
            return fallback_text, "offline_fallback", model, True, f"LLM_ERROR:{type(exc).__name__}"
        else:
            pool.shutdown(wait=False)
        if resp.ok and resp.text.strip():
            return resp.text.strip(), "openjarvis_live", resp.model, False, None
        return fallback_text, "offline_fallback", resp.model or "deterministic-router", True, resp.error
