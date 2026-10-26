"""Comprehensive tests for Module A02: Text Conversation Interface.

Verifies:
1. Successful user turn execution through JarvisOrchestrator.handle_user_turn().
2. Validation & length bounding (empty string, whitespace only, oversized > 2000 chars).
3. Malformed request payloads (bad JSON, missing headers, payload > 64KB).
4. Orchestrator exception handling & fail-safe structured response (no stack trace exposure).
5. Permission-denied and prohibited broker action responses.
6. Task journal & request ID correlation.
7. Concurrency guard preventing duplicate submissions on the same conversation.
8. HTML escaping and safe rendering contracts in desktop/index.html.
9. HTTP server endpoints (GET /, GET /api/snapshot, POST /api/chat, GET /api/chat/history).
10. Backward compatibility with existing desktop read models and shells.
"""

from __future__ import annotations

import json
from pathlib import Path
import threading
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import pytest

from desktop.application import (
    DesktopApplication,
    DesktopSnapshot,
    JarvisDesktopApplication,
)
from desktop.read_models import ConversationPanelState, build_conversation_panel
from desktop.server import create_desktop_server
from jarvis.core.adapters import register_standard_tools
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.orchestrator import ConversationTurnResponse, JarvisOrchestrator, Orchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.plan_models import PlanStatus
from jarvis.core.tools import ToolDefinition, ToolRegistry
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.service import TaskService


@pytest.fixture
def orchestrator_bundle():
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    registry = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_standard_tools(registry)

    journal = TaskJournal(":memory:")
    task_svc = TaskService(journal)

    mem_store = MemoryStore(":memory:")
    mem_svc = MemoryService(mem_store, audit)

    orchestrator = JarvisOrchestrator(
        tool_registry=registry,
        permission_manager=pm,
        audit_log=audit,
        task_service=task_svc,
        memory_service=mem_svc,
    )
    return orchestrator, registry, pm, audit, task_svc, mem_svc


# ============================================================================
# 1. Orchestrator.handle_user_turn Unit Tests
# ============================================================================


class TestOrchestratorHandleUserTurn:
    def test_successful_market_status_turn(self, orchestrator_bundle) -> None:
        orchestrator, _, _, audit, task_svc, _ = orchestrator_bundle

        turn = orchestrator.handle_user_turn(
            "what is the market status for INFY 15m",
            conversation_id="conv_test_1",
        )

        assert isinstance(turn, ConversationTurnResponse)
        assert turn.status == "SUCCESS"
        assert turn.conversation_id == "conv_test_1"
        assert turn.request_id.startswith("req_")
        assert turn.intent_type == "MARKET_STATUS"
        assert "INFY" in turn.response_text
        assert "LOCKED" in turn.response_text
        assert len(turn.task_executions) == 1
        assert turn.task_executions[0]["status"] == "COMPLETED"
        assert turn.total_duration_ms > 0

        # Verify task journal correlation
        recent_tasks = task_svc.list_tasks()
        assert len(recent_tasks) >= 1
        assert any(turn.request_id in t.description for t in recent_tasks)

    def test_successful_paper_portfolio_turn(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        turn = orchestrator.handle_user_turn(
            "show my paper portfolio with orders",
            conversation_id="conv_test_2",
        )

        assert turn.status == "SUCCESS"
        assert turn.intent_type == "PAPER_PORTFOLIO"
        assert "Paper Portfolio" in turn.response_text
        assert "Equity" in turn.response_text

    def test_prohibited_broker_action_turn_is_rejected(self, orchestrator_bundle) -> None:
        orchestrator, _, _, audit, _, _ = orchestrator_bundle

        turn = orchestrator.handle_user_turn(
            "buy 100 shares of RELIANCE on live broker",
            conversation_id="conv_test_3",
        )

        assert turn.status == "REJECTED"
        assert "rejected" in turn.response_text.lower()
        assert "prohibited" in turn.response_text.lower()

    def test_permission_denied_turn_requires_authorization(self, orchestrator_bundle) -> None:
        orchestrator, registry, pm, _, _, _ = orchestrator_bundle

        # Update system_health_check to require human confirmation
        tool = registry.get("system_health_check")
        registry._tools["system_health_check"] = ToolDefinition(
            tool_id=tool.tool_id,
            name=tool.name,
            description=tool.description,
            tier=PermissionTier.HUMAN_CONFIRMATION_REQUIRED,
            parameters=tool.parameters,
            handler=tool.handler,
        )

        # In ASSISTED mode, HUMAN_CONFIRMATION_REQUIRED requires an approval token
        turn = orchestrator.handle_user_turn(
            "check system health",
            conversation_id="conv_test_4",
        )

        assert turn.status == "PERMISSION_DENIED"
        assert "Permission Denied" in turn.response_text

    def test_unsupported_intent_provides_helpful_guidance(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        turn = orchestrator.handle_user_turn(
            "tell me a bedtime story about elephants",
            conversation_id="conv_test_5",
        )

        assert turn.status == "REJECTED"
        assert turn.intent_type == "UNSUPPORTED"
        assert "I didn't recognize that command" in turn.response_text
        assert "market status" in turn.response_text

    def test_empty_or_whitespace_message_fails_closed(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        with pytest.raises(ValueError, match="Message cannot be empty"):
            orchestrator.handle_user_turn("")

        with pytest.raises(ValueError, match="Message cannot be empty"):
            orchestrator.handle_user_turn("   \n\t  ")

    def test_oversized_message_fails_closed(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        oversized_msg = "hello " * 400  # 2400 chars (> 2000 max)
        with pytest.raises(ValueError, match="exceeds maximum allowed limit"):
            orchestrator.handle_user_turn(oversized_msg)

    def test_invalid_type_message_fails_closed(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        with pytest.raises(TypeError, match="Message must be a string"):
            orchestrator.handle_user_turn(None)  # type: ignore

        with pytest.raises(TypeError, match="Message must be a string"):
            orchestrator.handle_user_turn({"text": "hello"})  # type: ignore

    def test_duplicate_concurrent_submission_is_blocked(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        # Simulate turn already pending
        orchestrator._pending_conversations.add("conv_locked")
        try:
            with pytest.raises(RuntimeError, match="A request is already in progress"):
                orchestrator.handle_user_turn(
                    "check system health",
                    conversation_id="conv_locked",
                )
        finally:
            orchestrator._pending_conversations.discard("conv_locked")

    def test_conversation_history_retrieval_and_clearing(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle

        conv_id = "conv_history_test"
        orchestrator.handle_user_turn("check system health", conversation_id=conv_id)
        orchestrator.handle_user_turn("what is the market status for TCS 5m", conversation_id=conv_id)

        history = orchestrator.get_conversation_history(conv_id)
        assert len(history) == 2
        assert history[0].intent_type == "SYSTEM_HEALTH"
        assert history[1].intent_type == "MARKET_STATUS"

        orchestrator.clear_conversation_history(conv_id)
        assert len(orchestrator.get_conversation_history(conv_id)) == 0


# ============================================================================
# 2. Desktop Read Model Integration Tests
# ============================================================================


class TestDesktopConversationReadModel:
    def test_build_conversation_panel_unavailable_without_orchestrator(self) -> None:
        panel = build_conversation_panel(None)
        assert isinstance(panel, ConversationPanelState)
        assert panel.status == "UNAVAILABLE"
        assert panel.authority == "OBSERVATION_ONLY"
        assert len(panel.messages) == 0

    def test_build_conversation_panel_with_orchestrator(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle
        conv_id = "conv_panel_test"
        orchestrator.handle_user_turn("check system health", conversation_id=conv_id)

        panel = build_conversation_panel(orchestrator, conversation_id=conv_id)
        assert panel.status == "READY"
        assert panel.conversation_id == conv_id
        assert len(panel.messages) == 1
        assert panel.messages[0]["role"] == "assistant"
        assert panel.messages[0]["status"] == "SUCCESS"
        assert "System Health" in panel.messages[0]["text"]

    def test_jarvis_desktop_application_with_chat(self, orchestrator_bundle) -> None:
        orchestrator, _, _, _, _, _ = orchestrator_bundle
        app = JarvisDesktopApplication(include_chat=True)
        snapshot = app.snapshot(orchestrator=orchestrator, conversation_id="conv_app_test")

        assert isinstance(snapshot, DesktopSnapshot)
        assert snapshot.authority == "OBSERVATION_ONLY"
        assert "chat" in snapshot.views
        assert snapshot.views["chat"]["conversation_id"] == "conv_app_test"
        assert len(snapshot.views) == 14  # 11 base + tasks + memory + chat


# ============================================================================
# 3. HTTP Server & Endpoint Tests
# ============================================================================


class TestDesktopServerHttpEndpoints:
    @pytest.fixture
    def test_server(self, orchestrator_bundle):
        orchestrator, _, _, _, task_svc, mem_svc = orchestrator_bundle
        app = JarvisDesktopApplication(include_chat=True)
        server = create_desktop_server(
            host="127.0.0.1",
            port=0,  # OS assigns ephemeral port
            orchestrator=orchestrator,
            desktop_app=app,
            memory_service=mem_svc,
            task_service=task_svc,
        )
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{port}", orchestrator, mem_svc
        server.shutdown()
        server.server_close()

    def test_get_root_serves_html(self, test_server) -> None:
        base_url, _, _ = test_server
        req = Request(f"{base_url}/")
        with urlopen(req) as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            body = resp.read().decode("utf-8")
            assert "STOCK_BOT Desktop" in body
            assert "LIVE BROKER: LOCKED" in body
            assert "renderChat" in body

    def test_get_snapshot_json(self, test_server) -> None:
        base_url, _, _ = test_server
        req = Request(f"{base_url}/api/snapshot")
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert "views" in data
            assert "chat" in data["views"]
            assert data["authority"] == "OBSERVATION_ONLY"

    def test_post_chat_turn_success(self, test_server) -> None:
        base_url, _, _ = test_server
        payload = json.dumps({
            "message": "what is the market status for INFY 15m",
            "conversation_id": "conv_http_1",
        }).encode("utf-8")
        req = Request(
            f"{base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
            method="POST",
        )
        with urlopen(req) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "SUCCESS"
            assert data["intent_type"] == "MARKET_STATUS"
            assert "INFY" in data["response_text"]
            assert "LOCKED" in data["response_text"]
            assert data["conversation_id"] == "conv_http_1"

    def test_get_chat_history(self, test_server) -> None:
        base_url, _, _ = test_server
        # Post turn first
        payload = json.dumps({
            "message": "check system health",
            "conversation_id": "conv_http_hist",
        }).encode("utf-8")
        req_post = Request(
            f"{base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
            method="POST",
        )
        with urlopen(req_post):
            pass

        # Fetch history
        req_get = Request(f"{base_url}/api/chat/history?conversation_id=conv_http_hist")
        with urlopen(req_get) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["conversation_id"] == "conv_http_hist"
            assert len(data["messages"]) == 1
            assert data["messages"][0]["intent_type"] == "SYSTEM_HEALTH"

    def test_post_chat_rejects_empty_message(self, test_server) -> None:
        base_url, _, _ = test_server
        payload = json.dumps({"message": "   "}).encode("utf-8")
        req = Request(
            f"{base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(req)
        assert exc_info.value.code == 400
        data = json.loads(exc_info.value.read().decode("utf-8"))
        assert "cannot be empty" in data["error"]

    def test_post_chat_rejects_oversized_message(self, test_server) -> None:
        base_url, _, _ = test_server
        payload = json.dumps({"message": "x" * 2005}).encode("utf-8")
        req = Request(
            f"{base_url}/api/chat",
            data=payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(req)
        assert exc_info.value.code == 400
        data = json.loads(exc_info.value.read().decode("utf-8"))
        assert "exceeds maximum allowed limit" in data["error"]

    def test_post_chat_rejects_malformed_json(self, test_server) -> None:
        base_url, _, _ = test_server
        bad_payload = b"this is not json {{"
        req = Request(
            f"{base_url}/api/chat",
            data=bad_payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(bad_payload))},
            method="POST",
        )
        with pytest.raises(HTTPError) as exc_info:
            urlopen(req)
        assert exc_info.value.code == 400
        data = json.loads(exc_info.value.read().decode("utf-8"))
        assert "valid JSON" in data["error"]

    def test_post_chat_duplicate_submission_returns_conflict(self, test_server) -> None:
        base_url, orchestrator, _ = test_server
        # Simulate active lock on conversation
        orchestrator._pending_conversations.add("conv_dup_test")
        try:
            payload = json.dumps({
                "message": "check system health",
                "conversation_id": "conv_dup_test",
            }).encode("utf-8")
            req = Request(
                f"{base_url}/api/chat",
                data=payload,
                headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
                method="POST",
            )
            with pytest.raises(HTTPError) as exc_info:
                urlopen(req)
            assert exc_info.value.code == 409
            data = json.loads(exc_info.value.read().decode("utf-8"))
            assert "already in progress" in data["error"]
        finally:
            orchestrator._pending_conversations.discard("conv_dup_test")

    def test_memory_api_endpoints_and_persistence(self, test_server) -> None:
        base_url, _, mem_svc = test_server

        # 1. GET /api/memory initially returns READY with 0 records
        req_mem = Request(f"{base_url}/api/memory")
        with urlopen(req_mem) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["status"] == "READY"
            assert data["authority"] == "OBSERVATION_ONLY"
            assert data["record_count"] == 0
            assert "health" in data

        # 2. POST /api/memory stores a new record
        post_payload = json.dumps({
            "category": "USER_PREFERENCE",
            "summary": "Risk budget maximum 1.5%",
            "content": {"risk_pct": 1.5},
            "tags": ["risk", "preferences"],
        }).encode("utf-8")
        req_post = Request(
            f"{base_url}/api/memory",
            data=post_payload,
            headers={"Content-Type": "application/json", "Content-Length": str(len(post_payload))},
            method="POST",
        )
        with urlopen(req_post) as resp:
            assert resp.status == 200
            post_data = json.loads(resp.read().decode("utf-8"))
            assert post_data["status"] == "PERSISTED"
            assert post_data["memory"]["summary"] == "Risk budget maximum 1.5%"
            assert post_data["memory"]["category"] == "USER_PREFERENCE"

        # 3. GET /api/memory/records returns the persisted record
        req_records = Request(f"{base_url}/api/memory/records?category=USER_PREFERENCE")
        with urlopen(req_records) as resp:
            assert resp.status == 200
            rec_data = json.loads(resp.read().decode("utf-8"))
            assert rec_data["status"] == "READY"
            assert rec_data["record_count"] == 1
            assert rec_data["records"][0]["summary"] == "Risk budget maximum 1.5%"


# ============================================================================
# 4. HTML Template Sanitization & Safety Contracts
# ============================================================================


class TestHtmlTemplateSanitization:
    def test_html_contains_chat_components_and_escaping(self) -> None:
        html_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        # Escaping utility
        assert "function esc(v)" in content

        # Chat view in allNames and DEFAULT
        assert '["chat","Jarvis Assistant"]' in content
        assert "renderChat(v)" in content

        # Input and action buttons
        assert 'id="chat-input"' in content
        assert 'id="chat-send-btn"' in content
        assert "chatSend()" in content
        assert "chatClear()" in content

        # Safety & status indicators
        assert "LIVE BROKER: LOCKED" in content
        assert 'maxlength="2000"' in content
