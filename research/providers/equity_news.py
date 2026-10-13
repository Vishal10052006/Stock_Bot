"""Equity news and exchange corporate announcement provider.

Ingests point-in-time equity news documents adhering strictly to the
canonical ResearchDocument and ResearchProvider protocols.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
import re
from typing import Mapping, Sequence
from urllib.error import HTTPError, URLError
from xml.etree import ElementTree

from research.contracts import ResearchDocument
from research.entities.resolver import EntityResolver
from research.providers.http_client import HttpFetchClient, HttpResponse


@dataclass(slots=True)
class ProviderHealth:
    """Structured telemetry tracking source accessibility and health."""
    source_id: str
    last_attempt_at: datetime | None = None
    last_success_at: datetime | None = None
    last_error: str | None = None
    last_status_code: int | None = None
    consecutive_failures: int = 0
    total_requests: int = 0
    is_healthy: bool = True
    last_etag: str | None = None
    last_modified: str | None = None
    last_checkpoint_timestamp: datetime | None = None


def _default_entity_resolver() -> EntityResolver:
    """Default resolver mapping standard Indian equity aliases to ticker symbols."""
    return EntityResolver()


class EquityNewsRssProvider:
    """Causal RSS/Atom news provider for NSE equity securities."""

    def __init__(
        self,
        source_id: str,
        url: str,
        *,
        client: HttpFetchClient | None = None,
        fetcher: Callable[[str, float], bytes] | None = None,
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        min_interval_seconds: float = 1.0,
        entity_resolver: EntityResolver | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.source_id = source_id
        self.url = url
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        if client is not None:
            self.client = client
        elif fetcher is not None:
            # Wrap legacy fetcher into HttpFetchClient transport
            def _legacy_transport(req: Request) -> HttpResponse:
                body = fetcher(req.full_url, timeout_seconds)
                return HttpResponse(status_code=200, body=body, headers={})
            self.client = HttpFetchClient(
                timeout_seconds=timeout_seconds,
                max_retries=0,
                min_interval_seconds=0.0,
                transport=_legacy_transport,
            )
        else:
            self.client = HttpFetchClient(
                timeout_seconds=timeout_seconds,
                max_retries=max_retries,
                min_interval_seconds=min_interval_seconds,
            )
        self.entity_resolver = entity_resolver or _default_entity_resolver()
        self.health = ProviderHealth(source_id=source_id)

    def fetch(
        self,
        *,
        symbols: Sequence[str],
        start: datetime,
        end: datetime,
    ) -> tuple[ResearchDocument, ...]:
        """Fetch and normalize documents causally available within the target window."""
        start_utc = self._ensure_utc(start)
        end_utc = self._ensure_utc(end)
        now = self.clock()

        self.health.last_attempt_at = now
        self.health.total_requests += 1

        try:
            response = self.client.fetch(
                self.url,
                etag=self.health.last_etag,
                last_modified=self.health.last_modified,
            )
            self.health.last_status_code = response.status_code
        except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
            self.health.last_error = str(exc)
            self.health.consecutive_failures += 1
            self.health.is_healthy = False
            return ()

        # Handle HTTP 304 Not Modified: source is up to date, no new payload
        if response.status_code == 304:
            self.health.last_success_at = now
            self.health.consecutive_failures = 0
            self.health.is_healthy = True
            self.health.last_error = None
            return ()

        # Update caching headers from response
        headers = {k.lower(): v for k, v in response.headers.items()}
        if "etag" in headers:
            self.health.last_etag = headers["etag"]
        if "last-modified" in headers:
            self.health.last_modified = headers["last-modified"]

        try:
            root = ElementTree.fromstring(response.body)
        except ElementTree.ParseError as exc:
            self.health.last_error = f"Malformed XML feed: {exc}"
            self.health.consecutive_failures += 1
            self.health.is_healthy = False
            return ()

        self.health.last_success_at = now
        self.health.consecutive_failures = 0
        self.health.is_healthy = True
        self.health.last_error = None

        target_symbols = {s.strip().upper() for s in symbols if s.strip()}
        documents: list[ResearchDocument] = []
        max_published: datetime | None = self.health.last_checkpoint_timestamp

        # Support both standard RSS (<item>) and Atom (<entry>)
        items = root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
        if not items:
            items = list(root.iter("item")) or list(root.iter("{http://www.w3.org/2005/Atom}entry"))

        for item in items:
            try:
                doc = self._parse_item(item, target_symbols, start_utc, end_utc, now)
                if doc is not None:
                    documents.append(doc)
                    if max_published is None or doc.published_at > max_published:
                        max_published = doc.published_at
            except Exception:
                # Isolate item-level parse failure so other valid items are not dropped
                continue

        if max_published:
            self.health.last_checkpoint_timestamp = max_published

        return tuple(documents)

    def _parse_item(
        self,
        item: ElementTree.Element,
        target_symbols: set[str],
        start_utc: datetime,
        end_utc: datetime,
        now: datetime,
    ) -> ResearchDocument | None:
        title = self._child_text(item, "title")
        published_text = (
            self._child_text(item, "pubDate")
            or self._child_text(item, "published")
            or self._child_text(item, "updated")
        )
        if not title or not published_text:
            return None

        try:
            published_at = self._parse_datetime(published_text)
        except (ValueError, TypeError):
            return None

        # Causality guard: future-dated announcements cannot be observed before publication
        # Reject future-dated articles to preserve source timestamps and prevent lookahead
        if published_at > now:
            return None

        if published_at < start_utc or published_at > end_utc:
            return None

        summary = (
            self._child_text(item, "description")
            or self._child_text(item, "summary")
            or self._child_text(item, "content")
            or ""
        )
        raw_link = self._child_text(item, "link") or ""

        # Normalize text and strip HTML markup/entities
        from research.normalization.normalizer import (
            DocumentNormalizer,
            clean_canonical_url,
            clean_html_text,
        )

        clean_title = clean_html_text(title)
        clean_summary = clean_html_text(summary)
        if not clean_title:
            return None

        full_content = f"{clean_title}\n{clean_summary}".strip() if clean_summary else clean_title

        matched_symbols = self._extract_symbols(full_content, target_symbols)
        # Preserve market-wide and macroeconomic news even when it has no single-company ticker
        is_macro_or_policy = any(
            token in self.source_id.lower()
            for token in ("pib", "rbi", "sebi", "macro", "announcement", "market")
        ) or any(
            kw in full_content.lower()
            for kw in ("repo rate", "rbi policy", "sebi", "cpi inflation", "crude oil", "rupee", "gdp growth", "nifty", "sensex", "market-wide")
        )
        if target_symbols and not matched_symbols and not is_macro_or_policy:
            return None

        external_id = (
            self._child_text(item, "guid")
            or self._child_text(item, "id")
            or raw_link
            or sha256(f"{self.url}|{clean_title}|{published_at.isoformat()}".encode()).hexdigest()
        )

        normalizer = DocumentNormalizer()
        return normalizer.normalize_record(
            source_id=self.source_id,
            external_id=external_id,
            title=clean_title,
            raw_content=full_content,
            published_at=published_at,
            observed_at=now,
            symbols=matched_symbols,
            entities=matched_symbols,
            canonical_url=clean_canonical_url(raw_link),
            metadata={
                "provider_url": self.url,
                "source_type": "EQUITY_NEWS_RSS",
                "retrieved_at": now.isoformat(),
            },
        )

    def _extract_symbols(self, text: str, target_symbols: set[str]) -> tuple[str, ...]:
        """Extract matching symbols using word boundaries and entity resolution."""
        from research.entities.registry import normalize_symbol

        resolved = set(self.entity_resolver.resolve(text))

        if target_symbols:
            norm_targets = {normalize_symbol(s) for s in target_symbols if normalize_symbol(s)}
            upper = text.upper()
            for sym in norm_targets:
                if re.search(rf"\b{re.escape(sym)}\b", upper):
                    resolved.add(sym)
            return tuple(sorted(resolved & norm_targets))

        return tuple(sorted(resolved))

    def health_report(self) -> ProviderHealth:
        """Return the current source health telemetry."""
        return self.health

    def reset_checkpoint(self) -> None:
        """Reset incremental state and conditional request headers."""
        self.health.last_etag = None
        self.health.last_modified = None
        self.health.last_checkpoint_timestamp = None

    @staticmethod
    def _child_text(element: ElementTree.Element, local_name: str) -> str:
        for child in list(element):
            tag_local = child.tag.rsplit("}", 1)[-1].lower()
            if tag_local == local_name.lower():
                return "".join(child.itertext()).strip()
        return ""

    @staticmethod
    def _parse_datetime(value: str) -> datetime:
        try:
            return parsedate_to_datetime(value).astimezone(timezone.utc)
        except (TypeError, ValueError):
            clean = value.replace("Z", "+00:00")
            return datetime.fromisoformat(clean).astimezone(timezone.utc)

    @staticmethod
    def _ensure_utc(dt: datetime) -> datetime:
        if dt.tzinfo is None or dt.utcoffset() is None:
            raise ValueError("datetime must be timezone-aware")
        return dt.astimezone(timezone.utc)
