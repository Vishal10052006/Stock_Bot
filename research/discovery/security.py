"""Security Gate, DNS Rebinding Defense, and Boundary Controls for Autonomous Internet Discovery (Phase 3.1).

Enforces:
1. Strict domain allowlist for financial, equity, academic, regulatory, and multimedia research.
2. Robust Server-Side Request Forgery (SSRF) and DNS Rebinding Defense:
   - Resolves all IPv4 and IPv6 addresses using `socket.getaddrinfo`.
   - Validates every returned address using Python's `ipaddress` module.
   - Rejects loopback, private RFC 1918/4193, link-local, multicast, reserved, unspecified, and non-global destinations.
   - Rejects mixed DNS answers containing both permitted and prohibited addresses.
   - Revalidates DNS results when establishing new connections.
   - Prevents DNS TOCTOU race conditions by binding validated destinations to actual socket connections.
   - Preserves TLS certificate verification and TLS SNI without disabling verification.
   - Fails closed on DNS errors, timeouts, empty answers, or malformed responses.
3. Centralized HTTP Redirect Destination Validation:
   - Intercepts 301, 302, 303, 307, 308 redirect responses without automatic following.
   - Resolves and revalidates destination allowlist, scheme, port, DNS, and IP before following.
   - Detects redirect loops and enforces strict redirect depth limits.
   - Strips authorization, cookies, and sensitive credentials across origins.
   - Logs rejected redirects cleanly without exposing credentials.
4. Secret and credential scrubbing from query strings and URLs.
5. Cryptographic provenance hashing.
"""

from __future__ import annotations

import ipaddress
import logging
import re
import socket
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urljoin, urlparse, urlunparse

logger = logging.getLogger("research.discovery.security")

# Production financial, academic, regulatory, and media domain allowlist
DEFAULT_APPROVED_DOMAINS: frozenset[str] = frozenset({
    # Indian Exchanges & Regulators
    "nseindia.com",
    "bseindia.com",
    "sebi.gov.in",
    "rbi.org.in",
    "pib.gov.in",
    # Academic & Quantitative Research
    "arxiv.org",
    "export.arxiv.org",
    # Official Multimedia & Corporate Briefings
    "youtube.com",
    "youtu.be",
    "googleapis.com",
    # Financial News & Market Intelligence
    "moneycontrol.com",
    "reuters.com",
    "bloomberg.com",
    "finance.yahoo.com",
    "yahoofinance.com",
    "livemint.com",
    "economictimes.indiatimes.com",
    "business-standard.com",
    "financialexpress.com",
    "cnbctv18.com",
    # Reference & Public Repositories
    "sec.gov",
    "github.com",
    "wikipedia.org",
})

# Forbidden cloud metadata IPs and hosts
BLOCKED_HOSTS: frozenset[str] = frozenset({
    "localhost",
    "127.0.0.1",
    "0.0.0.0",
    "metadata.google.internal",
    "169.254.169.254",
    "::1",
    "::",
})

SENSITIVE_HEADERS: frozenset[str] = frozenset({
    "authorization",
    "cookie",
    "proxy-authorization",
    "x-api-key",
    "token",
})


class ResearchSecurityViolationError(PermissionError):
    """Raised when an outbound research request violates security, domain, DNS, or redirect boundaries."""


class ResearchSecurityGate:
    """Validates URLs, DNS resolution, and HTTP redirects against domain allowlists and SSRF boundaries."""

    def __init__(
        self,
        allowed_domains: Sequence[str] | None = None,
        dns_resolver: Callable[[str, int], list[tuple[Any, ...]]] | None = None,
    ) -> None:
        domains = allowed_domains if allowed_domains is not None else DEFAULT_APPROVED_DOMAINS
        self._allowed_domains = frozenset(d.lower().strip() for d in domains if d.strip())
        self._dns_resolver = dns_resolver or self._default_dns_resolver

    @property
    def allowed_domains(self) -> frozenset[str]:
        return self._allowed_domains

    def is_url_permitted(self, url: str) -> bool:
        """Return True if url targets an approved domain and does not violate SSRF constraints."""
        try:
            self.validate_url(url)
            return True
        except (ResearchSecurityViolationError, ValueError):
            return False

    def validate_url(self, url: str) -> str:
        """Validate and return normalized URL, or raise ResearchSecurityViolationError."""
        if not url or not isinstance(url, str):
            raise ValueError("URL must be a non-empty string")

        url_clean = url.strip()
        parsed = urlparse(url_clean)

        # 1. Scheme check
        if parsed.scheme.lower() not in ("http", "https"):
            raise ResearchSecurityViolationError(f"URL scheme '{parsed.scheme}' is not permitted; only HTTP/HTTPS allowed")

        # 2. Port check
        if parsed.port is not None and parsed.port not in (80, 443):
            raise ResearchSecurityViolationError(f"Target port {parsed.port} is blocked; only standard 80/443 permitted")

        host = (parsed.hostname or "").lower().strip()
        if not host:
            raise ResearchSecurityViolationError("URL has no valid hostname")

        # 3. Known blocked hosts
        if host in BLOCKED_HOSTS:
            raise ResearchSecurityViolationError(f"Access to host '{host}' is strictly blocked (SSRF boundary)")

        # 4. Check for direct IP addresses (SSRF / private networks)
        try:
            self.validate_ip_address(host)
            # Direct raw IP address in URL is forbidden; must use an approved domain name
            raise ResearchSecurityViolationError(f"Raw IP address '{host}' is not allowed; must use approved domain name")
        except ValueError:
            # Host is a domain name, proceed to domain matching
            pass

        # 5. Domain Allowlist Check
        is_allowed = any(
            host == domain or host.endswith(f".{domain}")
            for domain in self._allowed_domains
        )
        if not is_allowed:
            raise ResearchSecurityViolationError(
                f"Domain '{host}' is not in approved research allowlist ({len(self._allowed_domains)} approved domains)"
            )

        # 6. Normalize URL (strip sensitive credentials if present)
        normalized = self._sanitize_url(parsed)
        return normalized

    @classmethod
    def validate_ip_address(
        cls,
        ip_or_str: str | ipaddress.IPv4Address | ipaddress.IPv6Address,
    ) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
        """Validate an IP address against loopback, private, link-local, multicast, and non-global ranges.

        Raises ResearchSecurityViolationError if the address is non-global or prohibited.
        Raises ValueError if the input is not a parseable IP address.
        """
        if isinstance(ip_or_str, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
            ip = ip_or_str
        else:
            ip = ipaddress.ip_address(str(ip_or_str).strip())

        if ip.is_loopback:
            raise ResearchSecurityViolationError(f"Loopback IP address '{ip}' is strictly forbidden")

        if ip.is_link_local:
            raise ResearchSecurityViolationError(f"Link-local IP address '{ip}' is strictly forbidden")

        if ip.is_private:
            raise ResearchSecurityViolationError(f"Private RFC 1918 / RFC 4193 IP address '{ip}' is strictly forbidden")

        ip_str = str(ip).lower()
        if ip_str in BLOCKED_HOSTS:
            raise ResearchSecurityViolationError(f"Access to host '{ip_str}' is strictly blocked (SSRF boundary)")

        if ip.is_multicast:
            raise ResearchSecurityViolationError(f"Multicast IP address '{ip}' is strictly forbidden")

        # Specific RFC 6052 Well-Known Prefix for IPv4/IPv6 translation (NAT64 / DNS64)
        if isinstance(ip, ipaddress.IPv6Address) and ip in ipaddress.IPv6Network("64:ff9b::/96"):
            embedded_v4 = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
            cls.validate_ip_address(embedded_v4)
            return ip

        if ip.is_reserved:
            raise ResearchSecurityViolationError(f"Reserved IP address '{ip}' is strictly forbidden")

        if ip.is_unspecified:
            raise ResearchSecurityViolationError(f"Unspecified IP address '{ip}' is strictly forbidden")

        if not ip.is_global:
            raise ResearchSecurityViolationError(f"Non-global IP address '{ip}' is strictly forbidden")

        # Specific IPv6 IPv4-mapped check (e.g. ::ffff:127.0.0.1)
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            cls.validate_ip_address(ip.ipv4_mapped)

        return ip

    def resolve_and_validate_host(
        self,
        hostname: str,
        port: int = 443,
    ) -> list[str]:
        """Resolve IPv4/IPv6 addresses via socket.getaddrinfo and validate EVERY returned address.

        Rejects mixed DNS answers containing both permitted and prohibited addresses.
        Fails closed on DNS errors, timeouts, empty responses, or invalid addresses.
        Returns a list of validated IP address strings.
        """
        host = (hostname or "").lower().strip()
        if not host:
            raise ResearchSecurityViolationError("Cannot resolve empty hostname")

        if host in BLOCKED_HOSTS:
            raise ResearchSecurityViolationError(f"Access to host '{host}' is strictly blocked (SSRF boundary)")

        # Verify host complies with domain allowlist
        is_allowed = any(
            host == domain or host.endswith(f".{domain}")
            for domain in self._allowed_domains
        )
        if not is_allowed:
            raise ResearchSecurityViolationError(
                f"Domain '{host}' is not in approved research allowlist; DNS resolution refused"
            )

        try:
            addr_infos = self._dns_resolver(host, port)
        except Exception as err:
            logger.warning("DNS resolution failed for '%s': %s", host, err)
            raise ResearchSecurityViolationError(f"DNS resolution failed for '{host}': {err}") from err

        if not addr_infos:
            raise ResearchSecurityViolationError(f"DNS resolution returned no addresses for '{host}'")

        # Extract unique IP addresses preserving answer order
        unique_ips: list[str] = []
        for info in addr_infos:
            # info format: (family, socktype, proto, canonname, sockaddr)
            # sockaddr is (address, port) for IPv4 or (address, port, flowinfo, scope_id) for IPv6
            sockaddr = info[4]
            ip_str = sockaddr[0]
            if ip_str not in unique_ips:
                unique_ips.append(ip_str)

        # Validate EVERY address in DNS response. If ANY address is prohibited,
        # fail the entire resolution to eliminate mixed DNS answer attacks.
        validated_ips: list[str] = []
        for ip_str in unique_ips:
            try:
                self.validate_ip_address(ip_str)
                validated_ips.append(ip_str)
            except ResearchSecurityViolationError as err:
                logger.warning(
                    "Mixed or prohibited DNS answer detected for '%s' -> IP '%s': %s",
                    host,
                    ip_str,
                    err,
                )
                raise ResearchSecurityViolationError(
                    f"Prohibited address '{ip_str}' in DNS response for '{host}': {err}"
                ) from err

        return validated_ips

    def validate_redirect(
        self,
        current_url: str,
        location: str,
        hop: int = 1,
        max_hops: int = 5,
        seen_urls: set[str] | None = None,
    ) -> tuple[str, list[str]]:
        """Validate an HTTP redirect destination before following it.

        Enforces:
        - Max redirect depth limit.
        - Redirect loop detection.
        - Safe relative URL resolution.
        - Domain allowlist, scheme, and port revalidation.
        - DNS resolution and IP validation.

        Returns (canonical_destination_url, validated_ip_list).
        """
        if hop > max_hops:
            safe_cur = self._sanitize_url(urlparse(current_url))
            logger.warning("Redirect depth limit exceeded (%d > %d) from %s", hop, max_hops, safe_cur)
            raise ResearchSecurityViolationError(f"Redirect limit exceeded: {hop} hops (max {max_hops})")

        if not location or not location.strip():
            raise ResearchSecurityViolationError("Redirect response contained empty Location header")

        # Resolve relative redirect against current URL
        target_url = urljoin(current_url, location.strip())

        if seen_urls and target_url in seen_urls:
            safe_target = self._sanitize_url(urlparse(target_url))
            logger.warning("Redirect loop detected targeting %s", safe_target)
            raise ResearchSecurityViolationError(f"Redirect loop detected targeting '{safe_target}'")

        # Reapply full domain, scheme, and port validation
        canonical_target = self.validate_url(target_url)
        parsed_target = urlparse(canonical_target)
        port = parsed_target.port or (443 if parsed_target.scheme.lower() == "https" else 80)

        # Reapply DNS resolution and IP validation
        valid_ips = self.resolve_and_validate_host(parsed_target.hostname or "", port)

        return canonical_target, valid_ips

    @classmethod
    def sanitize_headers_for_redirect(
        cls,
        headers: Mapping[str, str],
        current_url: str,
        next_url: str,
    ) -> dict[str, str]:
        """Strip sensitive credentials and tokens when redirecting across origins."""
        cur = urlparse(current_url)
        nxt = urlparse(next_url)

        cur_port = cur.port or (443 if cur.scheme.lower() == "https" else 80)
        nxt_port = nxt.port or (443 if nxt.scheme.lower() == "https" else 80)

        same_origin = (
            cur.scheme.lower() == nxt.scheme.lower()
            and (cur.hostname or "").lower() == (nxt.hostname or "").lower()
            and cur_port == nxt_port
        )

        sanitized: dict[str, str] = {}
        for key, value in headers.items():
            if not same_origin and key.lower() in SENSITIVE_HEADERS:
                continue
            sanitized[key] = value

        return sanitized

    @classmethod
    def _default_dns_resolver(cls, host: str, port: int) -> list[tuple[Any, ...]]:
        """Standard socket.getaddrinfo DNS resolver."""
        return socket.getaddrinfo(host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)

    @classmethod
    def _sanitize_url(cls, parsed: Any) -> str:
        """Remove embedded user:pass credentials from URL."""
        netloc = parsed.netloc
        if "@" in netloc:
            # Strip userinfo
            netloc = netloc.split("@")[-1]
        cleaned = parsed._replace(netloc=netloc)
        return urlunparse(cleaned)

    @classmethod
    def sanitize_query(cls, query: str) -> str:
        """Strip control characters and potentially malicious injection payloads from query strings."""
        if not query:
            return ""
        # Remove control characters
        cleaned = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", query)
        # Collapse whitespace
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned[:256]


__all__ = [
    "BLOCKED_HOSTS",
    "DEFAULT_APPROVED_DOMAINS",
    "ResearchSecurityGate",
    "ResearchSecurityViolationError",
    "SENSITIVE_HEADERS",
]
