"""Canonical Research Document normalization, HTML sanitization, and identity resolution."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import html
import re
from typing import Any, Mapping
import urllib.parse

from research.contracts import ResearchDocument


# Tracking query parameters to strip from canonical links
TRACKING_PARAMS = {
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content",
    "gclid", "fbclid", "mc_cid", "mc_eid", "_hsenc", "_hsmi",
}


def clean_html_text(text: str) -> str:
    """Safely decode HTML entities and convert HTML markup into clean, readable text."""
    if not text:
        return ""

    # Remove script and style elements entirely
    cleaned = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", "", text)

    # Convert structural HTML breaks to newlines
    cleaned = re.sub(r"(?i)<br\s*/?>", "\n", cleaned)
    cleaned = re.sub(r"(?i)</?(p|div|li|tr|h[1-6])\b[^>]*>", "\n", cleaned)

    # Strip remaining HTML tags before decoding entities (to preserve escaped angle brackets in content)
    stripped = re.sub(r"<[^>]+>", "", cleaned)

    # Decode HTML entities twice to catch double-encoded entities (e.g. &amp;quot; or &amp;amp;)
    decoded = html.unescape(html.unescape(stripped))

    # Normalize unicode whitespace and artifacts
    decoded = decoded.replace("\xa0", " ").replace("\u200b", "").replace("\ufeff", "")
    decoded = decoded.replace("\u2018", "'").replace("\u2019", "'")
    decoded = decoded.replace("\u201c", '"').replace("\u201d", '"')

    # Clean whitespace: collapse multiple horizontal spaces to one, trim lines
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in decoded.splitlines()]

    # Collapse excessive blank lines (max 2 consecutive newlines)
    cleaned_paragraphs = []
    blank_count = 0
    for line in lines:
        if not line:
            blank_count += 1
            if blank_count <= 1:
                cleaned_paragraphs.append("")
        else:
            blank_count = 0
            cleaned_paragraphs.append(line)

    return "\n".join(cleaned_paragraphs).strip()


def clean_canonical_url(url: str | None) -> str | None:
    """Normalize and validate a canonical URL, stripping marketing tracking parameters."""
    if not url or not url.strip():
        return None

    cleaned = url.strip()
    if cleaned.lower().startswith("urn:"):
        return cleaned

    parsed = urllib.parse.urlsplit(cleaned)
    if not parsed.scheme or parsed.scheme.lower() not in ("http", "https"):
        return None

    # Filter tracking query parameters
    query_parts = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    filtered_query = [
        (k, v) for k, v in query_parts
        if k.lower() not in TRACKING_PARAMS
    ]
    new_query = urllib.parse.urlencode(filtered_query)

    normalized = urllib.parse.urlunsplit((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path,
        new_query,
        "",  # Strip fragment
    ))
    return normalized


def compute_content_hash(content: str) -> str:
    """Generate deterministic SHA-256 content fingerprint."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def generate_canonical_document_id(source_id: str, external_id: str, content_hash: str | None = None) -> str:
    """Generate collision-resistant 32-character document identifier."""
    source_clean = source_id.strip()
    ext_clean = external_id.strip()
    if content_hash:
        key = f"{source_clean}|{ext_clean}|{content_hash.strip()}"
    else:
        key = f"{source_clean}|{ext_clean}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


class DocumentNormalizer:
    """Canonical normalizer producing immutable, validated ResearchDocument contracts."""

    def normalize(self, document: ResearchDocument) -> ResearchDocument:
        """Normalize an existing ResearchDocument preserving all causality guarantees."""
        clean_title = clean_html_text(document.title)
        clean_content = clean_html_text(document.content)

        if not clean_title:
            raise ValueError("document title cannot be empty after normalization")
        if not clean_content:
            raise ValueError("document content cannot be empty after normalization")

        new_hash = compute_content_hash(clean_content)

        meta = dict(document.metadata)
        if "canonical_url" in meta:
            meta["canonical_url"] = clean_canonical_url(meta["canonical_url"])

        return replace(
            document,
            title=clean_title,
            content=clean_content,
            content_hash=new_hash,
            metadata=meta,
        )

    def normalize_record(
        self,
        *,
        source_id: str,
        external_id: str,
        title: str,
        raw_content: str,
        published_at: datetime,
        observed_at: datetime,
        available_at: datetime | None = None,
        processed_at: datetime | None = None,
        symbols: tuple[str, ...] = (),
        entities: tuple[str, ...] = (),
        canonical_url: str | None = None,
        language: str = "en",
        metadata: Mapping[str, Any] | None = None,
    ) -> ResearchDocument:
        """Construct a validated, canonical ResearchDocument with strict timestamp validation."""
        if not source_id or not source_id.strip():
            raise ValueError("source_id is required")
        if not external_id or not external_id.strip():
            raise ValueError("external_id is required")

        # Timezone validation: timezone-naive timestamps are strictly rejected
        if published_at.tzinfo is None or published_at.utcoffset() is None:
            raise ValueError("published_at must be timezone-aware")
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError("observed_at must be timezone-aware")

        pub_utc = published_at.astimezone(timezone.utc)
        obs_utc = observed_at.astimezone(timezone.utc)

        # Causality validation: publication cannot be in the future relative to observation
        if pub_utc > obs_utc:
            raise ValueError(
                f"causality violation: published_at ({pub_utc.isoformat()}) "
                f"cannot be after observed_at ({obs_utc.isoformat()})"
            )

        # Clean text
        clean_title = clean_html_text(title)
        clean_content = clean_html_text(raw_content)
        if not clean_title:
            raise ValueError("normalized document title cannot be empty")
        if not clean_content:
            raise ValueError("normalized document content cannot be empty")

        # Timestamp contracts: available_at and processed_at must be >= observed_at
        proc_utc = processed_at.astimezone(timezone.utc) if processed_at is not None else obs_utc
        if proc_utc < obs_utc:
            raise ValueError("processed_at cannot precede observed_at")

        avail_utc = available_at.astimezone(timezone.utc) if available_at is not None else obs_utc
        if avail_utc < obs_utc:
            raise ValueError("available_at cannot precede observed_at")

        # Metadata & link hygiene
        meta_dict = dict(metadata or {})
        cleaned_url = clean_canonical_url(canonical_url)
        if cleaned_url:
            meta_dict["canonical_url"] = cleaned_url

        content_hash = compute_content_hash(clean_content)
        doc_id = generate_canonical_document_id(source_id, external_id)
        from research.entities.registry import normalize_symbol

        clean_symbols = tuple(sorted(set(normalize_symbol(s) for s in symbols if normalize_symbol(s))))
        clean_entities = tuple(sorted(set(e.strip() for e in entities if e.strip())))

        return ResearchDocument(
            document_id=doc_id,
            source_id=source_id.strip(),
            external_id=external_id.strip(),
            title=clean_title,
            content=clean_content,
            published_at=pub_utc,
            observed_at=obs_utc,
            processed_at=proc_utc,
            available_at=avail_utc,
            symbols=clean_symbols,
            entities=clean_entities,
            language=language,
            content_hash=content_hash,
            metadata=meta_dict,
        )
