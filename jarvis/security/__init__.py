"""Reliability, security, and observability subsystem for Jarvis (Module Group G).

Modules:
- G01: Authentication and Local Access Control (access_control.py)
- G02: Secrets and Configuration Manager (secrets_manager.py)
- G03: Structured Logs and Audit Trail (audit_trail.py)
- G04: Failure Recovery and Health Checks (resilience.py)
"""

from .access_control import LocalAccessControl, UserRole, SessionToken, AuthDecision
from .secrets_manager import SecretsManager, EnvironmentConfigStatus
from .audit_trail import StructuredAuditTrail, ChainedAuditEntry
from .resilience import ResilienceManager, SystemHealthState, HealthStatus, CircuitBreaker, CircuitState

__all__ = [
    "LocalAccessControl",
    "UserRole",
    "SessionToken",
    "AuthDecision",
    "SecretsManager",
    "EnvironmentConfigStatus",
    "StructuredAuditTrail",
    "ChainedAuditEntry",
    "ResilienceManager",
    "SystemHealthState",
    "HealthStatus",
    "CircuitBreaker",
    "CircuitState",
]

