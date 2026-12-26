"""Department 5: Maahi CEO Executive Briefing Desk (5-minute cached, offline-safe).

Aggregates live facts from:
- PaperArena.get_arena_snapshot()
- BoundedVariantQueue (weekly_used / 10)
- latest_phase2_health.json & phase4_nifty50_v2_dev_summary.json
- .stock_bot_runtime/alpha_rd/latest_rd_memo.json
- 20-session L2 paper certification tracker

Generates a concise, strictly grounded 5-bullet CEO briefing using ``MAAHI_MODEL``
(``gemini-3.5-flash-lite`` by default) with a 5-minute TTL cache and instant
deterministic offline fallback.
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import threading
import time
from typing import Any, Mapping
from zoneinfo import ZoneInfo

from engine.paper_certification import DEFAULT_PAPER_CERT_PATH, get_paper_certification_status
from llm.client import LLMClient, redact_secrets
from paper.arena import DEFAULT_ARENA_DB_PATH, PaperArena
from research.hypothesis.store import DEFAULT_HYPOTHESIS_STORE_PATH, HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue, DEFAULT_VARIANT_QUEUE_PATH

IST = ZoneInfo("Asia/Kolkata")
CACHE_TTL_SEC = 300.0  # 5-minute cache protects free-tier RPM

_CEO_BRIEF_TRIGGERS: tuple[str, ...] = (
    "daily report",
    "ceo brief",
    "executive brief",
    "what did you test",
    "best strategy",
    "overnight report",
    "r&d report",
    "rd report",
    "morning brief",
)


def is_ceo_brief_query(message: str) -> bool:
    """Return True when a Maahi chat message asks for the grounded CEO executive briefing."""
    msg = " ".join(str(message or "").lower().split())
    if not msg:
        return False
    if msg in {"status", "report", "brief", "summary", "desk status"}:
        return True
    return any(tok in msg for tok in _CEO_BRIEF_TRIGGERS)


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _build_deterministic_bullets(facts: Mapping[str, Any]) -> list[str]:
    safety = facts["safety"]
    floor = facts["paper_floor"]
    rd = facts["alpha_rd"]
    alerts = facts["alerts"]
    action = facts["action_needed"]

    b1 = (
        f"Desk Status & Safety Locks: {'PAPER MODE' if safety['paper_trading'] else 'LIVE'} | "
        f"Live Broker={str(safety['live_broker_enabled']).lower()} | "
        f"Holdout Vault={'LOCKED' if safety['holdout_untouched'] else 'CONSUMED'} | "
        f"L2 Certification={safety['l2_cert_progress']}."
    )
    champ = floor.get("champion") or {}
    ch_names = [
        f"{c['display_name']} ({c['status_badge']}, {c['expectancy_r']:+.2f}R, {c['trades_completed']}/100)"
        for c in floor.get("challengers", [])
    ]
    ct = floor.get("coin_toss") or {}
    b2 = (
        f"Paper Trading Floor: Champion={champ.get('display_name', 'Old Guard')} "
        f"({float(champ.get('expectancy_r') or 0.0):+.2f}R, {champ.get('trades_completed', 0)} trades) | "
        f"Challengers={'; '.join(ch_names) if ch_names else 'none'} | "
        f"Coin Toss={float(ct.get('expectancy_r') or 0.0):+.2f}R."
    )
    b3 = (
        f"Overnight Alpha R&D Report: Queue {rd['weekly_used']}/{rd['weekly_cap']} used this week "
        f"| Best Dev v2={rd.get('best_v2_playbook', 'none')} "
        f"| Last R&D Memo ({rd.get('memo_date', 'none')}): {rd.get('memo_diagnosis', 'No R&D memo yet.')}"
    )
    b4 = (
        f"Key Bottlenecks / Alerts: {alerts['count']} recent event(s); "
        f"Suspended={alerts['suspended_count']}; "
        f"Top issue={alerts['top_issue']}."
    )
    b5 = f"Action Needed From CEO: {action}."
    return [b1, b2, b3, b4, b5]


class CeoBriefService:
    """5-minute TTL cached CEO Executive Briefing aggregator."""

    def __init__(self, *, cache_ttl_sec: float = CACHE_TTL_SEC) -> None:
        self.cache_ttl_sec = float(cache_ttl_sec)
        self._lock = threading.RLock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def collect_facts(
        self,
        *,
        arena_db_path: Path = DEFAULT_ARENA_DB_PATH,
        variant_queue_path: Path = DEFAULT_VARIANT_QUEUE_PATH,
        hypothesis_store_path: Path = DEFAULT_HYPOTHESIS_STORE_PATH,
        phase2_health_path: Path = Path(".stock_bot_runtime/backtest_health/latest_phase2_health.json"),
        phase4_v2_summary_path: Path = Path(".stock_bot_runtime/backtest_health/phase4_nifty50_v2_dev_summary.json"),
        rd_memo_path: Path = Path(".stock_bot_runtime/alpha_rd/latest_rd_memo.json"),
        paper_cert_path: Path = DEFAULT_PAPER_CERT_PATH,
        holdout_consumed_path: Path = Path("experiments/holdout_consumed.json"),
        arena: PaperArena | None = None,
    ) -> dict[str, Any]:
        arena_inst = arena if arena is not None else PaperArena(arena_db_path)
        snap = arena_inst.get_arena_snapshot()

        hstore = HypothesisStore(hypothesis_store_path)
        q_snap = BoundedVariantQueue(variant_queue_path, hypothesis_store=hstore).status_snapshot()
        p2 = _read_json_safe(phase2_health_path) or {}
        p4_v2 = _read_json_safe(phase4_v2_summary_path) or {}
        memo = _read_json_safe(rd_memo_path) or {}
        cert = get_paper_certification_status(store_path=paper_cert_path).to_dict()

        holdout_untouched = not holdout_consumed_path.exists()
        live_broker_enabled = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower() == "true"
        paper_trading = os.environ.get("PAPER_TRADING", "True").strip().lower() != "false"

        playbooks = p4_v2.get("phase4_playbooks", [])
        best_pb = None
        if playbooks:
            best_pb = max(playbooks, key=lambda x: float(x.get("net_exp_bps") or -9999.0))
        best_v2_label = (
            f"{best_pb.get('playbook_id')} ({float(best_pb.get('net_exp_bps') or 0.0):+.2f} bps, "
            f"PF={float(best_pb.get('profit_factor') or 0.0):.2f}, {best_pb.get('decision')})"
            if best_pb
            else "No Nifty 50 v2 run yet"
        )

        challengers = snap.get("challengers", [])
        ready = [c for c in challengers if c.get("status_badge") == "READY_TO_REPLACE"]
        suspended = [c for c in challengers if c.get("status_badge") == "SUSPENDED"]
        events = snap.get("system_events", [])

        if ready:
            action_needed = f"Review & approve replacement candidate {ready[0]['display_name']} in #quant-monitor"
        elif suspended:
            action_needed = f"Inspect suspended challenger {suspended[0]['display_name']}: {suspended[0]['reason']}"
        elif int(cert.get("clean_sessions", 0)) < 20:
            action_needed = f"Continue live L2 capture toward 20 clean sessions ({cert.get('progress_label', '0 / 20')})"
        else:
            action_needed = "None"

        top_issue = (
            suspended[0]["reason"]
            if suspended
            else (
                str(best_pb.get("reason") or "")[:160]
                if best_pb and best_pb.get("decision") == "REJECTED"
                else (str(events[0].get("detail") or "None")[:160] if events else "None")
            )
        )

        return {
            "safety": {
                "paper_trading": paper_trading,
                "live_broker_enabled": live_broker_enabled,
                "holdout_untouched": holdout_untouched,
                "l2_cert_progress": cert.get("progress_label", "0 / 20"),
                "l2_clean_sessions": int(cert.get("clean_sessions", 0)),
            },
            "paper_floor": {
                "market_status": snap.get("market_status"),
                "data_status": snap.get("data_status"),
                "arena_paused": bool(snap.get("arena_paused", False)),
                "champion": snap.get("champion"),
                "challengers": challengers,
                "coin_toss": snap.get("coin_toss"),
                "shadow_retained": snap.get("shadow_retained"),
                "ready_to_replace_count": len(ready),
            },
            "alpha_rd": {
                "weekly_used": int(q_snap.get("weekly_used", 0)),
                "weekly_cap": int(q_snap.get("weekly_cap", 10)),
                "pending_count": int(q_snap.get("pending_count", 0)),
                "queue_paused": bool(q_snap.get("queue_paused", False)),
                "phase2_latest_reason": p2.get("reason"),
                "best_v2_playbook": best_v2_label,
                "memo_date": memo.get("date_ist"),
                "memo_diagnosis": memo.get("diagnosis"),
                "memo_accepted_count": len(memo.get("accepted_proposals", [])),
                "memo_rejected_count": len(memo.get("rejected_proposals", [])),
                "memo_next_step": memo.get("next_step"),
            },
            "alerts": {
                "count": len(events),
                "suspended_count": len(suspended),
                "top_issue": top_issue or "None",
            },
            "action_needed": action_needed,
        }

    def build_brief(
        self,
        *,
        llm_client: LLMClient | None = None,
        offline: bool = False,
        force_refresh: bool = False,
        arena_db_path: Path = DEFAULT_ARENA_DB_PATH,
        variant_queue_path: Path = DEFAULT_VARIANT_QUEUE_PATH,
        hypothesis_store_path: Path = DEFAULT_HYPOTHESIS_STORE_PATH,
        phase2_health_path: Path = Path(".stock_bot_runtime/backtest_health/latest_phase2_health.json"),
        phase4_v2_summary_path: Path = Path(".stock_bot_runtime/backtest_health/phase4_nifty50_v2_dev_summary.json"),
        rd_memo_path: Path = Path(".stock_bot_runtime/alpha_rd/latest_rd_memo.json"),
        paper_cert_path: Path = DEFAULT_PAPER_CERT_PATH,
        holdout_consumed_path: Path = Path("experiments/holdout_consumed.json"),
        arena: PaperArena | None = None,
    ) -> dict[str, Any]:
        cache_key = f"{arena_db_path}|{variant_queue_path}|{rd_memo_path}|{paper_cert_path}|{int(offline)}"
        now_mono = time.monotonic()
        with self._lock:
            hit = self._cache.get(cache_key)
            if not force_refresh and hit is not None and (now_mono - hit[0]) < self.cache_ttl_sec:
                return {**hit[1], "cached": True}

        facts = self.collect_facts(
            arena_db_path=arena_db_path,
            variant_queue_path=variant_queue_path,
            hypothesis_store_path=hypothesis_store_path,
            phase2_health_path=phase2_health_path,
            phase4_v2_summary_path=phase4_v2_summary_path,
            rd_memo_path=rd_memo_path,
            paper_cert_path=paper_cert_path,
            holdout_consumed_path=holdout_consumed_path,
            arena=arena,
        )
        det_bullets = _build_deterministic_bullets(facts)
        det_text = "\n".join(f"{i + 1}. {b}" for i, b in enumerate(det_bullets))

        client = llm_client or LLMClient()
        sys_inst = (
            "You are Maahi, CEO Briefing Desk for Stock_Bot. Using ONLY the provided JSON facts, "
            "write exactly 5 concise numbered executive bullets covering: "
            "1) Desk Status & Safety Locks, 2) Paper Trading Floor, 3) Overnight Alpha R&D Report, "
            "4) Key Bottlenecks / Alerts, 5) Action Needed From CEO. Never invent numbers or secrets."
        )
        prompt = redact_secrets(
            json.dumps(facts, indent=2, sort_keys=True, default=str),
            extra_literals=client.config.secret_literals,
        )
        llm_resp = client.generate(
            prompt,
            model=client.config.maahi_model,
            system_instruction=sys_inst,
            fallback_text=det_text,
            offline=offline,
        )
        final_text = llm_resp.text.strip() if (llm_resp.ok and llm_resp.text.strip()) else det_text
        result = {
            "generated_at_ist": datetime.now(IST).isoformat(),
            "bullets": det_bullets,
            "brief_text": final_text,
            "facts": facts,
            "llm_provider": llm_resp.provider,
            "llm_model": llm_resp.model,
            "fallback_used": bool(llm_resp.fallback_used),
            "llm_error": llm_resp.error,
            "cached": False,
        }
        with self._lock:
            self._cache[cache_key] = (now_mono, result)
        return result


_GLOBAL_CEO_BRIEF_SERVICE = CeoBriefService()


def build_ceo_brief(**kwargs: Any) -> dict[str, Any]:
    """Convenience wrapper backed by the 5-minute TTL global CEO brief service."""
    return _GLOBAL_CEO_BRIEF_SERVICE.build_brief(**kwargs)
