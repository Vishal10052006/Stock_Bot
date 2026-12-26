"""Department 2: Post-Market Autonomous Alpha R&D Agent (Hard-Firewalled).

Hard Firewall Guarantees:
- Read-only access to empirical diagnostics (phase4_nifty50_v2_dev_summary.json,
  latest_phase2_health.json, phase3_feature_gate_report.json, recent trial_ledger.jsonl,
  PaperArena.get_arena_snapshot(), and optional cached arXiv q-fin.TR abstracts).
- Write access STRICTLY restricted to:
  1. ``.stock_bot_runtime/hypotheses/variant_queue.json`` (only via BoundedVariantQueue,
     enforcing ``MAX_WEEKLY_VARIANTS = 10``, ``use_ml=False``, ``holdout_allowed=False``,
     and blocking ``Coin Toss``).
  2. ``.stock_bot_runtime/alpha_rd/`` (lab memos, journal, arXiv cache).
- NEVER touches ``config/edge_gate_rules_v*.json``, ``config/costs/``, ``core/fills.py``,
  ``core/costs.py``, ``engine/rms.py``, ``execution/``, ``paper/arena.py``, or
  ``experiments/holdout_split.json``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import httpx

from llm.client import LLMClient, redact_secrets
from paper.arena import DEFAULT_ARENA_DB_PATH, PaperArena
from research.hypothesis.store import DEFAULT_HYPOTHESIS_STORE_PATH, HypothesisStore
from research.hypothesis.variant_queue import (
    BENCHMARK_STRATEGY_IDS,
    BoundedVariantQueue,
    DEFAULT_VARIANT_QUEUE_PATH,
    MAX_WEEKLY_VARIANTS,
    RULE_TEMPLATE_IDS,
    VariantQueuePolicyError,
    WeeklyQuotaExceededError,
)

logger = logging.getLogger("stock_bot.alpha_rd")
IST = ZoneInfo("Asia/Kolkata")

DEFAULT_ALPHA_RD_DIR = Path(".stock_bot_runtime/alpha_rd")
DEFAULT_PHASE4_V2_SUMMARY_PATH = Path(".stock_bot_runtime/backtest_health/phase4_nifty50_v2_dev_summary.json")
DEFAULT_PHASE2_HEALTH_PATH = Path(".stock_bot_runtime/backtest_health/latest_phase2_health.json")
DEFAULT_PHASE3_REPORT_PATH = Path(".stock_bot_runtime/features/phase3_feature_gate_report.json")
DEFAULT_TRIAL_LEDGER_PATH = Path("experiments/trial_ledger.jsonl")
ARXIV_QFIN_TR_URL = (
    "https://export.arxiv.org/api/query?"
    "search_query=cat:q-fin.TR&sortBy=submittedDate&sortOrder=descending&max_results=5"
)
MAX_PROPOSALS_PER_CYCLE = 2

_ALLOWED_PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "target_reward_risk": (1.0, 3.5),
    "max_holding_minutes": (60.0, 360.0),
    "partial_exit_fraction": (0.25, 1.0),
    "fill_delay_bars": (0.0, 2.0),
    "advisory_max_concurrent_positions": (1.0, 5.0),
    "advisory_position_cap_fraction": (0.05, 0.75),
}

_FORBIDDEN_WRITE_SUBSTRINGS: tuple[str, ...] = (
    "config/edge_gate_rules",
    "config/costs",
    "core/fills.py",
    "core/costs.py",
    "engine/rms.py",
    "execution/",
    "paper/arena.py",
    "experiments/holdout_split.json",
    "experiments/holdout_consumed.json",
)

PROPOSAL_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "diagnosis": {"type": "string"},
        "arxiv_takeaways": {"type": "array", "items": {"type": "string"}},
        "proposals": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "template_id": {"type": "string"},
                    "rationale": {"type": "string"},
                    "falsifiable_expectation": {"type": "string"},
                    "use_ml": {"type": "boolean"},
                    "holdout_allowed": {"type": "boolean"},
                    "params": {
                        "type": "object",
                        "properties": {
                            "target_reward_risk": {"type": "number"},
                            "max_holding_minutes": {"type": "number"},
                            "partial_exit_fraction": {"type": "number"},
                            "fill_delay_bars": {"type": "integer"},
                            "advisory_max_concurrent_positions": {"type": "integer"},
                            "advisory_position_cap_fraction": {"type": "number"},
                        },
                    },
                },
                "required": ["template_id", "rationale", "params"],
            },
        },
        "next_step": {"type": "string"},
    },
    "required": ["diagnosis", "proposals", "next_step"],
}


def assert_firewall_safe_write_path(target: Path, allowed_dirs: Sequence[Path]) -> None:
    """Fail closed if an R&D write path touches any protected repo file or leaves allowed dirs."""
    resolved = target.resolve()
    norm_s = resolved.as_posix()
    for bad in _FORBIDDEN_WRITE_SUBSTRINGS:
        if bad in norm_s:
            raise PermissionError(f"ALPHA_RD_FIREWALL_BLOCK: forbidden path {target}")
    if not any(resolved == ad.resolve() or ad.resolve() in resolved.parents for ad in allowed_dirs):
        raise PermissionError(
            f"ALPHA_RD_FIREWALL_BLOCK: {target} outside allowed dirs {[str(a) for a in allowed_dirs]}"
        )


def _atomic_write_json(path: Path, payload: Mapping[str, Any], *, allowed_dirs: Sequence[Path]) -> None:
    assert_firewall_safe_write_path(path, allowed_dirs)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(dict(payload), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _read_last_jsonl(path: Path, limit: int = 20) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    try:
        lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        for ln in lines[-max(1, int(limit)):]:
            rec = json.loads(ln)
            if isinstance(rec, dict):
                out.append(rec)
    except (OSError, json.JSONDecodeError):
        return []
    return out


def _param_signature(template_id: str, params: Mapping[str, Any]) -> str:
    clean = {}
    for k in sorted(_ALLOWED_PARAM_BOUNDS):
        if k in params and params[k] is not None:
            clean[k] = round(float(params[k]), 4)
    return json.dumps({"template_id": str(template_id).upper(), "params": clean}, sort_keys=True)


def parse_arxiv_atom(xml_text: str, *, max_items: int = 5) -> list[dict[str, str]]:
    """Parse arXiv Atom XML into clean title + abstract entries."""
    papers: list[dict[str, str]] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    for entry in root.findall("a:entry", ns)[:max_items]:
        title = " ".join((entry.findtext("a:title", default="", namespaces=ns) or "").split())
        summary = " ".join((entry.findtext("a:summary", default="", namespaces=ns) or "").split())
        published = (entry.findtext("a:published", default="", namespaces=ns) or "")[:10]
        if title:
            papers.append({"title": title[:200], "abstract": summary[:500], "published": published})
    return papers


def fetch_arxiv_qfin_tr(
    *,
    cache_path: Path,
    allowed_dirs: Sequence[Path],
    enabled: bool = True,
    timeout_sec: float = 5.0,
    http_get: Callable[[str, float], str] | None = None,
) -> list[dict[str, str]]:
    """Fetch top 5 arXiv q-fin.TR titles/abstracts with local cache and offline fallback."""
    cached = _read_json_safe(cache_path)
    today_iso = datetime.now(IST).date().isoformat()
    if cached and cached.get("date_ist") == today_iso and isinstance(cached.get("papers"), list):
        return list(cached["papers"])[:5]

    if not enabled:
        return list(cached.get("papers", []))[:5] if cached else []

    try:
        if http_get is not None:
            xml_text = http_get(ARXIV_QFIN_TR_URL, timeout_sec)
        else:
            with httpx.Client(timeout=timeout_sec, follow_redirects=True) as client:
                r = client.get(ARXIV_QFIN_TR_URL)
                r.raise_for_status()
                xml_text = r.text
        papers = parse_arxiv_atom(xml_text, max_items=5)
        if papers:
            _atomic_write_json(
                cache_path,
                {"date_ist": today_iso, "source": "arxiv:q-fin.TR", "papers": papers},
                allowed_dirs=allowed_dirs,
            )
            return papers
    except Exception as exc:
        logger.info("arXiv q-fin.TR fetch unavailable (using cache/offline): %s", exc)
    return list(cached.get("papers", []))[:5] if cached else []


@dataclass(frozen=True, slots=True)
class AlphaRDAgentPaths:
    rd_dir: Path = DEFAULT_ALPHA_RD_DIR
    variant_queue_path: Path = DEFAULT_VARIANT_QUEUE_PATH
    hypothesis_store_path: Path = DEFAULT_HYPOTHESIS_STORE_PATH
    phase4_v2_summary_path: Path = DEFAULT_PHASE4_V2_SUMMARY_PATH
    phase2_health_path: Path = DEFAULT_PHASE2_HEALTH_PATH
    phase3_report_path: Path = DEFAULT_PHASE3_REPORT_PATH
    trial_ledger_path: Path = DEFAULT_TRIAL_LEDGER_PATH
    arena_db_path: Path = DEFAULT_ARENA_DB_PATH

    @property
    def latest_memo_path(self) -> Path:
        return self.rd_dir / "latest_rd_memo.json"

    @property
    def journal_path(self) -> Path:
        return self.rd_dir / "rd_journal.jsonl"

    @property
    def arxiv_cache_path(self) -> Path:
        return self.rd_dir / "arxiv_cache.json"


class AlphaRDAgent:
    """Post-market quantitative R&D agent proposing strictly bounded non-ML variants."""

    def __init__(
        self,
        *,
        paths: AlphaRDAgentPaths | None = None,
        llm_client: LLMClient | None = None,
        variant_queue: BoundedVariantQueue | None = None,
        arena: PaperArena | None = None,
        arxiv_http_get: Callable[[str, float], str] | None = None,
    ) -> None:
        self.paths = paths or AlphaRDAgentPaths()
        self.llm_client = llm_client or LLMClient()
        self.hstore = HypothesisStore(self.paths.hypothesis_store_path)
        self.variant_queue = variant_queue or BoundedVariantQueue(
            self.paths.variant_queue_path,
            hypothesis_store=self.hstore,
        )
        self.arena = arena
        self._arxiv_http_get = arxiv_http_get
        self._allowed_write_dirs = (
            self.paths.rd_dir,
            self.paths.variant_queue_path.parent,
            self.paths.hypothesis_store_path.parent,
        )

    def collect_anonymized_evidence(
        self,
        *,
        fetch_arxiv: bool = True,
    ) -> dict[str, Any]:
        """Read strictly anonymized, Dev-only diagnostics (zero secrets, zero holdout data)."""
        p4 = _read_json_safe(self.paths.phase4_v2_summary_path) or {}
        p2 = _read_json_safe(self.paths.phase2_health_path) or {}
        p3 = _read_json_safe(self.paths.phase3_report_path) or {}
        trials = _read_last_jsonl(self.paths.trial_ledger_path, limit=20)

        playbooks_digest: list[dict[str, Any]] = []
        for pb in p4.get("phase4_playbooks", []):
            if not isinstance(pb, dict):
                continue
            playbooks_digest.append(
                {
                    "playbook_id": pb.get("playbook_id"),
                    "decision": pb.get("decision"),
                    "oos_trades": pb.get("oos_trades"),
                    "net_exp_bps": pb.get("net_exp_bps"),
                    "expectancy_r": pb.get("expectancy_r"),
                    "profit_factor": pb.get("profit_factor"),
                    "max_drawdown_pct": pb.get("max_drawdown_pct"),
                    "stress_2x_net_bps": pb.get("stress_2x_net_bps"),
                    "max_year_profit_share": pb.get("max_year_profit_share"),
                    "max_stock_profit_share": pb.get("max_stock_profit_share"),
                    "param_perturbation_pass_fraction": pb.get("param_perturbation_pass_fraction"),
                    "beats_coin_toss": pb.get("beats_coin_toss"),
                    "pbo": pb.get("pbo"),
                    "dsr": pb.get("dsr"),
                    "reason": pb.get("reason"),
                }
            )

        feature_digest: list[dict[str, Any]] = []
        for f in p3.get("results", []):
            if isinstance(f, dict) and f.get("status") == "SURVIVED":
                feature_digest.append(
                    {
                        "feature": f.get("feature"),
                        "mean_daily_ic": f.get("mean_daily_ic"),
                        "ic_ir": f.get("ic_ir"),
                        "hit_rate": f.get("hit_rate"),
                    }
                )
        feature_digest.sort(key=lambda x: abs(float(x.get("ic_ir") or 0.0)), reverse=True)

        trial_digest = [
            {
                "hypothesis_id": t.get("hypothesis_id"),
                "strategy_id": t.get("strategy_id"),
                "decision": t.get("decision"),
                "oos_trades": t.get("oos_trades"),
                "net_expectancy_bps": t.get("net_expectancy_bps"),
                "profit_factor": t.get("profit_factor"),
                "expectancy_r": t.get("expectancy_r"),
                "stress_2x_net_expectancy_bps": t.get("stress_2x_net_expectancy_bps"),
                "max_year_profit_share": t.get("max_year_profit_share"),
            }
            for t in trials
        ]

        arena_digest: dict[str, Any] = {"available": False}
        if self.arena is not None or self.paths.arena_db_path.exists():
            try:
                inst = self.arena if self.arena is not None else PaperArena(self.paths.arena_db_path)
                snap = inst.get_arena_snapshot()
                arena_digest = {
                    "available": True,
                    "champion": {
                        "name": (snap.get("champion") or {}).get("display_name"),
                        "expectancy_r": (snap.get("champion") or {}).get("expectancy_r"),
                        "trades": (snap.get("champion") or {}).get("trades_completed"),
                    },
                    "challengers": [
                        {
                            "name": c.get("display_name"),
                            "status_badge": c.get("status_badge"),
                            "expectancy_r": c.get("expectancy_r"),
                            "trades": c.get("trades_completed"),
                        }
                        for c in snap.get("challengers", [])
                    ],
                }
            except Exception:
                arena_digest = {"available": False}

        arxiv = fetch_arxiv_qfin_tr(
            cache_path=self.paths.arxiv_cache_path,
            allowed_dirs=self._allowed_write_dirs,
            enabled=fetch_arxiv,
            http_get=self._arxiv_http_get,
        )

        return {
            "dev_end_date_cap": p4.get("dev_end_date_cap") or p2.get("dev_end_date_cap") or "2026-07-17",
            "rules_version": p4.get("rules_version", "edge_gate_rules_v2"),
            "phase4_v2_playbooks": playbooks_digest,
            "phase3_surviving_features": feature_digest[:10],
            "phase2_latest_reason": p2.get("reason"),
            "recent_trials": trial_digest[-12:],
            "paper_arena": arena_digest,
            "arxiv_qfin_tr": arxiv,
            "allowed_templates": list(RULE_TEMPLATE_IDS),
            "param_bounds": {k: list(v) for k, v in _ALLOWED_PARAM_BOUNDS.items()},
        }

    def _existing_signatures(self) -> set[str]:
        sigs: set[str] = set()
        q_state = self.variant_queue.load()
        for job in q_state.get("jobs", []):
            tid = str(job.get("template_id") or "")
            params = job.get("params") or {}
            if tid and isinstance(params, Mapping):
                sigs.add(_param_signature(tid, params))
        for t in _read_last_jsonl(self.paths.trial_ledger_path, limit=200):
            sid = str(t.get("strategy_id") or "").upper()
            rr = t.get("planned_rr")
            if sid in RULE_TEMPLATE_IDS and rr is not None:
                sigs.add(_param_signature(sid, {"target_reward_risk": float(rr)}))
        return sigs

    def _deterministic_fallback_payload(self, evidence: Mapping[str, Any]) -> dict[str, Any]:
        pbs = evidence.get("phase4_v2_playbooks", [])
        gap = next((p for p in pbs if p.get("playbook_id") == "M1_GAP_AND_GO"), None)
        if gap:
            diag = (
                f"M1_GAP_AND_GO led Nifty 50 v2 Dev (+{gap.get('net_exp_bps')} bps, "
                f"PF={gap.get('profit_factor')}, beats Coin Toss={gap.get('beats_coin_toss')}) "
                f"but failed robustness on max_year_profit_share={gap.get('max_year_profit_share')} "
                f"and 2x slippage={gap.get('stress_2x_net_bps')} bps."
            )
        else:
            diag = "Deterministic offline diagnosis: Phase 4 v2 Dev evaluation awaits positive net expectancy above 2x slippage."
        feats = evidence.get("phase3_surviving_features", [])
        top_feat = feats[0] if feats else None
        if top_feat:
            diag += f" Strongest causal feature: {top_feat['feature']} (ic_ir={top_feat.get('ic_ir')})."

        candidates = [
            {
                "template_id": "M1_GAP_AND_GO",
                "rationale": "Test wider reward-to-risk and shorter holding cutoff to improve PF > 1.30 and 2x slippage cushion.",
                "falsifiable_expectation": "Expect 2x slippage net_bps > 0 and max_year_profit_share < 0.30 on Dev.",
                "use_ml": False,
                "holdout_allowed": False,
                "params": {"target_reward_risk": 2.2, "max_holding_minutes": 240.0, "partial_exit_fraction": 0.5},
            },
            {
                "template_id": "M1_VWAP_MR_RANGE",
                "rationale": "Leverage strong negative IC-IR mean-reversion signal with tighter holding window.",
                "falsifiable_expectation": "Expect PF improvement vs -11.77 bps baseline via faster exit.",
                "use_ml": False,
                "holdout_allowed": False,
                "params": {"target_reward_risk": 1.3, "max_holding_minutes": 120.0},
            },
        ]
        takeaways = [
            f"{p.get('title')} ({p.get('published')})"
            for p in evidence.get("arxiv_qfin_tr", [])[:3]
        ]
        return {
            "diagnosis": diag,
            "arxiv_takeaways": takeaways,
            "proposals": candidates,
            "next_step": "Run post-market Phase 2 scheduler (--process-variant-queue --rules-profile v2) after 16:05 IST.",
        }

    def _validate_proposal(
        self,
        prop: Mapping[str, Any],
        seen_sigs: set[str],
    ) -> tuple[bool, str, dict[str, Any] | None]:
        if bool(prop.get("use_ml", False)):
            return False, "FORBIDDEN_USE_ML", None
        if bool(prop.get("holdout_allowed", False)):
            return False, "FORBIDDEN_HOLDOUT_ALLOWED", None
        if bool(prop.get("is_benchmark_only", False)):
            return False, "FORBIDDEN_BENCHMARK_ONLY", None

        tid_raw = str(prop.get("template_id") or "").strip().upper()
        if tid_raw in BENCHMARK_STRATEGY_IDS or "COIN" in tid_raw and "TOSS" in tid_raw:
            return False, "FORBIDDEN_COIN_TOSS", None
        if tid_raw not in RULE_TEMPLATE_IDS:
            return False, f"UNKNOWN_TEMPLATE:{tid_raw}", None

        raw_params = prop.get("params")
        if not isinstance(raw_params, Mapping) or not raw_params:
            return False, "EMPTY_PARAMS", None

        clean_params: dict[str, Any] = {}
        for k, v in raw_params.items():
            if k not in _ALLOWED_PARAM_BOUNDS:
                return False, f"DISALLOWED_PARAM:{k}", None
            try:
                fv = float(v)
            except (TypeError, ValueError):
                return False, f"NON_NUMERIC_PARAM:{k}", None
            if not math.isfinite(fv):
                return False, f"NON_FINITE_PARAM:{k}", None
            lo, hi = _ALLOWED_PARAM_BOUNDS[k]
            if fv < lo or fv > hi:
                return False, f"OUT_OF_BOUNDS:{k}={fv} not in [{lo},{hi}]", None
            if k in {"fill_delay_bars", "advisory_max_concurrent_positions"}:
                clean_params[k] = int(round(fv))
            else:
                clean_params[k] = fv

        sig = _param_signature(tid_raw, clean_params)
        if sig in seen_sigs:
            return False, "DUPLICATE_PARAM_SIGNATURE", None
        return True, "OK", {
            "template_id": tid_raw,
            "params": clean_params,
            "signature": sig,
            "rationale": str(prop.get("rationale") or "")[:400],
            "falsifiable_expectation": str(prop.get("falsifiable_expectation") or "")[:300],
        }

    def run_cycle(
        self,
        *,
        now_ist: datetime | None = None,
        offline: bool = False,
        fetch_arxiv: bool = True,
        dry_run: bool = False,
        thinking_level: str = "MEDIUM",
    ) -> dict[str, Any]:
        """Run one disciplined post-market R&D cycle and persist lab memo & journal."""
        ts_ist = (now_ist or datetime.now(IST))
        ts_ist = ts_ist.replace(tzinfo=IST) if ts_ist.tzinfo is None else ts_ist.astimezone(IST)

        evidence = self.collect_anonymized_evidence(fetch_arxiv=fetch_arxiv)
        fallback_data = self._deterministic_fallback_payload(evidence)

        system_prompt = (
            "You are Stock_Bot's quantitative alpha researcher. Diagnose why rule-based NSE intraday "
            "equity strategies failed edge_gate_rules_v2.json (Navia Mar 2026 costs, 2x slippage stress, "
            "max_year_profit_share <= 0.30, PF >= 1.30) using ONLY the supplied anonymized Dev metrics "
            "and arXiv microstructure abstracts. Propose 1 to 2 falsifiable, non-ML (use_ml=false, "
            "holdout_allowed=false) parameter hypotheses strictly on the allowed templates and bounds. "
            "Never propose Coin Toss or ML models. Respond strictly in JSON matching the schema."
        )
        prompt = redact_secrets(
            json.dumps(evidence, indent=2, sort_keys=True),
            extra_literals=self.llm_client.config.secret_literals,
        )

        llm_resp = self.llm_client.generate(
            prompt,
            model=self.llm_client.config.rd_agent_model,
            system_instruction=system_prompt,
            json_schema=PROPOSAL_JSON_SCHEMA,
            thinking_level=thinking_level,
            fallback_text=json.dumps(fallback_data),
            fallback_data=fallback_data,
            offline=offline,
        )
        payload = llm_resp.data if isinstance(llm_resp.data, dict) else fallback_data
        raw_proposals = payload.get("proposals") if isinstance(payload.get("proposals"), list) else []

        seen_sigs = self._existing_signatures()
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []

        for prop in raw_proposals:
            if not isinstance(prop, Mapping):
                rejected.append({"proposal": str(prop)[:120], "reason": "NOT_A_DICT"})
                continue
            ok, reason, clean = self._validate_proposal(prop, seen_sigs)
            if not ok or clean is None:
                rejected.append({"template_id": prop.get("template_id"), "reason": reason})
                continue
            if len(accepted) >= MAX_PROPOSALS_PER_CYCLE:
                rejected.append({"template_id": clean["template_id"], "reason": "MAX_PROPOSALS_PER_CYCLE"})
                continue
            if dry_run:
                seen_sigs.add(clean["signature"])
                accepted.append({**clean, "dry_run": True, "queued": False})
                continue
            try:
                job = self.variant_queue.enqueue_variant(
                    clean["template_id"],
                    params=clean["params"],
                    source="auto_queue",
                    use_ml=False,
                    is_benchmark_only=False,
                    holdout_allowed=False,
                    now_ist=ts_ist,
                )
                seen_sigs.add(clean["signature"])
                accepted.append(
                    {
                        "job_id": job["job_id"],
                        "hypothesis_id": job["hypothesis_id"],
                        "display_name": job["display_name"],
                        "template_id": clean["template_id"],
                        "params": clean["params"],
                        "rationale": clean["rationale"],
                        "falsifiable_expectation": clean["falsifiable_expectation"],
                        "queued": True,
                    }
                )
            except (WeeklyQuotaExceededError, VariantQueuePolicyError) as exc:
                rejected.append({"template_id": clean["template_id"], "reason": str(exc)})

        q_snap = self.variant_queue.status_snapshot(now_ist=ts_ist)
        memo: dict[str, Any] = {
            "date_ist": ts_ist.date().isoformat(),
            "generated_at_ist": ts_ist.isoformat(),
            "provider": llm_resp.provider,
            "model": llm_resp.model,
            "fallback_used": bool(llm_resp.fallback_used),
            "llm_error": llm_resp.error,
            "calls_today": llm_resp.calls_today,
            "daily_cap": llm_resp.daily_cap,
            "diagnosis": str(payload.get("diagnosis") or fallback_data["diagnosis"]),
            "arxiv_takeaways": list(payload.get("arxiv_takeaways") or fallback_data["arxiv_takeaways"]),
            "accepted_proposals": accepted,
            "rejected_proposals": rejected,
            "weekly_quota_used": int(q_snap.get("weekly_used", 0)),
            "weekly_quota_cap": int(q_snap.get("weekly_cap", MAX_WEEKLY_VARIANTS)),
            "next_step": str(payload.get("next_step") or fallback_data["next_step"]),
            "dry_run": bool(dry_run),
            "firewall_verified": True,
            "use_ml": False,
            "holdout_untouched": not Path("experiments/holdout_consumed.json").exists(),
        }

        _atomic_write_json(self.paths.latest_memo_path, memo, allowed_dirs=self._allowed_write_dirs)
        assert_firewall_safe_write_path(self.paths.journal_path, self._allowed_write_dirs)
        self.paths.journal_path.parent.mkdir(parents=True, exist_ok=True)
        with self.paths.journal_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(memo, sort_keys=True) + "\n")
        return memo
