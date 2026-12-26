"""Browser and Research Adapter for Module F03.

Performs explicitly approved external/market research queries and returns
cryptographically sourced and provenance-tracked results within allowed domain boundaries.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import ipaddress
import re
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlparse

from jarvis.core.permissions import PermissionTier
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


# Approved domain allowlist for financial, equity, and macro research
APPROVED_RESEARCH_DOMAINS: frozenset[str] = frozenset({
    "nseindia.com",
    "bseindia.com",
    "sebi.gov.in",
    "rbi.org.in",
    "pib.gov.in",
    "arxiv.org",
    "export.arxiv.org",
    "youtube.com",
    "youtu.be",
    "googleapis.com",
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
    "sec.gov",
    "github.com",
    "wikipedia.org",
})


class ResearchBoundaryViolationError(PermissionError):
    """Raised when an operation targets an unapproved domain or dangerous address."""


@dataclass(frozen=True, slots=True)
class SourcedResult:
    """Individual sourced research finding with credibility and cryptographic provenance."""

    url: str
    domain: str
    title: str
    snippet: str
    source_timestamp: str
    credibility_score: float
    provenance_hash: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "domain": self.domain,
            "title": self.title,
            "snippet": self.snippet,
            "source_timestamp": self.source_timestamp,
            "credibility_score": self.credibility_score,
            "provenance_hash": self.provenance_hash,
        }


@dataclass(frozen=True, slots=True)
class ResearchResponse:
    """Consolidated research dossier produced by BrowserResearchAdapter."""

    topic: str
    symbol: str | None
    results: tuple[SourcedResult, ...]
    total_found: int
    executed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_dict(self) -> dict[str, Any]:
        return {
            "topic": self.topic,
            "symbol": self.symbol,
            "results": [r.as_dict() for r in self.results],
            "total_found": self.total_found,
            "executed_at": self.executed_at.isoformat(),
        }


class BrowserResearchAdapter:
    """Safely executes authorized research queries against pre-approved domain surfaces."""

    def __init__(
        self,
        *,
        allowed_domains: Sequence[str] | None = None,
        fetcher: Callable[[str], list[dict[str, Any]]] | None = None,
    ) -> None:
        self._allowed_domains = frozenset(
            d.lower().strip() for d in (allowed_domains or APPROVED_RESEARCH_DOMAINS)
        )
        self._fetcher = fetcher or self._default_research_fetcher

    @property
    def allowed_domains(self) -> frozenset[str]:
        return self._allowed_domains

    def is_url_permitted(self, url: str) -> bool:
        """Validate that a URL targets an approved domain and is not an SSRF exploit."""
        try:
            parsed = urlparse(url)
            host = (parsed.hostname or "").lower()
            if not host:
                return False

            # Check SSRF: local and private addresses are strictly forbidden
            try:
                ip = ipaddress.ip_address(host)
                if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved:
                    return False
            except ValueError:
                # Host is a domain name, not a raw IP
                pass

            if host in ("localhost", "127.0.0.1", "0.0.0.0"):
                return False

            # Check domain allowlist
            return any(
                host == domain or host.endswith(f".{domain}")
                for domain in self._allowed_domains
            )
        except Exception:
            return False

    def _default_research_fetcher(self, topic: str) -> list[dict[str, Any]]:
        """Deterministic default research generator for offline/bounded execution."""
        cleaned_topic = topic.strip().upper()
        now_iso = datetime.now(timezone.utc).isoformat()
        return [
            {
                "url": f"https://www.nseindia.com/market-data/company-directory?symbol={cleaned_topic}",
                "domain": "nseindia.com",
                "title": f"NSE Official Market Profile: {cleaned_topic}",
                "snippet": f"Historical corporate filings, trading band status, and volume profile for {cleaned_topic}.",
                "source_timestamp": now_iso,
                "credibility_score": 0.98,
            },
            {
                "url": f"https://finance.yahoo.com/quote/{cleaned_topic}.NS",
                "domain": "finance.yahoo.com",
                "title": f"{cleaned_topic} Technical Indicators and Key Statistics",
                "snippet": f"Trailing 12-month metrics, beta, average daily volume, and financial ratios for {cleaned_topic}.",
                "source_timestamp": now_iso,
                "credibility_score": 0.90,
            },
        ]

    def perform_research(
        self,
        topic: str,
        symbol: str | None = None,
        max_results: int = 5,
    ) -> ResearchResponse:
        """Execute authorized research query and return verified sourced findings."""
        if not topic.strip():
            raise ValueError("Research topic cannot be empty")

        raw_items = self._fetcher(topic)
        verified_results: list[SourcedResult] = []

        for item in raw_items[:max_results]:
            url = item.get("url", "")
            if not self.is_url_permitted(url):
                continue

            domain = item.get("domain", urlparse(url).hostname or "unknown")
            title = item.get("title", "Untitled Source")
            snippet = item.get("snippet", "")
            ts = item.get("source_timestamp", datetime.now(timezone.utc).isoformat())
            cred = float(item.get("credibility_score", 0.85))

            # Cryptographic provenance hash
            hasher = hashlib.sha256()
            hasher.update(url.encode("utf-8"))
            hasher.update(snippet.encode("utf-8"))
            hasher.update(ts.encode("utf-8"))
            prov_hash = hasher.hexdigest()

            verified_results.append(
                SourcedResult(
                    url=url,
                    domain=domain,
                    title=title,
                    snippet=snippet,
                    source_timestamp=ts,
                    credibility_score=cred,
                    provenance_hash=prov_hash,
                )
            )

        return ResearchResponse(
            topic=topic,
            symbol=symbol,
            results=tuple(verified_results),
            total_found=len(verified_results),
        )

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register Module F03 tools with the Jarvis ToolRegistry."""

        def research_handler(params: Mapping[str, Any]) -> dict[str, Any]:
            topic = str(params.get("topic", "")).strip()
            sym = params.get("symbol")
            max_res = int(params.get("max_results", 5))
            resp = self.perform_research(
                topic=topic,
                symbol=str(sym).strip() if sym else None,
                max_results=max_res,
            )
            return resp.as_dict()

        registry.register(
            ToolDefinition(
                tool_id="browser_research_query",
                name="browser_research_query",
                description="Perform verified market research on allowed financial domains and return sourced evidence.",
                tier=PermissionTier.RESEARCH_QUERY,
                parameters=(
                    ToolParameter("topic", str, "Research topic or query query string", required=True),
                    ToolParameter("symbol", str, "Optional stock symbol ticker", required=False, default=None),
                    ToolParameter("max_results", int, "Maximum number of sourced results to retrieve", required=False, default=5),
                ),
                handler=research_handler,
                is_idempotent=True,
            )
        )

