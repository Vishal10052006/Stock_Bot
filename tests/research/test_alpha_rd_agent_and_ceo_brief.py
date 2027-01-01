"""Tests for Department 2 (Alpha R&D Agent), LLM Client, and Department 5 (Maahi CEO Brief)."""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen
from zoneinfo import ZoneInfo

import pytest

from desktop.application import DesktopApplication
from desktop.server import create_desktop_server
from llm.client import (
    LLMClient,
    LLMConfig,
    redact_secrets,
    sanitize_gemini_options,
)
from maahi.ceo_brief import CeoBriefService, is_ceo_brief_query
from paper.arena import PaperArena
from research.alpha_rd_agent import (
    AlphaRDAgent,
    AlphaRDAgentPaths,
    assert_firewall_safe_write_path,
)
from research.hypothesis.store import HypothesisStore
from research.hypothesis.variant_queue import BoundedVariantQueue

IST = ZoneInfo("Asia/Kolkata")


class _FakeGeminiModels:
    def __init__(self, responses: list[object]):
        self._responses = list(responses)
        self.calls: list[dict[str, object]] = []

    def generate_content(self, *, model: str, contents: str, config: object):
        self.calls.append({"model": model, "contents": contents, "config": config})
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return SimpleNamespace(text=str(nxt))


class _FakeGeminiClient:
    def __init__(self, responses: list[object]):
        self.models = _FakeGeminiModels(responses)


def test_llm_client_gemini38_rules_rate_cap_and_429_handling(tmp_path: Path) -> None:
    # 1. Forbidden sampling parameters and MINIMAL thinking strictly rejected on gemini-3.8-flash
    for bad_param in ("temperature", "top_p", "top_k", "candidate_count", "frequency_penalty", "presence_penalty"):
        with pytest.raises(ValueError, match="forbidden"):
            sanitize_gemini_options("gemini-3.8-flash", extra_params={bad_param: 0.5})
    with pytest.raises(ValueError, match="MINIMAL"):
        sanitize_gemini_options("gemini-3.8-flash", thinking_level="MINIMAL")
    assert sanitize_gemini_options("gemini-3.8-flash", thinking_level="HIGH")["thinking_level"] == "HIGH"

    # 2. Secret redaction strips API keys, JWTs, bearer tokens, IPs, and env literals
    raw = "key=AIzaSyDummySecretValue1234567890 ip=103.21.45.67 Bearer eyJabcdef123456.ghijkl123456.mnop123456 SECRETTOK12345"
    red = redact_secrets(raw, extra_literals=("SECRETTOK12345",))
    assert "AIzaSy" not in red and "103.21.45.67" not in red and "eyJ" not in red and "SECRETTOK12345" not in red

    # 3. Normal call uses ThinkingConfig without forbidden sampling params & respects daily cap
    fake = _FakeGeminiClient(['{"diagnosis":"ok","proposals":[],"next_step":"wait"}'])
    sleeps: list[float] = []
    clock = [100.0]

    def _clock() -> float:
        return clock[0]

    def _sleep(sec: float) -> None:
        sleeps.append(sec)
        clock[0] += sec

    cfg = LLMConfig(
        provider="gemini",
        gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
        rd_agent_model="gemini-3.8-flash",
        maahi_model="gemini-3.5-flash-lite",
        daily_call_cap=1,
        usage_log_path=tmp_path / "usage.json",
    )
    client = LLMClient(
        cfg,
        sleep_fn=_sleep,
        clock_fn=_clock,
        gemini_client_factory=lambda _k: fake,
    )
    r1 = client.generate(
        "analyze metrics",
        model="gemini-3.8-flash",
        thinking_level="LOW",
        json_schema={"type": "object"},
    )
    assert r1.ok is True
    assert r1.data == {"diagnosis": "ok", "proposals": [], "next_step": "wait"}
    sent_cfg = fake.models.calls[0]["config"]
    assert getattr(sent_cfg, "temperature", None) is None
    assert getattr(sent_cfg, "top_p", None) is None
    assert getattr(sent_cfg, "top_k", None) is None
    assert getattr(sent_cfg, "thinking_config", None) is not None

    # Cap reached -> graceful fallback without hitting API again
    r_cap = client.generate("second call", model="gemini-3.8-flash", fallback_text="fallback_ok")
    assert r_cap.ok is False and r_cap.fallback_used is True and r_cap.error == "DAILY_CALL_CAP_REACHED"
    assert r_cap.text == "fallback_ok"
    assert len(fake.models.calls) == 1

    # 4. Daily quota 429 halts immediately without tight retry loop
    fake_429 = _FakeGeminiClient([RuntimeError("429 RESOURCE_EXHAUSTED: free_tier_requests per day quota exceeded")])
    cfg2 = LLMConfig(
        provider="gemini",
        gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
        daily_call_cap=10,
        usage_log_path=tmp_path / "usage_429.json",
    )
    client_429 = LLMClient(cfg2, sleep_fn=_sleep, clock_fn=_clock, gemini_client_factory=lambda _k: fake_429)
    r_q = client_429.generate("hello", model="gemini-3.8-flash", fallback_text="quota_fallback")
    assert r_q.ok is False and r_q.error == "DAILY_QUOTA_EXHAUSTED" and r_q.text == "quota_fallback"
    assert len(fake_429.models.calls) == 1
    assert client_429.usage_snapshot()["daily_exhausted"] is True

    # 5. Per-minute 429 retries with backoff then succeeds
    fake_rpm = _FakeGeminiClient([RuntimeError("429 rate limit exceeded"), "recovered"])
    cfg3 = LLMConfig(
        provider="gemini",
        gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
        daily_call_cap=10,
        usage_log_path=tmp_path / "usage_rpm.json",
    )
    client_rpm = LLMClient(cfg3, sleep_fn=_sleep, clock_fn=_clock, gemini_client_factory=lambda _k: fake_rpm)
    r_ok = client_rpm.generate("retry me", model="gemini-3.5-flash-lite")
    assert r_ok.ok is True and r_ok.text == "recovered" and len(fake_rpm.models.calls) == 2
    assert len(sleeps) >= 1


def test_alpha_rd_agent_firewall_guardrails_weekly_cap_and_memo(tmp_path: Path) -> None:
    # Protected file hashes must remain identical before and after R&D cycle
    protected_files = [
        Path("config/edge_gate_rules_v1.json"),
        Path("config/edge_gate_rules_v2.json"),
        Path("engine/rms.py"),
    ]
    hashes_before = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in protected_files}

    # Explicit firewall block assertions
    for bad in (
        Path("config/edge_gate_rules_v1.json"),
        Path("config/edge_gate_rules_v2.json"),
        Path("config/costs/nse_intraday_equity_upstox.json"),
        Path("engine/rms.py"),
        Path("execution/engine.py"),
        Path("paper/arena.py"),
        Path("experiments/holdout_split.json"),
    ):
        with pytest.raises(PermissionError, match="ALPHA_RD_FIREWALL_BLOCK"):
            assert_firewall_safe_write_path(bad, (tmp_path / "alpha_rd",))

    rd_dir = tmp_path / "alpha_rd"
    q_path = tmp_path / "hypotheses" / "variant_queue.json"
    h_path = tmp_path / "hypotheses" / "hypothesis_registry.jsonl"
    p4_path = tmp_path / "phase4_v2.json"
    p4_path.write_text(
        json.dumps(
            {
                "dev_end_date_cap": "2026-07-17",
                "rules_version": "edge_gate_rules_v2",
                "phase4_playbooks": [
                    {
                        "playbook_id": "M1_GAP_AND_GO",
                        "decision": "REJECTED",
                        "oos_trades": 843,
                        "net_exp_bps": 4.85,
                        "profit_factor": 1.03,
                        "stress_2x_net_bps": -1.19,
                        "max_year_profit_share": 1.0,
                        "beats_coin_toss": True,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    arena = PaperArena(tmp_path / "paper_arena.db")
    paths = AlphaRDAgentPaths(
        rd_dir=rd_dir,
        variant_queue_path=q_path,
        hypothesis_store_path=h_path,
        phase4_v2_summary_path=p4_path,
        phase2_health_path=tmp_path / "p2.json",
        phase3_report_path=tmp_path / "p3.json",
        trial_ledger_path=tmp_path / "trial_ledger.jsonl",
        arena_db_path=tmp_path / "paper_arena.db",
    )

    mock_output = json.dumps(
        {
            "diagnosis": "M1_GAP_AND_GO failed 2x slippage and yearly profit concentration.",
            "arxiv_takeaways": ["Intraday gap momentum decays after 120m."],
            "proposals": [
                {"template_id": "M1_GAP_AND_GO", "rationale": "ML attempt", "use_ml": True, "params": {"target_reward_risk": 2.0}},
                {"template_id": "M1_GAP_AND_GO", "rationale": "Holdout leak", "holdout_allowed": True, "params": {"target_reward_risk": 2.0}},
                {"template_id": "COIN_TOSS", "rationale": "Benchmark", "params": {"target_reward_risk": 1.5}},
                {"template_id": "M1_GAP_AND_GO", "rationale": "Out of bounds", "params": {"target_reward_risk": 9.9}},
                {"template_id": "M1_GAP_AND_GO", "rationale": "Tighter hold & higher RR", "params": {"target_reward_risk": 2.1, "max_holding_minutes": 180.0}},
            ],
            "next_step": "Run post-market scheduler on queued variant.",
        }
    )
    fake = _FakeGeminiClient([mock_output])
    llm = LLMClient(
        LLMConfig(
            provider="gemini",
            gemini_api_key="AIzaSyFakeKeyForUnitTest000000000",
            daily_call_cap=10,
            usage_log_path=tmp_path / "usage.json",
            secret_literals=("TOP_SECRET_BROKER_TOKEN",),
        ),
        sleep_fn=lambda _s: None,
        gemini_client_factory=lambda _k: fake,
    )
    arxiv_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><title>Intraday Order Flow Paper</title><summary>Short summary.</summary><published>2026-12-20T00:00:00Z</published></entry>
    </feed>"""

    agent = AlphaRDAgent(paths=paths, llm_client=llm, arena=arena, arxiv_http_get=lambda _u, _t: arxiv_xml)
    now_dt = datetime(2026, 12, 26, 16, 30, tzinfo=IST)
    memo = agent.run_cycle(now_ist=now_dt, fetch_arxiv=True, thinking_level="MEDIUM")

    assert memo["fallback_used"] is False
    assert memo["firewall_verified"] is True
    assert memo["use_ml"] is False
    assert len(memo["accepted_proposals"]) == 1
    assert memo["accepted_proposals"][0]["template_id"] == "M1_GAP_AND_GO"
    assert len(memo["rejected_proposals"]) == 4
    rej_reasons = {r["reason"] for r in memo["rejected_proposals"]}
    assert "FORBIDDEN_USE_ML" in rej_reasons
    assert "FORBIDDEN_HOLDOUT_ALLOWED" in rej_reasons
    assert "FORBIDDEN_COIN_TOSS" in rej_reasons
    assert any("OUT_OF_BOUNDS" in r for r in rej_reasons)
    assert paths.latest_memo_path.exists()
    assert paths.journal_path.exists()
    assert "TOP_SECRET_BROKER_TOKEN" not in fake.models.calls[0]["contents"]

    # Fill remaining weekly quota (9 more -> 10/10 total) and confirm 11th proposal is rejected by quota
    vq = BoundedVariantQueue(q_path, hypothesis_store=HypothesisStore(h_path))
    for i in range(9):
        vq.enqueue_variant("M1_ORB_WIDE", params={"target_reward_risk": 1.1 + i * 0.1}, source="auto_queue", now_ist=now_dt)
    assert vq.weekly_auto_used(now_ist=now_dt) == 10

    memo2 = agent.run_cycle(now_ist=now_dt, offline=True, fetch_arxiv=False)
    assert memo2["weekly_quota_used"] == 10
    assert len(memo2["accepted_proposals"]) == 0
    assert any("WEEKLY_QUOTA_EXCEEDED" in str(r.get("reason")) for r in memo2["rejected_proposals"])

    # Protected repo files & holdout lock remained byte-identical
    for p, h in hashes_before.items():
        assert hashlib.sha256(p.read_bytes()).hexdigest() == h
    assert not Path("experiments/holdout_consumed.json").exists()


def test_maahi_ceo_brief_endpoint_and_chat_routing(tmp_path: Path) -> None:
    assert is_ceo_brief_query("give me daily report") is True
    assert is_ceo_brief_query("status") is True
    assert is_ceo_brief_query("what did you test") is True
    assert is_ceo_brief_query("best strategy") is True
    assert is_ceo_brief_query("tell me a joke") is False

    arena = PaperArena(tmp_path / "arena.db")
    rd_memo_path = tmp_path / "latest_rd_memo.json"
    rd_memo_path.write_text(
        json.dumps(
            {
                "date_ist": "2026-12-26",
                "diagnosis": "Gap Runner led Dev (+4.85 bps) but needs 2x slippage cushion.",
                "accepted_proposals": [{"template_id": "M1_GAP_AND_GO"}],
                "rejected_proposals": [],
            }
        ),
        encoding="utf-8",
    )
    svc = CeoBriefService(cache_ttl_sec=300.0)
    fake = _FakeGeminiClient(["1. Paper Mode locked.\n2. Old Guard active.\n3. Gap Runner diagnosed.\n4. Zero alerts.\n5. None."])
    llm = LLMClient(
        LLMConfig(provider="gemini", gemini_api_key="AIzaSyFakeKeyForUnitTest000000000", usage_log_path=tmp_path / "u.json"),
        sleep_fn=lambda _s: None,
        gemini_client_factory=lambda _k: fake,
    )

    brief_live = svc.build_brief(
        llm_client=llm,
        arena=arena,
        arena_db_path=tmp_path / "arena.db",
        variant_queue_path=tmp_path / "vq.json",
        hypothesis_store_path=tmp_path / "h.jsonl",
        rd_memo_path=rd_memo_path,
        paper_cert_path=tmp_path / "cert.jsonl",
        holdout_consumed_path=tmp_path / "holdout_consumed.json",
    )
    assert brief_live["fallback_used"] is False and brief_live["cached"] is False
    assert brief_live["facts"]["safety"]["holdout_untouched"] is True
    assert brief_live["facts"]["alpha_rd"]["memo_diagnosis"].startswith("Gap Runner")
    # Second call hits 5-minute TTL cache
    brief_cached = svc.build_brief(
        llm_client=llm,
        arena=arena,
        arena_db_path=tmp_path / "arena.db",
        variant_queue_path=tmp_path / "vq.json",
        hypothesis_store_path=tmp_path / "h.jsonl",
        rd_memo_path=rd_memo_path,
        paper_cert_path=tmp_path / "cert.jsonl",
        holdout_consumed_path=tmp_path / "holdout_consumed.json",
    )
    assert brief_cached["cached"] is True and len(fake.models.calls) == 1

    # Offline deterministic fallback returns grounded 5 bullets
    brief_off = svc.build_brief(
        llm_client=llm,
        offline=True,
        force_refresh=True,
        arena=arena,
        arena_db_path=tmp_path / "arena.db",
        variant_queue_path=tmp_path / "vq.json",
        hypothesis_store_path=tmp_path / "h.jsonl",
        rd_memo_path=rd_memo_path,
        paper_cert_path=tmp_path / "cert.jsonl",
        holdout_consumed_path=tmp_path / "holdout_consumed.json",
    )
    assert brief_off["fallback_used"] is True and len(brief_off["bullets"]) == 5

    # Live HTTP GET /api/maahi/ceo_brief through desktop/server.py
    server = create_desktop_server(
        desktop_app=DesktopApplication(),
        host="127.0.0.1",
        port=0,
        snapshot_path=tmp_path / "operator_snapshot.json",
    )
    import threading
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        port = server.server_address[1]
        with urlopen(f"http://127.0.0.1:{port}/api/maahi/ceo_brief?offline=1", timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
        assert len(data["bullets"]) == 5
        assert "Desk Status & Safety Locks" in data["brief_text"]
        assert data["facts"]["safety"]["holdout_untouched"] is True
    finally:
        server.shutdown()
        server.server_close()
