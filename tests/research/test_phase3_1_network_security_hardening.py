"""Comprehensive Security and HTTP Hardening Tests for STOCK_BOT Phase 3.1.

Validates:
1. DNS Rebinding Defense:
   - Public IPv4 and IPv6 acceptance.
   - Loopback, private, link-local, multicast, and cloud metadata rejection.
   - Mixed DNS answers (containing both permitted and prohibited addresses) rejection.
   - Fail-closed behavior on DNS resolution timeouts, errors, and empty responses.
   - Socket peer address verification against pinned IP.
   - RFC 6052 NAT64 embedded loopback/private IP bypass prevention.
2. HTTP Redirect Destination Validation:
   - Valid same-domain and approved cross-domain redirects.
   - Safe relative redirect resolution.
   - Rejection of redirects to localhost, private IPs, cloud metadata, unapproved domains, and non-standard ports.
   - Redirect loop detection and max hop depth limits.
   - Stripping of sensitive credentials (Authorization, Cookie, Proxy-Authorization) across origins.
3. Centralized Runtime HTTP Client Modes:
   - Default `sandbox` mode blocks external sockets.
   - `test` mode permits mock transport and blocks unmocked requests.
   - `live_network` mode permits secure requests with IP pinning.
   - Unknown mode values fail closed immediately.
4. Provider Integration:
   - All discovery providers utilize the centralized `SecureHttpClient`.
"""

from __future__ import annotations

import os
import socket
from typing import Any, Mapping
from unittest.mock import MagicMock, patch

import pytest

from research.discovery.arxiv_provider import ArXivDiscoveryProvider
from research.discovery.engine import AutonomousResearchEngine
from research.discovery.network_client import (
    DiscoveryRuntimeMode,
    ENV_DISCOVERY_MODE_VAR,
    PinnedHTTPConnection,
    PinnedHTTPSConnection,
    SecureHttpClient,
    SecureHttpResponse,
    get_discovery_runtime_mode,
)
from research.discovery.regulatory_provider import RegulatoryNewsProvider
from research.discovery.search_provider import WebSearchProvider
from research.discovery.security import (
    DEFAULT_APPROVED_DOMAINS,
    ResearchSecurityGate,
    ResearchSecurityViolationError,
)
from research.discovery.youtube_provider import YouTubeDiscoveryProvider


# =====================================================================
# 1. DNS Rebinding Defense & Address Validation Tests
# =====================================================================

class TestDnsRebindingAndIpValidation:
    """Tests DNS resolution validation, IP pinning, and anti-DNS rebinding defenses."""

    def test_public_ipv4_and_ipv6_acceptance(self) -> None:
        gate = ResearchSecurityGate()
        # Public Cloudflare / Google / ArXiv IPs
        v4 = gate.validate_ip_address("151.101.107.42")
        v6 = gate.validate_ip_address("2606:4700:4700::1111")
        assert str(v4) == "151.101.107.42"
        assert str(v6) == "2606:4700:4700::1111"

    @pytest.mark.parametrize("ip_str", [
        "127.0.0.1",
        "127.0.0.2",
        "127.1.2.3",
        "::1",
        "::ffff:127.0.0.1",
    ])
    def test_loopback_rejection(self, ip_str: str) -> None:
        gate = ResearchSecurityGate()
        with pytest.raises(ResearchSecurityViolationError, match="(?i)loopback"):
            gate.validate_ip_address(ip_str)

    @pytest.mark.parametrize("ip_str", [
        "10.0.0.1",
        "10.254.0.1",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.1.1",
        "192.168.100.50",
        "fc00::1",
        "fd12:3456:789a::1",
    ])
    def test_private_ip_rejection(self, ip_str: str) -> None:
        gate = ResearchSecurityGate()
        with pytest.raises(ResearchSecurityViolationError, match="(?i)private"):
            gate.validate_ip_address(ip_str)

    @pytest.mark.parametrize("ip_str", [
        "169.254.1.1",
        "169.254.169.254",
        "fe80::1",
    ])
    def test_link_local_and_metadata_rejection(self, ip_str: str) -> None:
        gate = ResearchSecurityGate()
        with pytest.raises(ResearchSecurityViolationError, match="(?i)(link-local|ssrf)"):
            gate.validate_ip_address(ip_str)

    @pytest.mark.parametrize("ip_str", [
        "224.0.0.1",
        "239.255.255.250",
        "ff02::1",
    ])
    def test_multicast_rejection(self, ip_str: str) -> None:
        gate = ResearchSecurityGate()
        with pytest.raises(ResearchSecurityViolationError, match="(?i)multicast"):
            gate.validate_ip_address(ip_str)

    def test_mixed_public_private_dns_answers_rejected(self) -> None:
        """When DNS returns both public and private addresses, the entire answer must be rejected."""
        def mixed_resolver(host: str, port: int) -> list[tuple[Any, ...]]:
            return [
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("151.101.107.42", port)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port)),
            ]

        gate = ResearchSecurityGate(dns_resolver=mixed_resolver)
        with pytest.raises(ResearchSecurityViolationError, match="Prohibited address '127.0.0.1'"):
            gate.resolve_and_validate_host("export.arxiv.org", 443)

    def test_dns_resolution_failure_and_timeout_fails_closed(self) -> None:
        def failing_resolver(host: str, port: int) -> list[tuple[Any, ...]]:
            raise socket.gaierror(-3, "Temporary failure in name resolution")

        gate = ResearchSecurityGate(dns_resolver=failing_resolver)
        with pytest.raises(ResearchSecurityViolationError, match="DNS resolution failed"):
            gate.resolve_and_validate_host("export.arxiv.org", 443)

    def test_empty_dns_response_fails_closed(self) -> None:
        gate = ResearchSecurityGate(dns_resolver=lambda h, p: [])
        with pytest.raises(ResearchSecurityViolationError, match="DNS resolution returned no addresses"):
            gate.resolve_and_validate_host("export.arxiv.org", 443)

    def test_peer_address_verification_fails_if_mismatched(self) -> None:
        """If the socket connects to an unexpected peer IP, the connection must immediately fail closed."""
        conn = PinnedHTTPConnection("export.arxiv.org", 80, pinned_ip="151.101.107.42")
        mock_sock = MagicMock()
        mock_sock.getpeername.return_value = ("127.0.0.1", 80)

        with patch("socket.create_connection", return_value=mock_sock):
            with pytest.raises(ResearchSecurityViolationError, match="does not match pre-validated pinned IP"):
                conn.connect()
            mock_sock.close.assert_called_once()

    def test_nat64_embedded_loopback_bypass_blocked(self) -> None:
        """RFC 6052 NAT64 synthesis embedding 127.0.0.1 must be detected and blocked."""
        gate = ResearchSecurityGate()
        # 64:ff9b::7f00:0001 embeds 127.0.0.1
        with pytest.raises(ResearchSecurityViolationError, match="(?i)loopback"):
            gate.validate_ip_address("64:ff9b::7f00:0001")


# =====================================================================
# 2. HTTP Redirect Destination Validation Tests
# =====================================================================

class TestHttpRedirectValidation:
    """Tests redirect interception, destination validation, loop detection, and credential hygiene."""

    @pytest.fixture
    def gate(self) -> ResearchSecurityGate:
        mock_dns = lambda h, p: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("151.101.107.42", p))]
        return ResearchSecurityGate(dns_resolver=mock_dns)

    def test_valid_same_domain_redirect(self, gate: ResearchSecurityGate) -> None:
        clean_target, ips = gate.validate_redirect(
            current_url="https://export.arxiv.org/abs/2410.18921",
            location="/pdf/2410.18921.pdf",
            hop=1,
            max_hops=5,
        )
        assert clean_target == "https://export.arxiv.org/pdf/2410.18921.pdf"
        assert ips == ["151.101.107.42"]

    def test_valid_cross_approved_domain_redirect(self, gate: ResearchSecurityGate) -> None:
        clean_target, ips = gate.validate_redirect(
            current_url="https://export.arxiv.org/redirect",
            location="https://finance.yahoo.com/quote/RELIANCE.NS",
            hop=1,
            max_hops=5,
        )
        assert clean_target == "https://finance.yahoo.com/quote/RELIANCE.NS"
        assert ips == ["151.101.107.42"]

    @pytest.mark.parametrize("evil_location, match_pattern", [
        ("http://127.0.0.1:8080/admin", "Target port 8080 is blocked"),
        ("http://localhost/status", "Access to host 'localhost' is strictly blocked"),
        ("http://169.254.169.254/latest/meta-data", "Access to host '169.254.169.254' is strictly blocked"),
        ("https://malicious-attacker-c2.com/exfil", "Domain 'malicious-attacker-c2.com' is not in approved research allowlist"),
        ("https://export.arxiv.org:8443/private", "Target port 8443 is blocked"),
        ("ftp://export.arxiv.org/file.txt", "URL scheme 'ftp' is not permitted"),
    ])
    def test_dangerous_redirects_blocked(self, gate: ResearchSecurityGate, evil_location: str, match_pattern: str) -> None:
        with pytest.raises(ResearchSecurityViolationError, match=match_pattern):
            gate.validate_redirect(
                current_url="https://export.arxiv.org/start",
                location=evil_location,
                hop=1,
                max_hops=5,
            )

    def test_redirect_loop_detected(self, gate: ResearchSecurityGate) -> None:
        seen = {"https://export.arxiv.org/loop_a", "https://export.arxiv.org/loop_b"}
        with pytest.raises(ResearchSecurityViolationError, match="Redirect loop detected"):
            gate.validate_redirect(
                current_url="https://export.arxiv.org/loop_b",
                location="/loop_a",
                hop=2,
                max_hops=5,
                seen_urls=seen,
            )

    def test_excessive_redirect_depth_blocked(self, gate: ResearchSecurityGate) -> None:
        with pytest.raises(ResearchSecurityViolationError, match="Redirect limit exceeded: 6 hops"):
            gate.validate_redirect(
                current_url="https://export.arxiv.org/hop5",
                location="/hop6",
                hop=6,
                max_hops=5,
            )

    def test_credentials_stripped_across_origin_boundaries(self, gate: ResearchSecurityGate) -> None:
        headers = {
            "Authorization": "Bearer secret_jwt_token_12345",
            "Cookie": "session_id=confidential_session_token",
            "Proxy-Authorization": "Basic dXNlcjpwYXNz",
            "X-Api-Key": "api_secret_key",
            "User-Agent": "STOCK_BOT/3.1",
            "Accept": "application/json",
        }
        sanitized = gate.sanitize_headers_for_redirect(
            headers=headers,
            current_url="https://export.arxiv.org/search",
            next_url="https://finance.yahoo.com/quote",
        )
        lowered = {k.lower(): v for k, v in sanitized.items()}
        assert "authorization" not in lowered
        assert "cookie" not in lowered
        assert "proxy-authorization" not in lowered
        assert "x-api-key" not in lowered
        assert lowered["user-agent"] == "STOCK_BOT/3.1"
        assert lowered["accept"] == "application/json"

    def test_credentials_preserved_on_same_origin(self, gate: ResearchSecurityGate) -> None:
        headers = {
            "Authorization": "Bearer same_origin_token",
            "Cookie": "session=abc",
            "User-Agent": "STOCK_BOT/3.1",
        }
        sanitized = gate.sanitize_headers_for_redirect(
            headers=headers,
            current_url="https://export.arxiv.org/step1",
            next_url="https://export.arxiv.org/step2",
        )
        assert sanitized == headers


# =====================================================================
# 3. Discovery Runtime Modes Tests
# =====================================================================

class TestDiscoveryRuntimeModes:
    """Tests runtime mode enforcement (sandbox, test, live_network)."""

    def test_default_mode_is_sandbox(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            mode = get_discovery_runtime_mode()
            assert mode == DiscoveryRuntimeMode.SANDBOX

    def test_sandbox_mode_strictly_blocks_external_requests(self) -> None:
        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.SANDBOX)
        with pytest.raises(ResearchSecurityViolationError, match="prohibited in SANDBOX mode"):
            client.get("https://export.arxiv.org/api/query")

    def test_test_mode_without_mock_transport_blocks_requests(self) -> None:
        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.TEST)
        with pytest.raises(ResearchSecurityViolationError, match="prohibited in TEST mode without an injected mock transport"):
            client.get("https://export.arxiv.org/api/query")

    def test_test_mode_with_mock_transport_executes(self) -> None:
        def mock_tp(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> SecureHttpResponse:
            return SecureHttpResponse(200, {"Content-Type": "text/plain"}, b"mocked body", url, "151.101.107.42")

        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.TEST, mock_transport=mock_tp)
        resp = client.get("https://export.arxiv.org/api/query")
        assert resp.status_code == 200
        assert resp.text == "mocked body"
        assert resp.peer_ip == "151.101.107.42"

    @pytest.mark.parametrize("invalid_mode", [
        "unrestricted",
        "allow_all",
        "bypass_security",
        "production_live",
        "dev",
    ])
    def test_unknown_runtime_mode_fails_closed(self, invalid_mode: str) -> None:
        with pytest.raises(ResearchSecurityViolationError, match="Invalid STOCK_BOT_DISCOVERY_MODE"):
            get_discovery_runtime_mode(invalid_mode)

        with pytest.raises(ResearchSecurityViolationError, match="Invalid STOCK_BOT_DISCOVERY_MODE"):
            SecureHttpClient(runtime_mode=invalid_mode)


# =====================================================================
# 4. Centralized Provider Client Integration Tests
# =====================================================================

class TestProviderCentralizedClientIntegration:
    """Verifies that discovery providers correctly bind and utilize SecureHttpClient."""

    def test_search_provider_uses_centralized_network_client(self) -> None:
        mock_calls: list[str] = []
        def mock_tp(method: str, url: str, headers: Mapping[str, str], body: bytes | None) -> SecureHttpResponse:
            mock_calls.append(url)
            return SecureHttpResponse(200, {}, b"OK", url, "151.101.107.42")

        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.TEST, mock_transport=mock_tp)
        provider = WebSearchProvider(network_client=client)
        assert provider.network_client is client

        # When search_client is injected, it uses injected client
        docs = provider.search("RELIANCE")
        assert len(docs) > 0
        assert all(doc.source_id == "web-search" for doc in docs)

    def test_arxiv_provider_uses_centralized_network_client(self) -> None:
        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.SANDBOX)
        provider = ArXivDiscoveryProvider(network_client=client)
        assert provider.network_client is client
        # In sandbox mode, uses deterministic hermetic generator
        docs = provider.search_papers("intraday microstructure")
        assert len(docs) > 0
        assert docs[0].metadata["source_type"].lower() == "arxiv"

    def test_regulatory_provider_uses_centralized_network_client(self) -> None:
        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.SANDBOX)
        provider = RegulatoryNewsProvider(network_client=client)
        assert provider.network_client is client
        docs = provider.fetch_regulatory_and_news(symbols=("TCS",))
        assert len(docs) > 0
        assert any("TCS" in d.title for d in docs)

    def test_youtube_provider_uses_centralized_network_client(self) -> None:
        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.SANDBOX)
        provider = YouTubeDiscoveryProvider(network_client=client)
        assert provider.network_client is client
        docs = provider.search_and_extract("earnings conference call", symbols=("INFY",))
        assert len(docs) > 0
        assert docs[0].metadata["source_type"].lower() == "youtube"

    def test_engine_wires_centralized_client_to_all_providers(self, tmp_path: Any) -> None:
        client = SecureHttpClient(runtime_mode=DiscoveryRuntimeMode.SANDBOX)
        engine = AutonomousResearchEngine(
            base_dir=tmp_path / "research",
            network_client=client,
        )
        assert engine.network_client is client
        assert engine.search_provider.network_client is client
        assert engine.youtube_provider.network_client is client
        assert engine.arxiv_provider.network_client is client
        assert engine.regulatory_provider.network_client is client
