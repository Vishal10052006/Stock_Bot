"""Unit tests for JARVIS-A01 — Desktop Shell Integration.

Verifies:
1. JarvisDesktopApplication composition, navigation, and view ordering.
2. Read models for Task Journal & Scheduler (`build_task_dashboard`).
3. Read models for Memory Subsystem (`build_memory_dashboard`).
4. Graceful handling of None / unavailable services.
5. Strict observation-only authority and live broker fail-closed safety.
6. HTML template integrity and XSS sanitization contracts.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import pytest

from desktop.application import DesktopApplication, DesktopSnapshot, JarvisDesktopApplication
from desktop.read_models import (
    MemoryDashboardState,
    TaskDashboardState,
    build_memory_dashboard,
    build_task_dashboard,
)
from jarvis.core.audit import AuditLog
from jarvis.memory.models import MemoryCategory, MemoryRecord
from jarvis.memory.service import MemoryService
from jarvis.memory.store import MemoryStore
from jarvis.tasks.journal import TaskJournal
from jarvis.tasks.models import TaskRecord, TaskState, TaskType
from jarvis.tasks.service import TaskService


@pytest.fixture
def memory_service() -> MemoryService:
    store = MemoryStore(":memory:")
    audit = AuditLog(":memory:")
    svc = MemoryService(store, audit)
    now = datetime.now(timezone.utc)
    # Seed a couple records
    r1 = MemoryRecord(
        memory_id="mem_pref_1",
        category=MemoryCategory.USER_PREFERENCE,
        summary="User risk limit 2%",
        content={"max_risk_pct": 2.0},
        created_at=now,
        updated_at=now,
        source="user_settings",
        user_approved=True,
    )
    r2 = MemoryRecord(
        memory_id="mem_obs_1",
        category=MemoryCategory.KNOWLEDGE_REFERENCE,
        summary="Observation on NIFTY breakout",
        content={"breakout_level": 24000},
        created_at=now,
        updated_at=now,
        source="market_scanner",
    )
    svc.store(r1)
    svc.store(r2)
    return svc


@pytest.fixture
def task_service() -> TaskService:
    journal = TaskJournal(":memory:")
    svc = TaskService(journal)
    # Seed a few tasks in different states
    t1 = svc.create_task(
        task_type=TaskType.RESEARCH_INGESTION,
        description="Research NIFTY volume",
    )
    t2 = svc.create_task(
        task_type=TaskType.PAPER_PORTFOLIO_REVIEW,
        description="Review paper holdings",
    )
    svc.transition_state(t2.task_id, TaskState.RUNNING)
    svc.transition_state(t2.task_id, TaskState.COMPLETED, result_summary="all good")
    return svc


class TestJarvisDesktopShell:
    """Verifies Jarvis desktop shell composition and views."""

    def test_jarvis_application_view_order(self) -> None:
        app = JarvisDesktopApplication()
        snapshot = app.snapshot()

        assert snapshot.authority == "OBSERVATION_ONLY"
        assert len(snapshot.views) == 13
        assert "tasks" in snapshot.views
        assert "memory" in snapshot.views
        assert tuple(snapshot.views)[0] == "scanner"
        assert tuple(snapshot.views)[-2:] == ("tasks", "memory")

    def test_desktop_application_backward_compatibility(self) -> None:
        """Standard DesktopApplication without jarvis flag retains exact 11 views."""
        app = DesktopApplication()
        snapshot = app.snapshot()
        assert len(snapshot.views) == 11
        assert "tasks" not in snapshot.views
        assert "memory" not in snapshot.views

        # But if include_jarvis=True, it includes them
        jarvis_app = DesktopApplication(include_jarvis=True)
        jarvis_snapshot = jarvis_app.snapshot()
        assert len(jarvis_snapshot.views) == 13
        assert "tasks" in jarvis_snapshot.views
        assert "memory" in jarvis_snapshot.views

    def test_navigation_state_activation(self) -> None:
        app = JarvisDesktopApplication()
        nav = app.shell.snapshot()
        assert nav["active_view"] == "scanner"

        app.shell.activate("tasks")
        nav_after = app.shell.snapshot()
        assert nav_after["active_view"] == "tasks"

        app.shell.activate("memory")
        nav_memory = app.shell.snapshot()
        assert nav_memory["active_view"] == "memory"


class TestTaskDashboardReadModel:
    """Verifies TaskDashboardState and build_task_dashboard."""

    def test_build_task_dashboard_unavailable_fallback(self) -> None:
        state = build_task_dashboard()
        assert isinstance(state, TaskDashboardState)
        assert state.status == "UNAVAILABLE"
        assert state.active_tasks == ()
        assert state.recent_tasks == ()
        assert state.scheduled_jobs == ()
        assert state.task_counts == {}
        assert state.authority == "OBSERVATION_ONLY"

        d = state.as_dict()
        assert d["status"] == "UNAVAILABLE"
        assert d["authority"] == "OBSERVATION_ONLY"

    def test_build_task_dashboard_with_service(self, task_service: TaskService) -> None:
        state = build_task_dashboard(task_service=task_service)
        assert state.status == "READY"
        assert len(state.active_tasks) == 1  # t1 is PENDING
        assert len(state.recent_tasks) == 1  # t2 is COMPLETED
        assert state.task_counts.get("PENDING") == 1
        assert state.task_counts.get("COMPLETED") == 1
        assert state.authority == "OBSERVATION_ONLY"

    def test_build_task_dashboard_with_scheduler_mock(self) -> None:
        class DummySchedulerAdapter:
            def list_scheduled_jobs(self):
                return [{"job_id": "job-1", "name": "daily_prep", "state": "ACTIVE"}]

        state = build_task_dashboard(scheduler_adapter=DummySchedulerAdapter())
        assert state.status == "READY"
        assert len(state.scheduled_jobs) == 1
        assert state.scheduled_jobs[0]["name"] == "daily_prep"


class TestMemoryDashboardReadModel:
    """Verifies MemoryDashboardState and build_memory_dashboard."""

    def test_build_memory_dashboard_unavailable_fallback(self) -> None:
        state = build_memory_dashboard()
        assert isinstance(state, MemoryDashboardState)
        assert state.status == "UNAVAILABLE"
        assert state.record_count == 0
        assert state.category_counts == {}
        assert state.health == {"status": "UNAVAILABLE"}
        assert state.authority == "OBSERVATION_ONLY"

    def test_build_memory_dashboard_with_service(self, memory_service: MemoryService) -> None:
        state = build_memory_dashboard(memory_service=memory_service)
        assert state.status == "READY"
        assert state.record_count == 2
        assert state.category_counts.get("USER_PREFERENCE") == 1
        assert state.category_counts.get("KNOWLEDGE_REFERENCE") == 1
        assert state.health["backend"] == "SQLITE"
        assert state.authority == "OBSERVATION_ONLY"
        assert len(state.recent_records) == 2

        d = state.as_dict()
        assert d["record_count"] == 2
        assert d["status"] == "READY"
        assert len(d["recent_records"]) == 2


class TestDesktopHtmlTemplate:
    """Verifies HTML template integrity and safety contracts."""

    def test_html_contains_jarvis_views_and_escaping(self) -> None:
        html_path = Path(__file__).resolve().parents[2] / "desktop" / "index.html"
        assert html_path.exists()
        content = html_path.read_text(encoding="utf-8")

        # Must contain escaping function
        assert "function esc(v)" in content

        # Tasks & Scheduler removed from sidebar navigation and renderer
        assert '["tasks","Tasks & Scheduler"]' not in content
        assert 'if(id==="tasks")' not in content
        assert "renderTasks" not in content

        # Must mention memory in default/allNames
        assert '["memory","Memory & Context"]' in content

        # Must contain renderer branches
        assert 'if(id==="memory")' in content
        assert 'function renderMemory(v)' in content
        assert 'Recent Memory Records' in content

        # Must preserve fail-closed live broker indicator
        assert "LIVE BROKER: LOCKED" in content
