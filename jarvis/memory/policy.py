"""Privacy, consent, and eligibility policy rules for Jarvis memory."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
from typing import Any, Mapping

from .models import MemoryCategory, MemoryRecord


class MemoryPolicyViolationError(ValueError):
    """Raised when a memory record violates privacy, consent, or credential rules."""


# Credential and secret keywords that must NEVER be persisted in memory
_SECRET_PATTERNS = re.compile(
    r"(api[_-]?key|secret|token|password|passwd|private[_-]?key|\bauth\b|bearer|credential|upstox[_-]?token)",
    re.IGNORECASE,
)

# Common personal financial sensitive numbers (credit cards, SSN)
_PAN_CARD_PATTERN = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]{1}\b")
_CREDIT_CARD_PATTERN = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")


class MemoryPolicy:
    """Evaluates memory eligibility, consent, credential scrub, and privacy constraints."""

    MAX_CONTENT_BYTES = 65536  # 64 KB per record payload
    MAX_SESSION_TTL_HOURS = 24  # Max lifespan for temporary session context

    @classmethod
    def validate_for_storage(cls, record: MemoryRecord) -> None:
        """Validate that a memory record adheres to privacy, consent, and safety rules."""
        # 1. Size constraint
        try:
            serialized = json.dumps(record.content)
            if len(serialized.encode("utf-8")) > cls.MAX_CONTENT_BYTES:
                raise MemoryPolicyViolationError(
                    f"Memory content exceeds maximum allowed size of {cls.MAX_CONTENT_BYTES} bytes."
                )
        except (TypeError, ValueError) as e:
            raise MemoryPolicyViolationError(f"Memory content is not JSON-serializable: {e}")

        # 2. Secret and credential inspection in content, summary, and tags
        cls._scan_for_secrets(record.summary, field_name="summary")
        for tag in record.tags:
            cls._scan_for_secrets(tag, field_name="tag")
        cls._scan_payload_for_secrets(record.content)

        # 3. User consent rule: User preferences must be explicitly approved by user
        if record.category == MemoryCategory.USER_PREFERENCE and not record.user_approved:
            raise MemoryPolicyViolationError(
                "USER_PREFERENCE memories require explicit user approval (user_approved=True)."
            )

        # 4. Session context TTL constraint
        if record.category == MemoryCategory.SESSION_CONTEXT:
            if record.expires_at is None:
                raise MemoryPolicyViolationError(
                    "SESSION_CONTEXT memories must define an explicit expires_at timestamp."
                )
            max_expiry = record.created_at + timedelta(hours=cls.MAX_SESSION_TTL_HOURS)
            if record.expires_at > max_expiry:
                raise MemoryPolicyViolationError(
                    f"SESSION_CONTEXT retention exceeds maximum TTL of {cls.MAX_SESSION_TTL_HOURS} hours."
                )

        # 5. Provenance requirement
        if not record.source.strip():
            raise MemoryPolicyViolationError("Memory record must define a valid source.")

    @classmethod
    def sanitize_content(cls, content: Mapping[str, Any]) -> dict[str, Any]:
        """Deep copy content, redacting sensitive patterns."""
        sanitized = {}
        for key, val in content.items():
            key_str = str(key)
            if _SECRET_PATTERNS.search(key_str):
                sanitized[key] = "[REDACTED]"
            elif isinstance(val, Mapping):
                sanitized[key] = cls.sanitize_content(val)
            elif isinstance(val, (list, tuple)):
                sanitized[key] = [
                    cls.sanitize_content(item) if isinstance(item, Mapping) else item
                    for item in val
                ]
            elif isinstance(val, str) and (_PAN_CARD_PATTERN.search(val) or _CREDIT_CARD_PATTERN.search(val)):
                sanitized[key] = "[REDACTED_FINANCIAL_INFO]"
            else:
                sanitized[key] = val
        return sanitized

    @classmethod
    def _scan_for_secrets(cls, text: str, field_name: str) -> None:
        if _SECRET_PATTERNS.search(text):
            raise MemoryPolicyViolationError(
                f"Field '{field_name}' contains potential credential or secret keywords."
            )
        if _PAN_CARD_PATTERN.search(text) or _CREDIT_CARD_PATTERN.search(text):
            raise MemoryPolicyViolationError(
                f"Field '{field_name}' contains prohibited financial identification numbers."
            )

    @classmethod
    def _scan_payload_for_secrets(cls, payload: Any, path: str = "") -> None:
        if isinstance(payload, Mapping):
            for k, v in payload.items():
                k_str = str(k)
                current_path = f"{path}.{k_str}" if path else k_str
                if _SECRET_PATTERNS.search(k_str):
                    raise MemoryPolicyViolationError(
                        f"Memory payload key '{current_path}' contains secret or credential pattern."
                    )
                cls._scan_payload_for_secrets(v, current_path)
        elif isinstance(payload, (list, tuple)):
            for idx, item in enumerate(payload):
                cls._scan_payload_for_secrets(item, f"{path}[{idx}]")
        elif isinstance(payload, str):
            if _PAN_CARD_PATTERN.search(payload) or _CREDIT_CARD_PATTERN.search(payload):
                raise MemoryPolicyViolationError(
                    f"Memory payload at '{path}' contains prohibited financial identification numbers."
                )
