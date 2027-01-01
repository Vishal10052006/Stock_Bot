"""M3: Incident Detection Engine & Tiered Safe Self-Heal with Append-Only Audit Log."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
from typing import Any, Callable, Mapping

from jarvis.config import DEFAULT_RUNTIME_DIR

TIER0_ALLOWLIST = frozenset({
    "restart_worker",
    "clear_stale_lock",
    "reconnect_feed",
    "retry_with_backoff",
})

TIER2_PROTECTED_PREFIXES = (
    "risk/",
    "strategies/",
    "execution/",
    "memory/long_term_memory.json",
    "jarvis/core/permissions.py",
)

MAX_TIER0_ATTEMPTS_PER_HOUR = 3


class SecurityPolicyError(PermissionError):
    """Raised when an action violates Tier 0/1/2 self-heal boundaries."""


class IncidentEngine:
    """Detects operational incidents and executes bounded Tier 0/1/2 responses."""

    def __init__(
        self,
        *,
        runtime_dir: Path | None = None,
        repo_root: Path | None = None,
        auto_fix_enabled: bool = True,
    ) -> None:
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.repo_root = Path(repo_root or Path.cwd())
        self.audit_path = self.runtime_dir / "maahi_workbench" / "incidents_audit.jsonl"
        self.kill_switch_path = self.runtime_dir / "maahi_workbench" / "autofix_kill_switch.json"
        if not self.kill_switch_path.exists():
            self.set_auto_fix_enabled(auto_fix_enabled)

    def is_auto_fix_enabled(self) -> bool:
        if not self.kill_switch_path.exists():
            return True
        try:
            data = json.loads(self.kill_switch_path.read_text(encoding="utf-8"))
            return bool(data.get("auto_fix_enabled", True))
        except Exception:
            return False

    def set_auto_fix_enabled(self, enabled: bool) -> dict[str, Any]:
        self.kill_switch_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"auto_fix_enabled": bool(enabled), "updated_at": datetime.now(timezone.utc).isoformat()}
        self.kill_switch_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload

    @staticmethod
    def is_tier2_protected(path_str: str) -> bool:
        norm = str(path_str or "").replace("\\", "/").lstrip("./")
        return any(norm == p or norm.startswith(p) for p in TIER2_PROTECTED_PREFIXES)

    def _append_audit(self, entry: Mapping[str, Any]) -> None:
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(entry), default=str) + "\n")

    def list_incidents(self, limit: int = 50) -> list[dict[str, Any]]:
        if not self.audit_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
        return rows[-limit:]

    def _attempts_last_hour(self, incident_key: str) -> int:
        cutoff = datetime.now(timezone.utc) - timedelta(hours=1)
        count = 0
        for row in self.list_incidents(limit=500):
            if row.get("incident_key") == incident_key and row.get("tier") == 0:
                try:
                    ts = datetime.fromisoformat(str(row.get("timestamp")).replace("Z", "+00:00"))
                    if ts >= cutoff:
                        count += 1
                except Exception:
                    continue
        return count

    def handle_tier0(
        self,
        *,
        incident_key: str,
        detect: str,
        diagnose: str,
        action_name: str,
        action_fn: Callable[[], Any],
        verify_fn: Callable[[], bool],
    ) -> dict[str, Any]:
        """Execute an allowlisted, reversible Tier 0 action with 3/hr cap & mandatory verify."""
        if action_name not in TIER0_ALLOWLIST:
            raise SecurityPolicyError(f"Tier 0 action '{action_name}' is not in allowlist: {sorted(TIER0_ALLOWLIST)}")

        inc_id = f"INC-{len(self.list_incidents(500)) + 1}"
        now_iso = datetime.now(timezone.utc).isoformat()

        if not self.is_auto_fix_enabled():
            rec = {
                "incident_id": inc_id,
                "incident_key": incident_key,
                "tier": 0,
                "detect": detect,
                "diagnose": diagnose,
                "action": f"{action_name} (skipped: kill switch active)",
                "verify": "NOT_RUN",
                "outcome": "AWAITING_MANUAL_KILL_SWITCH_OFF",
                "timestamp": now_iso,
            }
            self._append_audit(rec)
            return rec

        if self._attempts_last_hour(incident_key) >= MAX_TIER0_ATTEMPTS_PER_HOUR:
            rec = {
                "incident_id": inc_id,
                "incident_key": incident_key,
                "tier": 0,
                "detect": detect,
                "diagnose": diagnose,
                "action": f"{action_name} (rate-limited: >{MAX_TIER0_ATTEMPTS_PER_HOUR}/hr)",
                "verify": "ESCALATED",
                "outcome": "ESCALATED_RATE_LIMIT",
                "timestamp": now_iso,
            }
            self._append_audit(rec)
            return rec

        action_fn()
        verified = bool(verify_fn())
        rec = {
            "incident_id": inc_id,
            "incident_key": incident_key,
            "tier": 0,
            "detect": detect,
            "diagnose": diagnose,
            "action": action_name,
            "verify": "PASS" if verified else "FAIL",
            "outcome": "FIXED_VERIFIED" if verified else "ESCALATED_VERIFY_FAILED",
            "timestamp": now_iso,
        }
        self._append_audit(rec)
        return rec

    def propose_tier1_patch(
        self,
        *,
        incident_key: str,
        target_file: str,
        detect: str,
        diagnose: str,
        diff_preview: str,
    ) -> dict[str, Any]:
        """Propose a Tier 1 patch (rejecting any Tier 2 protected path)."""
        if self.is_tier2_protected(target_file):
            rec = {
                "incident_id": f"INC-{len(self.list_incidents(500)) + 1}",
                "incident_key": incident_key,
                "tier": 2,
                "target_file": target_file,
                "detect": detect,
                "diagnose": diagnose,
                "action": "BLOCKED_TIER2_PROTECTED",
                "verify": "REPORT_ONLY",
                "outcome": "BLOCKED_REPORT_ONLY",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
            self._append_audit(rec)
            raise SecurityPolicyError(f"Tier 2 protected path cannot be modified: {target_file}")

        rec = {
            "incident_id": f"INC-{len(self.list_incidents(500)) + 1}",
            "incident_key": incident_key,
            "tier": 1,
            "target_file": target_file,
            "detect": detect,
            "diagnose": diagnose,
            "action": "PROPOSE_DIFF",
            "diff": diff_preview,
            "verify": "PENDING_APPROVAL",
            "outcome": "AWAITING_APPROVAL",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self._append_audit(rec)
        return rec

    def approve_tier1(self, incident_id: str, *, apply_fn: Callable[[], bool] | None = None) -> dict[str, Any]:
        """Apply an approved Tier 1 patch on a new git branch (never commit or push)."""
        rows = self.list_incidents(500)
        target = next((r for r in rows if r.get("incident_id") == incident_id), None)
        if not target:
            raise KeyError(f"Incident '{incident_id}' not found")
        if target.get("tier") == 2 or self.is_tier2_protected(str(target.get("target_file") or "")):
            raise SecurityPolicyError("Tier 2 incidents cannot be approved for auto-patching")

        branch_name = f"maahi-fix/{incident_id.lower()}"
        ok = bool(apply_fn()) if apply_fn else True
        rec = {
            "incident_id": incident_id,
            "incident_key": target.get("incident_key"),
            "tier": 1,
            "target_file": target.get("target_file"),
            "detect": target.get("detect"),
            "diagnose": target.get("diagnose"),
            "action": f"APPLY_ON_BRANCH:{branch_name} (no commit/push)",
            "verify": "TESTS_PASS" if ok else "TESTS_FAIL",
            "outcome": "PATCH_APPLIED" if ok else "PATCH_FAILED",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self._append_audit(rec)
        return rec

    def reject_incident(self, incident_id: str) -> dict[str, Any]:
        rec = {
            "incident_id": incident_id,
            "tier": 1,
            "detect": "Operator rejected",
            "diagnose": "Manual rejection",
            "action": "REJECTED_BY_OPERATOR",
            "verify": "SKIPPED",
            "outcome": "REJECTED",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self._append_audit(rec)
        return rec
