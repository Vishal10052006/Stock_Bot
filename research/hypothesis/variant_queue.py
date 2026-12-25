"""Bounded Weekly Strategy Variant Queue & Human Display Aliases (Step 3).

Guarantees:
- Maps internal non-ML strategy/template IDs to clean human-readable display names
  without altering any existing ``HYPO-PHASE4-*`` IDs.
- Enforces strict weekly quota (``MAX_WEEKLY_VARIANTS = 10`` auto-generated variants
  per ISO week ``YYYY-Www`` in ``Asia/Kolkata``). An 11th auto-generated variant in
  the same ISO week fails loudly with ``WEEKLY_QUOTA_EXCEEDED (10/10)``.
- Enforces ``use_ml=False``, ``holdout_allowed=False``, and blocks ``Coin Toss`` /
  ``is_benchmark_only=True`` from promotion queueing.
- Persists queue state atomically (tmp + fsync + replace) with pause/resume control
  and crash-safe ``RUNNING -> INTERRUPTED`` recovery for laptop restarts.
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence
from uuid import uuid4
from zoneinfo import ZoneInfo

from research.hypothesis.store import DEFAULT_HYPOTHESIS_STORE_PATH, HypothesisStore

IST = ZoneInfo("Asia/Kolkata")
MAX_WEEKLY_VARIANTS = 10
DEFAULT_VARIANT_QUEUE_PATH = Path(".stock_bot_runtime/hypotheses/variant_queue.json")

STRATEGY_DISPLAY_NAMES: dict[str, str] = {
    "M1_ORB_WIDE": "Morning Falcon",
    "M1_VWAP_MR_RANGE": "Anchor Pulse",
    "M1_GAP_AND_GO": "Gap Runner",
    "M1_PDH_PDL_SWEEP": "Level Sweep",
    "BaselineStrategy_v1.0": "Old Guard",
    "TrendBreakoutStrategy": "Old Guard",
    "baseline_trend_v1": "Old Guard",
    "BaselineStrategy": "Old Guard",
    "COIN_TOSS": "Coin Toss",
}

DISPLAY_TO_STRATEGY_ID: dict[str, str] = {
    "morning falcon": "M1_ORB_WIDE",
    "anchor pulse": "M1_VWAP_MR_RANGE",
    "gap runner": "M1_GAP_AND_GO",
    "level sweep": "M1_PDH_PDL_SWEEP",
    "old guard": "BaselineStrategy_v1.0",
    "coin toss": "COIN_TOSS",
}

RULE_TEMPLATE_IDS: tuple[str, ...] = (
    "M1_ORB_WIDE",
    "M1_VWAP_MR_RANGE",
    "M1_GAP_AND_GO",
    "M1_PDH_PDL_SWEEP",
)

BENCHMARK_STRATEGY_IDS: frozenset[str] = frozenset(
    {"COIN_TOSS", "COINTOSS", "COIN_TOSS_BENCHMARK"}
)

_TEMPLATE_PARAM_GRIDS: dict[str, tuple[dict[str, Any], ...]] = {
    "M1_ORB_WIDE": (
        {"target_reward_risk": 1.5, "max_holding_minutes": 360.0},
        {"target_reward_risk": 1.8, "max_holding_minutes": 300.0},
        {"target_reward_risk": 2.0, "max_holding_minutes": 240.0},
        {"target_reward_risk": 2.2, "max_holding_minutes": 360.0},
        {"target_reward_risk": 2.5, "max_holding_minutes": 180.0},
        {"target_reward_risk": 1.6, "max_holding_minutes": 180.0},
    ),
    "M1_VWAP_MR_RANGE": (
        {"target_reward_risk": 1.2, "max_holding_minutes": 180.0},
        {"target_reward_risk": 1.5, "max_holding_minutes": 150.0},
        {"target_reward_risk": 1.8, "max_holding_minutes": 120.0},
        {"target_reward_risk": 1.4, "max_holding_minutes": 240.0},
        {"target_reward_risk": 1.6, "max_holding_minutes": 210.0},
    ),
    "M1_GAP_AND_GO": (
        {"target_reward_risk": 1.5, "max_holding_minutes": 360.0},
        {"target_reward_risk": 2.0, "max_holding_minutes": 360.0},
        {"target_reward_risk": 2.5, "max_holding_minutes": 360.0},
        {"target_reward_risk": 3.0, "max_holding_minutes": 300.0},
        {"target_reward_risk": 1.8, "max_holding_minutes": 240.0},
        {"target_reward_risk": 2.2, "max_holding_minutes": 300.0},
    ),
    "M1_PDH_PDL_SWEEP": (
        {"target_reward_risk": 1.5, "max_holding_minutes": 240.0},
        {"target_reward_risk": 1.8, "max_holding_minutes": 180.0},
        {"target_reward_risk": 2.0, "max_holding_minutes": 240.0},
        {"target_reward_risk": 1.3, "max_holding_minutes": 150.0},
        {"target_reward_risk": 1.7, "max_holding_minutes": 300.0},
    ),
}


class WeeklyQuotaExceededError(RuntimeError):
    """Raised when attempting to enqueue/evaluate beyond MAX_WEEKLY_VARIANTS in an ISO week."""


class VariantQueuePolicyError(ValueError):
    """Raised on forbidden queue entries (use_ml=True, Coin Toss, holdout_allowed=True, unknown template)."""


def get_display_name(strategy_id: str, *, version: int | None = None) -> str:
    """Return human-readable strategy display name (with optional ``vN`` suffix)."""
    raw = str(strategy_id).strip()
    base = STRATEGY_DISPLAY_NAMES.get(raw, STRATEGY_DISPLAY_NAMES.get(raw.upper(), raw))
    if version is not None and int(version) >= 2:
        return f"{base} v{int(version)}"
    return base


def resolve_template_id(name_or_id: str) -> str:
    """Normalize internal ID or display alias to canonical strategy/template ID."""
    raw = str(name_or_id).strip()
    if not raw:
        raise VariantQueuePolicyError("template_id must not be empty")
    lower = raw.lower()
    if lower in DISPLAY_TO_STRATEGY_ID:
        return DISPLAY_TO_STRATEGY_ID[lower]
    upper = raw.upper()
    if upper in BENCHMARK_STRATEGY_IDS:
        return "COIN_TOSS"
    for tid in RULE_TEMPLATE_IDS:
        if upper == tid:
            return tid
    if raw in STRATEGY_DISPLAY_NAMES:
        return raw
    return upper


def iso_week_key(now_ist: datetime | None = None) -> str:
    """Return IST ISO week key ``YYYY-Www``."""
    ts = now_ist or datetime.now(IST)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=IST)
    else:
        ts = ts.astimezone(IST)
    iso = ts.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _atomic_write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    tmp.replace(path)


def generate_template_variant_params(template_id: str, version: int) -> dict[str, Any]:
    """Return deterministic rule-based parameter dict for ``template_id`` version ``>= 2``."""
    tid = resolve_template_id(template_id)
    if tid not in _TEMPLATE_PARAM_GRIDS:
        raise VariantQueuePolicyError(f"Template {template_id!r} has no bounded parameter grid")
    grid = _TEMPLATE_PARAM_GRIDS[tid]
    idx = max(0, int(version) - 2) % len(grid)
    params = dict(grid[idx])
    cycle = max(0, int(version) - 2) // len(grid)
    if cycle > 0:
        params["target_reward_risk"] = round(float(params["target_reward_risk"]) + 0.1 * cycle, 2)
    return params


class BoundedVariantQueue:
    """Persistent, crash-safe, weekly-quota-bounded variant queue backed by HypothesisStore."""

    def __init__(
        self,
        queue_path: str | Path = DEFAULT_VARIANT_QUEUE_PATH,
        *,
        hypothesis_store: HypothesisStore | None = None,
        weekly_cap: int = MAX_WEEKLY_VARIANTS,
    ) -> None:
        if int(weekly_cap) < 1:
            raise ValueError("weekly_cap must be >= 1")
        self.path = Path(queue_path)
        self.hypothesis_store = hypothesis_store or HypothesisStore(DEFAULT_HYPOTHESIS_STORE_PATH)
        self.weekly_cap = int(weekly_cap)

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": "1.0.0",
            "weekly_cap": self.weekly_cap,
            "queue_paused": False,
            "next_versions": {tid: 2 for tid in RULE_TEMPLATE_IDS},
            "jobs": [],
        }

    def load(self) -> dict[str, Any]:
        if not self.path.is_file():
            return self._default_state()
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Corrupt variant queue JSON at {self.path}")
        raw.setdefault("schema_version", "1.0.0")
        raw["weekly_cap"] = self.weekly_cap
        raw.setdefault("queue_paused", False)
        raw.setdefault("next_versions", {tid: 2 for tid in RULE_TEMPLATE_IDS})
        raw.setdefault("jobs", [])
        return raw

    def save(self, state: Mapping[str, Any]) -> None:
        _atomic_write_json(self.path, state)

    def weekly_auto_used(self, *, state: Mapping[str, Any] | None = None, now_ist: datetime | None = None) -> int:
        st = state if state is not None else self.load()
        cur_week = iso_week_key(now_ist)
        return sum(
            1
            for job in st.get("jobs", [])
            if str(job.get("source")) == "auto_queue"
            and str(job.get("iso_week")) == cur_week
            and str(job.get("status")) != "REJECTED_QUOTA"
        )

    def is_paused(self) -> bool:
        return bool(self.load().get("queue_paused", False))

    def set_paused(self, paused: bool) -> dict[str, Any]:
        st = self.load()
        st["queue_paused"] = bool(paused)
        self.save(st)
        return self.status_snapshot(state=st)

    def pause(self) -> dict[str, Any]:
        return self.set_paused(True)

    def resume(self) -> dict[str, Any]:
        return self.set_paused(False)

    def enqueue_variant(
        self,
        template_id: str,
        *,
        params: Mapping[str, Any] | None = None,
        source: str = "auto_queue",
        use_ml: bool = False,
        is_benchmark_only: bool = False,
        holdout_allowed: bool = False,
        universe: Sequence[str] = ("PILOT_10",),
        cost_preset: str = "navia_intraday_equity",
        slippage_tier: str = "high",
        experiment_family: str = "variant_queue_v1",
        starting_equity: float = 20_000.0,
        policy_version_prefix: str = "variant_q",
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        """Validate, quota-check, pre-register in HypothesisStore, and enqueue a variant."""
        if use_ml:
            raise VariantQueuePolicyError("use_ml=True is strictly forbidden in BoundedVariantQueue (Phase 5 ML parked).")
        if holdout_allowed:
            raise VariantQueuePolicyError("holdout_allowed=True is strictly forbidden; auto-queue is Development-only.")

        src_norm = str(source).strip().lower()
        if src_norm not in {"auto_queue", "owner_idea"}:
            raise VariantQueuePolicyError(f"Unsupported source={source!r} (expected 'auto_queue' or 'owner_idea')")

        tid = resolve_template_id(template_id)
        if is_benchmark_only or tid in BENCHMARK_STRATEGY_IDS:
            raise VariantQueuePolicyError(
                f"Benchmark-only strategy {tid!r} ('Coin Toss') cannot be queued for promotion."
            )

        allowed_ids = set(RULE_TEMPLATE_IDS) if src_norm == "auto_queue" else (set(RULE_TEMPLATE_IDS) | {"BaselineStrategy_v1.0"})
        if tid not in allowed_ids:
            raise VariantQueuePolicyError(
                f"Strategy {tid!r} is not an allowed rule-based template for source={src_norm!r}. "
                f"Allowed: {sorted(allowed_ids)}"
            )

        now_val = (now_ist or datetime.now(IST))
        if now_val.tzinfo is None:
            now_val = now_val.replace(tzinfo=IST)
        else:
            now_val = now_val.astimezone(IST)
        cur_week = iso_week_key(now_val)

        st = self.load()
        if src_norm == "auto_queue":
            used = self.weekly_auto_used(state=st, now_ist=now_val)
            if used >= self.weekly_cap:
                raise WeeklyQuotaExceededError(
                    f"WEEKLY_QUOTA_EXCEEDED ({used}/{self.weekly_cap}) for ISO week {cur_week}"
                )

        next_vers = dict(st.get("next_versions", {}))
        ver = int(next_vers.get(tid, 2))
        next_vers[tid] = ver + 1
        st["next_versions"] = next_vers

        display_name = get_display_name(tid, version=ver)
        hypo_id = f"HYPO-Q-{tid}-V{ver}"
        eff_params = (
            dict(params)
            if params is not None
            else (generate_template_variant_params(tid, ver) if tid in RULE_TEMPLATE_IDS else {})
        )
        policy_ver = f"{policy_version_prefix}_v{ver}"

        signal_spec: dict[str, Any] = {
            "strategy_id": tid,
            "policy_version": policy_ver,
            "fill_timing_mode": str(eff_params.get("fill_timing_mode", "NEXT_BAR_OPEN")),
            "fill_delay_bars": int(eff_params.get("fill_delay_bars", 0)),
            "target_reward_risk": float(eff_params.get("target_reward_risk", 1.50)),
            "partial_exit_fraction": float(eff_params.get("partial_exit_fraction", 1.0)),
            "max_holding_minutes": float(eff_params.get("max_holding_minutes", 360.0)),
            "starting_equity": float(starting_equity),
            "folds": int(eff_params.get("folds", 5)),
            "train_ratio": float(eff_params.get("train_ratio", 0.50)),
            "allow_internal_gaps": True,
            "use_ml": False,
            "is_benchmark_only": False,
            "holdout_allowed": False,
            "source": src_norm,
            "display_name": display_name,
            "template_id": tid,
            "variant_version": ver,
        }
        if tid in RULE_TEMPLATE_IDS:
            signal_spec["playbook_id"] = tid
        if eff_params.get("advisory_max_concurrent_positions") is not None:
            signal_spec["advisory_max_concurrent_positions"] = int(eff_params["advisory_max_concurrent_positions"])
        if eff_params.get("advisory_position_cap_fraction") is not None:
            signal_spec["advisory_position_cap_fraction"] = float(eff_params["advisory_position_cap_fraction"])

        self.hypothesis_store.register_phase2_hypothesis(
            hypothesis_id=hypo_id,
            title=f"{display_name} ({src_norm}, {cur_week}, Dev-only, use_ml=False)",
            target_symbol=(universe[0] if universe else "PILOT_10"),
            universe=tuple(universe),
            signal_spec=signal_spec,
            cost_preset=cost_preset,
            slippage_tier=slippage_tier,
            experiment_family=experiment_family,
            decision_timestamp=now_val.isoformat(),
        )

        job = {
            "job_id": f"VQ-{uuid4().hex[:10]}",
            "hypothesis_id": hypo_id,
            "template_id": tid,
            "display_name": display_name,
            "version": ver,
            "source": src_norm,
            "iso_week": cur_week,
            "status": "PENDING",
            "use_ml": False,
            "is_benchmark_only": False,
            "holdout_allowed": False,
            "params": eff_params,
            "signal_spec": signal_spec,
            "created_at_ist": now_val.isoformat(),
            "started_at_ist": None,
            "heartbeat_at_ist": None,
            "completed_at_ist": None,
            "attempt_count": 0,
            "trial_id": None,
            "decision": None,
            "reason": None,
            "dataset_sha256": None,
            "max_bar_date": None,
        }
        st["jobs"].append(job)
        self.save(st)
        return dict(job)

    def recover_interrupted_jobs(self, *, now_ist: datetime | None = None) -> list[str]:
        """Convert stale ``RUNNING`` jobs left by a crash/sleep into ``INTERRUPTED``."""
        now_val = (now_ist or datetime.now(IST))
        if now_val.tzinfo is None:
            now_val = now_val.replace(tzinfo=IST)
        else:
            now_val = now_val.astimezone(IST)
        st = self.load()
        recovered: list[str] = []
        for job in st["jobs"]:
            if job.get("status") == "RUNNING":
                job["status"] = "INTERRUPTED"
                job["heartbeat_at_ist"] = now_val.isoformat()
                recovered.append(str(job["job_id"]))
        if recovered:
            self.save(st)
        return recovered

    def next_runnable_job(self) -> dict[str, Any] | None:
        """Return next ``INTERRUPTED`` job (priority resume) or ``PENDING`` job, or None if paused."""
        st = self.load()
        if bool(st.get("queue_paused", False)):
            return None
        for want_status in ("INTERRUPTED", "PENDING"):
            for job in st["jobs"]:
                if job.get("status") == want_status:
                    return dict(job)
        return None

    def mark_running(self, job_id: str, *, now_ist: datetime | None = None) -> dict[str, Any]:
        now_val = (now_ist or datetime.now(IST))
        if now_val.tzinfo is None:
            now_val = now_val.replace(tzinfo=IST)
        else:
            now_val = now_val.astimezone(IST)
        st = self.load()
        for job in st["jobs"]:
            if job.get("job_id") == job_id:
                job["status"] = "RUNNING"
                if not job.get("started_at_ist"):
                    job["started_at_ist"] = now_val.isoformat()
                job["heartbeat_at_ist"] = now_val.isoformat()
                job["attempt_count"] = int(job.get("attempt_count", 0)) + 1
                self.save(st)
                return dict(job)
        raise KeyError(f"Unknown variant queue job_id: {job_id!r}")

    def mark_completed(
        self,
        job_id: str,
        *,
        trial_id: str | None,
        decision: str,
        reason: str,
        dataset_sha256: str | None,
        max_bar_date: str | None,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        now_val = (now_ist or datetime.now(IST))
        if now_val.tzinfo is None:
            now_val = now_val.replace(tzinfo=IST)
        else:
            now_val = now_val.astimezone(IST)
        st = self.load()
        for job in st["jobs"]:
            if job.get("job_id") == job_id:
                job["status"] = "COMPLETED"
                job["completed_at_ist"] = now_val.isoformat()
                job["heartbeat_at_ist"] = now_val.isoformat()
                job["trial_id"] = trial_id
                job["decision"] = decision
                job["reason"] = reason
                job["dataset_sha256"] = dataset_sha256
                job["max_bar_date"] = max_bar_date
                self.save(st)
                return dict(job)
        raise KeyError(f"Unknown variant queue job_id: {job_id!r}")

    def mark_failed(
        self,
        job_id: str,
        *,
        reason: str,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        now_val = (now_ist or datetime.now(IST))
        if now_val.tzinfo is None:
            now_val = now_val.replace(tzinfo=IST)
        else:
            now_val = now_val.astimezone(IST)
        st = self.load()
        for job in st["jobs"]:
            if job.get("job_id") == job_id:
                job["status"] = "FAILED"
                job["completed_at_ist"] = now_val.isoformat()
                job["heartbeat_at_ist"] = now_val.isoformat()
                job["reason"] = reason
                self.save(st)
                return dict(job)
        raise KeyError(f"Unknown variant queue job_id: {job_id!r}")

    def status_snapshot(
        self,
        *,
        state: Mapping[str, Any] | None = None,
        now_ist: datetime | None = None,
    ) -> dict[str, Any]:
        st = state if state is not None else self.load()
        jobs = list(st.get("jobs", []))
        cur_week = iso_week_key(now_ist)
        running = next((j for j in jobs if j.get("status") == "RUNNING"), None)
        pending_cnt = sum(1 for j in jobs if j.get("status") == "PENDING")
        interrupted_cnt = sum(1 for j in jobs if j.get("status") == "INTERRUPTED")
        completed_cnt = sum(1 for j in jobs if j.get("status") == "COMPLETED")
        return {
            "iso_week": cur_week,
            "weekly_used": self.weekly_auto_used(state=st, now_ist=now_ist),
            "weekly_cap": self.weekly_cap,
            "pending_count": pending_cnt,
            "interrupted_count": interrupted_cnt,
            "running_job": dict(running) if running is not None else None,
            "completed_count": completed_cnt,
            "queue_paused": bool(st.get("queue_paused", False)),
            "recent_jobs": [dict(j) for j in jobs[-20:]],
        }
