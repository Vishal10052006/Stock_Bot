"""Upstox Market Data Feed V3 authorization boundary."""

from __future__ import annotations

import json
import subprocess

import requests

DEFAULT_AUTHORIZE_URL = "https://api.upstox.com/v3/feed/market-data-feed/authorize"



def _system_curl_authorize(
    access_token: str,
    *,
    timeout_seconds: float,
    authorize_url: str,
) -> object | None:
    """Retry authorization with system curl after a requests transport failure."""
    config_lines = [
        "silent",
        "show-error",
        "request = GET",
        "ipv4",
        f'url = "{authorize_url}"',
        f'header = "Authorization: Bearer {access_token}"',
        'header = "Accept: application/json"',
        'header = "User-Agent: Stock-Bot/1.0"',
        "write-out = __STOCKBOT_STATUS__%{http_code}",
    ]
    try:
        result = subprocess.run(
            ["curl", "--config", "-"],
            input="\n".join(config_lines) + "\n",
            text=True,
            capture_output=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    body, marker, status_line = result.stdout.rpartition("__STOCKBOT_STATUS__")
    if not marker:
        return None
    try:
        status_code = int(status_line.strip())
    except ValueError:
        return None
    if status_code >= 400:
        return None
    try:
        return json.loads(body)
    except (ValueError, json.JSONDecodeError):
        return None


class UpstoxAuthorizationError(RuntimeError):
    """Raised when Upstox cannot authorize a market-data connection."""


def get_authorized_websocket_uri(
    access_token: str,
    *,
    timeout_seconds: float = 10.0,
    authorize_url: str = DEFAULT_AUTHORIZE_URL,
) -> str:
    """Fetch the one-time authorized WebSocket URI for Market Data Feed V3.

    Reference:
        Upstox Market Data Feed Authorize V3 documentation.
    """
    token = access_token.strip()
    if not token:
        raise ValueError("access_token must not be empty")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be greater than zero")

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "Stock-Bot/1.0",
    }
    try:
        response = requests.get(
            authorize_url,
            headers=headers,
            timeout=timeout_seconds,
        )
    except requests.RequestException as exc:
        payload = _system_curl_authorize(
            token,
            timeout_seconds=timeout_seconds,
            authorize_url=authorize_url,
        )
        if payload is None:
            raise UpstoxAuthorizationError(
                "Failed to authorize the Upstox market-data WebSocket"
            ) from exc
    else:
        if not response.ok:
            raise UpstoxAuthorizationError(
                f"Upstox market-data authorization failed with HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as exc:
            raise UpstoxAuthorizationError(
                "Upstox authorization response was not valid JSON"
            ) from exc

    try:
        data = payload["data"]
        uri = data.get("authorized_redirect_uri") or data.get("authorizedRedirectUri")
    except (TypeError, KeyError, AttributeError) as exc:
        raise UpstoxAuthorizationError(
            "Upstox authorization response did not contain an authorized redirect URI"
        ) from exc

    # A missing redirect URI is a malformed authorization response.
    # Keep this distinct from a supplied-but-invalid URI so callers can
    # distinguish an incomplete provider response from a bad endpoint.
    if uri is None:
        raise UpstoxAuthorizationError(
            "Upstox authorization response did not contain an authorized redirect URI"
        )

    # A supplied URI must be a secure WebSocket endpoint.
    if not isinstance(uri, str) or not uri.startswith("wss://"):
        raise UpstoxAuthorizationError(
            "Upstox returned an invalid WebSocket URI"
        )

    return uri
