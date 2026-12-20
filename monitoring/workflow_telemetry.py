"""Read-only workflow node receipt mapping and Backtest Monitor builder."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from monitoring.receipts import EffectiveNodeStatus, ReceiptReader, ReceiptStore


def receipt_to_badge_tone(effective_state: str) -> str:
    if effective_state in ("RUNNING", "SUCCEEDED"):
        return "green"
    if effective_state in ("STALE", "FAILED"):
        return "red"
    return "grey"


def format_receipt_inspector(status: EffectiveNodeStatus) -> dict[str, Any]:
    return {
        "node_id": status.node_id,
        "effective_state": status.effective_state,
        "raw_state": status.raw_state,
        "instrumented": status.instrumented,
        "integrity_ok": status.integrity_ok,
        "run_id": status.run_id,
        "trigger": status.trigger,
        "last_run": status.finished_at or status.started_at,
        "started_at": status.started_at,
        "finished_at": status.finished_at,
        "last_heartbeat": status.last_heartbeat,
        "duration_seconds": status.duration_seconds,
        "expected_every": status.expected_every,
        "inputs_fingerprint": status.inputs_fingerprint,
        "outputs": dict(status.outputs or {}),
        "stage": status.stage,
        "progress": status.progress,
        "reason": status.reason,
        "error": status.error,
    }


def apply_receipt_to_node(
    node: dict[str, Any],
    status: EffectiveNodeStatus,
) -> dict[str, Any]:
    """Enforce proof-of-work receipt status on a workflow node (never green from clock)."""
    tone = receipt_to_badge_tone(status.effective_state)
    node["effective_state"] = status.effective_state
    node["phase_state"] = status.effective_state
    node["badge_tone"] = tone
    node["is_working"] = status.effective_state == "RUNNING"
    node["is_active"] = status.effective_state in ("RUNNING", "SUCCEEDED")
    node["activity_label"] = (
        f"{status.effective_state}"
        if not status.stage
        else f"{status.effective_state} · {status.stage}"
    )
    node["receipt"] = format_receipt_inspector(status)
    return node


def build_instrumented_node(
    *,
    node_id: str,
    title: str,
    time_window: str,
    description: str,
    status: EffectiveNodeStatus,
) -> dict[str, Any]:
    node: dict[str, Any] = {
        "id": node_id,
        "title": title,
        "time_window": time_window,
        "description": description,
        "subparts": [],
    }
    return apply_receipt_to_node(node, status)


def build_backtest_monitor(
    *,
    runtime_dir: str | Path | None = None,
    strategy_id: str = "TrendBreakoutStrategy",
    policy_version: str = "structure_atr_v1.1",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build read-only Backtest Monitor and Edge Gate status payload."""
    reader = ReceiptReader(ReceiptStore(runtime_dir=runtime_dir))
    receipt_status = reader.effective_status("backtest_validation", now=now)

    try:
        from edge_validation.gate import EdgeGate
        from edge_validation.models import GateRules
        from edge_validation.store import EdgeValidationStore
    except ImportError:
        return {
            "implemented": False,
            "status": "NOT_IMPLEMENTED",
            "edge_status": {
                "state": "NOT_IMPLEMENTED",
                "failing_rules": ["edge_validation package not installed"],
            },
            "receipt": format_receipt_inspector(receipt_status),
            "gate_rules_table": [],
            "read_only": True,
        }

    if runtime_dir is None:
        edge_store_dir = None
    else:
        rt_path = Path(runtime_dir)
        edge_store_dir = (
            rt_path
            if (rt_path.name == "edge_validation" or (rt_path / "runs.jsonl").exists())
            else (rt_path / "edge_validation")
        )
    store = EdgeValidationStore(runtime_dir=edge_store_dir)
    rules = GateRules.from_json()
    gate = EdgeGate(store=store, rules=rules)
    edge_status = gate.status(strategy_id=strategy_id, policy_version=policy_version, now=now)
    runs = [
        r
        for r in store.load_runs()
        if r.strategy_id == strategy_id and r.policy_version == policy_version
    ]
    latest = runs[-1] if runs else None
    previous = runs[-2] if len(runs) >= 2 else None

    cache_hit = receipt_status.raw_state == "SKIPPED" and (receipt_status.stage == "cache_hit")
    changed_input = None
    if latest is not None and previous is not None and latest.fingerprint != previous.fingerprint:
        if latest.fill_timing_mode != previous.fill_timing_mode or latest.fill_delay_bars != previous.fill_delay_bars:
            changed_input = "fill_timing"
        elif latest.rules_version != previous.rules_version:
            changed_input = "rules_version"
        elif latest.data_as_of != previous.data_as_of:
            changed_input = "dataset"
        else:
            changed_input = "fingerprint"

    gate_rules_table = [
        {
            "rule": "min_entries",
            "actual": latest.entries if latest else 0,
            "threshold": rules.min_entries,
            "passed": (latest.entries >= rules.min_entries) if latest else False,
        },
        {
            "rule": "min_days",
            "actual": latest.days if latest else 0,
            "threshold": rules.min_days,
            "passed": (latest.days >= rules.min_days) if latest else False,
        },
        {
            "rule": "ci_lower_gt_zero",
            "actual": round(latest.ci_lower, 2) if latest else 0.0,
            "threshold": "> 0.0" if rules.require_ci_lower_gt_zero else "disabled",
            "passed": (latest.ci_lower > 0.0) if (latest and rules.require_ci_lower_gt_zero) else (not rules.require_ci_lower_gt_zero),
        },
        {
            "rule": "positive_fold_fraction",
            "actual": round(latest.positive_fold_fraction, 3) if latest else 0.0,
            "threshold": rules.min_positive_fold_fraction,
            "passed": (latest.positive_fold_fraction >= rules.min_positive_fold_fraction) if latest else False,
        },
        {
            "rule": "beats_null",
            "actual": latest.beats_null if latest else False,
            "threshold": True,
            "passed": bool(latest.beats_null) if latest else False,
        },
    ]

    result_vs_previous = None
    if latest is not None and previous is not None:
        result_vs_previous = {
            "previous_run_id": previous.run_id,
            "net_pnl_delta": round(latest.net_pnl - previous.net_pnl, 2),
            "expectancy_delta": round(
                latest.net_expectancy_per_entry - previous.net_expectancy_per_entry, 2
            ),
            "entries_delta": latest.entries - previous.entries,
        }

    return {
        "implemented": True,
        "read_only": True,
        "trigger": receipt_status.trigger or ("validation_runner" if latest else "none"),
        "strategy_id": strategy_id,
        "policy_version": policy_version,
        "data_window": latest.data_as_of if latest else None,
        "fill_mode": latest.fill_timing_mode if latest else None,
        "fill_delay_bars": latest.fill_delay_bars if latest else None,
        "cost_config_id": "nse_intraday_upstox",
        "slippage_config_id": "nse_intraday_v1",
        "live_stage": receipt_status.stage,
        "cache_hit": cache_hit,
        "changed_fingerprint_input": changed_input,
        "latest_run": {
            "run_id": latest.run_id,
            "fingerprint": latest.fingerprint,
            "entries": latest.entries,
            "days": latest.days,
            "gross_pnl": latest.gross_pnl,
            "total_fees": latest.total_fees,
            "total_slippage": latest.total_slippage,
            "net_pnl": latest.net_pnl,
            "net_expectancy_per_entry": latest.net_expectancy_per_entry,
            "ci_lower": latest.ci_lower,
            "ci_upper": latest.ci_upper,
            "positive_fold_fraction": latest.positive_fold_fraction,
            "null_mean_expectancy": latest.null_mean_expectancy,
            "beats_null": latest.beats_null,
        }
        if latest
        else None,
        "result_vs_previous": result_vs_previous,
        "gate_rules_table": gate_rules_table,
        "edge_status": {
            "state": edge_status.state.value,
            "validation_run_id": edge_status.run_id,
            "valid_as_of": edge_status.valid_as_of,
            "reason": edge_status.reason,
            "failing_rules": [r["rule"] for r in gate_rules_table if not r["passed"]],
            "rules_version": edge_status.rules_version,
        },
        "receipt": format_receipt_inspector(receipt_status),
    }
