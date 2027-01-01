"""Comprehensive tests for Maahi OpenJarvis 5-Primitive Quant Command Center."""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import threading
from types import SimpleNamespace
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from desktop.application import DesktopApplication
from desktop.server import create_desktop_server
from llm.client import LLMClient, LLMConfig
from maahi.openjarvis import (
    MaahiOrchestratorAgent,
    MaahiSpec,
    plan_deterministic,
)
from maahi.openjarvis.spec import (
    AgentSpec,
    EngineSpec,
    IntelligenceSpec,
    LearningSpec,
    ToolsMemorySpec,
)
from paper.arena import PaperArena
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue
from trading.scalping_manager import ScalpingLifecycleManager

IST = ZoneInfo("Asia/Kolkata")


class _FakeGeminiModels:
    def __init__(self, responses: list[object]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def generate_content(self, *, model: str, contents: str, config: object):
        self.calls.append({"model": model, "contents": contents, "config": config})
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return SimpleNamespace(text=str(nxt))


class _FakeGeminiClient:
    def __init__(self, responses: list[object]) -> None:
        self.models = _FakeGeminiModels(responses)


def _write_sample_lob_parquet(lob_dir: Path, date_str: str, symbol: str = "RELIANCE") -> Path:
    day_dir = lob_dir / date_str
    day_dir.mkdir(parents=True, exist_ok=True)
    ts_base = int(datetime(2026, 12, 30, 15, 25, 0, tzinfo=IST).timestamp() * 1000)
    rows = []
    for i in range(10):
        ltp = 1220.0 + i * 0.1
        row: dict[str, object] = {
            "timestamp_ms": ts_base + i * 1000,
            "symbol": symbol,
            "ltp": ltp,
            "ltq": 25.0 + i,
            "vtt": 10000.0 + i * 100.0,
            "vwap_hint": 1219.5,
            "depth_count": 5,
        }
        for lvl in range(1, 6):
            row[f"bid_p_{lvl}"] = round(ltp - lvl * 0.1, 2)
            row[f"bid_q_{lvl}"] = 100.0 + lvl * 10.0
            row[f"bid_o_{lvl}"] = 2
            row[f"ask_p_{lvl}"] = round(ltp + lvl * 0.1, 2)
            row[f"ask_q_{lvl}"] = 80.0 + lvl * 8.0
            row[f"ask_o_{lvl}"] = 2
        rows.append(row)
    fp = day_dir / f"{symbol}.parquet"
    pd.DataFrame(rows).to_parquet(fp, index=False)
    return fp


def _make_test_agent(
    tmp_path: Path,
    *,
    llm_client: LLMClient | None = None,
    with_lob: bool = True,
) -> tuple[MaahiOrchestratorAgent, PaperArena, BoundedVariantQueue, ScalpingLifecycleManager]:
    lob_dir = tmp_path / "lob_logs"
    if with_lob:
        _write_sample_lob_parquet(lob_dir, "2026-12-30", "RELIANCE")
        _write_sample_lob_parquet(lob_dir, "2026-12-30", "TCS")

    rd_memo = tmp_path / "latest_rd_memo.json"
    rd_memo.write_text(
        json.dumps(
            {
                "date_ist": "2026-12-30",
                "diagnosis": "Gap Runner led Dev v2 but needs slippage margin.",
                "next_step": "Validate v3 params.",
                "model": "gemini-3.5-flash-lite",
                "weekly_quota_used": 1,
                "weekly_quota_cap": 10,
            }
        ),
        encoding="utf-8",
    )
    p4_v2 = tmp_path / "phase4_nifty50_v2_dev_summary.json"
    p4_v2.write_text(
        json.dumps(
            {
                "generated_at": "2026-12-25T21:19:00+00:00",
                "rules_version": "edge_gate_rules_v2",
                "dev_end_date_cap": "2026-07-17",
                "phase4_playbooks": [
                    {"playbook_id": "M1_GAP_AND_GO", "net_exp_bps": 4.2, "profit_factor": 1.18, "decision": "REJECTED"}
                ],
                "phase3_ic_gate": {"surviving_features": ["vwap_distance_pct", "rsi_14"]},
            }
        ),
        encoding="utf-8",
    )
    p2_health = tmp_path / "latest_phase2_health.json"
    p2_health.write_text(
        json.dumps(
            {
                "status": "COMPLETED",
                "reason": "Processed 0 variant queue job(s).",
                "generated_at_ist": "2026-12-30T16:05:18+05:30",
            }
        ),
        encoding="utf-8",
    )
    snap_path = tmp_path / "operator_snapshot.json"
    snap_path.write_text(
        json.dumps(
            {
                "risk": {"status": "WAIT", "reason": "Observation mode"},
                "views": {"scanner": {"rows": []}},
            }
        ),
        encoding="utf-8",
    )

    arena = PaperArena(tmp_path / "paper_arena.db")
    hs = HypothesisStore(tmp_path / "registered_hypotheses.jsonl")
    vq = BoundedVariantQueue(tmp_path / "variant_queue.json", hypothesis_store=hs)
    scalp_mgr = ScalpingLifecycleManager()

    spec = MaahiSpec(
        intelligence=IntelligenceSpec(provider="gemini", fast_model="gemini-3.5-flash-lite", deep_model="gemini-3.8-flash"),
        engine=EngineSpec(max_steps=4, daily_call_cap=20, usage_log_path=tmp_path / "usage.json"),
        agent=AgentSpec(max_steps=4, require_confirmation_for_mutations=True, paper_trading=True, live_broker_enabled=False),
        tools_memory=ToolsMemorySpec(
            memory_db_path=tmp_path / "maahi_memory.db",
            arena_db_path=tmp_path / "paper_arena.db",
            variant_queue_path=tmp_path / "variant_queue.json",
            hypothesis_store_path=tmp_path / "registered_hypotheses.jsonl",
            rd_memo_path=rd_memo,
            phase4_v2_summary_path=p4_v2,
            phase2_health_path=p2_health,
            snapshot_path=snap_path,
            lob_logs_dir=lob_dir,
            holdout_consumed_path=tmp_path / "holdout_consumed.json",
        ),
        learning=LearningSpec(trace_log_path=tmp_path / "maahi_traces.jsonl"),
    )
    agent = MaahiOrchestratorAgent(
        spec,
        llm_client=llm_client,
        scalping_manager_provider=lambda: scalp_mgr,
        arena_provider=lambda: arena,
        variant_queue_provider=lambda: vq,
    )
    return agent, arena, vq, scalp_mgr


def test_all_seven_read_tools_return_grounded_data(tmp_path: Path) -> None:
    agent, _arena, _vq, _mgr = _make_test_agent(tmp_path, with_lob=True)

    # 1. scan_scalping_opportunities (uses today's parquet + fail-closed when stale/closed)
    today_str = datetime.now(IST).date().isoformat()
    _write_sample_lob_parquet(tmp_path / "lob_logs", today_str, "RELIANCE")
    _write_sample_lob_parquet(tmp_path / "lob_logs", today_str, "TCS")
    r_scalp = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert r_scalp["ok"] is True
    assert r_scalp["card"]["type"] == "scalping_table"
    assert len(r_scalp["opportunities"]) == 2
    syms = {o["symbol"] for o in r_scalp["opportunities"]}
    assert syms == {"RELIANCE", "TCS"}
    assert r_scalp["opportunities"][0]["ltp"] == pytest.approx(1220.9, abs=0.05)
    assert r_scalp["actionable_count"] == 0
    assert r_scalp["strategy_v2_certified"] is False
    assert "ADVISORY_ONLY" in (r_scalp["advisory_warning"] or "")

    # 2. get_microstructure_symbol (real parquet + non-existent never hallucinated)
    r_sym = agent.tools.execute("get_microstructure_symbol", {"symbol": "RELIANCE"})
    assert r_sym["ok"] is True
    assert r_sym["symbol"] == "RELIANCE"
    assert r_sym["depth_levels"] == 5
    assert len(r_sym["bids"]) == 5 and len(r_sym["asks"]) == 5
    r_missing = agent.tools.execute("get_microstructure_symbol", {"symbol": "DOESNOTEXIST99"})
    assert r_missing["ok"] is False and r_missing["freshness"] == "NO_DATA"

    # 3. get_paper_arena_status
    r_arena = agent.tools.execute("get_paper_arena_status")
    assert r_arena["ok"] is True
    assert r_arena["paper_only"] is True
    assert r_arena["champion"]["display_name"] == "Old Guard"
    assert r_arena["card"]["type"] == "paper_arena_card"

    # 4. get_ceo_brief (offline via deterministic bullets inside brief)
    r_brief = agent.tools.execute("get_ceo_brief", {"refresh": True})
    assert r_brief["ok"] is True
    assert len(r_brief["bullets"]) == 5
    assert r_brief["card"]["type"] == "ceo_brief_card"

    # 5. get_research_and_queue_status
    r_rq = agent.tools.execute("get_research_and_queue_status")
    assert r_rq["ok"] is True
    assert r_rq["variant_queue"]["weekly_cap"] == 10
    assert r_rq["latest_rd_memo"]["date_ist"] == "2026-12-30"
    assert r_rq["phase4_v2_summary"]["best_playbook"]["playbook_id"] == "M1_GAP_AND_GO"
    assert r_rq["phase2_health"]["status"] == "COMPLETED"

    # 6. get_risk_and_rms_status
    r_risk = agent.tools.execute("get_risk_and_rms_status")
    assert r_risk["ok"] is True
    assert r_risk["safety"]["holdout_locked"] is True
    assert r_risk["safety"]["live_broker_enabled"] is False

    # 7. get_system_health_and_services
    r_health = agent.tools.execute("get_system_health_and_services")
    assert r_health["ok"] is True
    assert r_health["lob"]["latest_file_count"] == 2
    assert r_health["lob"]["depth5_pct"] == 100.0
    assert r_health["memory"]["available"] is True


def test_single_command_scalping_mocked_gemini_and_offline_fallback(tmp_path: Path) -> None:
    today_str = datetime.now(IST).date().isoformat()
    # A) Direct dispatch skips planning call -> single fast synthesis call via gemini-3.5-flash-lite
    fake = _FakeGeminiClient(
        [
            "NO ACTIONABLE TRADE RIGHT NOW (WAIT). Reasons: STALE_FEED, NO_DIRECTIONAL_SIGNAL. "
            "RELIANCE LTP ₹1220.9 (last session). ADVISORY_ONLY: No strategy has passed edge_gate_rules_v2 yet — do not trade real capital.",
        ]
    )
    llm_live = LLMClient(
        LLMConfig(
            provider="gemini",
            gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
            maahi_model="gemini-3.5-flash-lite",
            rd_agent_model="gemini-3.8-flash",
            usage_log_path=tmp_path / "usage_live.json",
        ),
        sleep_fn=lambda _s: None,
        gemini_client_factory=lambda _k: fake,
    )
    agent, _a, _q, _m = _make_test_agent(tmp_path, llm_client=llm_live)
    _write_sample_lob_parquet(tmp_path / "lob_logs", today_str, "RELIANCE")
    out_live = agent.handle_command("Check scalping opportunities in the market", conversation_id="conv_live")
    assert out_live["mode"] == "openjarvis_live"
    assert out_live["model"] == "gemini-3.5-flash-lite"
    assert len(fake.models.calls) == 1  # No wasted LLM planning round-trip!
    assert any(t["tool"] == "scan_scalping_opportunities" for t in out_live["tool_traces"])
    assert any(c["type"] == "scalping_table" for c in out_live["cards"])
    assert out_live["pending_action"] is None
    assert "NO ACTIONABLE TRADE" in out_live["reply"]
    assert "RELIANCE" in out_live["reply"]
    # Verify memory persistence & search
    hist = agent.memory.get_history("conv_live")
    assert len(hist) == 2
    hits = agent.memory.search_memory("scan_scalping_opportunities")
    assert len(hits["tool_traces"]) >= 1

    # B) Deterministic offline fallback (e.g. 429 / API outage)
    fake_fail = _FakeGeminiClient([RuntimeError("429 rate limit exceeded")])
    llm_fail = LLMClient(
        LLMConfig(
            provider="gemini",
            gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
            maahi_model="gemini-3.5-flash-lite",
            usage_log_path=tmp_path / "usage_fail.json",
        ),
        sleep_fn=lambda _s: None,
        gemini_client_factory=lambda _k: fake_fail,
        max_retries=0,
    )
    agent_off, _a2, _q2, _m2 = _make_test_agent(tmp_path / "off", llm_client=llm_fail)
    _write_sample_lob_parquet(tmp_path / "off" / "lob_logs", today_str, "RELIANCE")
    out_off = agent_off.handle_command("Check scalping opportunities in the market", conversation_id="conv_off")
    assert out_off["mode"] == "offline_fallback"
    assert any(t["tool"] == "scan_scalping_opportunities" for t in out_off["tool_traces"])
    assert any(c["type"] == "scalping_table" for c in out_off["cards"])
    assert "NO ACTIONABLE TRADE" in out_off["reply"]
    assert "RELIANCE" in out_off["reply"]


def test_mutating_commands_require_confirmation_and_log_audit_traces(tmp_path: Path) -> None:
    agent, _arena, vq, scalp_mgr = _make_test_agent(tmp_path)

    # 1. Kill switch MUST NOT fire without confirmed=True
    r_ks = agent.handle_command("Trigger kill switch", offline=True)
    assert r_ks["pending_action"] is not None
    assert r_ks["pending_action"]["tool_name"] == "control_scalping_position"
    assert r_ks["pending_action"]["action"] == "kill_switch"
    assert scalp_mgr.executor.get_guardrail_status()["kill_switch_active"] is False
    assert any(c["type"] == "confirmation_card" for c in r_ks["cards"])

    # Cancel token -> still inactive
    cancel = agent.confirm_pending_action(r_ks["pending_action"]["token"], confirmed=False, actor="owner")
    assert cancel["ok"] is True and cancel["status"] == "CANCELLED"
    assert scalp_mgr.executor.get_guardrail_status()["kill_switch_active"] is False

    # Re-issue & confirm -> activates kill switch and writes SQLite audit trace
    r_ks2 = agent.handle_command("Trigger kill switch", offline=True)
    exec_res = agent.confirm_pending_action(r_ks2["pending_action"]["token"], confirmed=True, actor="owner")
    assert exec_res["ok"] is True and exec_res["status"] == "EXECUTED"
    assert scalp_mgr.executor.get_guardrail_status()["kill_switch_active"] is True

    # Replay of same single-use token fails with 409
    replay = agent.confirm_pending_action(r_ks2["pending_action"]["token"], confirmed=True, actor="owner")
    assert replay["ok"] is False and replay["status_code"] == 409

    # 2. Pause queue MUST NOT mutate without confirmed=True
    assert vq.is_paused() is False
    r_pq = agent.handle_command("Pause queue", offline=True)
    assert r_pq["pending_action"] is not None
    assert r_pq["pending_action"]["tool_name"] == "control_variant_queue"
    assert vq.is_paused() is False
    ok_pq = agent.confirm_pending_action(r_pq["pending_action"]["token"], confirmed=True, actor="owner")
    assert ok_pq["ok"] is True and vq.is_paused() is True

    # Verify audit trace records stored in SQLite
    traces = agent.memory.list_tool_traces(limit=20)
    statuses = {(t["tool"], t["status"], t["confirmed"]) for t in traces}
    assert ("control_scalping_position", "CONFIRM_REQUIRED", False) in statuses
    assert ("control_scalping_position", "EXECUTED", True) in statuses
    assert ("control_variant_queue", "EXECUTED", True) in statuses


def test_http_endpoints_and_safety_locks(tmp_path: Path) -> None:
    agent, _arena, vq, _mgr = _make_test_agent(tmp_path)
    srv = create_desktop_server(
        desktop_app=DesktopApplication(),
        host="127.0.0.1",
        port=0,
        snapshot_path=tmp_path / "operator_snapshot.json",
    )
    srv.RequestHandlerClass.maahi_agent = agent
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        # GET /api/maahi/system_truth
        with urlopen(f"http://127.0.0.1:{port}/api/maahi/system_truth", timeout=5) as resp:
            assert resp.status == 200
            st = json.loads(resp.read().decode("utf-8"))
        assert st["engine"]["name"] == "OPENJARVIS"
        assert st["safety"]["live_broker_enabled"] is False
        assert st["safety"]["holdout_locked"] is True

        # GET /api/maahi/tools
        with urlopen(f"http://127.0.0.1:{port}/api/maahi/tools", timeout=5) as resp:
            assert resp.status == 200
            tools = json.loads(resp.read().decode("utf-8"))
        assert tools["count"] == 10
        assert any(c["command"] == "/scalp" for c in tools["slash_commands"])

        # POST /api/maahi/chat -> pending action + POST /api/maahi/action/confirm
        req = Request(
            f"http://127.0.0.1:{port}/api/maahi/chat",
            data=json.dumps({"message": "Pause queue", "offline": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            assert resp.status == 200
            chat_out = json.loads(resp.read().decode("utf-8"))
        assert chat_out["pending_action"] is not None
        assert vq.is_paused() is False

        creq = Request(
            f"http://127.0.0.1:{port}/api/maahi/action/confirm",
            data=json.dumps({"token": chat_out["pending_action"]["token"], "confirmed": True}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(creq, timeout=5) as resp:
            assert resp.status == 200
            conf_out = json.loads(resp.read().decode("utf-8"))
        assert conf_out["ok"] is True and vq.is_paused() is True

        # GET / renders clean HTML with new Command Center UI markers
        with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as resp:
            html = resp.read().decode("utf-8")
        assert "OPENJARVIS QUANT COMMAND CENTER" in html
        assert "maahi-slash-menu" in html
    finally:
        srv.RequestHandlerClass.maahi_agent = None
        srv.shutdown()
        srv.server_close()


def test_immutable_core_and_holdout_vault_integrity() -> None:
    assert os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").lower() == "false"
    assert not Path("experiments/holdout_consumed.json").exists()
    # Deterministic router sanity for slash commands
    assert plan_deterministic("/symbol TCS").tool_calls[0]["args"]["symbol"] == "TCS"
    # Immutable core files untouched in git
    immutable = [
        "engine/rms.py",
        "config/costs/nse_intraday_equity_upstox.json",
        "config/edge_gate_rules_v1.json",
        "config/edge_gate_rules_v2.json",
        "backtesting/engine.py",
    ]
    proc = subprocess.run(["git", "diff", "--exit-code", "--", *immutable], capture_output=True, text=True, check=False)
    assert proc.returncode == 0, f"Immutable core modified:\n{proc.stdout}\n{proc.stderr}"


class _FakeMicroRegistry:
    def __init__(self, snapshots: dict[str, dict[str, object]]) -> None:
        self._snaps = snapshots

    def list_symbols(self) -> list[str]:
        return list(self._snaps.keys())

    def get_snapshot(self, symbol: str) -> dict[str, object]:
        return self._snaps.get(symbol.upper(), {})


def _make_live_micro_snap(
    symbol: str,
    *,
    ts_ms: int,
    ltp: float = 1220.0,
    spread: float = 0.2,
    depth_levels: int = 5,
    signal: str | None = "BUY",
    meta_prob: float | None = 0.65,
    net_exp_bps: float | None = 12.0,
) -> dict[str, object]:
    b1 = round(ltp - spread / 2.0, 2)
    a1 = round(ltp + spread / 2.0, 2)
    return {
        "symbol": symbol,
        "timestamp_ms": ts_ms,
        "signal": signal,
        "meta_prob": meta_prob,
        "net_expectancy_bps": net_exp_bps,
        "metrics": {
            "ltp": ltp,
            "vwap": ltp - 1.0,
            "poc": ltp - 0.5,
            "vah": ltp + 2.0,
            "val": ltp - 2.0,
            "candle_delta": 250.0,
            "cvd": 1200.0,
            "imbalance_ratio": 1.6,
            "depth_levels": depth_levels,
        },
        "dom": {
            "bids": [{"price": round(b1 - i * 0.1, 2), "qty": 100.0} for i in range(depth_levels)],
            "asks": [{"price": round(a1 + i * 0.1, 2), "qty": 70.0} for i in range(depth_levels)],
        },
        "events": [],
    }


def test_fail_closed_gates_stale_window_spread_and_depth(tmp_path: Path) -> None:
    agent, _a, _q, _m = _make_test_agent(tmp_path, with_lob=False)
    valid_ist = datetime(2026, 12, 30, 10, 0, 0, tzinfo=IST)  # Wed 10:00 IST (inside 09:20-11:30)
    valid_ms = int(valid_ist.timestamp() * 1000)

    # 1) Stale tick (age = 20s > 15s) -> BLOCKED (STALE_FEED)
    agent.tools._now_ist_provider = lambda: valid_ist
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=valid_ms - 20_000)}
    )
    res_stale = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert res_stale["actionable_count"] == 0
    assert res_stale["opportunities"][0]["verdict"] == "BLOCKED"
    assert "STALE_FEED" in res_stale["opportunities"][0]["block_reasons"]

    # 2) Outside IST window (12:15 midday chop) -> BLOCKED, actionable_count == 0
    chop_ist = datetime(2026, 12, 30, 12, 15, 0, tzinfo=IST)
    chop_ms = int(chop_ist.timestamp() * 1000)
    agent.tools._now_ist_provider = lambda: chop_ist
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=chop_ms - 2_000)}
    )
    res_chop = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert res_chop["actionable_count"] == 0
    assert res_chop["opportunities"][0]["verdict"] == "BLOCKED"
    assert "MIDDAY_CHOP_1130_1330" in res_chop["opportunities"][0]["block_reasons"]

    # 3) Wide spread (> 25 bps: Rs 5 on Rs 1000 = 50 bps) -> BLOCKED
    agent.tools._now_ist_provider = lambda: valid_ist
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"INFY": _make_live_micro_snap("INFY", ts_ms=valid_ms - 2_000, ltp=1000.0, spread=5.0)}
    )
    res_spr = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert res_spr["actionable_count"] == 0
    assert res_spr["opportunities"][0]["verdict"] == "BLOCKED"
    assert any("SPREAD_" in r for r in res_spr["opportunities"][0]["block_reasons"])

    # 4) Missing L5 depth (depth=3 < 5) -> BLOCKED (MISSING_L5_DEPTH)
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"TCS": _make_live_micro_snap("TCS", ts_ms=valid_ms - 2_000, depth_levels=3)}
    )
    res_d = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert res_d["actionable_count"] == 0
    assert "MISSING_L5_DEPTH" in res_d["opportunities"][0]["block_reasons"]

    # 5) All gates pass (inside window, age=2s, depth=5, spread=2bps, BUY + net_exp>0) -> ACTIONABLE
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=valid_ms - 2_000, ltp=1220.0, spread=0.2)}
    )
    res_ok = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert res_ok["actionable_count"] == 1
    assert res_ok["opportunities"][0]["verdict"] == "ACTIONABLE"


def test_consistency_guard_blocks_hallucinated_buy_and_speed_under_2s(tmp_path: Path) -> None:
    import time

    # Mocked LLM tries to hallucinate a BUY call even when actionable_count == 0
    hallucinating_llm = LLMClient(
        LLMConfig(
            provider="gemini",
            gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
            maahi_model="gemini-3.5-flash-lite",
            usage_log_path=tmp_path / "usage_hall.json",
        ),
        sleep_fn=lambda _s: None,
        gemini_client_factory=lambda _k: _FakeGeminiClient(
            ["Strong BUY RELIANCE at ₹1220! Target ₹1240, Stop Loss ₹1210."]
        ),
    )
    agent, _a, _q, _m = _make_test_agent(tmp_path, llm_client=hallucinating_llm, with_lob=False)
    valid_ist = datetime(2026, 12, 30, 10, 0, 0, tzinfo=IST)
    valid_ms = int(valid_ist.timestamp() * 1000)
    agent.tools._now_ist_provider = lambda: valid_ist
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=valid_ms - 30_000)}  # stale -> 0 actionable
    )

    t0 = time.perf_counter()
    out = agent.handle_command("/scalp")
    elapsed = time.perf_counter() - t0

    assert elapsed < 2.0, f"/scalp took {elapsed:.2f}s (expected < 2.0s)"
    assert out["consistency_guard_triggered"] is True
    assert "NO ACTIONABLE TRADE RIGHT NOW (WAIT)" in out["reply"]
    assert "STALE_FEED" in out["reply"]
    assert "Strong BUY" not in out["reply"]
    assert "1240" not in out["reply"]
    assert "ADVISORY_ONLY" in out["reply"]
    spoken = out["spoken_summary"]
    assert isinstance(spoken, str) and len(spoken) > 10
    for forbidden in ("|", "—", "–", "**", "#", "_", "`", "₹"):
        assert forbidden not in spoken, f"Forbidden token {forbidden!r} in spoken_summary: {spoken!r}"
    assert "zero actionable" in spoken.lower()
    html = Path("desktop/index.html").read_text(encoding="utf-8")
    assert "function cleanForSpeech(text)" in html
    assert "function formatMaahiBubbleHtml(text)" in html
    assert "data.spoken_summary" in html
    assert len(hallucinating_llm.config.gemini_api_key) > 0  # sanity


def test_scalp_alert_endpoint_zero_false_alarms_and_ui_hooks(tmp_path: Path) -> None:
    import time

    # Spy LLM that fails if called — watcher must make ZERO LLM calls
    class _ForbiddenLLMClient(LLMClient):
        def generate(self, *args, **kwargs):  # type: ignore[override]
            raise AssertionError("scalp_alert must NEVER call LLM!")

    forbid_llm = _ForbiddenLLMClient(
        LLMConfig(provider="gemini", gemini_api_key="AIzaSyFakeKeyForUnitTest000000000", usage_log_path=tmp_path / "u_alert.json")
    )
    agent, _a, _q, _m = _make_test_agent(tmp_path, llm_client=forbid_llm, with_lob=False)
    valid_ist = datetime(2026, 12, 30, 10, 0, 0, tzinfo=IST)
    valid_ms = int(valid_ist.timestamp() * 1000)
    agent.tools._now_ist_provider = lambda: valid_ist

    srv = create_desktop_server(
        desktop_app=DesktopApplication(),
        host="127.0.0.1",
        port=0,
        snapshot_path=tmp_path / "operator_snapshot.json",
    )
    srv.RequestHandlerClass.maahi_agent = agent
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]

        # 1) Stale / BLOCKED -> has_opportunity == False, opportunities == [], spoken_alert == ""
        agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
            {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=valid_ms - 30_000)}
        )
        t0 = time.perf_counter()
        with urlopen(f"http://127.0.0.1:{port}/api/maahi/scalp_alert", timeout=5) as resp:
            assert resp.status == 200
            a_none = json.loads(resp.read().decode("utf-8"))
        assert (time.perf_counter() - t0) < 1.0
        assert a_none["has_opportunity"] is False
        assert a_none["actionable_count"] == 0
        assert a_none["opportunities"] == []
        assert a_none["spoken_alert"] == ""

        # 2) Verified ACTIONABLE symbol -> has_opportunity == True, deterministic alert_id, clean spoken_alert
        agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
            {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=valid_ms - 2_000, ltp=1220.5, spread=0.2, signal="BUY")}
        )
        with urlopen(f"http://127.0.0.1:{port}/api/maahi/scalp_alert", timeout=5) as resp:
            assert resp.status == 200
            a_hit = json.loads(resp.read().decode("utf-8"))
        assert a_hit["has_opportunity"] is True
        assert a_hit["actionable_count"] == 1
        assert len(a_hit["alert_id"]) == 16
        assert a_hit["spoken_alert"].startswith("Scalp found! Scalp found!")
        assert "RELIANCE" in a_hit["spoken_alert"] and "BUY" in a_hit["spoken_alert"]
        for bad_ch in ("|", "—", "–", "**", "#", "_", "`", "₹"):
            assert bad_ch not in a_hit["spoken_alert"]
        assert a_hit["strategy_v2_certified"] is False

        # Deterministic alert_id stays identical within the same 5-min bucket
        with urlopen(f"http://127.0.0.1:{port}/api/maahi/scalp_alert", timeout=5) as resp:
            a_hit2 = json.loads(resp.read().decode("utf-8"))
        assert a_hit2["alert_id"] == a_hit["alert_id"]
    finally:
        srv.RequestHandlerClass.maahi_agent = None
        srv.shutdown()
        srv.server_close()

    # 3) UI hooks present in desktop/index.html
    html = Path("desktop/index.html").read_text(encoding="utf-8")
    for needle in (
        "/api/maahi/scalp_alert",
        "startScalpAlarmLoop",
        "stopScalpAlarmLoop",
        "Test Alarm",
        "ACKNOWLEDGE",
    ):
        assert needle in html, f"Missing UI hook: {needle}"


def test_scalping_predictor_live_scoring_and_trade_levels(tmp_path: Path) -> None:
    from maahi.openjarvis.tools import _get_navia_statutory_rt_cost_bps

    valid_ist = datetime(2026, 12, 30, 10, 15, 0, tzinfo=IST)
    valid_ms = int(valid_ist.timestamp() * 1000)

    # Raw live snapshot with NO pre-baked signal, meta_prob, or net_expectancy_bps
    raw_snap = _make_live_micro_snap(
        "RELIANCE",
        ts_ms=valid_ms - 2_000,
        ltp=1220.0,
        spread=0.2,
        depth_levels=5,
        signal=None,
        meta_prob=None,
        net_exp_bps=None,
    )

    # 1) High-conviction mocked ScalpingPredictor -> BUY, real meta_prob/EV, SL/TP/RR levels
    calls: list[dict[str, object]] = []

    class _FakeHighPredictor:
        def predict_from_features(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(side="BUY", meta_prob=0.72)

    (tmp_path / "hi").mkdir(parents=True, exist_ok=True)
    agent, _a, _q, _m = _make_test_agent(tmp_path / "hi", with_lob=False)
    agent.tools._now_ist_provider = lambda: valid_ist
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry({"RELIANCE": raw_snap})
    agent.tools._scalping_predictor_provider = lambda: _FakeHighPredictor()

    res = agent.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert len(calls) == 1
    assert res["actionable_count"] == 1
    row = res["opportunities"][0]
    assert row["signal"] == "BUY"
    assert row["meta_prob"] == pytest.approx(0.72, abs=1e-3)
    expected_rt = _get_navia_statutory_rt_cost_bps() + row["spread_bps"]
    expected_ev = round(0.72 * 45.0 - 0.28 * 30.0 - expected_rt, 2)
    assert row["net_expectancy_bps"] == pytest.approx(expected_ev, abs=0.05)
    assert row["net_expectancy_bps"] > 0.0
    assert row["verdict"] == "ACTIONABLE"
    assert row["entry_price"] == pytest.approx(1220.0, abs=0.01)
    assert row["hard_sl"] < row["entry_price"] < row["target_price"]
    assert row["rr_ratio"] == 1.5
    assert "ADVISORY_ONLY" in (res["advisory_warning"] or "")

    # 2) Low-conviction predictor -> non-zero real meta_prob & negative EV, stays WAIT
    class _FakeLowPredictor:
        def predict_from_features(self, **kwargs):
            return SimpleNamespace(side="NO_TRADE", meta_prob=0.35)

    (tmp_path / "lo").mkdir(parents=True, exist_ok=True)
    agent_lo, _a2, _q2, _m2 = _make_test_agent(tmp_path / "lo", with_lob=False)
    agent_lo.tools._now_ist_provider = lambda: valid_ist
    agent_lo.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry({"RELIANCE": raw_snap})
    agent_lo.tools._scalping_predictor_provider = lambda: _FakeLowPredictor()
    res_lo = agent_lo.tools.execute("scan_scalping_opportunities", {"top_k": 5})
    assert res_lo["actionable_count"] == 0
    row_lo = res_lo["opportunities"][0]
    assert row_lo["meta_prob"] == pytest.approx(0.35, abs=1e-3)
    assert row_lo["net_expectancy_bps"] < 0.0
    assert row_lo["verdict"] == "WAIT"


def test_focus_mode_suppresses_other_alerts_and_fires_milestones(tmp_path: Path) -> None:
    from urllib.error import HTTPError

    agent, _a, _q, _m = _make_test_agent(tmp_path, with_lob=False)
    cur_ist = [datetime(2026, 12, 30, 10, 0, 0, tzinfo=IST)]
    agent.tools._now_ist_provider = lambda: cur_ist[0]

    def _set_ticks(rel_ltp: float, rel_ofi: float = 100.0, rel_vwap: float = 1218.0, tcs_signal: str = "BUY") -> None:
        ms = int(cur_ist[0].timestamp() * 1000)
        rel_snap = _make_live_micro_snap("RELIANCE", ts_ms=ms - 1_000, ltp=rel_ltp, spread=0.2, signal="BUY")
        rel_snap["metrics"]["candle_delta"] = rel_ofi  # type: ignore[index]
        rel_snap["metrics"]["vwap"] = rel_vwap  # type: ignore[index]
        tcs_snap = _make_live_micro_snap("TCS", ts_ms=ms - 1_000, ltp=3800.0, spread=0.4, signal=tcs_signal)
        agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry({"RELIANCE": rel_snap, "TCS": tcs_snap})

    _set_ticks(1220.0)
    srv = create_desktop_server(
        desktop_app=DesktopApplication(),
        host="127.0.0.1",
        port=0,
        snapshot_path=tmp_path / "operator_snapshot.json",
    )
    srv.RequestHandlerClass.maahi_agent = agent
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"

        def _get(path: str) -> dict:
            with urlopen(base + path, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        def _post(path: str, body: dict) -> tuple[int, dict]:
            req = Request(
                base + path,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except HTTPError as exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

        # Initial scan sees opportunities
        a0 = _get("/api/maahi/scalp_alert")
        assert a0["mode"] == "SNIPER_SCAN"
        assert a0["has_opportunity"] is True
        assert a0["scalps_taken_today"] == 0 and a0["max_scalps_per_day"] == 2

        # 1) Lock RELIANCE via POST /api/maahi/focus/take -> suppresses TCS & all scans
        code, lock_res = _post(
            "/api/maahi/focus/take",
            {"symbol": "RELIANCE", "side": "BUY", "entry_price": 1220.0, "hard_sl": 1216.0, "target_price": 1226.0},
        )
        assert code == 200 and lock_res["ok"] is True
        assert lock_res["mode"] == "FOCUS_MODE"
        assert lock_res["scalps_taken_today"] == 1

        # Move to +25 bps (1223.05) -> MOVE_SL_BREAKEVEN fires & moves trailing_sl to 1220.0
        _set_ticks(1223.05, rel_ofi=120.0, rel_vwap=1219.0)
        a_be = _get("/api/maahi/scalp_alert")
        assert a_be["mode"] == "FOCUS_MODE"
        assert a_be["has_opportunity"] is False
        assert a_be["opportunities"] == []
        assert a_be["spoken_alert"] == ""
        assert a_be["active_trade"]["suggested_action"] == "MOVE_SL_BREAKEVEN"
        assert a_be["active_trade"]["trailing_sl"] == pytest.approx(1220.0, abs=0.01)
        assert "breakeven" in a_be["focus_spoken_alert"].lower()

        # Next tick at same LTP -> HOLD (no repeated BE spam)
        a_hold = _get("/api/maahi/scalp_alert")
        assert a_hold["active_trade"]["suggested_action"] == "HOLD"
        assert a_hold["focus_spoken_alert"] == ""

        # Opposing OFI + below VWAP -> OFI_REVERSAL_WARNING
        _set_ticks(1220.5, rel_ofi=-120.0, rel_vwap=1222.0)
        a_ofi = _get("/api/maahi/scalp_alert")
        assert a_ofi["active_trade"]["suggested_action"] == "OFI_REVERSAL_WARNING"
        assert "order flow" in a_ofi["focus_spoken_alert"].lower()

        # Target hit (1226.2 >= 1226.0) -> EXIT_TARGET_HIT urgent voice alert
        _set_ticks(1226.2, rel_ofi=80.0, rel_vwap=1221.0)
        a_tgt = _get("/api/maahi/scalp_alert")
        assert a_tgt["active_trade"]["suggested_action"] == "EXIT_TARGET_HIT"
        assert "target hit" in a_tgt["focus_spoken_alert"].lower()

        # Exit trade 1 via POST /api/maahi/focus/exit
        code_ex, ex1 = _post("/api/maahi/focus/exit", {"exit_price": 1226.2, "reason": "TARGET_HIT"})
        assert code_ex == 200 and ex1["ok"] is True
        assert ex1["mode"] == "SNIPER_SCAN"
        assert ex1["closed_trade"]["realized_pnl_bps"] > 45.0

        # 2) Lock trade 2 via natural-language chat ("I took RELIANCE BUY at 1220")
        _set_ticks(1220.0)
        code_c, chat_take = _post("/api/maahi/chat", {"message": "I took RELIANCE BUY at 1220", "offline": True})
        assert code_c == 200
        assert "Focus locked on RELIANCE BUY" in chat_take["reply"]
        assert "All other scalp alerts muted" in chat_take["reply"]

        # SL hit (1216.0 <= hard_sl) -> EXIT_SL_HIT
        _set_ticks(1215.5)
        a_sl = _get("/api/maahi/scalp_alert")
        assert a_sl["mode"] == "FOCUS_MODE"
        assert a_sl["active_trade"]["suggested_action"] == "EXIT_SL_HIT"
        assert "stop loss hit" in a_sl["focus_spoken_alert"].lower()

        # Exit trade 2 via chat ("I exited") -> DAILY_CAP_REACHED (2/2)
        code_ce, chat_ex = _post("/api/maahi/chat", {"message": "I exited", "offline": True})
        assert code_ce == 200
        assert "sniper cap" in chat_ex["reply"].lower()

        # 3) Cap reached blocks a 3rd alert AND blocks a 3rd lock for the same IST day
        _set_ticks(1220.0)
        a_cap = _get("/api/maahi/scalp_alert")
        assert a_cap["mode"] == "DAILY_CAP_REACHED"
        assert a_cap["has_opportunity"] is False
        assert a_cap["sniper_cap_reached"] is True
        assert a_cap["scalps_taken_today"] == 2

        code_3, lock_3 = _post(
            "/api/maahi/focus/take",
            {"symbol": "TCS", "side": "BUY", "entry_price": 3800.0},
        )
        assert code_3 == 409 and lock_3["ok"] is False
        assert lock_3["sniper_cap_reached"] is True

        # Next IST trading date resets sniper cap automatically
        cur_ist[0] = datetime(2026, 12, 31, 10, 0, 0, tzinfo=IST)
        _set_ticks(1220.0)
        a_next = _get("/api/maahi/scalp_alert")
        assert a_next["mode"] == "SNIPER_SCAN"
        assert a_next["scalps_taken_today"] == 0
        assert a_next["sniper_cap_reached"] is False
    finally:
        srv.RequestHandlerClass.maahi_agent = None
        srv.shutdown()
        srv.server_close()

    html = Path("desktop/index.html").read_text(encoding="utf-8")
    for marker in (
        "ACTIVE SCALP FOCUS PANEL",
        "I Took This Scalp",
        "Move SL to Breakeven",
        "I Exited (Release Focus)",
        "SNIPER:",
        "/api/maahi/focus/take",
        "/api/maahi/focus/breakeven",
        "/api/maahi/focus/exit",
        "/api/maahi/scalp_alert/ack",
        "serverAudioActive",
    ):
        assert marker in html, f"Missing Focus HUD UI marker: {marker}"


def test_autonomous_scalp_watcher_repeats_acks_and_handles_focus_mode(tmp_path: Path) -> None:
    from maahi.openjarvis.watcher import AutonomousScalpWatcher

    spoken: list[str] = []
    notified: list[tuple[str, str]] = []
    telegram_msgs: list[tuple[str, str]] = []
    cancelled: list[bool] = []
    clock = [100.0]

    class _FakeAlertAgent:
        def __init__(self) -> None:
            self.payload: dict[str, object] = {
                "mode": "SNIPER_SCAN",
                "has_opportunity": False,
                "actionable_count": 0,
                "alert_id": "",
                "opportunities": [],
                "spoken_alert": "",
            }

        def build_scalp_alert(self) -> dict[str, object]:
            return dict(self.payload)

    fake_agent = _FakeAlertAgent()
    watcher = AutonomousScalpWatcher(
        fake_agent,
        poll_interval_sec=5.0,
        repeat_interval_sec=4.0,
        max_repeats=12,
        speaker_enabled=True,
        speaker_fn=lambda t: spoken.append(t),
        cancel_fn=lambda: cancelled.append(True),
        notify_fn=lambda title, body: notified.append((title, body)),
        telegram_fn=lambda title, body: telegram_msgs.append((title, body)),
        clock_fn=lambda: clock[0],
    )

    # 1) No opportunity -> 100% silent
    watcher.run_once(force_poll=True)
    assert spoken == []
    assert notified == []
    assert telegram_msgs == []
    assert watcher.server_audio_active is True

    # 2) Actionable opportunity -> speaks immediately, sends 1-time notify + telegram, repeats every 4s
    fake_agent.payload = {
        "mode": "SNIPER_SCAN",
        "has_opportunity": True,
        "actionable_count": 1,
        "alert_id": "ALERT-ADANIENT-1",
        "opportunities": [{"symbol": "ADANIENT", "signal": "BUY", "ltp": 2232.0}],
        "spoken_alert": "Scalp found! Scalp found! ADANIENT BUY at rupees 2232.00.",
    }
    watcher.run_once(force_poll=True)
    assert len(spoken) == 1
    assert "ADANIENT BUY" in spoken[0]
    assert len(notified) == 1
    assert len(telegram_msgs) == 1

    # Before repeat interval (t=102s) -> no duplicate repeat yet
    clock[0] = 102.0
    watcher.run_once(force_poll=False)
    assert len(spoken) == 1

    # At t=104s -> repeats, still 1-time notify/telegram
    clock[0] = 104.0
    watcher.run_once(force_poll=False)
    assert len(spoken) == 2
    assert len(notified) == 1
    assert len(telegram_msgs) == 1

    # Acknowledge stops repeating alarm immediately and cancels speaker output
    ack = watcher.acknowledge("ALERT-ADANIENT-1")
    assert ack["ok"] is True and ack["stopped"] is True
    assert len(cancelled) == 1
    clock[0] = 110.0
    watcher.run_once(force_poll=True)
    assert len(spoken) == 2  # silent after ack!

    # 3) FOCUS_MODE milestones: MOVE_SL_BREAKEVEN speaks once, EXIT_TARGET_HIT repeats until ack
    fake_agent.payload = {
        "mode": "FOCUS_MODE",
        "has_opportunity": False,
        "active_trade": {
            "symbol": "ADANIENT",
            "suggested_action": "MOVE_SL_BREAKEVEN",
            "alert_event_id": "SCALP-1:MOVE_SL_BREAKEVEN",
            "focus_spoken_alert": "Up 22 bps on ADANIENT. Move stop loss to breakeven at rupees 2232.00.",
        },
        "focus_spoken_alert": "Up 22 bps on ADANIENT. Move stop loss to breakeven at rupees 2232.00.",
    }
    watcher.run_once(force_poll=True)
    assert len(spoken) == 3 and "breakeven" in spoken[-1].lower()
    clock[0] = 120.0
    watcher.run_once(force_poll=True)
    assert len(spoken) == 3  # BE milestone spoken once only!

    fake_agent.payload = {
        "mode": "FOCUS_MODE",
        "has_opportunity": False,
        "active_trade": {
            "symbol": "ADANIENT",
            "suggested_action": "EXIT_TARGET_HIT",
            "alert_event_id": "SCALP-1:EXIT_TARGET_HIT",
            "focus_spoken_alert": "Target hit on ADANIENT! Book profit now.",
        },
        "focus_spoken_alert": "Target hit on ADANIENT! Book profit now.",
    }
    watcher.run_once(force_poll=True)
    assert len(spoken) == 4 and "target hit" in spoken[-1].lower()
    clock[0] = 124.0
    watcher.run_once(force_poll=False)
    assert len(spoken) == 5
    watcher.acknowledge("SCALP-1:EXIT_TARGET_HIT")
    clock[0] = 130.0
    watcher.run_once(force_poll=True)
    assert len(spoken) == 5


def test_scalp_alert_ack_endpoint_and_systemd_unit(tmp_path: Path) -> None:
    from maahi.openjarvis.watcher import AutonomousScalpWatcher

    spoken: list[str] = []
    agent, _a, _q, _m = _make_test_agent(tmp_path, with_lob=False)
    valid_ist = datetime(2026, 12, 30, 10, 0, 0, tzinfo=IST)
    valid_ms = int(valid_ist.timestamp() * 1000)
    agent.tools._now_ist_provider = lambda: valid_ist
    agent.tools._microstructure_registry_provider = lambda: _FakeMicroRegistry(
        {"RELIANCE": _make_live_micro_snap("RELIANCE", ts_ms=valid_ms - 1_000, ltp=1220.0, spread=0.2, signal="BUY")}
    )

    watcher = AutonomousScalpWatcher(
        agent,
        poll_interval_sec=5.0,
        repeat_interval_sec=4.0,
        speaker_enabled=True,
        speaker_fn=lambda t: spoken.append(t),
        notify_fn=lambda _t, _b: None,
        telegram_fn=lambda _t, _b: None,
    )
    watcher.run_once(force_poll=True)
    assert len(spoken) == 1
    active_aid = watcher.status()["active_alarm_id"]
    assert active_aid

    srv = create_desktop_server(
        desktop_app=DesktopApplication(),
        host="127.0.0.1",
        port=0,
        snapshot_path=tmp_path / "operator_snapshot.json",
    )
    srv.RequestHandlerClass.maahi_agent = agent
    srv.RequestHandlerClass.scalp_watcher = watcher
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        with urlopen(base + "/api/maahi/scalp_alert", timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        assert payload["server_audio_active"] is True
        assert payload["has_opportunity"] is True

        req = Request(
            base + "/api/maahi/scalp_alert/ack",
            data=json.dumps({"alert_id": active_aid}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            ack = json.loads(resp.read().decode("utf-8"))
        assert resp.status == 200
        assert ack["ok"] is True and ack["stopped"] is True
        assert watcher.status()["active_alarm_id"] is None
    finally:
        srv.RequestHandlerClass.maahi_agent = None
        srv.RequestHandlerClass.scalp_watcher = None
        srv.shutdown()
        srv.server_close()

    unit_text = Path("systemd/stock-bot-maahi.service").read_text(encoding="utf-8")
    for expected in (
        "ExecStart=/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python desktop/server.py",
        "WorkingDirectory=/home/vishal-rajbans/STOCK_MODEL/Stock_Bot",
        "Environment=PYTHONPATH=.",
        "Environment=OMP_NUM_THREADS=1",
        "Environment=STOCK_BOT_LIVE_BROKER_ENABLED=false",
        "Environment=MAAHI_SERVER_SPEAKER_ALARM=true",
        "Restart=always",
        "RestartSec=5",
        "MemoryMax=1G",
        "WantedBy=default.target",
    ):
        assert expected in unit_text, f"Missing systemd directive: {expected}"

    start_sh = Path("start_all.sh").read_text(encoding="utf-8")
    assert "stock-bot-maahi.service" in start_sh


