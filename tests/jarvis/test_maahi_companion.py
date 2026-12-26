"""Tests for OpenUltron-inspired MaahiCompanion, Privacy Shield, Fast-Paths, and Server Endpoints."""

from __future__ import annotations

import json
from pathlib import Path
import threading
from urllib.request import Request, urlopen

from desktop.server import create_desktop_server
from jarvis.integrations.maahi_companion import MaahiCompanion, redact_secrets


def test_redact_secrets_scrubs_sensitive_tokens():
    raw = (
        "key gsk_abcdef1234567890abcdef and nvapi-1234567890abcdef1234 "
        "and otp=482910 and card 4111 2222 3333 4444"
    )
    scrubbed = redact_secrets(raw)
    assert "gsk_" not in scrubbed
    assert "nvapi-" not in scrubbed
    assert "482910" not in scrubbed
    assert "4111" not in scrubbed
    assert "[REDACTED]" in scrubbed


def test_fast_paths_and_tool_grounding(tmp_path: Path):
    snap = tmp_path / "operator_snapshot.json"
    snap.write_text(
        json.dumps({
            "views": {
                "market": {"symbol": "HDFCBANK", "price": 865.50, "session_state": "OPEN"},
                "scanner": {"rows": [{"symbol": "HDFCBANK", "ltp": 865.50}]},
                "risk": {"gross_exposure": 0.0},
                "health": {"circuit_breaker": "CLOSED"},
            }
        }),
        encoding="utf-8",
    )
    comp = MaahiCompanion(snapshot_path=snap)

    t_res = comp.reply("what is the time")
    assert t_res["source"] == "local_fast_path"
    assert t_res["tool_used"] == "local.clock"
    assert "IST" in t_res["response_text"]

    m_res = comp.reply("what is 25 * 4")
    assert m_res["source"] == "local_fast_path"
    assert m_res["tool_used"] == "local.math"
    assert "100" in m_res["response_text"]

    p_res = comp.reply("price of HDFCBANK")
    assert p_res["source"] == "local_fast_path"
    assert p_res["tool_used"] == "stock_bot.market_data"
    assert "865.50" in p_res["response_text"]


def test_desktop_server_chat_provenance_and_tts_validation(tmp_path: Path):
    srv = create_desktop_server(host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        req = Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=json.dumps({"message": "what is 12 + 8", "conversation_id": "u1", "conversational": True}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        res = json.loads(urlopen(req).read().decode())
        assert res["status"] == "SUCCESS"
        assert res["intent_type"] == "CONVERSATION"
        assert res["companion_source"] == "local_fast_path"
        assert res["tool_used"] == "local.math"
        assert res["secrets_redacted"] is True
        assert "20" in res["response_text"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_system_audit_and_proxy_endpoints():
    srv = create_desktop_server(host="127.0.0.1", port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        audit = json.loads(urlopen(f"http://127.0.0.1:{port}/api/maahi/audit").read().decode())
        assert audit["live_broker_enabled"] is False
        assert audit["proxy_mode"] is False
        assert len(audit["findings"]) >= 3

        req = Request(
            f"http://127.0.0.1:{port}/api/maahi/proxy/regulate",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        reg = json.loads(urlopen(req).read().decode())
        assert reg["proxy_mode"] is True
        assert reg["live_broker_enabled"] is False
        assert len(reg["proxy_actions_taken"]) >= 1
    finally:
        srv.shutdown()
        srv.server_close()


def test_persistent_chat_and_episodic_memory(tmp_path: Path):
    c1 = MaahiCompanion(runtime_dir=tmp_path)
    c1.remember("SYSTEM_EVENT", "Paper trading session started with 1M capital")
    c1.record_chat_turn("conv_mem", "remember I prefer 2R minimum setups", "Noted! I will keep 2R minimum in mind.")

    # Simulate fresh instance after server restart
    c2 = MaahiCompanion(runtime_dir=tmp_path)
    hist = c2.load_chat_history("conv_mem")
    assert len(hist) == 2
    assert hist[0]["role"] == "user"
    assert "2R minimum" in hist[0]["content"]
    assert hist[1]["role"] == "assistant"

    recalled = c2.recall_memories("paper trading 2R")
    assert any("Paper trading session started" in r for r in recalled)
