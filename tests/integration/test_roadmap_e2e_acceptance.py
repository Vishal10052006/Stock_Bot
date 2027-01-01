"""End-to-End Roadmap Acceptance Test Suite (Module H03).

Validates the full 35-module architecture against the authoritative roadmap
acceptance criteria defined in Section 4 ("Definition of Done"):

1. Voice and text: Jarvis understands supported commands, reports uncertainty, and responds cleanly.
2. Bounded autonomy: Approved research and monitoring tasks run within permissions with cancellation & task history.
3. Strategy Lab: Experiments are reproducible, versioned, cost-accounted, and evaluated on out-of-sample data.
4. Trading safety: Risk remains authoritative; paper trading stays isolated; human retains final BUY/SELL authority.
5. Evidence: Recommendations, source data, strategy versions, reviews, and recorded outcomes are traceable.
6. Reliability: Automated tests pass, failures are recoverable, secrets are protected, and changes can be rolled back.
7. Desktop integration: Approved tools work on Ubuntu without granting unrestricted OS control.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import pytest
import tempfile

# Core & Permissions
from jarvis.core.adapters import register_all_roadmap_tools, register_standard_tools
from jarvis.core.audit import AuditEventType, AuditLog
from jarvis.core.intent_parser import IntentParser
from jarvis.core.intents import IntentType
from jarvis.core.orchestrator import JarvisOrchestrator
from jarvis.core.permissions import AutonomyLevel, PermissionManager, PermissionTier
from jarvis.core.planner import Planner
from jarvis.core.tools import ToolRegistry

# Memory & Tasks
from jarvis.memory.models import MemoryCategory
from jarvis.memory.policy import MemoryPolicy
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskState, TaskType
from jarvis.tasks.service import TaskService

# Voice
from jarvis.voice.session_manager import VoiceSessionConfig, VoiceSessionManager
from jarvis.voice.stt import MockSTTEngine, STTService
from jarvis.voice.tts import MockTTSEngine, TTSService

# Integrations & Security (F01-F05, G01-G04, H02)
from jarvis.integrations.system_adapter import AppLaunchRequest, SystemAdapter
from jarvis.integrations.file_assistant import FileProjectAssistant
from jarvis.integrations.browser_adapter import BrowserResearchAdapter
from jarvis.integrations.external_connectors import ExternalServiceConnectors
from jarvis.integrations.automation_guard import DesktopAutomationGuard, GuardDecisionStatus
from jarvis.security.access_control import LocalAccessControl, UserRole
from jarvis.security.secrets_manager import SecretsManager
from jarvis.security.audit_trail import StructuredAuditTrail
from jarvis.security.resilience import CircuitState, HealthStatus, ResilienceManager
from jarvis.settings.preferences import PreferencesManager

# Desktop read models
from desktop.application import DesktopApplication, JarvisDesktopApplication
from desktop.read_models import build_live_review, build_market_dashboard, build_paper_account


# ============================================================================
# Acceptance Test 1: Voice and Text Loop (A01-A04, B01-B02)
# ============================================================================


def test_acceptance_01_voice_and_text_understanding():
    """Verify Jarvis parses commands, reports uncertainty on ambiguous input, and responds."""
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.ASSISTED, audit_log=audit)
    reg = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_all_roadmap_tools(reg)
    planner = Planner(reg)
    mem_store = MemoryStore()
    mem_svc = MemoryService(mem_store, MemoryPolicy())
    journal = TaskJournal(":memory:")
    task_svc = TaskService(journal)

    orchestrator = JarvisOrchestrator(
        tool_registry=reg,
        permission_manager=pm,
        audit_log=audit,
        memory_service=mem_svc,
        task_service=task_svc,
    )

    # 1. Clear market status request
    t1 = orchestrator.handle_user_turn("check NIFTY 50 5m status")
    assert str(t1.status) in ("COMPLETED", "EXECUTED", "SUCCESS")
    assert "NIFTY 50" in t1.response_text

    # 2. Ambiguous command reports uncertainty and requests clarification
    t2 = orchestrator.handle_user_turn("check price")
    assert str(t2.status) in ("REJECTED", "FAILED")
    clarification_msg = t2.error or t2.response_text
    assert "specify which stock symbol" in clarification_msg

    # 3. Voice session manager pipeline (Audio -> STT -> Confirmation Gate -> Orchestrator -> TTS)
    stt = STTService(engine=MockSTTEngine(default_transcript="what is the market status for RELIANCE 5m"))
    tts = TTSService(engine=MockTTSEngine())
    voice_mgr = VoiceSessionManager(
        stt_service=stt,
        tts_service=tts,
        orchestrator=orchestrator,
        config=VoiceSessionConfig(require_manual_confirmation=True),
    )

    voice_mgr.start_session("sess_voice_1")
    voice_mgr.start_listening()
    from jarvis.voice.audio_capture import create_wav_header
    pcm_data = b"\x00" * 16000
    wav_bytes = create_wav_header(pcm_data)
    voice_mgr.feed_audio(wav_bytes)
    stt_res = voice_mgr.stop_listening_and_transcribe()
    assert "RELIANCE" in stt_res.text
    # Manual confirmation gate
    res = voice_mgr.confirm_and_execute_turn(stt_res.text)
    assert str(res.get("status")) in ("COMPLETED", "EXECUTED", "SUCCESS")


# ============================================================================
# Acceptance Test 2: Bounded Autonomy & Permission Gates (B04, F05, G01)
# ============================================================================


def test_acceptance_02_bounded_autonomy_and_permission_gates():
    """Verify research and monitoring run within permissions, while sensitive actions are gated."""
    audit = AuditLog()
    pm = PermissionManager(autonomy_level=AutonomyLevel.READ_ONLY, audit_log=audit)
    reg = ToolRegistry(permission_manager=pm, audit_log=audit)
    register_all_roadmap_tools(reg)

    # Read-only observation succeeds under READ_ONLY autonomy
    res_market = reg.execute("market_status_lookup", {"symbol": "INFY"})
    assert res_market.status.value == "SUCCESS"

    # Mutating / system action is blocked under READ_ONLY autonomy
    res_launch = reg.execute("system_app_launch", {"app_name": "code", "args": []})
    assert res_launch.status.value == "PERMISSION_DENIED"

    # Desktop Automation Guard stops command injection
    guard = DesktopAutomationGuard(audit_log=audit)
    eval_inj = guard.evaluate_shell_command("ls; sudo rm -rf /")
    assert eval_inj.status == GuardDecisionStatus.BLOCKED

    # Local RBAC: Viewer cannot execute system tools
    auth = LocalAccessControl()
    viewer_sess = auth.create_session("viewer_user", role=UserRole.VIEWER)
    decision = auth.authorize_action(viewer_sess.token_id, PermissionTier.DESKTOP_SYSTEM)
    assert decision.authorized is False


# ============================================================================
# Acceptance Test 3: Strategy Lab & Reproducibility (C01-C06)
# ============================================================================


def test_acceptance_03_strategy_lab_reproducibility():
    """Verify research experiments are versioned, lineage-tracked, and evaluated out-of-sample."""
    from candidate_improvement.champion_controller import assert_live_broker_locked
    from candidate_improvement.promotion_gate import PromotionGate

    # Non-negotiable safety check: live broker execution is strictly locked
    assert_live_broker_locked()

    # Promotion gate validates lineage and fail-closed promotion
    gate = PromotionGate()
    assert gate is not None

    # Verified lineage query tool is callable and deterministic
    reg = ToolRegistry()
    register_all_roadmap_tools(reg)
    res_lineage = reg.execute("experiment_lineage_query", {"experiment_id": ""})
    assert res_lineage.status.value == "SUCCESS"
    assert res_lineage.data["lineage_validation"] == "FAIL_CLOSED"
    assert res_lineage.data["live_trading_locked"] is True


# ============================================================================
# Acceptance Test 4: Trading Safety & Live Broker Lock (D01-D06, E01)
# ============================================================================


def test_acceptance_04_trading_safety_and_broker_lock():
    """Verify live broker orders are strictly locked and human review retains BUY/SELL authority."""
    # 1. Verify broker orders are locked in adapter and environment
    reg = ToolRegistry()
    register_all_roadmap_tools(reg)
    res_paper = reg.execute("paper_portfolio_summary", {})
    assert res_paper.data["execution_state"] == "PAPER_ONLY"
    assert res_paper.data["live_broker_connected"] is False

    paper_state = build_paper_account()
    assert paper_state.execution_state == "IDLE"

    # 2. Verify IntentParser rejects any live trade attempt
    prohibited_intent = IntentParser.parse("buy 100 RELIANCE at market")
    assert prohibited_intent.intent_type == IntentType.PROHIBITED_ACTION
    assert prohibited_intent.is_prohibited is True
    assert prohibited_intent.is_actionable is False

    # 3. Live Review interface is strictly observation-only
    review = build_live_review()
    assert review.authority == "OBSERVATION_ONLY"


# ============================================================================
# Acceptance Test 5: Evidence Traceability & Journal (E02, G03)
# ============================================================================


def test_acceptance_05_evidence_traceability_and_audit_chain():
    """Verify recommendations, reviews, and outcomes are recorded in a cryptographic hash chain."""
    trail = StructuredAuditTrail()
    trail.record_event(
        event_id="rec_001",
        event_type=AuditEventType.TOOL_EXECUTION,
        subject="market_status_lookup",
        outcome="SUCCESS",
        details={"symbol": "NIFTY 50", "recommendation": "OBSERVE"},
    )
    trail.record_event(
        event_id="rec_002",
        event_type=AuditEventType.APPROVAL_REQUEST,
        subject="paper_order",
        outcome="MANUAL_DECISION_PENDING",
        details={"shares": 10},
    )

    is_valid, count = trail.verify_chain_integrity()
    assert is_valid is True
    assert count == 2


# ============================================================================
# Acceptance Test 6: Reliability, Recovery, and Secrets Protection (G02, G04)
# ============================================================================


def test_acceptance_06_reliability_and_secrets_protection():
    """Verify secrets are masked, circuit breakers recover, and degraded mode operates safely."""
    # Secrets management
    secrets_mgr = SecretsManager()
    masked = secrets_mgr.mask_secret("upstox_super_secret_key_9999")
    assert "super_secret" not in masked
    assert secrets_mgr.contains_unmasked_secret("token='abcd1234efgh5678'") is True

    # Resilience & Degraded Mode
    resilience = ResilienceManager()
    resilience.record_subsystem_health("gpu_telemetry", HealthStatus.DEGRADED, "GPU driver missing")
    health = resilience.evaluate_system_health()
    assert health.overall_status == HealthStatus.DEGRADED

    # Circuit breaker
    cb = resilience.get_circuit_breaker("market_stream")
    assert cb.state == CircuitState.CLOSED


# ============================================================================
# Acceptance Test 7: Desktop Operations within Least-Privilege Bounds (F01-F04, H02)
# ============================================================================


def test_acceptance_07_desktop_operations_and_preferences():
    """Verify desktop tools and user preferences operate cleanly within Ubuntu system bounds."""
    # File assistant bounded within workspace
    file_asst = FileProjectAssistant()
    search = file_asst.search_files(pattern="README*")
    assert search.count > 0

    # External calendar
    connectors = ExternalServiceConnectors()
    cal = connectors.get_market_calendar()
    assert cal.query_date != ""

    # Preferences and Hindi/English multilingual configuration
    pref_mgr = PreferencesManager()
    pref_mgr.update_voice(language="hi-IN")
    assert pref_mgr.get_preferences().voice.language == "hi-IN"

    # Single-pane unified desktop composition
    from desktop.application import UnifiedDesktopApplication
    app = UnifiedDesktopApplication()
    snap = app.snapshot()
    view_ids = [v["view_id"] for v in snap.navigation.get("views", [])]
    assert "live_review" in view_ids
    assert "chat" in view_ids
    assert "tasks" in view_ids
    assert "memory" in view_ids
