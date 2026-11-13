"""Centralized Secure HTTP Client & Transport Boundary for Autonomous Research (Phase 3.1).

Enforces:
1. Runtime discovery modes:
   - `sandbox` (default): hermetic deterministic execution; external sockets strictly blocked.
   - `test`: mock/fixture transport allowed; accidental external sockets strictly blocked.
   - `live_network`: explicitly configured secure outbound HTTP transport.
2. Anti-DNS Rebinding and IP Pinning:
   - Destination DNS resolved and validated via `ResearchSecurityGate.resolve_and_validate_host`.
   - Direct socket connection established to validated pinned IP.
   - Peer address verified (`raw_sock.getpeername()[0] == pinned_ip`).
   - TLS SNI header sent with original hostname and full certificate validation enforced.
3. Centralized HTTP Redirect Destination Interception:
   - Automatic redirects disabled.
   - Intermediate 301, 302, 303, 307, 308 responses intercepted.
   - Destinations re-validated against domain allowlist, scheme, port, DNS, and IP.
   - Redirect loops and excessive depth rejected with fail-closed errors.
   - Origin-crossing credential and token stripping.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import gzip
import http.client
import logging
import os
import socket
import ssl
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlparse

from research.discovery.security import (
    ResearchSecurityGate,
    ResearchSecurityViolationError,
)

logger = logging.getLogger("research.discovery.network_client")

ENV_DISCOVERY_MODE_VAR: str = "STOCK_BOT_DISCOVERY_MODE"


class DiscoveryRuntimeMode(str, Enum):
    """Runtime execution modes for autonomous research network access."""
    SANDBOX = "sandbox"
    TEST = "test"
    LIVE_NETWORK = "live_network"


def get_discovery_runtime_mode(env_val: str | None = None) -> DiscoveryRuntimeMode:
    """Retrieve and validate the active discovery runtime mode from the environment.

    Defaults to `SANDBOX`. Fails closed if the mode string is unrecognized.
    """
    raw = env_val if env_val is not None else os.environ.get(ENV_DISCOVERY_MODE_VAR, DiscoveryRuntimeMode.SANDBOX.value)
    clean = (raw or "").strip().lower()
    try:
        return DiscoveryRuntimeMode(clean)
    except ValueError:
        valid_modes = [m.value for m in DiscoveryRuntimeMode]
        logger.error(
            "Unknown %s '%s'. Valid modes are: %s. Failing closed.",
            ENV_DISCOVERY_MODE_VAR,
            raw,
            valid_modes,
        )
        raise ResearchSecurityViolationError(
            f"Invalid {ENV_DISCOVERY_MODE_VAR} '{raw}'. "
            f"Supported modes are: {valid_modes}. Failing closed to protect safety boundaries."
        )


@dataclass(frozen=True)
class SecureHttpResponse:
    """Immutable response object produced by SecureHttpClient."""
    status_code: int
    headers: dict[str, str]
    content: bytes
    url: str
    peer_ip: str

    @property
    def text(self) -> str:
        """Decode response body as UTF-8 string with fallback."""
        try:
            return self.content.decode("utf-8")
        except UnicodeDecodeError:
            return self.content.decode("latin-1", errors="replace")


class PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection that binds directly to a pre-validated IP while preserving TLS SNI and cert validation."""

    def __init__(
        self,
        host: str,
        port: int,
        pinned_ip: str,
        *,
        timeout: float = 10.0,
        ssl_context: ssl.SSLContext | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(host, port, timeout=timeout, **kwargs)
        self.pinned_ip = pinned_ip
        self.custom_ssl_context = ssl_context

    def connect(self) -> None:
        """Connect TCP socket directly to pinned IP and perform verified TLS handshake with SNI."""
        raw_sock = socket.create_connection((self.pinned_ip, self.port), self.timeout)
        peer_ip = raw_sock.getpeername()[0]
        if peer_ip != self.pinned_ip:
            raw_sock.close()
            raise ResearchSecurityViolationError(
                f"Connected peer IP '{peer_ip}' does not match pre-validated pinned IP '{self.pinned_ip}'"
            )

        ctx = self.custom_ssl_context or ssl.create_default_context()
        # wrap_socket transmits self.host in SNI and checks cert CN/SAN matches self.host
        self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)


class PinnedHTTPConnection(http.client.HTTPConnection):
    """Plain HTTP connection that binds directly to a pre-validated IP."""

    def __init__(
        self,
        host: str,
        port: int,
        pinned_ip: str,
        *,
        timeout: float = 10.0,
        **kwargs: Any,
    ) -> None:
        super().__init__(host, port, timeout=timeout, **kwargs)
        self.pinned_ip = pinned_ip

    def connect(self) -> None:
        """Connect TCP socket directly to pinned IP and verify peer address."""
        raw_sock = socket.create_connection((self.pinned_ip, self.port), self.timeout)
        peer_ip = raw_sock.getpeername()[0]
        if peer_ip != self.pinned_ip:
            raw_sock.close()
            raise ResearchSecurityViolationError(
                f"Connected peer IP '{peer_ip}' does not match pre-validated pinned IP '{self.pinned_ip}'"
            )
        self.sock = raw_sock


MockTransportCallable = Callable[[str, str, Mapping[str, str], bytes | None], SecureHttpResponse]


class SecureHttpClient:
    """Production-grade secure HTTP client with anti-DNS rebinding, IP pinning, and redirect interception."""

    def __init__(
        self,
        *,
        security_gate: ResearchSecurityGate | None = None,
        runtime_mode: DiscoveryRuntimeMode | str | None = None,
        timeout: float = 10.0,
        max_redirects: int = 5,
        mock_transport: MockTransportCallable | None = None,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.security_gate = security_gate or ResearchSecurityGate()
        if runtime_mode is None:
            self._runtime_mode = get_discovery_runtime_mode()
        elif isinstance(runtime_mode, DiscoveryRuntimeMode):
            self._runtime_mode = runtime_mode
        else:
            self._runtime_mode = get_discovery_runtime_mode(str(runtime_mode))

        self.timeout = timeout
        self.max_redirects = max_redirects
        self._mock_transport = mock_transport
        self._ssl_context = ssl_context

        # If a mock transport is supplied without an explicit DNS resolver, use a hermetic mock DNS resolver
        # so that offline unit tests do not attempt external socket.getaddrinfo lookups.
        if (
            self._mock_transport is not None
            and self.security_gate._dns_resolver == ResearchSecurityGate._default_dns_resolver
        ):
            def _hermetic_dns(host: str, port: int) -> list[tuple[Any, ...]]:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("151.101.107.42", port))]

            self.security_gate = ResearchSecurityGate(
                allowed_domains=list(self.security_gate.allowed_domains),
                dns_resolver=_hermetic_dns,
            )

    @property
    def runtime_mode(self) -> DiscoveryRuntimeMode:
        return self._runtime_mode

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        timeout: float | None = None,
    ) -> SecureHttpResponse:
        """Perform a secure HTTP GET request."""
        return self.request("GET", url, headers=headers, timeout=timeout)

    def post(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout: float | None = None,
    ) -> SecureHttpResponse:
        """Perform a secure HTTP POST request."""
        return self.request("POST", url, headers=headers, body=body, timeout=timeout)

    def request(
        self,
        method: str,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        body: bytes | None = None,
        timeout: float | None = None,
    ) -> SecureHttpResponse:
        """Execute HTTP request with strict runtime mode verification, IP pinning, and redirect inspection."""
        clean_method = method.strip().upper()
        effective_timeout = timeout if timeout is not None else self.timeout

        # 1. Runtime Mode Security Boundary Check
        if self._mock_transport is None:
            if self._runtime_mode == DiscoveryRuntimeMode.SANDBOX:
                raise ResearchSecurityViolationError(
                    f"External network access is strictly prohibited in SANDBOX mode. "
                    f"Set {ENV_DISCOVERY_MODE_VAR}=live_network to permit authorized outbound research."
                )
            if self._runtime_mode == DiscoveryRuntimeMode.TEST:
                raise ResearchSecurityViolationError(
                    f"External network access is prohibited in TEST mode without an injected mock transport."
                )

        # 2. Execution Boundary
        current_url = self.security_gate.validate_url(url)
        current_headers = dict(headers or {})
        seen_urls: set[str] = {current_url}
        hop_count = 0

        while True:
            parsed = urlparse(current_url)
            scheme = parsed.scheme.lower()
            host = (parsed.hostname or "").lower().strip()
            port = parsed.port or (443 if scheme == "https" else 80)
            path = parsed.path or "/"
            if parsed.query:
                path = f"{path}?{parsed.query}"

            # Step A: DNS Resolution and IP Validation (Mixed answers rejected)
            validated_ips = self.security_gate.resolve_and_validate_host(host, port)
            pinned_ip = validated_ips[0]

            # Ensure host and default headers
            req_headers = dict(current_headers)
            if "Host" not in req_headers and "host" not in req_headers:
                req_headers["Host"] = host if (port in (80, 443)) else f"{host}:{port}"
            if "User-Agent" not in req_headers and "user-agent" not in req_headers:
                req_headers["User-Agent"] = "STOCK_BOT_ResearchEngine/3.1 (SecurityHardened)"
            if "Accept-Encoding" not in req_headers and "accept-encoding" not in req_headers:
                req_headers["Accept-Encoding"] = "gzip, deflate"

            # Step B: Connect directly to pinned IP (or invoke mock transport)
            if self._mock_transport is not None:
                mock_resp = self._mock_transport(clean_method, current_url, req_headers, body)
                status = mock_resp.status_code
                resp_headers = {k.lower(): v for k, v in mock_resp.headers.items()}
                raw_body = mock_resp.content
                pinned_ip = mock_resp.peer_ip or pinned_ip
            else:
                conn: http.client.HTTPConnection | http.client.HTTPSConnection
                if scheme == "https":
                    conn = PinnedHTTPSConnection(
                        host=host,
                        port=port,
                        pinned_ip=pinned_ip,
                        timeout=effective_timeout,
                        ssl_context=self._ssl_context,
                    )
                else:
                    conn = PinnedHTTPConnection(
                        host=host,
                        port=port,
                        pinned_ip=pinned_ip,
                        timeout=effective_timeout,
                    )

                try:
                    conn.request(clean_method, path, body=body, headers=req_headers)
                    resp = conn.getresponse()

                    status = resp.status
                    resp_headers = {k.lower(): v for k, v in resp.getheaders()}
                    raw_body = resp.read()

                    # Decompress gzip if present
                    if resp_headers.get("content-encoding") == "gzip":
                        try:
                            raw_body = gzip.decompress(raw_body)
                        except Exception as gz_err:
                            logger.warning("Gzip decompression error for %s: %s", current_url, gz_err)

                except Exception as conn_err:
                    conn.close()
                    logger.warning("Connection failure to %s (%s): %s", host, pinned_ip, conn_err)
                    raise ResearchSecurityViolationError(
                        f"Outbound request to '{host}' ({pinned_ip}) failed: {conn_err}"
                    ) from conn_err
                finally:
                    conn.close()

            # Step C: Intercept and Validate HTTP Redirects
            if status in (301, 302, 303, 307, 308):
                location = resp_headers.get("location")
                if not location:
                    # Redirect without Location header; treat as final response
                    return SecureHttpResponse(
                        status_code=status,
                        headers=resp_headers,
                        content=raw_body,
                        url=current_url,
                        peer_ip=pinned_ip,
                    )

                hop_count += 1
                next_url, _ = self.security_gate.validate_redirect(
                    current_url=current_url,
                    location=location,
                    hop=hop_count,
                    max_hops=self.max_redirects,
                    seen_urls=seen_urls,
                )
                seen_urls.add(next_url)

                # Strip sensitive headers across origin boundaries
                current_headers = self.security_gate.sanitize_headers_for_redirect(
                    current_headers,
                    current_url,
                    next_url,
                )

                # In 303 or 301/302 for non-GET/HEAD, convert method to GET as per standard HTTP spec
                if status == 303 or (status in (301, 302) and clean_method not in ("GET", "HEAD")):
                    clean_method = "GET"
                    body = None

                current_url = next_url
                continue

            # Final non-redirect response
            return SecureHttpResponse(
                status_code=status,
                headers=resp_headers,
                content=raw_body,
                url=current_url,
                peer_ip=pinned_ip,
            )


__all__ = [
    "DiscoveryRuntimeMode",
    "ENV_DISCOVERY_MODE_VAR",
    "MockTransportCallable",
    "PinnedHTTPConnection",
    "PinnedHTTPSConnection",
    "SecureHttpClient",
    "SecureHttpResponse",
    "get_discovery_runtime_mode",
]
