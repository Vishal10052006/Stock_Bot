"""Read-only Upstox V3 market-data authorization helper for D1 recorder.

Guarantees:
- Reads ``UPSTOX_ACCESS_TOKEN`` only from the process environment (never logs,
  prints, persists, or embeds credentials in exception messages).
- Reuses ``market.data.ingestion.providers.upstox.auth`` and handles HTTP
  redirects when fetching the signed WebSocket URL from
  ``/v3/feed/market-data-feed/authorize``.

Does not guarantee:
- Token refresh or OAuth login; daily tokens must be updated in ``.env`` by the
  operator before 09:00 IST.
"""

from __future__ import annotations

import os

from core.environment import load_environment
from market.data.ingestion.providers.upstox.auth import (
    DEFAULT_AUTHORIZE_URL,
    UpstoxAuthorizationError,
    get_authorized_websocket_uri as _base_authorize_uri,
)

__all__ = [
    "DEFAULT_AUTHORIZE_URL",
    "UpstoxAuthorizationError",
    "get_authorized_websocket_uri",
    "read_upstox_access_token",
    "redact_secret",
]


def redact_secret(text: str, secret: str | None = None) -> str:
    """Redact any occurrence of the access token or known secret from text."""
    out = str(text)
    candidates = [
        secret or "",
        os.getenv("UPSTOX_ACCESS_TOKEN", ""),
        os.getenv("TELEGRAM_BOT_TOKEN", ""),
        os.getenv("STOCK_BOT_TELEGRAM_BOT_TOKEN", ""),
    ]
    for tok in candidates:
        clean = tok.strip()
        if clean and len(clean) >= 6:
            out = out.replace(clean, "[REDACTED]")
    return out


def read_upstox_access_token(*, load_env: bool = False) -> str:
    """Load ``UPSTOX_ACCESS_TOKEN`` from environment without logging it."""
    if load_env:
        load_environment(override=False)
    token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
    if not token:
        raise UpstoxAuthorizationError(
            "Upstox token invalid or expired: regenerate before 09:00 IST "
            "(UPSTOX_ACCESS_TOKEN missing from environment)"
        )
    return token


def get_authorized_websocket_uri(
    access_token: str | None = None,
    *,
    timeout_seconds: float = 10.0,
    authorize_url: str = DEFAULT_AUTHORIZE_URL,
) -> str:
    """Obtain the authorized WebSocket URI for Upstox Market Data Feed V3."""
    token = (access_token or read_upstox_access_token()).strip()
    if not token:
        raise UpstoxAuthorizationError(
            "Upstox token invalid or expired: regenerate before 09:00 IST"
        )
    try:
        return _base_authorize_uri(
            token,
            timeout_seconds=timeout_seconds,
            authorize_url=authorize_url,
        )
    except UpstoxAuthorizationError as exc:
        raise UpstoxAuthorizationError(redact_secret(str(exc), token)) from exc
    except Exception as exc:
        raise UpstoxAuthorizationError(
            redact_secret(f"Upstox authorization failed: {exc}", token)
        ) from exc
