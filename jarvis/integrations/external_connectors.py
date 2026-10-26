"""External Service Connectors for Module F04.

Provides read-only integrations for market/exchange calendar, local GitHub repository
status, and operator notification/email messaging.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
import subprocess
from typing import Any, Callable, Mapping, Sequence
from zoneinfo import ZoneInfo

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry
from market.data.historical.nse_calendar import NSETradingCalendar


@dataclass(frozen=True, slots=True)
class CalendarScheduleInfo:
    """Market calendar session and holiday state."""

    query_date: str
    is_trading_day: bool
    session_open: str | None
    session_close: str | None
    is_holiday: bool
    holiday_reason: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "query_date": self.query_date,
            "is_trading_day": self.is_trading_day,
            "session_open": self.session_open,
            "session_close": self.session_close,
            "is_holiday": self.is_holiday,
            "holiday_reason": self.holiday_reason,
        }


@dataclass(frozen=True, slots=True)
class GitStatusInfo:
    """Read-only status of the active project repository."""

    branch: str
    head_commit: str
    has_uncommitted_changes: bool
    recent_commits: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "branch": self.branch,
            "head_commit": self.head_commit,
            "has_uncommitted_changes": self.has_uncommitted_changes,
            "recent_commits": list(self.recent_commits),
        }


@dataclass(frozen=True, slots=True)
class OperatorAlert:
    """Outbound operator alert notification."""

    recipient: str
    subject: str
    body: str
    severity: str
    dispatched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "recipient": self.recipient,
            "subject": self.subject,
            "body": self.body,
            "severity": self.severity,
            "dispatched_at": self.dispatched_at.isoformat(),
        }


class ExternalServiceConnectors:
    """Integrates calendar, Git, and operator notification dispatch."""

    def __init__(
        self,
        *,
        calendar: NSETradingCalendar | None = None,
        git_runner: Callable[[list[str]], str] | None = None,
        notification_sink: Callable[[OperatorAlert], bool] | None = None,
    ) -> None:
        self._calendar = calendar or NSETradingCalendar()
        self._git_runner = git_runner or self._default_git_runner
        self._notification_sink = notification_sink or (lambda alert: True)
        self._sent_alerts: list[OperatorAlert] = []

    @staticmethod
    def _default_git_runner(cmd: list[str]) -> str:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        return proc.stdout.strip()

    def get_market_calendar(self, target_date: date | str | None = None) -> CalendarScheduleInfo:
        """Query exchange session state and holidays for target date."""
        if target_date is None:
            ist = ZoneInfo("Asia/Kolkata")
            t_date = datetime.now(timezone.utc).astimezone(ist).date()
        elif isinstance(target_date, str):
            t_date = date.fromisoformat(target_date)
        else:
            t_date = target_date

        session = self._calendar.get_session(t_date)
        if session:
            return CalendarScheduleInfo(
                query_date=t_date.isoformat(),
                is_trading_day=True,
                session_open=session.open_time.isoformat(),
                session_close=session.close_time.isoformat(),
                is_holiday=False,
                holiday_reason=None,
            )
        else:
            is_weekend = t_date.weekday() >= 5
            return CalendarScheduleInfo(
                query_date=t_date.isoformat(),
                is_trading_day=False,
                session_open=None,
                session_close=None,
                is_holiday=not is_weekend,
                holiday_reason="Weekend" if is_weekend else "Exchange Holiday",
            )

    def get_git_status(self) -> GitStatusInfo:
        """Inspect read-only local git status and commit lineage."""
        branch = self._git_runner(["git", "rev-parse", "--abbrev-ref", "HEAD"]) or "unknown"
        head_commit = self._git_runner(["git", "rev-parse", "--short", "HEAD"]) or "unknown"
        status_out = self._git_runner(["git", "status", "--porcelain"])
        has_uncommitted = bool(status_out)
        log_out = self._git_runner(["git", "log", "-n", "3", "--oneline"])
        recent = tuple(line for line in log_out.splitlines() if line.strip())

        return GitStatusInfo(
            branch=branch,
            head_commit=head_commit,
            has_uncommitted_changes=has_uncommitted,
            recent_commits=recent,
        )

    def send_operator_notification(
        self,
        subject: str,
        body: str,
        recipient: str = "operator@local",
        severity: str = "INFO",
    ) -> OperatorAlert:
        """Format and dispatch structured notification to operator channel."""
        valid_severities = {"INFO", "WARNING", "CRITICAL"}
        norm_severity = severity.upper().strip()
        if norm_severity not in valid_severities:
            norm_severity = "INFO"

        alert = OperatorAlert(
            recipient=recipient.strip(),
            subject=subject.strip(),
            body=body.strip(),
            severity=norm_severity,
        )
        self._sent_alerts.append(alert)
        self._notification_sink(alert)
        return alert

    @property
    def sent_alerts(self) -> list[OperatorAlert]:
        return list(self._sent_alerts)

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module F04 tools with the Jarvis ToolRegistry."""

        def calendar_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            target_d = params.get("date")
            info = self.get_market_calendar(str(target_d) if target_d else None)
            return info.as_dict()

        def git_status_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            info = self.get_git_status()
            return info.as_dict()

        def notify_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            subject = str(params.get("subject", "Jarvis Alert")).strip()
            body = str(params.get("body", "")).strip()
            sev = str(params.get("severity", "INFO")).strip()
            alert = self.send_operator_notification(subject=subject, body=body, severity=sev)
            return {"status": "DISPATCHED", "alert": alert.as_dict()}

        registry.register(
            ToolDefinition(
                tool_id="calendar_schedule_query",
                name="calendar_schedule_query",
                description="Query exchange trading sessions, market timings, and holidays.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(
                    ToolParameter("date", str, "Optional ISO date (YYYY-MM-DD)", required=False, default=None),
                ),
                handler=calendar_handler,
                is_idempotent=True,
            )
        )

        registry.register(
            ToolDefinition(
                tool_id="github_project_status",
                name="github_project_status",
                description="Query active git branch, commit hash, and working tree cleanliness.",
                tier=PermissionTier.READ_ONLY_OBSERVATION,
                parameters=(),
                handler=git_status_handler,
                is_idempotent=True,
            )
        )

        registry.register(
            ToolDefinition(
                tool_id="operator_notification_send",
                name="operator_notification_send",
                description="Dispatch a structured alert or update to the operator channel.",
                tier=PermissionTier.DESKTOP_SYSTEM,
                parameters=(
                    ToolParameter("subject", str, "Brief summary subject", required=True),
                    ToolParameter("body", str, "Message body text", required=True),
                    ToolParameter("severity", str, "Severity level (INFO, WARNING, CRITICAL)", required=False, default="INFO"),
                ),
                handler=notify_handler,
                is_idempotent=False,
            )
        )

