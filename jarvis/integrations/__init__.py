"""Desktop operations and external service integrations for Jarvis (Module Group F).

Modules:
- F01: Ubuntu System Adapter (system_adapter.py)
- F02: File and Project Assistant (file_assistant.py)
- F03: Browser and Research Adapter (browser_adapter.py)
- F04: External Service Connectors (external_connectors.py)
- F05: Desktop Automation Guard (automation_guard.py)
"""

from .system_adapter import SystemAdapter, AppLaunchRequest, AppLaunchResult
from .file_assistant import FileProjectAssistant, FileReadResult, FileSearchResult, FileSummary
from .browser_adapter import BrowserResearchAdapter, SourcedResult, ResearchResponse
from .external_connectors import ExternalServiceConnectors, CalendarScheduleInfo, GitStatusInfo, OperatorAlert
from .automation_guard import DesktopAutomationGuard, GuardEvaluation, GuardActionType

__all__ = [
    "SystemAdapter",
    "AppLaunchRequest",
    "AppLaunchResult",
    "FileProjectAssistant",
    "FileReadResult",
    "FileSearchResult",
    "FileSummary",
    "BrowserResearchAdapter",
    "SourcedResult",
    "ResearchResponse",
    "ExternalServiceConnectors",
    "CalendarScheduleInfo",
    "GitStatusInfo",
    "OperatorAlert",
    "DesktopAutomationGuard",
    "GuardEvaluation",
    "GuardActionType",
]

